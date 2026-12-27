; 灵动小鲸（Whisland）软件本体安装程序（不含运行环境）
; 仅包含软件程序、资源文件与配置示例；runtime/ 与 models/ 不打包，
; 快捷方式通过 wisland.vbs 启动：已有 runtime 时优先使用内置 Python，否则使用 .venv / 引导 setup.bat。

[Setup]
AppId={{AC875173-B628-420D-9BD5-CE4CA81AF3F9}
AppName=灵动小鲸
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
AppPublisher=灵动小鲸
AppPublisherURL=https://github.com/Dallas52020/wisland
DefaultDirName={localappdata}\Programs\Wisland
DefaultGroupName=灵动小鲸
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AllowNoIcons=yes
DisableProgramGroupPage=no
Compression=lzma2/fast
SolidCompression=yes
RestartApplications=no
AppMutex=Whisland_SingleInstance_Mutex
CloseApplications=force
Uninstallable=yes
OutputDir={#OutputDir}
OutputBaseFilename=Whisland-{#AppVersion}-windows-x64-software-setup
UninstallDisplayName=灵动小鲸
UninstallDisplayIcon={app}\assets\whisland.ico
SetupIconFile={#Payload}\assets\whisland.ico
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\灵动小鲸"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\wisland.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\whisland.ico"
Name: "{autodesktop}\灵动小鲸"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\wisland.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\whisland.ico"; Tasks: desktopicon
Name: "{group}\卸载 灵动小鲸"; Filename: "{app}\卸载程序.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\whisland.ico"

[Run]
Filename: "{sys}\wscript.exe"; Parameters: """{app}\wisland.vbs"""; WorkingDir: "{app}"; Description: "启动 灵动小鲸"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
#include CleanupRules

#include "uninstall_common.iss"
