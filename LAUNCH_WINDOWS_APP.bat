@echo off
title e-CosmoHealth Auto Entry v3.2.0
cd /d "%~dp0"

echo ========================================================
echo   e-CosmoHealth Auto Entry v3.2.0 - Desktop Launcher
echo ========================================================
echo.

echo [1/3] Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python is not installed or not added to PATH.
    echo.
    echo Please install Python 3.8 or newer:
    echo   1. Download from: https://www.python.org/downloads/
    echo   2. On the installer screen, CHECK "Add Python to PATH"
    echo   3. Complete installation and double-click LAUNCH_WINDOWS_APP.bat again.
    echo.
    pause
    exit /b 1
)

echo [2/3] Checking required Python packages (pywinauto, pyperclip, pyautogui)...
python -c "import pywinauto, pyperclip, pyautogui" >nul 2>&1
if errorlevel 1 (
    echo Installing missing packages...
    python -m pip install --upgrade pywinauto pyperclip pyautogui
    if errorlevel 1 (
        echo.
        echo [ERROR] Package installation failed. Check your internet connection and try again.
        pause
        exit /b 1
    )
)

if not exist "ecosmo_gui_app.py" (
    echo.
    echo [ERROR] ecosmo_gui_app.py was not found in this folder.
    pause
    exit /b 1
)

echo [3/3] Launching e-CosmoHealth Auto Entry v3.2.0...
where pythonw >nul 2>&1
if errorlevel 1 (
    start "" python ecosmo_gui_app.py
) else (
    start "" pythonw ecosmo_gui_app.py
)
exit /b 0
