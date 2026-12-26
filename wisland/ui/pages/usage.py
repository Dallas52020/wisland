"""账户用量页。每个数据源独立刷新，网络查询均在后台运行。"""
from __future__ import annotations

import re
import time

import httpx
from PySide6 import QtCore, QtGui, QtWidgets

from ...bridge import HARNESS_BASE_URL
from ...core.bg import run_bg
from ...core.config import cfg
from ...services.usage import codex_limits, latest_session_tokens, token_totals
from ..containers import BIG_GAP_CELLS, BIG_PITCH_CELLS
from ..theme import G, W, icon_font, theme, ui_font
from ..widgets import Hoverable, IconButton, Label, frosted_big_card, painter
from .base import Page

Qt = QtCore.Qt
PROVIDERS = [("deepseek", "DeepSeek", "用量"), ("codex", "Codex", "额度")]
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?%)")


class UsageChip(Hoverable):
    """用量数据源胶囊：宽 6 格 × 高 2 格（与天气 / 股票左侧胶囊同单位）。"""
    def __init__(self, cid: str, name: str, tag: str, parent=None):
        super().__init__(parent)
        self.cid, self.name, self.tag = cid, name, tag
        self.selected = False
        st = self._step()
        self.setFixedSize(st * 6, st * 2)

    @staticmethod
    def _step() -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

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
        tf = ui_font(11, W.Medium)
        fm_t = QtGui.QFontMetrics(tf)
        tw = fm_t.horizontalAdvance(self.tag)
        nf = ui_font(12, W.DemiBold)
        fm = QtGui.QFontMetrics(nf)
        x = r.x() + 9
        right = r.right() - 8
        name_w = max(10, int(right - tw - 4 - x))
        p.setFont(nf)
        p.setPen(theme.pill_text() if self.selected else theme.text(0.88))
        p.drawText(QtCore.QRectF(x, r.y(), name_w, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(self.name, Qt.TextElideMode.ElideRight, name_w))
        p.setFont(tf)
        p.setPen(theme.text3() if not self.selected else theme.pill_text(0.7))
        p.drawText(QtCore.QRectF(right - tw, r.y(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.tag)


class UsageCard(Hoverable):
    """用量大卡：12×12 格（240×240 @ step20），与天气 / 股票大卡片同材质与尺寸。"""
    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.provider = ""
        self.big = "—"
        self.unit = ""
        self.subs: list[str] = []

    def set_data(self, provider: str, big: str, unit: str = "", subs: list[str] | None = None):
        self.provider = provider
        self.big = big or "—"
        self.unit = unit or ""
        self.subs = [s for s in (subs or []) if s]
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        frosted_big_card(p, r, boost=0.12 * self._hover.x)
        k = r.height() / 200.0
        title = {"tokens": "Token 用量", "balance": "账户余额",
                 "session": "本次会话", "limits": "Codex 额度"}.get(self.kind, "")
        p.setFont(ui_font(13 * k))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        p.setFont(ui_font(11.5 * k, W.Medium))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, r.y() + 16 * k, r.width() - 48 * k, 20 * k),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.provider)
        max_w = r.width() - 48 * k
        uf = ui_font(13 * k, W.Medium)
        unit_w = (QtGui.QFontMetrics(uf).horizontalAdvance(self.unit) + 8 * k) if self.unit else 0.0
        size = 32 * k
        big_font = ui_font(size, W.Light, num=True)
        while size > 14 * k:
            big_font = ui_font(size, W.Light, num=True)
            if QtGui.QFontMetrics(big_font).horizontalAdvance(self.big) <= max(max_w - unit_w, 20 * k):
                break
            size -= 1
        p.setFont(big_font)
        fm = QtGui.QFontMetrics(big_font)
        big_txt = fm.elidedText(self.big, Qt.TextElideMode.ElideRight, int(max_w))
        bw = fm.horizontalAdvance(big_txt)
        big_y = r.y() + 66 * k
        big_h = 52 * k
        p.setPen(theme.text() if self.big != "—" else theme.text3())
        p.drawText(QtCore.QRectF(r.x() + 24 * k, big_y, max_w, big_h),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, big_txt)
        if self.unit:
            p.setFont(uf)
            p.setPen(theme.text2())
            p.drawText(QtCore.QRectF(r.x() + 24 * k + bw + 8 * k, big_y, max(1.0, max_w - bw - 8 * k), big_h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.unit)
        if self.subs:
            sf = ui_font(12.5 * k)
            fm_s = QtGui.QFontMetrics(sf)
            p.setFont(sf)
            line_h = 24 * k
            y0 = r.y() + 126 * k
            for i, line in enumerate(self.subs[:3]):
                p.setPen(theme.text2() if i == 0 else theme.text3())
                p.drawText(QtCore.QRectF(r.x() + 24 * k, y0 + i * line_h, max_w, line_h),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           fm_s.elidedText(line, Qt.TextElideMode.ElideRight, int(max_w)))


class UsagePage(Page):
    key, glyph, title, height = "usage", G.PULSE, "用量", 240
    auto_fit = True

    def __init__(self, ctx):
        super().__init__(ctx)
        self.pending = 0
        self.updated = 0.0
        self.provider = "deepseek"
        self.raw = {"tokens": "读取中…", "balance": "读取中…", "session": "读取中…", "limits": "读取中…"}
        _st = self._step()
        self.chips: list[UsageChip] = []
        for cid, name, tag in PROVIDERS:
            c = UsageChip(cid, name, tag, self)
            c.clicked.connect(lambda cid=cid: self.select(cid))
            c.selected = (cid == self.provider)
            self.chips.append(c)
        self.refresh_btn = IconButton(G.REFRESH, _st * 3, max(12, round(_st * 0.8)), "刷新", parent=self)
        self.refresh_btn.GROW = 0.0
        self.refresh_btn.clicked.connect(self.refresh)
        self.status = Label("", 11, level=3, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                            parent=self)
        self.cards = {"primary": UsageCard("tokens", self), "secondary": UsageCard("balance", self)}
        self._place_layout()
        self._apply()
        theme.changed.connect(self._style)
        self._style()

    def _step(self) -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:  # noqa: BLE001
            return 20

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
        """USAGE_GRID: 左侧纵向数据源胶囊列 + 右侧两张 12×12 大卡片，全部对齐网格。"""
        st = self._step()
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
        for i, c in enumerate(self.chips):
            c.setFixedSize(lw, st * 2)
            c.move(ox, i * (st * 2 + gap))
            c.show()
            c.raise_()
        x0 = ox + lw + gap
        fit_gap = gap if (x0 + 2 * cw + gap) <= self.width() - gap else 0
        for i, key in enumerate(("primary", "secondary")):
            c = self.cards[key]
            c.setFixedSize(cw, cw)
            c.move(x0 + i * (cw + fit_gap), 0)
        ref_x = ox + (cols - 1) * pitch
        self.refresh_btn.move(ref_x, 0)
        self.refresh_btn.raise_()
        self.status.setFixedHeight(st)
        self.status.setGeometry(ref_x + btn - st * 7, btn + st, st * 7, st)
        self.set_height(cw)

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._place_layout)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_layout()

    def _style(self):
        self.status.setStyleSheet(f"background:transparent;color:{theme.qss_color(theme.text3())}")

    def select(self, cid: str):
        if cid not in {p[0] for p in PROVIDERS}:
            return
        self.provider = cid
        for c in self.chips:
            c.selected = (c.cid == cid)
            c.update()
        self._apply()

    # ---------- 数据解析 ----------
    @staticmethod
    def _parse_tokens(text: str):
        lines = [l.strip() for l in str(text).splitlines() if l.strip()]
        if not lines:
            return "—", "", ["暂无记录"]
        if "失败" in lines[0]:
            return "—", "", lines
        big = lines[0].split()[0]
        return big, "tokens", lines[1:2]

    @staticmethod
    def _parse_balance(text: str):
        t = str(text or "").strip()
        if any(w in t for w in ("不可用", "失败", "未登录", "读取中")):
            return "—", "", [t]
        if t.startswith("余额 "):
            t = t[3:].strip()
        if "（" in t:
            main, extra = t.split("（", 1)
            return main.strip() or "—", "", [extra.rstrip("）").strip()]
        return t or "—", "", ["Harness 余额"]

    @staticmethod
    def _parse_session(text: str):
        t = str(text or "").strip()
        if not t or t in ("暂无记录", "读取中…"):
            return "—", "", [t or "暂无记录"]
        big = t.split()[0]
        return big, "tokens", ["本次会话"]

    @staticmethod
    def _short_limit(line: str, keep_pct: bool = True) -> str:
        m = PERCENT_RE.search(line)
        if not m:
            return line
        left = line[:m.start()].replace("额度剩余", "").replace("额度", "").strip()
        tail = line[m.end():].strip().strip("（）")
        seg = f"{left} {m.group(1)}".strip() if keep_pct else left
        return " · ".join(p for p in (seg, tail) if p)

    def _parse_limits(self, text: str):
        lines = [l.strip() for l in str(text or "").splitlines() if l.strip()]
        if not lines:
            return "—", "", ["暂无额度信息"]
        if len(lines) == 1 and "失败" not in lines[0] and "无法" not in lines[0] and PERCENT_RE.search(lines[0]) is None:
            return "—", "", lines
        header = lines[0] if len(lines) > 1 else ""
        details = lines[1:] if len(lines) > 1 else lines
        big = "—"
        subs: list[str] = []
        if header:
            subs.append(header)
        for line in details:
            m = PERCENT_RE.search(line)
            first = bool(m and big == "—")
            if first:
                big = m.group(1)
            s = self._short_limit(line, keep_pct=not first)
            if s:
                subs.append(s)
        if big == "—":
            return "—", "", (subs or ["暂无额度信息"])[:3]
        return big, "", subs[:3]

    def _apply(self):
        if self.provider == "deepseek":
            self.cards["primary"].kind = "tokens"
            big, unit, subs = self._parse_tokens(self.raw.get("tokens", ""))
            self.cards["primary"].set_data("DeepSeek", big, unit, subs)
            self.cards["secondary"].kind = "balance"
            big, unit, subs = self._parse_balance(self.raw.get("balance", ""))
            self.cards["secondary"].set_data("DeepSeek", big, unit, subs)
        else:
            self.cards["primary"].kind = "session"
            big, unit, subs = self._parse_session(self.raw.get("session", ""))
            self.cards["primary"].set_data("Codex", big, unit, subs)
            self.cards["secondary"].kind = "limits"
            big, unit, subs = self._parse_limits(self.raw.get("limits", ""))
            self.cards["secondary"].set_data("Codex", big, unit, subs)

    def on_show(self):
        super().on_show()
        self._place_layout()
        if not self.updated or time.monotonic() - self.updated > 60:
            self.refresh()

    def refresh(self):
        if self.pending:
            return

        def tokens():
            inputs, outputs = token_totals()
            return f"{inputs + outputs:,} tokens\n入 {inputs:,} · 出 {outputs:,}"

        def session():
            count = latest_session_tokens()
            return "暂无记录" if count is None else f"{count:,} tokens"

        def balance():
            r = httpx.get(HARNESS_BASE_URL + "/whale-bridge/api/balance", timeout=8)
            r.raise_for_status()
            payload = r.json()
            if not payload.get("ok"):
                raise RuntimeError("bridge error")
            v = payload.get("value") or {}
            status = v.get("status")

            def amount(w):
                cur = w.get("currency")
                try:
                    num = float(w.get("balance", 0))
                except Exception:  # noqa: BLE001
                    num = None
                sign = "¥" if cur == "CNY" else ("$" if cur == "USD" else "")
                return f"{sign}{num:.2f}" if num is not None else f"{sign}{w.get('balance')}"

            if status == "ready":
                wallets = v.get("wallets") or []
                main = " + ".join(amount(w) for w in wallets) if wallets else "—"
                bonus_wallets = []
                for w in (v.get("bonusWallets") or []):
                    try:
                        if float(w.get("balance", 0)) > 0:
                            bonus_wallets.append(w)
                    except Exception:  # noqa: BLE001
                        pass
                extra = f"（赠送 {amount(bonus_wallets[0])}）" if bonus_wallets else ""
                return f"余额 {main}{extra}"
            if status == "signed-out":
                return "余额不可用（未登录）"
            if status == "failed":
                return "余额查询失败"
            return "余额不可用"

        jobs = {"tokens": tokens, "balance": balance, "session": session, "limits": codex_limits}
        self.pending = len(jobs)
        self.refresh_btn.setEnabled(False)
        self.status.setText("正在刷新…")
        for key, fn in jobs.items():
            run_bg(fn, on_done=lambda value, k=key: self._done(k, value),
                   on_error=lambda exc, k=key: self._error(k, exc))

    def _error(self, key, exc):
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            message = "请检查 DeepSeek API Key" if code == 401 else f"余额查询失败（HTTP {code}）"
        elif key == "limits" and isinstance(exc, RuntimeError):
            message = str(exc)
        else:
            message = {"tokens": "本地用量记录读取失败", "session": "本机会话记录读取失败",
                       "limits": "无法读取 Codex 额度，请检查 CLI 和登录状态",
                       "balance": "无法从 Harness 读取余额，请确认 Harness 已运行且已登录"}[key]
        self._done(key, message)

    def _done(self, key, value):
        text = str(value)
        self.raw[key] = text
        self.pending -= 1
        self._apply()
        if not self.pending:
            self.updated = time.monotonic()
            self.status.setText(time.strftime("%H:%M 更新"))
            self.refresh_btn.setEnabled(True)
