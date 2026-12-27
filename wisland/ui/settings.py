# -*- coding: utf-8 -*-
"""设置浮窗：点齿轮弹出，固定在屏幕正中淡入淡出；两级分类导航，iOS 式横向滑动。"""
from __future__ import annotations

import os
import re
import threading
import time
import traceback
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from .anim import Spring, clamp, ease_out
from .compact import (CLOCK_BALL_STYLES, FUNC_NAMES, FUNC_ORDER, WEATHER_DEFAULT_ITEMS, WEATHER_ITEM_IDS,
                      WEATHER_ITEMS, paint_clock_ball)
from .theme import G, W, PALETTES, icon_font, theme, ui_font
from .iosicons import draw_icon
from .widgets import (IconButton, Label, LineEdit, PillButton, ScrollArea, Segmented, Slider, Themed, hbox, painter,
                      repaint_all, vbox)

Qt = QtCore.Qt

def _is_write_blocked(exc) -> bool:
    """T07R2_CORRUPT_GUARD: 是否为配置保护状态下的写盘阻止异常。"""
    try:
        from ..core.config import ConfigWriteBlocked
        return isinstance(exc, ConfigWriteBlocked)
    except Exception:  # noqa: BLE001
        return False


THEME_ORDER = ["black", "dark", "light", "rouge", "sky", "fluid", "auto"]
THEME_LABELS = ["纯黑", "深色", "浅色", "胭脂", "晴空", "流体", "自动"]
EXPAND_ORDER = ["hover", "always", "never"]
EXPAND_LABELS = ["长按", "常驻", "长关"]
STYLE_ORDER = ["snap", "float", "strip"]
STYLE_LABELS = ["吸附", "悬浮", "极简细边"]

# T02_PAGE_REGISTRY: 单一页面注册表 —— 一级分类（固定顺序 01-07；dev 条件显示）
CATEGORIES = [
    ("appearance", "外观", "sun", "主题 · 展开方式"),
    ("home", "主页", "home", "自定义主页显示内容"),
    ("pages", "功能中心", "apps", "页面显示 · 排序 · 音乐来源"),
    ("ball", "灵动球", "mount", "挂载功能 · 时钟与天气显示"),
    ("behavior", "行为", "pointer", "穿透 · 置顶 · 中转站"),
    ("system", "系统", "gear", "更新 · 引导 · 预设 · 关于"),
    ("dev", "开发者", "cpu", "调试 · 日志 · 配置"),
]
CATEGORY_IDS = [c[0] for c in CATEGORIES]
DEV_CATEGORY_ID = "dev"

# 子页注册表：(路由 id, 所属一级分类, 页面标题；路由 id 统一为 "父级:子页")
# T03: 原 appearance:island/card/page 三个独立参数页合并进外观页「高级外观」折叠区，不再保留独立子页。
SUBPAGES = [
    ("system:update", "system", "软件更新"),
    ("system:report", "system", "报告问题"),
    ("system:about", "system", "关于与更新记录"),
]
SUBPAGE_IDS = [s[0] for s in SUBPAGES]
ALL_PAGE_IDS = CATEGORY_IDS + SUBPAGE_IDS

# 页面构建器（单一注册表：路由 id -> SettingsPanel 构建方法名）
PAGE_BUILDERS = [
    ("appearance", "_page_appearance"),
    ("home", "_page_home"),
    ("pages", "_page_pages"),
    ("ball", "_page_ball"),
    ("behavior", "_page_behavior"),
    ("system", "_page_system"),
    ("dev", "_page_dev"),
    ("system:update", "_page_update"),
    ("system:report", "_page_report"),
    ("system:about", "_page_version"),
]

# T02_LEGACY_ROUTES: 旧路由统一转换为新落点（(target_route, anchor)）。
# button/capsule 的旧分类内子页回到外观；test 动态回落到可见开发者页或系统；
# func:* 落到灵动球对应设置区；music 落到功能中心音乐来源（区别于 func:music 音乐挂载）。
LEGACY_ROUTE_MAP = {
    "mount": ("ball", None),
    "behavior:ball": ("ball", None),
    "behavior/ball": ("ball", None),
    # T07_DEV_ROUTES: 旧开发者专属路由别名统一回落（开发者模式关闭时由 resolve_route 回落系统）
    "developer": ("dev", None),
    "developer:test": ("dev", None),
    "developer:debug": ("dev", None),
    "dev:debug": ("dev", None),
    "dev:grid": ("dev", None),
    # T03: island/card/page 深链接 → 外观页自动展开「高级外观」并定位对应参数组
    "island": ("appearance", "adv:island"),
    "card": ("appearance", "adv:card"),
    "page": ("appearance", "adv:page"),
    "button": ("appearance", None),
    "appearance:button": ("appearance", None),
    "appearance:button_container": ("appearance", None),
    "capsule": ("appearance", None),
    "appearance:capsule": ("appearance", None),
    "appearance:capsule_container": ("appearance", None),
    "music": ("pages", "music_source"),
    "music_source": ("pages", "music_source"),
    "version": ("system:about", None),
    "about": ("system:about", None),
    "system:version": ("system:about", None),
    "system:about": ("system:about", None),
    "update": ("system:update", None),
    "system:update": ("system:update", None),
    "report": ("system:report", None),
    "system:report": ("system:report", None),
    "appearance:island": ("appearance", "adv:island"),
    "appearance:card": ("appearance", "adv:card"),
    "appearance:page": ("appearance", "adv:page"),
}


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
    """PAGE_SORT: 功能中心排序行——普通态为开关行，排序态左侧出现拖动点并支持按住拖动。
    T04_HOME_ALWAYS: 主页行不提供显隐开关，仅显示不可交互的「始终显示」文字标识。"""
    toggled = QtCore.Signal(str, bool)
    drag_press = QtCore.Signal(object, QtCore.QPoint)
    drag_move = QtCore.Signal(object, QtCore.QPoint)
    drag_release = QtCore.Signal(object)
    FIXED_LABEL = "始终显示"

    def __init__(self, key: str, title: str, on: bool, parent=None):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.fixed_on = (str(key) == "home")
        self.sorting = False
        self.dragging = False
        self._hover = False
        self.toggle = None
        if not self.fixed_on:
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
        if self.toggle is None:
            self.update()
            return
        off = 28 if self.sorting else 0
        self.toggle.setGeometry(off, 2, max(10, self.width() - off), 28)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def set_sorting(self, on: bool):
        self.sorting = bool(on)
        if self.toggle is not None:
            self.toggle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(on))
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor if on else QtCore.Qt.CursorShape.ArrowCursor)
        self._relayout()
        self.update()

    def enterEvent(self, e):
        self._hover = True
        if self.sorting or self.fixed_on:
            self.update()

    def leaveEvent(self, e):
        self._hover = False
        if self.sorting or self.fixed_on:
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
        if not self.sorting and not self.fixed_on:
            return
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.sorting and (self._hover or self.dragging):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.hover() if not self.dragging else theme.card(1.6))
            p.drawRoundedRect(r, 10, 10)
        if self.sorting:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text(0.82 if self.dragging else 0.42))
            cx = r.x() + 13
            cy = r.center().y()
            for dy in (-5.0, 0.0, 5.0):
                for dx in (-2.5, 2.5):
                    p.drawEllipse(QtCore.QPointF(cx + dx, cy + dy), 1.35, 1.35)
        if self.fixed_on:
            off = 28 if self.sorting else 0
            p.setFont(ui_font(12))
            p.setPen(theme.text(0.9))
            p.drawText(QtCore.QRectF(r.x() + 10 + off, r.y(), r.width() - 106 - off, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
            p.setFont(ui_font(11.5, W.Normal))
            p.setPen(theme.text(0.55 if self.sorting else 0.45))
            p.drawText(QtCore.QRectF(r.x(), r.y(), r.width() - 12, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.FIXED_LABEL)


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
        self._drag_orig_order = None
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
        return {r.key: r.toggle for r in self.rows if r.toggle is not None}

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
            self.cancel_drag()
            self._place_all(False)
        for r in self.rows:
            r.set_sorting(self._sorting)

    def cancel_drag(self):
        """T07_RELOAD_PREP: 取消正在进行的排序拖动并恢复拖动前顺序（不发出 order_changed、不写盘）。"""
        row = self._drag_row
        self._dragging = False
        self._drag_row = None
        if row is not None:
            row.dragging = False
            try:
                row.setCursor(QtCore.Qt.CursorShape.OpenHandCursor if self._sorting
                              else QtCore.Qt.CursorShape.ArrowCursor)
                row.releaseMouse()
            except RuntimeError:
                pass
            row.update()
        if self._drag_orig_order is not None:
            self._order = list(self._drag_orig_order)
        self._drag_orig_order = None
        self._place_all(False)

    def _on_press(self, row: PageSortRow, gp: QtCore.QPoint):
        if not self._sorting:
            return
        self._drag_row = row
        self._drag_orig_order = list(self._order)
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
            self._drag_orig_order = None
            self.order_changed.emit([r.key for r in self._order])
        else:
            self._drag_row = None
            self._drag_orig_order = None


class _BallDragHandle(QtWidgets.QWidget, Themed):
    """T06: 灵动球挂载行左侧六点拖动手柄（沿用现有六点拖动图标设计语言）。"""
    drag_press = QtCore.Signal(object, QtCore.QPoint)
    drag_move = QtCore.Signal(object, QtCore.QPoint)
    drag_release = QtCore.Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self.dragging = False
        self.setFixedSize(22, 28)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self.setMouseTracking(True)
        self.setToolTip("按住拖动排序")
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            e.accept()
            self.drag_press.emit(self, e.globalPosition().toPoint())
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.drag_move.emit(self, e.globalPosition().toPoint())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.drag_release.emit(self)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        if self.dragging:
            c = theme.text(0.82)
        elif self._hover:
            c = theme.text(0.7)
        else:
            c = theme.text(0.42)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        for dy in (-5.0, 0.0, 5.0):
            for dx in (-2.5, 2.5):
                p.drawEllipse(QtCore.QPointF(cx + dx, cy + dy), 1.35, 1.35)


class BallMountRow(QtWidgets.QWidget, Themed):
    """T06: 已挂载功能行——左侧六点拖动手柄 + 标题 + 上移/下移/移除（带悬浮提示）。"""
    move_requested = QtCore.Signal(str, int)
    remove_requested = QtCore.Signal(str)
    drag_press = QtCore.Signal(object, QtCore.QPoint)
    drag_move = QtCore.Signal(object, QtCore.QPoint)
    drag_release = QtCore.Signal(object)
    H = 32

    def __init__(self, fid: str, title: str, index: int, count: int, parent=None):
        super().__init__(parent)
        self.fid = str(fid)
        self.title = str(title)
        self.index = int(index)
        self.count = int(count)
        self.dragging = False
        self.setFixedHeight(self.H)
        self.handle = _BallDragHandle(self)
        self.handle.drag_press.connect(lambda h, gp: self.drag_press.emit(self, gp))
        self.handle.drag_move.connect(lambda h, gp: self.drag_move.emit(self, gp))
        self.handle.drag_release.connect(lambda h: self.drag_release.emit(self))
        self.title_label = Label("", 12, level=1)
        self.up_btn = IconButton(G.UP, 28, 11, "上移")
        self.down_btn = IconButton(G.DOWN, 28, 11, "下移")
        self.remove_btn = IconButton(G.CLOSE, 28, 11, "移除")
        for b in (self.up_btn, self.down_btn, self.remove_btn):
            b.thick = True
            b.GROW = 0.0
        self.up_btn.clicked.connect(lambda: self.move_requested.emit(self.fid, -1))
        self.down_btn.clicked.connect(lambda: self.move_requested.emit(self.fid, 1))
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.fid))
        self.setLayout(hbox(self.handle, self.title_label, None,
                            self.up_btn, self.down_btn, self.remove_btn, spacing=4))
        self.set_index(index, count)
        self._hook_theme()

    def set_index(self, index: int, count: int):
        self.index = int(index)
        self.count = int(count)
        self.title_label.setText(f"{self.index + 1}. {self.title}")
        self.up_btn.setVisible(self.index > 0)
        self.down_btn.setVisible(self.index < self.count - 1)

    def set_dragging(self, on: bool):
        self.dragging = bool(on)
        self.handle.dragging = bool(on)
        self.handle.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor if on
                              else QtCore.Qt.CursorShape.OpenHandCursor)
        self.handle.update()
        self.update()

    def paintEvent(self, e):
        if not self.dragging:
            return
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 0.5, -1, -1.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.hover())
        p.drawRoundedRect(r, 10, 10)


class _BallDropIndicator(QtWidgets.QWidget):
    """T06: 拖动排序目标插入位置指示器（高亮目标槽位 + 插入线，置于行之上）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.hide()

    def paintEvent(self, e):
        lst = self.parentWidget()
        if lst is None or not getattr(lst, "_dragging", False) or getattr(lst, "_drag_row", None) is None:
            return
        n = len(getattr(lst, "_order", []) or [])
        if n <= 0:
            return
        idx = max(0, min(n - 1, int(getattr(lst, "_target_idx", 0))))
        ty = idx * BallMountList.PITCH
        p = painter(self)
        accent = QtGui.QColor(theme.accent)
        slot = QtCore.QRectF(2.0, ty + 1.0, max(10.0, self.width() - 4.0), lst.RH - 2.0)
        fill = QtGui.QColor(accent)
        fill.setAlpha(36)
        p.setBrush(fill)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.drawRoundedRect(slot, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        line_w = max(10.0, self.width() - 16.0)
        # 目标插入位置：槽位上下沿的强调色插入线（位于拖动行外侧/上方，清晰可见）
        p.drawRoundedRect(QtCore.QRectF(8.0, float(max(0, ty - 2)), line_w, 3.0), 1.5, 1.5)
        p.drawRoundedRect(QtCore.QRectF(8.0, float(min(self.height() - 3, ty + lst.RH - 1)), line_w, 3.0),
                          1.5, 1.5)


class BallMountList(QtWidgets.QWidget):
    """T06: 已挂载列表——支持按住手柄拖动排序、实时插入指示、Esc 取消、边缘自动滚动。
    拖动过程中只更新界面预览；松手后若顺序有变化才发出一次 order_changed（由 T05 统一入口单次写盘）。"""
    PITCH = 36
    RH = 32
    order_changed = QtCore.Signal(list)
    move_requested = QtCore.Signal(str, int)
    remove_requested = QtCore.Signal(str)

    def __init__(self, mounted, parent=None):
        super().__init__(parent)
        self.rows: list[BallMountRow] = []
        self._order: list[BallMountRow] = []
        self._drag_row: BallMountRow | None = None
        self._drag_orig_order: list[BallMountRow] | None = None
        self._dragging = False
        self._press_gp = QtCore.QPoint()
        self._last_gp = QtCore.QPoint()
        self._drag_off = 0
        self._target_idx = 0
        self._auto_timer = QtCore.QTimer(self)
        self._auto_timer.setInterval(16)
        self._auto_timer.timeout.connect(self._auto_scroll_tick)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        fids = [str(f) for f in (mounted or [])]
        for i, fid in enumerate(fids):
            row = BallMountRow(fid, FUNC_NAMES.get(fid, fid), i, len(fids), self)
            row.move_requested.connect(self.move_requested.emit)
            row.remove_requested.connect(self.remove_requested.emit)
            row.drag_press.connect(self._on_press)
            row.drag_move.connect(self._on_move)
            row.drag_release.connect(self._on_release)
            self.rows.append(row)
            self._order.append(row)
        self._indicator = _BallDropIndicator(self)
        self.setFixedHeight(max(0, len(self.rows) * self.PITCH - 4))
        self._place_all(False)

    def fids(self) -> list[str]:
        return [r.fid for r in self._order]

    def rows_by_fid(self) -> dict[str, BallMountRow]:
        return {r.fid: r for r in self.rows}

    def _slot_y(self, i: int) -> int:
        return i * self.PITCH

    @staticmethod
    def _stop_anim(row):
        anim = getattr(row, "_pos_anim", None)
        if anim is not None:
            try:
                anim.stop()
            except RuntimeError:
                pass
            try:
                anim.deleteLater()
            except RuntimeError:
                pass
            row._pos_anim = None

    def _animate_row(self, row, target: QtCore.QPoint, ms: int = 140):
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
        self._renumber()
        if self._indicator is not None:
            self._indicator.setGeometry(0, 0, w, max(1, self.height()))
            self._indicator.update()

    def _renumber(self):
        n = len(self._order)
        for i, r in enumerate(self._order):
            r.set_index(i, n)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = max(10, self.width())
        self._indicator.setGeometry(0, 0, w, max(1, self.height()))
        if not self._dragging:
            self._place_all(False)
        else:
            for r in self.rows:
                r.setFixedWidth(w)

    def _on_press(self, row: BallMountRow, gp: QtCore.QPoint):
        if self._drag_row is not None or row not in self._order:
            return
        self._drag_row = row
        self._drag_orig_order = list(self._order)
        self._press_gp = QtCore.QPoint(gp)
        self._last_gp = QtCore.QPoint(gp)
        local = self.mapFromGlobal(gp)
        self._drag_off = local.y() - row.y()
        self._dragging = False
        self._target_idx = self._order.index(row)
        self.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
        try:
            self.grabKeyboard()
        except Exception:  # noqa: BLE001
            pass

    def _on_move(self, row: BallMountRow, gp: QtCore.QPoint):
        if row is not self._drag_row:
            return
        if not self._dragging:
            if abs(gp.y() - self._press_gp.y()) < 4:
                return
            self._dragging = True
            row.set_dragging(True)
            row.raise_()
            self._insure_indicator()
            self._indicator.show()
            self._indicator.raise_()
            self._auto_timer.start()
        self._last_gp = QtCore.QPoint(gp)
        self._update_drag(gp)

    def _insure_indicator(self):
        if self._indicator is None:
            self._indicator = _BallDropIndicator(self)
        self._indicator.setGeometry(0, 0, max(10, self.width()), max(1, self.height()))

    def _update_drag(self, gp: QtCore.QPoint):
        row = self._drag_row
        if row is None:
            return
        n = len(self._order)
        if n <= 0:
            return
        local = self.mapFromGlobal(gp)
        y = local.y() - self._drag_off
        max_y = max(0, (n - 1) * self.PITCH)
        y = int(max(0, min(max_y, y)))
        row.move(0, y)
        idx = int(max(0, min(n - 1, round(y / float(self.PITCH)))))
        cur = self._order.index(row)
        if idx != cur:
            self._order.remove(row)
            self._order.insert(idx, row)
            for i, r in enumerate(self._order):
                if r is row:
                    continue
                self._animate_row(r, QtCore.QPoint(0, self._slot_y(i)))
            self._renumber()
        self._target_idx = self._order.index(row)
        self._insure_indicator()
        self._indicator.raise_()
        self._indicator.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self._drag_row is not None:
            self._cancel_drag()
            e.accept()
            return
        super().keyPressEvent(e)

    def _release_grab(self):
        self._auto_timer.stop()
        try:
            self.releaseKeyboard()
        except Exception:  # noqa: BLE001
            pass

    def _release_row_mouse(self, row):
        if row is None:
            return
        try:
            row.handle.releaseMouse()
            row.releaseMouse()
        except RuntimeError:
            pass

    def _cancel_drag(self):
        """T06_DRAG_CANCEL: Esc 或中断时恢复拖动前顺序，不发出 order_changed、不写盘。"""
        row = self._drag_row
        self._release_grab()
        self._release_row_mouse(row)
        if row is not None:
            row.set_dragging(False)
        if self._drag_orig_order is not None:
            self._order = list(self._drag_orig_order)
        self._drag_row = None
        self._drag_orig_order = None
        self._dragging = False
        self._indicator.hide()
        self._place_all(True)
        self.update()

    def _finish_drag(self):
        row = self._drag_row
        self._release_grab()
        self._release_row_mouse(row)
        if row is None:
            return None
        row.set_dragging(False)
        self._dragging = False
        self._drag_row = None
        self._indicator.hide()
        orig = [r.fid for r in (self._drag_orig_order or self._order)]
        self._drag_orig_order = None
        idx = self._order.index(row) if row in self._order else 0
        self._animate_row(row, QtCore.QPoint(0, self._slot_y(idx)))
        self._renumber()
        self.update()
        new = [r.fid for r in self._order]
        return new if new != orig else None

    def _on_release(self, row: BallMountRow):
        if row is not self._drag_row:
            return
        if not self._dragging:
            self._release_grab()
            self._release_row_mouse(row)
            self._drag_row = None
            self._drag_orig_order = None
            self._indicator.hide()
            return
        changed = self._finish_drag()
        if changed is not None:
            self.order_changed.emit(changed)

    def _find_scroll(self):
        w = self.parentWidget()
        while w is not None:
            if isinstance(w, QtWidgets.QAbstractScrollArea):
                return w
            w = w.parentWidget()
        return None

    def _auto_scroll_tick(self):
        if not self._dragging or self._drag_row is None:
            return
        sc = self._find_scroll()
        if sc is None:
            return
        vp = sc.viewport()
        top = vp.mapToGlobal(QtCore.QPoint(0, 0)).y()
        bottom = top + vp.height()
        margin = 36
        step = 10
        bar = sc.verticalScrollBar()
        old = bar.value()
        new = old
        if self._last_gp.y() < top + margin:
            new = max(bar.minimum(), old - step)
        elif self._last_gp.y() > bottom - margin:
            new = min(bar.maximum(), old + step)
        if new != old:
            bar.setValue(new)
            self._update_drag(self._last_gp)

    def hideEvent(self, e):
        if self._drag_row is not None:
            self._cancel_drag()
        super().hideEvent(e)


class BallCandidateBox(QtWidgets.QWidget):
    """T06: 候选功能横向自适应胶囊按钮容器（按自然宽度从左到右排列，空间不足自动换行）。"""
    add_requested = QtCore.Signal(str)
    HGAP = 8
    VGAP = 8
    BTN_H = 28
    FALLBACK_W = 466

    def __init__(self, parent=None):
        super().__init__(parent)
        self.buttons: dict[str, PillButton] = {}
        self._order: list[str] = []
        self._total_h = 0
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(0)

    def set_candidates(self, fids):
        for b in self.buttons.values():
            b.setParent(None)
            b.deleteLater()
        self.buttons = {}
        self._order = [str(f) for f in (fids or [])]
        for fid in self._order:
            text = f"+ {FUNC_NAMES.get(fid, fid)}"
            btn = PillButton(text, height=self.BTN_H, parent=self)
            btn.thick = True
            btn.GROW = 0.0
            fm = QtGui.QFontMetrics(ui_font(12.5, W.Medium))
            btn.setFixedSize(fm.horizontalAdvance(text) + 26, self.BTN_H)
            btn.clicked.connect(lambda fid=fid: self.add_requested.emit(fid))
            btn.show()
            self.buttons[fid] = btn
        self._relayout()

    def _relayout(self):
        if not self.buttons:
            self._total_h = 0
            self.setFixedHeight(0)
            return
        width = self.width() if self.width() > 20 else self.FALLBACK_W
        x = 0
        y = 0
        for fid in self._order:
            btn = self.buttons.get(fid)
            if btn is None:
                continue
            w = btn.width() if btn.width() > 1 else btn.minimumWidth()
            if x > 0 and x + w > width:
                x = 0
                y += self.BTN_H + self.VGAP
            btn.move(x, y)
            btn.setFixedHeight(self.BTN_H)
            x += w + self.HGAP
        self._total_h = y + self.BTN_H
        self.setFixedHeight(self._total_h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def rows_count(self) -> int:
        ys = {b.y() for b in self.buttons.values()}
        return len(ys)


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


class _CollapseHeader(QtWidgets.QWidget, Themed):
    """T03_COLLAPSE_HEADER: 折叠标题行（整行可点击；方向箭头随展开旋转）。"""

    clicked = QtCore.Signal()

    def __init__(self, title: str, level: int = 0, parent=None):
        super().__init__(parent)
        self.title = title
        self.level = int(level)
        self.angle = 0.0
        self._hover = False
        self.setFixedHeight(42 if self.level == 0 else 38)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.hover())
            p.drawRoundedRect(r, 12, 12)
        font = ui_font(13, W.DemiBold) if self.level == 0 else ui_font(12, W.Medium)
        p.setFont(font)
        p.setPen(theme.text(0.92))
        tx = r.x() + 14
        p.drawText(QtCore.QRectF(tx, r.y(), max(20.0, r.width() - 58), r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        cx, cy = r.right() - 21, r.center().y()
        p.save()
        p.translate(cx, cy)
        p.rotate(float(self.angle))
        draw_icon(p, "chevron_right", QtCore.QRectF(-9, -9, 18, 18), theme.text(0.55))
        p.restore()


class CollapseSection(QtWidgets.QWidget, Themed):
    """T03_COLLAPSE: 两级折叠区域容器（高度 + 透明度轻量动画，可打断；折叠态子控件隐藏/禁用/不可聚焦）。"""

    toggled = QtCore.Signal(bool)

    def __init__(self, title: str, level: int = 0, parent=None, duration: int = 200,
                 content_margins=(12, 2, 6, 10)):
        super().__init__(parent)
        self.level = int(level)
        self.title = title
        self.expanded = False
        self._duration = int(duration)
        self.header = _CollapseHeader(title, self.level, self)
        self.header.clicked.connect(self.toggle)
        self.body = QtWidgets.QWidget(self)
        self.body_layout = vbox(spacing=10, margins=content_margins)
        self.body.setLayout(self.body_layout)
        self._eff = QtWidgets.QGraphicsOpacityEffect(self.body)
        self._eff.setOpacity(0.0)
        self.body.setGraphicsEffect(self._eff)
        self.body.setMaximumHeight(0)
        self.body.setVisible(False)
        self.body.setEnabled(False)
        self._pos_anim = None
        self._op_anim = None
        self._arrow_anim = None
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Maximum)
        self.setLayout(vbox(self.header, self.body, spacing=0, margins=(0, 0, 0, 0)))
        self._hook_theme()

    def _stop_anims(self):
        for a in (self._arrow_anim, self._pos_anim, self._op_anim):
            if a is not None:
                try:
                    a.stop()
                except RuntimeError:
                    pass
        self._arrow_anim = None
        self._pos_anim = None
        self._op_anim = None

    def _set_arrow(self, angle: float):
        self.header.angle = float(angle)
        try:
            self.header.update()
        except RuntimeError:
            pass

    def _drop_focus_from_body(self):
        app = QtWidgets.QApplication.instance()
        fw = app.focusWidget() if app is not None else None
        if fw is None:
            return
        try:
            if fw is self.body or self.body.isAncestorOf(fw):
                self.window().setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            pass

    def _sync_ancestor_layout(self):
        """T03_ANIM_SYNC: 折叠动画每帧同步祖先滚动页内容高度与布局，避免内容高度滞后导致上方控件被压缩重叠。"""
        sc = None
        w = self.parentWidget()
        while w is not None:
            if isinstance(w, ScrollArea):
                sc = w
                break
            w = w.parentWidget()
        if sc is not None:
            try:
                inner = sc.inner
                lay = inner.layout()
                content = None
                if lay is not None and lay.count() > 0:
                    it = lay.itemAt(0)
                    content = it.widget() if it is not None else None
                if content is not None:
                    cl = content.layout()
                    if cl is not None:
                        cl.invalidate()
                        cl.activate()
                    need = max(content.sizeHint().height(), content.minimumSizeHint().height())
                    if content.height() != need:
                        content.resize(content.width(), need)
                    if cl is not None:
                        cl.activate()
                    if lay is not None:
                        lay.invalidate()
                        m = lay.contentsMargins()
                        target_inner = max(sc.viewport().height(), need + m.top() + m.bottom())
                        if inner.height() != target_inner:
                            inner.resize(inner.width(), target_inner)
                        lay.activate()
                        if content.height() != need:
                            content.resize(content.width(), need)
                            if cl is not None:
                                cl.activate()
                if lay is not None:
                    lay.activate()
                bar = sc.verticalScrollBar()
                if bar.value() > bar.maximum():
                    bar.setValue(bar.maximum())
            except RuntimeError:
                pass
        try:
            win = self.window()
            if win is not None and win.layout() is not None:
                win.layout().activate()
        except Exception:  # noqa: BLE001
            pass

    def _notify_layout(self):
        w = self
        for _ in range(8):
            try:
                w.updateGeometry()
            except RuntimeError:
                break
            p = w.parentWidget()
            if p is None:
                break
            w = p
        self._sync_ancestor_layout()

    def _anim_done(self, on: bool, pos):
        if self._pos_anim is not pos:
            return
        self._arrow_anim = None
        self._pos_anim = None
        self._op_anim = None
        if on:
            self.body.setMaximumHeight(16777215)
            self.body.setEnabled(True)
            self.body.setVisible(True)
            self._eff.setOpacity(1.0)
            self._set_arrow(90.0)
        else:
            self._drop_focus_from_body()
            self.body.setMaximumHeight(0)
            self.body.setVisible(False)
            self.body.setEnabled(False)
            self._eff.setOpacity(0.0)
            self._set_arrow(0.0)
        self._notify_layout()

    def set_expanded(self, on: bool, animate: bool = True):
        on = bool(on)
        was = self.expanded
        self.expanded = on
        self._stop_anims()
        body = self.body
        if not animate:
            if on:
                body.setEnabled(True)
                body.setVisible(True)
                body.setMaximumHeight(16777215)
                self._eff.setOpacity(1.0)
                self._set_arrow(90.0)
            else:
                self._drop_focus_from_body()
                body.setMaximumHeight(0)
                body.setVisible(False)
                body.setEnabled(False)
                self._eff.setOpacity(0.0)
                self._set_arrow(0.0)
            self._notify_layout()
            if on != was:
                self.toggled.emit(on)
            return
        if on:
            body.setEnabled(True)
            body.setVisible(True)
            body.setMaximumHeight(16777215)
            try:
                target_h = max(1, int(body.sizeHint().height()))
            except Exception:  # noqa: BLE001
                target_h = max(1, body.height())
            start_h = int(body.maximumHeight())
            if start_h >= 16777215 or start_h < 0:
                start_h = 0
            start_h = max(0, min(start_h, target_h))
            body.setMaximumHeight(start_h)
            op_start, op_end = float(self._eff.opacity()), 1.0
        else:
            self._drop_focus_from_body()
            start_h = int(body.height()) if body.isVisible() else 0
            body.setMaximumHeight(max(0, start_h))
            target_h = 0
            op_start, op_end = float(self._eff.opacity()), 0.0
        ang_start = float(self.header.angle)
        ang_end = 90.0 if on else 0.0
        self._sync_ancestor_layout()
        arrow = QtCore.QVariantAnimation(self)
        arrow.setDuration(self._duration)
        arrow.setStartValue(ang_start)
        arrow.setEndValue(ang_end)
        arrow.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        arrow.valueChanged.connect(lambda v: self._set_arrow(float(v)))
        pos = QtCore.QPropertyAnimation(body, b"maximumHeight", self)
        pos.setDuration(self._duration)
        pos.setStartValue(float(start_h))
        pos.setEndValue(float(target_h))
        pos.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        pos.valueChanged.connect(lambda _v: self._sync_ancestor_layout())
        op = QtCore.QPropertyAnimation(self._eff, b"opacity", self)
        op.setDuration(max(120, self._duration - 40))
        op.setStartValue(float(op_start))
        op.setEndValue(float(op_end))
        op.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._arrow_anim, self._pos_anim, self._op_anim = arrow, pos, op
        pos.finished.connect(lambda on=on, pos=pos: self._anim_done(on, pos))
        arrow.start()
        pos.start()
        op.start()
        if on != was:
            self.toggled.emit(on)

    def toggle(self):
        self.set_expanded(not self.expanded, animate=True)

    def reset_collapsed(self):
        self.set_expanded(False, animate=False)

    def finish_animation(self):
        """T07_RELOAD_PREP: 立即完成当前折叠/展开动画（保留目标展开状态，不改变已展开/收起结果）。"""
        if self._pos_anim is None and self._op_anim is None and self._arrow_anim is None:
            return
        self._stop_anims()
        on = bool(self.expanded)
        body = self.body
        if on:
            body.setEnabled(True)
            body.setVisible(True)
            body.setMaximumHeight(16777215)
            self._eff.setOpacity(1.0)
            self._set_arrow(90.0)
        else:
            self._drop_focus_from_body()
            body.setMaximumHeight(0)
            body.setVisible(False)
            body.setEnabled(False)
            self._eff.setOpacity(0.0)
            self._set_arrow(0.0)
        self._notify_layout()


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

    def set_on(self, on: bool, animate: bool = True):
        """T03_SAVE_FAIL_ROLLBACK: 外部回写开关状态（用于保存失败时回退，不发射 changed）。"""
        on = bool(on)
        self.on = on
        if animate:
            self._start_anim(1.0 if on else 0.0)
        else:
            self._anim_from = self._anim_to = self._knob = 1.0 if on else 0.0
            self._anim_t = 1.0
            self._timer.stop()
            repaint_all(self)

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
        self._current = None  # 当前一级分类 id，None = 未选择
        self._sub = None      # 当前子页短标记（island/card/page/update/report/about），None = 一级分类页
        # T02_ROUTE_STATE: 单一注册表导航状态（当前路由、滚动位置、锚点控件）
        self._route = None
        self._scroll_positions: dict[str, int] = {}
        self._anchor_widgets: dict[str, QtWidgets.QWidget] = {}
        self._page_scrolls: dict[str, QtWidgets.QWidget] = {}
        self._page_stack_idx: dict[str, int] = {}
        self._pending_anchor = None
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

        # T07_HARNESS_DEV: Harness 连接状态仅属于开发调试信息，移至开发者页调试信息区域；
        # 普通设置面板顶部不再占用状态行，回收原垂直空间。
        self._bridge_online = bool(self.cb.get("get_bridge_online", lambda: False)())

        # ---- 左侧常驻导航栏（来自单一分类注册表 CATEGORIES；开发者行按条件显示）----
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

        # ---- 右侧页面：按单一注册表 PAGE_BUILDERS 构建（含一级分类与子页）----
        self.detail_pages: dict[str, QtWidgets.QWidget] = {}
        for route, builder_name in PAGE_BUILDERS:
            self.detail_pages[route] = getattr(self, builder_name)()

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
        self._page_stack_idx = {}
        for route, _builder_name in PAGE_BUILDERS:
            page = self.detail_pages[route]
            self._page_stack_idx[route] = self.stack.addWidget(page)
            sc = page if isinstance(page, ScrollArea) else page.findChild(ScrollArea)
            if sc is not None:
                self._page_scrolls[route] = sc
        # 兼容旧属性名（T03 起 island/card/page 不再是独立页，统一指向外观页索引；不产生重复页面/入口）
        self._island_settings_idx = self._page_stack_idx["appearance"]
        self._card_idx = self._page_stack_idx["appearance"]
        self._ap_page_idx = self._page_stack_idx["appearance"]
        self._update_idx = self._page_stack_idx["system:update"]
        self._report_idx = self._page_stack_idx["system:report"]
        self._about_idx = self._page_stack_idx["system:about"]
        self.page_registry = {
            **{cid: {"route": cid, "kind": "category", "title": title, "icon": icon, "subtitle": sub}
               for cid, title, icon, sub in CATEGORIES},
            **{rid: {"route": rid, "kind": "subpage", "parent": parent, "title": title,
                     "sub": rid.split(":", 1)[1]}
               for rid, parent, title in SUBPAGES},
        }

        body = QtWidgets.QWidget()
        body_lay = QtWidgets.QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(14)
        body_lay.addWidget(self.sidebar)
        body_lay.addWidget(self.stack, 1)
        self.setLayout(vbox(header, (body, 1),
                            spacing=5, margins=(16, 14, 16, 14)))
        self.stack.setCurrentIndex(0)

    def _wrap(self, *items) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        w.setLayout(vbox(*items, spacing=10, margins=(4, 4, 4, 4)))
        return w

    def _page_appearance(self):
        """T03_APPEARANCE: 主题 / 灵动岛样式 / 展开方式 + 高级外观两级折叠（灵动岛、卡片、页面参数组）。"""
        # THEME_PREVIEW: 主题两行圆角正方形预览（4 + 3）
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
        # T03_ADV_APPEARANCE: 高级外观（第一级）→ 灵动岛 / 卡片 / 页面（第二级，默认全部折叠）
        self.adv_appearance_section = CollapseSection("高级外观", level=0, duration=200,
                                                     content_margins=(4, 0, 0, 6))
        self.adv_appearance_section.setObjectName("adv_appearance_section")
        self.adv_island_group = CollapseSection("灵动岛", level=1, duration=190,
                                                content_margins=(14, 2, 6, 10))
        self.adv_island_group.setObjectName("adv_island_group")
        self.adv_card_group = CollapseSection("卡片", level=1, duration=190,
                                              content_margins=(14, 2, 6, 10))
        self.adv_card_group.setObjectName("adv_card_group")
        self.adv_page_group = CollapseSection("页面", level=1, duration=190,
                                              content_margins=(14, 2, 6, 10))
        self.adv_page_group.setObjectName("adv_page_group")
        self.adv_island_group.body_layout.addWidget(self._build_adv_island_content())
        self.adv_card_group.body_layout.addWidget(self._build_adv_card_content())
        self.adv_page_group.body_layout.addWidget(self._build_adv_page_content())
        for grp in (self.adv_island_group, self.adv_card_group, self.adv_page_group):
            self.adv_appearance_section.body_layout.addWidget(grp)
        # 旧深链接锚点（island/card/page → appearance + adv:*）：展开后滚动到对应参数组
        self._anchor_widgets["adv:island"] = self.adv_island_group
        self._anchor_widgets["adv:card"] = self.adv_card_group
        self._anchor_widgets["adv:page"] = self.adv_page_group
        page = self._wrap(Label("主题", 12, level=2), self.theme_picker,
                          Label("灵动岛样式", 12, level=2), self.style_seg,
                          Label("展开方式", 12, level=2), self.expand_seg,
                          8,
                          self.adv_appearance_section, None)
        return self._scroll_wrap(page)

    def _build_adv_island_content(self) -> QtWidgets.QWidget:
        """高级外观 → 灵动岛参数组（1 项：白边粗细；保留原范围/精度/回调）。"""
        self.island_edge_slider = self._ui_slider(
            "island_edge_width", 0.0, 6.0, 1.2, lambda v: f"{v:.1f}px",
            "灵动岛与灵动球边缘白边粗细（0 = 关闭）")
        w = QtWidgets.QWidget()
        w.setLayout(vbox(Label("白边粗细", 12, level=2), self.island_edge_slider,
                         spacing=10, margins=(0, 0, 0, 0)))
        return w

    def _build_adv_card_content(self) -> QtWidgets.QWidget:
        """高级外观 → 卡片参数组（12 项：液态玻璃 1 + 明暗 3 + 高光 5 + 圆角 3；保留原范围/精度/回调）。"""
        # 圆角弧度（n）
        self.card_n_slider = Slider(G.SLIDERS, height=34)
        self._card_n_lo, self._card_n_hi = 2.2, 6.0
        _n_now = max(self._card_n_lo, min(self._card_n_hi, float(self.cb.get("get_card_n", lambda: 3.5)())))
        self.card_n_slider.set_value((_n_now - self._card_n_lo) / (self._card_n_hi - self._card_n_lo), animate=False)
        self.card_n_slider.label = f"{_n_now:.1f}"
        self.card_n_slider.setToolTip("卡片圆角弧度：越大越鼓，越小越接近圆弧（2.2–6.0）")
        self.card_n_slider.moved.connect(lambda v: self._card_n_label(v))
        self.card_n_slider.moved.connect(lambda v: self._mark_preview())
        self.card_n_slider.moved.connect(lambda v: self.cb.get("preview_card_n", lambda n: None)(
            self._card_n_lo + v * (self._card_n_hi - self._card_n_lo)))
        self.card_n_slider.released.connect(lambda v: self._guarded_save(
            "card_n", self._card_n_lo + v * (self._card_n_hi - self._card_n_lo)))
        # CARD_TUNE_SLIDERS: 卡片外观全部参数（实时预览 + 松手保存）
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
        # CARD_GLASS_TOGGLE: 液态玻璃效果开关；关闭时明暗/高光滑块组渐隐折叠（与重构前一致）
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
        fx.setLayout(vbox(Label("明暗调节", 12, level=2),
                          Label("顶部压暗", 12, level=2), s_st,
                          Label("暗部渐隐终点", 12, level=2), s_sf,
                          Label("卡片亮度", 12, level=2), s_gbl,
                          Label("高光调节", 12, level=2),
                          Label("顶端高光", 12, level=2), s_gt,
                          Label("底端高光", 12, level=2), s_gb,
                          Label("高光线宽", 12, level=2), s_gw,
                          Label("高光宽度", 12, level=2), s_rgw,
                          Label("镜边强度", 12, level=2), s_ra,
                          spacing=10, margins=(0, 0, 0, 0)))
        self.card_fx_wrap = fx
        self._card_fx_eff = None
        self._card_fx_anim = None
        if not _glass_on:
            fx.setMaximumHeight(0)
            fx.hide()
        w = QtWidgets.QWidget()
        w.setLayout(vbox(Label("基础效果", 12, level=2), self.card_glass_toggle,
                         self.card_fx_wrap,
                         Label("圆角调节", 12, level=2),
                         Label("圆角弧度", 12, level=2), self.card_n_slider,
                         Label("大卡圆角", 12, level=2), s_rl,
                         Label("正文卡圆角", 12, level=2), s_rs,
                         spacing=10, margins=(0, 0, 0, 0)))
        return w

    def _build_adv_page_content(self) -> QtWidgets.QWidget:
        """高级外观 → 页面参数组（2 项：展开宽度、圆角；保留原范围/步进/精度/回调）。"""
        self.width_slider = Slider(G.SLIDERS, height=34)
        _w_now = float(self.cb.get("get_expand_width", lambda: 660.0)())
        # WIDTH_MIN_41_CELLS: 下限 41 格（导航按钮放得下）；4 格（dev.grid_step*4）为步进
        _w_lo = max(41.0 * float(self.cb.get("get_grid_step", lambda: 20)() or 20), 420.0)
        _w_hi = 1140.0
        self._w_lo = _w_lo
        self._w_hi = _w_hi
        _w_v = max(0.0, min(1.0, (_w_now - _w_lo) / (_w_hi - _w_lo)))
        self.width_slider.set_value(_w_v, animate=False)
        self.width_slider.label = f"{round(_w_now)}px"
        self.width_slider.moved.connect(lambda v: self._width_label(v))
        self.width_slider.moved.connect(lambda v: self._mark_preview())
        self.width_slider.moved.connect(lambda v: self.cb.get("preview_expand_width", lambda w: None)(
            _w_lo + v * (_w_hi - _w_lo)))
        self.width_slider.released.connect(lambda v: self._guarded_save(
            "expand_width", _w_lo + v * (_w_hi - _w_lo)))
        self.corner_slider = Slider(G.SLIDERS, height=34)
        _corner_now = max(0.0, min(60.0, float(self.cb.get("get_corner_radius", lambda: 30)())))
        self.corner_slider.set_value(_corner_now / 60.0, animate=False)
        self.corner_slider.label = f"{round(_corner_now)}px"
        self.corner_slider.moved.connect(lambda v: self._corner_label(v))
        self.corner_slider.moved.connect(lambda v: self._mark_preview())
        self.corner_slider.moved.connect(lambda v: self.cb.get("preview_corner_radius", lambda r: None)(
            v * 60.0))
        self.corner_slider.released.connect(lambda v: self._guarded_save(
            "corner_radius", v * 60.0))
        w = QtWidgets.QWidget()
        w.setLayout(vbox(Label("展开宽度", 12, level=2), self.width_slider,
                         Label("圆角", 12, level=2), self.corner_slider,
                         spacing=10, margins=(0, 0, 0, 0)))
        return w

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
        meta = getattr(self, "_ui_slider_meta", None)
        if meta is None:
            meta = {}
            self._ui_slider_meta = meta
        meta[key] = (s, lo, hi, default, fmt)

        def _moved(v, s=s, key=key, lo=lo, hi=hi, fmt=fmt):
            val = lo + v * (hi - lo)
            s.label = fmt(val)
            s.update()
            self._mark_preview()
            self.cb.get("preview_ui_param", lambda k, x: None)(key, val)

        def _released(v, key=key, lo=lo, hi=hi):
            self._guarded_save("ui_param", key, lo + v * (hi - lo))

        s.moved.connect(_moved)
        s.released.connect(_released)
        return s

    def _mark_preview(self):
        self._preview_active = True

    def _guarded_save(self, key: str, *args):
        """T03_SAVE_FAIL_ROLLBACK: 保存配置；失败时回退预览、恢复控件显示并提示用户。"""
        cb = self.cb.get(key)
        if not callable(cb):
            self._preview_active = False
            return True
        try:
            cb(*args)
        except Exception as exc:  # noqa: BLE001
            if not _is_write_blocked(exc):
                traceback.print_exc()
            self._discard_previews()
            self._notify_save_failed(exc)
            return False
        self._preview_active = False
        return True

    def _notify_save_failed(self, exc):
        # T07R2_CORRUPT_GUARD: 保护状态写入被阻止由“配置文件异常”确认弹窗处理，不重复弹保存失败提示
        if _is_write_blocked(exc):
            return
        cb = self.cb.get("notify_save_error")
        if callable(cb):
            try:
                cb(str(exc))
            except Exception:  # noqa: BLE001
                pass

    def _discard_previews(self):
        """T03_PREVIEW_LAYER: 取消未完成拖动并丢弃未保存预览，控件与运行时恢复到持久化值。"""
        sliders = []
        try:
            sliders = self.findChildren(Slider)
        except RuntimeError:
            sliders = []
        dragging = False
        for s in sliders:
            try:
                dragging = dragging or bool(s.dragging)
                s.cancel_drag()
            except RuntimeError:
                pass
        if not dragging and not getattr(self, "_preview_active", False):
            return
        self._preview_active = False
        cb = self.cb.get("discard_previews")
        if callable(cb):
            try:
                cb()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        self._refresh_preview_controls()

    def _refresh_preview_controls(self):
        """按持久化配置重新同步预览类控件（滑块位置/标签），避免残留预览显示。"""
        def _num(getter, default):
            try:
                return float(self.cb.get(getter, lambda: default)())
            except Exception:  # noqa: BLE001
                return float(default)
        for key, meta in getattr(self, "_ui_slider_meta", {}).items():
            try:
                s, lo, hi, default, fmt = meta
                cur = float(self.cb.get("get_ui_param", lambda k, d: d)(key, default))
                cur = max(lo, min(hi, cur))
                s.set_value((cur - lo) / (hi - lo), animate=False)
                s.label = fmt(cur)
                s.update()
            except Exception:  # noqa: BLE001
                pass
        try:
            s = getattr(self, "card_n_slider", None)
            if s is not None:
                lo, hi = self._card_n_lo, self._card_n_hi
                cur = max(lo, min(hi, _num("get_card_n", 3.5)))
                s.set_value((cur - lo) / (hi - lo), animate=False)
                s.label = f"{cur:.1f}"
                s.update()
        except Exception:  # noqa: BLE001
            pass
        try:
            s = getattr(self, "width_slider", None)
            if s is not None:
                lo, hi = self._w_lo, self._w_hi
                cur = max(lo, min(hi, _num("get_expand_width", 660.0)))
                s.set_value((cur - lo) / (hi - lo), animate=False)
                s.label = f"{round(cur)}px"
                s.update()
        except Exception:  # noqa: BLE001
            pass
        try:
            s = getattr(self, "corner_slider", None)
            if s is not None:
                cur = max(0.0, min(60.0, _num("get_corner_radius", 30.0)))
                s.set_value(cur / 60.0, animate=False)
                s.label = f"{round(cur)}px"
                s.update()
        except Exception:  # noqa: BLE001
            pass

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

    def _on_card_glass_toggle(self, on: bool):
        if not self._guarded_save("ui_param", "card_glass_enabled", 1.0 if on else 0.0):
            try:
                self.card_glass_toggle.set_on(not on)
            except Exception:  # noqa: BLE001
                pass
            return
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
        # T02_MUSIC_SOURCE: 原一级「音乐」的播放列表文件夹迁移到本页独立「音乐来源」组
        entries = [(key, title, self.cb["is_page_on"](key)) for key, title in self.cb["get_pages"]()]
        self.page_list = PageSortList(entries)
        self.page_list.toggle_cb = lambda k, on: self.cb["page"](k, on)
        self.page_list.order_changed.connect(lambda keys: self.cb.get("reorder_pages", lambda k: None)(keys))
        self.page_toggles: dict[str, Toggle] = self.page_list.toggles()
        self._page_sorting = False
        self.sort_btn = PillButton("排序", G.SLIDERS, height=28)
        self.sort_btn.clicked.connect(self._toggle_page_sort)
        header = hbox(Label("显示页面", 12, level=2), None, self.sort_btn, spacing=8)
        page = self._wrap(header, self.page_list, 12, self._music_source_group(), None)
        return self._scroll_wrap(page)

    def _music_source_group(self) -> QtWidgets.QWidget:
        """T02_MUSIC_SOURCE: 功能中心 → 音乐来源（播放列表文件夹，独立于灵动球音乐挂载）。"""
        self.playlist_btn = PillButton("选择文件夹", height=28)
        self.playlist_btn.clicked.connect(self._choose_playlist)
        self.playlist_info = Label("", 11.5, level=3)
        self._refresh_playlist()
        row = hbox(self.playlist_btn, (self.playlist_info, 1), spacing=6)
        box = QtWidgets.QWidget()
        box.setLayout(vbox(Label("音乐来源", 12, level=2),
                          Label("播放列表文件夹", 11.5, level=3), row,
                          spacing=8, margins=(0, 0, 0, 0)))
        self._music_source_box = box
        self._anchor_widgets["music_source"] = box
        return box

    def _cancel_page_sort_state(self):
        """T12-FIX(P2-01): 离开功能中心/切换分类时安全退出排序态并取消拖动捕获。"""
        pl = getattr(self, "page_list", None)
        if pl is not None:
            try:
                pl.cancel_drag()
                pl.set_sorting(False)
            except Exception:  # noqa: BLE001
                pass
        self._page_sorting = False
        btn = getattr(self, "sort_btn", None)
        if btn is not None:
            try:
                btn.set_text("排序")
            except Exception:  # noqa: BLE001
                pass

    def _toggle_page_sort(self):
        self._page_sorting = not getattr(self, "_page_sorting", False)
        on = self._page_sorting
        self.page_list.set_sorting(on)
        self.sort_btn.set_text("完成" if on else "排序")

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
        # STATION_DROP_ACTION: 拖入中转站动作（复制 / 移动）；T09 统一标题与后果说明
        self.station_seg = Segmented(["复制", "移动"], height=28)
        _act = str(self.cb.get("get_station_action", lambda: "copy")() or "copy").lower()
        _act = "move" if _act == "move" else "copy"
        self.station_seg.set_index(1 if _act == "move" else 0)
        self.station_seg.changed.connect(self._on_station_action_changed)
        self.station_hint_copy = Label("复制：保留原文件，在中转站创建副本。", 11.5, level=2)
        self.station_hint_move = Label("移动：将原文件移至中转站，原位置不再保留。", 11.5, level=3)
        self._sync_station_action_hint(_act)
        # T02_MERGE_BALL: 灵动球入口/子页统一到一级分类「灵动球」，行为页不再保留重复入口
        return self._wrap(Label("交互与显示", 12, level=2), box,
                          Label("拖入中转站时", 12, level=2), self.station_seg,
                          self.station_hint_copy, self.station_hint_move, None)

    def _sync_station_action_hint(self, act: str):
        """T09: 拖入动作说明随选择变化：选中移动时高亮“原位置不再保留”，选中复制时弱化移动说明。"""
        move = str(act or "").lower() == "move"
        try:
            self.station_hint_copy.level = 3 if move else 2
            self.station_hint_copy.set_color(None)
            self.station_hint_copy.update()
            self.station_hint_move.level = 1 if move else 3
            self.station_hint_move.set_color(None)
            self.station_hint_move.update()
        except Exception:  # noqa: BLE001
            pass

    def _on_station_action_changed(self, i: int):
        """T09: 保存拖入动作；失败时回退分段选择与说明，实际执行行为保持原值。"""
        action = "move" if int(i) == 1 else "copy"
        try:
            cb = self.cb.get("station_action")
            if callable(cb):
                cb(action)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            real = str(self.cb.get("get_station_action", lambda: "copy")() or "copy").lower()
            real = "move" if real == "move" else "copy"
            try:
                self.station_seg.set_index(1 if real == "move" else 0, emit=False)
            except Exception:  # noqa: BLE001
                pass
            self._sync_station_action_hint(real)
            return
        self._sync_station_action_hint(action)

    # ---------- T02 灵动球：合并旧「功能挂载」与「行为 → 灵动球」 ----------
    # 顺序：总开关 → 已挂载 → 添加功能 → 切换方式 → 时钟与天气显示设置
    _FUNC_ICONS = {"clock": "clock", "weather": "weather", "date": "date", "music": "music"}

    @staticmethod
    def _full_width(w):
        w.setFixedHeight(28)
        w.setMinimumWidth(0)
        w.setMaximumWidth(16777215)
        w.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        return w

    @staticmethod
    def _clear_layout(lay) -> None:
        if lay is None:
            return
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            sub = it.layout()
            if sub is not None:
                SettingsPanel._clear_layout(sub)

    def _build_ball_clock_content(self) -> QtWidgets.QWidget:
        """T06_BALL_CLOCK: 时钟显示参数内容（保留全部原有参数与回调；由折叠组承载）。"""
        clock_rows = QtWidgets.QVBoxLayout()
        clock_rows.setSpacing(2)
        clock_rows.setContentsMargins(0, 0, 0, 0)
        self.mount_clock_seconds = self._full_width(
            Toggle("显示秒", bool(self.cb.get("get_clock_seconds", lambda: True)())))
        self.mount_clock_seconds.changed.connect(
            lambda on: self.cb.get("clock_seconds", lambda x: None)(bool(on)))
        self.mount_clock_center = self._full_width(
            Toggle("居中显示", bool(self.cb.get("get_clock_center", lambda: False)())))
        self.mount_clock_center.changed.connect(
            lambda on: self.cb.get("clock_center", lambda x: None)(bool(on)))
        self.mount_clock_ampm = self._full_width(
            Toggle("显示 AM / PM", bool(self.cb.get("get_clock_ampm", lambda: False)())))
        self.mount_clock_ampm.changed.connect(
            lambda on: self.cb.get("clock_ampm", lambda x: None)(bool(on)))
        for _t in (self.mount_clock_seconds, self.mount_clock_center, self.mount_clock_ampm):
            clock_rows.addWidget(_t)
        clock_box = QtWidgets.QWidget()
        clock_box.setLayout(clock_rows)
        # CLOCK_BALL_PICKER: 灵动球样式圆角正方形预览（8 种）
        self.mount_clock_ball = ClockBallPicker(
            str(self.cb.get("get_clock_ball", lambda: "digits")() or "digits"))
        self.mount_clock_ball.picked.connect(
            lambda key: self.cb.get("clock_ball", lambda x: None)(key))
        box = QtWidgets.QWidget()
        box.setLayout(vbox(
            Label("灵动岛", 12, level=2), clock_box,
            Label("灵动岛：显示秒 / 居中显示 / AM/PM", 11.5, level=3),
            Label("灵动球样式", 12, level=2), self.mount_clock_ball,
            spacing=10, margins=(0, 0, 0, 0)))
        return box

    def _build_ball_weather_content(self) -> QtWidgets.QWidget:
        """T06_BALL_WEATHER: 天气显示参数内容（保留全部原有显示项与灵动球内容；由折叠组承载）。"""
        self.weather_item_toggles: dict[str, Toggle] = {}
        cur = set(self._weather_items_now())
        wrows = QtWidgets.QVBoxLayout()
        wrows.setSpacing(2)
        wrows.setContentsMargins(0, 0, 0, 0)
        for key, label in WEATHER_ITEMS:
            wt = self._full_width(Toggle(label, key in cur))
            wt.changed.connect(lambda on, k=key: self._set_weather_item(k, bool(on)))
            self.weather_item_toggles[key] = wt
            wrows.addWidget(wt)
        wbox = QtWidgets.QWidget()
        wbox.setLayout(wrows)
        self.weather_ball_seg = Segmented(["气温", "风"], height=28)
        self.weather_ball_seg.set_index(
            1 if str(self.cb.get("get_weather_ball", lambda: "temp")()) == "wind" else 0)
        self.weather_ball_seg.changed.connect(
            lambda i: self.cb.get("weather_ball", lambda x: None)("wind" if i == 1 else "temp"))
        box = QtWidgets.QWidget()
        box.setLayout(vbox(
            Label("显示内容", 12, level=2), wbox,
            Label("灵动球内容", 12, level=2), self.weather_ball_seg,
            spacing=10, margins=(0, 0, 0, 0)))
        return box

    def _page_ball(self):
        """T06_BALL_PAGE: 灵动球 → ①灵动球（总开关/切换方式）②挂载管理（拖动排序/上移下移移除/横向候选胶囊）
        ③显示设置（时钟、天气独立折叠组）。严格复用 T05 统一挂载入口。"""
        self.ball_toggle = self._full_width(
            Toggle("启用灵动球挂载", bool(self.cb.get("get_ball_enabled", lambda: True)())))
        self.ball_toggle.changed.connect(self._on_ball_toggle)
        self.ball_toggle_hint = Label("", 11.5, level=3, wrap=True)
        self._update_ball_toggle_hint()
        self.mount_loop_seg = Segmented(["到头停住", "环形循环"], height=28)
        self.mount_loop_seg.set_index(1 if self.cb.get("get_ball_loop", lambda: False)() else 0)
        self.mount_loop_seg.changed.connect(self._on_ball_loop)
        self._ball_sync_seq = 0
        self._ball_row_widgets: dict[str, QtWidgets.QWidget] = {}
        self.ball_mount_list = None
        self.ball_candidate_box = None
        self.ball_mounted_title = Label("已挂载 (0/5)", 12, level=2)
        self.ball_mounted_box = QtWidgets.QWidget()
        self.ball_mounted_lay = QtWidgets.QVBoxLayout(self.ball_mounted_box)
        self.ball_mounted_lay.setContentsMargins(0, 0, 0, 0)
        self.ball_mounted_lay.setSpacing(5)
        self.ball_add_box = QtWidgets.QWidget()
        self.ball_add_lay = QtWidgets.QVBoxLayout(self.ball_add_box)
        self.ball_add_lay.setContentsMargins(0, 0, 0, 0)
        self.ball_add_lay.setSpacing(5)
        # T06_BALL_DISPLAY_FOLD: 时钟 / 天气显示设置独立折叠（默认折叠；复用 T03 CollapseSection）
        self.ball_clock_section = CollapseSection("时钟显示设置", level=0, duration=190,
                                                  content_margins=(4, 0, 0, 6))
        self.ball_clock_section.setObjectName("ball_clock_section")
        self.ball_weather_section = CollapseSection("天气显示设置", level=0, duration=190,
                                                    content_margins=(4, 0, 0, 6))
        self.ball_weather_section.setObjectName("ball_weather_section")
        self.ball_clock_section.body_layout.addWidget(self._build_ball_clock_content())
        self.ball_weather_section.body_layout.addWidget(self._build_ball_weather_content())
        self._anchor_widgets["func:clock"] = self.ball_clock_section
        self._anchor_widgets["func:weather"] = self.ball_weather_section
        self._refresh_ball_ui()
        page = self._wrap(
            Label("灵动球", 12, level=2), self.ball_toggle, self.ball_toggle_hint,
            Label("切换方式", 12, level=2), self.mount_loop_seg,
            Label("到头停住：两端不回绕，端点侧不显示球", 11.5, level=3),
            8,
            Label("挂载管理", 12, level=2), self.ball_mounted_title, self.ball_mounted_box,
            Label("添加功能", 12, level=2), self.ball_add_box,
            8,
            Label("显示设置", 12, level=2),
            self.ball_clock_section, self.ball_weather_section,
            None)
        return self._scroll_wrap(page)

    def _ball_mounted_now(self) -> list[str]:
        raw = self.cb.get("get_ball_mounted", lambda: [])() or []
        out = []
        for f in raw:
            if f in FUNC_NAMES and f not in out:
                out.append(f)
        return out[:5]

    def _ball_call(self, name: str, *args):
        """T05_BALL_SINGLE_SOURCE: 所有挂载操作走后台统一入口；失败时回读持久化状态并刷新界面。"""
        seq0 = getattr(self, "_ball_sync_seq", 0)
        res = False
        try:
            cb = self.cb.get(name)
            if callable(cb):
                res = cb(*args)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            res = False
        if getattr(self, "_ball_sync_seq", 0) == seq0:
            self._refresh_ball_ui()
        return res

    def _update_ball_toggle_hint(self):
        lbl = getattr(self, "ball_toggle_hint", None)
        if lbl is None:
            return
        try:
            on = bool(self.cb.get("get_ball_enabled", lambda: True)())
        except Exception:  # noqa: BLE001
            on = True
        lbl.setText("关闭后收起态仍显示原「时钟 / 小形象」视图，挂载顺序与显示设置保留" if on
                    else "重新开启后，将按当前配置显示。")

    def _on_ball_toggle(self, on: bool):
        try:
            cb = self.cb.get("ball_enabled")
            if callable(cb):
                cb(bool(on))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            try:
                self.ball_toggle.set_on(bool(self.cb.get("get_ball_enabled", lambda: True)()), animate=False)
            except Exception:  # noqa: BLE001
                pass
            self._refresh_ball_ui()
        self._update_ball_toggle_hint()

    def _on_ball_loop(self, i: int):
        on = (int(i) == 1)
        try:
            cb = self.cb.get("ball_loop")
            if callable(cb):
                cb(on)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            try:
                cur = 1 if self.cb.get("get_ball_loop", lambda: False)() else 0
                self.mount_loop_seg.set_index(cur, emit=False)
            except Exception:  # noqa: BLE001
                pass

    def sync_ball_ui(self):
        """T05_BALL_SYNC + T07_SYNC: 按当前配置同步灵动球页控件、列表与时钟/天气显示参数（不触发任何回调）。"""
        self._ball_sync_seq = getattr(self, "_ball_sync_seq", 0) + 1
        tg = getattr(self, "ball_toggle", None)
        if tg is not None:
            tg.set_on(bool(self.cb.get("get_ball_enabled", lambda: True)()), animate=False)
        seg = getattr(self, "mount_loop_seg", None)
        if seg is not None:
            idx = 1 if self.cb.get("get_ball_loop", lambda: False)() else 0
            if getattr(seg, "index", None) != idx:
                seg.set_index(idx, emit=False)
        for attr, getter, default in (("mount_clock_seconds", "get_clock_seconds", True),
                                      ("mount_clock_center", "get_clock_center", False),
                                      ("mount_clock_ampm", "get_clock_ampm", False)):
            t = getattr(self, attr, None)
            if t is not None:
                t.set_on(bool(self.cb.get(getter, lambda d=default: d)()), animate=False)
        picker = getattr(self, "mount_clock_ball", None)
        if picker is not None:
            cur = str(self.cb.get("get_clock_ball", lambda: "digits")() or "digits")
            if getattr(picker, "current", None) != cur:
                picker.current = cur
                picker.update()
        witems = self.cb.get("get_weather_items", lambda: [])() or []
        for key, t in (getattr(self, "weather_item_toggles", {}) or {}).items():
            t.set_on(bool(key in witems), animate=False)
        wseg = getattr(self, "weather_ball_seg", None)
        if wseg is not None:
            idx = 1 if str(self.cb.get("get_weather_ball", lambda: "temp")() or "temp") == "wind" else 0
            if getattr(wseg, "index", None) != idx:
                wseg.set_index(idx, emit=False)
        self._update_ball_toggle_hint()
        self._refresh_ball_ui()

    def _reset_ball_fold_on_reopen(self):
        """T06_BALL_FOLD_RESET: 重新打开设置面板时时钟/天气显示设置恢复默认折叠；同会话切换分类保留。"""
        for name in ("ball_clock_section", "ball_weather_section"):
            sec = getattr(self, name, None)
            if sec is not None:
                sec.reset_collapsed()

    def _expand_ball_for_anchor(self, fid: str):
        """T06_DEEPLINK: 旧 func:clock / func:weather 路由自动展开对应显示设置折叠组。"""
        sec = {"clock": getattr(self, "ball_clock_section", None),
               "weather": getattr(self, "ball_weather_section", None)}.get(str(fid or ""))
        if sec is None:
            return None
        if not sec.expanded:
            sec.set_expanded(True, animate=False)
        try:
            self.layout().activate()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.stack.currentWidget().updateGeometry()
        except Exception:  # noqa: BLE001
            pass
        return sec

    def _set_ball_mounted(self, lst: list[str]):
        self._ball_call("ball_mounted", list(lst))

    def _add_ball(self, fid: str):
        res = self._ball_call("ball_add", fid)
        self._ball_after_change()
        return res

    def _remove_ball(self, fid: str):
        res = self._ball_call("ball_remove", fid)
        self._ball_after_change()
        return res

    def _move_ball(self, i: int, d: int) -> bool:
        res = bool(self._ball_call("ball_move", i, d))
        self._ball_after_change()
        return res

    def _on_ball_row_move(self, fid: str, delta: int):
        cur = self._ball_mounted_now()
        if fid not in cur:
            return False
        return self._move_ball(cur.index(fid), int(delta))

    def _on_ball_order_changed(self, keys):
        """T06_DRAG_COMMIT: 拖动松手后仅在顺序有变化时由列表发出一次；经 T05 统一入口单次写盘/刷新。"""
        self._ball_call("ball_reorder", list(keys))
        self._ball_after_change()

    def _ball_after_change(self):
        # 拖动/按钮改变列表后保持滚动位置稳定（不重置滚动条）
        try:
            box = getattr(self, "ball_add_box", None)
            if box is not None:
                box.updateGeometry()
                lay = box.layout()
                if lay is not None:
                    lay.activate()
        except Exception:  # noqa: BLE001
            pass

    def _refresh_ball_ui(self):
        if not hasattr(self, "ball_mounted_lay"):
            return
        self._update_ball_toggle_hint()
        self._clear_layout(self.ball_mounted_lay)
        self._clear_layout(self.ball_add_lay)
        self._ball_row_widgets = {}
        self.ball_mount_list = None
        self.ball_candidate_box = None
        mounted = self._ball_mounted_now()
        if hasattr(self, "ball_mounted_title"):
            self.ball_mounted_title.setText(f"已挂载 ({len(mounted)}/5)")
        if mounted:
            lst = BallMountList(mounted, self.ball_mounted_box)
            lst.move_requested.connect(self._on_ball_row_move)
            lst.remove_requested.connect(self._remove_ball)
            lst.order_changed.connect(self._on_ball_order_changed)
            self.ball_mount_list = lst
            self.ball_mounted_lay.addWidget(lst)
            for r in lst.rows:
                self._ball_row_widgets.setdefault(r.fid, r)
        else:
            self.ball_mounted_lay.addWidget(
                Label("尚未挂载功能（收起态仍显示原「时钟 / 小形象」视图）", 11.5, level=3, wrap=True))
        candidates = [f for f in FUNC_ORDER if f not in mounted]
        if len(mounted) >= 5:
            self.ball_add_lay.addWidget(Label("已达到最多 5 个挂载功能", 11.5, level=3))
        elif candidates:
            box = BallCandidateBox(self.ball_add_box)
            box.add_requested.connect(self._add_ball)
            box.set_candidates(candidates)
            self.ball_candidate_box = box
            self.ball_add_lay.addWidget(box)
            for fid in candidates:
                btn = box.buttons.get(fid)
                if btn is not None:
                    self._ball_row_widgets.setdefault("add:" + fid, btn)
        else:
            self.ball_add_lay.addWidget(Label("所有可用功能均已挂载", 11.5, level=3))
        self._ball_after_change()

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

    def _ball_available_now(self) -> list[str]:
        raw = self.cb.get("get_ball_available", lambda: list(FUNC_ORDER))() or []
        return [f for f in FUNC_ORDER if f in raw]

    def _set_ball_available(self, fid: str, on: bool):
        """兼容旧接口：通过允许集合同步挂载（新界面直接操作挂载列表）。"""
        if fid not in FUNC_NAMES:
            return
        cur = self._ball_available_now()
        if on and fid not in cur:
            cur.append(fid)
        elif not on:
            cur = [f for f in cur if f != fid]
        self._ball_call("ball_available", cur)

    def _page_system(self):
        """T02_SYSTEM_GROUPS: 系统 → 常用（更新/引导/报告）、设置管理（预设/维护/关于）、高级（位置/开发者/恢复默认）。"""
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
        # 常用区
        self.update_entry = CategoryRow("__update__", "软件更新", "update", "检查更新 · 下载最新版")
        self.update_entry.clicked.connect(lambda _cid: self._open_update_settings())
        self.guide_entry = CategoryRow("__guide__", "使用引导", "info", "重新查看首次启动引导")
        self.guide_entry.clicked.connect(lambda _cid: self.cb.get("show_onboarding", lambda: None)())
        self.report_entry = CategoryRow("__report__", "报告问题", "report", "反馈 Bug · 功能建议 · 附带诊断信息")
        self.report_entry.clicked.connect(lambda _cid: self._open_report_settings())
        # 设置管理区
        b_export_preset = PillButton("导出预设", height=28)
        b_export_preset.clicked.connect(self._export_preset_dialog)
        b_import_preset = PillButton("导入预设", height=28)
        b_import_preset.clicked.connect(self._import_preset_dialog)
        self.preset_status = Label("", 11.5, level=3, wrap=True)
        st = self.cb.get("get_preset_status", lambda: None)()
        if isinstance(st, (list, tuple)) and len(st) == 2:
            self._set_preset_status(bool(st[0]), str(st[1]))
        self.about_entry = CategoryRow("__about__", "关于与更新记录", "info", "版本信息 · 更新记录")
        self.about_entry.clicked.connect(lambda _cid: self._open_about_settings())
        # 高级区
        self.reset_btn = PillButton("恢复默认设置", height=28)
        self.reset_btn.clicked.connect(lambda: self.cb.get("reset_config", lambda: None)())
        page = self._wrap(
            Label("常用", 12, level=2),
            self.update_entry, self.guide_entry, self.report_entry,
            10,
            Label("设置管理", 12, level=2),
            Label("设置预设", 12, level=2),
            _Para("将当前设置保存为文件，或在其他设备上导入使用。预设不包含API Key和本机专属路径。",
                  11.5, 3),
            hbox(b_export_preset, b_import_preset, None, spacing=6),
            self.preset_status,
            Label("维护", 12, level=2),
            hbox(b_edit, b_reload, b_data, None, spacing=6),
            self.about_entry,
            10,
            Label("高级", 12, level=2), self.t_remember, self.t_dev,
            hbox(self.reset_btn, None, spacing=6),
            None)
        return self._scroll_wrap(page)

    def _set_preset_status(self, ok: bool, text: str):
        box = getattr(self, "preset_status", None)
        if box is None:
            return
        text = text or ""
        box.set_color(QtGui.QColor("#30d158") if ok else QtGui.QColor("#ff6b6b"))
        box.setText(text)
        try:
            # T10_PRESET_STATUS_WRAP: 多行导入/忽略提示需要按实际宽度补足高度，避免被裁切
            fm = QtGui.QFontMetrics(box.font_)
            w = box.width() if box.width() > 120 else 430
            h = fm.boundingRect(QtCore.QRect(0, 0, int(w), 0),
                                int(QtCore.Qt.TextFlag.TextWordWrap), text or " ").height() + 6
            box.setFixedHeight(max(18, int(h)))
            box.updateGeometry()
        except Exception:  # noqa: BLE001
            pass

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
        """T02_ROUTE: 系统 → 软件更新（统一经 open_route 分发）。"""
        return self.open_route("system:update")

    def _open_report_settings(self):
        """T02_ROUTE: 系统 → 报告问题。"""
        return self.open_route("system:report")

    def _open_about_settings(self):
        """T02_ROUTE: 系统 → 关于与更新记录（原「版本」页面）。"""
        return self.open_route("system:about")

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
        """T02_DEV_VISIBILITY: 开发者分类仅在开发者模式开启时显示；隐藏时移除焦点与布局占位。"""
        enabled = self._dev_visible()
        row = getattr(self, "category_rows", {}).get(DEV_CATEGORY_ID)
        if row is not None:
            row.setVisible(bool(enabled))
            if not enabled:
                row.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                try:
                    row.clearFocus()
                except Exception:  # noqa: BLE001
                    pass

    def _clear_dev_focus(self):
        """T07_DEV_FOCUS: 清除隐藏开发者分类及其内部控件持有的焦点。"""
        try:
            app = QtWidgets.QApplication.instance()
            fw = app.focusWidget() if app is not None else None
            if fw is None:
                return
            dev_row = self.category_rows.get(DEV_CATEGORY_ID)
            dev_page = getattr(self, "detail_pages", {}).get(DEV_CATEGORY_ID)
            inside = False
            if dev_row is not None and (fw is dev_row or dev_row.isAncestorOf(fw)):
                inside = True
            if dev_page is not None and (fw is dev_page or dev_page.isAncestorOf(fw)):
                inside = True
            if inside:
                fw.clearFocus()
                try:
                    self.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

    def apply_dev_mode_state(self):
        """T07_DEV_UNIFIED: 按 dev.enabled 统一切换开发者分类可见性、焦点、开发者页回落与调试控件状态。"""
        dev_on = self._dev_visible()
        self._apply_dev_visibility()
        tg = getattr(self, "t_dev", None)
        if tg is not None:
            try:
                tg.set_on(bool(dev_on), animate=False)
            except Exception:  # noqa: BLE001
                pass
        if not dev_on:
            r = str(getattr(self, "_route", None) or "")
            if r == DEV_CATEGORY_ID or r.startswith(DEV_CATEGORY_ID + ":"):
                try:
                    self.open_route("system", direction=-1)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            self._clear_dev_focus()
        self._sync_dev_controls()

    def _sync_dev_controls(self):
        # T07_SYNC: 开发者控件按当前配置同步（不触发回调/不写盘）
        def _get(name, default):
            try:
                cb = self.cb.get(name)
                return cb() if callable(cb) else default
            except Exception:  # noqa: BLE001
                return default
        for attr, getter, default in (("t_grid", "get_grid_on", False),
                                      ("t_pet_border", "get_pet_border", True),
                                      ("t_dev", "get_dev_enabled", False),
                                      ("t_remember", "get_remember_pos", False)):
            t = getattr(self, attr, None)
            if t is not None:
                try:
                    t.set_on(bool(_get(getter, default)), animate=False)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
        sp = getattr(self, "grid_spin", None)
        if sp is not None:
            try:
                v = int(_get("get_grid_step", 20))
                if sp.value() != v:
                    old = sp.blockSignals(True)
                    sp.setValue(v)
                    sp.blockSignals(old)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            self._refresh_dev_info()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.set_bridge_status(bool(_get("get_bridge_online", False)))
        except Exception:  # noqa: BLE001
            pass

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
            cb = self.cb.get("dev_enabled")
            if callable(cb):
                cb(bool(on))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            try:
                self.t_dev.set_on(bool(self.cb.get("get_dev_enabled", lambda: False)()), animate=False)
            except Exception:  # noqa: BLE001
                pass
        self.apply_dev_mode_state()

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
        """UPDATE_PAGE: 软件更新——检查 GitHub Releases、后台下载安装包、完整性校验并启动覆盖安装。"""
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
        self._update_force_next = False
        self._update_dialog = None
        self._update_dialog_key = ""
        self._update_launching = False
        self._update_verifying = False
        self.update_current_big = Label(f"当前版本：灵动小鲸 v{VERSION}", 17, W.DemiBold)
        self.update_build = Label(f"构建日期 {BUILD_DATE}", 11, level=3)
        self.update_env_label = Label("", 11, level=3)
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
            self.update_current_big,
            self.update_build,
            self.update_env_label,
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
        self._refresh_update_env_label()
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

    def _get_update_env(self) -> dict:
        cb = self.cb.get("get_update_env") if hasattr(self, "cb") else None
        if callable(cb):
            try:
                env = cb()
                if isinstance(env, dict) and env.get("kind"):
                    return env
            except Exception:  # noqa: BLE001
                pass
        return {"kind": "unknown", "official": False, "label": "无法确认运行环境"}

    def _update_is_official(self) -> bool:
        return bool(self._get_update_env().get("official"))

    def _update_session(self) -> dict:
        """T11R2: 会话级去重记录由应用上下文持有，面板销毁/重建/关闭/重开均不清空。"""
        cb = self.cb.get("get_update_session") if hasattr(self, "cb") else None
        if callable(cb):
            try:
                sess = cb()
                if isinstance(sess, dict):
                    sess.setdefault("prompted", set())
                    sess.setdefault("deferred", set())
                    return sess
            except Exception:  # noqa: BLE001
                pass
        if not hasattr(self, "_update_session_fallback"):
            self._update_session_fallback = {"prompted": set(), "deferred": set()}
        return self._update_session_fallback

    def _refresh_update_env_label(self):
        lbl = getattr(self, "update_env_label", None)
        if lbl is None:
            return
        env = self._get_update_env()
        kind = str(env.get("kind") or "unknown")
        if kind == "installed":
            text = "运行环境：正式安装版"
        elif kind == "portable":
            text = "运行环境：绿色便携版（非安装版，请手动更新）"
        elif kind == "source":
            text = "运行环境：源码开发版（非安装版，请手动更新）"
        else:
            text = "运行环境：无法确认（非安装版，请手动更新）"
        try:
            lbl.setText(text)
        except Exception:  # noqa: BLE001
            pass

    def _show_manual_env_state(self, tag: str = "", env: dict | None = None):
        """T11R2: 非正式安装环境（便携/源码/无法确认）只提供发布页手动更新入口。"""
        env = env or self._get_update_env()
        kind = str(env.get("kind") or "unknown")
        self._update_state = {}
        self._update_force_next = False
        self._set_update_progress(False)
        self._set_update_actions()
        self._refresh_update_env_label()
        tag = str(tag or self._update_tag or "")
        if kind == "portable":
            self._set_update_status_color(f"发现更新：{tag} 已可用 · 当前为便携运行环境", "#ff9f0a")
            self._set_update_hint("当前为非安装版运行环境，请前往发布页手动更新。当前为便携运行环境，不会调用正式安装版覆盖安装流程。")
        elif kind == "source":
            self._set_update_status_color(f"发现更新：{tag} 已可用 · 当前为源码开发环境", "#ff9f0a")
            self._set_update_hint("当前为非安装版运行环境，请前往发布页手动更新。当前为源码开发环境，不会调用正式安装器覆盖其他安装目录。")
        else:
            self._set_update_status_color("当前为非安装版运行环境，请前往发布页手动更新。", "#ff9f0a")
            self._set_update_hint("当前为非安装版运行环境，请前往发布页手动更新。无法确认当前运行环境，已提供发布页手动下载入口，不会自动覆盖其他安装版本。")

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

    def _update_is_deferred(self, state: dict) -> bool:
        return bool(state) and (bool(state.get("deferred")) or str(state.get("status") or "") == "deferred")

    def _notify_update_state_error(self, msg: str) -> str:
        """T11: 更新状态写入失败等异常明确提示（灵动岛活动提示 + 页面提示文本由调用方补充）。"""
        text = str(msg or "更新状态保存失败")
        cb = self.cb.get("notify_update_error")
        if callable(cb):
            try:
                cb(text)
            except Exception:  # noqa: BLE001
                pass
        return text

    def _update_dialog_alive(self) -> bool:
        d = self._update_dialog
        if d is None:
            return False
        try:
            if d.isVisible():
                return True
        except RuntimeError:
            pass
        return False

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
            self._refresh_update_env_label()
            if not self._update_is_official():
                self._update_asset = None
                self._update_state = {}
                self._show_manual_env_state(tag, self._get_update_env())
            else:
                self._set_update_status_color(f"发现更新：{tag} 已可用", "#ff9f0a")
                self.update_now_btn.set_text("立即更新")
        else:
            updater.cleanup_non_newer_state()
            self._set_update_status_color("已是最新版本", "#30d158")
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
        if newer and self._update_is_official():
            self._apply_update_state_after_check()

    def _refresh_update_page_state(self):
        """T11: 重新进入更新页/重建设置面板后只同步状态，不因界面刷新自动弹出安装确认。"""
        self._refresh_update_env_label()
        if self._update_busy or self._update_downloading:
            return
        if getattr(self, "_update_release", None) is not None:
            self._apply_update_state_after_check()

    def _apply_update_state_after_check(self):
        """检查完成后按已保存状态同步页面（不自动弹窗；自动询问只发生在新下载完成时）。"""
        from ..core import updater
        tag = self._update_tag
        self._refresh_update_env_label()
        if not self._update_is_official():
            self._show_manual_env_state(tag, self._get_update_env())
            return
        if not self._update_asset:
            self._update_state = {}
            self._set_update_actions()
            self._set_update_progress(False)
            self._set_update_status_color(f"发现更新：{tag}（该版本未提供自动安装程序，请点「打开发布页」手动下载）",
                                          "#ff9f0a")
            self._set_update_hint("仅提供 ZIP 压缩包或未提供安装程序时，请在发布页手动下载。")
            return
        state = updater.evaluate_state_for_release(self._update_release or {})
        if state and state.get("_verify_unavailable"):
            st_clean = {k: v for k, v in state.items() if k != "_verify_unavailable"}
            self._update_state = st_clean
            self._show_verify_unavailable_state(st_clean, str(state.get("_verify_unavailable") or ""))
            return
        if state and str(state.get("tag") or "") == tag:
            status = str(state.get("status") or "")
            if status == "invalid_package":
                self._update_state = state
                self._show_invalid_package_state(state)
                return
            if status in ("downloaded", "deferred"):
                self._update_state = state
                self._show_downloaded_state(state, prompt=False)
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
        self._set_update_status_color(f"发现更新：{tag} 已可用", "#ff9f0a")
        self._set_update_hint("点击「立即更新」将在后台下载最新版安装程序（约 34 MB），下载完成后会询问是否立即安装一次。")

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
        tag = str(state.get("tag") or self._update_tag or "")
        size = int(state.get("size") or 0)
        deferred = self._update_is_deferred(state)
        self.update_install_btn.set_text("立即安装")
        self.update_retry_btn.set_text("重试下载")
        self._set_update_progress(
            True, 1.0,
            f"下载完成 · {state.get('installer_name')} · {updater.fmt_size(size)} · 完整性校验通过")
        if deferred:
            self._set_update_status_color(f"{tag} 已下载，可随时安装。", "#30d158")
            self._set_update_actions(install=True, later=False)
            self._set_update_hint("安装包已保留在 data/updates，可随时点击「立即安装」；退出或重启软件不会删除，也不会重复弹出安装提示。")
        else:
            self._set_update_status_color(f"{tag} 已下载，是否立即安装？", "#30d158")
            self._set_update_actions(install=True, later=True)
            self._set_update_hint("安装包已保存到 data/updates。点击「立即安装」将退出灵动小鲸并启动安装程序覆盖旧版本（保留 config.json 与 data/）；"
                                  "选择「稍后安装」只保留安装包，之后可在本页点击「立即安装」。")
        if prompt and not deferred:
            self._maybe_auto_prompt(state)

    def _maybe_auto_prompt(self, state: dict):
        """T11: 新安装包首次下载成功且校验通过后最多自动询问一次；已询问/已延后不再弹。"""
        from ..core import updater
        if not self._update_is_official():
            self._show_manual_env_state(str((state or {}).get("tag") or self._update_tag or ""),
                                        self._get_update_env())
            return
        if not state or str(state.get("status") or "") != "downloaded":
            return
        if self._update_is_deferred(state):
            return
        key = updater.prompt_key(state)
        sess = self._update_session()
        if state.get("auto_prompted") or key in sess["prompted"] or key in sess["deferred"]:
            return
        if self._update_dialog_alive():
            return  # 单实例：已有安装确认弹窗等待用户处理
        ok, reason, kind, st, _official = updater.verify_downloaded_package(
            state, official_asset=self._update_asset, allow_fetch=False)
        if not ok:
            if kind == "unavailable":
                self._show_verify_unavailable_state(state, reason)
                return
            self._mark_invalid_and_show(state, reason)
            return
        self._update_state = st
        okp, perr, stp = updater.mark_auto_prompted(st)
        self._update_state = stp
        sess["prompted"].add(key)
        if not okp:
            cause = perr or updater.LAST_STATE_ERROR or "未知原因"
            self._notify_update_state_error(cause)
            self._set_update_hint("更新状态保存失败（" + cause + "）；本次会话不会重复弹出安装提示，重启后可能再次询问。\n"
                                  "安装包已保存在 data/updates，可点击「立即安装」或「稍后安装」。")
        self._show_install_dialog(stp)

    def _show_verify_unavailable_state(self, state: dict, reason: str = ""):
        """T12 R2: 无法从官方 Release 独立验证更新包时保留安装包与延后状态，提示稍后重试。"""
        from ..core import updater
        st = {k: v for k, v in dict(state or {}).items() if k != "_verify_unavailable"}
        self._update_state = st
        self._update_force_next = False
        tag = str(st.get("tag") or self._update_tag or "")
        size = int(st.get("size") or 0)
        deferred = self._update_is_deferred(st)
        self._set_update_status_color("暂时无法验证更新包，请稍后重试。", "#ff9f0a")
        self._set_update_progress(
            True, 1.0,
            f"下载完成 · {st.get('installer_name') or ''} · {updater.fmt_size(size)} · 待官方 Release 重新验证")
        self._set_update_actions(install=True, later=not deferred)
        detail = str(reason or "").strip()
        prefix = (detail + "\n") if detail else ""
        self._set_update_hint(prefix + "已保留下载的安装包，延后安装状态不受影响；请检查网络后再次点击「立即安装」或「检查更新」重新验证。")

    def _show_invalid_package_state(self, state: dict, reason: str = ""):
        self._update_state = dict(state or {})
        self._update_force_next = True
        self._set_update_status_color("安装包已失效，请重新下载。", "#ff6b6b")
        self._set_update_progress(False)
        self.update_retry_btn.set_text("重新下载")
        self._set_update_actions(retry=True)
        detail = str((state or {}).get("error") or reason or "").strip()
        hint = ("安装包不存在、大小/内容变化、可信摘要缺失或不一致；已禁止执行安装。"
                "请点击「重新下载」重新获取，或点「打开发布页」手动下载。")
        if detail:
            hint = f"原因：{detail}。\n" + hint
        self._set_update_hint(hint)

    def _mark_invalid_and_show(self, state: dict, reason: str):
        from ..core import updater
        ok, err, st = updater.invalidate_package(reason, state, remove_file=True)
        if not ok:
            self._notify_update_state_error(err or updater.LAST_STATE_ERROR)
        self._update_state = st
        self._show_invalid_package_state(st, reason)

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
        if not self._update_is_official():
            self._show_manual_env_state(self._update_tag, self._get_update_env())
            return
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
            self._set_update_status_color(f"发现更新：{tag}（该版本未提供自动安装程序，请点「打开发布页」手动下载）", "#ff9f0a")
            return
        self._update_asset = asset
        if force is None:
            force = bool(self._update_force_next)
        self._update_force_next = False
        self._update_launching = False
        self._update_verifying = False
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
        state = state or {}
        if not self._update_is_official():
            self._show_manual_env_state(str(state.get("tag") or self._update_tag or ""), self._get_update_env())
            return
        self._update_state = state
        self._update_force_next = False
        if str(state.get("status") or "") == "invalid_package":
            self._show_invalid_package_state(state)
            return
        if str(state.get("status") or "") == "failed":
            self._show_retry_state(state)
            return
        self._show_downloaded_state(state, prompt=True)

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
            self._update_dialog_key = ""

    def _show_install_dialog(self, state: dict):
        from ..core import updater
        from .confirm import ConfirmDialog
        if not self._update_is_official():
            self._show_manual_env_state(str((state or {}).get("tag") or self._update_tag or ""),
                                        self._get_update_env())
            return None
        key = updater.prompt_key(state)
        prev = self._update_dialog
        if prev is not None:
            alive = False
            try:
                alive = bool(prev.isVisible())
            except RuntimeError:
                alive = False
            if alive and self._update_dialog_key == key:
                try:
                    prev.raise_()
                    prev.activateWindow()
                except RuntimeError:
                    pass
                return prev
            if alive:
                try:
                    for sig in (prev.confirmed, prev.cancelled, prev.closed):
                        try:
                            sig.disconnect()
                        except Exception:  # noqa: BLE001
                            pass
                    prev._done = True
                    prev.close()
                except Exception:  # noqa: BLE001
                    pass
            self._update_dialog = None
            self._update_dialog_key = ""
        size = int(state.get("size") or 0)
        tag = str(state.get("tag") or self._update_tag or "")
        text = (f"新版本 {tag} 已下载完成，是否现在安装？\n\n"
                f"安装包：{state.get('installer_name') or ''}\n"
                f"大小：{updater.fmt_size(size)} · 完整性校验通过\n\n"
                "点击「立即安装」后灵动小鲸会退出并启动安装程序覆盖旧版本，配置与用户数据会保留。\n"
                "选择「稍后安装」将保留已下载的安装包，可随时在更新页点击「立即安装」，不会重复弹出安装提示。")
        dlg = ConfirmDialog(self, "安装更新", text, confirm_text="立即安装", cancel_text="稍后安装")
        dlg.confirmed.connect(lambda st=dict(state): self._install_update(st))
        dlg.cancelled.connect(self._on_install_later)
        dlg.closed.connect(lambda d=dlg: self._clear_update_dialog(d))
        self._update_dialog = dlg
        self._update_dialog_key = key
        dlg.show_centered()
        return dlg

    def _install_clicked(self):
        from ..core import updater
        if not self._update_is_official():
            self._show_manual_env_state(self._update_tag, self._get_update_env())
            return
        if self._update_launching or self._update_verifying:
            return
        state = self._update_state or {}
        if not state:
            state = updater.load_state()
        if not state:
            return
        self._update_verifying = True
        self._set_update_status_color("正在验证更新包来源…", "#ff9f0a")
        self._set_update_hint("正在向官方 GitHub Release 重新确认目标版本、安装包名称、大小及可信摘要…")
        self._set_update_actions()
        from ..core.bg import run_bg

        def _done(res):
            self._update_verifying = False
            self._on_install_verify_done(state, res)

        def _err(err):
            self._update_verifying = False
            self._on_install_verify_done(
                state, (False, f"暂时无法验证更新包：{type(err).__name__}，请稍后重试", "unavailable", state, None))

        run_bg(updater.verify_downloaded_package, state, None, True, 12.0, on_done=_done, on_error=_err)

    def _on_install_verify_done(self, state: dict, res):
        from ..core import updater
        try:
            ok, reason, kind, st, _official = res
        except Exception:  # noqa: BLE001
            ok, reason, kind, st = False, "暂时无法验证更新包，请稍后重试", "unavailable", state
        if ok:
            self._update_state = st
            self._show_downloaded_state(st, prompt=False)
            self._show_install_dialog(st)
            return
        if kind == "unavailable":
            self._show_verify_unavailable_state(st or state, reason)
            return
        ok2, err2, st2 = updater.invalidate_package(reason, st or state, remove_file=True)
        if not ok2:
            self._notify_update_state_error(err2 or updater.LAST_STATE_ERROR)
        self._update_state = st2
        self._show_invalid_package_state(st2, reason)

    def _on_install_later(self):
        from ..core import updater
        if not self._update_is_official():
            return
        state = self._update_state or {}
        if not state or str(state.get("status") or "") not in ("downloaded", "deferred", "install_failed"):
            return
        ok, perr, st = updater.mark_deferred(state)
        self._update_state = st
        key = updater.prompt_key(st)
        sess = self._update_session()
        sess["prompted"].add(key)
        sess["deferred"].add(key)
        self._show_downloaded_state(st, prompt=False)
        if not ok:
            cause = perr or updater.LAST_STATE_ERROR or "未知原因"
            self._notify_update_state_error(cause)
            self._set_update_hint("已选择稍后安装，但更新状态保存失败（" + cause + "），重启后可能再次提示安装。\n"
                                  "安装包已保留在 data/updates，可随时点击「立即安装」。")

    def _install_update(self, state: dict):
        from ..core import updater
        if not self._update_is_official():
            self._show_manual_env_state(self._update_tag, self._get_update_env())
            return
        if self._update_launching:
            return
        state = dict(state or self._update_state or {})
        state = {k: v for k, v in state.items() if k != "_verify_unavailable"}
        self._update_state = state
        self._update_launching = True
        self._set_update_status_color("正在验证更新包来源并准备安装…", "#ff9f0a")
        self._set_update_hint("正在独立向官方 GitHub Release 确认安装包，并准备已确认副本；期间可继续使用灵动岛。")
        self._set_update_actions()
        from ..core.bg import run_bg
        cb = self.cb.get("install_update", lambda p, t="": (False, "当前环境不支持自动安装"))
        path = str(state.get("file_path") or "")
        tag = str(state.get("tag") or "")

        def _done(res):
            self._on_install_update_done(state, res)

        def _err(err):
            self._on_install_update_done(state, (False, f"无法启动安装程序：{err}"))

        run_bg(cb, path, tag, on_done=_done, on_error=_err)

    def _on_install_update_done(self, state: dict, res):
        from ..core import updater
        ok2, msg2 = False, "无法启动安装程序"
        try:
            if isinstance(res, (tuple, list)) and len(res) == 2:
                ok2, msg2 = bool(res[0]), str(res[1])
            else:
                ok2, msg2 = bool(res), "无法启动安装程序"
            if not ok2:
                self._update_launching = False
                st2 = updater.load_state() or {}
                if str(st2.get("status") or "") == "invalid_package":
                    self._show_invalid_package_state(st2, str(st2.get("error") or msg2))
                    return
                if str(msg2).startswith("暂时无法验证更新包"):
                    self._show_verify_unavailable_state(st2 if st2 else state, msg2)
                    return
                if "请前往发布页手动更新" in str(msg2):
                    self._show_manual_env_state(self._update_tag, self._get_update_env())
                    return
                if str(st2.get("status") or "") != "install_failed":
                    _okf, _errf, st2 = updater.mark_install_failed(msg2, st2 or state)
                self._update_state = st2
                self._show_install_failed_state(st2)
                self._set_update_hint("安装失败：" + msg2 + "。安装包仍保留在 data/updates，可点击「重试安装」重试，"
                                      "或点「打开发布页」手动下载安装程序。")
                return
            self._set_update_status_color("正在退出并启动安装程序，请稍候…", "#ff9f0a")
            self._set_update_progress(True, 1.0, "正在启动安装程序…")
            self._set_update_actions()
            self._set_update_hint("安装完成后会自动启动新版本；如未自动启动，请手动打开灵动小鲸。")

            def _quit_for_update():
                app_inst = QtWidgets.QApplication.instance()
                if app_inst is not None:
                    app_inst.quit()

            QtCore.QTimer.singleShot(450, _quit_for_update)
        except RuntimeError:
            # 面板在后台校验/准备期间已被销毁：仍允许安装成功时正常退出应用
            if ok2:
                app_inst = QtWidgets.QApplication.instance()
                if app_inst is not None:
                    QtCore.QTimer.singleShot(450, app_inst.quit)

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
        self.dev_bridge_label = Label("● Harness 未连接", 12, level=3)
        self.dev_bridge_label.set_color(QtGui.QColor("#8a8a8a"))
        self.set_bridge_status(bool(self.cb.get("get_bridge_online", lambda: False)()))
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
        self.t_pet_border.changed.connect(self._on_pet_border_toggle)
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
        self.grid_spin.valueChanged.connect(self._on_grid_step_changed)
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
        # T02_PLACEHOLDER_REMOVED: 控件测试样张占位页已移除（旧路由 dev:test/test 回落开发者页或系统）
        return self._wrap(
            Label("调试信息", 12, level=2), self.dev_info,
            Label("Harness 连接状态", 12, level=2), self.dev_bridge_label,
            Label("引导与测试（仅内测 / 开发验证）", 12, level=2),
            _Para("以下功能仅用于内测、测试或开发验证，普通用户无需操作。", 11.5, 3),
            self.onboarding_state,
            hbox(b_rerun, b_reset_all, None, spacing=6),
            Label("界面对齐", 12, level=2),
            self.t_grid,
            self.t_pet_border,
            hbox(Label("网格间距", 12, level=2), self.grid_spin, None, spacing=8),
            Label("工具", 12, level=2),
            hbox(b_log, b_edit, b_restart, None, spacing=6), None)

    def _open_test_settings(self):
        """T02_PLACEHOLDER_REMOVED: 控件测试样张已移除；旧路由回落到可见开发者页或系统。"""
        return self.open_route("test")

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
            cb = self.cb.get("grid_on")
            if callable(cb):
                cb(bool(on))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            self._sync_dev_controls()

    def _on_pet_border_toggle(self, on: bool):
        try:
            cb = self.cb.get("pet_border")
            if callable(cb):
                cb(bool(on))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            self._sync_dev_controls()

    def _on_grid_step_changed(self, v: int):
        try:
            cb = self.cb.get("grid_step")
            if callable(cb):
                cb(int(v))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
            self._sync_dev_controls()

    # ---------- 两级导航 + Apple 式滑入（内置动画，可打断） ----------
    def _slide_to(self, index: int, direction: int, done=None):
        """内容从侧边滑入并淡显；窗口纹丝不动。随时可打断，从当前画面值接着动。"""
        span = max(20.0, self.stack.width() * 0.12)
        old = getattr(self, "_slide_group", None)
        cur_x, cur_op = direction * span, 0.0
        if old is not None:
            self._slide_group = None
            try:
                old.stop()
            except RuntimeError:
                pass
            opage = getattr(old, "_page", None)
            oeff = getattr(old, "_eff", None)
            if opage is not None:
                try:
                    px = opage.pos().x()
                    if abs(px) > 0.5 and px * direction > 0:
                        cur_x = float(px)
                    cur_op = oeff.opacity() if oeff is not None else 1.0
                    opage.setGraphicsEffect(None)
                    opage.move(0, 0)
                except RuntimeError:
                    cur_op = 1.0
            old._page = None
            old._eff = None
            try:
                old.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            try:
                old.deleteLater()
            except RuntimeError:
                pass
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
        group = QtCore.QParallelAnimationGroup()
        group.addAnimation(pos)
        group.addAnimation(op)
        group._page = page
        group._eff = eff
        self._slide_group = group
        group.finished.connect(lambda g=group: self._slide_finish(page, eff, done, g))
        self.update()  # ANIM_GHOST: 动画帧连同顶层窗口重绘
        group.start()

    def _slide_finish(self, page, eff, done=None, group=None):
        g = getattr(self, "_slide_group", None)
        target = group if group is not None else g
        if target is not None and getattr(target, "_page", None) is page:
            try:
                page.move(0, 0)
                page.setGraphicsEffect(None)
            except RuntimeError:
                pass
            if g is target:
                self._slide_group = None
            target._page = None
            target._eff = None
            try:
                target.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            try:
                target.deleteLater()
            except RuntimeError:
                pass
        if done is not None:
            done()

    def _set_active_category(self, cid: str | None):
        for key, row in getattr(self, "category_rows", {}).items():
            row.set_active(key == cid)

    # ---------- T02 统一路由 / 导航 / 滚动位置 ----------
    def _dev_visible(self) -> bool:
        try:
            return bool(self.cb.get("get_dev_enabled", lambda: False)())
        except Exception:  # noqa: BLE001
            return False

    def resolve_route(self, route):
        """旧路由在分发前统一转换 + 页面可见性回落。

        返回 (canonical_route, anchor, show_back)；无法识别时返回 (None, None, False)。
        """
        raw = str(route or "").strip()
        if not raw:
            return None, None, False
        key = raw.replace("/", ":")
        if key.startswith("#"):
            key = key[1:]
        # 旧格式 mount:func:clock / behavior:ball:func:clock 等统一成 func:clock
        if ":func:" in key and not key.startswith("func:"):
            key = "func:" + key.split(":func:", 1)[1]
        if key.startswith("mount:"):
            rest = key.split(":", 1)[1]
            if rest.startswith("func:"):
                key = rest
            elif rest in FUNC_NAMES:
                key = "func:" + rest
            else:
                key = "mount"
        if key.startswith("func:"):
            fid = key[5:].strip()
            if fid in FUNC_NAMES:
                return "ball", f"func:{fid}", False
            return "ball", None, False
        if key in ("test", "dev:test"):
            if self._dev_visible():
                return "dev", None, False
            return "system", None, False
        if key.startswith("dev:") and key not in ALL_PAGE_IDS:
            return ("dev", None, False) if self._dev_visible() else ("system", None, False)
        if key.startswith("developer:"):
            return ("dev", None, False) if self._dev_visible() else ("system", None, False)
        target, anchor = key, None
        if key in LEGACY_ROUTE_MAP:
            target, anchor = LEGACY_ROUTE_MAP[key]
        elif key not in ALL_PAGE_IDS:
            return None, None, False
        if (target == DEV_CATEGORY_ID or target.startswith(DEV_CATEGORY_ID + ":")) and not self._dev_visible():
            target, anchor = "system", None
        if target not in ALL_PAGE_IDS:
            return None, None, False
        return target, anchor, target in SUBPAGE_IDS

    def _save_current_scroll(self) -> None:
        r = getattr(self, "_route", None)
        sc = getattr(self, "_page_scrolls", {}).get(r)
        if sc is None:
            return
        try:
            self._scroll_positions[r] = int(sc.verticalScrollBar().value())
        except RuntimeError:
            pass

    def _resolve_anchor_widget(self, anchor):
        if not anchor:
            return None
        w = self._anchor_widgets.get(anchor)
        if w is not None:
            return w
        if str(anchor).startswith("func:"):
            fid = str(anchor).split(":", 1)[1]
            rows = getattr(self, "_ball_row_widgets", {}) or {}
            return rows.get(fid) or rows.get("add:" + fid)
        return None

    def _expand_advanced_for_anchor(self, group_key: str) -> None:
        """T03_DEEPLINK: 旧 island/card/page 深链接 → 展开高级外观与目标参数组（不改配置）。"""
        adv = getattr(self, "adv_appearance_section", None)
        if adv is None:
            return
        group = {"island": getattr(self, "adv_island_group", None),
                 "card": getattr(self, "adv_card_group", None),
                 "page": getattr(self, "adv_page_group", None)}.get(str(group_key or ""))
        if not adv.expanded:
            adv.set_expanded(True, animate=False)
        if group is not None and not group.expanded:
            group.set_expanded(True, animate=False)
        try:
            self.layout().activate()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.stack.currentWidget().updateGeometry()
        except Exception:  # noqa: BLE001
            pass

    def _scroll_to_adv_group(self, route: str, anchor) -> None:
        if getattr(self, "_route", None) != route:
            return
        sc = self._page_scrolls.get(route)
        group = self._resolve_anchor_widget(anchor)
        if sc is None or group is None:
            return
        try:
            bar = sc.verticalScrollBar()
            y = group.mapTo(sc.inner, QtCore.QPoint(0, 0)).y()
            bar.setValue(max(bar.minimum(), min(bar.maximum(), int(y - 6))))
        except RuntimeError:
            pass

    def _restore_scroll_or_anchor(self, route: str, anchor) -> None:
        if getattr(self, "_route", None) != route:
            return
        sc = self._page_scrolls.get(route)
        if sc is None:
            return
        if anchor and str(anchor).startswith("adv:"):
            self._expand_advanced_for_anchor(str(anchor).split(":", 1)[1])
            QtCore.QTimer.singleShot(0, lambda r=route, a=anchor: self._scroll_to_adv_group(r, a))
            return
        if route == "ball" and str(anchor) in ("func:clock", "func:weather"):
            # T06_DEEPLINK: 旧 func:clock / func:weather 自动展开对应显示设置组并滚动定位
            self._expand_ball_for_anchor(str(anchor).split(":", 1)[1])
            QtCore.QTimer.singleShot(0, lambda r=route, a=anchor: self._scroll_to_adv_group(r, a))
            return
        try:
            bar = sc.verticalScrollBar()
        except RuntimeError:
            return
        w = self._resolve_anchor_widget(anchor) if anchor else None
        if w is not None:
            try:
                sc.ensureWidgetVisible(w, 0, 24)
                return
            except Exception:  # noqa: BLE001
                pass
        try:
            val = int(self._scroll_positions.get(route, 0) or 0)
            bar.setValue(max(bar.minimum(), min(bar.maximum(), val)))
        except RuntimeError:
            pass

    def open_route(self, route: str, direction: int | None = None, anchor: str | None = None):
        """统一页面分发：旧路由转换、可见性回落、标题/返回/高亮/滚动位置。所有入口最终都经此方法。"""
        target, resolved_anchor, show_back = self.resolve_route(route)
        if target is None:
            return False
        if getattr(self, "_page_sorting", False) and str(target).split(":", 1)[0] != "pages":
            self._cancel_page_sort_state()
        if anchor is None:
            anchor = resolved_anchor
        self._save_current_scroll()
        top = target.split(":", 1)[0]
        dir_ = 1 if direction is None else int(direction)
        self._route = target
        self._current = top
        self._sub = target.split(":", 1)[1] if ":" in target else None
        self._pending_anchor = anchor
        self._set_active_category(top)
        meta = self.page_registry.get(target, {})
        self.title.setText(str(meta.get("title") or target))
        self.back_btn.setVisible(bool(show_back))
        idx = self._page_stack_idx.get(target)
        if idx is None:
            return False
        self._slide_to(idx, dir_)
        QtCore.QTimer.singleShot(0, lambda t=target, a=anchor: self._restore_scroll_or_anchor(t, a))
        if target == "system:update":
            # T11: 每次进入更新页只同步状态；不因界面进入/刷新自动重复弹出安装确认
            try:
                self._refresh_update_env_label()
            except Exception:  # noqa: BLE001
                pass
            if not getattr(self, "_update_checked", False):
                QtCore.QTimer.singleShot(120, lambda: self._check_update(True))
            elif getattr(self, "_update_release", None) is not None and not self._update_downloading:
                QtCore.QTimer.singleShot(120, self._refresh_update_page_state)
        return True

    def _open_category(self, cid: str):
        return self.open_route(cid, direction=1)

    # 旧入口方法保留为路由包装（外部/测试/旧深链接统一经 resolve_route 转换）
    def _open_island_settings(self):
        return self.open_route("appearance:island")

    def _open_button_settings(self):
        return self.open_route("appearance:button")

    def _open_capsule_settings(self):
        return self.open_route("appearance:capsule")

    def _open_card_settings(self):
        return self.open_route("appearance:card")

    def _open_appearance_pages(self):
        return self.open_route("appearance:page")

    def _open_ball_settings(self):
        return self.open_route("ball")

    def _open_func_settings(self, fid: str):
        return self.open_route(f"func:{fid}")

    def _open_clock_settings(self):
        return self.open_route("func:clock")

    def _go_root(self):
        route = getattr(self, "_route", None)
        if getattr(self, "_page_sorting", False):
            self._cancel_page_sort_state()
        if route and ":" in route:
            parent = route.split(":", 1)[0]
            return self.open_route(parent, direction=-1)
        if self._current is None and route is None:
            return
        self._save_current_scroll()
        self._route = None
        self._sub = None
        self._current = None
        self.title.setText("设置")
        self.back_btn.setVisible(False)
        self._set_active_category(None)
        self._slide_to(0, -1)

    def set_bridge_status(self, online: bool):
        """T07_HARNESS_DEV: 仅更新开发者页调试信息区的 Harness 状态（普通面板不再显示）。"""
        self._bridge_online = bool(online)
        lbl = getattr(self, "dev_bridge_label", None)
        if lbl is None:
            return
        if online:
            lbl.setText("● Harness 已连接")
            lbl.set_color(QtGui.QColor("#55c98a"))
        else:
            lbl.setText("● Harness 未连接")
            lbl.set_color(QtGui.QColor("#8a8a8a"))

    # ---------- T07 配置重载与界面同步 ----------
    def _sync_card_glass_controls(self):
        fx = getattr(self, "card_fx_wrap", None)
        tg = getattr(self, "card_glass_toggle", None)
        old = getattr(self, "_card_fx_anim", None)
        if old is not None:
            try:
                old.stop()
            except RuntimeError:
                pass
            self._card_fx_anim = None
        if tg is None:
            return
        try:
            on = float(self.cb.get("get_ui_param", lambda k, d: d)("card_glass_enabled", 1.0)) >= 0.5
        except Exception:  # noqa: BLE001
            on = True
        tg.set_on(bool(on), animate=False)
        if fx is not None:
            eff = getattr(self, "_card_fx_eff", None)
            if eff is None:
                eff = QtWidgets.QGraphicsOpacityEffect(fx)
                self._card_fx_eff = eff
                fx.setGraphicsEffect(eff)
            if on:
                fx.show()
                fx.setMaximumHeight(16777215)
                eff.setOpacity(1.0)
            else:
                fx.hide()
                fx.setMaximumHeight(0)
                eff.setOpacity(0.0)

    def prepare_for_reload(self):
        """T07_LOAD_PREP: 配置重载/同步前安全取消未提交交互（不改报告草稿等非配置输入）。"""
        was = getattr(self, "_syncing", False)
        try:
            for s in self.findChildren(Slider):
                try:
                    s.cancel_drag()
                except RuntimeError:
                    pass
            cb = self.cb.get("discard_previews")
            if callable(cb):
                try:
                    cb()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            self._preview_active = False
            try:
                self._refresh_preview_controls()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            lst = getattr(self, "ball_mount_list", None)
            if lst is not None:
                try:
                    lst._cancel_drag()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            pl = getattr(self, "page_list", None)
            if pl is not None:
                try:
                    pl.cancel_drag()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            if getattr(self, "_page_sorting", False):
                try:
                    if pl is not None:
                        pl.set_sorting(False)
                    self._page_sorting = False
                    btn = getattr(self, "sort_btn", None)
                    if btn is not None:
                        btn.set_text("排序")
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            for sec in self.findChildren(CollapseSection):
                try:
                    sec.finish_animation()
                except RuntimeError:
                    pass
        finally:
            self._syncing = was

    def _sync_pages_list(self):
        """T07_SYNC: 功能中心页面列表就地同步顺序/开关（页面集合变化时才替换动态列表控件）。"""
        pl = getattr(self, "page_list", None)
        if pl is None:
            return
        raw = self.cb.get("get_pages", lambda: [])() or []
        entries = []
        for item in raw:
            try:
                key, title = item[0], item[1]
            except Exception:  # noqa: BLE001
                continue
            try:
                on = bool(self.cb.get("is_page_on", lambda k: False)(key))
            except Exception:  # noqa: BLE001
                on = False
            entries.append((str(key), str(title), on))
        cur_keys = [r.key for r in pl.rows]
        new_keys = [k for k, _, _ in entries]
        if set(cur_keys) == set(new_keys) and len(cur_keys) == len(new_keys):
            by = {r.key: r for r in pl.rows}
            pl._order = [by[k] for k in new_keys]
            on_map = {k: on for k, _, on in entries}
            for row in pl.rows:
                if row.toggle is not None:
                    row.toggle.set_on(bool(on_map.get(row.key, False)), animate=False)
            pl._place_all(False)
            self.page_toggles = pl.toggles()
        else:
            new_list = PageSortList(entries)
            new_list.toggle_cb = lambda k, on: self.cb["page"](k, on)
            new_list.order_changed.connect(lambda keys: self.cb.get("reorder_pages", lambda k: None)(keys))
            parent = pl.parentWidget()
            lay = parent.layout() if parent is not None else None
            if lay is not None:
                idx = lay.indexOf(pl)
                lay.removeWidget(pl)
                pl.setParent(None)
                pl.deleteLater()
                lay.insertWidget(max(0, idx), new_list)
                self.page_list = new_list
                self.page_toggles = new_list.toggles()
        if getattr(self, "_page_sorting", False):
            self._page_sorting = False
            try:
                self.page_list.set_sorting(False)
                sb = getattr(self, "sort_btn", None)
                if sb is not None:
                    sb.set_text("排序")
            except Exception:  # noqa: BLE001
                pass

    def sync_from_config(self):
        """T07_SYNC: 从当前配置原地同步全部设置控件/页面可见性/折叠与滚动（不重建面板、不触发业务回调、不写盘）。
        保护：同步期间 _syncing=True；所有控件使用不发射信号的 setter；异常向上抛出供 reload 失败回滚。"""
        if getattr(self, "_syncing", False):
            return False
        self._syncing = True
        try:
            self.prepare_for_reload()
            route_before = str(getattr(self, "_route", None) or "")
            sc_before = self._page_scrolls.get(route_before)
            scroll_before = int(sc_before.verticalScrollBar().value()) if sc_before is not None else None

            def _get(name, default):
                try:
                    cb = self.cb.get(name)
                    return cb() if callable(cb) else default
                except Exception:  # noqa: BLE001
                    return default

            # 1) 外观顶部三项
            cur = str(_get("get_theme", "auto") or "auto")
            tp = getattr(self, "theme_picker", None)
            if tp is not None:
                tp.current = cur if cur in THEME_ORDER else "auto"
                tp.update()
            ss = getattr(self, "style_seg", None)
            if ss is not None:
                st = str(_get("get_style", "snap") or "snap")
                ss.set_index(STYLE_ORDER.index(st) if st in STYLE_ORDER else 0, emit=False)
            es = getattr(self, "expand_seg", None)
            if es is not None:
                em = str(_get("get_expand_mode", "hover") or "hover")
                es.set_index(EXPAND_ORDER.index(em) if em in EXPAND_ORDER else 0, emit=False)
            # 2) 高级外观 15 项参数
            self._refresh_preview_controls()
            self._sync_card_glass_controls()
            # 3) 主页五项
            for key, tg in (getattr(self, "home_toggles", {}) or {}).items():
                g = self.cb.get("get_home_opt")
                tg.set_on(bool(g(key)) if callable(g) else True, animate=False)
            # 4) 功能中心页面显隐/排序/主页常显 + 音乐来源
            self._sync_pages_list()
            self._refresh_playlist()
            # 5) 灵动球：总开关、循环、挂载/候选列表 + 时钟/天气显示参数
            self.sync_ball_ui()
            # 6) 行为设置
            for attr, getter, default in (("t_pt", "get_passthrough", False),
                                          ("t_cap", "get_capture", True),
                                          ("t_top", "get_always_on_top", True),
                                          ("t_center", "get_center", False),
                                          ("t_auto", "get_autostart", False)):
                t = getattr(self, attr, None)
                if t is not None:
                    t.set_on(bool(_get(getter, default)), animate=False)
            seg = getattr(self, "station_seg", None)
            if seg is not None:
                act = str(_get("get_station_action", "copy") or "copy").lower()
                act = "move" if act == "move" else "copy"
                seg.set_index(1 if act == "move" else 0, emit=False)
                self._sync_station_action_hint(act)
            # 7) 系统设置（记忆位置 / 开发者模式 / 预设状态）
            tr = getattr(self, "t_remember", None)
            if tr is not None:
                tr.set_on(bool(_get("get_remember_pos", False)), animate=False)
            pst = self.cb.get("get_preset_status")
            if callable(pst):
                val = pst()
                if isinstance(val, (list, tuple)) and len(val) == 2:
                    self._set_preset_status(bool(val[0]), str(val[1]))
            # 8) 开发者模式可见性/焦点/回落 + 调试控件 + Harness 状态
            self.apply_dev_mode_state()
            # 9) 路由有效性（开发者关闭或未知路由回落系统）
            r = str(getattr(self, "_route", None) or "")
            if r:
                target, _anchor, _show_back = self.resolve_route(r)
                if target is None or (target == DEV_CATEGORY_ID and not self._dev_visible()):
                    self.open_route("system", direction=-1)
            # 10) 同路由滚动位置保留
            if scroll_before is not None and str(getattr(self, "_route", None) or "") == route_before:
                sc_now = self._page_scrolls.get(route_before)
                if sc_now is not None:
                    bar = sc_now.verticalScrollBar()
                    bar.setValue(max(bar.minimum(), min(bar.maximum(), int(scroll_before))))
            return True
        finally:
            self._syncing = False

    def export_panel_state(self) -> dict:
        """T07_REBUILD_STATE: 记录重建面板需要保留的用户操作状态（不包含配置值）。"""
        try:
            route = str(getattr(self, "_route", None) or "")
            sc = self._page_scrolls.get(route)
            scroll = int(sc.verticalScrollBar().value()) if sc is not None else 0
            adv = []
            for name in ("adv_appearance_section", "adv_island_group", "adv_card_group", "adv_page_group"):
                sec = getattr(self, name, None)
                adv.append(bool(sec.expanded) if sec is not None else False)
            ball = []
            for name in ("ball_clock_section", "ball_weather_section"):
                sec = getattr(self, name, None)
                ball.append(bool(sec.expanded) if sec is not None else False)
            report = {}
            if hasattr(self, "report_title") and hasattr(self, "report_desc"):
                report = {"type": int(getattr(self.report_type, "index", 0)),
                          "title": str(self.report_title.text()),
                          "desc": str(self.report_desc.toPlainText()),
                          "diag": bool(getattr(self.t_report_diag, "on", True)),
                          "status": str(self.report_status.text()) if hasattr(self, "report_status") else ""}
            return {"route": route, "scroll": scroll, "scroll_map": dict(self._scroll_positions),
                    "adv": adv, "ball": ball, "report": report,
                    "bridge_online": bool(getattr(self, "_bridge_online", False))}
        except Exception:  # noqa: BLE001
            return {}

    def restore_panel_state(self, state: dict):
        """T07_REBUILD_STATE: 在新建面板上恢复折叠状态、滚动位置与报告草稿（不写入配置）。"""
        if not isinstance(state, dict):
            return
        try:
            self._scroll_positions.update(state.get("scroll_map") or {})
        except Exception:  # noqa: BLE001
            pass
        try:
            route = str(state.get("route") or "")
            scroll = int(state.get("scroll") or 0)
            if route:
                self._scroll_positions[route] = scroll
        except Exception:  # noqa: BLE001
            pass
        try:
            adv = state.get("adv") or []
            secs = (self.adv_appearance_section, self.adv_island_group,
                    self.adv_card_group, self.adv_page_group)
            if len(adv) == 4:
                for sec, on in zip(secs, adv):
                    sec.set_expanded(bool(on), animate=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            ball = state.get("ball") or []
            secs = (getattr(self, "ball_clock_section", None), getattr(self, "ball_weather_section", None))
            if len(ball) == 2:
                for sec, on in zip(secs, ball):
                    if sec is not None:
                        sec.set_expanded(bool(on), animate=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            rep = state.get("report") or {}
            if rep:
                self.report_type.set_index(int(rep.get("type", 0)), emit=False)
                self.report_title.setText(str(rep.get("title", "")))
                self.report_desc.setPlainText(str(rep.get("desc", "")))
                self.t_report_diag.set_on(bool(rep.get("diag", True)), animate=False)
                if rep.get("status"):
                    self.report_status.setText(str(rep.get("status")))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        # 滚动位置：布局稳定后恢复到重建前位置（立即一次 + 事件循环一次）
        try:
            route = str(state.get("route") or "")
            scroll = int(state.get("scroll") or 0)
            def _apply_scroll(_r=route, _s=scroll):
                if _r and str(getattr(self, "_route", "") or "") == _r:
                    sc = self._page_scrolls.get(_r)
                    if sc is not None:
                        bar = sc.verticalScrollBar()
                        bar.setValue(max(bar.minimum(), min(bar.maximum(), _s)))
            try:
                if self.layout() is not None:
                    self.layout().activate()
                pg = self.stack.currentWidget()
                if pg is not None:
                    pg.updateGeometry()
            except Exception:  # noqa: BLE001
                pass
            _apply_scroll()
            QtCore.QTimer.singleShot(0, _apply_scroll)
        except Exception:  # noqa: BLE001
            pass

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
        if not os.path.isdir(d):
            self.playlist_info.setText(f"{name} · 路径失效或不存在")
            return
        self.playlist_info.setText(f"{name} · {self._audio_count(d)} 首")

    def _choose_playlist(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "选择音乐文件夹", self._playlist_dir())
        if not d:
            return
        if not os.path.isdir(d):
            self._refresh_playlist()
            return
        try:
            self.cb.get("set_playlist_dir", lambda p: None)(d)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._notify_save_failed(exc)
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

    def _reset_appearance_fold_on_reopen(self) -> None:
        """T03_FOLD_RESET: 每次重新打开设置面板时，高级外观与三个参数组恢复默认折叠（仅界面临时状态）。"""
        adv = getattr(self, "adv_appearance_section", None)
        if adv is None:
            return
        for grp in (getattr(self, "adv_page_group", None),
                    getattr(self, "adv_card_group", None),
                    getattr(self, "adv_island_group", None)):
            if grp is not None:
                grp.reset_collapsed()
        adv.reset_collapsed()
        self._scroll_positions["appearance"] = 0
        sc = getattr(self, "_page_scrolls", {}).get("appearance")
        if sc is not None:
            try:
                sc.verticalScrollBar().setValue(0)
            except RuntimeError:
                pass

    def showEvent(self, e):
        super().showEvent(e)
        self._preview_active = False
        self._reset_appearance_fold_on_reopen()
        self._reset_ball_fold_on_reopen()

    def hideEvent(self, e):
        self._discard_previews()
        super().hideEvent(e)

    def fade_out(self):
        if not self.isVisible():
            return
        self._discard_previews()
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
