# -*- coding: utf-8 -*-
"""通用控件：全部自绘、跟随主题；背景透明，直接落在毛玻璃上。"""
from __future__ import annotations

import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.config import cfg
from .anim import Spring, clamp
from .iosicons import draw_icon
from .theme import W, icon_font, theme, ui_font

Qt = QtCore.Qt
AA = QtGui.QPainter.RenderHint.Antialiasing


def repaint_all(w: QtWidgets.QWidget) -> None:
    """动画帧重绘：子控件落在半透明窗口上时，只 update 自己会留下上一帧的拖影，
    这里连顶层窗口一起标记重绘，让父级玻璃先重画、再画子控件。"""
    w.update()
    win = w.window()
    if win is not None and win is not w:
        win.update()

def painter(w: QtWidgets.QWidget) -> QtGui.QPainter:
    p = QtGui.QPainter(w)
    p.setRenderHint(AA)
    p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    return p


def squircle_path(r: QtCore.QRectF, rad: float, n: float | None = None, steps: int = 18) -> QtGui.QPainterPath:
    """# CARD_SQUIRCLE: G2 连续圆角（超椭圆 |x|^n+|y|^n=1；指数越小越清爽，越大越鼓）。

    直边与圆角衔接处曲率为 0，没有圆弧（G1）那种曲率突变，观感是苹果式连续圆角。
    n 省略时读取 settings 里的 ui.card_squircle_n（外观页滑块可调），范围 2.2–6.0。
    """
    if n is None:
        try:
            n = float(cfg.get("ui.card_squircle_n", 3.5))
        except Exception:  # noqa: BLE001
            n = 3.5
    n = max(2.2, min(6.0, float(n)))
    path = QtGui.QPainterPath()
    rad = max(0.0, min(float(rad), min(r.width(), r.height()) / 2.0))
    if rad <= 0.5 or r.width() <= 1 or r.height() <= 1:
        path.addRect(r)
        return path
    L, T, R, B = r.left(), r.top(), r.right(), r.bottom()
    pw = 2.0 / n

    def pts(cx, cy, mode):
        out = []
        for k in range(steps + 1):
            t = (k / steps) * (math.pi / 2.0)
            c = math.cos(t) ** pw
            s = math.sin(t) ** pw
            if mode == "tr":
                out.append(QtCore.QPointF(cx + rad * s, cy - rad * c))
            elif mode == "br":
                out.append(QtCore.QPointF(cx + rad * c, cy + rad * s))
            elif mode == "bl":
                out.append(QtCore.QPointF(cx - rad * s, cy + rad * c))
            else:
                out.append(QtCore.QPointF(cx - rad * c, cy - rad * s))
        return out

    path.moveTo(L + rad, T)
    for pt in pts(R - rad, T + rad, "tr"):
        path.lineTo(pt)
    for pt in pts(R - rad, B - rad, "br"):
        path.lineTo(pt)
    for pt in pts(L + rad, B - rad, "bl"):
        path.lineTo(pt)
    for pt in pts(L + rad, T + rad, "tl"):
        path.lineTo(pt)
    path.closeSubpath()
    return path


def glass_surface(p, r: QtCore.QRectF, rad: float | None = None, boost: float = 0.0,
                  shape: QtGui.QPainterPath | None = None, hairline: bool = True):
    """液态玻璃底：厚度阴影 + 平缓主体渐变 + 上沿发丝高光（沿形状、两端渐隐）。

    rad 默认取半高（胶囊）；卡片传圆角半径即可，顶边按直线处理。
    boost 用于悬停时整体提亮（叠加在主体两端的 alpha 上，不影响上沿高光）。
    shape 可传入自定义轮廓路径（如 G2 连续圆角），省略时按圆角矩形绘制。
    """
    if rad is None:
        rad = r.height() / 2.0
    rad = max(0.0, min(float(rad), min(r.width(), r.height()) / 2.0))
    base = theme.active_pill()
    # 1) 厚度：底下一层略下移的暗影，撑出玻璃边缘体积
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(0, 0, 0, 72))
    if shape is not None:
        p.save()
        p.translate(0.0, 1.1)
        p.drawPath(shape)
        p.restore()
    else:
        p.drawRoundedRect(r.adjusted(0.6, 1.6, -0.6, -0.6), rad, rad)
    # 2) 主体：几乎平的一层，整块极缓地由亮到暗
    top = QtGui.QColor(base)
    top.setAlphaF(min(1.0, base.alphaF() * 1.10 + boost))
    bot = QtGui.QColor(base)
    bot.setAlphaF(min(1.0, base.alphaF() * 0.88 + boost))
    g = QtGui.QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
    g.setColorAt(0.0, top)
    g.setColorAt(1.0, bot)
    p.setBrush(QtGui.QBrush(g))
    if shape is not None:
        p.drawPath(shape)
    else:
        p.drawRoundedRect(r, rad, rad)
    if not hairline:
        return
    # 3) 上沿高光：0.75px 发丝线，沿形状走约 40% 周长，两端渐隐
    _pw = 0.75
    _rr = r.adjusted(_pw / 2.0, _pw / 2.0, -_pw / 2.0, -_pw / 2.0)
    if _rr.width() <= 2.0 or _rr.height() <= 2.0:
        return
    _half_h = _rr.height() / 2.0
    _path = QtGui.QPainterPath()
    if rad >= _half_h - 0.75:
        # 胶囊：上沿由两段圆弧 + 直边组成
        _peri = 2.0 * max(0.0, _rr.width() - 2.0 * _half_h) + 2.0 * math.pi * _half_h
        _half = max(1.0, _peri * 0.40) / 2.0
        _straight_half = max(0.0, _rr.width() - 2.0 * _half_h) / 2.0
        _delta = min(179.0, math.degrees(max(0.0, _half - _straight_half) / max(0.5, _half_h)))
        _cx = _rr.center().x()
        if _delta <= 0.0:
            _path.moveTo(_cx - _half, _rr.top())
            _path.lineTo(_cx + _half, _rr.top())
            _gx0, _gx1 = _cx - _half, _cx + _half
        else:
            _lr = QtCore.QRectF(_rr.left(), _rr.top(), _half_h * 2.0, _half_h * 2.0)
            _rrect = QtCore.QRectF(_rr.right() - _half_h * 2.0, _rr.top(), _half_h * 2.0, _half_h * 2.0)
            _a0 = 90.0 + _delta
            _path.arcMoveTo(_lr, _a0)
            _path.arcTo(_lr, _a0, -_delta)
            _path.lineTo(_cx + _straight_half, _rr.top())
            _path.arcTo(_rrect, 90.0, -_delta)
            _sd = math.sin(math.radians(_delta))
            _gx0 = _rr.left() + _half_h - _half_h * _sd
            _gx1 = _rr.right() - _half_h + _half_h * _sd
    else:
        # 卡片：顶边是直线，两端各让出圆角
        _gx0 = _rr.left() + rad
        _gx1 = _rr.right() - rad
        if _gx1 - _gx0 < 1.0:
            _gx0, _gx1 = _rr.left(), _rr.right()
        _path.moveTo(_gx0, _rr.top())
        _path.lineTo(_gx1, _rr.top())
    if _gx1 - _gx0 < 1.0:
        _gx1 = _gx0 + 1.0
    _gg = QtGui.QLinearGradient(_gx0, 0.0, _gx1, 0.0)
    _gg.setColorAt(0.0, QtGui.QColor(255, 255, 255, 0))
    _gg.setColorAt(0.30, QtGui.QColor(255, 255, 255, 96))
    _gg.setColorAt(0.70, QtGui.QColor(255, 255, 255, 96))
    _gg.setColorAt(1.0, QtGui.QColor(255, 255, 255, 0))
    _pen = QtGui.QPen(QtGui.QBrush(_gg), _pw)
    _pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen)
    p.drawPath(_path)
    p.restore()
# GLASS_SURFACE: 液态玻璃材质单一实现（导航块 / 卡片共用）

def _ui_param(key: str, default: float) -> float:
    try:
        return float(cfg.get(f"ui.{key}", default))
    except Exception:  # noqa: BLE001
        return float(default)


BIG_CARD_BASE = 160.0   # 音乐页播放卡的 160 逻辑画布，作为所有大卡片的圆角基准


def big_card_radius(r: QtCore.QRectF) -> float:
    """大卡片（12×12 格）圆角：与音乐页播放卡同一视觉弧度（160 逻辑画布 × ui.card_radius_large）。"""
    return _ui_param("card_radius_large", 56.0) * (r.width() / BIG_CARD_BASE)


def frosted_big_card(p: QtGui.QPainter, r: QtCore.QRectF, boost: float = 0.0) -> None:
    """大卡片统一材质：圆角按 240/160 比例放大，其余与 frosted_card 完全一致。"""
    rad = big_card_radius(r)
    frosted_card(p, r, rad, boost=boost, fixed_radius=rad)


def frosted_card(p: QtGui.QPainter, r: QtCore.QRectF, rad: float, boost: float = 0.0,
                 fixed_radius: float | None = None) -> None:
    """# CARD_V3: 统一卡片材质——液态玻璃底 + 上黑下透渐变羽化 + 细镜边 + 顶/底高光带。

    # CARD_PARAM_TUNE: 外观参数都在 设置 → 外观 里可调（ui.card_*）：
    半径分两档（传入 >=52 视为大卡，40–51 视为正文卡），超椭圆指数 n，顶部压暗、渐隐终点，
    顶/底高光强度、高光线宽，镜边强度，玻璃底亮度。
    fixed_radius 不为 None 时使用指定圆角，不读取卡片半径参数。
    """
    if fixed_radius is not None:
        rad = float(fixed_radius)
    elif rad >= 52:
        rad = _ui_param("card_radius_large", 56.0)
    elif rad >= 40:
        rad = _ui_param("card_radius_small", 48.0)
    rad = max(0.0, min(float(rad), min(r.width(), r.height()) / 2.0))
    # CARD_SQUIRCLE: 全部卡片圆角改用 G2 连续超椭圆圆角
    path = squircle_path(r, rad)
    # CARD_GLASS_TOGGLE: 关闭「液态玻璃效果」后退化为普通简洁卡片（无玻璃底/压暗/镜边/高光）
    # CARD_FLAT_BRIGHT: 普通卡片底色比原 card 略亮一档（alpha ×1.6）
    if _ui_param("card_glass_enabled", 1.0) < 0.5:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.6))
        p.drawPath(path)
        return
    gboost = boost + max(-0.2, min(0.5, _ui_param("card_glass_boost", 0.0)))
    # 卡片自带贴合轮廓的高光，玻璃底不再画发丝弧线（大圆角时会露出半圆弧残影）
    glass_surface(p, r, rad, boost=gboost, shape=path, hairline=False)
    p.save()
    p.setClipPath(path)
    sc = QtGui.QLinearGradient(0, r.top(), 0, r.bottom())
    top_a = int(max(0.0, min(255.0, _ui_param("card_scrim_top", 236.0))))
    fade = max(0.25, min(1.0, _ui_param("card_scrim_fade", 0.72)))
    if theme.dark:
        sc.setColorAt(0.0, QtGui.QColor(4, 4, 6, top_a))
        sc.setColorAt(fade * 0.5, QtGui.QColor(4, 4, 6, int(top_a * 0.70)))
        sc.setColorAt(fade, QtGui.QColor(4, 4, 6, int(top_a * 0.17)))
        sc.setColorAt(1.0, QtGui.QColor(4, 4, 6, 0))
    else:
        lt = int(top_a * 0.11)
        sc.setColorAt(0.0, QtGui.QColor(0, 0, 0, lt))
        sc.setColorAt(fade * 0.76, QtGui.QColor(0, 0, 0, int(lt * 0.30)))
        sc.setColorAt(1.0, QtGui.QColor(0, 0, 0, 0))
    p.fillPath(path, sc)
    p.restore()
    rim_a = int(max(0.0, min(160.0, _ui_param("card_rim_alpha", 30.0))))
    rim = QtGui.QColor(255, 255, 255, rim_a) if theme.dark else QtGui.QColor(0, 0, 0, int(rim_a * 0.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QtGui.QPen(rim, 1.0))
    p.drawPath(squircle_path(r.adjusted(0.5, 0.5, -0.5, -0.5), max(0.0, rad - 0.5)))
    # CARD_EDGE_GLOW: 顶光效果——顶端与底端各一条细窄高光带（平缓渐隐，无中心凸起，底端弱于顶端）
    hw = max(0.3, min(3.0, _ui_param("card_glow_width", 1.1)))
    g_top = int(max(0.0, min(255.0, _ui_param("card_glow_top", 112.0))))
    g_bot = int(max(0.0, min(255.0, _ui_param("card_glow_bottom", 46.0))))
    if not theme.dark:
        g_top, g_bot = min(255, int(g_top * 1.8)), min(255, int(g_bot * 2.2))
    # CARD_RIM_GLOW: 贴合镜边形状的内侧高光带（宽度可调；竖向渐变：顶亮、侧淡、底弱）
    rw = max(0.0, min(6.0, _ui_param("card_rim_glow_width", 1.6)))
    if rw > 0.05:
        inset = rw / 2.0 + 0.4
        rpath = squircle_path(r.adjusted(inset, inset, -inset, -inset), max(0.0, rad - inset))
        vg = QtGui.QLinearGradient(0, r.top(), 0, r.bottom())
        a_top = int(g_top * 0.75)
        a_bot = int(g_bot * 0.85)
        a_mid = int(max(g_top, g_bot) * 0.05)
        vg.setColorAt(0.0, QtGui.QColor(255, 255, 255, a_top))
        vg.setColorAt(0.18, QtGui.QColor(255, 255, 255, max(a_mid, int(a_top * 0.35))))
        vg.setColorAt(0.5, QtGui.QColor(255, 255, 255, a_mid))
        vg.setColorAt(0.82, QtGui.QColor(255, 255, 255, max(a_mid, int(a_bot * 0.5))))
        vg.setColorAt(1.0, QtGui.QColor(255, 255, 255, a_bot))
        p.save()
        p.setClipPath(path)
        pen = QtGui.QPen(QtGui.QBrush(vg), rw)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(rpath)
        p.restore()
    # CARD_EDGE_GLOW: 沿卡片边缘轮廓走的高光线（线宽=card_glow_width；顶端最亮，两侧渐隐，底端弱）
    if g_top > 0 or g_bot > 0:
        einset = hw / 2.0 + 0.4
        epath = squircle_path(r.adjusted(einset, einset, -einset, -einset), max(0.0, rad - einset))
        eg = QtGui.QLinearGradient(0, r.top(), 0, r.bottom())
        eg.setColorAt(0.0, QtGui.QColor(255, 255, 255, g_top))
        eg.setColorAt(0.10, QtGui.QColor(255, 255, 255, int(g_top * 0.68)))
        eg.setColorAt(0.24, QtGui.QColor(255, 255, 255, int(g_top * 0.20)))
        eg.setColorAt(0.50, QtGui.QColor(255, 255, 255, 0))
        eg.setColorAt(0.76, QtGui.QColor(255, 255, 255, int(g_bot * 0.20)))
        eg.setColorAt(0.90, QtGui.QColor(255, 255, 255, int(g_bot * 0.68)))
        eg.setColorAt(1.0, QtGui.QColor(255, 255, 255, g_bot))
        p.save()
        p.setClipPath(path)
        pen = QtGui.QPen(QtGui.QBrush(eg), hw)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawPath(epath)
        p.restore()


def track_surface(p: QtGui.QPainter, r: QtCore.QRectF) -> None:
    """# SEG_TRACK: 分段控件的长胶囊底槽（内凹 + 发丝边），与顶部导航同款。"""
    _rad = r.height() / 2.0
    p.save()
    _path = QtGui.QPainterPath()
    _path.addRoundedRect(r, _rad, _rad)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.track())
    p.drawRoundedRect(r, _rad, _rad)
    p.setClipPath(_path)
    _g = QtGui.QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
    _g.setColorAt(0.0, QtGui.QColor(0, 0, 0, 46))
    _g.setColorAt(0.55, QtGui.QColor(0, 0, 0, 0))
    p.fillRect(r, _g)
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QtGui.QPen(theme.outline(), 0.7))
    p.drawRoundedRect(r, _rad, _rad)


def thick_surface(p: QtGui.QPainter, r: QtCore.QRectF, rad: float, primary: bool = False,
                  recess: bool = False, hover: float = 0.0, opacity: float = 1.0) -> None:
    """# THICK_GLASS_FLAT: 平色块 + 一圈很淡的柔影 + 一道细镜边。

    从测试页 D 拨钮反推的做法：不做明暗渐变，也不加顶部亮边 / 底部内暗线——
    那两层叠在深色底上会发脏，看起来就是「不和谐的阴影和高光」。
    """
    op = clamp(opacity, 0.0, 1.0)
    if op <= 0.01:
        return
    dark = bool(theme.dark)
    p.setPen(Qt.PenStyle.NoPen)
    for spread, alpha in ((1.6, 22), (0.6, 40)):
        p.setBrush(QtGui.QColor(0, 0, 0, int(alpha * op)))
        rr = r.adjusted(-spread, -spread + 1.2, spread, spread + 1.2)
        p.drawRoundedRect(rr, rad + spread, rad + spread)
    if recess:
        # FLAT_RAIL: 轨道用试片那种很淡的 0.1 白（深色）/ 0.12 黑（浅色），不再挖成黑槽
        fill = QtGui.QColor(255, 255, 255, int(26 * op)) if dark else QtGui.QColor(0, 0, 0, int(30 * op))
    elif primary:
        fill = QtGui.QColor(255, 255, 255, int(242 * op))
    elif dark:
        fill = QtGui.QColor(255, 255, 255, int((32 + 12 * hover) * op))
    else:
        # LIGHT_FLAT: 浅色主题面板接近纯白，白块看不见；用主题轨道色（带一点主色调，
        # 比纯黑更贴合 sky / fluid_day 这类暖色或蓝调背景）压出很淡的一层
        _tr = theme.track()
        fill = QtGui.QColor(_tr.red(), _tr.green(), _tr.blue(),
                            int(min(38, _tr.alpha() * 0.9 + 10 * hover) * op))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(r, rad, rad)
    p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, int((52 if dark else 18) * op)), 1.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), max(0.5, rad - 0.6), max(0.5, rad - 0.6))


class Themed:
    """混入：主题切换时自动重绘。"""
    def _hook_theme(self):
        theme.changed.connect(self._on_theme)

    def _on_theme(self):
        try:
            self.update()
        except RuntimeError:
            pass


class Hoverable(QtWidgets.QWidget, Themed):
    clicked = QtCore.Signal()
    right_clicked = QtCore.Signal()
    GROW = 0.0  # HOVER_GROW: 悬停放大比例，0 = 不放大（卡片类保持原样）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = Spring(0, 420, 1.0, 0.01)
        self._press = Spring(0, 600, 0.7, 0.01)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._last = time.perf_counter()
        # HOVER_GROW: 静止几何（放大基准）+ 原始尺寸上限
        self._rest = QtCore.QRect()
        self._max_rest = QtCore.QSize()
        self._max_bumped = False
        self._growing = False
        self._hook_theme()

    def _kick(self):
        if not self._timer.isActive():
            self._last = time.perf_counter()
            self._timer.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._last)
        self._last = now
        self._hover.step(dt)
        self._press.step(dt)
        self._apply_grow()  # HOVER_GROW: 悬停时控件整体放大
        # SMOOTH_HOVER: 只有真的在改几何（放大/回落）时才整窗重绘——整窗重绘会把设置面板
        # 里几十个子控件每帧全部重画一遍，16ms 内画不完就掉帧；单纯变色只重绘本控件即可，
        # Qt 对非不透明子控件会自动连父级同区域一起刷，不会留拖影。
        if self.GROW > 0.0 and (self._hover.x > 0.001 or self._growing):
            repaint_all(self)  # ANIM_GHOST: 放大中的帧要连顶层窗口重绘，否则留残影
        else:
            self.update()
        if self._hover.rest and self._press.rest:
            self._timer.stop()

    def enterEvent(self, e):
        # GROW_REST_SYNC: 子控件常由代码 move() 摆放（如输入框右上角的发送键），
        # 早期 resizeEvent 记下的静止基准还停在 (0,0)，一悬停就会被放大逻辑搬回父级左上角。
        # 进入前按当前真实几何重记一次基准。
        self._sync_rest()
        self._hover.to(1)
        self._kick()

    def leaveEvent(self, e):
        self._hover.to(0)
        self._press.to(0)
        self._kick()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press.to(1)
            self._kick()
        e.accept()

    def mouseReleaseEvent(self, e):
        self._press.to(0)
        self._kick()
        if self.rect().contains(e.position().toPoint()):
            if e.button() == Qt.MouseButton.LeftButton:
                self.clicked.emit()
            elif e.button() == Qt.MouseButton.RightButton:
                self.right_clicked.emit()
        e.accept()

    def press_scale(self) -> float:
        return 1.0 - 0.06 * self._press.x

    # ---- HOVER_GROW: 悬停放大 ----
    def _sync_rest(self):
        """静止时记录布局给的几何与尺寸上限，作为放大基准。"""
        if self._growing or self._hover.x > 0.01:
            return
        g = self.geometry()
        if g.width() > 0 and g.height() > 0:
            self._rest = QtCore.QRect(g)
            self._max_rest = self.maximumSize()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_rest()

    def _paint_frame(self, p) -> QtCore.QRectF:
        """以静止尺寸为坐标系绘制，悬停时整体放大 GROW（含图标与文字）。"""
        g = 1.0 + self.GROW * self._hover.x
        base = self._rest
        if base.isEmpty():
            base = self.rect()
        w = float(base.width())
        h = float(base.height())
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.scale(g, g)
        r = QtCore.QRectF(-w / 2.0, -h / 2.0, w, h).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        return r

    def _apply_grow(self):
        """按 hover 进度把控件几何以中心为基准放大（Qt 会把绘制裁在自身 rect 内，所以必须真变大）。"""
        if self.GROW <= 0.0:
            return
        if self._rest.isEmpty():
            self._sync_rest()
            if self._rest.isEmpty():
                return
        r = self._rest
        g = 1.0 + self.GROW * self._hover.x
        if abs(g - 1.0) < 0.0015:
            if self._max_bumped:
                self._growing = True
                try:
                    self._max_bumped = False
                    self.setMaximumSize(self._max_rest)
                    self.setGeometry(r)
                finally:
                    self._growing = False
            return
        w = max(1, int(round(r.width() * g)))
        h = max(1, int(round(r.height() * g)))
        x = r.x() - (w - r.width()) // 2
        y = r.y() - (h - r.height()) // 2
        par = self.parentWidget()
        if par is not None:
            # GROW_SAFE: 某些页面用类属性 height 覆盖了 QWidget.height，直接取方法会 TypeError
            ps = par.size()
            pw, ph = ps.width(), ps.height()
            if w <= pw:
                x = max(0, min(x, pw - w))
            if h <= ph:
                y = max(0, min(y, ph - h))
        if self.width() == w and self.height() == h and self.x() == x and self.y() == y:
            return
        self._growing = True
        try:
            if not self._max_bumped:
                self._max_rest = self.maximumSize()
            self._max_bumped = True
            self.setMaximumSize(max(w, 1), max(h, 1))
            self.setGeometry(x, y, w, h)
            self.raise_()
        finally:
            self._growing = False


class IconButton(Hoverable):
    """圆形图标按钮：悬停时出现半透明白底。"""

    GROW = 0.15  # HOVER_GROW
    hover_boost = False  # SEND_HOVER: True 时悬停只加亮填充、不放大尺寸

    def __init__(self, glyph: str, size: int = 32, icon_px: int = 15, tip: str = "", parent=None,
                 filled: bool = False, vector_icon: str | None = None):
        super().__init__(parent)
        self.glyph = glyph
        self.vector_icon = vector_icon
        self.icon_px = icon_px
        self.filled = filled
        self.active = False
        self.color: QtGui.QColor | None = None
        self.setFixedSize(size, size)
        if tip:
            self.setToolTip(tip)

    def set_glyph(self, g: str):
        if g != self.glyph:
            self.glyph = g
            self.update()

    def set_active(self, on: bool):
        if on != self.active:
            self.active = on
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = self._paint_frame(p)  # HOVER_GROW
        if self.active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.color or theme.fill())
            p.drawEllipse(r)
        elif getattr(self, "thick", False):
            # TRIAL_BTN: 设置页图标按钮＝测试页「重置」那种玻璃底（圆，半径 h/2）
            # 静止时也有底（淡一点），悬停加亮——否则关闭/返回按钮静止态像不存在
            p.save()
            p.setOpacity(1.0 if self.filled else (0.62 + 0.38 * clamp(self._hover.x, 0.0, 1.0)))
            if theme.dark:
                glass_surface(p, r, r.height() / 2.0, boost=0.10 * self._hover.x)
            else:
                thick_surface(p, r, r.height() / 2.0, primary=False, hover=self._hover.x)
            p.restore()
        elif self.filled or self._hover.x > 0.01:
            bg = QtGui.QColor(theme.card() if self.filled else theme.hover())
            if not self.filled:
                a = bg.alphaF() * self._hover.x
                if getattr(self, "hover_boost", False):
                    # SEND_HOVER: 发送键靠填充提亮给反馈，比放大更稳、不糊字
                    a = max(a, 0.16 * clamp(self._hover.x, 0.0, 1.0))
                bg.setAlphaF(min(1.0, a))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawEllipse(r)
        # ICON_FG: thick 的玻璃图标跟主题亮色底块文字色走（胭脂粉玻璃要黑字），其余不变
        if self.active:
            fg = QtGui.QColor(20, 20, 24)
        elif self.color is not None:
            fg = self.color
        elif getattr(self, "thick", False):
            fg = theme.pill_text()
        else:
            fg = theme.text(0.9 + 0.1 * clamp(self._hover.x, 0.0, 1.0))
        if self.active and self.color is not None:
            fg = QtGui.QColor("white")
        p.setPen(fg)
        if self.vector_icon:
            draw_icon(p, self.vector_icon, r, fg)
        else:
            p.setFont(icon_font(self.icon_px))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.glyph)


class PillButton(Hoverable):
    """胶囊按钮：图标 + 文字。"""
    GROW = 0.15  # HOVER_GROW

    def __init__(self, text: str, glyph: str = "", parent=None, height: int = 30, primary: bool = False,
                 glass: bool = False):
        super().__init__(parent)
        self.text = text
        self.glyph = glyph
        self.primary = primary
        # CLIP_CLEAR_GLASS
        self.glass = glass
        self.setFixedHeight(height)
        self._fit()

    def _fit(self):
        fm = QtGui.QFontMetrics(ui_font(12.5, W.Medium))
        w = fm.horizontalAdvance(self.text) + 26 + (20 if self.glyph else 0)
        cap = self._max_rest.width() if not self._max_rest.isEmpty() else self.maximumWidth()
        self.setMinimumWidth(min(w, cap))

    def set_text(self, t: str):
        self.text = t
        self._fit()
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = self._paint_frame(p)  # HOVER_GROW
        p.setPen(Qt.PenStyle.NoPen)
        if getattr(self, "glass", False):
            glass_surface(p, r, r.height() / 2.0, boost=0.14 * self._hover.x)
        elif getattr(self, "thick", False):
            # TRIAL_BTN: 设置页文字按钮＝测试页「重置」那种玻璃底（悬停加 boost）
            if theme.dark:
                glass_surface(p, r, r.height() / 2.0, boost=0.10 * self._hover.x)
            else:
                # LIGHT_BTN: 浅色主题面板接近纯白，玻璃底看不见，改用淡黑块 + 深字
                thick_surface(p, r, r.height() / 2.0, primary=False, hover=self._hover.x)
        else:
            bg = theme.fill() if self.primary else theme.card(1.0 + 0.6 * self._hover.x)
            p.setBrush(bg)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        # GLASS_FG: 玻璃底上的字跟主题的「亮色底块文字色」走——rouge 的粉玻璃要配黑字，
        # 深色/纯黑/流体配白字，浅色系配深字，用固定白色在胭脂主题上会糊
        if getattr(self, "glass", False) or getattr(self, "thick", False):
            fg = theme.pill_text()
        else:
            fg = QtGui.QColor(20, 20, 24) if self.primary else theme.text(0.92)
        p.setPen(fg)
        if self.glyph and not self.text:
            # ICON_ONLY: 只有图标时居中并略放大
            p.setFont(icon_font(max(14, round(r.height() * 0.42))))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.glyph)
            return
        x = r.x() + 13
        if self.glyph:
            p.setFont(icon_font(13))
            p.drawText(QtCore.QRectF(x, r.y(), 16, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
            x += 20
        p.setFont(ui_font(12.5, W.Medium))
        tw = r.right() - x - 11
        p.drawText(QtCore.QRectF(x, r.y(), tw, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QtGui.QFontMetrics(p.font()).elidedText(self.text, Qt.TextElideMode.ElideRight, int(tw)))


class Label(QtWidgets.QWidget, Themed):
    """主题文字：level 1/2/3 = 主/次/弱。支持省略号与可选滚动(marquee)。"""
    clicked = QtCore.Signal()

    def __init__(self, text: str = "", px: float = 13, weight=W.Normal, level: int = 1, parent=None,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, num: bool = False,
                 color: QtGui.QColor | None = None, wrap: bool = False):
        super().__init__(parent)
        self._text = text
        self.font_ = ui_font(px, weight, num)
        self.level = level
        self.align = align
        self.color = color
        self.wrap = wrap
        fm = QtGui.QFontMetrics(self.font_)
        if not wrap:
            self.setFixedHeight(fm.height() + 2)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred if not wrap else QtWidgets.QSizePolicy.Policy.Expanding,
                           QtWidgets.QSizePolicy.Policy.Fixed if not wrap else QtWidgets.QSizePolicy.Policy.Expanding)
        self._hook_theme()

    def sizeHint(self):
        fm = QtGui.QFontMetrics(self.font_)
        return QtCore.QSize(fm.horizontalAdvance(self._text) + 4, fm.height() + 2)

    def minimumSizeHint(self):
        return QtCore.QSize(0, QtGui.QFontMetrics(self.font_).height() + 2)

    def setText(self, t: str):
        t = t or ""
        if t != self._text:
            self._text = t
            self.updateGeometry()
            self.update()

    def text(self) -> str:
        return self._text

    def set_color(self, c: QtGui.QColor | None):
        self.color = c
        self.update()

    def mouseReleaseEvent(self, e):
        self.clicked.emit()

    def paintEvent(self, e):
        p = painter(self)
        p.setFont(self.font_)
        c = self.color or (theme.text() if self.level == 1 else theme.text2() if self.level == 2 else theme.text3())
        p.setPen(c)
        r = QtCore.QRectF(self.rect())
        if self.wrap:
            p.drawText(r, int(self.align) | int(Qt.TextFlag.TextWordWrap), self._text)
        else:
            fm = QtGui.QFontMetrics(self.font_)
            p.drawText(r, self.align, fm.elidedText(self._text, Qt.TextElideMode.ElideRight, int(r.width())))


class Slider(QtWidgets.QWidget, Themed):
    """iOS 控制中心风格的粗滑块：整条可拖；横向左侧图标，竖向底部图标（仅滑块类容器可用竖向胶囊）。"""
    moved = QtCore.Signal(float)        # 拖动中（0..1）
    released = QtCore.Signal(float)
    icon_clicked = QtCore.Signal()

    def __init__(self, glyph: str, parent=None, height: int = 34, vertical: bool = False):
        super().__init__(parent)
        self.glyph = glyph
        self.vertical = bool(vertical)   # SLIDER_VERTICAL: 竖向胶囊滑块（3×7 格，仅滑块类容器）
        self.value = 0.0
        self.shown = Spring(0, 520, 1.0, 0.002)
        self.dragging = False
        self._drag_start_value = 0.0
        self._drag_start_shown = 0.0
        self.label = ""
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._t = QtCore.QTimer(self, interval=16, timeout=self._tick)
        self._last = time.perf_counter()
        self._hook_theme()

    def set_value(self, v: float, animate: bool = True):
        if self.dragging:
            return
        self.value = clamp(v, 0, 1)
        self.shown.to(self.value)
        if not animate:
            self.shown.snap(self.value)
        self._kick()

    def _kick(self):
        if not self._t.isActive():
            self._last = time.perf_counter()
            self._t.start()

    def _tick(self):
        now = time.perf_counter()
        self.shown.step(min(0.05, now - self._last))
        self._last = now
        repaint_all(self)
        if self.shown.rest:
            self._t.stop()

    def _val_at(self, x: float, y: float = 0.0) -> float:
        if self.vertical:
            return clamp(1.0 - y / max(1, self.height()), 0, 1)
        return clamp(x / max(1, self.width()), 0, 1)

    def _icon_at(self, pos) -> bool:
        if self.vertical:
            return pos.y() >= self.height() - self.width() * 0.9
        return pos.x() < self.height() * 0.9

    def mousePressEvent(self, e):
        if self._icon_at(e.position()):
            self._icon_press = True
            return
        self._icon_press = False
        self._drag_start_value = self.value
        self._drag_start_shown = float(self.shown.x)
        self.dragging = True
        self.value = self._val_at(e.position().x(), e.position().y())
        self.shown.to(self.value)
        self._kick()
        self.moved.emit(self.value)

    def cancel_drag(self):
        """T03_DRAG_GUARD: 拖动中断时取消拖动并恢复到按下前的位置（不触发 released）。"""
        self._icon_press = False
        if not self.dragging:
            return
        self.dragging = False
        self.value = self._drag_start_value
        self.shown.snap(self._drag_start_shown)
        self._kick()
        self.update()

    def hideEvent(self, e):
        self.cancel_drag()
        super().hideEvent(e)

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.value = self._val_at(e.position().x(), e.position().y())
            self.shown.to(self.value)
            self._kick()
            self.moved.emit(self.value)

    def mouseReleaseEvent(self, e):
        if getattr(self, "_icon_press", False):
            self._icon_press = False
            self.icon_clicked.emit()
            return
        if self.dragging:
            self.dragging = False
            self.released.emit(self.value)

    def wheelEvent(self, e):
        """滑块不响应滚轮（只允许点击与拖动），滚轮事件交给外层。"""
        e.ignore()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = min(r.width(), r.height()) / 2
        path = QtGui.QPainterPath()
        path.addRoundedRect(r, rad, rad)
        # CTRL_GLASS: 控制页模块用液态玻璃
        if getattr(self, "thick", False):
            thick_surface(p, r, rad, recess=True)
        else:
            glass_surface(p, r, rad, boost=0.10)
        v = clamp(self.shown.x, 0, 1)
        if self.vertical:
            if v > 0:
                fh = max(r.width(), r.height() * v)
                fr = QtCore.QRectF(r.x(), r.bottom() - fh, r.width(), fh)
                fp = QtGui.QPainterPath()
                fp.addRoundedRect(fr, rad, rad)
                if getattr(self, "thick", False):
                    thick_surface(p, fr, rad, primary=True)
                else:
                    p.fillPath(fp, theme.fill())
            # SLIDER_VERTICAL: 竖向胶囊滑块——底部图标、顶部数值；从下往上填充
            icon_h = r.width() * 1.05
            icon_rect = QtCore.QRectF(r.x(), r.bottom() - icon_h, r.width(), icon_h)
            icon_px = min(20, max(14, round(r.width() * 0.32)))
            p.setFont(icon_font(icon_px))
            covers_icon = v * r.height() > icon_h * 0.55
            p.setPen(QtGui.QColor(30, 30, 34) if covers_icon else theme.text(0.85))
            p.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, self.glyph)
            txt = self.label or f"{round(v * 100)}"
            p.setFont(ui_font(min(16, max(11.5, round(r.width() * 0.26))), W.Medium, num=True))
            p.setPen(QtGui.QColor(30, 30, 34, 170) if v > 0.78 else theme.text2())
            p.drawText(QtCore.QRectF(r.x(), r.y() + 14, r.width(), 26), Qt.AlignmentFlag.AlignCenter, txt)
            return
        if v > 0:
            fw = max(r.height(), r.width() * v)
            fr = QtCore.QRectF(r.x(), r.y(), fw, r.height())
            fp = QtGui.QPainterPath()
            fp.addRoundedRect(fr, rad, rad)
            if getattr(self, "thick", False):
                thick_surface(p, fr, rad, primary=True)
            else:
                p.fillPath(fp, theme.fill())
        # 图标：在填充上用深色，在轨道上用主题色
        # SLIDER_BIG: 高滑块按高度放大图标与数值字号
        p.setFont(icon_font(min(20, max(14, round(r.height() * 0.32)))))
        p.setPen(QtGui.QColor(30, 30, 34) if v * r.width() > r.height() * 0.8 else theme.text(0.85))
        p.drawText(QtCore.QRectF(r.x(), r.y(), r.height() * 1.05, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
        txt = self.label or f"{round(v * 100)}"
        p.setFont(ui_font(min(16, max(11.5, round(r.height() * 0.26))), W.Medium, num=True))
        p.setPen(QtGui.QColor(30, 30, 34, 170) if v > 0.9 else theme.text2())
        p.drawText(r.adjusted(0, 0, -12, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, txt)


class Tile(Hoverable):
    """控制中心磁贴：圆形图标 + 标题 + 副标题；on 时图标圆为蓝色。"""
    def __init__(self, glyph: str, title: str, parent=None, height: int = 52):
        super().__init__(parent)
        self.glyph = glyph
        self.title = title
        self.sub = ""
        self.on = False
        self.enabled_ = True
        self.on_spring = Spring(0, 380, 0.85, 0.005)
        self.setFixedHeight(height)
        self.setMinimumWidth(120)

    def set_state(self, on: bool, sub: str = "", enabled: bool = True):
        changed = on != self.on or sub != self.sub or enabled != self.enabled_
        self.on, self.sub, self.enabled_ = on, sub, enabled
        self.on_spring.to(1.0 if on else 0.0)
        if changed:
            self._kick()

    def _tick(self):
        self.on_spring.step(0.016)
        super()._tick()
        if not self.on_spring.rest and not self._timer.isActive():
            self._timer.start()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        # CTRL_GLASS: 控制页模块用液态玻璃
        # TILE_CAPSULE: 磁贴用半高圆角，左右两侧为半圆
        glass_surface(p, r, r.height() / 2.0, boost=0.10 * self._hover.x)
        d = r.height() - 16
        cr = QtCore.QRectF(r.x() + 8, r.y() + 8, d, d)
        t = clamp(self.on_spring.x, 0.0, 1.0)
        off = theme.track()
        on = theme.on_color()
        col = QtGui.QColor(
            round(off.red() + (on.red() - off.red()) * t),
            round(off.green() + (on.green() - off.green()) * t),
            round(off.blue() + (on.blue() - off.blue()) * t),
            round(off.alpha() + (255 - off.alpha()) * t))
        p.setBrush(col)
        p.drawEllipse(cr)
        p.setFont(icon_font(15))
        p.setPen(theme.on_fg() if t > 0.5 else theme.text(0.85))
        p.drawText(cr, Qt.AlignmentFlag.AlignCenter, self.glyph)
        tx = cr.right() + 9
        tw = r.right() - tx - 6
        a = 1.0 if self.enabled_ else 0.45
        p.setFont(ui_font(12.5, W.DemiBold))
        p.setPen(theme.text(a))
        fm = QtGui.QFontMetrics(p.font())
        if self.sub:
            p.drawText(QtCore.QRectF(tx, r.y() + 7, tw, r.height() / 2 - 5),
                       Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(self.title, Qt.TextElideMode.ElideRight, int(tw)))
            p.setFont(ui_font(11))
            fm2 = QtGui.QFontMetrics(p.font())
            p.setPen(theme.text2(a))
            p.drawText(QtCore.QRectF(tx, r.center().y() + 1, tw, r.height() / 2 - 6),
                       Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                       fm2.elidedText(self.sub, Qt.TextElideMode.ElideRight, int(tw)))
        else:
            p.drawText(QtCore.QRectF(tx, r.y(), tw, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(self.title, Qt.TextElideMode.ElideRight, int(tw)))


class Segmented(QtWidgets.QWidget, Themed):
    """分段选择：选中项半透明白色圆角底，底块弹性滑动。"""
    changed = QtCore.Signal(int)

    def __init__(self, items: list[str], parent=None, height: int = 28, rows: int = 1,
                 track: bool = False):
        super().__init__(parent)
        self.items = items
        self.index = 0
        self.rows = max(1, int(rows))
        self.cols = max(1, (len(items) + self.rows - 1) // self.rows)
        self.pos_ = Spring(0, 520, 0.72, 0.002)
        # SEG_TRACK: 模式切换用底槽+玻璃高亮块
        self.track = track
        self.setFixedHeight(height * self.rows)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        fm = QtGui.QFontMetrics(ui_font(12, W.Medium))
        self.setMinimumWidth(sum(fm.horizontalAdvance(t) + 24 for t in items[:self.cols]))
        self._t = QtCore.QTimer(self, interval=16, timeout=self._tick)
        self._hook_theme()

    def set_index(self, i: int, emit: bool = False):
        i = int(clamp(i, 0, len(self.items) - 1))
        if i != self.index:
            self.index = i
            self.pos_.to(i)
            self._t.start()
            if emit:
                self.changed.emit(i)

    def _tick(self):
        self.pos_.step(0.016)
        repaint_all(self)
        if self.pos_.rest:
            self._t.stop()

    def mouseReleaseEvent(self, e):
        col = int(e.position().x() / max(1, self.width() / self.cols))
        row = int(e.position().y() / max(1, self.height() / self.rows))
        idx = row * self.cols + col
        if idx < len(self.items):
            self.set_index(idx, emit=True)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        cw = r.width() / self.cols
        ch = r.height() / self.rows
        sel_row, sel_col = divmod(self.index, self.cols)
        sel_x = cw * self.pos_.x if self.rows == 1 else cw * sel_col
        sel = QtCore.QRectF(r.x() + sel_x + 2, r.y() + ch * sel_row + 2, cw - 4, ch - 4)
        if getattr(self, "thick", False):
            # THICK_GLASS: 设置页分段控件——凹槽轨道 + 实心石英选中块
            thick_surface(p, QtCore.QRectF(r.x() + 0.5, r.y() + 0.5, r.width() - 1.0, r.height() - 1.0),
                          r.height() / 2.0)
            p.setPen(Qt.PenStyle.NoPen)
            thick_surface(p, sel, sel.height() / 2.0, primary=True)
        elif getattr(self, "track", False):
            track_surface(p, QtCore.QRectF(r.x() + 0.5, r.y() + 0.5, r.width() - 1.0, r.height() - 1.0))
            p.setPen(Qt.PenStyle.NoPen)
            glass_surface(p, sel, sel.height() / 2.0, boost=0.0)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.active_pill())
            p.drawRoundedRect(sel, sel.height() / 2, sel.height() / 2)
        p.setFont(ui_font(12, W.Medium))
        _thick = getattr(self, "thick", False)
        for i, t in enumerate(self.items):
            row, col = divmod(i, self.cols)
            cell = QtCore.QRectF(r.x() + cw * col, r.y() + ch * row, cw, ch)
            if getattr(self, "thick", False) and i == self.index:
                # FLAT_SEG: 选中块是白实心，字必须用深色，否则白字压白块看不见
                p.setPen(QtGui.QColor(20, 20, 24))
            else:
                p.setPen(theme.pill_text() if i == self.index else theme.text(0.6))
            p.drawText(cell, Qt.AlignmentFlag.AlignCenter, t)


class Sparkline(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None, color: QtGui.QColor | None = None, fixed_max: float | None = None):
        super().__init__(parent)
        self.values: list[float] = []
        self.color = color
        self.fixed_max = fixed_max
        self.baseline: float | None = None
        self._hook_theme()

    def set_values(self, vals, baseline: float | None = None):
        self.values = [float(v) for v in vals if v is not None]
        self.baseline = baseline
        self.update()

    def paintEvent(self, e):
        if len(self.values) < 2:
            return
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 2, -1, -2)
        vs = self.values
        lo = 0.0 if self.fixed_max else min(vs + ([self.baseline] if self.baseline is not None else []))
        hi = self.fixed_max or max(vs + ([self.baseline] if self.baseline is not None else []))
        if hi - lo < 1e-9:
            hi = lo + 1
        n = len(vs)
        pts = [QtCore.QPointF(r.x() + r.width() * i / (n - 1), r.bottom() - (v - lo) / (hi - lo) * r.height())
               for i, v in enumerate(vs)]
        col = QtGui.QColor(self.color or theme.text(0.8))
        path = QtGui.QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        fill = QtGui.QPainterPath(path)
        fill.lineTo(r.right(), r.bottom())
        fill.lineTo(r.x(), r.bottom())
        fill.closeSubpath()
        g = QtGui.QLinearGradient(0, r.top(), 0, r.bottom())
        c1 = QtGui.QColor(col)
        c1.setAlpha(70)
        c2 = QtGui.QColor(col)
        c2.setAlpha(0)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillPath(fill, g)
        if self.baseline is not None:
            y = r.bottom() - (self.baseline - lo) / (hi - lo) * r.height()
            pen = QtGui.QPen(theme.text3(), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(r.x(), y), QtCore.QPointF(r.right(), y))
        p.setPen(QtGui.QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)


class Card(QtWidgets.QFrame, Themed):
    """轻卡片：极淡的白色圆角底（无描边、无分割线）。"""
    def __init__(self, parent=None, radius: float = 48, alpha: float = 1.0, glass: bool = False):
        super().__init__(parent)
        self.radius = radius
        self.alpha = alpha
        self.glass = bool(glass)
        self._hook_theme()

    def paintEvent(self, e):
        p = painter(self)
        # CARD_V3: 所有 Card 统一使用液态玻璃 + 上黑下透 + 细镜边
        frosted_card(p, QtCore.QRectF(self.rect()), self.radius)


class LargeCard(Card):
    """LARGE_CARD_INDEP: 更大卡片（独立设计）——纯平面圆角矩形，四角均匀、固定半径 20px。

    不读取 设置 → 外观 → 卡片 的 ui.card_* 参数，也不受「液态玻璃效果」开关影响；
    只随主题深浅取固定平面底色。用于控制页 VPN 大卡、翻译页大卡等尺寸单独定义的更大卡片。
    """
    RADIUS = 20.0

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        rad = max(0.0, min(self.RADIUS, min(r.width(), r.height()) / 2.0))
        path = QtGui.QPainterPath()
        path.addRoundedRect(r, rad, rad)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.6))
        p.drawPath(path)


class ScrollArea(QtWidgets.QScrollArea):
    """透明滚动区，细滚动条。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.viewport().setStyleSheet("background:transparent")
        self.inner = QtWidgets.QWidget()
        self.inner.setAutoFillBackground(False)
        self.inner.setObjectName("scrollInner")
        self.inner.setStyleSheet("#scrollInner{background:transparent}")
        self.setWidget(self.inner)
        self.inner.setAutoFillBackground(False)   # setWidget 会强制打开
        theme.changed.connect(self._style_bar)
        self._style_bar()

    def _style_bar(self):
        c = theme.qss_color(theme.text(0.25))
        self.verticalScrollBar().setStyleSheet(
            "QScrollBar:vertical{background:transparent;width:6px;margin:4px 0 4px 0}"
            f"QScrollBar::handle:vertical{{background:{c};border-radius:3px;min-height:24px}}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0}"
            "QScrollBar::add-page,QScrollBar::sub-page{background:transparent}")


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QtWidgets.QHBoxLayout:
    lay = QtWidgets.QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    return lay


def vbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QtWidgets.QVBoxLayout:
    lay = QtWidgets.QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    return lay


def _add(lay, it):
    if it is None:
        lay.addStretch(1)
    elif isinstance(it, int):
        lay.addSpacing(it)
    elif isinstance(it, QtWidgets.QLayout):
        lay.addLayout(it)
    elif isinstance(it, tuple):
        if isinstance(it[0], QtWidgets.QLayout):
            lay.addLayout(it[0], it[1])
        else:
            lay.addWidget(it[0], it[1])
    else:
        lay.addWidget(it)


def rounded_pixmap(img: QtGui.QImage | QtGui.QPixmap | None, size: int, radius: float,
                   dpr: float = 2.0) -> QtGui.QPixmap | None:
    if img is None:
        return None
    src = QtGui.QPixmap.fromImage(img) if isinstance(img, QtGui.QImage) else img
    if src.isNull():
        return None
    px = round(size * dpr)
    out = QtGui.QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(out)
    p.setRenderHint(AA)
    p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    path = QtGui.QPainterPath()
    path.addRoundedRect(QtCore.QRectF(0, 0, px, px), radius * dpr, radius * dpr)
    p.setClipPath(path)
    scaled = src.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    p.drawPixmap((px - scaled.width()) // 2, (px - scaled.height()) // 2, scaled)
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


class LineEdit(QtWidgets.QLineEdit):
    """需要键盘焦点的输入框：点击时通知灵动岛临时接受焦点。"""
    focus_wanted = QtCore.Signal()

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty("wants_focus", True)
        self.setFixedHeight(32)
        self.radius = 16
        self.setFont(ui_font(13))
        theme.changed.connect(self._style)
        self._style()

    def set_radius(self, r: float):
        """可调圆角：胶囊输入框传 height/2 使左右为半圆。"""
        self.radius = max(0.0, float(r))
        self._style()

    def _style(self):
        rad = getattr(self, "radius", 16)
        self.setStyleSheet(
            f"QLineEdit{{background:{theme.qss_color(theme.card())};border:none;border-radius:{rad:g}px;"
            f"padding:0 14px;color:{theme.qss_color(theme.text())};"
            f"selection-background-color:rgba(79,140,255,120)}}")
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, theme.text3())
        self.setPalette(pal)

    def mousePressEvent(self, e):
        self.focus_wanted.emit()
        super().mousePressEvent(e)


class TextEdit(QtWidgets.QPlainTextEdit):
    focus_wanted = QtCore.Signal()
    submit = QtCore.Signal()

    def __init__(self, placeholder: str = "", parent=None, px: float = 14,
                 pad: tuple = (8, 10)):
        # TRANS_INPUT_PAD: 允许自定义内边距，单行细条用小 padding 才不裁字
        self._pad = pad
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty("wants_focus", True)
        self.setFont(ui_font(px))
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.viewport().setAutoFillBackground(False)
        theme.changed.connect(self._style)
        self._style()

    def _style(self):
        # TRANS_BIG_CARD: 输入框放在翻译页大卡片内部，自身透明、由外层大卡片绘制材质与圆角
        self.setStyleSheet(
            f"QPlainTextEdit{{background:transparent;border:none;border-radius:0;"
            f"padding:{self._pad[0]}px {self._pad[1]}px;color:{theme.qss_color(theme.text())};"
            f"selection-background-color:rgba(79,140,255,120)}}"
            "QScrollBar:vertical{width:0}")
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, theme.text3())
        self.setPalette(pal)

    def mousePressEvent(self, e):
        self.focus_wanted.emit()
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)


def fmt_bytes(n: float, per_s: bool = False) -> str:
    units = ["B", "K", "M", "G", "T"]
    i = 0
    n = float(n or 0)
    while n >= 1024 and i < len(units) - 1:
        n /= 1024
        i += 1
    s = f"{n:.0f}" if n >= 100 or i == 0 else f"{n:.1f}"
    return f"{s}{units[i]}" + ("/s" if per_s else "")


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec or 0))
    return f"{sec // 60}:{sec % 60:02d}"


def glyph_pixmap(glyph: str, px: int, color: QtGui.QColor) -> QtGui.QPixmap:
    pm = QtGui.QPixmap(px * 2, px * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setFont(icon_font(px * 2 * 0.8))
    p.setPen(color)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


_ = math  # 保留导入（部分页面使用）
