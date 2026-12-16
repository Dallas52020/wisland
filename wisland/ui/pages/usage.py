"""账户用量页。每个数据源独立刷新，网络查询均在后台运行。"""
from __future__ import annotations

import time

import httpx
from PySide6 import QtCore, QtWidgets

from ...bridge import HARNESS_BASE_URL
from ...core.bg import run_bg
from ...core.config import cfg
from ...services.usage import codex_limits, latest_session_tokens, token_totals
from ..theme import G, W, theme, ui_font
from ..widgets import Card, Label, PillButton, hbox, vbox
from .base import Page


class UsagePage(Page):
    key, glyph, title, height = "usage", G.PULSE, "用量", 240
    auto_fit = True  # CARD_FIT

    def __init__(self, ctx):
        super().__init__(ctx)
        self.pending = 0
        self.updated = 0.0
        _st = self._step()  # USAGE_FIX2: 先算格宽，按钮要用
        self.refresh_btn = PillButton("刷新", height=_st * 2, glass=True)
        self.refresh_btn.setFixedSize(_st * 2, _st * 2)
        self.refresh_btn.clicked.connect(self.refresh)
        self.refresh_btn.setParent(self)
        self.status = Label("", 11, level=3)
        self.fields = {}
        _st = self._step()
        # USAGE_GLASS: 用量卡片用液态玻璃 + 7x7 格
        # USAGE_FIX2: 卡片直接进页面布局（去掉 ScrollArea，避免滚动条裁掉卡片底部）
        cards = []
        for provider, keys in (("DeepSeek", ("tokens", "balance")), ("Codex", ("session", "limits"))):
            card = Card(radius=56, glass=True)
            card.setFixedSize(_st * 7, _st * 7)
            labels = []
            for key in keys:
                label = QtWidgets.QLabel("读取中…")
                label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
                label.setFont(ui_font(11))
                self.fields[key] = label
                labels.append(label)
            card.setLayout(vbox(Label(provider, 12.5, W.DemiBold), *labels, spacing=4, margins=(14, 12, 14, 12)))
            cards.append(card)
        self.cards_row = hbox(cards[0], _st, cards[1], None, spacing=0)
        self.setLayout(vbox(self.cards_row, hbox(None, self.status), None,
                            spacing=_st, margins=(0, 0, 0, 0)))

        # USAGE_FIX2_STYLE: 主题换色连接必须留在初始化里，不能放进 _snap_grid
        theme.changed.connect(self._style)
        self._style()

    def _step(self) -> int:
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:
            return 20

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self._snap_grid)

    def _snap_grid(self):
        target = getattr(getattr(self, "island", None), "content", None)
        if target is None:
            return
        step = float(self._step())
        for _ in range(6):
            QtWidgets.QApplication.processEvents()
            po = self.mapTo(target, QtCore.QPoint(0, 0))
            lay = self.layout()
            m = lay.contentsMargins()
            want_x = max(0, int(step - po.x()))
            want_y = max(0, int(step * 4 - po.y()))
            if m.left() == want_x and m.top() == want_y:
                break
            lay.setContentsMargins(want_x, want_y, m.right(), m.bottom())
        self._place_refresh_btn()
    def _place_refresh_btn(self):
        """# USAGE_FIX2_BTN2: 刷新按钮贴页面右上角，右沿距展开页右沿 1 格且按网格对齐。"""
        btn = getattr(self, "refresh_btn", None)
        if btn is None:
            return
        step = int(self._step())
        target = getattr(getattr(self, "island", None), "content", None)
        base = self.width()
        if target is not None:
            try:
                base = target.width()
            except Exception:
                base = self.width()
        cx = base - step - btn.width()
        cx = (cx // step) * step
        px = 0
        if target is not None:
            try:
                px = self.mapTo(target, QtCore.QPoint(0, 0)).x()
            except Exception:
                px = 0
        btn.move(max(0, cx - px), 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_refresh_btn()

    def _style(self):
        for label in self.fields.values():
            label.setStyleSheet(f"background:transparent;color:{theme.qss_color(theme.text2())}")

    def on_show(self):
        super().on_show()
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
                except Exception:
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
                    except Exception:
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
        if key == "limits":
            text = text.splitlines()[0][:26] if text else "—"
        self.fields[key].setText(text)
        self.pending -= 1
        if not self.pending:
            self.updated = time.monotonic()
            self.status.setText(time.strftime("%H:%M 更新"))
            self.refresh_btn.setEnabled(True)
