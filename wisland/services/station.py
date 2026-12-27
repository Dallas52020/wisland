# -*- coding: utf-8 -*-
"""文件中转站：文件 / 文件夹 / 图片 / 文本 / 链接的本地暂存与持久化。

存储：
- 文件/文件夹副本：DATA_DIR/staging/<id>_<唯一名>
- 索引：DATA_DIR/station.json
规则（T09 统一文件操作）：
- 单文件 < 2GB；文件夹总大小 < 2GB（含多级子目录、空目录、空文件）；
- 不设固定总量上限，写入前检查磁盘剩余空间（默认保留 1GB 安全余量）；
- 复制：先写入中转站临时文件/目录并校验（大小 + SHA-256 回读），再原子改名；不覆盖已有文件；
- 移动：同盘优先原子 rename；跨盘先完整复制校验并写入索引，再删除源文件；源删除失败保留副本并提示“文件已复制，原文件未能移除”；
- 同名自动重命名：设计稿.psd / 设计稿 (1).psd / 设计稿 (2).psd（文件夹同名同理）；
- 不做自动清理；删除/清空只删除中转站目录内由索引记录的条目。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from PySide6 import QtCore, QtGui

from ..core.config import DATA_DIR, cfg

STATION_DIR = DATA_DIR / "staging"
STORE_PATH = DATA_DIR / "station.json"
MAX_FILE_BYTES = 2 * 1024 ** 3          # STATION_MAX_FILE: 单文件上限 2GB（< 2GB 支持）
TEXT_MAX = 200_000
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico", ".svg"}
_LINK_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
CHUNK = 1024 * 1024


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
    except OSError:
        return False
    return False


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
        self._load()

    # ---------------- persistence ----------------
    def _load(self):
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self._items = []
            return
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
                if kind in ("file", "image"):
                    if not it["file"] or not (self.dir / it["file"]).is_file():
                        continue
                elif kind == "folder":
                    if not it["file"] or not (self.dir / it["file"]).is_dir():
                        continue
                elif not it["text"]:
                    continue
                items.append(it)
            except Exception:  # noqa: BLE001
                continue
        self._items = items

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
        """分块复制到本次操作临时文件并 flush/fsync；返回源大小与源 SHA-256。"""
        h = hashlib.sha256()
        copied = 0
        with open(src, "rb") as fr, open(tmp_path, "wb") as fw:
            while True:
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

    def _copy_file_verified_to(self, src: Path, dest: Path, size: int):
        """复制单个文件到中转站：临时文件校验通过后原子改名；失败清理临时文件，源文件不动。"""
        tmp = self.dir / f".tmp_{uuid.uuid4().hex}"
        try:
            copied, sha = self._copy_file_to_tmp(str(src), str(tmp))
            if int(copied) != int(size):
                raise OSError("复制大小不一致")
            if not self._verify_copy(str(src), str(tmp), int(size), sha):
                raise OSError("文件内容校验失败")
            try:
                shutil.copystat(str(src), str(tmp))
            except OSError:
                pass
            if dest.exists():
                raise FileExistsError("目标文件已存在")
            os.rename(str(tmp), str(dest))
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def _copy_dir_verified(self, src: Path, dest: Path, scan):
        """复制文件夹（含空目录/多级子目录）：全部文件校验通过后原子改名整个临时目录。"""
        dirs, files, total = scan
        tmp = self.dir / f".tmpdir_{uuid.uuid4().hex}"
        try:
            tmp.mkdir(parents=False, exist_ok=False)
            for rel in dirs:
                (tmp / rel).mkdir(parents=True, exist_ok=True)
            for rel, fsize in files:
                srcf = src / rel
                dstf = tmp / rel
                dstf.parent.mkdir(parents=True, exist_ok=True)
                copied, sha = self._copy_file_to_tmp(str(srcf), str(dstf))
                if int(copied) != int(fsize):
                    raise OSError(f"复制大小不一致：{rel}")
                if not self._verify_copy(str(srcf), str(dstf), int(fsize), sha):
                    raise OSError(f"文件内容校验失败：{rel}")
                try:
                    shutil.copystat(str(srcf), str(dstf))
                except OSError:
                    pass
            try:
                shutil.copystat(str(src), str(tmp))
            except OSError:
                pass
            if dest.exists():
                raise FileExistsError("目标文件夹已存在")
            os.rename(str(tmp), str(dest))
        finally:
            try:
                if tmp.exists():
                    shutil.rmtree(tmp, ignore_errors=True)
            except OSError:
                pass

    def _discard_created(self, dest: Path, is_dir: bool):
        """仅清理本次操作在中转站目录内创建的目标（索引保存失败回滚用）。"""
        try:
            if Path(dest).parent != self.dir:
                return
            if is_dir:
                if dest.is_dir() and not _is_link_or_junction(str(dest)):
                    shutil.rmtree(dest, ignore_errors=True)
            else:
                if dest.is_file() and not _is_link_or_junction(str(dest)):
                    dest.unlink()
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

    @staticmethod
    def _remove_source(src: Path, is_dir: bool) -> tuple[bool, str]:
        """移动完成后删除源（不使用强制删除；失败返回原因）。"""
        try:
            if is_dir:
                shutil.rmtree(str(src))
            else:
                os.remove(str(src))
            return True, ""
        except FileNotFoundError:
            return True, ""
        except OSError as exc:
            return False, str(exc)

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
        """T09: 统一文件/文件夹加入中转站（复制 or 移动）入口；每项独立记录结果。

        返回 {'added','errors','warnings','skipped','copied','moved','copied_only','failed',
              'skipped_count','action','results'}；results 每项含 source/status/message。
        """
        move = bool(move)
        raw_list = [str(p) for p in (paths or []) if str(p or "").strip()]
        added: list[dict] = []
        errors: list[str] = []
        warnings: list[str] = []
        skipped: list[str] = []
        results: list[dict] = []
        copied = moved = copied_only = failed = skipped_n = 0
        action = "move" if move else "copy"
        with self._op_lock:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                msg = f"无法创建中转站目录：{exc}"
                for raw in raw_list:
                    results.append({"source": raw, "status": "failed", "message": msg})
                    errors.append(msg)
                failed = len(raw_list) or 1
                result = {"added": added, "errors": errors, "warnings": warnings, "skipped": skipped,
                          "copied": 0, "moved": 0, "copied_only": 0, "failed": failed,
                          "skipped_count": 0, "action": action, "results": results}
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
                if abort_msg:
                    skipped_n += 1
                    msg = f"{base}：{abort_msg}"
                    skipped.append(msg)
                    results.append({"source": raw, "status": "skipped", "message": msg})
                    continue
                r = self._import_one(e["path"], raw, move, station_key)
                results.append(r)
                st = r.get("status")
                if st in ("copied", "moved", "copied_source_kept") and r.get("item"):
                    added.append(r["item"])
                    if st == "copied":
                        copied += 1
                    elif st == "moved":
                        moved += 1
                    else:
                        copied_only += 1
                        warnings.append(r.get("message") or f"{base}：文件已复制，原文件未能移除")
                elif st == "skipped":
                    skipped_n += 1
                    skipped.append(r.get("message") or base)
                else:
                    failed += 1
                    errors.append(r.get("message") or f"加入失败：{base}")
                    if r.get("abort"):
                        abort_msg = r.get("abort_message") or "中转站索引写入失败，已停止处理"
            result = {"added": added, "errors": errors, "warnings": warnings, "skipped": skipped,
                      "copied": copied, "moved": moved, "copied_only": copied_only,
                      "failed": failed, "skipped_count": skipped_n, "action": action, "results": results}
            self.last_result = result
        if added:
            self._changed()
        return result

    def _import_one(self, p: Path, raw: str, move: bool, station_key: str) -> dict:
        name0 = p.name or raw

        def failed(msg: str, abort: bool = False) -> dict:
            d = {"source": raw, "status": "failed", "message": msg}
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
        try:
            if is_dir:
                self._copy_dir_verified(p, dest, scan)
            else:
                self._copy_file_verified_to(p, dest, total)
        except Exception as exc:  # noqa: BLE001
            return failed(f"复制失败：{name0}（{exc}）")
        ok, msg = self._commit_item(item)
        if not ok:
            self._discard_created(dest, is_dir)
            return failed(f"中转站索引写入失败，已撤销并保留原文件：{name0}（{msg}）", abort=True)
        if not move:
            return {"source": raw, "status": "copied", "item": item, "message": ""}
        # 跨盘移动：目标已完整校验并写入索引，再删除源文件；删除失败保留有效副本并明确提示
        ok_del, del_msg = self._remove_source(p, is_dir)
        if ok_del:
            return {"source": raw, "status": "moved", "item": item, "message": ""}
        msg = f"文件已复制，原文件未能移除：{name0}" + (f"（{del_msg}）" if del_msg else "")
        return {"source": raw, "status": "copied_source_kept", "item": item, "message": msg}

    def _move_same_volume(self, src: Path, raw: str, dest: Path, item: dict,
                          is_dir: bool, total: int, name0: str) -> dict:
        try:
            os.rename(str(src), str(dest))
        except OSError as exc:
            return {"source": raw, "status": "failed", "message": f"移动失败：{name0}（{exc}）"}
        ok_verify = False
        try:
            if is_dir:
                ok_verify = dest.is_dir() and int(self._scan_folder(dest)[2]) == int(total)
            else:
                ok_verify = dest.is_file() and int(dest.stat().st_size) == int(total)
        except Exception:  # noqa: BLE001
            ok_verify = False
        if not ok_verify:
            restored = self._restore_same_volume(dest, src, is_dir)
            if restored:
                return {"source": raw, "status": "failed",
                        "message": f"移动后目标完整性校验失败，已恢复原文件：{name0}"}
            return {"source": raw, "status": "failed",
                    "message": f"移动后目标完整性校验失败，文件位于中转站目录：{dest}，原位置未能恢复：{name0}",
                    "abort": True, "abort_message": "移动校验失败后无法恢复原位置，已停止处理"}
        ok, msg = self._commit_item(item)
        if not ok:
            restored = self._restore_same_volume(dest, src, is_dir)
            if restored:
                return {"source": raw, "status": "failed",
                        "message": f"中转站索引写入失败，已恢复原文件：{name0}（{msg}）",
                        "abort": True, "abort_message": "中转站索引写入失败，已停止处理"}
            return {"source": raw, "status": "failed",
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
        ids = set(ids or [])
        removed = []
        with self._lock:
            kept = []
            for it in self._items:
                if it["id"] in ids:
                    removed.append(it)
                else:
                    kept.append(it)
            if not removed:
                return 0
            self._items = kept
            for it in removed:
                if it.get("file"):
                    p = self.dir / os.path.basename(str(it["file"]))
                    try:
                        if it.get("kind") == "folder" and p.is_dir() and not _is_link_or_junction(str(p)):
                            shutil.rmtree(p, ignore_errors=True)
                        else:
                            p.unlink(missing_ok=True)
                    except OSError:
                        pass
            self._save_locked()
        self._changed()
        return len(removed)

    def clear(self, ids=None) -> int:
        """ids=None 清空全部；否则只删除指定 id。"""
        if ids is not None:
            return self.remove(ids)
        with self._lock:
            all_items = list(self._items)
        return self.remove([i["id"] for i in all_items]) if all_items else 0
