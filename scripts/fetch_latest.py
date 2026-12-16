# -*- coding: utf-8 -*-
"""Download the latest full-package ZIP from the GitHub release and optionally extract it."""
from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = "Dallas52020/wisland"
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=".", help="ZIP 保存目录，默认当前目录")
    parser.add_argument("--extract", action="store_true", help="下载后解压到 ZIP 所在目录")
    args = parser.parse_args()

    opener = _opener()
    release = json.load(opener.open(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=60))
    assets = [a for a in release["assets"] if a["name"].endswith(".zip")]
    if not assets:
        print(f"Release {release['tag_name']} has no ZIP asset", file=sys.stderr)
        return 1
    asset = assets[0]
    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / asset["name"]
    print(f"Downloading {asset['name']} ({asset['size'] / 1024 / 1024:.1f} MB) from {release['tag_name']}")
    with opener.open(asset["browser_download_url"], timeout=300) as src, open(zip_path, "wb") as out:
        shutil.copyfileobj(src, out, 1024 * 256)
    if zip_path.stat().st_size != asset["size"]:
        print(f"Size mismatch: {zip_path.stat().st_size} != {asset['size']}", file=sys.stderr)
        return 1
    print(f"OK {zip_path}")
    if args.extract:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(dest)
        print(f"Extracted to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
