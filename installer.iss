; Inno Setup 安装包脚本（可选）。
; 构建机安装 Inno Setup 6 后执行：ISCC.exe installer.iss
; 产物：WebCrawler\installer\WebCrawler-setup-1.35.0.exe

#define MyAppName "网页爬虫"
#define MyAppVersion "1.35.0"
#define MyAppPublisher "WebCrawler"
#define MyAppExeName "WebCrawler.exe"

[Setup]
AppId={{5F0F6B7A-6F2E-4C8C-9A63-3AF5C1B2D8A7}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\WebCrawler
DefaultGroupName={#MyAppName}
OutputDir=WebCrawler\installer
OutputBaseFilename=WebCrawler-setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
SetupIconFile=assets\theme\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加图标:"; Flags: unchecked

[Files]
Source: "WebCrawler\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "WebCrawler\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "WebCrawler\config\*"; DestDir: "{app}\config"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "WebCrawler\examples\*"; DestDir: "{app}\examples"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "WebCrawler\assets\*"; DestDir: "{app}\assets"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "WebCrawler\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs
; 用户数据（settings.json / data）不打包：安装后首次启动会生成

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
