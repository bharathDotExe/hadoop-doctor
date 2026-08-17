; HadoopDoctor.iss — Inno Setup 6 installer script
; To build: install Inno Setup 6 from https://jrsoftware.org/isinfo.php
;            then run:  ISCC.exe HadoopDoctor.iss

#define AppName    "Hadoop Doctor"
#define AppVersion "1.0.0"
#define AppPublisher "Hadoop Doctor"
#define AppURL     "https://github.com/your-repo/hadoop-doctor"
#define AppExeName "HadoopDoctor.exe"
#define DistDir    "dist\HadoopDoctor"

[Setup]
AppId={{E3A7B4C2-1F2D-4A3E-9B5C-6D7E8F9A0B1C}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={autopf}\HadoopDoctor
DefaultGroupName={#AppName}
AllowNoIcons=yes
; Require admin so installer can write to Program Files
PrivilegesRequired=admin
OutputDir=installer
OutputBaseFilename=HadoopDoctor-Setup-v{#AppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupIconFile=
UninstallDisplayIcon={app}\{#AppExeName}
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.19041

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";     Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; OnlyBelowVersion: 6.1; Check: not IsAdminInstallMode

[Files]
; Bundle entire PyInstaller dist folder
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}";         Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}";   Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove runtime files created next to exe
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\reports"
Type: files;          Name: "{app}\hadoop-doctor-state.json"

[Code]
// Minimum requirements check at install time
function InitializeSetup(): Boolean;
var
  Ver: TWindowsVersion;
begin
  GetWindowsVersionEx(Ver);
  if (Ver.Major < 10) or ((Ver.Major = 10) and (Ver.Build < 19041)) then
  begin
    MsgBox('Hadoop Doctor requires Windows 10 version 2004 (Build 19041) or later.'#13#10 +
           'Please update Windows and try again.', mbError, MB_OK);
    Result := False;
  end else
    Result := True;
end;
