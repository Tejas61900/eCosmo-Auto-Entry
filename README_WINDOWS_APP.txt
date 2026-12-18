================================================================
  e-CosmoHealth Auto Entry v3.2.2 - Windows Desktop App Guide
================================================================

Choose how you want to run the application:

----------------------------------------------------------------
OPTION A: Instant Launch (Recommended for Daily Use)
----------------------------------------------------------------
Double-click:  LAUNCH_WINDOWS_APP.bat

- Automatically checks Python 3.8+ and installs required packages
  (pywinauto, pyperclip, pyautogui) on first run.
- Opens the clean e-CosmoHealth Auto Entry desktop window directly
  with no black terminal window left open.

----------------------------------------------------------------
OPTION B: Compile Standalone Portable .exe
----------------------------------------------------------------
Double-click:  BUILD_STANDALONE_EXE.bat

- Compiles a single portable executable:
    dist\eCosmoAutoEntry_v3.2.2.exe
- Automatically copies disease_data.json, templates_to_create.json,
  and app_icon.ico right beside the .exe inside dist\.
- Opens the dist\ folder automatically when finished.
- Copy the dist\ folder to any Windows PC and double-click the .exe
  to run without installing Python on that machine.

----------------------------------------------------------------
OPTION C: Classic CLI Console (Fallback)
----------------------------------------------------------------
Double-click:  SETUP_AND_RUN.bat

- Launches the classic text-based console workflow
  (ecosmo_auto_entry.py), kept intact as a reliable fallback.

================================================================
QUICK 3-STEP START
================================================================
1. Open e-CosmoHealth
   Log into e-CosmoHealth on Windows and open the OPD / Patient
   Entry screen.

2. Launch App
   Double-click LAUNCH_WINDOWS_APP.bat (or dist\eCosmoAutoEntry_v3.2.2.exe
   if you built the standalone executable).

3. Connect & Run
   Click Connect to attach to the open e-CosmoHealth window,
   choose your mode/settings, and click Run.
================================================================
