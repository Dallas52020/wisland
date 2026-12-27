# -*- coding: utf-8 -*-
"""灵动岛主窗口。

几何有三种模式：
- anchored：吸附在某条屏幕边上，贴边一侧与屏幕边缘通过两侧"表面张力"内凹圆角相连；
- drag：长按后跟随鼠标（弹簧跟随产生拖拽惯性），本体按速度变成泪滴形；
         离开原边缘时液桥被拉长、变细，超过阈值后断开，边缘残留的小水滴缩回；
         靠近任意边缘时会重新"伸出"液桥；
- snap：松手后吸附到最近的边，垂直方向欠阻尼弹簧带回弹，冲过边缘时转化为挤压形变。

窗口本身是固定大小的透明分层窗口，跟着本体移动；透明区域不接收鼠标。
毛玻璃 = 截取身后画面（本窗口已排除在截图之外）-> 缩小模糊 -> 纹理画刷填充形状。
"""
from __future__ import annotations

import ctypes
import math
import time
from ctypes import wintypes

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.config import cfg
from .anim import Spring, clamp, lerp, smooth
from .compact import CompactView, FUNC_PAGES, island_edge_width
from .glass import Backdrop, exclude_from_capture
from .nav import NavBar
from .shape import body_path, body_points, deform, drip_path, edge_corners, neck_path, poly_path
from .theme import G, theme

Qt = QtCore.Qt
user32 = ctypes.WinDLL("user32")


class _CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]


user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CURSORINFO)]
user32.GetCursorInfo.restype = wintypes.BOOL
user32.LoadCursorW.restype = ctypes.c_void_p
user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
user32.FindWindowW.restype = wintypes.HWND
_STANDARD_CURSOR_HANDLES: set[int] = set()
for _cursor_id in range(32512, 32652):
    _hcur = user32.LoadCursorW(None, _cursor_id)
    if _hcur:
        _STANDARD_CURSOR_HANDLES.add(int(_hcur))


class GridOverlay(QtWidgets.QWidget):
    """开发对齐用的网格，叠在展开内容上，不吃鼠标。"""
    def __init__(self, parent):
        super().__init__(parent)
        self.step = 16
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def paintEvent(self, e):
        s = max(4, int(self.step))
        if s < 4:
            return
        p = QtGui.QPainter(self)
        c = QtGui.QColor(theme.text())
        c.setAlpha(26)
        p.setPen(QtGui.QPen(c, 1))
        w, h = self.width(), self.height()
        x = s
        while x < w:
            p.drawLine(x, 0, x, h)
            x += s
        y = s
        while y < h:
            p.drawLine(0, y, w, y)
            y += s
        p.end()

WIN_W, WIN_H = 900, 680          # 窗口（逻辑像素），需容纳展开尺寸 + 液桥 + 阴影
EXP_W = 660
PAD = 12
NAV_H = 44  # NAV_SCALE: 放大版
FILLET = 13.0                    # 贴边两侧内凹圆角
BREAK = 64.0                     # 液桥拉断距离
JOIN = 30.0                      # 靠近到这个距离时液桥伸出
EDGE_MARGIN = 6
FLOAT_GAP = 20                   # 悬浮态离屏幕边缘一格（跟随开发者网格间距）
STRIP_LENGTH, STRIP_DEPTH = 96.0, 4.0

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
WM_HOTKEY = 0x0312
HSHELL_FLASH = 0x8006
MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000

user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.RegisterWindowMessageW.restype = wintypes.UINT


def parse_hotkey(s: str) -> tuple[int, int] | None:
    parts = [x.strip().lower() for x in (s or "").split("+") if x.strip()]
    if not parts:
        return None
    mods = 0
    vk = 0
    for x in parts:
        if x in MOD:
            mods |= MOD[x]
        elif len(x) == 1 and x.isalnum():
            vk = ord(x.upper())
        elif x.startswith("f") and x[1:].isdigit():
            vk = 0x70 + int(x[1:]) - 1
        elif x == "space":
            vk = 0x20
    return (mods | MOD_NOREPEAT, vk) if vk else None


class _RightClickHook:
    """穿透模式下窗口对鼠标完全透明；用低级鼠标钩子只截获落在灵动岛上的右键。
    只在穿透模式开启时安装，回调对非右键消息立即放行。"""
    WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205

    def __init__(self, island):
        self.island = island
        self.handle = None
        self._proc = None

    def install(self):
        if self.handle:
            return
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        u.SetWindowsHookExW.restype = ctypes.c_void_p
        u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        u.CallNextHookEx.restype = LRESULT
        u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        k.GetModuleHandleW.restype = wintypes.HMODULE
        self._u = u
        isl = self.island

        def proc(code, wparam, lparam):
            if code == 0 and wparam == 0x020A:        # WM_MOUSEWHEEL
                info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                dpr = isl.scr.devicePixelRatio()
                sg = isl.scr.geometry()
                lx = sg.x() + (info.pt.x - sg.x()) / dpr
                ly = sg.y() + (info.pt.y - sg.y()) / dpr
                if isl.isVisible() and not isl.expanded and isl._inside(QtCore.QPoint(round(lx), round(ly))):
                    delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                    QtCore.QTimer.singleShot(0, lambda d=delta: isl.wheel_compact.emit(1 if d > 0 else -1))
                    return 1
            if code == 0 and wparam in (self.WM_RBUTTONDOWN, self.WM_RBUTTONUP):
                info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                # 钩子坐标是物理像素，换算成 Qt 逻辑坐标
                dpr = isl.scr.devicePixelRatio()
                sg = isl.scr.geometry()
                lx = sg.x() + (info.pt.x - sg.x()) / dpr
                ly = sg.y() + (info.pt.y - sg.y()) / dpr
                if isl.isVisible() and isl._inside(QtCore.QPoint(round(lx), round(ly))):
                    if wparam == self.WM_RBUTTONUP:
                        pos = QtCore.QPoint(round(lx), round(ly))
                        QtCore.QTimer.singleShot(0, lambda: isl.menu_requested.emit(pos))
                    return 1          # 吞掉右键，不传给下面的窗口
            return u.CallNextHookEx(self.handle, code, wparam, lparam)

        self._proc = HOOKPROC(proc)
        self.handle = u.SetWindowsHookExW(14, self._proc, k.GetModuleHandleW(None), 0)

    def remove(self):
        if self.handle:
            self._u.UnhookWindowsHookEx(self.handle)
        self.handle = None
        self._proc = None


class _Veil(QtWidgets.QWidget):
    """内容渐显用的"玻璃面纱"：盖在内容上，画和灵动岛完全相同的玻璃，不透明度从 1 降到 0。
    普通子控件、与灵动岛同一次绘制，不会像 QGraphicsOpacityEffect 那样出现没有玻璃底的帧。"""

    def __init__(self, island):
        super().__init__(island)
        self.island = island
        self.alpha = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, e):
        if self.alpha <= 0.002:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(self.alpha)
        p.translate(-self.x(), -self.y())
        # 只用主题底色遮盖内容做淡入；不再重复画整块玻璃，避免光泽叠加导致展开瞬间"亮一下"
        p.fillPath(self.island.path, theme.tint())
        p.end()


class _BlankDoubleClick(QtCore.QObject):
    """灵动岛展开后，双击空白区域（不是按钮 / 输入框等控件）也切换 悬停展开 ↔ 长关。"""

    def __init__(self, island):
        super().__init__(island)
        self.island = island

    def eventFilter(self, obj, ev):
        if ev.type() != QtCore.QEvent.Type.MouseButtonDblClick or not isinstance(obj, QtWidgets.QWidget):
            return False
        isl = self.island
        if obj is isl or obj.window() is not isl or ev.button() != Qt.MouseButton.LeftButton:
            return False
        if self._blank(obj, ev):
            isl.toggle_long_off()
            return True
        return False

    @staticmethod
    def _blank(w, ev) -> bool:
        from .nav import NavBar
        from .pages.base import Page
        from .widgets import Card
        if isinstance(w, NavBar):
            return w._hit(ev.position()) < 0
        if isinstance(w, (Page, Card, QtWidgets.QStackedWidget)):
            return True
        if type(w) is QtWidgets.QWidget:                 # 普通容器（内容区、滚动区内层等）
            return True
        p = w.parentWidget()
        if isinstance(p, QtWidgets.QAbstractScrollArea) and w is p.viewport():
            return True
        return False


class Island(QtWidgets.QWidget):
    expanded_changed = QtCore.Signal(bool)
    hotkey = QtCore.Signal(str)
    flash = QtCore.Signal(int)
    wheel_compact = QtCore.Signal(int)
    menu_requested = QtCore.Signal(QtCore.QPoint)
    lock_changed = QtCore.Signal(bool)
    passthrough_changed = QtCore.Signal(bool)
    pin_changed = QtCore.Signal(bool)
    mode_changed = QtCore.Signal(str)

    play_pause_requested = QtCore.Signal()      # 收起态音乐视图的播放 / 暂停键
    # PAGE_HEIGHT_SMOOTH: 页面高度调整用临界阻尼弹簧（非线性缓出、无回弹），动画期间帧率封顶 60fps 防卡顿
    PAGE_H_STIFF = 200.0
    PAGE_H_RATIO = 1.0

    def __init__(self, pages: list, peak_fn=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowTitle("灵动小鲸  Whisland")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)   # STATION_DROP: 接收外部文件拖入（收起态自动展开到中转站）
        _app = QtWidgets.QApplication.instance()
        if _app is not None:
            _app.installEventFilter(self)   # STATION_DROP_ROUTE: 子控件上的拖放事件统一转到岛处理
        self.resize(self._win_w(), WIN_H)  # 窗口宽度跟随可调展开宽度
        self.peak_fn = peak_fn or (lambda: 0.0)

        self.backdrop = Backdrop()
        self.compact = CompactView()
        self.pages = pages
        self.page_by_key = {pg.key: pg for pg in pages}

        # ---- 几何状态 ----
        self.edge: str = cfg.get("island.edge", "top")
        if self.edge not in ("top", "bottom", "left", "right"):
            self.edge = "top"
        self.pos_frac: float = float(cfg.get("island.pos", 0.5))
        self.center_locked: bool = bool(cfg.get("island.center_locked", False))
        self.center_locked: bool = bool(cfg.get("island.center_locked", False))
        self.scr: QtGui.QScreen = self._pick_screen()
        self.mode = "anchored"
        self.expanded = False
        cw, ch = self.target_size()
        self.sw = Spring(cw, 300, 0.62, 0.2)
        self.sh = Spring(ch, 300, 0.62, 0.2)
        self.fx = Spring(0, 900, 0.78, 0.2)
        self.fy = Spring(0, 900, 0.78, 0.2)
        self.along = Spring(0, 260, 0.72, 0.2)
        self.gap = Spring(0, 320, 0.40, 0.2)
        self.neck_edge: str | None = None if str(cfg.get("island.style", "snap")) == "float" else self.edge
        self.neck_s = Spring(1, 520, 1.0, 0.01)
        self.drips: list[dict] = []
        self.content_a = Spring(0, 700, 1.0, 0.01)
        self.compact_a = Spring(1, 700, 1.0, 0.01)
        self.drag_off = QtCore.QPointF()
        self.locks: set[str] = set()
        self._t0 = time.perf_counter()
        self._last = self._t0
        self._last_cap = 0.0
        self._win_origin = QtCore.QPoint(0, 0)
        self.path = QtGui.QPainterPath()
        self.body = QtCore.QRectF()
        self._hover_since = None
        self._out_since = None
        self._press: QtCore.QPointF | None = None
        self._outside_prev = False
        self._drop_auto = False          # STATION_DROP: 本次展开是否由外部文件拖入触发
        self._drop_gp = None             # STATION_DROP_ZONE: 最近一次文件拖放事件的全局坐标
        self._global_drag_origin = None  # STATION_DRAG_GLOBAL: 左键按下起点，用于全局拖动检测
        self._ball_press = None          # BALL_MOUNT: 灵动球按下状态（left / right）
        self._ball_press_gp = QtCore.QPoint()
        self._swipe_origin = None        # BALL_SWIPE: 左右拖动切换的按下起点（仅收起态挂载 ≥2 个功能时启用）
        self._swipe_last = 0.0
        self._swipe_acc = 0.0
        self._swipe_on = False
        self._swipe_fired = False
        self._ball_hover_side = None
        self._ball_region = QtCore.QRect()   # BALL_MOUNT_DIRTY: 上一帧灵动球占用的窗口区域（用于擦除旧球像素）
        self._page_fillet_lock = False   # 切页期间锁住上沿液桥圆角
        self._corner_radius = float(cfg.get("island.corner_radius", 30))  # 岛体四角圆角上限（设置窗可调）
        self._fs_hidden = False
        self._prev_fg = None
        self._registered_hotkeys: dict[int, str] = {}
        self._rhook = _RightClickHook(self)
        self._mask_rect = None
        self._floor_t: dict = {}
        self.poke = Spring(0, 380, 0.55, 0.004)
        self._poke_pt = QtCore.QPointF()
        self._poke_sm = QtCore.QPointF()          # 平滑后的按压位置（凹陷跟着鼠标滑动）
        self._floor_on: dict = {}
        self._bd_shown = None
        self._bd_prev = None
        self._bd_fade_t0 = 0.0
        self._shell_msg = 0
        self._dirty = QtCore.QRect()

        # ---- 展开内容 ----
        self.content = QtWidgets.QWidget(self)
        self.nav = NavBar([(pg.key, pg.glyph, pg.title) for pg in pages], self.content, self._nav_h())
        self.stack = QtWidgets.QStackedWidget(self.content)
        for pg in pages:
            self.stack.addWidget(pg)
            pg.island = self
        lay = QtWidgets.QVBoxLayout(self.content)
        lay.setSpacing(0)                 # # NAV_BAND: 上方 4 格给导航栏+设置按钮：导航与内容之间不留非格距
        self._content_lay = lay
        self._nav_bottom = None
        self._place_nav()
        self.nav.changed.connect(self.show_page)
        self.nav.drag_requested.connect(self.begin_drag)
        self.grid_overlay = GridOverlay(self.content)
        self.grid_overlay.hide()
        self.content.hide()
        self.veil = _Veil(self)
        self._opacity: QtWidgets.QGraphicsOpacityEffect | None = None
        default = cfg.get("island.last_tab") or cfg.get("island.default_tab", "home")
        self._page_key = default if default in self.nav.keys() else self.nav.keys()[0]
        self.nav.set_current(self._page_key)
        self.stack.setCurrentWidget(self.page_by_key[self._page_key])

        # ---- 计时器 ----
        self.timer = QtCore.QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(self._frame_ms())
        self.timer.timeout.connect(self._tick)
        self.poll = QtCore.QTimer(self, interval=25, timeout=self._poll_hover)
        self.lp_timer = QtCore.QTimer(self, singleShot=True, interval=260, timeout=self._long_press)
        self._drop_hide_timer = QtCore.QTimer(self, singleShot=True, interval=1000,
                                               timeout=self._on_drop_hide_timeout)
        self._click_timer = QtCore.QTimer(self, singleShot=True, timeout=self._single_click)
        # LIVE_SYNC: 收起态灵动岛 / 灵动球上随时间变化的 UI（时钟秒针、日期等）
        # 在动画帧停止时也需要按秒级重绘，否则会停在旧画面
        self._live_timer = QtCore.QTimer(self, interval=500, timeout=self._repaint_live_compact)
        self._live_timer.start()
        self._dbl_filter = _BlankDoubleClick(self)
        QtWidgets.QApplication.instance().installEventFilter(self._dbl_filter)
        self.backdrop.ready.connect(self._on_backdrop)
        theme.changed.connect(self.update)

        self._place_initial()
        self.refresh_pages()
        QtGui.QGuiApplication.instance().screenRemoved.connect(self._screen_removed)

    def _repaint_live_compact(self):
        """LIVE_SYNC: 动画帧停止的静止时刻，灵动岛 / 灵动球上随时间变化的 UI 仍需实时重绘。"""
        if self.expanded or self._fs_hidden or self.timer.isActive() or self.edge_strip():
            return
        if self.compact.mount_active():
            self.update()

    # ================================================================ 屏幕 / 位置
    def _pick_screen(self) -> QtGui.QScreen:
        screens = QtGui.QGuiApplication.screens()
        name = cfg.get("island.screen_name")
        if name:
            return next((s for s in screens if s.name() == name), QtGui.QGuiApplication.primaryScreen())
        i = int(cfg.get("island.screen", 0) or 0)
        return screens[i] if 0 <= i < len(screens) else QtGui.QGuiApplication.primaryScreen()

    def _screen_removed(self, screen):
        if screen == self.scr:
            self.scr = QtGui.QGuiApplication.primaryScreen()
            if self.mode == "drag":
                QtWidgets.QApplication.restoreOverrideCursor()
            self.mode = "anchored"
            self.drips.clear()
            self._update_geometry(force=True)
            self._kick()

    def _avail(self) -> QtCore.QRectF:
        return QtCore.QRectF(self.scr.availableGeometry())

    def _line(self, edge: str, R: QtCore.QRectF | None = None) -> float:
        R = R or self._avail()
        return {"top": R.top(), "bottom": R.bottom() + 1, "left": R.left(), "right": R.right() + 1}[edge]

    def _along_range(self, edge: str, w: float, h: float) -> tuple[float, float]:
        R = self._avail()
        if edge in ("top", "bottom"):
            half = w / 2 + FILLET + EDGE_MARGIN
            return R.left() + half, R.right() + 1 - half
        half = h / 2 + FILLET + EDGE_MARGIN
        return R.top() + half, R.bottom() + 1 - half

    def _anchor_along(self, w: float, h: float) -> float:
        R = self._avail()
        if self.edge in ("top", "bottom"):
            a = R.center().x() if self.center_locked else R.left() + self.pos_frac * R.width()
        else:
            a = R.center().y() if self.center_locked else R.top() + self.pos_frac * R.height()
        lo, hi = self._along_range(self.edge, w, h)
        return clamp(a, lo, hi) if lo <= hi else (lo + hi) / 2

    def _center_on_edge(self, edge: str, along: float, gap: float, w: float, h: float) -> QtCore.QPointF:
        line = self._line(edge)
        if edge == "top":
            return QtCore.QPointF(along, line + gap + h / 2)
        if edge == "bottom":
            return QtCore.QPointF(along, line - gap - h / 2)
        if edge == "left":
            return QtCore.QPointF(line + gap + w / 2, along)
        return QtCore.QPointF(line - gap - w / 2, along)

    def _place_initial(self):
        self._update_geometry(force=True)

    # ================================================================ 展开 / 收起
    def expanded_size(self) -> tuple[float, float]:
        """打开时的尺寸（按上次停留的页面的高度）。"""
        pg = self.stack.currentWidget()   # PAGE_ORDER_FIX: 页面列表可重排，不能再用 stack 索引去取 pages
        # TOP4: 顶部内缩量等量加到总高，页面自身可用高度不变
        # # NAV_GAP: 导航栏距黑色上沿留 1 格：底部内距 + 导航上方留白 + 导航 + 页面顶部内缩 + 页面高
        _step = self._grid_step_px()
        _h = PAD + _step + self._nav_h() + self._page_top_inset() + pg.preferred_height()
        # GRID_H: 整块展开高度必须是 1 格的整数倍——PAD=12px 这种固定边距会让底部
        # 露出不足一格的碎边（页面自身高度已按格算好，这里补到整格，不再动页面）
        _h = _step * math.ceil(_h / _step - 1e-6)
        return self.expand_width(), float(_h)

    def target_size(self) -> tuple[float, float]:
        if self.expanded:
            return self.expanded_size()
        if self.edge_strip() and self.mode != "drag" and not self.compact.drop_hint:
            if self.edge in ("top", "bottom"):
                return STRIP_LENGTH, STRIP_DEPTH
            return STRIP_DEPTH, STRIP_LENGTH
        return self.compact.size_hint()

    def set_always_on_top(self, on: bool):
        """切换全局置顶：关掉后普通窗口可以盖住灵动岛。"""
        on = bool(on)
        want = Qt.WindowType.WindowStaysOnTopHint
        cur = bool(self.windowFlags() & want)
        if cur == on:
            return
        self.setWindowFlag(want, on)
        self.show()  # Windows 上切窗口标志后需要重新 show 才生效

    def edge_strip(self) -> bool:
        return self.island_style() == "strip"

    def set_edge_strip(self, enabled: bool):
        """兼容旧入口：开关极简细边样式。"""
        self.set_island_style("strip" if enabled else "snap")

    def set_center_locked(self, on: bool, save: bool = True):
        """居中锁定：固定在当前屏幕顶部/侧边正中并禁止拖动；关闭后恢复原位置。
        T07_RELOAD: save=False 时仅同步运行态，不写配置。"""
        on = bool(on)
        if on == self.center_locked:
            return
        if on:
            self._saved_pos_frac = self.pos_frac
            self.pos_frac = 0.5
        else:
            self.pos_frac = getattr(self, "_saved_pos_frac", 0.5)
        self.center_locked = on
        if save:
            # T07R2_ATOMIC: 位置与锁定开关一次写入，避免只写一半
            cfg.set_many({"island.center_locked": on, "island.pos": round(self.pos_frac, 4)}, save=True)
        self._kick()

    def corner_radius(self) -> float:
        return getattr(self, "_corner_radius", 30.0)

    def set_corner_radius(self, r: float, save: bool = True):
        r = max(0.0, min(60.0, float(r)))
        self._corner_radius = r
        if save:
            cfg.set("island.corner_radius", round(r, 2))
        self._kick()


    # ---- 展开宽度（4 格步进可调） ----
    def _grid_step_px(self) -> float:
        """开发者网格间距（px），宽度按 4 格步进。"""
        try:
            return float(max(4, min(64, int(cfg.get("dev.grid_step", 20)))))
        except Exception:
            return 20.0

    def _width_step(self) -> float:
        return max(4.0, self._grid_step_px() * 4.0)

    def _nav_h(self) -> int:
        # NAV_BAND: 上方 4 格给导航栏+设置按钮
        """导航栏高度：2 格，与网格严格对齐（上方 4 格留给导航+设置按钮）。"""
        return int(self._grid_step_px() * 2)

    def _width_min(self) -> float:
        """最小展开宽度：41 格，保证所有导航按钮放得下。"""
        return float(self._grid_step_px() * 41.0)

    # ---- TOP4: 页面第一行距展开页上沿 4 格 ----
    def _page_top_inset(self) -> int:
        """页面内容区顶部内缩量：让第一行距展开页上沿正好 4 格。"""
        goal = float(self._grid_step_px() * 4.0)
        if self.edge == "bottom":
            base = float(PAD)
        else:
            # # NAV_GAP: 导航栏距黑色上沿留 1 格：导航上方留白 + 导航本身高度
            base = float(self._grid_step_px() + self._nav_h())
        return int(max(0.0, round(goal - base)))

    def _sync_page_inset(self):
        """把 stack 的内缩同步成 4 格口径（对所有页面生效）。"""
        st = getattr(self, "stack", None)
        if st is None:
            return
        extra = self._page_top_inset()
        m = st.contentsMargins()
        if m.top() != extra or m.left() or m.right() or m.bottom():
            # TOP4: 只压顶部；QStackedWidget 的 layout 默认四边 9px，不能沿用
            st.setContentsMargins(0, extra, 0, 0)

    def expand_width(self) -> float:
        """展开宽度：以 4 格为步进在 660 基础上增减。"""
        try:
            raw = float(cfg.get("island.expand_width", 660))
        except Exception:
            raw = 660.0
        step = self._width_step()
        w = 660.0 + round((raw - 660.0) / step) * step
        # WIDTH_MIN_41_CELLS: 下限 41 格（导航按钮放得下）
        return float(max(self._width_min(), min(1140.0, w)))

    def set_expand_width(self, px: float, save: bool = True):
        """设置展开宽度（吸附到 4 格整数倍）；已展开时立刻改整个展开页宽度。"""
        step = self._width_step()
        w = 660.0 + round((float(px) - 660.0) / step) * step
        w = float(max(self._width_min(), min(1140.0, w)))
        if save:
            cfg.set("island.expand_width", int(round(w)))
        else:
            # T03_WIDTH_PREVIEW: 预览走独立预览层，实时生效且不会进入持久化配置
            cfg.set_preview("island.expand_width", int(round(w)))
        self.resize(self._win_w(), WIN_H)
        if self.expanded:
            # 展开态：直接重定形状弹簧目标，整页宽度跟着滑块实时变
            tw, th = self.target_size()
            self.sw.to(tw, 420, 0.95)
            self.sh.to(th, 420, 0.95)
            self.content.setGeometry(self._content_rect(tw, th, self.body))
        self._kick()

    def _win_w(self) -> int:
        """窗口宽度：至少 WIN_W，且能容纳当前展开宽度 + 阴影余量。"""
        return int(max(WIN_W, self.expand_width() + 140.0))

    def island_style(self) -> str:
        """灵动岛样式：snap=吸附边缘，float=悬浮胶囊，strip=极简细边。"""
        s = str(cfg.get("island.style", "snap") or "snap")
        return s if s in ("snap", "float", "strip") else "snap"

    def float_gap(self) -> float:
        """悬浮态下胶囊离屏幕边缘的距离：一格（开发者网格间距，默认 20px）。"""
        if self.island_style() != "float":
            return 0.0
        try:
            return float(max(4, min(64, int(cfg.get("dev.grid_step", 20)))))
        except Exception:
            return float(FLOAT_GAP)

    def set_island_style(self, s: str, save: bool = True):
        s = s if s in ("snap", "float", "strip") else "snap"
        if save:
            # T07R2_ATOMIC: 样式与旧「极简细边」开关一次写入
            cfg.set_many({"island.edge_strip": False, "island.style": s}, save=True)
        else:
            cfg.set("island.edge_strip", False, save=False)
            cfg.set("island.style", s, save=False)
        if s == "float":
            self.neck_edge = None
            self.neck_s.snap(0)
        elif self.neck_edge is None:
            self.neck_edge = self.edge
            self.neck_s.snap(0)
            if not self.expanded:
                self.neck_s.to(1, 520, 1.0)
        self._update_geometry(force=True)
        self._kick()

    def expand(self, page: str | None = None):
        if self.mode != "anchored" or self._fs_hidden:
            return
        if not self.expanded:
            # 打开时停留在上次收起前的页面（热键 / 托盘等指定了页面的除外）
            self.show_page(page or self._page_key)
        elif page:
            self.show_page(page)
        if not self.expanded:
            self.expanded = True
            self.compact_a.to(0, 900, 1.0)
            self.poke.snap(0.0)                       # 展开时清掉按压形变
            # 重置形状下限追踪：否则第二次展开时旧的 _floor_on 会把弹簧瞬间贴到终点，动画变闪烁
            self._floor_t.clear()
            self._floor_on.clear()
            w, h = self.target_size()
            self.sw.to(w, 420, 0.95)
            self.sh.to(h, 420, 0.95)
            self.content_a.snap(0)
            tw, th = self.target_size()
            self.content.setGeometry(self._content_rect(tw, th))   # 先隐藏，形状长大后再显示
            if self.passthrough():
                self._apply_passthrough()
            self._defer_show(self.stack.currentWidget())
            self.expanded_changed.emit(True)
        self._kick()

    def collapse(self):
        if not self.expanded or self.pinned():     # 图钉：保持展开
            return
        self.expanded = False
        self.content_a.snap(0)
        self.content.hide()                   # 立即隐藏内容，玻璃形状再收回胶囊
        self.veil.hide()
        self.release_focus()
        if self.passthrough():
            self._apply_passthrough()
        self.locks.discard("pin")
        self.stack.currentWidget().on_hide()
        if cfg.get("island.last_tab") != self._page_key:
            # T07R2_CORRUPT_GUARD: 页面状态属于后台自动写入；配置读取异常保护时仅更新内存不写盘
            with cfg.auto_write():
                cfg.set("island.last_tab", self._page_key, save=True)          # 下次（包括重启后）打开仍是这一页
        self.expanded_changed.emit(False)
        self._kick()

    def toggle(self, page: str | None = None):
        if page and page not in self.nav.keys():
            return
        if self.expanded and (page is None or page == self._page_key):
            if self.pinned():
                self.set_pinned(False)
            self.collapse()
        else:
            self.expand(page)
            self.locks.add("pin")

    def refresh_pages(self):
        # T04_HOME_ALWAYS: 主页始终保留在导航中（即使配置里混入 home 也不隐藏）
        hidden = [k for k in (cfg.get("island.hidden_pages") or []) if k != "home"]
        items = [(pg.key, pg.glyph, pg.title) for pg in self.pages if pg.key == "home" or pg.key not in hidden]
        current = self._page_key if any(key == self._page_key for key, _, _ in items) else "home"
        self.nav.set_items(items, current)
        self.show_page(current)

    def show_page(self, key: str):
        keys = self.nav.keys()
        if key not in keys:
            return
        old = self.stack.currentIndex()
        old_pg = self.stack.currentWidget()   # PAGE_ORDER_FIX: 用当前控件而不是 pages[索引]
        pg = self.page_by_key[key]
        i = self.stack.indexOf(pg)
        self._page_key = key
        self.nav.set_current(key)
        if i != old:
            if self.expanded and old_pg is not None:
                old_pg.on_hide()
            self.stack.setCurrentIndex(i)
            if self.expanded:
                self._defer_show(pg)
        if self.expanded:
            w, h = self.target_size()
            if i != old:
                self._page_fillet_lock = True   # 切页：只让下沿动画，上沿两角保持静止
            self.sw.to(w, 440, 0.6)
            self.sh.to(h, self.PAGE_H_STIFF, self.PAGE_H_RATIO)
        self._kick()

    def _defer_show(self, pg):
        """页面的数据刷新稍后执行，让形变动画先跑起来。"""
        QtCore.QTimer.singleShot(40, lambda: pg.on_show() if self.expanded and self.stack.currentWidget() is pg else None)

    def page_size_changed(self):
        """页面内容高度变化时由页面调用：使用慢速临界阻尼弹簧（无回弹）。"""
        if self.expanded:
            w, h = self.target_size()
            if abs(self.sh.target - h) < 0.5:
                return
            self.sh.to(h, self.PAGE_H_STIFF, self.PAGE_H_RATIO)
            self._kick()

    def activity(self, act: dict, duration: float = 2.4):
        self.compact.show_activity(act, duration)
        self._kick()

    def _set_content_opacity(self, a: float):
        """不再使用 QGraphicsOpacityEffect：在透明分层窗口里，带效果的子控件会单独重绘，
        偶尔出现"有内容、没有玻璃底"的帧。内容改为：形状长到约 70% 后直接显示（被形状裁剪），收起时立即隐藏。"""
        return

    # ================================================================ 拖动
    def begin_drag(self, gpos: QtCore.QPoint | None = None):
        if self.mode == "drag" or self.passthrough() or self.center_locked:
            return
        gpos = QtCore.QPointF(gpos or QtGui.QCursor.pos())
        c = self.body.center() + QtCore.QPointF(self._win_origin)
        if self.expanded:
            self.expanded = False
            self.content_a.snap(0)
            self._set_content_opacity(0)
            self.content.hide()
            self.release_focus()
            self.locks.discard("pin")
            self.stack.currentWidget().on_hide()
            self.expanded_changed.emit(False)
            # 收成胶囊，中心向鼠标靠拢
            c = QtCore.QPointF(gpos)
        self.compact_a.to(1, 500, 1.0)
        cw, ch = self.compact.size_hint()
        self.sw.to(cw, 300, 0.55)
        self.sh.to(ch, 300, 0.55)
        self.mode = "drag"
        self.fx.snap(c.x())
        self.fy.snap(c.y())
        self.drag_off = c - gpos
        if not (self.body.contains(QtCore.QPointF(gpos) - QtCore.QPointF(self._win_origin))):
            self.drag_off = QtCore.QPointF(0, 0)
        QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
        self._kick()

    def _drag_target(self):
        cursor = QtGui.QCursor.pos()
        target = QtCore.QPointF(cursor) + self.drag_off
        screen = QtGui.QGuiApplication.screenAt(cursor)
        if screen and screen != self.scr:
            self.scr = screen
            self.neck_edge = None
            self.neck_s.snap(0)
            self.drips.clear()
            # 不让弹簧穿过不同 DPI 的屏幕之间没有逻辑坐标的区域。
            self.fx.snap(target.x())
            self.fy.snap(target.y())
        return target

    def _end_drag(self):
        QtWidgets.QApplication.restoreOverrideCursor()
        c = self._drag_target()
        R = self._avail()
        w, h = self.sw.target, self.sh.target
        body = QtCore.QRectF(c.x() - w / 2, c.y() - h / 2, w, h)
        gaps = {
            "top": body.top() - R.top(),
            "bottom": R.bottom() + 1 - body.bottom(),
            "left": body.left() - R.left(),
            "right": R.right() + 1 - body.right(),
        }
        # 横向的边更"吸"一点（胶囊横放时贴左右边比较少见）
        weights = {"top": 1.0, "bottom": 1.0, "left": 1.35, "right": 1.35}
        edge = min(gaps, key=lambda k: gaps[k] * weights[k])
        self.edge = edge
        horiz = edge in ("top", "bottom")
        along0 = c.x() if horiz else c.y()
        v_along = self.fx.v if horiz else self.fy.v
        # 速度投影：朝边缘运动 => gap 减小
        v_toward = (-self.fy.v if edge == "top" else self.fy.v if edge == "bottom"
                    else -self.fx.v if edge == "left" else self.fx.v)
        self.along.snap(along0)
        self.along.v = v_along
        lo, hi = self._along_range(edge, w, h)
        self.along.to(clamp(along0, lo, hi), 240, 0.74)
        self.gap.snap(max(-4.0, gaps[edge]))
        self.gap.v = -v_toward
        self.gap.to(self.float_gap(), 300, 0.38)
        self.mode = "snap"
        if self.neck_edge and self.neck_edge != edge:
            self._break_neck()
        self._kick()

    def _break_neck(self):
        if not self.neck_edge:
            return
        e = self.neck_edge
        horiz = e in ("top", "bottom")
        c = self.body.center() + QtCore.QPointF(self._win_origin)
        s = Spring(7.5, 160, 0.45, 0.05)
        s.to(0)
        self.drips.append({"edge": e, "line": self._line(e), "c": c.x() if horiz else c.y(), "r": s})
        self.neck_edge = None
        self.neck_s.snap(0)

    # ================================================================ 每帧
    def _frame_ms(self) -> int:
        """ANIM_HR: 动画帧间隔跟随屏幕刷新率（60Hz≈16ms / 120Hz≈8ms / 143Hz≈7ms），夹在 4–16ms。"""
        try:
            hz = float(self.scr.refreshRate() or 0.0)
        except Exception:  # noqa: BLE001
            hz = 0.0
        if hz < 30.0:
            hz = 60.0
        return max(4, min(16, int(round(1000.0 / hz))))

    def _set_interval(self, iv: int):
        """ANIM_TICK_FIX: 仅在目标间隔变化时才 setInterval——对运行中的 QTimer 反复 setInterval
        会重启定时器，实际 tick 被拖成成对 16ms（60Hz），高刷屏也上不去。"""
        iv = max(4, int(iv))
        if self.timer.interval() != iv:
            self.timer.setInterval(iv)

    def _kick(self):
        if not self.timer.isActive():
            self._last = time.perf_counter()
            self.timer.start()

    def _needs_frames(self) -> bool:
        if self.mode != "anchored" or self.drips or self._bd_prev is not None:
            return True
        for s in (self.sw, self.sh, self.content_a, self.compact_a, self.neck_s):
            if not s.rest:
                return True
        if not self.expanded and not self._fs_hidden and not self.edge_strip():
            # NO_EDGE_FLOW: 去掉边缘流光后收起态平时是静止的，只在紧凑层确有动画（切换换位/灵动球/活动等）时出帧
            return self.compact.busy()
        return False

    def _tick(self):
        now = time.perf_counter()
        dt = min(1 / 30, max(1 / 240, now - self._last))
        self._last = now

        if self.mode == "drag":
            if not (user32.GetAsyncKeyState(0x01) & 0x8000):
                self._end_drag()
            else:
                cp = self._drag_target()
                self.fx.to(cp.x())
                self.fy.to(cp.y())
        if not self.expanded:
            cw, ch = self.target_size()
            if abs(self.sw.target - cw) > 0.5 or abs(self.sh.target - ch) > 0.5:
                if self.content_a.x < 0.12:
                    self.sw.to(cw, 460, 0.95)
                    self.sh.to(ch, 460, 0.95)
                    if self.compact_a.target < 1:
                        self.compact_a.to(1, 420, 1.0)
        else:
            w, h = self.target_size()
            # 形状长到完整尺寸后才显示内容（之后不会再缩到比内容小），全程不需要遮罩
            if self.sh.x >= h - 1 and self.sw.x >= w - 1 and self.content_a.target < 1:
                self.content_a.snap(0)
                self.content_a.to(1, 700, 1.0)
                tw, th = self.target_size()
                self.content.setGeometry(self._content_rect(tw, th, self.body))
                self.content.show()
                self.veil.setGeometry(self.content.geometry())
                self.veil.alpha = 1.0
                self.veil.show()
                self.veil.raise_()

        for s in (self.sw, self.sh, self.fx, self.fy, self.along, self.gap, self.neck_s,
                  self.content_a, self.compact_a, self.poke):
            s.step(dt)
        if self._page_fillet_lock and self.sh.rest and self.sw.rest:
            self._page_fillet_lock = False
        if abs(self.poke.x) > 0.01 or self.poke.target:
            if self._poke_sm.isNull():
                self._poke_sm = QtCore.QPointF(self._poke_pt)
            self._poke_sm += (self._poke_pt - self._poke_sm) * 0.3
        if not self.expanded:
            # 收起态保持静止：小形象视线固定、不因鼠标靠近变表情
            self.compact.look = QtCore.QPointF(0, 0)
            self.compact.near = False
        if self.expanded:
            # 展开态：越过目标后不再回落到目标以下（保留过冲回弹，但不会比内容小）
            for sp, key in ((self.sw, "w"), (self.sh, "h")):
                if self._floor_t.get(key) != sp.target:
                    self._floor_t[key] = sp.target
                    self._floor_on[key] = sp.x >= sp.target
                if sp.x >= sp.target:
                    self._floor_on[key] = True
                elif self._floor_on.get(key):
                    sp.x, sp.v = sp.target, 0.0
        for d in self.drips:
            d["r"].step(dt)
        self.drips = [d for d in self.drips if not (d["r"].rest or d["r"].x < 0.3 and d["r"].v < 0)]

        if self.mode == "snap" and self.along.rest and self.gap.rest:
            self.mode = "anchored"
            self._place_nav()
            if getattr(self, "_want_startup_expand", False):
                self._want_startup_expand = False
            if self.pinned():
                QtCore.QTimer.singleShot(80, self.expand)
            R = self._avail()
            horiz = self.edge in ("top", "bottom")
            if not self.center_locked:
                self.pos_frac = clamp(((self.along.x - R.left()) / R.width()) if horiz
                                      else ((self.along.x - R.top()) / R.height()), 0, 1)
            with cfg.auto_write():
                cfg.set("island.edge", self.edge, save=False)
                cfg.set("island.pos", round(self.pos_frac, 4), save=False)
                screens = QtGui.QGuiApplication.screens()
                cfg.set("island.screen_name", self.scr.name(), save=False)
                cfg.set("island.screen", screens.index(self.scr) if self.scr in screens else 0)
            self.neck_edge = self.edge
            self.neck_s.to(1)

        # 收起时：内容淡出完成后隐藏
        if not self.expanded and self.content.isVisible() and self.content_a.x < 0.05:
            self.content.hide()
            self._set_content_opacity(0)
        if self.veil.isVisible():
            a = clamp(1.0 - self.content_a.x, 0.0, 1.0)
            if a <= 0.01 or not self.content.isVisible():
                self.veil.hide()
            else:
                self.veil.alpha = a
                if self.veil.geometry() != self.content.geometry():
                    self.veil.setGeometry(self.content.geometry())
                self.veil.update()

        self._update_geometry()
        if not self._needs_frames() and self.mode == "anchored":
            self.timer.stop()
            self._set_interval(self._frame_ms())
        elif self.mode == "anchored" and self.sw.rest and self.sh.rest and not self.expanded:
            # 只有常态动画：表情 / 音乐律动 / 提醒时按屏幕刷新率，空闲（只有圆角呼吸）时 30fps
            self._set_interval(self._frame_ms() if self.compact.busy() else 33)
        else:
            iv = self._frame_ms()
            if self.expanded and self.sw.rest and not self.sh.rest:
                # PAGE_HEIGHT_SMOOTH: 仅高度在变化时把帧率限制在 60fps，降低每帧遮罩/内容重绘压力
                iv = max(16, iv)
            self._set_interval(iv)

    # ================================================================ 形状计算
    def _nearest_edge(self, body: QtCore.QRectF) -> tuple[str, float]:
        R = self._avail()
        gaps = {
            "top": body.top() - R.top(),
            "bottom": R.bottom() + 1 - body.bottom(),
            "left": body.left() - R.left(),
            "right": R.right() + 1 - body.right(),
        }
        e = min(gaps, key=gaps.get)
        return e, gaps[e]

    @staticmethod
    def _gap_to(edge: str, body: QtCore.QRectF, line: float) -> float:
        return {"top": body.top() - line, "bottom": line - body.bottom(),
                "left": body.left() - line, "right": line - body.right()}[edge]

    def _update_geometry(self, force: bool = False):
        strip = self.edge_strip() and self.mode == "anchored" and not self.expanded
        w = max(STRIP_DEPTH if self.edge_strip() else 40.0, self.sw.x)
        h = max(STRIP_DEPTH if self.edge_strip() else 24.0, self.sh.x)
        vx = vy = 0.0
        ww, wh = float(self._win_w()), float(WIN_H)
        squash = 0.0
        if self.mode == "anchored":
            pk = clamp(self.poke.x, -0.5, 1.2)
            if abs(pk) > 0.002 and not self.expanded and not strip:
                # 可穿透时被鼠标"按住"：整颗水滴朝屏幕边压扁、略微变宽，松开后带回弹
                if self.edge in ("top", "bottom"):
                    h, w = h * (1 - 0.16 * pk), w * (1 + 0.05 * pk)
                else:
                    w, h = w * (1 - 0.16 * pk), h * (1 + 0.05 * pk)
            a = self._anchor_along(w, h)
            fg = 0.0 if strip else self.float_gap()   # 悬浮态：收起与展开都离边一格，无液桥
            c = self._center_on_edge(self.edge, a, fg, w, h)
            if strip and self.edge == "bottom":
                c.setY(c.y() - 1)
            elif strip and self.edge == "right":
                c.setX(c.x() - 1)
            self.neck_edge = None if fg else self.edge
        elif self.mode == "snap":
            g = self.gap.x
            if g < 0:                       # 冲过边缘 -> 挤压
                squash = -g
                g = 0.0
            horiz = self.edge in ("top", "bottom")
            if horiz:
                h2 = max(h * 0.62, h - squash)
                w = w + squash * 1.1
                h = h2
            else:
                w2 = max(w * 0.62, w - squash)
                h = h + squash * 1.1
                w = w2
            c = self._center_on_edge(self.edge, self.along.x, g, w, h)
            va, vg = self.along.v, self.gap.v
            vx, vy = {"top": (va, vg), "bottom": (va, -vg), "left": (vg, va), "right": (-vg, va)}[self.edge]
            if self.neck_edge is None and g < JOIN and self.island_style() == "snap":
                self.neck_edge = self.edge
                self.neck_s.snap(0)
                self.neck_s.to(1, 520, 1.0)
        else:  # drag
            c = QtCore.QPointF(self.fx.x, self.fy.x)
            vx, vy = self.fx.v, self.fy.v
        body = QtCore.QRectF(c.x() - w / 2, c.y() - h / 2, w, h)

        if self.mode == "drag":
            if self.neck_edge:
                gn = self._gap_to(self.neck_edge, body, self._line(self.neck_edge))
                if gn > BREAK:
                    self._break_neck()
            if not self.neck_edge:
                e, g = self._nearest_edge(body)
                if g < JOIN:
                    self.neck_edge = e
                    self.neck_s.snap(0)
                    self.neck_s.to(1, 520, 1.0)

        # ---- 窗口位置：让本体大致居中，并夹在屏幕内（避免跨屏缩放） ----
        sg = self.scr.geometry()
        if self.mode == "anchored":
            # 吸附时窗口贴住吸附边、位置固定：展开 / 收起 / 切页都不移动窗口
            # （移动分层窗口与重绘不是原子操作，会出现内容错位、没有玻璃底的帧）
            R = self._avail()
            line = self._line(self.edge)
            if self.edge in ("top", "bottom"):
                a = R.center().x() if self.center_locked else R.left() + self.pos_frac * R.width()
                cx_, cy_ = a, (line - 4 + wh / 2) if self.edge == "top" else (line + 4 - wh / 2)
            else:
                a = R.center().y() if self.center_locked else R.top() + self.pos_frac * R.height()
                cx_, cy_ = ((line - 4 + ww / 2) if self.edge == "left" else (line + 4 - ww / 2)), a
            wx = int(clamp(round(cx_ - ww / 2), sg.left(), sg.right() + 1 - ww))
            wy = int(clamp(round(cy_ - wh / 2), sg.top(), sg.bottom() + 1 - wh))
        else:
            wx = int(clamp(round(c.x() - ww / 2), sg.left(), sg.right() + 1 - ww))
            wy = int(clamp(round(c.y() - wh / 2), sg.top(), sg.bottom() + 1 - wh))
        origin = QtCore.QPoint(wx, wy)
        if origin != self._win_origin or force:
            self._win_origin = origin
            self.move(origin)
        off = QtCore.QPointF(-wx, -wy)
        lbody = body.translated(off)

        # ---- 半径 ----
        r_max = self.corner_radius()
        base_r = min(h / 2, w / 2, r_max)
        if self.expanded or h > 60:
            base_r = min(r_max, h / 2, w / 2)
        if self.island_style() == "float" and not self.expanded:
            base_r = min(h / 2, w / 2)   # 悬浮态两端全圆，整体是纯胶囊
        t_now = time.perf_counter() - self._t0
        fillet = FILLET
        # 收起态保持静止：去掉常态圆角呼吸（与鼠标无关，但仍是微动）
        # 切页期间锁住液桥圆角：上沿两角静止，下沿动画保留
        if not self._page_fillet_lock:
            fillet += min(12.0, (abs(self.sw.v) + abs(self.sh.v)) * 0.012)   # 形变越快，液面拉得越开（展开/收起动画保留）

        path = QtGui.QPainterPath()
        neck = None
        gap_n = 0.0
        if self.neck_edge and not strip:
            ne = self.neck_edge
            line = self._line(ne)
            gap_n = max(0.0, self._gap_to(ne, body, line))
            t = clamp(gap_n / BREAK, 0, 1)
            corner_r = base_r * smooth(t * 1.8)
            corner_r = lerp(base_r, corner_r, self.neck_s.x)
            radii = tuple(corner_r if flag else base_r for flag in edge_corners(ne))
            horiz = ne in ("top", "bottom")
            along_c = body.center().x() if horiz else body.center().y()
            length = w if horiz else h
            lline = line + (-wy if horiz else -wx)
            neck = neck_path(ne, lline, along_c + (-wx if horiz else -wy), length, gap_n, t,
                             self.neck_s.x, fillet, corner_r)
        else:
            radii = (base_r,) * 4

        speed = math.hypot(vx, vy)
        playing_wave = (self.mode == "anchored" and not strip and not self.expanded and self.compact.mode() == "media"
                        and self.compact.playing())
        poking = self.mode == "anchored" and not strip and abs(self.poke.x) > 0.01
        if speed > 30 or playing_wave or poking:
            pts = body_points(lbody, radii, 4.0)
            wave = None
            poke_params = None
            if poking:
                # 按压：沿"远离屏幕边"的方向整体位移（不是沿中心放射方向），外侧半边（含两端圆角）都参与
                ppt = self._poke_sm - QtCore.QPointF(wx, wy)
                amp = clamp(self.poke.x, -0.6, 1.2) * 8.0
                farv = {"top": (0, 1), "bottom": (0, -1), "left": (1, 0), "right": (-1, 0)}[self.edge]
                horiz = farv[0] == 0
                c_u = lbody.center().x() if horiz else lbody.center().y()
                half = max(20.0, (lbody.width() if horiz else lbody.height()) / 2)
                depth = lbody.height() if horiz else lbody.width()
                u0 = clamp((ppt.x() if horiz else ppt.y()), c_u - half, c_u + half)
                sig = half * 0.5
                near_line = {"top": lbody.top(), "bottom": lbody.bottom(), "left": lbody.left(), "right": lbody.right()}[self.edge]
                poke_params = (amp, farv, horiz, u0, sig, near_line, depth)
            else:
                poke_params = None
            if playing_wave:
                pk = clamp(self.peak_fn() * 1.5, 0, 1)
                far = {"top": (0, 1), "bottom": (0, -1), "left": (1, 0), "right": (-1, 0)}[self.edge]
                tt = t_now

                prev = wave

                def wave(px, py, nx, ny, pk=pk, far=far, tt=tt, prev=prev):
                    extra = prev(px, py, nx, ny) if prev else 0.0
                    wgt = max(0.0, nx * far[0] + ny * far[1])
                    if wgt < 0.3:
                        return extra
                    u = px if far[0] == 0 else py
                    return extra + pk * 2.4 * wgt * wgt * math.sin(u * 0.09 - tt * 7.0)
            pts = deform(pts, lbody.center().x(), lbody.center().y(), vx, vy,
                         min(w, h) / 2 + 12, wave)
            if poke_params is not None:
                amp, farv, horiz, u0, sig, near_line, depth = poke_params
                out = []
                for px, py in pts:
                    v = abs((py if horiz else px) - near_line)          # 离屏幕边的距离
                    wgt = clamp((v - depth * 0.3) / (depth * 0.7), 0.0, 1.0)
                    if wgt > 0:
                        d = ((px if horiz else py) - u0) / sig
                        g = math.exp(-0.5 * d * d)
                        disp = amp * wgt * wgt * (-g + 0.35 * (1.0 - g))   # 光标处凹进，其余略鼓（体积守恒）
                        px += farv[0] * disp
                        py += farv[1] * disp
                    out.append((px, py))
                pts = out
            body_p = poly_path(pts)
        else:
            body_p = body_path(lbody, radii)
        path = body_p
        if neck is not None and not neck.isEmpty():
            path = path.united(neck)
        for d in self.drips:
            e = d["edge"]
            horiz = e in ("top", "bottom")
            lline = d["line"] + (-wy if horiz else -wx)
            dp = drip_path(e, lline, d["c"] + (-wx if horiz else -wy), max(0.0, d["r"].x))
            if not dp.isEmpty():
                path = path.united(dp)
        path.setFillRule(Qt.FillRule.WindingFill)

        old = self.path.boundingRect().toAlignedRect()
        self.path = path
        self.body = lbody
        new = path.boundingRect().toAlignedRect()
        dirty = old.united(new).adjusted(-16, -16, 16, 16)
        # BALL_MOUNT_DIRTY: 灵动球绘制在岛体路径之外；展开/收起/切功能时把当前与上一帧的球区域并入脏矩形，
        # 否则旧球像素不会被重绘清除，会在屏幕上留下拖影。
        ball_region = QtCore.QRect()
        for br in self._ball_rects(for_paint=True).values():
            ball_region = ball_region.united(br.toAlignedRect())
        # BALL_SHIFT: 换位动画期间形变体可能越出岛体/球位，把整片换位区域并入脏矩形
        try:
            if self.compact.shift_active():
                ball_region = ball_region.united(
                    self.compact.shift_dirty_rect(self.body, self._grid_step_px(), self.edge).toAlignedRect())
        except Exception:  # noqa: BLE001
            pass
        prev_ball = self._ball_region
        if not ball_region.isNull():
            dirty = dirty.united(ball_region.adjusted(-14, -14, 14, 14))
        if not prev_ball.isNull():
            dirty = dirty.united(prev_ball.adjusted(-14, -14, 14, 14))
        self._ball_region = ball_region

        # ---- 内容区 ----
        if self.content.isVisible() and self.expanded:   # 收起淡出时保持原尺寸，不再挤压内容
            tw, th = self.target_size()
            cr = self._content_rect(tw, th, lbody)
            if cr != self.content.geometry():
                self.content.setGeometry(cr)
            g = QtCore.QRect(0, 0, cr.width(), cr.height())
            if self.grid_overlay.geometry() != g:
                self.grid_overlay.setGeometry(g)
            vis = lbody.toAlignedRect().intersected(cr).translated(-cr.topLeft())
            # 只在遮罩真正变化时设置：每帧 setMask/clearMask 会让内容单独重绘一遍，出现没有玻璃底的帧
            want = vis if vis.size() != cr.size() else None
            if want != self._mask_rect:
                self._mask_rect = want
                if want is None:
                    self.content.clearMask()
                else:
                    self.content.setMask(QtGui.QRegion(want))

        # ---- 毛玻璃采样（后台线程）：覆盖当前形状 + 目标形状，一次截图够整段展开动画用 ----
        self._request_backdrop()
        self.update(dirty)

    def _content_rect(self, tw, th, lbody: QtCore.QRectF | None = None) -> QtCore.QRect:
        """内容区：贴着吸附边、沿边居中（窗口坐标）。"""
        if lbody is None:
            c = self._center_on_edge(self.edge, self._anchor_along(tw, th), 0, tw, th) - QtCore.QPointF(self._win_origin)
            return QtCore.QRect(round(c.x() - tw / 2), round(c.y() - th / 2), round(tw), round(th))
        cr = QtCore.QRect(round(lbody.center().x() - tw / 2), round(lbody.top()), round(tw), round(th))
        if self.edge == "bottom" and self.mode == "anchored":
            cr.moveBottom(round(lbody.bottom()))
        return cr

    def _place_nav(self):
        """吸附在屏幕底边时，导航栏放到面板最下方（靠近吸附边），其余位置放在最上方。"""
        bottom = self.edge == "bottom"
        if bottom == self._nav_bottom:
            return
        self._nav_bottom = bottom
        lay = self._content_lay
        lay.removeWidget(self.nav)
        lay.removeWidget(self.stack)
        if bottom:
            # # NAV_GAP: 导航栏距黑色上沿留 1 格：底边吸附时导航下方留 1 格，页内容仍在第 4 格线
            lay.setContentsMargins(PAD, PAD, PAD, self._grid_step_px())
            lay.addWidget(self.stack, 1)
            lay.addWidget(self.nav)
        else:
            # # NAV_GAP: 导航栏距黑色上沿留 1 格：上方 4 格 = 1 格留白 + 2 格导航 + 1 格留白，内容从第 4 格线起排
            lay.setContentsMargins(PAD, self._grid_step_px(), PAD, PAD)
            lay.addWidget(self.nav)
            lay.addWidget(self.stack, 1)
        self._sync_page_inset()

    def _request_backdrop(self):
        moving = self.mode != "anchored" or not (self.sw.rest and self.sh.rest)
        if self.mode == "anchored":
            tw, th = self.target_size()
            tc = self._center_on_edge(self.edge, self._anchor_along(tw, th), 0, tw, th)
            g = QtCore.QRectF(tc.x() - tw / 2, tc.y() - th / 2, tw, th).toAlignedRect()
            if not self.expanded:
                # 收起时也预先截取展开尺寸的背景：打开的第一帧就有正确的玻璃，不会闪
                ew, eh = self.expanded_size()
                ec = self._center_on_edge(self.edge, self._anchor_along(ew, eh), 0, ew, eh)
                g = g.united(QtCore.QRectF(ec.x() - ew / 2, ec.y() - eh / 2, ew, eh).toAlignedRect())
            if not (self.sw.rest and self.sh.rest):
                g = g.united(self.body.toAlignedRect().translated(self._win_origin))
            pad = 40                      # 覆盖两侧表面张力圆角
        else:
            g = self.path.boundingRect().toAlignedRect().translated(self._win_origin)
            pad = 90
        g = g.adjusted(-pad, -pad, pad, pad)
        q = 16                            # 对齐网格：区域不随轮廓的细微变化而抖动
        x0, y0 = (g.left() // q) * q, (g.top() // q) * q
        x1, y1 = -((-(g.right() + 1)) // q) * q, -((-(g.bottom() + 1)) // q) * q
        g = QtCore.QRect(x0, y0, x1 - x0, y1 - y0)
        if moving:
            interval = 1 / 40
        else:
            fps = max(2.0, float(cfg.get("island.blur_fps", 10)))
            interval = 1 / (fps if self.expanded else min(fps, 3.0))   # 收起静止时身后画面变化不敏感
            if self.capture_visible():
                # 参与截图时，每次取背景都要临时把自己排除约 17ms：静止时降低频率，
                # 让截图 / 录屏几乎总能拍到灵动岛（动画、拖动时仍高频刷新）
                interval = 1 / (1.5 if self.expanded else 1.0)
        need = self.path.boundingRect().toAlignedRect().translated(self._win_origin).intersected(self.scr.geometry())
        self.backdrop.request(self.scr, g, interval, urgent=not self.backdrop.covers(need))

    def _on_backdrop(self, changed: bool):
        theme.feed_luminance(self.backdrop.luminance)
        if not changed:
            return
        if self._bd_shown is not None and self._bd_shown[0] is not self.backdrop.state[0]:
            self._bd_prev = self._bd_shown            # 旧背景淡出、新背景淡入
            self._bd_fade_t0 = time.perf_counter()
        self._kick()

    # ================================================================ 绘制
    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        path = self.path
        if path.isEmpty():
            return
        if self.edge_strip() and not self.expanded and self.mode == "anchored" and min(
                self.body.width(), self.body.height()) <= STRIP_DEPTH:
            p.fillPath(path, theme.accent)
            self._bd_prev = None
            return
        # BALL_SHIFT_UNION: 换位动画期间由 compact 统一绘制并集轮廓（岛体玻璃/描边本帧不画，
        # 避免岛体静态描边与形变体描边在运动途中叠加出“层叠感”）
        if (self.compact_a.x > 0.01 and not self.expanded and self.mode == "anchored"
                and not self.edge_strip() and self.compact.shift_active()):
            res = self.compact._shift_progress(self.body)
            if res is not None:
                self.compact.paint_shift(p, self.body, self.compact_a.x, time.perf_counter() - self._t0,
                                         self.edge, self._grid_step_px(), res)
                p.end()
                return
        self._paint_glass(p, path)
        self._paint_island_edge(p, path)
        bb = self.body
        self._paint_rest(p, path, bb)

    def _paint_island_edge(self, p: QtGui.QPainter, path: QtGui.QPainterPath):
        """ISLAND_EDGE: 灵动岛边缘白边，与灵动球共用 设置 → 外观 → 灵动岛 的粗细。"""
        width = island_edge_width()
        if width <= 0.01:
            return
        pen = QtGui.QPen(QtGui.QColor(255, 255, 255, 190), width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.strokePath(path, pen)
        p.restore()

    def _paint_glass(self, p: QtGui.QPainter, path: QtGui.QPainterPath, crossfade: bool = True):
        """毛玻璃底 + 色调 + 光泽（灵动岛本体与内容渐显面纱共用）。"""
        base_opacity = p.opacity()
        # 2) 毛玻璃底（新截图与上一张交叉淡入，避免跳变）
        state = self.backdrop.state
        br = self.backdrop.brush_for(state, self._win_origin)
        fade = (time.perf_counter() - self._bd_fade_t0) / 0.25 if self._bd_prev is not None else 1.0
        if fade < 1.0:
            prev = self.backdrop.brush_for(self._bd_prev, self._win_origin)
            if prev is not None:
                p.fillPath(path, prev)
            if br is not None:
                p.setOpacity(base_opacity * max(0.0, fade))
                p.fillPath(path, br)
                p.setOpacity(base_opacity)
        else:
            if crossfade:
                self._bd_prev = None
            if br is not None:
                p.fillPath(path, br)
            else:
                p.fillPath(path, QtGui.QColor(128, 128, 128, 200))
        if crossfade:
            self._bd_shown = state
        # 3) 色调 + 纵向光泽
        p.fillPath(path, theme.tint_brush(self.body))
        bb = self.body
        g = QtGui.QLinearGradient(0, bb.top(), 0, bb.bottom())
        g.setColorAt(0, QtGui.QColor(255, 255, 255, 26 if not theme.dark else 14))
        g.setColorAt(0.5, QtGui.QColor(255, 255, 255, 0))
        g.setColorAt(1, QtGui.QColor(255, 255, 255, 10))
        p.fillPath(path, g)

    def _paint_rest(self, p: QtGui.QPainter, path: QtGui.QPainterPath, bb: QtCore.QRectF):
        # NO_EDGE_FLOW: 已去掉沿边缘游走的流光描边（效果不好）
        t = time.perf_counter() - self._t0
        # 6) 收起状态内容
        if self.compact_a.x > 0.01 and (not self.edge_strip() or self.mode == "drag"):
            pk = clamp(self.poke.x, -0.5, 1.2) if (self.mode == "anchored" and not self.expanded) else 0.0
            _horiz = self.edge in ("top", "bottom")
            _cu = bb.center().x() if _horiz else bb.center().y()
            _half = max(1.0, (bb.width() if _horiz else bb.height()) / 2)
            _pp = self._poke_sm - QtCore.QPointF(self._win_origin)
            _rel = clamp(((_pp.x() if _horiz else _pp.y()) - _cu) / _half, -1.0, 1.0) if pk > 0.005 else 0.0
            self.compact.press = (max(0.0, pk), _rel)
            horiz = self.edge in ("top", "bottom")
            self.compact.squash = ((1 + 0.05 * pk, 1 - 0.16 * pk) if horiz else (1 - 0.16 * pk, 1 + 0.05 * pk))
            p.save()
            p.setClipPath(path)               # 内容（含表情）不超出灵动岛
            self.compact.paint(p, bb, self.compact_a.x, self.peak_fn() if self.compact.mode() == "media" else 0.0)
            p.restore()
            # BALL_MOUNT: 两侧灵动球（左=上一个功能、右=下一个功能）
            if not self.expanded and self.mode == "anchored" and not self.edge_strip():
                self.compact.paint_balls(p, bb, self.compact_a.x, self._grid_step_px(), self.edge,
                                         None, t)
        p.end()

    def set_grid(self, on: bool, step: int):
        _step_changed = self.grid_overlay.step != max(4, min(64, int(step)))
        self.grid_overlay.step = max(4, min(64, int(step)))
        self.grid_overlay.setVisible(bool(on))
        self.grid_overlay.raise_()
        self.update()
        if _step_changed:
            nh = self._nav_h()
            if self.nav.height() != nh:
                self.nav.setFixedHeight(nh)
                for b in getattr(self.nav, "right_buttons", []):
                    b.setFixedSize(nh, nh)
                self.nav._place_right()
                self._nav_bottom = None
                self._place_nav()
            self._sync_page_inset()
            self.page_size_changed()

    # ================================================================ 外部文件拖入（STATION_DROP）
    @staticmethod
    def _drag_mime_kind(mime) -> str:
        """STATION_DROP: 支持文件 URL 与聊天窗口直接拖出的图片数据。"""
        if mime is None:
            return ""
        try:
            if mime.hasUrls():
                return "urls"
            if mime.hasImage():
                return "image"
            for fmt in mime.formats():
                f = str(fmt).lower()
                if ("image" in f or f in ("png", "dib", "dibv5", "bitmap", "application/x-qt-image")
                        or "filegroupdescriptor" in f or "filecontents" in f):
                    return "image"
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _station_drop_action(self) -> QtCore.Qt.DropAction:
        """STATION_DROP_ACTION: 读取设置页配置的拖入动作（copy / move）。"""
        act = str(cfg.get("station.drag_action", "copy") or "copy").lower()
        return QtCore.Qt.DropAction.MoveAction if act == "move" else QtCore.Qt.DropAction.CopyAction

    def _apply_drop_action(self, ev, allow_move: bool = True):
        want = self._station_drop_action()
        if want == QtCore.Qt.DropAction.MoveAction and not allow_move:
            # 返回 Copy 给拖动源，Move 由中转站入库逻辑完成，避免源端误删
            want = QtCore.Qt.DropAction.CopyAction
        try:
            poss = ev.possibleActions()
            if poss and not (poss & want):
                # STATION_DROP_FALLBACK: 拖动源不支持目标动作时，按 Copy → Move → Link 取可用动作
                for cand in (QtCore.Qt.DropAction.CopyAction, QtCore.Qt.DropAction.MoveAction,
                             QtCore.Qt.DropAction.LinkAction):
                    if poss & cand:
                        want = cand
                        break
            ev.setDropAction(want)
        except Exception:  # noqa: BLE001
            pass

    def _set_drop_hint(self, on: bool):
        """STATION_DRAG_HINT: 文件拖动时把收起态放大为提示胶囊。"""
        on = bool(on) and not self.expanded and self.mode == "anchored" and not self._fs_hidden \
            and "station" in self.nav.keys()
        if self.compact.drop_hint == on:
            return
        self.compact.set_drop_hint(on)
        if on:
            self._hover_since = self._out_since = None
        self._kick()

    def _show_drop_hint(self):
        if self._drop_hide_timer.isActive():
            self._drop_hide_timer.stop()
        self._set_drop_hint(True)

    def _hide_drop_hint(self, delay: float = 1.0):
        """拖动动作消失后停留 1 秒再收起；delay=0 立即收起。"""
        if not self.compact.drop_hint:
            return
        if delay <= 0:
            self._drop_hide_timer.stop()
            self._set_drop_hint(False)
        elif not self._drop_hide_timer.isActive():
            self._drop_hide_timer.start(max(1, int(delay * 1000)))

    def _on_drop_hide_timeout(self):
        self._set_drop_hint(False)

    def _poll_global_drag(self):
        """STATION_DRAG_GLOBAL: 全屏范围内通过拖放光标 + 左键移动检测文件拖动。"""
        if self.expanded or self._fs_hidden or self.mode != "anchored":
            self._global_drag_origin = None
            return
        if not (user32.GetAsyncKeyState(0x01) & 0x8000):
            self._global_drag_origin = None
            if self.compact.drop_hint:
                self._hide_drop_hint(1.0)
            return
        gp = QtGui.QCursor.pos()
        if self._global_drag_origin is None:
            self._global_drag_origin = gp
            return
        if abs(gp.x() - self._global_drag_origin.x()) + abs(gp.y() - self._global_drag_origin.y()) < 6:
            return
        ci = _CURSORINFO()
        ci.cbSize = ctypes.sizeof(_CURSORINFO)
        if not user32.GetCursorInfo(ctypes.byref(ci)):
            return
        handle = int(ci.hCursor or 0)
        sys_drag = bool(user32.FindWindowW("SysDragImage", None))
        if sys_drag or (handle and handle not in _STANDARD_CURSOR_HANDLES):
            self._show_drop_hint()
        elif self.compact.drop_hint:
            self._hide_drop_hint(1.0)

    def _end_drop_auto(self):
        self._hide_drop_hint(1.0)
        if self._drop_auto:
            self._drop_auto = False
            self.locks.discard("drop")
            if self.expanded and not self.pinned():
                self.collapse()

    def _in_drop_zone(self, gp: QtCore.QPoint) -> bool:
        """STATION_DROP_ZONE: 岛体轮廓及周围 1 格阴影光晕内都算拖入区域。"""
        if self._inside(gp):
            return True
        try:
            lp = QtCore.QPointF(gp - self._win_origin)
            m = float(self._grid_step_px())
            return self.body.adjusted(-m, -m, m, m).contains(lp)
        except Exception:  # noqa: BLE001
            return False

    def _accept_file_drag(self, ev, src=None) -> bool:
        """拖入的文件/图片位于灵动岛（含光晕）内时接受；收起态自动显示提示胶囊。"""
        try:
            if not self._drag_mime_kind(ev.mimeData()):
                return False
        except Exception:  # noqa: BLE001
            return False
        try:
            w = src if src is not None else self
            gp = w.mapToGlobal(ev.position().toPoint())
        except Exception:  # noqa: BLE001
            gp = QtGui.QCursor.pos()
        self._drop_gp = gp
        inside = self._in_drop_zone(gp)
        if not self.expanded:
            if self.mode != "anchored" or self._fs_hidden or "station" not in self.nav.keys():
                if inside:
                    return False
                self._apply_drop_action(ev, allow_move=True)
                ev.accept()
                return True
            self._show_drop_hint()
            self._apply_drop_action(ev, allow_move=True)
            ev.accept()
            return True
        if not inside and self._drop_auto:
            self._end_drop_auto()
        self._hide_drop_hint(0)
        self._apply_drop_action(ev, allow_move=True)
        ev.accept()
        return True

    def _handle_drag_event(self, ev, src=None):
        if not self._accept_file_drag(ev, src):
            ev.ignore()

    def eventFilter(self, obj, ev):
        """STATION_DROP_ROUTE: 光标在岛内任意子控件上时，拖放事件也统一由岛处理，避免禁止光标。"""
        try:
            t = ev.type()
            if t in (QtCore.QEvent.Type.DragEnter, QtCore.QEvent.Type.DragMove,
                     QtCore.QEvent.Type.DragLeave, QtCore.QEvent.Type.Drop) and isinstance(obj, QtWidgets.QWidget):
                if obj.window() is self:
                    if t == QtCore.QEvent.Type.DragEnter:
                        self._handle_drag_event(ev, obj)
                    elif t == QtCore.QEvent.Type.DragMove:
                        self._handle_drag_event(ev, obj)
                    elif t == QtCore.QEvent.Type.DragLeave:
                        if not self._inside(QtGui.QCursor.pos()):
                            self._end_drop_auto()
                        ev.accept()
                    else:
                        self.dropEvent(ev)
                    return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def dragEnterEvent(self, ev):
        self._handle_drag_event(ev, self)

    def dragMoveEvent(self, ev):
        self._handle_drag_event(ev, self)

    def dragLeaveEvent(self, ev):
        if not self._inside(QtGui.QCursor.pos()):
            self._end_drop_auto()
        ev.accept()

    def dropEvent(self, ev):
        mime = ev.mimeData()
        kind = self._drag_mime_kind(mime)
        if not kind:
            self._hide_drop_hint(1.0)
            ev.ignore()
            return
        gp = self._drop_gp or QtGui.QCursor.pos()
        if not self._in_drop_zone(gp):
            self._hide_drop_hint(1.0)
            self._end_drop_auto()
            ev.ignore()
            return
        self._hide_drop_hint(0)
        self._drop_auto = False
        self.locks.discard("drop")
        self._apply_drop_action(ev, allow_move=False)   # 返回 Copy 给拖动源，Move 由中转站入库逻辑完成，避免源端误删
        move = self._station_drop_action() == QtCore.Qt.DropAction.MoveAction
        pg = self.page_by_key.get("station")
        if pg is not None:
            try:
                if kind == "urls" and hasattr(pg, "import_drop_urls"):
                    pg.import_drop_urls(mime.urls(), move=move)
                elif kind == "image" and hasattr(pg, "import_drop_image"):
                    pg.import_drop_image(mime)
            except Exception:  # noqa: BLE001
                pass
        if not self.expanded and self.mode == "anchored" and not self._fs_hidden and "station" in self.nav.keys():
            self.expand("station")
        ev.accept()

    # ================================================================ 鼠标
    def _ball_rects(self, for_paint: bool = False) -> dict:
        """BALL_MOUNT: 当前可见的左右灵动球矩形（窗口本地坐标）。"""
        if self.expanded or self._fs_hidden or self.mode != "anchored" or self.edge_strip():
            return {}
        if self.compact_a.x < (0.02 if for_paint else 0.5):
            return {}
        try:
            return self.compact.ball_rects(self.body, self._grid_step_px(), self.edge)
        except Exception:  # noqa: BLE001
            return {}

    def _ball_at(self, gp: QtCore.QPoint):
        rects = self._ball_rects()
        if not rects:
            return None
        lp = QtCore.QPointF(gp - self._win_origin)
        for side in ("left", "right"):
            r = rects.get(side)
            if r is not None and r.contains(lp):
                return side
        return None

    def _activate_ball(self, side: str):
        """BALL_MOUNT: 点击左右球直接展开灵动岛并跳到该功能对应页面。"""
        func = self.compact.prev_func_id() if side == "left" else self.compact.next_func_id()
        if not func:
            return
        key = FUNC_PAGES.get(func)
        if key and key in self.nav.keys():
            self.toggle(key)
        else:
            self.toggle()

    def _inside(self, gp: QtCore.QPoint) -> bool:
        lp = QtCore.QPointF(gp - self._win_origin)
        if self.edge_strip() and not self.expanded and self.mode == "anchored":
            return self.path.contains(lp + QtCore.QPointF(0.5, 0.5))
        if self.path.contains(lp):
            return True
        if self._ball_at(gp) is not None:
            return True
        return self.body.adjusted(-4, -4, 4, 4).contains(lp)

    def _over_owned_popup(self, gp: QtCore.QPoint) -> bool:
        """光标是否在设置浮窗 / 右键菜单上：这些不算"点别处"，不收起。"""
        panel = getattr(self, "settings_panel", None)
        if panel is not None and panel.isVisible() and panel.frameGeometry().contains(gp):
            return True
        for w in QtWidgets.QApplication.topLevelWidgets():
            if isinstance(w, QtWidgets.QMenu) and w.isVisible() and w.frameGeometry().contains(gp):
                return True
        return False

    def _poll_hover(self):
        # 输入框的键盘焦点：切到别的窗口后立即释放，否则会一直保持展开
        if "focus" in self.locks and user32.GetForegroundWindow() != int(self.winId()):
            self._prev_fg = None
            self.release_focus()
        if self._fs_hidden or self.mode != "anchored":
            self._hover_since = self._out_since = None
            self._outside_prev = False
            self._global_drag_origin = None
            return
        self._poll_global_drag()
        # 点击展开模式：点灵动岛以外的地方才收起；设置浮窗和右键菜单不算"别处"
        pressing = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        if pressing and not self._outside_prev and self.expanded and self.expand_mode() == "hover" \
                and "pin" in self.locks:
            gp = QtGui.QCursor.pos()
            if not self._inside(gp) and not self._over_owned_popup(gp):
                self.locks.discard("pin")
                self._out_since = None
                self.collapse()
        self._outside_prev = pressing
        gp_now = QtGui.QCursor.pos()
        inside = self._inside(gp_now)
        # BALL_MOUNT_NO_HOVER: 鼠标移到灵动球上不显示提示弹窗、不高亮（保持静态外观）
        if self._ball_hover_side is not None or getattr(self.compact, "ball_hover", None) is not None:
            self._ball_hover_side = None
            self.compact.ball_hover = None
            QtWidgets.QToolTip.hideText()
            self._kick()
        now = time.monotonic()
        if not self.expanded and not self.edge_strip():
            # 收起态保持静止：鼠标靠近不再引起挤压形变
            if self.poke.target != 0.0 or abs(self.poke.x) > 0.001:
                self.poke.snap(0)
                self._kick()
        on_btn = inside and self._on_play_button(QtCore.QPointF(QtGui.QCursor.pos()) - QtCore.QPointF(self._win_origin))
        hv = 1.0 if on_btn and not self.passthrough() else 0.0
        if abs(self.compact.play_hover - hv) > 0.01:
            self.compact.play_hover += (hv - self.compact.play_hover) * 0.5
            self._kick()
        if on_btn and not self.expanded:
            self._hover_since = None              # 在播放键上停留不展开
            return
        if inside and self.passthrough():
            inside = False                        # 可穿透：鼠标视为不在灵动岛上（只响应右键）
            self._hover_since = None
            if not self.expanded:
                return
        if inside:
            self._out_since = None
        else:
            self._hover_since = None
            if self.expanded:
                if self.locks or self.pinned():
                    self._out_since = None
                    return
                if self._out_since is None:
                    self._out_since = now
                elif (now - self._out_since) * 1000 >= cfg.get("island.collapse_delay_ms", 450):
                    self._out_since = None
                    self.collapse()

    def _swipe_ok(self) -> bool:
        """BALL_SWIPE: 收起态挂载 ≥2 个功能时，左右拖动切换当前功能。"""
        return (not self.expanded and self.mode == "anchored" and not self.edge_strip()
                and not self.passthrough() and self.compact.mount_active()
                and len(self.compact.mounted) >= 2)

    def _begin_swipe_track(self, pos: QtCore.QPointF):
        self._swipe_origin = QtCore.QPointF(pos) if self._swipe_ok() else None
        self._swipe_last = float(pos.x())
        self._swipe_acc = 0.0
        self._swipe_on = False
        self._swipe_fired = False

    def _swipe_step(self, dx: float):
        """BALL_SWIPE_ONCE: 一次拖动只切换一次——累计水平位移达到 2 格时触发，本次拖动内不再重复触发
        （左拖 -> 下一个，右拖 -> 上一个）；松手后下一次按下才重新计数。"""
        if self._swipe_fired:
            return
        th = max(16.0, self._grid_step_px() * 2.0)
        self._swipe_acc += dx
        if self._swipe_acc <= -th:
            self._swipe_fired = True
            self.wheel_compact.emit(-1)      # app.on_wheel: -1 -> switch_mount(+1) 下一个
        elif self._swipe_acc >= th:
            self._swipe_fired = True
            self.wheel_compact.emit(1)       # 上一个

    def mousePressEvent(self, e):
        ball = self._ball_at(e.globalPosition().toPoint())
        if ball is not None and e.button() == Qt.MouseButton.LeftButton:
            self._ball_press = ball
            self._ball_press_gp = e.globalPosition().toPoint()
            self._begin_swipe_track(e.position())
            e.accept()
            return
        if not self._inside(e.globalPosition().toPoint()):
            e.ignore()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position()
            self.lp_timer.start()   # 长按展开：按住 260ms 触发
            self._begin_swipe_track(e.position())
        elif e.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._swipe_origin is not None and not self._swipe_on and not self._swipe_ok():
            self._swipe_origin = None      # 期间已展开/挂载变化：退出滑动跟踪
        if self._swipe_origin is not None:
            dx = pos.x() - self._swipe_origin.x()
            dy = pos.y() - self._swipe_origin.y()
            if not self._swipe_on:
                if abs(dx) >= 8.0 and abs(dx) > abs(dy) * 1.2:
                    # 判定为左右拖动：取消长按 / 点击 / 球点击，进入连续切换
                    self._swipe_on = True
                    self.lp_timer.stop()
                    self._press = None
                    self._ball_press = None
                    self._swipe_last = pos.x()
                    self._swipe_acc = 0.0
                    self._swipe_step(dx)
                    e.accept()
                    return
                if self._ball_press is not None:
                    if abs(dx) + abs(dy) > 4:
                        self._ball_press = None
                    return
                if self._press is not None:
                    drag_px = 12 if self.lp_timer.isActive() else 4
                    if abs(dx) + abs(dy) > drag_px:
                        if self._swipe_ok() and abs(dx) > abs(dy):
                            return          # 横向意图：等 8px 滑动判定，不启动拖动
                        self.lp_timer.stop()
                        self._press = None
                        self._swipe_origin = None
                        self.begin_drag(QtGui.QCursor.pos())
                    return
                return
            self._swipe_step(pos.x() - self._swipe_last)
            self._swipe_last = pos.x()
            e.accept()
            return
        if self._ball_press is not None:
            if (e.globalPosition().toPoint() - self._ball_press_gp).manhattanLength() > 4:
                self._ball_press = None
            return
        # 按住并移动即开始拖动（不需要长按）；固定时不允许拖动
        drag_px = 12 if self.lp_timer.isActive() else 4   # 长按计时中容忍轻微手抖
        if self._press is not None and (pos - self._press).manhattanLength() > drag_px:
            self.lp_timer.stop()
            self._press = None
            self.begin_drag(QtGui.QCursor.pos())

    def _on_play_button(self, local: QtCore.QPointF) -> bool:
        r = self.compact.play_rect
        return (not self.edge_strip() and r is not None and not self.expanded and self.compact.mode() == "media"
                and r.adjusted(-6, -8, 6, 8).contains(local))

    def mouseReleaseEvent(self, e):
        if self._swipe_on:
            # BALL_SWIPE: 左右拖动结束后不触发点击/长按展开
            self._swipe_on = False
            self._swipe_origin = None
            self.lp_timer.stop()
            self._press = None
            self._ball_press = None
            self._swipe_fired = False
            e.accept()
            return
        self._swipe_origin = None
        if self._ball_press is not None:
            side = self._ball_press
            self._ball_press = None
            if e.button() == Qt.MouseButton.LeftButton and self._ball_at(e.globalPosition().toPoint()) == side:
                self._activate_ball(side)
            return
        self.lp_timer.stop()
        if self._press is not None and self._on_play_button(e.position()) and self._on_play_button(self._press):
            self._press = None
            self.play_pause_requested.emit()
            return
        # 长按展开：短按什么都不做，展开由 lp_timer（按住 260ms）触发
        self._click_timer.stop()
        self.lp_timer.stop()
        self._press = None

    def _single_click(self):
        # 长按展开：展开后保持住，直到点击灵动岛以外的地方
        if self.mode == "anchored" and self.expand_mode() == "hover":
            self.expand()
            self.locks.add("pin")

    def mouseDoubleClickEvent(self, e):
        if self._ball_at(e.globalPosition().toPoint()) is not None:
            return
        if e.button() == Qt.MouseButton.LeftButton and self._on_play_button(e.position()):
            self.play_pause_requested.emit()       # 快速连点播放键：当作第二次点击，不切换长关
            return
        if e.button() == Qt.MouseButton.LeftButton and self._inside(e.globalPosition().toPoint()):
            self._click_timer.stop()
            self._press = None
            self.toggle_long_off()

    def toggle_long_off(self):
        """双击：悬停展开 ↔ 长关（常驻展开时双击也切到长关）。"""
        new = "hover" if self.expand_mode() == "never" else "never"
        self.set_expand_mode(new)
        if new == "never" and self.expanded:
            # 双击长关：立即收起，不等鼠标移出；也不显示任何提示文字
            self.locks.discard("pin")
            self.release_focus()
            self.collapse()

    def _long_press(self):
        # 按住约 260ms 展开，松手保持；点别处收起
        if self._press is not None and self.mode == "anchored" and not self.expanded \
                and self.expand_mode() == "hover":
            self._press = None
            self._single_click()

    # ---------------- 穿透模式 ----------------
    def passthrough(self) -> bool:
        return bool(cfg.get("island.passthrough", False))

    def set_passthrough(self, on: bool, save: bool = True):
        cfg.set("island.passthrough", bool(on), save=save)
        self._apply_passthrough()
        if on and self.expanded and not self.pinned():
            self.collapse()
        self.passthrough_changed.emit(bool(on))

    def _apply_passthrough(self):
        """穿透 = 鼠标完全穿过（WS_EX_TRANSPARENT），只靠钩子响应右键。"""
        hwnd = int(self.winId())
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        on = self.passthrough()
        transparent = on
        ex = (ex | WS_EX_TRANSPARENT) if transparent else (ex & ~WS_EX_TRANSPARENT)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex)
        if on:
            self._rhook.install()
        else:
            self._rhook.remove()

    def capture_visible(self) -> bool:
        return not bool(cfg.get("island.exclude_from_capture", False))

    def set_capture_visible(self, on: bool, save: bool = True):
        cfg.set("island.exclude_from_capture", not on, save=save)
        self.apply_capture_mode()

    def apply_capture_mode(self):
        """参与屏幕捕获：截图 / 录屏里能看到灵动岛；毛玻璃取背景时只在那一瞬间临时排除自己。
        不参与：一直排除（截图里看不到灵动岛）。"""
        hwnd = int(self.winId())
        visible = self.capture_visible()
        exclude_from_capture(hwnd, not visible)
        self.backdrop.hwnd = hwnd
        self.backdrop.self_exclude = visible

    def expand_mode(self) -> str:
        m = cfg.get("island.expand_mode")
        if m not in ("hover", "always", "never"):
            m = "always" if cfg.get("island.pinned", False) else "hover"
        return m

    def set_expand_mode(self, mode: str, save: bool = True):
        """hover = 点击展开、点别处收起；always = 一直展开；never = 一直收起。"""
        if mode not in ("hover", "always", "never"):
            return
        if save:
            # T07R2_ATOMIC: 展开方式与兼容 pinned 字段一次写入
            cfg.set_many({"island.expand_mode": mode, "island.pinned": mode == "always"}, save=True)
        else:
            cfg.set("island.expand_mode", mode, save=False)
            cfg.set("island.pinned", mode == "always", save=False)
        if mode != "hover":
            self.locks.discard("pin")
        if mode == "always":
            self.expand()
        elif mode == "never":
            # 切到长关：不再响应点击展开；鼠标离开时收起
            self.locks.discard("pin")
            if not self._inside(QtGui.QCursor.pos()):
                self.collapse()
        self.mode_changed.emit(mode)
        self.pin_changed.emit(mode == "always")

    def pinned(self) -> bool:
        return self.expand_mode() == "always"

    def set_pinned(self, on: bool):
        self.set_expand_mode("always" if on else "hover")
        return

    def _set_pinned_old(self, on: bool):
        """图钉：保持展开（不会因鼠标移开而收起），仍可拖动。"""
        cfg.set("island.pinned", bool(on))
        if on and not self.expanded:
            self.expand()
        self.pin_changed.emit(bool(on))

    def wheelEvent(self, e):
        if self.expanded:
            return
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        if not dx and not dy:
            dx, dy = e.pixelDelta().x(), e.pixelDelta().y()
        if not dx and not dy:
            return
        if self.compact.mount_active():
            # BALL_MOUNT: 横向滑动（右滑 -> 下一个）或滚轮切换挂载功能
            if abs(dx) > abs(dy):
                self.wheel_compact.emit(-1 if dx > 0 else 1)
            else:
                self.wheel_compact.emit(1 if dy > 0 else -1)
        else:
            self.wheel_compact.emit(1 if (dy or dx) > 0 else -1)

    # ================================================================ 焦点（输入框需要键盘）
    def request_focus(self):
        hwnd = int(self.winId())
        fg = user32.GetForegroundWindow()
        if fg and fg != hwnd:
            self._prev_fg = fg
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
        cur = user32.GetCurrentThreadId() if hasattr(user32, "GetCurrentThreadId") else ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(cur, fg_tid, True)
        user32.SetForegroundWindow(hwnd)
        self.activateWindow()
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(cur, fg_tid, False)
        self.locks.add("focus")

    def release_focus(self):
        if "focus" not in self.locks:
            return
        self.locks.discard("focus")
        hwnd = int(self.winId())
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
        fw = QtWidgets.QApplication.focusWidget()
        if fw is not None:
            fw.clearFocus()
        if self._prev_fg and user32.IsWindow(self._prev_fg):
            user32.SetForegroundWindow(self._prev_fg)
        self._prev_fg = None

    # ================================================================ 原生：热键、闪烁、样式
    def showEvent(self, e):
        super().showEvent(e)
        hwnd = int(self.winId())
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
        self.apply_capture_mode()
        if not self._shell_msg:
            self._shell_msg = user32.RegisterWindowMessageW("SHELLHOOK")
            user32.RegisterShellHookWindow(hwnd)
        if not self._registered_hotkeys:
            self.register_hotkeys()
        self._apply_passthrough()
        if self.pinned():
            QtCore.QTimer.singleShot(600, self.expand)
        self.poll.start()
        self.backdrop.start()
        self._kick()

    def register_hotkeys(self):
        hwnd = int(self.winId())
        for hid in list(self._registered_hotkeys):
            user32.UnregisterHotKey(hwnd, hid)
        self._registered_hotkeys.clear()
        for i, (name, spec) in enumerate((cfg.get("hotkeys") or {}).items()):
            hk = parse_hotkey(spec)
            if not hk:
                continue
            hid = 0xB000 + i
            if user32.RegisterHotKey(hwnd, hid, hk[0], hk[1]):
                self._registered_hotkeys[hid] = name
            else:
                print(f"热键注册失败（可能被占用）：{name} = {spec}")

    def nativeEvent(self, etype, message):
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                name = self._registered_hotkeys.get(int(msg.wParam))
                if name:
                    self.hotkey.emit(name)
                    return True, 0
            elif self._shell_msg and msg.message == self._shell_msg:
                if int(msg.wParam) == HSHELL_FLASH:
                    self.flash.emit(int(msg.lParam or 0))
        except Exception:  # noqa: BLE001
            pass
        return False, 0

    def set_fullscreen_hidden(self, hidden: bool):
        if hidden == self._fs_hidden:
            return
        self._fs_hidden = hidden
        if hidden:
            self.collapse()
            self.hide()
        else:
            self.show()
            self._kick()

    def closeEvent(self, e):
        hwnd = int(self.winId())
        for hid in self._registered_hotkeys:
            user32.UnregisterHotKey(hwnd, hid)
        try:
            user32.DeregisterShellHookWindow(hwnd)
        except Exception:  # noqa: BLE001
            pass
        self.backdrop.stop()
        self._rhook.remove()
        cfg.save()
        super().closeEvent(e)



_ = G
