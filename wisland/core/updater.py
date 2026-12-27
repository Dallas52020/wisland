# -*- coding: utf-8 -*-
"""软件更新（UPDATE_INSTALL）：后台下载最新版安装包、完整性校验、启动覆盖安装。

数据目录：data/updates/
- state.json         下载 / 安装状态记录（版本、文件名、临时文件路径、大小、SHA-256、状态、错误）
- *.exe.part        下载中的临时文件（支持断点续传）
- *.exe             校验通过后的安装包
- install.log        安装程序日志（Inno Setup /LOG）
- apply_result.json  后台安装助手写回的结果
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import DATA_DIR
from .version import REPO_URL, is_newer_release

APP_ROOT = Path(__file__).resolve().parents[2]
UPDATES_DIR = DATA_DIR / "updates"
LAST_STATE_ERROR = ""
INSTALLER_NAME_RE = re.compile(r"^Whisland-(\d+(?:\.\d+)+)-windows-x64-software-setup\.exe$", re.I)
CHUNK = 256 * 1024
DETACHED_FLAGS = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{AC875173-B628-420D-9BD5-CE4CA81AF3F9}_is1"


class UpdateError(Exception):
    """更新包下载 / 安装失败（消息可直接展示给用户）。"""


class UpdateCancelled(UpdateError):
    """用户取消下载（保留 .part 临时文件以便续传）。"""


class UpdateIntegrityError(UpdateError):
    """安装包完整性校验失败。"""


def fmt_size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "0 B"
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{int(n)} B"


def updates_dir() -> Path:
    d = UPDATES_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_path() -> Path:
    return updates_dir() / "state.json"


def apply_result_path() -> Path:
    return updates_dir() / "apply_result.json"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json_atomic(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _state_write_error(exc: Exception) -> str:
    if isinstance(exc, PermissionError) or getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
        return "没有写入权限"
    if getattr(exc, "errno", None) == errno.ENOSPC:
        return "磁盘空间不足"
    return str(exc) or type(exc).__name__


def save_state(state: dict) -> bool:
    """T11: 保存更新状态并返回是否成功；失败时不静默，由调用方明确提示。"""
    global LAST_STATE_ERROR
    try:
        _write_json_atomic(state_path(), state)
        LAST_STATE_ERROR = ""
        return True
    except Exception as exc:  # noqa: BLE001
        LAST_STATE_ERROR = _state_write_error(exc)
        return False


def load_state() -> dict:
    """读取更新状态；文件不存在或 JSON 损坏时返回空状态（不抛出、不清空原文件，后续写入会原子重建）。"""
    return _read_json(state_path())


def installer_name_for(tag: str) -> str:
    ver = str(tag or "").strip().lstrip("vV")
    if re.fullmatch(r"\d+(?:\.\d+)+", ver):
        return f"Whisland-{ver}-windows-x64-software-setup.exe"
    return ""


def _asset_sha256(asset: dict) -> str:
    digest = str(asset.get("digest") or "").strip().lower()
    if digest.startswith("sha256:"):
        digest = digest[7:]
    if re.fullmatch(r"[0-9a-f]{64}", digest):
        return digest
    sha = str(asset.get("sha256") or "").strip().lower()
    return sha if re.fullmatch(r"[0-9a-f]{64}", sha) else ""


def _read_install_location() -> str:
    """读取正式安装目录记录（卸载注册表 InstallLocation）；读取失败/不存在返回空字符串。"""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        for root, flag in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY)):
            try:
                with winreg.OpenKey(root, UNINSTALL_KEY, 0, winreg.KEY_READ | flag) as k:
                    return str(winreg.QueryValueEx(k, "InstallLocation")[0] or "")
            except OSError:
                continue
    except Exception:  # noqa: BLE001
        pass
    return ""


def _norm_path(p) -> str:
    try:
        return os.path.normcase(os.path.realpath(str(p)))
    except Exception:  # noqa: BLE001
        return os.path.normcase(str(p or ""))


def _looks_like_app_root(root: Path) -> bool:
    return (root / "run.pyw").is_file() and (root / "wisland" / "core" / "updater.py").is_file()


def _has_source_markers(root: Path) -> bool:
    if (root / ".git").exists():
        return True
    # 源码/开发目录特征：构建脚本 + 测试套件同时存在（绿色/安装包通常不包含 tests）
    return ((root / "packaging" / "build_software_installer.py").is_file()
            and (root / "tests" / "test_settings_t01_config.py").is_file())


def _has_install_markers(root: Path) -> bool:
    return any((root / name).is_file() for name in ("unins000.exe", "unins000.dat", "卸载程序.exe"))


def detect_install_environment(app_root=None, install_location=None, local_appdata=None) -> dict:
    """T11R2: 结合当前实际程序根目录、正式安装目录记录、安装标识与项目结构判定运行环境。

    返回 kind: installed / portable / source / unknown；official 仅在正式安装版为 True。
    不依赖 Python 解释器存在、单个文件名或简单目录名。
    """
    try:
        root = Path(app_root).resolve() if app_root else Path(APP_ROOT).resolve()
    except Exception:  # noqa: BLE001
        root = Path(APP_ROOT)
    loc = _read_install_location() if install_location is None else str(install_location or "")
    local = os.environ.get("LOCALAPPDATA", "") if local_appdata is None else str(local_appdata or "")
    default_dir = Path(local) / "Programs" / "Wisland" if local else None
    if not _looks_like_app_root(root):
        return {"kind": "unknown", "official": False, "label": "无法确认运行环境",
                "reason": "app_structure_missing", "root": str(root)}
    rn = _norm_path(root)
    reg_match = bool(loc) and _norm_path(loc) == rn
    default_match = bool(default_dir is not None and _norm_path(default_dir) == rn)
    if reg_match:
        return {"kind": "installed", "official": True, "label": "正式安装版",
                "reason": "registry_install_location", "root": str(root)}
    if default_match and _has_install_markers(root) and not _has_source_markers(root):
        return {"kind": "installed", "official": True, "label": "正式安装版",
                "reason": "default_install_dir_with_uninstall_marker", "root": str(root)}
    if _has_source_markers(root):
        return {"kind": "source", "official": False, "label": "源码开发版",
                "reason": "source_markers", "root": str(root)}
    if (root / "runtime").is_dir() or (root / "wisland.vbs").is_file():
        return {"kind": "portable", "official": False, "label": "绿色便携版",
                "reason": "portable_layout", "root": str(root)}
    return {"kind": "unknown", "official": False, "label": "无法确认运行环境",
            "reason": "no_reliable_markers", "root": str(root)}


def fetch_expanded_assets(tag: str, timeout: float = 12.0) -> list[dict]:
    """UPDATE_ATOM_ASSETS: 从 Releases 附件页面片段读取附件列表（不受 API 限流；含 sha256 digest）。"""
    import html as _html
    tag = str(tag or "").strip()
    if not tag:
        return []
    url = f"{REPO_URL.rstrip('/')}/releases/expanded_assets/{tag}"
    req = urllib.request.Request(url, headers={"User-Agent": "Whisland-Update-Check",
                                               "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            page = resp.read().decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return []
    out = []
    for row in re.split(r'<li[^>]*class="[^"]*Box-row', page)[1:]:
        m = re.search(r'href="([^"]*?/releases/download/[^"]+/([^"/?#]+))"', row)
        if not m:
            continue
        href = _html.unescape(m.group(1))
        name = _html.unescape(m.group(2))
        d = re.search(r"sha256:([0-9a-f]{64})", row)
        out.append({
            "name": name,
            "size": 0,
            "digest": ("sha256:" + d.group(1)) if d else "",
            "browser_download_url": href if href.startswith("http") else "https://github.com" + href,
        })
    return out


def pick_installer_asset(release: dict) -> dict | None:
    """从 Release 中挑选软件本体安装程序（Whisland-<版本>-windows-x64-software-setup.exe）。

    API 返回的 assets 为空（Atom 备用通道）时，按发布附件命名规则推导下载地址，
    下载时再按响应头获取大小并做完整性校验。
    """
    tag = str(release.get("tag_name") or "").strip()
    want = installer_name_for(tag)
    assets = release.get("assets") or []
    picked = None
    for a in assets:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "")
        url = str(a.get("browser_download_url") or "")
        m = INSTALLER_NAME_RE.match(name)
        if not m or not url:
            continue
        if want and name == want:
            picked = a
            break
        if picked is None and not want:
            picked = a
    if picked is not None:
        name = str(picked.get("name") or "")
        m = INSTALLER_NAME_RE.match(name)
        return {
            "name": name,
            "version": m.group(1) if m else "",
            "size": int(picked.get("size") or 0),
            "sha256": _asset_sha256(picked),
            "url": str(picked.get("browser_download_url") or ""),
            "derived": False,
        }
    if assets:
        # 明确的附件列表中没有软件本体安装程序（例如仅有 ZIP 压缩包）：走发布页手动下载，不误识别 ZIP
        return None
    if want:
        base = REPO_URL.rstrip("/")
        url = f"{base}/releases/download/{tag}/{want}"
        return {"name": want, "version": want.split("-")[1], "size": 0, "sha256": "", "url": url, "derived": True}
    return None


def verify_file(path, size: int = 0, sha256: str = "") -> tuple[bool, str]:
    """校验安装包：存在、PE 头（MZ）、大小、SHA-256。"""
    p = Path(str(path or ""))
    if not p.is_file():
        return False, "安装包文件不存在"
    try:
        with p.open("rb") as fh:
            magic = fh.read(2)
        if magic != b"MZ":
            return False, "安装包格式不正确（不是有效的 Windows 可执行文件）"
        actual = p.stat().st_size
        if int(size or 0) > 0 and actual != int(size):
            return False, f"安装包大小不一致（期望 {int(size)} 字节，实际 {actual} 字节），可能下载不完整"
        if sha256:
            h = hashlib.sha256()
            with p.open("rb") as fh:
                while True:
                    chunk = fh.read(1024 * 1024)
                    if not chunk:
                        break
                    h.update(chunk)
            if h.hexdigest().lower() != str(sha256).strip().lower():
                return False, "安装包 SHA-256 校验失败，文件可能已损坏"
    except OSError as e:
        return False, f"无法读取安装包：{e}"
    return True, "校验通过"


def reconcile_state() -> dict:
    """把「安装中」状态与后台安装助手写回的结果对齐，清理已安装的安装包与旧状态。"""
    state = load_state()
    if str(state.get("status") or "") != "installing":
        return state
    res = _read_json(apply_result_path())
    if not res:
        return state
    rc = res.get("returncode")
    if rc == 0:
        discard_installer(state)
        try:
            apply_result_path().unlink(missing_ok=True)
        except OSError:
            pass
        installed = {
            "status": "installed",
            "tag": state.get("tag", ""),
            "name": state.get("name", ""),
            "installer_name": state.get("installer_name", ""),
            "sha256": state.get("sha256", ""),
            "installed_at": res.get("finished_at", ""),
            "relaunch": res.get("relaunch", ""),
        }
        save_state(installed)
        if not is_newer_release(str(installed.get("tag") or "")):
            # 已启动到目标新版本（或更高版本）：清理旧更新状态
            cleanup_non_newer_state()
            return {}
        return installed
    err = str(res.get("error") or "")
    msg = f"安装程序返回错误代码 {rc}" if rc not in (None, -1) else "无法运行安装程序"
    if err:
        msg += f"（{err}）"
    state.update({"status": "install_failed", "error": msg + "；详情见 data/updates/install.log"})
    save_state(state)
    return state


def prompt_key(state: dict | None = None, tag: str = "", sha256: str = "") -> str:
    """T11: 更新包身份键 = 版本 + 可信摘要；仅同版本同摘要视为同一安装包。"""
    st = state if isinstance(state, dict) else {}
    t = str(st.get("tag") or tag or "").strip()
    h = str(st.get("sha256") or sha256 or "").strip().lower()
    return f"{t}|{h}"


def _state_carry_flags(old: dict, tag: str, sha256: str) -> dict:
    """同一版本且同一可信摘要重新下载时，沿用已询问/延后状态，避免重复自动弹窗。"""
    old = old if isinstance(old, dict) else {}
    old_tag = str(old.get("tag") or "").strip()
    old_sha = str(old.get("sha256") or "").strip().lower()
    new_sha = str(sha256 or "").strip().lower()
    if not old_tag or old_tag != str(tag or "").strip() or not old_sha or old_sha != new_sha:
        return {}
    out = {}
    for k in ("auto_prompted", "prompted_at", "prompt_key", "deferred", "deferred_at"):
        if k in old:
            out[k] = old[k]
    if old.get("auto_prompted") or old.get("deferred"):
        out["prompt_key"] = prompt_key(old)
    return out


def mark_auto_prompted(state: dict) -> tuple[bool, str, dict]:
    """首次自动询问前持久化询问记录；返回 (是否保存成功, 失败原因, 更新后的状态)。"""
    st = dict(state or {})
    key = prompt_key(st)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    st["auto_prompted"] = True
    st.setdefault("prompted_at", now)
    st["prompt_key"] = key
    ok = save_state(st)
    return ok, ("" if ok else LAST_STATE_ERROR), st


def mark_deferred(state: dict) -> tuple[bool, str, dict]:
    """用户选择稍后安装 / 关闭或 Esc 取消安装弹窗：持久化延后状态并保留安装包。"""
    st = dict(state or {})
    key = prompt_key(st)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    st.update({"status": "deferred", "deferred": True, "deferred_at": st.get("deferred_at") or now,
               "auto_prompted": True, "prompt_key": key})
    st.setdefault("prompted_at", now)
    st["error"] = ""
    ok = save_state(st)
    return ok, ("" if ok else LAST_STATE_ERROR), st


def mark_install_failed(reason: str, state: dict | None = None) -> tuple[bool, str, dict]:
    """安装助手启动失败时记录 install_failed（保留安装包与已询问/延后标记）。"""
    st = dict(state if isinstance(state, dict) and state else load_state())
    st.update({"status": "install_failed", "error": str(reason or "安装失败")})
    ok = save_state(st)
    return ok, ("" if ok else LAST_STATE_ERROR), st


def invalidate_package(reason: str, state: dict | None = None, remove_file: bool = True) -> tuple[bool, str, dict]:
    """安装包失效（缺失/大小变化/内容损坏/摘要缺失或不一致/版本不适用）：标记 invalid_package 并默认移除坏包。"""
    st = dict(state if isinstance(state, dict) and state else load_state())
    if not st:
        st = {"status": "invalid_package", "error": str(reason or "安装包已失效")}
    if remove_file:
        discard_installer(st)
    st.update({"status": "invalid_package", "error": str(reason or "安装包已失效"),
               "invalid_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    ok = save_state(st)
    return ok, ("" if ok else LAST_STATE_ERROR), st


def validate_downloaded_state(state: dict | None = None, asset: dict | None = None) -> tuple[bool, str, dict]:
    """T11: 以文件系统实时状态重新确认安装包有效（不信任 state.json 中的历史校验结果）。

    校验：状态/版本（必须新于当前版本）、文件名规则、可信 SHA-256 摘要存在、大小记录、
    可选 release 资产一致性（同版本不同摘要/大小/名称 => 更新包变化）、文件存在且在更新目录内、
    PE 头 + 大小 + 完整 SHA-256 重新计算。
    """
    st = dict(state if isinstance(state, dict) else load_state())
    if not st:
        return False, "没有已下载的安装包", st
    status = str(st.get("status") or "")
    if status == "invalid_package":
        return False, str(st.get("error") or "安装包已失效"), st
    if status not in ("downloaded", "deferred", "install_failed"):
        return False, "当前没有可安装的安装包", st
    tag = str(st.get("tag") or "").strip()
    if not tag or not is_newer_release(tag):
        return False, "安装包版本已不是新版本（可能已安装或低于当前版本）", st
    name = str(st.get("installer_name") or "")
    want = installer_name_for(tag)
    if not INSTALLER_NAME_RE.match(name) or (want and name != want):
        return False, "安装包文件名与版本不匹配", st
    sha = str(st.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        return False, "缺少可信摘要（SHA-256），无法确认安装包完整性", st
    try:
        size = int(st.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return False, "安装包大小记录无效", st
    if asset:
        an = str(asset.get("name") or "")
        if an and an != name:
            return False, "更新包名称已发生变化，请重新下载", st
        try:
            asz = int(asset.get("size") or 0)
        except (TypeError, ValueError):
            asz = 0
        if asz > 0 and asz != size:
            return False, "更新包大小已发生变化，请重新下载", st
        asha = str(asset.get("sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", asha):
            asha = ""
        if asha and asha != sha:
            return False, "更新包摘要发生变化（可信摘要不一致），请重新下载", st
    confirmed_by_asset = False
    if asset:
        asha2 = str(asset.get("sha256") or "").strip().lower()
        confirmed_by_asset = bool(re.fullmatch(r"[0-9a-f]{64}", asha2)) and asha2 == sha
    digest_source = str(st.get("digest_source") or "").strip()
    if not confirmed_by_asset and digest_source not in ("release_asset", "expanded_assets", "asset_digest"):
        return False, "无法确认安装包可信摘要来源，请重新下载", st
    fp = Path(str(st.get("file_path") or ""))
    try:
        if not fp.is_file():
            return False, "安装包文件不存在或已被删除", st
        base = updates_dir().resolve()
        rp = fp.resolve()
        if base not in rp.parents:
            return False, "安装包路径不在更新目录内", st
    except OSError as exc:
        return False, f"无法访问安装包文件（{exc}）", st
    ok, reason = verify_file(fp, size, sha)
    if not ok:
        return False, reason, st
    return True, "", st


def evaluate_state_for_release(release: dict) -> dict:
    """T11: 页面同步/检查更新时核对已下载安装包；状态与实际文件不一致时转为 invalid_package。"""
    state = reconcile_state()
    if not state:
        return {}
    tag = str((release or {}).get("tag_name") or "").strip()
    if not tag or str(state.get("tag") or "") != tag:
        return state
    status = str(state.get("status") or "")
    if status in ("installed", "invalid_package"):
        return state
    if status in ("downloaded", "deferred", "install_failed"):
        asset = pick_installer_asset(release or {})
        ok, reason, _st = validate_downloaded_state(state, asset=asset if asset else None)
        if not ok:
            _ok2, _err2, st2 = invalidate_package(reason, state, remove_file=True)
            return st2
    return state


def cleanup_non_newer_state() -> None:
    """T11: 当前版本已达到/超过状态中的版本时，清理旧安装包与旧更新状态。"""
    st = load_state()
    if not st:
        return
    tag = str(st.get("tag") or "").strip()
    if tag and not is_newer_release(tag):
        discard_installer(st)
        for path in (state_path(), apply_result_path()):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def ready_update(release: dict) -> dict | None:
    """返回已下载完成、经实时校验可安装的更新状态；无则返回 None。"""
    state = evaluate_state_for_release(release)
    status = str(state.get("status") or "")
    tag = str(release.get("tag_name") or "").strip()
    if not state or str(state.get("tag") or "") != tag:
        return None
    if status == "installing":
        return state
    if status not in ("downloaded", "deferred", "install_failed"):
        return None
    return state


def _safe_updates_file(raw) -> Path | None:
    """T11: 只允许清理更新目录内部的文件，防止损坏/异常状态记录删除任意路径。"""
    try:
        s = str(raw or "")
        if not s:
            return None
        base = updates_dir().resolve()
        rp = Path(s).resolve()
        if rp != base and base in rp.parents:
            return rp
    except OSError:
        pass
    return None


def discard_installer(state: dict | None = None) -> None:
    """删除已下载安装包与临时文件（仅限更新目录内部，重新下载 / 清理时使用）。"""
    state = state if state is not None else load_state()
    for key in ("file_path", "temp_path"):
        p = _safe_updates_file(state.get(key))
        if p is not None:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def _cleanup_stale(old: dict, keep_name: str, keep_tag: str) -> None:
    if not old:
        return
    if str(old.get("tag") or "") == keep_tag and str(old.get("installer_name") or "") == keep_name:
        return
    discard_installer(old)
    for extra in (apply_result_path(),):
        try:
            extra.unlink(missing_ok=True)
        except OSError:
            pass


def _classify_download_error(err: Exception) -> str:
    if isinstance(err, UpdateError):
        return str(err)
    import socket
    if isinstance(err, PermissionError) or getattr(err, "errno", None) in (errno.EACCES, errno.EPERM):
        return "下载目录无写入权限，无法保存安装包"
    if getattr(err, "errno", None) == errno.ENOSPC:
        return "磁盘空间不足，无法保存安装包"
    if isinstance(err, urllib.error.HTTPError):
        return f"服务器返回 HTTP {err.code}"
    if isinstance(err, urllib.error.URLError):
        reason = err.reason
        if isinstance(reason, PermissionError):
            return "下载目录无写入权限，无法保存安装包"
        if isinstance(reason, OSError) and getattr(reason, "errno", None) == errno.ENOSPC:
            return "磁盘空间不足，无法保存安装包"
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return "连接下载服务器超时"
        return f"无法连接下载服务器（{reason}）"
    if isinstance(err, (TimeoutError, socket.timeout)):
        return "连接下载服务器超时"
    if isinstance(err, ConnectionError):
        return "网络连接中断"
    if isinstance(err, OSError):
        return f"无法写入下载目录（{err}）"
    return f"{type(err).__name__}: {err}"


def _fetch_into(part: Path, url: str, have: int, expected: int, cancel, progress) -> tuple[int, int]:
    """从 url 下载到 part；have>0 时用 Range 续传。返回 (总计, 已下载)。"""
    headers = {"User-Agent": "Whisland-Updater", "Accept": "application/octet-stream"}
    if have > 0:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have > 0:
            return -1, 0  # 通知调用方从头下载
        raise
    with resp:
        status = int(getattr(resp, "status", 200) or 200)
        if have > 0 and status != 206:
            have = 0  # 服务器忽略 Range：从头写
        mode = "ab" if have > 0 else "wb"
        total = int(expected or 0)
        clen = resp.headers.get("Content-Length")
        crange = resp.headers.get("Content-Range") or ""
        m = re.search(r"/(\d+)\s*$", crange)
        if m:
            total = int(m.group(1))
        elif clen and total <= 0:
            total = have + int(clen)
        loaded = have
        last_emit = 0.0
        with part.open(mode) as fh:
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateCancelled("已取消下载")
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                loaded += len(chunk)
                if progress is not None:
                    now = time.perf_counter()
                    if total > 0 and loaded >= total:
                        progress(loaded, total)
                        last_emit = now
                    elif now - last_emit >= 0.12:
                        progress(loaded, total)
                        last_emit = now
    return total, loaded


def download_installer(asset: dict, tag: str, version_name: str = "", progress=None, cancel=None,
                       release_url: str = "", retries: int = 2, force: bool = False) -> dict:
    """后台线程：下载安装包到 data/updates，校验通过后写入 state.json 并返回状态。"""
    tag = str(tag or "").strip()
    if not tag:
        raise UpdateError("缺少版本号信息，无法下载更新包")
    if not is_newer_release(tag):
        raise UpdateError("当前已是最新版本，无需下载更新包")
    name = str((asset or {}).get("name") or "")
    if not INSTALLER_NAME_RE.match(name):
        raise UpdateError("安装包文件名不合法，已停止下载")
    want = installer_name_for(tag)
    if want and name != want:
        raise UpdateError(f"安装包版本与最新版本不一致（{name}）")
    url = str((asset or {}).get("url") or "")
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")):
        raise UpdateError("安装包下载地址无效")
    expected = int((asset or {}).get("size") or 0)
    sha256 = str((asset or {}).get("sha256") or "").strip().lower()
    digest_source = "release_asset" if re.fullmatch(r"[0-9a-f]{64}", sha256) else ""
    if not digest_source:
        # API 限流走 Atom 通道时没有附件摘要：从 Release 附件页面片段补取 SHA-256
        sha256 = ""
        for extra in fetch_expanded_assets(tag):
            if str(extra.get("name") or "") == name:
                found = _asset_sha256(extra)
                if found:
                    sha256 = found
                    digest_source = "expanded_assets"
                if str(extra.get("browser_download_url") or "").startswith("https://"):
                    url = str(extra["browser_download_url"])
                break
    if not re.fullmatch(r"[0-9a-f]{64}", sha256) or not digest_source:
        raise UpdateError("无法获取安装包可信摘要（SHA-256），已停止下载；请打开发布页手动下载")

    try:
        d = updates_dir()
    except OSError as exc:
        raise UpdateError(f"无法创建更新目录：{exc}") from exc
    # T11: 下载目录写入权限预检（避免下载中途失败且没有明确原因）
    try:
        probe = d / ".write_probe"
        probe.write_bytes(b"")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        raise UpdateError(f"下载目录无写入权限，无法保存安装包：{_classify_download_error(exc)}") from exc
    if expected > 0:
        try:
            free = shutil.disk_usage(str(d)).free
            if free < expected + 1024 * 1024:
                raise UpdateError(f"磁盘空间不足，无法下载安装包（需要 {fmt_size(expected)}，可用 {fmt_size(free)}）")
        except OSError:
            pass

    final = d / name
    part = d / (name + ".part")
    old = load_state()
    old = old if isinstance(old, dict) else {}
    carry = _state_carry_flags(old, tag, sha256)
    if force:
        discard_installer(old)

    def _finish_state(status: str) -> str:
        # 同一版本同摘要重新下载：保留已询问/延后标记，不重复自动弹窗
        if carry.get("deferred") and status == "downloaded":
            return "deferred"
        return status

    # 已下载且校验通过：直接复用，不重复下载
    if final.is_file():
        ok, _reason = verify_file(final, expected, sha256)
        if ok:
            state = dict(carry)
            state.update({
                "tag": tag, "name": version_name or tag, "version": str((asset or {}).get("version") or tag.lstrip("vV")),
                "installer_name": name, "download_url": url, "size": final.stat().st_size, "sha256": sha256,
                "digest_source": digest_source,
                "temp_path": str(part), "file_path": str(final), "status": _finish_state("downloaded"),
                "error": "", "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"), "html_url": release_url,
            })
            if not save_state(state):
                raise UpdateError(f"无法保存更新状态：{LAST_STATE_ERROR}")
            return state
        try:
            final.unlink()
        except OSError:
            pass

    _cleanup_stale(old, name, tag)

    state = dict(carry)
    state.update({
        "tag": tag, "name": version_name or tag, "version": str((asset or {}).get("version") or tag.lstrip("vV")),
        "installer_name": name, "download_url": url, "size": expected, "sha256": sha256,
        "digest_source": digest_source,
        "temp_path": str(part), "file_path": str(final), "status": "downloading", "error": "",
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "downloaded_at": "", "html_url": release_url,
    })
    if not save_state(state):
        raise UpdateError(f"无法保存更新状态：{LAST_STATE_ERROR}，已停止下载")

    def _fail(msg: str, exc_cls=UpdateError):
        state.update({"status": "failed", "error": msg})
        save_state(state)
        raise exc_cls(msg)

    total = expected
    last_err = ""
    attempts = max(0, int(retries)) + 1
    for attempt in range(attempts):
        have = part.stat().st_size if part.is_file() else 0
        if expected > 0 and have > expected:
            try:
                part.unlink()
            except OSError:
                pass
            have = 0
        try:
            t, _loaded = _fetch_into(part, url, have, expected, cancel, progress)
            if t == -1:  # 416：临时文件与服务器不一致，删除后重下
                try:
                    part.unlink()
                except OSError:
                    pass
                raise UpdateError("断点续传位置无效，已重新开始下载")
            if t > 0:
                total = t
            break
        except UpdateCancelled:
            state.update({"status": "cancelled", "error": "",
                          "temp_path": str(part), "size": total or expected})
            save_state(state)
            raise
        except Exception as e:  # noqa: BLE001
            if cancel is not None and cancel.is_set():
                state.update({"status": "cancelled", "error": "", "temp_path": str(part)})
                save_state(state)
                raise UpdateCancelled("已取消下载") from e
            last_err = _classify_download_error(e)
            if attempt < attempts - 1:
                time.sleep(1.2)
                continue
            _fail(f"下载失败：{last_err}")

    if not part.is_file():
        _fail("下载失败：未生成安装包文件")
    ok, reason = verify_file(part, total or expected, sha256)
    if not ok:
        try:
            part.unlink()
        except OSError:
            pass
        state.update({"status": "failed", "error": f"安装包校验失败：{reason}", "temp_path": str(part)})
        save_state(state)
        raise UpdateIntegrityError(f"安装包校验失败：{reason}")
    try:
        os.replace(part, final)
    except OSError as e:
        _fail(f"保存安装包失败：{_classify_download_error(e)}")
    state.update({
        "status": _finish_state("downloaded"), "error": "", "size": final.stat().st_size,
        "temp_path": str(part), "file_path": str(final),
        "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    if carry.get("deferred"):
        state["deferred"] = True
    if not save_state(state):
        raise UpdateError(f"无法保存更新状态：{LAST_STATE_ERROR}")
    return state


APPLY_HELPER = r'''# -*- coding: utf-8 -*-
"""灵动小鲸后台安装助手：等待主程序退出后静默运行安装程序，写回结果并按运行目录安全重启。"""
import json
import os
import subprocess
import sys
import time


def _read_install_dir():
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{AC875173-B628-420D-9BD5-CE4CA81AF3F9}_is1"
        for root, flag in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY)):
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | flag) as k:
                    return str(winreg.QueryValueEx(k, "InstallLocation")[0] or "")
            except OSError:
                continue
    except Exception:
        pass
    return ""


def _norm(path):
    try:
        return os.path.normcase(os.path.realpath(str(path)))
    except Exception:
        return os.path.normcase(str(path or ""))


def _relaunch_target(current_root, install_dir, local_appdata):
    """仅当当前运行目录就是正式安装目录时才自动重启；源码/绿色目录运行时不启动其他安装版本。"""
    cur = _norm(current_root) if current_root else ""
    if not cur:
        return "", "unknown_current_dir"
    known = []
    for d in (install_dir, os.path.join(local_appdata, "Programs", "Wisland") if local_appdata else ""):
        if d:
            known.append(_norm(d))
    if cur not in known:
        return "", "not_installed_dir"
    if not os.path.isdir(cur):
        return "", "install_dir_missing"
    return cur, ""


def _launch_app(app_dir):
    if not app_dir:
        return ""
    vbs = os.path.join(app_dir, "wisland.vbs")
    if os.path.isfile(vbs):
        wscript = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe")
        try:
            subprocess.Popen([wscript, vbs], cwd=app_dir, creationflags=0x00000008 | 0x00000200,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "vbs"
        except Exception:
            pass
    pw = os.path.join(app_dir, "runtime", "pythonw.exe")
    run_pyw = os.path.join(app_dir, "run.pyw")
    if os.path.isfile(pw) and os.path.isfile(run_pyw):
        try:
            subprocess.Popen([pw, "-B", run_pyw], cwd=app_dir, creationflags=0x00000008 | 0x00000200,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "runtime"
        except Exception:
            pass
    return ""


def main():
    args = sys.argv[1:]
    installer, log_path, pid_s, result_path, updates_dir = (args + [""] * 5)[:5]
    current_root = args[5] if len(args) > 5 else ""
    try:
        pid = int(pid_s)
    except Exception:
        pid = 0
    if pid > 0:
        waited = 0.0
        try:
            import psutil
            while waited < 60.0:
                if not psutil.pid_exists(pid):
                    break
                time.sleep(0.25)
                waited += 0.25
        except Exception:
            time.sleep(2.5)
    time.sleep(0.4)
    rc = -1
    err = ""
    try:
        rc = subprocess.run([installer, "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS",
                             "/LOG=" + log_path], timeout=1800).returncode
    except Exception as e:
        err = repr(e)
    relaunch = ""
    relaunch_reason = ""
    if rc == 0 and os.environ.get("WHISLAND_UPDATE_NO_RELAUNCH") != "1":
        local = os.environ.get("LOCALAPPDATA", "")
        install_dir = _read_install_dir()
        target, relaunch_reason = _relaunch_target(current_root, install_dir, local)
        if target:
            relaunch = _launch_app(target)
            if not relaunch:
                relaunch_reason = "launcher_not_found"
    info = {"returncode": rc, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": err,
            "relaunch": relaunch, "relaunch_reason": relaunch_reason}
    try:
        tmp = result_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(info, fh, ensure_ascii=False)
        os.replace(tmp, result_path)
    except Exception:
        pass
    try:
        os.remove(os.path.abspath(__file__))
    except Exception:
        pass


if __name__ == "__main__":
    main()
'''


def launch_installer(installer_path: str, tag: str = "") -> tuple[bool, str]:
    """启动后台安装助手；启动前确认运行环境为正式安装版，并以实时文件与可信摘要重新确认安装包有效性。"""
    env = detect_install_environment()
    if not env.get("official"):
        kind = str(env.get("kind") or "unknown")
        if kind == "portable":
            return False, "当前为便携运行环境，请前往发布页手动更新。"
        if kind == "source":
            return False, "当前为源码开发环境，请前往发布页手动更新。"
        return False, "当前为非安装版运行环境，请前往发布页手动更新。"
    p = Path(str(installer_path or ""))
    state = load_state() or {}
    tag = str(tag or state.get("tag") or "").strip()
    name = p.name
    if not p.is_file():
        st0 = state if state else {"tag": tag, "installer_name": name, "file_path": str(p)}
        invalidate_package("安装包文件不存在或已被删除", st0, remove_file=False)
        return False, "安装包已失效，请重新下载。"
    if not INSTALLER_NAME_RE.match(name):
        return False, "安装包文件名不符合更新包格式，已停止安装"
    # 更新状态必须与即将执行的安装包一致，不能仅凭状态记录里的历史校验结果安装
    st_path = str(state.get("file_path") or "")
    try:
        same_path = bool(st_path) and os.path.normcase(os.path.abspath(st_path)) == os.path.normcase(os.path.abspath(str(p)))
    except OSError:
        same_path = False
    if not state or not st_path or not same_path:
        st0 = state if state else {"tag": tag, "installer_name": name, "file_path": str(p)}
        invalidate_package("更新状态与安装包不一致，请重新下载", st0, remove_file=False)
        return False, "安装包已失效，请重新下载。"
    st_check = dict(state)
    st_check["tag"] = tag
    ok, reason, st_v = validate_downloaded_state(st_check)
    if not ok:
        invalidate_package(reason, st_check, remove_file=True)
        return False, "安装包已失效，请重新下载。"
    try:
        d = updates_dir()
    except OSError as exc:
        return False, f"无法访问更新目录：{exc}"
    state = st_v if isinstance(st_v, dict) and st_v else st_check
    state.update({"status": "installing", "error": "", "file_path": str(p), "installer_name": name,
                  "tag": tag, "install_requested_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    if not save_state(state):
        return False, f"无法保存更新状态：{LAST_STATE_ERROR}，已停止安装"
    try:
        apply_result_path().unlink(missing_ok=True)
    except OSError:
        pass
    helper = d / "apply_update.py"
    try:
        helper.write_text(APPLY_HELPER, encoding="utf-8")
    except OSError as exc:
        msg = f"无法写入安装助手：{exc}"
        state.update({"status": "install_failed", "error": msg})
        save_state(state)
        return False, msg
    exe = sys.executable or "pythonw.exe"
    try:
        pw = Path(exe).with_name("pythonw.exe")
        if pw.is_file():
            exe = str(pw)
    except Exception:  # noqa: BLE001
        pass
    cmd = [exe, "-B", str(helper), str(p), str(d / "install.log"), str(os.getpid()),
           str(apply_result_path()), str(d), str(APP_ROOT)]
    try:
        subprocess.Popen(cmd, cwd=str(d), creationflags=DETACHED_FLAGS, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        msg = f"无法启动安装助手：{exc}"
        state.update({"status": "install_failed", "error": msg})
        save_state(state)
        return False, msg
    return True, "已启动安装程序"
