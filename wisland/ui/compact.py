# -*- coding: utf-8 -*-
"""收起状态的内容（直接画在灵动岛上，不用子控件）。

三种内容，优先级：临时活动 > 正在播放 > 常态（时间 + 天气 + 未读小圆点）。
"""
from __future__ import annotations

import math
import time

from PySide6 import QtCore, QtGui

from ..core.config import cfg
from .anim import clamp, ease_out
from .theme import KIND_COLORS, G, W, icon_font, theme, ui_font
from .widgets import rounded_pixmap

Qt = QtCore.Qt
H_IDLE = 34
H_MEDIA = 36
H_DROP = 80         # STATION_DRAG_HINT: 拖动文件时的灵动胶囊高度
W_DROP = 340        # STATION_DRAG_HINT: 拖动文件时的灵动胶囊宽度
H_ACT = 40
H_SUB = 60          # 实时字幕：上日语、下中文两行
SUB_HOLD_S = 7.0    # 最后一句字幕之后保留多久再回到原来的视图
W_TEXT = 640        # 显示歌词 / 实时字幕时的胶囊宽度（约为普通收起态的 3 倍）
# BALL_MOUNT: 可挂载功能（首版：时钟 / 天气 / 日期 / 音乐）
FUNC_ORDER = ["clock", "weather", "date", "music"]
FUNC_NAMES = {"clock": "时钟", "weather": "天气", "date": "日期", "music": "音乐"}
FUNC_PAGES = {"clock": None, "weather": "weather", "date": None, "music": "music"}
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def clock_ampm() -> bool:
    return bool(cfg.get("island.clock_ampm", False))


def clock_hms(lt=None, secs: bool = True, ampm: bool | None = None) -> str:
    """CLOCK_AMPM: 时钟文本；ampm=True 时输出 12 小时制 + AM/PM。"""
    lt = lt or time.localtime()
    if ampm is None:
        ampm = clock_ampm()
    if not ampm:
        return time.strftime("%H:%M:%S" if secs else "%H:%M", lt)
    h = lt.tm_hour % 12 or 12
    txt = f"{h}:{lt.tm_min:02d}" + (f":{lt.tm_sec:02d}" if secs else "")
    return txt + (" AM" if lt.tm_hour < 12 else " PM")


# CLOCK_BALL_STYLES: 时钟灵动球可选样式（id, 名称）——设置页用圆角正方形预览
CLOCK_BALL_STYLES = [
    ("digits", "纯数字"),
    ("digits_sec", "数字+秒"),
    ("ring", "秒环"),
    ("bar", "秒条"),
    ("mix", "混合"),
    ("pointer", "纯指针"),
    ("pointer_sec", "秒针"),
    ("pointer_tick", "刻度指针"),
]
CLOCK_BALL_IDS = [s for s, _ in CLOCK_BALL_STYLES]

# WEATHER_MOUNT: 天气挂载可选显示项（id, 名称）——天气状况与城市名称固定显示，其余在设置中选择
WEATHER_ITEMS = [
    ("aqi", "空气质量"),
    ("humidity", "湿度"),
    ("rain", "雨"),
    ("temp", "气温"),
    ("uv", "紫外线指数"),
    ("wind", "风"),
]
WEATHER_ITEM_IDS = [k for k, _ in WEATHER_ITEMS]
WEATHER_DEFAULT_ITEMS = ["temp"]
WEATHER_TEMP_RANGE = (-10.0, 42.0)   # WEATHER_TEMP_BALL: 气温圆弧标尺范围（°C，冷端→热端）


def island_edge_width() -> float:
    """ISLAND_EDGE: 灵动岛与灵动球共用边缘白边粗细（px，0–6）。"""
    try:
        width = float(cfg.get("ui.island_edge_width", 1.2))
    except (TypeError, ValueError):
        width = 1.2
    return max(0.0, min(6.0, width))


def _ball_opaque_color() -> QtGui.QColor:
    """灵动球纯色底（与 CompactView._ball_flat_color 同一算法），用作圆弧上圆点的描边底色。"""
    def opaque(c):
        if c.alpha() >= 255:
            return QtGui.QColor(c.red(), c.green(), c.blue())
        u = 0 if theme.dark else 255
        a = c.alphaF()
        return QtGui.QColor(round(c.red() * a + u * (1 - a)),
                            round(c.green() * a + u * (1 - a)),
                            round(c.blue() * a + u * (1 - a)))

    col = opaque(theme.tint())
    g2 = theme.pal.get("tint2")
    if g2:
        c2 = opaque(QtGui.QColor(*g2))
        col = QtGui.QColor(round((col.red() + c2.red()) / 2),
                           round((col.green() + c2.green()) / 2),
                           round((col.blue() + c2.blue()) / 2))
    return col


WEATHER_SUN_COLOR = "#fdd605"
WEATHER_CLOUD_COLOR = "#dce4ee"
WEATHER_CLOUD_BACK_COLOR = "#98a7b9"
WEATHER_RAIN_COLOR = "#53b8ff"
WEATHER_MOON_COLOR = "#e8edf5"


def _draw_weather_sun(p: QtGui.QPainter, cx: float, cy: float, r: float,
                      ray_in: float, ray_out: float, lw: float = 1.5):
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(WEATHER_SUN_COLOR))
    p.drawEllipse(QtCore.QPointF(cx, cy), r, r)
    pen = QtGui.QPen(QtGui.QColor(WEATHER_SUN_COLOR), lw)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for k in range(8):
        a = math.radians(k * 45.0)
        p.drawLine(QtCore.QPointF(cx + math.cos(a) * ray_in, cy + math.sin(a) * ray_in),
                   QtCore.QPointF(cx + math.cos(a) * ray_out, cy + math.sin(a) * ray_out))
    p.restore()


def _draw_weather_cloud(p: QtGui.QPainter, x: float, y: float, w: float, color: str):
    k = w / 13.0
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(color))
    p.drawRoundedRect(QtCore.QRectF(x + 0.7 * k, y + 3.4 * k, 11.6 * k, 4.8 * k), 2.3 * k, 2.3 * k)
    p.drawEllipse(QtCore.QPointF(x + 3.8 * k, y + 5.2 * k), 3.0 * k, 2.6 * k)
    p.drawEllipse(QtCore.QPointF(x + 7.0 * k, y + 3.6 * k), 3.5 * k, 3.3 * k)
    p.drawEllipse(QtCore.QPointF(x + 10.4 * k, y + 5.0 * k), 2.4 * k, 2.5 * k)
    p.restore()


def _draw_weather_moon(p: QtGui.QPainter, cx: float, cy: float, r: float):
    outer = QtGui.QPainterPath()
    outer.addEllipse(QtCore.QPointF(cx, cy), r, r)
    cut = QtGui.QPainterPath()
    cut.addEllipse(QtCore.QPointF(cx + r * 0.45, cy - r * 0.18), r * 0.82, r * 0.82)
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(WEATHER_MOON_COLOR))
    p.drawPath(outer.subtracted(cut))
    p.restore()


def _draw_weather_snowflake(p: QtGui.QPainter, cx: float, cy: float, r: float):
    pen = QtGui.QPen(QtGui.QColor("#d9ecff"), 1.05)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.save()
    p.setPen(pen)
    for deg in (0.0, 60.0, 120.0):
        a = math.radians(deg)
        dx, dy = math.cos(a) * r, math.sin(a) * r
        p.drawLine(QtCore.QPointF(cx - dx, cy - dy), QtCore.QPointF(cx + dx, cy + dy))
    p.restore()


def paint_weather_icon(p: QtGui.QPainter, rect: QtCore.QRectF, code):
    """WEATHER_ICON: 天气状况矢量图标（20×20 坐标系，按 OWM 天气代码绘制）。"""
    code = str(code or "").strip()
    base = code[:2]
    night = code.endswith("n")
    p.save()
    p.translate(rect.x(), rect.y())
    p.scale(rect.width() / 20.0, rect.height() / 20.0)
    if base in ("", "01"):
        if night:
            _draw_weather_moon(p, 10, 10, 7.4)
        else:
            _draw_weather_sun(p, 10, 10, 5.0, 6.8, 9.4, 1.55)
    elif base == "02":
        if night:
            _draw_weather_moon(p, 6.6, 6.6, 4.4)
        else:
            _draw_weather_sun(p, 6.6, 6.6, 3.0, 4.6, 6.3, 1.2)
        _draw_weather_cloud(p, 5.2, 9.0, 13.0, WEATHER_CLOUD_COLOR)
    elif base == "04":
        _draw_weather_cloud(p, 7.0, 3.0, 10.0, WEATHER_CLOUD_BACK_COLOR)
        _draw_weather_cloud(p, 2.5, 6.0, 13.5, WEATHER_CLOUD_COLOR)
    elif base in ("09", "10"):
        _draw_weather_cloud(p, 3.5, 2.8, 13.0, WEATHER_CLOUD_COLOR)
        pen = QtGui.QPen(QtGui.QColor(WEATHER_RAIN_COLOR), 1.35)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for x0, y0 in ((6.6, 13.0), (10.0, 13.0), (13.4, 13.0)):
            p.drawLine(QtCore.QPointF(x0 + 0.4, y0), QtCore.QPointF(x0 - 0.4, y0 + 4.2))
    elif base == "11":
        _draw_weather_cloud(p, 3.0, 2.4, 14.0, WEATHER_CLOUD_COLOR)
        bolt = QtGui.QPainterPath(QtCore.QPointF(10.8, 11.0))
        for x, y in ((7.6, 15.6), (9.9, 15.6), (8.6, 19.3), (13.4, 14.0), (11.0, 14.0), (12.8, 11.0)):
            bolt.lineTo(QtCore.QPointF(x, y))
        bolt.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(WEATHER_SUN_COLOR))
        p.drawPath(bolt)
    elif base == "13":
        _draw_weather_cloud(p, 3.5, 2.4, 13.0, WEATHER_CLOUD_COLOR)
        for x0, y0, r0 in ((6.0, 15.0, 1.65), (10.0, 16.2, 1.65), (14.0, 15.0, 1.65)):
            _draw_weather_snowflake(p, x0, y0, r0)
    elif base == "50":
        pen = QtGui.QPen(QtGui.QColor(WEATHER_CLOUD_COLOR), 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for x0, x1, yy in ((3.5, 15.5, 7.2), (5.5, 17.5, 11.2), (2.8, 14.5, 15.2)):
            p.drawLine(QtCore.QPointF(x0, yy), QtCore.QPointF(x1, yy))
    else:
        _draw_weather_cloud(p, 3.5, 6.2, 13.0, WEATHER_CLOUD_COLOR)
    p.restore()


def paint_weather_temp_ball(p: QtGui.QPainter, rect: QtCore.QRectF, value: str):
    """WEATHER_TEMP_BALL: 气温灵动球——3/4 渐变圆弧（绿→橙红）+ 当前气温圆点 + 居中温度数字。"""
    w, h = rect.width(), rect.height()
    s = max(0.5, w / 34.0)
    cx, cy = rect.center().x(), rect.center().y()
    rad = max(6.0, min(w, h) * 0.375)
    lw = max(2.4, 4.0 * s)
    # 圆弧：起点左下 225° 顺时针扫 270° 到右下 -45°；锥形渐变沿弧从冷端绿 → 橙 → 热端橙红
    grad = QtGui.QConicalGradient(cx, cy, -45.0)
    grad.setColorAt(0.0, QtGui.QColor("#ff5a36"))
    grad.setColorAt(0.38, QtGui.QColor("#f7a531"))
    grad.setColorAt(0.75, QtGui.QColor("#34c759"))
    grad.setColorAt(1.0, QtGui.QColor("#34c759"))
    pen = QtGui.QPen(QtGui.QBrush(grad), lw)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QtCore.QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0), 225 * 16, -270 * 16)
    # 当前气温在弧上的小圆点
    txt = str(value or "").strip()
    temp = None
    try:
        temp = float(txt.replace("°", "").replace("℃", "").strip())
    except Exception:  # noqa: BLE001
        temp = None
    if temp is not None:
        lo, hi = WEATHER_TEMP_RANGE
        f = max(0.0, min(1.0, (temp - lo) / (hi - lo)))
        ang = math.radians(225.0 - 270.0 * f)
        qx = cx + rad * math.cos(ang)
        qy = cy - rad * math.sin(ang)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_ball_opaque_color())
        p.drawEllipse(QtCore.QPointF(qx, qy), 3.3 * s, 3.3 * s)
        p.setBrush(theme.text(0.96))
        p.drawEllipse(QtCore.QPointF(qx, qy), 2.0 * s, 2.0 * s)
    # 居中温度数字（按圆弧内圈宽度自动缩字号）
    inner = max(12.0, (rad - lw / 2.0) * 2.0 - 3.0 * s)
    size = max(8, round(11.5 * s))
    while size > 6:
        fm = QtGui.QFontMetrics(ui_font(size, W.DemiBold, num=True))
        if fm.horizontalAdvance(txt) <= inner:
            break
        size -= 1
    p.setFont(ui_font(size, W.DemiBold, num=True))
    p.setPen(theme.text(0.95))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt or "--°")


def paint_weather_wind_ball(p: QtGui.QPainter, rect: QtCore.QRectF, deg, level):
    """WEATHER_WIND_BALL: 风灵动球——向心线刻度 + 尾端圆点蓝色风向箭头 + 中央风力等级。"""
    w, h = rect.width(), rect.height()
    s = max(0.5, w / 34.0)
    cx, cy = rect.center().x(), rect.center().y()
    ring = 13.8 * s
    # 刻度（向心线）：每 15° 短刻度；东/南/西主要方位稍长；正北由字母 N 标识
    for ang_deg in range(0, 360, 15):
        if ang_deg == 90:
            continue   # 正北留给字母 N
        if ang_deg in (0, 180, 270):
            length, alpha = 3.6, 0.62
        else:
            length, alpha = 1.7, 0.50
        a = math.radians(ang_deg)
        ux, uy = math.cos(a), -math.sin(a)
        pen = QtGui.QPen(theme.text(alpha), max(0.8, 1.0 * s))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(cx + ux * (ring - length * s), cy + uy * (ring - length * s)),
                   QtCore.QPointF(cx + ux * (ring - 0.2 * s), cy + uy * (ring - 0.2 * s)))
    # 北向字母 N（加大加亮；先画，蓝色箭头盖在其上层）
    p.setFont(ui_font(max(6, round(7.8 * s)), W.DemiBold))
    p.setPen(theme.text(0.88))
    nb = 11.0 * s
    n_r = ring - 1.8 * s   # 字母 N 相对刻度圆向内收
    p.drawText(QtCore.QRectF(cx - nb / 2.0, cy - n_r - nb / 2.0, nb, nb),
               Qt.AlignmentFlag.AlignCenter, "N")
    # 蓝色风向箭头（方位角：0=北，顺时针；尾端带圆点，压在刻度与字母 N 上层）
    d = 0.0 if deg is None else float(deg)
    a = math.radians(d)
    ux, uy = math.sin(a), -math.cos(a)
    px_, py_ = -uy, ux
    blue = QtGui.QColor("#3d9bff")
    base_r, tip_r = -ring, ring
    shaft_pen = QtGui.QPen(blue, max(0.8, 1.0 * s))
    shaft_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(shaft_pen)
    p.drawLine(QtCore.QPointF(cx + ux * base_r, cy + uy * base_r),
               QtCore.QPointF(cx + ux * tip_r, cy + uy * tip_r))
    tip_x, tip_y = cx + ux * tip_r, cy + uy * tip_r
    head_len = 5.6 * s
    head_half_angle = math.radians(36.0)
    head_back = head_len * math.cos(head_half_angle)
    head_side = head_len * math.sin(head_half_angle)
    root_x, root_y = tip_x - ux * head_back, tip_y - uy * head_back
    head_pen = QtGui.QPen(blue, max(1.0, 1.2 * s))
    head_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(head_pen)
    p.drawLine(QtCore.QPointF(tip_x, tip_y),
               QtCore.QPointF(root_x + px_ * head_side, root_y + py_ * head_side))
    p.drawLine(QtCore.QPointF(tip_x, tip_y),
               QtCore.QPointF(root_x - px_ * head_side, root_y - py_ * head_side))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(blue)
    tail_r = 1.9 * s
    p.drawEllipse(QtCore.QPointF(cx + ux * base_r, cy + uy * base_r), tail_r, tail_r)
    # 最中央：风力等级（带球底描边，压在指针上仍清晰）
    label = f"{int(level)}级" if level is not None else "--"
    f = ui_font(max(6, round(7.2 * s)), W.DemiBold)
    fm = QtGui.QFontMetricsF(f)
    tw = fm.horizontalAdvance(label)
    path = QtGui.QPainterPath()
    path.addText(QtCore.QPointF(cx - tw / 2.0, cy + (fm.ascent() - fm.descent()) / 2.0), f, label)
    # 先以球底色描边画一圈膨胀轮廓（压在指针上留出镂空边），再填白色字面
    halo_c = _ball_opaque_color()
    halo = QtGui.QPen(halo_c, max(1.6, 2.2 * s))
    halo.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(halo)
    p.setBrush(halo_c)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.text(0.96))
    p.drawPath(path)


def paint_clock_ball(p: QtGui.QPainter, rect: QtCore.QRectF, style: str, fg=None, fg2=None, lt=None):
    """CLOCK_BALL_STYLES: 在 rect 内绘制时钟灵动球样式（球前景与设置页预览共用）。"""
    lt = lt or time.localtime()
    k = max(0.5, rect.width() / 40.0)
    c1 = fg if fg is not None else theme.text(0.92)
    c2 = fg2 if fg2 is not None else theme.text(0.70)

    def dim(c, a):
        cc = QtGui.QColor(c)
        cc.setAlphaF(max(0.0, min(1.0, cc.alphaF() * a)))
        return cc

    def fit(text, base, avail, floor=6):
        size = max(8, round(base * k))
        while size > floor:
            fm = QtGui.QFontMetrics(ui_font(size, W.DemiBold, num=True))
            if fm.horizontalAdvance(text) <= avail:
                break
            size -= 1
        return size

    def draw(r, flags, val, size, color, num=True):
        p.setFont(ui_font(size, W.DemiBold, num=num))
        p.setPen(color)
        p.drawText(r, flags, val)

    ampm = clock_ampm()
    h24, mi, se = lt.tm_hour, lt.tm_min, lt.tm_sec
    h12 = h24 % 12 or 12
    tag = "AM" if h24 < 12 else "PM"
    val = f"{h12}:{mi:02d}" if ampm else f"{h24:02d}:{mi:02d}"
    avail = max(20.0, rect.width() - 6)
    w, h = rect.width(), rect.height()
    cx, cy = rect.center().x(), rect.center().y()
    HC = Qt.AlignmentFlag.AlignHCenter
    VC = Qt.AlignmentFlag.AlignVCenter
    BOT = Qt.AlignmentFlag.AlignBottom
    TOP = Qt.AlignmentFlag.AlignTop

    def dial(rad_ratio=0.40, with_sec=False, with_tick=False):
        rad = max(4.0, min(w, h) * rad_ratio)
        pen = QtGui.QPen(c1, max(1.1, 1.4 * k))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QtCore.QPointF(cx, cy), rad, rad)
        if with_tick:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c1)
            for i in range(12):
                ang = math.radians(i * 30.0 - 90.0)
                rr = rad * (0.82 if i % 3 == 0 else 0.85)
                dot = max(0.7, (1.25 if i % 3 == 0 else 0.8) * k)
                p.drawEllipse(QtCore.QPointF(cx + math.cos(ang) * rr, cy + math.sin(ang) * rr), dot, dot)
        ha = math.radians(((h24 % 12) + mi / 60.0) * 30.0 - 90.0)
        ma = math.radians((mi + se / 60.0) * 6.0 - 90.0)
        pen2 = QtGui.QPen(c1, max(1.1, 1.4 * k))
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        p.drawLine(QtCore.QPointF(cx, cy), QtCore.QPointF(cx + math.cos(ha) * rad * 0.50,
                                                          cy + math.sin(ha) * rad * 0.50))
        p.drawLine(QtCore.QPointF(cx, cy), QtCore.QPointF(cx + math.cos(ma) * rad * 0.78,
                                                          cy + math.sin(ma) * rad * 0.78))
        if with_sec:
            sa = math.radians(se * 6.0 - 90.0)
            pen3 = QtGui.QPen(c2, max(0.8, 1.0 * k))
            pen3.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen3)
            p.drawLine(QtCore.QPointF(cx - math.cos(sa) * rad * 0.15, cy - math.sin(sa) * rad * 0.15),
                       QtCore.QPointF(cx + math.cos(sa) * rad * 0.88, cy + math.sin(sa) * rad * 0.88))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c1)
            p.drawEllipse(QtCore.QPointF(cx, cy), max(1.0, 1.3 * k), max(1.0, 1.3 * k))

    if style == "pointer":
        dial()
    elif style == "pointer_sec":
        dial(with_sec=True)
    elif style == "pointer_tick":
        dial(with_tick=True)
    elif style == "ring":
        rad = max(5.0, min(w, h) * 0.40)
        lw = max(1.3, 1.6 * k)
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QtGui.QPen(dim(c1, 0.22), lw)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawEllipse(QtCore.QPointF(cx, cy), rad, rad)
        if se > 0:
            pen = QtGui.QPen(c1, lw)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(QtCore.QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0),
                      90 * 16, -int(round(360 * 16 * se / 60.0)))
        inner = max(12.0, (rad - lw) * 2.0 - 2.0 * k)
        draw(rect, HC | VC, val, fit(val, 9.0, inner), c1)
    elif style == "bar":
        p.setPen(Qt.PenStyle.NoPen)
        bw, bh = w * 0.54, max(1.6, 2.0 * k)
        by = rect.y() + h * 0.80
        p.setBrush(dim(c1, 0.22))
        p.drawRoundedRect(QtCore.QRectF(cx - bw / 2.0, by, bw, bh), bh / 2.0, bh / 2.0)
        if se > 0:
            fw = max(bh, bw * se / 60.0)
            p.setBrush(c1)
            p.drawRoundedRect(QtCore.QRectF(cx - bw / 2.0, by, fw, bh), bh / 2.0, bh / 2.0)
        if ampm:
            draw(QtCore.QRectF(rect.x(), rect.y(), w, h * 0.60), HC | BOT, val, fit(val, 11.0, avail), c1)
            draw(QtCore.QRectF(rect.x(), rect.y() + h * 0.60, w, h * 0.16), HC | VC, tag,
                 max(6, round(7.0 * k)), c2, num=False)
        else:
            draw(QtCore.QRectF(rect.x(), rect.y(), w, h * 0.76), HC | VC, val, fit(val, 11.0, avail), c1)
    elif style == "mix":
        rad = max(3.5, min(w, h) * 0.20)
        dy = rect.y() + h * 0.32
        pen = QtGui.QPen(c1, max(1.0, 1.2 * k))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QtCore.QPointF(cx, dy), rad, rad)
        ha = math.radians(((h24 % 12) + mi / 60.0) * 30.0 - 90.0)
        ma = math.radians((mi + se / 60.0) * 6.0 - 90.0)
        p.drawLine(QtCore.QPointF(cx, dy), QtCore.QPointF(cx + math.cos(ha) * rad * 0.50,
                                                          dy + math.sin(ha) * rad * 0.50))
        p.drawLine(QtCore.QPointF(cx, dy), QtCore.QPointF(cx + math.cos(ma) * rad * 0.78,
                                                          dy + math.sin(ma) * rad * 0.78))
        draw(QtCore.QRectF(rect.x(), rect.y() + h * 0.52, w, h * 0.40), HC | VC, val,
             fit(val, 8.5, avail), c1)
    elif style == "digits_sec":
        draw(QtCore.QRectF(rect.x(), rect.y(), w, h * 0.62), HC | BOT, val, fit(val, 11.5, avail), c1)
        sub = f"{se:02d} {tag}" if ampm else f"{se:02d}"
        draw(QtCore.QRectF(rect.x(), rect.y() + h * 0.62, w, h * 0.28), HC | TOP, sub,
             max(6, round(7.5 * k)), c2, num=not ampm)
    elif ampm:
        # CLOCK_AMPM: 纯数字 + 小号 AM/PM（上下两行，球内放得下）
        draw(QtCore.QRectF(rect.x(), rect.y(), w, h * 0.64), HC | BOT, val, fit(val, 13.0, avail), c1)
        draw(QtCore.QRectF(rect.x(), rect.y() + h * 0.64, w, h * 0.30), HC | TOP, tag,
             max(6, round(7.5 * k)), c2, num=False)
    else:
        draw(rect, HC | VC, val, fit(val, 12.0, avail), c1)


class PetFace:
    """原创小形象（极简「发光双眼」风格）。

    常态：默认（东张西望）· 好奇（看向哪边那只眼变高）· 困倦（一分钟没人理）· 眨眼 · 惊讶（新消息）。
    鼠标靠近时随机换一种表情（不与上次重复）：
      开心 · 眨眼 · 爱心 · 星星眼 · 害羞 · 嘟嘴 · 眯眼
    s 为缩放（灵动岛上 1.0，主页上更大）。"""

    MOODS = ["happy", "wink", "love", "star", "shy", "pout", "squint"]

    def __init__(self):
        from .anim import Spring
        self.ex = Spring(0, 140, 0.8, 0.01)        # 视线
        self.ey = Spring(0, 140, 0.8, 0.01)
        self.lh = Spring(0, 160, 0.75, 0.003)      # 左眼下眼睑（开心月牙）
        self.rh = Spring(0, 160, 0.75, 0.003)      # 右眼下眼睑
        self.tired = Spring(0, 60, 1.0, 0.003)     # 上眼睑（困倦）
        self.wide = Spring(0, 220, 0.45, 0.003)    # 放大（惊讶 / 星星眼）
        self.morph = Spring(0, 200, 0.7, 0.003)    # 特殊形状（爱心 / 眯眼 / 嘟嘴）出现的程度
        self.blush = Spring(0, 120, 0.9, 0.003)
        self.mood = "default"
        self._last_mood = ""
        self._near = False
        self.blink_at = time.monotonic() + 2.5
        self.last_attention = time.monotonic()
        self.surprise_until = 0.0
        self._t = time.monotonic()
        self.spread = 0.0          # 被按压时两眼额外分开的距离（s=1 时的像素）
        self.tilt = 0.0            # 被按压时每只眼向外倾斜的角度

    # ---------- 事件 ----------
    def react(self, kind: str = "surprise"):
        self.last_attention = time.monotonic()
        if kind == "surprise":
            self.surprise_until = time.monotonic() + 1.4
            self.wide.v += 9.0

    def _pick(self):
        import random
        choices = [m for m in self.MOODS if m != self._last_mood]
        self.mood = random.choice(choices)
        self._last_mood = self.mood

    # ---------- 状态推进 ----------
    def _step(self, look: QtCore.QPointF, near: bool, s: float):
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._t))
        self._t = now
        if near and not self._near:
            self._pick()                       # 鼠标刚靠近：随机换表情
        elif not near and self._near:
            self.mood = "default"
        self._near = near
        if near:
            self.last_attention = now
        m = self.mood if near else "default"
        if now < self.surprise_until:
            m = "surprise"
        self._m = m
        # 视线
        if not near and abs(look.x()) > 420 * s:
            tx = math.sin(now * 0.55) * 0.8 + math.sin(now * 1.7) * 0.15
            ty = math.sin(now * 0.37) * 0.35
        else:
            tx = clamp(look.x() / (90.0 * s), -1, 1)
            ty = clamp(look.y() / (60.0 * s), -1, 1)
        if m == "shy":
            tx, ty = tx * 0.3 + 0.5, 0.75          # 害羞：看向斜下方
        self.ex.to(tx)
        self.ey.to(ty)
        self.lh.to({"happy": 1, "laugh": 1, "shy": 0.55, "wink": 1}.get(m, 0) if m != "wink" else 0)
        self.rh.to({"happy": 1, "laugh": 1, "shy": 0.55, "wink": 1}.get(m, 0))
        self.tired.to(0.55 if (now - self.last_attention > 60 and m == "default") else 0.0)
        self.wide.to({"star": 0.3, "surprise": 0.35}.get(m, 0.0))
        self.morph.to(1.0 if m in ("love", "squint", "pout") else 0.0)
        self.blush.to({"shy": 1.0, "love": 0.8, "happy": 0.5, "laugh": 0.6, "wink": 0.5}.get(m, 0.0))
        for sp in (self.ex, self.ey, self.lh, self.rh, self.tired, self.wide, self.morph, self.blush):
            sp.step(dt)
        # 眨眼（特殊表情时不眨）
        dur = 0.16 + 0.18 * self.tired.x
        if now >= self.blink_at + dur:
            gap = 2.4 + (math.sin(now * 12.9898) * 0.5 + 0.5) * 3.2
            self.blink_at = now + gap * (1.6 if self.tired.x > 0.3 else 1.0)
        b = 0.0
        if self.blink_at <= now < self.blink_at + dur and m in ("default", "pout", "shy", "star"):
            b = math.sin((now - self.blink_at) / dur * math.pi)
        return b

    # ---------- 绘制 ----------
    @staticmethod
    def _heart(cx, cy, size) -> QtGui.QPainterPath:
        p = QtGui.QPainterPath()
        w = size
        p.moveTo(cx, cy + w * 0.42)
        p.cubicTo(cx - w * 0.9, cy - w * 0.05, cx - w * 0.45, cy - w * 0.75, cx, cy - w * 0.28)
        p.cubicTo(cx + w * 0.45, cy - w * 0.75, cx + w * 0.9, cy - w * 0.05, cx, cy + w * 0.42)
        p.closeSubpath()
        return p

    @staticmethod
    def _sparkle(cx, cy, r) -> QtGui.QPainterPath:
        p = QtGui.QPainterPath()
        p.moveTo(cx, cy - r)
        p.quadTo(cx, cy, cx + r, cy)
        p.quadTo(cx, cy, cx, cy + r)
        p.quadTo(cx, cy, cx - r, cy)
        p.quadTo(cx, cy, cx, cy - r)
        return p

    def paint(self, p: QtGui.QPainter, cx: float, cy: float, s: float, a: float,
              look: QtCore.QPointF, near: bool):
        b = self._step(look, near, s)
        m = getattr(self, "_m", "default")
        now = time.monotonic()
        tired = clamp(self.tired.x, 0, 1)
        wide = clamp(self.wide.x, -0.3, 1.0)
        morph = clamp(self.morph.x, 0, 1)
        lx, ly = self.ex.x, self.ey.x
        bounce = math.sin(now * 16) * 1.6 * s if m == "laugh" else 0.0
        base_w, base_h, gap = 11.0 * s, 15.0 * s, 15.0 * s
        eye_col = theme.text(0.95 * a)
        glow_col = QtGui.QColor(theme.on_color()) if theme.dark else QtGui.QColor(0, 0, 0, 0)
        pink = QtGui.QColor(255, 92, 138)
        centers = []
        for side in (-1, 1):
            p.save()
            try:
                # 被按压时两只眼睛各自向外倾斜（按在中间时最明显）
                _ex0 = cx + side * (gap / 2 + base_w / 2 + self.spread * s / 2) + self.ex.x * 5.0 * s
                _ey0 = cy + self.ey.x * 3.0 * s
                if abs(self.tilt) > 0.05:
                    p.translate(_ex0, _ey0)
                    p.rotate(side * self.tilt)
                    p.translate(-_ex0, -_ey0)
                hap = clamp(self.lh.x if side < 0 else self.rh.x, 0, 1)
                curious = 1.0 + 0.22 * max(0.0, lx * side)
                w = base_w * (1 + 0.12 * wide) * (1 + 0.25 * b)
                h = base_h * curious * (1 + 0.18 * wide) * (1 - 0.88 * b)
                ex = cx + side * (gap / 2 + base_w / 2 + self.spread * s / 2) + lx * 5.0 * s
                ey = cy + ly * 3.0 * s + bounce
                centers.append((ex, ey))
                r = QtCore.QRectF(ex - w / 2, ey - h / 2, w, max(1.6 * s, h))
                # 光晕
                if glow_col.alpha() and a > 0.05:
                    g = QtGui.QRadialGradient(r.center(), max(r.width(), r.height()) * 0.85)
                    c1 = QtGui.QColor(pink if m == "love" else glow_col)
                    c1.setAlpha(round(85 * a))
                    c2 = QtGui.QColor(c1)
                    c2.setAlpha(0)
                    g.setColorAt(0.0, c1)
                    g.setColorAt(1.0, c2)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(g)
                    p.drawEllipse(r.center(), r.width() * 0.95, r.height() * 0.75 + 3 * s)
                # 特殊形状：爱心 / 眯眼 ><
                if m == "love" and morph > 0.05:
                    pulse = 1.0 + 0.08 * math.sin(now * 7)
                    p.setPen(Qt.PenStyle.NoPen)
                    hc = QtGui.QColor(pink)
                    hc.setAlphaF(a * morph)
                    p.setBrush(hc)
                    p.drawPath(self._heart(ex, ey, 15 * s * pulse * (0.6 + 0.4 * morph)))
                    continue
                if m == "squint" and morph > 0.05:
                    pen = QtGui.QPen(eye_col, 2.6 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                    p.setPen(pen)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    d = -side                               # 左眼 ">"、右眼 "<"
                    k = 5.5 * s * morph
                    path = QtGui.QPainterPath()
                    path.moveTo(ex - d * k, ey - k)
                    path.lineTo(ex + d * k, ey)
                    path.lineTo(ex - d * k, ey + k)
                    p.drawPath(path)
                    continue
                rad = min(w, r.height()) * 0.42
                eye = QtGui.QPainterPath()
                eye.addRoundedRect(r, rad, rad)
                if tired > 0.01:
                    lid = QtGui.QPainterPath()
                    lid.addRect(QtCore.QRectF(r.left() - 2, r.top() - 2, r.width() + 4, 2 + r.height() * 0.5 * tired))
                    eye = eye.subtracted(lid)
                if m == "pout" and morph > 0.05:
                    # 嘟嘴：内侧上眼角斜切出"小眉头"
                    lid = QtGui.QPainterPath()
                    lid.addRect(QtCore.QRectF(-r.width(), -r.height(), r.width() * 2.2, r.height() * 1.0))
                    tr = QtGui.QTransform()
                    tr.translate(r.center().x() - side * r.width() * 0.1, r.top() + r.height() * 0.32 * morph)
                    tr.rotate(side * -24 * morph)
                    eye = eye.subtracted(tr.map(lid))
                if hap > 0.01:
                    cut_r = r.width() * 0.9
                    cc = QtCore.QPointF(r.center().x(), r.bottom() + cut_r - r.height() * 0.62 * hap)
                    lid = QtGui.QPainterPath()
                    lid.addEllipse(cc, cut_r, cut_r)
                    eye = eye.subtracted(lid)
                if not eye.isEmpty():
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(eye_col)
                    p.drawPath(eye)
                if m == "star" and r.height() > 6 * s:
                    sc = QtGui.QColor(20, 20, 26, round(220 * a)) if not theme.dark else QtGui.QColor(30, 30, 40, round(200 * a))
                    p.setBrush(sc)
                    p.drawPath(self._sparkle(ex + 1.4 * s, ey - 2.2 * s, 3.4 * s))
                    p.drawPath(self._sparkle(ex - 2.2 * s, ey + 3.0 * s, 1.6 * s))

            finally:
                p.restore()
        # 腮红
        bl = clamp(self.blush.x, 0, 1)
        if bl > 0.02:
            for (ex, ey), side in zip(centers, (-1, 1)):
                c = QtGui.QColor(255, 124, 162, round(150 * bl * a))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawEllipse(QtCore.QPointF(ex + side * 7.5 * s, ey + base_h * 0.55), 4.4 * s, 2.4 * s)
        # 嘴
        mx = cx + lx * 5.0 * s
        my = cy + base_h * 0.66 + ly * 3.0 * s + bounce
        mc = theme.text(0.9 * a)
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QtGui.QPen(mc, 1.8 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        if m in ("happy", "wink", "love", "shy"):
            path = QtGui.QPainterPath()
            mw = 7.0 * s
            path.moveTo(mx - mw / 2, my)
            path.quadTo(mx, my + 4.2 * s, mx + mw / 2, my)
            p.setPen(pen)
            p.drawPath(path)
        elif m == "laugh":
            path = QtGui.QPainterPath()
            mw = 9.0 * s
            path.moveTo(mx - mw / 2, my - 0.5 * s)
            path.quadTo(mx, my + 8.5 * s, mx + mw / 2, my - 0.5 * s)
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mc)
            p.drawPath(path)
        elif m in ("star", "surprise"):
            p.setPen(pen)
            p.drawEllipse(QtCore.QPointF(mx, my + 1.5 * s), 2.4 * s, 2.8 * s)
        elif m == "pout":
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(mx - 3 * s, my + 1.5 * s), QtCore.QPointF(mx + 3 * s, my + 1.5 * s))
        elif m == "squint":
            path = QtGui.QPainterPath()
            mw = 6.0 * s
            path.moveTo(mx - mw / 2, my)
            path.quadTo(mx, my + 3.5 * s, mx + mw / 2, my)
            p.setPen(pen)
            p.drawPath(path)


class CompactView:
    def __init__(self):
        self.media: dict = {}
        self.cover: QtGui.QPixmap | None = None
        self.activity: dict | None = None
        self.badges: dict[str, int] = {}
        self.weather: tuple | None = None   # (glyph, "18°", font_family)
        self.weather_desc = ""              # 天气描述（详情/提示用；挂载图标由 weather_icon 绘制）
        self.weather_icon = ""              # 天气状况图标代码（OWM，如 01d / 10d）
        self.weather_city = str(cfg.get("weather.city") or "")  # 城市名称（天气挂载固定显示在天气状况右侧）
        self.wind_deg = None                # WEATHER_WIND_BALL: 风向（°，0=北顺时针）
        self.wind_level = None              # WEATHER_WIND_BALL: 风力等级（0~12）
        # BALL_MOUNT: 挂载功能 / 灵动球状态
        self.mount_enabled = False
        self.mounted: list[str] = []
        self.mount_index = 0
        self.mount_loop = False         # BALL_LOOP: 默认到头停住
        self._mount_t = -10.0
        self._mount_dir = 1
        self.ball_hover: str | None = None
        self._shift = None                      # BALL_SHIFT: 切换挂载功能的换位动画状态
        self.ticker: list[tuple[str, float, float]] = []  # (name, price, pct)
        self._mode = "idle"
        self._mode_t = 0.0
        self.drop_hint = False             # STATION_DRAG_HINT: 检测到文件拖动时的提示胶囊
        self._drop_hint_text = "拖动到这里暂存"
        # 收起态视图（滚轮切换）：clock = 时间天气，pet = 可爱形象，music = 音乐
        self.views = ["clock", "pet", "music"]
        self.view = "clock"
        self._view_t = -10.0
        self.look = QtCore.QPointF(0, 0)      # 光标相对胶囊中心的位置（形象的眼睛会看过去）
        self.near = False                      # 光标在附近（形象开心）
        self.pet = PetFace()
        self._bars = [0.0] * 4
        self._peak = 0.0
        # 歌词（由 app 设置：services.lyrics.Lyrics 或 None）
        self.lyrics = None
        self._lyr_w = 0.0
        self._lyr_idx = -2
        self._lyr_prev = ""
        self._lyr_t = 0.0
        self._lyr_cur = ""
        # 实时字幕（收起态两行：日语 / 中文）
        self.sub_on = False
        self.sub_jp = ""
        self.sub_zh = ""
        self.sub_t = -100.0
        # 收起态音乐视图右侧的播放 / 暂停键（灵动岛坐标，绘制时更新）
        self.play_rect: QtCore.QRectF | None = None
        self.play_hover = 0.0

    # --- 数据 ---
    def set_media(self, m: dict):
        self.media = m or {}

    def set_lyrics(self, lyr):
        """设置当前歌曲的歌词；按最长一行确定胶囊宽度（避免每句都改变宽度）。"""
        self.lyrics = lyr if lyr else None
        self._lyr_idx, self._lyr_prev = -2, ""
        if self.lyrics:
            fm = QtGui.QFontMetrics(ui_font(13, W.Medium))
            widest = max(fm.horizontalAdvance(x) for x in self.lyrics.lines)
            self._lyr_w = clamp(widest + 160, W_TEXT, 760)      # 宽度按整首最长一句固定，不随每句变化
        else:
            self._lyr_w = 0.0

    def media_pos(self) -> float:
        m = self.media
        pos = float(m.get("position") or 0)
        if m.get("playing"):
            pos += time.monotonic() - float(m.get("stamp") or time.monotonic())
        dur = float(m.get("duration") or 0)
        return min(pos, dur) if dur > 0 else pos

    def lyric_now(self) -> tuple[int, str, str]:
        """-> (行号, 歌词, 翻译)；没有歌词 / 没在播放时行号为 -1。"""
        if not self.lyrics or not self.media.get("title"):
            return -1, "", ""
        return self.lyrics.at(self.media_pos())

    # --- 实时字幕 ---
    def set_sub_running(self, on: bool):
        self.sub_on = bool(on)
        if not on:
            self.sub_jp = self.sub_zh = ""
            self.sub_t = -100.0

    def set_sub(self, jp: str | None = None, zh: str | None = None):
        if jp is not None:
            self.sub_jp = jp
        if zh is not None:
            self.sub_zh = zh
        self.sub_t = time.monotonic()

    def sub_active(self) -> bool:
        return self.sub_on and bool(self.sub_jp or self.sub_zh) and time.monotonic() - self.sub_t < SUB_HOLD_S

    def set_cover(self, img):
        self.cover = rounded_pixmap(img, 26, 7) if img is not None else None

    def show_activity(self, act: dict, duration: float = 2.4):
        a = dict(act)
        a["until"] = time.monotonic() + duration
        a["start"] = time.monotonic()
        self.activity = a

    def update_activity(self, **kw):
        """原地更新（例如连续调音量时不重新入场）。"""
        if self.activity:
            self.activity.update(kw)

    def set_view(self, v: str):
        if v in self.views:
            self.view = v

    def cycle_view(self, d: int):
        i = self.views.index(self.view) if self.view in self.views else 0
        self.view = self.views[(i + (1 if d < 0 else -1)) % len(self.views)]
        self._view_t = time.monotonic()
        return self.view

    def playing(self) -> bool:
        return bool(self.media.get("has_session") and self.media.get("playing") and self.media.get("title"))

    def set_drop_hint(self, on: bool):
        """STATION_DRAG_HINT: 文件拖动提示状态。"""
        self.drop_hint = bool(on)

    # ---------- BALL_MOUNT: 挂载功能 / 灵动球 ----------
    def set_mounted(self, enabled: bool, mounted, current_key: str | None = None, loop: bool = False):
        funcs, seen = [], set()
        for f in (mounted or []):
            if f in FUNC_NAMES and f not in seen:
                funcs.append(f)
                seen.add(f)
        funcs = funcs[:5]
        self.mount_enabled = bool(enabled)
        self.mounted = funcs
        self.mount_loop = bool(loop)
        if current_key in funcs:
            self.mount_index = funcs.index(current_key)
        else:
            self.mount_index = 0
        self._mount_t = -10.0
        self.ball_hover = None

    def mount_active(self) -> bool:
        return self.mount_enabled and bool(self.mounted)

    def current_func_id(self) -> str | None:
        if not self.mount_active():
            return None
        i = max(0, min(int(self.mount_index), len(self.mounted) - 1))
        return self.mounted[i]

    def prev_func_id(self) -> str | None:
        # BALL_TWO_SINGLE: 挂载两个功能且环形循环时只在右侧显示一个灵动球（无左球）
        if not self.mount_active() or len(self.mounted) < 2:
            return None
        if len(self.mounted) == 2 and self.mount_loop:
            return None
        i = max(0, min(int(self.mount_index), len(self.mounted) - 1))
        if i > 0:
            return self.mounted[i - 1]
        # 到头停住：最左侧（第 1 个）不显示左球
        return self.mounted[-1] if self.mount_loop else None

    def next_func_id(self) -> str | None:
        if not self.mount_active() or len(self.mounted) < 2:
            return None
        i = max(0, min(int(self.mount_index), len(self.mounted) - 1))
        if i < len(self.mounted) - 1:
            return self.mounted[i + 1]
        # 环形循环：最右侧回绕到第 1 个；到头停住：最右侧不显示右球
        return self.mounted[0] if self.mount_loop else None

    def switch_mount(self, step: int) -> bool:
        """切换到上/下一个挂载功能（step=+1 下一个，-1 上一个）。"""
        if not self.mount_active() or len(self.mounted) < 2:
            return False
        n = len(self.mounted)
        i = max(0, min(int(self.mount_index), n - 1))
        j = (i + int(step)) % n if self.mount_loop else max(0, min(n - 1, i + int(step)))
        if j == i:
            return False
        old_cur, old_prev, old_next = self.current_func_id(), self.prev_func_id(), self.next_func_id()
        self.mount_index = j
        self._mount_dir = 1 if step > 0 else -1
        self._mount_t = time.monotonic()
        self._mode_t = self._mount_t
        self._view_t = self._mount_t
        # BALL_SHIFT: 记录换位动画所需的前后邻位（首次绘制时再取起始岛体矩形并开始计时）
        self._shift = {
            "t0": None, "body0": None, "dir": 1 if step > 0 else -1,
            "old_cur": old_cur, "old_prev": old_prev, "old_next": old_next,
            "new_prev": self.prev_func_id(), "new_next": self.next_func_id(),
        }
        return True

    def ball_visible(self) -> bool:
        return self.mount_active() and len(self.mounted) >= 2 and self.mode() in ("mount", "media")

    def ball_diameter(self, step: float = 20.0) -> float:
        """BALL_MOUNT_SIZE: 灵动球直径与收起态岛体等高（取当前模式的收起高度）。"""
        try:
            h = float(self.size_hint()[1])
        except Exception:  # noqa: BLE001
            h = float(step) * 2.0
        return max(20.0, h)

    def ball_rects(self, body: QtCore.QRectF, step: float, edge: str) -> dict:
        """左右（或上下）灵动球矩形，坐标与 body 相同（窗口本地坐标）。"""
        if not self.ball_visible():
            return {}
        step = max(4.0, float(step))
        d = self.ball_diameter(step)
        gap = step * 0.5                     # BALL_MOUNT_GAP: 球与岛体间距半格（默认 10px）
        out = {}
        if edge in ("top", "bottom"):
            cy = body.center().y()
            if self.prev_func_id():
                out["left"] = QtCore.QRectF(body.left() - gap - d, cy - d / 2.0, d, d)
            if self.next_func_id():
                out["right"] = QtCore.QRectF(body.right() + gap, cy - d / 2.0, d, d)
        else:
            cx = body.center().x()
            if self.prev_func_id():
                out["left"] = QtCore.QRectF(cx - d / 2.0, body.top() - gap - d, d, d)
            if self.next_func_id():
                out["right"] = QtCore.QRectF(cx - d / 2.0, body.bottom() + gap, d, d)
        return out

    def ball_info(self, func_id: str | None) -> dict:
        """灵动球显示内容：icon/value 简短次要信息 + tooltip 完整信息。"""
        now = time.localtime()
        if func_id == "clock":
            return {"kind": "clock", "value": time.strftime("%H:%M", now),
                    "tooltip": f"时钟 · {clock_hms(now, True)}"}
        if func_id == "weather":
            if self.weather:
                glyph, temp = self.weather[0], self.weather[1]
                fam = self.weather[2] if len(self.weather) > 2 else None
                tip = "天气 · " + " ".join(x for x in (self.weather_desc, temp) if x)
                return {"kind": "weather", "glyph": glyph, "family": fam, "value": temp, "tooltip": tip}
            return {"kind": "weather", "glyph": G.CLOUD, "family": None, "value": "--°", "tooltip": "天气 · 暂无数据"}
        if func_id == "date":
            wd = WEEKDAYS[now.tm_wday] if 0 <= now.tm_wday < 7 else ""
            return {"kind": "date", "value": f"{now.tm_mon}/{now.tm_mday}",
                    "tooltip": f"{now.tm_year}年{now.tm_mon}月{now.tm_mday}日 {wd}"}
        if func_id == "music":
            title = self.media.get("title") or ""
            artist = self.media.get("artist") or ""
            if title:
                state = "播放中" if self.media.get("playing") else "已暂停"
                val = "播放" if self.media.get("playing") else "暂停"
                tip = f"音乐 · {title}" + (f" · {artist}" if artist else "") + f"（{state}）"
            else:
                val, tip = "空闲", "音乐 · 未在播放"
            return {"kind": "music", "glyph": G.MUSIC, "value": val, "tooltip": tip}
        return {"kind": "", "value": "", "tooltip": ""}

    def paint_balls(self, p: QtGui.QPainter, body: QtCore.QRectF, alpha: float, step: float, edge: str,
                    hover_side: str | None = None, t: float | None = None):
        if alpha <= 0.02:
            return
        rects = self.ball_rects(body, step, edge)
        if not rects:
            return
        for side, rect in rects.items():
            fid = self.prev_func_id() if side == "left" else self.next_func_id()
            info = self.ball_info(fid)
            self._paint_ball(p, rect, info, alpha, side == hover_side, t, edge, side)

    # ---------- BALL_SHIFT: 切换挂载功能的换位动画 ----------
    BALL_SHIFT_DUR = 0.42

    def shift_active(self) -> bool:
        return getattr(self, "_shift", None) is not None

    def _shift_progress(self, body: QtCore.QRectF | None = None):
        """返回 (e, st)；首次调用记录起始岛体矩形并开始计时，动画结束清空并返回 None。"""
        st = getattr(self, "_shift", None)
        if st is None:
            return None
        now = time.monotonic()
        if st.get("t0") is None:
            st["t0"] = now
            st["body0"] = QtCore.QRectF(body) if body is not None else QtCore.QRectF()
        e = (now - st["t0"]) / self.BALL_SHIFT_DUR
        if e >= 1.0:
            self._shift = None
            return None
        return e, st

    def _ball_slot(self, body: QtCore.QRectF, side: str, step: float, edge: str) -> QtCore.QRectF:
        """BALL_SHIFT: 指定侧的球位矩形（不依赖该侧当前是否有球）。"""
        step = max(4.0, float(step))
        d = self.ball_diameter(step)
        gap = step * 0.5
        if edge in ("top", "bottom"):
            cy = body.center().y()
            if side == "left":
                return QtCore.QRectF(body.left() - gap - d, cy - d / 2.0, d, d)
            return QtCore.QRectF(body.right() + gap, cy - d / 2.0, d, d)
        cx = body.center().x()
        if side == "left":
            return QtCore.QRectF(cx - d / 2.0, body.top() - gap - d, d, d)
        return QtCore.QRectF(cx - d / 2.0, body.bottom() + gap, d, d)

    def shift_dirty_rect(self, body: QtCore.QRectF, step: float, edge: str) -> QtCore.QRectF:
        st = getattr(self, "_shift", None)
        if st is None:
            return QtCore.QRectF()
        b0 = st.get("body0") or body
        r = QtCore.QRectF(body).united(b0)
        for base in (body, b0):
            r = r.united(self._ball_slot(base, "left", step, edge))
            r = r.united(self._ball_slot(base, "right", step, edge))
        return r.adjusted(-10, -10, 10, 10)

    @staticmethod
    def _lerp_rect(a: QtCore.QRectF, b: QtCore.QRectF, k: float) -> QtCore.QRectF:
        return QtCore.QRectF(a.x() + (b.x() - a.x()) * k, a.y() + (b.y() - a.y()) * k,
                             a.width() + (b.width() - a.width()) * k, a.height() + (b.height() - a.height()) * k)

    @staticmethod
    def _ball_virtual_rect(r: QtCore.QRectF) -> QtCore.QRectF:
        """BALL_SHIFT: 形变体中心的等高等宽圆球矩形——球图标/数值按固定球尺寸淡入淡出，不随形变放大。"""
        h = r.height()
        return QtCore.QRectF(r.center().x() - h / 2.0, r.y(), h, h)

    @staticmethod
    def _clip_to_shape(p: QtGui.QPainter, r: QtCore.QRectF):
        shape = QtGui.QPainterPath()
        rad = max(0.0, min(r.width(), r.height()) / 2.0)
        shape.addRoundedRect(r, rad, rad)
        p.setClipPath(shape, Qt.ClipOperation.IntersectClip)

    def paint_shift(self, p: QtGui.QPainter, body: QtCore.QRectF, alpha: float, t: float | None,
                    edge: str, step: float, res=None):
        """BALL_SHIFT_UNION: 换位动画（并集轮廓版）。向左滑（dir=+1）：
        ① 右侧球滑到中间、长成灵动岛；② 中间灵动岛滑到左侧、缩成灵动球；③ 右侧再淡入一个新球（若有）；
        向右滑（dir=-1）左右镜像。两个形变体先做路径并集，共用同一纯色轮廓。"""
        if res is None:
            res = self._shift_progress(body)
        if res is None:
            return
        e, st = res
        k = e * e * (3.0 - 2.0 * e)            # ease-in-out：屏幕上移动/变形
        body0 = st.get("body0") or QtCore.QRectF(body)
        if body0.width() < 2:
            body0 = QtCore.QRectF(body)
        dir_ = st["dir"]
        old_fid = st.get("old_cur")
        if dir_ > 0:
            in_side, out_side, new_side = "right", "left", "right"
            in_fid, new_fid = st.get("old_next"), st.get("new_next")
        else:
            in_side, out_side, new_side = "left", "right", "left"
            in_fid, new_fid = st.get("old_prev"), st.get("new_prev")
        a = alpha

        # ① 新球先在远侧淡入（在并集底层）
        if new_fid:
            rn = self._ball_slot(body, new_side, step, edge)
            an = clamp((k - 0.10) / 0.90, 0.0, 1.0) * a
            if an > 0.02:
                self._paint_ball(p, rn, self.ball_info(new_fid), an, False, t, edge, new_side)

        # ② 两个形变体：中间岛体 → 目标球位；侧边球 → 中间岛体
        r_out = self._lerp_rect(body0, self._ball_slot(body, out_side, step, edge), k)
        r_in = self._lerp_rect(self._ball_slot(body0, in_side, step, edge), body, k) if in_fid else None

        def _shape(r: QtCore.QRectF) -> QtGui.QPainterPath:
            sp = QtGui.QPainterPath()
            rad = max(0.0, min(r.width(), r.height()) / 2.0)
            sp.addRoundedRect(r, rad, rad)
            return sp

        union = _shape(r_out)
        if r_in is not None:
            union = union.united(_shape(r_in))
        # 纯色底 + 白边（并集轮廓）
        p.save()
        p.setOpacity(max(0.0, min(1.0, a)))
        p.fillPath(union, self._ball_flat_color(False))
        width = island_edge_width()
        if width > 0.01:
            pen = QtGui.QPen(QtGui.QColor(255, 255, 255, 190), width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.strokePath(union, pen)
        p.restore()

        # ③ 内容：各自裁剪在自身形变形状内，位置/字号固定，只做淡入淡出
        p.save()
        self._clip_to_shape(p, r_out)
        a_ic = a * (1.0 - clamp((k - 0.12) / 0.36, 0.0, 1.0))
        if a_ic > 0.02:
            self._paint_func_content(p, r_out, a_ic, old_fid)
        a_ball = a * clamp((k - 0.52) / 0.40, 0.0, 1.0)
        if a_ball > 0.02:
            self._paint_ball_fg(p, self._ball_virtual_rect(r_out), self.ball_info(old_fid), a_ball)
        p.restore()
        if r_in is not None:
            p.save()
            self._clip_to_shape(p, r_in)
            a_ball2 = a * (1.0 - clamp((k - 0.12) / 0.36, 0.0, 1.0))
            if a_ball2 > 0.02:
                self._paint_ball_fg(p, self._ball_virtual_rect(r_in), self.ball_info(in_fid), a_ball2)
            a_ic2 = a * clamp((k - 0.52) / 0.40, 0.0, 1.0)
            if a_ic2 > 0.02:
                self._paint_func_content(p, r_in, a_ic2, in_fid)
            p.restore()

    def _ball_flat_color(self, hover: bool = False) -> QtGui.QColor:
        """BALL_MOUNT_FLAT: 灵动球纯色底：与灵动岛同主题色（tint；渐变主题取 tint 与 tint2 均值），
        透明 tint 合成到不透明底，不叠玻璃光泽/镜边。"""
        def opaque(c: QtGui.QColor) -> QtGui.QColor:
            if c.alpha() >= 255:
                return QtGui.QColor(c.red(), c.green(), c.blue())
            u = 0 if theme.dark else 255
            a = c.alphaF()
            return QtGui.QColor(round(c.red() * a + u * (1 - a)),
                                round(c.green() * a + u * (1 - a)),
                                round(c.blue() * a + u * (1 - a)))
        col = opaque(theme.tint())
        g2 = theme.pal.get("tint2")
        if g2:
            c2 = opaque(QtGui.QColor(*g2))
            col = QtGui.QColor(round((col.red() + c2.red()) / 2),
                               round((col.green() + c2.green()) / 2),
                               round((col.blue() + c2.blue()) / 2))
        if hover:
            target = 255 if theme.dark else 0
            m = 0.14
            col = QtGui.QColor(round(col.red() + (target - col.red()) * m),
                               round(col.green() + (target - col.green()) * m),
                               round(col.blue() + (target - col.blue()) * m))
        return col

    def _paint_ball_body(self, p: QtGui.QPainter, rect: QtCore.QRectF, hover: bool, alpha: float):
        """球体底色 + 白边（无阴影、流光与内容），常态球与动画共用。"""
        p.save()
        p.setOpacity(alpha)
        # 底色：主题纯色（与灵动岛同色系），无液态玻璃质感
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._ball_flat_color(hover))
        p.drawEllipse(rect)
        width = island_edge_width()
        if width > 0.01:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 190), width))
            p.drawEllipse(rect)
        p.restore()

    def _paint_ball(self, p: QtGui.QPainter, rect: QtCore.QRectF, info: dict, alpha: float, hover: bool,
                    t: float | None = None, edge: str = "top", side: str = "left"):
        self._paint_ball_body(p, rect, hover, alpha)
        self._paint_ball_fg(p, rect, info, alpha)

    def _paint_ball_fg(self, p: QtGui.QPainter, rect: QtCore.QRectF, info: dict, alpha: float):
        """BALL_SHIFT: 灵动球前景（图标 + 次要值），不画底色/镜边/流光，供常态球与换位形变共用。"""
        p.save()
        p.setOpacity(alpha)
        k = max(0.5, rect.width() / 40.0)
        # 图标（上半） + 次要值（下半）
        kind = info.get("kind")
        icon_rect = QtCore.QRectF(rect.x(), rect.y() + 5 * k, rect.width(), 17 * k)
        p.setPen(theme.text(0.92))
        isz = max(9, round(13 * k))
        if kind == "weather":
            # WEATHER_TEMP_BALL / WEATHER_WIND_BALL: 天气灵动球按「天气 → 灵动球内容」绘制气温或风
            if str(cfg.get("island.weather_ball_item", "temp") or "temp") == "wind":
                paint_weather_wind_ball(p, rect, self.wind_deg, self.wind_level)
            else:
                paint_weather_temp_ball(p, rect, str(info.get("value") or ""))
            p.restore()
            return
        elif kind == "music":
            p.setFont(icon_font(isz))
            p.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, info.get("glyph", G.MUSIC))
        elif kind == "clock":
            # CLOCK_BALL_STYLES: 灵动球时钟样式（8 种，设置页圆角正方形预览选择）
            style = str(cfg.get("island.clock_ball_style", "digits") or "digits")
            if style not in CLOCK_BALL_IDS:
                style = "digits"
            paint_clock_ball(p, rect, style)
            p.restore()
            return
        elif kind == "date":
            # 迷你日历
            cx, cy = rect.center().x(), rect.y() + 13.0 * k
            rr = QtCore.QRectF(cx - 6 * k, cy - 5 * k, 12 * k, 11 * k)
            pen = QtGui.QPen(theme.text(0.92), max(1.0, 1.2 * k))
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rr, 2 * k, 2 * k)
            p.drawLine(QtCore.QPointF(rr.left(), cy - 1.5 * k), QtCore.QPointF(rr.right(), cy - 1.5 * k))
            p.drawLine(QtCore.QPointF(cx - 3 * k, cy - 6.5 * k), QtCore.QPointF(cx - 3 * k, cy - 4 * k))
            p.drawLine(QtCore.QPointF(cx + 3 * k, cy - 6.5 * k), QtCore.QPointF(cx + 3 * k, cy - 4 * k))
        # 次要值
        val = str(info.get("value") or "")
        p.setFont(ui_font(max(8, round(9 * k)), W.DemiBold, num=(kind in ("clock", "weather", "date"))))
        p.setPen(theme.text(0.78))
        p.drawText(QtCore.QRectF(rect.x() + 2 * k, rect.y() + 21 * k, rect.width() - 4 * k, 13 * k),
                   Qt.AlignmentFlag.AlignCenter, val)
        p.restore()

    def mode(self) -> str:
        now = time.monotonic()
        if self.drop_hint:
            m = "drop"
        elif self.activity and now < self.activity["until"]:
            m = "activity"
        elif self.sub_active():
            m = "subtitle"            # 有人在说话时字幕优先；安静几秒后回到原视图（音乐 / 时间 / 小形象）
            self.activity = None
        else:
            self.activity = None
            if self.mount_active():
                m = "media" if self.current_func_id() == "music" else "mount"
            else:
                m = {"music": "media", "pet": "pet"}.get(self.view, "idle")
        if m != self._mode:
            self._mode = m
            self._mode_t = now
        return m

    def busy(self) -> bool:
        """是否需要持续动画帧。"""
        now = time.monotonic()
        st = getattr(self, "_shift", None)
        if st is not None and (st.get("t0") is None or now - st["t0"] < self.BALL_SHIFT_DUR + 0.1):
            return True
        return (self.mode() in ("media", "activity", "pet", "subtitle")
                or now - self._view_t < 1.4
                or now - self._mount_t < 1.4)

    # --- 尺寸 ---
    def size_hint(self) -> tuple[float, float]:
        m = self.mode()
        nb = sum(1 for v in self.badges.values() if v)
        if m == "drop":
            return W_DROP, H_DROP
        if m == "activity":
            a = self.activity
            t = a.get("type")
            if t in ("volume", "brightness"):
                return 280, H_ACT
            fm = QtGui.QFontMetrics(ui_font(13, W.DemiBold))
            w = 70 + fm.horizontalAdvance(a.get("title", "")) + QtGui.QFontMetrics(ui_font(12)).horizontalAdvance(a.get("sub", ""))
            return clamp(w + 24, 220, 460), H_ACT
        if m == "subtitle":
            return W_TEXT + nb * 12, H_SUB                        # 固定宽度：说话时不会一直伸缩
        if m == "media":
            if not self.playing() and not self.media.get("title"):
                return 190 + nb * 12, H_MEDIA
            return max(300, self._lyr_w) + 34 + nb * 12, H_MEDIA
        if m == "pet":
            return 150 + nb * 14, H_IDLE
        if m == "mount":
            cur = self.current_func_id()
            base = {"clock": 150, "date": 172}.get(cur, 160)
            if cur == "weather":
                # WEATHER_MOUNT: 左→右固定为天气图标 / 城市名称，其后按「显示内容」追加可选仪表
                shown = set(self._weather_shown_items())
                fm = QtGui.QFontMetrics(ui_font(13, W.Medium))
                city = self.weather_city
                text_w = 27 + ((fm.horizontalAdvance(city) + 8) if city else 0)
                n_g = int("temp" in shown) + int("wind" in shown)
                need = 18 + text_w + (7 + n_g * 34 + max(0, n_g - 1) * 4 if n_g else 0)
                base = max(150, need)
            return base + nb * 14, H_IDLE
        w = 150 + (64 if self.weather else 0) + nb * 14
        return w, H_IDLE

    # --- 绘制 ---
    def paint(self, p: QtGui.QPainter, r: QtCore.QRectF, alpha: float, peak: float):
        if alpha <= 0.01 or r.width() < 40:
            return
        m = self.mode()
        fade = ease_out((time.monotonic() - self._mode_t) / 0.28)
        a = alpha * fade
        self._peak = self._peak * 0.6 + peak * 0.4
        p.save()
        clip = r.adjusted(6, 0, -6, 0)
        if m == "mount" and self.current_func_id() == "weather":
            clip = r.adjusted(6, 0, -1, 0)   # 风罗盘贴近右缘，避免被通用裁切遮住
        p.setClipRect(clip, Qt.ClipOperation.IntersectClip)
        if m != "media":
            self.play_rect = None
        if m == "drop":
            self._paint_drop_hint(p, r, a)
        elif m == "activity":
            self._paint_activity(p, r, a)
        elif m == "subtitle":
            self._paint_subtitle(p, r, a)
        elif m == "media":
            if not self.media.get("title"):
                self._paint_no_media(p, r, a)
            else:
                self._paint_media(p, r, a)
        elif m == "pet":
            self._paint_pet(p, r, a)
        elif m == "mount":
            # BALL_MOUNT: 切换挂载功能时横向滑入过渡
            k = ease_out(clamp((time.monotonic() - self._mount_t) / 0.28, 0.0, 1.0))
            p.save()
            p.translate((1.0 - k) * self._mount_dir * 18.0, 0)
            self._paint_mount(p, r, a)
            p.restore()
        else:
            self._paint_idle(p, r, a)
        p.restore()
        if m != "activity":
            self._paint_dots(p, r, alpha)

    def _paint_dots(self, p, r, alpha):
        """（已关闭）切换视图时不显示页码小圆点。"""
        return
        k = time.monotonic() - self._view_t
        if k > 1.4:
            return
        a = alpha * (1.0 if k < 0.9 else max(0.0, 1 - (k - 0.9) / 0.5))
        n = len(self.views)
        cx = r.center().x()
        y = r.bottom() - 4.5 if r.height() > 30 else r.bottom() - 3
        for i, v in enumerate(self.views):
            on = v == self.view
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text((0.9 if on else 0.3) * a))
            w = 9 if on else 3.4
            x = cx + (i - (n - 1) / 2) * 9
            p.drawRoundedRect(QtCore.QRectF(x - w / 2, y - 1.7, w, 3.4), 1.7, 1.7)

    def _paint_subtitle(self, p, r, a):
        """两行字幕：上面日语（小字，较淡），下面中文（大字）；太长时保留结尾（最新的话）。"""
        x = r.x() + 18
        w = r.width() - 36 - (self._badges_w() if any(self.badges.values()) else 0)
        if any(self.badges.values()):
            self._badges(p, r.right() - 14, r.y() + 16, a)
        cy = r.center().y()
        fj, fz = ui_font(12), ui_font(15, W.DemiBold)
        fmj, fmz = QtGui.QFontMetrics(fj), QtGui.QFontMetrics(fz)

        def tail(fm, text):
            text = " ".join((text or "").split())
            if fm.horizontalAdvance(text) <= w:
                return text
            return fm.elidedText(text, Qt.TextElideMode.ElideLeft, int(w))
        jp = tail(fmj, self.sub_jp)
        zh = tail(fmz, self.sub_zh) or "…"
        top = QtCore.QRectF(x, cy - 22, w, 18)
        bot = QtCore.QRectF(x, cy - 3, w, 24)
        p.setFont(fj)
        p.setPen(theme.text(0.62 * a))
        p.drawText(top, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter, jp)
        p.setFont(fz)
        p.setPen(theme.text(a))
        p.drawText(bot, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter, zh)

    def _badges_w(self) -> float:
        return 12 + 12 * sum(1 for v in self.badges.values() if v)

    def _paint_no_media(self, p, r, a):
        cy = r.center().y()
        p.setFont(icon_font(14))
        p.setPen(theme.text(0.75 * a))
        p.drawText(QtCore.QRectF(r.x() + 16, r.y(), 22, r.height()), Qt.AlignmentFlag.AlignCenter, G.MUSIC)
        p.setFont(ui_font(13, W.Medium))
        p.setPen(theme.text2(a))
        p.drawText(QtCore.QRectF(r.x() + 46, r.y(), r.width() - 60, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "未在播放")
        _ = cy

    def _paint_pet(self, p, r, a):
        cx, cy = r.center().x(), r.center().y()
        sx, sy = getattr(self, "squash", (1.0, 1.0))
        amount, rel = getattr(self, "press", (0.0, 0.0))
        amount = clamp(amount, 0.0, 1.2)
        side_w = abs(rel)                     # 0 = 按在中间，1 = 按在一端
        lean = -rel * min(1.0, amount * 1.6)   # 向没被按的一侧倾斜
        self.pet.spread = amount * (1 - side_w) * 9.0
        self.pet.tilt = amount * (1 - side_w) * 14.0
        p.save()
        p.translate(cx, cy)
        p.translate(lean * 24.0, 0)            # 明显地偏向没被按的一侧
        p.rotate(lean * 18.0)
        p.scale(sx, sy)                       # 灵动岛被按压时表情一起被压扁
        p.translate(-cx, -cy)
        self.pet.paint(p, cx, cy - 1, 1.0, a, self.look, self.near)
        p.restore()
        x = r.right() - 14
        self._badges(p, x, cy, a)

    def _badges(self, p, right: float, cy: float, a: float) -> float:
        x = right
        for kind in ("mail", "wechat", "qq"):
            if self.badges.get(kind):
                c = QtGui.QColor(KIND_COLORS.get(kind, KIND_COLORS["other"]))
                c.setAlphaF(a)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawEllipse(QtCore.QPointF(x - 4, cy), 4, 4)
                x -= 13
        return x

    def _paint_mount(self, p, r, a):
        """BALL_MOUNT: 挂载功能在收起态岛体上的内容（时钟 / 天气 / 日期；音乐复用 media 视图）。"""
        self._paint_func_content(p, r, a, self.current_func_id())

    def _paint_func_content(self, p, r, a, cur):
        """BALL_SHIFT: 指定功能在胶囊上的内容（供收起态与换位形变共用）。"""
        if cur == "music":
            # BALL_SHIFT_MUSIC_FONT: 音乐沿用 media 视图排版（封面+13px Medium 标题/歌词），
            # 换位动画中不会出现放大/加粗的替代文案
            self._paint_media(p, r, a)
            return
        cy = r.center().y()
        x = r.x() + 18
        right = self._badges(p, r.right() - 14, cy, a) if any(self.badges.values()) else r.right() - 16
        if cur == "clock":
            # CLOCK_MOUNT: 秒显示 / 居中显示可在「设置 → 功能挂载」调整
            secs = bool(cfg.get("island.clock_seconds", True))
            centered = bool(cfg.get("island.clock_center", False))
            p.setFont(ui_font(17, W.DemiBold, num=True))
            p.setPen(theme.text(a))
            area = QtCore.QRectF(x, r.y(), max(10, right - x), r.height())
            align = Qt.AlignmentFlag.AlignVCenter | (
                Qt.AlignmentFlag.AlignHCenter if centered else Qt.AlignmentFlag.AlignLeft)
            p.drawText(area, align, clock_hms(None, secs))
        elif cur == "date":
            now = time.localtime()
            wd = WEEKDAYS[now.tm_wday] if 0 <= now.tm_wday < 7 else ""
            p.setFont(ui_font(15, W.DemiBold))
            p.setPen(theme.text(a))
            ds = f"{now.tm_mon}月{now.tm_mday}日"
            fm = QtGui.QFontMetrics(p.font())
            p.drawText(QtCore.QRectF(x, r.y(), fm.horizontalAdvance(ds) + 4, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, ds)
            if wd:
                xx = x + fm.horizontalAdvance(ds) + 8
                if xx < right - 10:
                    p.setFont(ui_font(13, W.Medium))
                    p.setPen(theme.text2(a))
                    p.drawText(QtCore.QRectF(xx, r.y(), right - xx, r.height()),
                               Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, wd)
        elif cur == "weather":
            # WEATHER_MOUNT: 左→右固定为天气图标 / 城市名称，其后按「显示内容」绘制可选仪表
            shown = set(self._weather_shown_items())
            temp = self.weather[1] if self.weather else "--°"
            if not any(self.badges.values()):
                right = r.right() - 3.2   # 胶囊缩短后右侧按仪表视觉边缘收口
            gh = min(r.height(), 34.0)
            gy = r.center().y() - gh / 2.0
            p.setFont(ui_font(13, W.Medium))
            fm = QtGui.QFontMetrics(p.font())
            city = self.weather_city
            p.save()
            p.setOpacity(p.opacity() * a)
            paint_weather_icon(p, QtCore.QRectF(x - 4, cy - 10, 20, 20), self.weather_icon)
            p.restore()
            gx = x + 27
            if city:
                p.setPen(theme.text(0.92 * a))
                p.drawText(QtCore.QRectF(gx, r.y(), max(10, right - gx), r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, city)
                gx += fm.horizontalAdvance(city) + 8
            gx += 7   # 仪表自身边缘留白较大，右移后与左侧图标视觉留白对齐
            p.save()
            p.setOpacity(p.opacity() * a)
            if "temp" in shown and gx + gh - 4.0 <= right:
                paint_weather_temp_ball(p, QtCore.QRectF(gx, gy, gh, gh), temp)
                gx += gh + 4
            if "wind" in shown and gx + gh - 4.0 <= right:
                paint_weather_wind_ball(p, QtCore.QRectF(gx, gy, gh, gh), self.wind_deg, self.wind_level)
                gx += gh + 4
            p.restore()

    def _weather_shown_items(self) -> list[str]:
        """WEATHER_MOUNT: 天气挂载当前开启的显示项（按 WEATHER_ITEM_IDS 规范顺序）。"""
        raw = cfg.get("island.weather_items", None)
        if not isinstance(raw, list):
            raw = list(WEATHER_DEFAULT_ITEMS)
        return [k for k in WEATHER_ITEM_IDS if k in raw]

    def _paint_drop_hint(self, p: QtGui.QPainter, r: QtCore.QRectF, a: float):
        """STATION_DRAG_HINT: 拖动文件时的灵动胶囊提示文案。"""
        p.setFont(ui_font(16, W.DemiBold))
        p.setPen(theme.text(0.98 * a))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._drop_hint_text)

    def _paint_idle(self, p, r, a):
        cy = r.center().y()
        now = time.localtime()
        p.setFont(ui_font(15, W.DemiBold, num=True))
        p.setPen(theme.text(a))
        txt = time.strftime("%H:%M", now)
        p.drawText(QtCore.QRectF(r.x() + 18, r.y(), 80, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        x = r.right() - 16
        x = self._badges(p, x, cy, a) - 4
        if self.weather:
            glyph, temp = self.weather[0], self.weather[1]
            fam = self.weather[2] if len(self.weather) > 2 else None
            p.setFont(ui_font(13, W.Medium, num=True))
            p.setPen(theme.text2(a))
            fm = QtGui.QFontMetrics(p.font())
            tw = fm.horizontalAdvance(temp)
            p.drawText(QtCore.QRectF(x - tw, r.y(), tw + 2, r.height()), Qt.AlignmentFlag.AlignVCenter, temp)
            f = icon_font(13)
            if fam:
                f.setFamilies([fam, "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
            p.setFont(f)
            p.drawText(QtCore.QRectF(x - tw - 22, r.y(), 20, r.height()), Qt.AlignmentFlag.AlignCenter, glyph)

    def _paint_media(self, p, r, a):
        cy = r.center().y()
        x = r.x() + 6
        cr = QtCore.QRectF(x + 2, cy - 13, 26, 26)
        p.setOpacity(a)
        if self.cover is not None:
            p.drawPixmap(cr.toRect(), self.cover)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.card(1.4))
            p.drawRoundedRect(cr, 7, 7)
            p.setFont(icon_font(13))
            p.setPen(theme.text(0.8))
            p.drawText(cr, Qt.AlignmentFlag.AlignCenter, G.MUSIC)
        p.setOpacity(1.0)
        # 最右侧：播放 / 暂停键（收起时也能直接点）；左边是音频律动条（跟随系统输出峰值）
        right = self._badges(p, r.right() - 14, cy, a) - 4 if any(self.badges.values()) else r.right() - 8
        pr = QtCore.QRectF(right - 28, cy - 14, 28, 28)
        self.play_rect = pr
        hov = self.play_hover
        if hov > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.hover() if hasattr(theme, "hover") else theme.card(1.2))
            p.setOpacity(a * hov)
            p.drawEllipse(pr.adjusted(1, 1, -1, -1))
            p.setOpacity(1.0)
        p.setFont(icon_font(14))
        p.setPen(theme.text(a))
        p.drawText(pr, Qt.AlignmentFlag.AlignCenter, G.PAUSE if self.media.get("playing") else G.PLAY)
        bars_w = 26
        bx = pr.left() - 6 - bars_w
        t = time.monotonic()
        pk = clamp(self._peak * 1.6, 0, 1)
        for i in range(4):
            target = 0.18 + pk * (0.55 + 0.45 * math.sin(t * (7.3 + i * 2.1) + i * 1.7) ** 2)
            self._bars[i] += (target - self._bars[i]) * 0.35
            h = 4 + 14 * self._bars[i]
            br = QtCore.QRectF(bx + i * 7, cy - h / 2, 3.6, h)
            c = theme.text(0.85 * a)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(br, 1.8, 1.8)
        # 中间：当前歌词（有歌词时）或 标题 · 歌手，过长时滚动
        tx = cr.right() + 10
        tw = bx - 10 - tx
        title = self.media.get("title", "")
        artist = self.media.get("artist", "")
        text = f"{title}  ·  {artist}" if artist else title
        idx, line, _tr = self.lyric_now()
        if line:
            text = line
        if idx != self._lyr_idx:                      # 换行：旧行上移淡出，新行从下方淡入
            self._lyr_prev = self._lyr_cur if self._lyr_idx != -2 else ""
            self._lyr_idx, self._lyr_t = idx, t
        self._lyr_cur = text
        k = ease_out((t - self._lyr_t) / 0.32)
        p.setFont(ui_font(13, W.Medium))
        fm = QtGui.QFontMetrics(p.font())
        full = fm.horizontalAdvance(text)
        p.save()
        p.setClipRect(QtCore.QRectF(tx, r.y(), tw, r.height()))
        if k < 1 and self._lyr_prev:
            p.setPen(theme.text(a * (1 - k)))
            p.drawText(QtCore.QRectF(tx, r.y() - 9 * k, tw, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if line else Qt.AlignmentFlag.AlignLeft),
                       fm.elidedText(self._lyr_prev, Qt.TextElideMode.ElideRight, int(tw)))
        p.translate(0, 9 * (1 - k) if self._lyr_prev else 0)
        p.setPen(theme.text(a * (k if self._lyr_prev else 1.0)))
        t = t - self._lyr_t                           # 滚动从这一行出现时开始计时
        if full <= tw:
            # 歌词居中显示；歌名 · 歌手靠左
            h_al = Qt.AlignmentFlag.AlignHCenter if line else Qt.AlignmentFlag.AlignLeft
            p.drawText(QtCore.QRectF(tx, r.y(), tw, r.height()), Qt.AlignmentFlag.AlignVCenter | h_al, text)
        else:
            gap = 40
            period = (full + gap) / 34.0      # 34 px/s
            ph = (t % (period + 2.0))
            off = 0 if ph < 2.0 else (ph - 2.0) * 34.0
            for k in (0, 1):
                p.drawText(QtCore.QRectF(tx - off + k * (full + gap), r.y(), full + 4, r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            # 两端渐隐
            for left in (True, False):
                g = QtGui.QLinearGradient(tx if left else tx + tw - 14, 0, tx + 14 if left else tx + tw, 0)
                g.setColorAt(0 if left else 1, QtGui.QColor(0, 0, 0, 255))
                g.setColorAt(1 if left else 0, QtGui.QColor(0, 0, 0, 0))
            # （渐隐需要独立图层，代价较高，这里省略，靠裁剪即可）
        p.restore()

    def _paint_activity(self, p, r, a):
        act = self.activity or {}
        cy = r.center().y()
        t = act.get("type")
        enter = ease_out((time.monotonic() - act.get("start", 0)) / 0.35)
        color = act.get("color")
        # 左侧图标圆
        d = 26
        cr = QtCore.QRectF(r.x() + 9, cy - d / 2, d, d)
        if color is not None:
            c = QtGui.QColor(color)
            c.setAlphaF(a)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawEllipse(cr)
            p.setPen(QtGui.QColor(255, 255, 255, round(255 * a)))
        else:
            p.setPen(theme.text(a))
        img = act.get("icon")
        if isinstance(img, QtGui.QPixmap):
            p.setOpacity(a)
            p.drawPixmap(cr.toRect(), img)
            p.setOpacity(1)
        else:
            p.setFont(icon_font(13 if color is not None else 16))
            p.drawText(cr, Qt.AlignmentFlag.AlignCenter, act.get("glyph", G.BELL))
        x = cr.right() + 10
        if t in ("volume", "brightness"):
            v = clamp(act.get("value", 0.0), 0, 1)
            bw = r.right() - 52 - x
            track = QtCore.QRectF(x, cy - 3, bw, 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.track())
            p.drawRoundedRect(track, 3, 3)
            p.setBrush(theme.text(a))
            p.drawRoundedRect(QtCore.QRectF(x, cy - 3, max(6, bw * v * enter), 6), 3, 3)
            p.setFont(ui_font(12.5, W.DemiBold, num=True))
            p.setPen(theme.text(a))
            p.drawText(QtCore.QRectF(r.right() - 48, r.y(), 34, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       "静音" if act.get("muted") else f"{round(v * 100)}")
            return
        title = act.get("title", "")
        sub = act.get("sub", "")
        p.setFont(ui_font(13, W.DemiBold))
        fm = QtGui.QFontMetrics(p.font())
        tw = fm.horizontalAdvance(title)
        avail = r.right() - 14 - x
        tc = act.get("title_color")
        p.setPen(QtGui.QColor(tc) if tc else theme.text(a))
        p.drawText(QtCore.QRectF(x, r.y(), min(tw + 2, avail), r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(title, Qt.TextElideMode.ElideRight, int(avail)))
        if sub and tw + 10 < avail:
            p.setFont(ui_font(12))
            fm2 = QtGui.QFontMetrics(p.font())
            sc = act.get("sub_color")
            p.setPen(QtGui.QColor(sc) if sc else theme.text2(a))
            sw = avail - tw - 10
            p.drawText(QtCore.QRectF(x + tw + 10, r.y(), sw, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm2.elidedText(sub, Qt.TextElideMode.ElideRight, int(sw)))
