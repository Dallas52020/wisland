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
from .version import REPO_URL, is_newer_release, is_prerelease_tag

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


class UpdateVerificationUnavailable(UpdateError):
    """无法从官方 Release 独立确认更新包（网络异常/官方资产不可用），保留安装包稍后重试。"""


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
    if is_prerelease_tag(tag):
        return None   # 正式版不选择测试预发布版本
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


OFFICIAL_API_REPO = "https://api.github.com/repos/Dallas52020/wisland"


def _official_asset_from_release(release: dict, tag: str) -> tuple[dict | None, str]:
    if not isinstance(release, dict):
        return None, "官方 Release 数据无效"
    rtag = str(release.get("tag_name") or "").strip()
    if not rtag or rtag.lower() != str(tag or "").strip().lower():
        return None, f"官方 Release 目标版本不一致（期望 {tag}，实际 {rtag or '未知'}）"
    asset = pick_installer_asset(release)
    if not asset:
        return None, "官方 Release 未提供软件本体安装程序"
    name = str(asset.get("name") or "")
    want = installer_name_for(tag)
    if not INSTALLER_NAME_RE.match(name) or (want and name != want):
        return None, "官方 Release 安装程序名称与目标版本不匹配"
    try:
        size = int(asset.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    sha = str(asset.get("sha256") or "").strip().lower()
    if size <= 0:
        return None, "官方 Release 未提供安装包大小"
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        return None, "官方 Release 未提供可信摘要（SHA-256）"
    return {"tag": rtag, "name": name, "size": size, "sha256": sha,
            "url": str(asset.get("url") or "")}, ""


def _fetch_official_release_api(tag: str, timeout: float = 12.0) -> dict:
    import urllib.parse as _up
    urls = [f"{OFFICIAL_API_REPO}/releases/tags/{_up.quote(str(tag), safe='')}",
            f"{OFFICIAL_API_REPO}/releases/latest"]
    last_err = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Whisland-Update-Verify",
                                                       "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            asset, why = _official_asset_from_release(data, tag)
            if asset:
                return asset
            last_err = why
            if url.endswith("/latest"):
                break
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
    raise UpdateVerificationUnavailable(str(last_err or "无法读取官方 Release"))


def _fetch_official_release_atom_asset(tag: str, timeout: float = 12.0) -> dict:
    """API 不可用时使用官方 Releases Atom + 附件页摘要 + HEAD 大小进行独立确认。"""
    import xml.etree.ElementTree as _ET
    url = f"{REPO_URL.rstrip('/')}/releases.atom"
    req = urllib.request.Request(url, headers={"User-Agent": "Whisland-Update-Verify"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    root = _ET.fromstring(raw)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        raise UpdateVerificationUnavailable("官方 Releases Atom 中没有发布条目")
    link = ""
    for el in entry.findall("a:link", ns):
        if el.attrib.get("rel", "alternate") == "alternate":
            link = el.attrib.get("href", "")
            break
    rtag = link.rstrip("/").split("/")[-1] if "/releases/tag/" in link else ""
    if not rtag or rtag.lower() != str(tag or "").strip().lower():
        raise UpdateVerificationUnavailable(f"官方 Atom 目标版本不一致（期望 {tag}，实际 {rtag or '未知'}）")
    want = installer_name_for(tag)
    for extra in fetch_expanded_assets(tag, timeout=timeout):
        name = str(extra.get("name") or "")
        if name != want:
            continue
        sha = _asset_sha256(extra)
        if not sha:
            raise UpdateVerificationUnavailable("官方附件页未提供可信摘要（SHA-256）")
        dl = str(extra.get("browser_download_url") or "")
        if not dl.startswith("https://"):
            raise UpdateVerificationUnavailable("官方安装包下载地址无效")
        try:
            hreq = urllib.request.Request(dl, method="HEAD", headers={"User-Agent": "Whisland-Update-Verify"})
            with urllib.request.urlopen(hreq, timeout=timeout) as hresp:
                clen = hresp.headers.get("Content-Length")
                size = int(clen) if clen and str(clen).isdigit() else 0
        except Exception as exc:  # noqa: BLE001
            raise UpdateVerificationUnavailable(f"无法确认官方安装包大小（{type(exc).__name__}）") from exc
        if size <= 0:
            raise UpdateVerificationUnavailable("官方未提供安装包大小")
        return {"tag": rtag, "name": name, "size": size, "sha256": sha, "url": dl}
    raise UpdateVerificationUnavailable("官方 Release 未提供软件本体安装程序")


def fetch_official_release_asset(tag: str, timeout: float = 12.0) -> dict:
    """T12 R2: 独立从官方 GitHub Release 确认目标版本/安装包名称/大小/可信摘要。

    先使用 GitHub Releases API（按 tag，其次 latest 且必须 tag 一致）；API 不可用时回退官方
    Releases Atom + 附件页 SHA-256 + 官方下载地址 HEAD 大小。任何一环失败抛出
    UpdateVerificationUnavailable（不返回不确定资产）。
    """
    tag = str(tag or "").strip()
    if not tag:
        raise UpdateVerificationUnavailable("缺少目标版本信息")
    api_err = None
    try:
        return _fetch_official_release_api(tag, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        api_err = exc
    try:
        return _fetch_official_release_atom_asset(tag, timeout=timeout)
    except Exception as atom_err:  # noqa: BLE001
        msg = f"{api_err}; 备用官方通道：{atom_err}"
        raise UpdateVerificationUnavailable(msg) from atom_err


UNAVAILABLE_VERIFY_MSG = "暂时无法验证更新包：缺少独立可信的官方 Release 资产信息/可信摘要，请稍后重试"


def verify_downloaded_package(state: dict | None = None, official_asset: dict | None = None,
                              allow_fetch: bool = True, timeout: float = 12.0) -> tuple[bool, str, str, dict, dict | None]:
    """T12 R2: 安装包最终执行前的独立可信校验。

    返回 (ok, reason, kind, state, official_asset)：
    - kind="ok"：官方 Release 资产（目标版本/名称/大小/可信摘要）与本地安装包实际内容（实时大小/SHA-256）一致；
    - kind="unavailable"：无法取得官方 Release 资产或官方未提供完整大小/摘要（网络异常/官方不可用），
      保留本地状态与安装包，稍后可重试，不得降低标准执行；
    - kind="invalid"：目标版本/文件名/官方资产与本地记录冲突、安装包内容缺失/变化/损坏等，应重新下载。

    本地 state.json 的 sha256/digest_source/installer_name/file_path/历史成功状态均不作为可信来源；
    official_asset 缺失时必须通过官方获取机制取得。
    """
    st = dict(state if isinstance(state, dict) else load_state())
    if not st:
        return False, "没有已下载的安装包", "invalid", st, None
    status = str(st.get("status") or "")
    if status == "invalid_package":
        return False, str(st.get("error") or "安装包已失效"), "invalid", st, None
    if status not in ("downloaded", "deferred", "install_failed"):
        return False, "当前没有可安装的安装包", "invalid", st, None
    tag = str(st.get("tag") or "").strip()
    if not tag or not is_newer_release(tag):
        return False, "安装包版本已不是新版本（可能已安装或低于当前版本）", "invalid", st, None
    name = str(st.get("installer_name") or "")
    want = installer_name_for(tag)
    if not INSTALLER_NAME_RE.match(name) or (want and name != want):
        return False, "安装包文件名与版本不匹配", "invalid", st, None
    if official_asset is None:
        if not allow_fetch:
            return False, UNAVAILABLE_VERIFY_MSG, "unavailable", st, None
        try:
            official_asset = fetch_official_release_asset(tag, timeout=timeout)
        except UpdateVerificationUnavailable as exc:
            return False, f"暂时无法验证更新包：{exc}，请稍后重试", "unavailable", st, None
        except Exception as exc:  # noqa: BLE001
            return False, f"暂时无法验证更新包：{type(exc).__name__}，请稍后重试", "unavailable", st, None
    if not isinstance(official_asset, dict):
        return False, UNAVAILABLE_VERIFY_MSG, "unavailable", st, None
    aname = str(official_asset.get("name") or "")
    asha = str(official_asset.get("sha256") or "").strip().lower()
    try:
        asize = int(official_asset.get("size") or 0)
    except (TypeError, ValueError):
        asize = 0
    if not aname or not re.fullmatch(r"[0-9a-f]{64}", asha) or asize <= 0:
        return False, UNAVAILABLE_VERIFY_MSG, "unavailable", st, None
    if aname != name:
        return False, "官方更新包名称与本地记录不一致，请重新下载", "invalid", st, official_asset
    try:
        lsize = int(st.get("size") or 0)
    except (TypeError, ValueError):
        lsize = 0
    lsha = str(st.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", lsha):
        return False, "安装包状态缺少可信摘要记录（SHA-256），请重新下载", "invalid", st, official_asset
    if lsize <= 0:
        return False, "安装包大小记录无效，请重新下载", "invalid", st, official_asset
    if lsize != asize:
        return False, "官方更新包大小与本地记录不一致（更新包已变化），请重新下载", "invalid", st, official_asset
    if lsha != asha:
        return False, "官方更新包可信摘要发生变化（更新包已变化），请重新下载", "invalid", st, official_asset
    fp = Path(str(st.get("file_path") or ""))
    try:
        if not fp.is_file():
            return False, "安装包文件不存在或已被删除", "invalid", st, official_asset
        base = updates_dir().resolve()
        rp = fp.resolve()
        if base not in rp.parents:
            return False, "安装包路径不在更新目录内", "invalid", st, official_asset
    except OSError as exc:
        return False, f"无法访问安装包文件（{exc}）", "invalid", st, official_asset
    ok, reason = verify_file(fp, asize, asha)
    if not ok:
        return False, reason, "invalid", st, official_asset
    return True, "", "ok", st, official_asset


def validate_downloaded_state(state: dict | None = None, asset: dict | None = None) -> tuple[bool, str, dict]:
    """兼容校验入口：必须提供独立官方资产信息（asset）或由 verify_downloaded_package 获取；
    不接受仅凭本地 state.json 的摘要/来源标记。"""
    ok, reason, _kind, st, _asset = verify_downloaded_package(state, official_asset=asset, allow_fetch=False)
    return ok, reason, st


def evaluate_state_for_release(release: dict) -> dict:
    """T12 R2: 页面同步/检查更新时使用本次官方 Release 资产独立核对已下载安装包。

    - 官方资产信息完整且不一致/文件损坏：转为 invalid_package 并移除坏包；
    - 官方资产信息缺失/不可用：不销毁本地包，返回带临时 `_verify_unavailable` 说明的状态（不持久化），
      由界面提示暂时无法验证并允许稍后重试。
    """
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
        ok, reason, kind, _st, _asset = verify_downloaded_package(
            state, official_asset=asset if asset else None, allow_fetch=False)
        if not ok:
            if kind == "unavailable":
                out = dict(state)
                out["_verify_unavailable"] = reason
                return out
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
    if not state or state.get("_verify_unavailable") or str(state.get("tag") or "") != tag:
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
    for key in ("file_path", "temp_path", "confirmed_path"):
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
"""灵动小鲸后台安装助手：等待主程序退出后校验已确认安装包并静默运行安装程序，写回结果并按运行目录安全重启。"""
import hashlib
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


def _verify_confirmed_installer(installer, expected_size, expected_sha):
    """T12 R2: 执行前对实际将安装的已确认副本重新校验（存在/PE/大小/SHA-256）。"""
    try:
        if not os.path.isfile(installer):
            raise ValueError("安装包文件不存在")
        h = hashlib.sha256()
        size = 0
        with open(installer, "rb") as fh:
            if fh.read(2) != b"MZ":
                raise ValueError("不是有效的 Windows 可执行文件")
            fh.seek(0)
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
                size += len(chunk)
        if expected_size and size != int(expected_size):
            raise ValueError(f"大小不一致（期望 {expected_size} 字节，实际 {size} 字节）")
        if h.hexdigest().lower() != str(expected_sha).lower():
            raise ValueError("SHA-256 不一致")
        return ""
    except Exception as e:
        return str(e)


def main():
    args = sys.argv[1:]
    installer, log_path, pid_s, result_path, updates_dir = (args + [""] * 5)[:5]
    current_root = args[5] if len(args) > 5 else ""
    expected_size = 0
    if len(args) > 6:
        try:
            expected_size = int(args[6] or 0)
        except Exception:
            expected_size = 0
    expected_sha = str(args[7] if len(args) > 7 else "").strip().lower()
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
    verify_err = ""
    if expected_sha:
        verify_err = _verify_confirmed_installer(installer, expected_size, expected_sha)
    rc = -1
    err = ""
    if verify_err:
        err = "安装包在启动前校验失败：" + verify_err
    else:
        try:
            rc = subprocess.run([installer, "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS",
                                 "/LOG=" + log_path], timeout=1800).returncode
        except Exception as e:
            err = repr(e)
    # 仅清理本助手使用的已确认副本（data/updates/confirmed/...），原下载包保留给状态清理/重试
    try:
        parts = [p.lower() for p in os.path.normpath(installer).split(os.sep)]
        if "confirmed" in parts:
            try:
                os.remove(installer)
            except Exception:
                pass
            try:
                os.rmdir(os.path.dirname(installer))
            except Exception:
                pass
    except Exception:
        pass
    relaunch = ""
    relaunch_reason = ""
    if rc == 0 and not verify_err and os.environ.get("WHISLAND_UPDATE_NO_RELAUNCH") != "1":
        local = os.environ.get("LOCALAPPDATA", "")
        install_dir = _read_install_dir()
        target, relaunch_reason = _relaunch_target(current_root, install_dir, local)
        if target:
            relaunch = _launch_app(target)
            if not relaunch:
                relaunch_reason = "launcher_not_found"
    info = {"returncode": rc, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": err,
            "relaunch": relaunch, "relaunch_reason": relaunch_reason,
            "verified": not bool(verify_err)}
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
    """启动后台安装助手。

    T12 R2: 启动前确认正式安装版环境，并独立从官方 GitHub Release 重新确认目标版本/资产名称/
    大小/可信摘要；不信任本地 state.json 的摘要/来源标记。有效后复制为已确认副本，安装助手在
    执行前再次校验实际将运行的副本，避免校验对象与安装对象不一致。
    """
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
    ok, reason, kind, st_v, official = verify_downloaded_package(
        st_check, official_asset=None, allow_fetch=True, timeout=12.0)
    if not ok:
        if kind == "unavailable":
            return False, reason
        invalidate_package(reason, st_check, remove_file=True)
        return False, "安装包已失效，请重新下载。"
    asset = official or {}
    try:
        asize = int(asset.get("size") or 0)
    except (TypeError, ValueError):
        asize = 0
    asha = str(asset.get("sha256") or "").strip().lower()
    aname = str(asset.get("name") or name)
    if asize <= 0 or not re.fullmatch(r"[0-9a-f]{64}", asha):
        return False, "暂时无法验证更新包：官方 Release 资产信息不完整，请稍后重试"
    try:
        d = updates_dir()
    except OSError as exc:
        return False, f"无法访问更新目录：{exc}"
    state = st_v if isinstance(st_v, dict) and st_v else st_check
    confirmed = None
    tmpc = None

    def _cleanup_confirmed():
        for cp in (tmpc, confirmed):
            if cp is not None:
                try:
                    Path(cp).unlink(missing_ok=True)
                except OSError:
                    pass
        if confirmed is not None:
            try:
                Path(confirmed).parent.rmdir()
            except OSError:
                pass

    try:
        cdir = d / "confirmed" / asha[:16]
        cdir.mkdir(parents=True, exist_ok=True)
        confirmed = cdir / aname
        tmpc = cdir / (aname + ".tmp")
        shutil.copyfile(str(p), str(tmpc))
        okc, rc_reason = verify_file(str(tmpc), asize, asha)
        if not okc:
            _cleanup_confirmed()
            invalidate_package(f"安装包在确认后发生变化：{rc_reason}", st_check, remove_file=True)
            return False, "安装包已失效，请重新下载。"
        os.replace(str(tmpc), str(confirmed))
    except OSError as exc:
        _cleanup_confirmed()
        msg = f"无法准备已确认安装包：{exc}"
        state.update({"status": "install_failed", "error": msg})
        save_state(state)
        return False, msg
    state.update({"status": "installing", "error": "", "file_path": str(p), "installer_name": name,
                  "tag": tag, "confirmed_path": str(confirmed),
                  "install_requested_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    if not save_state(state):
        _cleanup_confirmed()
        return False, f"无法保存更新状态：{LAST_STATE_ERROR}，已停止安装"
    try:
        apply_result_path().unlink(missing_ok=True)
    except OSError:
        pass
    helper = d / "apply_update.py"
    try:
        helper.write_text(APPLY_HELPER, encoding="utf-8")
    except OSError as exc:
        _cleanup_confirmed()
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
    cmd = [exe, "-B", str(helper), str(confirmed), str(d / "install.log"), str(os.getpid()),
           str(apply_result_path()), str(d), str(APP_ROOT), str(asize), asha]
    try:
        subprocess.Popen(cmd, cwd=str(d), creationflags=DETACHED_FLAGS, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        _cleanup_confirmed()
        msg = f"无法启动安装助手：{exc}"
        state.update({"status": "install_failed", "error": msg})
        save_state(state)
        return False, msg
    return True, "已启动安装程序"
