# Compile FastSweep-Setup.exe avec Inno Setup (6.3 ou plus récent), à la version de fastsweep/__init__.py.
# Builds FastSweep-Setup.exe with Inno Setup (6.3 or newer), at the version of fastsweep/__init__.py.
#
#   pwsh installer/build-installer.ps1 -DistDir dist
#
# DistDir doit contenir FastSweep.exe (x64) et FastSweep-arm64.exe ; l'installateur y est écrit.
# DistDir must hold FastSweep.exe (x64) and FastSweep-arm64.exe; the installer is written there.

param([Parameter(Mandatory = $true)][string]$DistDir)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$dist = (Resolve-Path $DistDir).Path
foreach ($exe in "FastSweep.exe", "FastSweep-arm64.exe") {
    if (-not (Test-Path (Join-Path $dist $exe))) { Write-Error "$exe absent de / missing from $dist"; exit 1 }
}
$init = Get-Content (Join-Path $root "fastsweep\__init__.py") -Raw
if ($init -notmatch '__version__\s*=\s*"([0-9]+(\.[0-9]+)*)"') { Write-Error "__version__ introuvable / not found"; exit 1 }
$version = $Matches[1]
$iscc = Get-ChildItem -Path "${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe", "$env:ProgramFiles\Inno Setup*\ISCC.exe" `
    -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $iscc) { Write-Error "Inno Setup (ISCC.exe) introuvable / not found"; exit 1 }
Write-Host "$($iscc.FullName) — FastSweep $version"
& $iscc.FullName "/DAppVersion=$version" "/DDistDir=$dist" "/DOutputDir=$dist" (Join-Path $PSScriptRoot "FastSweep.iss")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item (Join-Path $dist "FastSweep-Setup.exe") | Format-Table Name, Length
