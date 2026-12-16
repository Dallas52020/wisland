# -*- coding: utf-8 -*-
"""版本信息与更新记录（设置 → 版本 页展示）。"""
from __future__ import annotations

import re

APP_NAME = "灵动小鲸"
APP_NAME_EN = "Whisland"
VERSION = "1.4.0"
BUILD_DATE = "2026-12-17"
AUTHOR = "Dallas52020"
REPO_URL = "https://github.com/Dallas52020/wisland"
UPSTREAM_URL = "https://github.com/AsamiAkito/wisland"

RELEASES = [
    {
        "version": "v1.4.0",
        "date": "2026-12-17",
        "current": True,
        "notes": [
            "主页音乐卡全新改版：液态玻璃卡片、封面与歌名、右侧歌词高亮、细进度条与无底矢量控制图标",
            "整岛展开/收起动画按屏幕刷新率驱动（143Hz 屏约 7ms 一帧），新增 1ms 计时精度",
            "统一卡片材质与 G2 连续超椭圆圆角，卡片全部外观参数可在 设置 → 外观 → 卡片 调整",
            "新增「液态玻璃效果」开关：关闭后退化为普通简洁卡片并折叠光效滑块；非玻璃模式卡片底色提亮",
            "设置改版：外观下新增「卡片」「页面」子页，一级新增「功能中心」「版本」「软件更新」，返回/关闭按钮放大、一级列表加宽",
        ],
    },
    {
        "version": "v1.3.0",
        "date": "2026-12-17",
        "notes": [
            "新增原创像素风应用图标，窗口、托盘、快捷方式与安装包统一使用",
            "新增桌面与开始菜单快捷方式安装脚本，接入 GitHub Releases 发版与下载脚本",
            "设置页 10 个图标改为 Qt 原生矢量绘制，兼容 Windows 10 与 Windows 11",
            "修复：页面自适应高度、对话历史持久化、设置窗位置记忆、无主顶层窗口等；完成安装包构建验证",
        ],
    },
    {
        "version": "v1.2.0",
        "date": "2026-12-14",
        "notes": [
            "设置页图标矢量化第一版，修复缺字体导致的白色方块与图标显示异常",
            "整体检查与问题修复：天气/录屏页自适应高度、对话历史、设置窗位置记忆",
        ],
    },
    {
        "version": "v1.0.0",
        "date": "2026-12-13",
        "notes": [
            "灵动小鲸（Wisland）交接基线：液态玻璃灵动岛、9 套主题、页面导航与设置浮窗",
            "支持音乐歌词、实时字幕翻译、股票、天气、剪贴板、录屏、本地音乐等功能",
        ],
    },
]


def is_newer_release(tag: str) -> bool:
    """远端 Release tag 是否比当前版本新（支持日期 tag whisland-YYYY-MM-DD 与语义化版本）。"""
    tag = (tag or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", tag)
    if m:
        return m.group(0) > BUILD_DATE
    nums = [int(x) for x in re.findall(r"\d+", tag)[:3]]
    if len(nums) >= 3:
        return tuple(nums[:3]) > tuple(int(x) for x in VERSION.split("."))
    return False
