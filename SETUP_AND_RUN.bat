@echo off
title OPD Auto Entry Console v2.4.1
cd /d "%~dp0"

echo Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Download Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

echo Checking required packages (pywinauto, pyperclip, pyautogui)...
python -c "import pywinauto, pyperclip, pyautogui" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages...
    python -m pip install --upgrade pywinauto pyperclip pyautogui
)

echo.
python ecosmo_auto_entry.py
pause
