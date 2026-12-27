# -*- coding: utf-8 -*-
"""首次启动引导（ONBOARDING）：4 步向导，介绍核心功能并完成必要的初始设置。"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import W, theme, ui_font
from .widgets import Label, LineEdit, PillButton, Segmented, Themed, hbox, painter, vbox
from ..core.config import CONFIG_PATH

Qt = QtCore.Qt

THEME_ORDER = ["black", "dark", "light", "rouge", "sky", "fluid", "auto"]
THEME_LABELS = ["纯黑", "深色", "浅色", "胭脂", "晴空", "流体", "自动"]
STYLE_ORDER = ["snap", "float", "strip"]
STYLE_LABELS = ["吸附", "悬浮", "极简细边"]
EXPAND_ORDER = ["hover", "always", "never"]
EXPAND_LABELS = ["长按", "常驻", "长关"]

STEPS = [
    ("欢迎使用 灵动小鲸",
     "先花一分钟了解它能做什么；默认设置已可直接使用，下面的选择都可以之后在设置里修改。"),
    ("外观与操作",
     "选择界面主题与灵动岛交互方式，切换后会立即预览。"),
    ("启动、权限与提醒",
     "确认开机自启与常用系统权限说明；全局快捷键与消息提醒默认已就绪。"),
    ("可选服务与开始使用",
     "如有 DeepSeek API Key 可以现在填写，也可以留空直接完成。"),
]


class _Para(QtWidgets.QLabel):
    """引导页可换行说明文字，跟随主题变色。"""
    def __init__(self, text: str = "", px: float = 12.5, level: int = 2, parent=None):
        super().__init__(text, parent)
        self._level = level
        self.setWordWrap(True)
        self.setFont(ui_font(px))
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._restyle()
        theme.changed.connect(self._restyle)

    def _restyle(self):
        try:
            c = theme.text(0.95) if self._level == 1 else (theme.text2() if self._level == 2 else theme.text3())
            self.setStyleSheet(f"color:{theme.qss_color(c)};background:transparent;")
        except RuntimeError:
            pass


class _Bullet(QtWidgets.QWidget):
    """左侧圆点 + 可换行文字。"""
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.dot = QtGui.QColor("#4f8cff")
        self.body = _Para(text, 12.5, 1)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(18, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.body)
        theme.changed.connect(self.update)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.dot)
        p.drawEllipse(QtCore.QPointF(4, 10), 3.2, 3.2)


class _KV(QtWidgets.QWidget):
    """左标签 / 右值的说明行。"""
    def __init__(self, key: str, value: str, wrap: bool = False, parent=None):
        super().__init__(parent)
        self.k = Label(key, 12, level=3)
        self.v = _Para(value, 12, 1) if wrap else Label(value, 12, level=1)
        lay = hbox(self.k, self.v, spacing=10)
        lay.setContentsMargins(0, 0, 0, 0)
        self.setLayout(lay)
        if not wrap:
            self.k.setFixedWidth(96)


class OnboardingWizard(QtWidgets.QWidget):
    """首次启动引导窗口：上一步 / 下一步 / 跳过 / 完成 始终可用；完成或跳过后写入配置状态。"""
    closed = QtCore.Signal()

    def __init__(self, cfg_obj, apply_cb, get_autostart, parent=None, manual: bool = False, cancel_cb=None):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint)
        self.cfg = cfg_obj
        self.apply_cb = apply_cb
        self.get_autostart = get_autostart
        # T08_MANUAL_VIEW: manual=True 为手动查看：跳过/关闭只恢复预览状态，不写入引导状态
        self.manual = bool(manual)
        self.cancel_cb = cancel_cb
        self._step = 0
        self._orig_theme = str(cfg_obj.get("island.theme", "auto") or "auto")
        self._closing_done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(760, 590)
        self.setWindowTitle("灵动小鲸 · 首次使用引导")
        theme.changed.connect(self.update)
        self._build()
        self._show_step(0)
        self._center()

    # ---------- 构建 ----------
    def _build(self):
        self.top_label = Label("首次使用引导", 11.5, level=3)
        self.step_label = Label("1 / 4", 11.5, level=3, num=True)
        self.title_label = Label("", 20, W.DemiBold)
        self.sub_label = _Para("", 12.5, 2)

        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self._page_welcome())
        self.stack.addWidget(self._page_appearance())
        self.stack.addWidget(self._page_startup())
        self.stack.addWidget(self._page_finish())

        self.skip_btn = PillButton("跳过", height=36, glass=True)
        self.prev_btn = PillButton("上一步", height=36, glass=True)
        self.next_btn = PillButton("下一步", height=36, primary=True, glass=True)
        self.done_btn = PillButton("完成", height=36, primary=True, glass=True)
        for b in (self.skip_btn, self.prev_btn, self.next_btn, self.done_btn):
            b.thick = True
            b.GROW = 0.0
            b.setMinimumWidth(96)
        self.skip_btn.clicked.connect(self._skip)
        self.prev_btn.clicked.connect(self._prev)
        self.next_btn.clicked.connect(self._next)
        self.done_btn.clicked.connect(self._finish)
        bottom = hbox(self.skip_btn, None, self.prev_btn, 12, self.next_btn, 12, self.done_btn, spacing=0)

        lay = vbox(hbox(self.top_label, None, self.step_label, spacing=0),
                   self.title_label, self.sub_label,
                   14, self.stack, None, bottom,
                   spacing=10, margins=(36, 28, 36, 26))
        self.setLayout(lay)

    def _page_welcome(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        icon_path = Path(__file__).resolve().parents[2] / "assets" / "whisland.ico"
        icon = QtWidgets.QLabel()
        pm = QtGui.QPixmap(str(icon_path)) if icon_path.is_file() else QtGui.QPixmap()
        if not pm.isNull():
            icon.setPixmap(pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        icon.setFixedSize(72, 72)
        hero = hbox(icon, vbox(
            Label("贴在屏幕边缘的桌面灵动岛", 15.5, W.DemiBold),
            _Para("常驻桌面，用一块可展开的灵动胶囊把常用功能集中起来：需要时悬停展开，不需要时自动收起。", 12.5, 2),
            spacing=4), spacing=14)
        w.setLayout(vbox(
            hero, 6,
            _Bullet("灵动岛与灵动球：悬停展开、离开自动收起；滚轮或拖动切换挂载的时钟、天气、音乐等灵动球（最多 5 个）。"),
            _Bullet("内置页面：音乐、天气、股票、消息、剪贴板、任务清单、翻译、录屏与截屏、文件中转站、用量等，统一使用大卡片布局。"),
            _Bullet("基本操作：双击灵动岛切换「长关」，右键打开菜单，拖动导航栏空白处可跨屏移动，右上角齿轮进入设置。"),
            _Bullet("实用工具：文件中转站拖入即可暂存文件与截图；任务清单点击卡片会弹出可钉到桌面的清单窗口。"),
            None, spacing=10, margins=(0, 0, 0, 0)))
        return w

    def _page_appearance(self) -> QtWidgets.QWidget:
        self.theme_seg = Segmented(THEME_LABELS, height=34)
        self.theme_seg.thick = True
        self.theme_seg.setFixedWidth(620)
        cur = str(self.cfg.get("island.theme", "auto") or "auto")
        self.theme_seg.set_index(THEME_ORDER.index(cur) if cur in THEME_ORDER else THEME_ORDER.index("auto"))
        self.theme_seg.changed.connect(self._preview_theme)

        self.style_seg = Segmented(STYLE_LABELS, height=34)
        self.style_seg.thick = True
        self.style_seg.setFixedWidth(460)
        cur = str(self.cfg.get("island.style", "snap") or "snap")
        self.style_seg.set_index(STYLE_ORDER.index(cur) if cur in STYLE_ORDER else 0)

        self.expand_seg = Segmented(EXPAND_LABELS, height=34)
        self.expand_seg.thick = True
        self.expand_seg.setFixedWidth(460)
        cur = str(self.cfg.get("island.expand_mode", "hover") or "hover")
        self.expand_seg.set_index(EXPAND_ORDER.index(cur) if cur in EXPAND_ORDER else 0)

        w = QtWidgets.QWidget()
        w.setLayout(vbox(
            Label("界面主题", 12, level=2), self.theme_seg,
            _Para("共 7 套主题：纯黑、深色、浅色、胭脂、晴空、流体时段与跟随背景自动；更多卡片 / 圆角 / 页面参数可在 设置 → 外观 调整。", 11.5, 3),
            8,
            Label("灵动岛样式", 12, level=2), self.style_seg,
            8,
            Label("展开方式", 12, level=2), self.expand_seg,
            _Para("悬停展开：鼠标移到灵动岛展开、离开收起；常驻展开：一直显示；长关：保持收起，双击灵动岛切换。", 11.5, 3),
            None, spacing=8, margins=(0, 0, 0, 0)))
        return w

    def _page_startup(self) -> QtWidgets.QWidget:
        self.autostart_toggle = _GuideToggle("登录 Windows 后自动启动灵动小鲸", bool(self.get_autostart()))
        hotkeys = self.cfg.get("hotkeys") or {}
        hk_text = (f"展开 / 收起：{hotkeys.get('toggle', 'Ctrl+Alt+I')}    翻译剪贴板：{hotkeys.get('translate', 'Ctrl+Alt+J')}    "
                   f"剪贴板：{hotkeys.get('clipboard', 'Ctrl+Alt+V')}\n"
                   f"文件中转站：{hotkeys.get('station', 'Ctrl+Alt+S')}    截图：{hotkeys.get('screenshot', 'Ctrl+Alt+A')}")
        data_root = str(CONFIG_PATH.parent)
        w = QtWidgets.QWidget()
        w.setLayout(vbox(
            self.autostart_toggle,
            6,
            _KV("界面语言", "简体中文（当前版本）"),
            _KV("配置与数据", f"{data_root}（config.json 与 data/ 保存在程序目录，升级或覆盖安装不会丢失）", wrap=True),
            _KV("全局快捷键", hk_text, wrap=True),
            _KV("通知提醒", "默认读取 QQ / 微信 / 邮件系统通知与任务栏闪烁，不读取消息内容；不需要时可在设置中关闭对应页面。", wrap=True),
            _Para("以上功能默认已启用，无需额外授权；快捷键、通知来源路径等进阶选项可在设置或 config.json 中调整。", 11.5, 3),
            None, spacing=8, margins=(0, 0, 0, 0)))
        return w

    def _page_finish(self) -> QtWidgets.QWidget:
        self.api_edit = LineEdit("可选：粘贴 DeepSeek API Key")
        self.api_edit.setFixedHeight(40)
        self.api_edit.set_radius(12)
        self.api_edit.setText(str(self.cfg.get("translate.api_key", "") or ""))
        if self.manual:
            tip = "点击「完成」应用以上选择；点击「跳过」或关闭窗口不会修改当前设置与引导状态。"
        else:
            tip = ("点击「完成」保存以上选择并进入主界面。之后可在 设置 → 系统 →「使用引导」重新查看本引导，"
                   "或用「恢复默认设置」重置配置并重新进入引导。")
        w = QtWidgets.QWidget()
        w.setLayout(vbox(
            Label("DeepSeek API Key（可选）", 12, level=2),
            self.api_edit,
            _Para("用于「翻译」页的文本翻译与实时字幕的中文翻译；留空不影响其他功能，之后可在 设置 → 系统 → 编辑配置 中填写 translate.api_key。", 11.5, 3),
            8,
            _Para("· 实时字幕：第一次在翻译页点「开始聆听」时会自动下载日语识别模型（约 630 MB），无需提前配置。", 12, 2),
            _Para("· 单词本 / Anki 同步：需要时安装 AnkiConnect 并在 config.json 设置 learn.ankiconnect_url，默认关闭。", 12, 2),
            _Para("· 天气与股票默认使用免费公开接口即可查看；DeepSeek / 邮件 / 中转站等可选功能以后都可以在设置里补充。", 12, 2),
            8,
            _Para(tip, 12, 2),
            None, spacing=8, margins=(0, 0, 0, 0)))
        return w

    # ---------- 步骤 ----------
    def _show_step(self, i: int):
        i = max(0, min(len(STEPS) - 1, int(i)))
        self._step = i
        self.stack.setCurrentIndex(i)
        title, sub = STEPS[i]
        self.title_label.setText(title)
        self.sub_label.setText(sub)
        self.step_label.setText(f"{i + 1} / {len(STEPS)}")
        self.prev_btn.setEnabled(i > 0)
        self.next_btn.setEnabled(i < len(STEPS) - 1)

    def _prev(self):
        if self._step > 0:
            self._show_step(self._step - 1)

    def _next(self):
        if self._step < len(STEPS) - 1:
            self._show_step(self._step + 1)

    def _preview_theme(self, idx: int):
        if 0 <= idx < len(THEME_ORDER):
            theme.set_mode(THEME_ORDER[idx])
            self.update()

    # ---------- 完成 / 跳过 ----------
    def _collect(self) -> dict:
        values = {
            "island.theme": THEME_ORDER[max(0, min(len(THEME_ORDER) - 1, self.theme_seg.index))],
            "island.style": STYLE_ORDER[max(0, min(len(STYLE_ORDER) - 1, self.style_seg.index))],
            "island.expand_mode": EXPAND_ORDER[max(0, min(len(EXPAND_ORDER) - 1, self.expand_seg.index))],
            "autostart": bool(self.autostart_toggle.on),
        }
        key = self.api_edit.text().strip()
        if key:
            values["translate.api_key"] = key
        return values

    def _finish(self):
        if self._closing_done:
            return
        self._closing_done = True
        values = self._collect()
        try:
            ok = self.apply_cb(values, False)
        except Exception:  # noqa: BLE001
            ok = False
        if ok is False:
            # T08_SAVE_FAIL: 保存失败保持引导窗口，不误报成功
            self._closing_done = False
            return
        self._close_after()

    def _skip(self):
        if self._closing_done:
            return
        self._closing_done = True
        try:
            theme.set_mode(self._orig_theme)
        except Exception:  # noqa: BLE001
            pass
        if self.manual:
            # 手动查看：跳过/取消不写引导状态，也不改动已有完成记录
            if callable(self.cancel_cb):
                try:
                    self.cancel_cb()
                except Exception:  # noqa: BLE001
                    pass
            self._close_after()
            return
        try:
            ok = self.apply_cb({}, True)
        except Exception:  # noqa: BLE001
            ok = False
        if ok is False:
            self._closing_done = False
            return
        self._close_after()

    def _close_after(self):
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._skip()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        if not self._closing_done:
            self._closing_done = True
            try:
                theme.set_mode(self._orig_theme)
            except Exception:  # noqa: BLE001
                pass
            if self.manual:
                if callable(self.cancel_cb):
                    try:
                        self.cancel_cb()
                    except Exception:  # noqa: BLE001
                        pass
            else:
                try:
                    self.apply_cb({}, True)
                except Exception:  # noqa: BLE001
                    pass
        self.closed.emit()
        super().closeEvent(e)

    def _center(self):
        scr = QtGui.QGuiApplication.primaryScreen()
        if scr is None:
            return
        av = scr.availableGeometry()
        self.move(av.x() + max(0, (av.width() - self.width()) // 2),
                  av.y() + max(0, (av.height() - self.height()) // 2))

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
            c.setAlpha(255)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QtGui.QPen(theme.rim_top(), 1))
        p.setBrush(c)
        p.drawRoundedRect(r, 28, 28)


class _GuideToggle(QtWidgets.QWidget, Themed):
    """引导页使用的简洁开关（与设置页 Toggle 风格一致：整行文字 + 右侧胶囊拨钮）。"""
    changed = QtCore.Signal(bool)

    def __init__(self, text: str, on: bool = False, parent=None):
        super().__init__(parent)
        self.text = text
        self.on = bool(on)
        self._hover = 0.0
        self._knob = 1.0 if self.on else 0.0
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self._hook_theme()

    def enterEvent(self, e):
        self._hover = 1.0
        self.update()

    def leaveEvent(self, e):
        self._hover = 0.0
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.on = not self.on
            self._knob = 1.0 if self.on else 0.0
            self.changed.emit(self.on)
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect())
        if self._hover > 0.01:
            c = theme.hover()
            c.setAlphaF(c.alphaF() * self._hover)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 10, 10)
        p.setFont(ui_font(13))
        p.setPen(theme.text(0.95))
        p.drawText(QtCore.QRectF(10, 0, r.width() - 64, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)
        tr = QtCore.QRectF(r.right() - 50, r.center().y() - 13, 44, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor("#30d158") if self.on else theme.track())
        p.drawRoundedRect(tr, 13, 13)
        kx = tr.x() + 3 + self._knob * (tr.width() - 20 - 6)
        p.setBrush(QtGui.QColor("#ffffff"))
        p.drawEllipse(QtCore.QPointF(kx + 10, tr.center().y()), 10, 10)
