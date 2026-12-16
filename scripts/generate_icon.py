# -*- coding: utf-8 -*-
"""Generate pixel-art assets/whisland.ico and assets/whisland.png with the bundled PySide6 runtime."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6 import QtCore, QtGui

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)

PALETTE = {
    ".": None,
    "o": "#1D3B8B",
    "h": "#8CC8FF",
    "t": "#6BB5FF",
    "b": "#4F8CFF",
    "d": "#3470E8",
    "k": "#2857C8",
    "w": "#FFFFFF",
    "s": "#CFE1FF",
    "e": "#1D3B8B",
}


def _sprite_32() -> list[str]:
    rows = [["." for _ in range(32)] for _ in range(32)]
    steps = {2: (8, 23), 3: (6, 25), 4: (5, 26), 5: (3, 28), 6: (2, 29),
             25: (2, 29), 26: (3, 28), 27: (5, 26), 28: (6, 25), 29: (8, 23)}
    for y in range(2, 30):
        x0, x1 = steps.get(y, (2, 29))
        for x in range(x0, x1 + 1):
            rows[y][x] = "o"
    for y in range(3, 29):
        x0, x1 = steps.get(y, (2, 29))
        fill = "t" if y <= 8 else ("b" if y <= 19 else ("d" if y <= 26 else "k"))
        for x in range(x0 + 1, x1):
            rows[y][x] = fill
    for y in (3, 4):
        for x in range(8 if y == 3 else 6, 17):
            if rows[y][x] in ("t", "b"):
                rows[y][x] = "h"

    def put(coords, ch):
        for x, y in coords:
            assert 0 <= x < 32 and 0 <= y < 32
            rows[y][x] = ch

    body = []
    for y, x0, x1 in ((11, 12, 17), (12, 10, 20), (13, 10, 21), (14, 10, 23),
                      (15, 9, 24), (16, 9, 24), (17, 9, 24), (18, 9, 23),
                      (19, 10, 22), (20, 11, 20), (21, 13, 18)):
        body.extend((x, y) for x in range(x0, x1 + 1))
    tail = [(5, 11), (6, 11), (7, 11), (8, 12), (9, 13),
            (5, 20), (6, 20), (7, 20), (8, 19), (9, 18)]
    put(body + tail, "w")
    put([(x, 19) for x in range(12, 20)] + [(x, 20) for x in range(13, 19)], "s")
    put([(20, 15), (21, 15)], "e")
    put([(18, 5), (19, 5), (18, 6), (19, 6), (14, 7), (14, 8), (22, 7), (22, 8)], "w")
    return ["".join(r) for r in rows]


def _sprite_16() -> list[str]:
    rows = [["." for _ in range(16)] for _ in range(16)]
    steps = {1: (4, 11), 2: (2, 13), 13: (2, 13), 14: (4, 11)}
    for y in range(1, 15):
        x0, x1 = steps.get(y, (1, 14))
        for x in range(x0, x1 + 1):
            rows[y][x] = "o"
    for y in range(2, 14):
        x0, x1 = steps.get(y, (1, 14))
        fill = "t" if y <= 5 else ("b" if y <= 9 else "d")
        for x in range(x0 + 1, x1):
            rows[y][x] = fill

    def put(coords, ch):
        for x, y in coords:
            rows[y][x] = ch

    put([(6, 7), (7, 7), (8, 7), (9, 7),
         (5, 8), (6, 8), (7, 8), (8, 8), (9, 8), (10, 8), (11, 8), (12, 8),
         (5, 9), (6, 9), (7, 9), (8, 9), (9, 9), (10, 9), (11, 9), (12, 9),
         (6, 10), (7, 10), (8, 10), (9, 10), (10, 10),
         (3, 7), (4, 7), (4, 8), (3, 10), (4, 9)], "w")
    put([(10, 8)], "e")
    put([(9, 4), (8, 5), (10, 5)], "w")
    return ["".join(r) for r in rows]


def _render_sprite(sprite: list[str], size: int) -> QtGui.QImage:
    img = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
    grid = len(sprite)
    p.scale(size / grid, size / grid)
    for y, row in enumerate(sprite):
        for x, ch in enumerate(row):
            color = PALETTE[ch]
            if color:
                p.fillRect(x, y, 1, 1, QtGui.QColor(color))
    p.end()
    return img


def _png_bytes(img: QtGui.QImage) -> bytes:
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, "PNG"):
        raise RuntimeError("Failed to encode PNG")
    return bytes(buf.data())


def write_ico(path: Path, images: list[QtGui.QImage]) -> None:
    entries = []
    blobs = []
    offset = 6 + 16 * len(images)
    for img in images:
        blob = _png_bytes(img)
        w = 0 if img.width() >= 256 else img.width()
        h = 0 if img.height() >= 256 else img.height()
        entries.append(struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset))
        blobs.append(blob)
        offset += len(blob)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(images)) + b"".join(entries) + b"".join(blobs))


def main() -> int:
    QtGui.QGuiApplication.instance() or QtGui.QGuiApplication(sys.argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s32, s16 = _sprite_32(), _sprite_16()
    images = []
    for n in SIZES:
        master = _render_sprite(s16 if n <= 24 else s32, n)
        scaled = master.scaled(n, n, QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                               QtCore.Qt.TransformationMode.FastTransformation)
        images.append(scaled)
    write_ico(OUT_DIR / "whisland.ico", images)
    images[-1].save(str(OUT_DIR / "whisland.png"))
    print(f"Wrote {OUT_DIR / 'whisland.ico'} ({(OUT_DIR / 'whisland.ico').stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
