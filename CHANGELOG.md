# 近期更新记录（2026-11-29 → 2026-12-14）

按主题分组，右侧是落到哪些文件。带 ★ 的是这一版最关键的三件事。

---

## 2026-12-14 · Task 003 应用图标与快捷方式

- ★ 新增原创小鲸应用图标（蓝底圆角 + 白色小鲸，16/24/32/48/64/128/256 七档）→ `assets/whisland.ico` `assets/whisland.png` `scripts/generate_icon.py`
- 主窗口与系统托盘统一使用新图标，缺失时回退到原字形图标；设置进程 AppUserModelID 为 `Whisland.Desktop` → `wisland/app.py`
- 源码/便携目录一键创建或移除桌面、开始菜单快捷方式 → `scripts/install_shortcuts.py`
- Inno Setup 安装包接入安装器图标、卸载列表图标、开始菜单图标及可选桌面快捷方式 → `packaging/windows.iss` `packaging/build_installer.py`

---

## 2026-12-14 · Task 004 像素风图标重绘

- 应用图标改为纯像素网格绘制（关闭抗锯齿）：32×32 主稿用于 32–256 px，16×16 简化稿用于 16 / 24 px → `scripts/generate_icon.py` `assets/whisland.ico` `assets/whisland.png`
- 快捷方式与 `app.py` 无需改动，自动引用更新后的 ICO；重启后新 PID 25752，日志 0 字节。

---

## 一、外观与主题

- ★ 纯黑主题 `PALETTES["black"]`，配合原有 8 套配色共 9 套 → `ui/theme.py`
- ★ 流体时段主题 `fluid_dawn / fluid_day / fluid_dusk / fluid_night`：按本地时间选档，30 分钟插值，
  `QTimer` 每 60 s 重算 → `ui/theme.py`
- 液态玻璃统一材质 `glass_surface()`（厚度暗影 + 竖向渐变 + 上沿 0.75 px 发丝高光），
  后按大鹏要求把「厚玻璃」整体换成平涂块 + 约 1.2 px 细镜边（`thick_surface`）→ `ui/widgets.py`
- 拨钮按 glisse 试片 D 版重做：半透明白玻璃、白镜边无暗描边、左上斜向提亮、开态透出一点轨道绿 → `ui/widgets.py`

## 二、交互

- 展开方式改为「点击展开 / 长按展开」（原长按定时器 `lp_timer` 从未 start，是打不开的根因）→ `ui/island.py`
- 启动即展开、收起态完全静止、切页上沿不弹（`_page_fillet_lock`）、导航无回弹 → `ui/island.py`
- ★ 顶部导航整排居中 + 玻璃高亮块跟随 + 可拖动切换 + 弹簧 420/0.92 → `ui/nav.py`
- 展开宽度可调（4 格步进、下限 41 格、设置页滑块实时生效）→ `ui/island.py` `ui/settings.py`
- 悬停反馈改成「不缩放、只提亮 + 按下 0.94」（几何放大曾让文字发虚、被否）→ `ui/widgets.py`
- 修复发送键悬停瞬移（`_sync_rest` 基准过期）→ `ui/widgets.py` `ui/pages/home.py`

## 三、设置浮窗

- ★ 全新独立设置窗：两级分类（外观/页面/行为/音乐/系统/开发者）、iOS 横向滑动、居中淡入淡出、
  固定 320×640、原生拖动 → `ui/settings.py` `app.py`
- 开发者模式开关：打开后才出现「开发者」分类（调试信息、日志、配置、重启程序）→ `ui/settings.py`
- 主题网格叠层 `GridOverlay` + 间距数值框（4–64 px）→ `ui/settings.py` `ui/island.py`
- 液态玻璃控件样张页（滑杆/分段/按钮/拨钮四组对照，仅 UI）→ `ui/trial_controls.py`

## 四、页面

- 主页：音乐卡 + 桌面宠物 + 快捷启动 + ★「问问小鲸」输入框 → `ui/pages/home.py`
- 消息页：三胶囊网格化；股票页：三卡 7×7；剪贴板：18×18 卡 → `ui/pages/home.py` `ui/pages/info.py` `ui/pages/tools.py`
- 翻译页整页网格化（模式栏 2 格、输入区 7 格、图标按钮 2×4、开始聆听 2×5）→ `ui/pages/tools.py`
- ★ 控制页 VPN 开启后内容被截断：页高改为按内容动态计算（`preferred_height`）→ `ui/pages/system.py`
- 用量页：两卡 + 右上角 2×2 玻璃刷新按钮、去掉 ScrollArea 裁切 → `ui/pages/usage.py`
- 新增「录屏」页（iPhone 圆环+圆点自绘按钮）→ `ui/pages/record.py` `services/recorder.py`
- 新增「网格」页（8 圆点 / 4 胶囊 / 4 卡片三组）→ `ui/pages/grid.py`
- ★ 卡片自适应高度：`auto_fit` 机制，主页 288→280、用量 240→180、股票不变 → `ui/pages/base.py` 等三页

## 五、服务与集成

- 本地音乐播放：miniaudio 解包进内置 runtime，`LocalPlayer` 与系统媒体仲裁 → `services/localplayer.py` `app.py`
- 录屏：mss 抓屏 + imageio-ffmpeg 自带 ffmpeg/libx264 → `services/recorder.py`
- ★ 快速对话：DeepSeek 直连（`deepseek-chat` 失败退 `deepseek-flash`），后台线程 + Qt 信号 → `services/chat.py`
- DSH 桥接读取：在线状态与 DeepSeek 余额（只读，不承担模型调用）→ `bridge.py`
- 全局置顶 + 系统托盘驻留 → `app.py` `ui/settings.py`

## 六、修复

- 天气「未来几天」全空：数据键是 `date` 不是 `day` → `ui/pages/info.py`
- 页面残影 / 左上角游离小窗：`paintEvent` 每帧抛 TypeError + 未挂父区域 → `ui/pages/info.py`
- 拖影：不在 `painter()` 清底，改 `repaint_all()` 整窗重画 → `ui/widgets.py`
- 剪贴板 `NameError:_st`、悬停 `TypeError: drawText(QRectF, AlignmentFlag, tuple)`、
  `Hoverable` 里父控件 `height` 被类属性遮蔽 → 均在 `ui/widgets.py` `ui/pages/tools.py`
