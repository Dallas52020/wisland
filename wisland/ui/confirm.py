# -*- coding: utf-8 -*-
"""非阻塞的置顶确认弹窗（CONFIRM_TOP）：用于设置 / 开发者入口等确认操作。

不使用 QMessageBox：设置面板是无焦点、始终置顶的无边框 Tool 窗口，
原生模态消息框可能被设置面板 / 灵动岛遮挡，但模态循环已经阻塞主界面，造成「卡死」。
本弹窗为非阻塞顶层窗口（置顶 + 居中于父窗口/屏幕），由调用方通过信号处理确认结果。
"""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import W, theme, ui_font
from .widgets import PillButton, hbox, painter, vbox

Qt = QtCore.Qt


class ConfirmDialog(QtWidgets.QWidget):
    confirmed = QtCore.Signal()
    cancelled = QtCore.Signal()
    closed = QtCore.Signal()

    def __init__(self, anchor: QtWidgets.QWidget | None, title: str, message: str,
                 confirm_text: str = "确定", cancel_text: str = "取消", parent=None):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self._anchor = anchor
        self._done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle(title)
        self.setFixedWidth(500)
        theme.changed.connect(self.update)

        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setFont(ui_font(16, W.DemiBold))
        self.title_label.setStyleSheet("background:transparent;")
        self.msg_label = QtWidgets.QLabel(message)
        self.msg_label.setWordWrap(True)
        self.msg_label.setFont(ui_font(12.5))
        self.msg_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.msg_label.setStyleSheet("background:transparent;")
        self.cancel_btn = PillButton(cancel_text, height=34, glass=True)
        self.ok_btn = PillButton(confirm_text, height=34, primary=True, glass=True)
        for b in (self.cancel_btn, self.ok_btn):
            b.thick = True
            b.GROW = 0.0
            b.setMinimumWidth(96)
        self.cancel_btn.clicked.connect(self._cancel)
        self.ok_btn.clicked.connect(self._confirm)
        self.setLayout(vbox(self.title_label, 4, self.msg_label, 14,
                            hbox(None, self.cancel_btn, 10, self.ok_btn, spacing=0),
                            spacing=8, margins=(26, 22, 26, 20)))
        self._restyle()
        self._fit_message()

    def _fit_message(self):
        """CONFIRM_WRAP_HEIGHT: 自动换行长消息按当前宽度补足高度，避免文字被截断。"""
        try:
            inner = max(120, self.width() - 52)
            need = self.msg_label.heightForWidth(inner)
            if need > 0:
                self.msg_label.setMinimumHeight(need + 2)
        except Exception:  # noqa: BLE001
            pass
        self.adjustSize()

    def _restyle(self):
        try:
            self.title_label.setStyleSheet(f"background:transparent;color:{theme.qss_color(theme.text())};")
            self.msg_label.setStyleSheet(f"background:transparent;color:{theme.qss_color(theme.text2())};")
        except RuntimeError:
            pass

    def show_centered(self):
        """居中显示在锚点窗口上方（无锚点或不可见时居中于主屏）。"""
        self._fit_message()
        av = None
        scr = None
        if self._anchor is not None:
            try:
                if self._anchor.isVisible():
                    g = self._anchor.frameGeometry()
                    scr = QtGui.QGuiApplication.screenAt(g.center()) or QtGui.QGuiApplication.primaryScreen()
                    if scr is not None:
                        av = scr.availableGeometry()
                        x = g.x() + (g.width() - self.width()) // 2
                        y = g.y() + (g.height() - self.height()) // 2
                        self.move(max(av.left(), min(x, av.right() - self.width())),
                                  max(av.top(), min(y, av.bottom() - self.height())))
            except RuntimeError:
                self._anchor = None
        if av is None:
            scr = QtGui.QGuiApplication.primaryScreen()
            if scr is not None:
                av = scr.availableGeometry()
                self.move(av.x() + max(0, (av.width() - self.width()) // 2),
                          av.y() + max(0, (av.height() - self.height()) // 2))
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def _confirm(self):
        if self._done:
            return
        self._done = True
        self.confirmed.emit()
        self._finish()

    def _cancel(self):
        if self._done:
            return
        self._done = True
        self.cancelled.emit()
        self._finish()

    def _finish(self):
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        if not self._done:
            self._done = True
            self.cancelled.emit()
            self.closed.emit()
        super().closeEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        bg = theme.menu_qss()[0]
        c = QtGui.QColor(0, 0, 0)
        try:
            parts = bg.replace("rgba(", "").replace(")", "").split(",")
            c = QtGui.QColor(int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))
        except Exception:  # noqa: BLE001
            pass
        if theme.mode == "black" or theme.pal_name == "black":
            c.setAlpha(255)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.rim_top(), 1))
        p.setBrush(c)
        p.drawRoundedRect(r, 24, 24)
