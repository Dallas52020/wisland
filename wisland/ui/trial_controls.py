# -*- coding: utf-8 -*-
"""液态玻璃试片控件（样张用）。

按 glisse 试片右栏的四种控件形态自绘：开关 / 滑块 / 分段 / 按钮。
只用于设置窗「测试」入口里的形态展示，不读写任何配置。
数值取自 glisse 试片：开关 62x26、滑块轨道 6px + 36x24 白色胶囊、分段 5 档、按钮两态。
"""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from .anim import clamp, ease_out
from .theme import W, theme, ui_font
from .widgets import glass_surface, painter, repaint_all

Qt = QtCore.Qt


def _mix(a: QtGui.QColor, b: QtGui.QColor, t: float) -> QtGui.QColor:
    t = clamp(t, 0.0, 1.0)
    return QtGui.QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def _drop(p: QtGui.QPainter, r: QtCore.QRectF, rad: float, alpha: int = 60, dy: float = 2.4) -> None:
    """一层柔和的投影：往上叠两圈递减的暗色，模拟大半径模糊。"""
    p.setPen(Qt.PenStyle.NoPen)
    for i, (spread, a) in enumerate(((2.6, alpha * 0.35), (1.0, alpha * 0.75))):
        p.setBrush(QtGui.QColor(0, 0, 0, int(a)))
        rr = r.adjusted(-spread, -spread + dy * (i + 1) * 0.5, spread, spread + dy * (i + 1) * 0.5)
        p.drawRoundedRect(rr, rad + spread, rad + spread)


class TrialSwitch(QtWidgets.QWidget):
    """glisse 开关：默认 62x26 轨道，白色胶囊拨钮；可改比例 / 绿色 / 玻璃拨钮。"""

    changed = QtCore.Signal(bool)
    OFF_DARK = QtGui.QColor(255, 255, 255, 26)
    OFF_LIGHT = QtGui.QColor(0, 0, 0, 24)

    def __init__(self, on: bool = False, parent=None, w: int = 62, h: int = 26,
                 knob_w: float = 37.0, knob_h: float = 23.0, green: str = "#30d158",
                 glass_knob: bool = False):
        super().__init__(parent)
        self.on = bool(on)
        self.w, self.h = int(w), int(h)
        self.knob_w, self.knob_h = float(knob_w), float(knob_h)
        self.green = QtGui.QColor(green)
        self.glass_knob = bool(glass_knob)
        self.setFixedSize(self.w, self.h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._knob = 1.0 if self.on else 0.0
        self._from = self._knob
        self._to = self._knob
        self._t = 1.0
        self._timer = QtCore.QTimer(self, interval=16, timeout=self._tick)
        theme.changed.connect(self.update)

    def _start(self, to: float) -> None:
        self._from = self._knob
        self._to = float(to)
        self._t = 0.0
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        self._t = min(1.0, self._t + 1.0 / 13.0)
        self._knob = self._from + (self._to - self._from) * ease_out(self._t)
        if self._t >= 1.0:
            self._knob = self._to
            self._timer.stop()
        repaint_all(self)

    def set_on(self, on: bool) -> None:
        if bool(on) != self.on:
            self.on = bool(on)
            self._start(1.0 if self.on else 0.0)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.on = not self.on
            self._start(1.0 if self.on else 0.0)
            self.changed.emit(self.on)
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        w, h = float(self.w), float(self.h)
        r = QtCore.QRectF(0, 0, w, h)
        rad = h / 2.0
        off = self.OFF_DARK if theme.dark else self.OFF_LIGHT
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(off, self.green, self._knob))
        p.drawRoundedRect(r, rad, rad)
        # 只在边缘画内阴影：整块压暗会把 glisse 的亮绿吃掉
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 52), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), max(0.0, rad - 0.6),
                          max(0.0, rad - 0.6))
        p.setPen(Qt.PenStyle.NoPen)
        margin = 1.5
        travel = max(0.0, w - self.knob_w - 2.0 * margin)
        tx = margin + travel * clamp(self._knob, 0.0, 1.0)
        ky = (h - self.knob_h) / 2.0
        tr = QtCore.QRectF(tx, ky, self.knob_w, self.knob_h)
        krad = self.knob_h / 2.0
        _drop(p, tr, krad, alpha=72, dy=2.2)
        if self.glass_knob:
            # 半透明白玻璃拨钮：主体 205 alpha（会透出一点轨道色）+ 外圈镜边 + 斜向提亮
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, 205))
            p.drawRoundedRect(tr, krad, krad)
            g = QtGui.QLinearGradient(tr.left(), tr.top(), tr.right(), tr.bottom())
            g.setColorAt(0.0, QtGui.QColor(255, 255, 255, 64))
            g.setColorAt(0.55, QtGui.QColor(255, 255, 255, 0))
            p.setBrush(QtGui.QBrush(g))
            p.drawRoundedRect(tr.adjusted(1.0, 1.0, -1.0, -1.0), max(0.0, krad - 1.0), max(0.0, krad - 1.0))
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 210), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(tr.adjusted(0.6, 0.6, -0.6, -0.6), max(0.0, krad - 0.6), max(0.0, krad - 0.6))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, 255))
            p.drawRoundedRect(tr, krad, krad)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 150), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(tr.adjusted(0.5, 0.5, -0.5, -0.5), max(0.0, krad - 0.5), max(0.0, krad - 0.5))


class TrialSlider(QtWidgets.QWidget):
    """glisse 滑块：40px 命中高度，6px 细轨 + 36x24 白色胶囊拨钮。"""

    moved = QtCore.Signal(float)

    def __init__(self, value: float = 0.55, parent=None, width: int = 140):
        super().__init__(parent)
        self.value = clamp(value, 0.0, 1.0)
        self.dragging = False
        self.setFixedHeight(40)
        self.setMinimumWidth(width)
        self.setMaximumWidth(max(width, 156))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        theme.changed.connect(self.update)

    def _val_at(self, x: float) -> float:
        inner = max(1.0, self.width() - 32.0)
        return clamp((x - 16.0) / inner, 0.0, 1.0)

    def mousePressEvent(self, e):
        self.dragging = True
        self.value = self._val_at(e.position().x())
        self.moved.emit(self.value)
        repaint_all(self)

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.value = self._val_at(e.position().x())
            self.moved.emit(self.value)
            repaint_all(self)

    def mouseReleaseEvent(self, e):
        self.dragging = False
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        w = float(self.width())
        cy = self.height() / 2.0
        track = QtCore.QRectF(16.0, cy - 3.0, max(1.0, w - 32.0), 6.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, 34) if theme.dark else QtGui.QColor(0, 0, 0, 30))
        p.drawRoundedRect(track, 3.0, 3.0)
        # 已选段
        cx = track.left() + track.width() * self.value
        if cx > track.left() + 0.5:
            p.setBrush(theme.fill())
            p.drawRoundedRect(QtCore.QRectF(track.left(), track.top(), cx - track.left(), 6.0), 3.0, 3.0)
        # 白色胶囊拨钮 36x24
        left = clamp(cx - 18.0, 0.0, max(0.0, w - 36.0))
        tr = QtCore.QRectF(left, cy - 12.0, 36.0, 24.0)
        _drop(p, tr, 12.0, alpha=66, dy=2.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, 255))
        p.drawRoundedRect(tr, 12.0, 12.0)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 150), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(tr.adjusted(0.5, 0.5, -0.5, -0.5), 11.5, 11.5)


class TrialSegmented(QtWidgets.QWidget):
    """glisse 分段：细轨 + 玻璃选中块，选中块弹性滑动。"""

    changed = QtCore.Signal(int)

    def __init__(self, items: list[str], parent=None, height: int = 28):
        super().__init__(parent)
        self.items = list(items)
        self.index = 0
        self.pos_ = 0.0
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        fm = QtGui.QFontMetrics(ui_font(12, W.Medium))
        self.setMinimumWidth(sum(fm.horizontalAdvance(t) + 22 for t in self.items))
        self._timer = QtCore.QTimer(self, interval=16, timeout=self._tick)
        theme.changed.connect(self.update)

    def set_index(self, i: int, emit: bool = False, animate: bool = True) -> None:
        i = int(clamp(i, 0, len(self.items) - 1))
        if i != self.index:
            self.index = i
            if animate:
                self._timer.start()
            else:
                self.pos_ = float(i)
                self.update()
            if emit:
                self.changed.emit(i)

    def _tick(self) -> None:
        target = float(self.index)
        self.pos_ += (target - self.pos_) * 0.35
        if abs(target - self.pos_) < 0.002:
            self.pos_ = target
            self._timer.stop()
        repaint_all(self)

    def mouseReleaseEvent(self, e):
        n = max(1, len(self.items))
        idx = int(clamp(e.position().x() / max(1.0, self.width() / n), 0, n - 1))
        self.set_index(idx, emit=True)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        rad = r.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, 16) if theme.dark else QtGui.QColor(0, 0, 0, 16))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        n = max(1, len(self.items))
        cw = (r.width() - 8.0) / n
        sel = QtCore.QRectF(4.0 + cw * self.pos_, 4.0, cw, r.height() - 8.0)
        glass_surface(p, sel, sel.height() / 2.0, boost=0.06)
        p.setFont(ui_font(12, W.Medium))
        for i, t in enumerate(self.items):
            cell = QtCore.QRectF(4.0 + cw * i, 0.0, cw, r.height())
            p.setPen(theme.text(0.96) if i == self.index else theme.text(0.55))
            p.drawText(cell, Qt.AlignmentFlag.AlignCenter, t)


class TrialButton(QtWidgets.QWidget):
    """glisse 按钮：实心（白底深字）与次级（玻璃底白字）两种。"""

    clicked = QtCore.Signal()
    FILLED = "filled"
    SECONDARY = "secondary"

    def __init__(self, text: str, kind: str = SECONDARY, parent=None, height: int = 32):
        super().__init__(parent)
        self.text = text
        self.kind = kind
        self._hover = 0.0
        self.setFixedHeight(height)
        fm = QtGui.QFontMetrics(ui_font(12.5, W.Medium))
        self.setMinimumWidth(fm.horizontalAdvance(text) + 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        theme.changed.connect(self.update)

    def enterEvent(self, e):
        self._hover = 1.0
        repaint_all(self)

    def leaveEvent(self, e):
        self._hover = 0.0
        repaint_all(self)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = r.height() / 2.0
        if self.kind == self.FILLED:
            base = QtGui.QColor(255, 255, 255, 242) if theme.dark else QtGui.QColor(20, 20, 24, 240)
            _drop(p, r, rad, alpha=46, dy=2.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(base)
            p.drawRoundedRect(r, rad, rad)
            p.setPen(QtGui.QColor(20, 20, 24) if theme.dark else QtGui.QColor(248, 248, 250))
        else:
            glass_surface(p, r, rad, boost=0.10 * self._hover)
            p.setPen(theme.text(0.92))
        p.setFont(ui_font(12.5, W.Medium))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text)
