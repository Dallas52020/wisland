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

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import DATA_DIR
from .version import REPO_URL, is_newer_release

UPDATES_DIR = DATA_DIR / "updates"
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


def save_state(state: dict) -> None:
    try:
        _write_json_atomic(state_path(), state)
    except OSError:
        pass


def load_state() -> dict:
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
    """把「安装中」状态与后台安装助手写回的结果对齐，并清理已安装的安装包。"""
    state = load_state()
    if str(state.get("status") or "") != "installing":
        return state
    res = _read_json(apply_result_path())
    if not res:
        return state
    rc = res.get("returncode")
    if rc == 0:
        try:
            Path(str(state.get("file_path") or "")).unlink(missing_ok=True)
        except OSError:
            pass
        try:
            Path(str(state.get("temp_path") or "")).unlink(missing_ok=True)
        except OSError:
            pass
        installed = {
            "status": "installed",
            "tag": state.get("tag", ""),
            "name": state.get("name", ""),
            "installed_at": res.get("finished_at", ""),
        }
        save_state(installed)
        return installed
    err = str(res.get("error") or "")
    msg = f"安装程序返回错误代码 {rc}" if rc not in (None, -1) else "无法运行安装程序"
    if err:
        msg += f"（{err}）"
    state.update({"status": "install_failed", "error": msg + "；详情见 data/updates/install.log"})
    save_state(state)
    return state


def ready_update(release: dict) -> dict | None:
    """返回已下载完成、可安装的更新状态；无则返回 None。"""
    state = reconcile_state()
    status = str(state.get("status") or "")
    if status == "installing":
        return state if state.get("tag") == str(release.get("tag_name") or "") else None
    if status not in ("downloaded", "install_failed"):
        return None
    tag = str(release.get("tag_name") or "").strip()
    if not tag or str(state.get("tag") or "") != tag:
        return None
    asset = pick_installer_asset(release)
    if asset and str(state.get("installer_name") or "") != asset["name"]:
        return None
    path = Path(str(state.get("file_path") or ""))
    if not path.is_file():
        return None
    size = int(state.get("size") or (asset.get("size") if asset else 0) or 0)
    if size and path.stat().st_size != size:
        return None
    return state


def discard_installer(state: dict | None = None) -> None:
    """删除已下载安装包与临时文件（重新下载 / 清理时使用）。"""
    state = state if state is not None else load_state()
    for key in ("file_path", "temp_path"):
        p = str(state.get(key) or "")
        if p:
            try:
                Path(p).unlink(missing_ok=True)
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
    if isinstance(err, urllib.error.HTTPError):
        return f"服务器返回 HTTP {err.code}"
    if isinstance(err, urllib.error.URLError):
        reason = err.reason
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return "连接下载服务器超时"
        return f"无法连接下载服务器（{reason}）"
    if isinstance(err, (TimeoutError, socket.timeout)):
        return "连接下载服务器超时"
    if isinstance(err, ConnectionError):
        return "网络连接中断"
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
    sha256 = str((asset or {}).get("sha256") or "")
    if not sha256:
        # API 限流走 Atom 通道时没有附件摘要：从 Release 附件页面片段补取 SHA-256
        for extra in fetch_expanded_assets(tag):
            if str(extra.get("name") or "") == name:
                sha256 = _asset_sha256(extra)
                if str(extra.get("browser_download_url") or "").startswith("https://"):
                    url = str(extra["browser_download_url"])
                break

    d = updates_dir()
    final = d / name
    part = d / (name + ".part")
    old = load_state()
    if force:
        discard_installer(old)
        old = {}

    # 已下载且校验通过：直接复用，不重复下载
    if final.is_file():
        ok, _reason = verify_file(final, expected, sha256)
        if ok:
            state = {
                "tag": tag, "name": version_name or tag, "version": str((asset or {}).get("version") or tag.lstrip("vV")),
                "installer_name": name, "download_url": url, "size": final.stat().st_size, "sha256": sha256,
                "temp_path": str(part), "file_path": str(final), "status": "downloaded", "error": "",
                "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"), "html_url": release_url,
            }
            save_state(state)
            return state
        try:
            final.unlink()
        except OSError:
            pass

    _cleanup_stale(old, name, tag)

    state = {
        "tag": tag, "name": version_name or tag, "version": str((asset or {}).get("version") or tag.lstrip("vV")),
        "installer_name": name, "download_url": url, "size": expected, "sha256": sha256,
        "temp_path": str(part), "file_path": str(final), "status": "downloading", "error": "",
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "downloaded_at": "", "html_url": release_url,
    }
    save_state(state)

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
        _fail(f"保存安装包失败：{e}")
    state.update({
        "status": "downloaded", "error": "", "size": final.stat().st_size,
        "temp_path": str(part), "file_path": str(final),
        "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    save_state(state)
    return state


APPLY_HELPER = r'''# -*- coding: utf-8 -*-
"""灵动小鲸后台安装助手：等待主程序退出后静默运行安装程序，写回结果并重启新版本。"""
import json
import os
import subprocess
import sys
import time


def main():
    installer, log_path, pid_s, result_path, updates_dir = sys.argv[1:6]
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
    info = {"returncode": rc, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": err}
    try:
        tmp = result_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(info, fh, ensure_ascii=False)
        os.replace(tmp, result_path)
    except Exception:
        pass
    if rc == 0 and os.environ.get("WHISLAND_UPDATE_NO_RELAUNCH") != "1":
        app_dir = ""
        try:
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{AC875173-B628-420D-9BD5-CE4CA81AF3F9}_is1"
            for root, flag in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY)):
                try:
                    with winreg.OpenKey(root, key, 0, winreg.KEY_READ | flag) as k:
                        app_dir = str(winreg.QueryValueEx(k, "InstallLocation")[0])
                        break
                except OSError:
                    continue
        except Exception:
            pass
        cands = []
        if app_dir:
            cands.append(app_dir)
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            cands.append(os.path.join(local, "Programs", "Wisland"))
        for d in cands:
            vbs = os.path.join(d, "wisland.vbs")
            if os.path.isfile(vbs):
                wscript = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe")
                try:
                    subprocess.Popen([wscript, vbs], cwd=d, creationflags=0x00000008 | 0x00000200,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass
                break
    try:
        os.remove(os.path.abspath(__file__))
    except Exception:
        pass


if __name__ == "__main__":
    main()
'''


def launch_installer(installer_path: str, tag: str = "") -> tuple[bool, str]:
    """启动后台安装助手（等待当前进程退出后运行安装程序），调用方随后退出应用。"""
    p = Path(str(installer_path or ""))
    if not p.is_file():
        return False, "安装包不存在，请重新下载"
    if not INSTALLER_NAME_RE.match(p.name):
        return False, "安装包文件名不符合更新包格式，已停止安装"
    try:
        with p.open("rb") as fh:
            if fh.read(2) != b"MZ":
                return False, "安装包已损坏（不是有效的可执行文件），请重新下载"
    except OSError as e:
        return False, f"无法读取安装包：{e}"
    d = updates_dir()
    state = load_state() or {}
    state.update({
        "status": "installing", "error": "", "file_path": str(p), "installer_name": p.name,
        "tag": tag or state.get("tag", ""),
        "install_requested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    save_state(state)
    try:
        apply_result_path().unlink(missing_ok=True)
    except OSError:
        pass
    helper = d / "apply_update.py"
    try:
        helper.write_text(APPLY_HELPER, encoding="utf-8")
    except OSError as e:
        return False, f"无法写入安装助手：{e}"
    exe = sys.executable or "pythonw.exe"
    try:
        pw = Path(exe).with_name("pythonw.exe")
        if pw.is_file():
            exe = str(pw)
    except Exception:  # noqa: BLE001
        pass
    cmd = [exe, "-B", str(helper), str(p), str(d / "install.log"), str(os.getpid()),
           str(apply_result_path()), str(d)]
    try:
        subprocess.Popen(cmd, cwd=str(d), creationflags=DETACHED_FLAGS, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        return False, f"无法启动安装助手：{e}"
    return True, "已启动安装程序"
