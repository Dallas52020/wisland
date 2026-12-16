[Setup]
AppId={{AC875173-B628-420D-9BD5-CE4CA81AF3F9}
AppName=灵动小鲸
AppVersion={#AppVersion}
AppPublisher=灵动小鲸
AppPublisherURL=https://github.com/AsamiAkito/wisland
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
OutputDir={#OutputDir}
OutputBaseFilename=Whisland-{#AppVersion}-windows-x64-setup
UninstallDisplayName=灵动小鲸
UninstallDisplayIcon={app}\assets\whisland.ico
SetupIconFile={#Payload}\assets\whisland.ico
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\灵动小鲸"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\run.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\whisland.ico"
Name: "{autodesktop}\灵动小鲸"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\run.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\whisland.ico"; Tasks: desktopicon
Name: "{group}\卸载 灵动小鲸"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\run.pyw"""; WorkingDir: "{app}"; Description: "启动 灵动小鲸"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
#include CleanupRules

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RunKey, Command, Expected: String;
begin
  if CurUninstallStep = usUninstall then begin
    RunKey := 'Software\Microsoft\Windows\CurrentVersion\Run';
    Expected := ExpandConstant('"{app}\runtime\pythonw.exe" -B "{app}\run.pyw"');
    if RegQueryStringValue(HKCU, RunKey, 'wisland', Command) then
      if CompareText(Command, Expected) = 0 then
        RegDeleteValue(HKCU, RunKey, 'wisland');
  end;
end;
