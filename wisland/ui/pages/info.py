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
                       Sparkline, Themed, frosted_card, glass_surface, hbox, painter, vbox)
from .base import Page

Qt = QtCore.Qt
MARKETS = [("a", "A股"), ("hk", "港股"), ("us", "美股")]


def _pct_color(pct):
    if pct is None or abs(pct) < 1e-9:
        return theme.text2()
    return theme.up() if pct > 0 else theme.down()


class StockList(QtWidgets.QWidget, Themed):
    picked = QtCore.Signal(dict)
    menu_requested = QtCore.Signal(dict)
    ROW = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict] = []
        self.sel = None
        self.hover = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hook_theme()

    def set_rows(self, rows):
        self.rows = rows
        self.setFixedHeight(max(40, len(rows) * self.ROW))
        self.update()

    def mouseMoveEvent(self, e):
        i = int(e.position().y() // self.ROW)
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        i = int(e.position().y() // self.ROW)
        if e.button() == Qt.MouseButton.RightButton:
            if 0 <= i < len(self.rows):
                self.menu_requested.emit(self.rows[i])
            return
        if 0 <= i < len(self.rows):
            self.sel = self.rows[i].get("code")
            self.picked.emit(self.rows[i])
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        if not self.rows:
            p.setFont(ui_font(12))
            p.setPen(theme.text3())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "自选为空，点右上角 + 添加")
            return
        w = self.width()
        for i, s in enumerate(self.rows):
            y = i * self.ROW
            r = QtCore.QRectF(0, y + 1, w, self.ROW - 2)
            if i == self.hover or s.get("code") == self.sel:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.hover() if i == self.hover else theme.card(0.8))
                p.drawRoundedRect(r, 12, 12)
            p.setFont(ui_font(13, W.Medium))
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(12, y, 150, self.ROW), Qt.AlignmentFlag.AlignVCenter, s.get("name") or s.get("code"))
            p.setFont(ui_font(10.5, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(150, y, 120, self.ROW), Qt.AlignmentFlag.AlignVCenter, s.get("code", ""))
            price, pct = s.get("price"), s.get("pct")
            p.setFont(ui_font(13.5, W.DemiBold, num=True))
            p.setPen(theme.text())
            p.drawText(QtCore.QRectF(w - 210, y, 110, self.ROW), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       "--" if price is None else (f"{price:.3f}" if price < 10 else f"{price:.2f}"))
            # 涨跌幅胶囊
            pr = QtCore.QRectF(w - 88, y + 7, 78, self.ROW - 14)
            col = _pct_color(pct)
            bg = QtGui.QColor(col)
            bg.setAlpha(46)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(pr, pr.height() / 2, pr.height() / 2)
            p.setPen(col)
            p.setFont(ui_font(12.5, W.DemiBold, num=True))
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, "--" if pct is None else f"{pct:+.2f}%")


class MarketCard(Hoverable):
    """市场总览卡：7×7 格（140×140 @ step20），液态玻璃底。"""

    def __init__(self, key: str, name: str, parent=None):
        super().__init__(parent)
        self.key, self.name = key, name
        self.active = False
        self.count = 0
        self.avg = None
        self.up = 0
        self.down = 0

    def set_summary(self, rows):
        self.count = len(rows)
        pcts = [r.get("pct") for r in rows if r.get("pct") is not None]
        self.avg = (sum(pcts) / len(pcts)) if pcts else None
        self.up = sum(1 for p in pcts if p > 0)
        self.down = sum(1 for p in pcts if p < 0)
        self.update()

    def set_active(self, on: bool):
        if self.active != on:
            self.active = on
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_card(p, r, 56.0, boost=0.18 * self._hover.x + (0.08 if self.active else 0.0))
        # STOCK_CARDS_3x7: 顶行市场名 + 家数
        p.setFont(ui_font(12.5, W.DemiBold))
        p.setPen(theme.text() if self.active else theme.text(0.86))
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 14, r.width() - 32, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.name)
        p.setFont(ui_font(10.5))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 14, r.width() - 32, 18),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{self.count}只")
        # 平均涨跌
        p.setFont(ui_font(25, W.Bold, num=True))
        p.setPen(_pct_color(self.avg))
        p.drawText(QtCore.QRectF(r.x(), r.y() + 40, r.width(), 34), Qt.AlignmentFlag.AlignCenter,
                   "--" if self.avg is None else f"{self.avg:+.2f}%")
        # 涨跌家数
        p.setFont(ui_font(10.5))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x(), r.y() + 80, r.width(), 16), Qt.AlignmentFlag.AlignCenter,
                   f"涨 {self.up} · 跌 {self.down}")
        # 底部涨跌条
        bw = max(0.0, r.width() - 32.0)
        bx, by = r.x() + 16.0, r.y() + r.height() - 26.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.hover())
        p.drawRoundedRect(QtCore.QRectF(bx, by, bw, 4.0), 2.0, 2.0)
        tot = max(1, self.up + self.down)
        fw = bw * (self.up / tot) if self.up else 0.0
        if fw > 0.5:
            p.setBrush(theme.up())
            p.drawRoundedRect(QtCore.QRectF(bx, by, fw, 4.0), 2.0, 2.0)


class StocksPage(Page):
    key, glyph, title, height = "stock", G.STOCK, "股票", 440
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        self.data: dict = {}
        self.market = "a"
        self.seg = Segmented([n for _, n in MARKETS])
        self.seg.setFixedWidth(180)
        self.seg.changed.connect(self._market)
        self.status = Label("", 11.5, level=3, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.add_btn = IconButton(G.ADD, 28, 12, "添加自选（代码 / 名称 / 拼音）")
        self.add_btn.clicked.connect(self._start_add)
        self.add_edit = LineEdit("代码 / 名称 / 拼音，回车搜索")
        self.add_edit.setFixedWidth(220)
        self.add_edit.setFixedHeight(30)
        self.add_edit.hide()
        self.add_edit.focus_wanted.connect(self.want_focus)
        self.add_edit.returnPressed.connect(self._do_search)
        self.add_edit.installEventFilter(self)
        # 分时卡片
        self.detail = Card(radius=48)
        self.d_name = Label("", 13, W.DemiBold)
        self.d_price = Label("", 13, W.DemiBold, num=True, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.spark = Sparkline()
        self.spark.setFixedHeight(56)
        self.detail.setLayout(vbox(hbox(self.d_name, self.d_price), self.spark, spacing=2, margins=(12, 8, 12, 8)))
        self.detail.hide()
        self.list = StockList()
        self.list.picked.connect(self._pick)
        self.list.menu_requested.connect(self._row_menu)
        sc = ScrollArea()
        self.sc = sc  # CONTENT_FIT_SCROLL: 列表高度随行数伸缩
        lay = QtWidgets.QVBoxLayout(sc.inner)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.addWidget(self.list)
        lay.addStretch(1)
        self.err = Label("", 12, level=2, align=Qt.AlignmentFlag.AlignCenter)
        self.err.hide()
        # STOCK_CARDS_3x7: 三张市场卡片取代原分段控件
        self.cards = {k: MarketCard(k, n) for k, n in MARKETS}
        for k, c in self.cards.items():
            c.clicked.connect(lambda k=k: self._select(k))
        _cl = [self.cards[k] for k, _ in MARKETS]
        self.cards_row = hbox(_cl[0], self._grid_step(), _cl[1], self._grid_step(), _cl[2], None, spacing=0)
        self.seg.hide()
        self.seg.setParent(self)  # STRAY_TOPLEVEL: 已被三张市场卡片取代，挂回页面避免成为无主顶层窗口
        # CONTENT_FIT_SCROLL: 滚动区不再拉伸占满，页面高度由内容决定
        self.setLayout(vbox(self.cards_row,
                            hbox(None, self.add_edit, self.status, self.add_btn, spacing=6),
                            self.detail, self.err, self.sc, None, spacing=8))
        self._fit_list()

    def _market(self, i):
        self.market = MARKETS[i][0]
        self.detail.hide()
        self.list.sel = None
        self._render()
        self.schedule_fit()
    def _select(self, key: str):
        i = [k for k, _ in MARKETS].index(key)
        self.seg.set_index(i)
        self._market(i)

    def _grid_step(self):
        return max(4, min(64, int(cfg.get("dev.grid_step", 20))))

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._snap_grid)

    def _snap_grid(self):
        """三张市场卡片：7×7 格、间距 1 格、左 1 格 / 上 4 格。"""
        step = self._grid_step()
        w, h = step * 7, step * 7
        for c in self.cards.values():
            if c.width() != w or c.height() != h:
                c.setFixedSize(w, h)
        self.cards_row.setSpacing(0)
        target = getattr(self, "island", None)
        target = target.content if target is not None else self.window()
        if target is None:
            return
        # STOCK_CARDS_SNAP2: 用页面在 content 里的偏移直接算边距，保证卡片左上恰好 (1 格, 4 格)
        QtWidgets.QApplication.processEvents()
        po = self.mapTo(target, QtCore.QPoint(0, 0))
        want_x = max(0, step - po.x())
        want_y = max(0, step * 4 - po.y())
        lay = self.layout()
        m = lay.contentsMargins()
        lay.setContentsMargins(want_x, want_y, m.right(), m.bottom())
        QtWidgets.QApplication.processEvents()

    def _fit_list(self):
        """CONTENT_FIT_SCROLL: 列表区高度按行数计算（上限约 8 行，超出在列表内滚动）。"""
        step = self._grid_step()
        rows_h = max(40, len(self.list.rows) * StockList.ROW)
        cap = step * 14
        h = min(rows_h, cap)
        if self.sc.height() != h:
            self.sc.setFixedHeight(h)

    def _pick(self, s):
        self.d_name.setText(s.get("name") or s.get("code"))
        pct = s.get("pct")
        self.d_price.setText(f"{s.get('price') or '--'}   {pct:+.2f}%" if pct is not None else "--")
        self.d_price.set_color(_pct_color(pct))
        self.detail.show()
        self.schedule_fit()
        code = s.get("code")
        prev = s.get("prev_close")
        self.ctx.stocks.minute(code, lambda pts, prev=prev: self._minute(code, pts, prev))

    # ---------- 添加 / 删除自选 ----------
    def _start_add(self):
        self.add_btn.hide()
        self.status.hide()
        self.add_edit.clear()
        self.add_edit.show()
        self.want_focus()
        self.add_edit.setFocus()
        self.schedule_fit()

    def _end_add(self):
        self.add_edit.hide()
        self.add_btn.show()
        self.status.show()
        self.schedule_fit()
        if self.island is not None:
            self.island.release_focus()

    def _do_search(self):
        q = self.add_edit.text().strip()
        if not q:
            self._end_add()
            return
        self.ctx.stocks.search(q, self._results)

    def _results(self, items):
        from .system import styled_menu
        self._end_add()
        m = styled_menu(self)
        if not items:
            m.addAction("没有找到匹配的股票").setEnabled(False)
        for it in items[:10]:
            a = m.addAction(f"{it['name']}    {it['code']}")
            a.triggered.connect(lambda _=False, c=it["code"]: self._add(c))
        if self.island:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def _add(self, code):
        from ...services.stocks import market_of
        self.ctx.stocks.add(code)
        i = [k for k, _ in MARKETS].index(market_of(code))
        self.seg.set_index(i)
        self._market(i)

    def _row_menu(self, row):
        from .system import styled_menu
        m = styled_menu(self)
        m.addAction(f"从自选删除 {row.get('name') or row.get('code')}").triggered.connect(
            lambda: self.ctx.stocks.remove(row.get("code", "")))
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
        return False

    def _minute(self, code, pts, prev):
        if self.list.sel != code:
            return
        col = _pct_color((pts[-1] - prev) if pts and prev else 0)
        self.spark.color = col
        self.spark.set_values(pts, baseline=prev)

    def set_data(self, d: dict):
        self.data = d
        if self.active:
            self._render()

    def _render(self):
        d = self.data or {}
        rows = (d.get("markets") or {}).get(self.market) or []
        st = (d.get("status") or {}).get(self.market, "")
        t = d.get("time")
        ts = dt.datetime.fromtimestamp(t).strftime("%H:%M:%S") if isinstance(t, (int, float)) else (t or "")
        self.status.setText(f"{st}  {ts}".strip())
        if not d.get("ok") and d.get("error"):
            self.err.setText(d["error"])
            self.err.show()
        else:
            self.err.hide()
        self.list.set_rows(rows)
        self._fit_list()
        self.schedule_fit()
        # STOCK_CARDS_3x7: 同步三张卡片摘要
        markets = d.get("markets") or {}
        for k, c in getattr(self, "cards", {}).items():
            c.set_summary(markets.get(k) or [])
            c.set_active(k == self.market)

    def on_show(self):
        super().on_show()
        self._render()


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
        f.setFamilies([self.glyph[1], "Segoe Fluent Icons", "Segoe UI Symbol"])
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
            f.setFamilies([fam, "Segoe Fluent Icons", "Segoe UI Symbol"])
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
            f.setFamilies([fam, "Segoe Fluent Icons", "Segoe UI Symbol"])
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
    """城市胶囊：名称 + 当前温度；选中时半透明白底；WEATHER_CHIP_H2: 高度 2 格（默认 40px）。"""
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
        self.setFixedSize(st * 7, st * 2)   # 横向胶囊：宽 7 格 × 高 2 格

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
        f.setFamilies([self.glyph[1], "Segoe Fluent Icons", "Segoe UI Symbol"])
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
        x = r.x() + 30
        name_w = max(20, int(r.right() - x - fm_t.horizontalAdvance(temp) - 12))
        name = fm.elidedText(self.name, Qt.TextElideMode.ElideRight, name_w)
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()), Qt.AlignmentFlag.AlignVCenter, name)
        x += fm.horizontalAdvance(name) + 6
        p.setFont(tf)
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(x, r.y(), 60, r.height()), Qt.AlignmentFlag.AlignVCenter, temp)
        if self.default:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.on_color())
            p.drawEllipse(QtCore.QPointF(r.right() - 6, r.y() + 6), 2.5, 2.5)


def _fmt_clock(ts, tz_off):
    if not ts:
        return "--"
    return dt.datetime.fromtimestamp(int(ts) + int(tz_off or 0), dt.timezone.utc).strftime("%H:%M")


def _wind_dir(deg):
    if deg is None:
        return ""
    return ["北", "东北", "东", "东南", "南", "西南", "西", "西北"][int(((deg + 22.5) % 360) // 45)] + "风"


class WeatherCard(Hoverable):
    """天气卡：7×7 格（140×140 @ step20）。kind = now / hours / week。"""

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
        frosted_card(p, r, 56.0, boost=0.12 * self._hover.x)
        d = self.d
        if not d:
            p.setFont(ui_font(11.5))
            p.setPen(theme.text3())
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "暂无")
            return
        title = {"now": "当前", "hours": "逐时", "week": "未来几天"}.get(self.kind, "")
        p.setFont(ui_font(11))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 12, r.width() - 32, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if self.kind == "now":
            self._paint_now(p, r, d, weather_glyph)
        elif self.kind == "hours":
            self._paint_hours(p, r, d)
        else:
            self._paint_week(p, r, d)

    def _paint_now(self, p, r, d, glyph_of):
        # # WEATHER_GHOST: weather_glyph 返回 (字符, 字体族)，必须拆开用，否则每帧抛 TypeError、卡片永远画不出来
        _g, _fam = glyph_of(d.get("icon"))
        _gf = QtGui.QFont(str(_fam or ""))
        _gf.setPixelSize(22)
        p.setFont(_gf)
        p.setPen(theme.text(0.92))
        p.drawText(QtCore.QRectF(r.x() + 14, r.y() + 28, 30, 30), Qt.AlignmentFlag.AlignCenter, str(_g))
        p.setFont(ui_font(34, W.Light, num=True))
        p.setPen(theme.text())
        t = d.get("temp")
        p.drawText(QtCore.QRectF(r.x() + 46, r.y() + 26, r.width() - 60, 44),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "--°" if t is None else f"{round(t)}°")
        p.setFont(ui_font(11.5))
        p.setPen(theme.text2())
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 74, r.width() - 32, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, d.get("desc", ""))
        lo, hi = d.get("temp_min"), d.get("temp_max")
        rng = ""
        if lo is not None and hi is not None:
            rng = f"{round(lo)}° / {round(hi)}°"
        p.setFont(ui_font(11, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 96, r.width() - 32, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, rng)
        p.setFont(ui_font(10.5))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 16, r.y() + r.height() - 26, r.width() - 32, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, d.get("name", ""))

    def _paint_hours(self, p, r, d):
        items = (d.get("hourly") or [])[:8]
        if not items:
            return
        temps = [i.get("temp") for i in items if i.get("temp") is not None]
        if not temps:
            return
        lo, hi = min(temps), max(temps)
        span = max(1.0, hi - lo)
        x0, x1 = r.x() + 18.0, r.right() - 18.0
        y0, y1 = r.y() + 42.0, r.y() + r.height() - 34.0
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
            pen = QtGui.QPen(theme.text(0.55), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            path = QtGui.QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.85))
            p.drawEllipse(pts[-1], 2.6, 2.6)
        p.setFont(ui_font(12, W.DemiBold, num=True))
        p.setPen(theme.text())
        p.drawText(QtCore.QRectF(x0 - 4, r.y() + 30, 60, 16), Qt.AlignmentFlag.AlignLeft, f"{round(hi)}°")
        p.setFont(ui_font(11, num=True))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(x0 - 4, r.y() + r.height() - 30, 60, 14), Qt.AlignmentFlag.AlignLeft, f"{round(lo)}°")

# WEEK_FIX: 用 date 键生成今天/周X 标签
    def _paint_week(self, p, r, d):
        import datetime as _dt
        items = (d.get("daily") or [])[:5]
        if not items:
            p.setFont(ui_font(11))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 16, r.y() + 44, r.width() - 32, 20),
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
        top = r.y() + 32.0
        rowh = max(14.0, (r.height() - 32.0 - 10.0) / max(1, len(rows)))
        bx0, bx1 = r.x() + 66.0, r.right() - 40.0
        for i, (_lab, _mn, _mx) in enumerate(rows):
            y = top + i * rowh
            p.setFont(ui_font(10.5))
            p.setPen(theme.text2() if i == 0 else theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 12, y, 34, rowh),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, _lab)
            p.setFont(ui_font(10.5, num=True))
            p.setPen(theme.text3())
            p.drawText(QtCore.QRectF(r.x() + 42, y, 24, rowh),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "--" if _mn is None else f"{round(_mn)}°")
            _a = bx0 + (bx1 - bx0) * ((lo if _mn is None else _mn) - lo) / span
            _b = bx0 + (bx1 - bx0) * ((lo if _mx is None else _mx) - lo) / span
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.14))
            p.drawRoundedRect(QtCore.QRectF(bx0, y + rowh / 2 - 2.0, bx1 - bx0, 4.0), 2.0, 2.0)
            p.setBrush(theme.text(0.72))
            p.drawRoundedRect(QtCore.QRectF(_a, y + rowh / 2 - 2.0,
                                           max(3.0, _b - _a), 4.0), 2.0, 2.0)
            p.setFont(ui_font(10.5, W.DemiBold, num=True))
            p.setPen(theme.text(0.9))
            p.drawText(QtCore.QRectF(r.right() - 38, y, 26, rowh),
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
        # WEATHER_ADD_2x2: 本页“添加城市”按钮单独设为 2×2 格（默认 40×40）
        self.add_btn = IconButton(G.ADD, _st * 2, max(12, round(_st * 0.75)), "添加城市", parent=self)
        self.add_btn.GROW = 0.0  # WEATHER_ADD_NO_GROW: 悬停交互只提亮，不放大按钮
        self.add_btn.clicked.connect(self._start_add)
        self.add_edit = LineEdit("城市名", parent=self)
        self.add_edit.hide()
        self.add_edit.focus_wanted.connect(self.want_focus)
        self.add_edit.returnPressed.connect(self._do_add)
        self.add_edit.installEventFilter(self)
        self.refresh_btn = IconButton(G.REFRESH, _btn, _ipx, "刷新", parent=self)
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
        """WEATHER_GRID: 天气页全部内容对齐网格并按大对齐单位（3×3 格 + 间隔 1 格）定位。"""
        st = self._grid_step()
        pitch = BIG_PITCH_CELLS * st
        cols, ox = self._bounds_cols(st)
        btn = st * 3
        ipx = max(12, round(st * 0.8))
        # WEATHER_ADD_2x2: 添加城市 2×2 格正圆按钮；刷新按钮保持 3×3 格
        add_btn = st * 2
        if self.add_btn.width() != add_btn or self.add_btn.height() != add_btn:
            self.add_btn.setFixedSize(add_btn, add_btn)
        self.add_btn.icon_px = max(12, round(st * 0.75))
        if self.refresh_btn.width() != btn or self.refresh_btn.height() != btn:
            self.refresh_btn.setFixedSize(btn, btn)
        self.refresh_btn.icon_px = ipx
        # 城市胶囊：宽 7 格 × 高 2 格（2 个大单位宽），行内放不下自动换行；最右列留给刷新按钮
        col, row = 0, 0
        for c in self.chips:
            c.setFixedSize(st * 7, st * 2)
            if col + 2 > cols - 1:
                col, row = 0, row + 1
            c.move(ox + col * pitch, row * pitch)
            c.show()
            c.raise_()
            col += 2
        # 添加按钮紧跟最后一枚城市胶囊
        if col + 1 > cols or (row == 0 and col >= cols - 1):
            col, row = 0, row + 1
        add_col, add_row = col, row
        self.add_btn.move(ox + add_col * pitch, add_row * pitch)
        self.add_btn.raise_()
        self.add_edit.setFixedSize(st * 7, st * 2)
        self.add_edit.set_radius(st)
        self.add_edit.move(ox + add_col * pitch, add_row * pitch)
        self.add_edit.raise_()
        # 刷新按钮固定在最右大单位列第一行（3×3 正圆按钮）
        ref_col = cols - 1
        self.refresh_btn.move(ox + ref_col * pitch, 0)
        self.refresh_btn.raise_()
        # 状态文字放在添加按钮与刷新按钮之间的空位（对齐网格）
        self.msg.setFixedHeight(st)
        if add_row == 0 and add_col + 1 < ref_col:
            x = ox + (add_col + 1) * pitch
            right = ox + ref_col * pitch - st
            self.msg.setGeometry(x, st, max(st, right - x), st)
        else:
            self.msg.setGeometry(ox, st, max(st * 4, (ref_col - 1) * pitch - st), st)
        # 三张 7×7 天气卡片：大单位 (0/2/4, header_rows)，整体上移 1 格（WEATHER_CARDS_UP1）
        header_rows = max(1, row + 1)
        cards_y = header_rows * pitch - st
        cw = st * 7
        for i, key in enumerate(("now", "hours", "week")):
            c = self.cards[key]
            c.setFixedSize(cw, cw)
            c.move(ox + i * 2 * pitch, cards_y)
        err_y = cards_y + cw + st
        self.err.setGeometry(ox, err_y, max(st, (cols * BIG_PITCH_CELLS - 1) * st), st * 2)
        # WEATHER_FIT: 页面高度严格贴到内容底边（卡片上移后同步缩短 1 格）
        content_bottom = cards_y + cw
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
