# -*- coding: utf-8 -*-
"""录屏页：开始 / 停止录制、实时时长、打开视频文件夹。"""
from __future__ import annotations

import time

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.config import DATA_DIR
from ..containers import button_path, button_size, capsule_path, capsule_size, grid_step
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import Hoverable, Label, hbox, painter, vbox
from .base import Page

Qt = QtCore.Qt


class RecordGlyphButton(Hoverable):
    """iPhone 风格录屏图标：外圆环 + 中心实心圆点，录制中变红；3×3 格正圆按钮容器。"""
    def __init__(self, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(button_size(), button_size())
        self.recording = False
        if tip:
            self.setToolTip(tip)

    def set_recording(self, on: bool):
        if on != self.recording:
            self.recording = on
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        base = QtGui.QColor(theme.card(1.0 + 0.5 * self._hover.x))
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(base)
        p.drawPath(button_path(r))  # CONTAINER_SHAPE: 按钮 = 3×3 格正圆
        color = QtGui.QColor("#ff453a")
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

class ScreenshotGlyphButton(Hoverable):
    """截屏按钮：3×3 格正圆容器，使用截图图标，点击启动截图工具。"""
    def __init__(self, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(button_size(), button_size())
        if tip:
            self.setToolTip(tip)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        base = QtGui.QColor(theme.card(1.0 + 0.5 * self._hover.x))
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(base)
        p.drawPath(button_path(r))
        p.setFont(icon_font(24))
        p.setPen(theme.text(0.95))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, G.SNIP)


class AudioGlyphButton(Hoverable):
    """录音按钮：3×3 格正圆容器，中心麦克风图标；录音中变红。"""
    def __init__(self, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(button_size(), button_size())
        self.recording = False
        if tip:
            self.setToolTip(tip)

    def set_recording(self, on: bool):
        if on != self.recording:
            self.recording = on
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        base = QtGui.QColor(theme.card(1.0 + 0.5 * self._hover.x))
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(base)
        p.drawPath(button_path(r))
        p.setFont(icon_font(24))
        p.setPen(QtGui.QColor("#ff453a") if self.recording else theme.text(0.95))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, G.LIVE)


class RecordCapsuleButton(Hoverable):
    """打开视频文件夹：3×7 格横向胶囊按钮（左右两侧半圆）。"""
    def __init__(self, text: str, glyph: str = G.OPEN, tip: str = "", parent=None):
        super().__init__(parent)
        self.text = text
        self.glyph = glyph
        self.setFixedSize(*capsule_size())
        if tip:
            self.setToolTip(tip)

    def sync_size(self):
        w, h = capsule_size()
        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(theme.card(1.0 + 0.6 * self._hover.x)))
        p.drawPath(capsule_path(r))  # CONTAINER_SHAPE: 胶囊 = 3×7 格横向半圆端
        p.setPen(theme.text(0.92))
        fg_font = ui_font(12.5, W.Medium)
        fm = QtGui.QFontMetrics(fg_font)
        text = fm.elidedText(self.text, Qt.TextElideMode.ElideRight, int(r.width() - 24))
        icon_w, gap = 16.0, 4.0
        total = icon_w + gap + fm.horizontalAdvance(text)
        x = r.center().x() - total / 2.0
        if self.glyph:
            p.setFont(icon_font(14))
            p.drawText(QtCore.QRectF(x, r.y(), icon_w, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
            x += icon_w + gap
        p.setFont(fg_font)
        p.drawText(QtCore.QRectF(x, r.y(), total, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class RecordPage(Page):
    key, glyph, title, height = "record", G.MONITOR, "录屏与截屏", 230
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        self._start = 0.0
        self._audio_start = 0.0
        self._video_running = False
        self._audio_running = False
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

        self.big = RecordGlyphButton(tip="开始录屏")
        self.big.clicked.connect(self._toggle)
        self.shot = ScreenshotGlyphButton(tip="截屏（Ctrl+Alt+A）")
        self.shot.clicked.connect(self._screenshot)
        self.audio = AudioGlyphButton(tip="开始录音")
        self.audio.clicked.connect(self._toggle_audio)
        # RECORD_INIT_EMPTY: 初始不显示占位文字，仅在录制/结果/错误时显示状态
        self.status = Label("", 13, W.Medium, level=2,
                            align=QtCore.Qt.AlignmentFlag.AlignCenter)
        self.folder = RecordCapsuleButton("打开录制文件夹", G.OPEN)
        self.folder.clicked.connect(self._open_folder)

        rec = self.ctx.recorder
        rec.running_changed.connect(self._on_state)
        rec.finished.connect(self._on_done)
        rec.error.connect(self._on_error)
        arec = getattr(self.ctx, "audio_recorder", None)
        if arec is not None:
            arec.running_changed.connect(self._on_audio_state)
            arec.finished.connect(self._on_audio_done)
            arec.error.connect(self._on_error)

        # TOP4: 首行（大按钮）从页面顶部开始排，不再纵向居中
        # RECORD_BTN_GRID: 按钮由左侧留白推到网格线（与其它页面首列一致）
        # RECORD_CAPSULE_RIGHT: 文件夹胶囊在录屏按钮右侧，间隔 1 格
        _m = max(0, grid_step() - 12)
        self._st = grid_step()
        self.status.setFixedHeight(self._st)
        self._gap = QtWidgets.QWidget()
        self._gap.setFixedWidth(self._st)
        self._gap2 = QtWidgets.QWidget()
        self._gap2.setFixedWidth(self._st)
        self._gap3 = QtWidgets.QWidget()
        self._gap3.setFixedWidth(self._st)
        self._row_top = hbox(self.big, self._gap, self.shot, self._gap2, self.audio, self._gap3,
                             self.folder, None,
                             margins=(_m, 0, 0, 0), spacing=0)
        self._status_box = QtWidgets.QWidget()
        self._status_box.setLayout(hbox((self.status, 1), margins=(_m, 0, _m, 0)))
        self._status_box.hide()
        self.setLayout(vbox(self._row_top, self._status_box, None, spacing=self._st))

    def _set_status(self, text: str):
        text = text or ""
        self.status.setText(text)
        self._status_box.setVisible(bool(text))
        self.schedule_fit()

    def _snap_grid(self):
        st = grid_step()
        btn = button_size()
        if self.big.width() != btn or self.big.height() != btn:
            self.big.setFixedSize(btn, btn)
        if self.shot.width() != btn or self.shot.height() != btn:
            self.shot.setFixedSize(btn, btn)
        if self.audio.width() != btn or self.audio.height() != btn:
            self.audio.setFixedSize(btn, btn)
        self.folder.sync_size()
        if st != self._st:
            self._st = st
            self._gap.setFixedWidth(st)
            self._gap2.setFixedWidth(st)
            self._gap3.setFixedWidth(st)
            self.status.setFixedHeight(st)
            m = max(0, st - 12)
            self._row_top.setContentsMargins(m, 0, 0, 0)
            self._status_box.layout().setContentsMargins(m, 0, m, 0)
            self.layout().setSpacing(st)

    def on_show(self):
        super().on_show()
        self._snap_grid()

    def _toggle(self):
        rec = self.ctx.recorder
        if rec.running:
            rec.stop()
            return
        ok, msg = rec.available()
        if not ok:
            self._set_status(msg)
            return
        self._start = time.monotonic()
        rec.start()

    def _toggle_audio(self):
        rec = getattr(self.ctx, "audio_recorder", None)
        if rec is None:
            self._set_status("缺少录音组件")
            return
        if rec.running:
            rec.stop()
            return
        ok, msg = rec.available()
        if not ok:
            self._set_status(msg)
            return
        self._audio_start = time.monotonic()
        rec.start()

    def _screenshot(self):
        fn = getattr(self.ctx, "start_screenshot", None)
        if callable(fn):
            fn()

    def _refresh_record_status(self):
        now = time.monotonic()
        parts = []
        if self._video_running:
            sec = int(now - self._start)
            parts.append("录屏中 %02d:%02d" % (sec // 60, sec % 60))
        if self._audio_running:
            sec = int(now - self._audio_start)
            parts.append("录音中 %02d:%02d" % (sec // 60, sec % 60))
        if parts:
            self._set_status(" · ".join(parts))
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def _on_state(self, on: bool):
        self._video_running = bool(on)
        if on:
            self.big.set_recording(True)
            self.big.setToolTip("停止录屏")
            self._start = time.monotonic()
        else:
            self.big.set_recording(False)
            self.big.setToolTip("开始录屏")
        self._refresh_record_status()

    def _on_audio_state(self, on: bool):
        self._audio_running = bool(on)
        if on:
            self.audio.set_recording(True)
            self.audio.setToolTip("停止录音")
            self._audio_start = time.monotonic()
        else:
            self.audio.set_recording(False)
            self.audio.setToolTip("开始录音")
        self._refresh_record_status()

    def _tick(self):
        self._refresh_record_status()

    def _on_done(self, p: str):
        if not self._audio_running:
            self._set_status("录屏已保存，点右侧打开文件夹")

    def _on_audio_done(self, p: str):
        if not self._video_running:
            self._set_status("录音已保存，点右侧打开文件夹")

    def _on_error(self, msg: str):
        self._set_status(msg)

    def _open_folder(self):
        folder = DATA_DIR / "recordings"
        folder.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
