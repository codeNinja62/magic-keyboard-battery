; Double-click, and the app opens: no questions, no administrator. build.py runs this with /DVersion=.
[Setup]
AppId=SugmaBoard
AppName=Sugma Board
AppVersion={#Version}
AppVerName=Sugma Board
AppPublisher=Sugma Board
AppPublisherURL=https://github.com/codeNinja62/sugma-board
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Sugma Board
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
CloseApplications=no
WizardStyle=modern
SetupIconFile=build\app.ico
UninstallDisplayIcon={app}\SugmaBoard.exe
OutputDir=dist
OutputBaseFilename=SugmaBoardSetup
Compression=lzma2
SolidCompression=yes

[InstallDelete]
; an older version's parts, so none are left behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "build\SugmaBoard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\Sugma Board"; Filename: "{app}\SugmaBoard.exe"; Comment: "Battery and keys for Magic Keyboard"

[Run]
Filename: "{app}\SugmaBoard.exe"; Parameters: "--show"; Flags: nowait; Check: not WizardSilent

[UninstallRun]
; quits the app, turns the two keys off (Windows asks for permission if they are on), and waits
Filename: "{app}\SugmaBoard.exe"; Parameters: "--uninstall"; RunOnceId: "LeaveAsItWas"

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\MagicKeyboard"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  // updating: the running app quits first, so its files can be replaced
  if FileExists(ExpandConstant('{app}\SugmaBoard.exe')) then
    Exec(ExpandConstant('{app}\SugmaBoard.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
