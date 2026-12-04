; Script de instalación para PaperDock (100% Offline)
#define MyAppName "PaperDock"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "PaperDock Local"
#define MyAppExeName "PaperDock.exe"
#define SourceDir "..\release_paperdock"

[Setup]
AppId={{8F4A9C21-3B7E-4D12-9A65-2E8C1F04D9B1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
SetupIconFile=paperdock.ico
UninstallDisplayIcon={app}\PaperDock.exe
; Carpeta y nombre del instalador resultante
OutputDir=..\installer_output
OutputBaseFilename=PaperDock_Setup_v{#MyAppVersion}
; Compresión máxima para reducir el peso de RapidOCR + .NET Self-Contained
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkablealone

[Files]
; Copia recursivamente todo el contenido de release_paperdock (PaperDock.exe, _internal\, bin\scan_worker.exe, etc.)
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; Asegura que el usuario estándar pueda guardar cambios en scanners.json y workspaces.json sin pedir permisos de Administrador
Name: "{app}"; Permissions: users-modify

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent