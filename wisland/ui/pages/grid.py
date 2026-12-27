# -*- coding: utf-8 -*-
"""工作台（原网格页）：自定义功能面板，容器按大对齐单位排布并支持拖动换位。"""
from __future__ import annotations

import math

from PySide6 import QtCore

from ...core.config import cfg
from ..theme import G, W, icon_font, theme, ui_font
from ..containers import (BIG_GAP_CELLS, BIG_PITCH_CELLS, big_span, button_path, capsule_path, card_path)
from ..widgets import Hoverable, painter
from .base import Page

Qt = QtCore.Qt

# 与 ui/island.py 的 PAD 保持一致：content 自带 12px 内边距，
# 工作台横向补 step-PAD，使容器到整个展开页边缘正好 1 格。
PAD = 12


class GridTile(Hoverable):
    """工作台容器：按钮 3×3 / 胶囊 7×3 / 卡片 7×7；可按住拖动换位。"""
    DRAG_THRESHOLD = 4  # DRAG_TILE: 超过该像素位移才算拖动，避免误触

    def __init__(self, glyph: str, label: str = "", units: tuple[int, int] = (3, 3),
                 tip: str = "", tid: str = "", parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.label = label
        self.units = units
        self.tid = tid
        self.moved_cb = None
        self.drag_cb = None
        self.clicked_cb = None
        self._drag_start = None
        self._drag_origin = None
        self._dragging = False
        if tip:
            self.setToolTip(tip)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.globalPosition().toPoint()
            self._drag_origin = self.pos()
            self._dragging = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_start is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            d = e.globalPosition().toPoint() - self._drag_start
            if not self._dragging and (abs(d.x()) > self.DRAG_THRESHOLD or abs(d.y()) > self.DRAG_THRESHOLD):
                self._dragging = True
                self.raise_()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                self.move(self._drag_origin + d)
                if self.drag_cb is not None:
                    self.drag_cb(self)  # YIELD_OVERLAP: 拖动中实时检测重叠，让下方容器让位
                e.accept()
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag_start is not None and e.button() == Qt.MouseButton.LeftButton:
            was_drag = self._dragging
            self._drag_start = None
            self._dragging = False
            if was_drag:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self._press.to(0)
                self._kick()
                if self.moved_cb is not None:
                    self.moved_cb(self)
                e.accept()
                return
            if self.clicked_cb is not None:
                self.clicked_cb(self)
        super().mouseReleaseEvent(e)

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
    key, glyph, title, height = "grid", G.APPS, "工作台", 300  # WORKBENCH_NAME: 原「网格」页改名为工作台
    auto_fit = False         # 工作台拖动容器期间由 _ensure_drag_height/_update_height 精确控制高度
    WORKBENCH_BIG_ROWS = 4   # 工作台大单位可用行数上限（4 行 = 15 格）

    def __init__(self, ctx=None):
        super().__init__(ctx)
        self.tiles: list[GridTile] = []
        self._pos: dict[str, list[int]] = {}   # 大对齐单位坐标（1 单位 = 3×3 格，单位间间隔 1 格）
        self._build()

    def _grid_step(self):
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))

    def _tile(self, glyph, label, units, tip, tid, pos):
        t = GridTile(glyph, label, units, tip, tid, parent=self)
        t.moved_cb = self._on_tile_moved
        t.drag_cb = self._on_tile_drag
        self.tiles.append(t)
        self._pos[tid] = list(pos)
        return t

    def _span(self, tile: GridTile) -> tuple[int, int]:
        """容器占几个大对齐单位：按钮 1×1，胶囊 2×1，卡片 2×2。"""
        return big_span(tile.units[0]), big_span(tile.units[1])

    def _on_tile_clicked(self, tile: GridTile):
        if tile.label == "截图":
            fn = getattr(self.ctx, "start_screenshot", None)
            if callable(fn):
                fn()

    def _build(self):
        dots = [G.PLAY, G.MUSIC, G.CHECK, G.ADD, G.BELL, G.IMAGE, G.MONITOR, G.CHAT]
        caps = [(G.PULSE, "状态"), (G.CHAT, "对话"), (G.SNIP, "截图"), (G.BOLT, "快捷")]
        cards = [(G.HOME, "主页"), (G.STOCK, "行情"), (G.CLOUD, "天气"), (G.GEAR, "设置")]

        # WORKBENCH_BIG_UNIT: 默认排布按大对齐单位（3×3 格 + 1 格间隔）确定
        # 按钮行：1×1 单位；胶囊行：2×1 单位；卡片行：2×2 单位
        for i, g in enumerate(dots):
            self._tile(g, "", (3, 3), "按钮 3×3（正圆）· 可拖动", f"dot{i}", (i, 0))
        for i, (g, t) in enumerate(caps):
            tile = self._tile(g, t, (7, 3), "胶囊 3×7（横向）· 可拖动", f"cap{i}", (i * 2, 1))
            if t == "截图":
                tile.clicked_cb = self._on_tile_clicked
                tile.setToolTip("截图 · Ctrl+Alt+A（拖动可调整位置）")
        for i, (g, t) in enumerate(cards):
            self._tile(g, t, (7, 7), "卡片 7×7（G2 圆角）· 可拖动", f"card{i}", (i * 2, 2))

        # WORKBENCH_LAYOUT: 读取拖动后保存的大单位坐标；
        # 旧版（ver < 2）存的是格坐标，迁移时换算成最近的大单位坐标并立即写回
        saved = cfg.get("workbench.layout", {}) or {}
        try:
            ver = int(cfg.get("workbench.layout_ver", 1) or 1)
        except Exception:  # noqa: BLE001
            ver = 1
        if isinstance(saved, dict):
            for t in self.tiles:
                p = saved.get(t.tid)
                if isinstance(p, (list, tuple)) and len(p) == 2:
                    try:
                        c, r = int(p[0]), int(p[1])
                    except Exception:  # noqa: BLE001
                        continue
                    if ver < 2:
                        c = math.floor(c / BIG_PITCH_CELLS + 0.5)
                        r = math.floor(r / BIG_PITCH_CELLS + 0.5)
                    self._pos[t.tid] = [c, r]
        if ver < 2:
            # T07R2_CORRUPT_GUARD: 启动初始化/页面状态自动写入；配置读取异常时仅内存更新不写盘
            with cfg.auto_write():
                cfg.set("workbench.layout", {k: list(v) for k, v in self._pos.items()}, save=False)
                cfg.set("workbench.layout_ver", 2, save=True)
        self._apply_geometry()
        self._update_height()

    def _origin_x(self, step: int) -> int:
        return max(0, step - PAD)

    def _pitch(self, step: int) -> int:
        """大对齐单位步距：3×3 格 + 1 格间隔 = 4 格（默认 80px）。"""
        return BIG_PITCH_CELLS * step

    def _bounds(self, step: int) -> tuple[int, int]:
        """可用大对齐单位列数 / 行数（页面宽高先按格取整，再按 3×3+间隔1 取整）。"""
        w = 0
        if self.island is not None:
            try:
                w = int(self.island.expand_width()) - 24   # 内容区左右各 12px PAD
            except Exception:  # noqa: BLE001
                w = 0
        if w < 200:
            try:
                w = max(200, int(cfg.get("island.expand_width", 660)) - 24)
            except Exception:  # noqa: BLE001
                w = 796
        cols_cells = max(1, (w - 2 * self._origin_x(step)) // step)
        big_cols = max(1, (cols_cells + BIG_GAP_CELLS) // BIG_PITCH_CELLS)
        return big_cols, self.WORKBENCH_BIG_ROWS

    def _rows_needed(self, extra_rows: int = 0) -> int:
        rows = extra_rows
        for t in self.tiles:
            row = int(self._pos.get(t.tid, [0, 0])[1])
            rows = max(rows, row + self._span(t)[1])
        return max(1, min(self.WORKBENCH_BIG_ROWS, rows))

    def _update_height(self):
        """WORKBENCH_FIT: 页面高度严格等于容器占据的最大大单位行数（与内容自适应规则一致）。"""
        st = self._grid_step()
        self.set_height((self._rows_needed() * BIG_PITCH_CELLS - 1) * st)

    @staticmethod
    def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
        ac, ar, aw, ah = a
        bc, br, bw, bh = b
        return not (ac + aw <= bc or bc + bw <= ac or ar + ah <= br or br + bh <= ar)

    def _nearest_free(self, span: tuple[int, int], from_c: int, from_r: int,
                      occupied: list[tuple[int, int, int, int]], cols: int, rows: int) -> tuple[int, int] | None:
        """YIELD_OVERLAP: 找离原位置最近的空闲大单位落点（不越界、不与占用矩形相交）。"""
        sc, sr = span
        best, best_d = None, None
        for r in range(0, max(0, rows - sr) + 1):
            for c in range(0, max(0, cols - sc) + 1):
                rect = (c, r, sc, sr)
                if any(self._overlap(rect, o) for o in occupied):
                    continue
                d = (c - from_c) ** 2 + (r - from_r) ** 2
                if best_d is None or d < best_d:
                    best, best_d = (c, r), d
        return best

    def _stop_anim(self, tile: GridTile):
        anim = getattr(tile, "_pos_anim", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
            tile._pos_anim = None

    def _apply_geometry(self):
        """WORKBENCH_GRID: 容器按大对齐单位坐标绝对定位，四边落在网格线与 3×3 大单位上。"""
        step = self._grid_step()
        ox = self._origin_x(step)
        pitch = self._pitch(step)
        cols, rows = self._bounds(step)
        occupied: list[tuple[int, int, int, int]] = []
        for t in self.tiles:
            self._stop_anim(t)
            uc, ur = t.units
            t.setFixedSize(step * uc, step * ur)
            sc, sr = self._span(t)
            col, row = self._pos.get(t.tid, [0, 0])
            col = max(0, min(int(col), cols - sc))
            row = max(0, min(int(row), rows - sr))
            rect = (col, row, sc, sr)
            if any(self._overlap(rect, o) for o in occupied):
                spot = self._nearest_free((sc, sr), col, row, occupied, cols, rows)
                if spot is not None:
                    col, row = spot
                    rect = (col, row, sc, sr)
            occupied.append(rect)
            self._pos[t.tid] = [col, row]
            t.move(ox + col * pitch, row * pitch)

    def _snap_macro(self, tile: GridTile) -> tuple[int, int]:
        """拖动中的容器按当前位置就近吸附出的大单位坐标。"""
        step = self._grid_step()
        ox = self._origin_x(step)
        pitch = self._pitch(step)
        cols, rows = self._bounds(step)
        sc, sr = self._span(tile)
        col = math.floor((tile.x() - ox) / pitch + 0.5)
        row = math.floor(tile.y() / pitch + 0.5)
        return max(0, min(col, cols - sc)), max(0, min(row, rows - sr))

    def _place_tile(self, tile: GridTile, col: int, row: int, animate: bool):
        """把容器放到大单位坐标；animate=True 时用位置动画滑过去。"""
        self._pos[tile.tid] = [col, row]
        step = self._grid_step()
        x = self._origin_x(step) + col * self._pitch(step)
        y = row * self._pitch(step)
        self._stop_anim(tile)
        if not animate or tile.pos() == QtCore.QPoint(x, y):
            tile.move(x, y)
            return
        anim = QtCore.QPropertyAnimation(tile, b"pos", self)
        anim.setDuration(200)  # YIELD_ANIM: 让位动画 200ms
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.setStartValue(tile.pos())
        anim.setEndValue(QtCore.QPoint(x, y))
        tile._pos_anim = anim
        anim.start()

    def _yield_overlaps(self, drag_tile: GridTile, animate: bool = True) -> bool:
        """YIELD_OVERLAP: 被拖动容器压到的其它容器自动挪到最近空闲大单位并播放让位动画。"""
        step = self._grid_step()
        cols, rows = self._bounds(step)
        dc, dr = self._snap_macro(drag_tile)
        dw, dh = self._span(drag_tile)
        drag_rect = (dc, dr, dw, dh)
        moved = False
        for t in self.tiles:
            if t is drag_tile:
                continue
            pos = self._pos.get(t.tid, [0, 0])
            sw, sh = self._span(t)
            rect = (int(pos[0]), int(pos[1]), sw, sh)
            if not self._overlap(rect, drag_rect):
                continue
            occupied = [drag_rect]
            for o in self.tiles:
                if o is drag_tile or o is t:
                    continue
                op = self._pos.get(o.tid, [0, 0])
                ow, oh = self._span(o)
                occupied.append((int(op[0]), int(op[1]), ow, oh))
            spot = self._nearest_free((sw, sh), rect[0], rect[1], occupied, cols, rows)
            if spot is not None and spot != (rect[0], rect[1]):
                self._place_tile(t, spot[0], spot[1], animate)
                moved = True
        return moved

    def _save_layout(self):
        # T07R2_CORRUPT_GUARD: 页面布局状态属于后台自动写入，不触发创建新配置确认
        with cfg.auto_write():
            cfg.set("workbench.layout", {k: list(v) for k, v in self._pos.items()})

    def _on_tile_drag(self, tile: GridTile):
        self._yield_overlaps(tile, animate=True)
        col, row = self._snap_macro(tile)
        need = max(self._rows_needed(), row + self._span(tile)[1])
        h = (min(self.WORKBENCH_BIG_ROWS, need) * BIG_PITCH_CELLS - 1) * self._grid_step()
        if h > int(self.height):
            self.set_height(h)

    def _on_tile_moved(self, tile: GridTile):
        """拖动结束：就近吸附到大单位格点，确认让位完成并保存位置。"""
        step = self._grid_step()
        ox = self._origin_x(step)
        pitch = self._pitch(step)
        col, row = self._snap_macro(tile)
        self._stop_anim(tile)
        tile.move(ox + col * pitch, row * pitch)
        self._pos[tile.tid] = [col, row]
        self._yield_overlaps(tile, animate=True)
        self._save_layout()
        self._update_height()

    def on_show(self):
        super().on_show()
        self._apply_geometry()

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._apply_geometry)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QtCore.QTimer.singleShot(0, self._apply_geometry)
