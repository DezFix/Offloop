; Установщик Offloop для Windows. Права администратора не нужны.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6D0C6C0B-6E0B-4B6B-9B5E-0FF100B0A001}
AppName=Offloop
AppVersion={#Version}
AppPublisher=Offloop
DefaultDirName={localappdata}\Programs\Offloop
DefaultGroupName=Offloop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
SetupIconFile=offloop.ico
UninstallDisplayIcon={app}\Offloop.exe
OutputDir=..\dist
OutputBaseFilename=Offloop-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
; после установки Проводник перечитывает картинки ярлыков, иначе показывает старые
ChangesAssociations=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Offloop\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"
; Windows помнит картинку по имени файла: сменится логотип, смени и имя
Source: "offloop.ico"; DestDir: "{app}"; DestName: "logo-2.ico"; Flags: ignoreversion

[Icons]
Name: "{group}\Offloop"; Filename: "{app}\Offloop.exe"; IconFilename: "{app}\logo-2.ico"
Name: "{autodesktop}\Offloop"; Filename: "{app}\Offloop.exe"; IconFilename: "{app}\logo-2.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Offloop.exe"; Description: "{cm:LaunchProgram,Offloop}"; Flags: nowait postinstall skipifsilent
; обновление из самого приложения: после тихой установки открыть его снова
Filename: "{app}\Offloop.exe"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;
