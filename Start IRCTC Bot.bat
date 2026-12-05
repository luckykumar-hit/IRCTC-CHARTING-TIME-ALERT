@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title IRCTC Chart Alert Bot
set "PYTHONDONTWRITEBYTECODE=1"

set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_VALID=0"

if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 set "VENV_VALID=1"
)

if "%VENV_VALID%"=="1" goto :check_deps

call :find_python
if not defined PYTHON_CMD (
    echo.
    echo [ERROR] Python 3.10 or newer is required to run IRCTC Chart Alert Bot.
    echo Download Python from: https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

echo First-time setup: creating isolated .venv using %PYTHON_CMD%...
if exist ".venv" rmdir /s /q ".venv"
%PYTHON_CMD% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Failed to create virtual environment.
    pause
    exit /b 1
)
"%VENV_PY%" -m pip install --quiet --upgrade pip
"%VENV_PY%" -m pip install --quiet -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install Python dependencies.
    pause
    exit /b 1
)
goto :check_env

:check_deps
"%VENV_PY%" -c "import telegram, curl_cffi, httpx, dotenv, pydantic, bs4, pytz" >nul 2>&1
if errorlevel 1 (
    echo Installing missing Python dependencies into .venv...
    "%VENV_PY%" -m pip install --quiet --upgrade pip
    "%VENV_PY%" -m pip install --quiet -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install Python dependencies.
        pause
        exit /b 1
    )
)

:check_env
if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
)

"%VENV_PY%" -c "from pathlib import Path; import sys; vals = [l.split('=',1)[1].strip().strip(chr(34)+chr(39)) for l in Path('.env').read_text(encoding='utf-8').splitlines() if l.startswith('TELEGRAM_BOT_TOKEN=')]; sys.exit(0 if any(vals) else 2)"
if errorlevel 2 (
    echo.
    echo TELEGRAM_BOT_TOKEN is not set yet.
    echo 1. Open Telegram and message @BotFather -^> send /newbot
    echo 2. Copy the bot token and paste it below:
    "%VENV_PY%" -c "from pathlib import Path; import sys; t = input('TELEGRAM_BOT_TOKEN: ').strip(); sys.exit(1) if not t else None; p = Path('.env'); lines = p.read_text(encoding='utf-8').splitlines(); q = chr(34); found = any(l.startswith('TELEGRAM_BOT_TOKEN=') for l in lines); out = [f'TELEGRAM_BOT_TOKEN={q}{t}{q}' if l.startswith('TELEGRAM_BOT_TOKEN=') else l for l in lines] if found else [f'TELEGRAM_BOT_TOKEN={q}{t}{q}'] + lines; p.write_text('\n'.join(out) + '\n', encoding='utf-8'); print('Saved TELEGRAM_BOT_TOKEN to .env.')"
    if errorlevel 1 (
        echo No token entered.
        pause
        exit /b 1
    )
)

echo.
echo Starting IRCTC Chart Alert Bot...
echo You can minimize this window. Close it or press Ctrl+C anytime to stop.
"%VENV_PY%" -m app.main
if errorlevel 1 (
    echo.
    echo Bot stopped with error (exit code %errorlevel%).
    pause
    exit /b 1
)
exit /b 0

:find_python
set "PYTHON_CMD="
for %%P in ("py -3.13" "py -3.12" "py -3.11" "py -3.10" "py -3" "python") do (
    if not defined PYTHON_CMD (
        %%~P -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 set "PYTHON_CMD=%%~P"
    )
)
if defined PYTHON_CMD exit /b 0
for %%V in (313 312 311 310) do (
    if not defined PYTHON_CMD if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" (
        "%LocalAppData%\Programs\Python\Python%%V\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 set PYTHON_CMD="%LocalAppData%\Programs\Python\Python%%V\python.exe"
    )
)
exit /b 0
