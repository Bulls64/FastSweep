# Essai réel de l'installateur sur un runner Windows : installation silencieuse pour l'utilisateur courant puis
# pour tous les utilisateurs, vérifications, désinstallation silencieuse, vérifications.
# Real test of the installer on a Windows runner: silent install for the current user then for all users, checks,
# silent uninstall, checks.
#
#   pwsh installer/test-installer.ps1 -Setup dist/FastSweep-Setup.exe -Expected dist/FastSweep.exe
#
# -Expected : l'exe que l'installateur doit poser sur ce PC (celui de son architecture).
# -Expected: the exe the installer must put on this PC (the one of its architecture).

param(
    [Parameter(Mandatory = $true)][string]$Setup,
    [Parameter(Mandatory = $true)][string]$Expected
)

$ErrorActionPreference = "Stop"
$AppId = "{8457437A-FEBE-4845-98AE-707F1833ACAA}"  # installer/FastSweep.iss, fastsweep/updater.py
$Key = "Software\Microsoft\Windows\CurrentVersion\Uninstall\${AppId}_is1"
$Setup = (Resolve-Path $Setup).Path
$ExpectedHash = (Get-FileHash $Expected -Algorithm SHA256).Hash

function Fail([string]$Message) {
    Write-Error $Message
    exit 1
}

function Test-Scope([string]$Scope, [string]$Hive, [string]$Folder, [string]$Menu) {
    Write-Host "== $Scope"
    $log = Join-Path $env:RUNNER_TEMP "install-$Scope.log"
    $process = Start-Process -FilePath $Setup -Wait -PassThru -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/$Scope", "/LOG=`"$log`"")
    if ($process.ExitCode -ne 0) {
        Get-Content $log -ErrorAction SilentlyContinue | Select-Object -Last 30
        Fail "Installation $Scope : code $($process.ExitCode)"
    }
    $exe = Join-Path $Folder "FastSweep.exe"
    if (-not (Test-Path $exe)) { Fail "$exe absent / missing" }
    if ((Get-FileHash $exe -Algorithm SHA256).Hash -ne $ExpectedHash) { Fail "Mauvais exe posé / wrong exe installed" }
    $entry = Get-ItemProperty -Path "${Hive}:\$Key" -ErrorAction SilentlyContinue
    if (-not $entry) { Fail "Entrée de désinstallation absente dans $Hive / uninstall entry missing in $Hive" }
    # FastSweep reconnaît une copie installée à ce dossier (updater.installation). / FastSweep recognizes an installed copy by this folder.
    if ($entry.InstallLocation.TrimEnd('\') -ne $Folder.TrimEnd('\')) {
        Fail "InstallLocation = $($entry.InstallLocation), attendu / expected $Folder"
    }
    if (-not (Test-Path (Join-Path $Menu "FastSweep.lnk"))) { Fail "Raccourci du menu Démarrer absent / Start menu shortcut missing" }
    Write-Host "Installé / installed: $exe ($($entry.DisplayVersion))"

    $uninstaller = Join-Path $Folder "unins000.exe"
    Start-Process -FilePath $uninstaller -Wait -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
    # Le désinstalleur continue depuis une copie temporaire : attendre la fin. / The uninstaller goes on from a temporary copy: wait.
    $deadline = (Get-Date).AddSeconds(90)
    while ((Test-Path $exe) -or (Test-Path "${Hive}:\$Key")) {
        if ((Get-Date) -gt $deadline) { Fail "Désinstallation $Scope inachevée / uninstall not finished" }
        Start-Sleep -Milliseconds 500
    }
    Write-Host "Désinstallé / uninstalled"
}

Test-Scope "CURRENTUSER" "HKCU" (Join-Path $env:LOCALAPPDATA "Programs\FastSweep") `
    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
Test-Scope "ALLUSERS" "HKLM" (Join-Path $env:ProgramFiles "FastSweep") `
    (Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs")
Write-Host "Installateur vérifié / installer checked"
