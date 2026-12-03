@echo off
REM Construit dist\FastSweep-Setup.exe avec Inno Setup, à partir de dist\FastSweep.exe (lancez build.bat avant).
REM Builds dist\FastSweep-Setup.exe with Inno Setup, from dist\FastSweep.exe (run build.bat first).
REM Passe outre la stratégie d'exécution de PowerShell, qui refuse les scripts non signés.
REM Bypasses PowerShell's execution policy, which refuses unsigned scripts.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "installer\build-installer.ps1" -DistDir dist
if errorlevel 1 (
    echo.
    echo [ERREUR / ERROR] L'installateur n'a pas pu etre construit. / The installer could not be built.
    if not defined CI pause
    exit /b 1
)
echo [OK] %CD%\dist\FastSweep-Setup.exe
if not defined CI pause
