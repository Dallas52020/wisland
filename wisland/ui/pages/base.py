# -*- coding: utf-8 -*-
from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets


class Page(QtWidgets.QWidget):
    key = "page"
    glyph = ""
    title = "页面"
    height = 300
    auto_fit = False          # CARD_FIT: 打开后页面高度跟着卡片实际占位收放
    fit_min = 60              # CARD_FIT: 收起的下限（px）
    fit_pad = 0               # CARD_FIT: 底部不再额外留白，容器紧贴卡片

    def __init__(self, ctx=None):
        super().__init__()
        self.ctx = ctx
        self.island = None
        self.active = False
        # CARD_FIT: 卡片增减后会自动重算高度，不用每个页面手工通知
        t = QtCore.QTimer(self)
        t.setSingleShot(True)
        t.setInterval(320)
        t.timeout.connect(self.sync_height)
        self._fit_timer = t

    def preferred_height(self) -> int:
        return self.height

    def content_height(self) -> int:
        """按页面里可见子控件的最低底边算高度（卡片多了就长，少了就短）。"""
        step = 20
        isl = getattr(self, "island", None)
        if isl is not None:
            try:
                step = max(4, min(64, int(isl._grid_step_px())))
            except Exception:  # noqa: BLE001
                step = 20
        bottom = 0
        for w in self.findChildren(QtWidgets.QWidget):
            if w is self or not w.isVisible():
                continue
            pos = w.mapTo(self, QtCore.QPoint(0, 0))
            bottom = max(bottom, pos.y() + w.height())
        if bottom <= 0:
            return self.height
        pad = max(0, int(self.fit_pad))
        h = step * math.ceil((bottom + pad) / step - 1e-6)
        return max(int(self.fit_min), int(h))

    def sync_height(self):
        if not self.auto_fit:
            return
        h = self.content_height()
        if h != self.height:
            self.set_height(h)

    def schedule_fit(self):
        if self.auto_fit and getattr(self, "_fit_timer", None) is not None:
            self._fit_timer.start()

    def set_height(self, h: int):
        if h != self.height:
            self.height = h
            if self.island is not None:
                self.island.page_size_changed()

    def on_show(self):
        self.active = True
        if self.auto_fit and getattr(self, "_fit_timer", None) is not None:
            self._fit_timer.start()

    def on_hide(self):
        self.active = False
        if getattr(self, "_fit_timer", None) is not None:
            self._fit_timer.stop()

    def want_focus(self):
        if self.island is not None:
            self.island.request_focus()
