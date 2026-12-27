# -*- coding: utf-8 -*-
"""文件中转站：文件 / 文件夹 / 图片 / 文本 / 链接的本地暂存与持久化。

存储：
- 文件/文件夹副本：DATA_DIR/staging/<id>_<唯一名>
- 索引：DATA_DIR/station.json
规则（T09 R2 文件安全加固）：
- 单文件 < 2GB；文件夹总大小 < 2GB（含多级子目录、空目录、空文件）；
- 复制：分块写入本次临时文件/目录并校验（源/目标大小 + SHA-256 回读）后原子改名；不覆盖已有文件；
- 同盘移动：os.rename 原子移动 + 目标校验 + 索引；失败恢复原位置或报告恢复失败；
- 跨盘移动：先完整复制校验并写索引，再删除源：
    * 增加本次复制清单（相对路径、文件身份、大小、SHA-256、父目录身份）；
    * 删除前通过 CreateFileW(READ|DELETE, share=READ) 句柄锁定源对象并再次校验身份/大小/时间/内容哈希/父目录身份；
    * 仅通过已校验句柄的删除标记删除该对象（Windows SetFileInformationByHandle）；
    * 文件夹仅删除清单内且仍一致的文件，目录由深到浅仅在为空时 os.rmdir，新增/修改/未确认内容全部保留；
    * 源发生变化/无法确认身份/删除失败一律保留源并如实反馈（不误报移动成功，不强制删除）；
- 受管文件清理：统一验证索引文件名（非空、非 . / ..、非绝对路径、无分隔符、以记录 id 前缀开头、严格位于 staging 内、非链接/重解析点、类型一致），删除失败保留索引记录并报告；
- 同名自动重命名：设计稿.psd / 设计稿 (1).psd / 设计稿 (2).psd（文件夹同名同理）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat as statmod
import threading
import time
import uuid
from pathlib import Path

from PySide6 import QtCore, QtGui

from ..core import bg as _bg
from ..core.config import DATA_DIR, cfg

STATION_DIR = DATA_DIR / "staging"
STORE_PATH = DATA_DIR / "station.json"
MAX_FILE_BYTES = 2 * 1024 ** 3          # STATION_MAX_FILE: 单文件上限 2GB（< 2GB 支持）
TEXT_MAX = 200_000
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico", ".svg"}
_LINK_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
CHUNK = 1024 * 1024
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class _SourceChangedError(OSError):
    """复制/校验过程中源文件发生变化（移动时保留源文件并如实反馈）。"""


def warn_count() -> int:
    try:
        return max(1, int(cfg.get("station.warn_count", 20) or 20))
    except Exception:  # noqa: BLE001
        return 20


def min_free_gb() -> float:
    try:
        return max(0.0, float(cfg.get("station.min_free_gb", 1.0) or 0.0))
    except Exception:  # noqa: BLE001
        return 1.0


def _is_link(text: str) -> bool:
    return bool(_LINK_RE.match((text or "").strip()))


def _safe_text(msg, limit: int = 120) -> str:
    t = str(msg or "").replace("\n", " ").replace("\r", " ").strip()
    return t[:max(1, int(limit))]


def _safe_name(name: str) -> str:
    base = os.path.basename(str(name or "").replace("\\", "/")).strip() or "未命名"
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base)
    base = base.rstrip(" .") or "未命名"
    return base[:120]


def _norm_key(path) -> str:
    """T09: 路径比较键（绝对化+规范化大小写/分隔符；不解析链接，避免访问未知目标）。"""
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))
    except Exception:  # noqa: BLE001
        return os.path.normcase(str(path))


def _is_link_or_junction(path) -> bool:
    """T09: 符号链接或 Windows 目录联接（不跟随，保护原始文件/防止递归）。"""
    try:
        if os.path.islink(str(path)):
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(str(path)):
            return True
        st = os.lstat(str(path))
        if os.name == "nt" and (int(getattr(st, "st_file_attributes", 0) or 0) & _FILE_ATTRIBUTE_REPARSE_POINT):
            return True
    except OSError:
        return False
    return False


def _file_identity(st) -> tuple | None:
    """文件身份：(st_dev, st_ino, st_size, st_mtime_ns)；inode 不可用返回 None（无法可靠确认）。"""
    if st is None:
        return None
    try:
        ino = int(getattr(st, "st_ino", 0) or 0)
        if ino == 0:
            return None
        mtime_ns = int(getattr(st, "st_mtime_ns", int(float(getattr(st, "st_mtime", 0)) * 1e9)))
        return (int(st.st_dev), ino, int(st.st_size), mtime_ns)
    except Exception:  # noqa: BLE001
        return None


def _dir_identity(path) -> tuple | None:
    try:
        st = os.stat(str(path), follow_symlinks=False)
        ino = int(getattr(st, "st_ino", 0) or 0)
        if ino == 0:
            return None
        return (int(st.st_dev), ino)
    except OSError:
        return None


def _hash_fd(fd: int) -> str:
    h = hashlib.sha256()
    try:
        os.lseek(fd, 0, os.SEEK_SET)
    except OSError:
        pass
    while True:
        chunk = os.read(fd, CHUNK)
        if not chunk:
            break
        h.update(chunk)
    return h.hexdigest()


_WINAPI: dict | None = None


def _winapi() -> dict:
    global _WINAPI
    if _WINAPI is not None:
        return _WINAPI
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = k32.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    setinfo = k32.SetFileInformationByHandle
    setinfo.restype = wintypes.BOOL
    setinfo.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    close = k32.CloseHandle
    close.restype = wintypes.BOOL
    close.argtypes = [wintypes.HANDLE]

    class FDI(ctypes.Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]

    _WINAPI = {
        "ctypes": ctypes, "CreateFileW": create, "SetFileInformationByHandle": setinfo,
        "CloseHandle": close, "FDI": FDI, "INVALID": wintypes.HANDLE(-1).value,
        "GENERIC_READ": 0x80000000, "DELETE": 0x00010000, "FILE_SHARE_READ": 0x1,
        "OPEN_EXISTING": 3, "get_last_error": ctypes.get_last_error,
    }
    return _WINAPI


def _open_locked_source(path) -> tuple[int | None, str]:
    """锁定打开源文件用于删除前校验与句柄删除。

    Windows: CreateFileW(GENERIC_READ|DELETE, share=READ) —— 持有期间其他进程无法写入/重命名/删除该对象；
    返回 (fd, "")，失败返回 (None, "missing" | "busy" | "error:…")。
    """
    if os.name != "nt":
        try:
            fd = os.open(str(path), os.O_RDONLY)
        except FileNotFoundError:
            return None, "missing"
        except PermissionError:
            return None, "busy"
        except OSError as exc:  # noqa: BLE001
            return None, f"error:{exc}"
        return fd, ""
    api = _winapi()
    h = api["CreateFileW"](str(path), api["GENERIC_READ"] | api["DELETE"], api["FILE_SHARE_READ"],
                           None, api["OPEN_EXISTING"], 0, None)
    if h == api["INVALID"] or not h:
        err = int(api["get_last_error"]())
        if err in (2, 3):
            return None, "missing"
        if err in (5, 32):
            return None, "busy"
        return None, f"winerror:{err}"
    try:
        import msvcrt
        fd = msvcrt.open_osfhandle(int(h), os.O_RDONLY)
    except Exception as exc:  # noqa: BLE001
        try:
            api["CloseHandle"](int(h))
        except Exception:  # noqa: BLE001
            pass
        return None, f"error:{exc}"
    return fd, ""


FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000


def _open_target_guard(path) -> tuple[int | None, str]:
    """T09 R3: 打开目标副本保护句柄（只读 + 仅共享读；持有期间阻止其他进程写入/重命名/删除目标）。

    返回 (fd, "")；失败返回 (None, "missing" | "busy" | "error:…")。不跟随重解析点。
    """
    if os.name != "nt":
        try:
            fd = os.open(str(path), os.O_RDONLY)
        except FileNotFoundError:
            return None, "missing"
        except PermissionError:
            return None, "busy"
        except OSError as exc:  # noqa: BLE001
            return None, f"error:{exc}"
        return fd, ""
    api = _winapi()
    h = api["CreateFileW"](str(path), api["GENERIC_READ"], api["FILE_SHARE_READ"], None,
                           api["OPEN_EXISTING"], FILE_FLAG_OPEN_REPARSE_POINT, None)
    if h == api["INVALID"] or not h:
        err = int(api["get_last_error"]())
        if err in (2, 3):
            return None, "missing"
        if err in (5, 32):
            return None, "busy"
        return None, f"winerror:{err}"
    try:
        import msvcrt
        fd = msvcrt.open_osfhandle(int(h), os.O_RDONLY)
    except Exception as exc:  # noqa: BLE001
        try:
            api["CloseHandle"](int(h))
        except Exception:  # noqa: BLE001
            pass
        return None, f"error:{exc}"
    return fd, ""


def _mark_delete_fd(fd: int) -> tuple[bool, str]:
    """对已校验的锁定句柄标记删除（关闭 fd 后生效）；不强制删除、不跟随链接。"""
    if os.name != "nt":
        return True, ""
    api = _winapi()
    try:
        import msvcrt
        handle = int(msvcrt.get_osfhandle(fd))
        info = api["FDI"](True)
        ok = api["SetFileInformationByHandle"](handle, 4, api["ctypes"].byref(info), api["ctypes"].sizeof(info))
        if not ok:
            err = int(api["get_last_error"]())
            return False, f"无法删除源文件（WinError {err}）"
    except Exception as exc:  # noqa: BLE001
        return False, f"无法删除源文件（{exc}）"
    return True, ""


class StationService(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, base_dir: Path | str | None = None, store_path: Path | str | None = None, parent=None):
        super().__init__(parent)
        self.dir = Path(base_dir) if base_dir is not None else STATION_DIR
        self.store = Path(store_path) if store_path is not None else STORE_PATH
        self._lock = threading.RLock()
        self._op_lock = threading.RLock()   # T09: 文件操作串行化（不阻塞查询/界面刷新）
        self._items: list[dict] = []
        self.last_result: dict | None = None
        self.last_remove_result: dict | None = None
        self._load()

    # ---------------- persistence ----------------
    def _load(self):
        store_exists = self.store.is_file()
        if store_exists:
            try:
                data = json.loads(self.store.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    self._items = []
                    return
            except Exception:  # noqa: BLE001
                # 索引文件损坏时保持原有保守行为：不删除/接管中转站目录中的任何内容。
                self._items = []
                return
        else:
            data = {"items": []}
        items = []
        for d in data.get("items", []) if isinstance(data, dict) else []:
            try:
                kind = str(d.get("kind") or "")
                it = {
                    "id": str(d.get("id") or ""), "kind": kind, "name": str(d.get("name") or ""),
                    "text": str(d.get("text") or ""), "file": str(d.get("file") or ""),
                    "size": int(d.get("size") or 0), "added_at": float(d.get("added_at") or 0),
                }
                if not it["id"] or kind not in ("file", "image", "folder", "text", "link"):
                    continue
                if kind in ("file", "image", "folder"):
                    p, err = self._managed_item_path(it)
                    if p is None or _is_link_or_junction(str(p)):
                        continue
                    if kind == "folder":
                        if not p.is_dir():
                            continue
                    elif not p.is_file():
                        continue
                elif not it["text"]:
                    continue
                items.append(it)
            except Exception:  # noqa: BLE001
                continue
        self._items = items
        self._recover_staging()

    def _recover_staging(self):
        """RC01-R2: 重启恢复中断操作留下的内部临时文件/完整副本。

        - 仅清理严格匹配内部临时命名（.tmp_* / .tmpdir_* / *.tmp.png）的直接子项，不触碰其他文件；
        - 将中断在“原子改名后、索引写入前”的完整副本（<12位id>_<name>）收编回索引，
          实现异常终止后索引与磁盘一致、源文件不丢；不删除任何用户文件。
        """
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            entries = sorted(self.dir.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        changed = False
        indexed_files = {str(i.get("file") or "") for i in self._items if i.get("file")}
        existing_ids = {str(i.get("id") or "") for i in self._items}
        for p in entries:
            name = p.name
            if name in indexed_files:
                continue
            if _is_link_or_junction(str(p)):
                continue
            if name.startswith(".tmpdir_") and p.is_dir():
                try:
                    st = os.lstat(str(p))
                    ok, _msg = self._safe_delete_tree(p, st)
                    if ok:
                        changed = True
                except OSError:
                    pass
                continue
            if p.is_file() and (name.startswith((".tmp_", ".tmpimg_")) or name.endswith(".tmp.png")):
                try:
                    p.unlink()
                    changed = True
                except OSError:
                    pass
                continue
            m = re.match(r"^([0-9a-f]{12})_(.+)$", name)
            if not m:
                continue
            iid, disp = m.group(1), m.group(2)
            if iid in existing_ids:
                continue
            try:
                st = os.lstat(str(p))
                if statmod.S_ISDIR(st.st_mode):
                    kind = "folder"
                    try:
                        _dirs, _files, total = self._scan_folder(p)
                    except Exception:  # noqa: BLE001
                        continue
                    size = int(total)
                elif statmod.S_ISREG(st.st_mode):
                    kind = "image" if p.suffix.lower() in IMAGE_EXTS else "file"
                    size = int(st.st_size)
                else:
                    continue
            except OSError:
                continue
            self._items.append({
                "id": iid, "kind": kind, "name": disp, "text": "", "file": name,
                "size": size, "added_at": float(st.st_mtime),
            })
            existing_ids.add(iid)
            indexed_files.add(name)
            changed = True
        if changed:
            try:
                self._save_locked()
            except OSError:
                pass

    def _save_locked(self):
        self.store.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "items": self._items}
        tmp = self.store.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.store)

    def _changed(self):
        self.changed.emit()

    # ---------------- queries ----------------
    def items(self) -> list[dict]:
        with self._lock:
            return [dict(i) for i in self._items]

    def get(self, item_id: str) -> dict | None:
        with self._lock:
            return next((dict(i) for i in self._items if i["id"] == item_id), None)

    def file_path(self, item: dict) -> Path | None:
        if item.get("kind") in ("file", "image", "folder") and item.get("file"):
            return self.dir / item["file"]
        return None

    def disk_free_gb(self) -> float:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            return shutil.disk_usage(self.dir).free / 1024 ** 3
        except Exception:  # noqa: BLE001
            return 0.0

    def _has_space(self, size: int) -> bool:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(self.dir).free
        except Exception:  # noqa: BLE001
            return False
        return free - int(size) >= int(min_free_gb() * 1024 ** 3)

    def _new_id(self) -> str:
        while True:
            iid = uuid.uuid4().hex[:12]
            if not any(i["id"] == iid for i in self._items):
                return iid

    # ---------------- T09 R2: managed path validation ----------------
    def _managed_item_path(self, item: dict) -> tuple[Path | None, str]:
        """统一受管路径校验：返回 (路径, 错误码)；仅接受严格位于 staging 内且符合 <id>_ 命名的记录。"""
        kind = str(item.get("kind") or "")
        iid = str(item.get("id") or "").strip()
        fn = str(item.get("file") or "")
        if kind in ("text", "link"):
            return None, "not_file_item"
        if kind not in ("file", "image", "folder"):
            return None, "invalid_kind"
        if not fn:
            return None, "empty_name"
        if fn in (".", ".."):
            return None, "dot_name"
        if os.path.isabs(fn) or os.path.splitdrive(fn)[0] or fn.startswith(("/", "\\")):
            return None, "absolute_path"
        if "/" in fn or "\\" in fn:
            return None, "separator_in_name"
        if any(ch in fn for ch in '<>:"|?*\x00') or any(ord(ch) < 32 for ch in fn) or fn.endswith((" ", ".")):
            return None, "invalid_filename"
        if not iid or not fn.startswith(iid + "_") or len(fn) <= len(iid) + 1:
            return None, "ownership_mismatch"
        try:
            root_abs = os.path.abspath(str(self.dir))
            p_abs = os.path.abspath(os.path.join(root_abs, fn))
        except Exception:  # noqa: BLE001
            return None, "path_invalid"
        if os.path.normcase(os.path.dirname(p_abs)) != os.path.normcase(root_abs):
            return None, "outside_root"
        if os.path.normcase(p_abs) == os.path.normcase(root_abs):
            return None, "root_itself"
        if os.path.exists(root_abs) and _is_link_or_junction(root_abs):
            return None, "root_is_link"
        return Path(p_abs), ""

    @staticmethod
    def _managed_reason(code: str) -> str:
        return {
            "empty_name": "索引文件名为空",
            "dot_name": "索引文件名为当前/父目录标识",
            "absolute_path": "索引文件名为绝对路径",
            "separator_in_name": "索引文件名含目录分隔符",
            "invalid_filename": "索引文件名含非法字符",
            "ownership_mismatch": "索引文件名与条目归属不匹配",
            "outside_root": "路径不在中转站受管目录内",
            "root_itself": "索引指向中转站根目录本身",
            "root_is_link": "中转站目录为链接/重解析点",
            "invalid_kind": "未知条目类型",
            "link_or_junction": "对象为符号链接/目录联接/重解析点，已拒绝删除",
            "reparse_point": "对象为重解析点，已拒绝删除",
            "type_mismatch": "记录类型与实际对象类型不一致",
            "stat_failed": "无法读取对象状态",
            "path_invalid": "索引路径无效",
        }.get(code, code or "不受管对象")

    def _safe_delete_tree(self, root: Path, expected_st) -> tuple[bool, str]:
        """删除已校验的受管目录：不跟随任何链接/重解析点；发现异常立即拒绝（不删异常内容）。"""
        entries: list[tuple[Path, os.stat_result, bool]] = []
        stack = [root]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    lst = list(it)
            except OSError as exc:
                return False, f"读取目录失败：{exc}"
            for ent in lst:
                ep = Path(ent.path)
                try:
                    est = os.lstat(str(ep))
                except OSError as exc:
                    return False, f"无法访问：{exc}"
                if _is_link_or_junction(str(ep)):
                    return False, "目录内含符号链接/目录联接/重解析点，已拒绝删除"
                if statmod.S_ISDIR(est.st_mode):
                    stack.append(ep)
                    entries.append((ep, est, True))
                elif statmod.S_ISREG(est.st_mode):
                    entries.append((ep, est, False))
                else:
                    return False, "目录内含不支持的文件类型，已拒绝删除"
        try:
            cur_st = os.lstat(str(root))
        except OSError as exc:
            return False, f"对象状态变化：{exc}"
        if (cur_st.st_dev, cur_st.st_ino) != (expected_st.st_dev, expected_st.st_ino):
            return False, "对象已被替换"
        for ep, est, isdir in sorted([e for e in entries if not e[2]], key=lambda x: len(str(x[0])), reverse=True):
            try:
                cst = os.lstat(str(ep))
                if (cst.st_dev, cst.st_ino) != (est.st_dev, est.st_ino):
                    return False, f"对象已被替换：{ep.name}"
                os.remove(str(ep))
            except OSError as exc:
                return False, f"删除失败：{ep.name}（{exc}）"
        for ep, est, isdir in sorted([e for e in entries if e[2]], key=lambda x: len(str(x[0])), reverse=True):
            try:
                cst = os.lstat(str(ep))
                if (cst.st_dev, cst.st_ino) != (est.st_dev, est.st_ino):
                    return False, f"对象已被替换：{ep.name}"
                os.rmdir(str(ep))
            except OSError as exc:
                return False, f"删除目录失败：{ep.name}（{exc}）"
        try:
            cst = os.lstat(str(root))
            if (cst.st_dev, cst.st_ino) != (expected_st.st_dev, expected_st.st_ino):
                return False, "对象已被替换"
            os.rmdir(str(root))
        except OSError as exc:
            return False, f"删除目录失败：{root.name}（{exc}）"
        return True, ""

    # ---------------- T09: naming / scan / verify helpers ----------------
    def _unique_name(self, name: str, is_dir: bool) -> str:
        """同名自动重命名（不覆盖）：文件保留最后一级扩展名；文件夹直接在名称后加 (n)。"""
        base = _safe_name(name)
        with self._lock:
            used = {str(i.get("name") or "").casefold()
                    for i in self._items if i.get("kind") in ("file", "image", "folder")}
        if base.casefold() not in used:
            return base
        if is_dir:
            stem, ext = base, ""
        else:
            stem, ext = os.path.splitext(base)
            if not stem:
                stem, ext = base, ""
        for n in range(1, 10000):
            suffix = f" ({n})"
            room = max(1, 120 - len(suffix) - len(ext))
            cand = f"{stem[:room]}{suffix}{ext}"
            if cand.casefold() not in used:
                return cand
        return f"{base[:112]} ({uuid.uuid4().hex[:6]}){ext}"

    def _same_volume(self, src_path: str) -> bool:
        """源与中转站是否同一卷/盘（测试可替换该方法模拟跨盘）。"""
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            return os.stat(src_path).st_dev == os.stat(self.dir).st_dev
        except OSError:
            return False

    def _scan_folder(self, root: Path):
        """扫描文件夹（不跟随符号链接/目录联接）：返回 (相对目录列表, [(相对文件, 大小)], 总大小)。"""
        dirs: list[str] = []
        files: list[tuple[str, int]] = []
        total = 0
        stack: list[tuple[Path, str]] = [(root, "")]
        while stack:
            base, relbase = stack.pop()
            try:
                with os.scandir(base) as it:
                    entries = sorted(list(it), key=lambda e: e.name.casefold())
            except OSError as exc:
                raise OSError(f"无法读取目录 {relbase or root.name}：{exc}") from exc
            for ent in entries:
                full = Path(ent.path)
                rel = os.path.join(relbase, ent.name) if relbase else ent.name
                if _is_link_or_junction(str(full)):
                    raise OSError(f"包含不支持的符号链接或目录联接：{rel}")
                try:
                    if ent.is_dir(follow_symlinks=False):
                        dirs.append(rel)
                        stack.append((full, rel))
                    elif ent.is_file(follow_symlinks=False):
                        st = ent.stat(follow_symlinks=False)
                        files.append((rel, int(st.st_size)))
                        total += int(st.st_size)
                    else:
                        raise OSError(f"包含不支持的文件类型：{rel}")
                except OSError as exc:
                    raise OSError(str(exc)) from exc
        return dirs, files, total

    @staticmethod
    def _sha256_file(path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def _copy_file_to_tmp(self, src: str, tmp_path: str) -> tuple[int, str]:
        """分块复制到本次操作临时文件并 flush/fsync；返回源大小与源 SHA-256。

        RC01-R2: 应用退出安全取消在块间检查；触发后由上层 finally 清理临时文件并保留源文件。"""
        h = hashlib.sha256()
        copied = 0
        if _bg.data_cancel_requested():
            raise _bg.DataTaskCancelled("程序正在退出，已安全取消复制并保留原文件")
        with open(src, "rb") as fr, open(tmp_path, "wb") as fw:
            while True:
                if _bg.data_cancel_requested():
                    raise _bg.DataTaskCancelled("程序正在退出，已安全取消复制并保留原文件")
                chunk = fr.read(CHUNK)
                if not chunk:
                    break
                h.update(chunk)
                fw.write(chunk)
                copied += len(chunk)
            fw.flush()
            try:
                os.fsync(fw.fileno())
            except OSError:
                pass
        return copied, h.hexdigest()

    def _verify_copy(self, src: str, dest: str, expected_size: int, expected_sha: str) -> bool:
        """复制完整性校验：源哈希 + 目标大小 + 目标回读 SHA-256；测试可注入失败。"""
        try:
            if os.path.getsize(dest) != int(expected_size):
                return False
            if self._sha256_file(dest) != expected_sha:
                return False
            return self._sha256_file(src) == expected_sha
        except OSError:
            return False

    def _copy_file_with_manifest(self, src: Path, dest: Path, size: int) -> dict:
        """复制单个文件并生成复制清单：临时文件校验通过后原子改名；源在复制中变化则中止。"""
        tmp = self.dir / f".tmp_{uuid.uuid4().hex}"
        try:
            st0 = os.stat(str(src), follow_symlinks=False)
            ident0 = _file_identity(st0)
            parent0 = _dir_identity(src.parent)
            copied, sha = self._copy_file_to_tmp(str(src), str(tmp))
            if int(copied) != int(size):
                raise OSError("复制大小不一致")
            if not self._verify_copy(str(src), str(tmp), int(size), sha):
                try:
                    cur_sha = self._sha256_file(str(src))
                except OSError:
                    cur_sha = ""
                if cur_sha and cur_sha != sha:
                    raise _SourceChangedError("源文件在复制过程中发生变化")
                raise OSError("文件内容校验失败")
            st1 = os.stat(str(src), follow_symlinks=False)
            ident1 = _file_identity(st1)
            parent1 = _dir_identity(src.parent)
            if (ident0 is None or ident1 is None or ident0 != ident1
                    or int(st1.st_size) != int(size) or parent0 is None or parent0 != parent1):
                raise _SourceChangedError("源文件在复制过程中发生变化")
            try:
                shutil.copystat(str(src), str(tmp))
            except OSError:
                pass
            if _bg.data_cancel_requested():
                raise _bg.DataTaskCancelled("程序正在退出，已安全取消复制并保留原文件")
            if dest.exists():
                raise FileExistsError("目标文件已存在")
            os.rename(str(tmp), str(dest))
            try:
                t_ident = _file_identity(os.stat(str(dest), follow_symlinks=False))
            except OSError:
                t_ident = None
            return {"rel": src.name, "size": int(size), "sha256": sha,
                    "identity": ident1, "parent_identity": parent1, "target_identity": t_ident}
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def _copy_file_verified_to(self, src: Path, dest: Path, size: int):
        """兼容入口：复制单个文件（忽略复制清单）。"""
        self._copy_file_with_manifest(Path(src), Path(dest), int(size))

    def _copy_dir_verified(self, src: Path, dest: Path, scan) -> dict:
        """复制文件夹（含空目录/多级子目录）：全部文件校验通过后原子改名整个临时目录；返回复制清单。"""
        dirs, files, total = scan
        tmp = self.dir / f".tmpdir_{uuid.uuid4().hex}"
        manifest_files: list[dict] = []
        dir_ids: dict = {}
        try:
            dir_ids[""] = _dir_identity(src)
            for rel in dirs:
                dir_ids[rel] = _dir_identity(src / rel)
            tmp.mkdir(parents=False, exist_ok=False)
            for rel in dirs:
                (tmp / rel).mkdir(parents=True, exist_ok=True)
            for rel, fsize in files:
                if _bg.data_cancel_requested():
                    raise _bg.DataTaskCancelled("程序正在退出，已安全取消复制并保留原文件")
                srcf = src / rel
                dstf = tmp / rel
                dstf.parent.mkdir(parents=True, exist_ok=True)
                st0 = os.stat(str(srcf), follow_symlinks=False)
                ident0 = _file_identity(st0)
                parent0 = _dir_identity(srcf.parent)
                copied, sha = self._copy_file_to_tmp(str(srcf), str(dstf))
                if int(copied) != int(fsize):
                    raise OSError(f"复制大小不一致：{rel}")
                if not self._verify_copy(str(srcf), str(dstf), int(fsize), sha):
                    try:
                        cur_sha = self._sha256_file(str(srcf))
                    except OSError:
                        cur_sha = ""
                    if cur_sha and cur_sha != sha:
                        raise _SourceChangedError(f"源文件在复制过程中发生变化：{rel}")
                    raise OSError(f"文件内容校验失败：{rel}")
                st1 = os.stat(str(srcf), follow_symlinks=False)
                ident1 = _file_identity(st1)
                parent1 = _dir_identity(srcf.parent)
                if (ident0 is None or ident1 is None or ident0 != ident1
                        or int(st1.st_size) != int(fsize) or parent0 is None or parent0 != parent1):
                    raise _SourceChangedError(f"源文件在复制过程中发生变化：{rel}")
                try:
                    shutil.copystat(str(srcf), str(dstf))
                except OSError:
                    pass
                manifest_files.append({"rel": rel, "size": int(fsize), "sha256": sha,
                                       "identity": ident1, "parent_identity": parent1})
            try:
                shutil.copystat(str(src), str(tmp))
            except OSError:
                pass
            if _bg.data_cancel_requested():
                raise _bg.DataTaskCancelled("程序正在退出，已安全取消复制并保留原文件")
            if dest.exists():
                raise FileExistsError("目标文件夹已存在")
            os.rename(str(tmp), str(dest))
            for e in manifest_files:
                try:
                    e["target_identity"] = _file_identity(os.stat(str(dest / e["rel"]), follow_symlinks=False))
                except OSError:
                    e["target_identity"] = None
            target_root_identity = _dir_identity(dest)
            return {"kind": "folder", "files": manifest_files, "dirs": list(dirs),
                    "dir_ids": dir_ids, "root_identity": dir_ids.get(""), "total": int(total),
                    "target_root_identity": target_root_identity}
        finally:
            try:
                if tmp.exists():
                    shutil.rmtree(tmp, ignore_errors=True)
            except OSError:
                pass

    def _discard_created(self, dest: Path, is_dir: bool):
        """仅清理本次操作在中转站目录内创建的目标（索引保存失败回滚用；受管边界校验）。"""
        try:
            p = Path(dest)
            if os.path.normcase(os.path.abspath(str(p.parent))) != os.path.normcase(os.path.abspath(str(self.dir))):
                return
            if not p.exists() or _is_link_or_junction(str(p)):
                return
            st = os.lstat(str(p))
            if is_dir:
                if statmod.S_ISDIR(st.st_mode):
                    self._safe_delete_tree(p, st)
            elif statmod.S_ISREG(st.st_mode):
                os.remove(str(p))
        except OSError:
            pass

    def _restore_same_volume(self, dest: Path, src: Path, is_dir: bool) -> bool:
        """同盘移动回滚：仅把本次移动的中转站目标改回原位置。"""
        try:
            if src.exists():
                return False
            os.rename(str(dest), str(src))
            return src.exists() and not dest.exists()
        except OSError:
            return False

    def _verify_same_volume_dest(self, src: Path, dest: Path, is_dir: bool, total: int) -> bool:
        """同盘移动后目标完整性校验（测试可替换以模拟校验失败）。"""
        try:
            if is_dir:
                return dest.is_dir() and int(self._scan_folder(dest)[2]) == int(total)
            return dest.is_file() and int(dest.stat().st_size) == int(total)
        except Exception:  # noqa: BLE001
            return False

    # ---------------- T09 R2: verified deletion ----------------
    def _delete_verified_source_file(self, path: Path, entry: dict, parent_dir_path: Path) -> tuple[str, str]:
        """删除前校验并锁定删除单个源文件（T09 R2/R3）。

        先确认目标副本仍存在、身份一致、内容完整、非链接，并持有目标保护句柄（只读+共享读）
        直到源文件删除完成；再对源文件锁定句柄校验身份/大小/时间/内容/父目录后通过句柄删除。
        返回 (outcome, message)：deleted / changed / target_invalid / unverified / failed。
        """
        expected_ident = entry.get("identity")
        p_expected = entry.get("parent_identity")
        target_fd = None
        target_error = ""
        target_raw = entry.get("_target_abs")
        try:
            # ---- 目标副本最终有效性校验（持有保护句柄直到源删除完成） ----
            if target_raw:
                tp = Path(str(target_raw))
                if _is_link_or_junction(str(tp)):
                    target_error = "目标副本为链接或重解析点"
                else:
                    tfd, twhy = _open_target_guard(tp)
                    if tfd is None:
                        if twhy == "missing":
                            target_error = "目标副本不存在或已被移动/重命名"
                        elif twhy == "busy":
                            target_error = "目标副本被占用或无法访问"
                        else:
                            target_error = f"目标副本无法打开（{twhy}）"
                    else:
                        target_fd = tfd
                        try:
                            tst = os.fstat(tfd)
                            tident = _file_identity(tst)
                            texp = entry.get("target_identity")
                            if not statmod.S_ISREG(tst.st_mode):
                                target_error = "目标副本类型异常"
                            elif texp is None or tident is None:
                                target_error = "无法确认目标副本身份"
                            elif tident != texp:
                                target_error = "目标副本被替换或发生变化"
                            elif _is_link_or_junction(str(tp)):
                                target_error = "目标副本为链接或重解析点"
                            elif _hash_fd(tfd) != entry.get("sha256"):
                                target_error = "目标副本内容不完整或被修改"
                        except OSError as exc:
                            target_error = f"目标副本校验失败（{exc}）"
            if target_error:
                # 目标无效：保留源文件；同时给出源侧是否也已变化的准确说明
                src_note = ""
                try:
                    if not expected_ident or not p_expected:
                        src_note = "；源文件身份亦无法确认"
                    elif _is_link_or_junction(str(path)):
                        src_note = "；源文件亦被替换为链接"
                    elif _dir_identity(parent_dir_path) != p_expected:
                        src_note = "；源文件所在目录亦发生变化"
                    else:
                        sst = os.stat(str(path), follow_symlinks=False)
                        sident = _file_identity(sst)
                        if sident is None or sident != expected_ident:
                            src_note = "；源文件亦已发生变化"
                        elif self._sha256_file(str(path)) != entry.get("sha256"):
                            src_note = "；源文件内容亦已变化"
                except OSError:
                    src_note = "；源文件亦无法访问或已不存在"
                return "target_invalid", target_error + src_note
            # ---- 源文件校验与句柄删除 ----
            if not expected_ident or not p_expected:
                return "unverified", "无法确认源文件身份"
            if _is_link_or_junction(str(path)):
                return "changed", "源文件已被替换为链接或重解析点"
            p_now = _dir_identity(parent_dir_path)
            if p_now is None or p_now != p_expected:
                return "changed", "源文件所在目录已发生变化"
            fd, why = _open_locked_source(path)
            if fd is None:
                if why == "missing":
                    return "changed", "源文件已不存在或被其他程序移动"
                if why == "busy":
                    return "unverified", "无法锁定源文件（可能被占用或权限不足）"
                return "unverified", f"无法打开源文件（{why}）"
            try:
                try:
                    st = os.fstat(fd)
                except OSError as exc:
                    return "unverified", f"无法读取源文件信息（{exc}）"
                ident = _file_identity(st)
                if ident is None:
                    return "unverified", "无法确认源文件身份"
                if ident != expected_ident:
                    return "changed", "源文件在移动过程中发生变化或被替换"
                try:
                    sha = _hash_fd(fd)
                except OSError as exc:
                    return "unverified", f"无法校验源文件内容（{exc}）"
                if sha != entry.get("sha256"):
                    return "changed", "源文件内容在移动过程中发生变化"
                p_now2 = _dir_identity(parent_dir_path)
                if p_now2 is None or p_now2 != p_expected:
                    return "changed", "源文件所在目录已发生变化"
                if os.name == "nt":
                    ok, msg = _mark_delete_fd(fd)
                    if not ok:
                        return "failed", msg or "无法删除源文件"
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    fd = None
                    if os.path.exists(str(path)):
                        return "failed", "源文件未能移除"
                    return "deleted", ""
                try:
                    os.unlink(str(path))
                except FileNotFoundError:
                    return "changed", "源文件已不存在"
                except OSError as exc:
                    return "failed", f"无法删除源文件（{exc}）"
                return "deleted", ""
            finally:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
        finally:
            if target_fd is not None:
                try:
                    os.close(target_fd)
                except OSError:
                    pass

    def _check_target_root(self, dest: Path, expected_identity) -> tuple[bool, str]:
        """T09 R3: 文件夹跨盘移动删除源前校验目标文件夹仍有效（测试可替换以模拟目录不可访问）。"""
        if _is_link_or_junction(str(dest)):
            return False, "目标目录为链接或重解析点"
        try:
            st = os.stat(str(dest), follow_symlinks=False)
        except FileNotFoundError:
            return False, "目标目录不存在或已被移动/重命名"
        except PermissionError:
            return False, "目标目录无法访问（权限不足）"
        except OSError as exc:
            return False, f"目标目录无法访问（{exc}）"
        if not statmod.S_ISDIR(st.st_mode):
            return False, "目标目录类型异常"
        now = _dir_identity(dest)
        if expected_identity is None or now is None or now != expected_identity:
            return False, "目标目录身份发生变化或被替换"
        return True, ""

    def _remove_index_item(self, item_id: str) -> tuple[bool, str]:
        """移除单条失效索引记录（原子保存；失败恢复内存列表并返回原因）。"""
        with self._lock:
            old = list(self._items)
            new = [i for i in self._items if i.get("id") != item_id]
            if len(new) == len(old):
                return True, ""
            self._items = new
            try:
                self._save_locked()
            except Exception as exc:  # noqa: BLE001
                self._items = old
                return False, str(exc)
        return True, ""

    def _reconcile_target_item(self, item: dict, target_path: Path | None, is_dir: bool) -> tuple[bool, str]:
        """目标副本失效后核对索引与实际文件：目标缺失/类型异常/链接 → 清理失效索引记录；
        目标仍为对应类型对象（仅内容/身份变化）→ 保留索引记录（与实际文件一致）。返回 (记录是否保留, 说明)。"""
        if target_path is None:
            return True, ""
        try:
            if _is_link_or_junction(str(target_path)):
                ok, msg = self._remove_index_item(item["id"])
                return False, "目标为链接/重解析点，已清理失效索引记录" + ("" if ok else f"（索引保存失败：{msg}）")
            st = os.lstat(str(target_path))
        except FileNotFoundError:
            ok, msg = self._remove_index_item(item["id"])
            return False, "目标副本已不存在，已清理失效索引记录" + ("" if ok else f"（索引保存失败：{msg}）")
        except OSError as exc:
            return True, f"目标副本无法确认（{exc}），索引记录暂保留"
        if is_dir:
            if not statmod.S_ISDIR(st.st_mode):
                ok, msg = self._remove_index_item(item["id"])
                return False, "目标类型异常，已清理失效索引记录" + ("" if ok else f"（索引保存失败：{msg}）")
        else:
            if not statmod.S_ISREG(st.st_mode):
                ok, msg = self._remove_index_item(item["id"])
                return False, "目标类型异常，已清理失效索引记录" + ("" if ok else f"（索引保存失败：{msg}）")
        return True, ""

    def _remove_copied_folder_source(self, src: Path, manifest: dict, item: dict,
                                     dest_root: Path | None = None) -> tuple[str, str, dict]:
        """文件夹跨盘移动清理：先校验目标目录/目标副本有效，仅移除清单内仍一致的文件；目录由深到浅仅在为空时移除。"""
        info = {"removed_files": 0, "kept_files": 0, "removed_dirs": 0, "kept_dirs": 0,
                "source_removed": False, "changed": False, "target_invalid": 0, "reasons": []}
        name = str(item.get("name") or "")
        if self.get(item.get("id", "")) is None:
            return "target_invalid", f"中转站索引未确认，已保留源目录：{name}", info
        if dest_root is not None:
            ok_t, tmsg = self._check_target_root(Path(dest_root), manifest.get("target_root_identity"))
            if not ok_t:
                info["target_invalid"] = max(1, len(manifest.get("files", [])))
                info["reasons"].append(tmsg)
                return "target_invalid", f"目标副本校验失败，已保留源目录：{name}（{tmsg}）", info
        root_expected = manifest.get("root_identity")
        if _is_link_or_junction(str(src)):
            info["changed"] = True
            return "source_changed", f"源目录已被替换为链接或重解析点，已保留原目录与副本：{name}", info
        try:
            st_root = os.stat(str(src), follow_symlinks=False)
        except FileNotFoundError:
            info["changed"] = True
            return "source_changed", f"源目录已不存在或被其他程序移动，未执行清理：{name}", info
        except OSError as exc:
            return "copied_source_kept", f"无法确认源目录状态，已保留源目录：{name}（{exc}）", info
        root_now = _dir_identity(src)
        if root_expected is None or root_now is None or root_now != root_expected:
            info["changed"] = True
            return "source_changed", f"源目录身份已发生变化，未执行清理：{name}", info
        changed = False
        for entry in manifest.get("files", []):
            rel = str(entry.get("rel") or "")
            fp = src / rel
            entry_call = dict(entry)
            if dest_root is not None:
                entry_call["_target_abs"] = str(Path(dest_root) / rel)
            outcome, msg = self._delete_verified_source_file(fp, entry_call, fp.parent)
            if outcome == "deleted":
                info["removed_files"] += 1
            elif outcome == "target_invalid":
                info["target_invalid"] += 1
                info["reasons"].append(f"{rel}：{msg}")
            elif outcome == "changed":
                changed = True
                info["reasons"].append(f"{rel}：{msg}")
            else:
                info["reasons"].append(f"{rel}：{msg}")
        # 记录清理后源目录实际剩余内容（新增/保留）
        def _remaining():
            try:
                rd, rf, _sz = self._scan_folder(src)
                return rd, rf, ""
            except Exception as exc:  # noqa: BLE001
                return [], [], str(exc)
        # 目录由深到浅，仅在为空时移除（清单内原始目录）
        dir_rels = sorted(list(manifest.get("dirs", [])),
                          key=lambda r: (r.count(os.sep) + r.count("/"), len(r)), reverse=True)
        for rel in dir_rels:
            dp = src / rel
            did = manifest.get("dir_ids", {}).get(rel)
            try:
                if _is_link_or_junction(str(dp)):
                    changed = True
                    info["reasons"].append(f"{rel}：目录被替换为链接，已保留")
                    continue
                now_id = _dir_identity(dp)
                if did is None or now_id is None or now_id != did:
                    changed = True
                    info["reasons"].append(f"{rel}：目录身份发生变化，已保留")
                    continue
                os.rmdir(str(dp))
                info["removed_dirs"] += 1
            except FileNotFoundError:
                continue
            except OSError:
                info["kept_dirs"] += 1
        # 源根目录仅在为空时移除
        try:
            if _is_link_or_junction(str(src)):
                changed = True
                info["reasons"].append("源目录被替换为链接，已保留")
            else:
                root_now2 = _dir_identity(src)
                if root_expected is None or root_now2 is None or root_now2 != root_expected:
                    changed = True
                    info["reasons"].append("源目录身份发生变化，已保留")
                else:
                    os.rmdir(str(src))
                    info["source_removed"] = True
        except FileNotFoundError:
            info["source_removed"] = True
        except OSError:
            pass
        remaining_dirs, remaining_files, scan_err = ([], [], "") if info["source_removed"] else _remaining()
        if scan_err:
            changed = True
            info["reasons"].append(f"源目录状态无法完整确认：{scan_err}")
        info["changed"] = changed
        info["kept_files"] = len(remaining_files)
        info["kept_dirs"] = len(remaining_dirs)
        manifest_files = {str(e.get("rel") or "").replace("/", os.sep) for e in manifest.get("files", [])}
        manifest_dirs = set(manifest.get("dirs", []))
        new_entries = []
        for rel, _sz in remaining_files:
            if rel not in manifest_files:
                new_entries.append(rel)
        for rel in remaining_dirs:
            if rel not in manifest_dirs:
                new_entries.append(rel + os.sep)
        if new_entries:
            changed = True
            info["changed"] = True
            info["reasons"].append("源目录存在新增或未进入复制清单的内容： " + "、".join(new_entries[:3]))
        total_manifest = len(manifest.get("files", []))
        if (info["source_removed"] and info["removed_files"] == total_manifest and not changed
                and info["kept_files"] == 0 and info["target_invalid"] == 0):
            return "moved", "", info
        reasons_txt = _safe_text("；".join(info["reasons"][:2]), 90) if info["reasons"] else ""
        if info["removed_files"] == 0 and not info["source_removed"]:
            if info["target_invalid"] > 0:
                msg = f"目标副本校验失败，已保留源目录：{name}" + (f"（{reasons_txt}）" if reasons_txt else "")
                if changed:
                    msg += "；源目录亦发生变化"
                return "target_invalid", msg, info
            if changed:
                msg = f"源文件发生变化，已保留原目录与副本：{name}" + (f"（{reasons_txt}）" if reasons_txt else "")
                return "source_changed", msg, info
            kept_txt = f"保留 {info['kept_files']} 个文件" + (f"、{info['kept_dirs']} 个目录" if info["kept_dirs"] else "")
            msg = f"文件已复制，原目录未能移除：{name}（源目录完整保留，{kept_txt}）" + (f"；{reasons_txt}" if reasons_txt else "")
            return "copied_source_kept", msg, info
        extra = ""
        if reasons_txt:
            extra = f"；{reasons_txt}"
        kept_txt = f"保留 {info['kept_files']} 个文件" + (f"、{info['kept_dirs']} 个目录" if info["kept_dirs"] else "")
        msg = (f"文件夹已复制，源目录部分保留：{name}（已移除 {info['removed_files']} 个文件，{kept_txt}{extra}）")
        return "copied_source_partial", msg, info

    def _commit_item(self, item: dict) -> tuple[bool, str]:
        """T09: 单个条目写入索引；失败仅撤回本条内存记录，不触碰其他已存在条目。"""
        with self._lock:
            self._items.insert(0, dict(item))
            try:
                self._save_locked()
            except Exception as exc:  # noqa: BLE001
                self._items = [i for i in self._items if i.get("id") != item.get("id")]
                return False, str(exc)
        return True, ""

    # ---------------- add ----------------
    def add_text(self, text: str, kind: str | None = None) -> dict | None:
        text = (text or "").strip()
        if not text:
            return None
        if len(text) > TEXT_MAX:
            text = text[:TEXT_MAX]
        if kind not in ("text", "link"):
            kind = "link" if _is_link(text) else "text"
        with self._lock:
            it = {
                "id": self._new_id(), "kind": kind,
                "name": text if kind == "link" else text[:80].replace("\n", " "),
                "text": text, "file": "", "size": len(text.encode("utf-8")), "added_at": time.time(),
            }
            self._items.insert(0, it)
            try:
                self._save_locked()
            except Exception:
                self._items = [i for i in self._items if i.get("id") != it["id"]]
                raise
        self._changed()
        return it

    def add_image(self, img: QtGui.QImage, name: str | None = None) -> dict:
        if img is None or img.isNull():
            raise ValueError("图片为空")
        with self._op_lock:
            if _bg.data_cancel_requested():
                raise _bg.DataTaskCancelled("程序正在退出，已安全取消图片暂存")
            if not self._has_space(max(1, img.sizeInBytes())):
                raise ValueError(f"磁盘剩余空间不足（需保留 {min_free_gb():g}GB）")
            self.dir.mkdir(parents=True, exist_ok=True)
            iid = self._new_id()
            base = _safe_name(name or f"剪贴板图片_{time.strftime('%H%M%S')}.png")
            if not os.path.splitext(base)[1]:
                base += ".png"
            unique = self._unique_name(base, False)
            fn = f"{iid}_{unique}"
            dest = self.dir / fn
            tmp = self.dir / (fn + ".tmp.png")
            try:
                if not img.save(str(tmp), "PNG"):
                    raise OSError("保存图片失败")
                if dest.exists():
                    raise FileExistsError("目标文件已存在")
                os.replace(str(tmp), str(dest))
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            it = {
                "id": iid, "kind": "image", "name": unique, "text": "", "file": fn,
                "size": dest.stat().st_size, "added_at": time.time(),
            }
            ok, msg = self._commit_item(it)
            if not ok:
                self._discard_created(dest, False)
                raise OSError(f"中转站索引写入失败：{msg}")
        self._changed()
        return it

    def add_paths(self, paths, move: bool = False) -> dict:
        """T09: 统一文件/文件夹加入中转站（复制 or 移动）入口；每项独立记录结果。"""
        move = bool(move)
        raw_list = [str(p) for p in (paths or []) if str(p or "").strip()]
        added: list[dict] = []
        errors: list[str] = []
        warnings: list[str] = []
        skipped: list[str] = []
        results: list[dict] = []
        copied = moved = copied_only = failed = skipped_n = 0
        copied_kept = copied_partial = source_changed = 0
        copy_failed_n = index_failed_n = restore_failed_n = target_invalid_n = 0
        action = "move" if move else "copy"
        with self._op_lock:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                msg = f"无法创建中转站目录：{exc}"
                for raw in raw_list:
                    results.append({"source": raw, "status": "failed", "code": "copy_failed", "message": msg})
                    errors.append(msg)
                failed = len(raw_list) or 1
                result = {"added": added, "errors": errors, "warnings": warnings, "skipped": skipped,
                          "copied": 0, "moved": 0, "copied_only": 0, "failed": failed,
                          "skipped_count": 0, "action": action, "results": results,
                          "copied_source_kept": 0, "copied_source_partial": 0, "source_changed": 0,
                          "copy_failed": failed, "index_failed": 0, "restore_failed": 0}
                self.last_result = result
                return result
            station_key = _norm_key(self.dir)
            entries = []
            first_by_key = {}
            for raw in raw_list:
                key = _norm_key(raw)
                if key in first_by_key:
                    entries.append({"raw": raw, "path": Path(raw), "key": key, "pre": "重复路径已跳过"})
                else:
                    first_by_key[key] = raw
                    entries.append({"raw": raw, "path": Path(raw), "key": key, "pre": None})
            unique_keys = list(first_by_key.keys())
            for e in entries:
                if e["pre"]:
                    continue
                k = e["key"]
                if k == station_key:
                    e["pre"] = "不能将中转站目录加入中转站，已跳过"
                elif station_key.startswith(k + os.sep):
                    e["pre"] = "不能将包含中转站目录的上级目录加入中转站，已跳过"
                elif k.startswith(station_key + os.sep):
                    e["pre"] = "文件已位于中转站目录中，已跳过"
            for e in entries:
                if e["pre"]:
                    continue
                for k in unique_keys:
                    if k != e["key"] and e["key"].startswith(k + os.sep):
                        e["pre"] = "已包含在同批拖入的文件夹中，已跳过"
                        break
            abort_msg = ""
            for e in entries:
                raw = str(e["raw"])
                base = os.path.basename(raw.rstrip("\\/")) or raw
                if e["pre"]:
                    skipped_n += 1
                    msg = f"{base}：{e['pre']}"
                    skipped.append(msg)
                    results.append({"source": raw, "status": "skipped", "message": msg})
                    continue
                if not abort_msg and _bg.data_cancel_requested():
                    abort_msg = "程序正在退出，已安全取消后续项目"
                if abort_msg:
                    skipped_n += 1
                    msg = f"{base}：{abort_msg}"
                    skipped.append(msg)
                    results.append({"source": raw, "status": "skipped", "message": msg})
                    continue
                r = self._import_one(e["path"], raw, move, station_key)
                results.append(r)
                st = r.get("status")
                code = str(r.get("code") or "")
                if st in ("copied", "moved", "copied_source_kept", "copied_source_partial", "source_changed",
                          "target_invalid"):
                    if r.get("item"):
                        added.append(r["item"])
                    if st == "copied":
                        copied += 1
                    elif st == "moved":
                        moved += 1
                    elif st == "target_invalid":
                        target_invalid_n += 1
                        warnings.append(r.get("message") or f"{base}：目标副本校验失败，已保留源文件")
                    elif st == "copied_source_kept":
                        copied_kept += 1
                        if r.get("item"):
                            copied_only += 1
                        warnings.append(r.get("message") or f"{base}：文件已复制，原文件未能移除")
                    elif st == "copied_source_partial":
                        copied_partial += 1
                        if r.get("item"):
                            copied_only += 1
                        warnings.append(r.get("message") or f"{base}：文件夹已复制，源目录部分保留")
                    else:
                        source_changed += 1
                        if r.get("item"):
                            copied_only += 1
                        warnings.append(r.get("message") or f"{base}：源文件发生变化")
                elif st == "skipped":
                    skipped_n += 1
                    skipped.append(r.get("message") or base)
                else:
                    failed += 1
                    errors.append(r.get("message") or f"加入失败：{base}")
                    if code == "index_failed":
                        index_failed_n += 1
                    elif code == "restore_failed":
                        restore_failed_n += 1
                    else:
                        copy_failed_n += 1
                    if r.get("abort"):
                        abort_msg = r.get("abort_message") or "中转站索引写入失败，已停止处理"
            result = {"added": added, "errors": errors, "warnings": warnings, "skipped": skipped,
                      "copied": copied, "moved": moved, "copied_only": copied_only,
                      "failed": failed, "skipped_count": skipped_n, "action": action, "results": results,
                      "copied_source_kept": copied_kept, "copied_source_partial": copied_partial,
                      "source_changed": source_changed, "copy_failed": copy_failed_n,
                      "index_failed": index_failed_n, "restore_failed": restore_failed_n,
                      "target_invalid": target_invalid_n}
            self.last_result = result
        if added:
            self._changed()
        return result

    def _import_one(self, p: Path, raw: str, move: bool, station_key: str) -> dict:
        name0 = p.name or raw

        def failed(msg: str, abort: bool = False, code: str = "copy_failed") -> dict:
            d = {"source": raw, "status": "failed", "code": code, "message": msg}
            if abort:
                d["abort"] = True
                d["abort_message"] = msg
            return d

        def skipped(msg: str) -> dict:
            return {"source": raw, "status": "skipped", "message": msg}

        try:
            exists = p.exists()
        except OSError as exc:
            return failed(f"无法访问：{name0}（{exc}）")
        if not exists and not _is_link_or_junction(str(p)):
            return failed(f"文件不存在：{name0}")
        pk = _norm_key(str(p))
        if pk == station_key:
            return skipped(f"不能将中转站目录加入中转站，已跳过：{name0}")
        if station_key.startswith(pk + os.sep):
            return skipped(f"不能将包含中转站目录的上级目录加入中转站，已跳过：{name0}")
        if pk.startswith(station_key + os.sep):
            return skipped(f"文件已位于中转站目录中，已跳过：{name0}")
        if _is_link_or_junction(str(p)):
            return skipped(f"不支持符号链接或目录联接，已跳过：{name0}")
        try:
            is_dir = p.is_dir()
            is_file = p.is_file()
        except OSError as exc:
            return failed(f"无法访问：{name0}（{exc}）")
        if not is_dir and not is_file:
            return failed(f"不是普通文件或文件夹：{name0}")
        scan = None
        total = 0
        if is_file:
            try:
                total = int(p.stat().st_size)
            except OSError as exc:
                return failed(f"无法读取文件信息：{name0}（{exc}）")
            if total >= MAX_FILE_BYTES:
                return failed(f"{name0} 达到 2GB 上限，暂不支持")
        else:
            try:
                scan = self._scan_folder(p)
            except Exception as exc:  # noqa: BLE001
                return failed(f"文件夹无法安全处理：{name0}（{exc}）")
            total = int(scan[2])
            if total >= MAX_FILE_BYTES:
                return failed(f"文件夹 {name0} 总大小达到 2GB 上限，暂不支持")
        same_vol = self._same_volume(str(p)) if move else False
        need_space = (not move) or (move and not same_vol)
        if need_space and not self._has_space(total):
            return failed(f"磁盘剩余空间不足（需保留 {min_free_gb():g}GB）：{name0}")
        unique = self._unique_name(name0, is_dir)
        iid = self._new_id()
        fn = f"{iid}_{unique}"
        dest = self.dir / fn
        if dest.exists():
            return failed(f"目标已存在，未覆盖：{name0}")
        kind = "folder" if is_dir else ("image" if p.suffix.lower() in IMAGE_EXTS else "file")
        item = {"id": iid, "kind": kind, "name": unique, "text": "", "file": fn,
                "size": int(total), "added_at": time.time()}
        if move and same_vol:
            return self._move_same_volume(p, raw, dest, item, is_dir, total, name0)
        # 复制 / 跨盘移动：先完整复制到本次临时文件或目录并校验，再原子改名
        manifest = None
        try:
            if is_dir:
                manifest = self._copy_dir_verified(p, dest, scan)
            else:
                manifest = self._copy_file_with_manifest(p, dest, total)
        except _SourceChangedError as exc:
            if move:
                return {"source": raw, "status": "source_changed", "item": None,
                        "message": f"源文件发生变化，未移动并已保留原文件：{name0}（{exc}）"}
            return failed(f"复制失败：{name0}（{exc}）")
        except Exception as exc:  # noqa: BLE001
            return failed(f"复制失败：{name0}（{exc}）")
        ok, msg = self._commit_item(item)
        if not ok:
            self._discard_created(dest, is_dir)
            return failed(f"中转站索引写入失败，已撤销并保留原文件：{name0}（{msg}）", abort=True, code="index_failed")
        if not move:
            return {"source": raw, "status": "copied", "item": item, "message": ""}
        # 跨盘移动：目标已完整校验并写入索引，按复制清单校验后安全删除源
        if is_dir:
            status, message, info = self._remove_copied_folder_source(p, manifest or {}, item, dest)
            if status == "moved":
                return {"source": raw, "status": "moved", "item": item, "message": ""}
            if status == "target_invalid":
                kept_rec, rec_msg = self._reconcile_target_item(item, dest, True)
                if rec_msg:
                    message += f"；{rec_msg}"
                out = {"source": raw, "status": "target_invalid", "message": message}
                if kept_rec:
                    out["item"] = item
                out.update(info)
                return out
            out = {"source": raw, "status": status, "item": item, "message": message}
            out.update(info)
            return out
        entry_call = dict(manifest or {})
        entry_call["_target_abs"] = str(dest)
        outcome, del_msg = self._delete_verified_source_file(p, entry_call, p.parent)
        if outcome == "deleted":
            return {"source": raw, "status": "moved", "item": item, "message": ""}
        if outcome == "target_invalid":
            kept_rec, rec_msg = self._reconcile_target_item(item, dest, False)
            msg = f"目标副本校验失败，已保留源文件：{name0}（{del_msg}）" + (f"；{rec_msg}" if rec_msg else "")
            out = {"source": raw, "status": "target_invalid", "message": msg}
            if kept_rec:
                out["item"] = item
            return out
        if outcome == "changed":
            return {"source": raw, "status": "source_changed", "item": item,
                    "message": f"源文件发生变化，已保留原文件与副本：{name0}（{del_msg}）"}
        if outcome == "unverified":
            return {"source": raw, "status": "copied_source_kept", "item": item,
                    "message": f"无法确认源文件身份，已保留原文件：{name0}（{del_msg}）"}
        msg = f"文件已复制，原文件未能移除：{name0}" + (f"（{del_msg}）" if del_msg else "")
        return {"source": raw, "status": "copied_source_kept", "item": item, "message": msg}

    def _move_same_volume(self, src: Path, raw: str, dest: Path, item: dict,
                          is_dir: bool, total: int, name0: str) -> dict:
        try:
            os.rename(str(src), str(dest))
        except OSError as exc:
            return {"source": raw, "status": "failed", "code": "copy_failed",
                    "message": f"移动失败：{name0}（{exc}）"}
        ok_verify = self._verify_same_volume_dest(src, dest, is_dir, total)
        if not ok_verify:
            restored = self._restore_same_volume(dest, src, is_dir)
            if restored:
                return {"source": raw, "status": "failed", "code": "copy_failed",
                        "message": f"移动后目标完整性校验失败，已恢复原文件：{name0}"}
            return {"source": raw, "status": "failed", "code": "restore_failed",
                    "message": f"移动后目标完整性校验失败，文件位于中转站目录：{dest}，原位置未能恢复：{name0}",
                    "abort": True, "abort_message": "移动校验失败后无法恢复原位置，已停止处理"}
        ok, msg = self._commit_item(item)
        if not ok:
            restored = self._restore_same_volume(dest, src, is_dir)
            if restored:
                return {"source": raw, "status": "failed", "code": "index_failed",
                        "message": f"中转站索引写入失败，已恢复原文件：{name0}（{msg}）",
                        "abort": True, "abort_message": "中转站索引写入失败，已停止处理"}
            return {"source": raw, "status": "failed", "code": "restore_failed",
                    "message": f"中转站索引写入失败，文件已暂存至中转站目录：{dest}，原位置未能恢复：{name0}",
                    "abort": True, "abort_message": "中转站索引写入失败，已停止处理"}
        return {"source": raw, "status": "moved", "item": item, "message": ""}

    def add_clipboard_item(self, item: dict):
        """剪贴板 → 中转站：接收 ClipboardService 的历史条目。"""
        kind = (item or {}).get("kind")
        if kind == "text":
            return self.add_text(item.get("text", ""))
        if kind == "image" and item.get("image_path"):
            p = Path(item["image_path"])
            if p.is_file():
                return self.add_paths([str(p)], move=False)
        return None

    # ---------------- remove / clear ----------------
    def remove(self, ids) -> int:
        """移除条目：受管路径/类型/链接校验通过才删除；删除失败保留索引记录并记录 last_remove_result。"""
        ids = {str(i) for i in (ids or [])}
        removed_items: list[dict] = []
        failed: list[dict] = []
        with self._lock:
            targets = [it for it in self._items if it["id"] in ids]
            for it in targets:
                kind = str(it.get("kind") or "")
                if kind in ("text", "link"):
                    removed_items.append(it)
                    continue
                p, err = self._managed_item_path(it)
                if p is None:
                    failed.append({"id": it["id"], "name": it.get("name", ""),
                                   "reason": self._managed_reason(err)})
                    continue
                try:
                    st = os.lstat(str(p))
                except FileNotFoundError:
                    # 目标已不存在：路径与归属已通过校验，可安全清理索引记录（重试恢复路径）
                    removed_items.append(it)
                    continue
                except OSError as exc:
                    failed.append({"id": it["id"], "name": it.get("name", ""),
                                   "reason": f"无法读取对象状态：{exc}"})
                    continue
                if _is_link_or_junction(str(p)):
                    failed.append({"id": it["id"], "name": it.get("name", ""),
                                   "reason": self._managed_reason("link_or_junction")})
                    continue
                if os.name == "nt" and (int(getattr(st, "st_file_attributes", 0) or 0) & _FILE_ATTRIBUTE_REPARSE_POINT):
                    failed.append({"id": it["id"], "name": it.get("name", ""),
                                   "reason": self._managed_reason("reparse_point")})
                    continue
                if kind == "folder":
                    if not statmod.S_ISDIR(st.st_mode):
                        failed.append({"id": it["id"], "name": it.get("name", ""),
                                       "reason": self._managed_reason("type_mismatch") + "（应为文件夹）"})
                        continue
                    ok, msg = self._safe_delete_tree(p, st)
                elif kind in ("file", "image"):
                    if not statmod.S_ISREG(st.st_mode):
                        failed.append({"id": it["id"], "name": it.get("name", ""),
                                       "reason": self._managed_reason("type_mismatch") + "（应为文件）"})
                        continue
                    try:
                        cst = os.lstat(str(p))
                        if (cst.st_dev, cst.st_ino) != (st.st_dev, st.st_ino):
                            ok, msg = False, "对象已被替换"
                        else:
                            os.remove(str(p))
                            ok, msg = True, ""
                    except FileNotFoundError:
                        ok, msg = True, ""
                    except OSError as exc:
                        ok, msg = False, f"删除失败：{exc}"
                else:
                    failed.append({"id": it["id"], "name": it.get("name", ""), "reason": "未知条目类型"})
                    continue
                if ok:
                    removed_items.append(it)
                else:
                    failed.append({"id": it["id"], "name": it.get("name", ""), "reason": msg})
            if not removed_items and not failed:
                self.last_remove_result = {"removed": [], "failed": [], "index_saved": True, "index_error": ""}
                return 0
            removed_ids = {it["id"] for it in removed_items}
            removed_list = [it["id"] for it in removed_items]
            old_items = list(self._items)
            new_items = [it for it in self._items if it["id"] not in removed_ids]
            index_ok = True
            index_msg = ""
            if removed_items:
                self._items = new_items
                try:
                    self._save_locked()
                except Exception as exc:  # noqa: BLE001
                    index_ok = False
                    index_msg = str(exc)
                    self._items = old_items
            self.last_remove_result = {"removed": removed_list, "failed": failed,
                                       "index_saved": index_ok, "index_error": index_msg}
        if removed_items and index_ok:
            self._changed()
        return len(removed_items) if index_ok else 0

    def clear(self, ids=None) -> int:
        """ids=None 清空全部；否则只删除指定 id。"""
        if ids is not None:
            return self.remove(ids)
        with self._lock:
            all_items = list(self._items)
        return self.remove([i["id"] for i in all_items]) if all_items else 0
