@echo off
title BCSFlow — Starting...
color 0A

echo.
echo  ██████╗  ██████╗███████╗███████╗██╗      ██████╗ ██╗    ██╗
echo  ██╔══██╗██╔════╝██╔════╝██╔════╝██║     ██╔═══██╗██║    ██║
echo  ██████╔╝██║     ███████╗█████╗  ██║     ██║   ██║██║ █╗ ██║
echo  ██╔══██╗██║     ╚════██║██╔══╝  ██║     ██║   ██║██║███╗██║
echo  ██████╔╝╚██████╗███████║██║     ███████╗╚██████╔╝╚███╔███╔╝
echo  ╚═════╝  ╚═════╝╚══════╝╚═╝     ╚══════╝ ╚═════╝  ╚══╝╚══╝
echo.
echo  BCS AI-Assisted Localization Pipeline
echo  ----------------------------------------
echo.

:: ── Move to BCSFlow folder ──────────────────────────────────────────────────
cd /d "%~dp0"
echo  [1/4] Folder: %~dp0

:: ── Check Python ────────────────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo  [ERROR] Python not found.
    echo.
    echo  Please install Python 3.10 or newer from:
    echo  https://www.python.org/downloads/
    echo.
    echo  Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

for /f "tokens=*" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo  [2/4] Python: %PYVER%

:: ── Install / check pypdf ───────────────────────────────────────────────────
echo  [3/4] Checking dependencies...
python -c "import pypdf" >nul 2>&1
if errorlevel 1 (
    echo         pypdf not found — installing...
    python -m pip install pypdf --quiet --break-system-packages 2>nul || python -m pip install pypdf --quiet
    python -c "import pypdf" >nul 2>&1
    if errorlevel 1 (
        echo.
        echo  [WARNING] Could not install pypdf automatically.
        echo  PDF reference upload will not work, but everything else will.
        echo  To fix: open a Command Prompt and run:  pip install pypdf
        echo.
    ) else (
        echo         pypdf installed OK
    )
) else (
    echo         pypdf OK
)

:: ── Check server.py exists ──────────────────────────────────────────────────
if not exist "server.py" (
    echo.
    echo  [ERROR] server.py not found in this folder.
    echo  Make sure START_BCSFLOW.bat is in the same folder as server.py
    echo.
    pause
    exit /b 1
)

:: ── Check bcsflow.html exists ───────────────────────────────────────────────
if not exist "bcsflow.html" (
    echo.
    echo  [ERROR] bcsflow.html not found in this folder.
    echo.
    pause
    exit /b 1
)

:: ── Open browser after short delay ──────────────────────────────────────────
echo  [4/4] Starting server...
echo.
echo  ----------------------------------------
echo  App will open in your browser shortly.
echo  Keep this window open while using BCSFlow.
echo  Press Ctrl+C or close this window to stop.
echo  ----------------------------------------
echo.

:: Start browser after 2 seconds
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8765"

:: ── Launch server ───────────────────────────────────────────────────────────
python server.py

:: If server exits (error or manual stop)
echo.
echo  Server stopped.
pause
