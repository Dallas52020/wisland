# -*- coding: utf-8 -*-
"""配置：项目根目录下的 config.json，缺省值见 DEFAULTS。点号路径读写：cfg.get("weather.city")。"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path

from PySide6 import QtCore

from .version import VERSION

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.json"
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

DEFAULTS: dict = {
    "island": {
        "edge": "top",              # top / bottom / left / right
        "pos": 0.5,                 # 沿边位置 0..1
        "screen": 0,
        "screen_name": "",          # 拖动后记住显示器名称；兼容旧配置的序号
        "hidden_pages": [],         # 隐藏的导航页；关闭股票页也会停止行情和提醒
        "page_order": [],           # PAGE_ORDER: 功能中心拖动排序后的页面 key 顺序；空 = 默认顺序
        "theme": "auto",            # auto / light / dark
        "hide_fullscreen": False,      # True = 前台全屏（游戏/视频）时隐藏灵动岛
        "hover_expand_ms": 120,
        "collapse_delay_ms": 320,
        "exclude_from_capture": False,  # False = 灵动岛出现在截图 / 录屏里（取背景时只临时排除自己）
        "blur_fps": 8,
        "scale": 1.0,
        "default_tab": "home",
        "expand_mode": "hover",     # hover = 悬停展开 / always = 常驻展开 / never = 保持收起
        "pinned": False,            # 旧版"保持展开"（兼容）
        "compact_view": "clock",    # 收起态视图：clock / pet / music（滚轮切换；挂载功能关闭时生效）
        "ball_enabled": True,       # BALL_MOUNT: 灵动球/挂载功能开关（开启后收起态岛体显示当前挂载功能）
        "ball_mounted": ["clock", "weather", "date", "music"],  # BALL_MOUNT: 已挂载功能顺序（最多 5 个）
        "ball_available": ["clock", "weather", "date", "music"],  # BALL_AVAILABLE: 允许挂载为灵动球的功能（设置 → 功能挂载）
        "ball_current": "clock",    # BALL_MOUNT: 当前岛体显示的功能
        "ball_loop": False,         # BALL_LOOP: 默认到头停住；True = 环形循环（第 5 个再往右回到第 1 个）
        "clock_seconds": True,      # CLOCK_MOUNT: 灵动岛时钟显示秒
        "clock_center": False,      # CLOCK_MOUNT: 灵动岛时钟居中显示
        "clock_ball_style": "digits",  # CLOCK_MOUNT: 灵动球时钟样式 digits/digits_sec/ring/bar/mix/pointer/pointer_sec/pointer_tick
        "clock_ampm": False,        # CLOCK_AMPM: 时钟显示 AM / PM（12 小时制）
        "weather_items": ["temp"],  # WEATHER_MOUNT: 天气挂载可选显示项 aqi/humidity/rain/temp/uv/wind
        "weather_ball_item": "temp",  # WEATHER_WIND_BALL: 天气灵动球内容 temp=气温 / wind=风
        "edge_strip": False,        # 旧「极简细边」开关（已迁移为 island.style="strip"）
        "auto_cycle_s": 30,         # 时间天气与小形象自动轮换的间隔（秒），0 = 不轮换
        "passthrough": False,       # 可穿透：鼠标穿过灵动岛，只响应右键（不影响展开 / 收起）
        "always_on_top": True,      # 全局置顶：普通窗口无法盖住灵动岛（设置窗可关）
        "style": "snap",            # 灵动岛样式：snap=吸附边缘 / float=悬浮 / strip=极简细边
        "center_locked": False,     # 是否锁定在屏幕边缘中点
        "corner_radius": 30.0,      # 灵动岛四角圆角上限（设置窗可调）
        "expand_width": 660.0,      # 展开宽度（px，可在 设置 → 外观 → 页面 调整）
        "last_tab": "",             # 上次展开停留的页面；空 = 使用 default_tab
    },
    "dev": {
        "enabled": False,           # 开发者模式：打开后设置里出现「开发者」分类
        "grid_on": False,           # 网格系统：叠在展开内容上，用于 UI 对齐
        "grid_step": 20,            # 网格间距（px），1 格 = 1 个网格单位；容器尺寸按此换算
        "pet_border": True,         # PET_BORDER: 主页形象占位边框（开发者设置里开关）
    },
    "settings": {
        "remember_pos": False,      # 记忆上次位置：关闭时每次贴屏幕右下角弹出
        "win_pos": None,            # 设置浮窗记住的位置 [x, y]；None = 未记录
    },
    "home": {
        "show_media": True,           # HOME_CUSTOM: 主页是否显示播放卡片
        "show_actions": True,         # HOME_CUSTOM: 主页是否显示快捷操作（4 个按钮）
        "show_pet": True,             # HOME_CUSTOM: 主页是否显示小形象
        "show_launcher": True,        # HOME_CUSTOM: 主页是否显示启动器（快捷方式）
        "show_ask": True,             # HOME_CUSTOM: 主页是否显示「问问小鲸」
    },
    "ui": {
        "card_glass_enabled": True,   # 卡片「液态玻璃效果」开关；关闭后退化为普通简洁卡片
        "card_squircle_n": 3.5,       # 卡片圆角超椭圆指数（2.2–6.0：越大越鼓，越小越接近圆弧）
        "card_radius_large": 56.0,    # 大卡圆角半径（音乐/快捷/天气/股票/剪贴板/用量）
        "card_radius_small": 48.0,    # 正文卡圆角半径（浮层/翻译/详情/控制）
        "card_scrim_top": 236.0,      # 卡片顶部压暗 alpha（0–255）
        "card_scrim_fade": 0.72,      # 暗部向下渐隐终点（0.25–1.0）
        "card_glow_top": 112.0,       # 顶端高光带强度
        "card_glow_bottom": 46.0,     # 底端高光带强度
        "card_glow_width": 1.1,       # 高光带线宽（px）
        "card_rim_glow_width": 1.6,   # 贴合镜边形状的内侧高光宽度（px，0 = 关闭）
        "card_rim_alpha": 30.0,       # 1px 镜边强度
        "card_glass_boost": 0.0,      # 卡片玻璃底亮度微调（-0.1–0.3）
        "island_edge_width": 1.2,     # 灵动岛边缘白边粗细（px，0 = 关闭）
    },
    "hotkeys": {
        "toggle": "Ctrl+Alt+I",
        "translate": "Ctrl+Alt+J",
        "clipboard": "Ctrl+Alt+V",
        "station": "Ctrl+Alt+S",   # STATION_ENTRY: 打开/收起文件中转站页
        "screenshot": "Ctrl+Alt+A",   # SCREENSHOT: 启动截图
    },
    "media": {
        "auto_show": True,           # 开始播放时收起态自动切到音乐（暂停 8 秒后切回）
        "lyrics": True,              # 收起态显示歌词（网易云优先，LRCLIB 回退）
        "netease_log": True,         # 读取网易云本地日志获得播放状态与进度（网易云默认不接入系统媒体控件）
        "priority": ["cloudmusic", "bilibili", "chrome", "zen", "msedge", "firefox"],
        "playlist_dir": "",           # 音乐页本地播放列表文件夹
    },
    "notify": {
        # wpndatabase 中的 NotificationHandler.PrimaryId 前缀 -> 显示名 / 类型
        "toast_apps": {
            "QQ": {"name": "QQ", "kind": "qq"},
            "ThunderbirdToast": {"name": "邮件", "kind": "mail"},
            "Weixin": {"name": "微信", "kind": "wechat"},
        },
        # 任务栏闪烁（FlashWindow）的进程 -> 显示名 / 类型
        "flash_processes": {
            "weixin.exe": {"name": "微信", "kind": "wechat"},
            "wechat.exe": {"name": "微信", "kind": "wechat"},
            "qq.exe": {"name": "QQ", "kind": "qq"},
            "thunderbird.exe": {"name": "邮件", "kind": "mail"},
        },
        "open": {
            "qq": "",          # 例：C:/Program Files/Tencent/QQNT/QQ.exe
            "wechat": "",      # 例：C:/Program Files/Tencent/Weixin/Weixin.exe
            "mail": "",        # 例：C:/Program Files/Mozilla Thunderbird/thunderbird.exe
        },
    },
    "stocks": {
        # 自选（腾讯财经代码：sh/sz/bj + 6 位，hk + 5 位，us + 代码）；也可在股票页点 + 搜索添加、右键删除
        "watchlist": ["sh000001", "sz399001", "sz399006", "hk00700", "usAAPL", "usNVDA", "usQQQ"],
        "interval": 5,
        "pct_alert": 3.0,            # 涨跌幅绝对值超过它时提醒（每只每天每个方向一次）
        "alerts": {},                # {"sh688256": {"above": 1500, "below": 1200}}
    },
    "weather": {
        "api_key": "",         # 留空 = 使用 Open-Meteo（免费、无需 Key）；填 OpenWeather Key 则改用 OpenWeather
        "city": "上海",
        "lat": None,
        "lon": None,
        "units": "metric",
        "lang": "zh_cn",
        "interval_min": 15,
        "cities": [],          # [{"name": "上海", "lat": 31.23, "lon": 121.47}]，第一个显示在收起态
    },
    "brightness": {"twinkle": ""},   # 留空 = 直接用 DDC/CI / WMI（便携版 Twinkle 每次调用都会弹"安装中"）
    "clash": {
        "config_dir": "%APPDATA%/io.github.clash-verge-rev.clash-verge-rev",
        "proxy_port": 7897,
        "app": "",                   # clash-verge.exe 路径（「打开 Clash Verge」按钮用）
    },
    "translate": {
        "api_key": "",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "import_from": "",           # 可选：从另一个 JSON 配置的 translate.api_key 读取 Key
        "live_app": "",              # 实时字幕翻译使用的应用路径（可选）
    },
    "apps": {
        # 托盘里的应用（窗口被隐藏）：发送应用自己的"显示窗口"热键让它恢复（微信默认 Ctrl+Alt+W）
        "restore_hotkey": {
            "weixin.exe": "Ctrl+Alt+W",
            "wechat.exe": "Ctrl+Alt+W",
        },
    },
    "mail": {
        "interval_s": 120,
        # IMAP 账户（首次运行自动从 Thunderbird 读取服务器和用户名）；填入授权码 / 应用专用密码后才会检查
        "imap": [],
    },
    "live": {
        "models_dir": "models",     # parakeet-ja-0.6b-int8/ 与 silero_vad.onnx 所在目录
        "audio": {"source": "loopback", "device": "", "block_ms": 80},
        "vad": {"threshold": 0.4, "min_silence_ms": 350, "min_speech_ms": 200, "max_segment_s": 10},
        "asr": {"partial": True, "draft_mode": "rolling", "draft_interval_ms": 500, "draft_threads": 4,
                "final_engine": "parakeet", "final_threads": 6, "max_segment_s": 10, "context_prompt": False},
        "translate": {"enabled": True, "live": True, "live_min_interval_ms": 900, "live_min_new_chars": 4,
                      "context_lines": 3},
    },
    "learn": {
        "deck": "日语::生词",          # Anki 牌组
        "ankiconnect_url": "",        # 留空 = 本机 127.0.0.1:8765；AnkiConnect Android 填 手机IP:8765
        "auto_sync": False,           # 加词后 / 每 20 秒自动推送到 Anki（Anki 开着时）
        "screenshot": False,          # 加词时截取播放器画面作为卡片配图
        "player_title": "",           # 播放器窗口标题关键字（截图用），如 "Kazumi"
        "source": "",
    },
    "workbench": {"layout": {}, "layout_ver": 1},   # WORKBENCH_LAYOUT: 工作台容器位置；layout_ver>=2 时存 3×3+间隔1 的大单位坐标
    "controls": {"layout": {}, "layout_ver": 1},    # CTL_LAYOUT: 控制页容器位置（大对齐单位坐标）{"vol/bri/card/wifi/bt/proxy/tun": [列, 行]}
    "station": {"drag_action": "copy",   # STATION_DROP_ACTION: 文件拖入中转站的动作 copy / move
                "warn_count": 20,        # STATION_WARN: 条目达到该数量时提示清理（不自动删除）
                "min_free_gb": 1.0},     # STATION_MIN_FREE: 写入前需保留的磁盘剩余空间（GB）
    "clipboard": {"max": 10},      # 只保留最近 10 条（置顶的不计）
    "recorder": {"audio_source": "mic"},  # 录音来源：mic=麦克风 / loopback=系统声音
    "launcher": [
        {"name": "文件资源管理器", "path": "C:/Windows/explorer.exe"},
    ],
    # ONBOARDING: 首次启动引导状态（系统内部配置，由引导界面写入；重置设置 / 清除配置 / 升级版本后会重新触发）
    "onboarding": {
        "completed": False,
        "skipped": False,
        "version": "",
        "completed_at": "",
    },
    # PRESET_IMPORT: 最近一次 JSON 预设导入的记录（系统内部配置；未知字段仅保留记录，不参与运行）
    "preset_import": {
        "last_import_at": "",
        "source_version": "",
        "unknown": {},
    },
}

# SETTING_CLASSIFY: 配置项权属分类（文档与首次引导使用；见 docs/SETTINGS_DEFAULTS.md）
# - user：普通用户可在界面或配置中修改的设置
# - advanced：高级 / 开发者设置（默认值已可用，按需修改）
# - internal：运行时由程序维护的系统内部状态，不建议手动修改
ADVANCED_PREFIXES = ("dev.", "live.", "learn.", "mail.", "clash.", "apps.", "notify.toast_apps",
                     "notify.flash_processes")
INTERNAL_PATHS = {
    "island.edge", "island.pos", "island.screen", "island.screen_name", "island.hidden_pages",
    "island.page_order", "island.last_tab", "island.pinned", "island.ball_current", "island.edge_strip",
    "settings.win_pos", "stocks.alerts", "weather.lat", "weather.lon", "notify.toast_apps",
    "notify.flash_processes", "workbench.layout", "workbench.layout_ver", "controls.layout",
    "controls.layout_ver", "onboarding", "preset_import",
}


def classify_setting(path: str) -> str:
    """返回配置路径的权属分类：user / advanced / internal。"""
    p = str(path)
    if p in INTERNAL_PATHS or any(p.startswith(x + ".") for x in INTERNAL_PATHS):
        return "internal"
    if any(p == x.rstrip(".") or p.startswith(x) for x in ADVANCED_PREFIXES):
        return "advanced"
    return "user"


def iter_leaf_settings(node: dict | None = None, prefix: str = ""):
    """遍历配置默认值的叶子项，产出 (点号路径, 默认值)。"""
    data = DEFAULTS if node is None else node
    for key, value in (data or {}).items():
        path = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            yield from iter_leaf_settings(value, path + ".")
        else:
            yield path, value


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("alerts",):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


# DEFAULT_PRESET: 新用户默认设置预设（来源 docs/presets/whisland-preset-v1.9.0-20261226.json）
# 只列出与基础默认值不同的配置项；新建 config.json 与「恢复默认设置」均使用最终 DEFAULTS。
DEFAULT_PRESET_OVERRIDES: dict = {'island': {'theme': 'black',
            'ball_mounted': [],
            'ball_available': [],
            'clock_center': True,
            'clock_ball_style': 'pointer_sec',
            'clock_ampm': True,
            'weather_items': ['temp', 'wind'],
            'style': 'float',
            'center_locked': True,
            'corner_radius': 50.09,
            'expand_width': 1060},
 'dev': {'enabled': True, 'pet_border': False},
 'settings': {'remember_pos': True},
 'home': {'show_media': False, 'show_actions': False, 'show_launcher': False, 'show_ask': False},
 'ui': {'card_glass_enabled': 0.0,
        'card_squircle_n': 2.729,
        'card_radius_large': 29.869,
        'card_radius_small': 88.0,
        'card_scrim_top': 111.679,
        'card_scrim_fade': 0.951,
        'card_glow_top': 139.599,
        'card_glow_bottom': 57.701,
        'card_glow_width': 0.751,
        'card_rim_glow_width': 0.657,
        'card_rim_alpha': 9.81,
        'card_glass_boost': -0.08,
        'island_edge_width': 1.05},
 'weather': {'cities': [{'name': '北京', 'lat': 39.9075, 'lon': 116.3972, 'country': 'CN'},
                        {'name': '燕郊', 'lat': 39.9308, 'lon': 116.7922, 'country': 'CN'}]},
 'apps': {'restore_hotkey': {'weixin': {'exe': 'Ctrl+Alt+W'}, 'wechat': {'exe': 'Ctrl+Alt+W'}}},
 'station': {'drag_action': 'move'}}

DEFAULTS = _merge(DEFAULTS, DEFAULT_PRESET_OVERRIDES)


def expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(path or "")))


class Config(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self._lock = threading.RLock()
        self.data: dict = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        user = {}
        if CONFIG_PATH.exists():
            try:
                user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                print("config.json 解析失败，使用默认值：", e)
        with self._lock:
            self.data = _merge(DEFAULTS, user)
            island = self.data.setdefault("island", {})
            if island.get("edge_strip"):
                # STYLE_STRIP_MIGRATE: 旧「极简细边」开关迁移为第三种灵动岛样式
                island["style"] = "strip"
                island["edge_strip"] = False
        if not CONFIG_PATH.exists():
            self.save()

    def save(self):
        with self._lock:
            text = json.dumps(self.data, ensure_ascii=False, indent=2)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)

    def get(self, key: str, default=None):
        with self._lock:
            cur = self.data
            for part in key.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return default
                cur = cur[part]
            return cur

    def set(self, key: str, value, save: bool = True):
        with self._lock:
            parts = key.split(".")
            cur = self.data
            for part in parts[:-1]:
                cur = cur.setdefault(part, {})
            cur[parts[-1]] = value
        if save:
            self.save()

    def needs_onboarding(self) -> bool:
        """ONBOARDING: 未完成首次引导、配置被清除、重置设置或升级到新版本时都需要（重新）进入引导。"""
        ob = self.get("onboarding")
        if not isinstance(ob, dict) or not ob.get("completed", False):
            return True
        return str(ob.get("version") or "") != VERSION

    def finish_onboarding(self, values: dict | None = None, skipped: bool = False):
        """ONBOARDING: 写入引导选择与「已完成首次引导」状态。"""
        if values:
            for key, value in values.items():
                self.set(key, value, save=False)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        self.set("onboarding.completed", True, save=False)
        self.set("onboarding.skipped", bool(skipped), save=False)
        self.set("onboarding.version", VERSION, save=False)
        self.set("onboarding.completed_at", ts, save=False)
        self.save()

    def reset_defaults(self):
        """SETTING_RESET: 恢复全部默认设置（含重新触发首次引导状态）；不删除 data/ 与用户数据目录。"""
        with self._lock:
            self.data = copy.deepcopy(DEFAULTS)
        self.save()
        self.changed.emit()

    def replace_data(self, data: dict):
        """PRESET_IMPORT: 原子替换整份配置；写入失败时恢复内存中的旧配置并抛出异常。"""
        with self._lock:
            old = copy.deepcopy(self.data)
            self.data = copy.deepcopy(data)
            try:
                self.save()
            except Exception:
                self.data = old
                raise
        self.changed.emit()


cfg = Config()
