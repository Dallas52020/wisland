# -*- coding: utf-8 -*-
"""配置：项目根目录下的 config.json，缺省值见 DEFAULTS。点号路径读写：cfg.get("weather.city")。"""
from __future__ import annotations

import contextlib
import copy
import json
import math
import os
import threading
import time
from pathlib import Path

from PySide6 import QtCore

from .version import VERSION

ROOT = Path(__file__).resolve().parents[2]
# T01_TEST_ISOLATION: 允许测试用环境变量指定隔离的配置/数据目录（未设置时保持原行为）
CONFIG_PATH = Path(os.environ.get("WHISLAND_CONFIG_PATH") or (ROOT / "config.json"))
DATA_DIR = Path(os.environ.get("WHISLAND_DATA_DIR") or (ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# CONFIG_SCHEMA_VERSION：正式版配置模式版本。低于当前值的旧配置加载时执行一次性迁移并写回。
CONFIG_SCHEMA_VERSION = 2
MAX_STR = 4096
MAX_LIST = 500

# RANGES / ENUMS：普通加载的宽松校验与预设导入的严格校验共用同一份规则（preset.py 从这里导入）
RANGES = {
    "island.hover_expand_ms": (0, 5000), "island.collapse_delay_ms": (0, 5000),
    "island.blur_fps": (1, 60), "island.scale": (0.5, 3.0), "island.auto_cycle_s": (0, 3600),
    "island.expand_width": (300, 3000), "island.corner_radius": (0, 120),
    "island.pos": (0, 1),
    "dev.grid_step": (4, 64),
    "stocks.interval": (2, 3600), "stocks.pct_alert": (0, 100),
    "weather.interval_min": (1, 1440), "weather.lat": (-90, 90), "weather.lon": (-180, 180),
    "clash.proxy_port": (1, 65535),
    "mail.interval_s": (10, 86400),
    "station.warn_count": (1, 1000), "station.min_free_gb": (0, 100),
    "clipboard.max": (1, 200),
    "ui.card_squircle_n": (2.0, 6.0), "ui.card_radius_large": (0, 200), "ui.card_radius_small": (0, 200),
    "ui.card_scrim_top": (0, 255), "ui.card_scrim_fade": (0.25, 1.0),
    "ui.card_glow_top": (0, 255), "ui.card_glow_bottom": (0, 255),
    "ui.card_glow_width": (0, 8), "ui.card_rim_glow_width": (0, 8),
    "ui.card_rim_alpha": (0, 160), "ui.card_glass_boost": (-0.2, 0.5),
    "ui.island_edge_width": (0, 8),
    "live.audio.block_ms": (10, 1000),
    "live.vad.threshold": (0, 1), "live.vad.min_silence_ms": (50, 5000),
    "live.vad.min_speech_ms": (50, 5000), "live.vad.max_segment_s": (1, 60),
    "live.asr.draft_interval_ms": (100, 5000), "live.asr.draft_threads": (1, 64),
    "live.asr.final_threads": (1, 64), "live.asr.max_segment_s": (1, 60),
    "live.translate.live_min_interval_ms": (100, 10000),
    "live.translate.live_min_new_chars": (1, 200), "live.translate.context_lines": (0, 20),
}

ENUMS = {
    "island.theme": {"auto", "light", "dark", "rouge", "sky", "fluid", "black"},
    "island.style": {"snap", "float", "strip"},
    "island.expand_mode": {"hover", "always", "never"},
    "island.compact_view": {"clock", "pet", "music"},
    "island.clock_ball_style": {"digits", "digits_sec", "ring", "bar", "mix",
                                "pointer", "pointer_sec", "pointer_tick"},
    "island.weather_ball_item": {"temp", "wind"},
    "weather.units": {"metric", "imperial"},
    "station.drag_action": {"copy", "move"},
    "recorder.audio_source": {"mic", "loopback"},
    "live.audio.source": {"loopback", "mic"},
}

FUNC_ORDER = ["clock", "weather", "date", "music"]  # 与 ui/compact.FUNC_ORDER 顺序一致（挂载恢复/排序基准）
BALL_ALLOWED = {"clock", "weather", "date", "music"}
WEATHER_ITEMS_ALLOWED = {"aqi", "humidity", "rain", "temp", "uv", "wind"}
HOTKEY_PREFIX = "apps.restore_hotkey."
HOTKEY_SECTION = "restore_hotkey"


class ConfigWriteBlocked(Exception):
    """T07R2_CORRUPT_GUARD: 配置文件处于读取异常保护状态时，禁止直接改写原文件。"""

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
    # ONBOARDING: 首次启动引导状态（系统内部配置，由引导界面写入；重置设置 / 清除配置 / 主动重跑后重新触发）
    # T08_ONBOARDING_STATE: legacy_record=旧版本已有使用记录但缺少 onboarding 字段（迁移标记，不导出预设）
    "onboarding": {
        "completed": False,
        "skipped": False,
        "version": "",
        "completed_at": "",
        "legacy_record": False,
    },
    # PRESET_IMPORT: 最近一次 JSON 预设导入的记录（系统内部配置；未知字段仅保留记录，不参与运行）
    "preset_import": {
        "last_import_at": "",
        "source_version": "",
        "unknown": {},
    },
    # CONFIG_META: 配置模式版本与用户主动操作记录（系统内部配置，不导出预设）
    "config_meta": {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "dev_enabled_by_user": False,   # 用户是否主动开启过开发者模式（用于旧配置迁移与预设导入保护）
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
    "controls.layout_ver", "onboarding", "preset_import", "config_meta",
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
# T01_FORMAL_DEFAULTS: 正式版不继承旧预设中的 dev.enabled=true（开发者模式）与 station.drag_action=move
# （中转站拖入动作），二者回落到基础默认 false / copy；其余 31 项新用户预设保持不变。
# T01_HOTKEY_STRUCT: 不再写入嵌套形式的 apps.restore_hotkey（旧写法会在 DEFAULTS 中产生重复键），
# 基础 DEFAULTS 的扁平 {"weixin.exe": ..., "wechat.exe": ...} 为唯一规范结构。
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
 'dev': {'pet_border': False},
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
                        {'name': '燕郊', 'lat': 39.9308, 'lon': 116.7922, 'country': 'CN'}]}}

DEFAULTS = _merge(DEFAULTS, DEFAULT_PRESET_OVERRIDES)


def expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(path or "")))


# ====================================================================
# T05 灵动球挂载数据：island.ball_mounted 为唯一已挂载有序列表；
# island.ball_available 仅作兼容镜像（按 FUNC_ORDER 排列的已挂载集合）。
# ====================================================================
BALL_MAX_MOUNTED = 5


def normalize_ball_mounted(raw) -> list[str]:
    """规范化已挂载列表：仅保留已注册功能、重复项保留首次出现位置、最多 5 项。"""
    out: list[str] = []
    seen: set[str] = set()
    if not isinstance(raw, (list, tuple)):
        return out
    for item in raw:
        if isinstance(item, str) and item in FUNC_ORDER and item not in seen:
            out.append(item)
            seen.add(item)
            if len(out) >= BALL_MAX_MOUNTED:
                break
    return out


def ball_mounted_mirror(mounted) -> list[str]:
    """兼容字段 ball_available 的规范值：按 FUNC_ORDER 排列的已挂载集合。"""
    m = set(normalize_ball_mounted(mounted))
    return [f for f in FUNC_ORDER if f in m]


def ball_candidate_functions(mounted) -> list[str]:
    """候选功能集合 = 已注册功能 - 已挂载功能（保持 FUNC_ORDER 顺序）。"""
    m = set(normalize_ball_mounted(mounted))
    return [f for f in FUNC_ORDER if f not in m]


def ball_add_mounted(mounted, fid) -> list[str]:
    cur = normalize_ball_mounted(mounted)
    if isinstance(fid, str) and fid in FUNC_ORDER and fid not in cur and len(cur) < BALL_MAX_MOUNTED:
        cur = cur + [fid]
    return cur


def ball_remove_mounted(mounted, fid) -> list[str]:
    return [f for f in normalize_ball_mounted(mounted) if f != fid]


def ball_move_mounted(mounted, index, delta) -> list[str]:
    cur = normalize_ball_mounted(mounted)
    try:
        i, d = int(index), int(delta)
    except (TypeError, ValueError):
        return cur
    j = i + d
    if i < 0 or i >= len(cur) or j < 0 or j >= len(cur):
        return cur
    cur[i], cur[j] = cur[j], cur[i]
    return cur


def ball_reorder_mounted(mounted, ordered) -> list[str]:
    cur = normalize_ball_mounted(mounted)
    want = normalize_ball_mounted(ordered)
    out = [f for f in want if f in cur]
    out += [f for f in cur if f not in out]
    return out[:BALL_MAX_MOUNTED]


def ball_legacy_available_to_mounted(mounted, available) -> list[str]:
    """兼容旧 ball_available 开关语义：允许集合转换为已挂载列表（现有顺序保留，新增项按 FUNC_ORDER 追加）。"""
    cur = normalize_ball_mounted(mounted)
    allowed = []
    if isinstance(available, (list, tuple)):
        for f in FUNC_ORDER:
            if f in available:
                allowed.append(f)
    out = [f for f in cur if f in allowed]
    for f in allowed:
        if f not in out and len(out) < BALL_MAX_MOUNTED:
            out.append(f)
    return out


# ====================================================================
# T01 配置校验与迁移
# ====================================================================

def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _clean_exe_name(name: str) -> str:
    """规范化 apps.restore_hotkey 的可执行文件名键：保留点号（如 my.app.exe），仅做小写与安全过滤。"""
    name = str(name or "").strip().lower()
    if not name or name in (".", "..") or len(name) > 120:
        return ""
    if any(ch in name for ch in ("/", "\\", "\x00")) or any(ord(ch) < 32 for ch in name):
        return ""
    return name


def _collect_nested_hotkeys(node, prefix: str, out: dict, warnings: list) -> None:
    """把旧嵌套结构 {"weixin": {"exe": "Ctrl+Alt+W"}} 还原为扁平可执行文件名键。

    旧预设/预设导入曾把含点号的键（如 weixin.exe、my.app.exe）按点号拆成多层嵌套，
    这里递归拼接外层键并补回 .exe，整体作为一个可执行文件名，不做进一步拆分。
    """
    if not isinstance(node, dict):
        return
    for raw_name, value in node.items():
        name = str(raw_name or "").strip()
        if not name:
            warnings.append("apps.restore_hotkey：忽略空的键名")
            continue
        full = f"{prefix}.{name}" if prefix else name
        if isinstance(value, dict):
            exe_val = value.get("exe")
            if isinstance(exe_val, str):
                exe = full if full.lower().endswith(".exe") else full + ".exe"
                key = _clean_exe_name(exe)
                hv = exe_val.strip()
                if key and hv:
                    out[key] = hv
                else:
                    warnings.append(f"apps.restore_hotkey.{full}：嵌套热键项无效，已忽略")
            else:
                _collect_nested_hotkeys(value, full, out, warnings)
        else:
            warnings.append(f"apps.restore_hotkey.{full}：嵌套热键项结构无效，已忽略")


def normalize_restore_hotkeys(raw, defaults: dict | None = None) -> tuple[dict, list[str], bool]:
    """把 apps.restore_hotkey 统一为扁平 {可执行文件名: 热键}。

    - 扁平结构：可执行文件名（可含点号）整体作为键，不做拆分；
    - 仅嵌套结构：还原为扁平键（如 weixin -> weixin.exe）；
    - 两种结构同时存在且取值相同：保留该值；取值冲突：**扁平结构优先**（重构前运行态只读取扁平键）；
    - 默认热键只补齐用户未提供的可执行名；未知扩展项/自定义热键保留。
    返回 (规范扁平字典, 警告列表, 是否有变化)。raw 为 None 表示配置未提供该段。
    """
    defaults = DEFAULTS["apps"]["restore_hotkey"] if defaults is None else defaults
    default_map: dict = {}
    for k, v in (defaults or {}).items():
        key = _clean_exe_name(k)
        if key and isinstance(v, str) and v.strip():
            default_map[key] = v.strip()
    warnings: list[str] = []
    if raw is None:
        return copy.deepcopy(default_map), warnings, False
    if not isinstance(raw, dict):
        warnings.append("apps.restore_hotkey 类型无效，已恢复默认热键")
        return copy.deepcopy(default_map), warnings, True
    flat: dict = {}
    nested: dict = {}
    for raw_name, value in raw.items():
        name = str(raw_name or "").strip()
        if not name:
            warnings.append("apps.restore_hotkey：忽略空的键名")
            continue
        if isinstance(value, str):
            key = _clean_exe_name(name)
            hv = value.strip()
            if not key:
                warnings.append(f"apps.restore_hotkey：可执行文件名无效（{name[:40]}），已忽略")
            elif not hv:
                warnings.append(f"apps.restore_hotkey.{name}：热键为空，已忽略")
            else:
                flat[key] = hv
        elif isinstance(value, dict):
            sub: dict = {}
            _collect_nested_hotkeys({name: value}, "", sub, warnings)
            nested.update(sub)
        else:
            warnings.append(f"apps.restore_hotkey.{name}：热键值应为字符串或 exe 对象，已忽略")
    canonical = copy.deepcopy(default_map)
    conflicts = []
    for key, hv in nested.items():
        if key in flat:
            if flat[key] != hv:
                conflicts.append((key, flat[key], hv))
            continue
        canonical[key] = hv
    for key, hv in flat.items():
        canonical[key] = hv
    for key, fval, nval in conflicts:
        warnings.append(f"apps.restore_hotkey.{key}：扁平与嵌套结构取值冲突"
                        f"（扁平 {fval} / 嵌套 {nval}），保留扁平值 {fval}")
    changed = raw != canonical
    return canonical, warnings, changed


def _coerce_list(path: str, value, default):
    """宽松校验列表类配置；返回 (规范化值, 修复说明或空串)。有效空数组保持为空。"""
    if not isinstance(value, list):
        return copy.deepcopy(default), "应为数组，已回退默认值"
    if len(value) > MAX_LIST:
        return copy.deepcopy(default), "数组元素过多，已回退默认值"
    if path == "island.ball_mounted":
        out = normalize_ball_mounted(value)
        return (out, "已过滤重复/未知/超出上限的挂载功能") if out != value else (out, "")
    if path == "island.ball_available":
        out: list = []
        for x in value:
            if isinstance(x, str) and x in BALL_ALLOWED and x not in out:
                out.append(x)
        return (out, "已过滤重复/未知的兼容挂载字段") if out != value else (out, "")
    if path == "island.weather_items":
        out = []
        for x in value:
            if isinstance(x, str) and x in WEATHER_ITEMS_ALLOWED and x not in out:
                out.append(x)
        return (out, "已过滤重复/未知的天气显示项") if out != value else (out, "")
    if path == "island.hidden_pages":
        out = []
        for x in value:
            if isinstance(x, str) and x and x != "home" and x not in out:
                out.append(x)
        return (out, "已移除 home 与无效页面") if out != value else (out, "")
    if path == "island.page_order":
        out = []
        for x in value:
            if isinstance(x, str) and x and x not in out:
                out.append(x)
        return (out, "已过滤无效页面排序项") if out != value else (out, "")
    if path == "stocks.watchlist":
        if not all(isinstance(x, str) and x for x in value):
            return copy.deepcopy(default), "自选代码应为非空字符串数组，已回退默认值"
        return value, ""
    if path == "media.priority":
        if not all(isinstance(x, str) and 0 < len(x) <= 64 for x in value):
            return copy.deepcopy(default), "应为进程名字符串数组，已回退默认值"
        return value, ""
    if path in ("weather.cities", "launcher", "mail.imap"):
        if not all(isinstance(x, dict) for x in value):
            return copy.deepcopy(default), "数组元素应为对象，已回退默认值"
        return value, ""
    if default and all(isinstance(x, str) for x in default):
        if not all(isinstance(x, str) for x in value):
            return copy.deepcopy(default), "应为字符串数组，已回退默认值"
    if default and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in default):
        if not all(_is_number(x) for x in value):
            return copy.deepcopy(default), "应为数字数组，已回退默认值"
    return value, ""


def _validate_schema(data: dict, schema: dict, prefix: str = "") -> tuple[dict, list[str]]:
    """按 DEFAULTS 结构逐键宽松校验；无效已知值回退默认，未知扩展字段原样保留。"""
    repairs: list[str] = []
    for key, default in schema.items():
        path = f"{prefix}{key}"
        if key == "config_meta" and not prefix:
            continue
        if prefix == "apps." and key == "restore_hotkey":
            if not isinstance(data.get(key), dict):
                data[key] = copy.deepcopy(default)
                repairs.append(f"{path}: 应为扁平热键对象，已回退默认值")
            continue
        cur = data.get(key)
        if isinstance(default, dict) and default:
            if not isinstance(cur, dict):
                data[key] = copy.deepcopy(default)
                repairs.append(f"{path}: 应为对象，已回退默认值")
            else:
                data[key], sub = _validate_schema(cur, default, path + ".")
                repairs.extend(sub)
            continue
        if isinstance(default, dict):  # 空字典叶子（如 stocks.alerts / layout）
            if not isinstance(cur, dict):
                data[key] = copy.deepcopy(default)
                repairs.append(f"{path}: 应为对象，已回退默认值")
            continue
        if isinstance(default, bool):
            if not isinstance(cur, bool):
                data[key] = default
                repairs.append(f"{path}: 应为布尔值，已回退默认值")
            continue
        if isinstance(default, (int, float)) and not isinstance(default, bool):
            if not _is_number(cur):
                data[key] = default
                repairs.append(f"{path}: 应为数字，已回退默认值")
                continue
            rng = RANGES.get(path)
            if rng is not None and not (rng[0] <= float(cur) <= rng[1]):
                data[key] = default
                repairs.append(f"{path}: 取值超出允许范围 [{rng[0]}, {rng[1]}]，已回退默认值")
                continue
            if isinstance(default, int):
                if isinstance(cur, float) and not cur.is_integer():
                    data[key] = default
                    repairs.append(f"{path}: 应为整数，已回退默认值")
                    continue
                data[key] = int(cur)
            else:
                data[key] = float(cur)
            continue
        if isinstance(default, str):
            if not isinstance(cur, str):
                data[key] = default
                repairs.append(f"{path}: 应为字符串，已回退默认值")
                continue
            if len(cur) > MAX_STR or any(ord(ch) < 32 and ch not in "\n\t" for ch in cur):
                data[key] = default
                repairs.append(f"{path}: 字符串无效，已回退默认值")
                continue
            allowed = ENUMS.get(path)
            if allowed is not None and cur not in allowed:
                data[key] = default
                repairs.append(f"{path}: 取值 {cur!r} 不在允许列表，已回退默认值")
                continue
            if path.startswith("hotkeys.") and not cur.strip():
                data[key] = default
                repairs.append(f"{path}: 快捷键不能为空，已回退默认值")
                continue
            continue
        if isinstance(default, list):
            data[key], note = _coerce_list(path, cur, default)
            if note:
                repairs.append(f"{path}: {note}")
            continue
        if default is None:
            if path in ("weather.lat", "weather.lon"):
                if cur is None:
                    continue
                lo, hi = (-90, 90) if path.endswith("lat") else (-180, 180)
                if not _is_number(cur) or not (lo <= float(cur) <= hi):
                    data[key] = None
                    repairs.append(f"{path}: 应为合法经纬度或 null，已回退 null")
                else:
                    data[key] = float(cur)
                continue
            if path == "settings.win_pos":
                if cur is None:
                    continue
                ok = isinstance(cur, (list, tuple)) and len(cur) == 2 and all(_is_number(x) for x in cur)
                if not ok:
                    data[key] = None
                    repairs.append(f"{path}: 应为 [x, y] 或 null，已回退 null")
                else:
                    data[key] = [int(cur[0]), int(cur[1])]
                continue
            # 其他 None 默认值：保留当前 JSON 值
    return data, repairs


def validate_and_migrate(user_data, source: str = "load", prev_meta: dict | None = None) -> tuple[dict, dict]:
    """宽松校验 + 迁移，返回 (候选配置, 报告)。

    source:
    - "load"：普通启动 / 重载读取 config.json（宽松校验，永不因个别非法值拒绝整份配置）
    - "fresh"：配置文件不存在，首次初始化
    - "preset"：预设导入后的候选配置（严格校验已在 preset.validate_preset 完成，这里做迁移/规范化）
    """
    report = {"source": source, "old_schema": 0, "new_schema": CONFIG_SCHEMA_VERSION,
              "migrations": [], "repairs": [], "warnings": [], "need_persist": False,
              "hotkeys_changed": False, "error": "", "backup": "", "onboarding_origin": "state"}
    if not isinstance(user_data, dict):
        report["warnings"].append("配置根节点不是 JSON 对象，已使用默认配置")
        user_data = {}
    # T08_ONBOARDING_STATE: 在补默认值之前区分原始字段缺失 / 真正全新配置 / 已有使用记录
    raw_ob = user_data.get("onboarding") if isinstance(user_data.get("onboarding"), dict) else None
    ob_keys = ("completed", "skipped", "version", "completed_at", "legacy_record")
    if source == "fresh":
        ob_origin = "fresh"
    elif source == "preset":
        ob_origin = "state"
    elif not user_data:
        ob_origin = "fresh"
    elif raw_ob is not None and any(k in raw_ob for k in ob_keys):
        ob_origin = "state"
    else:
        ob_origin = "legacy"
    report["onboarding_origin"] = ob_origin
    raw_meta = user_data.get("config_meta") if isinstance(user_data.get("config_meta"), dict) else {}
    try:
        old_schema = int(raw_meta.get("schema_version", 0) or 0)
    except (TypeError, ValueError):
        old_schema = 0
    if old_schema < 0:
        old_schema = 0
    report["old_schema"] = old_schema

    # 1) 热键：从用户原始数据（合并默认值之前）规范化，区分“用户未提供”与“默认值”
    raw_apps = user_data.get("apps") if isinstance(user_data.get("apps"), dict) else {}
    raw_hk = raw_apps.get("restore_hotkey") if "restore_hotkey" in raw_apps else None
    canonical_hk, hk_warnings, hk_changed = normalize_restore_hotkeys(
        raw_hk, DEFAULTS["apps"]["restore_hotkey"])
    report["warnings"].extend(hk_warnings)
    report["hotkeys_changed"] = bool(hk_changed)
    if hk_changed and raw_hk is not None:
        report["migrations"].append("hotkeys_flat_v1")

    merged = _merge(DEFAULTS, user_data)

    # 1.2) T08_ONBOARDING_STATE: 旧版已有使用记录但缺少 onboarding 字段 → 标记 legacy_record（不伪造完成版本/时间）
    # 该标记仅在内存生效，不单独触发升级写盘；用户之后任意保存设置时随配置一起写入（再次加载仍判定为 legacy）。
    merged_ob = merged.get("onboarding")
    if isinstance(merged_ob, dict):
        if ob_origin == "legacy":
            merged_ob["legacy_record"] = True
        elif ob_origin == "fresh":
            merged_ob["legacy_record"] = False
        else:
            merged_ob["legacy_record"] = bool(merged_ob.get("legacy_record", False))

    # 1.5) 灵动球挂载兼容（T01_BALL_COMPAT + T05_BALL_SINGLE_SOURCE）：区分“缺失列表”与“显式空数组”
    # - A 缺失 ball_mounted 但 ball_available 有效：按 FUNC_ORDER 从 ball_available 恢复挂载（不得把缺失当显式空）；
    # - B ball_mounted 显式为 []：保持为空（不因 available 有值而自动补齐），镜像字段同步为空；
    # - C 缺失/显式空 ball_available 而 ball_mounted 有效：按 mounted 生成兼容镜像；
    # - D 两集合同时存在且不一致：以有效 ball_mounted 为准，镜像字段同步为规范镜像；
    # - E 两者均为空：不修改、不重复写盘；重复项保留首次、未注册功能丢弃（_validate_schema 处理）。
    raw_island = user_data.get("island") if isinstance(user_data.get("island"), dict) else None
    has_mounted = bool(raw_island is not None and "ball_mounted" in raw_island
                       and raw_island.get("ball_mounted") is not None)
    has_available = bool(raw_island is not None and "ball_available" in raw_island
                         and raw_island.get("ball_available") is not None)
    if raw_island is not None and isinstance(merged.get("island"), dict):
        raw_avail = raw_island.get("ball_available")
        if not has_mounted and has_available:
            avail_valid = [f for f in FUNC_ORDER if f in raw_avail] if isinstance(raw_avail, list) else []
            merged["island"]["ball_mounted"] = avail_valid[:BALL_MAX_MOUNTED]
            report["migrations"].append("ball_mounted_recovered_v1")

    if not isinstance(merged.get("apps"), dict):
        merged["apps"] = copy.deepcopy(DEFAULTS["apps"])
        report["migrations"].append("apps_section_repair_v1")
    merged["apps"]["restore_hotkey"] = copy.deepcopy(canonical_hk)

    # 2) config_meta（内部；预设导入时保留本机 meta）
    meta = copy.deepcopy(DEFAULTS["config_meta"])
    meta_base = raw_meta
    if source == "preset" and isinstance(prev_meta, dict):
        meta_base = prev_meta
    if isinstance(meta_base, dict):
        for k, v in meta_base.items():
            meta[k] = copy.deepcopy(v)
    meta["dev_enabled_by_user"] = meta.get("dev_enabled_by_user") is True
    merged["config_meta"] = meta

    # 3) 旧「极简细边」开关 → 第三种灵动岛样式（保留旧迁移）
    island = merged.get("island")
    if isinstance(island, dict) and island.get("edge_strip"):
        island["style"] = "strip"
        island["edge_strip"] = False
        report["migrations"].append("style_strip_v1")

    # 4) 开发者模式一次性迁移 / 预设导入保护
    dev_sec = merged.get("dev") if isinstance(merged.get("dev"), dict) else None
    if dev_sec is not None:
        if source == "preset":
            if dev_sec.get("enabled") is True and not meta["dev_enabled_by_user"]:
                dev_sec["enabled"] = False
                report["migrations"].append("preset_dev_default_off_v1")
                report["warnings"].append(
                    "预设中的 dev.enabled=true 按正式版默认关闭；需要时可在 系统 → 高级 → 开发者模式 重新开启")
        elif source in ("load", "fresh") and old_schema < CONFIG_SCHEMA_VERSION:
            if dev_sec.get("enabled") is True and not meta["dev_enabled_by_user"]:
                dev_sec["enabled"] = False
                report["migrations"].append("dev_default_off_v1")

    # 5) 逐键宽松校验（类型/范围/枚举/列表；未知扩展字段保留）
    merged, repairs = _validate_schema(merged, DEFAULTS)
    report["repairs"].extend(repairs)

    # 5.5) T05_BALL_MIRROR: 校验后统一镜像一致性
    # - B: 显式空 mounted + 非空 available → available 同步为空；
    # - C: 非空 mounted + 缺失/显式空 available → 生成规范镜像（缺失时记录 recovered 标记）；
    # - D: 两字段集合/顺序不一致 → 以 mounted 为准同步镜像；
    # - E: 两者均空 → 不修改、不产生迁移标记/写盘。
    island_now = merged.get("island")
    if isinstance(island_now, dict):
        mounted_final = normalize_ball_mounted(island_now.get("ball_mounted"))
        mirror_final = ball_mounted_mirror(mounted_final)
        cur_avail = island_now.get("ball_available")
        if not isinstance(cur_avail, list) or cur_avail != mirror_final:
            island_now["ball_available"] = mirror_final
            if has_mounted and not has_available:
                report["migrations"].append("ball_available_recovered_v1")
            else:
                report["migrations"].append("ball_available_synced_v1")

    # 6) 最终 meta
    merged["config_meta"]["schema_version"] = CONFIG_SCHEMA_VERSION
    merged["config_meta"]["dev_enabled_by_user"] = bool(meta["dev_enabled_by_user"])
    report["need_persist"] = bool(
        old_schema < CONFIG_SCHEMA_VERSION or report["migrations"] or report["repairs"])
    return merged, report


class Config(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self._lock = threading.RLock()
        self.load_error = ""
        self.load_error_kind = ""   # T07R2_CORRUPT_GUARD: corrupt / read_error / migrate_write / create_default / ""
        self.last_backup = ""
        self.last_migration: dict = {}
        self.data: dict = copy.deepcopy(DEFAULTS)
        # T03_PREVIEW_LAYER: 预览值只在内存生效，保存时写回持久化快照，避免被其他保存操作误写盘
        self._previews: dict[str, tuple[bool, object]] = {}
        # T07R2_CORRUPT_GUARD: 读取异常保护状态（仅“原文件存在但无法读取/解析”时进入；重载失败/迁移写入失败不进入）
        self.corrupt_protected = False
        self.corrupt_backup = ""
        self.corrupt_backup_ok = False
        self.on_write_blocked = None          # callable(op: dict) —— 用户主动修改被暂存时通知界面弹确认
        self._corrupt_raw = b""
        self._protected_snapshot: dict | None = None
        self._auto_depth = 0
        self._force_write = False
        self.load()

    # ---------- T07R2_CORRUPT_GUARD: 保护状态 / 自动写入 / 确认与取消 ----------
    def is_write_protected(self) -> bool:
        return bool(self.corrupt_protected and not self._force_write)

    @contextlib.contextmanager
    def auto_write(self):
        """后台自动写入（启动初始化/窗口位置/页面状态/定时保存等）：保护状态下仅更新内存、不写盘、不弹确认。"""
        self._auto_depth += 1
        try:
            yield
        finally:
            self._auto_depth = max(0, self._auto_depth - 1)

    def _capture_protected_snapshot(self):
        with self._lock:
            if self._protected_snapshot is None:
                # 使用持久化快照（排除滑块拖动等未提交预览值），取消时恢复到真正已保存的状态
                self._protected_snapshot = self._persisted_snapshot()

    def _notify_write_blocked(self, op: dict | None = None):
        cb = self.on_write_blocked
        if callable(cb):
            try:
                cb(dict(op or {"op": "set"}))
            except Exception:  # noqa: BLE001
                pass

    def verify_or_repair_corrupt_backup(self) -> bool:
        """校验损坏原文件的独立备份可读取且内容一致；不存在/不一致时尝试重建。"""
        with self._lock:
            raw = self._corrupt_raw
            if not raw:
                self.corrupt_backup_ok = False
                return False
            if self._readable_backup(self.corrupt_backup, raw):
                self.corrupt_backup_ok = True
                return True
            bpath = self._backup_corrupt(raw)
            ok = self._readable_backup(bpath, raw) if bpath else False
            self.corrupt_backup = bpath if ok else ""
            self.corrupt_backup_ok = ok
            return ok

    def confirm_new_config(self) -> tuple[bool, str]:
        """用户确认“创建新配置”：先验证/补建备份，再原子写入当前内存配置并解除保护。失败保留原文件。"""
        with self._lock:
            if not self.corrupt_protected:
                return True, ""
            raw = self._corrupt_raw
            if raw:
                if not self.verify_or_repair_corrupt_backup():
                    return False, "未能保留原配置文件备份，已取消写入并保留原文件"
            elif self.load_error_kind != "corrupt":
                # 读取失败（权限/IO）且无法取得原内容：不覆盖未知原文件
                return False, "原配置文件无法读取且无法备份，已取消写入并保留原文件"
            data = self._persisted_snapshot()
            try:
                self._write_json_atomic(data)
            except Exception as e:  # noqa: BLE001
                return False, f"新配置写入失败，已保留原文件：{e}"
            backup_ok = bool(self.corrupt_backup_ok)
            backup_path = self.corrupt_backup
            self.corrupt_protected = False
            self._corrupt_raw = b""
            self._protected_snapshot = None
            self.load_error = ""
            self.load_error_kind = ""
            # 保留本次已校验的备份路径供界面提示使用；corrupt_backup_ok 复位
            self.corrupt_backup = backup_path if backup_ok else ""
            self.corrupt_backup_ok = False
            if backup_ok and backup_path:
                self.last_backup = backup_path
            self.last_migration = {}
            return True, ""

    def cancel_protected_changes(self):
        """用户取消创建新配置：恢复保护期间暂存的内存修改与预览，原文件保持不变，保护继续生效。"""
        with self._lock:
            if self._protected_snapshot is not None:
                self.data = self._protected_snapshot
                self._protected_snapshot = None
            self._previews.clear()

    def _clear_corrupt_state(self):
        self.corrupt_protected = False
        self.corrupt_backup = ""
        self.corrupt_backup_ok = False
        self._corrupt_raw = b""
        self._protected_snapshot = None

    @staticmethod
    def _readable_backup(path: str, raw: bytes) -> bool:
        if not path or not raw:
            return False
        try:
            p = Path(path)
            return p.is_file() and p.read_bytes() == raw
        except OSError:
            return False

    # ---------- 备份 / 原子写入 ----------
    def _backup_dir(self) -> Path:
        return Path(DATA_DIR) / "config_backups"

    def _write_backup(self, prefix: str, raw: bytes) -> Path:
        d = self._backup_dir()
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        p = d / f"{prefix}_{stamp}.json"
        idx = 1
        while p.exists():
            p = d / f"{prefix}_{stamp}_{idx}.json"
            idx += 1
        tmp = p.with_suffix(p.suffix + ".tmp")
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, p)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return p

    def _backup_corrupt(self, raw: bytes) -> str:
        """损坏配置另存独立备份（相同内容不重复写），写后回读校验；失败返回空串。"""
        if not raw:
            return ""
        try:
            d = self._backup_dir()
            if d.is_dir():
                for p in sorted(d.glob("config_corrupt_*.json"), reverse=True)[:5]:
                    try:
                        if p.read_bytes() == raw:
                            return str(p)
                    except OSError:
                        pass
            out = str(self._write_backup("config_corrupt", raw))
            return out if self._readable_backup(out, raw) else ""
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _serialize(data: dict) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2)

    def _write_json_atomic(self, data: dict) -> None:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        try:
            tmp.write_text(self._serialize(data), encoding="utf-8")
            os.replace(tmp, CONFIG_PATH)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    # ---------- 加载 / 保存 ----------
    def load(self) -> bool:
        """读取并校验/迁移配置。返回是否成功；失败时保留上次有效内存配置与原文件，原因见 load_error。

        T07R2_CORRUPT_GUARD: 仅当“原文件存在但无法读取/解析”时进入保护状态（corrupt_protected）；
        重载失败、迁移写入失败、创建默认配置失败只记录 load_error 与 load_error_kind，不进入永久保护。
        """
        self.load_error = ""
        self.load_error_kind = ""
        self.last_backup = ""
        path = Path(CONFIG_PATH)
        if not path.exists():
            candidate, report = validate_and_migrate({}, source="fresh")
            self.last_migration = report
            self.data = candidate
            self._previews.clear()
            try:
                self.save()
            except Exception as e:  # noqa: BLE001
                msg = f"创建默认配置失败：{e}"
                self.load_error = msg
                self.load_error_kind = "create_default"
                report["error"] = msg
                self._clear_corrupt_state()
                return False
            self._clear_corrupt_state()
            return True
        raw = b""
        read_err = None
        parse_err = None
        try:
            raw = path.read_bytes()
        except Exception as e:  # noqa: BLE001
            read_err = e
        if read_err is None:
            try:
                user = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(user, dict):
                    raise ValueError("配置根节点不是 JSON 对象")
            except Exception as e:  # noqa: BLE001
                parse_err = e
        if read_err is not None or parse_err is not None:
            e = read_err if read_err is not None else parse_err
            kind = "read_error" if read_err is not None else "corrupt"
            bpath = self._backup_corrupt(raw)
            backup_ok = bool(bpath) and self._readable_backup(bpath, raw)
            msg = f"配置读取失败：{e}"
            if backup_ok:
                msg += f"（原文件已备份到 {bpath}）"
            elif raw:
                msg += "（原文件备份失败）"
            self.load_error = msg
            self.load_error_kind = kind
            self.corrupt_protected = True
            self.corrupt_backup = bpath if backup_ok else ""
            self.corrupt_backup_ok = backup_ok
            self._corrupt_raw = raw
            self._protected_snapshot = None
            self.last_migration = {"source": "load", "error": msg, "backup": self.corrupt_backup, "kind": kind,
                                   "onboarding_origin": "error"}
            # 不覆盖内存中的上次有效配置；损坏原文件保留在原位（备份另存）
            return False
        candidate, report = validate_and_migrate(user, source="load")
        self.last_migration = report
        if report.get("need_persist"):
            try:
                backup_path = self._write_backup("config_before_migration", raw)
                report["backup"] = str(backup_path)
                self.last_backup = str(backup_path)
                self._write_json_atomic(candidate)
            except Exception as e:  # noqa: BLE001
                msg = f"配置迁移写入失败：{e}；已保留原配置"
                self.load_error = msg
                self.load_error_kind = "migrate_write"
                report["error"] = msg
                # 原文件可读且有效，不进入损坏保护（避免仅凭 load_error 永久锁定）
                self._clear_corrupt_state()
                return False
        self.data = candidate
        self._previews.clear()
        self._clear_corrupt_state()   # 原配置已修复并成功加载：自动解除保护
        return True

    # ---------- T03_PREVIEW_LAYER: 预览层 ----------
    @staticmethod
    def _put_into(root: dict, parts: list[str], value) -> None:
        cur = root
        for part in parts[:-1]:
            if not isinstance(cur.get(part), dict):
                cur[part] = {}
            cur = cur[part]
        cur[parts[-1]] = value

    @staticmethod
    def _del_from(root: dict, parts: list[str]) -> None:
        stack = []
        cur = root
        for part in parts[:-1]:
            if not isinstance(cur, dict) or part not in cur:
                return
            stack.append((cur, part))
            cur = cur[part]
        if isinstance(cur, dict):
            cur.pop(parts[-1], None)
        for parent, key in reversed(stack):
            child = parent.get(key)
            if isinstance(child, dict) and not child:
                parent.pop(key, None)
            else:
                break

    def _get_path(self, key: str):
        cur = self.data
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return False, None
            cur = cur[part]
        return True, copy.deepcopy(cur)

    def preview_keys(self) -> list[str]:
        with self._lock:
            return list(self._previews.keys())

    def has_previews(self) -> bool:
        with self._lock:
            return bool(self._previews)

    def set_preview(self, key: str, value):
        """写入内存预览值（不写盘）；首次预览时记录持久化原值，供 clear_preview / save 还原。"""
        key = str(key)
        with self._lock:
            if key not in self._previews:
                exists, old = self._get_path(key)
                self._previews[key] = (exists, old)
            self._put_into(self.data, key.split("."), copy.deepcopy(value))

    def clear_preview(self, key: str | None = None):
        """撤销指定 key（或全部）预览，内存恢复为持久化原值。"""
        with self._lock:
            keys = list(self._previews) if key is None else ([key] if key in self._previews else [])
            for k in keys:
                exists, old = self._previews.pop(k)
                if exists:
                    self._put_into(self.data, k.split("."), copy.deepcopy(old))
                else:
                    self._del_from(self.data, k.split("."))

    def _persisted_snapshot(self) -> dict:
        snap = copy.deepcopy(self.data)
        for k, (exists, old) in self._previews.items():
            if exists:
                self._put_into(snap, k.split("."), copy.deepcopy(old))
            else:
                self._del_from(snap, k.split("."))
        return snap

    def save(self):
        with self._lock:
            if self.corrupt_protected and not self._force_write:
                return   # T07R2_CORRUPT_GUARD: 保护状态下禁止后台/退出等任何写盘覆盖损坏原文件
            text = self._serialize(self._persisted_snapshot())
        tmp = CONFIG_PATH.with_suffix(".tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, CONFIG_PATH)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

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
            protected = bool(save) and self.is_write_protected() and self._auto_depth <= 0
            if protected:
                self._capture_protected_snapshot()
            parts = key.split(".")
            section = parts[0]
            had_section = section in self.data
            old_section = copy.deepcopy(self.data.get(section)) if had_section else None
            prev_record = None
            if save and key in self._previews:
                prev_record = self._previews.pop(key)
            cur = self.data
            for part in parts[:-1]:
                if not isinstance(cur.get(part), dict):
                    cur[part] = {}
                cur = cur[part]
            cur[parts[-1]] = value
            if save:
                if protected:
                    # T07R2_CORRUPT_GUARD: 用户主动修改先暂存内存并请求确认，不写盘
                    self._notify_write_blocked({"op": "set", "key": key})
                    return
                try:
                    self.save()
                except Exception:
                    if had_section:
                        self.data[section] = old_section
                    else:
                        self.data.pop(section, None)
                    if prev_record is not None:
                        self._previews[key] = prev_record
                    raise

    def set_many(self, values: dict, save: bool = True):
        """T05_BALL_SINGLE_SOURCE: 原子批量写入多个点号配置；写盘失败时恢复内存配置与预览记录。"""
        if not values:
            return False
        with self._lock:
            protected = bool(save) and self.is_write_protected() and self._auto_depth <= 0
            if protected:
                self._capture_protected_snapshot()
            old_data = copy.deepcopy(self.data)
            old_previews = dict(self._previews)
            if save:
                for key in values:
                    self._previews.pop(str(key), None)
            for key, value in values.items():
                self._put_into(self.data, str(key).split("."), copy.deepcopy(value))
            if save:
                if protected:
                    self._notify_write_blocked({"op": "set_many", "keys": [str(k) for k in values]})
                    return True
                try:
                    self.save()
                except Exception:
                    self.data = old_data
                    self._previews = old_previews
                    raise
            return True

    def set_dev_enabled(self, on: bool):
        """T01_DEV_RECORD: 记录用户主动开启/关闭开发者模式，供旧配置迁移与预设导入判断。"""
        on = bool(on)
        with self._lock:
            protected = self.is_write_protected() and self._auto_depth <= 0
            if protected:
                self._capture_protected_snapshot()
            old = copy.deepcopy(self.data)
            dev = self.data.setdefault("dev", {})
            if not isinstance(dev, dict):
                dev = {}
                self.data["dev"] = dev
            meta = self.data.setdefault("config_meta", {})
            if not isinstance(meta, dict):
                meta = {}
                self.data["config_meta"] = meta
            dev["enabled"] = on
            meta["dev_enabled_by_user"] = on
            meta["schema_version"] = CONFIG_SCHEMA_VERSION
            if protected:
                self._notify_write_blocked({"op": "set_dev_enabled", "value": on})
                return
            try:
                self.save()
            except Exception:
                self.data = old
                raise

    def onboarding_state(self) -> str:
        """T08_ONBOARDING_STATE: error / skipped / completed / legacy / pending。"""
        # 仅真正的配置读取/迁移异常算 error；运行态应用失败等普通重载失败不锁定引导判断
        if self.corrupt_protected or self.load_error_kind in ("corrupt", "read_error", "migrate_write", "create_default"):
            return "error"
        ob = self.get("onboarding")
        ob = ob if isinstance(ob, dict) else {}
        if ob.get("skipped") is True:
            return "skipped"
        if ob.get("completed") is True:
            return "completed"
        if ob.get("legacy_record") is True:
            return "legacy"
        return "pending"

    def needs_onboarding(self) -> bool:
        """T08_ONBOARDING_RULES: 仅“首次使用引导确实未完成”的配置自动引导。

        不再因版本号变化强制重跑；已跳过/已完成/旧版已有使用记录/配置读取异常/迁移异常均不自动触发。
        """
        return self.onboarding_state() == "pending"

    def finish_onboarding(self, values: dict | None = None, skipped: bool = False):
        """ONBOARDING: 写入引导选择与完成/跳过状态；写盘失败回滚内存并抛出，避免误报成功。"""
        with self._lock:
            protected = self.is_write_protected() and self._auto_depth <= 0
            if protected and self._protected_snapshot is None:
                self._capture_protected_snapshot()
            old_data = copy.deepcopy(self.data)
            old_previews = dict(self._previews)
            try:
                if values:
                    for key, value in values.items():
                        self.set(key, value, save=False)
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                self.set("onboarding.completed", True, save=False)
                self.set("onboarding.skipped", bool(skipped), save=False)
                self.set("onboarding.version", VERSION, save=False)
                self.set("onboarding.completed_at", ts, save=False)
                if protected:
                    self._notify_write_blocked({"op": "finish_onboarding", "skipped": bool(skipped)})
                    return
                self.save()
            except Exception:
                self.data = old_data
                self._previews = old_previews
                raise

    def reset_defaults(self):
        """SETTING_RESET: 写前备份 → 恢复全部默认设置 → 失败恢复原配置；不删除 data/ 与用户数据目录。"""
        with self._lock:
            if self.is_write_protected():
                raise ConfigWriteBlocked("配置文件读取异常，请先确认创建新配置")
            old = copy.deepcopy(self.data)
        if CONFIG_PATH.exists():
            try:
                self.last_backup = str(self._write_backup("config_before_reset", CONFIG_PATH.read_bytes()))
            except Exception as e:  # noqa: BLE001
                raise OSError(f"备份当前配置失败：{e}") from e
        with self._lock:
            old_previews = dict(self._previews)
            self.data = copy.deepcopy(DEFAULTS)
            self._previews.clear()
            try:
                self.save()
            except Exception:
                self.data = old
                self._previews = old_previews
                raise
        self.changed.emit()

    def replace_data(self, data: dict, backup: bool = True, source: str = "preset"):
        """PRESET_IMPORT: 校验/迁移候选配置 →（可选）写前备份 → 原子替换；写入失败恢复内存旧配置并抛出异常。"""
        with self._lock:
            if self.is_write_protected():
                raise ConfigWriteBlocked("配置文件读取异常，请先确认创建新配置")
            prev = copy.deepcopy(self.data)
        prev_meta = prev.get("config_meta") if isinstance(prev, dict) and isinstance(prev.get("config_meta"), dict) else None
        candidate, report = validate_and_migrate(copy.deepcopy(data), source=source, prev_meta=prev_meta)
        self.last_migration = report
        if backup and CONFIG_PATH.exists():
            try:
                self.last_backup = str(self._write_backup("config_before_import", CONFIG_PATH.read_bytes()))
            except Exception as e:  # noqa: BLE001
                raise OSError(f"备份当前配置失败：{e}") from e
        with self._lock:
            old = copy.deepcopy(self.data)
            old_previews = dict(self._previews)
            self.data = candidate
            self._previews.clear()
            try:
                self.save()
            except Exception:
                self.data = old
                self._previews = old_previews
                raise
        self.changed.emit()


cfg = Config()


def station_drag_action() -> str:
    """STATION_DROP_ACTION: 归一化拖入中转站动作；仅 move 有效，非法/空/缺失字段安全回退 copy。"""
    val = cfg.get("station.drag_action", "copy")
    return "move" if str(val or "").strip().lower() == "move" else "copy"
