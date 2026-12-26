# -*- coding: utf-8 -*-
"""设置页 iOS 风格线性图标：Qt 原生矢量绘制，不依赖图标字体。"""
from __future__ import annotations

import math

from PySide6 import QtCore, QtGui

VIEW = 24.0
INSET = 0.70
STROKE = 1.6


def _pen(color: QtGui.QColor, width: float) -> QtGui.QPen:
    pen = QtGui.QPen(color, width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    return pen


def _line(p: QtGui.QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    p.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))


def _sun(p: QtGui.QPainter) -> None:
    p.drawEllipse(QtCore.QPointF(12.0, 12.0), 4.2, 4.2)
    for i in range(8):
        angle = math.radians(i * 45.0)
        c, s = math.cos(angle), math.sin(angle)
        _line(p, 12.0 + 7.0 * c, 12.0 + 7.0 * s,
              12.0 + 9.5 * c, 12.0 + 9.5 * s)


def _apps(p: QtGui.QPainter) -> None:
    for x in (4.0, 14.0):
        for y in (4.0, 14.0):
            p.drawRoundedRect(QtCore.QRectF(x, y, 6.0, 6.0), 1.4, 1.4)


def _pointer(p: QtGui.QPainter) -> None:
    path = QtGui.QPainterPath(QtCore.QPointF(5.0, 3.0))
    path.lineTo(19.0, 11.0)
    path.lineTo(13.0, 13.0)
    path.lineTo(17.0, 19.0)
    path.lineTo(14.0, 21.0)
    path.lineTo(10.0, 14.0)
    path.lineTo(6.0, 18.0)
    path.closeSubpath()
    p.drawPath(path)


def _music(p: QtGui.QPainter) -> None:
    stems = QtGui.QPainterPath(QtCore.QPointF(9.0, 18.0))
    stems.lineTo(9.0, 6.0)
    stems.lineTo(19.0, 4.0)
    stems.lineTo(19.0, 16.0)
    p.drawPath(stems)
    _line(p, 9.0, 9.0, 19.0, 7.0)
    p.drawEllipse(QtCore.QPointF(6.5, 18.0), 2.5, 2.2)
    p.drawEllipse(QtCore.QPointF(16.5, 16.0), 2.5, 2.2)


def _gear(p: QtGui.QPainter) -> None:
    path = QtGui.QPainterPath()
    step = math.tau / 8.0
    for tooth in range(8):
        for offset, radius in ((-0.50, 8.1), (-0.27, 10.0), (0.27, 10.0), (0.50, 8.1)):
            angle = tooth * step + offset * step - math.pi / 2.0
            point = QtCore.QPointF(12.0 + radius * math.cos(angle),
                                   12.0 + radius * math.sin(angle))
            if tooth == 0 and offset == -0.50:
                path.moveTo(point)
            else:
                path.lineTo(point)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(QtCore.QPointF(12.0, 12.0), 3.2, 3.2)


def _cpu(p: QtGui.QPainter) -> None:
    p.drawRoundedRect(QtCore.QRectF(5.0, 5.0, 14.0, 14.0), 2.0, 2.0)
    p.drawRoundedRect(QtCore.QRectF(9.0, 9.0, 6.0, 6.0), 1.0, 1.0)
    for pos in (8.0, 12.0, 16.0):
        _line(p, pos, 2.0, pos, 5.0)
        _line(p, pos, 19.0, pos, 22.0)
        _line(p, 2.0, pos, 5.0, pos)
        _line(p, 19.0, pos, 22.0, pos)


def _sliders(p: QtGui.QPainter) -> None:
    for y, cx in ((6.0, 9.0), (12.0, 15.0), (18.0, 7.0)):
        _line(p, 3.0, y, cx - 2.3, y)
        _line(p, cx + 2.3, y, 21.0, y)
        p.drawEllipse(QtCore.QPointF(cx, y), 2.3, 2.3)


def _card(p: QtGui.QPainter) -> None:
    p.drawRoundedRect(QtCore.QRectF(4.0, 5.5, 16.0, 13.0), 4.0, 4.0)
    _line(p, 8.0, 8.0, 16.0, 8.0)
    _line(p, 8.0, 16.0, 16.0, 16.0)


def _info(p: QtGui.QPainter) -> None:
    p.drawEllipse(QtCore.QPointF(12.0, 12.0), 8.6, 8.6)
    p.drawEllipse(QtCore.QPointF(12.0, 8.1), 1.0, 1.0)
    _line(p, 12.0, 11.2, 12.0, 16.6)


def _report(p: QtGui.QPainter) -> None:
    """报告问题：带感叹号的对话气泡。"""
    p.drawRoundedRect(QtCore.QRectF(3.8, 4.4, 16.4, 12.2), 3.4, 3.4)
    _line(p, 8.6, 16.6, 7.2, 20.2)
    _line(p, 7.2, 20.2, 12.0, 16.6)
    _line(p, 12.0, 7.8, 12.0, 12.2)
    p.drawEllipse(QtCore.QPointF(12.0, 14.5), 0.9, 0.9)


def _update(p: QtGui.QPainter) -> None:
    rect = QtCore.QRectF(4.4, 4.4, 15.2, 15.2)
    path = QtGui.QPainterPath()
    path.arcMoveTo(rect, 65.0)
    path.arcTo(rect, 65.0, 250.0)
    p.drawPath(path)
    cx = cy = 12.0
    r = 7.6
    a = math.radians(65.0)
    x = cx + r * math.cos(a)
    y = cy - r * math.sin(a)
    tx, ty = -math.sin(a), -math.cos(a)
    nx, ny = math.cos(a), -math.sin(a)
    ln = 2.4
    p.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x + tx * ln + nx * ln * 0.85, y + ty * ln + ny * ln * 0.85))
    p.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x + tx * ln - nx * ln * 0.85, y + ty * ln - ny * ln * 0.85))


def _mount(p: QtGui.QPainter) -> None:
    """BALL_AVAILABLE: 功能挂载图标——中间胶囊 + 左右两颗灵动球。"""
    p.drawRoundedRect(QtCore.QRectF(7.2, 9.2, 9.6, 5.6), 2.8, 2.8)
    p.drawEllipse(QtCore.QPointF(3.6, 12.0), 1.8, 1.8)
    p.drawEllipse(QtCore.QPointF(20.4, 12.0), 1.8, 1.8)


def _home(p: QtGui.QPainter) -> None:
    """HOME_CUSTOM: 主页分类图标（房屋）。"""
    path = QtGui.QPainterPath(QtCore.QPointF(3.6, 11.4))
    path.lineTo(12.0, 4.2)
    path.lineTo(20.4, 11.4)
    p.drawPath(path)
    p.drawRoundedRect(QtCore.QRectF(6.0, 10.8, 12.0, 9.2), 1.8, 1.8)
    p.drawRoundedRect(QtCore.QRectF(10.0, 14.4, 4.0, 5.6), 1.2, 1.2)


def _button(p: QtGui.QPainter) -> None:
    p.drawRoundedRect(QtCore.QRectF(4.5, 7.5, 15.0, 9.0), 3.0, 3.0)
    _line(p, 9.0, 12.0, 15.0, 12.0)


def _capsule(p: QtGui.QPainter) -> None:
    p.drawRoundedRect(QtCore.QRectF(2.8, 7.5, 18.4, 9.0), 4.5, 4.5)
    p.drawEllipse(QtCore.QPointF(8.0, 12.0), 0.9, 0.9)
    p.drawEllipse(QtCore.QPointF(12.0, 12.0), 0.9, 0.9)
    p.drawEllipse(QtCore.QPointF(16.0, 12.0), 0.9, 0.9)


def _island(p: QtGui.QPainter) -> None:
    p.drawRoundedRect(QtCore.QRectF(2.8, 7.5, 18.4, 9.0), 4.5, 4.5)
    _line(p, 8.5, 12.0, 15.5, 12.0)


def _clock(p: QtGui.QPainter) -> None:
    """CLOCK_ENTRY: 时钟入口图标（圆环 + 时分针）。"""
    p.drawEllipse(QtCore.QPointF(12.0, 12.0), 8.4, 8.4)
    _line(p, 12.0, 12.0, 12.0, 7.0)
    _line(p, 12.0, 12.0, 15.6, 14.2)


def _weather(p: QtGui.QPainter) -> None:
    """FUNC_ENTRY: 天气入口图标（太阳 + 云）。"""
    p.drawEllipse(QtCore.QPointF(8.0, 8.2), 2.9, 2.9)
    for i in range(8):
        angle = math.radians(i * 45.0)
        c, s = math.cos(angle), math.sin(angle)
        _line(p, 8.0 + 4.4 * c, 8.2 + 4.4 * s, 8.0 + 5.8 * c, 8.2 + 5.8 * s)
    p.drawRoundedRect(QtCore.QRectF(6.4, 13.8, 11.6, 4.8), 2.4, 2.4)
    p.drawEllipse(QtCore.QPointF(10.2, 14.2), 2.5, 2.5)
    p.drawEllipse(QtCore.QPointF(14.6, 14.8), 2.1, 2.1)


def _date(p: QtGui.QPainter) -> None:
    """FUNC_ENTRY: 日期入口图标（日历）。"""
    p.drawRoundedRect(QtCore.QRectF(4.4, 5.4, 15.2, 14.2), 2.2, 2.2)
    _line(p, 4.4, 9.6, 19.6, 9.6)
    _line(p, 8.2, 3.6, 8.2, 6.8)
    _line(p, 15.8, 3.6, 15.8, 6.8)
    p.drawEllipse(QtCore.QPointF(8.8, 13.6), 1.0, 1.0)
    p.drawEllipse(QtCore.QPointF(12.0, 13.6), 1.0, 1.0)
    p.drawEllipse(QtCore.QPointF(15.2, 13.6), 1.0, 1.0)


def _chevron_right(p: QtGui.QPainter) -> None:
    path = QtGui.QPainterPath(QtCore.QPointF(9.0, 5.0))
    path.lineTo(16.0, 12.0)
    path.lineTo(9.0, 19.0)
    p.drawPath(path)


def _chevron_left(p: QtGui.QPainter) -> None:
    path = QtGui.QPainterPath(QtCore.QPointF(15.0, 5.0))
    path.lineTo(8.0, 12.0)
    path.lineTo(15.0, 19.0)
    p.drawPath(path)


def _close(p: QtGui.QPainter) -> None:
    _line(p, 6.0, 6.0, 18.0, 18.0)
    _line(p, 18.0, 6.0, 6.0, 18.0)


ICONS = {
    "sun": _sun,
    "apps": _apps,
    "home": _home,
    "mount": _mount,
    "clock": _clock,
    "weather": _weather,
    "date": _date,
    "pointer": _pointer,
    "music": _music,
    "gear": _gear,
    "cpu": _cpu,
    "sliders": _sliders,
    "card": _card,
    "button": _button,
    "capsule": _capsule,
    "island": _island,
    "info": _info,
    "report": _report,
    "update": _update,
    "chevron_right": _chevron_right,
    "chevron_left": _chevron_left,
    "close": _close,
}


def draw_icon(painter: QtGui.QPainter, name: str, rect: QtCore.QRectF,
              color: QtGui.QColor, stroke_width: float | None = None) -> None:
    """在目标矩形内居中绘制 24×24 图标；线宽随实际尺寸与 DPR 缩放。"""
    fn = ICONS.get(name)
    if fn is None:
        raise KeyError(f"unknown vector icon: {name}")
    target = QtCore.QRectF(rect)
    painter.save()
    try:
        side = min(target.width(), target.height())
        scale = side * INSET / VIEW if side > 0.0 else 0.0
        if scale <= 0.0:
            return
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.translate(target.center())
        painter.scale(scale, scale)
        painter.translate(-VIEW / 2.0, -VIEW / 2.0)
        width = STROKE if stroke_width is None else max(0.1, float(stroke_width))
        painter.setPen(_pen(color, width))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        fn(painter)
    finally:
        painter.restore()


__all__ = ["ICONS", "draw_icon"]
