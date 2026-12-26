# -*- coding: utf-8 -*-
"""设置浮窗：点齿轮弹出，固定在屏幕正中淡入淡出；两级分类导航，iOS 式横向滑动。"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from .anim import Spring, clamp, ease_out
from .compact import (CLOCK_BALL_STYLES, FUNC_NAMES, FUNC_ORDER, WEATHER_DEFAULT_ITEMS, WEATHER_ITEM_IDS,
                      WEATHER_ITEMS, paint_clock_ball)
from .theme import G, W, PALETTES, icon_font, theme, ui_font
from .iosicons import draw_icon
from .widgets import (IconButton, Label, LineEdit, PillButton, ScrollArea, Segmented, Slider, Themed, hbox, painter,
                      repaint_all, vbox)
from .trial_controls import TrialButton, TrialSegmented, TrialSlider, TrialSwitch  # TRIAL_PAGE_01

Qt = QtCore.Qt

THEME_ORDER = ["black", "dark", "light", "rouge", "sky", "fluid", "auto"]
THEME_LABELS = ["纯黑", "深色", "浅色", "胭脂", "晴空", "流体", "自动"]
EXPAND_ORDER = ["hover", "always", "never"]
EXPAND_LABELS = ["长按", "常驻", "长关"]
STYLE_ORDER = ["snap", "float", "strip"]
STYLE_LABELS = ["吸附", "悬浮", "极简细边"]

# 一级分类：id / 标题 / 图标 / 副标题
CATEGORIES = [
    ("appearance", "外观", "sun", "主题 · 展开方式"),
    ("home", "主页", "home", "自定义主页显示内容"),
    ("pages", "功能中心", "apps", "各页面显示开关"),
    ("mount", "功能挂载", "mount", "可挂载为灵动球的功能"),
    ("behavior", "行为", "pointer", "穿透 · 置顶 · 居中"),
    ("music", "音乐", "music", "播放列表文件夹"),
    ("system", "系统", "gear", "配置 · 目录 · 更新 · 反馈"),
    ("version", "版本", "info", "版本信息 · 更新记录"),
    ("dev", "开发者", "cpu", "调试 · 日志 · 配置"),
]


class _UpdateCheckError(Exception):
    """UPDATE_ERROR_DETAIL: API 与备用 Atom 通道都失败时携带两边异常。"""
    def __init__(self, api_err, feed_err):
        self.api_err = api_err
        self.feed_err = feed_err
        super().__init__(f"API: {api_err!r}; Feed: {feed_err!r}")


def _classify_fetch_error(err) -> tuple[str, str]:
    """把更新检查异常转成 (类型, 可读说明)。"""
    import socket
    import time as _time
    import urllib.error as _uerr
    if isinstance(err, _uerr.HTTPError):
        body = ""
        try:
            body = err.read().decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            pass
        hdrs = err.headers or {}
        remain = hdrs.get("X-RateLimit-Remaining")
        if err.code == 403 and (remain == "0" or "rate limit" in body.lower()):
            wait = ""
            reset = hdrs.get("X-RateLimit-Reset")
            if reset:
                try:
                    mins = max(1, int((int(reset) - _time.time() + 59) // 60))
                    wait = f"，约 {mins} 分钟后可重试"
                except Exception:  # noqa: BLE001
                    pass
            return "rate_limit", f"GitHub API 限流（403，未登录请求每小时 60 次{wait}）"
        return "http", f"GitHub 返回 HTTP {err.code}"
    if isinstance(err, _uerr.URLError):
        reason = err.reason
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return "timeout", "连接 GitHub 超时"
        return "network", f"无法连接 GitHub（{reason}）"
    if isinstance(err, (TimeoutError, socket.timeout)):
        return "timeout", "连接 GitHub 超时"
    return "other", f"{type(err).__name__}: {err}"


def _fetch_latest_release_api() -> dict:
    import json as _json
    import urllib.request as _url
    api = "https://api.github.com/repos/Dallas52020/wisland/releases/latest"
    req = _url.Request(api, headers={"User-Agent": "Whisland-Update-Check",
                                     "Accept": "application/vnd.github+json"})
    with _url.urlopen(req, timeout=12) as resp:
        data = _json.loads(resp.read().decode("utf-8"))
    data["_source"] = "api"
    return data


def _fetch_latest_release_atom() -> dict:
    """UPDATE_ATOM_FALLBACK: API 限流或不可用时，从 Releases Atom 源读取最新发布（不受 API 限流影响）。"""
    import html as _html
    import re as _re
    import urllib.request as _url
    import xml.etree.ElementTree as _ET
    url = "https://github.com/Dallas52020/wisland/releases.atom"
    req = _url.Request(url, headers={"User-Agent": "Whisland-Update-Check"})
    with _url.urlopen(req, timeout=12) as resp:
        raw = resp.read()
    root = _ET.fromstring(raw)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        raise ValueError("Releases Atom 中没有发布条目")
    title = (entry.findtext("a:title", "", ns) or "").strip()
    updated = (entry.findtext("a:updated", "", ns) or "").strip()
    content = entry.findtext("a:content", "", ns) or ""
    link = ""
    for el in entry.findall("a:link", ns):
        if el.attrib.get("rel", "alternate") == "alternate":
            link = el.attrib.get("href", "")
            break
    tag = link.rstrip("/").split("/")[-1] if "/releases/tag/" in link else ""
    text = _re.sub(r"<[^>]+>", "", _html.unescape(content))
    text = _re.sub(r"\r\n?", "\n", text)
    text = _re.sub(r"\n{3,}", "\n\n", text).strip()
    assets = []
    if tag:
        try:
            from ..core.updater import fetch_expanded_assets
            assets = fetch_expanded_assets(tag)
        except Exception:  # noqa: BLE001
            assets = []
    return {"tag_name": tag, "name": title or tag, "published_at": updated,
            "body": text, "html_url": link, "assets": assets, "_source": "atom"}


THEME_SHORT = {"auto": "自动", "black": "纯黑", "dark": "深色", "light": "浅色",
               "rouge": "胭脂", "sky": "晴空", "fluid": "流体"}


class ThemePicker(QtWidgets.QWidget):
    """THEME_PREVIEW: 主题选择器——两行圆角正方形预览（4 + 3），点击切换主题。"""
    SQ = 56          # 正方形边长
    GAP = 12         # 横向间距
    VGAP = 10        # 两行间距
    LABEL_H = 16     # 名称高度
    RAD = 16         # 圆角

    picked = QtCore.Signal(str)

    def __init__(self, current: str = "auto", parent=None):
        super().__init__(parent)
        self.current = current if current in THEME_ORDER else "auto"
        self.hover = -1
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(2 * (self.SQ + 6 + self.LABEL_H) + self.VGAP)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        theme.changed.connect(self.update)

    def _rects(self):
        out = []
        rows = [THEME_ORDER[:4], THEME_ORDER[4:]]
        w = float(self.width())
        row_h = self.SQ + 6 + self.LABEL_H
        y = 0.0
        for row in rows:
            rw = len(row) * self.SQ + (len(row) - 1) * self.GAP
            x0 = (w - rw) / 2.0
            for j, key in enumerate(row):
                x = x0 + j * (self.SQ + self.GAP)
                out.append((key, QtCore.QRectF(x, y, self.SQ, self.SQ),
                            QtCore.QRectF(x, y + self.SQ + 4, self.SQ, self.LABEL_H)))
            y += row_h + self.VGAP
        return out

    def _hit(self, pos) -> int:
        for i, (_key, sq, lb) in enumerate(self._rects()):
            if sq.contains(pos) or lb.contains(pos):
                return i
        return -1

    def set_current(self, key: str):
        key = key if key in THEME_ORDER else "auto"
        if key != self.current:
            self.current = key
            self.update()

    def pick(self, key: str):
        if key not in THEME_ORDER:
            return
        self.current = key
        self.picked.emit(key)
        self.update()

    def mouseMoveEvent(self, e):
        i = self._hit(e.position())
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, e):
        if self.hover != -1:
            self.hover = -1
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            i = self._hit(e.position())
            if i >= 0:
                self.pick(THEME_ORDER[i])

    # ---------- 绘制 ----------
    def _paint_bg(self, p, r: QtCore.QRectF, key: str):
        if key == "auto":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#1b1c22"))
            g.setColorAt(0.48, QtGui.QColor("#282a33"))
            g.setColorAt(0.52, QtGui.QColor("#eef0f5"))
            g.setColorAt(1.0, QtGui.QColor("#dfe3ec"))
            p.fillRect(r, g)
        elif key == "black":
            p.fillRect(r, QtGui.QColor("#000000"))
        elif key == "dark":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#2c2e38"))
            g.setColorAt(1.0, QtGui.QColor("#131419"))
            p.fillRect(r, g)
        elif key == "light":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#f7f8fb"))
            g.setColorAt(1.0, QtGui.QColor("#d9deea"))
            p.fillRect(r, g)
        elif key == "rouge":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#2a121c"))
            g.setColorAt(1.0, QtGui.QColor("#09080b"))
            p.fillRect(r, g)
        elif key == "sky":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#32abfd"))
            g.setColorAt(1.0, QtGui.QColor("#f7efe1"))
            p.fillRect(r, g)
        elif key == "fluid":
            g = QtGui.QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            g.setColorAt(0.0, QtGui.QColor("#2659a8"))
            g.setColorAt(0.33, QtGui.QColor("#40b0f4"))
            g.setColorAt(0.66, QtGui.QColor("#d87a6c"))
            g.setColorAt(1.0, QtGui.QColor("#201a4e"))
            p.fillRect(r, g)

    def _paint_mock(self, p, r: QtCore.QRectF, key: str, selected: bool):
        dark_side = key in ("black", "dark", "rouge", "fluid")
        if key == "auto":
            card_bg = QtGui.QColor(255, 255, 255, 120)
            card_line = QtGui.QColor(255, 255, 255, 80)
            accent = QtGui.QColor("#3b82f6")
            text_c = QtGui.QColor(128, 132, 144, 210)
        elif dark_side:
            card_bg = QtGui.QColor(255, 255, 255, 34)
            card_line = QtGui.QColor(255, 255, 255, 60)
            accent = {"black": QtGui.QColor("#ffffff"), "dark": QtGui.QColor("#3b82f6"),
                      "rouge": QtGui.QColor("#ff7ca2"), "fluid": QtGui.QColor("#ffd0a8")}[key]
            text_c = QtGui.QColor(255, 255, 255, 170)
        else:
            card_bg = QtGui.QColor(255, 255, 255, 190)
            card_line = QtGui.QColor(0, 0, 0, 36)
            accent = QtGui.QColor("#2f6fe0") if key == "light" else QtGui.QColor("#1667c9")
            text_c = QtGui.QColor(12, 32, 56, 170)
        # 顶部迷你岛胶囊
        pill = QtCore.QRectF(r.x() + 11, r.y() + 9, 34, 11)
        p.setPen(QtGui.QPen(card_line, 0.8))
        p.setBrush(card_bg)
        p.drawRoundedRect(pill, 5.5, 5.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(QtCore.QPointF(pill.x() + 8, pill.center().y()), 2.3, 2.3)
        p.setBrush(text_c)
        p.drawRoundedRect(QtCore.QRectF(pill.x() + 13, pill.center().y() - 1.5, 13, 3), 1.5, 1.5)
        # 下方迷你卡片
        card = QtCore.QRectF(r.x() + 8, r.y() + 26, 40, 22)
        p.setPen(QtGui.QPen(card_line, 0.8))
        p.setBrush(card_bg)
        p.drawRoundedRect(card, 6, 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QtCore.QRectF(card.x() + 6, card.y() + 6, 12, 3), 1.5, 1.5)
        p.setBrush(text_c)
        p.drawRoundedRect(QtCore.QRectF(card.x() + 6, card.y() + 12, 26, 2.5), 1.25, 1.25)
        p.drawRoundedRect(QtCore.QRectF(card.x() + 6, card.y() + 16.5, 17, 2.5), 1.25, 1.25)

    def paintEvent(self, e):
        p = painter(self)
        for i, (key, sq, lb) in enumerate(self._rects()):
            selected = key == self.current
            hovered = i == self.hover
            path = QtGui.QPainterPath()
            path.addRoundedRect(sq, self.RAD, self.RAD)
            p.save()
            p.setClipPath(path)
            self._paint_bg(p, sq, key)
            self._paint_mock(p, sq, key, selected)
            p.restore()
            if selected:
                pen = QtGui.QPen(QtGui.QColor("#4f8cff"), 2.2)
            elif hovered:
                pen = QtGui.QPen(theme.text(0.55), 1.4)
            else:
                pen = QtGui.QPen(theme.text(0.16), 1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            if selected:
                bc = QtCore.QPointF(sq.right() - 10, sq.top() + 10)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QtGui.QBrush(QtGui.QColor("#4f8cff")))
                p.drawEllipse(bc, 7, 7)
                p.setPen(QtGui.QColor("white"))
                p.setFont(icon_font(8))
                p.drawText(QtCore.QRectF(bc.x() - 7, bc.y() - 7, 14, 14), Qt.AlignmentFlag.AlignCenter, G.CHECK)
            p.setFont(ui_font(10.5, W.Medium if selected else W.Normal))
            p.setPen(theme.text(0.95 if selected else (0.8 if hovered else 0.65)))
            p.drawText(lb, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, THEME_SHORT.get(key, key))


class ClockBallPicker(QtWidgets.QWidget):
    """CLOCK_BALL_PICKER: 时钟灵动球样式选择器——两行圆角正方形预览（4 + 4），点击切换。"""
    SQ = 56          # 正方形边长
    GAP = 12         # 横向间距
    VGAP = 10        # 两行间距
    LABEL_H = 16     # 名称高度
    RAD = 16         # 圆角
    DEMO = time.struct_time((2026, 1, 1, 9, 24, 36, 3, 1, -1))   # 预览固定时间 9:24:36

    picked = QtCore.Signal(str)

    def __init__(self, current: str = "digits", parent=None):
        super().__init__(parent)
        self.ids = [k for k, _ in CLOCK_BALL_STYLES]
        self.labels = dict(CLOCK_BALL_STYLES)
        self.current = current if current in self.ids else "digits"
        self.hover = -1
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(2 * (self.SQ + 6 + self.LABEL_H) + self.VGAP)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        theme.changed.connect(self.update)

    def _rects(self):
        out = []
        rows = [self.ids[:4], self.ids[4:]]
        w = float(self.width())
        row_h = self.SQ + 6 + self.LABEL_H
        y = 0.0
        for row in rows:
            rw = len(row) * self.SQ + (len(row) - 1) * self.GAP
            x0 = (w - rw) / 2.0
            for j, key in enumerate(row):
                x = x0 + j * (self.SQ + self.GAP)
                out.append((key, QtCore.QRectF(x, y, self.SQ, self.SQ),
                            QtCore.QRectF(x, y + self.SQ + 4, self.SQ, self.LABEL_H)))
            y += row_h + self.VGAP
        return out

    def _hit(self, pos) -> int:
        for i, (_key, sq, lb) in enumerate(self._rects()):
            if sq.contains(pos) or lb.contains(pos):
                return i
        return -1

    def set_current(self, key: str):
        key = key if key in self.ids else "digits"
        if key != self.current:
            self.current = key
            self.update()

    def pick(self, key: str):
        if key not in self.ids:
            return
        self.current = key
        self.picked.emit(key)
        self.update()

    def mouseMoveEvent(self, e):
        i = self._hit(e.position())
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, e):
        if self.hover != -1:
            self.hover = -1
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            i = self._hit(e.position())
            if i >= 0:
                self.pick(self.ids[i])

    def paintEvent(self, e):
        p = painter(self)
        dark = theme.dark
        bg_top = QtGui.QColor("#17181f") if dark else QtGui.QColor("#f7f8fb")
        bg_bot = QtGui.QColor("#050508") if dark else QtGui.QColor("#e1e5ef")
        fg = QtGui.QColor(255, 255, 255) if dark else QtGui.QColor(20, 22, 28)
        fg2 = QtGui.QColor(255, 255, 255, 178) if dark else QtGui.QColor(20, 22, 28, 178)
        for i, (key, sq, lb) in enumerate(self._rects()):
            selected = key == self.current
            hovered = i == self.hover
            path = QtGui.QPainterPath()
            path.addRoundedRect(sq, self.RAD, self.RAD)
            p.save()
            p.setClipPath(path)
            g = QtGui.QLinearGradient(sq.topLeft(), sq.bottomRight())
            g.setColorAt(0.0, bg_top)
            g.setColorAt(1.0, bg_bot)
            p.fillRect(sq, g)
            paint_clock_ball(p, sq.adjusted(7, 7, -7, -7), key, fg=fg, fg2=fg2, lt=self.DEMO)
            p.restore()
            if selected:
                pen = QtGui.QPen(QtGui.QColor("#4f8cff"), 2.2)
            elif hovered:
                pen = QtGui.QPen(theme.text(0.55), 1.4)
            else:
                pen = QtGui.QPen(theme.text(0.16), 1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            if selected:
                bc = QtCore.QPointF(sq.right() - 10, sq.top() + 10)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QtGui.QBrush(QtGui.QColor("#4f8cff")))
                p.drawEllipse(bc, 7, 7)
                p.setPen(QtGui.QColor("white"))
                p.setFont(icon_font(8))
                p.drawText(QtCore.QRectF(bc.x() - 7, bc.y() - 7, 14, 14), Qt.AlignmentFlag.AlignCenter, G.CHECK)
            p.setFont(ui_font(10.5, W.Medium if selected else W.Normal))
            p.setPen(theme.text(0.95 if selected else (0.8 if hovered else 0.65)))
            p.drawText(lb, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self.labels.get(key, key))


class PageSortRow(QtWidgets.QWidget, Themed):
    """PAGE_SORT: 功能中心排序行——普通态为开关行，排序态左侧出现拖动点并支持按住拖动。"""
    toggled = QtCore.Signal(str, bool)
    drag_press = QtCore.Signal(object, QtCore.QPoint)
    drag_move = QtCore.Signal(object, QtCore.QPoint)
    drag_release = QtCore.Signal(object)

    def __init__(self, key: str, title: str, on: bool, parent=None):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.sorting = False
        self.dragging = False
        self._hover = False
        self.toggle = Toggle(title, on, self)
        self.toggle.setMinimumWidth(0)
        self.toggle.setMaximumWidth(16777215)
        self.toggle.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                  QtWidgets.QSizePolicy.Policy.Fixed)
        self.toggle.changed.connect(lambda v: self.toggled.emit(self.key, v))
        self.setFixedHeight(32)
        self.setMouseTracking(True)
        self._hook_theme()

    def _relayout(self):
        off = 28 if self.sorting else 0
        self.toggle.setGeometry(off, 2, max(10, self.width() - off), 28)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def set_sorting(self, on: bool):
        self.sorting = bool(on)
        self.toggle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(on))
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor if on else QtCore.Qt.CursorShape.ArrowCursor)
        self._relayout()
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if self.sorting and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.drag_press.emit(self, e.globalPosition().toPoint())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.sorting:
            if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
                self.drag_move.emit(self, e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.sorting:
            self.drag_release.emit(self)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if not self.sorting:
            return
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._hover or self.dragging:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.hover() if not self.dragging else theme.card(1.6))
            p.drawRoundedRect(r, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.text(0.82 if self.dragging else 0.42))
        cx = r.x() + 13
        cy = r.center().y()
        for dy in (-5.0, 0.0, 5.0):
            for dx in (-2.5, 2.5):
                p.drawEllipse(QtCore.QPointF(cx + dx, cy + dy), 1.35, 1.35)


class PageSortList(QtWidgets.QWidget):
    """PAGE_SORT: 功能中心页面条目列表，支持按「排序」后拖动换位并动画让位。"""
    PITCH = 36   # 行高 32 + 间距 4
    RH = 32
    order_changed = QtCore.Signal(list)

    def __init__(self, entries: list[tuple[str, str, bool]], parent=None):
        super().__init__(parent)
        self.rows: list[PageSortRow] = []
        self._order: list[PageSortRow] = []
        self._sorting = False
        self._drag_row: PageSortRow | None = None
        self._press_gp = QtCore.QPoint()
        self._drag_off = 0
        self._dragging = False
        self.toggle_cb = None
        self.setFixedHeight(max(0, len(entries) * self.PITCH - 4))
        for key, title, on in entries:
            row = PageSortRow(key, title, on, self)
            row.toggled.connect(self._on_toggled)
            row.drag_press.connect(self._on_press)
            row.drag_move.connect(self._on_move)
            row.drag_release.connect(self._on_release)
            self.rows.append(row)
            self._order.append(row)
        self._place_all(False)

    def _on_toggled(self, key: str, on: bool):
        cb = getattr(self, "toggle_cb", None)
        if callable(cb):
            cb(key, on)

    def toggles(self) -> dict[str, Toggle]:
        return {r.key: r.toggle for r in self.rows}

    def _slot_y(self, i: int) -> int:
        return i * self.PITCH

    @staticmethod
    def _stop_anim(row):
        anim = getattr(row, "_pos_anim", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
            row._pos_anim = None

    def _animate_row(self, row, target: QtCore.QPoint, ms: int = 150):
        self._stop_anim(row)
        if row.pos() == target:
            return
        anim = QtCore.QPropertyAnimation(row, b"pos", self)
        anim.setDuration(ms)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.setStartValue(row.pos())
        anim.setEndValue(target)
        row._pos_anim = anim
        anim.start()

    def _place_all(self, animate: bool):
        w = max(10, self.width())
        for i, r in enumerate(self._order):
            r.setFixedWidth(w)
            if animate:
                self._animate_row(r, QtCore.QPoint(0, self._slot_y(i)))
            else:
                self._stop_anim(r)
                r.move(0, self._slot_y(i))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._dragging:
            self._place_all(False)

    def set_sorting(self, on: bool):
        self._sorting = bool(on)
        if not on:
            self._dragging = False
            self._drag_row = None
            self._place_all(False)
        for r in self.rows:
            r.set_sorting(self._sorting)

    def _on_press(self, row: PageSortRow, gp: QtCore.QPoint):
        if not self._sorting:
            return
        self._drag_row = row
        self._press_gp = gp
        local = self.mapFromGlobal(gp)
        self._drag_off = local.y() - row.y()
        self._dragging = False

    def _on_move(self, row: PageSortRow, gp: QtCore.QPoint):
        if not self._sorting or row is not self._drag_row:
            return
        if not self._dragging and abs(gp.y() - self._press_gp.y()) < 4:
            return
        if not self._dragging:
            self._dragging = True
            row.dragging = True
            row.raise_()
            row.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            row.update()
        local = self.mapFromGlobal(gp)
        y = local.y() - self._drag_off
        n = len(self._order)
        max_y = max(0, (n - 1) * self.PITCH)
        y = int(max(0, min(max_y, y)))
        self._stop_anim(row)
        row.move(0, y)
        idx = int(max(0, min(n - 1, row.y() / self.PITCH + 0.5)))
        cur = self._order.index(row)
        if idx != cur:
            self._order.remove(row)
            self._order.insert(idx, row)
            for i, r in enumerate(self._order):
                if r is row:
                    continue
                self._animate_row(r, QtCore.QPoint(0, self._slot_y(i)))

    def _on_release(self, row: PageSortRow):
        if not self._sorting or row is not self._drag_row:
            return
        if self._dragging:
            idx = self._order.index(row)
            row.dragging = False
            row.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            row.update()
            self._animate_row(row, QtCore.QPoint(0, self._slot_y(idx)), 130)
            self._dragging = False
            self._drag_row = None
            self.order_changed.emit([r.key for r in self._order])
        else:
            self._drag_row = None


class MountSortRow(QtWidgets.QWidget, Themed):
    """FUNC_ENTRY: 功能挂载入口行（图标 + 标题 + 副标题 + 右箭头）；排序态左侧出现拖动点并支持拖动。"""
    clicked = QtCore.Signal(str)
    drag_press = QtCore.Signal(object, QtCore.QPoint)
    drag_move = QtCore.Signal(object, QtCore.QPoint)
    drag_release = QtCore.Signal(object)
    H = 52

    def __init__(self, fid: str, title: str, icon_name: str, subtitle: str, parent=None):
        super().__init__(parent)
        self.fid = fid
        self.title = title
        self.icon_name = icon_name
        self.subtitle = subtitle
        self.mounted = True   # MOUNT_DOT: 已挂载时右侧显示小绿点
        self.sorting = False
        self.dragging = False
        self._hover = False
        self.setFixedHeight(self.H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._hook_theme()

    def set_sorting(self, on: bool):
        self.sorting = bool(on)
        self.setCursor(Qt.CursorShape.OpenHandCursor if on else Qt.CursorShape.PointingHandCursor)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if self.sorting and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.drag_press.emit(self, e.globalPosition().toPoint())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.sorting:
            if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
                self.drag_move.emit(self, e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.sorting:
            self.drag_release.emit(self)
            e.accept()
            return
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.fid)
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._hover or self.dragging:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.hover() if not self.dragging else theme.card(1.6))
            p.drawRoundedRect(r, 10, 10)
        off = 22 if self.sorting else 0
        if self.sorting:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.82 if self.dragging else 0.42))
            cx, cy = r.x() + 12, r.center().y()
            for dy in (-5.0, 0.0, 5.0):
                for dx in (-2.5, 2.5):
                    p.drawEllipse(QtCore.QPointF(cx + dx, cy + dy), 1.35, 1.35)
        # 图标圆底（沿用一级分类行样式）
        ib = QtCore.QRectF(r.x() + 10 + off, r.center().y() - 14, 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.fill())
        p.drawRoundedRect(ib, 9, 9)
        icon_bg = theme.fill()
        icon_fg = theme.pill_text()
        if abs(icon_fg.lightness() - icon_bg.lightness()) < 80:
            icon_fg = theme.on_fg()
        if abs(icon_fg.lightness() - icon_bg.lightness()) < 80:
            icon_fg = QtGui.QColor(20, 20, 24) if icon_bg.lightness() >= 128 else theme.text()
        draw_icon(p, self.icon_name, ib, icon_fg)
        p.setFont(ui_font(13, W.Medium))
        p.setPen(theme.text(0.95))
        p.drawText(QtCore.QRectF(ib.right() + 12, r.y() + 6, r.width() - 90 - off, 20),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        p.setFont(ui_font(10.5))
        p.setPen(theme.text(0.5))
        p.drawText(QtCore.QRectF(ib.right() + 12, r.y() + 26, r.width() - 90 - off, 18),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.subtitle)
        if self.mounted:
            # MOUNT_DOT: 已挂载功能在右侧（箭头左侧）显示小绿点
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(48, 209, 88))
            p.drawEllipse(QtCore.QPointF(r.right() - 40, r.center().y()), 3.2, 3.2)
        draw_icon(p, "chevron_right", QtCore.QRectF(r.right() - 30, r.y(), 22, r.height()), theme.text(0.4))


class MountSortList(QtWidgets.QWidget):
    """FUNC_ENTRY: 功能挂载入口列表，支持按「排序」后拖动换位并动画让位。"""
    PITCH = 56   # 行高 52 + 间距 4
    order_changed = QtCore.Signal(list)

    def __init__(self, entries: list[tuple[str, str, str, str]], parent=None):
        super().__init__(parent)
        self.rows: list[MountSortRow] = []
        self._order: list[MountSortRow] = []
        self._sorting = False
        self._drag_row: MountSortRow | None = None
        self._press_gp = QtCore.QPoint()
        self._drag_off = 0
        self._dragging = False
        self.setFixedHeight(max(0, len(entries) * self.PITCH - 4))
        for fid, title, icon_name, subtitle in entries:
            row = MountSortRow(fid, title, icon_name, subtitle, self)
            row.clicked.connect(self._on_clicked)
            row.drag_press.connect(self._on_press)
            row.drag_move.connect(self._on_move)
            row.drag_release.connect(self._on_release)
            self.rows.append(row)
            self._order.append(row)
        self._place_all(False)

    def _on_clicked(self, fid: str):
        cb = getattr(self, "click_cb", None)
        if callable(cb):
            cb(fid)

    def by_fid(self) -> dict[str, MountSortRow]:
        return {r.fid: r for r in self.rows}

    def set_order(self, keys: list[str], animate: bool = False):
        by = self.by_fid()
        order = [by[k] for k in keys if k in by]
        order += [r for r in self.rows if r not in order]
        self._order = order
        self._place_all(animate)

    def _slot_y(self, i: int) -> int:
        return i * self.PITCH

    @staticmethod
    def _stop_anim(row):
        anim = getattr(row, "_pos_anim", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
            row._pos_anim = None

    def _animate_row(self, row, target: QtCore.QPoint, ms: int = 150):
        self._stop_anim(row)
        if row.pos() == target:
            return
        anim = QtCore.QPropertyAnimation(row, b"pos", self)
        anim.setDuration(ms)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.setStartValue(row.pos())
        anim.setEndValue(target)
        row._pos_anim = anim
        anim.start()

    def _place_all(self, animate: bool):
        w = max(10, self.width())
        for i, r in enumerate(self._order):
            r.setFixedWidth(w)
            if animate:
                self._animate_row(r, QtCore.QPoint(0, self._slot_y(i)))
            else:
                self._stop_anim(r)
                r.move(0, self._slot_y(i))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._dragging:
            self._place_all(False)

    def set_sorting(self, on: bool):
        self._sorting = bool(on)
        if not on:
            self._dragging = False
            self._drag_row = None
            self._place_all(False)
        for r in self.rows:
            r.set_sorting(self._sorting)

    def _on_press(self, row: MountSortRow, gp: QtCore.QPoint):
        if not self._sorting:
            return
        self._drag_row = row
        self._press_gp = gp
        local = self.mapFromGlobal(gp)
        self._drag_off = local.y() - row.y()
        self._dragging = False

    def _on_move(self, row: MountSortRow, gp: QtCore.QPoint):
        if not self._sorting or row is not self._drag_row:
            return
        if not self._dragging and abs(gp.y() - self._press_gp.y()) < 4:
            return
        if not self._dragging:
            self._dragging = True
            row.dragging = True
            row.raise_()
            row.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            row.update()
        local = self.mapFromGlobal(gp)
        y = local.y() - self._drag_off
        n = len(self._order)
        max_y = max(0, (n - 1) * self.PITCH)
        y = int(max(0, min(max_y, y)))
        self._stop_anim(row)
        row.move(0, y)
        idx = int(max(0, min(n - 1, row.y() / self.PITCH + 0.5)))
        cur = self._order.index(row)
        if idx != cur:
            self._order.remove(row)
            self._order.insert(idx, row)
            for i, r in enumerate(self._order):
                if r is row:
                    continue
                self._animate_row(r, QtCore.QPoint(0, self._slot_y(i)))

    def _on_release(self, row: MountSortRow):
        if not self._sorting or row is not self._drag_row:
            return
        if self._dragging:
            idx = self._order.index(row)
            row.dragging = False
            row.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
            row.update()
            self._animate_row(row, QtCore.QPoint(0, self._slot_y(idx)), 130)
            self._dragging = False
            self._drag_row = None
            self.order_changed.emit([r.fid for r in self._order])
        else:
            self._drag_row = None


def _fetch_latest_release() -> dict:
    """后台线程：读取 GitHub 最新 Release；API 限流/失败时自动回退到 Releases Atom。"""
    api_err = None
    try:
        return _fetch_latest_release_api()
    except Exception as e:  # noqa: BLE001
        api_err = e
    try:
        return _fetch_latest_release_atom()
    except Exception as e2:  # noqa: BLE001
        raise _UpdateCheckError(api_err, e2) from e2


class _Para(QtWidgets.QLabel):
    """设置页可换行段落（QLabel 自带 heightForWidth，滚动区里高度正确）。"""

    def __init__(self, text: str, px: float = 11.5, level: int = 2, parent=None):
        super().__init__(text, parent)
        self._level = level
        self.setWordWrap(True)
        self.setFont(ui_font(px))
        self._restyle()
        theme.changed.connect(self._restyle)

    def _level_color(self) -> QtGui.QColor:
        return theme.text() if self._level == 1 else theme.text2() if self._level == 2 else theme.text3()

    def _restyle(self):
        try:
            self.setStyleSheet(f"color:{theme.qss_color(self._level_color())};")
        except RuntimeError:
            pass


class _ProgressBar(QtWidgets.QWidget, Themed):
    """UPDATE_PROGRESS: 更新包下载进度条（圆角细条，跟随主题）。"""

    def __init__(self, parent=None, height: int = 10):
        super().__init__(parent)
        self.value = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self._hook_theme()

    def set_value(self, v: float):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self.value) > 1e-4:
            self.value = v
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        r = QtCore.QRectF(self.rect())
        rad = r.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.fill())
        p.drawRoundedRect(r, rad, rad)
        if self.value > 0.0:
            w = max(r.height(), r.width() * self.value)
            fr = QtCore.QRectF(r.x(), r.y(), min(r.width(), w), r.height())
            p.setBrush(theme.accent)
            p.drawRoundedRect(fr, rad, rad)


class Toggle(QtWidgets.QWidget, Themed):
    """一行开关：左侧文字，右侧拨钮。
    # HOVER_TRIAL_01: 试片形态——44×26 轨道 + 20px 带阴影 knob，滑动用 ease_out 定时插值（无回弹）。
    """
    changed = QtCore.Signal(bool)

    def __init__(self, label: str, on: bool = False, parent=None, width: int = 130):
        super().__init__(parent)
        self.label = label
        self.on = bool(on)
        self.setFixedSize(width, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = 0.0
        # HOVER_TRIAL_01: 0=关 / 1=开，ease_out 定时插值，不做弹簧回弹
        self._knob = 1.0 if self.on else 0.0
        self._anim_from = self._knob
        self._anim_to = self._knob
        self._anim_t = 1.0
        self._timer = QtCore.QTimer(self, interval=16, timeout=self._tick)
        self.setMouseTracking(True)
        self._hook_theme()

    def _start_anim(self, to: float):
        self._anim_from = self._knob
        self._anim_to = float(to)
        self._anim_t = 0.0
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        self._anim_t = min(1.0, self._anim_t + 1.0 / 11.0)
        self._knob = self._anim_from + (self._anim_to - self._anim_from) * ease_out(self._anim_t)
        if self._anim_t >= 1.0:
            self._knob = self._anim_to
            self._timer.stop()
        repaint_all(self)

    def enterEvent(self, e):
        self._hover = 1.0
        repaint_all(self)

    def leaveEvent(self, e):
        self._hover = 0.0
        repaint_all(self)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.on = not self.on
            self._start_anim(1.0 if self.on else 0.0)
            self.changed.emit(self.on)
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._hover > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, 10, 10)
        p.setFont(ui_font(12))
        p.setPen(theme.text(0.9))
        p.drawText(QtCore.QRectF(r.x() + 10, r.y(), r.width() - 74, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.label)
        # GLASS_KNOB_D: 完全照测试页 D 版画——平轨单层柔影 + 半透明玻璃拨钮
        sw = QtCore.QRectF(self.width() - 63, (self.height() - 26) / 2.0, 62, 26)
        off = QtGui.QColor(255, 255, 255, 26) if theme.dark else QtGui.QColor(0, 0, 0, 24)
        green = QtGui.QColor(48, 209, 88)
        t = clamp(self._knob, 0.0, 1.0)
        rail = QtGui.QColor(
            round(off.red() + (green.red() - off.red()) * t),
            round(off.green() + (green.green() - off.green()) * t),
            round(off.blue() + (green.blue() - off.blue()) * t),
            round(off.alpha() + (255 - off.alpha()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rail)
        p.drawRoundedRect(sw, 13, 13)
        # 轨道边缘只有一道细暗线，不再挖凹槽、不再加顶部压暗和底部反光
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 52), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(sw.adjusted(0.6, 0.6, -0.6, -0.6), 12.4, 12.4)
        p.setPen(Qt.PenStyle.NoPen)
        margin = 1.5
        travel = 62.0 - 37.0 - 2.0 * margin
        tx = sw.x() + margin + travel * t
        kr = QtCore.QRectF(tx, sw.center().y() - 11.5, 37, 23)
        krad = 11.5
        # 投影：和 D 完全同一套两圈递减暗色（外层大而淡、内层小而深）
        for spread, alpha, drop in ((2.6, 25, 1.1), (1.0, 54, 2.2)):
            p.setBrush(QtGui.QColor(0, 0, 0, alpha))
            p.drawRoundedRect(kr.adjusted(-spread, -spread + drop, spread, spread + drop),
                              krad + spread, krad + spread)
        # KNOB_LIGHT: 浅色主题面板接近纯白，纯白拨钮会糊掉，主体压到 240 并加深一圈外沿
        _light = not theme.dark
        p.setBrush(QtGui.QColor(255, 255, 255, 240 if _light else 205))
        p.drawRoundedRect(kr, krad, krad)
        # 斜向提亮：左上亮、右下归零
        knobs = QtGui.QLinearGradient(kr.left(), kr.top(), kr.right(), kr.bottom())
        knobs.setColorAt(0.0, QtGui.QColor(255, 255, 255, 64))
        knobs.setColorAt(0.55, QtGui.QColor(255, 255, 255, 0))
        p.setBrush(QtGui.QBrush(knobs))
        p.drawRoundedRect(kr.adjusted(1.0, 1.0, -1.0, -1.0), krad - 1.0, krad - 1.0)
        # 外圈：深色主题是白光镜边；浅色主题改成一道淡暗边，否则白钮压白底没有轮廓
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 46) if _light else QtGui.QColor(255, 255, 255, 210), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(kr.adjusted(0.6, 0.6, -0.6, -0.6), krad - 0.6, krad - 0.6)


class DragHandle(QtWidgets.QWidget):
    """顶栏拖动条：交给系统窗口管理器拖动，松手即停，不抓鼠标。"""
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            handle = win.windowHandle() if win else None
            if handle is not None:
                handle.startSystemMove()
                win._moved = True
            e.accept()
        else:
            super().mousePressEvent(e)


class CategoryRow(QtWidgets.QWidget, Themed):
    """一级分类行：图标 + 标题 + 副标题 + 右箭头，整行可点。"""
    clicked = QtCore.Signal(str)

    def __init__(self, cid: str, title: str, icon_name: str, subtitle: str, parent=None):
        super().__init__(parent)
        self.cid = cid
        self.title = title
        self.icon_name = icon_name
        self.subtitle = subtitle
        self.active = False
        self._hover = 0.0
        self.setFixedHeight(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = 1.0
        self.update()

    def leaveEvent(self, e):
        self._hover = 0.0
        self.update()

    def set_active(self, on: bool):
        on = bool(on)
        if self.active != on:
            self.active = on
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.cid)
        e.accept()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        if self.active or self._hover > 0.01:
            if self.active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.hover())
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.accent)
                p.drawRoundedRect(QtCore.QRectF(r.x() + 2, r.y() + 14, 3, r.height() - 28), 1.5, 1.5)
            else:
                c = theme.hover()
                c.setAlphaF(c.alphaF() * self._hover)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        # 图标圆底
        ib = QtCore.QRectF(r.x() + 10, r.center().y() - 14, 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.fill())
        p.drawRoundedRect(ib, 9, 9)
        icon_bg = theme.fill()
        icon_fg = theme.pill_text()
        if abs(icon_fg.lightness() - icon_bg.lightness()) < 80:
            icon_fg = theme.on_fg()
        if abs(icon_fg.lightness() - icon_bg.lightness()) < 80:
            icon_fg = QtGui.QColor(20, 20, 24) if icon_bg.lightness() >= 128 else theme.text()
        draw_icon(p, self.icon_name, ib, icon_fg)
        # 标题 + 副标题
        p.setFont(ui_font(13, W.Medium))
        p.setPen(theme.text(0.95))
        p.drawText(QtCore.QRectF(ib.right() + 12, r.y() + 8, r.width() - 90, 20),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        p.setFont(ui_font(10.5))
        p.setPen(theme.text(0.5))
        p.drawText(QtCore.QRectF(ib.right() + 12, r.y() + 28, r.width() - 90, 18),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.subtitle)
        # 右箭头
        draw_icon(p, "chevron_right", QtCore.QRectF(r.right() - 30, r.y(), 22, r.height()), theme.text(0.4))


class SettingsPanel(QtWidgets.QWidget):
    """无焦点工具窗：不抢灵动岛的鼠标，固定在屏幕正中，淡入淡出。"""

    def __init__(self, cb: dict):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self.cb = cb
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setFixedSize(760, 640)  # TWO_COLUMN: 左侧常驻入口栏 + 右侧内容区，锁死不被内容撑宽
        self._moved = False
        self.hide()  # 不让它平时挡在屏幕前或出现在切窗列表里
        theme.changed.connect(self.update)
        self._anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.InOutQuad)
        self._after = None
        self._current = None  # 当前二级页 id，None = 一级分类页
        self._sub = None      # CARD_SETTINGS_SUBPAGE: 三级子页标记（"card" = 外观 → 卡片）
        self._build()
        # THICK_GLASS: 设置页所有交互控件统一厚玻璃形体（不改全局，主页/控制页不受影响）
        for _w in self.findChildren(QtWidgets.QWidget):
            if _w.__class__.__name__ in ("PillButton", "IconButton", "Slider", "Segmented"):
                _w.thick = True
            if _w.__class__.__name__ in ("PillButton", "IconButton"):
                # SMOOTH_HOVER: 设置页按钮不跟着放大，只做亮度过渡（对齐系统按钮的手感）。
                # 放大要每帧 setGeometry + 整窗重绘，在设置面板里必然掉帧。
                _w.GROW = 0.0
        self._page_anim = None

    # ---------- 构造 ----------
    def _build(self):
        close = IconButton("", 34, 15, "关闭", vector_icon="close")  # HEADER_BTN_BIG
        close.clicked.connect(self.fade_out)
        self.back_btn = IconButton("", 34, 15, "返回", vector_icon="chevron_left")  # 左箭头 # HEADER_BTN_BIG
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(self._go_root)
        drag = DragHandle()
        drag.setFixedHeight(36)  # HEADER_BTN_BIG: 容纳更大的返回/关闭按钮
        self.title = Label("设置", 15, W.DemiBold)
        drag.setLayout(hbox(self.back_btn, (self.title, 1), spacing=6))
        header = hbox((drag, 1), close, spacing=6)
        header.setContentsMargins(0, 0, 0, 0)

        self.bridge_label = Label("● Harness 未连接", 12, level=3)
        self.bridge_label.set_color(QtGui.QColor("#8a8a8a"))
        self.set_bridge_status(bool(self.cb.get("get_bridge_online", lambda: False)()))

        # ---- 左侧常驻导航栏 ----
        root_lay = vbox(spacing=4, margins=(0, 2, 4, 10))
        self.category_rows: dict[str, CategoryRow] = {}
        for cid, title, icon_name, subtitle in CATEGORIES:
            row = CategoryRow(cid, title, icon_name, subtitle)
            row.clicked.connect(self._open_category)
            root_lay.addWidget(row)
            self.category_rows[cid] = row
        self._apply_dev_visibility()
        root_lay.addStretch(1)
        self.sidebar = ScrollArea()
        self.sidebar.setFixedWidth(240)
        self.sidebar.inner.setLayout(root_lay)
        self.root_page = self.sidebar.inner  # 兼容旧引用

        # ---- 二级：各分类页 ----
        self.detail_pages: dict[str, QtWidgets.QWidget] = {}
        self.detail_pages["appearance"] = self._page_appearance()
        self.detail_pages["home"] = self._page_home()
        self.detail_pages["pages"] = self._page_pages()
        self.detail_pages["mount"] = self._page_mount()
        self.detail_pages["behavior"] = self._page_behavior()
        self.detail_pages["music"] = self._page_music()
        self.detail_pages["system"] = self._page_system()
        self.detail_pages["version"] = self._page_version()
        self.detail_pages["update"] = self._page_update()
        self.detail_pages["report"] = self._page_report()  # REPORT_ISSUE
        self.detail_pages["dev"] = self._page_dev()
        self.detail_pages["test"] = self._page_test()  # TRIAL_PAGE_01

        # 用 QStackedWidget 承载，滑动转场靠窗口位移模拟
        self.stack = QtWidgets.QStackedWidget()
        self.blank_page = QtWidgets.QWidget()
        blank_lay = QtWidgets.QVBoxLayout(self.blank_page)
        blank_lay.setContentsMargins(0, 0, 0, 0)
        blank_lay.addStretch(1)
        blank_lay.addWidget(Label("请选择左侧设置项", 13, level=3,
                                  align=Qt.AlignmentFlag.AlignCenter))
        blank_lay.addStretch(1)
        self.stack.addWidget(self.blank_page)
        for cid, _, _, _ in CATEGORIES:
            self.stack.addWidget(self.detail_pages[cid])
        self._island_settings_idx = self.stack.addWidget(self._page_island_settings())  # ISLAND_SETTINGS_SUBPAGE
        self._card_idx = self.stack.addWidget(self._page_card())  # CARD_SETTINGS_SUBPAGE
        self._ap_page_idx = self.stack.addWidget(self._page_appearance_page())  # APPEARANCE_PAGES_SUBPAGE
        self._button_idx = self.stack.addWidget(self._page_button_container())  # CONTAINER_BUTTON_SUBPAGE
        self._capsule_idx = self.stack.addWidget(self._page_capsule_container())  # CONTAINER_CAPSULE_SUBPAGE
        # UPDATE_IN_SYSTEM: 软件更新不再是根分类，作为「系统 → 软件更新」子页加入栈
        self._update_idx = self.stack.addWidget(self.detail_pages["update"])
        self._report_idx = self.stack.addWidget(self.detail_pages["report"])  # REPORT_ISSUE
        # TRIAL_DEV_SUBPAGE: 液态玻璃控件测试样张迁入「开发者」入口，不再作为普通一级分类
        self._test_idx = self.stack.addWidget(self.detail_pages["test"])
        # BALL_MOUNT: 行为 → 灵动球 子页
        self._ball_idx = self.stack.addWidget(self._page_ball())
        # FUNC_ENTRY: 功能挂载 → 各功能子页（时钟含细化设置）
        self._func_pages: dict[str, int] = {}
        self._clock_idx = self.stack.addWidget(self._page_clock())
        self._func_pages["clock"] = self._clock_idx
        for _fid in FUNC_ORDER:
            if _fid != "clock":
                self._func_pages[_fid] = self.stack.addWidget(self._page_func_subpage(_fid))

        body = QtWidgets.QWidget()
        body_lay = QtWidgets.QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(14)
        body_lay.addWidget(self.sidebar)
        body_lay.addWidget(self.stack, 1)
        self.setLayout(vbox(header, self.bridge_label, 4, (body, 1),
                            spacing=5, margins=(16, 14, 16, 14)))
        self.stack.setCurrentIndex(0)

    def _wrap(self, *items) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        w.setLayout(vbox(*items, spacing=10, margins=(4, 4, 4, 4)))
        return w

    def _page_appearance(self):
        # THEME_PREVIEW: 主题改为两行圆角正方形预览（4 + 3）
        cur = self.cb["get_theme"]()
        self.theme_picker = ThemePicker(cur if cur in THEME_ORDER else "auto")
        self.theme_picker.picked.connect(lambda key: self.cb["theme"](key))
        self.theme_seg = self.theme_picker  # 兼容旧属性名
        self.expand_seg = Segmented(EXPAND_LABELS, height=28)
        mode = self.cb["get_expand_mode"]()
        self.expand_seg.set_index(EXPAND_ORDER.index(mode) if mode in EXPAND_ORDER else 0)
        self.expand_seg.changed.connect(lambda i: self.cb["expand_mode"](EXPAND_ORDER[i]))
        self.style_seg = Segmented(STYLE_LABELS, height=28)
        cur_style = self.cb.get("get_style", lambda: "snap")()
        self.style_seg.set_index(STYLE_ORDER.index(cur_style) if cur_style in STYLE_ORDER else 0)
        self.style_seg.changed.connect(lambda i: self.cb.get("style", lambda s: None)(STYLE_ORDER[i]))
        # CONTAINER_ENTRIES: 灵动岛外观参数入口 + 按钮 / 胶囊 / 卡片 / 页面入口
        self.island_entry = CategoryRow("__island__", "灵动岛", "island", "边缘白边粗细")
        self.island_entry.clicked.connect(lambda _cid: self._open_island_settings())
        self.button_entry = CategoryRow("__button__", "按钮", "button", "3×3 格 · 正圆")
        self.button_entry.clicked.connect(lambda _cid: self._open_button_settings())
        self.capsule_entry = CategoryRow("__capsule__", "胶囊", "capsule", "3×7 格 · 横向胶囊")
        self.capsule_entry.clicked.connect(lambda _cid: self._open_capsule_settings())
        self.card_entry = CategoryRow("__card__", "卡片", "card", "7×7 格 · G2 圆角 · 光效")
        self.card_entry.clicked.connect(lambda _cid: self._open_card_settings())
        self.page_entry = CategoryRow("__pages__", "页面", "apps", "展开宽度 · 圆角与页面功能")
        self.page_entry.clicked.connect(lambda _cid: self._open_appearance_pages())
        page = self._wrap(Label("主题", 12, level=2), self.theme_picker,
                          Label("灵动岛样式", 12, level=2), self.style_seg,
                          Label("展开方式", 12, level=2), self.expand_seg,
                          self.island_entry,
                          self.button_entry, self.capsule_entry,
                          self.card_entry, self.page_entry, None)
        return self._scroll_wrap(page)

    def _page_island_settings(self):
        """ISLAND_SETTINGS_SUBPAGE: 外观 → 灵动岛（白边粗细及后续灵动岛外观参数）。"""
        self.island_edge_slider = self._ui_slider(
            "island_edge_width", 0.0, 6.0, 1.2, lambda v: f"{v:.1f}px",
            "灵动岛与灵动球边缘白边粗细（0 = 关闭）")
        return self._scroll_wrap(self._wrap(
            Label("白边粗细", 12, level=2), self.island_edge_slider,
            Label("更多灵动岛外观设置将在这里加入", 11.5, level=3), None))

    def _page_home(self):
        """HOME_CUSTOM: 主页自定义——各区块显示开关。"""
        opts = (("show_media", "播放卡片"), ("show_actions", "快捷操作"), ("show_pet", "小形象"),
                ("show_launcher", "启动器快捷方式"), ("show_ask", "问问小鲸"))
        rows = QtWidgets.QVBoxLayout()
        rows.setSpacing(2)
        rows.setContentsMargins(0, 0, 0, 0)
        self.home_toggles: dict[str, Toggle] = {}
        for key, label in opts:
            on = bool(self.cb.get("get_home_opt", lambda k: True)(key))
            t = Toggle(label, on)
            t.setFixedHeight(28)
            t.setMinimumWidth(0)
            t.setMaximumWidth(16777215)
            t.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            t.changed.connect(lambda v, k=key: self.cb.get("set_home_opt", lambda kk, on: None)(k, bool(v)))
            self.home_toggles[key] = t
            rows.addWidget(t)
        box = QtWidgets.QWidget()
        box.setLayout(rows)
        return self._wrap(Label("主页显示内容", 12, level=2), box,
                          Label("关闭后该区块不再出现在主页，页面高度自动收缩", 11.5, level=3), None)

    def _ui_slider(self, key: str, lo: float, hi: float, default: float, fmt, tip: str = ""):
        """CARD_TUNE_SLIDERS: 通用参数滑块：拖动实时预览，松手保存到 ui.<key>。"""
        s = Slider(G.SLIDERS, height=34)
        try:
            cur = float(self.cb.get("get_ui_param", lambda k, d: d)(key, default))
        except Exception:  # noqa: BLE001
            cur = float(default)
        cur = max(lo, min(hi, cur))
        s.set_value((cur - lo) / (hi - lo), animate=False)
        s.label = fmt(cur)
        if tip:
            s.setToolTip(tip)

        def _moved(v, s=s, key=key, lo=lo, hi=hi, fmt=fmt):
            val = lo + v * (hi - lo)
            s.label = fmt(val)
            s.update()
            self.cb.get("preview_ui_param", lambda k, x: None)(key, val)

        def _released(v, key=key, lo=lo, hi=hi):
            self.cb.get("ui_param", lambda k, x: None)(key, lo + v * (hi - lo))

        s.moved.connect(_moved)
        s.released.connect(_released)
        return s

    def _scroll_wrap(self, content: QtWidgets.QWidget) -> QtWidgets.QWidget:
        """外观页控件变多后放进透明滚动区，窗口尺寸不变。"""
        sc = ScrollArea()
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay = QtWidgets.QVBoxLayout(sc.inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(content)
        lay.addStretch(1)
        return sc

    def _width_label(self, v: float):
        """宽度滑块显示吸附后的像素值与格数。"""
        step = float(self.cb.get("get_grid_step", lambda: 20)() or 20)
        grid = max(4.0, step * 4.0)
        lo = getattr(self, "_w_lo", 41.0 * step)
        hi = getattr(self, "_w_hi", 1140.0)
        w = 660.0 + round(((lo + v * (hi - lo)) - 660.0) / grid) * grid
        w = max(lo, min(hi, w))
        cells = round(w / max(1.0, step))
        self.width_slider.label = f"{round(w)}px · {cells}格"
        self.width_slider.update()

    def _corner_label(self, v: float):
        """圆角滑块显示实际像素值（0-30px），不是百分比。"""
        self.corner_slider.label = f"{round(v * 60)}px"
        self.corner_slider.update()

    def _page_card(self):
        """CARD_SETTINGS_SUBPAGE: 外观 → 卡片：全部卡片外观参数。"""
        self.card_n_slider = Slider(G.SLIDERS, height=34)
        self._card_n_lo, self._card_n_hi = 2.2, 6.0
        _n_now = max(self._card_n_lo, min(self._card_n_hi, float(self.cb.get("get_card_n", lambda: 3.5)())))
        self.card_n_slider.set_value((_n_now - self._card_n_lo) / (self._card_n_hi - self._card_n_lo), animate=False)
        self.card_n_slider.label = f"{_n_now:.1f}"
        self.card_n_slider.setToolTip("卡片圆角弧度：越大越鼓，越小越接近圆弧（2.2–6.0）")
        self.card_n_slider.moved.connect(lambda v: self._card_n_label(v))
        self.card_n_slider.moved.connect(lambda v: self.cb.get("preview_card_n", lambda n: None)(
            self._card_n_lo + v * (self._card_n_hi - self._card_n_lo)))
        self.card_n_slider.released.connect(lambda v: self.cb.get("card_n", lambda n: None)(
            self._card_n_lo + v * (self._card_n_hi - self._card_n_lo)))
        # CARD_TUNE_SLIDERS: 卡片外观全部参数（设置 → 外观 → 卡片，实时预览 + 松手保存）
        s_rl = self._ui_slider("card_radius_large", 0.0, 88.0, 56.0, lambda v: f"{round(v)}px",
                               "大卡（音乐 / 快捷 / 天气 / 股票 / 剪贴板 / 用量）圆角半径")
        s_rs = self._ui_slider("card_radius_small", 0.0, 88.0, 48.0, lambda v: f"{round(v)}px",
                               "正文卡（浮层 / 翻译 / 详情 / 控制）圆角半径")
        s_st = self._ui_slider("card_scrim_top", 0.0, 255.0, 236.0, lambda v: f"{round(v)}",
                               "卡片顶部压暗强度（0–255）")
        s_sf = self._ui_slider("card_scrim_fade", 0.25, 1.0, 0.72, lambda v: f"{round(v * 100)}%",
                               "暗部向下渐隐的终点位置")
        s_gt = self._ui_slider("card_glow_top", 0.0, 255.0, 112.0, lambda v: f"{round(v)}",
                               "顶端高光带强度")
        s_gb = self._ui_slider("card_glow_bottom", 0.0, 255.0, 46.0, lambda v: f"{round(v)}",
                               "底端高光带强度")
        s_gw = self._ui_slider("card_glow_width", 0.4, 3.0, 1.1, lambda v: f"{v:.1f}px",
                               "高光带线宽")
        s_rgw = self._ui_slider("card_rim_glow_width", 0.0, 6.0, 1.6, lambda v: f"{v:.1f}px",
                                "贴合镜边形状的内侧高光宽度（0 = 关闭）")
        s_ra = self._ui_slider("card_rim_alpha", 0.0, 128.0, 30.0, lambda v: f"{round(v)}",
                               "1px 细镜边强度")
        s_gbl = self._ui_slider("card_glass_boost", -0.10, 0.30, 0.0, lambda v: f"{v:+.2f}",
                                "卡片玻璃底亮度微调（负值更暗，正值更亮）")
        self._card_sliders = {"card_radius_large": s_rl, "card_radius_small": s_rs,
                              "card_scrim_top": s_st, "card_scrim_fade": s_sf,
                              "card_glow_top": s_gt, "card_glow_bottom": s_gb,
                              "card_glow_width": s_gw, "card_rim_glow_width": s_rgw,
                              "card_rim_alpha": s_ra,
                              "card_glass_boost": s_gbl}
        # CARD_GLASS_TOGGLE: 液态玻璃效果开关；关闭时光效滑块渐隐折叠
        try:
            _glass_on = float(self.cb.get("get_ui_param", lambda k, d: d)("card_glass_enabled", 1.0)) >= 0.5
        except Exception:  # noqa: BLE001
            _glass_on = True
        self.card_glass_toggle = Toggle("液态玻璃效果", _glass_on)
        self.card_glass_toggle.setFixedHeight(28)
        self.card_glass_toggle.setMinimumWidth(0)
        self.card_glass_toggle.setMaximumWidth(16777215)
        self.card_glass_toggle.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                             QtWidgets.QSizePolicy.Policy.Fixed)
        self.card_glass_toggle.changed.connect(self._on_card_glass_toggle)
        fx = QtWidgets.QWidget()
        fx.setLayout(vbox(Label("顶部压暗", 12, level=2), s_st,
                          Label("暗部渐隐终点", 12, level=2), s_sf,
                          Label("顶端高光", 12, level=2), s_gt,
                          Label("底端高光", 12, level=2), s_gb,
                          Label("高光线宽", 12, level=2), s_gw,
                          Label("高光宽度", 12, level=2), s_rgw,
                          Label("镜边强度", 12, level=2), s_ra,
                          Label("卡片亮度", 12, level=2), s_gbl,
                          spacing=10, margins=(0, 0, 0, 0)))
        self.card_fx_wrap = fx
        self._card_fx_eff = None
        self._card_fx_anim = None
        if not _glass_on:
            fx.setMaximumHeight(0)
            fx.hide()
        page = self._wrap(self.card_glass_toggle, fx,
                          Label("圆角弧度", 12, level=2), self.card_n_slider,
                          Label("圆角·大卡", 12, level=2), s_rl,
                          Label("圆角·正文卡", 12, level=2), s_rs, None)
        return self._scroll_wrap(page)

    def _on_card_glass_toggle(self, on: bool):
        try:
            self.cb.get("ui_param", lambda k, x: None)("card_glass_enabled", 1.0 if on else 0.0)
        except Exception:  # noqa: BLE001
            pass
        self._animate_card_fx(bool(on))

    def _animate_card_fx(self, on: bool):
        """光效滑块组：开启时展开淡入，关闭时渐隐折叠（动画高度 + 透明度）。"""
        fx = getattr(self, "card_fx_wrap", None)
        if fx is None:
            return
        old_anim = getattr(self, "_card_fx_anim", None)
        if old_anim is not None:
            try:
                old_anim.stop()
            except RuntimeError:
                pass
        eff = getattr(self, "_card_fx_eff", None)
        if eff is None:
            eff = QtWidgets.QGraphicsOpacityEffect(fx)
            self._card_fx_eff = eff
            fx.setGraphicsEffect(eff)
        max_h = fx.maximumHeight()
        start_h = float(max_h) if max_h < 100000 else float(fx.height() or fx.sizeHint().height())
        if on:
            fx.show()
            if start_h <= 0.5 or max_h <= 0.5:
                fx.setMaximumHeight(0)
                start_h = 0.0
            target_h = float(fx.sizeHint().height())
        else:
            if start_h <= 0.5:
                fx.setMaximumHeight(0)
                fx.hide()
                eff.setOpacity(0.0)
                return
            target_h = 0.0
        pos = QtCore.QPropertyAnimation(fx, b"maximumHeight")
        pos.setDuration(260 if on else 200)
        pos.setEasingCurve(QtCore.QEasingCurve.Type.InOutCubic)
        pos.setStartValue(start_h)
        pos.setEndValue(target_h)
        op = QtCore.QPropertyAnimation(eff, b"opacity")
        op.setDuration(260 if on else 180)
        op.setEasingCurve(QtCore.QEasingCurve.Type.InOutCubic)
        op.setStartValue(float(eff.opacity()))
        op.setEndValue(1.0 if on else 0.0)
        grp = QtCore.QParallelAnimationGroup(self)
        grp.addAnimation(pos)
        grp.addAnimation(op)

        def _done():
            if on:
                fx.setMaximumHeight(16777215)
            else:
                fx.setMaximumHeight(0)
                fx.hide()
            self._card_fx_anim = None

        grp.finished.connect(_done)
        self._card_fx_anim = grp
        grp.start()

    def _card_n_label(self, v: float):
        """卡片圆角弧度滑块显示超椭圆指数（2.2–6.0）。"""
        n = self._card_n_lo + v * (self._card_n_hi - self._card_n_lo)
        self.card_n_slider.label = f"{n:.1f}"
        self.card_n_slider.update()

    def _page_pages(self):
        # ROW_ONE: 一行一项，不挤成两列；开关键自动贴到右沿；PAGE_SORT: 支持点击「排序」后拖动换位
        entries = [(key, title, self.cb["is_page_on"](key)) for key, title in self.cb["get_pages"]()]
        self.page_list = PageSortList(entries)
        self.page_list.toggle_cb = lambda k, on: self.cb["page"](k, on)
        self.page_list.order_changed.connect(lambda keys: self.cb.get("reorder_pages", lambda k: None)(keys))
        self.page_toggles: dict[str, Toggle] = self.page_list.toggles()
        self._page_sorting = False
        self.sort_btn = PillButton("排序", G.SLIDERS, height=28)
        self.sort_btn.clicked.connect(self._toggle_page_sort)
        header = hbox(Label("显示页面", 12, level=2), None, self.sort_btn, spacing=8)
        return self._wrap(header, self.page_list, None)

    def _toggle_page_sort(self):
        self._page_sorting = not getattr(self, "_page_sorting", False)
        on = self._page_sorting
        self.page_list.set_sorting(on)
        self.sort_btn.set_text("完成" if on else "排序")

    def _page_button_container(self):
        """CONTAINER_BUTTON_SUBPAGE: 外观 → 按钮（最小容器，3×3 正圆）。"""
        from .containers import button_size
        size = button_size()
        hint = Label(f"按钮 · 正圆 · 3×3 格（{size}×{size}px）· 任何情况下不形变", 12, level=2,
                     align=Qt.AlignmentFlag.AlignCenter, wrap=True)
        more = Label("更多按钮设置 · 敬请期待", 11.5, level=3, align=Qt.AlignmentFlag.AlignCenter)
        return self._wrap(hint, more, None)

    def _page_capsule_container(self):
        """CONTAINER_CAPSULE_SUBPAGE: 外观 → 胶囊（中等容器，3×7 横向半圆端）。"""
        from .containers import capsule_size
        w, h = capsule_size()
        hint = Label(f"胶囊 · 横向胶囊（左右半圆）· 3×7 格（{w}×{h}px）", 12, level=2,
                     align=Qt.AlignmentFlag.AlignCenter, wrap=True)
        more = Label("更多胶囊设置 · 敬请期待", 11.5, level=3, align=Qt.AlignmentFlag.AlignCenter)
        return self._wrap(hint, more, None)

    def _page_appearance_page(self):
        """APPEARANCE_PAGES_SUBPAGE: 外观 → 页面 子页（展开宽度 + 圆角调节 + 后续页面相关新功能）。"""
        # APPEARANCE_WIDTH_MOVE: 展开宽度从外观主页移入「外观 → 页面」子页
        self.width_slider = Slider(G.SLIDERS, height=34)
        _w_now = float(self.cb.get("get_expand_width", lambda: 660.0)())
        # WIDTH_MIN_41_CELLS: 下限 41 格（导航按钮放得下）；4 格（dev.grid_step*4）为步进
        _w_lo = max(41.0 * float(self.cb.get("get_grid_step", lambda: 20)() or 20), 420.0)
        _w_hi = 1140.0
        self._w_lo = _w_lo
        self._w_hi = _w_hi
        self.width_slider.set_value((_w_now - _w_lo) / (_w_hi - _w_lo), animate=False)
        self.width_slider.label = f"{round(_w_now)}px"
        self.width_slider.moved.connect(lambda v: self._width_label(v))
        self.width_slider.moved.connect(lambda v: self.cb.get("preview_expand_width", lambda w: None)(_w_lo + v * (_w_hi - _w_lo)))
        self.width_slider.released.connect(lambda v: self.cb.get("expand_width", lambda w: None)(_w_lo + v * (_w_hi - _w_lo)))
        self.corner_slider = Slider(G.SLIDERS, height=34)
        _corner_now = max(0.0, min(60.0, float(self.cb.get("get_corner_radius", lambda: 30)())))
        self.corner_slider.set_value(_corner_now / 60.0, animate=False)
        self.corner_slider.label = f"{round(_corner_now)}px"
        self.corner_slider.moved.connect(lambda v: self._corner_label(v))
        self.corner_slider.moved.connect(lambda v: self.cb.get("preview_corner_radius", lambda r: None)(v * 60.0))
        self.corner_slider.released.connect(lambda v: self.cb.get("corner_radius", lambda r: None)(v * 60.0))
        hint = Label("更多页面相关功能将在这里加入", 11.5, level=3)
        return self._wrap(Label("展开宽度", 12, level=2), self.width_slider,
                          Label("圆角", 12, level=2), self.corner_slider, hint, None)

    def _page_behavior(self):
        self.t_pt = Toggle("可穿透", self.cb["get_passthrough"]())
        self.t_pt.changed.connect(lambda on: self.cb["passthrough"](on))
        self.t_cap = Toggle("参与截图", self.cb["get_capture"]())
        self.t_cap.changed.connect(lambda on: self.cb["capture"](on))
        self.t_top = Toggle("全局置顶", self.cb["get_always_on_top"]())
        self.t_top.changed.connect(lambda on: self.cb["always_on_top"](on))
        self.t_auto = Toggle("开机自启", self.cb["get_autostart"]())
        self.t_auto.changed.connect(lambda on: self.cb["autostart"](on))
        self.t_center = Toggle("居中锁定", self.cb["get_center"]())
        self.t_center.changed.connect(lambda on: self.cb["center"](on))
        # ROW_ONE: 一行一项，不挤成两列；开关键自动贴到右沿
        rows = QtWidgets.QVBoxLayout()
        rows.setSpacing(2)
        rows.setContentsMargins(0, 0, 0, 0)
        for t in (self.t_pt, self.t_cap, self.t_top, self.t_auto, self.t_center):
            t.setFixedHeight(28)
            t.setMinimumWidth(0)
            t.setMaximumWidth(16777215)
            t.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                            QtWidgets.QSizePolicy.Policy.Fixed)
            rows.addWidget(t)
        box = QtWidgets.QWidget()
        box.setLayout(rows)
        # STATION_DROP_ACTION: 拖入中转站动作（复制 / 移动）
        self.station_seg = Segmented(["复制", "移动"], height=28)
        _act = str(self.cb.get("get_station_action", lambda: "copy")() or "copy").lower()
        self.station_seg.set_index(1 if _act == "move" else 0)
        self.station_seg.changed.connect(
            lambda i: self.cb.get("station_action", lambda a: None)("move" if i else "copy"))
        # BALL_MOUNT: 灵动球入口子页
        self.ball_entry = CategoryRow("__ball__", "灵动球", "apps", "挂载功能 · 左右邻位切换")
        self.ball_entry.clicked.connect(lambda _cid: self._open_ball_settings())
        return self._wrap(Label("交互与显示", 12, level=2), box, self.ball_entry,
                          Label("拖入中转站动作", 12, level=2), self.station_seg,
                          Label("复制：保留原文件；移动：会把原文件移入中转站", 11.5, level=3), None)

    # ---------- BALL_AVAILABLE: 功能区「功能挂载」 ----------
    # ---------- 功能挂载入口 / 子页 ----------
    _FUNC_ICONS = {"clock": "clock", "weather": "weather", "date": "date", "music": "music"}
    _FUNC_DESC = {"weather": "图标 + 温度", "date": "月 / 日", "music": "播放 / 暂停"}

    def _ordered_func_ids(self) -> list[str]:
        """FUNC_ENTRY: 功能挂载列表顺序：已挂载（ball_mounted 顺序）在前，其余按 FUNC_ORDER 在后。"""
        mounted = self._ball_mounted_now()
        return mounted + [f for f in FUNC_ORDER if f not in mounted]

    def _func_subtitle(self, fid: str) -> str:
        on = fid in self._ball_available_now()
        if fid == "clock":
            style = str(self.cb.get("get_clock_ball", lambda: "digits")() or "digits")
            bits = [dict(CLOCK_BALL_STYLES).get(style, "纯数字")]
            if bool(self.cb.get("get_clock_seconds", lambda: True)()):
                bits.append("秒")
            if bool(self.cb.get("get_clock_center", lambda: False)()):
                bits.append("居中")
            if bool(self.cb.get("get_clock_ampm", lambda: False)()):
                bits.append("AM/PM")
            desc = " · ".join(bits)
        elif fid == "weather":
            labels = dict(WEATHER_ITEMS)
            names = [labels.get(k, k) for k in self._weather_items_now()]
            if len(names) > 3:
                desc = " · ".join(names[:3]) + " …"
            else:
                desc = " · ".join(names) if names else "未选择显示项"
        else:
            desc = self._FUNC_DESC.get(fid, "")
        return ("已挂载 · " if on else "未挂载 · ") + desc

    def _page_mount(self):
        """BALL_AVAILABLE: 设置 → 功能挂载——功能入口（各自子页设置）+ 拖动排序 + 切换方式。"""
        self.mount_func_toggles: dict[str, Toggle] = {}
        entries = [(fid, FUNC_NAMES.get(fid, fid), self._FUNC_ICONS.get(fid, "mount"),
                    self._func_subtitle(fid))
                   for fid in self._ordered_func_ids()]
        self.mount_list = MountSortList(entries)
        self.mount_list.click_cb = self._open_func_settings
        self.mount_list.order_changed.connect(self._on_mount_order_changed)
        self.mount_rows = self.mount_list.by_fid()
        _avail = set(self._ball_available_now())
        for _r in self.mount_list.rows:
            _r.mounted = _r.fid in _avail
        self.mount_clock_entry = self.mount_rows.get("clock")   # 兼容旧属性
        self._mount_sorting = False
        self.mount_sort_btn = PillButton("排序", G.SLIDERS, height=28)
        self.mount_sort_btn.clicked.connect(self._toggle_mount_sort)
        header = hbox(Label("可挂载为灵动球的功能", 12, level=2), None, self.mount_sort_btn, spacing=8)
        # BALL_LOOP_SETTING: 切换方式控件放在「功能挂载」页：左「到头停住」/ 右「环形循环」
        self.mount_loop_seg = Segmented(["到头停住", "环形循环"], height=28)
        self.mount_loop_seg.set_index(1 if self.cb.get("get_ball_loop", lambda: False)() else 0)
        self.mount_loop_seg.changed.connect(lambda i: self.cb.get("ball_loop", lambda x: None)(i == 1))
        return self._scroll_wrap(self._wrap(
            header, self.mount_list,
            Label("切换方式", 12, level=2), self.mount_loop_seg,
            Label("到头停住：两端不回绕，端点侧不显示球", 11.5, level=3),
            None))

    def _toggle_mount_sort(self):
        """FUNC_ENTRY: 「排序」按钮切换拖动排序态。"""
        self._mount_sorting = not getattr(self, "_mount_sorting", False)
        on = self._mount_sorting
        self.mount_list.set_sorting(on)
        self.mount_sort_btn.set_text("完成" if on else "排序")

    def _on_mount_order_changed(self, keys: list[str]):
        cur = set(self._ball_mounted_now())
        order = [k for k in keys if k in cur]
        if order:
            self.cb.get("ball_mounted", lambda x: None)(order)
        self._refresh_mount_toggles()

    def _page_clock(self):
        """FUNC_ENTRY: 功能挂载 → 时钟 子页（挂载开关 + 灵动岛/灵动球时钟细化设置）。"""
        self.mount_clock_toggle = Toggle("可挂载为灵动球", "clock" in self._ball_available_now())
        self.mount_clock_toggle.setFixedHeight(28)
        self.mount_clock_toggle.setMinimumWidth(0)
        self.mount_clock_toggle.setMaximumWidth(16777215)
        self.mount_clock_toggle.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                              QtWidgets.QSizePolicy.Policy.Fixed)
        self.mount_clock_toggle.changed.connect(lambda on: self._set_ball_available("clock", bool(on)))
        self.mount_func_toggles["clock"] = self.mount_clock_toggle
        # CLOCK_MOUNT: 灵动岛时钟细化设置
        clock_rows = QtWidgets.QVBoxLayout()
        clock_rows.setSpacing(2)
        clock_rows.setContentsMargins(0, 0, 0, 0)
        self.mount_clock_seconds = Toggle("显示秒", bool(self.cb.get("get_clock_seconds", lambda: True)()))
        self.mount_clock_seconds.setFixedHeight(28)
        self.mount_clock_seconds.setMinimumWidth(0)
        self.mount_clock_seconds.setMaximumWidth(16777215)
        self.mount_clock_seconds.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                               QtWidgets.QSizePolicy.Policy.Fixed)
        self.mount_clock_seconds.changed.connect(
            lambda on: (self.cb.get("clock_seconds", lambda x: None)(bool(on)), self._refresh_func_entries()))
        self.mount_clock_center = Toggle("居中显示", bool(self.cb.get("get_clock_center", lambda: False)()))
        self.mount_clock_center.setFixedHeight(28)
        self.mount_clock_center.setMinimumWidth(0)
        self.mount_clock_center.setMaximumWidth(16777215)
        self.mount_clock_center.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                              QtWidgets.QSizePolicy.Policy.Fixed)
        self.mount_clock_center.changed.connect(
            lambda on: (self.cb.get("clock_center", lambda x: None)(bool(on)), self._refresh_func_entries()))
        # CLOCK_AMPM: 12 小时制 + AM/PM 显示开关
        self.mount_clock_ampm = Toggle("显示 AM / PM", bool(self.cb.get("get_clock_ampm", lambda: False)()))
        self.mount_clock_ampm.setFixedHeight(28)
        self.mount_clock_ampm.setMinimumWidth(0)
        self.mount_clock_ampm.setMaximumWidth(16777215)
        self.mount_clock_ampm.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                            QtWidgets.QSizePolicy.Policy.Fixed)
        self.mount_clock_ampm.changed.connect(
            lambda on: (self.cb.get("clock_ampm", lambda x: None)(bool(on)), self._refresh_func_entries()))
        clock_rows.addWidget(self.mount_clock_seconds)
        clock_rows.addWidget(self.mount_clock_center)
        clock_rows.addWidget(self.mount_clock_ampm)
        clock_box = QtWidgets.QWidget()
        clock_box.setLayout(clock_rows)
        # CLOCK_BALL_PICKER: 灵动球样式改为圆角正方形预览（8 种），点击即切换
        self.mount_clock_ball = ClockBallPicker(
            str(self.cb.get("get_clock_ball", lambda: "digits")() or "digits"))
        self.mount_clock_ball.picked.connect(
            lambda key: (self.cb.get("clock_ball", lambda x: None)(key), self._refresh_func_entries()))
        return self._scroll_wrap(self._wrap(
            Label("挂载", 12, level=2), self.mount_clock_toggle,
            Label("关闭后将从「灵动球」挂载列表移除", 11.5, level=3),
            Label("灵动岛", 12, level=2), clock_box,
            Label("灵动岛：显示秒 / 居中显示 / AM/PM", 11.5, level=3),
            Label("灵动球样式", 12, level=2), self.mount_clock_ball,
            None))

    def _page_func_subpage(self, fid: str):
        """FUNC_ENTRY: 天气 / 日期 / 音乐 挂载子页（挂载开关 + 功能细化设置）。"""
        name = FUNC_NAMES.get(fid, fid)
        tg = Toggle("可挂载为灵动球", fid in self._ball_available_now())
        tg.setFixedHeight(28)
        tg.setMinimumWidth(0)
        tg.setMaximumWidth(16777215)
        tg.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        tg.changed.connect(lambda on, k=fid: self._set_ball_available(k, bool(on)))
        self.mount_func_toggles[fid] = tg
        items = [Label("挂载", 12, level=2), tg,
                 Label("关闭后将从「灵动球」挂载列表移除", 11.5, level=3)]
        if fid == "weather":
            # WEATHER_MOUNT: 天气挂载可选显示项（空气质量 / 湿度 / 雨 / 气温 / 紫外线指数 / 风）
            self.weather_item_toggles: dict[str, Toggle] = {}
            cur = set(self._weather_items_now())
            wrows = QtWidgets.QVBoxLayout()
            wrows.setSpacing(2)
            wrows.setContentsMargins(0, 0, 0, 0)
            for key, label in WEATHER_ITEMS:
                wt = Toggle(label, key in cur)
                wt.setFixedHeight(28)
                wt.setMinimumWidth(0)
                wt.setMaximumWidth(16777215)
                wt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
                wt.changed.connect(lambda on, k=key: self._set_weather_item(k, bool(on)))
                self.weather_item_toggles[key] = wt
                wrows.addWidget(wt)
            wbox = QtWidgets.QWidget()
            wbox.setLayout(wrows)
            # WEATHER_WIND_BALL: 天气灵动球展示哪一项（气温 / 风）
            self.weather_ball_seg = Segmented(["气温", "风"], height=28)
            self.weather_ball_seg.set_index(
                1 if str(self.cb.get("get_weather_ball", lambda: "temp")()) == "wind" else 0)
            self.weather_ball_seg.changed.connect(
                lambda i: self.cb.get("weather_ball", lambda x: None)("wind" if i == 1 else "temp"))
            items += [Label("显示内容", 12, level=2), wbox,
                      Label("灵动球内容", 12, level=2), self.weather_ball_seg]
        else:
            items += [Label(name, 12, level=2),
                      Label(f"更多{name}设置 · 敬请期待", 11.5, level=3)]
        items.append(None)
        return self._scroll_wrap(self._wrap(*items))

    def _weather_items_now(self) -> list[str]:
        raw = self.cb.get("get_weather_items", lambda: list(WEATHER_DEFAULT_ITEMS))() or []
        return [k for k in WEATHER_ITEM_IDS if k in raw]

    def _set_weather_item(self, key: str, on: bool):
        if key not in WEATHER_ITEM_IDS:
            return
        cur = self._weather_items_now()
        if on and key not in cur:
            cur.append(key)
        elif not on:
            cur = [k for k in cur if k != key]
        self.cb.get("weather_items", lambda lst: None)(cur)
        self._refresh_func_entries()

    def _open_func_settings(self, fid: str):
        """FUNC_ENTRY: 功能挂载 → 对应功能子页。"""
        if fid not in FUNC_NAMES or fid not in getattr(self, "_func_pages", {}):
            return
        self._sync_func_controls(fid)
        self._sub = f"func:{fid}"
        self._current = "mount"
        self.title.setText(FUNC_NAMES.get(fid, fid))
        self.back_btn.setVisible(True)
        self._slide_to(self._func_pages[fid], 1)

    def _open_clock_settings(self):
        """CLOCK_ENTRY: 功能挂载 → 时钟 子页（兼容入口）。"""
        self._open_func_settings("clock")

    def _sync_func_controls(self, fid: str):
        """FUNC_ENTRY: 打开功能子页时把控件同步为当前配置。"""
        tg = getattr(self, "mount_func_toggles", {}).get(fid)
        if tg is not None:
            want = fid in self._ball_available_now()
            if bool(tg.on) != want:
                tg.on = want
                try:
                    tg._start_anim(1.0 if want else 0.0)
                except Exception:  # noqa: BLE001
                    tg.update()
        if fid == "weather":
            cur = set(self._weather_items_now())
            for key, wt in getattr(self, "weather_item_toggles", {}).items():
                want = key in cur
                if bool(wt.on) != want:
                    wt.on = want
                    try:
                        wt._start_anim(1.0 if want else 0.0)
                    except Exception:  # noqa: BLE001
                        wt.update()
            seg = getattr(self, "weather_ball_seg", None)
            if seg is not None:
                want_i = 1 if str(self.cb.get("get_weather_ball", lambda: "temp")()) == "wind" else 0
                if getattr(seg, "index", want_i) != want_i:
                    seg.set_index(want_i)
            return
        if fid != "clock":
            return
        for attr, getter, default in (
                ("mount_clock_seconds", "get_clock_seconds", True),
                ("mount_clock_center", "get_clock_center", False),
                ("mount_clock_ampm", "get_clock_ampm", False)):
            w = getattr(self, attr, None)
            if w is None:
                continue
            want = bool(self.cb.get(getter, lambda d=default: d)())
            if bool(w.on) != want:
                w.on = want
                try:
                    w._start_anim(1.0 if want else 0.0)
                except Exception:  # noqa: BLE001
                    w.update()
        picker = getattr(self, "mount_clock_ball", None)
        if picker is not None:
            picker.set_current(str(self.cb.get("get_clock_ball", lambda: "digits")() or "digits"))

    def _refresh_func_entries(self):
        """FUNC_ENTRY: 更新功能挂载页各入口副标题（挂载状态 + 当前设置）。"""
        rows = getattr(self, "mount_rows", None)
        if not rows:
            return
        cur = set(self._ball_available_now())
        for fid, row in rows.items():
            sub = self._func_subtitle(fid)
            on = fid in cur
            changed = False
            if row.subtitle != sub:
                row.subtitle = sub
                changed = True
            if row.mounted != on:
                row.mounted = on
                changed = True
            if changed:
                row.update()

    def _refresh_clock_entry(self):
        self._refresh_func_entries()

    def _ball_available_now(self) -> list[str]:
        raw = self.cb.get("get_ball_available", lambda: list(FUNC_ORDER))() or []
        return [f for f in FUNC_ORDER if f in raw]

    def _set_ball_available(self, fid: str, on: bool):
        if fid not in FUNC_NAMES:
            return
        cur = self._ball_available_now()
        if on and fid not in cur:
            cur.append(fid)
        elif not on:
            cur = [f for f in cur if f != fid]
        self.cb.get("ball_available", lambda lst: None)(cur)
        self._refresh_ball_ui()
        self._refresh_mount_toggles()

    def _refresh_mount_toggles(self):
        """BALL_AVAILABLE_SYNC: 「功能挂载」子页开关状态与当前已挂载功能（灵动球出现）保持一致。"""
        cur = set(self._ball_available_now())
        for fid, t in getattr(self, "mount_func_toggles", {}).items():
            want = fid in cur
            if bool(t.on) != want:
                t.on = want
                try:
                    t._start_anim(1.0 if want else 0.0)
                except Exception:  # noqa: BLE001
                    t.update()
        self._refresh_func_entries()
        # 挂载顺序变化（如重新开启功能被追加到末尾）时同步列表行顺序
        lst = getattr(self, "mount_list", None)
        if lst is not None:
            ids = self._ordered_func_ids()
            if [r.fid for r in lst._order] != ids:
                lst.set_order(ids, animate=lst._sorting)

    def _page_ball(self):
        """BALL_MOUNT: 灵动球设置子页（开关、挂载列表上移/下移/移除/添加；切换方式已移至「功能挂载」）。"""
        self.ball_toggle = Toggle("启用挂载功能", bool(self.cb.get("get_ball_enabled", lambda: True)()))
        self.ball_toggle.setFixedHeight(28)
        self.ball_toggle.setMinimumWidth(0)
        self.ball_toggle.setMaximumWidth(16777215)
        self.ball_toggle.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.ball_toggle.changed.connect(lambda on: self.cb.get("ball_enabled", lambda x: None)(on))
        self.ball_dyn = QtWidgets.QWidget()
        self.ball_dyn_lay = QtWidgets.QVBoxLayout(self.ball_dyn)
        self.ball_dyn_lay.setContentsMargins(0, 0, 0, 0)
        self.ball_dyn_lay.setSpacing(5)
        self._refresh_ball_ui()
        page = self._wrap(Label("挂载功能", 12, level=2), self.ball_toggle,
                          Label("挂载列表（最多 5 个）", 12, level=2), self.ball_dyn, None)
        return self._scroll_wrap(page)

    def _ball_mounted_now(self) -> list[str]:
        raw = self.cb.get("get_ball_mounted", lambda: [])() or []
        out = []
        for f in raw:
            if f in FUNC_NAMES and f not in out:
                out.append(f)
        return out[:5]

    def _set_ball_mounted(self, lst: list[str]):
        self.cb.get("ball_mounted", lambda x: None)(list(lst)[:5])
        self._refresh_ball_ui()
        self._refresh_mount_toggles()   # BALL_AVAILABLE_SYNC: 联动「功能挂载」开关

    def _add_ball(self, fid: str):
        cur = self._ball_mounted_now()
        if len(cur) >= 5 or fid in cur or fid not in FUNC_NAMES:
            return
        self._set_ball_mounted(cur + [fid])

    def _remove_ball(self, fid: str):
        self._set_ball_mounted([f for f in self._ball_mounted_now() if f != fid])

    def _move_ball(self, i: int, d: int) -> bool:
        cur = self._ball_mounted_now()
        j = i + d
        if i < 0 or i >= len(cur) or j < 0 or j >= len(cur):
            return False
        cur[i], cur[j] = cur[j], cur[i]
        self._set_ball_mounted(cur)
        return True

    def _refresh_ball_ui(self):
        lay = getattr(self, "ball_dyn_lay", None)
        if lay is None:
            return
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        mounted = self._ball_mounted_now()
        if not mounted:
            lay.addWidget(Label("尚未挂载功能（收起态仍显示原「时钟 / 小形象」视图）", 11.5, level=3, wrap=True))
        for i, fid in enumerate(mounted):
            row = QtWidgets.QWidget()
            rl = hbox(Label(f"{i + 1}. {FUNC_NAMES.get(fid, fid)}", 12, level=1), None, spacing=4)
            if i > 0:
                up = IconButton(G.UP, 28, 11, "上移")
                up.thick = True
                up.GROW = 0.0
                up.clicked.connect(lambda i=i: self._move_ball(i, -1))
                rl.addWidget(up)
            if i < len(mounted) - 1:
                dn = IconButton(G.DOWN, 28, 11, "下移")
                dn.thick = True
                dn.GROW = 0.0
                dn.clicked.connect(lambda i=i: self._move_ball(i, 1))
                rl.addWidget(dn)
            rm = IconButton(G.CLOSE, 28, 11, "移除")
            rm.thick = True
            rm.GROW = 0.0
            rm.clicked.connect(lambda fid=fid: self._remove_ball(fid))
            rl.addWidget(rm)
            row.setLayout(rl)
            lay.addWidget(row)
        avail = [f for f in FUNC_ORDER if f not in mounted]
        if len(mounted) >= 5:
            lay.addWidget(Label("已达到最多 5 个挂载功能", 11.5, level=3))
        elif avail:
            lay.addWidget(Label("添加功能", 11.5, level=3))
            for fid in avail:
                row = QtWidgets.QWidget()
                btn = PillButton(f"+ {FUNC_NAMES.get(fid, fid)}", height=28)
                btn.thick = True
                btn.GROW = 0.0
                btn.clicked.connect(lambda fid=fid: self._add_ball(fid))
                row.setLayout(hbox(btn, None, spacing=0))
                lay.addWidget(row)

    def _open_ball_settings(self):
        self._refresh_ball_ui()
        self._sub = "ball"
        self._current = "behavior"
        self.title.setText("灵动球")
        self.back_btn.setVisible(True)
        self._slide_to(self._ball_idx, 1)

    def _page_music(self):
        self.playlist_btn = PillButton("选择文件夹", height=28)
        self.playlist_btn.clicked.connect(self._choose_playlist)
        self.playlist_info = Label("", 11.5, level=3)
        self._refresh_playlist()
        row = hbox(self.playlist_btn, (self.playlist_info, 1), spacing=6)
        return self._wrap(Label("播放列表来源", 12, level=2), row, None)

    def _page_system(self):
        b_edit = PillButton("编辑配置", height=28)
        b_edit.clicked.connect(self.cb["edit_config"])
        b_reload = PillButton("重载配置", height=28)
        b_reload.clicked.connect(self.cb["reload"])
        b_data = PillButton("数据目录", height=28)
        b_data.clicked.connect(self.cb["data_dir"])
        self.t_remember = Toggle("记忆上次位置", bool(self.cb.get("get_remember_pos", lambda: False)()), width=152)
        self.t_remember.changed.connect(self._on_remember_pos)
        self.t_dev = Toggle("开发者模式", bool(self.cb.get("get_dev_enabled", lambda: False)()), width=152)
        self.t_dev.changed.connect(self._on_dev_toggle)
        # UPDATE_IN_SYSTEM: 软件更新入口放到「系统」页
        self.update_entry = CategoryRow("__update__", "软件更新", "update", "检查更新 · 下载最新版")
        self.update_entry.clicked.connect(lambda _cid: self._open_update_settings())
        # REPORT_ISSUE: 报告问题入口放到「系统」页（软件更新上方）
        self.report_entry = CategoryRow("__report__", "报告问题", "report", "反馈 Bug · 功能建议 · 附带诊断信息")
        self.report_entry.clicked.connect(lambda _cid: self._open_report_settings())
        # ONBOARDING: 首次引导入口 + 恢复默认设置（重置后会重新触发引导）
        self.guide_entry = CategoryRow("__guide__", "使用引导", "info", "重新查看首次启动引导")
        self.guide_entry.clicked.connect(lambda _cid: self.cb.get("show_onboarding", lambda: None)())
        self.reset_btn = PillButton("恢复默认设置", height=28)
        self.reset_btn.clicked.connect(lambda: self.cb.get("reset_config", lambda: None)())
        # PRESET_IMPORT_EXPORT: 设置预设 JSON 导入 / 导出入口
        b_export_preset = PillButton("导出设置预设 JSON", height=28)
        b_export_preset.clicked.connect(self._export_preset_dialog)
        b_import_preset = PillButton("导入设置预设 JSON", height=28)
        b_import_preset.clicked.connect(self._import_preset_dialog)
        self.preset_status = Label("", 11.5, level=3, wrap=True)
        st = self.cb.get("get_preset_status", lambda: None)()
        if isinstance(st, (list, tuple)) and len(st) == 2:
            self._set_preset_status(bool(st[0]), str(st[1]))
        return self._wrap(self.guide_entry, self.report_entry, self.update_entry,
                          Label("预设导入 / 导出（JSON）", 12, level=2),
                          _Para("把当前设置导出为 JSON 预设，可在其他设备导入并自动应用；"
                                "导入前会自动备份当前配置，设备专属路径不会写入预设。预设中的 API Key 为明文，请勿公开分享。",
                                11.5, 3),
                          hbox(b_export_preset, b_import_preset, None, spacing=6),
                          self.preset_status,
                          Label("维护", 12, level=2),
                          hbox(b_edit, b_reload, b_data, None, spacing=6),
                          Label("高级", 12, level=2), self.t_remember, self.t_dev,
                          hbox(self.reset_btn, None, spacing=6), None)

    def _set_preset_status(self, ok: bool, text: str):
        box = getattr(self, "preset_status", None)
        if box is None:
            return
        box.set_color(QtGui.QColor("#30d158") if ok else QtGui.QColor("#ff6b6b"))
        box.setText(text or "")

    @staticmethod
    def _preset_dir() -> str:
        home = os.path.expanduser("~")
        docs = os.path.join(home, "Documents")
        return docs if os.path.isdir(docs) else home

    def _export_preset_dialog(self):
        from ..core.version import VERSION
        default = os.path.join(self._preset_dir(), f"whisland-preset-v{VERSION}-{time.strftime('%Y%m%d')}.json")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(None, "导出设置预设", default, "JSON 预设文件 (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        ok, msg = self.cb.get("export_settings_preset", lambda p: (False, "导出功能不可用"))(path)
        self._set_preset_status(bool(ok), str(msg))
        if self.cb.get("set_preset_status"):
            self.cb["set_preset_status"](bool(ok), str(msg))

    def _import_preset_dialog(self):
        default_dir = self._preset_dir()
        path, _ = QtWidgets.QFileDialog.getOpenFileName(None, "导入设置预设", default_dir,
                                                       "JSON 预设文件 (*.json);;所有文件 (*)")
        if not path:
            return
        ok, msg = self.cb.get("import_settings_preset", lambda p: (False, "导入功能不可用"))(path)
        if not ok:
            self._set_preset_status(False, str(msg))
            if self.cb.get("set_preset_status"):
                self.cb["set_preset_status"](False, str(msg))
        # 成功时由应用层刷新设置面板并在新的系统页显示结果
        else:
            self._set_preset_status(True, str(msg))

    def _open_update_settings(self):
        """UPDATE_IN_SYSTEM: 系统 → 软件更新 子页。"""
        self._sub = "update"
        self._current = "system"
        self.title.setText("软件更新")
        self.back_btn.setVisible(True)
        self._slide_to(self._update_idx, 1)
        # UPDATE_INSTALL: 每次进入更新页都重新核对已下载的安装包，可再次提示安装
        self._update_prompt_shown = False
        if not getattr(self, "_update_checked", False):
            QtCore.QTimer.singleShot(120, lambda: self._check_update(True))
        elif getattr(self, "_update_release", None) is not None and not self._update_downloading:
            QtCore.QTimer.singleShot(120, self._apply_update_state_after_check)

    # ---------- 报告问题 ----------
    def _open_report_settings(self):
        """REPORT_ISSUE: 系统 → 报告问题 子页。"""
        self._sub = "report"
        self._current = "system"
        self.title.setText("报告问题")
        self.back_btn.setVisible(True)
        self._slide_to(self._report_idx, 1)

    def _page_report(self):
        """REPORT_ISSUE: 报告问题——填写问题后打开 GitHub 新建 Issue 页面（自动带入标题与正文），并支持复制 / 本地留存。"""
        from ..core.version import REPO_URL
        self._report_url = None
        self.report_type = Segmented(["Bug 反馈", "功能建议", "其他问题"], height=30)
        self.report_type.setFixedWidth(360)
        self.report_title = LineEdit("一句话概括问题（可选）")
        self.report_title.setFixedHeight(36)
        self.report_title.set_radius(14)
        self.report_desc = QtWidgets.QPlainTextEdit()
        self.report_desc.setPlaceholderText("详细描述问题：发生了什么、如何复现、期望结果是什么…")
        self.report_desc.setFixedHeight(150)
        self.report_desc.setFont(ui_font(13))
        self.report_desc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.report_desc.setProperty("wants_focus", True)
        self.t_report_diag = Toggle("附带诊断信息（版本、系统环境与最近日志）", True)
        self.t_report_diag.setFixedHeight(28)
        self.t_report_diag.setMinimumWidth(0)
        self.t_report_diag.setMaximumWidth(16777215)
        self.t_report_diag.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                         QtWidgets.QSizePolicy.Policy.Fixed)
        self.report_submit = PillButton("在 GitHub 提交", G.OPEN, height=32, primary=True, glass=True)
        self.report_submit.setMinimumWidth(184)
        self.report_submit.clicked.connect(self._report_submit)
        self.report_copy = PillButton("复制报告", G.COPY, height=32, glass=True)
        self.report_copy.clicked.connect(self._report_copy)
        self.report_status = Label("", 11.5, level=3, wrap=True)
        self._report_edit_style()
        theme.changed.connect(self._report_edit_style)
        page = self._wrap(
            _Para("遇到 Bug 或有改进建议？填写下面的内容后点「在 GitHub 提交」，会在浏览器打开 GitHub 新建 Issue "
                  "页面并自动填入标题与正文；同时会在 data/reports/ 保存一份本地副本。日志中的密钥类字段会自动打码。", 11.5, 3),
            Label("问题类型", 12, level=2),
            self.report_type,
            Label("问题标题", 12, level=2),
            self.report_title,
            Label("问题描述", 12, level=2),
            self.report_desc,
            self.t_report_diag,
            hbox(self.report_submit, self.report_copy, None, spacing=8),
            self.report_status,
            Label(f"反馈仓库：{REPO_URL.replace('https://', '')} · GitHub Issues", 11, level=3),
            None,
        )
        return self._scroll_wrap(page)

    def _report_edit_style(self):
        e = getattr(self, "report_desc", None)
        if e is None:
            return
        try:
            e.setStyleSheet(
                f"QPlainTextEdit{{background:{theme.qss_color(theme.card())};border:none;border-radius:14px;"
                f"padding:10px 14px;color:{theme.qss_color(theme.text())};"
                "selection-background-color:rgba(79,140,255,120)}"
                "QScrollBar:vertical{width:6px;background:transparent}"
                f"QScrollBar::handle:vertical{{background:{theme.qss_color(theme.text(0.25))};border-radius:3px}}"
                "QScrollBar::add-line,QScrollBar::sub-line{height:0}")
            pal = e.palette()
            pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, theme.text3())
            e.setPalette(pal)
        except RuntimeError:
            pass

    def _report_diagnostics(self) -> str:
        import platform
        import PySide6
        from ..core.config import cfg as _cfg, DATA_DIR
        from ..core.version import VERSION, BUILD_DATE
        lines = [
            f"- 应用版本：v{VERSION} · {BUILD_DATE}",
            f"- 系统：{platform.platform()}",
            f"- Python：{platform.python_version()} · PySide6 {PySide6.__version__}",
            f"- 主题：{_cfg.get('island.theme', 'auto')} · 灵动岛样式：{_cfg.get('island.style', 'snap')} · "
            f"展开宽度：{_cfg.get('island.expand_width', 660)}px · 网格：{_cfg.get('dev.grid_step', 20)}px",
        ]
        try:
            log = (DATA_DIR / "wisland.log").read_text(encoding="utf-8", errors="ignore")[-1200:].strip()
        except OSError:
            log = ""
        if log:
            log = re.sub(r"(?i)(api[_-]?key|token|secret|authorization|password)([\"'\s:=]+)([^\s\"'，,]{6,})",
                         r"\1\2***", log)
            lines += ["", "最近日志（截取）", "```", log, "```"]
        return "\n".join(lines)

    def _report_compose(self) -> tuple[str, str, str]:
        typ = ["Bug 反馈", "功能建议", "其他问题"][self.report_type.index]
        title = self.report_title.text().strip()
        desc = self.report_desc.toPlainText().strip()
        if not title:
            title = desc.splitlines()[0][:32] if desc else typ
        parts = [f"**问题类型**：{typ}", "", "### 问题描述", desc]
        if self.t_report_diag.on:
            parts += ["", "### 诊断信息", self._report_diagnostics()]
        return typ, title, "\n".join(parts)

    def _report_set_status(self, text: str, kind: str = "ok"):
        col = {"ok": QtGui.QColor("#30d158"), "err": QtGui.QColor("#ff6b6b"),
               "info": theme.text3()}.get(kind, theme.text3())
        self.report_status.setText(text)
        self.report_status.set_color(col)

    def _open_report_url(self, url: str):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def _report_submit(self):
        desc = self.report_desc.toPlainText().strip()
        if not desc:
            self._report_set_status("请先填写问题描述。", "err")
            self.report_desc.setFocus()
            return
        from ..core.config import DATA_DIR
        from urllib.parse import quote
        typ, title, body = self._report_compose()
        saved = ""
        try:
            folder = DATA_DIR / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / time.strftime("report_%Y%m%d_%H%M%S.md")
            path.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
            saved = str(path)
        except OSError:
            saved = ""
        url = f"https://github.com/Dallas52020/wisland/issues/new?title={quote(title)}&body={quote(body)}"
        self._report_url = url
        self._open_report_url(url)
        tail = f"；本地副本：{saved}" if saved else ""
        self._report_set_status(f"已在浏览器打开 GitHub 新建 Issue 页面（{typ}）{tail}", "ok")

    def _report_copy(self):
        desc = self.report_desc.toPlainText().strip()
        if not desc:
            self._report_set_status("请先填写问题描述。", "err")
            return
        _typ, title, body = self._report_compose()
        QtGui.QGuiApplication.clipboard().setText(f"# {title}\n\n{body}\n")
        self._report_set_status("报告内容已复制到剪贴板，可粘贴到 GitHub Issues 或其他地方。", "ok")

    # ---------- 开发者模式 ----------
    def _apply_dev_visibility(self):
        enabled = bool(self.cb.get("get_dev_enabled", lambda: False)())
        row = getattr(self, "category_rows", {}).get("dev")
        if row is not None:
            row.setVisible(enabled)

    def _on_remember_pos(self, on: bool):
        try:
            self.cb["remember_pos"](bool(on))
            if on:
                self._save_pos()
            else:
                self.cb["win_pos"](None)
        except Exception:  # noqa: BLE001
            pass

    def _save_pos(self):
        """开启「记忆上次位置」时，把当前位置写入配置（重启后恢复）。"""
        try:
            if not bool(self.cb.get("get_remember_pos", lambda: False)()):
                return
            if not self._moved:
                return
            self.cb["win_pos"]([self.x(), self.y()])
        except Exception:  # noqa: BLE001
            pass

    def _on_dev_toggle(self, on: bool):
        try:
            self.cb["dev_enabled"](bool(on))
        except Exception:  # noqa: BLE001
            pass
        self._apply_dev_visibility()

    def _page_version(self):
        """VERSION_PAGE: 版本信息 + 各版本号更新内容（向下滚动查看）。"""
        import platform
        import PySide6
        from ..core.version import (APP_NAME, APP_NAME_EN, VERSION, BUILD_DATE, AUTHOR, REPO_URL,
                                    UPSTREAM_URL, RELEASES)

        def info_row(key: str, value: str):
            return hbox(Label(key, 12, level=3), (Label(value, 12, level=1), 1), spacing=8)

        blocks = [
            Label(f"{APP_NAME} · {APP_NAME_EN}", 16, W.DemiBold),
            Label(f"版本 v{VERSION} · {BUILD_DATE}", 12.5, level=2),
            4,
            info_row("作者", AUTHOR),
            info_row("仓库", REPO_URL.replace("https://", "")),
            info_row("运行环境", f"Python {platform.python_version()} · PySide6 {PySide6.__version__}"),
            info_row("上游项目", UPSTREAM_URL.replace("https://", "")),
            6,
            Label("更新记录", 12, level=2),
        ]
        for rel in RELEASES:
            head = f"{rel['version']} · {rel['date']}" + (" · 当前版本" if rel.get("current") else "")
            blocks.append(Label(head, 13, W.DemiBold))
            blocks.append(_Para("\n".join("· " + n for n in rel["notes"]), 11.5, 2))
        blocks.append(None)
        return self._scroll_wrap(self._wrap(*blocks))

    def _page_update(self):
        """UPDATE_PAGE: 软件更新——检查 GitHub Releases、后台下载安装包、校验并启动覆盖安装。"""
        from ..core.version import VERSION, BUILD_DATE, REPO_URL
        self._update_url = None
        self._update_busy = False
        self._update_checked = False
        # UPDATE_INSTALL: 下载 / 安装状态
        self._update_release = None
        self._update_tag = ""
        self._update_asset = None
        self._update_newer = False
        self._update_downloading = False
        self._update_cancel = None
        self._update_state = {}
        self._update_prompt_shown = False
        self._update_force_next = False
        self._update_dialog = None
        self.update_current_big = Label(f"v{VERSION} · {BUILD_DATE}", 17, W.DemiBold)
        self.update_status = Label("尚未检查更新", 12.5, level=2)
        self.update_progress = _ProgressBar()
        self.update_progress.setVisible(False)
        self.update_progress_text = Label("", 11.5, level=2)
        self.update_progress_text.setVisible(False)
        self.update_btn = PillButton("检查更新", G.REFRESH, height=32, primary=True, glass=True)
        self.update_btn.clicked.connect(lambda: self._check_update(False))
        self.update_page_btn = PillButton("打开发布页", G.OPEN, height=32, glass=True)
        self.update_page_btn.clicked.connect(self._open_release_page)
        self.update_now_btn = PillButton("立即更新", G.DOWN, height=32, primary=True, glass=True)
        self.update_now_btn.clicked.connect(lambda: self._start_update_download())
        self.update_cancel_btn = PillButton("取消下载", G.CLOSE, height=32, glass=True)
        self.update_cancel_btn.clicked.connect(self._cancel_update_download)
        self.update_retry_btn = PillButton("重试下载", G.REFRESH, height=32, glass=True)
        self.update_retry_btn.clicked.connect(lambda: self._start_update_download())
        self.update_install_btn = PillButton("立即安装", G.CHECK, height=32, primary=True, glass=True)
        self.update_install_btn.clicked.connect(self._install_clicked)
        self.update_later_btn = PillButton("稍后安装", height=32, glass=True)
        self.update_later_btn.clicked.connect(self._on_install_later)
        for b in (self.update_now_btn, self.update_cancel_btn, self.update_retry_btn,
                  self.update_install_btn, self.update_later_btn):
            b.setVisible(False)
        self.update_actions = QtWidgets.QWidget()
        self.update_actions.setLayout(hbox(self.update_now_btn, self.update_cancel_btn, self.update_retry_btn,
                                           self.update_install_btn, self.update_later_btn, None,
                                           spacing=8, margins=(0, 0, 0, 0)))
        self.update_actions.setVisible(False)
        self.update_hint = _Para("", 11.5, 3)
        self.update_hint.setVisible(False)
        self.update_ver = Label("—", 13, W.DemiBold)
        self.update_meta = Label("", 11, level=3)
        self.update_notes = _Para("点击「检查更新」获取最新版本信息", 11.5, 2)
        page = self._wrap(
            Label("当前版本", 12, level=2),
            self.update_current_big,
            self.update_status,
            self.update_progress,
            self.update_progress_text,
            hbox(self.update_btn, self.update_page_btn, None, spacing=8),
            self.update_actions,
            self.update_hint,
            8,
            Label("最新版本", 12, level=2),
            self.update_ver,
            self.update_meta,
            self.update_notes,
            8,
            Label(f"更新源：{REPO_URL.replace('https://', '')} · GitHub Releases", 11, level=3),
            None,
        )
        return self._scroll_wrap(page)

    def _set_update_actions(self, now: bool = False, cancel: bool = False, retry: bool = False,
                            install: bool = False, later: bool = False):
        self.update_now_btn.setVisible(bool(now))
        self.update_cancel_btn.setVisible(bool(cancel))
        self.update_retry_btn.setVisible(bool(retry))
        self.update_install_btn.setVisible(bool(install))
        self.update_later_btn.setVisible(bool(later))
        self.update_actions.setVisible(any((now, cancel, retry, install, later)))
        if now:
            self.update_now_btn.set_text("立即更新")

    def _set_update_progress(self, visible: bool, value: float | None = None, text: str = ""):
        self.update_progress.setVisible(bool(visible))
        self.update_progress_text.setVisible(bool(visible))
        if value is not None:
            self.update_progress.set_value(value)
        if text:
            self.update_progress_text.setText(text)

    def _set_update_hint(self, text: str):
        self.update_hint.setText(text or "")
        self.update_hint.setVisible(bool(text))

    def _check_update(self, auto: bool = False):
        if self._update_busy or self._update_downloading:
            return
        self._update_busy = True
        self._update_checked = True
        self.update_status.setText("正在检查更新…")
        self.update_status.set_color(theme.text3())
        self.update_notes.setText("正在连接 GitHub Releases…")
        from ..core.bg import run_bg
        run_bg(_fetch_latest_release, on_done=self._on_update_ok, on_error=self._on_update_fail)

    def _on_update_ok(self, data: dict):
        self._update_busy = False
        from ..core.version import is_newer_release
        from ..core import updater
        tag = str(data.get("tag_name") or "").strip()
        name = str(data.get("name") or tag or "未知版本").strip()
        published = str(data.get("published_at") or "")[:10]
        body = str(data.get("body") or "").strip()
        assets = data.get("assets") or []
        self._update_url = str(data.get("html_url") or "") or "https://github.com/Dallas52020/wisland/releases/latest"
        self._update_release = data
        self._update_tag = tag
        newer = is_newer_release(tag)
        self._update_newer = newer
        self._update_asset = updater.pick_installer_asset(data) if newer else None
        if newer:
            self.update_status.setText(f"发现新版本 {tag or name}")
            self.update_status.set_color(QtGui.QColor("#ff9f0a"))
        else:
            self.update_status.setText("已是最新版本")
            self.update_status.set_color(QtGui.QColor("#30d158"))
            self._update_state = {}
            self._set_update_actions()
            self._set_update_progress(False)
            self._set_update_hint("当前已是最新版本，不会重复下载安装包。")
        self.update_ver.setText(name)
        meta = []
        if tag and tag != name:
            meta.append(tag)
        if published:
            meta.append(f"发布于 {published}")
        if assets:
            meta.append(f"{len(assets)} 个附件")
        if self._update_asset and int(self._update_asset.get("size") or 0) > 0:
            meta.append(f"更新包 {updater.fmt_size(self._update_asset['size'])}")
        self.update_meta.setText(" · ".join(meta) or " ")
        if body:
            if len(body) > 1400:
                body = body[:1400].rstrip() + "…"
            self.update_notes.setText(body)
        else:
            self.update_notes.setText("该版本没有提供更新说明，可打开发布页查看详情。")
        if newer:
            self._apply_update_state_after_check()

    def _apply_update_state_after_check(self):
        """检查完成后，按已保存的下载 / 安装状态恢复页面（可再次提示安装）。"""
        from ..core import updater
        tag = self._update_tag
        if not self._update_asset:
            self._update_state = {}
            self._set_update_actions()
            self._set_update_progress(False)
            self._set_update_status_color(f"发现新版本 {tag}（该版本未提供自动安装程序，请点「打开发布页」手动下载）",
                                          "#ff9f0a")
            self._set_update_hint("可在发布页下载安装程序或完整安装包。")
            return
        state = updater.reconcile_state()
        if state and str(state.get("tag") or "") == tag:
            status = str(state.get("status") or "")
            if status == "downloaded":
                self._update_state = state
                self._show_downloaded_state(state, prompt=not self._update_prompt_shown)
                return
            if status == "installing":
                self._update_state = state
                self._set_update_status_color(f"正在安装 {tag}，安装程序运行中…", "#ff9f0a")
                self._set_update_actions()
                self._set_update_progress(True, 1.0, "安装程序运行中；安装完成后会自动启动新版本")
                self._set_update_hint("如长时间无反应，请查看 data/updates/install.log，或点「打开发布页」手动下载安装程序。")
                return
            if status == "install_failed":
                self._show_install_failed_state(state)
                return
            if status in ("failed", "cancelled", "downloading"):
                if status == "downloading":
                    state = {**state, "status": "cancelled", "error": "上次下载被中断"}
                self._show_retry_state(state)
                return
        self._update_state = {}
        self._update_force_next = False
        self._set_update_progress(False)
        self._set_update_actions(now=True)
        self._set_update_hint("点击「立即更新」将在后台下载最新版安装程序（约 34 MB），下载完成后询问是否立即安装。")

    def _set_update_status_color(self, text: str, color: str | None = None):
        self.update_status.setText(text)
        self.update_status.set_color(QtGui.QColor(color) if color else None)

    def _show_retry_state(self, state: dict):
        from ..core import updater
        status = str(state.get("status") or "")
        partial = Path(str(state.get("temp_path") or ""))
        if status == "cancelled":
            extra = "" if not state.get("error") else f"（{state.get('error')}）"
            pct = ""
            try:
                size = int(state.get("size") or 0)
                if partial.is_file() and size > 0:
                    pct = f"，已下载 {min(99, int(partial.stat().st_size * 100 / size))}%"
            except OSError:
                pct = ""
            self._set_update_status_color(f"下载已取消{extra}{pct}，可继续下载", "#ff9f0a")
            self._set_update_progress(False)
            self._set_update_hint("已下载的部分保留在 data/updates，点击「继续下载」将从断点续传。")
            self._set_update_actions(retry=True)
            self.update_retry_btn.set_text("继续下载")
            return
        err = str(state.get("error") or "下载失败")
        if not err.startswith("下载失败"):
            err = f"下载失败：{err}"
        self._set_update_status_color(err, "#ff6b6b")
        self._set_update_progress(False)
        self._set_update_hint("已保留下载记录与临时文件；点击「重试下载」支持断点续传，或点「打开发布页」手动下载。")
        self._set_update_actions(retry=True)
        self.update_retry_btn.set_text("重试下载")

    def _show_downloaded_state(self, state: dict, prompt: bool = False):
        from ..core import updater
        self._update_state = state
        self._update_force_next = False
        size = int(state.get("size") or 0)
        if str(state.get("status") or "") != "install_failed":
            self._set_update_status_color(f"新版本 {state.get('tag')} 更新包已下载完成", "#30d158")
        self.update_install_btn.set_text("立即安装")
        self.update_retry_btn.set_text("重试下载")
        self._set_update_progress(
            True, 1.0,
            f"下载完成 · {state.get('installer_name')} · {updater.fmt_size(size)} · 完整性校验通过")
        self._set_update_actions(install=True, later=True)
        self._set_update_hint("安装包已保存到 data/updates。点击「立即安装」将退出灵动小鲸并启动安装程序覆盖旧版本"
                              "（保留 config.json 与 data/）；选择「稍后安装」会保留安装包，下次进入本页可再次安装。")
        if prompt and not self._update_prompt_shown:
            self._show_install_dialog(state)

    def _show_install_failed_state(self, state: dict):
        self._update_state = state
        self._update_force_next = True
        err = str(state.get("error") or "安装失败")
        self._set_update_status_color(f"安装失败：{err}", "#ff6b6b")
        self._set_update_progress(False)
        self.update_install_btn.set_text("重试安装")
        self.update_retry_btn.set_text("重新下载")
        self._set_update_actions(install=True, retry=True)
        self._set_update_hint("安装包仍保留在 data/updates，可点击「重试安装」；若仍失败，请点「重新下载」获取新的安装包，"
                              "或点「打开发布页」手动下载安装程序。")

    def _start_update_download(self, force: bool | None = None):
        from ..core.version import is_newer_release
        from ..core import updater
        if self._update_downloading:
            return
        data = self._update_release
        tag = self._update_tag
        if not data or not tag:
            return
        if not self._update_newer or not is_newer_release(tag):
            self._update_state = {}
            self._set_update_actions()
            self._set_update_progress(False)
            self._set_update_status_color("当前已是最新版本，无需下载更新包", "#30d158")
            self._set_update_hint("已是最新版本，不会重复下载安装包。")
            return
        asset = self._update_asset or updater.pick_installer_asset(data)
        if not asset:
            self._set_update_status_color(f"发现新版本 {tag}（该版本未提供自动安装程序，请点「打开发布页」手动下载）", "#ff9f0a")
            return
        self._update_asset = asset
        if force is None:
            force = bool(self._update_force_next)
        self._update_force_next = False
        self._update_downloading = True
        cancel = threading.Event()
        self._update_cancel = cancel
        self.update_cancel_btn.set_text("取消下载")
        self._set_update_actions(cancel=True)
        self._set_update_status_color(f"正在下载更新包 {tag}…")
        self._set_update_progress(True, 0.0, "正在下载更新包 0%…")
        self._set_update_hint("下载在后台进行，可继续使用其他设置页面；可随时点「取消下载」。")
        from ..core.bg import run_bg, ui as ui_call
        stamp = {"last": 0.0}

        def _progress(loaded, total):
            now = time.perf_counter()
            if now - stamp["last"] < 0.1 and (not total or loaded < total):
                return
            stamp["last"] = now
            ui_call(lambda l=loaded, t=total: self._on_download_progress(l, t))

        def _done(res):
            self._update_downloading = False
            self._update_cancel = None
            self._on_download_done(res)

        def _err(e):
            self._update_downloading = False
            self._update_cancel = None
            self._on_download_error(e)

        run_bg(updater.download_installer, asset, tag, str(data.get("name") or ""), _progress, cancel,
               str(data.get("html_url") or ""), 2, bool(force), on_done=_done, on_error=_err)

    def _on_download_progress(self, loaded, total):
        if not self._update_downloading:
            return
        from ..core import updater
        loaded = int(loaded or 0)
        total = int(total or 0)
        if total > 0:
            frac = max(0.0, min(1.0, loaded / total))
            self.update_progress.set_value(frac)
            self.update_progress_text.setText(
                f"正在下载更新包 {frac * 100:.0f}% · {updater.fmt_size(loaded)} / {updater.fmt_size(total)}")
        else:
            self.update_progress.set_value(0.0)
            self.update_progress_text.setText(f"正在下载更新包 · 已下载 {updater.fmt_size(loaded)}")

    def _cancel_update_download(self):
        if not self._update_downloading or self._update_cancel is None:
            return
        self._update_cancel.set()
        self.update_cancel_btn.set_text("正在取消…")

    def _on_download_done(self, state: dict):
        self._update_state = state or {}
        self._update_force_next = False
        self._show_downloaded_state(self._update_state, prompt=not self._update_prompt_shown)

    def _on_download_error(self, err):
        from ..core import updater
        self._update_state = updater.load_state()
        if isinstance(err, updater.UpdateCancelled):
            self._show_retry_state({**self._update_state, "status": "cancelled", "error": ""})
            return
        if isinstance(err, updater.UpdateIntegrityError):
            self._set_update_status_color(str(err), "#ff6b6b")
            self._set_update_progress(False)
            self._set_update_hint("已删除损坏的安装包；可点击「重试下载」重新获取，或点「打开发布页」手动下载。")
            self._set_update_actions(retry=True)
            self.update_retry_btn.set_text("重试下载")
            return
        self._show_retry_state({**self._update_state, "status": "failed",
                                "error": str(self._update_state.get("error") or err)})

    def _clear_update_dialog(self, dlg):
        if self._update_dialog is dlg:
            self._update_dialog = None

    def _show_install_dialog(self, state: dict):
        from ..core import updater
        from .confirm import ConfirmDialog
        prev = self._update_dialog
        if prev is not None:
            try:
                prev.close()
            except RuntimeError:
                pass
        self._update_prompt_shown = True
        size = int(state.get("size") or 0)
        tag = str(state.get("tag") or self._update_tag or "")
        text = (f"最新版本 {tag} 已下载完成，是否现在安装？\n\n"
                f"安装包：{state.get('installer_name') or ''}\n"
                f"大小：{updater.fmt_size(size)} · 完整性校验通过\n\n"
                "点击「立即安装」后灵动小鲸会退出并启动安装程序覆盖旧版本，配置与用户数据会保留。\n"
                "选择「稍后安装」将保留已下载的安装包，下次进入本页可再次安装。")
        dlg = ConfirmDialog(self, "安装更新", text, confirm_text="立即安装", cancel_text="稍后安装")
        dlg.confirmed.connect(lambda st=state: self._install_update(st))
        dlg.cancelled.connect(self._on_install_later)
        dlg.closed.connect(lambda d=dlg: self._clear_update_dialog(d))
        self._update_dialog = dlg
        dlg.show_centered()

    def _install_clicked(self):
        state = self._update_state or {}
        if state:
            self._show_install_dialog(state)

    def _on_install_later(self):
        state = self._update_state or {}
        tag = str(state.get("tag") or self._update_tag or "")
        if state and str(state.get("status") or "") == "downloaded":
            self._set_update_status_color(f"已下载 {tag} 安装包（已选择稍后安装）", "#ff9f0a")
            self._set_update_hint("安装包已保留在 data/updates，可随时点击「立即安装」；退出或重启软件不会删除。")
            self._set_update_actions(install=True, later=True)

    def _install_update(self, state: dict):
        from ..core import updater
        path = str(state.get("file_path") or "")
        size = int(state.get("size") or 0)
        sha = str(state.get("sha256") or "")
        ok, reason = updater.verify_file(path, size, sha)
        if not ok:
            self._set_update_status_color(f"安装包校验失败：{reason}", "#ff6b6b")
            self._set_update_progress(False)
            self._set_update_hint("已下载的安装包可能已损坏，请点击「重新下载」获取新的安装包。")
            self.update_retry_btn.set_text("重新下载")
            self._update_force_next = True
            self._set_update_actions(retry=True)
            return
        res = self.cb.get("install_update", lambda p, t="": (False, "当前环境不支持自动安装"))(
            path, str(state.get("tag") or ""))
        if isinstance(res, (tuple, list)) and len(res) == 2:
            ok2, msg2 = bool(res[0]), str(res[1])
        else:
            ok2, msg2 = bool(res), "无法启动安装程序"
        if not ok2:
            self._set_update_status_color(f"安装失败：{msg2}", "#ff6b6b")
            self._set_update_hint("可点击「重试安装」重试，或点「打开发布页」手动下载安装程序。")
            self.update_install_btn.set_text("重试安装")
            self._set_update_actions(install=True, later=True)
            return
        self._set_update_status_color("正在退出并启动安装程序，请稍候…", "#ff9f0a")
        self._set_update_progress(True, 1.0, "正在启动安装程序…")
        self._set_update_actions()
        self._set_update_hint("安装完成后会自动启动新版本；如未自动启动，请手动打开灵动小鲸。")

    def _on_update_fail(self, err):
        self._update_busy = False
        api_err = getattr(err, "api_err", err)
        kind, detail = _classify_fetch_error(api_err)
        if isinstance(err, _UpdateCheckError):
            _fkind, fdetail = _classify_fetch_error(err.feed_err)
            detail = f"{detail}；备用 Atom 通道：{fdetail}"
        status = {
            "rate_limit": "检查更新失败（GitHub API 限流）",
            "timeout": "检查更新失败（连接 GitHub 超时）",
            "network": "检查更新失败（网络不可用或无法访问 GitHub）",
            "http": "检查更新失败（GitHub 返回 HTTP 错误）",
        }.get(kind, "检查更新失败")
        self.update_status.setText(status)
        self.update_status.set_color(QtGui.QColor("#ff6b6b"))
        self.update_notes.setText(f"错误详情：{detail}。可点「打开发布页」在浏览器中查看。")

    def _open_release_page(self):
        url = self._update_url or "https://github.com/Dallas52020/wisland/releases/latest"
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def _page_dev(self):
        self.dev_info = Label("—", 11, level=2, wrap=True)
        self.dev_timer = QtCore.QTimer(self)
        self.dev_timer.setInterval(1000)
        self.dev_timer.timeout.connect(self._refresh_dev_info)
        self._refresh_dev_info()
        self.dev_timer.start()
        self.t_grid = Toggle("网格系统", bool(self.cb.get("get_grid_on", lambda: False)()))
        self.t_grid.changed.connect(self._on_grid_toggle)
        self.t_grid.setFixedHeight(28)
        self.t_grid.setMinimumWidth(0)
        self.t_grid.setMaximumWidth(16777215)
        self.t_grid.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                  QtWidgets.QSizePolicy.Policy.Fixed)
        self.t_pet_border = Toggle("形象占位边框", bool(self.cb.get("get_pet_border", lambda: True)()))
        self.t_pet_border.changed.connect(lambda on: self.cb.get("pet_border", lambda _: None)(bool(on)))
        self.t_pet_border.setFixedHeight(28)
        self.t_pet_border.setMinimumWidth(0)
        self.t_pet_border.setMaximumWidth(16777215)
        self.t_pet_border.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                                        QtWidgets.QSizePolicy.Policy.Fixed)
        self.grid_spin = QtWidgets.QSpinBox()
        self.grid_spin.setRange(4, 64)
        self.grid_spin.setValue(int(self.cb.get("get_grid_step", lambda: 16)()))
        self.grid_spin.setSuffix(" px")
        col = theme.text(0.9).name()
        self.grid_spin.setStyleSheet(
            "QSpinBox{background:rgba(128,128,128,28);color:" + col +
            ";border:1px solid rgba(128,128,128,60);border-radius:6px;padding:2px 6px;min-width:64px;}" +
            "QSpinBox::up-button,QSpinBox::down-button{width:14px;}")
        self.grid_spin.valueChanged.connect(self.cb["grid_step"])
        b_log = PillButton("查看日志", height=28)
        b_log.clicked.connect(self.cb["open_log"])
        b_edit = PillButton("编辑配置", height=28)
        b_edit.clicked.connect(self.cb["edit_config"])
        b_restart = PillButton("重启程序", height=28)
        b_restart.clicked.connect(self.cb["restart"])
        # DEV_TEST_CENTER: 测试与引导工具集中放在开发者入口（仅内测 / 测试 / 开发验证）
        self.onboarding_state = Label("", 11.5, level=2, wrap=True)
        b_rerun = PillButton("重跑引导界面", height=28)
        b_rerun.clicked.connect(self._confirm_rerun_onboarding)
        b_reset_all = PillButton("重置全部配置并重跑引导", height=28)
        b_reset_all.clicked.connect(lambda: self.cb.get("reset_config", lambda: None)())
        self.test_entry = CategoryRow("__test__", "控件测试样张", "sliders", "液态玻璃 开关 / 滑块 / 分段 / 按钮预览")
        self.test_entry.clicked.connect(lambda _cid: self._open_test_settings())
        return self._wrap(
            Label("调试信息", 12, level=2), self.dev_info,
            Label("引导与测试（仅内测 / 开发验证）", 12, level=2),
            _Para("以下功能仅用于内测、测试或开发验证，普通用户无需操作。", 11.5, 3),
            self.onboarding_state,
            self.test_entry,
            hbox(b_rerun, b_reset_all, None, spacing=6),
            Label("界面对齐", 12, level=2),
            self.t_grid,
            self.t_pet_border,
            hbox(Label("网格间距", 12, level=2), self.grid_spin, None, spacing=8),
            Label("工具", 12, level=2),
            hbox(b_log, b_edit, b_restart, None, spacing=6), None)

    def _open_test_settings(self):
        """TRIAL_DEV_SUBPAGE: 开发者 → 控件测试样张 子页（原「测试」一级入口）。"""
        self._sub = "test"
        self._current = "dev"
        self.title.setText("测试")
        self.back_btn.setVisible(True)
        self._slide_to(self._test_idx, 1)

    def _confirm_rerun_onboarding(self):
        """DEV_RERUN_ONBOARDING: 仅重置引导状态并立即重开引导，不改其他已保存设置。

        RERUN_CONFIRM_NONBLOCK: 使用自绘置顶非阻塞确认弹窗，避免原生 QMessageBox
        被置顶设置面板遮挡却阻塞主线程，导致程序看似卡死。
        """
        from .confirm import ConfirmDialog
        msg = ("立即重新运行首次启动引导，方便反复测试展示、跳转、配置保存与完成状态。\n\n"
               "只会清除「引导已完成」状态并重新打开引导，不会清除已保存的主题、外观、快捷键等其他设置。\n"
               "如确实要恢复全部默认配置，请使用「重置全部配置并重跑引导」。")
        prev = getattr(self, "_confirm_dialog", None)
        if prev is not None:
            try:
                prev.close()
            except RuntimeError:
                pass
        dlg = ConfirmDialog(self, "重跑引导界面", msg, confirm_text="重跑引导", cancel_text="取消")
        dlg.confirmed.connect(lambda: self.cb.get("rerun_onboarding", lambda: None)())

        def _closed():
            if getattr(self, "_confirm_dialog", None) is dlg:
                self._confirm_dialog = None

        dlg.closed.connect(_closed)
        self._confirm_dialog = dlg
        dlg.show_centered()

    # ---------- 测试：液态玻璃控件样张（TRIAL_PAGE_01） ----------
    def _page_test(self):
        """照 glisse 试片右栏的形态展示开关 / 滑块 / 分段 / 按钮；只是样张，不接配置。"""
        hint = Label("样张只看形态，不接任何设置", 11, level=3, wrap=True)

        self._t_sw_a = TrialSwitch(True)
        self._t_sw_b = TrialSwitch(True, w=68, h=26, knob_w=40.0, knob_h=24.0,
                                    green="#34c759")
        self._t_sw_c = TrialSwitch(True, w=56, h=22, knob_w=33.0, knob_h=19.0,
                                   green="#30d158")
        self._t_sw_d = TrialSwitch(True, glass_knob=True)
        row_a = hbox(Label("A 基准", 12, level=2), None, self._t_sw_a, spacing=8)
        row_b = hbox(Label("B 拉宽", 12, level=2), None, self._t_sw_b, spacing=8)
        row_c = hbox(Label("C 收小", 12, level=2), None, self._t_sw_c, spacing=8)
        row_d = hbox(Label("D 玻璃拨钮", 12, level=2), None, self._t_sw_d, spacing=8)

        self._t_slider = TrialSlider(0.55)
        self._t_val = Label("55%", 11.5, level=3, num=True)
        self._t_slider.moved.connect(self._on_trial_slider)
        sl_row = hbox(Label("透明度", 12), (self._t_slider, 1), self._t_val, spacing=8)

        self._t_seg = TrialSegmented(["关", "轻", "中", "重", "极重"])
        self._t_seg.set_index(2, animate=False)
        self._t_seg.setMinimumWidth(0)

        btns = hbox(TrialButton("应用这张", TrialButton.FILLED),
                    TrialButton("重置", TrialButton.SECONDARY), None, spacing=8)

        return self._wrap(Label("液态玻璃试片", 12, level=2), hint,
                          Label("开关", 12, level=2), row_a, row_b, row_c, row_d,
                          Label("滑块", 12, level=2), sl_row,
                          Label("分段", 12, level=2), self._t_seg,
                          Label("按钮", 12, level=2), btns, None)

    def _on_trial_slider(self, v: float):
        self._t_val.setText(f"{round(v * 100)}%")

    def _refresh_dev_info(self):
        try:
            self.dev_info.setText(str(self.cb.get("get_debug_info", lambda: "—")()))
        except Exception:  # noqa: BLE001
            self.dev_info.setText("读取失败")
        try:
            state_box = getattr(self, "onboarding_state", None)
            if state_box is not None:
                state = str(self.cb.get("get_onboarding_status", lambda: "—")())
                state_box.setText(f"当前引导状态：{state}")
        except Exception:  # noqa: BLE001
            pass

    def _on_grid_toggle(self, on: bool):
        try:
            self.cb["grid_on"](bool(on))
        except Exception:  # noqa: BLE001
            pass

    # ---------- 两级导航 + Apple 式滑入（内置动画，可打断） ----------
    def _slide_to(self, index: int, direction: int, done=None):
        """内容从侧边滑入并淡显；窗口纹丝不动。随时可打断，从当前画面值接着动。"""
        span = max(20.0, self.stack.width() * 0.12)
        old = getattr(self, "_slide_group", None)
        cur_x, cur_op = direction * span, 0.0
        if old is not None:
            old.stop()
            opage = getattr(old, "_page", None)
            oeff = getattr(old, "_eff", None)
            if opage is not None:
                px = opage.pos().x()
                if abs(px) > 0.5 and px * direction > 0:
                    cur_x = float(px)
                cur_op = oeff.opacity() if oeff is not None else 1.0
                opage.setGraphicsEffect(None)
                opage.move(0, 0)
        self.stack.setCurrentIndex(index)
        page = self.stack.widget(index)
        page.setGraphicsEffect(None)
        page.move(int(cur_x), 0)
        eff = QtWidgets.QGraphicsOpacityEffect(page)
        eff.setOpacity(cur_op)
        page.setGraphicsEffect(eff)
        pos = QtCore.QPropertyAnimation(page, b"pos")
        pos.setDuration(280)
        pos.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        pos.setStartValue(QtCore.QPoint(int(cur_x), 0))
        pos.setEndValue(QtCore.QPoint(0, 0))
        op = QtCore.QPropertyAnimation(eff, b"opacity")
        op.setDuration(280)
        op.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        op.setStartValue(cur_op)
        op.setEndValue(1.0)
        group = QtCore.QParallelAnimationGroup(self)
        group.addAnimation(pos)
        group.addAnimation(op)
        group._page = page
        group._eff = eff
        self._slide_group = group
        group.finished.connect(lambda: self._slide_finish(page, eff, done))
        self.update()  # ANIM_GHOST: 动画帧连同顶层窗口重绘
        group.start()

    def _slide_finish(self, page, eff, done=None):
        g = getattr(self, "_slide_group", None)
        if g is not None and getattr(g, "_page", None) is page:
            page.move(0, 0)
            page.setGraphicsEffect(None)
            self._slide_group = None
        if done is not None:
            done()

    def _set_active_category(self, cid: str | None):
        for key, row in getattr(self, "category_rows", {}).items():
            row.set_active(key == cid)

    def _open_category(self, cid: str):
        titles = {c[0]: c[1] for c in CATEGORIES}
        ids = [c[0] for c in CATEGORIES]
        idx = ids.index(cid) + 1
        self._sub = None
        self._current = cid
        self.title.setText(titles[cid])
        self.back_btn.setVisible(False)
        self._set_active_category(cid)
        self._slide_to(idx, 1)
        if cid == "mount":
            self._refresh_mount_toggles()
        if cid == "update" and not getattr(self, "_update_checked", False):
            QtCore.QTimer.singleShot(120, lambda: self._check_update(True))

    def _open_island_settings(self):
        """ISLAND_SETTINGS_SUBPAGE: 外观 → 灵动岛 子页。"""
        self._sub = "island"
        self._current = "appearance"
        self.title.setText("灵动岛")
        self.back_btn.setVisible(True)
        self._slide_to(self._island_settings_idx, 1)

    def _open_button_settings(self):
        """CONTAINER_BUTTON_SUBPAGE: 外观 → 按钮（最小容器）子页。"""
        self._sub = "button"
        self._current = "appearance"
        self.title.setText("按钮")
        self.back_btn.setVisible(True)
        self._slide_to(self._button_idx, 1)

    def _open_capsule_settings(self):
        """CONTAINER_CAPSULE_SUBPAGE: 外观 → 胶囊（中等容器）子页。"""
        self._sub = "capsule"
        self._current = "appearance"
        self.title.setText("胶囊")
        self.back_btn.setVisible(True)
        self._slide_to(self._capsule_idx, 1)

    def _open_card_settings(self):
        """CARD_SETTINGS_SUBPAGE: 外观 → 卡片 子页。"""
        self._sub = "card"
        self._current = "appearance"
        self.title.setText("卡片")
        self.back_btn.setVisible(True)
        self._slide_to(self._card_idx, 1)

    def _open_appearance_pages(self):
        """APPEARANCE_PAGES_SUBPAGE: 外观 → 页面 子页。"""
        self._sub = "page"
        self._current = "appearance"
        self.title.setText("页面")
        self.back_btn.setVisible(True)
        self._slide_to(self._ap_page_idx, 1)

    def _go_root(self):
        if self._sub in ("island", "card", "page", "button", "capsule"):
            self._sub = None
            self._current = "appearance"
            self.title.setText("外观")
            self.back_btn.setVisible(False)
            self._set_active_category("appearance")
            ids = [c[0] for c in CATEGORIES]
            self._slide_to(ids.index("appearance") + 1, -1)
            return
        if self._sub in ("update", "report"):
            self._sub = None
            self._current = "system"
            self.title.setText("系统")
            self.back_btn.setVisible(False)
            self._set_active_category("system")
            ids = [c[0] for c in CATEGORIES]
            self._slide_to(ids.index("system") + 1, -1)
            return
        if self._sub == "test":
            self._sub = None
            self._current = "dev"
            self.title.setText("开发者")
            self.back_btn.setVisible(False)
            self._set_active_category("dev")
            ids = [c[0] for c in CATEGORIES]
            self._slide_to(ids.index("dev") + 1, -1)
            return
        if self._sub == "ball":
            self._sub = None
            self._current = "behavior"
            self.title.setText("行为")
            self.back_btn.setVisible(False)
            self._set_active_category("behavior")
            ids = [c[0] for c in CATEGORIES]
            self._slide_to(ids.index("behavior") + 1, -1)
            return
        if isinstance(self._sub, str) and self._sub.startswith("func:"):
            self._sub = None
            self._current = "mount"
            self.title.setText("功能挂载")
            self.back_btn.setVisible(False)
            self._set_active_category("mount")
            ids = [c[0] for c in CATEGORIES]
            self._refresh_mount_toggles()
            self._slide_to(ids.index("mount") + 1, -1)
            return
        if self._current is None:
            return
        self._current = None
        self.title.setText("设置")
        self.back_btn.setVisible(False)
        self._set_active_category(None)
        self._slide_to(0, -1)

    def set_bridge_status(self, online: bool):
        if online:
            self.bridge_label.setText("● Harness 已连接")
            self.bridge_label.set_color(QtGui.QColor("#55c98a"))
        else:
            self.bridge_label.setText("● Harness 未连接")
            self.bridge_label.set_color(QtGui.QColor("#8a8a8a"))

    # ---------- 音乐文件夹 ----------
    AUDIO_EXTS = (".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".wma", ".ape")

    def _playlist_dir(self) -> str:
        return str(self.cb.get("get_playlist_dir", lambda: "")() or "")

    def _audio_count(self, d: str) -> int:
        try:
            return sum(1 for n in os.listdir(d)
                       if n.lower().endswith(self.AUDIO_EXTS)
                       and os.path.isfile(os.path.join(d, n)))
        except Exception:  # noqa: BLE001
            return 0

    def _refresh_playlist(self):
        d = self._playlist_dir()
        if not d:
            self.playlist_info.setText("未设置")
            return
        name = os.path.basename(os.path.normpath(d)) or d
        self.playlist_info.setText(f"{name} · {self._audio_count(d)} 首")

    def _choose_playlist(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "选择音乐文件夹", self._playlist_dir())
        if not d:
            return
        self.cb.get("set_playlist_dir", lambda p: None)(d)
        self._refresh_playlist()

    # ---------- 外观 ----------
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
            c.setAlpha(255)   # BLACK_OPAQUE: 纯黑主题设置面板完全不透明，避免浅色控件透出桌面
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.rim_top(), 1))
        p.setBrush(c)
        p.drawRoundedRect(r, 28, 28)  # iPhone 大圆角

    # ---------- 淡入淡出 ----------
    def _fade(self, start: float, end: float, ms: int, after=None):
        self._anim.stop()
        if self._after is not None:
            try:
                self._anim.finished.disconnect(self._after)
            except RuntimeError:
                pass
            self._after = None
        self._anim.setStartValue(start)
        self._anim.setEndValue(end)
        self._anim.setDuration(ms)
        if after is not None:
            self._after = after
            self._anim.finished.connect(after)
        self._anim.start()

    def fade_out(self):
        if not self.isVisible():
            return
        self._save_pos()
        self._fade(self.windowOpacity(), 0.0, 150, self.hide)

    def toggle(self, anchor=None):
        """再次点击齿轮时收起；否则弹出/聚焦。"""
        if self.isVisible() and self.windowOpacity() > 0.99:
            self.fade_out()
        else:
            self.show_below(anchor)

    # ---------- 显示 ----------
    def show_below(self, anchor=None):
        """默认贴屏幕右下角淡入；开启「记忆上次位置」后沿用上次拖动的位置。"""
        if self.isVisible() and self.windowOpacity() > 0.99:
            self.raise_()
            return
        remember = False
        saved = None
        try:
            remember = bool(self.cb["get_remember_pos"]())
        except Exception:  # noqa: BLE001
            remember = False
        try:
            saved = self.cb.get("get_win_pos", lambda: None)()
        except Exception:  # noqa: BLE001
            saved = None
        if remember and saved:
            # WIN_POS_RESTORE: 恢复到上次记住的位置（跨重启），越界时夹回屏幕内
            scr = (QtGui.QGuiApplication.screenAt(QtCore.QPoint(int(saved[0]) + self.width() // 2,
                                                                int(saved[1]) + self.height() // 2))
                   or QtGui.QGuiApplication.primaryScreen())
            avail = scr.availableGeometry()
            x = min(max(int(saved[0]), avail.x()), avail.x() + avail.width() - self.width())
            y = min(max(int(saved[1]), avail.y()), avail.y() + avail.height() - self.height())
            self.move(x, y)
        elif (not remember) or (not self._moved):
            scr = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
            avail = scr.availableGeometry()
            margin = 20  # 到屏幕边缘留 1 格（dev.grid_step）
            self.move(avail.x() + avail.width() - self.width() - margin,
                      avail.y() + avail.height() - self.height() - margin)
        else:
            scr = (QtGui.QGuiApplication.screenAt(self.geometry().center())
                   or QtGui.QGuiApplication.primaryScreen())
            avail = scr.availableGeometry()
            x = min(max(self.x(), avail.x()), avail.x() + avail.width() - self.width())
            y = min(max(self.y(), avail.y()), avail.y() + avail.height() - self.height())
            self.move(x, y)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self._fade(0.0, 1.0, 180)
