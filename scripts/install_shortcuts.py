# -*- coding: utf-8 -*-
"""Create or remove Desktop and Start Menu shortcuts for the current source/portable folder."""
from __future__ import annotations

import argparse
import base64
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHORTCUT_NAME = "灵动小鲸.lnk"


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true", help="Remove the shortcuts instead of creating them")
    args = parser.parse_args()

    runtime_pyw = ROOT / "runtime" / "pythonw.exe"
    venv_pyw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    pyw = runtime_pyw if runtime_pyw.is_file() else venv_pyw
    entry = ROOT / "run.pyw"
    icon = ROOT / "assets" / "whisland.ico"
    if not args.remove:
        for required in (pyw, entry, icon):
            if not required.is_file():
                print(f"Missing required file: {required}", file=sys.stderr)
                return 1

    ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$remove = ${str(bool(args.remove)).lower()}
$ws = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path $ws.SpecialFolders('Desktop') {_ps_quote(SHORTCUT_NAME)}),
    (Join-Path $ws.SpecialFolders('Programs') {_ps_quote(SHORTCUT_NAME)})
)
foreach ($path in $targets) {{
    if ($remove) {{
        if (Test-Path -LiteralPath $path) {{ Remove-Item -LiteralPath $path -Force }}
        Write-Output ("REMOVED|" + $path)
    }} else {{
        $lnk = $ws.CreateShortcut($path)
        $lnk.TargetPath = {_ps_quote(str(pyw))}
        $lnk.Arguments = '-B "{entry}"'
        $lnk.WorkingDirectory = {_ps_quote(str(ROOT))}
        $lnk.IconLocation = '{icon},0'
        $lnk.Description = '灵动小鲸（Whisland）桌面灵动岛'
        $lnk.Save()
        $check = $ws.CreateShortcut($path)
        Write-Output ($path + '|' + $check.TargetPath + '|' + $check.Arguments + '|' + $check.IconLocation)
    }}
}}
"""
    encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr, file=sys.stderr)
        return proc.returncode
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        print(ascii(line))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
