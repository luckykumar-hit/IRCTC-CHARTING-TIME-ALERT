@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title IRCTC Chart Alert - Windows Installer

set "REPO_DIR=%~dp0"
if "%REPO_DIR:~-1%"=="\" set "REPO_DIR=%REPO_DIR:~0,-1%"

echo ==========================================
echo   IRCTC Chart Alert - Windows Installer
echo ==========================================
echo.
echo Project folder: %REPO_DIR%

if not exist "%REPO_DIR%\Start IRCTC Bot.bat" (
    echo [ERROR] "Start IRCTC Bot.bat" was not found in %REPO_DIR%
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$repo = $env:REPO_DIR; " ^
  "Get-ChildItem -LiteralPath $repo -Recurse -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue; " ^
  "$wsh = New-Object -ComObject WScript.Shell; " ^
  "$startMenu = [Environment]::GetFolderPath('Programs'); " ^
  "$lnkPath = Join-Path $startMenu 'IRCTC Chart Alert.lnk'; " ^
  "$sc = $wsh.CreateShortcut($lnkPath); " ^
  "$sc.TargetPath = Join-Path $repo 'Start IRCTC Bot.bat'; " ^
  "$sc.WorkingDirectory = $repo; " ^
  "$sc.Description = 'IRCTC Chart Alert Telegram Bot'; " ^
  "$ico = Join-Path $repo 'assets\app.ico'; " ^
  "if (Test-Path $ico) { $sc.IconLocation = $ico }; " ^
  "$sc.Save(); " ^
  "Write-Host ('Installed Start Menu shortcut: ' + $lnkPath)"

if errorlevel 1 (
    echo [ERROR] Could not create Start Menu shortcut.
    pause
    exit /b 1
)

echo.
set "MAKE_DESKTOP="
set /p "MAKE_DESKTOP=Also create a Desktop shortcut? [y/N]: "
if /I "%MAKE_DESKTOP%"=="y" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$repo = $env:REPO_DIR; " ^
      "$wsh = New-Object -ComObject WScript.Shell; " ^
      "$desktop = [Environment]::GetFolderPath('Desktop'); " ^
      "$lnkPath = Join-Path $desktop 'IRCTC Chart Alert.lnk'; " ^
      "$sc = $wsh.CreateShortcut($lnkPath); " ^
      "$sc.TargetPath = Join-Path $repo 'Start IRCTC Bot.bat'; " ^
      "$sc.WorkingDirectory = $repo; " ^
      "$sc.Description = 'IRCTC Chart Alert Telegram Bot'; " ^
      "$ico = Join-Path $repo 'assets\app.ico'; " ^
      "if (Test-Path $ico) { $sc.IconLocation = $ico }; " ^
      "$sc.Save(); " ^
      "Write-Host ('Created Desktop shortcut: ' + $lnkPath)"
)

echo.
set "RUN_NOW="
set /p "RUN_NOW=Run first-time setup and start the bot now? [Y/n]: "
if /I not "%RUN_NOW%"=="n" (
    call "%REPO_DIR%\Start IRCTC Bot.bat"
    exit /b %errorlevel%
)

echo.
echo Done! Launch "IRCTC Chart Alert" anytime from the Start Menu or Desktop.
pause
exit /b 0
