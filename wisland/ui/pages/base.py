# -*- coding: utf-8 -*-
from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets


class Page(QtWidgets.QWidget):
    key = "page"
    glyph = ""
    title = "页面"
    height = 300
    auto_fit = True           # PAGE_AUTO_FIT: 页面默认自动检测内容所占空间并收放高度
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
        # PAGE_AUTO_FIT: 页面显示期间定期复测内容占用，内容变化即自动调整页面高度
        w = QtCore.QTimer(self)
        w.setInterval(350)
        w.timeout.connect(self.sync_height)
        self._fit_watch = w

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
            # CONTENT_FIT_SCROLL: 滚动区内部内容不直接决定页高（只算滚动区自身可见高度）
            par = w.parentWidget()
            skip = False
            while par is not None and par is not self:
                if isinstance(par, QtWidgets.QAbstractScrollArea):
                    skip = True
                    break
                par = par.parentWidget()
            if skip:
                continue
            pos = w.mapTo(self, QtCore.QPoint(0, 0))
            bottom = max(bottom, pos.y() + w.height())
        # CONTENT_FIT_SCROLL: 仅在页面被临时压缩（当前控件高度 < 布局最小需求）时用它兜底，
        # 避免内容展开时量到压缩后的错误高度；未压缩时仍按子控件实际底边算，避免边距造成虚高。
        lay = self.layout()
        if lay is not None:
            try:
                min_h = int(lay.minimumSize().height())
                if self.size().height() < min_h:
                    bottom = max(bottom, min_h)
            except Exception:  # noqa: BLE001
                pass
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

    def showEvent(self, e):
        super().showEvent(e)
        if self.auto_fit:
            QtCore.QTimer.singleShot(0, self.sync_height)
            if getattr(self, "_fit_timer", None) is not None:
                self._fit_timer.start()

    def on_show(self):
        self.active = True
        if self.auto_fit:
            self.sync_height()
            if getattr(self, "_fit_timer", None) is not None:
                self._fit_timer.start()
            if getattr(self, "_fit_watch", None) is not None and not self._fit_watch.isActive():
                self._fit_watch.start()

    def on_hide(self):
        self.active = False
        if getattr(self, "_fit_timer", None) is not None:
            self._fit_timer.stop()
        if getattr(self, "_fit_watch", None) is not None:
            self._fit_watch.stop()

    def want_focus(self):
        if self.island is not None:
            self.island.request_focus()
