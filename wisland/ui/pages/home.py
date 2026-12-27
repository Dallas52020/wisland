# -*- coding: utf-8 -*-
"""主页（正在播放 + 快捷操作 + 自定义启动器）与消息页（QQ / 微信 / 邮件提醒）。"""
from __future__ import annotations

import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.bg import launch
from ...core.config import cfg, expand
from ..anim import Spring, clamp
from ..theme import KIND_COLORS, G, W, icon_font, theme, ui_font
from ..widgets import (Card, Hoverable, IconButton, Label, LineEdit, PillButton, ScrollArea, Themed, fmt_time,
                       frosted_big_card, frosted_card, glass_surface, hbox,
                       painter, rounded_pixmap, vbox)
from ..containers import button_path, button_size, card_size, grid_step
from .base import Page

Qt = QtCore.Qt


# ======================================================================== 播放卡片（MEDIA_CARD_V2）
class MediaCard(Card):
    """液态玻璃播放卡（MEDIA_CARD_V2）。

    参考排版：上黑下透、渐变羽化；左上封面 + 封面下方歌名，右侧歌词（当前句高亮），
    下方 Apple Music 式细进度条 + 已播/剩余时间，底部三个无底图标（上一首 / 播放暂停 / 下一首）。
    160×160 逻辑画布，随卡片实际尺寸等比缩放。
    """
    CARD = 160.0
    M = 12.0
    COVER = 64.0
    COVER_R = 10.0
    LYR_X = 84.0
    LYR_W = 64.0
    CTRL_Y = 139.0
    CTRL_DX = 38.0

    def __init__(self, ctx, parent=None):
        super().__init__(parent, 56, glass=True)
        self.ctx = ctx
        self._cover_pm: QtGui.QPixmap | None = None
        self._title = "未在播放"
        self._playing = False
        self._pos = 0.0
        self._dur = 0.0
        self._stamp = time.monotonic()
        self._has = False
        self.lyrics = None
        self.h = 0.0
        self._hov = Spring(0, 260, 0.6, 0.004)
        self._ht = QtCore.QTimer(self, interval=16, timeout=self._hover_tick)
        self._hover_btn: str | None = None
        self._press_btn: str | None = None
        self._seek_hover = False
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._tick = QtCore.QTimer(self, interval=250, timeout=self.update)

    # ---------- 数据 ----------
    def set_cover(self, img):
        self._cover_pm = rounded_pixmap(img, int(self.COVER), self.COVER_R) if img is not None else None
        if self._cover_pm is not None and self._cover_pm.isNull():
            self._cover_pm = None
        self.update()

    def set_lyrics(self, lyr):
        self.lyrics = lyr if lyr else None
        self.update()

    def set_media(self, m: dict):
        self._has = bool(m.get("has_session") and m.get("title"))
        self._title = m.get("title") or "未在播放"
        self._playing = bool(m.get("playing"))
        self._pos = float(m.get("position") or 0)
        self._dur = float(m.get("duration") or 0)
        self._stamp = float(m.get("stamp") or time.monotonic())
        if self._playing:
            self._tick.start()
        else:
            self._tick.stop()
        self.update()

    def current(self) -> float:
        p = self._pos + ((time.monotonic() - self._stamp) if self._playing else 0)
        return clamp(p, 0, self._dur) if self._dur else max(0.0, p)

    def _lyric_now(self) -> tuple[int, str]:
        if not self.lyrics or not self._has:
            return -1, ""
        try:
            idx, line, _tr = self.lyrics.at(self.current())
            return idx, line
        except Exception:  # noqa: BLE001
            return -1, ""

    # ---------- 悬停 / 点击 ----------
    def enterEvent(self, e):
        self._hov.to(1.0, 260, 0.6)
        self._ht.start()

    def leaveEvent(self, e):
        self._hov.to(0.0, 220, 0.8)
        self._ht.start()
        self._hover_btn = None
        self._press_btn = None
        self._seek_hover = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def _hover_tick(self):
        self._hov.step(0.016)
        self.h = max(0.0, self._hov.x)
        self.update()
        if self._hov.rest:
            self._ht.stop()

    def _scale(self) -> float:
        return max(0.01, self.width() / self.CARD)

    def _logical(self, pos: QtCore.QPointF) -> QtCore.QPointF:
        s = self._scale()
        return QtCore.QPointF(pos.x() / s, pos.y() / s)

    def _hit(self, lp: QtCore.QPointF) -> str | None:
        if 125.0 <= lp.y() <= 153.0:
            for name, cx in (("prev", 80.0 - self.CTRL_DX), ("play", 80.0), ("next", 80.0 + self.CTRL_DX)):
                if abs(lp.x() - cx) <= 15.0:
                    return name
        if 94.0 <= lp.y() <= 124.0 and self.M <= lp.x() <= self.CARD - self.M:
            return "seek"
        return None

    def mouseMoveEvent(self, e):
        lp = self._logical(e.position())
        hit = self._hit(lp)
        btn = hit if hit in ("prev", "play", "next") else None
        seek = hit == "seek" and self._dur > 0
        if btn != self._hover_btn or seek != self._seek_hover:
            self._hover_btn = btn
            self._seek_hover = seek
            self.update()
        self.setCursor(Qt.CursorShape.PointingHandCursor if (btn or seek) else Qt.CursorShape.ArrowCursor)
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_btn = self._hit(self._logical(e.position()))
            self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            lp = self._logical(e.position())
            hit = self._hit(lp)
            was = self._press_btn
            self._press_btn = None
            if hit == was and hit is not None:
                if hit == "prev":
                    self.ctx.media.prev()
                elif hit == "play":
                    self.ctx.media.play_pause()
                elif hit == "next":
                    self.ctx.media.next()
                elif hit == "seek" and self._dur > 0:
                    frac = clamp((lp.x() - self.M) / max(1.0, self.CARD - 2 * self.M), 0.0, 1.0)
                    self.ctx.media.seek(frac * self._dur)
            self.update()
        e.accept()

    # ---------- 绘制 ----------
    def _fg(self, a: float = 1.0) -> QtGui.QColor:
        c = QtGui.QColor(255, 255, 255) if theme.dark else QtGui.QColor(theme.text(1.0))
        c.setAlphaF(max(0.0, min(1.0, a)))
        return c

    def _paint_lyrics(self, p: QtGui.QPainter):
        lyr = self.lyrics
        if not lyr or not self._has or not getattr(lyr, "lines", None):
            return
        lines = lyr.lines
        n = len(lines)
        idx, _ = self._lyric_now()
        slots = 5
        lh = self.COVER / slots
        f_cur = ui_font(9.5, W.DemiBold)
        f_dim = ui_font(8.5)
        fm_cur = QtGui.QFontMetricsF(f_cur)
        fm_dim = QtGui.QFontMetricsF(f_dim)
        p.save()
        p.setClipRect(QtCore.QRectF(self.LYR_X - 2, self.M, self.LYR_W + 2, self.COVER))
        if idx < 0:
            # 前奏：未到第一句时淡淡预览开头几行
            for k in range(min(4, n)):
                text = fm_dim.elidedText(lines[k], Qt.TextElideMode.ElideRight, int(self.LYR_W))
                p.setFont(f_dim)
                p.setPen(self._fg(0.34 - 0.07 * k))
                slot = QtCore.QRectF(self.LYR_X, self.M + k * lh, self.LYR_W, lh)
                p.drawText(slot, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            p.restore()
            return
        cur_slot = 2
        alphas = {-2: 0.24, -1: 0.44, 0: 1.0, 1: 0.50, 2: 0.27}
        for k in range(slots):
            li = idx + (k - cur_slot)
            if li < 0 or li >= n:
                continue
            off = li - idx
            if off == 0:
                text = fm_cur.elidedText(lines[li], Qt.TextElideMode.ElideRight, int(self.LYR_W))
                p.setFont(f_cur)
                p.setPen(self._fg(1.0))
            else:
                text = fm_dim.elidedText(lines[li], Qt.TextElideMode.ElideRight, int(self.LYR_W))
                p.setFont(f_dim)
                p.setPen(self._fg(alphas.get(off, 0.24)))
            slot = QtCore.QRectF(self.LYR_X, self.M + k * lh, self.LYR_W, lh)
            p.drawText(slot, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()

    @staticmethod
    def _draw_triangle(p: QtGui.QPainter, cx: float, cy: float, w: float, h: float, direction: int,
                       color: QtGui.QColor):
        path = QtGui.QPainterPath()
        path.moveTo(cx - direction * w / 2.0, cy - h / 2.0)
        path.lineTo(cx + direction * w / 2.0, cy)
        path.lineTo(cx - direction * w / 2.0, cy + h / 2.0)
        path.closeSubpath()
        pen = QtGui.QPen(color)
        pen.setWidthF(1.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(color)
        p.drawPath(path)

    def _paint_controls(self, p: QtGui.QPainter):
        # MEDIA_ICON_V2: 参考图样式——实心圆角双三角（上一首/下一首）与两条粗圆角竖条（暂停）/实心三角（播放）
        items = (
            ("prev", 80.0 - self.CTRL_DX, "skip", -1),
            ("play", 80.0, "paused" if self._playing else "play", 1),
            ("next", 80.0 + self.CTRL_DX, "skip", 1),
        )
        for name, cx, kind, direction in items:
            hov = name == self._hover_btn
            press = name == self._press_btn
            a = 1.0 if hov else 0.90
            sc = 0.92 if press else (1.10 if hov else 1.0)
            color = self._fg(a)
            p.save()
            p.translate(cx, self.CTRL_Y)
            p.scale(sc, sc)
            if kind == "skip":
                tw, th, gap = 5.8, 11.2, 0.4
                total = tw * 2 + gap
                x0 = -total / 2.0
                for k in (0, 1):
                    self._draw_triangle(p, x0 + tw / 2.0 + k * (tw + gap), 0.0, tw, th, direction, color)
            elif kind == "paused":
                bw, bh, gap, r = 3.3, 12.4, 2.0, 1.5
                x0 = -(bw * 2 + gap) / 2.0
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                p.drawRoundedRect(QtCore.QRectF(x0, -bh / 2.0, bw, bh), r, r)
                p.drawRoundedRect(QtCore.QRectF(x0 + bw + gap, -bh / 2.0, bw, bh), r, r)
            else:
                self._draw_triangle(p, 0.8, 0.0, 11.4, 12.6, 1, color)
            p.restore()

    def paintEvent(self, e):
        p = painter(self)
        CW = self.CARD
        p.save()
        scale = self.width() / CW
        p.scale(scale, scale)
        full = QtCore.QRectF(0, 0, CW, CW)
        # CARD_V3: 与其它卡片共用统一材质（玻璃底 + 上黑下透渐变羽化 + 细镜边）
        frosted_card(p, full, 56.0, boost=0.05 * self.h)

        # 封面
        cr = QtCore.QRectF(self.M, self.M, self.COVER, self.COVER)
        if self._cover_pm is not None:
            p.drawPixmap(cr.toRect(), self._cover_pm)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._fg(0.10 if theme.dark else 0.08))
            p.drawRoundedRect(cr, self.COVER_R, self.COVER_R)
            p.setFont(icon_font(24))
            p.setPen(self._fg(0.55))
            p.drawText(cr, Qt.AlignmentFlag.AlignCenter, G.MUSIC)

        # 右侧歌词
        self._paint_lyrics(p)

        # 歌名（封面下方）
        f = ui_font(12.5, W.DemiBold)
        fm = QtGui.QFontMetricsF(f)
        p.setFont(f)
        p.setPen(self._fg(0.98))
        tr = QtCore.QRectF(self.M, self.M + self.COVER + 5, CW - 2 * self.M, 17)
        p.drawText(tr, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(tr.width())))

        # 进度条 + 时间（MEDIA_PROGRESS_V2：细轨道、无圆点，仅白色已播段）
        cur = self.current()
        y = 106.0
        th = 2.2 + 1.2 * self.h
        tw = CW - 2 * self.M
        trk = QtCore.QRectF(self.M, y - th / 2.0, tw, th)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._fg(0.24))
        p.drawRoundedRect(trk, th / 2.0, th / 2.0)
        if self._dur > 0:
            frac = clamp(cur / self._dur, 0.0, 1.0)
            fw = max(th, tw * frac)
            fill = QtCore.QRectF(self.M, y - th / 2.0, fw, th)
            p.setBrush(self._fg(0.96))
            p.drawRoundedRect(fill, th / 2.0, th / 2.0)
            p.setFont(ui_font(8.0, num=True))
            p.setPen(self._fg(0.62))
            tt = QtCore.QRectF(self.M, y + 6.0, tw, 10.5)
            p.drawText(tt, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, fmt_time(cur))
            p.drawText(tt, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "-" + fmt_time(max(0.0, self._dur - cur)))

        # 底部无底图标
        self._paint_controls(p)
        p.restore()


# ======================================================================== 快捷操作 / 启动器
class Action(Hoverable):
    """CONTAINER_SHAPE: 按钮容器——永远 3×3 正圆，不随挤压或其它按钮形变。"""
    def __init__(self, glyph: str, title: str, parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.title = title
        self.on = False
        self.set_size(button_size())
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)

    def set_size(self, px: int):
        self.setFixedSize(px, px)

    def set_on(self, on: bool, glyph: str | None = None, title: str | None = None):
        self.on = on
        if glyph:
            self.glyph = glyph
        if title:
            self.title = title
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        path = button_path(r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.active_pill() if self.on else theme.card())
        p.drawPath(path)
        if self._hover.x > 0.01 and not self.on:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setBrush(c)
            p.drawPath(path)
        sc = self.press_scale()
        p.save()
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        col = theme.on_color() if self.on else theme.text(0.9)
        p.setFont(icon_font(17))
        p.setPen(col)
        p.drawText(QtCore.QRectF(r.x(), r.y() + r.height() * 0.14, r.width(), r.height() * 0.38),
                   Qt.AlignmentFlag.AlignCenter, self.glyph)
        p.setFont(ui_font(10, W.DemiBold if self.on else W.Medium))
        p.setPen(theme.on_color() if self.on else theme.text2())
        p.drawText(QtCore.QRectF(r.x(), r.y() + r.height() * 0.56, r.width(), r.height() * 0.24),
                   Qt.AlignmentFlag.AlignCenter, self.title)
        p.restore()


_icon_provider = None


def file_icon(path: str, size: int = 64) -> QtGui.QPixmap | None:
    global _icon_provider
    if _icon_provider is None:
        _icon_provider = QtWidgets.QFileIconProvider()
    if not path or not os.path.exists(path):
        return None
    ic = _icon_provider.icon(QtCore.QFileInfo(path))
    pm = ic.pixmap(size, size)
    return None if pm.isNull() else pm


_appx_cache: dict[str, str] = {}


def resolve_appx(spec: str, cb):
    """"appx:包名/相对路径" -> 安装目录下的文件路径（后台查询，结果缓存）。"""
    from ...core.bg import run_bg, run_hidden
    name, _, rel = spec[5:].partition("/")
    if name in _appx_cache:
        cb(os.path.join(_appx_cache[name], rel))
        return

    def q():
        r = run_hidden(["powershell", "-NoProfile", "-Command", f"(Get-AppxPackage -Name '{name}').InstallLocation"])
        return (r.stdout or b"").decode("utf-8", "ignore").strip().splitlines()[0] if r.stdout else ""

    def done(loc):
        if loc:
            _appx_cache[name] = loc
            cb(os.path.join(loc, rel))
    run_bg(q, on_done=done)


class LaunchIcon(Hoverable):
    def __init__(self, item: dict, opener=None, parent=None):
        super().__init__(parent)
        self.item = item
        self.opener = opener
        self.path = expand(item.get("path", ""))
        icon_spec = item.get("icon", "")
        self.pm = None
        if str(icon_spec).startswith("appx:"):
            resolve_appx(icon_spec, self._set_icon)
        else:
            self.pm = file_icon(expand(icon_spec) or self.path)
        self.set_size(button_size())  # CONTAINER_SHAPE: 图标容器是按钮，始终 3×3 格（默认 60×60）
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setToolTip(item.get("name", os.path.basename(self.path)))
        self.clicked.connect(self.run)

    def set_size(self, px: int):
        """CONTAINER_SHAPE: 启动按钮同样 3×3 正圆。"""
        self.setFixedSize(px, px)

    def _set_icon(self, path):
        self.pm = file_icon(path)
        self.update()

    def run(self):
        args = self.item.get("args") or []
        if isinstance(args, str):
            args = args.split()
        if self.opener is not None:
            self.opener(self.path, self.item.get("exe"), args)
        else:
            launch(self.path, args)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        path = button_path(r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card())
        p.drawPath(path)
        if self._hover.x > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setBrush(c)
            p.drawPath(path)
        sc = self.press_scale()
        p.save()
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        if self.pm is not None:
            inner = self.width() * (2.0 / 3.0)  # LAUNCH_ICON_BIG: 容器不变，内部图标放大（60 → 40），四角仍在圆内
            ir = QtCore.QRectF(r.center().x() - inner / 2.0, r.center().y() - inner / 2.0, inner, inner)
            p.drawPixmap(ir.toRect(), self.pm)
        else:
            p.setFont(ui_font(15, W.Bold))
            p.setPen(theme.text(0.8))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, (self.item.get("name") or "?")[:1])
        p.restore()


class LaunchAdd(Hoverable):
    """LAUNCH_ADD: 启动栏末尾常驻的「添加」按钮（3×3 正圆按钮）。"""
    def __init__(self, on_add=None, parent=None):
        super().__init__(parent)
        self.set_size(button_size())
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setToolTip("添加软件快捷方式")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if on_add is not None:
            self.clicked.connect(on_add)

    def set_size(self, px: int):
        self.setFixedSize(px, px)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        path = button_path(r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card())
        p.drawPath(path)
        if self._hover.x > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setBrush(c)
            p.drawPath(path)
        sc = self.press_scale()
        p.save()
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        p.setFont(icon_font(20))
        p.setPen(theme.text(0.85))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, G.ADD)
        p.restore()


class PetWidget(QtWidgets.QWidget):
    """主页中间的大号小形象：眼睛跟随光标，鼠标靠近时开心。"""
    def __init__(self, parent=None, scale: float = 2.3):
        super().__init__(parent)
        from ..compact import PetFace
        self.face = PetFace()
        self.scale = scale
        self.setMinimumWidth(round(64 * scale))
        self._t = QtCore.QTimer(self, interval=16, timeout=self.update)
        self._t.setTimerType(Qt.TimerType.PreciseTimer)
        theme.changed.connect(self.update)

    def showEvent(self, e):
        self._t.start()

    def hideEvent(self, e):
        self._t.stop()

    @staticmethod
    def border_visible() -> bool:
        """T07_DEV_UNIFIED: 形象调试边框仅当开发者模式开启且偏好开启时绘制。"""
        return bool(cfg.get("dev.enabled", False) and cfg.get("dev.pet_border", True))

    def paintEvent(self, e):
        p = painter(self)
        c = QtCore.QRectF(self.rect()).center()
        gc = QtCore.QPointF(self.mapToGlobal(c.toPoint()))
        look = QtCore.QPointF(QtGui.QCursor.pos()) - gc
        near = self.rect().adjusted(-24, -24, 24, 24).contains(self.mapFromGlobal(QtGui.QCursor.pos()))
        self.face.paint(p, c.x(), c.y() - 4, self.scale, 1.0, look, near)
        # PET_BORDER: 标出形象实际占用的矩形空间（仅开发者模式开启时生效；偏好保留不丢失）
        if self.border_visible():
            pen = QtGui.QPen(QtGui.QColor(79, 140, 255, 190), 1.2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.6, 0.6, -0.6, -0.6), 10, 10)


class LaunchStrip(QtWidgets.QScrollArea):
    """启动器横条：应用多到放不下时，滚轮横向平滑滚动（不显示滚动条）。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setFixedHeight(button_size())  # 按钮容器 3×3 格高
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.viewport().setStyleSheet("background:transparent")
        self.inner = QtWidgets.QWidget()
        self.inner.setObjectName("stripInner")
        self.inner.setStyleSheet("#stripInner{background:transparent}")
        self.setWidget(self.inner)
        self.inner.setAutoFillBackground(False)
        # LAUNCH_ANIM: 不再用 QHBoxLayout，图标由 HomePage 手动定位以便平滑位移动画
        self._anim = QtCore.QPropertyAnimation(self.horizontalScrollBar(), b"value", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

    def apply_step(self, step: int):
        """CONTAINER_SHAPE: 启动图标容器为 3×3 按钮（高 3 格），图标间距 1 格。"""
        self.setFixedHeight(step * 3)

    def wheelEvent(self, e):
        bar = self.horizontalScrollBar()
        if bar.maximum() <= 0:
            e.ignore()
            return
        d = e.angleDelta().y() or e.angleDelta().x()
        start = self._anim.endValue() if self._anim.state() == QtCore.QAbstractAnimation.State.Running else bar.value()
        target = max(0, min(bar.maximum(), int(start) - d))
        self._anim.stop()
        self._anim.setStartValue(bar.value())
        self._anim.setEndValue(target)
        self._anim.start()
        e.accept()


class HomePage(Page):
    key, glyph, title, height = "home", G.HOME, "主页", 300
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        self.media = MediaCard(ctx)
        self.media.setFixedSize(self._grid_card(), self._grid_card())
        self.a_pin = Action(G.UNPIN, "保持展开")
        self.a_pt = Action(G.POINTER, "可穿透")
        self.a_mute = Action(G.VOLUME, "静音")
        self.a_live = Action(G.LIVE, "实时字幕")
        self.a_mute.clicked.connect(lambda: ctx.audio.toggle_mute())
        self.a_live.clicked.connect(self._toggle_live)
        ctx.live.running_changed.connect(lambda on: self.a_live.set_on(on, None, "聆听中" if on else "实时字幕"))
        # CONTAINER_SHAPE: 四个快捷操作 = 4 个 3×3 正圆按钮，2×2 排列、1 格间距，正好占 7×7 格
        actions = QtWidgets.QWidget(self)
        grid = QtWidgets.QGridLayout(actions)
        grid.setSpacing(self._grid_step())
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.a_pin, 0, 0)
        grid.addWidget(self.a_pt, 0, 1)
        grid.addWidget(self.a_mute, 1, 0)
        grid.addWidget(self.a_live, 1, 1)
        actions.setFixedSize(self._grid_card(), self._grid_card())
        self.actions = actions
        self.actions_grid = grid
        self.strip = LaunchStrip()
        self.launch_add = LaunchAdd(self._add_launcher)
        self._launch_widgets: list[QtWidgets.QWidget] = []
        self._launch_key_map: dict[int, str] = {}
        self._launch_pos: dict[str, int] = {}
        self._launch_anims: list[QtCore.QPropertyAnimation] = []
        self.build_launcher()
        self.pet = PetWidget()
        # HOME_ALIGN: 首页首行高度由两张卡决定，形象不能把行撑高（撑高会让卡片纵向居中偏 6px）
        self.pet.setFixedHeight(self._grid_card())
        # 播放卡贴左、四个按钮贴右，各自收窄；中间整块留给小形象

        self.ask_edit = LineEdit("问问小鲸")
        self.ask_edit.setFixedWidth(self._ask_row_w())
        self.ask_edit.setFixedHeight(self._grid_step() * 3)
        self.ask_edit.set_radius(self._grid_step() * 1.5)  # CONTAINER_SHAPE: 3 格高胶囊，左右半圆
        self.ask_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ask_edit.focus_wanted.connect(self.want_focus)
        self.ask_send = IconButton(G.UP, size=self._send_d(), icon_px=15, tip="发送", parent=self.ask_edit)
        self.ask_send.GROW = 0.0  # SEND_HOVER: 发送键不放大，只提亮 + 按下回弹
        self.ask_send.hover_boost = True
        self.ask_send.clicked.connect(self._ask_send)
        self.ask_edit.returnPressed.connect(self._ask_send)
        ask_inner = hbox(self.ask_edit, spacing=0)
        self.ask_row = hbox(None, ask_inner, None, spacing=8)
        # HOME_ALIGN_STRETCH: None -> addStretch(1)，多余空间给拉升项，首行贴顶、问问小鲸仍贴底
        step = self._grid_step()
        # HOME_CUSTOM: 各区块用独立行容器包裹，便于按设置整行显隐（隐藏后布局自动收缩）
        # HOME_CUSTOM: 小形象放进占位容器，隐藏小形象时占位容器仍撑住拉升格，左右卡片不跑位
        self.pet_slot = QtWidgets.QWidget(self)
        self.pet_slot_lay = hbox(self.pet, spacing=0)
        self.pet_slot.setLayout(self.pet_slot_lay)
        self.top_row = QtWidgets.QWidget(self)
        self.top_lay = hbox(self.media, (self.pet_slot, 1), self.actions, spacing=step)
        self.top_lay.setContentsMargins(0, 0, 0, 0)
        self.top_row.setLayout(self.top_lay)
        self.top_row.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.ask_wrap = QtWidgets.QWidget(self)
        self.ask_row.setContentsMargins(0, 0, 0, 0)
        self.ask_wrap.setLayout(self.ask_row)
        self.ask_wrap.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        # CONTAINER_SHAPE: 行间距严格 1 格，不再插拉伸项（否则会产生 2 格空隙）
        lay = vbox(self.top_row, self.strip, self.ask_wrap, None, spacing=step)   # 尾部拉伸吃掉余量，行高按内容精确
        # HOME_ALIGN: 左右各留 1 格（内容区自身还有 12px 内距）
        lay.setContentsMargins(max(0, self._grid_step() - 12), 0, max(0, self._grid_step() - 12), 0)
        self.setLayout(lay)
        self._build_ask_panel()
        self.apply_home_cfg()

    # ---------- HOME_CUSTOM: 主页自定义显示内容 ----------
    HOME_SECTIONS = ("show_media", "show_actions", "show_pet", "show_launcher", "show_ask")

    def _home_opt(self, key: str) -> bool:
        try:
            return bool(cfg.get(f"home.{key}", True))
        except Exception:  # noqa: BLE001
            return True

    def apply_home_cfg(self):
        """HOME_CUSTOM: 按设置显示 / 隐藏主页各区块；整行都隐藏时行容器一并隐藏。"""
        show_media = self._home_opt("show_media")
        show_actions = self._home_opt("show_actions")
        show_pet = self._home_opt("show_pet")
        show_launcher = self._home_opt("show_launcher")
        show_ask = self._home_opt("show_ask")
        self.media.setVisible(show_media)
        self.actions.setVisible(show_actions)
        self.pet.setVisible(show_pet)
        self.top_row.setVisible(show_media or show_actions or show_pet)
        self.strip.setVisible(show_launcher)
        self.ask_wrap.setVisible(show_ask)
        if not show_ask:
            p = getattr(self, "ask_panel", None)
            if p is not None and p.isVisible():
                p.hide()
        # T04_HOME_FIT: 显隐变化后立刻重算主页高度并通知灵动岛收缩/恢复，避免等待防抖定时器造成黑色空白
        lay = self.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
        self.sync_height()
        self.schedule_fit()
        self._snap_grid()
        QtCore.QTimer.singleShot(0, self._snap_grid)
        QtCore.QTimer.singleShot(0, self.sync_height)    # 显隐切换后布局稳定再复测一次

    def _home_empty(self) -> bool:
        return not any(self._home_opt(k) for k in self.HOME_SECTIONS)

    def preferred_height(self) -> int:
        # T04_HOME_FIT: 五项全关时无论主页当前是否可见，都按空内容最小高度参与展开尺寸计算
        if self._home_empty():
            return int(self.fit_min)
        return self.height

    def content_height(self) -> int:
        # T04_HOME_FIT: 五项全关时收成最小高度（按配置判断，不依赖页面当前可见性）
        if self._home_empty():
            return int(self.fit_min)
        return super().content_height()

    def _grid_step(self):
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))

    def _grid_card(self):
        return card_size(self._grid_step())  # CONTAINER_SHAPE: 卡片 7×7 格

    def _ask_row_w(self):
        """问问小鲸整行宽度：14 个网格单位，让左右两边压在线上。"""
        return self._grid_step() * 14

    def _send_d(self):
        """发送按钮直径：2 个网格单位（默认 40px），同心嵌在胶囊右端半圆内。"""
        return int(self._grid_step() * 2)

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._snap_grid)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not hasattr(self, "_snap_timer"):
            t = QtCore.QTimer(self)
            t.setSingleShot(True)
            t.setInterval(80)
            t.timeout.connect(self._snap_grid)
            self._snap_timer = t
        self._snap_timer.start()

    def _snap_grid(self):
        """让卡片/按钮按网格与容器规则对齐（网格原点在展开内容区左上角）。"""
        step = self._grid_step()
        card = card_size(step)  # 7×7 格
        if self.media.width() != card:
            self.media.setFixedSize(card, card)
        if self.actions.width() != card:
            self.actions.setFixedSize(card, card)
        self.actions_grid.setSpacing(step)
        btn = button_size(step)  # 3×3 格正圆按钮
        for b in (self.a_pin, self.a_pt, self.a_mute, self.a_live):
            if b.width() != btn:
                b.set_size(btn)
        self.strip.apply_step(step)
        if any(w.width() != btn for w in self._launch_widgets):
            self._layout_launchers(animate=False)
        row_lay = self.top_row.layout() if hasattr(self, "top_row") else None
        if row_lay is not None and row_lay.spacing() != step:
            row_lay.setSpacing(step)
        if self.layout().spacing() != step:
            self.layout().setSpacing(step)
        target = getattr(self, "island", None)
        target = target.content if target is not None else self.window()
        if target is None:
            return
        lay = self.layout()
        # HOME_ALIGN: 顶部由「页面顶部内缩 = 4 格」保证，这里只钉左右各 1 格
        want = max(0, step - 12)
        m = lay.contentsMargins()
        if m.left() != want or m.right() != want:
            lay.setContentsMargins(want, 0, want, 0)
            lay.invalidate()
            lay.activate()
        # HOME_GRID_LOOP: 卡片吸附迭代收敛 + 尺寸变化防抖重吸附
        ask_h = step * 3  # CONTAINER_SHAPE: 胶囊高 3 格
        ask_w = self._ask_row_w()
        if self.ask_edit.height() != ask_h or self.ask_edit.width() != ask_w:
            self.ask_edit.setFixedSize(ask_w, ask_h)
        if abs(getattr(self.ask_edit, "radius", 0) - ask_h / 2.0) > 0.1:
            self.ask_edit.set_radius(ask_h / 2.0)
        d = self._send_d()
        if self.ask_send.width() != d:
            self.ask_send.setFixedSize(d, d)
        self.ask_send.move(ask_w - d - step // 2, (ask_h - d) // 2)
        self.ask_send._sync_rest()  # GROW_REST_SYNC: 摆好位置后立刻更新放大基准
        self._snap_ask_row(target, step)
        self._place_panel()

    def _snap_ask_row(self, target, step):
        """把问问小鲸整行吸附到网格线（横竖都压线，保持居中观感）。"""
        self.ask_row.setContentsMargins(0, 0, 0, 0)     # HOME_CUSTOM: 每次从零重算，避免多次吸附累计漂移
        lay = self.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
        QtWidgets.QApplication.processEvents()
        if not self.ask_wrap.isVisible():
            return
        p = self.ask_edit.mapTo(target, QtCore.QPoint(0, 0))
        dx = (-p.x()) % step
        if dx > step // 2:
            dx -= step
        # 输入框在行内居中：左右边距差 k 会让内容移动 k/2，所以取 k=2*dx 才能精确平移 dx
        k = 2 * dx
        dy = (-p.y()) % step
        if dy > step // 2:
            dy -= step
        self.ask_row.setContentsMargins(max(0, k), max(0, dy), max(0, -k), max(0, -dy))
        if lay is not None:
            lay.invalidate()
            lay.activate()
    def _build_ask_panel(self):
        """ASK_PANEL: 小鲸回答浮层，贴输入框上方、不进布局（不挤压卡片）。"""
        panel = Card(self, 48, glass=True)
        panel.hide()
        lay = vbox(spacing=6)
        lay.setContentsMargins(14, 10, 14, 12)
        self.ask_title = QtWidgets.QLabel("小鲸")
        self.ask_title.setFont(ui_font(11, W.Medium))
        self.ask_title.setStyleSheet(f"color:{theme.qss_color(theme.text3())};")
        self.ask_body = QtWidgets.QLabel("")
        self.ask_body.setWordWrap(True)
        self.ask_body.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.ask_body.setFont(ui_font(12.5))
        self.ask_body.setStyleSheet(f"color:{theme.qss_color(theme.text())};")
        lay.addWidget(self.ask_title)
        lay.addWidget(self.ask_body, 1)
        panel.setLayout(lay)
        panel.mousePressEvent = lambda _e: panel.hide()
        self.ask_panel = panel
        chat = getattr(self.ctx, "chat", None)
        if chat is not None:
            chat.reply.connect(self._ask_on_reply)
            chat.failed.connect(self._ask_on_fail)
        # CHAT_HISTORY_INLINE: 历史持久化后，重新输入时先展示上次问答，方便接着聊
        self.ask_edit.textChanged.connect(self._ask_show_last)

    def _place_panel(self):
        p = getattr(self, "ask_panel", None)
        if p is None or not p.isVisible():
            return
        step = self._grid_step()
        w = self._ask_row_w()
        ax = self.ask_edit.mapTo(self, QtCore.QPoint(0, 0))
        inner = max(40, w - 28)
        try:
            need = int(self.ask_body.heightForWidth(inner))
        except Exception:  # noqa: BLE001
            need = 0
        if need <= 0:
            need = self.ask_body.fontMetrics().height() * 3
        # ASK_PANEL_FIT: 高度跟着字数长，最少 3 格、最多 9 格且不越过页面顶部
        hi = max(step * 3, min(step * 9, ax.y() - 12))
        h = 10 + 16 + 6 + need + 12
        h = max(step * 3, min(h, hi))
        if p.width() != w or p.height() != h:
            p.setFixedSize(w, h)
        x = ax.x() + (self.ask_edit.width() - w) // 2
        y = max(4, ax.y() - h - 8)
        p.move(x, y)
        p.raise_()

    def _ask_show(self, body: str, question: str):
        p = getattr(self, "ask_panel", None)
        if p is None:
            return
        self._last_q = question or ""
        title = "小鲸"
        if question:
            title = "小鲸 · " + (question if len(question) <= 14 else question[:14] + "…")
        self.ask_title.setText(title)
        self.ask_body.setText(body)
        self._place_panel()
        p.show()
        p.raise_()

    def _ask_send(self):
        text = (self.ask_edit.text() or "").strip()
        if not text:
            self.want_focus()
            return
        chat = getattr(self.ctx, "chat", None)
        if chat is None:
            self._ask_show("对话服务没起来", text)
            return
        self._last_q = text
        if not chat.ask(text):
            self._ask_show("上一条还没答完", text)
            return
        self.ask_edit.clear()
        self._ask_show("正在想…", text)

    def _ask_on_reply(self, text: str):
        self._ask_show(text or "（没说话）", getattr(self, "_last_q", ""))

    def _ask_on_fail(self, msg: str):
        self._ask_show("没答上来：" + (msg or "未知原因"), getattr(self, "_last_q", ""))

    def _ask_show_last(self, _text=None):
        p = getattr(self, "ask_panel", None)
        if p is None or p.isVisible():
            return
        chat = getattr(self.ctx, "chat", None)
        hist = list(getattr(chat, "_history", []) or [])
        for i in range(len(hist) - 1, -1, -1):
            if (hist[i].get("role") == "user" and i + 1 < len(hist)
                    and hist[i + 1].get("role") == "assistant"):
                self._ask_show(hist[i + 1]["content"], hist[i]["content"])
                return

    @staticmethod
    def _launcher_key(item) -> str:
        try:
            return os.path.normpath(expand(str(item.get("path", "")))).lower()
        except Exception:  # noqa: BLE001
            return str(item.get("path", "")).lower()

    def _animate_launch_x(self, w: QtWidgets.QWidget, x0: int, x1: int, ms: int = 240):
        """LAUNCH_ANIM: 单个启动图标从旧位置平滑滑到新位置。"""
        anim = QtCore.QPropertyAnimation(w, b"pos", self)
        anim.setDuration(ms)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.setStartValue(QtCore.QPoint(int(x0), 0))
        anim.setEndValue(QtCore.QPoint(int(x1), 0))

        def _done(a=anim):
            try:
                self._launch_anims.remove(a)
            except ValueError:
                pass
        anim.finished.connect(_done)
        self._launch_anims.append(anim)
        anim.start()

    def _layout_launchers(self, animate: bool = False):
        """LAUNCH_ANIM: 手动排布启动栏图标（3×3 按钮 + 1 格间距），可选从旧位置滑动到新位置。"""
        step = self._grid_step()
        btn = button_size(step)
        widgets = list(self._launch_widgets)
        n = len(widgets)
        total = n * btn + max(0, n - 1) * step
        inner = self.strip.inner
        inner.setMinimumWidth(max(1, total))
        for a in list(getattr(self, "_launch_anims", [])):
            try:
                a.stop()
            except RuntimeError:
                pass
        self._launch_anims = []
        key_map = getattr(self, "_launch_key_map", {})
        old_pos = getattr(self, "_launch_pos", {})
        new_pos: dict[str, int] = {}
        pending = []
        for i, w in enumerate(widgets):
            x = i * (btn + step)
            key = "__add__" if w is self.launch_add else key_map.get(id(w))
            if w.width() != btn:
                w.set_size(btn)
            if w.parent() is not inner:
                w.setParent(inner)
            old = old_pos.get(key) if key is not None else None
            start = old if (animate and old is not None) else x
            w.move(int(start), 0)
            w.show()
            if key is not None:
                new_pos[key] = x
            if animate and old is not None and old != x:
                pending.append((w, old, x))
        self._launch_pos = new_pos
        for w, old, x in pending:
            self._animate_launch_x(w, old, x)

    def build_launcher(self, animate: bool = False):
        for w in getattr(self, "_launch_widgets", []):
            if w is not self.launch_add:
                w.setParent(None)
                w.deleteLater()
        widgets: list[QtWidgets.QWidget] = []
        key_map: dict[int, str] = {}
        inner = self.strip.inner
        for item in cfg.get("launcher") or []:
            icon = LaunchIcon(item, self._open, inner)
            icon.hide()
            # LAUNCH_REMOVE: 快捷方式右键 → 移除这个
            icon.right_clicked.connect(lambda it=item: self._launcher_menu(it))
            widgets.append(icon)
            key_map[id(icon)] = self._launcher_key(item)
        widgets.append(self.launch_add)
        key_map[id(self.launch_add)] = "__add__"
        self._launch_widgets = widgets
        self._launch_key_map = key_map
        self._layout_launchers(animate)

    def _launcher_menu(self, item):
        """LAUNCH_REMOVE: 快捷方式右键菜单。"""
        from .system import styled_menu
        m = styled_menu(self)
        act = m.addAction("移除这个")
        act.triggered.connect(lambda _=False, it=item: self._remove_launcher(it))
        if self.island is not None:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _remove_launcher(self, item):
        """从 launcher 配置移除该快捷方式并重排启动栏。"""
        target = os.path.normpath(expand(str(item.get("path", ""))))
        items = list(cfg.get("launcher") or [])
        kept = []
        removed = False
        for it in items:
            try:
                path = os.path.normpath(expand(str(it.get("path", ""))))
            except Exception:  # noqa: BLE001
                path = ""
            if not removed and (it is item or path == target):
                removed = True
                continue
            kept.append(it)
        if not removed:
            return
        cfg.set("launcher", kept)
        self.build_launcher(animate=True)
        self._snap_grid()

    def _add_launcher(self):
        """LAUNCH_ADD: 选择程序/快捷方式加入启动栏。"""
        isl = self.island
        if isl is not None:
            isl.locks.add("pin")
        try:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self.window(), "添加软件快捷方式", "",
                "程序 (*.exe *.lnk *.bat *.cmd);;所有文件 (*)")
        finally:
            if isl is not None:
                isl.locks.discard("pin")
        if not path:
            return
        norm = os.path.normpath(path)
        items = list(cfg.get("launcher") or [])
        for it in items:
            try:
                old_path = os.path.normpath(expand(str(it.get("path", ""))))
                if old_path.lower() == norm.lower():
                    return
            except Exception:  # noqa: BLE001
                continue
        item = {"name": os.path.splitext(os.path.basename(norm))[0], "path": norm.replace("\\", "/")}
        items.append(item)
        cfg.set("launcher", items)
        self.build_launcher(animate=True)
        self._snap_grid()

    def _open(self, path, exe=None, args=None):
        res = self.ctx.windows.open_or_focus(path, exe, args)
        if res == "focused" and self.island:
            self.island.collapse()

    def _toggle_live(self):
        self.ctx.live.toggle()
        if self.ctx.live.running and self.island:
            self.ctx.pages["trans"].show_live()
            self.island.show_page("trans")

    def set_muted(self, muted: bool):
        self.a_mute.set_on(muted, G.MUTE if muted else G.VOLUME, "已静音" if muted else "静音")


def cfg_path():
    from ...core.config import CONFIG_PATH
    return CONFIG_PATH


# ======================================================================== 消息
MESSAGE_APPS = [("qq", "QQ", G.CHAT), ("wechat", "微信", G.MESSAGE), ("mail", "邮件", G.MAIL)]


class MessageChip(Hoverable):
    """消息分类胶囊：宽 6 格 × 高 2 格（与天气页城市胶囊同单位），色点 + 名称 + 未读数。"""
    def __init__(self, kind: str, name: str, glyph: str, parent=None):
        super().__init__(parent)
        self.kind, self.name, self.glyph = kind, name, glyph
        self.count = 0
        self.selected = False
        st = grid_step()
        self.setFixedSize(st * 6, st * 2)

    def set_count(self, n: int):
        if n != self.count:
            self.count = int(n or 0)
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.active_pill())
            p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        elif self._hover.x > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        col = KIND_COLORS.get(self.kind, KIND_COLORS["other"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(QtCore.QPointF(r.x() + 15, r.center().y()), 5.0, 5.0)
        tf = ui_font(11.5, W.DemiBold, num=True)
        fm_t = QtGui.QFontMetrics(tf)
        tag = str(self.count)
        tw = fm_t.horizontalAdvance(tag)
        nf = ui_font(12.5, W.DemiBold)
        fm = QtGui.QFontMetrics(nf)
        x = r.x() + 28
        right = r.right() - 10
        name_w = max(10, int(right - tw - 4 - x))
        p.setFont(nf)
        p.setPen(theme.pill_text() if self.selected else theme.text(0.9))
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.name, Qt.TextElideMode.ElideRight, name_w))
        p.setFont(tf)
        p.setPen(col if self.count and not self.selected else
                 (theme.pill_text(0.75) if self.selected else theme.text3()))
        p.drawText(QtCore.QRectF(right - tw, r.y(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, tag)


class MessageBigCard(Hoverable):
    """消息大卡片：12×12 格（240×240 @ step20），显示所选分类的未读数与最近消息；无信息时显示「无信息」。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind, self.name, self.glyph = "qq", "QQ", G.CHAT
        self.count = 0
        self.rows: list[dict] = []

    def set_state(self, kind: str, name: str, glyph: str, count: int, rows: list[dict]):
        self.kind, self.name, self.glyph = kind, name, glyph
        self.count = int(count or 0)
        self.rows = [dict(r) for r in (rows or [])[:3]]
        self.update()

    @staticmethod
    def _desc(item: dict) -> str:
        if item.get("kind") == "mail":
            return "新邮件"
        sender = item.get("sender")
        return f"{sender} 发来消息" if sender else "新消息"

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_big_card(p, r, boost=0.12 * self._hover.x)
        k = r.height() / 200.0
        col = KIND_COLORS.get(self.kind, KIND_COLORS["other"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(QtCore.QPointF(r.x() + 30 * k, r.y() + 26 * k), 6.0 * k, 6.0 * k)
        p.setFont(ui_font(14.5 * k, W.DemiBold))
        p.setPen(theme.text(0.95))
        p.drawText(QtCore.QRectF(r.x() + 42 * k, r.y() + 16 * k, r.width() - 66 * k, 20 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.name)
        if not self.rows and not self.count:
            p.setFont(ui_font(15 * k))
            p.setPen(theme.text3())
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "无信息")
            return
        big = str(self.count)
        bf = ui_font(36 * k, W.Bold, num=True)
        p.setFont(bf)
        p.setPen(col if self.count else theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 44 * k, 130 * k, 44 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, big)
        bw = QtGui.QFontMetrics(bf).horizontalAdvance(big)
        p.setFont(ui_font(13 * k, W.Medium))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x() + 24 * k + bw + 8 * k, r.y() + 44 * k, 120 * k, 44 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, "条未读")
        y0 = r.y() + 94 * k
        step = 23 * k
        for i, item in enumerate(self.rows):
            y = y0 + i * step
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QtCore.QPointF(r.x() + 29 * k, y + step / 2.0), 3.0 * k, 3.0 * k)
            p.setFont(ui_font(12.5 * k))
            p.setPen(theme.text2())
            tw = max(10.0, r.width() - 48 * k - 64 * k)
            p.drawText(QtCore.QRectF(r.x() + 40 * k, y, tw, step),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       QtGui.QFontMetrics(p.font()).elidedText(self._desc(item), Qt.TextElideMode.ElideRight,
                                                               int(tw)))
            p.setFont(ui_font(11 * k, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.right() - 24 * k - 50 * k, y, 50 * k, step),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       time.strftime("%H:%M", time.localtime(item.get("time", 0))))
        p.setFont(ui_font(11.5 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.bottom() - 30 * k, r.width() - 48 * k, 18 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"点击打开 {self.name}")


class MessagesPage(Page):
    key, glyph, title, height = "msg", G.MESSAGE, "消息", 240
    auto_fit = True

    def __init__(self, ctx):
        super().__init__(ctx)
        self.sel_kind = "qq"
        # MSG_NOTIFY_TOP: 最近出现弹窗 / 消息通知的来源排在最上面
        self._order: list[str] = [a[0] for a in MESSAGE_APPS]
        self.chips: dict[str, MessageChip] = {}
        for kind, name, glyph in MESSAGE_APPS:
            c = MessageChip(kind, name, glyph, self)
            c.clicked.connect(lambda k=kind: self.select(k))
            self.chips[kind] = c
        self.card = MessageBigCard(self)
        self.card.clicked.connect(lambda: self._open(self.sel_kind))
        self.clear_btn = PillButton("全部已读", G.CHECK, height=grid_step() * 2, glass=True)
        self.clear_btn.setParent(self)
        self.clear_btn.GROW = 0.0
        self.clear_btn.clicked.connect(self._clear_all)
        self._place_layout()
        self.refresh()

    def _grid_step(self):
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))

    def _bounds_cols(self, st: int) -> tuple[int, int]:
        w = 0
        if self.island is not None:
            try:
                w = int(self.island.expand_width()) - 24
            except Exception:  # noqa: BLE001
                w = 0
        if w < 200:
            try:
                w = max(200, int(cfg.get("island.expand_width", 660)) - 24)
            except Exception:  # noqa: BLE001
                w = 796
        ox = max(0, st - 12)
        return max(1, ((max(1, (w - 2 * ox) // st)) + 3) // 4), ox

    def _place_layout(self):
        """MSG_CHIPS: 左侧纵向聊天软件胶囊列 + 右侧 12×12 消息大卡片 + 右上角全部已读按钮，全部对齐网格。"""
        st = self._grid_step()
        ox = max(0, st - 12)
        gap = st
        lw, lh = st * 6, st * 2
        for i, kind in enumerate(self._order):
            c = self.chips[kind]
            c.setFixedSize(lw, lh)
            c.move(ox, i * (lh + gap))
            c.show()
            c.raise_()
        cw = st * 12
        self.card.setFixedSize(cw, cw)
        self.card.move(ox + lw + gap, 0)
        bw, bh = st * 6, st * 2
        self.clear_btn.setFixedSize(bw, bh)
        self.clear_btn.move(max(ox + lw + gap + cw + gap, self.width() - ox - bw), 0)
        self.clear_btn.show()
        self.clear_btn.raise_()
        self.set_height(cw)

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_layout()

    def select(self, kind: str):
        if kind not in self.chips:
            return
        self.sel_kind = kind
        for k, c in self.chips.items():
            c.selected = (k == kind)
            c.update()
        self._update_card(list(self.ctx.notify.history))

    def _update_card(self, hist: list[dict]):
        spec = next((a for a in MESSAGE_APPS if a[0] == self.sel_kind), MESSAGE_APPS[0])
        counts = self.ctx.notify.counts or {}
        count = int(counts.get(self.sel_kind, 0) or 0)
        rows = [h for h in hist if h.get("kind") == self.sel_kind]
        self.card.set_state(spec[0], spec[1], spec[2], count, rows)

    def _open(self, kind):
        self.ctx.notify.open(kind)
        if self.island:
            self.island.collapse()

    def _clear_all(self):
        for k in list(self.ctx.notify.counts):
            self.ctx.notify.clear(k)

    def _derive_order(self, hist: list[dict]) -> list[str]:
        """MSG_NOTIFY_TOP: 按各来源最近一次弹窗 / 消息通知时间倒序；没有通知的来源保持默认顺序。"""
        default = [a[0] for a in MESSAGE_APPS]
        latest: dict[str, float] = {}
        for h in hist:
            kind = h.get("kind")
            if kind in self.chips and kind not in latest:
                latest[kind] = float(h.get("time") or 0)
        return sorted(default, key=lambda k: (0, -latest[k]) if k in latest else (1, default.index(k)))

    def refresh(self):
        counts = self.ctx.notify.counts or {}
        hist = list(self.ctx.notify.history)
        order = self._derive_order(hist)
        if order != self._order:
            self._order = order
            self._place_layout()
        for kind, c in self.chips.items():
            c.set_count(int(counts.get(kind, 0) or 0))
            c.selected = (kind == self.sel_kind)
            c.update()
        self._update_card(hist)
        self.schedule_fit()

    def on_show(self):
        super().on_show()
        self._place_layout()
        self.refresh()
