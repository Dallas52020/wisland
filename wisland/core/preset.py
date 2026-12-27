# -*- coding: utf-8 -*-
"""设置预设 JSON 导入 / 导出（PRESET_IMPORT_EXPORT）。

导出结构（稳定字段名）：
{
  "format": "whisland-settings-preset",
  "format_version": 1,
  "app_version": "1.9.2",
  "exported_at": "2026-12-26 18:00:00",
  "notes": "...",
  "device_independent": true,
  "excluded_device_fields": [...],
  "items": {
     "island.theme": {
        "name": "island.theme", "value": "black", "type": "string",
        "default": "auto", "category": "user", "description": "..."
     }, ...
  }
}

导入兼容：规范 items 结构；旧版平铺 settings 映射或直接点号键映射。
校验：类型、范围、枚举、列表结构、危险路径、格式版本；未知字段仅记录（preset_import.unknown）。
应用：缺失的导出项按默认值补齐；系统内部 / 设备专属路径保持当前值；导入前备份当前配置；写入失败回滚。
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import (BALL_ALLOWED, DATA_DIR, DEFAULTS, ENUMS, HOTKEY_PREFIX, RANGES, WEATHER_ITEMS_ALLOWED,
                      classify_setting, iter_leaf_settings)
from .version import VERSION

FORMAT = "whisland-settings-preset"
FORMAT_VERSION = 1
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_STR = 4096
MAX_LIST = 500
MAX_DEPTH = 6

KNOWN_LEAVES: dict = dict(iter_leaf_settings(DEFAULTS))

# 设备相关路径：不写入导出预设，导入时按当前设备校验 / 必要时跳过并提示重新选择
DEVICE_PATH_KEYS = {
    "media.playlist_dir",
    "brightness.twinkle",
    "clash.config_dir",
    "clash.app",
    "translate.live_app",
    "notify.open.qq",
    "notify.open.wechat",
    "notify.open.mail",
    "translate.import_from",
    "live.models_dir",
}
DEVICE_ONLY_KEYS = DEVICE_PATH_KEYS | {"launcher", "live.audio.device", "clash.proxy_port", "learn.ankiconnect_url"}

# T10_PRESET_SECURITY: 敏感凭据（绝不导出；导入时整项忽略、保留本机设置，且不写入 unknown）
SENSITIVE_KEYS = frozenset({"translate.api_key", "weather.api_key", "mail.imap"})
# 真实业务/个人数据（不导出；导入时忽略并保留本机数据）
BUSINESS_DATA_KEYS = frozenset({"weather.city", "weather.cities", "stocks.watchlist", "learn.deck", "learn.source"})
# 显式可共享字段白名单：仅以下静态叶子可导出/可导入；未来新增字段不会自动进入预设
PRESET_SHAREABLE_PATHS = frozenset({
    'clipboard.max', 'dev.enabled', 'dev.grid_on',
    'dev.grid_step', 'dev.pet_border', 'home.show_actions',
    'home.show_ask', 'home.show_launcher', 'home.show_media',
    'home.show_pet', 'hotkeys.clipboard', 'hotkeys.screenshot',
    'hotkeys.station', 'hotkeys.toggle', 'hotkeys.translate',
    'island.always_on_top', 'island.auto_cycle_s', 'island.ball_available',
    'island.ball_enabled', 'island.ball_loop', 'island.ball_mounted',
    'island.blur_fps', 'island.center_locked', 'island.clock_ampm',
    'island.clock_ball_style', 'island.clock_center', 'island.clock_seconds',
    'island.collapse_delay_ms', 'island.compact_view', 'island.corner_radius',
    'island.default_tab', 'island.exclude_from_capture', 'island.expand_mode',
    'island.expand_width', 'island.hide_fullscreen', 'island.hover_expand_ms',
    'island.passthrough', 'island.scale', 'island.style',
    'island.theme', 'island.weather_ball_item', 'island.weather_items',
    'learn.auto_sync', 'learn.player_title', 'learn.screenshot',
    'live.asr.context_prompt', 'live.asr.draft_interval_ms', 'live.asr.draft_mode',
    'live.asr.draft_threads', 'live.asr.final_engine', 'live.asr.final_threads',
    'live.asr.max_segment_s', 'live.asr.partial', 'live.audio.block_ms',
    'live.audio.source', 'live.translate.context_lines', 'live.translate.enabled',
    'live.translate.live', 'live.translate.live_min_interval_ms', 'live.translate.live_min_new_chars',
    'live.vad.max_segment_s', 'live.vad.min_silence_ms', 'live.vad.min_speech_ms',
    'live.vad.threshold', 'mail.interval_s', 'media.auto_show',
    'media.lyrics', 'media.netease_log', 'media.priority',
    'recorder.audio_source', 'settings.remember_pos', 'station.drag_action',
    'station.min_free_gb', 'station.warn_count', 'stocks.interval',
    'stocks.pct_alert', 'translate.base_url', 'translate.model',
    'ui.card_glass_boost', 'ui.card_glass_enabled', 'ui.card_glow_bottom',
    'ui.card_glow_top', 'ui.card_glow_width', 'ui.card_radius_large',
    'ui.card_radius_small', 'ui.card_rim_alpha', 'ui.card_rim_glow_width',
    'ui.card_scrim_fade', 'ui.card_scrim_top', 'ui.card_squircle_n',
    'ui.island_edge_width', 'weather.interval_min', 'weather.lang',
    'weather.units',
})
_SENSITIVE_SEG_RE = re.compile(
    r"(api[_-]?key|apikey|token|secret|password|passwd|pwd|authorization|auth[_-]?token|cookie|credential|private[_-]?key|access[_-]?key)",
    re.I,
)
_SECRET_VALUE_RE = re.compile(
    r"(^sk-[A-Za-z0-9_\-]{8,}|^gh[pousr]_[A-Za-z0-9]{10,}|^github_pat_[A-Za-z0-9_]{10,}|"
    r"^AIza[0-9A-Za-z_\-]{20,}|^xox[baprs]-[A-Za-z0-9\-]{8,}|^Bearer\s+\S{8,})"
)


def is_sensitive_path(path: str) -> bool:
    """T10: 是否为敏感凭据路径（显式集合或名称匹配密钥/令牌/密码等；动态热键路径除外）。"""
    p = str(path or "").strip()
    if not p:
        return False
    if p in SENSITIVE_KEYS:
        return True
    if p.startswith(HOTKEY_PREFIX):
        return False
    segs = [x for x in re.split(r"[.\/]+", p) if x]
    return any(_SENSITIVE_SEG_RE.search(x) for x in segs)


def _sanitize_unknown_value(value, depth: int = 0) -> tuple[object, bool]:
    """T10: 清理未知字段中的敏感内容（敏感键名/疑似密钥字符串）。返回 (清理后值, 是否移除过敏感内容)。"""
    if depth > MAX_DEPTH:
        return None, True
    if isinstance(value, dict):
        out = {}
        dropped = False
        for k, v in value.items():
            ks = str(k)
            if is_sensitive_path(ks) or _SENSITIVE_SEG_RE.search(ks):
                dropped = True
                continue
            sv, d = _sanitize_unknown_value(v, depth + 1)
            out[ks] = sv
            dropped = dropped or d
        return out, dropped
    if isinstance(value, list):
        out = []
        dropped = False
        for it in value[:MAX_LIST]:
            sv, d = _sanitize_unknown_value(it, depth + 1)
            out.append(sv)
            dropped = dropped or d
        return out, dropped
    if isinstance(value, str):
        if _SECRET_VALUE_RE.search(value.strip()):
            return "", True
        return value, False
    return value, False

DESCRIPTIONS = {
    "apps.restore_hotkey": "托盘「唤醒应用窗口」热键（可执行文件名 -> 快捷键）",
    "island.theme": "界面主题",
    "island.style": "灵动岛样式：吸附 / 悬浮 / 极简细边",
    "island.expand_mode": "展开方式：悬停 / 常驻 / 长关",
    "island.hover_expand_ms": "悬停展开延迟（毫秒）",
    "island.collapse_delay_ms": "离开后收起延迟（毫秒）",
    "island.hide_fullscreen": "前台全屏时隐藏灵动岛",
    "island.ball_enabled": "灵动球 / 功能挂载总开关",
    "island.ball_mounted": "已挂载为灵动球的功能",
    "island.clock_seconds": "灵动岛时钟显示秒",
    "island.clock_center": "灵动岛时钟居中",
    "island.clock_ampm": "12 小时制 AM/PM",
    "island.weather_items": "天气挂载可选显示项",
    "island.weather_ball_item": "天气灵动球内容（气温 / 风）",
    "island.auto_cycle_s": "收起态视图自动轮换间隔（秒）",
    "island.passthrough": "鼠标可穿透灵动岛",
    "island.always_on_top": "全局置顶",
    "island.expand_width": "展开宽度（px）",
    "island.corner_radius": "灵动岛圆角上限",
    "hotkeys.toggle": "展开 / 收起热键",
    "hotkeys.translate": "翻译剪贴板热键",
    "hotkeys.clipboard": "剪贴板热键",
    "hotkeys.station": "文件中转站热键",
    "hotkeys.screenshot": "截图热键",
    "home.show_media": "主页显示播放卡片",
    "home.show_actions": "主页显示快捷操作",
    "home.show_pet": "主页显示小形象",
    "home.show_launcher": "主页显示启动器",
    "home.show_ask": "主页显示问问小鲸",
    "media.auto_show": "播放时自动切到音乐视图",
    "media.lyrics": "收起态显示歌词",
    "media.netease_log": "读取网易云本地日志",
    "stocks.interval": "股票刷新间隔（秒）",
    "stocks.pct_alert": "涨跌幅提醒阈值（%）",
    "weather.city": "默认天气城市",
    "weather.interval_min": "天气刷新间隔（分钟）",
    "translate.api_key": "DeepSeek API Key（敏感，请勿公开分享预设）",
    "translate.base_url": "翻译接口地址",
    "translate.model": "翻译模型",
    "weather.api_key": "OpenWeather API Key（可选）",
    "clipboard.max": "剪贴板保留条数",
    "station.drag_action": "文件拖入中转站动作（复制 / 移动）",
    "station.warn_count": "中转站条目数量提醒阈值",
    "station.min_free_gb": "中转站最小剩余磁盘空间（GB）",
    "recorder.audio_source": "录音来源（麦克风 / 系统声音）",
    "dev.enabled": "开发者模式",
    "dev.grid_step": "网格间距（px）",
    "learn.deck": "Anki 牌组",
    "learn.auto_sync": "自动同步到 Anki",
}

STOCK_CODE_RE = re.compile(r"^(sh\d{6}|sz\d{6}|bj\d{6}|hk\d{5}|us[A-Za-z0-9.\-]{1,10})$", re.I)
PATH_LIKE_KEYS = {
    "live.models_dir", "media.playlist_dir", "clash.config_dir", "clash.app",
    "brightness.twinkle", "translate.live_app", "translate.import_from", *DEVICE_PATH_KEYS,
}
DANGEROUS_PATH_RE = re.compile(
    r"(^|[\\/])\.\.([\\/]|$)|^\\\\[?.]\\|^\\\\[^\\]|[\x00-\x1f]|"
    r"^[a-zA-Z]:\\(?:Windows|System32|SysWOW64|Program Files(?: \(x86\))?)(?:\\|$)", re.I)

CFG_ABSENT = object()


def _type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _hotkey_exe(path: str) -> str:
    """apps.restore_hotkey.<可执行文件名> 的路径解析：点号属于可执行文件名，不做拆分。"""
    return path[len(HOTKEY_PREFIX):] if path.startswith(HOTKEY_PREFIX) else ""


def _get_path(data: dict, path: str, default=CFG_ABSENT):
    if path.startswith(HOTKEY_PREFIX):
        apps = data.get("apps") if isinstance(data, dict) else None
        hk = apps.get("restore_hotkey") if isinstance(apps, dict) else None
        if not isinstance(hk, dict):
            return default
        exe = _hotkey_exe(path).strip().lower()
        return hk.get(exe, default)
    cur = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _set_path(data: dict, path: str, value) -> None:
    if path.startswith(HOTKEY_PREFIX):
        # T01_HOTKEY_PATH: 可执行文件名可含点号（如 my.app.exe），整体作为 apps.restore_hotkey 的扁平键写入
        exe = _hotkey_exe(path).strip().lower()
        apps = data.get("apps")
        if not isinstance(apps, dict):
            apps = {}
            data["apps"] = apps
        hk = apps.get("restore_hotkey")
        if not isinstance(hk, dict):
            hk = {}
            apps["restore_hotkey"] = hk
        hk[exe] = value
        return
    parts = path.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def is_exportable(path: str) -> bool:
    """T10: 仅显式白名单内的可共享字段可导出（动态热键单独校验）；敏感凭据/设备专属/业务数据/内部状态一律排除。"""
    if str(path).startswith(HOTKEY_PREFIX):
        return True
    return str(path) in PRESET_SHAREABLE_PATHS


def export_preset(cfg_obj) -> dict:
    items = {}
    default_hotkeys = DEFAULTS["apps"]["restore_hotkey"]
    for path, default in iter_leaf_settings(DEFAULTS):
        if path.startswith(HOTKEY_PREFIX):
            continue  # T01_HOTKEY_EXPORT: apps.restore_hotkey 按实际扁平表导出（支持自定义/含点号可执行名）
        if not is_exportable(path):
            continue
        value = cfg_obj.get(path, default)
        if value is CFG_ABSENT:
            value = default
        items[path] = {
            "name": path,
            "value": copy.deepcopy(value),
            "type": _type_name(value),
            "default": copy.deepcopy(default),
            "category": classify_setting(path),
            "description": DESCRIPTIONS.get(path, ""),
        }
    actual_hk = cfg_obj.get("apps.restore_hotkey", default_hotkeys)
    if not isinstance(actual_hk, dict):
        actual_hk = default_hotkeys
    export_hk = {}
    for exe, hk in actual_hk.items():
        exe_name = str(exe).strip().lower()
        if (exe_name and exe_name not in (".", "..") and len(exe_name) <= 120
                and not any(ch in exe_name for ch in "/\\")
                and not any(ord(ch) < 32 for ch in exe_name)
                and isinstance(hk, str) and hk.strip()):
            export_hk[exe_name] = hk
    for exe in sorted(export_hk):
        path = HOTKEY_PREFIX + exe
        value = export_hk[exe]
        items[path] = {
            "name": path,
            "value": copy.deepcopy(value),
            "type": _type_name(value),
            "default": copy.deepcopy(default_hotkeys.get(exe, "")),
            "category": classify_setting(path),
            "description": DESCRIPTIONS.get("apps.restore_hotkey", ""),
        }
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "app_version": VERSION,
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "notes": ("灵动小鲸设置预设：仅包含可安全分享的设置项，缺失项导入时按默认值补齐；"
                  "不包含任何密钥凭据、设备专属路径、个人数据及系统内部状态。"),
        "device_independent": True,
        "excluded_device_fields": sorted(DEVICE_ONLY_KEYS),
        "items": items,
    }


def _safe_scalar_list(value) -> bool:
    return isinstance(value, list) and len(value) <= MAX_LIST and all(
        isinstance(x, (str, int, float, bool)) and not (isinstance(x, float) and not math.isfinite(x))
        for x in value)


def _check_depth(value, depth: int = 0) -> bool:
    if depth > MAX_DEPTH:
        return False
    if isinstance(value, dict):
        return len(value) <= MAX_LIST and all(isinstance(k, str) and _check_depth(v, depth + 1)
                                              for k, v in value.items())
    if isinstance(value, list):
        return len(value) <= MAX_LIST and all(_check_depth(v, depth + 1) for v in value)
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, (str, int, bool)) or value is None


def _validate_path_string(path: str, value: str, errors: list) -> None:
    if len(value) > 260:
        errors.append(f"字段 {path}：路径过长（超过 260 字符）")
        return
    if DANGEROUS_PATH_RE.search(value):
        errors.append(f"字段 {path}：包含危险路径（不允许 .. 穿越、设备路径、UNC 或系统目录）")


def _validate_value(path: str, value, default) -> tuple[object, list[str]]:
    errors: list[str] = []
    if default is None:
        if path in ("weather.lat", "weather.lon"):
            if value is None:
                return None, errors
            if not _is_number(value):
                errors.append(f"字段 {path}：应为数字或 null，实际为 {_type_name(value)}")
                return value, errors
            lo, hi = RANGES[path]
            if not (lo <= float(value) <= hi):
                errors.append(f"字段 {path}：取值 {value} 超出范围 [{lo}, {hi}]")
            return value, errors
        if value is None or isinstance(value, (bool, int, float, str, list, dict)):
            return value, errors
        errors.append(f"字段 {path}：不支持的值类型 {_type_name(value)}")
        return value, errors
    if isinstance(default, bool):
        if not isinstance(value, bool):
            errors.append(f"字段 {path}：应为布尔值 true/false，实际为 {_type_name(value)}")
        return value, errors
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        if not _is_number(value):
            errors.append(f"字段 {path}：应为数字，实际为 {_type_name(value)}")
            return value, errors
        num = float(value)
        rng = RANGES.get(path)
        if rng is not None and not (rng[0] <= num <= rng[1]):
            errors.append(f"字段 {path}：取值超出允许范围 [{rng[0]}, {rng[1]}]")
        if isinstance(default, int):
            if isinstance(value, float) and not value.is_integer():
                errors.append(f"字段 {path}：应为整数，实际为 {value}")
                return value, errors
            return int(value), errors
        return num, errors
    if isinstance(default, str):
        if not isinstance(value, str):
            errors.append(f"字段 {path}：应为字符串，实际为 {_type_name(value)}")
            return value, errors
        if len(value) > MAX_STR:
            errors.append(f"字段 {path}：字符串过长（超过 {MAX_STR} 字符）")
            return value, errors
        if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            errors.append(f"字段 {path}：包含非法控制字符")
            return value, errors
        allowed = ENUMS.get(path)
        if allowed is not None and value not in allowed:
            errors.append(f"字段 {path}：取值不在允许列表 {sorted(allowed)} 内")
        if path in PATH_LIKE_KEYS:
            _validate_path_string(path, value, errors)
        if path == "translate.base_url" and value and not re.match(r"^https?://", value, re.I):
            errors.append(f"字段 {path}：必须是 http:// 或 https:// 开头的地址")
        if path in ("hotkeys.toggle", "hotkeys.translate", "hotkeys.clipboard",
                    "hotkeys.station", "hotkeys.screenshot") or path.startswith(HOTKEY_PREFIX):
            if not value.strip():
                errors.append(f"字段 {path}：快捷键不能为空")
        return value, errors
    if isinstance(default, list):
        if not isinstance(value, list):
            errors.append(f"字段 {path}：应为数组，实际为 {_type_name(value)}")
            return value, errors
        if len(value) > MAX_LIST:
            errors.append(f"字段 {path}：数组元素过多（{len(value)} > {MAX_LIST}）")
            return value, errors
        if path in ("island.ball_mounted", "island.ball_available"):
            if not all(isinstance(x, str) and x in BALL_ALLOWED for x in value):
                errors.append(f"字段 {path}：只允许 {sorted(BALL_ALLOWED)} 中的功能")
            elif path == "island.ball_mounted" and len(value) > 5:
                errors.append(f"字段 {path}：最多挂载 5 个功能")
            else:
                value = list(dict.fromkeys(value))
        elif path == "island.weather_items":
            if not all(isinstance(x, str) and x in WEATHER_ITEMS_ALLOWED for x in value):
                errors.append(f"字段 {path}：只允许 {sorted(WEATHER_ITEMS_ALLOWED)} 中的内容")
            else:
                value = list(dict.fromkeys(value))
        elif path == "stocks.watchlist":
            bad = [x for x in value if not isinstance(x, str) or not STOCK_CODE_RE.match(x)]
            if bad:
                errors.append(f"字段 {path}：包含无效股票代码 {bad[:3]}")
            elif len(value) > 300:
                errors.append(f"字段 {path}：自选数量过多（{len(value)} > 300）")
        elif path == "media.priority":
            if not all(isinstance(x, str) and 0 < len(x) <= 64 for x in value):
                errors.append(f"字段 {path}：应为进程名字符串数组")
        elif path == "weather.cities":
            if len(value) > 50:
                errors.append(f"字段 {path}：城市数量过多（{len(value)} > 50）")
            for i, city in enumerate(value):
                if not isinstance(city, dict):
                    errors.append(f"字段 {path}[{i}]：应为对象")
                    continue
                nm = city.get("name")
                if not isinstance(nm, str) or not nm.strip() or len(nm) > 40:
                    errors.append(f"字段 {path}[{i}].name：应为 1–40 字字符串")
                for key, lo, hi in (("lat", -90, 90), ("lon", -180, 180)):
                    if key in city and city[key] is not None:
                        if not _is_number(city[key]) or not (lo <= float(city[key]) <= hi):
                            errors.append(f"字段 {path}[{i}].{key}：应为 [{lo}, {hi}] 范围内的数字")
        elif path == "mail.imap":
            if len(value) > 20:
                errors.append(f"字段 {path}：账户数量过多（{len(value)} > 20）")
            for i, acc in enumerate(value):
                if not isinstance(acc, dict) or not _check_depth(acc, 1):
                    errors.append(f"字段 {path}[{i}]：应为简洁的账户对象")
        elif default and all(isinstance(x, str) for x in default):
            if not all(isinstance(x, str) for x in value):
                errors.append(f"字段 {path}：应为字符串数组")
        elif not _safe_scalar_list(value):
            errors.append(f"字段 {path}：数组包含不支持的值")
        return value, errors
    if isinstance(default, dict):
        if not isinstance(value, dict):
            errors.append(f"字段 {path}：应为对象，实际为 {_type_name(value)}")
            return value, errors
        if not _check_depth(value):
            errors.append(f"字段 {path}：对象层级或大小超出限制")
            return value, errors
        if path == "stocks.alerts":
            if len(value) > 300:
                errors.append(f"字段 {path}：提醒项过多（{len(value)} > 300）")
            for code, rule in value.items():
                if not isinstance(rule, dict):
                    errors.append(f"字段 {path}.{code}：应为对象")
                    continue
                for k, v in rule.items():
                    if k not in ("above", "below"):
                        continue
                    if v is not None and not _is_number(v):
                        errors.append(f"字段 {path}.{code}.{k}：应为数字或 null")
        return value, errors
    if not _check_depth(value):
        errors.append(f"字段 {path}：值结构过于复杂")
    return value, errors


@dataclass
class ImportResult:
    ok: bool
    values: dict = field(default_factory=dict)
    unknown: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    source_version: str = ""
    format_version: int = FORMAT_VERSION
    legacy: bool = False
    ignored_api_keys: int = 0
    ignored_sensitive_other: int = 0
    ignored_device: int = 0
    ignored_business: int = 0
    ignored_internal: int = 0
    ignored_other: int = 0
    ignored_unknown: int = 0

    def ignored_total(self) -> int:
        return (self.ignored_api_keys + self.ignored_sensitive_other + self.ignored_device
                + self.ignored_business + self.ignored_internal + self.ignored_other + self.ignored_unknown)


KNOWN_TOP_KEYS = {"format", "format_version", "app_version", "version", "exported_at", "notes",
                  "device_independent", "excluded_device_fields", "items", "settings", "schema_version"}
CANONICAL_ITEM_KEYS = {"name", "value", "type", "default", "category", "description"}


def validate_preset(data) -> ImportResult:
    """校验预设 JSON 数据，返回可应用的值、未知字段、错误与警告。"""
    res = ImportResult(ok=False)
    if not isinstance(data, dict):
        res.errors.append("预设文件根节点必须是 JSON 对象")
        return res
    if data.get("format") == FORMAT:
        fv = data.get("format_version", 1)
        if not isinstance(fv, int) or isinstance(fv, bool):
            res.errors.append(f"format_version 应为整数，实际为 {fv!r}")
            return res
        if fv > FORMAT_VERSION:
            res.errors.append(f"预设格式版本 {fv} 高于当前支持的版本 {FORMAT_VERSION}，请升级软件后再导入")
            return res
        if fv < 1:
            res.errors.append(f"不支持的预设格式版本 {fv}")
            return res
        res.format_version = fv
        res.source_version = str(data.get("app_version") or "")
        items = data.get("items")
        if not isinstance(items, dict):
            res.errors.append("预设缺少有效的 items 对象")
            return res
        canonical = True
    elif data.get("format") not in (None, ""):
        res.errors.append(f"未知的预设格式标识：{data.get('format')!r}（应为 {FORMAT!r}）")
        return res
    elif isinstance(data.get("settings"), dict):
        # 旧版 / 简化格式：settings 平铺点号键
        res.legacy = True
        res.format_version = 0
        res.source_version = str(data.get("app_version") or data.get("version") or "")
        items = data["settings"]
        canonical = False
        res.warnings.append("检测到旧版 settings 平铺格式，已按当前预设格式兼容导入")
    elif data and all(isinstance(k, str) and "." in k for k in data.keys()):
        # 最旧格式：直接以点号配置项为键
        res.legacy = True
        res.format_version = 0
        res.source_version = str(data.get("app_version") or "")
        items = {k: v for k, v in data.items() if "." in k}
        canonical = False
        res.warnings.append("检测到旧版点号键平铺格式，已按当前预设格式兼容导入")
    else:
        res.errors.append("无法识别的预设文件：缺少 format 或 items 字段")
        return res

    # 顶层未知字段仅保留记录（清洗敏感内容，含疑似密钥字符串）
    for k, v in data.items():
        if k not in KNOWN_TOP_KEYS:
            if is_sensitive_path(str(k)) or _SENSITIVE_SEG_RE.search(str(k)):
                res.ignored_sensitive_other += 1
                continue
            sv, dropped = _sanitize_unknown_value(copy.deepcopy(v))
            if dropped:
                res.ignored_sensitive_other += 1
                continue
            res.unknown[f"__top_level__.{k}"] = sv

    for raw_path, raw_item in items.items():
        path = str(raw_path).strip()
        if not path:
            res.errors.append("预设中存在空的配置项名称")
            continue
        # T10: 敏感凭据整项忽略（不读取/不校验/不保存值/不进入 unknown；不回显原值）
        if is_sensitive_path(path):
            if "api_key" in path.lower() or "apikey" in path.lower():
                res.ignored_api_keys += 1
            else:
                res.ignored_sensitive_other += 1
            continue
        declared_type = None
        if canonical:
            if not isinstance(raw_item, dict):
                res.errors.append(f"配置项 {path}：条目应为包含 value 的对象")
                continue
            if "value" not in raw_item:
                res.errors.append(f"配置项 {path}：缺少 value 字段")
                continue
            value = raw_item.get("value")
            declared_type = raw_item.get("type")
            extra = {k: v for k, v in raw_item.items() if k not in CANONICAL_ITEM_KEYS}
            if extra:
                extra_clean, extra_dropped = _sanitize_unknown_value(copy.deepcopy(extra))
                if extra_dropped:
                    res.ignored_sensitive_other += 1
                else:
                    res.unknown[f"__item_meta__.{path}"] = extra_clean
        else:
            value = raw_item

        if declared_type is not None:
            actual_type = _type_name(value)
            ok_declared = (declared_type == actual_type) or (
                declared_type in ("number", "integer") and actual_type == "number") or (
                declared_type in ("string", "text") and actual_type == "string") or (
                declared_type in ("bool", "boolean") and actual_type == "boolean")
            if not ok_declared:
                res.errors.append(f"配置项 {path}：声明类型为 {declared_type!r}，但实际值为 {actual_type}")
                continue

        if path.startswith(HOTKEY_PREFIX):
            # T01_HOTKEY_PATH: 可执行文件名整体保留（可含点号），不做路径拆分；安全过滤文件名
            exe_raw = path[len(HOTKEY_PREFIX):]
            exe = exe_raw.strip().lower()
            if (not exe or exe in (".", "..") or len(exe) > 120 or any(ch in exe for ch in "/\\")
                    or any(ord(ch) < 32 for ch in exe)):
                res.errors.append(f"字段 {path}：可执行文件名无效")
                continue
            coerced, errs = _validate_value(HOTKEY_PREFIX + exe, value, "")
            if errs:
                res.errors.extend(errs)
                continue
            res.values[HOTKEY_PREFIX + exe] = coerced
            continue
        if path not in KNOWN_LEAVES:
            # T10: 未知字段记录前清洗敏感内容；含敏感内容则整项忽略不转存
            sv, dropped = _sanitize_unknown_value(copy.deepcopy(raw_item))
            if dropped:
                res.ignored_sensitive_other += 1
                continue
            res.unknown[path] = sv
            res.ignored_unknown += 1
            continue
        default = KNOWN_LEAVES[path]
        cls = classify_setting(path)
        if cls == "internal" or path in ("onboarding", "preset_import") or path.startswith("onboarding.") \
                or path.startswith("preset_import."):
            res.ignored_internal += 1
            res.warnings.append(f"已忽略系统内部配置项 {path}（不随预设导入）")
            continue
        if path == "launcher":
            # T10: 仅做结构/危险路径安全校验；合法则忽略并保留本机快捷方式
            if not isinstance(value, list):
                res.errors.append(f"字段 {path}：应为快捷方式数组，实际为 {_type_name(value)}")
                continue
            if len(value) > 50:
                res.errors.append(f"字段 {path}：快捷方式数量过多（{len(value)} > 50）")
                continue
            bad = False
            for i, ent in enumerate(value):
                if not isinstance(ent, dict):
                    res.errors.append(f"字段 launcher[{i}]：应为对象")
                    bad = True
                    continue
                nm, pth = ent.get("name"), ent.get("path")
                if not isinstance(nm, str) or not nm.strip() or len(nm) > 60:
                    res.errors.append(f"字段 launcher[{i}].name：应为 1–60 字字符串")
                    bad = True
                    continue
                if not isinstance(pth, str) or not pth.strip():
                    res.errors.append(f"字段 launcher[{i}].path：应为非空路径字符串")
                    bad = True
                    continue
                perr = []
                _validate_path_string(f"launcher[{i}].path", pth, perr)
                if perr:
                    res.errors.extend(perr)
                    bad = True
            if bad:
                continue
            res.ignored_device += 1
            continue
        if path in DEVICE_ONLY_KEYS:
            # T10: 设备专属设置不导入（保留本机值）；保留类型/范围/危险路径校验
            _coerced, errs = _validate_value(path, value, default)
            if errs:
                res.errors.extend(errs)
                continue
            res.ignored_device += 1
            continue
        if path in BUSINESS_DATA_KEYS:
            # T10: 个人/业务数据不导入（保留本机数据）；保留类型校验
            _coerced, errs = _validate_value(path, value, default)
            if errs:
                res.errors.extend(errs)
                continue
            res.ignored_business += 1
            continue
        if path not in PRESET_SHAREABLE_PATHS:
            res.ignored_other += 1
            continue
        coerced, errs = _validate_value(path, value, default)
        if errs:
            res.errors.extend(errs)
            continue
        res.values[path] = coerced

    # T10: 简短反馈（不回显任何密钥/原值）
    if res.ignored_api_keys:
        res.warnings.insert(0, "已忽略预设中的 API Key，保留本机设置。")
    if res.ignored_sensitive_other:
        res.warnings.insert(1 if res.ignored_api_keys else 0,
                            "已忽略预设中的其他敏感凭据，保留本机设置。")
    if res.ignored_device:
        res.warnings.append(f"已忽略 {res.ignored_device} 个设备专属设置，保留本机设置。")
    if res.ignored_business:
        res.warnings.append(f"已忽略 {res.ignored_business} 个个人/业务数据项，保留本机设置。")
    unknown_settings = {k: v for k, v in res.unknown.items() if not k.startswith("__")}
    if unknown_settings:
        res.warnings.append(f"已忽略 {len(unknown_settings)} 个未知配置项（已保留记录到 preset_import.unknown）")
    res.ok = not res.errors
    return res


def parse_preset_text(text: str) -> tuple[ImportResult, object]:
    if len(text.encode("utf-8", "ignore")) > MAX_FILE_BYTES:
        return ImportResult(ok=False, errors=[f"预设文件过大（超过 {MAX_FILE_BYTES // 1024} KB）"]), None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return ImportResult(ok=False, errors=[f"JSON 格式损坏：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}"]), None
    return validate_preset(data), data


def _write_backup_verified(cfg_obj, bdir: Path) -> Path:
    """T10: 导入前备份当前有效配置并校验可读取/可解析（验证可恢复）后再提交修改。"""
    snapshot = cfg_obj._persisted_snapshot() if hasattr(cfg_obj, "_persisted_snapshot") else cfg_obj.data
    try:
        raw = json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise OSError(f"备份当前配置失败：{exc}") from exc
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = bdir / f"config_{stamp}.json"
    idx = 1
    while backup_path.exists():
        backup_path = bdir / f"config_{stamp}_{idx}.json"
        idx += 1
    tmp = backup_path.with_suffix(backup_path.suffix + ".tmp")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, backup_path)
        check = backup_path.read_bytes()
        if check != raw:
            raise OSError("备份校验失败（写回内容不一致）")
        parsed = json.loads(check.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise OSError("备份校验失败（无法解析为配置对象）")
    except Exception as exc:  # noqa: BLE001
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            backup_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise OSError(f"备份当前配置失败：{exc}") from exc
    return backup_path


def apply_preset(cfg_obj, result: ImportResult, backup_dir: Path | None = None) -> tuple[dict, Path]:
    """应用已通过校验的预设：验证备份 → 仅应用可共享白名单字段（其余保留本机值）→ 原子写入；返回摘要与备份路径。"""
    if not result.ok:
        raise ValueError("预设校验未通过，不能应用")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    bdir = Path(backup_dir) if backup_dir is not None else (DATA_DIR / "config_backups")
    backup_path = _write_backup_verified(cfg_obj, bdir)

    new_data = copy.deepcopy(cfg_obj.data)   # 保留系统内部 / 设备专属 / 敏感凭据 / 业务数据等本机值
    applied = 0
    defaults_filled = 0
    default_leaf_paths = {p for p, _d in iter_leaf_settings(DEFAULTS)}
    for path, default in iter_leaf_settings(DEFAULTS):
        if path.startswith(HOTKEY_PREFIX):
            # 默认热键条目：预设提供则应用，缺失按默认补齐（保留既有兼容行为）
            if path in result.values:
                _set_path(new_data, path, copy.deepcopy(result.values[path]))
                applied += 1
            else:
                _set_path(new_data, path, copy.deepcopy(default))
                defaults_filled += 1
            continue
        if path not in PRESET_SHAREABLE_PATHS:
            continue   # 敏感凭据/设备专属/个人数据/内部状态：保持本机当前值
        if path in result.values:
            _set_path(new_data, path, copy.deepcopy(result.values[path]))
            applied += 1
        else:
            _set_path(new_data, path, copy.deepcopy(default))
            defaults_filled += 1
    # T01_HOTKEY_IMPORT: 应用自定义（不在 DEFAULTS 叶子中）的扁平热键项，例如 my.app.exe
    for path, value in result.values.items():
        if path.startswith(HOTKEY_PREFIX) and path not in default_leaf_paths:
            _set_path(new_data, path, copy.deepcopy(value))
            applied += 1
    preset_meta = new_data.setdefault("preset_import", {})
    if not isinstance(preset_meta, dict):
        preset_meta = {}
        new_data["preset_import"] = preset_meta
    preset_meta["last_import_at"] = ts
    preset_meta["source_version"] = result.source_version
    preset_meta["unknown"] = copy.deepcopy(result.unknown or {})
    cfg_obj.replace_data(new_data, backup=False)  # apply_preset 已写并校验备份，避免重复备份
    report = {
        "applied": applied,
        "defaults_filled": defaults_filled,
        "unknown": len([k for k in result.unknown if not k.startswith("__")]),
        "ignored": result.ignored_total() if hasattr(result, "ignored_total") else 0,
        "ignored_api_keys": int(getattr(result, "ignored_api_keys", 0)),
        "ignored_sensitive_other": int(getattr(result, "ignored_sensitive_other", 0)),
        "ignored_device": int(getattr(result, "ignored_device", 0)),
        "ignored_business": int(getattr(result, "ignored_business", 0)),
        "ignored_internal": int(getattr(result, "ignored_internal", 0)),
        "ignored_other": int(getattr(result, "ignored_other", 0)),
        "ignored_unknown": int(getattr(result, "ignored_unknown", 0)),
        "warnings": list(result.warnings),
        "backup": str(backup_path),
        "source_version": result.source_version,
        "legacy": result.legacy,
    }
    return report, backup_path
