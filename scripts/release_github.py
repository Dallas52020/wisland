# -*- coding: utf-8 -*-
"""Release workflow for Dallas52020/wisland: build ZIP, commit, tag, push, upload Release asset."""
from __future__ import annotations

import argparse
import datetime
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "Dallas52020/wisland"
EXCLUDE_DIRS = {"__pycache__", "data", ".venv", ".git"}
EXCLUDE_FILES = {"wisland.lock", "wisland.log", "config.json", "config.backup.json"}


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def build_zip(tag_date: str, label: str = "") -> Path:
    stamp = label or tag_date.replace("-", "")
    out = ROOT.parent / "07-发布版本" / f"Whisland_{stamp}.zip"
    root_dir = f"Wisland_{stamp}"
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for path in sorted(ROOT.rglob("*")):
            if path.is_dir() or set(path.parts) & EXCLUDE_DIRS or path.name in EXCLUDE_FILES:
                continue
            zf.write(path, f"{root_dir}/{path.relative_to(ROOT)}".replace("\\", "/"))
            count += 1
    print(f"ZIP {out} ({count} files, {out.stat().st_size / 1024 / 1024:.1f} MB)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=datetime.date.today().isoformat(), help="版本日期，默认今天")
    parser.add_argument("--message", default="", help="附加到 Release 说明的要点")
    parser.add_argument("--skip-zip", action="store_true", help="不上传 ZIP 附件")
    parser.add_argument("--tag", default="", help="自定义 tag（默认 whisland-<date>）")
    parser.add_argument("--label", default="", help="ZIP 文件名/根目录用的标签（默认日期去横线）")
    parser.add_argument("--title", default="", help="Release 标题（默认 Whisland <date> 完整版）")
    args = parser.parse_args()

    tag = args.tag or f"whisland-{args.date}"
    zip_path = None if args.skip_zip else build_zip(args.date, args.label)

    run(["git", "add", "-A"])
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
    if diff.returncode != 0:
        run(["git", "commit", "-m", f"Whisland {args.date}"])
    else:
        print("No changes to commit")
    run(["git", "tag", "-f", tag])
    run(["git", "push", "origin", "main", tag])

    notes = (f"灵动小鲸（Whisland）个人开发版完整包，含内置运行环境，解压后双击「启动小鲸.bat」即可使用。\n\n"
             f"- 版本日期：{args.date}\n- 源码：main 分支\n")
    if args.message:
        notes += f"- 更新：{args.message}\n"
    cmd = ["gh", "release", "create", tag, "--repo", REPO, "--title", args.title or f"Whisland {args.date} 完整版",
           "--notes", notes, "--latest"]
    if zip_path is not None:
        cmd.append(str(zip_path))
    run(cmd)
    print(f"RELEASE OK: https://github.com/{REPO}/releases/tag/{tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
