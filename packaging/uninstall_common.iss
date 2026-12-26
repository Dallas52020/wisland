; 灵动小鲸安装 / 卸载共用：中文消息 + 卸载清理逻辑（由 software.iss 与 windows.iss #include）
; UNINSTALL_UPGRADE:
; - 卸载程序（卸载程序.exe 启动 unins000.exe）：先确认「确定要卸载灵动小鲸吗？」，再提示是否保留用户配置与数据
; - 始终清理程序文件、运行环境（runtime\）、缓存与 pycache（Inno 自动清理安装文件 + CleanupRules）
; - 保留配置时保留 config.json / config.backup.json / data\ / models\；否则一并删除
; - 清理 HKCU 开机自启注册项（仅当指向本安装目录）、关闭正在运行的灵动小鲸、删除快捷方式与卸载注册项（Inno 自带）

[Messages]
UninstallAppTitle=卸载 灵动小鲸
UninstallAppFullTitle=卸载 灵动小鲸
ConfirmUninstall=确定要卸载 灵动小鲸 吗？%n%n卸载将移除软件主程序、资源文件、快捷方式与注册信息。%n%n点击「是」继续卸载，点击「否」取消。
UninstallStatusLabel=正在卸载 灵动小鲸，请稍候…
FinishedLabel=卸载完成。
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonCancel=取消
ButtonOK=确定

[Code]
var
  KeepUserData: Boolean;

function AppDir(): String;
begin
  Result := ExpandConstant('{app}');
end;

function UserDataExists(): Boolean;
begin
  Result := FileExists(AppDir() + '\config.json')
         or FileExists(AppDir() + '\config.backup.json')
         or DirExists(AppDir() + '\data')
         or DirExists(AppDir() + '\models');
end;

function PathContainsInstallDir(Command: String): Boolean;
begin
  Result := Pos(LowerCase(AppDir()), LowerCase(Command)) > 0;
end;

procedure StopRunningApp();
var
  ResultCode: Integer;
  Cmd: String;
  SafeDir: String;
begin
  if not CheckForMutexes('Whisland_SingleInstance_Mutex') then Exit;
  SafeDir := AppDir();
  StringChangeEx(SafeDir, '''', '''''', True);
  Cmd := 'Get-CimInstance Win32_Process | Where-Object { $_.Name -match ''pythonw?\.exe'' -and $_.CommandLine -like ''*' + SafeDir + '\run.pyw*'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }';
  Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "' + Cmd + '"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(300);
end;

procedure RemoveUserData();
begin
  DeleteFile(AppDir() + '\config.json');
  DeleteFile(AppDir() + '\config.backup.json');
  DelTree(AppDir() + '\data', True, True, True);
  DelTree(AppDir() + '\models', True, True, True);
  DelTree(AppDir() + '\runtime', True, True, True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RunKey, Command: String;
  Response: Integer;
begin
  if CurUninstallStep = usUninstall then begin
    StopRunningApp();
    // 清理开机自启注册项（仅当指向本安装目录，避免误删其它安装的启动项）
    RunKey := 'Software\Microsoft\Windows\CurrentVersion\Run';
    if RegQueryStringValue(HKCU, RunKey, 'wisland', Command) then
      if PathContainsInstallDir(Command) then
        RegDeleteValue(HKCU, RunKey, 'wisland');
    // 提示是否保留用户配置与数据（交互默认「是」保留；静默卸载默认清理，方便自动化测试）
    KeepUserData := False;
    if UserDataExists() then begin
      Response := SuppressibleMsgBox(
        '检测到用户配置与数据（config.json、data\、models\）。' + #13#10#13#10 +
        '是：保留配置与用户数据，仅删除程序文件' + #13#10 +
        '否：一并删除配置与用户数据' + #13#10#13#10 +
        '程序文件、运行环境（runtime\）、快捷方式与注册信息都会被清理。',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON1, IDNO);
      KeepUserData := (Response = IDYES);
    end;
    if not KeepUserData then
      RemoveUserData();
  end;

  if CurUninstallStep = usPostUninstall then begin
    if KeepUserData and UserDataExists() then begin
      SuppressibleMsgBox(
        '卸载完成。' + #13#10#13#10 +
        '已按你的选择保留用户配置与数据，以下残留文件需要手动删除（如不再需要）：' + #13#10 +
        '  ' + AppDir() + '\config.json' + #13#10 +
        '  ' + AppDir() + '\data\' + #13#10 +
        '  ' + AppDir() + '\models\' + #13#10#13#10 +
        '程序文件、运行环境、快捷方式与注册信息已清理。',
        mbInformation, MB_OK, IDOK);
    end else begin
      SuppressibleMsgBox(
        '卸载完成。' + #13#10#13#10 +
        '程序文件、资源文件、配置与缓存、快捷方式及注册信息已清理。' + #13#10 +
        '若安装目录仍有残留文件（例如被占用或权限不足无法删除），请在关闭占用程序后手动删除：' + #13#10 +
        '  ' + AppDir(),
        mbInformation, MB_OK, IDOK);
    end;
  end;
end;
