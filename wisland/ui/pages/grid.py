# -*- coding: utf-8 -*-
"""网格页：按大鹏 UI 规则排布三档容器（圆点 / 胶囊 / 卡片）。"""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ...core.config import cfg
from ..theme import G, W, icon_font, theme, ui_font
from ..containers import button_path, capsule_path, card_path
from ..widgets import Hoverable, hbox, painter, vbox
from .base import Page

Qt = QtCore.Qt

# 与 ui/island.py 的 PAD 保持一致：content 自带 12px 内边距，
# 网格页横向补 step-PAD，使按钮到整个展开页边缘正好 1 格。
PAD = 12


class GridTile(Hoverable):
    """一格间距体系下的按钮容器：圆点 3x3 / 胶囊 7x3 / 卡片 7x7。"""
    def __init__(self, glyph: str, label: str = "", units: tuple[int, int] = (3, 3),
                 tip: str = "", parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.label = label
        self.units = units
        if tip:
            self.setToolTip(tip)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.hover() if self._hover.x > 0.01 else theme.card())
        # CONTAINER_SHAPE: 按钮=正圆 3×3，胶囊=横向半圆端 3×7，卡片=G2 圆角 7×7
        cols, rows = self.units
        if cols == 3 and rows == 3:
            p.drawPath(button_path(r))
        elif cols == 7 and rows == 3:
            p.drawPath(capsule_path(r))
        else:
            p.drawPath(card_path(r))
        small = self.units[1] <= 3
        px = 20 if small else 34
        p.setFont(icon_font(px))
        p.setPen(theme.text(0.92))
        label_h = 0 if (small or not self.label) else 18
        iy = r.y() + max(0, (r.height() - px - label_h) / 2)
        p.drawText(QtCore.QRectF(r.x(), iy, r.width(), px + 4), Qt.AlignmentFlag.AlignCenter, self.glyph)
        if self.label:
            p.setFont(ui_font(11, W.Medium))
            p.setPen(theme.text(0.7))
            p.drawText(QtCore.QRectF(r.x(), r.bottom() - 24, r.width(), 18),
                       Qt.AlignmentFlag.AlignCenter, self.label)


class GridPage(Page):
    key, glyph, title, height = "grid", G.APPS, "网格", 340

    def __init__(self, ctx=None):
        super().__init__(ctx)
        self.tiles: list[GridTile] = []
        self._build()

    def _grid_step(self):
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))

    def _tile(self, glyph, label, units, tip):
        t = GridTile(glyph, label, units, tip)
        self.tiles.append(t)
        return t

    def _build(self):
        step = self._grid_step()
        dots = [G.PLAY, G.MUSIC, G.CHECK, G.ADD, G.BELL, G.IMAGE, G.MONITOR, G.CHAT]
        caps = [(G.PULSE, "状态"), (G.CHAT, "对话"), (G.SNIP, "截图"), (G.BOLT, "快捷")]
        cards = [(G.HOME, "主页"), (G.STOCK, "行情"), (G.CLOUD, "天气"), (G.GEAR, "设置")]

        row1 = hbox(*[self._tile(g, "", (3, 3), "按钮 3×3（正圆）") for g in dots], spacing=step)
        row2 = hbox(*[self._tile(g, t, (7, 3), "胶囊 3×7（横向）") for g, t in caps], spacing=step)
        row3 = hbox(*[self._tile(g, t, (7, 7), "卡片 7×7（G2 圆角）") for g, t in cards], spacing=step)

        # 三行之间严格 1 格；左右/上下留白由 _snap_grid 按真实起点算成整数格
        # TOP4: 顶部留白交给 island 统一内缩（4 格），这里顶部写 0
        lay = vbox(row1, row2, row3, spacing=step, margins=(max(0, step - PAD), 0, max(0, step - PAD), step))
        self.setLayout(lay)
        for t in self.tiles:
            t.setFixedSize(step * t.units[0], step * t.units[1])

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._snap_grid)

    def _snap_grid(self):
        """纵向吸附：把第一行按钮顶边压到网格线上；横向已由 margins(step-PAD) 精确对齐。"""
        target = getattr(getattr(self, "island", None), "content", None)
        if target is None or not self.tiles:
            return
        step = self._grid_step()
        cur = self.tiles[0].mapTo(target, QtCore.QPoint(0, 0))
        dy = (-cur.y()) % step
        if dy > step / 2:
            dy -= step
        if not dy:
            return
        m = self.layout().contentsMargins()
        self.layout().setContentsMargins(m.left(), max(0, m.top() + dy), m.right(), m.bottom())
