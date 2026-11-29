; Wolf Code Windows setup (Inno Setup 6.3+).
; Built by scripts\build.ps1:  iscc /DAppVersion=0.1.0 packaging\WolfCode.iss
; Installs per user by default (no admin prompt); the user can choose all users in the wizard.
; Keep AppId the same in every release so new versions upgrade the old one.
; Artwork (windows\*.bmp, icons\*) comes from scripts\make_icons.py.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{1154058D-5C81-432B-830A-86D0AF53B6D3}
AppName=Wolf Code
AppVersion={#AppVersion}
AppVerName=Wolf Code {#AppVersion}
AppPublisher=Dax Patel
AppPublisherURL=https://github.com/daxpatel235/Wolf-Code
AppSupportURL=https://github.com/daxpatel235/Wolf-Code/issues
AppUpdatesURL=https://github.com/daxpatel235/Wolf-Code/releases
AppCopyright=Copyright (c) 2026 Dax Patel. MIT License.
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Dax Patel
VersionInfoDescription=Wolf Code setup
DefaultDirName={autopf}\Wolf Code
DefaultGroupName=Wolf Code
DisableProgramGroupPage=yes
; The license page: the user must accept the MIT License to continue.
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=WolfCode-{#AppVersion}-x64-setup
SetupIconFile=icons\wolfcode.ico
WizardImageFile=windows\wizard-164.bmp,windows\wizard-328.bmp
WizardSmallImageFile=windows\wizard-small-55.bmp,windows\wizard-small-110.bmp
UninstallDisplayIcon={app}\WolfCode.exe
UninstallDisplayName=Wolf Code
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; The app folder from PyInstaller; build.ps1 also puts LICENSE.txt and THIRD_PARTY_NOTICES.md in it.
Source: "..\dist\WolfCode\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; AppUserModelID matches backend/window_chrome.py, so the taskbar groups the window with its shortcut.
Name: "{autoprograms}\Wolf Code"; Filename: "{app}\WolfCode.exe"; AppUserModelID: "DaxPatel.WolfCode"
Name: "{autodesktop}\Wolf Code"; Filename: "{app}\WolfCode.exe"; AppUserModelID: "DaxPatel.WolfCode"; Tasks: desktopicon

[Run]
Filename: "{app}\WolfCode.exe"; Description: "{cm:LaunchProgram,Wolf Code}"; Flags: nowait postinstall skipifsilent
