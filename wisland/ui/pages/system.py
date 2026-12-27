# -*- coding: utf-8 -*-
"""控制中心（音量 / 亮度 / WiFi / 蓝牙 / Clash Verge）、窗口切换、性能监控。"""
from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from ...core.bg import run_bg
from ...core.config import cfg
from ..anim import clamp
from ..containers import BIG_GAP_CELLS, BIG_PITCH_CELLS, big_span, capsule_unit
from ..theme import APP_FONT, G, W, icon_font, theme, ui_font
from ..widgets import (Card, Hoverable, IconButton, Label, LargeCard, PillButton, ScrollArea, Segmented, Slider,
                       Sparkline, Themed, Tile, fmt_bytes, glass_surface, hbox, painter, vbox)
from .base import Page

Qt = QtCore.Qt
MODES = [("rule", "规则"), ("global", "全局"), ("direct", "直连")]


def short_node(name: str) -> str:
    """"JMS-1411881@c51s2.xxx:443" -> "c51s2"（@ 后面 5 个字符）。"""
    if "@" in name:
        return name.split("@", 1)[1][:5]
    return name


def _close_on_outside_click(m: QtWidgets.QMenu):
    """灵动岛不抢焦点，Qt 的"点外面关闭菜单"不会触发；这里轮询鼠标键，点到菜单外就关闭。"""
    import ctypes
    u32 = ctypes.WinDLL("user32")
    st = {"armed": False}
    t = QtCore.QTimer(m)
    t.setInterval(25)

    def down() -> bool:
        return any(u32.GetAsyncKeyState(k) & 0x8000 for k in (0x01, 0x02, 0x04))

    def tick():
        if not m.isVisible():
            t.stop()
            return
        if not st["armed"]:
            st["armed"] = not down()          # 先等打开菜单的那次按键松开
            return
        if down():
            pos = QtGui.QCursor.pos()
            menus = [w for w in QtWidgets.QApplication.topLevelWidgets()
                     if isinstance(w, QtWidgets.QMenu) and w.isVisible()]
            if not any(w.geometry().contains(pos) for w in menus):
                m.close()
                t.stop()
    t.timeout.connect(tick)
    m.aboutToShow.connect(lambda: (st.update(armed=False), t.start()))
    m.aboutToHide.connect(t.stop)


def styled_menu(parent=None) -> QtWidgets.QMenu:
    m = QtWidgets.QMenu(parent)
    _close_on_outside_click(m)
    m.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    m.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    m.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint)
    bg, fg, sel = theme.menu_qss()
    m.setStyleSheet(
        f"QMenu{{background:{bg};border-radius:14px;padding:6px;color:{fg};font-family:'{APP_FONT}','HarmonyOS Sans','Microsoft YaHei UI';font-size:13px}}"
        f"QMenu::item{{padding:6px 22px 6px 14px;border-radius:9px}}"
        f"QMenu::item:selected{{background:{sel}}}"
        f"QMenu::item:disabled{{color:gray}}"
        "QMenu::separator{height:6px;background:transparent}"
        "QMenu::indicator{width:0}")
    return m


class CtlCard(LargeCard):
    """控制页 VPN 卡片：可拖动（空白处按住左键）。"""
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            e.accept()
        else:
            super().mousePressEvent(e)


class ControlsPage(Page):
    key, glyph, title, height = "ctl", G.SLIDERS, "控制", 180
    auto_fit = False         # 控制页拖动容器期间由 _ensure_drag_height/_update_height 精确控制高度
    CTL_DRAG_THRESHOLD = 4   # CTL_DRAG: 超过该像素位移才算拖动
    CTL_BIG_ROWS = 4         # CTL_BIG_ROWS: 大单位可用行数上限（4 行 = 15 格 = 300px）
    # 各容器的格尺寸（宽, 高）与默认大单位坐标
    # CTL_SLIDER_VERTICAL: 音量/亮度滑块为竖向 3×7 胶囊（CAPSULE_ORIENT：仅滑块类容器可用竖向胶囊）
    CTL_SPEC = {
        "vol": capsule_unit("slider", vertical=True), "bri": capsule_unit("slider", vertical=True),
        "card": (15, 7),
        "wifi": (7, 3), "bt": (7, 3), "proxy": (7, 3), "tun": (7, 3),
    }
    CTL_DEFAULT = {
        "vol": (0, 0), "bri": (1, 0), "card": (2, 0),
        "wifi": (6, 0), "bt": (8, 0), "proxy": (6, 1), "tun": (8, 1),
    }

    def __init__(self, ctx):
        super().__init__(ctx)
        self._drag_info = None
        self._pos: dict[str, list[int]] = {}   # CTL_LAYOUT: 大对齐单位坐标
        self._load_layout()
        # CTL_SLIDER_VERTICAL: 两个竖向胶囊滑块 3 格宽 × 7 格高
        _st0 = self._grid_step()
        self.vol = Slider(G.VOLUME, height=_st0 * 7, vertical=True)
        self.bri = Slider(G.SUN, height=_st0 * 7, vertical=True)
        self.vol.moved.connect(self._set_vol)
        self.vol.icon_clicked.connect(lambda: ctx.audio.toggle_mute())
        self.bri.moved.connect(lambda v: ctx.brightness.set(None, round(v * 100)))
        self.wifi = Tile(G.WIFI, "WLAN")
        self.bt = Tile(G.BT, "蓝牙")
        self.proxy = Tile(G.GLOBE, "系统代理")
        self.tun = Tile(G.BOLT, "TUN 模式")
        self._radio = {}
        self._clash = {}
        self.wifi.clicked.connect(lambda: self._toggle("wifi"))
        self.bt.clicked.connect(lambda: self._toggle("bt"))
        self.proxy.clicked.connect(lambda: ctx.clash.set_sysproxy(not self._clash.get("sysproxy")))
        self.tun.clicked.connect(lambda: ctx.clash.set_tun(not self._clash.get("tun")))
        # CTL_TILES_3x7: WLAN/蓝牙 3 高 7 宽胶囊，纵向排列，右边距 1 格
        _st = self._grid_step()
        # CTL_VPN_FIT: 系统代理 / TUN 两枚磁贴没尺寸时只有 52px 高，会把右列挤歪
        for _t in (self.wifi, self.bt, self.proxy, self.tun):
            _t.setFixedSize(_st * 7, _st * 3)

        # CTL_VPN_CARD_15x7: VPN 状态做成 15×7 横卡（1 格=20px 即 300×140），贴页面左下
        self.card = CtlCard()  # CTL_VPN_CARD_INDEP: 更大卡片独立绘制，不受卡片参数影响；CTL_DRAG: 支持拖动
        self.card.setFixedSize(_st * 15, _st * 7)
        _inner = _st * 15 - 32
        _mode_w = int(_inner * 0.49)
        self.mode = Segmented([n for _, n in MODES])
        self.mode.setFixedWidth(_mode_w)
        self.mode.changed.connect(lambda i: ctx.clash.set_mode(MODES[i][0]))
        self.node = PillButton("节点", G.GLOBE, height=28)
        self.node.clicked.connect(self._node_menu)
        self.node.setFixedWidth(_inner - _mode_w - 8)
        self.speed_up = Label("", 11.5, level=2, num=True)
        self.speed_dn = Label("", 11.5, level=2, num=True)
        self.clash_state = Label("Clash Verge", 13, W.DemiBold)
        openv = IconButton(G.OPEN, 24, 11, "打开 Clash Verge")
        openv.clicked.connect(lambda: ctx.clash.open_app())
        # 横卡内容：标题行 / 模式+节点行 / 流量贴底部
        self.card.setLayout(vbox(hbox(self.clash_state, None, openv, spacing=6),
                                 hbox(self.mode, self.node, spacing=8),
                                 None,
                                 hbox(self.speed_up, None, self.speed_dn, spacing=8),
                                 spacing=10, margins=(16, 14, 16, 14)))
        for w in (self.card, self.proxy, self.tun):
            w.hide()
        # CTL_BIG_UNIT: 去掉布局，按大对齐单位（3×3 格 + 间隔 1 格）绝对定位所有容器
        self._ctrls = {
            "vol": self.vol, "bri": self.bri, "card": self.card,
            "wifi": self.wifi, "bt": self.bt, "proxy": self.proxy, "tun": self.tun,
        }
        self._wkey = {w: k for k, w in self._ctrls.items()}
        for w in self._ctrls.values():
            w.setParent(self)
            w.installEventFilter(self)   # CTL_DRAG: 统一处理拖动/让位
        self.card.setCursor(Qt.CursorShape.OpenHandCursor)
        self._place_big()
        self._sync_height()

    def _grid_step(self) -> int:
        try:
            _v = int(cfg.get("dev.grid_step", 20))
        except Exception:
            _v = 20
        return max(4, min(64, _v))

    # ---------------- 大对齐单位布局 / 拖动 ----------------
    def _load_layout(self):
        """CTL_LAYOUT: 读取控制页容器的大单位坐标（缺省用默认排布）。
        滑块改为竖向胶囊后旧排布失效，layout_ver < 3 时重置为新的默认排布。"""
        for k, d in self.CTL_DEFAULT.items():
            self._pos[k] = [int(d[0]), int(d[1])]
        try:
            ver = int(cfg.get("controls.layout_ver", 1) or 1)
        except Exception:  # noqa: BLE001
            ver = 1
        saved = cfg.get("controls.layout", {}) or {}
        if ver >= 3 and isinstance(saved, dict):
            for k in self._pos:
                p = saved.get(k)
                if isinstance(p, (list, tuple)) and len(p) == 2:
                    try:
                        self._pos[k] = [int(p[0]), int(p[1])]
                    except Exception:  # noqa: BLE001
                        pass
        if ver < 3:
            # T07R2_CORRUPT_GUARD: 启动初始化/页面状态自动写入；配置读取异常时仅内存更新不写盘
            with cfg.auto_write():
                cfg.set("controls.layout", {k: list(v) for k, v in self._pos.items()}, save=False)
                cfg.set("controls.layout_ver", 3, save=True)

    def _save_layout(self):
        # T07R2_CORRUPT_GUARD: 页面布局状态属于后台自动写入，不触发创建新配置确认
        with cfg.auto_write():
            cfg.set("controls.layout", {k: list(v) for k, v in self._pos.items()})

    def _span(self, key: str) -> tuple[int, int]:
        uc, ur = self.CTL_SPEC[key]
        return big_span(uc), big_span(ur)

    def _origin_x(self, st: int) -> int:
        return max(0, st - 12)

    def _bounds(self, st: int) -> tuple[int, int]:
        # 折叠/未挂到岛上时页面宽度还是默认值，统一用展开宽度推算（内容区左右各 12px PAD）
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
        cols_cells = max(1, (w - 2 * self._origin_x(st)) // st)
        cols = max(1, (cols_cells + BIG_GAP_CELLS) // BIG_PITCH_CELLS)
        return cols, self.CTL_BIG_ROWS

    @staticmethod
    def _overlap_ctrl(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
        ac, ar, aw, ah = a
        bc, br, bw, bh = b
        return not (ac + aw <= bc or bc + bw <= ac or ar + ah <= br or br + bh <= ar)

    def _nearest_free_ctrl(self, span: tuple[int, int], from_c: int, from_r: int,
                           occupied: list[tuple[int, int, int, int]], cols: int, rows: int):
        sc, sr = span
        best, best_d = None, None
        for r in range(0, max(0, rows - sr) + 1):
            for c in range(0, max(0, cols - sc) + 1):
                rect = (c, r, sc, sr)
                if any(self._overlap_ctrl(rect, o) for o in occupied):
                    continue
                d = (c - from_c) ** 2 + (r - from_r) ** 2
                if best_d is None or d < best_d:
                    best, best_d = (c, r), d
        return best

    def _stop_anim(self, w):
        anim = getattr(w, "_pos_anim", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
            w._pos_anim = None

    def _place_big(self):
        """CTL_BIG_UNIT: 按大单位坐标定位所有容器（步距 4 格 = 80px，原点相对内容区 (20,80)）。"""
        st = self._grid_step()
        ox = self._origin_x(st)
        pitch = BIG_PITCH_CELLS * st
        cols, rows = self._bounds(st)
        for key, w in self._ctrls.items():
            self._stop_anim(w)
            uc, ur = self.CTL_SPEC[key]
            w.setFixedSize(st * uc, st * ur)
            sc, sr = self._span(key)
            col, row = self._pos.get(key, [0, 0])
            col = max(0, min(int(col), cols - sc))
            row = max(0, min(int(row), rows - sr))
            self._pos[key] = [col, row]
            w.move(ox + col * pitch, row * pitch)

    def _snap_macro(self, w) -> tuple[int, int]:
        key = self._wkey[w]
        st = self._grid_step()
        ox = self._origin_x(st)
        pitch = BIG_PITCH_CELLS * st
        cols, rows = self._bounds(st)
        sc, sr = self._span(key)
        col = math.floor((w.x() - ox) / pitch + 0.5)
        row = math.floor(w.y() / pitch + 0.5)
        return max(0, min(col, cols - sc)), max(0, min(row, rows - sr))

    def _place_ctrl(self, key: str, w, col: int, row: int, animate: bool):
        self._pos[key] = [col, row]
        st = self._grid_step()
        x = self._origin_x(st) + col * BIG_PITCH_CELLS * st
        y = row * BIG_PITCH_CELLS * st
        self._stop_anim(w)
        if not animate or w.pos() == QtCore.QPoint(x, y):
            w.move(x, y)
            return
        anim = QtCore.QPropertyAnimation(w, b"pos", self)
        anim.setDuration(200)  # YIELD_ANIM: 让位动画 200ms
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        anim.setStartValue(w.pos())
        anim.setEndValue(QtCore.QPoint(x, y))
        w._pos_anim = anim
        anim.start()

    def _yield_overlaps(self, drag_widget, animate: bool = True) -> bool:
        """CTL_YIELD: 拖动容器重叠时，其它可见容器自动让位到最近空闲大单位并播放动画。"""
        st = self._grid_step()
        cols, rows = self._bounds(st)
        drag_key = self._wkey[drag_widget]
        dc, dr = self._snap_macro(drag_widget)
        dw, dh = self._span(drag_key)
        drag_rect = (dc, dr, dw, dh)
        moved = False
        for key, w in self._ctrls.items():
            if w is drag_widget or w.isHidden():
                continue
            pos = self._pos.get(key, [0, 0])
            sw, sh = self._span(key)
            rect = (int(pos[0]), int(pos[1]), sw, sh)
            if not self._overlap_ctrl(rect, drag_rect):
                continue
            occupied = [drag_rect]
            for ok, ow in self._ctrls.items():
                if ow is drag_widget or ow is w or ow.isHidden():
                    continue
                op = self._pos.get(ok, [0, 0])
                ow_c, ow_r = self._span(ok)
                occupied.append((int(op[0]), int(op[1]), ow_c, ow_r))
            spot = self._nearest_free_ctrl((sw, sh), rect[0], rect[1], occupied, cols, rows)
            if spot is not None and spot != (rect[0], rect[1]):
                self._place_ctrl(key, w, spot[0], spot[1], animate)
                moved = True
        return moved

    def _normalize_visible(self):
        """可见容器之间去重（配置迁移 / Clash 卡片重新出现时避免重叠）。"""
        st = self._grid_step()
        cols, rows = self._bounds(st)
        occupied: list[tuple[int, int, int, int]] = []
        changed = False
        for key, w in self._ctrls.items():
            if w.isHidden():
                continue
            sc, sr = self._span(key)
            col, row = self._pos.get(key, [0, 0])
            col = max(0, min(int(col), cols - sc))
            row = max(0, min(int(row), rows - sr))
            rect = (col, row, sc, sr)
            if any(self._overlap_ctrl(rect, o) for o in occupied):
                spot = self._nearest_free_ctrl((sc, sr), col, row, occupied, cols, rows)
                if spot is not None:
                    col, row = spot
                    rect = (col, row, sc, sr)
                    changed = True
            if self._pos.get(key) != [col, row]:
                self._pos[key] = [col, row]
                changed = True
            occupied.append(rect)
        if changed:
            self._place_big()
            self._save_layout()

    def _rows_needed(self, extra_rows: int = 0) -> int:
        rows_needed = extra_rows
        for key, w in self._ctrls.items():
            if w.isHidden():
                continue
            row = int(self._pos.get(key, [0, 0])[1])
            sr = self._span(key)[1]
            rows_needed = max(rows_needed, row + sr)
        return max(1, min(self.CTL_BIG_ROWS, rows_needed))

    def _update_height(self):
        """CTL_FIT: 页面高度严格等于可见内容占据的大单位行数（每行 4 格减去末尾 1 格间隔）。"""
        st = self._grid_step()
        rows = self._rows_needed()
        self.set_height((rows * BIG_PITCH_CELLS - 1) * st)

    def _ensure_drag_height(self, w):
        """CTL_FIT: 拖动到当前页面下方时先长高，避免容器被页面底边裁掉。"""
        key = self._wkey[w]
        col, row = self._snap_macro(w)
        need = max(self._rows_needed(), row + self._span(key)[1])
        h = (min(self.CTL_BIG_ROWS, need) * BIG_PITCH_CELLS - 1) * self._grid_step()
        if h > int(self.height):
            self.set_height(h)

    def _sync_height(self):
        """CTL_VPN_FIT: 控制页高度跟着可见内容与摆放位置走；拖动过程中不被外部刷新打断。"""
        if self._drag_info is not None:
            return
        self._normalize_visible()
        self._update_height()

    def _on_ctrl_drag(self, w):
        self._yield_overlaps(w, animate=True)
        self._ensure_drag_height(w)

    def _on_ctrl_moved(self, w):
        """CTL_DRAG: 拖动结束：就近吸附大单位、确认让位、保存并更新页面高度。"""
        key = self._wkey[w]
        st = self._grid_step()
        ox = self._origin_x(st)
        pitch = BIG_PITCH_CELLS * st
        col, row = self._snap_macro(w)
        self._stop_anim(w)
        w.move(ox + col * pitch, row * pitch)
        self._pos[key] = [col, row]
        self._yield_overlaps(w, animate=True)
        self._save_layout()
        self._update_height()

    def eventFilter(self, obj, ev):
        """CTL_DRAG: 磁贴/卡片任意处、滑块左侧图标处按住可拖动容器（滑块其余区域仍调数值）。"""
        if obj in self._wkey:
            t = ev.type()
            if t == QtCore.QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                if obj in (self.vol, self.bri):
                    if getattr(obj, "vertical", False):
                        # 竖向胶囊滑块：底部图标区可拖动容器，上方轨道区调数值
                        if ev.position().y() <= obj.height() - obj.width() * 0.9:
                            self._drag_info = None
                            return False
                    elif ev.position().x() >= obj.height() * 0.9:
                        self._drag_info = None   # 横向滑块轨道区域：保持原数值拖动
                        return False
                self._drag_info = {
                    "w": obj, "start": ev.globalPosition().toPoint(), "origin": obj.pos(),
                    "cursor": obj.cursor().shape(), "dragging": False,
                }
                return False
            info = self._drag_info
            if info is not None and info["w"] is obj:
                if t == QtCore.QEvent.Type.MouseMove and (ev.buttons() & Qt.MouseButton.LeftButton):
                    d = ev.globalPosition().toPoint() - info["start"]
                    if not info["dragging"] and (abs(d.x()) > self.CTL_DRAG_THRESHOLD
                                                 or abs(d.y()) > self.CTL_DRAG_THRESHOLD):
                        info["dragging"] = True
                        obj.raise_()
                        obj.setCursor(Qt.CursorShape.ClosedHandCursor)
                        if hasattr(obj, "_icon_press"):
                            obj._icon_press = False
                    if info["dragging"]:
                        obj.move(info["origin"] + d)
                        self._on_ctrl_drag(obj)
                        return True
                elif t == QtCore.QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
                    self._drag_info = None
                    if info["dragging"]:
                        obj.setCursor(info["cursor"])
                        if hasattr(obj, "_press"):
                            obj._press.to(0)
                            obj._kick()
                        self._on_ctrl_moved(obj)
                        return True
                    return False
        return super().eventFilter(obj, ev)

    def _toggle(self, kind: str):
        """可用就切换开关；检测不到（台式机没蓝牙 / 驱动不支持）时打开对应的系统设置页。"""
        import os
        if not self._radio.get(f"{kind}_available", False):
            os.startfile("ms-settings:" + ("bluetooth" if kind == "bt" else "network-wifi"))  # noqa: S606
            if self.island:
                self.island.collapse()
            return
        if kind == "bt":
            self.ctx.radio.set_bluetooth(not self._radio.get("bt_on"))
        else:
            self.ctx.radio.set_wifi(not self._radio.get("wifi_on"))

    def _set_vol(self, v: float):
        a = self.ctx.audio
        a.set_volume(v)
        if v > 0.001 and a.muted():
            a.set_muted(False)          # 调大音量时顺便取消静音（否则看起来"没反应"）

    # --- 数据 ---
    def set_volume(self, v: float, muted: bool):
        self.vol.glyph = G.MUTE if muted else (G.VOLUME_LOW if v < 0.34 else G.VOLUME)
        self.vol.label = "静音" if muted else ""
        self.vol.set_value(v)

    def set_brightness(self, mons: list):
        if not mons:
            self.bri.label = "不支持"
            self.bri.update()
            return
        vals = [m.get("brightness") for m in mons if m.get("brightness") is not None]
        if vals:
            self.bri.label = ""
            self.bri.set_value(sum(vals) / len(vals) / 100)

    def set_radio(self, d: dict):
        self._radio = d
        self.wifi.set_state(bool(d.get("wifi_on")),
                            (d.get("wifi_ssid") or ("已开启" if d.get("wifi_on") else "已关闭"))
                            + (f" · {d['wifi_signal']}%" if d.get("wifi_signal") and d.get("wifi_ssid") else ""),
                            d.get("wifi_available", True))
        bt_ok = d.get("bt_available", True)
        self.bt.set_state(bool(d.get("bt_on")),
                          ("已开启" if d.get("bt_on") else "已关闭") if bt_ok else "未检测到 · 点击打开设置", bt_ok)

    def set_clash(self, d: dict):
        self._clash = d
        ok = d.get("ok")
        # 只有检测到 Clash Verge 在运行时才显示代理相关的卡片和磁贴（没装的用户看不到无用的面板）
        for w in (self.card, self.proxy, self.tun):
            w.setVisible(bool(ok))
        self._sync_height()
        self.proxy.set_state(bool(d.get("sysproxy")), "127.0.0.1" if d.get("sysproxy") else "已关闭")
        self.tun.set_state(bool(d.get("tun")), "已开启" if d.get("tun") else "已关闭", bool(ok))
        if ok:
            self.clash_state.setText("Clash Verge")
            self.speed_up.setText(f"↑ {fmt_bytes(d.get('up', 0), True)}")
            self.speed_dn.setText(f"↓ {fmt_bytes(d.get('down', 0), True)}")
            keys = [k for k, _ in MODES]
            if d.get("mode") in keys:
                self.mode.set_index(keys.index(d["mode"]))
            delay = d.get("delay")
            node = short_node(d.get("node") or "—")
            self.node.set_text(f"{node}" + (f"  {delay}ms" if delay else ""))
        else:
            self.clash_state.setText("Clash 未运行")
            self.speed_up.setText(d.get("error") or "")
            self.speed_dn.setText("")
            self.node.set_text("—")

    def _node_menu(self):
        d = self._clash
        nodes = d.get("nodes") or []
        if not nodes:
            return
        m = styled_menu(self)
        group = d.get("group")
        for n in nodes[:60]:
            a = m.addAction(("✓  " if n == d.get("node") else "    ") + short_node(n) + ("" if "@" not in n else f"    {n.split('@')[0]}"))
            a.triggered.connect(lambda _=False, n=n: self.ctx.clash.select(group, n))
        m.addSeparator()
        t = m.addAction("    测试当前节点延迟")
        t.triggered.connect(lambda: self.ctx.clash.test_delay(d.get("node"), lambda ms: self.node.set_text(
            f"{short_node(d.get('node') or '')}  {ms}ms" if ms else f"{short_node(d.get('node') or '')}  超时")))
        if self.island:
            self.island.locks.add("menu")
            m.aboutToHide.connect(lambda: self.island.locks.discard("menu"))
        m.popup(QtGui.QCursor.pos())

    def on_show(self):
        super().on_show()
        self.ctx.brightness.refresh()
        self.ctx.radio.refresh()
        self._place_big()
        self._sync_height()


# ======================================================================== 窗口切换
class WinCard(Hoverable):
    closed = QtCore.Signal()

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        img = info.get("icon")
        self.pm = QtGui.QPixmap.fromImage(img) if isinstance(img, QtGui.QImage) and not img.isNull() else None
        self.setFixedHeight(54)
        self.setToolTip(f"{info.get('title')}\n{info.get('exe')}")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton or (
                e.button() == Qt.MouseButton.LeftButton and self._close_rect().contains(e.position())):
            self.closed.emit()
            return
        super().mouseReleaseEvent(e)

    def _close_rect(self):
        return QtCore.QRectF(self.width() - 26, 6, 20, 20)

    def paintEvent(self, e):
        p = painter(self)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        s = self.press_scale()
        p.translate(r.center())
        p.scale(s, s)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.card(1.0 + 0.7 * self._hover.x) if not self.info.get("active") else theme.active_pill())
        p.drawRoundedRect(r, 14, 14)
        ir = QtCore.QRectF(r.x() + 10, r.center().y() - 14, 28, 28)
        if self.pm is not None:
            p.drawPixmap(ir.toRect(), self.pm)
        else:
            p.setFont(icon_font(18))
            p.setPen(theme.text(0.8))
            p.drawText(ir, Qt.AlignmentFlag.AlignCenter, G.APPS)
        tx = ir.right() + 9
        tw = r.right() - tx - (26 if self._hover.x > 0.3 else 8)
        p.setFont(ui_font(12.5, W.Medium))
        p.setPen(theme.text())
        fm = QtGui.QFontMetrics(p.font())
        p.drawText(QtCore.QRectF(tx, r.y() + 8, tw, 20), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(self.info.get("title", ""), Qt.TextElideMode.ElideRight, int(tw)))
        p.setFont(ui_font(10.5))
        p.setPen(theme.text3())
        p.drawText(QtCore.QRectF(tx, r.y() + 27, tw, 18), Qt.AlignmentFlag.AlignVCenter,
                   (self.info.get("exe") or "").removesuffix(".exe"))
        if self._hover.x > 0.05:
            cr = self._close_rect()
            c = theme.text(0.55 * self._hover.x)
            p.setFont(icon_font(10))
            p.setPen(c)
            p.drawText(cr, Qt.AlignmentFlag.AlignCenter, G.CLOSE)


class TasksPage(Page):
    key, glyph, title, height = "tasks", G.WINDOWS, "窗口", 300

    def __init__(self, ctx):
        super().__init__(ctx)
        self.sc = ScrollArea()
        self.grid = QtWidgets.QGridLayout(self.sc.inner)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(8)
        self.count = Label("", 12, level=3)
        self.setLayout(vbox(hbox(Label("点击切换 · 中键或 × 关闭", 12, level=2), None, self.count), (self.sc, 1), spacing=8))
        self.timer = QtCore.QTimer(self, interval=2000, timeout=self.refresh)
        self._sig = None

    def refresh(self):
        wins = self.ctx.windows.list_windows()
        sig = tuple((w["hwnd"], w["title"], w.get("active")) for w in wins)
        if sig == self._sig:
            return
        self._sig = sig
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        cols = 3
        for i, w in enumerate(wins):
            c = WinCard(w)
            c.clicked.connect(lambda h=w["hwnd"]: self._activate(h))
            c.closed.connect(lambda h=w["hwnd"]: self._close(h))
            self.grid.addWidget(c, i // cols, i % cols)
        for k in range(cols):
            self.grid.setColumnStretch(k, 1)
        self.grid.setRowStretch(len(wins) // cols + 1, 1)
        self.count.setText(f"{len(wins)} 个窗口")
        rows = (len(wins) + cols - 1) // cols
        self.set_height(int(clamp(30 + rows * 62, 120, 330)))

    def _activate(self, hwnd):
        if self.island:
            self.island.collapse()
        QtCore.QTimer.singleShot(60, lambda: self.ctx.windows.activate(hwnd))

    def _close(self, hwnd):
        self.ctx.windows.close(hwnd)
        QtCore.QTimer.singleShot(400, self.refresh)

    def on_show(self):
        super().on_show()
        self._sig = None
        self.refresh()
        self.timer.start()

    def on_hide(self):
        super().on_hide()
        self.timer.stop()


# ======================================================================== 性能
class Meter(Card):
    def __init__(self, title: str, color: str, parent=None):
        super().__init__(parent, 18)
        self.t = Label(title, 12, W.DemiBold, level=2)
        self.v = Label("--", 22, W.DemiBold, num=True)
        self.v.setFixedHeight(30)
        self.sub = Label("", 10.5, level=3)
        self.spark = Sparkline(color=QtGui.QColor(color), fixed_max=100)
        self.spark.setFixedHeight(40)
        self.setLayout(vbox(hbox(self.t, None, self.sub), self.v, self.spark, spacing=0, margins=(12, 8, 12, 8)))


class PerfPage(Page):
    key, glyph, title, height = "perf", G.PULSE, "性能", 296

    def __init__(self, ctx):
        super().__init__(ctx)
        self.cpu = Meter("CPU", "#4f8cff")
        self.gpu = Meter("GPU", "#bf5af2")
        self.mem = Meter("内存", "#30d158")
        self.net = Card(radius=48)
        self.net_up = Label("", 12, W.Medium, num=True)
        self.net_dn = Label("", 12, W.Medium, num=True)
        self.disk = Label("", 11, level=3, num=True)
        self.sp_up = Sparkline(color=QtGui.QColor("#ff9f0a"))
        self.sp_dn = Sparkline(color=QtGui.QColor("#64d2ff"))
        for s in (self.sp_up, self.sp_dn):
            s.setFixedHeight(28)
        self.net.setLayout(vbox(hbox(Label("网络", 12, W.DemiBold, level=2), None, self.disk),
                                hbox(self.net_up, (self.sp_up, 1), spacing=6),
                                hbox(self.net_dn, (self.sp_dn, 1), spacing=6), spacing=2, margins=(12, 8, 12, 8)))
        self.top = Label("", 11.5, level=2, wrap=True)
        self.top.setFixedHeight(84)
        topcard = Card(radius=48)
        topcard.setLayout(vbox(Label("占用最高", 12, W.DemiBold, level=2), self.top, spacing=2, margins=(12, 8, 12, 8)))
        self.setLayout(vbox(hbox(self.cpu, self.gpu, self.mem, spacing=8),
                            hbox((self.net, 3), (topcard, 2), spacing=8), spacing=8))
        self.ttimer = QtCore.QTimer(self, interval=3000, timeout=self._top)
        for l in (self.net_up, self.net_dn):
            l.setFixedWidth(84)

    def set_data(self, d: dict):
        if not self.active:
            return
        h = d.get("history") or {}
        self.cpu.v.setText(f"{d.get('cpu', 0):.0f}%")
        self.cpu.spark.set_values(h.get("cpu") or [])
        cores = d.get("cpu_per_core") or []
        self.cpu.sub.setText(f"{len(cores)} 线程" if cores else "")
        g = d.get("gpu")
        self.gpu.v.setText("--" if g is None else f"{g:.0f}%")
        self.gpu.spark.set_values([x for x in (h.get("gpu") or []) if x is not None])
        gm = d.get("gpu_mem")
        self.gpu.sub.setText(f"显存 {fmt_bytes(gm)}" if gm else "")
        self.mem.v.setText(f"{d.get('mem_pct', 0):.0f}%")
        self.mem.spark.set_values(h.get("mem") or [])
        self.mem.sub.setText(f"{fmt_bytes(d.get('mem_used', 0))} / {fmt_bytes(d.get('mem_total', 0))}")
        self.net_up.setText(f"↑ {fmt_bytes(d.get('net_up', 0), True)}")
        self.net_dn.setText(f"↓ {fmt_bytes(d.get('net_down', 0), True)}")
        self.sp_up.set_values(h.get("net_up") or [])
        self.sp_dn.set_values(h.get("net_down") or [])
        self.disk.setText(f"磁盘 读 {fmt_bytes(d.get('disk_r', 0), True)} · 写 {fmt_bytes(d.get('disk_w', 0), True)}")

    def _top(self):
        def done(rows):
            if rows:
                self.top.setText("\n".join(f"{r['name'].removesuffix('.exe')[:18]:<18}  {r['cpu']:.1f}%  {fmt_bytes(r['mem'])}"
                                           for r in rows[:4]))
        run_bg(self.ctx.perf.top_processes, 4, on_done=done)

    def on_show(self):
        super().on_show()
        st = getattr(self.ctx.perf, "state", None)
        if st:
            self.set_data(st)
        self._top()
        self.ttimer.start()

    def on_hide(self):
        super().on_hide()
        self.ttimer.stop()
