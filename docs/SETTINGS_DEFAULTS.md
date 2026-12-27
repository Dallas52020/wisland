# 灵动小鲸 · 默认设置清单

本文件由 `scripts/export_defaults.py` 从 `wisland/core/config.py` 的 `DEFAULTS` 自动生成，
同时 `config.example.json` 与 `DEFAULTS` 保持一致。软件未配置任何内容时即按这些默认值启动运行。
程序内部新用户默认值以 `DEFAULT_PRESET_OVERRIDES` 合并进 `DEFAULTS`；对外共享预设 `docs/presets/whisland-preset-v1.9.0-20261226.json` 仅包含可安全分享的字段（不含密钥凭据、设备路径、个人数据）。

## 配置分类说明

- **用户可修改（user）**：界面设置或引导中可调整的常用项，修改后即时生效。
- **高级设置（advanced）**：实时字幕、学习/Anki、邮件、Clash、开发者等进阶项；默认值已可直接使用，按需在 `config.json` 中修改。
- **系统内部（internal）**：由程序运行时维护或用于兼容迁移的状态（窗口位置、布局版本、通知映射、上次页面、引导状态等），不建议手动修改。

配置文件位置：程序目录下的 `config.json`（首次启动自动生成）；用户数据位于 `data/`。
重置设置：设置 → 系统 →「恢复默认设置」；重置后会自动重新触发首次启动引导。

## 全部默认值

| 配置项 | 默认值 | 分类 | 说明 |
| --- | --- | --- | --- |
| `island.edge` | `top` | 系统内部 |  |
| `island.pos` | `0.5` | 系统内部 |  |
| `island.screen` | `0` | 系统内部 |  |
| `island.screen_name` | `""` | 系统内部 |  |
| `island.hidden_pages` | `[]` | 系统内部 |  |
| `island.page_order` | `[]` | 系统内部 |  |
| `island.theme` | `black` | 用户可修改 | 界面主题：auto / light / dark / rouge / sky / fluid / black |
| `island.hide_fullscreen` | `false` | 用户可修改 | 前台全屏时自动隐藏 |
| `island.hover_expand_ms` | `120` | 用户可修改 | 悬停多久后展开（毫秒） |
| `island.collapse_delay_ms` | `320` | 用户可修改 | 鼠标离开后延迟收起（毫秒） |
| `island.exclude_from_capture` | `false` | 用户可修改 |  |
| `island.blur_fps` | `8` | 用户可修改 |  |
| `island.scale` | `1.0` | 用户可修改 |  |
| `island.default_tab` | `home` | 用户可修改 |  |
| `island.expand_mode` | `hover` | 用户可修改 | 展开方式：hover 悬停 / always 常驻 / never 长关 |
| `island.pinned` | `false` | 系统内部 |  |
| `island.compact_view` | `clock` | 用户可修改 |  |
| `island.ball_enabled` | `true` | 用户可修改 | 灵动球 / 功能挂载总开关 |
| `island.ball_mounted` | `[]` | 用户可修改 | 已挂载为灵动球的功能顺序 |
| `island.ball_available` | `[]` | 用户可修改 |  |
| `island.ball_current` | `clock` | 系统内部 |  |
| `island.ball_loop` | `false` | 用户可修改 |  |
| `island.clock_seconds` | `true` | 用户可修改 | 灵动岛时钟显示秒 |
| `island.clock_center` | `true` | 用户可修改 | 灵动岛时钟居中显示 |
| `island.clock_ball_style` | `pointer_sec` | 用户可修改 |  |
| `island.clock_ampm` | `true` | 用户可修改 | 时钟使用 12 小时制并显示 AM/PM |
| `island.weather_items` | `["temp", "wind"]` | 用户可修改 | 天气挂载可选显示内容 |
| `island.weather_ball_item` | `temp` | 用户可修改 | 天气灵动球内容：temp 气温 / wind 风 |
| `island.edge_strip` | `false` | 系统内部 |  |
| `island.auto_cycle_s` | `30` | 用户可修改 | 时间天气与小形象自动轮换间隔（秒，0 = 不轮换） |
| `island.passthrough` | `false` | 用户可修改 | 可穿透：鼠标穿过灵动岛，只响应右键 |
| `island.always_on_top` | `true` | 用户可修改 | 全局置顶 |
| `island.style` | `float` | 用户可修改 | 灵动岛样式：snap 吸附 / float 悬浮 / strip 极简细边 |
| `island.center_locked` | `true` | 用户可修改 | 锁定在屏幕边缘中点 |
| `island.corner_radius` | `50.09` | 用户可修改 | 灵动岛圆角上限 |
| `island.expand_width` | `1060` | 用户可修改 | 展开宽度（px） |
| `island.last_tab` | `""` | 系统内部 |  |
| `dev.enabled` | `false` | 高级设置 | 开发者模式 |
| `dev.grid_on` | `false` | 高级设置 | 显示界面网格 |
| `dev.grid_step` | `20` | 高级设置 | 网格间距（px，1 格） |
| `dev.pet_border` | `false` | 高级设置 |  |
| `settings.remember_pos` | `true` | 用户可修改 |  |
| `settings.win_pos` | `null` | 系统内部 |  |
| `home.show_media` | `false` | 用户可修改 | 主页显示播放卡片 |
| `home.show_actions` | `false` | 用户可修改 | 主页显示快捷操作 |
| `home.show_pet` | `true` | 用户可修改 | 主页显示小形象 |
| `home.show_launcher` | `false` | 用户可修改 | 主页显示启动器 |
| `home.show_ask` | `false` | 用户可修改 | 主页显示「问问小鲸」 |
| `ui.card_glass_enabled` | `0.0` | 用户可修改 |  |
| `ui.card_squircle_n` | `2.729` | 用户可修改 |  |
| `ui.card_radius_large` | `29.869` | 用户可修改 |  |
| `ui.card_radius_small` | `88.0` | 用户可修改 |  |
| `ui.card_scrim_top` | `111.679` | 用户可修改 |  |
| `ui.card_scrim_fade` | `0.951` | 用户可修改 |  |
| `ui.card_glow_top` | `139.599` | 用户可修改 |  |
| `ui.card_glow_bottom` | `57.701` | 用户可修改 |  |
| `ui.card_glow_width` | `0.751` | 用户可修改 |  |
| `ui.card_rim_glow_width` | `0.657` | 用户可修改 |  |
| `ui.card_rim_alpha` | `9.81` | 用户可修改 |  |
| `ui.card_glass_boost` | `-0.08` | 用户可修改 |  |
| `ui.island_edge_width` | `1.05` | 用户可修改 |  |
| `hotkeys.toggle` | `Ctrl+Alt+I` | 用户可修改 | 展开 / 收起灵动岛 |
| `hotkeys.translate` | `Ctrl+Alt+J` | 用户可修改 | 翻译剪贴板文本 |
| `hotkeys.clipboard` | `Ctrl+Alt+V` | 用户可修改 | 打开剪贴板页 |
| `hotkeys.station` | `Ctrl+Alt+S` | 用户可修改 | 打开文件中转站 |
| `hotkeys.screenshot` | `Ctrl+Alt+A` | 用户可修改 | 启动截图 |
| `media.auto_show` | `true` | 用户可修改 | 开始播放时自动切到音乐视图 |
| `media.lyrics` | `true` | 用户可修改 | 收起态显示歌词 |
| `media.netease_log` | `true` | 用户可修改 |  |
| `media.priority` | `["cloudmusic", "bilibili", "chrome", "zen", "msedge", "firefox"]` | 用户可修改 |  |
| `media.playlist_dir` | `""` | 用户可修改 | 本地音乐播放列表文件夹 |
| `notify.toast_apps.QQ.name` | `QQ` | 系统内部 |  |
| `notify.toast_apps.QQ.kind` | `qq` | 系统内部 |  |
| `notify.toast_apps.ThunderbirdToast.name` | `邮件` | 系统内部 |  |
| `notify.toast_apps.ThunderbirdToast.kind` | `mail` | 系统内部 |  |
| `notify.toast_apps.Weixin.name` | `微信` | 系统内部 |  |
| `notify.toast_apps.Weixin.kind` | `wechat` | 系统内部 |  |
| `notify.flash_processes.weixin.exe.name` | `微信` | 系统内部 |  |
| `notify.flash_processes.weixin.exe.kind` | `wechat` | 系统内部 |  |
| `notify.flash_processes.wechat.exe.name` | `微信` | 系统内部 |  |
| `notify.flash_processes.wechat.exe.kind` | `wechat` | 系统内部 |  |
| `notify.flash_processes.qq.exe.name` | `QQ` | 系统内部 |  |
| `notify.flash_processes.qq.exe.kind` | `qq` | 系统内部 |  |
| `notify.flash_processes.thunderbird.exe.name` | `邮件` | 系统内部 |  |
| `notify.flash_processes.thunderbird.exe.kind` | `mail` | 系统内部 |  |
| `notify.open.qq` | `""` | 用户可修改 | QQ 打开路径 |
| `notify.open.wechat` | `""` | 用户可修改 | 微信打开路径 |
| `notify.open.mail` | `""` | 用户可修改 | 邮件客户端打开路径 |
| `stocks.watchlist` | `["sh000001", "sz399001", "sz399006", "hk00700", "usAAPL", "usNVDA", "usQQQ"]` | 用户可修改 |  |
| `stocks.interval` | `5` | 用户可修改 | 股票行情刷新间隔（秒） |
| `stocks.pct_alert` | `3.0` | 用户可修改 | 涨跌幅提醒阈值（%） |
| `stocks.alerts` | `{}` | 系统内部 |  |
| `weather.api_key` | `""` | 用户可修改 |  |
| `weather.city` | `上海` | 用户可修改 | 默认天气城市 |
| `weather.lat` | `null` | 系统内部 |  |
| `weather.lon` | `null` | 系统内部 |  |
| `weather.units` | `metric` | 用户可修改 |  |
| `weather.lang` | `zh_cn` | 用户可修改 |  |
| `weather.interval_min` | `15` | 用户可修改 | 天气刷新间隔（分钟） |
| `weather.cities` | `[{"name": "北京", "lat": 39.9075, "lon": 116.3972, "country": "CN"}, {"name": "燕郊", "lat": 39.9308, "lon": 116.7922, "country": "CN"}]` | 用户可修改 |  |
| `brightness.twinkle` | `""` | 用户可修改 |  |
| `clash.config_dir` | `%APPDATA%/io.github.clash-verge-rev.clash-verge-rev` | 高级设置 |  |
| `clash.proxy_port` | `7897` | 高级设置 |  |
| `clash.app` | `""` | 高级设置 |  |
| `translate.api_key` | `""` | 用户可修改 | DeepSeek API Key（可选，用于翻译与实时字幕翻译） |
| `translate.base_url` | `https://api.deepseek.com` | 用户可修改 | 翻译接口地址 |
| `translate.model` | `deepseek-flash` | 用户可修改 | 翻译模型 |
| `translate.import_from` | `""` | 用户可修改 |  |
| `translate.live_app` | `""` | 用户可修改 |  |
| `apps.restore_hotkey.weixin.exe` | `Ctrl+Alt+W` | 高级设置 |  |
| `apps.restore_hotkey.wechat.exe` | `Ctrl+Alt+W` | 高级设置 |  |
| `mail.interval_s` | `120` | 高级设置 |  |
| `mail.imap` | `[]` | 高级设置 |  |
| `live.models_dir` | `models` | 高级设置 |  |
| `live.audio.source` | `loopback` | 高级设置 |  |
| `live.audio.device` | `""` | 高级设置 |  |
| `live.audio.block_ms` | `80` | 高级设置 |  |
| `live.vad.threshold` | `0.4` | 高级设置 |  |
| `live.vad.min_silence_ms` | `350` | 高级设置 |  |
| `live.vad.min_speech_ms` | `200` | 高级设置 |  |
| `live.vad.max_segment_s` | `10` | 高级设置 |  |
| `live.asr.partial` | `true` | 高级设置 |  |
| `live.asr.draft_mode` | `rolling` | 高级设置 |  |
| `live.asr.draft_interval_ms` | `500` | 高级设置 |  |
| `live.asr.draft_threads` | `4` | 高级设置 |  |
| `live.asr.final_engine` | `parakeet` | 高级设置 |  |
| `live.asr.final_threads` | `6` | 高级设置 |  |
| `live.asr.max_segment_s` | `10` | 高级设置 |  |
| `live.asr.context_prompt` | `false` | 高级设置 |  |
| `live.translate.enabled` | `true` | 高级设置 |  |
| `live.translate.live` | `true` | 高级设置 |  |
| `live.translate.live_min_interval_ms` | `900` | 高级设置 |  |
| `live.translate.live_min_new_chars` | `4` | 高级设置 |  |
| `live.translate.context_lines` | `3` | 高级设置 |  |
| `learn.deck` | `日语::生词` | 高级设置 |  |
| `learn.ankiconnect_url` | `""` | 高级设置 |  |
| `learn.auto_sync` | `false` | 高级设置 |  |
| `learn.screenshot` | `false` | 高级设置 |  |
| `learn.player_title` | `""` | 高级设置 |  |
| `learn.source` | `""` | 高级设置 |  |
| `workbench.layout` | `{}` | 系统内部 |  |
| `workbench.layout_ver` | `1` | 系统内部 |  |
| `controls.layout` | `{}` | 系统内部 |  |
| `controls.layout_ver` | `1` | 系统内部 |  |
| `station.drag_action` | `copy` | 用户可修改 | 文件拖入中转站动作：copy / move |
| `station.warn_count` | `20` | 用户可修改 | 中转站条目数量提醒阈值 |
| `station.min_free_gb` | `1.0` | 用户可修改 | 中转站写入前保留的最小磁盘空间（GB） |
| `clipboard.max` | `10` | 用户可修改 | 剪贴板保留条数 |
| `recorder.audio_source` | `mic` | 用户可修改 | 录音来源：mic 麦克风 / loopback 系统声音 |
| `launcher` | `[{"name": "文件资源管理器", "path": "C:/Windows/explorer.exe"}]` | 用户可修改 |  |
| `onboarding.completed` | `false` | 系统内部 | 是否已完成首次引导 |
| `onboarding.skipped` | `false` | 系统内部 | 首次引导是否被跳过 |
| `onboarding.version` | `""` | 系统内部 | 完成引导时的软件版本 |
| `onboarding.completed_at` | `""` | 系统内部 | 完成引导时间 |
| `preset_import.last_import_at` | `""` | 系统内部 |  |
| `preset_import.source_version` | `""` | 系统内部 |  |
| `preset_import.unknown` | `{}` | 系统内部 |  |
| `config_meta.schema_version` | `2` | 系统内部 |  |
| `config_meta.dev_enabled_by_user` | `false` | 系统内部 |  |

## 首次启动引导状态

`onboarding.completed=false` 时（首次安装、删除配置、恢复默认设置或升级到新版本且版本号变化）启动后会自动进入引导。
引导完成或跳过后写入 `onboarding.completed=true`、`onboarding.skipped`、`onboarding.version` 与 `onboarding.completed_at`。
之后可通过 设置 → 系统 →「使用引导」再次查看引导，或通过「恢复默认设置」重置配置并重新进入引导。
