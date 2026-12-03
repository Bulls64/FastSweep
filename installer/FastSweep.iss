; Installateur de FastSweep (Inno Setup 6.3 ou plus récent, Inno Setup 7 compris).
; FastSweep installer (Inno Setup 6.3 or newer, Inno Setup 7 included).
;
; L'utilisateur choisit pendant l'installation : pour tous les utilisateurs (Program Files, droits administrateur)
; ou pour lui seul (%LOCALAPPDATA%\Programs, sans droits). Un seul installateur pour x64 et ARM64 : il pose l'exe
; de l'architecture du PC.
; The user chooses during the install: for all users (Program Files, administrator rights) or for themselves only
; (%LOCALAPPDATA%\Programs, no rights). One installer for x64 and ARM64: it puts the exe of the PC's architecture.
;
; Compilation / Build:
;   ISCC /DAppVersion=1.1.0 /DDistDir=..\dist installer\FastSweep.iss
; DistDir doit contenir FastSweep.exe (x64) et FastSweep-arm64.exe ; avec /DNoArm64, FastSweep.exe suffit.
; DistDir must hold FastSweep.exe (x64) and FastSweep-arm64.exe; with /DNoArm64, FastSweep.exe is enough.
;
; Mise à jour silencieuse lancée par FastSweep / Silent update started by FastSweep:
;   FastSweep-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /ALLUSERS|/CURRENTUSER /LAUNCH=1

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef DistDir
  #define DistDir "..\dist"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

; Identifiant fixe : FastSweep s'en sert pour reconnaître une copie installée (fastsweep/updater.py, APP_ID).
; Fixed identifier: FastSweep uses it to recognize an installed copy (fastsweep/updater.py, APP_ID).
#define AppId "8457437A-FEBE-4845-98AE-707F1833ACAA"
; Mutex tenu par FastSweep tant qu'il tourne (fastsweep/instance.py, APP_MUTEX).
; Mutex held by FastSweep while it runs (fastsweep/instance.py, APP_MUTEX).
#define AppMutex "FastSweep-AppMutex"

[Setup]
AppId={{{#AppId}}
AppName=FastSweep
AppVersion={#AppVersion}
AppVerName=FastSweep {#AppVersion}
AppPublisher=Bulls64
AppPublisherURL=https://github.com/Bulls64/FastSweep
AppSupportURL=https://github.com/Bulls64/FastSweep/issues
AppUpdatesURL=https://github.com/Bulls64/FastSweep/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName=FastSweep
VersionInfoDescription=FastSweep Setup
; Choix tous les utilisateurs / utilisateur courant : boîte de dialogue au début, ou /ALLUSERS et /CURRENTUSER.
; All users / current user choice: dialog box at the start, or /ALLUSERS and /CURRENTUSER.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
; {autopf} : Program Files pour tous les utilisateurs, %LOCALAPPDATA%\Programs pour l'utilisateur courant.
; {autopf}: Program Files for all users, %LOCALAPPDATA%\Programs for the current user.
DefaultDirName={autopf}\FastSweep
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\LICENSE
SetupIconFile=..\assets\fastsweep.ico
UninstallDisplayIcon={app}\FastSweep.exe
UninstallDisplayName=FastSweep
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
OutputDir={#OutputDir}
OutputBaseFilename=FastSweep-Setup
; FastSweep se ferme lui-même avant une mise à jour ; le Gestionnaire de redémarrage n'est pas utilisé.
; FastSweep closes itself before an update; the Restart Manager is not used.
CloseApplications=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
french.StillRunning=FastSweep est encore ouvert.%n%nFermez-le (clic droit sur son icône près de l'horloge, puis « Quitter », s'il y est), puis cliquez sur Réessayer.
english.StillRunning=FastSweep is still open.%n%nClose it (right-click its icon next to the clock, then "Quit", if it is there), then click Retry.
french.DeleteData=Supprimer aussi vos réglages, l'historique et les sauvegardes du registre de FastSweep ?%n%nRépondez Non pour les garder, par exemple en vue d'une réinstallation.
english.DeleteData=Also delete your FastSweep settings, history and registry backups?%n%nAnswer No to keep them, for instance for a reinstall.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
#ifdef NoArm64
; Construit sans FastSweep-arm64.exe : la version x64 est posée partout (émulée sur ARM, elle passe à la version
; native à sa prochaine mise à jour). / Built without FastSweep-arm64.exe: the x64 version goes everywhere
; (emulated on ARM, it switches to the native version at its next update).
Source: "{#DistDir}\FastSweep.exe"; DestDir: "{app}"; Flags: ignoreversion
#else
Source: "{#DistDir}\FastSweep.exe"; DestDir: "{app}"; Check: not IsArm64; Flags: ignoreversion
Source: "{#DistDir}\FastSweep-arm64.exe"; DestDir: "{app}"; DestName: "FastSweep.exe"; Check: IsArm64; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\FastSweep"; Filename: "{app}\FastSweep.exe"
Name: "{autodesktop}\FastSweep"; Filename: "{app}\FastSweep.exe"; Tasks: desktopicon

[Run]
; Après l'installation, FastSweep démarre avec les droits de l'utilisateur, jamais ceux de l'installateur.
; After the install, FastSweep starts with the user's rights, never the installer's.
Filename: "{app}\FastSweep.exe"; Description: "{cm:LaunchProgram,FastSweep}"; Flags: nowait postinstall skipifsilent runasoriginaluser
Filename: "{app}\FastSweep.exe"; Flags: nowait runasoriginaluser; Check: LaunchRequested

[UninstallDelete]
; Raccourcis « Mode mini » créés par FastSweep sur le bureau. / "Mini mode" shortcuts FastSweep created on the desktop.
Type: files; Name: "{userdesktop}\FastSweep (mode mini).lnk"
Type: files; Name: "{userdesktop}\FastSweep (mini mode).lnk"

[Code]
const
  WaitSteps = 300;  { 30 s : FastSweep se ferme après avoir lancé la mise à jour / FastSweep closes after starting the update }

{ /LAUNCH=1 : relancer FastSweep après une mise à jour silencieuse. / relaunch FastSweep after a silent update. }
function LaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:LAUNCH|0}') = '1';
end;

{ FastSweep doit être fermé. Pendant une mise à jour, il se ferme seul : on l'attend jusqu'à 30 s. Sinon, on le
  demande tout de suite à l'utilisateur (abandon en mode silencieux).
  FastSweep must be closed. During an update it closes by itself: it is awaited for up to 30 s. Otherwise the user
  is asked right away (gives up in silent mode). }
function FastSweepClosed(Silent, Wait: Boolean): Boolean;
var
  Step: Integer;
begin
  Step := 0;
  while Wait and CheckForMutexes('{#AppMutex}') and (Step < WaitSteps) do
  begin
    Sleep(100);
    Step := Step + 1;
  end;
  while CheckForMutexes('{#AppMutex}') do
  begin
    if Silent or (MsgBox(CustomMessage('StillRunning'), mbError, MB_RETRYCANCEL) <> IDRETRY) then
    begin
      Result := False;
      exit;
    end;
  end;
  Result := True;
end;

function InitializeSetup: Boolean;
begin
  Result := FastSweepClosed(WizardSilent, WizardSilent or LaunchRequested);
end;

function InitializeUninstall: Boolean;
begin
  Result := FastSweepClosed(UninstallSilent, False);
end;

{ Réglages (registre), historique et sauvegardes : gardés sauf si l'utilisateur dit oui ; jamais en silencieux.
  Settings (registry), history and backups: kept unless the user says yes; never in silent mode. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox(CustomMessage('DeleteData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{localappdata}\FastSweep'), True, True, True);
      RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER, 'Software\FastSweep');
    end;
end;
