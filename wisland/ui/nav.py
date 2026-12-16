# -*- coding: utf-8 -*-
"""顶部导航：透明顶栏 + 图标组。

- 标签没有背景色和分割线，图标/文字直接落在玻璃上；
- 当前项展开显示文字，并加半透明白色圆角底；其余只留图标；
- 切换时每项宽度都由弹簧驱动（临界阻尼 -> 平滑无回弹），底块跟着宽度一起流动；
- 长按空白处 -> drag_requested，用来拖动整个灵动岛。
"""
from __future__ import annotations

import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from .anim import Spring, clamp
from .theme import W, icon_font, theme, ui_font
from .widgets import IconButton, glass_surface, painter, repaint_all
from ..core.config import cfg  # NAV_SETTINGS_BTN_GAP: 读取网格单位

Qt = QtCore.Qt

ICON_W = 40.0  # NAV_SCALE: 放大版
GAP = 18.0
LONG_PRESS_MS = 380


def _glass_pill(p, r: QtCore.QRectF):
    """纯黑玻璃层次：转发到 widgets.glass_surface（材质只保留一处实现）。"""
    glass_surface(p, r, r.height() / 2.0)
# GLASS_PILL_FWD: 转发到 widgets.glass_surface


class GlassIconButton(IconButton):
    """液态玻璃图标按钮：底为纯黑层次玻璃，与导航栏等高。"""

    # HOVER_GROW: 导航按钮尺寸恒等于导航条高度，放大必被 NavBar 裁掉，故不参与悬停放大
    GROW = 0.0

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        _glass_pill(p, r)
        if self._hover.x > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, int(20 * self._hover.x)))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setFont(icon_font(self.icon_px))
        p.setPen(self.color or theme.text(0.92))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.glyph)

# SETTINGS_GLASS_BTN: 设置按钮液态玻璃
class NavBar(QtWidgets.QWidget):
    changed = QtCore.Signal(str)
    drag_requested = QtCore.Signal(QtCore.QPoint)

    def __init__(self, items: list[tuple[str, str, str]], parent=None, height: int = 44):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.font_ = ui_font(13.5, W.DemiBold)
        self.anchor_fn = None          # 返回第一个标签（主页）中心应对齐的 x（导航栏坐标），None = 整组居中
        self.badges: dict[str, int] = {}
        self.set_items(items, items[0][0])
        self._press_pos: QtCore.QPoint | None = None
        self._seg_drag = False  # 正在按住拖动高亮块
        self._lp = QtCore.QTimer(self, singleShot=True, interval=LONG_PRESS_MS, timeout=self._long_press)
        self._t = QtCore.QTimer(self, interval=16, timeout=self._tick)
        self._last = time.perf_counter()
        theme.changed.connect(self.update)

        # 右侧按钮（不属于图标组）
        self.extra = QtWidgets.QHBoxLayout()
        self.right_buttons: list[IconButton] = []

    def add_right_button(self, glyph: str, tip: str, cb) -> IconButton:
        _h = int(self.height() or 44)
        b = GlassIconButton(glyph, _h, max(14, int(round(_h * 0.41))), tip, self)
        b.clicked.connect(cb)
        self.right_buttons.append(b)
        self._place_right()
        return b

    def resizeEvent(self, e):
        self._place_right()
        # 尺寸变化（含首次布局）时，高亮块若不在动画中则吸附到当前项
        if hasattr(self, "pill_x") and self.pill_x.rest and self.pill_w.rest:
            _r = self._rects()[self.index]
            self.pill_x.snap(_r.x())
            self.pill_w.snap(_r.width())

    def _grid_step_px(self) -> int:
        """开发者网格单位（px），与 island._grid_step_px() 同源。"""
        try:
            return max(4, min(64, int(cfg.get("dev.grid_step", 20))))
        except Exception:
            return 20

    def _place_right(self):
        _h = int(self.height() or 44)
        # NAV_SETTINGS_BTN_GAP: 右边沿留 1 格（content 已有 12px 内边距，这里补差值）
        x = self.width() - max(0, self._grid_step_px() - 12)
        for b in reversed(self.right_buttons):
            if b.height() != _h:
                b.setFixedSize(_h, _h)
            x -= b.width()
            b.move(x, (self.height() - b.height()) // 2)
            x -= 2

    # --- 状态 ---
    def keys(self) -> list[str]:
        return [k for k, _, _ in self.items]

    def set_items(self, items, current):
        self.items = items
        self.index = self.keys().index(current)
        fm = QtGui.QFontMetrics(self.font_)
        self.full_w = [ICON_W + fm.horizontalAdvance(label) + 52 for _, _, label in items]
        self.w = [Spring(ICON_W, 1024, 0.92, 0.05) for _ in items]  # 苹果风：短响应、极轻微回弹、可打断
        self.hover = [Spring(0, 520, 1.0, 0.01) for _ in items]
        self.w[self.index].snap(self.full_w[self.index])
        # 高亮块独立于项目宽度：位置/宽度各自弹簧，切页时整体滑到目标项
        _r0 = self._rects()[self.index]
        self.pill_x = Spring(_r0.x(), 1024, 0.92, 0.05)  # glisse 分段控件同款滑动弹簧
        self.pill_w = Spring(_r0.width(), 1024, 0.92, 0.05)
        # 按下时高亮块微微抬起（glisse 的 lift：k=676、阻尼比 0.92）
        self.pill_lift = Spring(0.0, 676, 0.92, 0.01)
        self.pill_x.snap(_r0.x())
        self.pill_w.snap(_r0.width())
        self._hover_i = -1
        self.update()

    def set_current(self, key: str, emit: bool = False):
        keys = self.keys()
        if key not in keys:
            return
        i = keys.index(key)
        if i == self.index:
            return
        self.index = i
        for j, s in enumerate(self.w):
            # 从当前屏幕值接续（Spring.to 不改 x/v），中途再点可从当前位置无缝改向
            s.to(self.full_w[j] if j == i else ICON_W)
        # 高亮块滑向目标项的最终位置；中途再点从当前 x 改向，不会跳
        _final_w = [float(self.full_w[j]) if j == i else ICON_W for j in range(len(self.w))]
        _tr = self._rects(_final_w)[i]
        self.pill_x.to(_tr.x())
        self.pill_w.to(_tr.width())
        self._kick()
        if emit:
            self.changed.emit(key)

    def current(self) -> str:
        return self.items[self.index][0]

    def set_badge(self, key: str, n: int):
        if self.badges.get(key, 0) != n:
            self.badges[key] = n
            self.update()

    def _kick(self):
        if not self._t.isActive():
            self._last = time.perf_counter()
            self._t.start()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._last)
        self._last = now
        rest = True
        for s in self.w + self.hover + [self.pill_x, self.pill_w, self.pill_lift]:
            s.step(dt)
            rest = rest and s.rest
        repaint_all(self)  # ANIM_GHOST: 动画帧连同顶层窗口重绘
        if rest:
            self._t.stop()

    def _rects(self, widths: list[float] | None = None) -> list[QtCore.QRectF]:
        """「主页」标签固定在播放器封面正上方；最后一个标签放在与之对称的位置，
        中间的标签按比例均分间距，整排左右居中。没有锚点时整组居中。"""
        if widths is None:
            widths = [max(ICON_W * 0.7, s.x) for s in self.w]
        n = len(widths)
        right = sum(b.width() + 2 for b in getattr(self, "right_buttons", []))
        h = self.height()
        ax = None
        if self.anchor_fn is not None:
            try:
                ax = self.anchor_fn()
            except Exception:  # noqa: BLE001
                ax = None
        if ax is not None and n > 1:
            left = ax - widths[0] / 2
            end = self.width() - ax + widths[-1] / 2          # 与主页标签对称
            end = min(end, self.width() - right - 6)
            gap = (end - left - sum(widths)) / (n - 1)
            gap = max(GAP * 0.5, gap)
        else:
            gap = GAP
            left = (self.width() - (sum(widths) + gap * (n - 1))) / 2
        x = max(2.0, left)
        out = []
        for w in widths:
            out.append(QtCore.QRectF(x, 2, w, h - 4))
            x += w + gap
        return out

    def _nearest(self, x: float) -> int:
        """返回中心离 x 最近的标签序号（拖动时用）。"""
        best, bi = 1e9, -1
        for i, r in enumerate(self._rects()):
            d = abs(r.center().x() - x)
            if d < best:
                best, bi = d, i
        return bi

    def _hit(self, pos: QtCore.QPointF) -> int:
        for i, r in enumerate(self._rects()):
            if r.contains(pos):
                return i
        return -1

    # --- 交互 ---
    def mouseMoveEvent(self, e):
        if self._seg_drag:
            # 按住拖动：高亮块直接跟手，用 glisse 的 DRAG 硬弹簧（k=2500、比 0.94）
            _x = e.position().x()
            _ti = self._nearest(_x)
            if _ti >= 0:
                _w = float(self._rects()[_ti].width())
                _left = min(max(_x - _w * 0.5, 0.0), max(0.0, float(self.width()) - _w))
                self.pill_x.to(_left, 2500, 0.94)
                self.pill_w.to(_w, 2500, 0.94)
                self._kick()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        i = self._hit(e.position())
        if i != self._hover_i:
            if self._hover_i >= 0:
                self.hover[self._hover_i].to(0)
            if i >= 0:
                self.hover[i].to(1)
            self._hover_i = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self._kick()
        if self._press_pos is not None and (e.position().toPoint() - self._press_pos).manhattanLength() > 4:
            # 在空白处按住并移动 -> 立即拖动灵动岛
            self._press_pos = None
            self.drag_requested.emit(QtGui.QCursor.pos())

    def leaveEvent(self, e):
        if self._hover_i >= 0:
            self.hover[self._hover_i].to(0)
            self._hover_i = -1
            self._kick()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        i = self._hit(e.position())
        if i >= 0:
            # 按下只把高亮块挪到按下的标签上（不切页），松手才提交，避免拖动时切两次页
            if hasattr(self, "pill_lift"):
                self.pill_lift.to(1.0)
                self._kick()
            self._seg_drag = True
            _r = self._rects()[i]
            self.pill_x.to(_r.x(), 2500, 0.94)
            self.pill_w.to(_r.width(), 2500, 0.94)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._kick()
            self._press_pos = None
        else:
            self._press_pos = e.position().toPoint()

    def mouseReleaseEvent(self, e):
        self._lp.stop()
        self._press_pos = None
        if self._seg_drag:
            self._seg_drag = False
            _ti = self._nearest(e.position().x())
            if _ti >= 0:
                self.set_current(self.items[_ti][0], emit=True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        if hasattr(self, "pill_lift"):
            self.pill_lift.to(0.0)
            self._kick()

    def _long_press(self):
        if self._press_pos is not None:
            self._press_pos = None
            self.drag_requested.emit(QtGui.QCursor.pos())

    def wheelEvent(self, e):
        d = -1 if e.angleDelta().y() > 0 else 1
        self.set_current(self.items[int(clamp(self.index + d, 0, len(self.items) - 1))][0], emit=True)

    # --- 分段控件底槽 ---
    def _draw_track(self, p, r: QtCore.QRectF):
        """长胶囊底槽：把整排标签框住，高亮块在槽内滑动（参考 glisse SegmentedControl）。"""
        rad = r.height() / 2
        # 1) 槽底：比背景略亮的半透明胶囊
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.track())
        p.drawRoundedRect(r, rad, rad)
        # 2) 内凹：上沿压一层由暗到透明的渐变，做出下沉的槽感
        p.save()
        g = QtGui.QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
        g.setColorAt(0.0, QtGui.QColor(0, 0, 0, 46))
        g.setColorAt(0.55, QtGui.QColor(0, 0, 0, 0))
        p.setBrush(QtGui.QBrush(g))
        p.drawRoundedRect(r, rad, rad)
        p.restore()
        # 3) 发丝描边
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(theme.outline(), 0.7))
        p.drawRoundedRect(r.adjusted(0.35, 0.35, -0.35, -0.35), rad, rad)

    # --- 导航选中块：纯黑玻璃层次（无抓屏、无彩色背景、不闪） ---
    def _draw_glass_pill(self, p, r: QtCore.QRectF):
        """厚度阴影 + 主体渐变 + 顶部高光，纯黑下靠层次出质感。"""
        _glass_pill(p, r)

    # --- 绘制 ---
    def paintEvent(self, e):
        p = painter(self)
        rects = self._rects()
        # 底槽：长胶囊框住整排标签，高亮块在槽内滑动
        if len(rects) > 1:
            _tl = max(0.0, rects[0].x() - 3.0)
            _tr = min(float(self.width()), rects[-1].right() + 3.0)
            self._draw_track(p, QtCore.QRectF(_tl, 0.0, _tr - _tl, float(self.height())))
        ar = QtCore.QRectF(self.pill_x.x, 2, max(ICON_W * 0.7, self.pill_w.x), self.height() - 4)
        _lift = max(0.0, min(1.0, self.pill_lift.x))
        if _lift > 0.001:
            _gx = 7.0 * _lift
            _gy = 2.0 * _lift
            ar = ar.adjusted(-_gx, -_gy, _gx, _gy)
        self._draw_glass_pill(p, ar)
        for i, (key, glyph, label) in enumerate(self.items):
            r = rects[i]
            active = i == self.index
            # 悬停：极淡的圆
            if not active and self.hover[i].x > 0.01:
                c = theme.hover()
                c.setAlphaF(c.alphaF() * self.hover[i].x * 0.8)
                # hover: 悬停圆底不描边
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            a = 1.0 if active else 0.55 + 0.4 * self.hover[i].x
            if key == "record":
                # iPhone 风格录屏图标：外圆环 + 中心实心点（与录屏页大按钮一致）
                ir = QtCore.QRectF(r.x(), r.y(), ICON_W, r.height())
                c = ir.center()
                col = QtGui.QColor(theme.pill_text() if active else theme.text(a))
                outer = min(ir.width(), ir.height()) * 0.26
                inner = outer * 0.44
                pen = QtGui.QPen(col)
                pen.setWidthF(max(1.6, outer * 0.16))
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, outer, outer)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawEllipse(c, inner, inner)
            else:
                p.setFont(icon_font(18))
                p.setPen(theme.pill_text() if active else theme.text(a))
                p.drawText(QtCore.QRectF(r.x(), r.y(), ICON_W, r.height()), Qt.AlignmentFlag.AlignCenter, glyph)
            # 文字：随宽度展开渐显，裁剪在本项矩形内
            extra = self.full_w[i] - ICON_W
            prog = clamp((r.width() - ICON_W) / extra, 0, 1) if extra > 0 else 0
            if prog > 0.02:
                p.save()
                p.setClipRect(r.adjusted(0, 0, -4, 0))
                p.setFont(self.font_)
                p.setPen(theme.pill_text(prog))
                p.drawText(QtCore.QRectF(r.x() + ICON_W - 4, r.y(), extra + 8, r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
                p.restore()
            n = self.badges.get(key, 0)
            if n:
                p.setBrush(QtGui.QColor("#ff453a"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QtCore.QPointF(r.x() + ICON_W / 2 + 8, r.y() + 9), 3.6, 3.6)
