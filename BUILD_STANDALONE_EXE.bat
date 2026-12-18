@echo off
title Build e-CosmoHealth Auto Entry v3.2.0 (.exe)
cd /d "%~dp0"

echo ========================================================
echo   e-CosmoHealth Auto Entry v3.2.0 - Standalone .exe Builder
echo ========================================================
echo.

echo [1/4] Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python is not installed or not added to PATH.
    echo.
    echo Please install Python 3.8 or newer from https://www.python.org/downloads/
    echo Make sure to CHECK "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

echo [2/4] Checking build and runtime dependencies (pyinstaller, pywinauto, pyperclip, pyautogui)...
python -c "import PyInstaller, pywinauto, pyperclip, pyautogui" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages...
    python -m pip install --upgrade pyinstaller pywinauto pyperclip pyautogui
    if errorlevel 1 (
        echo.
        echo [ERROR] Failed to install required packages. Please check your internet connection.
        pause
        exit /b 1
    )
)

if not exist "ecosmo_gui_app.py" (
    echo.
    echo [ERROR] ecosmo_gui_app.py not found in this folder.
    pause
    exit /b 1
)

echo.
echo [3/4] Compiling standalone Windows executable (this may take 1-2 minutes)...
python -m PyInstaller --noconfirm --onefile --windowed --name "eCosmoAutoEntry_v3.2.0" --icon "app_icon.ico" --hidden-import=pywinauto --hidden-import=pywinauto.controls --hidden-import=pyperclip --hidden-import=pyautogui --hidden-import=gemini_clinical_agent --hidden-import=template_creator --hidden-import=ecosmo_auto_entry ecosmo_gui_app.py
if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed. Review the error output above.
    pause
    exit /b 1
)

echo.
echo [4/4] Packaging portable data files into dist\...
if exist "disease_data.json" copy /Y "disease_data.json" "dist\" >nul
if exist "templates_to_create.json" copy /Y "templates_to_create.json" "dist\" >nul
if exist "app_icon.ico" copy /Y "app_icon.ico" "dist\" >nul

echo.
echo ========================================================
echo   BUILD SUCCESSFUL!
echo ========================================================
echo   Portable EXE : %~dp0dist\eCosmoAutoEntry_v3.2.0.exe
echo   Data Files   : disease_data.json, templates_to_create.json, app_icon.ico
echo.
echo   You can copy the entire dist\ folder to any Windows PC
echo   and double-click eCosmoAutoEntry_v3.2.0.exe directly.
echo ========================================================
echo.

explorer dist
pause
exit /b 0
