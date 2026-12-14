; Inno Setup Script for Smart Committer (Kennny7 Microservices)
; Builds a Windows .exe installer with automatic PATH registration and smc alias.

#define MyAppName "Smart Committer"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "Kennny7 Microservices"
#define MyAppURL "https://github.com/Kennny7/smart-committer"
#define MyAppExeName "smart-committer.exe"

[Setup]
AppId={{7B8C3D12-5A4F-4E9B-8E2D-3C1F9A0E4D55}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\..\dist
OutputBaseFilename=SmartCommitter-Setup-v{#MyAppVersion}
SetupIconFile=..\..\assets\smart-committer-icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesEnvironment=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "addtopath"; Description: "Add Smart Committer (smart-committer and smc) to your PATH (recommended)"; GroupDescription: "System Integration:"

[Files]
Source: "..\..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\dist\smc.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\assets\smart-committer-icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName} Microservice Server"; Filename: "{app}\{#MyAppExeName}"; Parameters: "serve"; IconFilename: "{app}\smart-committer-icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Code]
function NeedsAddPath(Param: string): boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;
