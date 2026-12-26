# -*- coding: utf-8 -*-
"""股票（腾讯财经公开行情）与天气（Open-Meteo / OpenWeather）。"""
from __future__ import annotations

import datetime as dt

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.config import cfg
from ..anim import clamp
from ..containers import BIG_GAP_CELLS, BIG_PITCH_CELLS
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import (Card, Hoverable, IconButton, Label, LineEdit, PillButton, ScrollArea, Segmented,
                       Sparkline, Themed, frosted_card, frosted_big_card, glass_surface, hbox, painter, vbox)
from .base import Page

Qt = QtCore.Qt
MARKETS = [("a", "A股"), ("hk", "港股"), ("us", "美股")]


def _pct_color(pct):
    if pct is None or abs(pct) < 1e-9:
        return theme.text2()
    return theme.up() if pct > 0 else theme.down()


class StockChip(Hoverable):
    """自选股票胶囊：宽 6 格 × 高 2 格（与天气城市胶囊同单位），名称 + 涨跌幅。"""
    def __init__(self, row: dict, parent=None):
        super().__init__(parent)
        self.row = dict(row or {})
        self.selected = False
        st = self._step()
        self.setFixedSize(st * 6, st * 2)
        self._tip()

    @staticmethod
    def _step() -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

    def _tip(self):
        r = self.row
        self.setToolTip(f"{r.get('name') or r.get('code') or ''}  {r.get('code', '')}".strip())

    def set_row(self, row: dict):
        self.row = dict(row or {})
        self._tip()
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
        row = self.row
        name = str(row.get("name") or row.get("code") or "")
        pct = row.get("pct")
        ptxt = "--" if pct is None else f"{pct:+.2f}%"
        tf = ui_font(11, W.Medium, num=True)
        fm_t = QtGui.QFontMetrics(tf)
        tw = fm_t.horizontalAdvance(ptxt)
        nf = ui_font(12, W.DemiBold)
        fm = QtGui.QFontMetrics(nf)
        x = r.x() + 9
        right = r.right() - 8
        name_w = max(10, int(right - tw - 4 - x))
        p.setFont(nf)
        p.setPen(theme.pill_text() if self.selected else theme.text(0.88))
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(name, Qt.TextElideMode.ElideRight, name_w))
        p.setFont(tf)
        p.setPen(_pct_color(pct))
        p.drawText(QtCore.QRectF(right - tw, r.y(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, ptxt)


class StockCard(Hoverable):
    """股票大卡：12×12 格（240×240 @ step20）。kind = quote / minute / market。"""
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.d: dict | None = None
        self.pts: list[float] = []
        self.prev = None
        self.market_name = ""
        self.market_rows: list[dict] = []
        self.status = ""

    def set_quote(self, d: dict | None):
        self.d = dict(d) if d else None
        self.update()

    def set_minute(self, pts, prev):
        self.pts = [float(x) for x in (pts or []) if x is not None]
        self.prev = prev
        self.update()

    def set_market(self, name: str, rows, status: str = ""):
        self.market_name = name
        self.market_rows = [dict(x) for x in (rows or [])]
        self.status = status
        self.update()

    @staticmethod
    def _price_txt(v) -> str:
        if v is None:
            return "--"
        return f"{v:.3f}" if abs(v) < 10 else f"{v:.2f}"

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_big_card(p, r, boost=0.12 * self._hover.x)
        k = r.height() / 200.0
        title = {"quote": "当前", "minute": "分时", "market": "市场"}.get(self.kind, "")
        p.setFont(ui_font(13 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if self.kind == "quote":
            self._paint_quote(p, r, k)
        elif self.kind == "minute":
            self._paint_minute(p, r, k)
        else:
            self._paint_market(p, r, k)

    def _paint_quote(self, p, r, k):
        d = self.d
        if not d:
            p.setFont(ui_font(13 * k))
            p.setPen(theme.text3())
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "添加自选后查看行情")
            return
        from ...services.stocks import market_of
        code = str(d.get("code") or "")
        mkt = {"a": "A股", "hk": "港股", "us": "美股"}.get(market_of(code), "") if code else ""
        sub = f"{mkt} · {code}" if mkt else code
        p.setFont(ui_font(11.5 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, sub)
        name = str(d.get("name") or code)
        nf = ui_font(16 * k, W.DemiBold)
        p.setFont(nf)
        p.setPen(theme.text(0.95))
        nw = r.width() - 48 * k
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 42 * k, nw, 24 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   QtGui.QFontMetrics(nf).elidedText(name, Qt.TextElideMode.ElideRight, int(nw)))
        p.setFont(ui_font(42 * k, W.Light, num=True))
        p.setPen(theme.text())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 66 * k, nw, 54 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._price_txt(d.get("price")))
        pct, chg = d.get("pct"), d.get("chg")
        ptxt = "--" if pct is None else f"{pct:+.2f}%"
        p.setFont(ui_font(15 * k, W.DemiBold, num=True))
        p.setPen(_pct_color(pct))
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 120 * k, 120 * k, 22 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, ptxt)
        if chg is not None:
            pw = QtGui.QFontMetrics(p.font()).horizontalAdvance(ptxt)
            p.setFont(ui_font(12 * k, num=True))
            p.setPen(theme.text2())
            p.drawText(QtCore.QRectF(r.x() + 24 * k + pw + 10 * k, r.y() + 120 * k, nw - pw, 22 * k),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{chg:+.2f}")
        stats = [("今开", d.get("open")), ("最高", d.get("high")), ("最低", d.get("low")), ("昨收", d.get("prev_close"))]
        cw = (r.width() - 48 * k) / 2.0
        for i, (lab, val) in enumerate(stats):
            cx = r.x() + 24 * k + (i % 2) * cw
            cy = r.bottom() - 50 * k + (i // 2) * 22 * k
            p.setFont(ui_font(10.5 * k))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(cx, cy, 44 * k, 18 * k),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lab)
            p.setFont(ui_font(11.5 * k, num=True))
            p.setPen(theme.text(0.9))
            p.drawText(QtCore.QRectF(cx, cy, cw - 12 * k, 18 * k),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._price_txt(val))

    def _paint_minute(self, p, r, k):
        pts = self.pts
        base = self.prev
        if len(pts) >= 2 and base is not None:
            p.setFont(ui_font(11.5 * k, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"高 {max(pts):.2f}  低 {min(pts):.2f}")
        area = QtCore.QRectF(r.x() + 24 * k, r.y() + 54 * k, r.width() - 48 * k, r.height() - 54 * k - 40 * k)
        if len(pts) < 2:
            p.setFont(ui_font(13 * k))
            p.setPen(theme.text3())
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "暂无分时数据")
            return
        vals = list(pts)
        ref = [v for v in vals + ([base] if base is not None else []) if v is not None]
        lo, hi = min(ref), max(ref)
        span = max(1e-9, hi - lo)
        lo -= span * 0.08
        hi += span * 0.08
        span = max(1e-9, hi - lo)
        n = len(vals)

        def px(i):
            return area.x() + area.width() * i / max(1, n - 1)

        def py(v):
            return area.bottom() - (v - lo) / span * area.height()

        col = _pct_color((vals[-1] - base) if base is not None else None)
        if base is None and not col.alpha():
            col = theme.text(0.8)
        if base is None:
            col = theme.text(0.8)
        pts_q = [QtCore.QPointF(px(i), py(v)) for i, v in enumerate(vals)]
        path = QtGui.QPainterPath(pts_q[0])
        for q in pts_q[1:]:
            path.lineTo(q)
        fill = QtGui.QPainterPath(path)
        fill.lineTo(area.right(), area.bottom())
        fill.lineTo(area.left(), area.bottom())
        fill.closeSubpath()
        g = QtGui.QLinearGradient(0, area.top(), 0, area.bottom())
        c1 = QtGui.QColor(col)
        c1.setAlpha(70)
        c2 = QtGui.QColor(col)
        c2.setAlpha(0)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillPath(fill, g)
        if base is not None:
            by = py(base)
            pen = QtGui.QPen(theme.text3(), 1.2 * k, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(area.left(), by), QtCore.QPointF(area.right(), by))
        p.setPen(QtGui.QPen(col, 2.0 * k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(pts_q[-1], 3.4 * k, 3.4 * k)

    def _paint_market(self, p, r, k):
        p.setFont(ui_font(12 * k))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.market_name or "A股")
        rows = self.market_rows
        pcts = [x.get("pct") for x in rows if x.get("pct") is not None]
        avg = (sum(pcts) / len(pcts)) if pcts else None
        up = sum(1 for v in pcts if v > 0)
        down = sum(1 for v in pcts if v < 0)
        p.setFont(ui_font(38 * k, W.Bold, num=True))
        p.setPen(_pct_color(avg))
        p.drawText(QtCore.QRectF(r.x(), r.y() + 66 * k, r.width(), 50 * k), Qt.AlignmentFlag.AlignCenter,
                   "--" if avg is None else f"{avg:+.2f}%")
        p.setFont(ui_font(12.5 * k))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x(), r.y() + 120 * k, r.width(), 22 * k), Qt.AlignmentFlag.AlignCenter,
                   f"共 {len(rows)} 只 · 涨 {up} · 跌 {down}" if rows else "暂无自选")
        if self.status:
            p.setFont(ui_font(11.5 * k))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x(), r.y() + 148 * k, r.width(), 18 * k),
                       Qt.AlignmentFlag.AlignCenter, self.status)
        bw = max(0.0, r.width() - 48 * k)
        bx, by = r.x() + 24 * k, r.bottom() - 34 * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        p.drawRoundedRect(QtCore.QRectF(bx, by, bw, 5 * k), 2.5 * k, 2.5 * k)
        tot = max(1, up + down)
        fw = bw * (up / tot) if up else 0.0
        if fw > 0.5:
            p.setBrush(theme.up())
            p.drawRoundedRect(QtCore.QRectF(bx, by, min(bw, fw), 5 * k), 2.5 * k, 2.5 * k)


class StocksPage(Page):
    key, glyph, title, height = "stock", G.STOCK, "股票", 240
    auto_fit = True

    def __init__(self, ctx):
        super().__init__(ctx)
        self.data: dict = {}
        self.rows: list[dict] = []
        self.chips: list[StockChip] = []
        self.sel_code: str | None = None
        self._minute_pts: list[float] = []
        self._minute_prev = None
        self._minute_seq = 0
        _st = self._grid_step()
        self.add_btn = CityAddButton("添加自选", parent=self)
        self.add_btn.clicked.connect(self._start_add)
        self.add_edit = LineEdit("代码 / 名称 / 拼音", parent=self)
        self.add_edit.hide()
        self.add_edit.focus_wanted.connect(self.want_focus)
        self.add_edit.returnPressed.connect(self._do_search)
        self.add_edit.installEventFilter(self)
        self.refresh_btn = IconButton(G.REFRESH, _st * 3, max(12, round(_st * 0.8)), "刷新", parent=self)
        self.refresh_btn.GROW = 0.0
        self.refresh_btn.clicked.connect(lambda: ctx.stocks.refresh())
        self.msg = Label("", 11.5, level=3, parent=self)
        self.msg.hide()
        self.cards = {"quote": StockCard("quote", self), "minute": StockCard("minute", self),
                      "market": StockCard("market", self)}
        self._place_layout()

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
        cols_cells = max(1, (w - 2 * ox) // st)
        return max(1, (cols_cells + BIG_GAP_CELLS) // BIG_PITCH_CELLS), ox

    def _place_layout(self):
        """STOCK_GRID: 左侧纵向自选胶囊列 + 右侧三张 12×12 大卡片，全部对齐网格。"""
        st = self._grid_step()
        pitch = BIG_PITCH_CELLS * st
        cols, ox = self._bounds_cols(st)
        btn = st * 3
        ipx = max(12, round(st * 0.8))
        if self.refresh_btn.width() != btn or self.refresh_btn.height() != btn:
            self.refresh_btn.setFixedSize(btn, btn)
        self.refresh_btn.icon_px = ipx
        lw = st * 6
        cw = st * 12
        gap = st
        chip_pitch = st * 2 + gap
        for i, c in enumerate(self.chips):
            c.setFixedSize(lw, st * 2)
            c.move(ox, i * chip_pitch)
            c.show()
            c.raise_()
        add_y = len(self.chips) * chip_pitch
        self.add_btn.setFixedSize(lw, st * 2)
        self.add_btn.move(ox, add_y)
        self.add_btn.raise_()
        self.add_edit.setFixedSize(lw, st * 2)
        self.add_edit.set_radius(st)
        self.add_edit.move(ox, add_y)
        self.add_edit.raise_()
        x0 = ox + lw + gap
        fit_gap = gap if (x0 + 3 * cw + 2 * gap) <= self.width() - gap else 0
        for i, key in enumerate(("quote", "minute", "market")):
            c = self.cards[key]
            c.setFixedSize(cw, cw)
            c.move(x0 + i * (cw + fit_gap), 0)
        ref_x = ox + (cols - 1) * pitch
        self.refresh_btn.move(ref_x, 0)
        self.refresh_btn.raise_()
        self.msg.setGeometry(x0, cw + gap, st * 26, st)
        content_bottom = max(cw, add_y + st * 2)
        if self.msg.isVisible():
            content_bottom = max(content_bottom, cw + gap + st)
        self.set_height(content_bottom)

    def _show_msg(self, text: str):
        self.msg.setText(text or "")
        self.msg.setVisible(bool(text))
        self._place_layout()

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_layout()

    def on_show(self):
        super().on_show()
        self._place_layout()
        self._render()

    def _sync_chips(self, rows: list[dict]):
        codes = [str(r.get("code") or "") for r in rows]
        old = [str(c.row.get("code") or "") for c in self.chips]
        if codes != old:
            for c in self.chips:
                c.setParent(None)
                c.deleteLater()
            self.chips = []
            for r in rows:
                c = StockChip(r, self)
                code = str(r.get("code") or "")
                c.clicked.connect(lambda code=code: self.select(code))
                c.right_clicked.connect(lambda r=r: self._row_menu(r))
                self.chips.append(c)
        else:
            for c, r in zip(self.chips, rows):
                c.set_row(r)
        self._place_layout()

    def select(self, code: str):
        if not code:
            return
        self.sel_code = code
        for c in self.chips:
            c.selected = (str(c.row.get("code") or "") == code)
            c.update()
        self._update_cards()
        self._request_minute(code)
        if self.data and self.data.get("error"):
            self._show_msg(self.data.get("error") or "")
        else:
            self._show_msg("")

    def _update_cards(self):
        row = next((r for r in self.rows if str(r.get("code") or "") == self.sel_code), None)
        self.cards["quote"].set_quote(row)
        d = self.data or {}
        markets = d.get("markets") or {}
        mkt = "a"
        if row is not None:
            from ...services.stocks import market_of
            mkt = market_of(str(row.get("code") or ""))
        mname = {"a": "A股", "hk": "港股", "us": "美股"}.get(mkt, "A股")
        status = (d.get("status") or {}).get(mkt, "")
        t = d.get("time")
        ts = dt.datetime.fromtimestamp(t).strftime("%H:%M:%S") if isinstance(t, (int, float)) else (t or "")
        self.cards["market"].set_market(mname, markets.get(mkt) or [], f"{status}  {ts}".strip())

    def _request_minute(self, code: str):
        self._minute_seq += 1
        seq = self._minute_seq
        row = next((r for r in self.rows if str(r.get("code") or "") == code), None)
        prev = row.get("prev_close") if row else None
        self._minute_pts = []
        self._minute_prev = prev
        self.cards["minute"].set_minute([], prev)
        if not code:
            return

        def cb(pts, prev2=prev):
            if seq != self._minute_seq or code != self.sel_code:
                return
            self._minute_pts = list(pts or [])
            self._minute_prev = prev2
            self.cards["minute"].set_minute(self._minute_pts, prev2)

        self.ctx.stocks.minute(code, cb)

    def _start_add(self):
        self.add_btn.hide()
        self.add_edit.clear()
        self.add_edit.show()
        self._place_layout()
        self.want_focus()
        self.add_edit.setFocus()

    def _end_add(self):
        self.add_edit.hide()
        self.add_btn.show()
        self._show_msg("")
        if self.island is not None:
            self.island.release_focus()

    def _do_search(self):
        q = self.add_edit.text().strip()
        if not q:
            self._end_add()
            return
        self._show_msg(f"正在搜索 {q}…")
        self.ctx.stocks.search(q, self._results)

    def _results(self, items):
        from .system import styled_menu
        self._end_add()
        if not items:
            self._show_msg("没有找到匹配的股票")
            QtCore.QTimer.singleShot(3000, lambda: self._show_msg("") if self.msg.text() == "没有找到匹配的股票" else None)
            return
        m = styled_menu(self)
        for it in items[:10]:
            a = m.addAction(f"{it['name']}    {it['code']}")
            a.triggered.connect(lambda _=False, c=it["code"]: self._add(c))
        if self.island:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _add(self, code):
        from ...services.stocks import norm_code
        code = norm_code(code)
        self.ctx.stocks.add(code)
        self.sel_code = code
        self._show_msg("")
        self._render()

    def _row_menu(self, row):
        from .system import styled_menu
        m = styled_menu(self)
        a = m.addAction(f"从自选删除 {row.get('name') or row.get('code')}")
        a.triggered.connect(lambda _=False, c=row.get("code", ""): self.ctx.stocks.remove(c))
        if self.island:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def eventFilter(self, obj, ev):
        if obj is self.add_edit and ev.type() == QtCore.QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self._end_add()
            return True
        if obj is self.add_edit and ev.type() == QtCore.QEvent.Type.FocusOut and not self.add_edit.text().strip():
            self._end_add()
        if obj is self.add_edit and ev.type() == QtCore.QEvent.Type.Resize:
            return False
        return False

    def set_data(self, d: dict):
        self.data = d
        if self.active:
            self._render()

    def _render(self):
        d = self.data or {}
        markets = d.get("markets") or {}
        lookup: dict[str, dict] = {}
        for mrows in markets.values():
            for r in (mrows or []):
                lookup[str(r.get("code") or "").lower()] = r
        codes = [str(c) for c in self.ctx.stocks.watchlist()]
        rows = []
        for code in codes:
            r = lookup.get(code.lower())
            rows.append(dict(r) if r is not None else {"code": code, "name": code,
                                                      "price": None, "pct": None, "chg": None})
        self.rows = rows
        prev_sel = self.sel_code
        if self.sel_code not in codes:
            self.sel_code = codes[0] if codes else None
        self._sync_chips(rows)
        for c in self.chips:
            c.selected = (str(c.row.get("code") or "") == self.sel_code)
            c.update()
        self._update_cards()
        if self.sel_code and (self.sel_code != prev_sel or not self._minute_pts):
            self._request_minute(self.sel_code)
        if d.get("error"):
            self._show_msg(d.get("error") or "")
        else:
            self._place_layout()


# ======================================================================== 天气
class GlyphLabel(QtWidgets.QWidget, Themed):
    def __init__(self, px: int, parent=None):
        super().__init__(parent)
        self.px = px
        self.glyph = ("", "Segoe Fluent Icons")
        self.setFixedSize(px + 10, px + 10)
        self._hook_theme()

    def set_glyph(self, g):
        self.glyph = g
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        f = QtGui.QFont()
        f.setFamilies([self.glyph[1], "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
        f.setPixelSize(self.px)
        p.setFont(f)
        p.setPen(theme.text(0.9))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.glyph[0])


class Hourly(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.tz = None
        self.setFixedHeight(78)
        self._hook_theme()

    def set_items(self, items):
        self.items = items[:8]
        self.update()

    def paintEvent(self, e):
        from ...services.weather import weather_glyph
        p = painter(self)
        n = max(1, len(self.items))
        cw = self.width() / n
        for i, it in enumerate(self.items):
            x = i * cw
            p.setFont(ui_font(11, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(x, 0, cw, 16), Qt.AlignmentFlag.AlignCenter,
                       (dt.datetime.fromtimestamp(it.get("time", 0) + self.tz, dt.timezone.utc) if self.tz is not None
                        else dt.datetime.fromtimestamp(it.get("time", 0))).strftime("%H时"))
            g, fam = weather_glyph(it.get("icon"))
            f = QtGui.QFont()
            f.setFamilies([fam, "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
            f.setPixelSize(19)
            p.setFont(f)
            p.setPen(theme.text(0.9))
            p.drawText(QtCore.QRectF(x, 18, cw, 28), Qt.AlignmentFlag.AlignCenter, g)
            p.setFont(ui_font(13, W.DemiBold, num=True))
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(x, 46, cw, 16), Qt.AlignmentFlag.AlignCenter, f"{round(it.get('temp', 0))}°")
            pop = it.get("pop") or 0
            if pop >= 0.2:
                p.setFont(ui_font(10, num=True))
                p.setPen(QtGui.QColor("#4f9cff"))
                p.drawText(QtCore.QRectF(x, 62, cw, 14), Qt.AlignmentFlag.AlignCenter, f"{round(pop * 100)}%")


class Daily(QtWidgets.QWidget, Themed):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self._hook_theme()

    def set_items(self, items):
        self.items = items[:5]
        self.update()

    def paintEvent(self, e):
        from ...services.weather import weather_glyph
        if not self.items:
            return
        p = painter(self)
        lo = min(i["min"] for i in self.items)
        hi = max(i["max"] for i in self.items)
        rh = self.height() / len(self.items)
        wk = "一二三四五六日"
        for k, it in enumerate(self.items):
            y = k * rh
            d = it.get("date")
            try:
                day = dt.date.fromisoformat(str(d))
                name = "今天" if day == dt.date.today() else "周" + wk[day.weekday()]
            except Exception:  # noqa: BLE001
                name = str(d)
            p.setFont(ui_font(12.5, W.Medium))
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(0, y, 44, rh), Qt.AlignmentFlag.AlignVCenter, name)
            g, fam = weather_glyph(it.get("icon"))
            f = QtGui.QFont()
            f.setFamilies([fam, "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
            f.setPixelSize(16)
            p.setFont(f)
            p.drawText(QtCore.QRectF(44, y, 26, rh), Qt.AlignmentFlag.AlignCenter, g)
            p.setFont(ui_font(12, num=True))
            p.setPen(theme.text2())
            p.drawText(QtCore.QRectF(74, y, 30, rh), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{round(it['min'])}°")
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(self.width() - 32, y, 32, rh), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{round(it['max'])}°")
            bx, bw = 112, self.width() - 112 - 40
            span = max(1e-6, hi - lo)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.track())
            p.drawRoundedRect(QtCore.QRectF(bx, y + rh / 2 - 2.5, bw, 5), 2.5, 2.5)
            x0 = bx + bw * (it["min"] - lo) / span
            x1 = bx + bw * (it["max"] - lo) / span
            g2 = QtGui.QLinearGradient(bx, 0, bx + bw, 0)
            g2.setColorAt(0, QtGui.QColor("#5ac8fa"))
            g2.setColorAt(1, QtGui.QColor("#ff9f0a"))
            p.setBrush(g2)
            p.drawRoundedRect(QtCore.QRectF(x0, y + rh / 2 - 2.5, max(5, x1 - x0), 5), 2.5, 2.5)


class CityChip(Hoverable):
    """城市胶囊：名称 + 当前温度；选中时半透明白底；WEATHER_CHIP_6x2: 宽 6 格 × 高 2 格。"""
    def __init__(self, idx: int, name: str, parent=None):
        super().__init__(parent)
        self.idx, self.name = idx, name
        self.temp = ""
        self.glyph = ("", "Segoe Fluent Icons")
        self.selected = False
        self.default = idx == 0
        self._fit()

    @staticmethod
    def _step() -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

    def _fit(self):
        st = self._step()
        self.setFixedSize(st * 6, st * 2)   # 横向胶囊：宽 6 格 × 高 2 格

    def set_info(self, temp: str, glyph):
        self.temp, self.glyph = temp, glyph
        self._fit()
        self.update()

    def paintEvent(self, e):
        from ..widgets import painter as _p
        p = _p(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.active_pill())
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        elif self._hover.x > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover.x)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        f = QtGui.QFont()
        f.setFamilies([self.glyph[1], "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
        f.setPixelSize(14)
        p.setFont(f)
        p.setPen(theme.text(0.9))
        p.drawText(QtCore.QRectF(r.x() + 8, r.y(), 18, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph[0])
        p.setFont(ui_font(12.5, W.DemiBold))
        p.setPen(theme.pill_text() if self.selected else theme.text(0.75))
        fm = QtGui.QFontMetrics(p.font())
        tf = ui_font(12, W.Medium, num=True)
        fm_t = QtGui.QFontMetrics(tf)
        temp = self.temp or "--°"
        temp_w = fm_t.horizontalAdvance(temp)
        x = r.x() + 30
        temp_right = r.right() - (14 if self.default else 10)
        name_w = max(20, int(temp_right - temp_w - 8 - x))
        name = fm.elidedText(self.name, Qt.TextElideMode.ElideRight, name_w)
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()), Qt.AlignmentFlag.AlignVCenter, name)
        p.setFont(tf)
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(temp_right - temp_w, r.y(), temp_w + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, temp)
        if self.default:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.on_color())
            p.drawEllipse(QtCore.QPointF(r.right() - 6, r.y() + 6), 2.5, 2.5)


class CityAddButton(Hoverable):
    """添加按钮：与左侧选择胶囊同单位，宽 6 格 × 高 2 格横向胶囊（天气 / 股票共用）。"""
    GROW = 0.0

    def __init__(self, text: str = "添加城市", parent=None):
        super().__init__(parent)
        self.text = text
        st = CityChip._step()
        self.setFixedSize(st * 6, st * 2)
        self.setToolTip(text)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.outline()))
        p.setBrush(QtGui.QColor(theme.card(1.0 + 0.6 * self._hover.x)))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        f = ui_font(12.5, W.Medium)
        p.setFont(f)
        tw = QtGui.QFontMetrics(f).horizontalAdvance(self.text)
        iw = 16
        x = r.center().x() - (iw + 6 + tw) / 2.0
        p.setFont(icon_font(iw))
        p.setPen(theme.text(0.78 + 0.22 * clamp(self._hover.x, 0.0, 1.0)))
        p.drawText(QtCore.QRectF(x, r.y(), iw, r.height()), Qt.AlignmentFlag.AlignCenter, G.ADD)
        p.setFont(f)
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(x + iw + 6, r.y(), tw + 4, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)


def _fmt_clock(ts, tz_off):
    if not ts:
        return "--"
    return dt.datetime.fromtimestamp(int(ts) + int(tz_off or 0), dt.timezone.utc).strftime("%H:%M")


def _wind_dir(deg):
    if deg is None:
        return ""
    return ["北", "东北", "东", "东南", "南", "西南", "西", "西北"][int(((deg + 22.5) % 360) // 45)] + "风"


class WeatherCard(Hoverable):
    """天气大卡：12×12 格（240×240 @ step20）。kind = now / hours / week。"""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.d: dict = {}

    def set_payload(self, d: dict):
        self.d = d or {}
        self.update()

    # ---- 绘制 ----
    def paintEvent(self, e):
        from ...services.weather import weather_glyph
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_big_card(p, r, boost=0.12 * self._hover.x)
        d = self.d
        k = r.height() / 200.0
        if not d:
            p.setFont(ui_font(13 * k))
            p.setPen(theme.text3())
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "暂无")
            return
        title = {"now": "当前", "hours": "逐时", "week": "未来几天"}.get(self.kind, "")
        p.setFont(ui_font(13 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 18 * k, r.width() - 48 * k, 18 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if self.kind == "now":
            self._paint_now(p, r, d, weather_glyph, k)
        elif self.kind == "hours":
            self._paint_hours(p, r, d, k)
        else:
            self._paint_week(p, r, d, k)

    def _paint_now(self, p, r, d, glyph_of, k):
        # # WEATHER_GHOST: weather_glyph 返回 (字符, 字体族)，必须拆开用，否则每帧抛 TypeError、卡片永远画不出来
        _g, _fam = glyph_of(d.get("icon"))
        _gf = QtGui.QFont()
        _gf.setFamilies([str(_fam or ""), "Segoe Fluent Icons", "Segoe MDL2 Assets", "Segoe UI Symbol"])
        _gf.setPixelSize(max(1, round(32 * k)))
        p.setFont(_gf)
        p.setPen(theme.text(0.92))
        p.drawText(QtCore.QRectF(r.x() + 20 * k, r.y() + 46 * k, 44 * k, 44 * k), Qt.AlignmentFlag.AlignCenter, str(_g))
        p.setFont(ui_font(48 * k, W.Light, num=True))
        p.setPen(theme.text())
        t = d.get("temp")
        p.drawText(QtCore.QRectF(r.x() + 66 * k, r.y() + 42 * k, r.width() - 88 * k, 62 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "--°" if t is None else f"{round(t)}°")
        p.setFont(ui_font(14 * k))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 108 * k, r.width() - 48 * k, 22 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, d.get("desc", ""))
        lo, hi = d.get("temp_min"), d.get("temp_max")
        rng = ""
        if lo is not None and hi is not None:
            rng = f"{round(lo)}° / {round(hi)}°"
        p.setFont(ui_font(13 * k, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 136 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, rng)
        p.setFont(ui_font(12 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + r.height() - 34 * k, r.width() - 48 * k, 18 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, d.get("name", ""))

    def _paint_hours(self, p, r, d, k):
        items = (d.get("hourly") or [])[:8]
        if not items:
            return
        temps = [i.get("temp") for i in items if i.get("temp") is not None]
        if not temps:
            return
        lo, hi = min(temps), max(temps)
        span = max(1.0, hi - lo)
        x0, x1 = r.x() + 26.0 * k, r.right() - 26.0 * k
        y0, y1 = r.y() + 62.0 * k, r.y() + r.height() - 48.0 * k
        n = len(items)
        pts = []
        for i, it in enumerate(items):
            v = it.get("temp")
            if v is None:
                continue
            px = x0 + (x1 - x0) * (i / max(1, n - 1))
            py = y1 - (y1 - y0) * ((v - lo) / span)
            pts.append(QtCore.QPointF(px, py))
        if len(pts) >= 2:
            pen = QtGui.QPen(theme.text(0.55), 2.2 * k)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            path = QtGui.QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.85))
            p.drawEllipse(pts[-1], 3.6 * k, 3.6 * k)
        p.setFont(ui_font(14 * k, W.DemiBold, num=True))
        p.setPen(theme.text())
        p.drawText(QtCore.QRectF(x0 - 4.0 * k, r.y() + 40.0 * k, 70.0 * k, 20.0 * k),
                   Qt.AlignmentFlag.AlignLeft, f"{round(hi)}°")
        p.setFont(ui_font(12.5 * k, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(x0 - 4.0 * k, r.y() + r.height() - 42.0 * k, 70.0 * k, 18.0 * k),
                   Qt.AlignmentFlag.AlignLeft, f"{round(lo)}°")

# WEEK_FIX: 用 date 键生成今天/周X 标签
    def _paint_week(self, p, r, d, k):
        import datetime as _dt
        items = (d.get("daily") or [])[:5]
        if not items:
            p.setFont(ui_font(13 * k))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 48 * k, r.width() - 48 * k, 24 * k),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       "暂无预报")
            return
        _wd = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        _today = _dt.date.today()
        rows = []
        for it in items:
            _raw = it.get("date") or ""
            try:
                _day = _dt.date.fromisoformat(str(_raw)[:10])
                _lab = "今天" if _day == _today else _wd[_day.weekday()]
            except Exception:
                _lab = str(_raw)[5:10] if _raw else "--"
            rows.append((_lab, it.get("min"), it.get("max")))
        _vals = [v for _, a, b in rows for v in (a, b) if v is not None]
        lo = min(_vals) if _vals else 0.0
        hi = max(_vals) if _vals else 1.0
        span = max(1.0, float(hi - lo))
        top = r.y() + 44.0 * k
        rowh = max(20.0 * k, (r.height() - 44.0 * k - 16.0 * k) / max(1, len(rows)))
        bx0, bx1 = r.x() + 96.0 * k, r.right() - 58.0 * k
        for i, (_lab, _mn, _mx) in enumerate(rows):
            y = top + i * rowh
            p.setFont(ui_font(12.5 * k))
            p.setPen(theme.text2() if i == 0 else theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 18.0 * k, y, 46.0 * k, rowh),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, _lab)
            p.setFont(ui_font(12.5 * k, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 58.0 * k, y, 32.0 * k, rowh),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "--" if _mn is None else f"{round(_mn)}°")
            _a = bx0 + (bx1 - bx0) * ((lo if _mn is None else _mn) - lo) / span
            _b = bx0 + (bx1 - bx0) * ((lo if _mx is None else _mx) - lo) / span
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.14))
            p.drawRoundedRect(QtCore.QRectF(bx0, y + rowh / 2 - 2.5 * k, bx1 - bx0, 5.0 * k), 2.5 * k, 2.5 * k)
            p.setBrush(theme.text(0.72))
            p.drawRoundedRect(QtCore.QRectF(_a, y + rowh / 2 - 2.5 * k,
                                           max(3.0 * k, _b - _a), 5.0 * k), 2.5 * k, 2.5 * k)
            p.setFont(ui_font(12.5 * k, W.DemiBold, num=True))
            p.setPen(theme.text(0.9))
            p.drawText(QtCore.QRectF(r.right() - 52.0 * k, y, 36.0 * k, rowh),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "--" if _mx is None else f"{round(_mx)}°")

class WeatherPage(Page):
    key, glyph, title, height = "weather", G.CLOUD, "天气", 220
    auto_fit = True   # PAGE_AUTO_FIT: 通用内容高度检测（绝对定位内容底边）

    def __init__(self, ctx):
        super().__init__(ctx)
        self.sel = 0
        self.data: list[dict] = []
        self.chips: list[CityChip] = []
        _st = self._grid_step()
        _btn = _st * 3
        _ipx = max(12, round(_st * 0.8))
        # WEATHER_GRID: 顶部城市胶囊 / 添加 / 刷新、三张 7×7 卡片全部按大对齐单位绝对定位
        # WEATHER_ADD_6x2: 添加城市按钮与城市胶囊同单位（6×2 格横向胶囊）
        self.add_btn = CityAddButton(parent=self)
        self.add_btn.GROW = 0.0  # WEATHER_ADD_NO_GROW: 悬停交互只提亮，不放大按钮
        self.add_btn.clicked.connect(self._start_add)
        self.add_edit = LineEdit("城市名", parent=self)
        self.add_edit.hide()
        self.add_edit.focus_wanted.connect(self.want_focus)
        self.add_edit.returnPressed.connect(self._do_add)
        self.add_edit.installEventFilter(self)
        self.refresh_btn = IconButton(G.REFRESH, _btn, _ipx, "刷新", parent=self)
        self.refresh_btn.GROW = 0.0  # WEATHER_REFRESH_NO_GROW: 悬停只提亮，不放大
        self.refresh_btn.clicked.connect(lambda: ctx.weather.refresh())
        self.msg = Label("", 11.5, level=3, parent=self)

        # 详情（旧布局保留但隐藏）
        self.icon = GlyphLabel(44)
        self.temp = Label("--°", 44, W.Light, num=True)
        self.temp.setFixedHeight(56)
        self.desc = Label("", 14, W.Medium)
        self.city = Label("", 12, level=2)
        self.hourly = Hourly()
        self.daily = Daily()
        self.daily.setFixedWidth(250)
        self.facts = Facts()
        left = vbox(hbox(self.icon, self.temp, None, spacing=6), self.desc, self.city, None, spacing=2)
        self.body = QtWidgets.QWidget()
        self.body.setLayout(vbox(hbox((left, 1), self.daily, spacing=16), self.facts, self.hourly, spacing=6))
        self.body.setParent(self)  # STRAY_TOPLEVEL: 旧详情布局已废弃，挂回页面并隐藏，避免成为无主顶层窗口
        self.body.hide()
        self.err = Label("", 13, level=2, align=Qt.AlignmentFlag.AlignCenter, wrap=True, parent=self)
        self.err.hide()
        # WEATHER_CARDS_3x7: 三张 7×7 卡片取代原详情布局（旧 body 不再入布局）
        self.cards = {"now": WeatherCard("now", self), "hours": WeatherCard("hours", self),
                      "week": WeatherCard("week", self)}
        self._place_layout()
        ctx.weather.cities_updated.connect(self.set_cities)
        ctx.weather.city_added.connect(self._added)

    # ---------- 城市 ----------
    def set_data(self, d: dict):
        """兼容：第一个城市的数据 / 错误。"""
        if not d.get("ok") and not self.data:
            self.err.setText(d.get("error") or "暂无天气数据")
            self.err.show()
            self.body.hide()

    def set_cities(self, data: list):
        from ...services.weather import weather_glyph
        self.data = data
        names = [d.get("name", "?") for d in data]
        if [c.name for c in self.chips] != names:
            for c in self.chips:
                c.deleteLater()
            self.chips = []
            for i, n in enumerate(names):
                c = CityChip(i, n, parent=self)
                c.clicked.connect(lambda i=i: self.select(i))
                c.right_clicked.connect(lambda i=i: self._menu(i))
                self.chips.append(c)
        for c, d in zip(self.chips, data):
            c.default = c.idx == 0
            c.set_info(f"{round(d['temp'])}°" if d.get("temp") is not None else "--°", weather_glyph(d.get("icon")))
        self.sel = min(self.sel, max(0, len(data) - 1))
        self.select(self.sel)
        self._place_layout()

    def select(self, i: int):
        self.sel = i
        for c in self.chips:
            c.selected = c.idx == i
            c.update()
        if not self.data:
            return
        self._show(self.data[i])

    def _show(self, d: dict):
        from ...services.weather import weather_glyph
        if d.get("temp") is None:
            self.err.setText(d.get("error") or "暂无数据")
            self.err.show()
            self.body.hide()
            return
        self.err.hide()
        self.body.hide()  # # WEATHER_GHOST: 旧详情布局已废弃，show 会变成游离顶层窗口
        self.msg.setText(d.get("error") or "")
        self.icon.set_glyph(weather_glyph(d.get("icon")))
        self.temp.setText(f"{round(d.get('temp', 0))}°")
        self.desc.setText(d.get("desc", ""))
        lo, hi = d.get("temp_min"), d.get("temp_max")
        rng = f"   最低 {round(lo)}° 最高 {round(hi)}°" if lo is not None and hi is not None else ""
        self.city.setText(f"{d.get('name', '')}{rng}")
        tz = d.get("tz_offset", 0)
        vis = d.get("visibility")
        self.facts.set_items([
            ("体感", f"{round(d.get('feels_like', 0))}°"),
            ("湿度", f"{d.get('humidity', '--')}%"),
            ("风", f"{_wind_dir(d.get('wind_deg'))} {d.get('wind', '--')}m/s"),
            ("气压", f"{d.get('pressure', '--')}hPa"),
            ("能见度", f"{vis / 1000:.0f}km" if vis else "--"),
            ("云量", f"{d.get('clouds', '--')}%"),
            ("日出", _fmt_clock(d.get("sunrise"), tz)),
            ("日落", _fmt_clock(d.get("sunset"), tz)),
        ])
        self.hourly.tz = tz
        self.hourly.set_items(d.get("hourly") or [])
        self.daily.set_items(d.get("daily") or [])
        # WEATHER_CARDS_3x7: 同步三张卡片
        for c in getattr(self, "cards", {}).values():
            c.set_payload(d)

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
        cols_cells = max(1, (w - 2 * ox) // st)
        return max(1, (cols_cells + BIG_GAP_CELLS) // BIG_PITCH_CELLS), ox

    def _place_layout(self):
        """WEATHER_GRID: 天气页左侧纵向城市胶囊列 + 右侧三张 10×10 大卡片，全部对齐网格。"""
        st = self._grid_step()
        pitch = BIG_PITCH_CELLS * st
        cols, ox = self._bounds_cols(st)
        btn = st * 3
        ipx = max(12, round(st * 0.8))
        if self.refresh_btn.width() != btn or self.refresh_btn.height() != btn:
            self.refresh_btn.setFixedSize(btn, btn)
        self.refresh_btn.icon_px = ipx
        cw = st * 12
        gap = st
        lw = st * 6
        # 左侧纵向城市列：每枚胶囊 6×2 格，间距 1 格；添加按钮与输入框沿用同一单位
        chip_pitch = st * 2 + gap
        for i, c in enumerate(self.chips):
            c.setFixedSize(lw, st * 2)
            c.move(ox, i * chip_pitch)
            c.show()
            c.raise_()
        add_y = len(self.chips) * chip_pitch
        self.add_btn.setFixedSize(lw, st * 2)
        self.add_btn.move(ox, add_y)
        self.add_btn.raise_()
        self.add_edit.setFixedSize(lw, st * 2)
        self.add_edit.set_radius(st)
        self.add_edit.move(ox, add_y)
        self.add_edit.raise_()
        # WEATHER_ONE_ROW: 左侧城市列 + 三张 12×12 卡片统一一行；右侧空间不足 1 格间距时卡片紧贴排列
        x0 = ox + lw + gap
        fit_gap = gap if (x0 + 3 * cw + 2 * gap) <= self.width() - gap else 0
        for i, key in enumerate(("now", "hours", "week")):
            c = self.cards[key]
            c.setFixedSize(cw, cw)
            c.move(x0 + i * (cw + fit_gap), 0)
        cards_bottom = cw
        # 刷新按钮固定在右上角；状态文字在刷新按钮下方（对齐网格）
        ref_x = ox + (cols - 1) * pitch
        self.refresh_btn.move(ref_x, 0)
        self.refresh_btn.raise_()
        self.msg.setFixedHeight(st)
        self.msg.setGeometry(ref_x, btn + st, st * 5, st)
        # WEATHER_FIT: 页面高度取左侧城市列与右侧卡片底边的较大值
        content_bottom = max(cards_bottom, add_y + st * 2)
        err_y = content_bottom + st
        self.err.setGeometry(ox, err_y, max(st, (cols * BIG_PITCH_CELLS - 1) * st), st * 2)
        if self.err.isVisible():
            content_bottom = max(content_bottom, err_y + st * 2)
        self.set_height(content_bottom)

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    def _snap_grid(self):
        self._place_layout()

    def on_show(self):
        super().on_show()
        self._place_layout()
    def _menu(self, i: int):
        from .system import styled_menu
        m = styled_menu(self)
        if i > 0:
            m.addAction("设为默认").triggered.connect(lambda: self._default(i))
        a = m.addAction("删除该城市")
        a.setEnabled(len(self.data) > 1)
        a.triggered.connect(lambda: self._remove(i))
        if self.island:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _default(self, i):
        self.sel = 0
        self.ctx.weather.make_default(i)

    def _remove(self, i):
        if self.sel >= i and self.sel > 0:
            self.sel -= 1
        self.ctx.weather.remove_city(i)

    def _start_add(self):
        self.add_btn.hide()
        self.add_edit.clear()
        self.add_edit.show()
        self._place_layout()
        self.want_focus()
        self.add_edit.setFocus()
        # 点到输入框以外的任何地方就取消（灵动岛内外都算）
        import ctypes
        u32 = ctypes.WinDLL("user32")
        st = {"armed": False}
        if getattr(self, "_add_watch", None) is None:
            self._add_watch = QtCore.QTimer(self, interval=25)

        def tick():
            if not self.add_edit.isVisible():
                self._add_watch.stop()
                return
            down = any(u32.GetAsyncKeyState(k) & 0x8000 for k in (0x01, 0x02))
            if not st["armed"]:
                st["armed"] = not down
                return
            if down:
                r = QtCore.QRect(self.add_edit.mapToGlobal(QtCore.QPoint(0, 0)), self.add_edit.size())
                if not r.contains(QtGui.QCursor.pos()):
                    self._end_add()
        try:
            self._add_watch.timeout.disconnect()
        except (RuntimeError, TypeError):
            pass
        self._add_watch.timeout.connect(tick)
        self._add_watch.start()

    def _end_add(self):
        self.add_edit.hide()
        self.add_btn.show()
        self._place_layout()
        if getattr(self, "_add_watch", None) is not None:
            self._add_watch.stop()
        if self.island is not None:
            self.island.release_focus()

    def _do_add(self):
        q = self.add_edit.text().strip()
        if q:
            self.msg.setText(f"正在查找 {q}…")
            self.ctx.weather.add_city(q)
        self._end_add()

    def _added(self, ok: bool, text: str):
        self.msg.setText(text)
        if ok:
            self.sel = len(self.data)       # 新城市在末尾，刷新后选中它
        QtCore.QTimer.singleShot(4000, lambda: self.msg.setText(""))

    def eventFilter(self, obj, ev):
        if obj is self.add_edit and ev.type() == QtCore.QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self._end_add()
            return True
        if obj is self.add_edit and ev.type() == QtCore.QEvent.Type.FocusOut and not self.add_edit.text().strip():
            self._end_add()
        return False

    def on_show(self):
        super().on_show()
        if self.data:
            self.select(self.sel)


class Facts(QtWidgets.QWidget, Themed):
    """详情网格：两行四列的小标签。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[tuple[str, str]] = []
        self.setFixedHeight(44)
        self._hook_theme()

    def set_items(self, items):
        self.items = items
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        cols = 4
        cw = self.width() / cols
        rh = self.height() / 2
        for i, (k, v) in enumerate(self.items[:8]):
            x, y = (i % cols) * cw, (i // cols) * rh
            p.setFont(ui_font(11))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(x, y, 44, rh), Qt.AlignmentFlag.AlignVCenter, k)
            p.setFont(ui_font(12, W.Medium, num=True))
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(x + 44, y, cw - 46, rh), Qt.AlignmentFlag.AlignVCenter, v)


_ = (cfg, clamp)
