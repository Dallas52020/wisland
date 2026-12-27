# -*- coding: utf-8 -*-
"""Build the Windows x64 software-only installer (Inno Setup 6, no runtime bundled).

用法（无需下载 Python 运行环境，只需要本机已安装 Inno Setup 6）：
    python packaging/build_software_installer.py --iscc "D:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe" --version 1.10.0 --output ..\\07-发布版本

脚本会先按「软件本体包」同样的排除规则收集程序、资源、字体与配置示例（不含 runtime/、models/、data/、config.json），
再调用 ISCC 编译 packaging/software.iss，输出 Whisland-<版本>-windows-x64-software-setup.exe。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packaging"
EXCLUDE_DIRS = {"__pycache__", "data", ".venv", ".git", "scratch", "runtime", "models", "tests"}
EXCLUDE_FILES = {"wisland.lock", "wisland.log", "config.json", "config.backup.json",
                 "AGENTS.md", "CHANGELOG.md", "HANDOFF.md", "ISSUES.md"}
ISCC_CANDIDATES = (
    Path(r"D:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
)
CSC_CANDIDATES = (
    Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
)


def find_csc() -> Path:
    for cand in CSC_CANDIDATES:
        if cand.is_file():
            return cand
    raise FileNotFoundError("找不到 .NET Framework 4 的 csc.exe，无法编译「卸载程序.exe」启动器")


def build_uninstall_launcher(payload: Path) -> Path:
    """编译「卸载程序.exe」启动器（.NET Framework 4 WinExe，双击调用同目录 unins000.exe）。"""
    dest = payload / "卸载程序.exe"
    subprocess.run([str(find_csc()), "/nologo", "/target:winexe", "/optimize+",
                    f"/out:{dest}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                    str(PACKAGE / "uninstall_launcher.cs")], check=True)
    return dest


def find_iscc(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise FileNotFoundError(f"找不到 ISCC.exe：{path}")
        return path
    for cand in ISCC_CANDIDATES:
        if cand.is_file():
            return cand
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return Path(found)
    raise FileNotFoundError("找不到 Inno Setup 6 的 ISCC.exe，请用 --iscc 指定路径")


def copy_software_payload(payload: Path) -> int:
    count = 0
    for path in sorted(ROOT.rglob("*")):
        if path.is_dir():
            continue
        if set(path.parts) & EXCLUDE_DIRS or path.name in EXCLUDE_FILES:
            continue
        if path.suffix.lower() in (".pyc", ".pyo"):
            continue
        dest = payload / path.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        count += 1
    return count


def write_cache_cleanup(payload: Path, rules: Path) -> None:
    python_dirs = {p.parent.relative_to(payload) for p in payload.rglob("*.py")}
    caches = {directory / "__pycache__" for directory in python_dirs}
    parents = {parent for path in caches for parent in path.parents if parent != Path(".")}
    lines = [f'Type: filesandordirs; Name: "{{app}}\\{path}"' for path in sorted(caches)]
    lines.extend(f'Type: dirifempty; Name: "{{app}}\\{path}"'
                 for path in sorted(parents, key=lambda p: (-len(p.parts), str(p))))
    rules.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="1.10.0", help="三段的版本号，例如 1.10.0")
    parser.add_argument("--iscc", default=None, help="Inno Setup 6 的 ISCC.exe 路径（默认自动查找）")
    parser.add_argument("--output", default=str(ROOT.parent / "07-发布版本"), help="安装程序输出目录")
    args = parser.parse_args()
    version = args.version.strip().lstrip("v")
    if not all(part.isdigit() for part in version.split(".")) or len(version.split(".")) != 3:
        parser.error("--version 需要三段式版本号，例如 1.9.0")
    iscc = find_iscc(args.iscc)
    out_dir = Path(args.output).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="wisland-software-build-") as scratch:
        work = Path(scratch)
        payload = work / "payload"
        count = copy_software_payload(payload)
        build_uninstall_launcher(payload)
        cleanup = work / "cleanup.iss"
        write_cache_cleanup(payload, cleanup)
        subprocess.run([str(iscc), f"/DAppVersion={version}", f"/DPayload={payload}",
                        f"/DOutputDir={out_dir}", f"/DCleanupRules={cleanup}",
                        str(PACKAGE / "software.iss")], check=True)
    exe = out_dir / f"Whisland-{version}-windows-x64-software-setup.exe"
    if not exe.is_file():
        print(f"[x] 安装程序未生成：{exe}")
        return 1
    print(f"OK software installer: {exe} ({exe.stat().st_size / 1024 / 1024:.1f} MB, {count} payload files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
