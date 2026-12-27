# -*- coding: utf-8 -*-
"""导出完整默认配置：更新 config.example.json 与 docs/SETTINGS_DEFAULTS.md。

用法：runtime\\python.exe scripts\\export_defaults.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wisland.core.config import DEFAULTS, classify_setting, iter_leaf_settings  # noqa: E402

DESCRIPTIONS = {
    "island.theme": "界面主题：auto / light / dark / rouge / sky / fluid / black",
    "island.style": "灵动岛样式：snap 吸附 / float 悬浮 / strip 极简细边",
    "island.expand_mode": "展开方式：hover 悬停 / always 常驻 / never 长关",
    "island.hover_expand_ms": "悬停多久后展开（毫秒）",
    "island.collapse_delay_ms": "鼠标离开后延迟收起（毫秒）",
    "island.hide_fullscreen": "前台全屏时自动隐藏",
    "island.passthrough": "可穿透：鼠标穿过灵动岛，只响应右键",
    "island.always_on_top": "全局置顶",
    "island.ball_enabled": "灵动球 / 功能挂载总开关",
    "island.ball_mounted": "已挂载为灵动球的功能顺序",
    "island.clock_seconds": "灵动岛时钟显示秒",
    "island.clock_center": "灵动岛时钟居中显示",
    "island.clock_ampm": "时钟使用 12 小时制并显示 AM/PM",
    "island.weather_items": "天气挂载可选显示内容",
    "island.weather_ball_item": "天气灵动球内容：temp 气温 / wind 风",
    "island.auto_cycle_s": "时间天气与小形象自动轮换间隔（秒，0 = 不轮换）",
    "island.center_locked": "锁定在屏幕边缘中点",
    "island.corner_radius": "灵动岛圆角上限",
    "island.expand_width": "展开宽度（px）",
    "hotkeys.toggle": "展开 / 收起灵动岛",
    "hotkeys.translate": "翻译剪贴板文本",
    "hotkeys.clipboard": "打开剪贴板页",
    "hotkeys.station": "打开文件中转站",
    "hotkeys.screenshot": "启动截图",
    "home.show_media": "主页显示播放卡片",
    "home.show_actions": "主页显示快捷操作",
    "home.show_pet": "主页显示小形象",
    "home.show_launcher": "主页显示启动器",
    "home.show_ask": "主页显示「问问小鲸」",
    "media.auto_show": "开始播放时自动切到音乐视图",
    "media.lyrics": "收起态显示歌词",
    "media.playlist_dir": "本地音乐播放列表文件夹",
    "notify.open.qq": "QQ 打开路径",
    "notify.open.wechat": "微信打开路径",
    "notify.open.mail": "邮件客户端打开路径",
    "stocks.interval": "股票行情刷新间隔（秒）",
    "stocks.pct_alert": "涨跌幅提醒阈值（%）",
    "weather.city": "默认天气城市",
    "weather.interval_min": "天气刷新间隔（分钟）",
    "translate.api_key": "DeepSeek API Key（可选，用于翻译与实时字幕翻译）",
    "translate.base_url": "翻译接口地址",
    "translate.model": "翻译模型",
    "clipboard.max": "剪贴板保留条数",
    "station.drag_action": "文件拖入中转站动作：copy / move",
    "station.warn_count": "中转站条目数量提醒阈值",
    "station.min_free_gb": "中转站写入前保留的最小磁盘空间（GB）",
    "recorder.audio_source": "录音来源：mic 麦克风 / loopback 系统声音",
    "dev.enabled": "开发者模式",
    "dev.grid_on": "显示界面网格",
    "dev.grid_step": "网格间距（px，1 格）",
    "onboarding.completed": "是否已完成首次引导",
    "onboarding.skipped": "首次引导是否被跳过",
    "onboarding.version": "完成引导时的软件版本",
    "onboarding.completed_at": "完成引导时间",
}


def fmt_value(v) -> str:
    if isinstance(v, (dict, list)):
        return "`" + json.dumps(v, ensure_ascii=False) + "`"
    if isinstance(v, bool):
        return "`true`" if v else "`false`"
    if v is None:
        return "`null`"
    if isinstance(v, str):
        return "`" + (v.replace("|", "\\|") if v else '""') + "`"
    return f"`{v}`"


def main() -> int:
    example = ROOT / "config.example.json"
    example.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    docs = ROOT / "docs" / "SETTINGS_DEFAULTS.md"
    docs.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 灵动小鲸 · 默认设置清单",
        "",
        "本文件由 `scripts/export_defaults.py` 从 `wisland/core/config.py` 的 `DEFAULTS` 自动生成，",
        "同时 `config.example.json` 与 `DEFAULTS` 保持一致。软件未配置任何内容时即按这些默认值启动运行。",
        "程序内部新用户默认值以 `DEFAULT_PRESET_OVERRIDES` 合并进 `DEFAULTS`；对外共享预设 `docs/presets/whisland-preset-v1.9.0-20261226.json` 仅包含可安全分享的字段（不含密钥凭据、设备路径、个人数据）。",
        "",
        "## 配置分类说明",
        "",
        "- **用户可修改（user）**：界面设置或引导中可调整的常用项，修改后即时生效。",
        "- **高级设置（advanced）**：实时字幕、学习/Anki、邮件、Clash、开发者等进阶项；默认值已可直接使用，按需在 `config.json` 中修改。",
        "- **系统内部（internal）**：由程序运行时维护或用于兼容迁移的状态（窗口位置、布局版本、通知映射、上次页面、引导状态等），不建议手动修改。",
        "",
        "配置文件位置：程序目录下的 `config.json`（首次启动自动生成）；用户数据位于 `data/`。",
        "重置设置：设置 → 系统 →「恢复默认设置」；重置后会自动重新触发首次启动引导。",
        "",
        "## 全部默认值",
        "",
        "| 配置项 | 默认值 | 分类 | 说明 |",
        "| --- | --- | --- | --- |",
    ]
    labels = {"user": "用户可修改", "advanced": "高级设置", "internal": "系统内部"}
    for path, value in iter_leaf_settings():
        cls = classify_setting(path)
        lines.append(f"| `{path}` | {fmt_value(value)} | {labels[cls]} | {DESCRIPTIONS.get(path, '')} |")
    lines += [
        "",
        "## 首次启动引导状态",
        "",
        "`onboarding.completed=false` 时（首次安装、删除配置、恢复默认设置或升级到新版本且版本号变化）启动后会自动进入引导。",
        "引导完成或跳过后写入 `onboarding.completed=true`、`onboarding.skipped`、`onboarding.version` 与 `onboarding.completed_at`。",
        "之后可通过 设置 → 系统 →「使用引导」再次查看引导，或通过「恢复默认设置」重置配置并重新进入引导。",
        "",
    ]
    docs.write_text("\n".join(lines), encoding="utf-8")
    print(f"OK config.example.json ({len(list(iter_leaf_settings()))} files) and {docs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
