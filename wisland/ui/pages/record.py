# -*- coding: utf-8 -*-
"""录屏页：开始 / 停止录制、实时时长、打开视频文件夹。"""
from __future__ import annotations

import time

from PySide6 import QtCore, QtGui

from ...core.config import DATA_DIR
from ..theme import G, W, theme
from ..widgets import Hoverable, Label, PillButton, painter, vbox
from .base import Page


class RecordGlyphButton(Hoverable):
    """iPhone 风格录屏图标：外圆环 + 中心实心圆点，录制中变红。"""
    def __init__(self, size: int = 64, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(int(size * 1.5), size)
        self.recording = False
        if tip:
            self.setToolTip(tip)

    def set_recording(self, on: bool):
        if on != self.recording:
            self.recording = on
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(2, 2, -2, -2)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        radius = min(r.height() * 0.28, 18.0)
        base = QtGui.QColor(theme.card(1.0 + 0.5 * self._hover.x))
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(base)
        p.drawRoundedRect(r, radius, radius)
        color = QtGui.QColor("#ff453a") if self.recording else QtGui.QColor(theme.text(0.95))
        c = r.center()
        outer = min(r.width(), r.height()) * 0.30
        inner = outer * 0.44
        pen = QtGui.QPen(color)
        pen.setWidthF(max(2.2, outer * 0.16))
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, outer, outer)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(c, inner, inner)

class RecordPage(Page):
    key, glyph, title, height = "record", G.MONITOR, "录屏", 230
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        self._start = 0.0
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

        self.big = RecordGlyphButton(size=64, tip="开始录屏")
        self.big.clicked.connect(self._toggle)
        self.status = Label("准备就绪", 13, W.Medium, level=2,
                            align=QtCore.Qt.AlignmentFlag.AlignCenter)
        self.folder = PillButton("打开视频文件夹", G.OPEN)
        self.folder.clicked.connect(self._open_folder)

        rec = self.ctx.recorder
        rec.running_changed.connect(self._on_state)
        rec.finished.connect(self._on_done)
        rec.error.connect(self._on_error)

        # TOP4: 首行（大按钮）从页面顶部开始排，不再纵向居中
        self.setLayout(vbox(self.big, self.status, self.folder, None, spacing=12))

    def _toggle(self):
        rec = self.ctx.recorder
        if rec.running:
            rec.stop()
            return
        ok, msg = rec.available()
        if not ok:
            self.status.setText(msg)
            return
        self._start = time.monotonic()
        rec.start()

    def _on_state(self, on: bool):
        if on:
            self.big.set_recording(True)
            self.big.setToolTip("停止录屏")
            self.status.setText("录制中 00:00")
            self.timer.start()
        else:
            self.big.set_recording(False)
            self.big.setToolTip("开始录屏")
            self.timer.stop()

    def _tick(self):
        sec = int(time.monotonic() - self._start)
        self.status.setText("录制中 %02d:%02d" % (sec // 60, sec % 60))

    def _on_done(self, p: str):
        self.status.setText("已保存，点下方打开文件夹")

    def _on_error(self, msg: str):
        self.status.setText(msg)

    def _open_folder(self):
        folder = DATA_DIR / "recordings"
        folder.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
