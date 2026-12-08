; Inno Setup script: one Setup.exe that copies the application and runs installer\install.ps1, which installs
; Python 3.12, Ollama and the AI models when they are missing. Build it with installer\build-setup.ps1.
; Per-user install (no admin rights) into %LOCALAPPDATA%, so the database and documents under {app}\data are writable.

#define AppName "Building Value Discovery"
#define AppVersion "1.8.6"
#define PowerShell "{sys}\WindowsPowerShell\v1.0\powershell.exe"
#define Hidden "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File"

[Setup]
AppId={{6F1C2B7E-4D7A-4E8B-9B57-2C1E5B0F8A31}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
DefaultDirName={localappdata}\BuildingValueDiscovery
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=BuildingValueDiscovery-Setup-{#AppVersion}
SetupIconFile=bvd.ico
UninstallDisplayIcon={app}\installer\bvd.ico
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no

[Messages]
WelcomeLabel2=This installs [name/ver] on your computer.%n%nIt also installs what the application needs when it is missing: Python 3.12, Ollama (the local AI), the AI models and Chromium for PDF reports. The models are large downloads (about 5 GB, or 22 GB on computers with a large GPU), so keep the computer online.%n%nAt the end the installer starts the application once and checks the database, the AI connection, OCR and PDF reports. The application opens in its own window; closing the window closes the application.%n%nNothing you upload leaves this computer.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "ocr"; Description: "Install Tesseract OCR to read scanned PDFs (asks for admin rights)"; GroupDescription: "Optional:"
Name: "demo"; Description: "Allow loading the demonstration building"; GroupDescription: "Optional:"; Flags: unchecked
Name: "network"; Description: "Allow other applications on the network to connect, with an API key (asks for admin rights to open the firewall)"; \
  GroupDescription: "Optional:"; Flags: unchecked

[Files]
Source: "..\backend\*"; DestDir: "{app}\backend"; Flags: recursesubdirs createallsubdirs ignoreversion; \
  Excludes: "\.env,\.venv,\_dev,\tests,\storage,\uploads,\scripts,__pycache__,*.pyc,.mypy_cache,.pytest_cache,.ruff_cache,.coverage,*.db,*.db-shm,*.db-wal"
Source: "..\frontend\*"; DestDir: "{app}\frontend"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "common.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "install.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "repair_legacy_reports.py"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "verify_default_matrix.py"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "start.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "stop.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "uninstall.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "firewall.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "bvd.ico"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "..\Install.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Start.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Stop.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Uninstall.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\*"; DestDir: "{app}\docs"; Flags: recursesubdirs ignoreversion
; Ship only default matrices — not client energy/manual PDFs (those stay gitignored / local).
Source: "..\samples\defaults\*"; DestDir: "{app}\samples\defaults"; Flags: recursesubdirs createallsubdirs ignoreversion; \
  Excludes: "*.tmp,~$*"
Source: "..\samples\BMS_Points.xlsx"; DestDir: "{app}\samples"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\start.ps1"""; \
  WorkingDir: "{app}"; IconFilename: "{app}\installer\bvd.ico"; Comment: "Start {#AppName}"
Name: "{autoprograms}\Stop {#AppName}"; Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\stop.ps1"""; \
  WorkingDir: "{app}"; IconFilename: "{app}\installer\bvd.ico"; Comment: "Stop {#AppName}"
Name: "{autoprograms}\Repair {#AppName}"; Filename: "{app}\Install.bat"; Parameters: "-NoShortcut"; \
  WorkingDir: "{app}"; IconFilename: "{app}\installer\bvd.ico"; Comment: "Re-check Python, Ollama and the AI models"
Name: "{autoprograms}\{#AppName} connection details"; Filename: "{sys}\notepad.exe"; Parameters: """{app}\runtime\connection.txt"""; \
  Comment: "URL and API key for other applications"; Tasks: network
Name: "{autodesktop}\{#AppName}"; Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\start.ps1"""; \
  WorkingDir: "{app}"; IconFilename: "{app}\installer\bvd.ico"; Comment: "Start {#AppName}"; Tasks: desktopicon

[Run]
Filename: "{#PowerShell}"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\install.ps1"" -NoShortcut -NoLaunch {code:InstallOptions}"; \
  StatusMsg: "Installing Python, Ollama, the AI models, the PDF engine and the application, then testing it. The AI models are large downloads; this can take a while..."; \
  Flags: waituntilterminated
Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\start.ps1"""; WorkingDir: "{app}"; \
  Description: "Start {#AppName} now"; Flags: postinstall nowait skipifsilent runhidden

[UninstallRun]
Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\stop.ps1"""; Flags: runhidden waituntilterminated; RunOnceId: "StopApp"
Filename: "{#PowerShell}"; Parameters: "{#Hidden} ""{app}\installer\firewall.ps1"" -Remove"; Flags: runhidden waituntilterminated; \
  RunOnceId: "RemoveFirewallRule"

[UninstallDelete]
; the Python environment, settings, logs and Python's bytecode caches; the data folder is removed only if the user
; agrees (see [Code])
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\backend"

[Code]
function InstallOptions(Param: String): String;
begin
  Result := '';
  if not WizardIsTaskSelected('ocr') then Result := Result + ' -SkipOcr';
  if WizardIsTaskSelected('demo') then Result := Result + ' -EnableDemo';
  if WizardIsTaskSelected('network') then Result := Result + ' -AllowNetwork' else Result := Result + ' -LocalOnly';
end;

{ an update replaces the files of a running server, so stop it first }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\installer\stop.ps1')) then
    Exec(ExpandConstant('{#PowerShell}'), ExpandConstant('{#Hidden} "{app}\installer\stop.ps1"'), '', SW_HIDE,
      ewWaitUntilTerminated, ResultCode);
end;

{ a silent uninstall always keeps the data }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent and DirExists(ExpandConstant('{app}\data')) then
    if SuppressibleMsgBox('Also delete your buildings, documents and reports (' + ExpandConstant('{app}\data') + ')?' + #13#10#13#10 +
              'Choose No to keep them for a later reinstall.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{app}\data'), True, True, True);
end;




