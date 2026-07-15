@echo off
title BCSFlow — First Time Setup
color 0B

echo.
echo  BCSFlow — First Time Setup
echo  ============================
echo.
echo  This will check your system and install everything BCSFlow needs.
echo  It only needs to run once.
echo.
pause

:: ── Move to script folder ───────────────────────────────────────────────────
cd /d "%~dp0"

:: ── Check Python ────────────────────────────────────────────────────────────
echo.
echo  [Step 1/3] Checking Python...
echo.
python --version >nul 2>&1
if errorlevel 1 (
    echo  Python is NOT installed or not in PATH.
    echo.
    echo  Please:
    echo   1. Go to https://www.python.org/downloads/
    echo   2. Download Python 3.11 or newer
    echo   3. Run the installer
    echo   4. IMPORTANT: Check the box "Add Python to PATH"
    echo   5. After installation, run this INSTALL.bat again
    echo.
    echo  Opening Python download page...
    start https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
) else (
    for /f "tokens=*" %%v in ('python --version 2^>^&1') do echo  Found: %%v
    echo  Python OK
)

:: ── Install pypdf ───────────────────────────────────────────────────────────
echo.
echo  [Step 2/3] Installing Python packages...
echo.
echo  Installing pypdf (for PDF reference upload)...
python -m pip install pypdf --quiet --break-system-packages 2>nul
if errorlevel 1 (
    python -m pip install pypdf --quiet
)
python -c "import pypdf; print('  pypdf version:', pypdf.__version__)"
if errorlevel 1 (
    echo.
    echo  [WARNING] pypdf could not be installed.
    echo  BCSFlow will work, but PDF upload in the reference panel won't.
    echo  You can fix this later by running:  pip install pypdf
    echo.
) else (
    echo  pypdf OK
)

:: ── Verify BCSFlow files ────────────────────────────────────────────────────
echo.
echo  [Step 3/3] Checking BCSFlow files...
echo.
set MISSING=0

if exist "server.py" (echo  server.py          OK) else (echo  server.py          MISSING & set MISSING=1)
if exist "bcsflow.html" (echo  bcsflow.html       OK) else (echo  bcsflow.html       MISSING & set MISSING=1)
if exist "qa.html" (echo  qa.html            OK) else (echo  qa.html            MISSING)
if exist "tm-editor.html" (echo  tm-editor.html     OK) else (echo  tm-editor.html     MISSING)
if exist "subtitle.html" (echo  subtitle.html      OK) else (echo  subtitle.html      MISSING)
if exist "translation_memory.json" (echo  translation_memory.json   OK) else (echo  translation_memory.json   MISSING)
if exist "prompts\" (echo  prompts folder     OK) else (echo  prompts folder     MISSING & set MISSING=1)
if exist "START_BCSFLOW.bat" (echo  START_BCSFLOW.bat  OK) else (echo  START_BCSFLOW.bat  MISSING)

if %MISSING%==1 (
    echo.
    echo  [ERROR] Some required files are missing.
    echo  Make sure all BCSFlow files are in the same folder as this INSTALL.bat
    echo.
    pause
    exit /b 1
)

:: ── Check API key file ──────────────────────────────────────────────────────
echo.
if exist "API for automation.txt" (
    echo  API key file found — will be loaded automatically on startup.
) else (
    echo  [Optional] No API key file found.
    echo  You can create "API for automation.txt" in this folder with your
    echo  Anthropic API key inside. BCSFlow will load it automatically.
    echo  Or you can paste your key manually in the app each time.
)

:: ── Done ────────────────────────────────────────────────────────────────────
echo.
echo  ============================
echo  Setup complete!
echo.
echo  To start BCSFlow:
echo    Double-click START_BCSFLOW.bat
echo.
echo  Or right-click START_BCSFLOW.bat and choose
echo    "Create shortcut" to put it on your desktop.
echo  ============================
echo.
pause
