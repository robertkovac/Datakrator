; Inno Setup – the installer of Datakrator (Windows). Packs dist\Datakrator (PyInstaller, datakrator-desktop.spec).
;   iscc /DAppVersion=1.56.0 tools\packaging\datakrator.iss        → dist\Datakrator-Setup-1.56.0.exe
; Optional: tools\packaging\MicrosoftEdgeWebview2Setup.exe (the WebView2 bootstrapper of Microsoft) – put in the
; installer and run when the WebView2 Runtime is missing (else the program uses Edge in app mode).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Datakrator"
#define AppExe "Datakrator.exe"
#define Root "..\.."
#if FileExists(AddBackslash(SourcePath) + "MicrosoftEdgeWebview2Setup.exe")
  #define WithWebView2Bootstrapper
#endif

; the Firebird kit is built in when dist\firebird is there (tools/packaging/make_fbkit.py)
#if DirExists(AddBackslash(SourcePath) + Root + "\dist\firebird")
  #define WithFirebirdKit
#endif

[Setup]
AppId={{8E1F4C2A-5B7D-4E39-9A61-3C0D2F7B9E45}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Robert Kovač
AppCopyright=© 2026 Robert Kovač
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; for all users (administrator) or only for me – the user chooses
PrivilegesRequired=lowest
; dialog: the user chooses (for me / for all users); commandline: /ALLUSERS or /CURRENTUSER for a quiet installation
PrivilegesRequiredOverridesAllowed=commandline dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Root}\dist
OutputBaseFilename=Datakrator-Setup-{#AppVersion}
SetupIconFile={#Root}\datakrator\web\static\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; a running copy is closed before files are replaced (and opened again)
CloseApplications=yes
RestartApplications=yes
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoCompany=Robert Kovač
VersionInfoCopyright=© 2026 Robert Kovač

[Languages]
Name: "sl"; MessagesFile: "compiler:Languages\Slovenian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
sl.AppModeShortcut=Datakrator (način Edge)
en.AppModeShortcut=Datakrator (Edge mode)
sl.WebView2Missing=Spletni pogon Microsoft Edge WebView2 ni nameščen. Namestim ga zdaj? (Brez njega se program odpre v oknu Edge brez orodnih vrstic.)
en.WebView2Missing=The Microsoft Edge WebView2 Runtime is not installed. Install it now? (Without it the program opens in a window of Edge without its toolbars.)
sl.WebView2Installing=Nameščam Microsoft Edge WebView2 …
en.WebView2Installing=Installing Microsoft Edge WebView2 …

sl.TypeFull=Celotna namestitev (s Firebirdom)
en.TypeFull=Full installation (with Firebird)
sl.TypeCompact=Samo program
en.TypeCompact=The program only
sl.TypeCustom=Po meri
en.TypeCustom=Custom
sl.CompFirebird=Firebird (odjemalec 5 z jedroma Firebird 5 in 3 – odpre baze Firebird 3, 4 in 5 tudi brez strežnika)
en.CompFirebird=Firebird (client 5 with the engines of Firebird 5 and 3 – opens Firebird 3, 4 and 5 databases, also without a server)

[InstallDelete]
#ifdef WithFirebirdKit
; the component deselected in an update: its files go
Type: filesandordirs; Name: "{app}\firebird"; Components: not firebird
#endif
; up to 1.59 the program was called DB Workbench (DBWorkbench.exe): its program file and shortcuts go, the folder
; of the installation stays (an update keeps it), the data of the user too
Type: files; Name: "{app}\DBWorkbench.exe"
Type: files; Name: "{group}\DB Workbench.lnk"
Type: files; Name: "{group}\DB Workbench (način Edge).lnk"
Type: files; Name: "{group}\DB Workbench (Edge mode).lnk"
Type: files; Name: "{autodesktop}\DB Workbench.lnk"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Types]
Name: "full"; Description: "{cm:TypeFull}"
Name: "compact"; Description: "{cm:TypeCompact}"
Name: "custom"; Description: "{cm:TypeCustom}"; Flags: iscustom

[Components]
Name: "main"; Description: "Datakrator"; Types: full compact custom; Flags: fixed
#ifdef WithFirebirdKit
Name: "firebird"; Description: "{cm:CompFirebird}"; Types: full custom
#endif

[Files]
Source: "{#Root}\dist\Datakrator\*"; DestDir: "{app}"; Components: main; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef WithFirebirdKit
; the Firebird kit (tools/packaging/make_fbkit.py): fbclient of Firebird 5 with the engines of Firebird 5 and 3
Source: "{#Root}\dist\firebird\*"; DestDir: "{app}\firebird"; Components: firebird; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifdef WithWebView2Bootstrapper
Source: "MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:AppModeShortcut}"; Filename: "{app}\{#AppExe}"; Parameters: "--shell appmode"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
#ifdef WithWebView2Bootstrapper
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "{cm:WebView2Installing}"; Check: NeedsWebView2 and WantsWebView2; Flags: waituntilterminated
#endif
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; an update from DB Workbench (a quiet one, from the program): the program that was closed was DBWorkbench.exe, which
; is gone – Restart Manager can not start it again, so the new one is started here
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: WasDbWorkbench and WizardSilent

; the data of the user (~\.datakrator: connections, workspace, settings) stays when the program is removed

[Code]
var
  HadDbWorkbench: Boolean;

{ before the files are copied: was it DB Workbench (1.59 or older) that is updated now? }
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    HadDbWorkbench := FileExists(ExpandConstant('{app}\DBWorkbench.exe'));
end;

function WasDbWorkbench: Boolean;
begin
  Result := HadDbWorkbench;
end;

const
  WV2 = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasPv(Root: Integer; Key: String): Boolean;
var
  V: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0');
end;

{ the WebView2 Runtime – per machine (64 / 32 bit view) or per user (Microsoft: "Detect if a WebView2 Runtime is
  already installed") }
function NeedsWebView2: Boolean;
begin
  Result := not (HasPv(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WV2) or
                 HasPv(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WV2) or
                 HasPv(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WV2));
end;

var
  AskedWebView2, InstallWebView2: Boolean;

function WantsWebView2: Boolean;
begin
  if not AskedWebView2 then
  begin
    AskedWebView2 := True;
    InstallWebView2 := WizardSilent or
      (MsgBox(CustomMessage('WebView2Missing'), mbConfirmation, MB_YESNO) = IDYES);
  end;
  Result := InstallWebView2;
end;
