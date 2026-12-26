# -*- coding: utf-8 -*-
"""Release workflow for Dallas52020/wisland: build software/full ZIP, commit, tag, push, upload Release assets.

默认自动判断运行环境（runtime / models / requirements.txt）是否变化：
- 未变化：只构建并上传 *_software.zip 与 runtime_manifest.json，复用基线完整包；
- 有变化：同时上传新的完整运行包，并把本次版本更新为新的运行环境基线。
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "Dallas52020/wisland"
RELEASES_DIR = ROOT.parent / "07-发布版本"
MANIFEST = ROOT / "runtime_manifest.json"
RUNTIME_DIRS = ("runtime", "models")
RUNTIME_FILES = ("requirements.txt",)
BASE_EXCLUDE_DIRS = {"__pycache__", "data", ".venv", ".git", "scratch", "tests"}
SOFTWARE_EXCLUDE_DIRS = BASE_EXCLUDE_DIRS | {"runtime", "models"}
EXCLUDE_FILES = {"wisland.lock", "wisland.log", "config.json", "config.backup.json",
                 "AGENTS.md", "CHANGELOG.md", "HANDOFF.md", "ISSUES.md"}


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def _zip_path(tag_date: str, label: str = "", kind: str = "full") -> Path:
    stamp = label or tag_date.replace("-", "")
    suffix = "_software" if kind == "software" else ""
    return RELEASES_DIR / f"Whisland_{stamp}{suffix}.zip"


def build_zip(tag_date: str, label: str = "", kind: str = "full") -> Path:
    stamp = label or tag_date.replace("-", "")
    out = _zip_path(tag_date, label, kind)
    root_dir = f"Wisland_{stamp}"
    exclude_dirs = SOFTWARE_EXCLUDE_DIRS if kind == "software" else BASE_EXCLUDE_DIRS
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for path in sorted(ROOT.rglob("*")):
            if path.is_dir() or set(path.parts) & exclude_dirs or path.name in EXCLUDE_FILES:
                continue
            if path.suffix.lower() in (".pyc", ".pyo"):
                continue
            zf.write(path, f"{root_dir}/{path.relative_to(ROOT)}".replace("\\", "/"))
            count += 1
    print(f"ZIP [{kind}] {out} ({count} files, {out.stat().st_size / 1024 / 1024:.1f} MB)")
    return out


def _hash_file(h, path: Path) -> None:
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)


def runtime_fingerprint() -> str:
    """Hash the runtime baseline inputs; ignores regenerable Python bytecode caches."""
    h = hashlib.sha256()
    for rel_dir in RUNTIME_DIRS:
        base = ROOT / rel_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if "__pycache__" in rel or path.suffix.lower() in (".pyc", ".pyo"):
                continue
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(str(path.stat().st_size).encode("ascii"))
            h.update(b"\0")
            _hash_file(h, path)
            h.update(b"\0")
    for rel in RUNTIME_FILES:
        path = ROOT / rel
        if path.is_file():
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(str(path.stat().st_size).encode("ascii"))
            h.update(b"\0")
            _hash_file(h, path)
            h.update(b"\0")
    return h.hexdigest()


def load_manifest() -> dict:
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_manifest(data: dict) -> None:
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def app_version() -> str:
    """从 wisland/core/version.py 读取三段式版本号，用于软件本体安装程序文件名。"""
    text = (ROOT / "wisland" / "core" / "version.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSION\s*=\s*"([0-9.]+)"', text, re.M)
    return m.group(1) if m else "0.0.0"


def find_iscc(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit)
        return path if path.is_file() else None
    for cand in (Path(r"D:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
                 Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
                 Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")):
        if cand.is_file():
            return cand
    import shutil
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    return Path(found) if found else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=datetime.date.today().isoformat(), help="版本日期，默认今天")
    parser.add_argument("--message", default="", help="附加到 Release 说明的要点")
    parser.add_argument("--skip-zip", action="store_true", help="不上传 ZIP 附件")
    parser.add_argument("--tag", default="", help="自定义 tag（默认 whisland-<date>）")
    parser.add_argument("--label", default="", help="ZIP 文件名/根目录用的标签（默认日期去横线）")
    parser.add_argument("--title", default="", help="Release 标题（默认按发布类型生成）")
    parser.add_argument("--full", action="store_true", help="强制构建并上传完整运行包")
    parser.add_argument("--software-only", action="store_true", help="仅上传软件包（要求运行环境未变化）")
    parser.add_argument("--dry-run", action="store_true", help="只显示将采用的发布方式，不构建或上传")
    parser.add_argument("--iscc", default=None, help="Inno Setup 6 的 ISCC.exe 路径（默认自动查找）")
    parser.add_argument("--no-installer", action="store_true", help="不构建 / 上传软件本体安装程序 exe")
    args = parser.parse_args()
    if args.full and args.software_only:
        parser.error("--full 与 --software-only 不能同时使用")

    tag = args.tag or f"whisland-{args.date}"
    manifest = load_manifest()
    fp = runtime_fingerprint()
    runtime_changed = manifest.get("fingerprint") != fp
    base_release = str(manifest.get("base_release") or "")
    base_asset = str(manifest.get("base_asset") or "")

    if args.software_only:
        if not base_release or not base_asset:
            print("没有运行环境基线，请先运行 --full 发布完整包。", file=sys.stderr)
            return 2
        if runtime_changed:
            print("运行环境指纹已变化，不能使用 --software-only；请改用 --full。", file=sys.stderr)
            return 2
        need_full = False
    elif args.full:
        need_full = True
    else:
        need_full = runtime_changed or not base_release or not base_asset

    full_zip = _zip_path(args.date, args.label, "full")
    software_zip = _zip_path(args.date, args.label, "software")
    print(f"Runtime fingerprint: {fp} ({'changed' if runtime_changed else 'unchanged'})")
    print(f"Release mode: {'FULL (software + runtime)' if need_full else 'SOFTWARE ONLY'}")
    if not need_full:
        print(f"Runtime baseline: {base_release} / {base_asset}")
    if args.dry_run:
        print(f"WOULD BUILD: {software_zip.name}" + (f" + {full_zip.name}" if need_full else ""))
        return 0

    if not args.skip_zip:
        if need_full:
            manifest.update({
                "format": 1,
                "fingerprint": fp,
                "base_release": tag,
                "base_asset": full_zip.name,
                "base_date": args.date,
                "updated": args.date,
            })
            save_manifest(manifest)
        build_zip(args.date, args.label, "software")
        if need_full:
            build_zip(args.date, args.label, "full")

    ver = app_version()
    installer_exe = RELEASES_DIR / f"Whisland-{ver}-windows-x64-software-setup.exe"
    if not args.skip_zip and not args.no_installer:
        iscc = find_iscc(args.iscc)
        if iscc is None:
            print("未找到 Inno Setup 6（ISCC.exe），跳过软件本体安装程序 exe 构建；可用 --iscc 指定。", flush=True)
        else:
            run([sys.executable, "-B", str(ROOT / "packaging" / "build_software_installer.py"),
                 "--version", ver, "--iscc", str(iscc), "--output", str(RELEASES_DIR)])

    run(["git", "add", "-A"])
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
    if diff.returncode != 0:
        run(["git", "commit", "-m", f"Whisland {args.date}"])
    else:
        print("No changes to commit")
    run(["git", "tag", "-f", tag])
    run(["git", "push", "origin", "main", tag])

    if need_full:
        notes = ("灵动小鲸（Whisland）完整安装包：软件本体 + 运行环境 + models/ 目录，解压后双击「启动小鲸.bat」即可使用（推荐新用户）。\n\n"
                 "### 本版本下载包说明（请勿混淆）\n"
                 f"- **完整安装包**（本附件，约 270 MB）：`{full_zip.name}`，包含软件本体、`runtime/`（便携 Python 3.12.10 64 位与全部依赖）与 `models/`。\n"
                 f"- **软件本体安装程序**（约 33 MB）：`Whisland-{app_version()}-windows-x64-software-setup.exe`，双击即可安装软件本体（**不包含** `runtime/` 与 `models/`）；安装到 `%LOCALAPPDATA%\\Programs\\Wisland`，快捷方式通过 `wisland.vbs` 启动（已有 runtime 优先使用，否则使用 `.venv` / 引导 `setup.bat`）。\n"
                 f"- **软件本体压缩包**（约 35 MB）：`{software_zip.name}`，仅包含软件程序、资源文件与配置示例，**不包含** `runtime/` 与 `models/`，用于手动解压 / 覆盖升级。\n"
                 "- **运行环境**：完整安装包已内置，无需另装；使用软件本体安装程序或压缩包时，需要已有兼容的 `runtime/`，或自行安装 Python 3.12（64 位，最低 3.10）并运行 `setup.bat` 创建 `.venv`、安装 `requirements.txt`，详见 README「下载 / 运行环境」章节。\n\n"
                 f"- 版本日期：{args.date}\n- 源码：main 分支\n- 发布类型：软件 + 完整运行环境\n"
                 "- 首次运行：自动生成 `config.json` 与 `data/`；实时字幕日语识别模型首次使用时自动下载（约 630 MB）\n")
    else:
        base_url = f"https://github.com/{REPO}/releases/tag/{base_release}"
        notes = ("灵动小鲸（Whisland）软件本体包（不含运行环境）。\n\n"
                 "### 本版本下载包说明（请勿混淆）\n"
                 f"- **软件本体安装程序**（约 33 MB）：`Whisland-{app_version()}-windows-x64-software-setup.exe`，双击即可安装软件本体（**不包含** `runtime/` 与 `models/`）；安装到 `%LOCALAPPDATA%\\Programs\\Wisland`，已有 runtime 时快捷方式自动使用内置 Python，否则使用 `.venv` / 引导 `setup.bat`。\n"
                 f"- **软件本体压缩包**（本附件，约 35 MB）：`{software_zip.name}`，仅包含软件程序、资源文件与配置示例，**不包含** `runtime/` 与 `models/`。\n"
                 f"- **完整安装包**：本版本运行环境未变化，请使用运行环境基线 {base_release} 的 `{base_asset}`（{base_url}），其中已含软件本体 + `runtime/` + `models/`。\n"
                 "- **运行环境**：完整安装包已内置；已有安装的用户退出小鲸后，将软件本体包内容覆盖到原目录（保留 `config.json`、`data/`、`runtime/`、`models/`）即可；全新用户请下载上述完整安装包，或自行安装 Python 3.12（64 位，最低 3.10）后运行 `setup.bat`。\n\n"
                 f"- 版本日期：{args.date}\n- 源码：main 分支\n- 发布类型：仅软件更新（运行环境未变化，复用基线）\n"
                 f"- 运行环境基线：{base_release} / `{base_asset}`\n"
                 "- 首次运行：自动生成 `config.json` 与 `data/`；实时字幕模型首次使用时自动下载（约 630 MB）\n")
    if args.message:
        notes += f"- 更新：{args.message}\n"

    title = args.title or f"Whisland {args.date} {'完整版' if need_full else '更新版'}"
    # RELEASE_DRAFT_FIRST: 先创建 draft Release，附件上传成功后再设为 latest，
    # 避免完整包（约 270MB）上传超时后留下缺少附件的「最新版」。
    cmd = ["gh", "release", "create", tag, "--repo", REPO, "--title", title,
           "--notes", notes, "--draft"]
    run(cmd)
    upload = ["gh", "release", "upload", tag, "--repo", REPO, "--clobber"]
    if not args.skip_zip:
        upload.append(str(software_zip))
        if installer_exe.is_file():
            upload.append(str(installer_exe))
        if need_full:
            upload.append(str(full_zip))
    upload.append(str(MANIFEST))
    for attempt in range(1, 4):
        try:
            run(upload)
            break
        except subprocess.CalledProcessError:
            if attempt >= 3:
                raise
            print(f"上传失败，5 秒后重试（{attempt}/3）…", flush=True)
            time.sleep(5)
    run(["gh", "release", "edit", tag, "--repo", REPO, "--draft=false", "--latest"])
    print(f"RELEASE OK: https://github.com/{REPO}/releases/tag/{tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
