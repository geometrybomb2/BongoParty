#ifndef MyAppVersion
  #define MyAppVersion "0.7.0"
#endif

[Setup]
AppId={{8E4C7A2D-5B91-4F63-9A1E-3D7C8B4F2A10}
AppName=BongoParty
AppVersion={#MyAppVersion}
AppPublisher=BongoParty
AppPublisherURL=https://github.com/geometrybomb2/BongoParty
AppSupportURL=https://github.com/geometrybomb2/BongoParty/releases
AppUpdatesURL=https://github.com/geometrybomb2/BongoParty/releases
DefaultDirName={autopf}\BongoParty
DefaultGroupName=BongoParty
AllowNoIcons=yes
LicenseFile=..\LICENSE
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=BongoParty-Setup-x64
SetupIconFile=assets\bongoparty.ico
UninstallDisplayIcon={app}\BongoParty.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=*.exe
RestartApplications=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\BongoParty\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "installed.flag"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\BongoParty"; Filename: "{app}\BongoParty.exe"
Name: "{autodesktop}\BongoParty"; Filename: "{app}\BongoParty.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\BongoParty.exe"; Description: "{cm:LaunchProgram,BongoParty}"; Flags: nowait postinstall skipifsilent runascurrentuser shellexec
Filename: "{app}\BongoParty.exe"; Flags: nowait skipifnotsilent runascurrentuser shellexec
