# -*- coding: utf-8 -*-
"""主题：浅色 / 深色毛玻璃配色、字体、图标码位。auto 模式按身后画面亮度自动切换。"""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui

APP_FONT = "M Ying Hei PRC"
FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
UI_FAMILIES = [APP_FONT, "HarmonyOS Sans", "MiSans", "Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI"]
NUM_FAMILIES = [APP_FONT, "HarmonyOS Sans", "Segoe UI Variable Display", "Segoe UI"]
ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]


def register_fonts() -> list[str]:
    """注册 assets/fonts 下的盈黑（MYingHeiPRC）字体文件，必须在创建 QApplication 之后调用。"""
    families: list[str] = []
    if FONT_DIR.is_dir():
        for path in sorted(FONT_DIR.glob("*.ttf")):
            fid = QtGui.QFontDatabase.addApplicationFont(str(path))
            if fid >= 0:
                for fam in QtGui.QFontDatabase.applicationFontFamilies(fid):
                    if fam not in families:
                        families.append(fam)
    return families


class G:
    """Segoe Fluent Icons 码位。"""
    HOME = "\uE80F"
    MESSAGE = "\uE8BD"
    MAIL = "\uE715"
    STOCK = "\uEAFC"
    SUN = "\uE706"
    CLOUD = "\uE753"
    SLIDERS = "\uE9E9"
    WINDOWS = "\uE7C4"
    CPU = "\uE950"
    PULSE = "\uE9D9"
    CLIP = "\uE77F"
    COPY = "\uE8C8"
    STATION = "\uE8B7"   # 文件夹 / 文件中转站（STATION_ENTRY）
    TRANSLATE = "\uF2B7"
    VOLUME = "\uE767"
    VOLUME_LOW = "\uE995"
    MUTE = "\uE74F"
    WIFI = "\uE701"
    BT = "\uE702"
    GLOBE = "\uE774"
    SNIP = "\uE924"
    PLAY = "\uE768"
    PAUSE = "\uE769"
    PREV = "\uE892"
    NEXT = "\uE893"
    PIN = "\uE718"
    UNPIN = "\uE77A"
    CLOSE = "\uE711"
    REFRESH = "\uE72C"
    POWER = "\uE7E8"
    SPEED = "\uEC4A"
    BOLT = "\uE945"
    OPEN = "\uE8A7"
    APPS = "\uECA5"
    GEAR = "\uE713"
    IMAGE = "\uE91B"
    CHECK = "\uE73E"
    BELL = "\uEA8F"
    CHAT = "\uE8F2"
    MUSIC = "\uE8D6"
    MONITOR = "\uE7F4"
    TRASH = "\uE74D"
    UP = "\uE74A"
    DOWN = "\uE74B"
    ADD = "\uE710"
    POINTER = "\uE8B0"
    EYE = "\uE890"
    EYE_OFF = "\uED1A"
    SEARCH = "\uE721"
    LIVE = "\uE720"   # 麦克风


def ui_font(px: float, weight: QtGui.QFont.Weight = QtGui.QFont.Weight.Normal, num: bool = False) -> QtGui.QFont:
    f = QtGui.QFont()
    f.setFamilies(NUM_FAMILIES + UI_FAMILIES if num else UI_FAMILIES)
    f.setPixelSize(max(1, round(px)))
    # 盈黑没有 W6：DemiBold 直接落到真实 W7，避免 Qt 用 W5 合成假粗体
    f.setWeight(QtGui.QFont.Weight.Bold if weight == QtGui.QFont.Weight.DemiBold else weight)
    f.setHintingPreference(QtGui.QFont.HintingPreference.PreferNoHinting)
    return f


def icon_font(px: float) -> QtGui.QFont:
    f = QtGui.QFont()
    f.setFamilies(ICON_FAMILIES)
    f.setPixelSize(max(1, round(px)))
    return f


W = QtGui.QFont.Weight


# 每个主题一套色板。文字色 text + 次级 / 弱化透明度 t2 / t3，均按各自玻璃底色单独调过对比度。
PALETTES = {
    "dark": {
        "dark": True, "text": (255, 255, 255), "t2": 0.66, "t3": 0.45,
        "tint": (28, 28, 34, 120), "card": (255, 255, 255, 26), "hover": (255, 255, 255, 30),
        "pill": (255, 255, 255, 52), "track": (255, 255, 255, 34), "fill": (255, 255, 255, 235),
        "on": "#3b82f6", "up": "#ff5a52", "down": "#35c98e",
        "rim1": (255, 255, 255, 60), "rim2": (255, 255, 255, 14), "outline": (0, 0, 0, 70),
        "menu": ("rgba(36,36,40,240)", "white", "rgba(255,255,255,40)"),
    },
    # 浅色：玻璃底做得更"实"（不透出身后的深色），文字更深，保证股票 / 天气等小字可读
    "light": {
        "dark": False, "text": (16, 18, 24), "t2": 0.74, "t3": 0.56,
        "tint": (238, 240, 245, 205), "card": (255, 255, 255, 150), "hover": (0, 0, 0, 14),
        "pill": (255, 255, 255, 250), "track": (0, 0, 0, 30), "fill": (255, 255, 255, 255),
        "on": "#2f6fe0", "up": "#d42c25", "down": "#08875a",
        "rim1": (255, 255, 255, 200), "rim2": (255, 255, 255, 60), "outline": (0, 0, 0, 40),
        "menu": ("rgba(248,248,250,245)", "#14161c", "rgba(0,0,0,18)"),
    },
    # 胭脂撞色：墨黑玻璃 + 胭脂粉 FF7CA2 强调色，正文白色
    "rouge": {
        "dark": True, "text": (255, 255, 255), "t2": 0.70, "t3": 0.50,
        "tint": (0, 0, 0, 205), "card": (255, 255, 255, 24), "hover": (255, 255, 255, 34),
        "pill": (255, 124, 162, 235), "pill_fg": "#000000", "track": (255, 255, 255, 36), "fill": "#FF7CA2",
        "on": "#FF7CA2", "on_fg": "#000000", "up": "#FF7CA2", "down": "#5fe0b0",
        "rim1": (255, 124, 162, 170), "rim2": (255, 124, 162, 40), "outline": (0, 0, 0, 140),
        "menu": ("rgba(8,8,10,245)", "white", "rgba(255,124,162,90)"),
    },
    # 晴空渐变：晴空亮蓝 32ABFD → 柔白浅杏 F7EFE1，正文深海军蓝（两端对比度都足够）
    "sky": {
        "dark": False, "text": (12, 32, 56), "t2": 0.78, "t3": 0.60,
        "tint": (50, 171, 253, 215), "tint2": (247, 239, 225, 230),
        "card": (255, 255, 255, 105), "hover": (255, 255, 255, 120),
        "pill": (255, 255, 255, 190), "track": (12, 32, 56, 34), "fill": (255, 255, 255, 250),
        "on": "#1667c9", "up": "#d42c25", "down": "#06805a",
        "rim1": (255, 255, 255, 210), "rim2": (255, 255, 255, 70), "outline": (12, 32, 56, 60),
        "menu": ("rgba(247,239,225,248)", "#0c2038", "rgba(50,171,253,70)"),
    },

    # 纯黑：实心 #000，完全不透出身後画面；白字 + 极淡白描边，避免在深色壁纸上丢掉轮廓
    "black": {
        "dark": True, "text": (255, 255, 255), "t2": 0.62, "t3": 0.42,
        "tint": (0, 0, 0, 255), "card": (255, 255, 255, 16), "hover": (255, 255, 255, 26),
        "pill": (255, 255, 255, 46), "track": (255, 255, 255, 26), "fill": (255, 255, 255, 240),
        "on": "#ffffff", "on_fg": "#000000", "up": "#ff453a", "down": "#30d158",
        "rim1": (255, 255, 255, 46), "rim2": (255, 255, 255, 10), "outline": (255, 255, 255, 28),
        "menu": ("rgba(0,0,0,248)", "white", "rgba(255,255,255,26)"),
    },
}

THEME_NAMES = [("auto", "跟随背景自动"), ("black", "纯黑"), ("light", "浅色毛玻璃"), ("dark", "深色毛玻璃"),
               ("rouge", "胭脂撞色"), ("sky", "晴空渐变"), ("fluid", "流体时段")]

# ============================ 流体时段主题 ============================
# 四段时间色板：清晨冷蓝 / 白天通透 / 黄昏暖橘 / 夜晚深紫。
# 每段 tint 用纵向渐变（tint→tint2），文字与控件对比度逐段调过。
FLUID_PALETTES = {
    "fluid_dawn": {
        "dark": True, "text": (255, 255, 255), "t2": 0.74, "t3": 0.54,
        "tint": (38, 92, 168, 220), "tint2": (126, 182, 226, 228),
        "card": (255, 255, 255, 34), "hover": (255, 255, 255, 46),
        "pill": (255, 255, 255, 210), "pill_fg": "#12345a", "track": (255, 255, 255, 46), "fill": (255, 255, 255, 240),
        "on": "#9fd2ff", "on_fg": "#102846", "up": "#ff7d76", "down": "#6fe3b2",
        "rim1": (255, 255, 255, 150), "rim2": (255, 255, 255, 40), "outline": (10, 30, 60, 70),
        "menu": ("rgba(20,46,84,248)", "white", "rgba(255,255,255,90)"),
    },
    "fluid_day": {
        "dark": False, "text": (12, 32, 56), "t2": 0.78, "t3": 0.60,
        "tint": (64, 176, 244, 208), "tint2": (238, 248, 252, 224),
        "card": (255, 255, 255, 125), "hover": (255, 255, 255, 150),
        "pill": (255, 255, 255, 205), "track": (12, 32, 56, 36), "fill": (255, 255, 255, 252),
        "on": "#1667c9", "up": "#d42c25", "down": "#06805a",
        "rim1": (255, 255, 255, 220), "rim2": (255, 255, 255, 80), "outline": (12, 32, 56, 60),
        "menu": ("rgba(240,249,253,248)", "#0c2038", "rgba(64,176,244,70)"),
    },
    "fluid_dusk": {
        "dark": True, "text": (255, 255, 255), "t2": 0.76, "t3": 0.56,
        "tint": (156, 62, 86, 224), "tint2": (238, 146, 92, 230),
        "card": (255, 255, 255, 38), "hover": (255, 255, 255, 52),
        "pill": (255, 226, 196, 220), "pill_fg": "#3a160c", "track": (255, 255, 255, 50), "fill": (255, 240, 224, 248),
        "on": "#ffd0a8", "on_fg": "#3a160c", "up": "#ff9b8f", "down": "#8fe6b8",
        "rim1": (255, 222, 190, 160), "rim2": (255, 190, 150, 50), "outline": (60, 20, 24, 70),
        "menu": ("rgba(70,28,38,248)", "white", "rgba(255,190,150,90)"),
    },
    "fluid_night": {
        "dark": True, "text": (255, 255, 255), "t2": 0.70, "t3": 0.50,
        "tint": (32, 26, 78, 232), "tint2": (78, 52, 132, 232),
        "card": (255, 255, 255, 30), "hover": (255, 255, 255, 42),
        "pill": (255, 255, 255, 200), "pill_fg": "#221844", "track": (255, 255, 255, 40), "fill": (255, 255, 255, 238),
        "on": "#c9b6ff", "on_fg": "#221844", "up": "#ff8a9c", "down": "#7ce0bb",
        "rim1": (255, 255, 255, 120), "rim2": (255, 255, 255, 36), "outline": (12, 8, 32, 90),
        "menu": ("rgba(22,16,52,248)", "white", "rgba(190,160,255,90)"),
    },
}
PALETTES.update(FLUID_PALETTES)

# 时段锚点（小时）：夜→晨 5:30，晨→昼 9:00，昼→昏 16:30，昏→夜 20:00
# 交界前后 30 分钟做线性插值，色调柔和过渡，不会突然跳变。
FLUID_STOPS = [(5.5, "fluid_night", "fluid_dawn"), (9.0, "fluid_dawn", "fluid_day"),
               (16.5, "fluid_day", "fluid_dusk"), (20.0, "fluid_dusk", "fluid_night")]
FLUID_BLEND_HOURS = 0.5


def _fluid_mix(a, b, t):
    """线性插值两个色板里所有数字色值 / 透明度 / 文字；返回新色板。"""
    out = {}
    for k in set(a) | set(b):
        av, bv = a.get(k), b.get(k)
        if av is None:
            out[k] = bv
        elif bv is None:
            out[k] = av
        elif isinstance(av, tuple) and isinstance(bv, tuple) and len(av) == len(bv):
            out[k] = tuple((x + (y - x) * t) if isinstance(x, (int, float)) and isinstance(y, (int, float))
                           else (x if t < 0.5 else y) for x, y in zip(av, bv))
        elif isinstance(av, (int, float)) and isinstance(bv, (int, float)):
            out[k] = av + (bv - av) * t
        elif isinstance(av, str) and isinstance(bv, str):
            out[k] = av if t < 0.5 else bv
        else:
            out[k] = av if t < 0.5 else bv
    return out


def fluid_palette_at(hour: float):
    """按本地小时返回插值后的色板（dict）与色板名。"""
    h24 = hour % 24.0
    current = "fluid_night"
    for at, before, after in FLUID_STOPS:
        if h24 < at - FLUID_BLEND_HOURS:
            return dict(PALETTES[current]), current
        if at - FLUID_BLEND_HOURS <= h24 <= at + FLUID_BLEND_HOURS:
            t = (h24 - (at - FLUID_BLEND_HOURS)) / (2 * FLUID_BLEND_HOURS)
            return _fluid_mix(PALETTES[before], PALETTES[after], t), f"fluid~{before}->{after}~{round(t, 2)}"
        current = after
    return dict(PALETTES[current]), current



class Theme(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, mode: str = "auto"):
        super().__init__()
        self.mode = mode
        self._lum = 0.5
        self.pal_name = None
        self._apply(mode if mode in PALETTES else "dark")
        if mode == "fluid":
            self.pal_name = "fluid"
            self.start_fluid_timer()

    # --- 自动切换（带滞回，避免在中间亮度来回跳） ---
    def feed_luminance(self, lum: float):
        import time as _t
        self._lum = self._lum * 0.8 + lum * 0.2
        if self.mode != "auto":
            return
        elif self.dark and self._lum > 0.64:
            want = False
        elif not self.dark and self._lum < 0.42:
            want = True
        else:
            want = self.dark
        if want == self.dark:
            self._flip_since = None
            return
        now = _t.monotonic()
        if self.mode == "auto":
            # 身后画面要持续越过阈值 3 秒才切换，滚动的网页之类不会让玻璃来回闪
            if getattr(self, "_flip_since", None) is None:
                self._flip_since = now
                return
            if now - self._flip_since < 3.0:
                return
        self._flip_since = None
        self._apply("dark" if want else "light")

    def set_mode(self, mode: str):
        if mode == "fluid":
            self.mode = mode
            self.pal_name = "fluid"
            self.start_fluid_timer()
            return
        if getattr(self, "_fluid_timer", None):
            self._fluid_timer.stop()
        self.mode = mode
        pal = mode if mode in PALETTES else ("dark" if self.dark else "light")
        self._apply(pal)

    # --- 流体时段：定时刷新（仅在该主题激活时工作） ---
    def _fluid_tick(self):
        import datetime
        if self.mode != "fluid":
            return
        hour = datetime.datetime.now().hour + datetime.datetime.now().minute / 60.0
        pal, key = fluid_palette_at(hour)
        if getattr(self, "_fluid_key", None) == key:
            return
        self._fluid_key = key
        self.pal = pal
        self.pal_name = "fluid"
        self.dark = bool(pal.get("dark", True))
        # 色板换了但主题没变：手动发出 changed 让所有控件重绘
        self.changed.emit()

    def start_fluid_timer(self):
        if not getattr(self, "_fluid_timer", None):
            self._fluid_timer = QtCore.QTimer(self, interval=60000)
            self._fluid_timer.timeout.connect(self._fluid_tick)
        self._fluid_timer.start()
        self._fluid_tick()


    def _apply(self, pal: str):
        changed = pal != getattr(self, "pal_name", None)
        self.pal_name = pal
        self.pal = PALETTES[pal]
        self.dark = self.pal["dark"]
        if changed:
            self.changed.emit()

    # --- 颜色（按当前主题的色板） ---
    def _c(self, key: str, a: float = 1.0) -> QtGui.QColor:
        c = QtGui.QColor(*self.pal[key]) if isinstance(self.pal[key], tuple) else QtGui.QColor(self.pal[key])
        c.setAlphaF(max(0.0, min(1.0, c.alphaF() * a)))
        return c

    def text(self, a: float = 1.0) -> QtGui.QColor:
        return self._c("text", a)

    def text2(self, a: float = 1.0) -> QtGui.QColor:
        return self._c("text", self.pal["t2"] * a)

    def text3(self, a: float = 1.0) -> QtGui.QColor:
        return self._c("text", self.pal["t3"] * a)

    def tint(self) -> QtGui.QColor:
        return self._c("tint")

    def tint_brush(self, rect: QtCore.QRectF) -> QtGui.QBrush:
        """玻璃色调：渐变主题用纵向渐变，其余为纯色。"""
        g2 = self.pal.get("tint2")
        if not g2:
            return QtGui.QBrush(self.tint())
        g = QtGui.QLinearGradient(rect.left(), rect.top(), rect.right() * 0.25 + rect.left() * 0.75, rect.bottom())
        g.setColorAt(0, self._c("tint"))
        g.setColorAt(1, QtGui.QColor(*g2))
        return QtGui.QBrush(g)

    def card(self, a: float = 1.0) -> QtGui.QColor:
        return self._c("card", a)

    def hover(self) -> QtGui.QColor:
        return self._c("hover")

    def active_pill(self) -> QtGui.QColor:
        """导航当前项的圆角底。"""
        return self._c("pill")

    def pill_text(self, a: float = 1.0) -> QtGui.QColor:
        """当前项（亮色底块）上的文字颜色。"""
        fg = self.pal.get("pill_fg")
        if not fg:
            return self.text(a)
        c = QtGui.QColor(fg)
        c.setAlphaF(max(0.0, min(1.0, a)))
        return c

    def track(self) -> QtGui.QColor:
        return self._c("track")

    def fill(self) -> QtGui.QColor:
        """滑块填充。"""
        return self._c("fill")

    @property
    def accent(self) -> QtGui.QColor:
        return self._c("on")

    def on_color(self) -> QtGui.QColor:
        return self._c("on")

    def on_fg(self, a: float = 1.0) -> QtGui.QColor:
        c = QtGui.QColor(self.pal.get("on_fg", "#ffffff"))
        c.setAlphaF(a)
        return c

    def up(self) -> QtGui.QColor:       # A 股习惯：红涨
        return self._c("up")

    def down(self) -> QtGui.QColor:     # 绿跌
        return self._c("down")

    def rim_top(self) -> QtGui.QColor:
        return self._c("rim1")

    def rim_bottom(self) -> QtGui.QColor:
        return self._c("rim2")

    def outline(self) -> QtGui.QColor:
        return self._c("outline")

    def menu_qss(self) -> tuple[str, str, str]:
        return self.pal["menu"]

    def qss_color(self, c: QtGui.QColor) -> str:
        return f"rgba({c.red()},{c.green()},{c.blue()},{c.alpha()})"


KIND_COLORS = {
    "qq": QtGui.QColor("#12b7f5"),
    "wechat": QtGui.QColor("#07c160"),
    "mail": QtGui.QColor("#ff9f0a"),
    "stock": QtGui.QColor("#ff5a52"),
    "other": QtGui.QColor("#8e8e93"),
}

theme = Theme()
