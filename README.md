# Wisland · Windows 液态灵动岛

贴在屏幕边缘的液态毛玻璃胶囊，悬停弹性展开。Windows 10 / 11，Python + PySide6。

<p align="center"><img src="docs/home.png" width="720"></p>

> 个人开发版（灵动小鲸 / Whisland）。下载、版本与更新见本仓库 Releases：
> https://github.com/Dallas52020/wisland/releases/latest

## 下载

发布页：<https://github.com/Dallas52020/wisland/releases/latest>

每个版本提供**四个下载包**，请先确认自己需要哪一个，避免下载错包：

| 类别 | 文件名（以最新版 v1.10.0 为例） | 是否包含运行环境 | 适用对象 |
| --- | --- | --- | --- |
| **1. 完整安装包** | `Whisland-1.10.0-windows-x64-setup.exe`（约 208 MB） | ✅ 软件本体 + `runtime/`（便携 Python 3.12.10 64 位与全部依赖）+ `models/` | 第一次使用的新用户；电脑上没有 Python 的用户（推荐） |
| **2. 软件本体安装程序** | `Whisland-1.10.0-windows-x64-software-setup.exe`（约 33 MB） | ❌ 不含 `runtime/` 与 `models/` | 已有兼容运行环境（覆盖升级），或准备自己安装 Python 的用户；双击 exe 自动安装，推荐 |
| **3. 绿色便携版** | `Whisland-1.10.0-windows-x64-portable.zip`（约 268 MB） | ✅ 软件本体 + `runtime/` + `models/`，解压即用 | 希望免安装使用、或需要便携目录的用户 |
| **4. 源码归档** | `Whisland-1.10.0-source.zip`（约 34 MB） | ❌ 不含 `runtime/` 与 `models/` | 开发者与准备从源码搭建运行环境的用户 |

**直接下载链接：**

- 完整安装包（推荐新用户）：<https://github.com/Dallas52020/wisland/releases/download/v1.10.0/Whisland-1.10.0-windows-x64-setup.exe>
- 软件本体安装程序（双击 exe 自动安装，不含运行环境）：<https://github.com/Dallas52020/wisland/releases/download/v1.10.0/Whisland-1.10.0-windows-x64-software-setup.exe>
- 绿色便携版（解压即用，含运行环境）：<https://github.com/Dallas52020/wisland/releases/download/v1.10.0/Whisland-1.10.0-windows-x64-portable.zip>
- 源码归档：<https://github.com/Dallas52020/wisland/releases/download/v1.10.0/Whisland-1.10.0-source.zip>
- 全部版本与历史附件：<https://github.com/Dallas52020/wisland/releases>

> v1.10.0「设置系统重构与稳定性更新」：完整安装包、绿色便携版均内置运行环境；已有 v1.9.x 或更早版本的用户可用 v1.10.0 软件本体安装程序覆盖安装，也可在 设置 → 系统 → 软件更新 中检查更新并下载安装。旧版本历史产物继续保留在对应 Release 中。

> ⚠️ 软件本体（安装程序或 `*_source.zip`）都不含运行环境：里面没有 `runtime\pythonw.exe`，直接双击 `启动小鲸.bat` 会失败。新用户请下载「完整安装包」或「绿色便携版」；已有运行环境的用户请参考下方「方式二」。

### 运行环境（软件本体包含什么、需要什么）

- **系统要求**：Windows 10 / 11 x64。
- **Python 与依赖**：软件本体依赖 **Python 3.12（64 位，实测 3.12.10；最低 3.10）**，以及 `requirements.txt` 里的依赖：`PySide6-Essentials>=6.8`、`psutil`、`httpx`、`pycaw`、`comtypes`、`winrt-runtime` 及 `winrt-Windows-*`、`numpy`、`SoundCard`、`soxr`、`sherpa-onnx`、`huggingface-hub`、`fugashi`、`unidic-lite`、`genanki`。
- **完整安装包**：已经把这些内容打包进 `runtime/` 目录（便携 Python 3.12.10 + 全部依赖），无需另外安装任何运行环境。
- **只下载软件本体包时**，运行环境有两种准备方式：
  1. **复用已有运行环境**：把软件本体包解压后，将内容覆盖到旧版完整包目录（保留 `config.json`、`data/`、`runtime/`、`models/`）；或把之前完整安装包里的 `runtime/`、`models/` 目录复制到软件本体包目录中，与 `启动小鲸.bat`、`run.pyw` 同级。
  2. **自己安装 Python 运行环境**：安装 Python 3.12（64 位）<https://www.python.org/downloads/windows/>，安装时勾选 **Add python.exe to PATH**；解压软件本体包后双击 `setup.bat`，脚本会自动创建 `.venv` 并安装 `requirements.txt`（PyPI 无法访问时自动改用清华镜像）；完成后双击 `wisland.vbs` 启动（它会调用 `.venv` 里的 Python）。
- **实时字幕模型**：不在任何压缩包内。第一次点「开始聆听」时自动下载日语识别模型（约 630 MB，可断点续传，连不上 Hugging Face 自动改用 hf-mirror）；也可以提前运行 `scripts\download_models.py` 下载。
- **首次运行前的配置要求**：不需要手动创建文件。首次启动会在程序目录自动生成 `config.json`（配置）与 `data/`（日志、任务、剪贴板缓存、录屏等，日志位于 `data/wisland.log`）。所有设置都有默认值即可直接使用；翻译 / 实时字幕的中文翻译需要 DeepSeek API Key 时，右键灵动岛 →「编辑配置」，填写 `config.json → translate.api_key`（其余可选项见下方「可选设置」）。升级时这两个位置会被保留。

## 安装与使用

### 方式一：完整安装包（推荐）

1. 下载 `Whisland-1.10.0-windows-x64-setup.exe`（约 208 MB，内置运行环境）并双击运行，按向导安装（默认目录 `%LOCALAPPDATA%\Programs\Wisland`）；安装程序会创建开始菜单与桌面快捷方式「灵动小鲸」。
2. 从开始菜单 / 桌面快捷方式启动，或直接运行安装目录中的 `启动小鲸.bat` / `wisland.vbs`。
3. 首次运行会自动生成 `config.json` 与 `data/`，无需其他配置。
4. 可选：开机自启在右键灵动岛 →「开机自启」中设置。

### 方式二：软件本体安装程序（仅程序与资源，不含运行环境）

仅适合**已有兼容运行环境**的用户；软件本体本身不包含运行环境，仍需按下方「运行环境」准备好 `runtime/` 或 `.venv`。

1. 下载 `Whisland-1.10.0-windows-x64-software-setup.exe` 并双击运行，按向导安装（默认目录 `%LOCALAPPDATA%\Programs\Wisland`，需要管理员权限时仅在安装到受保护目录时才会请求；普通用户目录安装无需管理员权限）。
2. 安装程序会把软件本体文件放入安装目录，并创建开始菜单 / 桌面快捷方式「灵动小鲸」；快捷方式通过 `wisland.vbs` 启动：如果安装目录或已有旧版目录里有 `runtime/`，会自动使用内置 Python；否则使用 `.venv`；两者都没有时会弹窗引导运行 `setup.bat`。
3. 升级旧版时直接运行新版安装程序覆盖安装即可，`config.json`、`data/`、`runtime/`、`models/` 不会被覆盖或删除。
4. **卸载**：安装目录内有清晰命名的 **`卸载程序.exe`**（双击即可运行；Windows「设置 → 应用」或开始菜单「卸载 灵动小鲸」也可启动同一卸载流程）。卸载会先确认「确定要卸载 灵动小鲸 吗？」，然后询问是否保留用户配置与数据（`config.json`、`data/`、`models/`）：选择「是」仅删除程序文件与运行环境，选择「否」一并删除配置与数据。卸载会自动关闭正在运行的灵动小鲸，清理程序文件、资源、缓存、桌面 / 开始菜单快捷方式、开机自启项与卸载注册信息，并在完成时提示是否还有需要手动删除的残留文件。

### 方式三：绿色便携版（解压即用，含运行环境）

1. 下载 `Whisland-1.10.0-windows-x64-portable.zip`（约 268 MB）并解压到路径中不含特殊字符的目录（例如 `D:\Wisland`）。
2. 双击文件夹里的 **`启动小鲸.bat`**（使用内置 `runtime\pythonw.exe`，无控制台窗口）或 `wisland.vbs` 启动。
3. 覆盖升级时先从托盘右键退出小鲸，解压新版并覆盖原目录（保留 `config.json`、`data/`、`runtime/`、`models/`），再重新启动。
4. 可选：创建桌面与开始菜单快捷方式，在解压目录运行 `.\runtime\python.exe scripts\install_shortcuts.py`；开机自启：右键灵动岛 →「开机自启」。

### 方式四：源码归档（自行搭建运行环境）

1. 安装 Python 3.12（64 位，勾选 Add python.exe to PATH）→ 解压 `Whisland-1.10.0-source.zip` → 双击 `setup.bat` 等待创建 `.venv` 并安装依赖 → 双击 `wisland.vbs` 启动。`启动小鲸.bat` 需要 `runtime/` 目录，只在完整安装包或已有运行环境时可用。
2. 首次运行配置要求与完整安装包相同：自动生成 `config.json` 和 `data/`，API Key 等按需在配置中填写。

### 包内目录结构

完整安装包 / 绿色便携版解压后（软件本体安装程序 = 去掉 `runtime/` 和 `models/` 后的其余部分；源码归档另含 `tests/`）：

```text
Whisland-1.10.0-portable/   # 绿色便携版解压根目录（完整安装包安装目录结构相同）
├─ 启动小鲸.bat          # 用内置 runtime/ 启动（完整安装包 / 便携版用）
├─ wisland.vbs           # 用 .venv 启动（软件本体包 + setup.bat 用）
├─ setup.bat             # 创建 .venv 并安装 requirements.txt（需要本机 Python 3.10+）
├─ run.pyw               # 程序入口
├─ requirements.txt      # Python 依赖清单（运行环境依赖）
├─ config.example.json   # 配置示例（实际 config.json 首次运行自动生成）
├─ runtime/              # 【仅完整安装包 / 便携版】便携 Python 3.12.10 + 全部依赖
├─ models/               # 【仅完整安装包 / 便携版】语音识别模型目录（模型首次使用时下载）
├─ wisland/              # 软件本体：界面、页面与服务代码
├─ assets/               # 图标与字体资源（含 assets/fonts 盈黑字体）
├─ scripts/              # 发布、下载、快捷方式等维护脚本
├─ docs/                 # 文档与效果图
├─ packaging/            # Windows 安装器打包脚本
├─ LICENSE / THIRD_PARTY_NOTICES.md / README.md
└─ data/                 # 【运行时自动生成】日志、任务、剪贴板缓存、录制文件等
```

- **完整安装包 / 绿色便携版** = 上表全部内容（含 `runtime/`、`models/`）。
- **软件本体安装程序** = 上表去掉 `runtime/`、`models/` 的全部内容（安装程序默认装到 `%LOCALAPPDATA%\Programs\Wisland`）。
- `config.json` 与 `data/` 不在任何下载包中，首次运行自动创建；安装程序与覆盖升级都会保留它们。
- `wisland.vbs` 启动顺序：目录中存在 `runtime\pythonw.exe` 时优先使用内置便携 Python（完整安装包 / 便携版 / 已装过运行环境的用户）；否则使用 `.venv`；都没有时引导运行 `setup.bat`。

### 卸载

程序是绿色软件，先在托盘右键菜单退出小鲸，然后直接删除解压出的程序文件夹即可。卸载前如需保留设置、任务清单、单词本或模型，请先备份 `config.json`、`data/` 和 `models/`。

### 从源码运行

1. 安装 **Python 3.12（64 位，最低 3.10）**：<https://www.python.org/downloads/windows/>
   （安装时勾选 **Add python.exe to PATH**）
2. 下载本项目源码（`git clone https://github.com/Dallas52020/wisland.git`），路径中不要有特殊字符。
3. 双击 **`setup.bat`**：自动创建 `.venv`、补齐 pip、安装 `requirements.txt`（PyPI 连不上时自动改用清华镜像），需要几分钟。
4. 双击 **`wisland.vbs`** 启动。还没运行过 `setup.bat` 时，它会提示并帮你运行。

创建桌面与开始菜单快捷方式：源码方式在项目根目录运行 `.\.venv\Scripts\python.exe scripts\install_shortcuts.py`（完整安装包使用 `.\runtime\python.exe scripts\install_shortcuts.py`）。

### 发布与更新（GitHub）

仓库：https://github.com/Dallas52020/wisland 。每更新一版发布：

```bat
.\runtime\python.exe scripts\release_github.py --message "本次更新要点"
```

脚本会计算运行环境（`runtime/`、`models/`、`requirements.txt`）指纹并自动选择发布方式：

- **环境未变化**：只构建并上传 `Whisland_<标签>_software.zip`（软件本体包，不含 `runtime/` 与 `models/`）和 `runtime_manifest.json`，不重复上传完整运行环境；完整安装包沿用 `runtime_manifest.json` 记录的基线版本（Release 说明与 README 会注明基线下载链接）。
- **环境有变化**：同时构建并上传 `Whisland_<标签>_software.zip`（软件本体包）与 `Whisland_<标签>.zip`（完整安装包 = 软件本体 + `runtime/` + `models/`），并把该版本登记为新的运行环境基线。
- 强制仅上传软件包用 `--software-only`；强制上传完整包用 `--full`；加 `--dry-run` 可只查看将采用的发布方式。发布标签示例：`--tag v1.10.0 --date 2026-12-28 --label v1.10.0_20261228`。
- Release 说明会自动写入「完整安装包 / 软件本体包 / 运行环境」三类说明与首次运行要求，与 README 的「下载」章节保持一致。

下载最新版：

```bat
.\runtime\python.exe scripts\fetch_latest.py --dest . --extract
```

脚本自动判断：目录已有 `runtime/` 时只下载最新软件包并覆盖；目录没有运行环境时，`--mode full`（或 auto 自动）会下载运行环境基线完整包并叠加最新软件包。`--mode software` 可只下载软件包；`--tag <tag>` 可指定预发布版本，`--dry-run` 只显示将下载的附件。

开机自启：右键灵动岛 → 开机自启。

卸载源码版时，先取消「开机自启」并从托盘退出。如果要保留设置、单词本或模型，先备份 `config.json`、`data` 和 `models`，然后删除解压出的项目文件夹。

## 功能

- **液态外形**：与屏幕边缘以表面张力相连；按住拖动会拉丝、断开，松手吸附到最近的边缘
- **收起态**：时间天气 / 小形象 / 正在播放，滚轮切换；开始播放音乐时自动显示**滚动歌词**（加宽显示完整一句，右侧可直接播放 / 暂停）；实时字幕时上日语、下中文两行显示；新消息、音量、股票提醒以动画浮现
- **灵动岛样式**：在 设置 → 外观 → 灵动岛样式 或右键菜单中切换「吸附 / 悬浮 / 极简细边」。极简细边收起后只留 4 个逻辑像素；使用「悬停展开」时，移到细边展开，移开自动收回。
- **小形象**：发光双眼，跟随鼠标，靠近时随机变换表情；按压会被挤歪
- **音乐**：支持网易云音乐、QQ 音乐、Spotify 和浏览器。优先显示网易云带时间轴的歌词及翻译，未匹配到时从 LRCLIB 查找同步歌词。
- **主页**：播放控制、展开方式、可穿透、静音、实时字幕、应用启动器
- **消息**：QQ / 微信 / 邮件 提醒（读取 Windows 通知与任务栏闪烁，不读消息内容）
- **股票**：A 股 / 港股 / 美股行情与分时（腾讯财经公开接口），点 + 搜索添加，右键删除
- **天气**：多城市，逐小时与 5 天预报（默认 Open-Meteo，无需 Key）
- **控制**：音量、亮度、WLAN、蓝牙（不读取 Wi-Fi 名称，因此不会触发 Windows 的位置访问）；检测到 Clash Verge 时显示代理控制
- **剪贴板**：最近 10 条文字 / 图片，点击复制
- **任务清单**：添加任务、勾选完成 / 取消完成、删除任务，数据保存在 `data/tasks.json`，页面高度随任务数量自动收放
- **录屏、截屏与录音**：录屏按钮保存 MP4 到 `data/recordings/`；截屏可通过 `Ctrl+Alt+A`、右键菜单、工作台「截图」胶囊或录屏页截屏按钮启动；新增麦克风录音按钮，保存 16-bit PCM WAV 到 `data/recordings/`
- **翻译**：日译中；实时字幕（系统声音 → 日语识别 → 翻译），滚轮上翻查看历史，点词查词，加入单词本并同步到 Anki
- **用量**：查看 DeepSeek API 账户余额、Wisland 文本翻译和实时字幕累计收到的输入与输出 token。计数从启用此版本起累积，只计入官方接口返回用量的请求。Codex 显示最近本机会话的 token，以及当前登录账户的剩余额度、重置时间和接口提供的点数。
- **主题**：深色 / 浅色 / 胭脂撞色 / 晴空渐变

操作：悬停展开（停在上次看的页面），鼠标离开收起；**双击**灵动岛切换「长关」（不再自动展开）；右键打开菜单（主题、展开方式、可穿透、编辑配置等）。

- **跨屏拖动**：从收起的胶囊或展开后的导航栏空白处按住拖动，在目标显示器上松手。灵动岛记住显示器、吸附边和位置。
- **显示页面**：右键灵动岛或托盘图标，打开「显示页面」勾选要保留的标签。取消股票页也会停止行情刷新和涨跌提醒。
- **唤醒窗口**：右键托盘图标，选择「唤醒灵动岛」或在「唤醒应用窗口」里选择任务栏窗口。已缩到托盘的应用可在 `apps.restore_hotkey` 配置进程名和该应用的显示窗口热键。

## 首次启动引导与默认设置

- **首次启动引导**：第一次打开（`config.json` 不存在、首次引导未完成、升级到新版本或恢复默认设置后），会自动弹出 4 步引导：欢迎与核心功能介绍 → 界面主题 / 灵动岛样式 / 展开方式（实时预览）→ 开机自启、快捷键、通知与数据位置 → 可选 DeepSeek API Key 与完成。每一步都提供「上一步 / 下一步 / 跳过 / 完成」；完成后写入 `config.json` 的 `onboarding.completed=true`、`onboarding.version` 与完成时间。
- **再次查看引导**：设置 → 系统 →「使用引导」可随时重新打开；设置 → 系统 →「恢复默认设置」会重置全部配置并重新进入引导（`data/` 中的任务、剪贴板、录制等用户数据保留）。
- **完整默认设置**：所有配置项都有默认值，未配置任何内容即可启动运行；完整清单、默认值与「用户可修改 / 高级设置 / 系统内部」分类见 [docs/SETTINGS_DEFAULTS.md](docs/SETTINGS_DEFAULTS.md)，`config.example.json` 与 `wisland/core/config.py` 的 `DEFAULTS` 保持一致。
- **设置预设 JSON 导入 / 导出**：设置 → 系统 →「预设导入 / 导出（JSON）」可把当前全部设置导出为带类型、版本与说明的 JSON 预设，在另一台设备导入后自动校验并应用（缺失项按默认值补齐，未知字段仅保留记录，设备路径按当前环境适配或提示重选）；导入前自动备份当前配置到 `data/config_backups/`，非法值 / 危险路径 / 格式损坏会拒绝导入且不破坏现有配置。

## 可选设置

配置文件是 `config.json`（首次启动自动生成；右键灵动岛 → 编辑配置，改完后右键 → 重新加载配置）。

| 功能 | 需要什么 |
| --- | --- |
| 翻译、实时字幕的中文翻译 | DeepSeek API Key → `translate.api_key` |
| Codex 额度 | 登录本机 Codex 桌面应用或 CLI，选择要查询的工作区账户，打开「用量」或点刷新 |
| 实时字幕的日语识别 | 无需设置：第一次点「开始聆听」会自动下载识别模型（约 630 MB，可断点续传，连不上 Hugging Face 时自动改用 hf-mirror 镜像） |
| 点词查词的词典 | 在安装目录运行 `.\runtime\python.exe scripts\download_models.py --dict`；源码版使用 `.\.venv\Scripts\python.exe scripts\download_models.py --dict` |
| 天气用 OpenWeather | `weather.api_key`（留空则使用 Open-Meteo） |
| 自选股 | 股票页点 **+** 搜索添加，或编辑 `stocks.watchlist` |
| 邮件未读提醒（不开 Thunderbird） | `mail.imap` 里填 IMAP 授权码 |
| 同步到 Anki | 安装 Anki 插件 AnkiConnect |

## 常见问题

- **双击 vbs 报错 80070002 / 没反应 / No module named 'PySide6'**：依赖没装进 `.venv`，运行 `setup.bat`（不要用全局的 `pip install`）；还不行就删掉 `.venv` 文件夹再运行一次。日志在 `data\wisland.log`。
- **实时字幕没反应**：第一次使用要先下载模型，按钮旁会显示下载进度；下载失败时检查网络 / 代理后再点一次，会接着下载。没有填 DeepSeek Key 时只显示日语、不翻译。
- **setup.bat 提示找不到 Python**：装 Python 时没勾选 Add to PATH；重新运行安装程序选 Modify 勾上即可。
- **没显示正在播放 / 没有歌词**：网易云无需设置（读取它的本地日志）；QQ 音乐需在 设置 → 常规设置 中勾选「显示系统媒体传输控制(SMTC)」。没有接入系统媒体控件的播放器，播放按钮会改发键盘媒体键。同步歌词取决于网易云和 LRCLIB 是否收录了匹配版本。
- **不想自动切到音乐 / 不要歌词**：`config.json → media.auto_show` / `media.lyrics` 改为 false。
- **蓝牙磁贴是灰色**：电脑没有蓝牙适配器或驱动不支持系统开关，点击会打开系统蓝牙设置。
- **热键无效**：可能被其他软件占用，在 `config.json → hotkeys` 里改。

## 效果图

<p align="center">
<img src="docs/compact_clock.png" height="56">&nbsp;
<img src="docs/compact_music.png" height="56">&nbsp;
<img src="docs/compact_pet.png" height="56">
</p>

<p align="center"><img src="docs/expressions.png" width="860"></p>

<p align="center"><img src="docs/subtitles.png" width="600"></p>

<p align="center">
<img src="docs/theme_light.png" width="280">
<img src="docs/theme_rouge.png" width="280">
<img src="docs/theme_sky.png" width="280">
</p>

---

实时字幕与单词本流水线移植自 [YishengTranslator-White](https://github.com/kayson-39/YishengTranslator-White)（MIT）。MIT License.
