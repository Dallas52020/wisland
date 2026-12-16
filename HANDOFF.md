# 交接文档 · 灵动小鲸（Wisland）桌面灵动岛

> 给接手的下一个 agent：这份文档写的是「这个项目现在是什么状态、文件怎么用、有哪些坑」。
> 全部结论来自实际跑通过的代码和探针，未验证的地方我都会标注「未验证」。

---

## 1. 项目是什么

一个 PySide6 写的 Windows 桌面「灵动岛」壳应用（原项目 `AsamiAkito/wisland`，已按大鹏要求改名为
**灵动小鲸 / Whisland**，中文名只改用户可见文案，代码里的包名、路径、配置键、注册表键都没动）。

形态：屏幕顶部一条胶囊，鼠标悬停/点击展开成一块圆角面板，面板里有 9 个页面
（主页、消息、天气、股票、剪贴板、翻译、录屏、控制、网格），右上角齿轮打开独立设置浮窗。

当前版本已实现的功能：见 `CHANGELOG.md`。

---

## 2. 两处副本，必须同改（最重要的规矩）

| 用途 | 路径 |
| --- | --- |
| 开发副本（源码，LF 换行，本包 `01-源码` 就是它） | `C:\AI Workspace\开发与调试\wisland\AsamiAkito-wisland-14502e1` |
| 安装副本（真正在跑的，CRLF 换行，带 runtime） | `C:\Users\Dallas\AppData\Local\Programs\Wisland` |

**改任何 `wisland/**/*.py`，两份都要写一遍。** 只改一份的表现是「代码改了但界面没变」。

两个副本的差别：
- 换行符：开发副本 LF、安装副本 CRLF。写补丁脚本时必须先探测再统一，最后按原样还原。
- 安装副本多出 `runtime\`（内置 Python 3.12 + site-packages + ffmpeg，约 717 MB）与 `data\`。

> **本包已经把 `runtime/` 和 `models/` 一起放进 `01-源码/`**，所以 `01-源码` 本身就是一份可直接运行的
> 完整程序：双击其中的 `启动小鲸.bat` 即可。换到新机器后，把它当作「开发副本」用，把要安装的位置当作
> 「安装副本」，按上面的规矩两份同改即可。runtime 是便携版（`python312._pth` 全用相对路径），整个目录
> 搬到哪个盘都能跑。

---

## 3. 怎么跑、怎么重启、怎么确认生效

```bash
# 停掉在跑的实例（只认命令行里带 run.pyw 的 pythonw）
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*Wisland*run.pyw*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

# 清日志再用内置解释器启动（-B 不写 pyc）
powershell -NoProfile -Command "Remove-Item 'C:\Users\Dallas\AppData\Local\Programs\Wisland\data\wisland.log' -Force -ErrorAction SilentlyContinue; Start-Process -FilePath 'C:\Users\Dallas\AppData\Local\Programs\Wisland\runtime\pythonw.exe' -ArgumentList '-B','C:\Users\Dallas\AppData\Local\Programs\Wisland\run.pyw' -WorkingDirectory 'C:\Users\Dallas\AppData\Local\Programs\Wisland'"
```

验活只看两件事：
1. `Get-CimInstance` 里有**新的 pid**；
2. `data\wisland.log` **是 0 字节**（有内容 = 启动就抛异常，先看日志尾）。

> 页面渲染出问题的排查入口就是这份日志。日志 >100 KB 通常意味着某个 `paintEvent` 每帧抛异常。

---

## 4. 代码地图（只列改过/关键的）

```
wisland/
  app.py            入口装配；Bridge 轮询、页面注册、媒体仲裁、全局热键
  core/config.py    配置读写（config.json），带默认值合并
  ui/island.py      岛本体：展开/收起动画、尺寸计算、页面切换、圆角、拖拽
  ui/nav.py         顶部导航（居中胶囊 + 玻璃高亮块 + 拖动切换）
  ui/widgets.py     共享控件：Hoverable / IconButton / PillButton / Segmented / Slider /
                    Card / Toggle / glass_surface / track_surface / thick_surface / repaint_all
  ui/theme.py       9 套配色（black/light/sky/rouge/fluid_dawn…night）+ QSS + 字体
  ui/settings.py    设置浮窗（两级分类，独立工具窗，居中淡入）
  ui/trial_controls.py  设置里的「测试入口」页（液态玻璃控件样张，仅 UI）
  ui/pages/base.py  Page 基类 + 卡片自适应高度机制（auto_fit / content_height / sync_height）
  ui/pages/home.py  主页：音乐卡、桌面宠物、快捷启动、问问小鲸
  ui/pages/info.py  天气页 + 股票页（同名文件里两个类）
  ui/pages/system.py 控制页（音量/亮度/VPN/窗口）+ 任务页 + 性能页
  ui/pages/tools.py  剪贴板 + 翻译 + 单词本
  ui/pages/usage.py  用量页（余额 + 今日开销）
  ui/pages/grid.py   开发者网格页
  ui/pages/record.py 录屏页
  services/chat.py     快速对话服务（DeepSeek 直连，后台线程 + 信号）
  services/localplayer.py 本地音乐播放（miniaudio）
  services/recorder.py    录屏（mss + imageio-ffmpeg）
  bridge.py         读 DSH 桥接插件（余额/在线状态）
```

---

## 5. 动代码前必须知道的技术约定

### 5.1 中文源码一律用 node 写，不用 PowerShell
PowerShell 的 `Get-Content/Set-Content` 会按 GBK 读 UTF-8 中文，**静默毁掉全文件**。
统一做法：写一次性 `.mjs` 补丁脚本，用 `fs.readFileSync/writeFileSync`，规则：

1. 先探测 `\r\n`，统一成 `\n` 处理，写回时还原；
2. 每条替换**必须断言命中次数 == 1**，0 或 2 都直接抛错（防止改错位置或重复打补丁）；
3. 幂等：文件里已有标记注释就跳过；
4. 改完用内置 python 跑 `ast.parse` 校验语法；
5. 两份副本一起打，打印各自的换行模式和字节数。

### 5.2 Qt 侧的坑（都踩过）
- **不要在 `paintEvent` 里给 `painter()` 清底**：会擦穿玻璃层。要整窗重画用 `widgets.repaint_all(w)`。
- **类属性会遮蔽 QWidget 方法**：`Page.height` 这类类属性存在时，`widget.height()` 拿到的是属性值。
  取父控件尺寸用 `par.size()`，不要 `par.width()`。
- **`QWidget.render()` 把背景整块不透明画进目标**，不能用 alpha 判断形状；要判颜色就先把
  `page.grab()` 的结果合成到纯黑再取像素。
- **子控件越界绘制会被裁**：靠 `setGeometry` 放大（中心放大）可行，靠 `painter.scale` 超出自身矩形会被裁。
- 无头冒烟：`QT_QPA_PLATFORM=offscreen`，但必须 `poll.stop()` + `locks.add("pin")` + `expand()` + `pump()`，
  否则量到的是收起态尺寸；量内容用 `isl.stack.currentWidget()`。

### 5.3 布局网格（长工规则）
- 1 格 = `dev.grid_step`，当前 20 px。
- 顶部 4 格给导航：1 格留白 + 2 格导航 + 1 格留白，内容从 80 px 起。
- 按钮/容器到页面边缘 1 格，容器之间严格 1 格。
- 三档容器：3×3 圆点 60×60、3×7 胶囊 140×60、7×7 卡片 140×140。
- **整岛高度必须向上取整到 20 的倍数**（大鹏明确要求，已被他当缺陷提过一次）。
  页高由 `Page.content_height()` 算出后按 20 取整，再由 `island.expanded_size()` 叠加
  `PAD(12) + step(20) + nav_h + inset(80)` 后整体取整。

---

## 6. 已实现的页面机制（改页面时别破坏）

**卡片自适应高度（CARD_FIT）**：`base.py` 里 `auto_fit = True` 的页面每 320 ms 量一次可见子控件的
最大底边，按网格取整后 `set_height()`。当前只对**主页 / 用量 / 股票**三页启用；天气和录屏按大鹏
「先不动」的意见保持固定高度。新页面要接这个机制，只需在类里写 `auto_fit = True` 并保证都在
`self` 里排布（不要有未挂父的游离控件）。

**悬停动画**：`Hoverable` 统一处理。默认 `GROW = 0.0`（不缩放），`hover_boost = True` 时只提亮
（`a = max(a, 0.16 * hover) + 按下缩放 0.94`）。**带文字的按钮不要再开几何放大**——文字会被位图缩放糊掉，
大鹏明确否过。

**设置浮窗**：`SettingsPanel` 是独立工具窗（不是岛的子弹层），`show_below()` 里固定居中弹出。

---

## 7. 快速对话（本次新上）

`services/chat.py`：`ChatService.ask(prompt)` → 后台线程调 DeepSeek `chat/completions`，
`deepseek-chat` 失败自动退 `deepseek-flash`；信号 `replied(str)` / `failed(str)`。
Key 取法与用量页余额同一套来源（环境变量 / 应用侧凭据），**不要走 DSH 桥接插件**
（桥接只供状态和余额，是只读数据通道）。
主页 `ask_send` 点击 → 浮层从输入框上方冒出，最多 9 格高，点任意位置收起。

---

## 8. 已知未完成 / 下一步建议

1. 天气页、录屏页接 `auto_fit`（大鹏说「先不动，我看看现在的效果」，等他点头）。
2. 对话没有持久化：重启即丢历史；多轮上下文只在本次浮层内。
3. 设置浮窗的「位置记忆」开关只做了居中固定，未做「记住上次位置」。
4. `ui/pages/info.py` 里天气与股票两个类同文件，改动时注意别互相关联。
5. 打包安装（`packaging/windows.iss`）与改名后的安装包显示名还没重跑过一次完整构建（Task 003 已补图标与桌面快捷方式配置，Task 004 已将图标改为像素风，但本机未装 Inno Setup，尚未实跑构建）。

---

## 9. 交付前的自检清单

- [ ] 两份副本都改了吗？换行符还原了吗？
- [ ] 每条替换都断言命中 1 次了吗？
- [ ] `ast.parse` 过了吗？
- [ ] 重启后 pid 变了、日志 0 字节吗？
- [ ] 改动页面用 offscreen 探针量过几何/颜色吗（而不是「看着像对了」）？
- [ ] 涉及整岛高度时，取整到 20 的倍数了吗？
- [ ] 临时探针/截图/`.bak` 文件清理了吗？
