; Panoptes installer for Windows (Inno Setup 6.3 or later).
; packaging/build_bundle.py compiles it after building the ready-to-run folder:
;   ISCC /DAppVersion=1.4.1 /DArch=x64 /DSource=dist\Panoptes /DOutDir=dist /DIcon=packaging\panoptes.ico panoptes.iss
; It installs for the current user only (no administrator prompt) and keeps cases and settings in
; %USERPROFILE%\.panoptes, which uninstalling leaves alone.

#ifndef Arch
  #define Arch "x64"
#endif

[Setup]
AppId={{44FF9ADB-A932-4807-AF9B-D45FF922BA15}
AppName=Panoptes
AppVersion={#AppVersion}
AppVerName=Panoptes {#AppVersion}
AppPublisher=Terrint Creations
AppPublisherURL=https://www.panoptes.terrint.com
AppSupportURL=https://github.com/Terrint-Creations/Panoptes/issues
AppUpdatesURL=https://www.panoptes.terrint.com/#download
AppCopyright=Free software under the GNU GPL v3.0 or later
DefaultDirName={autopf}\Panoptes
DefaultGroupName=Panoptes
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
LicenseFile={#Source}\LICENSE.txt
OutputDir={#OutDir}
OutputBaseFilename=Panoptes-Setup-windows-{#Arch}
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\Panoptes.exe
UninstallDisplayName=Panoptes
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
CloseApplications=yes
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

[Tasks]
Name: "desktopicon"; Description: "Put Panoptes on the Desktop"
Name: "addtopath"; Description: "Let me type panoptes-cli in any terminal (adds Panoptes to PATH)"; Flags: unchecked

[InstallDelete]
; An update replaces the bundled runtime completely, so files from an older version can't linger.
Type: filesandordirs; Name: "{app}\runtime"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Excludes: "Add shortcuts.cmd"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Panoptes"; Filename: "{app}\Panoptes.exe"; Comment: "The many-eyed OSINT tool"
Name: "{autodesktop}\Panoptes"; Filename: "{app}\Panoptes.exe"; Comment: "The many-eyed OSINT tool"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NotOnPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\Panoptes.exe"; Description: "Open Panoptes now"; Flags: nowait postinstall skipifsilent

[Code]
function NotOnPath(Dir: string): Boolean;
var
  Path: string;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Path) then
    Path := '';
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Path, Dir: string;
  P: Integer;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Path) then
    exit;
  Dir := ExpandConstant('{app}');
  P := Pos(';' + Uppercase(Dir), Uppercase(Path));
  if P > 0 then
  begin
    Delete(Path, P, Length(Dir) + 1);
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Path);
  end;
end;
