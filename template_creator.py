"""
Standard Medicine Prescription Template Creator (Phase 1 — Shalakya 'SL' & All Departments)
-----------------------------------------------------------------------------------------
Automates: Masters -> Prescription Masters -> Standard Medicine Prescription
Window   : e-CosmoHealth: Prescription...

STRICT RULE:
- Medicine Name, Dosage, Duration, and Instructions MUST ONLY select existing records
  from the 'e-CosmoHealth : Help....' (Filter Criteria) popup. Never free-types
  unmatched values; if an item is missing from the hospital master database, it logs
  a clear warning and skips safely.
- Qty is entered directly as a number.
"""

import difflib
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from pywinauto import Desktop, keyboard
except ImportError:
    Desktop = None
    keyboard = None


def normalize_master_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def pick_best_filter_match(target: str, candidates: List[Tuple[str, Any]], threshold: float = 0.72) -> Tuple[Optional[str], Any]:
    """
    Strictly match a requested Medicine / Dosage / Duration / Instruction against
    the visible rows in 'e-CosmoHealth : Help....' (Filter Criteria).
    Returns (matched_text, control) or (None, None) if no safe match exists.
    """
    norm_t = normalize_master_text(target)
    if not norm_t or not candidates:
        return None, None

    # 1. Exact normalized match
    for text, ctrl in candidates:
        if normalize_master_text(text) == norm_t:
            return text, ctrl

    # 2. Substring match (prefer shortest containing match)
    sub_hits = []
    for text, ctrl in candidates:
        nt = normalize_master_text(text)
        if nt and (norm_t in nt or nt in norm_t):
            sub_hits.append((abs(len(nt) - len(norm_t)), text, ctrl))
    if sub_hits:
        sub_hits.sort(key=lambda x: x[0])
        return sub_hits[0][1], sub_hits[0][2]

    # 3. Fuzzy match above threshold
    best_ratio = 0.0
    best = (None, None)
    for text, ctrl in candidates:
        ratio = difflib.SequenceMatcher(None, norm_t, normalize_master_text(text)).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = (text, ctrl)
    if best[0] is not None and best_ratio >= threshold:
        return best
    return None, None


class TemplateCreatorAgent:
    """Automates creating <DISEASE> <DEPT_CODE> templates in Standard Medicine Prescription."""

    def __init__(self, driver: Any, log_fn=print):
        self.driver = driver
        self.log = log_fn

    def open_standard_prescription_screen(self):
        """Open Masters -> Prescription Masters -> Standard Medicine Prescription."""
        self.driver.bring_to_front()
        existing = self.driver._find_child_window(r".*Prescription.*", timeout=0.8)
        if existing is not None:
            self.driver.activate_mdi_child(existing)
            return existing

        self.log("  [TemplateCreator] Opening Masters -> Prescription Masters -> Standard Medicine Prescription...")
        try:
            for item in self.driver.main_win.descendants(control_type="MenuItem"):
                if (item.window_text() or "").replace("&", "").strip().lower() == "masters":
                    item.click_input()
                    time.sleep(0.35)
                    break
            for item in self.driver.main_win.descendants(control_type="MenuItem"):
                if "prescription masters" in (item.window_text() or "").replace("&", "").strip().lower():
                    item.click_input()
                    time.sleep(0.35)
                    break
            for item in self.driver.main_win.descendants(control_type="MenuItem"):
                if "standard medicine prescription" in (item.window_text() or "").replace("&", "").strip().lower():
                    item.click_input()
                    time.sleep(0.8)
                    break
        except Exception as exc:
            self.log(f"  [TemplateCreator] [WARN] Menu navigation issue: {exc}")

        win = self.driver._find_child_window(r".*Prescription.*", timeout=4.0)
        if win is not None:
            self.driver.activate_mdi_child(win)
        return win

    def select_from_filter_help(self, target_value: str, field_label: str) -> Optional[str]:
        """
        Type a short filter prefix to trigger 'e-CosmoHealth : Help....', read visible
        Filter Criteria rows, and strictly select an existing database match.
        Returns the matched master string, or None if not found in e-CosmoHealth's master list.
        """
        prefix = target_value.strip()[:6]
        keyboard.send_keys(prefix, with_spaces=True)
        time.sleep(0.55)

        help_win = self.driver._find_child_window(r".*Help.*", timeout=2.5)
        if help_win is None:
            self.log(f"  [TemplateCreator] [WARN] Filter Criteria popup did not open for {field_label}='{target_value}'.")
            return None

        try:
            help_win.set_focus()
            time.sleep(0.15)
        except Exception:
            pass

        # Collect visible master candidates from the Help grid
        candidates: List[Tuple[str, Any]] = []
        try:
            for item in help_win.descendants(control_type="DataItem"):
                if not item.is_visible():
                    continue
                txt = self.driver.read_edit_text(item, allow_clipboard_fallback=False).strip()
                if txt and not txt.isdigit() and txt not in ("-", "(null)"):
                    candidates.append((txt, item))
        except Exception:
            pass

        matched_text, matched_ctrl = pick_best_filter_match(target_value, candidates)
        if matched_ctrl is None:
            self.log(f"  [TemplateCreator] [SKIP] '{target_value}' not found in {field_label} Filter Criteria master list.")
            self.driver.close_help_if_open()
            return None

        try:
            matched_ctrl.click_input()
            time.sleep(0.15)
        except Exception:
            pass
        keyboard.send_keys("{ENTER}")
        time.sleep(0.35)
        if self.driver._find_child_window(r".*Help.*", timeout=0.4) is not None:
            keyboard.send_keys("{ENTER}")
            time.sleep(0.3)
        self.log(f"  [TemplateCreator]   {field_label} -> selected '{matched_text}'")
        return matched_text

    def create_template(self, template_def: Dict[str, Any], dry_run: bool = False) -> str:
        """
        Create one Standard Medicine Prescription template from template_def:
        {
          "disease": "CATARACT",
          "department_code": "SL",
          "medicines": [
            {"medicine": "TRIPHALA GUGGULU", "qty": "2", "dosage": "1-1-1", "duration": "7 DAY", "instructions": "WITH MADHU"}
          ]
        }
        """
        disease = str(template_def.get("disease") or "").strip().upper()
        dept_code = str(template_def.get("department_code") or "SL").strip().upper()
        tmpl_name = str(template_def.get("template_name") or f"{disease} {dept_code}").strip().upper()
        medicines = template_def.get("medicines") or []

        if not tmpl_name or not medicines:
            self.log(f"  [TemplateCreator] [SKIP] Incomplete template definition: {template_def}")
            return "SKIPPED"

        if dry_run:
            self.log(f"  [TemplateCreator] [DRY RUN] Would create '{tmpl_name}' with {len(medicines)} medicine(s).")
            return "DRY_RUN"

        win = self.open_standard_prescription_screen()
        if win is None:
            self.log("  [TemplateCreator] [ERROR] Could not open 'e-CosmoHealth: Prescription...' window.")
            return "ERROR"

        if not self.driver.click_button(win, "Add"):
            self.log("  [TemplateCreator] [ERROR] Could not click 'Add' button.")
            return "ERROR"
        time.sleep(0.4)

        name_box = self.driver._find_control_right_of_label(win, "Prescription Name", ("Edit", "Document"))
        if name_box is None:
            self.log("  [TemplateCreator] [ERROR] Could not find 'Prescription Name' textbox.")
            self.driver.click_button(win, "Cancel")
            return "ERROR"

        name_box.click_input()
        time.sleep(0.15)
        keyboard.send_keys("{HOME}+{END}{BACKSPACE}")
        keyboard.send_keys(tmpl_name, with_spaces=True)
        time.sleep(0.2)
        keyboard.send_keys("{ENTER}")
        time.sleep(0.3)

        added_rows = 0
        for row_num, med in enumerate(medicines, start=1):
            self.log(f"  [TemplateCreator] Row {row_num}/{len(medicines)} for '{tmpl_name}'...")
            # 1. Medicine Name (strict Filter Criteria)
            if not self.select_from_filter_help(str(med.get("medicine") or ""), "Medicine Name"):
                self.driver.click_button(win, "Cancel")
                return "MISSING_MASTER_ITEM"

            # 2. Qty (direct numeric entry)
            qty = re.sub(r"[^0-9]", "", str(med.get("qty") or "1")) or "1"
            keyboard.send_keys(qty + "{ENTER}")
            time.sleep(0.25)

            # 3. Dosage (strict Filter Criteria)
            if med.get("dosage"):
                if not self.select_from_filter_help(str(med["dosage"]), "Dosage"):
                    self.driver.click_button(win, "Cancel")
                    return "MISSING_MASTER_ITEM"
            else:
                keyboard.send_keys("{ENTER}")
                time.sleep(0.2)

            # 4. Duration (strict Filter Criteria)
            if med.get("duration"):
                if not self.select_from_filter_help(str(med["duration"]), "Duration"):
                    self.driver.click_button(win, "Cancel")
                    return "MISSING_MASTER_ITEM"
            else:
                keyboard.send_keys("{ENTER}")
                time.sleep(0.2)

            # 5. Instructions (strict Filter Criteria)
            if med.get("instructions"):
                if not self.select_from_filter_help(str(med["instructions"]), "Instructions"):
                    self.driver.click_button(win, "Cancel")
                    return "MISSING_MASTER_ITEM"
            else:
                keyboard.send_keys("{ENTER}")
                time.sleep(0.2)

            added_rows += 1

        if added_rows == 0:
            self.driver.click_button(win, "Cancel")
            return "SKIPPED"

        if self.driver.click_button(win, "Save"):
            self.driver._dismiss_dialog(expected_btn="OK", timeout=4.0)
            self.log(f"  [TemplateCreator] Saved template '{tmpl_name}' ({added_rows} medicines).")
            return "SAVED"

        self.log("  [TemplateCreator] [ERROR] Could not click 'Save' button.")
        return "ERROR"


def load_templates_file(path: Path) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("templates", []) if isinstance(data, dict) else []
