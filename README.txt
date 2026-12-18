e-CosmoHealth Automated OPD Entry — Quick Start (Windows)
=========================================================

1. FIRST-TIME SETUP
   - Unzip this folder anywhere on your PC (for example: Desktop\ecosmo_auto_entry).
   - Make sure Python 3 is installed (https://www.python.org/downloads/ — check "Add Python to PATH").
   - Double-click SETUP_AND_RUN.bat (it automatically installs pywinauto, pyperclip, and pyautogui).

2. CONFIRM BEFORE SAVING (ON BY DEFAULT)
   - After filling all tabs for a patient, a popup appears on top of e-CosmoHealth:
       * YES    -> Clicks Save -> OK -> No (print) -> moves to next patient
       * NO     -> Clicks Cancel (discards edits) -> skips this patient & continues
       * CANCEL -> Clicks Cancel -> stops the batch immediately

3. SAFE FIRST TEST (Recommended)
   - Open e-CosmoHealth -> Alt+D (OPD Management) -> select Date & Department -> click Go.
   - Double-click 1 patient row to open OPD Details.
   - In SETUP_AND_RUN.bat, choose Option 2 (Dry-Run) first, then Option 1 (Single Patient).

4. BATCH MODE (Multiple Patients)
   - In OPD Management, click the first patient row you want to process.
   - Choose Option 3, enter the number of rows, and switch back to e-CosmoHealth during the 5-second countdown.
   - Emergency Stop: Click CANCEL on the confirmation popup, move mouse to TOP-LEFT corner, or press Ctrl+C.

5. CUSTOMIZING DISEASES & SETTINGS
   - Open disease_data.json in Notepad to add/edit diseases, aliases, or defaults.
   - Key settings:
       * ask_before_saving: true                        (pops up Yes/No/Cancel before every Save)
       * skip_if_chief_complaints_already_filled: true  (change to false to overwrite existing entries)
       * fill_history_of_present_illness: true          (copies Chief Complaints into History of Present Illness)
       * fill_prescription_template: false              (set true & add template names to auto-select Template)

6. IF ANY FIELD IS MISSED
   - Open a patient's OPD Details window in e-CosmoHealth and run inspect_controls.py.
   - Share the generated controls_dump.txt with Gemini to lock in exact control IDs.
