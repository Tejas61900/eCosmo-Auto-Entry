"""
e-CosmoHealth (Ver. 1.1.070) Automated OPD Data Entry Script — 4-Agent Edition
------------------------------------------------------------------------------
Architecture (3 Worker Agents + 1 Supervisor Agent):
  - Agent 1 (NavigatorAgent)       : Opens ONE patient row at a time from OPD Management
                                     (never clicks the Select-All corner), waits for OPD Details,
                                     and handles Exit + auto-jump / +1 skip tracking for N entries.
  - Agent 2 (ClinicalEntryAgent)   : Clicks Modify FIRST, reads Provisional Diagnosis, matches
                                     disease (with typo tolerance), and audits/fills Chief Complaints,
                                     History (HPI), General Exam (Temp/Pulse/RR digits only; never
                                     BP/SPO2), Systemic Exam (CVS/CNS/RS/PA), and Advice.
  - Agent 3 (PrescriptionSaveAgent): Checks real grid rows, selects the matching KB Prescription
                                     template, presses Enter to load medicines into the grid, asks
                                     on-screen confirmation, clicks Save, and dismisses Record Saved
                                     + both print confirmation dialogs.
  - Agent 4 (SupervisorAgent)      : Watches every handoff between Agents 1, 2, and 3; enforces a
                                     strict FocusGuard so Ctrl+A can NEVER hit OPD Management;
                                     blocks table-dump strings; recovers safely on errors; and
                                     tracks per-patient status across the entire batch.
"""

from dataclasses import dataclass, field
import difflib
import json
import os
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import tkinter as tk
    from tkinter import messagebox
    HAS_TK = True
except Exception:
    HAS_TK = False

try:
    import pyperclip
    import pyautogui
    from pywinauto import Application, Desktop, keyboard
except ImportError as exc:
    print(f"[ERROR] Missing required Python package: {exc}")
    print("Run SETUP_AND_RUN.bat or: pip install pywinauto pyperclip pyautogui")
    sys.exit(1)

pyautogui.FAILSAFE = True

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "disease_data.json"
TEMPLATES_PATH = SCRIPT_DIR / "templates_to_create.json"
LOG_PATH = SCRIPT_DIR / "automation_log.txt"

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from gemini_clinical_agent import GeminiClinicalAgent, cache_approved_disease, save_api_key_to_config
from template_creator import TemplateCreatorAgent, load_templates_file, pick_best_filter_match


class FocusGuardViolation(RuntimeError):
    """Raised by SupervisorAgent if a guarded keystroke (Ctrl+A) would miss OPD Details."""


@dataclass
class PatientContext:
    batch_index: int = 1
    total_count: int = 1
    row_index: int = 0
    row_signature: str = ""
    dry_run: bool = False
    department: str = "KAUMARABHRITYA"
    dept_short: str = "KB"
    details_win: Any = None
    we_clicked_modify: bool = False
    diagnosis_text: str = ""
    disease_key: str = ""
    disease_entry: Dict[str, Any] = field(default_factory=dict)
    match_note: str = ""
    template_name: str = ""
    filled_summary: List[str] = field(default_factory=list)
    prescription_loaded: bool = False
    status: str = ""
    error_reason: str = ""
    patient_name: str = ""
    casualty_papers: Optional[List[Dict[str, Any]]] = None



# Turbo Speed Engine multiplier (1.0 = Standard, 0.45 = Turbo, 0.28 = Ultra)
SPEED_SCALE: float = 0.45



INSTRUCTION_SYNONYM_RULES: List[Tuple[Tuple[str, ...], str, List[str]]] = [
    (
        (
            "sukhoshna", "sukoshna", "sukhoshn", "su. ushna", "su.ushna", "su ushna",
            "koshna", "koshan", "ushnodaka", "ushnodak", "ushna jala", "ushna jal",
            "garm pani", "garam pani", "komat pani", "lukewarm", "luke warm",
            "warm water", "tepid water", "hot water",
        ),
        "LUKEWARM WATER",
        ["LUKE", "LUKEWARM", "WARM", "WATER"],
    ),
    (
        ("dugdha", "ksheera", "kshira", "dudh", "doodh", "milk"),
        "WITH MILK",
        ["MILK", "WITH MILK"],
    ),
    (
        ("madhu", "shahad", "honey"),
        "WITH HONEY",
        ["HONE", "HONEY", "WITH HONEY"],
    ),
    (
        ("ghrita", "ghrut", "ghee"),
        "WITH GHEE",
        ["GHEE", "WITH GHEE"],
    ),
    (
        (
            "pragbhakta", "abhakta", "nirahar", "empty stomach", "before food",
            "before meal", "before breakfast", "a.c.", "upashi",
        ),
        "BEFORE FOOD",
        ["BEFO", "BEFORE", "EMPTY"],
    ),
    (
        (
            "pashchatbhakta", "adhobhakta", "after food", "after meal",
            "post meal", "p.c.", "jevanantar",
        ),
        "AFTER FOOD",
        ["AFTE", "AFTER"],
    ),
    (
        ("nishi", "ratrou", "ratri", "bed time", "bedtime", "at night", "h.s."),
        "AT BED TIME",
        ["BED", "AT BED", "NIGHT"],
    ),
    (
        ("lepa", "bahya", "local application", "local apply", "apply locally", "external", "abhyanga", "l/a"),
        "LOCAL APPLICATION",
        ["LOCA", "LOCAL", "APPLY", "EXTE"],
    ),
    (
        ("gandusha", "kavala", "gargle", "mouthwash"),
        "FOR GARGLE",
        ["GARG", "MOUT"],
    ),
    (
        ("nasya", "nasal drop", "ear drop", "eye drop"),
        "DROPS",
        ["DROP", "NASA", "EAR", "EYE"],
    ),
    (
        ("swedana", "steam", "inhalation"),
        "STEAM INHALATION",
        ["STEA", "INHA"],
    ),
    (
        ("jala", "jal", "pani", "water"),
        "WITH WATER",
        ["WATE", "WATER"],
    ),
]


def resolve_instruction_candidates(raw_instruction: str) -> Tuple[str, List[str]]:
    """
    Dynamically map Ayurvedic / Sanskrit / clinical shorthand instructions
    (e.g., 'Su. Ushna', 'Koshna Jala', 'Sukhoshna Jala') to e-CosmoHealth's
    standard master-list form ('LUKEWARM WATER') and ordered Filter Criteria prefixes.
    """
    raw = str(raw_instruction or "").strip()
    if not raw:
        return "", []
    low = re.sub(r"\s+", " ", raw.lower()).strip()
    # Handle short standalone codes like AC / PC / HS / LA cleanly via word boundaries
    tokens = set(re.findall(r"[a-z]+", low))

    matched_canonical = ""
    sem_queries: List[str] = []

    for keywords, canonical, prefixes in INSTRUCTION_SYNONYM_RULES:
        hit = False
        for kw in keywords:
            if kw in low:
                hit = True
                break
        if hit:
            if not matched_canonical:
                matched_canonical = canonical
            for pq in prefixes:
                if pq not in sem_queries:
                    sem_queries.append(pq)

    if not matched_canonical:
        if "ac" in tokens:
            matched_canonical = "BEFORE FOOD"
            sem_queries.extend(["BEFO", "BEFORE"])
        elif "pc" in tokens:
            matched_canonical = "AFTER FOOD"
            sem_queries.extend(["AFTE", "AFTER"])
        elif "hs" in tokens:
            matched_canonical = "AT BED TIME"
            sem_queries.extend(["BED", "NIGHT"])
        elif "la" in tokens:
            matched_canonical = "LOCAL APPLICATION"
            sem_queries.extend(["LOCA", "LOCAL"])

    raw_upper = raw.upper()
    if not matched_canonical:
        matched_canonical = raw_upper
        sem_queries.append(raw_upper[:4])
    else:
        if raw_upper[:4] and raw_upper[:4] not in sem_queries:
            sem_queries.append(raw_upper[:4])

    # Generic safe fallbacks ONLY after all semantic matches
    for fb in ("LUKE", "WARM", "AFTER", "BEFOR", "LOCAL", "WATER"):
        if fb not in sem_queries:
            sem_queries.append(fb)

    return matched_canonical, sem_queries

def _wait(seconds: float) -> None:
    """Scale short UI waits by SPEED_SCALE with a safe WinForms floor."""
    if seconds <= 0:
        return
    if seconds >= 1.0:
        scaled = max(0.35, seconds * SPEED_SCALE)
    else:
        scaled = max(0.035, seconds * SPEED_SCALE)
    time.sleep(scaled)


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def generate_random_normal_vitals() -> Dict[str, str]:
    """Return realistic random normal adult vitals for non-KB departments."""
    bp_choices = ["114/74", "116/76", "118/78", "120/80", "122/80", "124/82"]
    return {
        "BP": random.choice(bp_choices),
        "Temp": str(random.choice([97, 98, 98])),
        "Pulse": str(random.randint(72, 84)),
        "RR": str(random.randint(16, 20)),
        "SPO2": str(random.randint(97, 99)),
    }


def normalize_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def parse_opd_date(raw: str) -> Optional[Tuple[str, str, str]]:
    """
    Parse user-entered OPD date in DD/MM/YYYY (or DD-MM-YYYY) format.
    Returns (dd, mm, yyyy) zero-padded strings, or None if blank/invalid.
    """
    s = (raw or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    if not (1 <= d <= 31 and 1 <= mo <= 12 and 2000 <= y <= 2100):
        return None
    return (f"{d:02d}", f"{mo:02d}", f"{y:04d}")


def is_table_dump_text(text: str) -> bool:
    """Detect if text is an accidental copy of the OPD Management patient table."""
    if not text:
        return False
    if "CasePaperNo" in text or "PatientName" in text or "DepartmentName" in text:
        return True
    if text.count("\t") >= 3:
        return True
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 4 and sum(1 for ln in lines if "\t" in ln) >= 2:
        return True
    return False


def match_disease(diagnosis_text: str, diseases: dict, fuzzy_threshold: float = 0.75):
    """
    Match Provisional Diagnosis against disease_data.json.
    Returns (disease_key, disease_entry, match_note) or (None, None, "").
    Handles exact matches, substring matches, and spelling typos (e.g., 'Mumpas' -> 'MUMPS').
    """
    if is_table_dump_text(diagnosis_text):
        return None, None, ""

    norm_diag = normalize_text(diagnosis_text)
    if not norm_diag:
        return None, None, ""

    # 1. Exact key or alias match
    for key, entry in diseases.items():
        candidates = [key] + entry.get("aliases", [])
        for cand in candidates:
            if normalize_text(cand) == norm_diag:
                return key, entry, "exact match"

    # 2. Substring match (longest alias first)
    scored = []
    for key, entry in diseases.items():
        candidates = [key] + entry.get("aliases", [])
        for cand in candidates:
            norm_cand = normalize_text(cand)
            if norm_cand and norm_cand in norm_diag:
                scored.append((len(norm_cand), key, entry))

    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        _, best_key, best_entry = scored[0]
        return best_key, best_entry, "partial match"

    # 3. Typo / Fuzzy match
    tokens = [t for t in norm_diag.split() if len(t) >= 3]
    chunks = [norm_diag] + tokens
    for i in range(len(tokens) - 1):
        chunks.append(tokens[i] + " " + tokens[i + 1])

    best_ratio = 0.0
    best_match = (None, None)
    for key, entry in diseases.items():
        candidates = [key] + entry.get("aliases", [])
        for cand in candidates:
            norm_cand = normalize_text(cand)
            if not norm_cand:
                continue
            for chunk in chunks:
                ratio = difflib.SequenceMatcher(None, chunk, norm_cand).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_match = (key, entry)

    if best_match[0] is not None and best_ratio >= fuzzy_threshold:
        pct = int(round(best_ratio * 100))
        return best_match[0], best_match[1], f"typo match: {pct}%"

    return None, None, ""


def ask_save_confirmation(
    diagnosis_text: str,
    disease_key: str,
    match_note: str = "",
    filled_summary=None,
) -> str:
    """
    Ask the user before saving.
    Returns:
      'YES'   -> Click Save and continue
      'NO'    -> Cancel edits on this patient and continue to next
      'STOP'  -> Cancel edits and stop the entire batch
    """
    note_str = f" ({match_note})" if match_note else ""
    filled_str = "\n".join(f"  - {item}" for item in (filled_summary or []))
    msg = (
        f"Diagnosis: {diagnosis_text}\n"
        f"Matched Disease: {disease_key}{note_str}\n\n"
        f"Filled parameters:\n{filled_str}\n\n"
        "Review if needed, then choose:\n"
        "• YES    = Save this patient\n"
        "• NO     = Cancel changes & skip this patient\n"
        "• CANCEL = Stop automation"
    )
    if HAS_TK:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        choice = messagebox.askyesnocancel(
            "Confirm Save — e-CosmoHealth Auto Entry",
            msg,
            parent=root,
        )
        root.destroy()
        if choice is True:
            return "YES"
        elif choice is False:
            return "NO"
        return "STOP"

    ans = input(f"\n[{disease_key}{note_str}] Save this patient? (y=Save / n=Skip / q=Stop): ").strip().lower()
    if ans == "y":
        return "YES"
    if ans == "n":
        return "NO"
    return "STOP"


class CosmoAutomator:
    """Low-level WinForms/UIA driver for e-CosmoHealth."""

    def __init__(self, config: dict):
        self.config = config
        self.settings = config["settings"]
        self.defaults = config["defaults"]
        self.diseases = config["diseases"]
        self.delay = float(self.settings.get("action_delay_sec", 0.35))
        self.fuzzy_threshold = float(self.settings.get("fuzzy_match_threshold", 0.75))
        self.app = None
        self.main_win = None
        self.focus_guard: Optional[Callable[[Any, str], None]] = None
        self._active_details_win: Any = None

    def connect(self) -> None:
        title_re = self.settings.get("window_title_regex", ".*e-CosmoHealth.*")
        my_pids = {os.getpid()}
        try:
            my_pids.add(os.getppid())
        except Exception:
            pass
        excluded_classes = {"consolewindowclass", "cascadia_hosting_window_class"}
        excluded_title_parts = ("auto entry", "command prompt", "powershell", "cmd.exe", "windows terminal")

        candidates = []
        for w in Desktop(backend="uia").windows():
            try:
                t = w.window_text() or ""
                t_low = t.lower()
                if any(bad in t_low for bad in excluded_title_parts):
                    continue
                try:
                    if w.process_id() in my_pids:
                        continue
                except Exception:
                    pass
                try:
                    cls_low = (w.class_name() or "").lower()
                    if cls_low in excluded_classes:
                        continue
                except Exception:
                    pass
                if re.search(title_re, t, re.IGNORECASE) and w.is_visible():
                    candidates.append(w)
            except Exception:
                continue

        if not candidates:
            raise RuntimeError("No visible e-CosmoHealth window found.")

        chosen = None
        for w in candidates:
            t = (w.window_text() or "").lower()
            if "ver" in t or "menu" in t:
                chosen = w
                break
        if chosen is None:
            candidates.sort(key=lambda w: w.rectangle().width() * w.rectangle().height(), reverse=True)
            chosen = candidates[0]

        pid = chosen.process_id()
        self.app = Application(backend="uia").connect(process=pid)
        self.main_win = chosen
        self.bring_to_front()
        log(f"Connected to window: {self.main_win.window_text()} (PID {pid}, {len(candidates)} matching windows)")

    def bring_to_front(self) -> None:
        """Bring e-CosmoHealth strictly to the foreground above Command Prompt."""
        try:
            if self.main_win.is_minimized():
                self.main_win.restore()
        except Exception:
            pass
        try:
            self.main_win.set_focus()
            _wait(0.35)
        except Exception:
            pass

    def _is_usable_window(self, win) -> bool:
        try:
            if not win.is_visible():
                return False
            r = win.rectangle()
            return r.width() > 120 and r.height() > 100
        except Exception:
            return False

    def _find_child_window(self, title_regex: str, timeout: float = 3.0):
        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                for w in self.main_win.descendants(control_type="Window"):
                    if re.search(title_regex, w.window_text() or "", re.IGNORECASE) and self._is_usable_window(w):
                        return w
            except Exception:
                pass
            try:
                for w in Desktop(backend="uia").windows():
                    if re.search(title_regex, w.window_text() or "", re.IGNORECASE) and self._is_usable_window(w):
                        return w
            except Exception:
                pass
            _wait(0.2)
        return None

    def get_opd_details_window(self, timeout: float = 5.0, require_ready: bool = False):
        """
        Find a visible, non-minimized OPD Details window.
        When require_ready=True, also verifies its Tab control is visible so we never
        act on a stale, closing, or half-loaded MDI child.
        """
        details_re = self.settings.get("opd_details_title_regex", ".*OPD Details.*")
        end_time = time.time() + timeout
        while time.time() < end_time:
            win = self._find_child_window(details_re, timeout=0.4)
            if win is not None:
                if not require_ready:
                    return win
                try:
                    tabs = [t for t in win.descendants(control_type="Tab") if t.is_visible()]
                    if tabs:
                        return win
                except Exception:
                    pass
            _wait(0.2)
        return None

    def get_opd_management_window(self, timeout: float = 3.0):
        mgmt_re = self.settings.get("opd_management_title_regex", ".*OPD Management.*")
        return self._find_child_window(mgmt_re, timeout=timeout)

    def activate_mdi_child(self, child_win) -> None:
        """Bring main_win and the target WinForms MDI child window cleanly to focus."""
        self.bring_to_front()
        try:
            if hasattr(child_win, "is_minimized") and child_win.is_minimized():
                child_win.restore()
        except Exception:
            pass
        try:
            child_win.set_focus()
            _wait(0.2)
        except Exception:
            pass
        try:
            r = child_win.rectangle()
            if r.width() > 160 and r.height() > 100:
                pyautogui.click(r.left + 80, r.top + 12)
                _wait(0.15)
        except Exception:
            pass

    def close_help_if_open(self) -> None:
        """If 'e-CosmoHealth : Help....' (Filter Criteria) is open, close it."""
        help_win = self._find_child_window(r".*Help.*", timeout=0.35)
        if help_win is not None:
            try:
                help_win.set_focus()
                keyboard.send_keys("{ESC}")
                _wait(0.3)
            except Exception:
                pass

    def open_opd_management_if_needed(self):
        """Ensure OPD Management is open (presses Alt+D from main menu if not open)."""
        self.bring_to_front()
        mgmt_win = self.get_opd_management_window(timeout=1.0)
        if mgmt_win is not None:
            return mgmt_win

        log("  [Agent 1: Navigator] Opening OPD Management via Alt+D...")
        keyboard.send_keys("%d")
        _wait(0.8)
        mgmt_win = self.get_opd_management_window(timeout=4.0)
        if mgmt_win is not None:
            return mgmt_win

        # Fallback: click OPD menu item -> OPD Management
        try:
            for item in self.main_win.descendants(control_type="MenuItem"):
                if (item.window_text() or "").replace("&", "").strip().lower() == "opd":
                    item.click_input()
                    _wait(0.4)
                    break
            for item in self.main_win.descendants(control_type="MenuItem"):
                if "opd management" in (item.window_text() or "").replace("&", "").strip().lower():
                    item.click_input()
                    _wait(0.8)
                    break
        except Exception:
            pass
        return self.get_opd_management_window(timeout=3.5)

    def _find_control_right_of_label(self, parent_win, label_text: str, control_types: Tuple[str, ...]):
        """Find the nearest visible control immediately to the right of a static label."""
        target = label_text.strip().lower().rstrip(":")
        label_rect = None
        for lbl in parent_win.descendants(control_type="Text"):
            try:
                txt = (lbl.window_text() or "").strip().lower().rstrip(":")
                if txt == target and lbl.is_visible():
                    label_rect = lbl.rectangle()
                    break
            except Exception:
                continue
        if label_rect is None:
            return None

        best = None
        best_dist = 10**9
        for ctype in control_types:
            for ctrl in parent_win.descendants(control_type=ctype):
                try:
                    if not ctrl.is_visible():
                        continue
                    r = ctrl.rectangle()
                    if r.left >= label_rect.right - 8 and abs(r.top - label_rect.top) <= 18 and r.height() < 45:
                        dist = r.left - label_rect.right
                        if dist < best_dist:
                            best_dist = dist
                            best = ctrl
                except Exception:
                    continue
        return best

    def set_opd_management_date(self, mgmt_win, date_tuple: Tuple[str, str, str]) -> bool:
        """Set the WinForms DateTimePicker (DD/MM/YYYY) in OPD Management."""
        dd, mm, yyyy = date_tuple
        log(f"  [Agent 1: Navigator] Setting OPD Date to {dd}/{mm}/{yyyy}...")
        date_ctrl = self._find_control_right_of_label(
            mgmt_win, "Date", ("Pane", "Edit", "Custom", "ComboBox")
        )
        if date_ctrl is not None:
            r = date_ctrl.rectangle()
            click_x = r.left + 12
            click_y = (r.top + r.bottom) // 2
        else:
            # Fallback to standard top-left Date box position inside OPD Management
            mr = mgmt_win.rectangle()
            click_x = mr.left + 115
            click_y = mr.top + 64

        pyautogui.click(click_x, click_y)
        _wait(0.2)
        keyboard.send_keys(f"{dd}{{RIGHT}}{mm}{{RIGHT}}{yyyy}")
        _wait(0.3)
        return True

    def select_opd_management_department(self, mgmt_win, department: str = "KAUMARABHRITYA") -> bool:
        """
        Select Department in OPD Management (defaults to KAUMARABHRITYA).
        When opened via Alt+D, 'e-CosmoHealth : Help....' is ALREADY open for Department:
        we type the prefix (e.g. 'KAUMAR') straight into Filter Criteria and press Enter.
        """
        dept_clean = (department or "KAUMARABHRITYA").strip().upper()
        filter_prefix = dept_clean[:6] if len(dept_clean) >= 6 else dept_clean

        # Check if Alt+D already opened 'e-CosmoHealth : Help....' for Department
        help_win = self._find_child_window(r".*Help.*", timeout=0.8)
        if help_win is not None:
            log(f"  [Agent 1: Navigator] Department Help popup already open (from Alt+D); filtering '{filter_prefix}'...")
            try:
                help_win.set_focus()
                _wait(0.2)
            except Exception:
                pass
            keyboard.send_keys("{HOME}+{END}{BACKSPACE}")
            _wait(0.08)
            keyboard.send_keys(filter_prefix, with_spaces=True)
            _wait(0.5)
        else:
            dept_box = self._find_control_right_of_label(mgmt_win, "Department", ("Edit", "Document"))
            if dept_box is not None:
                existing = self.read_edit_text(dept_box, allow_clipboard_fallback=False).strip().upper()
                if existing == dept_clean:
                    log(f"  [Agent 1: Navigator] Department already set to '{dept_clean}'.")
                    return True
                dept_box.click_input()
            else:
                mr = mgmt_win.rectangle()
                pyautogui.click(mr.left + 320, mr.top + 64)
            _wait(0.25)

            log(f"  [Agent 1: Navigator] Selecting Department '{dept_clean}' (typing '{filter_prefix}')...")
            keyboard.send_keys("{HOME}+{END}{BACKSPACE}")
            _wait(0.08)
            keyboard.send_keys(filter_prefix, with_spaces=True)
            _wait(0.6)
            help_win = self._find_child_window(r".*Help.*", timeout=2.5)
        if help_win is not None:
            try:
                help_win.set_focus()
                _wait(0.2)
            except Exception:
                pass
            # If the filter box inside Help didn't receive the full prefix, type it cleanly
            try:
                help_edits = [e for e in help_win.descendants(control_type="Edit") if e.is_visible()]
                if help_edits:
                    cur = self.read_edit_text(help_edits[0], allow_clipboard_fallback=False).strip().upper()
                    if filter_prefix not in cur:
                        help_edits[0].click_input()
                        _wait(0.1)
                        keyboard.send_keys("{HOME}+{END}{BACKSPACE}" + filter_prefix, with_spaces=True)
                        _wait(0.45)
            except Exception:
                pass

            # Try clicking exact matching row in Help if visible, then press Enter
            clicked_match = False
            try:
                for item in help_win.descendants(control_type="DataItem"):
                    txt = self.read_edit_text(item, allow_clipboard_fallback=False).strip().upper()
                    if dept_clean in txt and item.is_visible():
                        item.click_input()
                        _wait(0.2)
                        clicked_match = True
                        break
            except Exception:
                pass

            keyboard.send_keys("{ENTER}")
            _wait(0.45)
            # If Help stayed open (e.g. first Enter moved focus to grid), press Enter once more
            if self._find_child_window(r".*Help.*", timeout=0.5) is not None:
                if not clicked_match:
                    keyboard.send_keys("{DOWN}")
                    _wait(0.15)
                keyboard.send_keys("{ENTER}")
                _wait(0.45)
        else:
            keyboard.send_keys("{ENTER}")
            _wait(0.35)
        return True

    def click_opd_management_go(self, mgmt_win) -> bool:
        """Click the 'Go' button in OPD Management and wait for the patient table to load."""
        log("  [Agent 1: Navigator] Clicking 'Go' to load OPD patient list...")
        if self.click_button(mgmt_win, "Go"):
            _wait(1.5)
            return True
        # Fallback: top-right Go button position inside OPD Management
        try:
            mr = mgmt_win.rectangle()
            pyautogui.click(mr.right - 45, mr.top + 64)
            _wait(1.5)
            return True
        except Exception:
            return False

    def click_first_patient_row_fallback(self, mgmt_win, grid_ctrl=None) -> Tuple[int, int]:
        """
        Click Row 1 inside the bottom patient table using safe viewport coordinates
        (past left row-header gutter & below column header) even if UIA exposes 0 row objects.
        """
        self.bring_to_front()
        if grid_ctrl is not None:
            grect = grid_ctrl.rectangle()
            x = grect.left + min(140, max(85, grect.width() // 4))
            y = grect.top + 38
        else:
            mr = mgmt_win.rectangle()
            x = mr.left + 150
            y = mr.top + 175
        pyautogui.click(x, y)
        _wait(0.25)
        return (x, y)

    def scroll_patient_table_to_top(self, mgmt_win) -> None:
        """
        After clicking Go, e-CosmoHealth scrolls the patient table to the bottom.
        Click safely inside the grid and press Ctrl+Home to jump straight to SrNo 1.
        """
        log("  [Agent 1: Navigator] Scrolling patient table back to top (SrNo 1)...")
        grid, _ = self.get_patient_grid_rows(mgmt_win)
        self.click_first_patient_row_fallback(mgmt_win, grid)
        keyboard.send_keys("^{HOME}")
        _wait(0.3)
        keyboard.send_keys("{PGUP 5}")
        _wait(0.2)
        keyboard.send_keys("^{HOME}")
        _wait(0.35)

    def get_patient_grid_rows(self, mgmt_win):
        """
        Find the bottom patient DataGridView in OPD Management and return
        (grid, visible_data_rows) sorted top-to-bottom.
        WinForms DataGridView exposes rows as direct 'Custom' children ('Row 0', 'Row 1', ...)
        and individual cells as 'DataItem' descendants. Always prefer direct 'Custom' rows
        and strictly exclude the 'Top Row' header, select-all corner, and clipped rows.
        """
        mgmt_rect = mgmt_win.rectangle()
        grids = []
        for ctype in ("Table", "DataGrid"):
            for g in mgmt_win.descendants(control_type=ctype):
                try:
                    r = g.rectangle()
                    if g.is_visible() and r.height() > 60 and r.width() > 200:
                        grids.append(g)
                except Exception:
                    continue

        if not grids:
            return None, []

        grids.sort(
            key=lambda g: (
                g.rectangle().bottom > (mgmt_rect.top + mgmt_rect.bottom) // 2,
                g.rectangle().width() * g.rectangle().height(),
            ),
            reverse=True,
        )
        grid = grids[0]
        grect = grid.rectangle()

        # Detect header row bottom so we NEVER include column headers or Top-Left Select-All corner
        header_bottom = grect.top + 22
        try:
            for ch in grid.children():
                name = (ch.window_text() or "").strip().lower()
                ctype = getattr(getattr(ch, "element_info", None), "control_type", "")
                if ctype == "Header" or "top row" in name or "header" in name:
                    hr = ch.rectangle()
                    if hr.height() > 10 and hr.bottom > header_bottom:
                        header_bottom = hr.bottom
        except Exception:
            pass

        visible_bottom = grect.bottom - 18  # stay above horizontal scrollbar

        # 1. Preferred: direct row children ('Custom' / 'DataItem' / 'ListItem') of DataGridView
        row_map = {}
        try:
            direct_children = list(grid.children())
        except Exception:
            direct_children = []

        for r in direct_children:
            try:
                ctype = getattr(getattr(r, "element_info", None), "control_type", "")
                if ctype not in ("Custom", "DataItem", "ListItem"):
                    continue
                txt = (r.window_text() or "").strip().lower()
                if "header" in txt or "top row" in txt or "horizontal" in txt or "vertical" in txt:
                    continue
                if not r.is_visible():
                    continue
                rect = r.rectangle()
                if rect.height() < 12 or rect.width() < 80:
                    continue
                if rect.top < header_bottom - 2 or rect.bottom > visible_bottom + 4:
                    continue
                row_map.setdefault(rect.top, r)
            except Exception:
                continue

        # 2. Fallback: group visible DataItem cells strictly inside data columns by row Y
        if not row_map:
            for cell in grid.descendants(control_type="DataItem"):
                try:
                    txt = (cell.window_text() or "").strip().lower()
                    if "header" in txt or "top row" in txt:
                        continue
                    if not cell.is_visible():
                        continue
                    rect = cell.rectangle()
                    if rect.height() < 12 or rect.width() < 25:
                        continue
                    if rect.top < header_bottom - 2 or rect.bottom > visible_bottom + 4:
                        continue
                    if rect.left >= grect.left + 45 and rect.right <= grect.right - 20:
                        row_map.setdefault(rect.top, cell)
                except Exception:
                    continue

        rows = [row_map[y] for y in sorted(row_map.keys())]
        return grid, rows

    def get_row_signature(self, row_ctrl) -> str:
        """Read a lightweight text signature of a grid row to confirm row advancement."""
        parts = []
        try:
            for cell in row_ctrl.children():
                try:
                    val = self.read_edit_text(cell, allow_clipboard_fallback=False)
                    if val:
                        parts.append(val)
                    if len(parts) >= 3:
                        break
                except Exception:
                    continue
        except Exception:
            pass
        if not parts:
            try:
                val = self.read_edit_text(row_ctrl, allow_clipboard_fallback=False)
                if val:
                    parts.append(val)
            except Exception:
                pass
        return "|".join(parts)

    def find_selected_row_index(self, rows) -> int:
        """
        Return the 0-based index of the currently focused/selected row, or -1 if undetermined.
        Checks both the row container and its child cells for MSAA Focused (0x4) / Selected (0x2),
        and ignores accidental multi-row selection.
        """
        selected_indices = []
        focused_idx = -1

        for idx, r in enumerate(rows):
            is_sel = False
            is_foc = False
            try:
                if r.is_selected():
                    is_sel = True
            except Exception:
                pass
            try:
                state = r.legacy_properties().get("State", 0) or 0
                if state & 0x4:
                    is_foc = True
                if state & 0x2:
                    is_sel = True
            except Exception:
                pass

            if not (is_sel or is_foc):
                try:
                    for cell in r.children():
                        cstate = cell.legacy_properties().get("State", 0) or 0
                        if cstate & 0x4:
                            is_foc = True
                            break
                        if cstate & 0x2:
                            is_sel = True
                except Exception:
                    pass

            if is_foc:
                focused_idx = idx
            if is_sel:
                selected_indices.append(idx)

        if focused_idx >= 0:
            return focused_idx
        if len(selected_indices) == 1:
            return selected_indices[0]
        return -1

    def open_row_by_enter(self, grid_ctrl, row_ctrl) -> Tuple[int, int]:
        """
        Single-click ONE data cell strictly inside grid_ctrl's visible data columns
        (past the ~45px row-header gutter, never the top-left Select-All corner) to focus
        and select that single row, then press Enter on the keyboard to open OPD Details.
        """
        self.bring_to_front()
        grect = grid_ctrl.rectangle()
        rrect = row_ctrl.rectangle()

        safe_left = max(rrect.left + 60, grect.left + 75)
        safe_right = min(rrect.right - 25, grect.right - 35)
        if safe_left <= safe_right:
            x = min(safe_left + 40, (safe_left + safe_right) // 2)
        else:
            x = grect.left + min(120, max(65, grect.width() // 3))

        y = max(grect.top + 30, min((rrect.top + rrect.bottom) // 2, grect.bottom - 22))

        # Single click selects ONLY this one row and puts keyboard focus inside the patient grid
        pyautogui.click(x, y)
        _wait(0.25)
        # Press Enter to open OPD Details for this selected patient
        keyboard.send_keys("{ENTER}")
        _wait(0.7)
        return (x, y)

    def get_tab_control(self, details_win):
        tabs = details_win.descendants(control_type="Tab")
        if not tabs:
            raise RuntimeError("Could not find Tab control inside OPD Details.")
        return tabs[0]

    def select_tab(self, details_win, tab_name: str) -> None:
        tab_ctrl = self.get_tab_control(details_win)
        for item in tab_ctrl.descendants(control_type="TabItem"):
            if (item.window_text() or "").strip().lower() == tab_name.strip().lower():
                try:
                    item.click_input()
                except Exception:
                    item.select()
                _wait(max(self.delay, 0.4))
                return
        raise RuntimeError(f"Tab '{tab_name}' not found in OPD Details.")

    def read_patient_name(self, details_win) -> str:
        """Read Patient Name Edit above OPD Details Tab control without touching tabs or focus."""
        try:
            tab_ctrl = self.get_tab_control(details_win)
            tab_top = tab_ctrl.rectangle().top if tab_ctrl is not None else 260
            header_edits = []
            for e in details_win.descendants(control_type="Edit"):
                try:
                    r = e.rectangle()
                    if e.is_visible() and r.bottom <= tab_top + 4 and r.width() > 30:
                        header_edits.append((r, e))
                except Exception:
                    continue
            if not header_edits:
                return ""
            # Preferred: match left-side Text label containing "patient" and "name"
            for lbl in details_win.descendants(control_type="Text"):
                try:
                    txt = (lbl.window_text() or "").strip().lower()
                    lr = lbl.rectangle()
                    if lr.bottom <= tab_top + 4 and "patient" in txt and "name" in txt:
                        cands = []
                        for r, e in header_edits:
                            if abs(r.top - lr.top) <= 18 and r.left >= lr.right - 8:
                                cands.append((r.left, e))
                        if cands:
                            cands.sort(key=lambda item: item[0])
                            val = self.read_edit_text(cands[0][1], allow_clipboard_fallback=False)
                            if val:
                                return val.strip()
                except Exception:
                    continue
            # Fallback: header Edits sorted top-to-bottom, left-to-right (Entry No, Case Paper No, Patient Name)
            header_edits.sort(key=lambda item: (item[0].top // 18, item[0].left))
            if len(header_edits) >= 3:
                target = header_edits[2][1]
            else:
                target = max(header_edits, key=lambda item: item[0].width())[1]
            return self.read_edit_text(target, allow_clipboard_fallback=False).strip()
        except Exception:
            return ""

    def get_tab_edit_boxes(self, details_win):
        """
        Return visible Edit / Document controls inside the active tab area
        (below the tab headers), sorted top-to-bottom, then left-to-right.
        """
        tab_ctrl = self.get_tab_control(details_win)
        tab_rect = tab_ctrl.rectangle()
        header_bottom = tab_rect.top + 26

        seen_rects = set()
        edits = []
        for ctype in ("Edit", "Document"):
            for ctrl in tab_ctrl.descendants(control_type=ctype):
                try:
                    if not ctrl.is_visible():
                        continue
                    r = ctrl.rectangle()
                    if r.top >= header_bottom and r.width() > 15 and r.height() > 10:
                        rect_key = (r.left, r.top, r.right, r.bottom)
                        if rect_key not in seen_rects:
                            seen_rects.add(rect_key)
                            edits.append((r.top, r.left, ctrl))
                except Exception:
                    continue

        edits.sort(key=lambda x: (x[0], x[1]))
        return [ctrl for _, _, ctrl in edits]

    def get_main_multiline_box(self, details_win):
        """
        Pick the LARGE multiline text box in the active tab (skipping the thin
        single-line lookup bar at the top that pops up 'e-CosmoHealth : Help....').
        """
        edits = self.get_tab_edit_boxes(details_win)
        if not edits:
            return None
        edits_by_height = sorted(edits, key=lambda c: c.rectangle().height(), reverse=True)
        return edits_by_height[0]

    def get_general_exam_top_boxes(self, details_win):
        """Return the 5 single-line boxes on the General Exam top row sorted left-to-right."""
        edits = self.get_tab_edit_boxes(details_win)
        small = [c for c in edits if c.rectangle().height() < 45 and c.rectangle().width() < 200]
        if not small:
            return []
        min_top = min(c.rectangle().top for c in small)
        top_row = [c for c in small if abs(c.rectangle().top - min_top) <= 20]
        top_row.sort(key=lambda c: c.rectangle().left)
        return top_row

    def has_button_enabled(self, parent_win, button_text: str) -> bool:
        target = button_text.strip().lower()
        for btn in parent_win.descendants(control_type="Button"):
            try:
                txt = (btn.window_text() or "").replace("&", "").strip().lower()
                if txt == target and btn.is_visible() and btn.is_enabled():
                    return True
            except Exception:
                continue
        return False

    def is_in_modify_mode(self, details_win) -> bool:
        """In e-CosmoHealth, 'Modify' turns into 'Save' once edit mode is active."""
        return self.has_button_enabled(details_win, "Save")

    def ensure_modify_mode(self, details_win) -> bool:
        """
        Check whether we are already in Modify mode (Save enabled).
        If not, click Modify and verify Save becomes enabled before proceeding.
        """
        if self.is_in_modify_mode(details_win):
            log("  [Agent 2: Clinical] Already in Modify mode (Save button is active).")
            return True

        log("  [Agent 2: Clinical] Clicking 'Modify' first so all fields can be edited...")
        if not self.click_button(details_win, "Modify"):
            log("  [ERROR] Could not find/click 'Modify' button.")
            return False

        for _ in range(10):
            if self.is_in_modify_mode(details_win):
                log("  [Agent 2: Clinical] Confirmed Modify mode active (Save button enabled).")
                return True
            _wait(0.25)

        log("  [ERROR] Clicked 'Modify', but 'Save' button did not become active.")
        return False

    def _control_or_child_has_focus(self, ctrl) -> bool:
        try:
            if ctrl.has_keyboard_focus():
                return True
        except Exception:
            pass
        try:
            for child in ctrl.descendants():
                if child.has_keyboard_focus():
                    return True
        except Exception:
            pass
        return False

    def focus_edit_control(self, edit_ctrl) -> bool:
        """Strictly verify an Edit/Document control is visible, enabled, and holds keyboard focus."""
        try:
            if not edit_ctrl.is_visible() or not edit_ctrl.is_enabled():
                return False
            ctype = getattr(getattr(edit_ctrl, "element_info", None), "control_type", "Edit")
            if ctype and ctype not in ("Edit", "Document"):
                return False
            try:
                edit_ctrl.set_focus()
                _wait(0.08)
            except Exception:
                pass
            if not edit_ctrl.has_keyboard_focus():
                edit_ctrl.click_input()
                _wait(0.12)
            if not edit_ctrl.has_keyboard_focus():
                try:
                    edit_ctrl.set_focus()
                    _wait(0.1)
                except Exception:
                    pass
            return bool(edit_ctrl.has_keyboard_focus())
        except Exception:
            return False

    def read_edit_text(self, edit_ctrl, allow_clipboard_fallback: bool = True) -> str:
        """
        Read actual text VALUE inside a WinForms TextBox/RichTextBox.
        IMPORTANT: Never reads accessible 'Name' (which holds the nearby label like 'CVS'
        even when the textbox itself is empty!).
        """
        # Layer 1: UIA ValuePattern
        try:
            val = edit_ctrl.get_value()
            if val is not None and str(val).strip():
                return str(val).strip()
        except Exception:
            pass

        # Layer 2: MSAA LegacyIAccessible Value ONLY (never 'Name'!)
        try:
            legacy = edit_ctrl.legacy_properties()
            val = legacy.get("Value")
            if val is not None and str(val).strip():
                return str(val).strip()
        except Exception:
            pass

        # Layer 2.5: UIA TextPattern (reads WinForms RichTextBox/Document with zero Ctrl+A)
        try:
            iface_text = getattr(edit_ctrl, "iface_text", None)
            if iface_text is not None:
                val = iface_text.DocumentRange.GetText(-1)
                if val is not None and str(val).strip():
                    return str(val).strip()
        except Exception:
            pass

        # Layer 3: Clipboard fallback ONLY when Supervisor FocusGuard & edit focus pass
        if allow_clipboard_fallback:
            if self.focus_guard is not None:
                self.focus_guard(edit_ctrl, "read_clipboard")
            if not self.focus_edit_control(edit_ctrl):
                return ""

            old_clip = ""
            clipboard_touched = False
            try:
                try:
                    old_clip = pyperclip.paste()
                except Exception:
                    pass
                pyperclip.copy("")
                clipboard_touched = True
                keyboard.send_keys("^a")
                _wait(0.08)
                keyboard.send_keys("^c")
                _wait(0.12)
                copied = (pyperclip.paste() or "").strip()
                if is_table_dump_text(copied):
                    raise FocusGuardViolation("Clipboard captured OPD Management table instead of diagnosis textbox.")
                if copied:
                    return copied
            except FocusGuardViolation:
                raise
            except Exception:
                pass
            finally:
                if clipboard_touched:
                    try:
                        pyperclip.copy(old_clip)
                    except Exception:
                        pass

        return ""

    def set_edit_text(self, edit_ctrl, value: str) -> bool:
        """Reliably replace text in a WinForms Edit box (supports multi-line), focus-guarded."""
        if self.focus_guard is not None:
            self.focus_guard(edit_ctrl, "set_edit_text")
        if not self.focus_edit_control(edit_ctrl):
            raise FocusGuardViolation("Target Edit control did not acquire keyboard focus; blocked Ctrl+A.")
        pyperclip.copy(value)
        _wait(0.08)
        keyboard.send_keys("^a{BACKSPACE}")
        _wait(0.08)
        keyboard.send_keys("^v")
        _wait(0.15)
        return True

    def set_numeric_text(self, edit_ctrl, digits: str) -> bool:
        """
        Type ONLY numeric digits directly into Temp/Pulse/RR.
        NEVER sends Ctrl+A (WinForms KeyPress treats Ctrl+A as a non-digit character
        and pops up 'Do not Enter Characters....'). Uses End + Backspace + Delete instead.
        """
        clean = re.sub(r"[^0-9]", "", str(digits or "")).strip()
        if not clean:
            return False
        if not self.focus_edit_control(edit_ctrl):
            log("  [WARN] Skipped numeric write because target General Exam box did not acquire focus.")
            return False
        keyboard.send_keys("{END}{BACKSPACE 6}{DELETE 6}")
        _wait(0.08)
        keyboard.send_keys(clean)
        _wait(0.15)
        return True

    def set_bp_text(self, edit_ctrl, bp_value: str) -> bool:
        """Type BP like '120/80' without Ctrl+A so WinForms never pops up character errors."""
        clean = re.sub(r"[^0-9/]", "", str(bp_value or "")).strip()
        if not clean:
            return False
        if not self.focus_edit_control(edit_ctrl):
            log("  [WARN] Skipped BP write because target box did not acquire focus.")
            return False
        keyboard.send_keys("{END}{BACKSPACE 10}{DELETE 10}")
        _wait(0.08)
        keyboard.send_keys(clean)
        _wait(0.15)
        return True

    def get_department_profile(self, department: str) -> Dict[str, Any]:
        """Return department rules (KB skips BP/SPO2/Others & uses templates; other depts fill all + direct Rx)."""
        depts = self.config.get("departments", {})
        dept_u = (department or "KAUMARABHRITYA").strip().upper()
        if dept_u in depts:
            return dict(depts[dept_u])
        for k, v in depts.items():
            if dept_u == str(v.get("short_code", "")).upper() or dept_u in k:
                return dict(v)
        # Default for any newly typed non-KB department
        return {
            "short_code": dept_u[:2] or "OP",
            "fill_bp_spo2": True,
            "fill_general_exam_others": True,
            "randomize_vitals": True,
            "use_prescription_template": False,
        }

    def click_button(self, parent_win, button_text: str) -> bool:
        target = button_text.strip().lower()
        for btn in parent_win.descendants(control_type="Button"):
            try:
                txt = (btn.window_text() or "").replace("&", "").strip().lower()
                if txt == target and btn.is_visible() and btn.is_enabled():
                    btn.click_input()
                    _wait(self.delay)
                    return True
            except Exception:
                continue
        return False

    def is_prescription_filled(self, details_win) -> bool:
        """
        Return True ONLY if the Prescription grid actually has at least one medicine row.
        Never trusts a template name sitting in the ComboBox alone.
        """
        self.select_tab(details_win, "Prescription")
        return self.prescription_grid_has_rows(details_win)

    def prescription_grid_has_rows(self, details_win) -> bool:
        """Return True if the Prescription grid currently has at least one real medicine row loaded."""
        ignored_tokens = {
            "(null)", "null", "none", "n/a", "select", "--select--",
            "medicine", "medicine name", "drug name", "item name",
            "dosage", "dose", "duration", "days", "instructions",
            "instruction", "qty", "quantity", "remark", "remarks",
            "anupan", "sr no", "sr.no", "morning", "afternoon", "night",
            "frequency", "route",
        }
        try:
            tab_ctrl = self.get_tab_control(details_win)
            for ctype in ("DataGrid", "Table"):
                for g in tab_ctrl.descendants(control_type=ctype):
                    if not g.is_visible():
                        continue
                    for cell in g.descendants(control_type="DataItem"):
                        try:
                            name_l = (cell.window_text() or "").strip().lower()
                            if "header" in name_l or "top row" in name_l:
                                continue
                            raw = self.read_edit_text(cell, allow_clipboard_fallback=False)
                            if not raw:
                                continue
                            for part in raw.split(";"):
                                token = part.strip()
                                if token and token.lower() not in ignored_tokens and re.search(r"[A-Za-z]{3,}", token):
                                    return True
                        except Exception:
                            continue
        except Exception:
            pass
        return False

    def select_prescription_template(self, details_win, template_name: str, disease_key: str = "") -> Tuple[str, bool]:
        """
        Selects the matching KB template in the Prescription -> Template ComboBox
        and presses Enter until the medicine grid populates.
        Returns (selected_template_name, grid_loaded_bool).
        """
        target_name = (template_name or "").strip()
        if not target_name and disease_key:
            target_name = f"{disease_key} KB"
        if not target_name:
            return "", False

        self.select_tab(details_win, "Prescription")
        tab_ctrl = self.get_tab_control(details_win)
        tab_rect = tab_ctrl.rectangle()

        combos = []
        for c in tab_ctrl.descendants(control_type="ComboBox"):
            try:
                if c.is_visible() and c.rectangle().top >= tab_rect.top + 20:
                    combos.append((c.rectangle().top, c.rectangle().left, c))
            except Exception:
                continue

        if not combos:
            log("  [WARN] Template ComboBox not found in Prescription tab.")
            return "", False

        combos.sort(key=lambda x: (x[0], x[1]))
        combo = combos[0][2]

        selected = ""

        # Method 1: Direct UIA select
        try:
            combo.select(target_name)
            _wait(max(self.delay, 0.4))
            selected = target_name
        except Exception:
            pass

        # Method 2: Expand dropdown and click exact or fuzzy-matched KB ListItem
        if not selected:
            try:
                combo.expand()
                _wait(0.35)
                items = []
                for it in combo.descendants(control_type="ListItem"):
                    txt = (it.window_text() or "").strip()
                    if txt:
                        items.append((txt, it))
                if not items:
                    for it in Desktop(backend="uia").descendants(control_type="ListItem"):
                        txt = (it.window_text() or "").strip()
                        if txt and it.is_visible():
                            items.append((txt, it))

                norm_target = normalize_text(target_name)
                for txt, it in items:
                    if normalize_text(txt) == norm_target:
                        it.click_input()
                        _wait(max(self.delay, 0.4))
                        selected = txt
                        break

                if not selected:
                    best_ratio = 0.0
                    best_item = None
                    for txt, it in items:
                        ratio = difflib.SequenceMatcher(None, norm_target, normalize_text(txt)).ratio()
                        if "kb" in normalize_text(txt):
                            ratio += 0.05
                        if ratio > best_ratio:
                            best_ratio = ratio
                            best_item = (txt, it)

                    if best_item and best_ratio >= 0.78:
                        best_item[1].click_input()
                        _wait(max(self.delay, 0.4))
                        selected = best_item[0]
            except Exception:
                pass

        # Method 3: Click ComboBox, clear without Ctrl+A, and type template name + Enter
        if not selected:
            try:
                combo.click_input()
                _wait(0.2)
                if self._control_or_child_has_focus(combo):
                    keyboard.send_keys("{HOME}+{END}{BACKSPACE}")
                    _wait(0.06)
                    keyboard.send_keys(target_name + "{ENTER}", with_spaces=True)
                    _wait(max(self.delay, 0.5))
                    selected = target_name
                else:
                    log(f"  [WARN] Template ComboBox did not acquire focus for '{target_name}'.")
                    return "", False
            except Exception as exc:
                log(f"  [WARN] Could not select Prescription Template '{target_name}': {exc}")
                return "", False

        # Press Enter on the Template ComboBox ONLY while the grid is still empty
        for _ in range(2):
            if self.prescription_grid_has_rows(details_win):
                break
            try:
                combo.set_focus()
                _wait(0.15)
                if not self._control_or_child_has_focus(combo):
                    combo.click_input()
                    _wait(0.15)
                if not self._control_or_child_has_focus(combo):
                    break
                keyboard.send_keys("{ENTER}")
                _wait(max(self.delay, 0.6))
            except Exception:
                break

        loaded = self.prescription_grid_has_rows(details_win)
        if not loaded:
            log(f"  [WARN] Template '{selected}' selected, but Prescription grid still appears empty.")
        return selected, loaded

    def _help_has_zero_records(self, help_win) -> bool:
        """Check if e-CosmoHealth : Help.... shows 'No of Records = 0'."""
        try:
            for lbl in help_win.descendants(control_type="Text"):
                txt = (lbl.window_text() or "").strip().lower()
                if "no of records" in txt and ("= 0" in txt or "=0" in txt):
                    return True
        except Exception:
            pass
        return False

    def _select_opd_help_item(self, target_value: str, field_label: str) -> Optional[str]:
        """
        Select an existing item strictly from 'e-CosmoHealth : Help....' (Filter Criteria).
        Types a concise prefix (4 chars for Medicine/Instructions, full short code for Dosage/Duration)
        so Filter Criteria opens with matching hospital records, then picks the best match.
        """
        raw = (target_value or "").strip()
        if not raw:
            return None

        # Build progressive Filter Criteria fallback queries so if the primary term
        # returns 0 records we try valid master-list alternatives instead of pasting raw text.
        queries: List[str] = []
        raw_upper = raw.upper()
        if field_label == "Dosage":
            # Hospital e-CosmoHealth Dosage master list uses '1-1' (not '1-0-1')
            if raw_upper in ("1-0-1", "1-0-1 BD", "BD", "TWICE DAILY", "1-1"):
                raw = "1-1"
                raw_upper = "1-1"
            elif raw_upper in ("TDS", "TID", "THRICE DAILY", "1-1-1"):
                raw = "1-1-1"
                raw_upper = "1-1-1"
            elif raw_upper in ("HS", "H.S.", "AT NIGHT", "0-0-1"):
                raw = "0-0-1"
                raw_upper = "0-0-1"
            elif raw_upper in ("OD", "ONCE DAILY", "1-0-0"):
                raw = "1-0-0"
                raw_upper = "1-0-0"
            queries = [raw_upper[:5], raw_upper[:3], "1-1", "10 ML BD", "1tsp bd", "1"]
        elif field_label == "Duration":
            digits = re.sub(r"[^0-9]", "", raw_upper)
            queries = [raw_upper[:5]]
            if digits:
                queries.append(digits)
            queries.extend(["7", "10", "15", "1"])
        elif field_label == "Instructions":
            canonical_instr, queries = resolve_instruction_candidates(raw)
            if canonical_instr:
                raw = canonical_instr
                raw_upper = canonical_instr.upper()
        else:
            words = [w for w in re.split(r"\s+", raw_upper) if len(w) >= 3]
            queries = [raw_upper[:4], raw_upper[:3]]
            if len(words) > 1:
                queries.append(words[1][:4])

        # Deduplicate while preserving order
        seen_q = set()
        ordered_queries: List[str] = []
        for q in queries:
            q_clean = q.strip()
            if q_clean and q_clean not in seen_q:
                seen_q.add(q_clean)
                ordered_queries.append(q_clean)

        prefix = ordered_queries[0]
        active_query = prefix
        keyboard.send_keys(prefix, with_spaces=True)
        time.sleep(0.35)
        help_win = self._find_child_window(r".*Help.*", timeout=3.0)
        if help_win is None:
            log(f"  [Agent 3: Prescription] Help popup did not open for {field_label}='{raw}'.")
            keyboard.send_keys("^a{BACKSPACE}")
            _wait(0.1)
            return None

        try:
            help_win.set_focus()
            _wait(0.15)
        except Exception:
            pass

        # If 0 records for initial query, try alternate Filter Criteria options right inside Help
        if self._help_has_zero_records(help_win):
            found_alt = False
            for alt_q in ordered_queries[1:]:
                try:
                    help_win.set_focus()
                except Exception:
                    pass
                # Focus Filter Criteria edit box if present, else type directly
                filter_edit = None
                try:
                    for ed in help_win.descendants(control_type="Edit"):
                        if ed.is_visible() and ed.is_enabled():
                            filter_edit = ed
                            break
                except Exception:
                    pass
                if filter_edit is not None:
                    try:
                        filter_edit.click_input()
                        _wait(0.08)
                    except Exception:
                        pass
                keyboard.send_keys("^a{BACKSPACE}")
                _wait(0.1)
                keyboard.send_keys(alt_q, with_spaces=True)
                _wait(0.45)
                if not self._help_has_zero_records(help_win):
                    log(f"  [Agent 3: Prescription] Matched {field_label} via fallback filter '{alt_q}'.")
                    active_query = alt_q
                    found_alt = True
                    break
            if not found_alt:
                log(f"  [Agent 3: Prescription] 0 records in {field_label} master list for '{prefix}' (and fallbacks); clearing cell.")
                self.close_help_if_open()
                _wait(0.12)
                keyboard.send_keys("^a{BACKSPACE}")
                _wait(0.1)
                return None

        candidates = []
        try:
            for item in help_win.descendants(control_type="DataItem"):
                if not item.is_visible():
                    continue
                txt = self.read_edit_text(item, allow_clipboard_fallback=False).strip()
                if not txt:
                    wt = (item.window_text() or "").strip()
                    if wt and "row" not in wt.lower() and "header" not in wt.lower():
                        txt = wt
                if txt and not txt.isdigit() and txt not in ("-", "(null)"):
                    candidates.append((txt, item))
        except Exception:
            pass

        # Prefer exact case-insensitive match first (critical so '1-1' beats '1-1-1')
        matched_text, matched_ctrl = None, None
        target_upper = (active_query if field_label == "Dosage" and active_query == "1-1" else raw).strip().upper()
        for c_txt, c_ctrl in candidates:
            if c_txt.strip().upper() == target_upper:
                matched_text, matched_ctrl = c_txt, c_ctrl
                break
        if matched_ctrl is None:
            matched_text, matched_ctrl = pick_best_filter_match(target_upper, candidates)

        if matched_ctrl is not None:
            try:
                matched_ctrl.click_input()
                _wait(0.12)
            except Exception:
                pass
            keyboard.send_keys("{ENTER}")
            _wait(0.35)
            if self._find_child_window(r".*Help.*", timeout=0.35) is not None:
                keyboard.send_keys("{ENTER}")
                _wait(0.25)
            return matched_text

        # If Help has >0 matching records and UIA couldn't read cell strings:
        # In the hospital Dosage master list, filtering '1-1' shows Row 1 = '1-1-1' and Row 2 = '1-1',
        # so press {DOWN} once before {ENTER} when we specifically want '1-1'!
        if not candidates and not self._help_has_zero_records(help_win):
            if field_label == "Dosage" and target_upper == "1-1":
                keyboard.send_keys("{DOWN}")
                _wait(0.15)
            keyboard.send_keys("{ENTER}")
            _wait(0.35)
            if self._find_child_window(r".*Help.*", timeout=0.35) is not None:
                keyboard.send_keys("{ENTER}")
                _wait(0.25)
            return target_upper

        log(f"  [Agent 3: Prescription] '{raw}' not in {field_label} master list; clearing cell.")
        self.close_help_if_open()
        _wait(0.12)
        keyboard.send_keys("^a{BACKSPACE}")
        _wait(0.1)
        return None

    def fill_prescription_grid_directly(self, details_win, medicines: List[Dict[str, Any]]) -> List[str]:
        """
        Fill medicines DIRECTLY into OPD Details -> Prescription grid (zero saved template needed!).
        Exact OPD Details column order: Sr. No | Medicine Name | Dosage | Duration | Qty | Instructions.
        Clicks squarely inside Row 1 'Medicine Name' (past ~75px Sr. No & below ~38px 2-line header).
        """
        if not medicines:
            return []
        self.select_tab(details_win, "Prescription")
        tab_ctrl = self.get_tab_control(details_win)

        grid = None
        for ctype in ("DataGrid", "Table"):
            for g in tab_ctrl.descendants(control_type=ctype):
                try:
                    if g.is_visible() and g.rectangle().height() > 50:
                        grid = g
                        break
                except Exception:
                    continue
            if grid is not None:
                break

        if grid is None:
            log("  [Agent 3: Prescription] Could not find Prescription grid in OPD Details.")
            return []

        # DPI-independent 'Medicine Name' cell coordinate resolution (works at 100%, 125%, 150%+ scaling!)
        grect = grid.rectangle()
        med_x = grect.left + int(grect.width() * 0.24)
        row1_y = grect.top + max(58, int(grect.height() * 0.28))
        row_h = max(24, int(grect.height() * 0.115))

        # Prefer exact UIA HeaderItem('Medicine Name') bottom edge so we NEVER click the column header
        try:
            for hdr in grid.descendants(control_type="HeaderItem"):
                htxt = (hdr.window_text() or "").strip().lower()
                if "medicine" in htxt and "code" not in htxt:
                    hrect = hdr.rectangle()
                    if hrect.width() > 20 and hrect.height() > 10:
                        med_x = (hrect.left + hrect.right) // 2
                        row_h = max(22, int(hrect.height() * 0.58))
                        row1_y = hrect.bottom + max(12, row_h // 2)
                        break
        except Exception:
            pass

        def _focus_med_cell(row_offset: int) -> None:
            try:
                self.bring_to_front()
                details_win.set_focus()
            except Exception:
                pass
            time.sleep(0.14)
            target_x = med_x
            target_y = min(grect.bottom - 24, row1_y + (row_offset * row_h))
            # If UIA exposes the exact Medicine Name DataItem for this row, use its true center
            try:
                med_cells = []
                for cell in grid.descendants(control_type="DataItem"):
                    cname = (cell.window_text() or "").strip().lower()
                    if "medicine name" in cname and cell.is_visible():
                        med_cells.append(cell)
                if 0 <= row_offset < len(med_cells):
                    crect = med_cells[row_offset].rectangle()
                    if crect.width() > 10 and crect.height() > 8:
                        target_x = (crect.left + crect.right) // 2
                        target_y = (crect.top + crect.bottom) // 2
            except Exception:
                pass
            pyautogui.click(target_x, target_y)
            time.sleep(0.18)
            pyautogui.click(target_x, target_y)
            time.sleep(0.22)

        added = []
        for med in medicines:
            med_name = str(med.get("medicine") or "").strip()
            if not med_name:
                continue
            _focus_med_cell(len(added))
            picked_med = self._select_opd_help_item(med_name, "Medicine Name")
            if not picked_med:
                # Retry once with fresh cell activation + F2 edit trigger (handles sluggish WinForms grid)
                keyboard.send_keys("{ESC}")
                time.sleep(0.15)
                _focus_med_cell(len(added))
                try:
                    keyboard.send_keys("{F2}")
                    time.sleep(0.15)
                except Exception:
                    pass
                picked_med = self._select_opd_help_item(med_name, "Medicine Name")
            if not picked_med:
                keyboard.send_keys("{ESC}")
                _wait(0.15)
                continue

            # Column 2: Dosage (Filter Criteria)
            if med.get("dosage"):
                if not self._select_opd_help_item(str(med["dosage"]), "Dosage"):
                    keyboard.send_keys("{ENTER}")
            else:
                keyboard.send_keys("{ENTER}")
            _wait(0.25)

            # Column 3: Duration (Filter Criteria)
            if med.get("duration"):
                if not self._select_opd_help_item(str(med["duration"]), "Duration"):
                    keyboard.send_keys("{ENTER}")
            else:
                keyboard.send_keys("{ENTER}")
            _wait(0.25)

            # Column 4: Qty (direct numeric entry)
            qty = re.sub(r"[^0-9]", "", str(med.get("qty") or "14")) or "14"
            keyboard.send_keys(qty + "{ENTER}")
            _wait(0.25)

            # Column 5: Instructions (Filter Criteria)
            if med.get("instructions"):
                if not self._select_opd_help_item(str(med["instructions"]), "Instructions"):
                    keyboard.send_keys("{ENTER}")
            else:
                keyboard.send_keys("{ENTER}")
            _wait(0.3)

            added.append(picked_med)
            log(f"  [Agent 3: Prescription] Direct grid row added: {picked_med}")
        return added

    def handle_save_popups(self) -> None:
        """Handle 'Record Saved' -> OK, then dismiss up to 2 print confirmation popups (No/Yes)."""
        wait_limit = float(self.settings.get("popup_wait_sec", 4.0))
        want_print = bool(self.settings.get("print_prescription", False))

        if self._dismiss_dialog(expected_btn="OK", timeout=wait_limit):
            log("  [Agent 3: Save] Confirmed 'Record Saved' dialog.")
        else:
            keyboard.send_keys("{ENTER}")
            _wait(0.4)

        btn_choice = "Yes" if want_print else "No"
        for attempt in range(1, 3):
            timeout = wait_limit if attempt == 1 else 1.8
            if self._dismiss_dialog(expected_btn=btn_choice, timeout=timeout):
                log(f"  [Agent 3: Save] Clicked '{btn_choice}' on print confirmation dialog #{attempt}.")
                _wait(0.35)
            elif attempt == 1:
                keyboard.send_keys("%n" if not want_print else "%y")
                _wait(0.4)
            else:
                break

    def _dismiss_dialog(self, expected_btn: str, timeout: float) -> bool:
        end_time = time.time() + timeout
        target = expected_btn.lower()
        while time.time() < end_time:
            try:
                for dlg in Desktop(backend="uia").windows():
                    title = (dlg.window_text() or "").lower()
                    if "cosmo" in title or "confirm" in title or "message" in title:
                        for btn in dlg.descendants(control_type="Button"):
                            btxt = (btn.window_text() or "").replace("&", "").strip().lower()
                            if btxt == target and btn.is_visible():
                                btn.click_input()
                                _wait(self.delay)
                                return True
            except Exception:
                pass
            _wait(0.2)
        return False

    def close_opd_details(self, timeout: float = 4.0) -> bool:
        """Click Exit on OPD Details and poll until the window is genuinely closed."""
        details_win = self.get_opd_details_window(timeout=1.5)
        if details_win is None:
            return True

        if not self.click_button(details_win, "Exit"):
            try:
                details_win.set_focus()
                _wait(0.1)
                keyboard.send_keys("{ESC}")
            except Exception:
                pass

        end_time = time.time() + timeout
        while time.time() < end_time:
            if self.get_opd_details_window(timeout=0.25) is None:
                return True
            _wait(0.25)

        log("  [WARN] 'OPD Details' did not close within timeout.")
        return False


# ==============================================================================
# 4-AGENT ARCHITECTURE: 3 Worker Agents + 1 Supervisor Agent
# ==============================================================================

class NavigatorAgent:
    """Agent 1: Opens OPD Management (Date + KB Dept + Go), opens ONE patient at a time with Enter, and closes OPD Details."""

    def __init__(self, driver: CosmoAutomator):
        self.driver = driver

    def prepare_opd_management(
        self,
        opd_date: Optional[Tuple[str, str, str]] = None,
        department: str = "KAUMARABHRITYA",
        auto_load: bool = True,
    ):
        """
        Open OPD Management (Alt+D if needed), optionally set Date & Department (default KB),
        and click Go so the patient table is loaded and ready.
        """
        mgmt_win = self.driver.open_opd_management_if_needed()
        if mgmt_win is None:
            return None

        if auto_load:
            # 1. Department FIRST (Alt+D opens OPD Management with Department Help already up!)
            if department:
                self.driver.select_opd_management_department(mgmt_win, department)
            self.driver.close_help_if_open()
            self.driver.activate_mdi_child(mgmt_win)
            # 2. Date SECOND
            if opd_date is not None:
                self.driver.set_opd_management_date(mgmt_win, opd_date)
            # 3. Click Go THIRD, then jump straight back to SrNo 1
            self.driver.click_opd_management_go(mgmt_win)
            self.driver.close_help_if_open()
            self.driver.scroll_patient_table_to_top(mgmt_win)
        else:
            self.driver.close_help_if_open()
            self.driver.activate_mdi_child(mgmt_win)
        return mgmt_win

    def locate_grid_and_rows(self):
        self.driver.bring_to_front()
        self.driver.close_help_if_open()
        mgmt_win = self.driver.get_opd_management_window(timeout=3.0)
        if mgmt_win is None:
            return None, None, []
        grid, rows = self.driver.get_patient_grid_rows(mgmt_win)
        return mgmt_win, grid, rows

    def open_single_patient(self, mgmt_win, grid, row_ctrl, row_idx: int, step_down_first: bool = False):
        """
        Open ONE patient via keyboard Enter.
        - If row_ctrl is available from UIA, single-click that exact data row & press Enter.
        - If UIA exposed 0 row objects (fallback), use safe Row-1 click on first patient
          and pure keyboard Down/Enter thereafter so batch mode NEVER fails on UIA grid quirks.
        """
        if row_ctrl is not None and grid is not None:
            log(f"  [Agent 1: Navigator] Selecting table row #{row_idx + 1} and pressing Enter...")
            self.driver.open_row_by_enter(grid, row_ctrl)
        else:
            self.driver.bring_to_front()
            if row_idx == 0 and not step_down_first:
                log("  [Agent 1: Navigator] Clicking Row #1 in patient table and pressing Enter...")
                self.driver.click_first_patient_row_fallback(mgmt_win, grid)
            elif step_down_first:
                log(f"  [Agent 1: Navigator] Moving down 1 row (Down) and pressing Enter for patient #{row_idx + 1}...")
                keyboard.send_keys("{DOWN}")
                _wait(0.25)
            else:
                log(f"  [Agent 1: Navigator] Pressing Enter on auto-highlighted row for patient #{row_idx + 1}...")
            keyboard.send_keys("{ENTER}")
            _wait(0.7)

        details_win = self.driver.get_opd_details_window(timeout=3.5, require_ready=True)
        if details_win is None:
            self.driver.close_help_if_open()
            log("  [Agent 1: Navigator] Retrying row selection + Enter...")
            if row_ctrl is not None and grid is not None:
                self.driver.open_row_by_enter(grid, row_ctrl)
            else:
                if row_idx == 0:
                    self.driver.click_first_patient_row_fallback(mgmt_win, grid)
                keyboard.send_keys("{ENTER}")
                _wait(0.7)
            details_win = self.driver.get_opd_details_window(timeout=3.5, require_ready=True)

        if details_win is not None:
            self.driver.activate_mdi_child(details_win)
        return details_win

    def exit_patient(self) -> bool:
        log("  [Agent 1: Navigator] Closing OPD Details...")
        closed = self.driver.close_opd_details(timeout=4.0)
        _wait(0.4)
        return closed

    def compute_next_row_index(self, rows, prev_idx: int, last_status: Optional[str], last_sig: str) -> int:
        if last_status is None:
            return prev_idx
        if last_status == "SAVED":
            detected = self.driver.find_selected_row_index(rows)
            if detected >= 0:
                if detected == prev_idx and last_sig and self.driver.get_row_signature(rows[detected]) == last_sig:
                    return detected + 1
                return detected
            if last_sig:
                for pos, r_ctrl in enumerate(rows):
                    if self.driver.get_row_signature(r_ctrl) == last_sig:
                        return pos + 1
            return prev_idx + 1
        # Skipped / dry-run / user-skipped / error -> advance manually by +1
        return prev_idx + 1


class ClinicalEntryAgent:
    """Agent 2: Clicks Modify FIRST, reads diagnosis, and fills all clinical tabs (with Gemini AI fallback)."""

    def __init__(self, driver: CosmoAutomator):
        self.driver = driver
        self.gemini = GeminiClinicalAgent(driver.settings, driver.defaults)

    def run(self, ctx: PatientContext) -> bool:
        details_win = ctx.details_win

        # 1. Click Modify FIRST (even in dry_run; Cancel is clicked later so nothing is saved)
        was_already_modifying = self.driver.is_in_modify_mode(details_win)
        if not self.driver.ensure_modify_mode(details_win):
            ctx.status = "ERROR"
            ctx.error_reason = "Could not enter Modify mode (Save not enabled)."
            return False
        ctx.we_clicked_modify = not was_already_modifying

        is_casualty = (ctx.department or "").strip().upper() == "CASUALTY"
        overwrite = bool(self.driver.settings.get("overwrite_existing_fields", False))

        # 2. Read Provisional Diagnosis from the large multiline box
        self.driver.select_tab(details_win, "Provisional Diagnosis")
        diag_box = self.driver.get_main_multiline_box(details_win)
        if diag_box is None:
            ctx.status = "ERROR"
            ctx.error_reason = "Provisional Diagnosis multiline box not found."
            return False

        diagnosis_text = self.driver.read_edit_text(diag_box, allow_clipboard_fallback=True)
        if is_table_dump_text(diagnosis_text):
            raise FocusGuardViolation("Provisional Diagnosis read returned OPD Management table text.")

        ctx.diagnosis_text = diagnosis_text

        if is_casualty:
            # Isolated CASUALTY written OPD paper intake & patient name matching
            import casualty_paper_agent

            patient_name = self.driver.read_patient_name(details_win)
            ctx.patient_name = patient_name
            log(f"  [Agent 2: Clinical] [CASUALTY] Patient Name read: {patient_name!r} | Existing Diagnosis: {diagnosis_text!r}")
            paper_queue = ctx.casualty_papers if isinstance(ctx.casualty_papers, list) else []
            matched = casualty_paper_agent.match_patient_name(patient_name, paper_queue)
            if matched is None:
                ctx.status = "SKIPPED_UNKNOWN"
                log(f"  [Agent 2: Clinical] [CASUALTY] [SKIP] No matching written OPD paper for patient: {patient_name!r}")
                return False

            matched_rec, match_score, name_match_note = matched
            matched_rec["match_status"] = f"MATCHED ({int(round(match_score * 100))}%)"

            # Optional secondary KB lookup for any blank paper fields
            paper_diag = str(matched_rec.get("provisional_diagnosis") or diagnosis_text or "").strip()
            kb_entry = {}
            if paper_diag:
                kb_key, kb_dict, _ = match_disease(
                    paper_diag, self.driver.diseases, fuzzy_threshold=self.driver.fuzzy_threshold
                )
                if kb_key and isinstance(kb_dict, dict):
                    kb_entry = kb_dict

            disease_key, disease_entry, match_note = casualty_paper_agent.build_casualty_disease_entry(
                matched_rec, defaults=self.driver.defaults, kb_entry=kb_entry
            )
            match_note = f"{match_note} [{name_match_note} {int(round(match_score * 100))}%]"
            ctx.diagnosis_text = disease_entry.get("provisional_diagnosis") or diagnosis_text or disease_key
            ctx.disease_key = disease_key
            ctx.disease_entry = disease_entry
            ctx.match_note = match_note
            ctx.template_name = disease_entry.get("prescription_template", "") or f"{disease_key} CA"
            log(f"  [Agent 2: Clinical] [CASUALTY] Matched paper -> {ctx.patient_name!r} ({match_note})")

            # Fill Provisional Diagnosis from written OPD paper if empty (or overwrite enabled)
            paper_diag_text = str(disease_entry.get("provisional_diagnosis") or "").strip()
            if paper_diag_text and (overwrite or not diagnosis_text.strip()):
                if ctx.dry_run or self.driver.set_edit_text(diag_box, paper_diag_text):
                    ctx.filled_summary.append("Provisional Diagnosis")
                    log("  [Agent 2: Clinical] [CASUALTY] Provisional Diagnosis -> " + ("would fill" if ctx.dry_run else "filled."))
        else:
            log(f"  [Agent 2: Clinical] Provisional Diagnosis found: {diagnosis_text!r}")

            disease_key, disease_entry, match_note = match_disease(
                diagnosis_text, self.driver.diseases, fuzzy_threshold=self.driver.fuzzy_threshold
            )
            if not disease_key and self.gemini.is_available():
                log(f"  [Agent 2: Clinical] '{diagnosis_text}' not in local JSON — querying Gemini AI ({self.gemini.model})...")
                disease_key, disease_entry, match_note = self.gemini.generate_disease_entry(
                    diagnosis_text, department=ctx.department, dept_short=ctx.dept_short
                )
                if not disease_key:
                    log(f"  [Agent 2: Clinical] Gemini fallback unavailable ({match_note}).")

            if not disease_key:
                ctx.status = "SKIPPED_UNKNOWN"
                log(f"  [Agent 2: Clinical] [SKIP] No matching disease in disease_data.json for: {diagnosis_text!r}")
                return False

            ctx.disease_key = disease_key
            ctx.disease_entry = disease_entry
            ctx.match_note = match_note
            ctx.template_name = disease_entry.get("prescription_template", "") or f"{disease_key} KB"
            log(f"  [Agent 2: Clinical] Matched disease: {disease_key} ({match_note}) -> Template: {ctx.template_name}")

        cc_text = disease_entry.get("chief_complaints", "")

        # 3. Chief Complaints
        if cc_text:
            self.driver.select_tab(details_win, "Chief Complaints")
            cc_box = self.driver.get_main_multiline_box(details_win)
            if cc_box is not None:
                existing_cc = self.driver.read_edit_text(cc_box, allow_clipboard_fallback=False)
                if overwrite or not existing_cc:
                    if ctx.dry_run or self.driver.set_edit_text(cc_box, cc_text):
                        ctx.filled_summary.append("Chief Complaints")
                        log("  [Agent 2: Clinical] Chief Complaints -> " + ("would fill" if ctx.dry_run else "filled."))

        # 4. History (HPI)
        hpi_text = (disease_entry.get("history") or cc_text) if is_casualty else cc_text
        if self.driver.settings.get("fill_history_of_present_illness", True) and hpi_text:
            self.driver.select_tab(details_win, "History")
            hist_edits = self.driver.get_tab_edit_boxes(details_win)
            if hist_edits:
                existing_hpi = self.driver.read_edit_text(hist_edits[0], allow_clipboard_fallback=False)
                if overwrite or not existing_hpi:
                    if ctx.dry_run or self.driver.set_edit_text(hist_edits[0], hpi_text):
                        ctx.filled_summary.append("History (HPI)")
                        log("  [Agent 2: Clinical] History (HPI) -> " + ("would fill" if ctx.dry_run else "filled."))

        # 5. General Exam (KB: Temp/Pulse/RR only; Other depts: random normal BP, Temp, Pulse, RR, SPO2 + Others exam)
        if self.driver.settings.get("fill_general_exam", True):
            self.driver.select_tab(details_win, "General Exam")
            top_row = self.driver.get_general_exam_top_boxes(details_win)
            dept_prof = self.driver.get_department_profile(ctx.department)
            fill_bp_spo2 = bool(dept_prof.get("fill_bp_spo2", False))
            randomize_vitals = bool(dept_prof.get("randomize_vitals", False))
            fill_others = bool(dept_prof.get("fill_general_exam_others", False))

            if is_casualty and isinstance(disease_entry.get("general_exam"), dict):
                vitals = generate_random_normal_vitals() if randomize_vitals else dict(self.driver.defaults.get("general_exam", {}))
                for vk, vv in disease_entry["general_exam"].items():
                    if str(vv or "").strip():
                        vitals[vk] = str(vv).strip()
            elif randomize_vitals:
                vitals = generate_random_normal_vitals()
            else:
                vitals = dict(self.driver.defaults.get("general_exam", {}))
                if isinstance(disease_entry.get("general_exam"), dict):
                    vitals.update(disease_entry["general_exam"])

            gen_fields = []
            if fill_bp_spo2:
                gen_fields.append((0, "BP", vitals.get("BP", "120/80"), True))
            gen_fields.extend([
                (1, "Temp", vitals.get("Temp", "98"), False),
                (2, "Pulse", vitals.get("Pulse", "85"), False),
                (3, "RR", vitals.get("RR", "20"), False),
            ])
            if fill_bp_spo2:
                gen_fields.append((4, "SPO2", vitals.get("SPO2", "98"), False))

            gen_done = []
            for fidx, label, val, is_bp in gen_fields:
                if fidx >= len(top_row):
                    continue
                existing_val = self.driver.read_edit_text(top_row[fidx], allow_clipboard_fallback=False).strip()
                is_empty_val = (not existing_val) or bool(re.fullmatch(r"0+(?:\.0+)?", existing_val))
                if not (overwrite or is_empty_val):
                    continue
                if is_bp:
                    clean_bp = re.sub(r"[^0-9/]", "", str(val or "")).strip()
                    if clean_bp and (ctx.dry_run or self.driver.set_bp_text(top_row[fidx], clean_bp)):
                        gen_done.append(f"{label}={clean_bp}")
                else:
                    clean = re.sub(r"[^0-9]", "", str(val or "")).strip()
                    if clean and (ctx.dry_run or self.driver.set_numeric_text(top_row[fidx], clean)):
                        gen_done.append(f"{label}={clean}")

            # Fill 'Others' large multiline box with disease-specific examination & results (non-KB depts)
            others_text = str(disease_entry.get("general_exam_others") or "").strip()
            if fill_others and others_text:
                others_box = self.driver.get_main_multiline_box(details_win)
                if others_box is not None and others_box.rectangle().height() >= 50:
                    existing_others = self.driver.read_edit_text(others_box, allow_clipboard_fallback=False)
                    if overwrite or not existing_others:
                        if ctx.dry_run or self.driver.set_edit_text(others_box, others_text):
                            gen_done.append("Others Exam")

            if gen_done:
                ctx.filled_summary.append("General Exam (" + ", ".join(gen_done) + ")")
                log("  [Agent 2: Clinical] General Exam -> " + ("would fill " if ctx.dry_run else "filled ") + ", ".join(gen_done))

        # 6. Systemic Exam (CVS [0], CNS [1], RS [2], PA [3])
        if self.driver.settings.get("fill_systemic_exam", True):
            self.driver.select_tab(details_win, "Systemic Exam")
            sys_edits = self.driver.get_tab_edit_boxes(details_win)
            sys_defaults = dict(self.driver.defaults.get("systemic_exam", {}))
            if is_casualty and isinstance(disease_entry.get("systemic_exam"), dict):
                for sk, sv in disease_entry["systemic_exam"].items():
                    if str(sv or "").strip():
                        sys_defaults[sk] = str(sv).strip()
            sys_fields = [
                (0, "CVS", sys_defaults.get("CVS", "S1S2 CLEAR")),
                (1, "CNS", sys_defaults.get("CNS", "CONSCIOUS AND ORIENTED")),
                (2, "RS", sys_defaults.get("RS", "AEBE CLEAR")),
                (3, "PA", sys_defaults.get("PA", "SOFT ABD")),
            ]
            sys_done = []
            for fidx, label, val in sys_fields:
                if val and fidx < len(sys_edits):
                    existing_val = self.driver.read_edit_text(sys_edits[fidx], allow_clipboard_fallback=False)
                    if overwrite or not existing_val:
                        if ctx.dry_run or self.driver.set_edit_text(sys_edits[fidx], val):
                            sys_done.append(label)
            if sys_done:
                ctx.filled_summary.append("Systemic Exam (" + ", ".join(sys_done) + ")")
                log("  [Agent 2: Clinical] Systemic Exam -> " + ("would fill " if ctx.dry_run else "filled ") + ", ".join(sys_done))

        # 7. Advice
        advice_text = disease_entry.get("advice") or self.driver.defaults.get("advice", "")
        if self.driver.settings.get("fill_advice", True) and advice_text:
            try:
                self.driver.select_tab(details_win, "Advice")
                adv_box = self.driver.get_main_multiline_box(details_win)
                if adv_box is not None:
                    existing_adv = self.driver.read_edit_text(adv_box, allow_clipboard_fallback=False)
                    if overwrite or not existing_adv:
                        if ctx.dry_run or self.driver.set_edit_text(adv_box, advice_text):
                            ctx.filled_summary.append("Advice")
                            log("  [Agent 2: Clinical] Advice -> " + ("would fill" if ctx.dry_run else "filled."))
            except Exception as exc:
                log(f"  [WARN] Could not fill Advice tab: {exc}")

        return True


class PrescriptionSaveAgent:
    """Agent 3: Loads the KB Prescription template (+ Enter), confirms, saves, and handles popups."""

    def __init__(self, driver: CosmoAutomator):
        self.driver = driver

    def run(self, ctx: PatientContext) -> str:
        details_win = ctx.details_win
        overwrite = bool(self.driver.settings.get("overwrite_existing_fields", False))

        # 1. Prescription: KB uses saved templates; other departments enter medicines directly (no template!)
        if self.driver.settings.get("fill_prescription_template", True):
            if overwrite or not self.driver.is_prescription_filled(details_win):
                dept_prof = self.driver.get_department_profile(ctx.department)
                use_template = bool(dept_prof.get("use_prescription_template", True))
                meds = ctx.disease_entry.get("medicines") or []

                if not use_template:
                    if ctx.dry_run:
                        med_names = [m.get("medicine", "") for m in meds if m.get("medicine")]
                        ctx.filled_summary.append("Prescription Direct (" + (", ".join(med_names) or "AI medicines") + ")")
                        log(f"  [Agent 3: Prescription/Save] Prescription -> would enter directly: {med_names}")
                    elif meds:
                        added_meds = self.driver.fill_prescription_grid_directly(details_win, meds)
                        if added_meds:
                            ctx.prescription_loaded = True
                            ctx.filled_summary.append("Prescription Direct (" + ", ".join(added_meds) + ")")
                else:
                    if ctx.dry_run:
                        ctx.filled_summary.append(f"Prescription Template ({ctx.template_name})")
                        log(f"  [Agent 3: Prescription/Save] Prescription -> would select '{ctx.template_name}'")
                    else:
                        selected_tmpl, loaded = self.driver.select_prescription_template(
                            details_win, ctx.template_name, ctx.disease_key
                        )
                        ctx.prescription_loaded = loaded
                        if selected_tmpl and loaded:
                            ctx.filled_summary.append(f"Prescription Template ({selected_tmpl})")
                            log(f"  [Agent 3: Prescription/Save] Prescription -> selected '{selected_tmpl}' (loaded=True)")
                        elif meds:
                            added_meds = self.driver.fill_prescription_grid_directly(details_win, meds)
                            if added_meds:
                                ctx.prescription_loaded = True
                                ctx.filled_summary.append("Prescription Direct (" + ", ".join(added_meds) + ")")
                            elif selected_tmpl:
                                log(f"  [WARN] Template '{selected_tmpl}' selected but Prescription grid is empty — NOT marking prescription as filled.")
                        elif selected_tmpl:
                            log(f"  [WARN] Template '{selected_tmpl}' selected but Prescription grid is empty — NOT marking prescription as filled.")

        # 2. If ALL required parameters were already filled -> Cancel & skip cleanly
        if not ctx.filled_summary:
            if ctx.we_clicked_modify:
                self.driver.click_button(details_win, "Cancel")
            log("  [Agent 3: Prescription/Save] [SKIP] All required parameters are ALREADY filled.")
            ctx.status = "SKIPPED_FILLED"
            return ctx.status

        # 3. Dry-run -> Cancel without saving
        if ctx.dry_run:
            if ctx.we_clicked_modify:
                self.driver.click_button(details_win, "Cancel")
            log(f"  [Agent 3: Prescription/Save] [DRY RUN] Missing parameters: {', '.join(ctx.filled_summary)}")
            ctx.status = "DRY_RUN"
            return ctx.status

        # 4. Decide whether to prompt user or run Hands-Free Auto-Save
        save_mode = str(self.driver.settings.get("save_mode") or "").strip().lower()
        if not save_mode:
            save_mode = "manual" if self.driver.settings.get("ask_before_saving", True) else "auto_all"

        need_rx = bool(self.driver.settings.get("fill_prescription_template", True))
        is_ai = bool((ctx.disease_entry or {}).get("_ai_generated"))
        is_exact = str(ctx.match_note or "").strip().lower() == "exact match"

        should_prompt = True
        if save_mode == "auto_kb_only":
            if (not is_ai) and is_exact and ((not need_rx) or ctx.prescription_loaded):
                should_prompt = False
        elif save_mode == "auto_all":
            # Full Auto-Save (Hands-Free): never stall with a manual Confirm Save popup
            if bool(ctx.disease_key):
                should_prompt = False

        if should_prompt:
            decision = ask_save_confirmation(
                ctx.diagnosis_text, ctx.disease_key, ctx.match_note, ctx.filled_summary
            )
            self.driver.bring_to_front()
            try:
                details_win.set_focus()
                _wait(0.2)
            except Exception:
                pass
            if decision == "NO":
                self.driver.click_button(details_win, "Cancel")
                log("  [Agent 3: Prescription/Save] [USER SKIP] Cancelled changes without saving.")
                ctx.status = "SKIPPED_BY_USER"
                return ctx.status
            elif decision == "STOP":
                self.driver.click_button(details_win, "Cancel")
                log("  [Agent 3: Prescription/Save] [USER STOP] Cancelled changes and stopped automation.")
                ctx.status = "STOPPED_BY_USER"
                return ctx.status
        elif self.driver.settings.get("auto_save", True):
            # 5 Mandatory Pre-Save Safety Gates before Hands-Free Auto-Save
            gate_err = ""
            if not ctx.disease_key or is_table_dump_text(ctx.diagnosis_text):
                gate_err = "Pre-Save Gate blocked: invalid diagnosis or empty disease key."
            elif save_mode == "auto_kb_only" and need_rx and (not ctx.prescription_loaded):
                gate_err = "Pre-Save Gate blocked: Prescription grid is empty."
            elif not self.driver.is_in_modify_mode(details_win):
                gate_err = "Pre-Save Gate blocked: OPD Details is no longer in Modify mode."
            if not gate_err and save_mode == "auto_all" and need_rx and (not ctx.prescription_loaded):
                log("  [WARN] [AUTO-SAVE:AUTO_ALL] Prescription grid was empty; saving filled clinical fields hands-free.")
            if gate_err:
                log(f"  [SAFETY GATE] {gate_err}")
                try:
                    self.driver.click_button(details_win, "Cancel")
                except Exception:
                    pass
                ctx.status = "ERROR"
                ctx.error_reason = gate_err
                return ctx.status
            log(f"  [Agent 3: Prescription/Save] [AUTO-SAVE:{save_mode.upper()}] Pre-Save Gates passed — saving '{ctx.disease_key}'...")

        # 5. Save + Popups (OK + No x2)
        if self.driver.settings.get("auto_save", True):
            if self.driver.click_button(details_win, "Save"):
                self.driver.handle_save_popups()
                log(f"  [Agent 3: Prescription/Save] Saved patient record ({ctx.disease_key}).")
                if (
                    ctx.disease_entry.get("_ai_generated")
                    and self.driver.settings.get("gemini_auto_cache_approved", True)
                ):
                    if cache_approved_disease(CONFIG_PATH, ctx.disease_key, ctx.disease_entry):
                        clean_entry = {k: v for k, v in ctx.disease_entry.items() if not k.startswith("_")}
                        self.driver.diseases[ctx.disease_key] = clean_entry
                        log(f"  [Agent 3: Prescription/Save] Cached approved AI disease '{ctx.disease_key}' into disease_data.json.")
                ctx.status = "SAVED"
                return ctx.status
            ctx.status = "ERROR"
            ctx.error_reason = "Could not find/click 'Save' button."
            log(f"  [ERROR] {ctx.error_reason}")
            return ctx.status

        log("  [Agent 3: Prescription/Save] auto_save is false -> Review tabs and click Save manually.")
        ctx.status = "FILLED_UNSAVED"
        return ctx.status


class SupervisorAgent:
    """
    Agent 4: Keeps an eye on Agents 1, 2, and 3 at every handoff.
    - Blocks Ctrl+A whenever focus is outside OPD Details (prevents Select-All on patient table).
    - Verifies OPD Details is genuinely open/closed before and after every patient.
    - Recovers safely (Cancel + Exit) on any error and trips a circuit breaker after 2 consecutive errors.
    """

    def __init__(self, driver: CosmoAutomator):
        self.driver = driver
        self.navigator = NavigatorAgent(driver)
        self.clinical = ClinicalEntryAgent(driver)
        self.prescriber = PrescriptionSaveAgent(driver)
        self.template_creator = TemplateCreatorAgent(driver, log_fn=log)
        self.driver.focus_guard = self.verify_edit_focus

    def get_dept_short_code(self, department: str) -> str:
        depts = self.driver.config.get("departments", {})
        dept_u = (department or "KAUMARABHRITYA").strip().upper()
        if dept_u in depts:
            return str(depts[dept_u].get("short_code", "KB")).upper()
        for k, v in depts.items():
            if dept_u == str(v.get("short_code", "")).upper() or dept_u in k:
                return str(v.get("short_code", "KB")).upper()
        return dept_u[:2] or "KB"

    def verify_edit_focus(self, edit_ctrl, action: str) -> None:
        """Hard watchdog gate invoked right before any Ctrl+A / Ctrl+C / Ctrl+V."""
        details_win = self.driver._active_details_win
        if details_win is None or not self.driver._is_usable_window(details_win):
            raise FocusGuardViolation(f"[Supervisor] Blocked {action}: OPD Details window is not active.")
        if action == "set_edit_text" and not self.driver.is_in_modify_mode(details_win):
            raise FocusGuardViolation(f"[Supervisor] Blocked {action}: OPD Details is not in Modify mode.")
        ctype = getattr(getattr(edit_ctrl, "element_info", None), "control_type", "Edit")
        if ctype and ctype not in ("Edit", "Document"):
            raise FocusGuardViolation(f"[Supervisor] Blocked {action}: target control type '{ctype}' is not an Edit box.")
        if not edit_ctrl.is_visible() or not edit_ctrl.is_enabled():
            raise FocusGuardViolation(f"[Supervisor] Blocked {action}: target Edit box is not visible/enabled.")

    def _safe_cancel_if_modifying(self, ctx: PatientContext) -> None:
        if ctx.details_win is not None and ctx.we_clicked_modify:
            try:
                if self.driver.is_in_modify_mode(ctx.details_win):
                    self.driver.click_button(ctx.details_win, "Cancel")
            except Exception:
                pass

    def run_single_open_patient(
        self,
        dry_run: bool = False,
        department: str = "KAUMARABHRITYA",
        casualty_papers: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Supervise Agents 2 & 3 on an already-open OPD Details window (Options 1 & 2)."""
        self.driver.bring_to_front()
        self.driver.close_help_if_open()
        details_win = self.driver.get_opd_details_window(timeout=5.0, require_ready=True)
        if details_win is None:
            log("[Supervisor] [ERROR] 'OPD Details' window is not open.")
            return "ERROR"

        self.driver.activate_mdi_child(details_win)
        ctx = PatientContext(
            dry_run=dry_run,
            department=department,
            dept_short=self.get_dept_short_code(department),
            details_win=details_win,
            casualty_papers=casualty_papers if (department or "").strip().upper() == "CASUALTY" else None,
        )
        return self._supervise_open_patient(ctx)

    def _supervise_open_patient(self, ctx: PatientContext) -> str:
        self.driver._active_details_win = ctx.details_win
        try:
            # Gate 1: Verify OPD Details is open & usable before Agent 2 starts
            if ctx.details_win is None or not self.driver._is_usable_window(ctx.details_win):
                ctx.status = "ERROR"
                ctx.error_reason = "OPD Details window is not visible/active."
                log(f"  [Supervisor] [BLOCKED] {ctx.error_reason}")
                return ctx.status

            # Agent 2: Modify-first + Diagnosis + Clinical tabs
            ok = self.clinical.run(ctx)
            if not ok:
                self._safe_cancel_if_modifying(ctx)
                return ctx.status or "ERROR"

            # Gate 2: Confirm Modify is still active before Agent 3 runs
            if not self.driver.is_in_modify_mode(ctx.details_win):
                ctx.status = "ERROR"
                ctx.error_reason = "Modify mode dropped before Prescription/Save step."
                log(f"  [Supervisor] [BLOCKED] {ctx.error_reason}")
                return ctx.status

            # Agent 3: Prescription Template (+ Enter) + Confirmation + Save + Popups
            status = self.prescriber.run(ctx)
            log(f"  [Supervisor] Patient audit complete -> status={status}")
            return status

        except FocusGuardViolation as exc:
            log(f"  [Supervisor] [FOCUS GUARD] {exc}")
            self._safe_cancel_if_modifying(ctx)
            ctx.status = "ERROR"
            ctx.error_reason = str(exc)
            return "ERROR"
        except Exception as exc:
            log(f"  [Supervisor] [ERROR] Unexpected failure: {exc}")
            self._safe_cancel_if_modifying(ctx)
            ctx.status = "ERROR"
            ctx.error_reason = str(exc)
            return "ERROR"
        finally:
            self.driver._active_details_win = None

    def run_batch(
        self,
        count: int,
        dry_run: bool = False,
        countdown_sec: int = 3,
        opd_date: Optional[Tuple[str, str, str]] = None,
        department: str = "KAUMARABHRITYA",
        auto_setup_opd: bool = True,
        start_row: int = 1,
        casualty_papers: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, int]:
        """Supervise Agents 1, 2, and 3 across N patients one by one (Option 3)."""
        start_row = max(1, int(start_row or 1))
        date_label = "/".join(opd_date) if opd_date else "current"
        log(f"[Supervisor] Starting 4-Agent batch for {count} entries (date={date_label}, dept={department}, start_row={start_row}, dry_run={dry_run}).")
        if countdown_sec > 0:
            print(f"\n>>> Switching to e-CosmoHealth in {countdown_sec} seconds... (Move mouse to top-left corner to abort)\n")
            for s in range(countdown_sec, 0, -1):
                print(f"  Starting in {s}...")
                time.sleep(1)

        stats = {
            "SAVED": 0,
            "DRY_RUN": 0,
            "SKIPPED_FILLED": 0,
            "SKIPPED_UNKNOWN": 0,
            "SKIPPED_BY_USER": 0,
            "STOPPED_BY_USER": 0,
            "ERROR": 0,
        }

        self.driver.bring_to_front()
        self.driver.close_help_if_open()

        # Close any stale OPD Details window automatically before starting batch
        if self.driver.get_opd_details_window(timeout=0.5) is not None:
            log("[Supervisor] Closing previously open OPD Details window before starting batch...")
            if not self.navigator.exit_patient():
                log("[Supervisor] [ERROR] Could not close existing OPD Details window. Please close it manually and retry.")
                return stats

        # Agent 1: Open OPD Management (Alt+D), set Date & KB Department, click Go
        mgmt_win = self.navigator.prepare_opd_management(
            opd_date=opd_date,
            department=department,
            auto_load=auto_setup_opd,
        )
        if mgmt_win is None:
            log("[Supervisor] [ERROR] Could not open or find 'OPD Management' window.")
            return stats

        # v3.5.0 Start Sr.No fix: when start_row > 1, always reset table to top (Sr.No 1)
        # even if auto_setup_opd=False, so row offset is guaranteed accurate.
        if start_row > 1 and not auto_setup_opd:
            try:
                self.driver.scroll_patient_table_to_top(mgmt_win)
            except Exception:
                pass

        mgmt_win, grid, rows = self.navigator.locate_grid_and_rows()
        use_keyboard_nav = False
        if rows and start_row <= len(rows):
            if start_row > 1:
                idx = start_row - 1
            else:
                detected = self.driver.find_selected_row_index(rows)
                idx = 0 if auto_setup_opd else (detected if detected >= 0 else 0)
            log(f"[Supervisor] Found {len(rows)} visible patient rows; starting at Sr.No #{idx + 1}.")
        else:
            # Either UIA returned 0 rows OR start_row exceeds currently visible viewport rows.
            # Step cleanly from Sr.No 1 down to exact start_row via keyboard {DOWN}.
            use_keyboard_nav = True
            idx = max(0, start_row - 1)
            if idx > 0:
                log(f"[Supervisor] Stepping down {idx} row(s) from Sr.No 1 to start at Sr.No #{start_row}...")
                for _ in range(idx):
                    try:
                        keyboard.send_keys("{DOWN}")
                        _wait(0.10)
                    except Exception:
                        break
            log(f"[Supervisor] Using keyboard Enter/Down navigation on the OPD patient table (Sr.No #{idx + 1} start).")

        processed = 0
        last_status: Optional[str] = None
        last_sig = ""
        consecutive_errors = 0

        while processed < count:
            # Ensure previous OPD Details is completely closed before Agent 1 touches the grid
            if self.driver.get_opd_details_window(timeout=0.4) is not None:
                if not self.navigator.exit_patient():
                    log("[Supervisor] [ABORT] Previous OPD Details refused to close. Stopping safely.")
                    break

            mgmt_win, grid, rows = self.navigator.locate_grid_and_rows()
            if mgmt_win is None:
                log("[Supervisor] Lost OPD Management window. Stopping.")
                break

            step_down_first = False
            row_ctrl = None
            if rows and not use_keyboard_nav:
                idx = self.navigator.compute_next_row_index(rows, idx, last_status, last_sig)
                if idx >= len(rows):
                    log(f"[Supervisor] Reached end of visible rows ({len(rows)} rows). Stopping.")
                    break
                row_ctrl = rows[idx]
                last_sig = self.driver.get_row_signature(row_ctrl)
            else:
                if last_status is not None:
                    idx += 1
                    step_down_first = (last_status != "SAVED")

            processed += 1
            log(f"--- [Supervisor] Patient {processed}/{count} (table row #{idx + 1}) ---")

            # Agent 1: Open ONE patient row via keyboard Enter
            details_win = self.navigator.open_single_patient(
                mgmt_win, grid, row_ctrl, idx, step_down_first=step_down_first
            )
            if details_win is None:
                log("  [Supervisor] [ERROR] Agent 1 could not open OPD Details for this row.")
                stats["ERROR"] += 1
                last_status = "ERROR"
                consecutive_errors += 1
                if consecutive_errors >= 2:
                    log("[Supervisor] [CIRCUIT BREAKER] 2 consecutive errors. Stopping batch safely.")
                    break
                continue

            # Agents 2 & 3 under Supervisor watch
            ctx = PatientContext(
                batch_index=processed,
                total_count=count,
                row_index=idx,
                row_signature=last_sig,
                dry_run=dry_run,
                department=department,
                dept_short=self.get_dept_short_code(department),
                details_win=details_win,
                casualty_papers=casualty_papers if (department or "").strip().upper() == "CASUALTY" else None,
            )
            status = self._supervise_open_patient(ctx)
            stats[status] = stats.get(status, 0) + 1
            last_status = status

            # Agent 1: Close OPD Details and confirm it closed
            self.navigator.exit_patient()

            if status == "STOPPED_BY_USER":
                break
            if status == "ERROR":
                consecutive_errors += 1
                if consecutive_errors >= 2:
                    log("[Supervisor] [CIRCUIT BREAKER] 2 consecutive errors. Stopping batch safely.")
                    break
            else:
                consecutive_errors = 0

        log(f"[Supervisor] Batch complete! Summary: {stats}")
        return stats


def main():
    if not CONFIG_PATH.exists():
        print(f"[ERROR] Missing {CONFIG_PATH}")
        sys.exit(1)

    config = load_config()
    automator = CosmoAutomator(config)
    supervisor = SupervisorAgent(automator)

    print("=" * 64)
    print("  e-CosmoHealth Automated OPD Entry Tool — v3.4.3 (Verified Clean)")
    print("  Agents: Navigator | Clinical | Prescription/Save | Supervisor")
    print("=" * 64)
    print("  1. Test on CURRENTLY OPEN patient (fills missing & asks to save)")
    print("  2. DRY-RUN on currently open patient (audits all parameters)")
    print("  3. BATCH process N patients in OPD Management (Hybrid AI + Local)")
    print("  4. Reload disease_data.json")
    print("  5. CREATE Prescription Templates from templates_to_create.json (optional)")
    print("  6. SET & TEST Gemini API Key (enables zero-template AI auto-fill for ANY disease)")
    print("  0. Exit")
    print("=" * 64)

    try:
        automator.connect()
    except Exception as exc:
        print(f"\n[ERROR] Could not connect to e-CosmoHealth: {exc}")
        print("Make sure e-CosmoHealth is open on your screen, then try again.")
        input("\nPress Enter to exit...")
        return

    while True:
        choice = input("\nSelect option (1/2/3/4/5/6/0): ").strip()
        if choice == "0":
            break
        elif choice == "4":
            config = load_config()
            automator = CosmoAutomator(config)
            automator.connect()
            supervisor = SupervisorAgent(automator)
            log("Reloaded disease_data.json.")
        elif choice == "1":
            dept_in = input("Department [KAUMARABHRITYA]: ").strip()
            department = dept_in.upper() if dept_in else "KAUMARABHRITYA"
            input("Open a patient's OPD Details window, then press Enter here...")
            res = supervisor.run_single_open_patient(dry_run=False, department=department)
            print(f"Result: {res}")
        elif choice == "2":
            dept_in = input("Department [KAUMARABHRITYA]: ").strip()
            department = dept_in.upper() if dept_in else "KAUMARABHRITYA"
            input("Open a patient's OPD Details window, then press Enter here...")
            res = supervisor.run_single_open_patient(dry_run=True, department=department)
            print(f"Result: {res}")
        elif choice == "3":
            raw_date = input("Which OPD Date? (DD/MM/YYYY, or press Enter to use currently open list): ").strip()
            opd_date = None
            auto_setup = False
            if raw_date:
                opd_date = parse_opd_date(raw_date)
                if opd_date is None:
                    print("Invalid date format. Please use DD/MM/YYYY (for example: 16/12/2026).")
                    continue
                auto_setup = True
            dept_in = input("Department [KAUMARABHRITYA]: ").strip()
            department = dept_in.upper() if dept_in else "KAUMARABHRITYA"
            if not auto_setup:
                load_ans = input(f"Auto-open OPD Management & load '{department}'? (y/n) [y]: ").strip().lower()
                auto_setup = (load_ans != "n")
            try:
                n = int(input("How many patient entries do you want to process? ").strip())
            except ValueError:
                print("Please enter a valid number.")
                continue
            dry_ans = input("Dry-run only first? (y/n) [n]: ").strip().lower()
            supervisor.run_batch(
                count=n,
                dry_run=(dry_ans == "y"),
                opd_date=opd_date,
                department=department,
                auto_setup_opd=auto_setup,
            )
        elif choice == "5":
            if not TEMPLATES_PATH.exists():
                print(f"[ERROR] Missing {TEMPLATES_PATH}")
                continue
            templates = load_templates_file(TEMPLATES_PATH)
            print(f"Loaded {len(templates)} template(s) from {TEMPLATES_PATH.name}.")
            dry_ans = input("Dry-run only first? (y/n) [y]: ").strip().lower()
            is_dry = (dry_ans != "n")
            for tdef in templates:
                res = supervisor.template_creator.create_template(tdef, dry_run=is_dry)
                print(f"  -> {tdef.get('template_name', tdef.get('disease'))}: {res}")
        elif choice == "6":
            key = input("Paste your Google AI Studio Gemini API key: ").strip()
            if not key:
                print("Cancelled (no key entered).")
                continue
            if save_api_key_to_config(CONFIG_PATH, key):
                config = load_config()
                automator = CosmoAutomator(config)
                automator.connect()
                supervisor = SupervisorAgent(automator)
                ok, msg = supervisor.clinical.gemini.test_connection()
                if ok:
                    save_api_key_to_config(CONFIG_PATH, key, model_name=supervisor.clinical.gemini.model)
                print(f"[{'OK' if ok else 'ERROR'}] {msg}")
            else:
                print("[ERROR] Could not save API key to disease_data.json.")
        else:
            print("Invalid option. Choose 1, 2, 3, 4, 5, 6, or 0.")


if __name__ == "__main__":
    main()
