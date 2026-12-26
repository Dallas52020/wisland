# -*- coding: utf-8 -*-
"""Download the latest Wisland software/full package from GitHub Releases and optionally extract it."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

REPO = "Dallas52020/wisland"
API = f"https://api.github.com/repos/{REPO}"
PROXY_CANDIDATES = (7897, 7890)


def _opener() -> urllib.request.OpenerDirector:
    for port in PROXY_CANDIDATES:
        sock = socket.socket()
        sock.settimeout(0.5)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                handler = urllib.request.ProxyHandler({"http": f"http://127.0.0.1:{port}",
                                                       "https": f"http://127.0.0.1:{port}"})
                print(f"Using local proxy 127.0.0.1:{port}")
                return urllib.request.build_opener(handler)
        finally:
            sock.close()
    print("No local proxy detected, downloading directly")
    return urllib.request.build_opener()


_GITHUB_TOKEN: str | None = None


def _github_token() -> str:
    global _GITHUB_TOKEN
    if _GITHUB_TOKEN is not None:
        return _GITHUB_TOKEN
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        try:
            proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                token = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            token = ""
    _GITHUB_TOKEN = token
    return token


def _get_json(opener: urllib.request.OpenerDirector, url: str) -> dict:
    headers = {"User-Agent": "Whisland-Fetch"}
    if urllib.parse.urlparse(url).hostname == "api.github.com":
        headers["Accept"] = "application/vnd.github+json"
        token = _github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with opener.open(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download(opener: urllib.request.OpenerDirector, asset: dict, dest: Path) -> Path:
    path = dest / asset["name"]
    print(f"Downloading {asset['name']} ({asset.get('size', 0) / 1024 / 1024:.1f} MB)")
    with opener.open(asset["browser_download_url"], timeout=300) as src, open(path, "wb") as out:
        shutil.copyfileobj(src, out, 1024 * 256)
    size = int(asset.get("size") or 0)
    if size and path.stat().st_size != size:
        raise RuntimeError(f"Size mismatch: {path.stat().st_size} != {size}")
    print(f"OK {path}")
    return path


def _release_manifest(opener: urllib.request.OpenerDirector, assets: list[dict]) -> dict | None:
    for asset in assets:
        if asset.get("name") == "runtime_manifest.json":
            return _get_json(opener, asset["browser_download_url"])
    return None


def _baseline_full_asset(opener: urllib.request.OpenerDirector, manifest: dict) -> dict:
    tag = str(manifest.get("base_release") or "").strip()
    asset_name = str(manifest.get("base_asset") or "").strip()
    if not tag or not asset_name:
        raise RuntimeError("runtime_manifest.json 缺少基线版本信息")
    release = _get_json(opener, f"{API}/releases/tags/{urllib.parse.quote(tag, safe='')}")
    assets = release.get("assets") or []
    for asset in assets:
        if asset.get("name") == asset_name:
            return asset
    for asset in assets:
        name = str(asset.get("name") or "")
        if name.endswith(".zip") and not name.endswith("_software.zip"):
            return asset
    raise RuntimeError(f"基线版本 {tag} 中找不到完整包 {asset_name}")


def _extract_overlay(zip_path: Path, dest: Path) -> None:
    """Extract a release ZIP into dest while stripping its top-level Wisland_* folder."""
    root = dest.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            parts = info.filename.split("/", 1)
            if len(parts) < 2 or not parts[1]:
                continue
            target = (root / parts[1]).resolve()
            if root != target and root not in target.parents:
                raise RuntimeError(f"拒绝越界路径：{info.filename}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 256)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=".", help="ZIP 保存目录，默认当前目录")
    parser.add_argument("--extract", action="store_true", help="下载后解压（软件包会覆盖到目标目录）")
    parser.add_argument("--mode", choices=("auto", "software", "full"), default="auto",
                        help="auto=自动；software=仅下载最新软件包；full=下载可完整运行的最新版")
    parser.add_argument("--tag", default="", help="指定 Release tag（默认最新正式版；用于测试预发布）")
    parser.add_argument("--dry-run", action="store_true", help="只显示将下载的附件，不实际下载")
    args = parser.parse_args()

    opener = _opener()
    release_url = (f"{API}/releases/tags/{urllib.parse.quote(args.tag, safe='')}"
                   if args.tag else f"{API}/releases/latest")
    release = _get_json(opener, release_url)
    tag = str(release.get("tag_name") or "latest")
    assets = release.get("assets") or []
    zips = [a for a in assets if str(a.get("name") or "").endswith(".zip")]
    software = next((a for a in zips if a["name"].endswith("_software.zip")), None)
    full = next((a for a in zips if not a["name"].endswith("_software.zip")), None)
    manifest = _release_manifest(opener, assets)

    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    has_runtime = (dest / "runtime" / "pythonw.exe").is_file()

    downloads: list[tuple[dict, str]] = []
    if args.mode == "software":
        if software is not None:
            downloads = [(software, "software")]
        elif full is not None:
            downloads = [(full, "full")]
        else:
            print(f"Release {tag} has no ZIP asset", file=sys.stderr)
            return 1
    elif args.mode == "full":
        if full is not None:
            downloads = [(full, "full")]
        elif software is not None and manifest:
            downloads = [(_baseline_full_asset(opener, manifest), "full"), (software, "software")]
        else:
            print(f"Release {tag} has no full runtime package", file=sys.stderr)
            return 1
    else:
        if has_runtime and software is not None:
            downloads = [(software, "software")]
        elif full is not None:
            downloads = [(full, "full")]
        elif software is not None and manifest:
            downloads = [(_baseline_full_asset(opener, manifest), "full"), (software, "software")]
        elif full is not None or software is not None:
            print(f"目标目录缺少 runtime，且 Release {tag} 没有可用运行环境基线", file=sys.stderr)
            return 1
        else:
            print(f"Release {tag} has no ZIP asset", file=sys.stderr)
            return 1

    print(f"Release {tag}: " + " + ".join(a["name"] for a, _kind in downloads))
    if args.dry_run:
        return 0
    downloaded = [(_download(opener, asset, dest), kind) for asset, kind in downloads]
    if args.extract:
        if len(downloaded) == 1:
            zip_path, kind = downloaded[0]
            if kind == "software":
                _extract_overlay(zip_path, dest)
                print(f"Overlaid software package to {dest}")
            else:
                with zipfile.ZipFile(zip_path) as zf:
                    zf.extractall(dest)
                print(f"Extracted to {dest}")
        else:
            target = dest / f"Wisland_{tag.replace('/', '_')}"
            for zip_path, _kind in downloaded:
                _extract_overlay(zip_path, target)
            print(f"Merged full runtime + latest software to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
