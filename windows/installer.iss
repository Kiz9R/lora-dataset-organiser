; The release builder supplies AppVersion, Payload and BrandIcon.
#define AppName "LoRA Dataset Organiser"
#define AppExe AppName + ".exe"

[Setup]
; Keep this identifier stable across upgrades.
AppId=Kiz9R.LoRADatasetOrganiser
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
AppPublisher=Kiz9R
AppPublisherURL=https://github.com/Kiz9R/lora-dataset-organiser
AppUpdatesURL=https://github.com/Kiz9R/lora-dataset-organiser/releases
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
SetupIconFile={#BrandIcon}
UninstallDisplayIcon={app}\{#AppExe}
OutputBaseFilename=LoRA-Dataset-Organiser-Setup-{#AppVersion}
WizardStyle=modern dynamic
Compression=zip
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Only the bundled executable belongs to Setup. Workspace data lives elsewhere.
Source: "{#Payload}"; DestDir: "{app}"; DestName: "{#AppExe}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
