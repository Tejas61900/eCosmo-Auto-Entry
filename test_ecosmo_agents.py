"""
Automated unit & mock test suite for the 4-Agent e-CosmoHealth OPD Automation Tool.
Runs on Linux or Windows (Python 3.8+) without needing e-CosmoHealth open.
"""

import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

# Stub Windows GUI libraries before importing ecosmo_auto_entry
fake_pyperclip = types.ModuleType("pyperclip")
_clip_state = {"text": ""}
fake_pyperclip.copy = lambda s: _clip_state.__setitem__("text", str(s))
fake_pyperclip.paste = lambda: _clip_state["text"]

fake_pyautogui = types.ModuleType("pyautogui")
fake_pyautogui.FAILSAFE = True
_mouse_events = []
fake_pyautogui.click = lambda x, y: _mouse_events.append(("click", x, y))
fake_pyautogui.doubleClick = lambda x, y: _mouse_events.append(("doubleClick", x, y))

fake_keyboard = types.ModuleType("pywinauto.keyboard")
_key_events = []
fake_keyboard.send_keys = lambda keys, **kw: _key_events.append(keys)

fake_pywinauto = types.ModuleType("pywinauto")
fake_pywinauto.Application = mock.MagicMock()
fake_pywinauto.Desktop = mock.MagicMock()
fake_pywinauto.keyboard = fake_keyboard

sys.modules["pyperclip"] = fake_pyperclip
sys.modules["pyautogui"] = fake_pyautogui
sys.modules["pywinauto"] = fake_pywinauto
sys.modules["pywinauto.keyboard"] = fake_keyboard

SRC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC_DIR))
import ecosmo_auto_entry as app_mod


class FakeRect:
    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom

    def width(self):
        return self.right - self.left

    def height(self):
        return self.bottom - self.top


class FakeElemInfo:
    def __init__(self, control_type):
        self.control_type = control_type


class FakeControl:
    def __init__(self, control_type, name="", rect=None, value="", visible=True, enabled=True, focused=False, selected=False, children=None):
        self.element_info = FakeElemInfo(control_type)
        self._name = name
        self._rect = rect or FakeRect(100, 100, 400, 140)
        self._value = value
        self._visible = visible
        self._enabled = enabled
        self._focused = focused
        self._selected = selected
        self._children = children or []
        self.clicked = 0

    def window_text(self):
        return self._name

    def rectangle(self):
        return self._rect

    def is_visible(self):
        return self._visible

    def is_enabled(self):
        return self._enabled

    def is_selected(self):
        return self._selected

    def has_keyboard_focus(self):
        return self._focused

    def set_focus(self):
        if self._enabled and self._visible:
            self._focused = True

    def click_input(self):
        self.clicked += 1
        if self._enabled and self._visible:
            self._focused = True

    def get_value(self):
        return self._value

    def legacy_properties(self):
        state = (0x4 if self._focused else 0) | (0x2 if self._selected else 0)
        return {"Value": self._value, "Name": self._name, "State": state}

    def children(self):
        return list(self._children)

    def descendants(self, control_type=None):
        out = []
        for ch in self._children:
            if control_type is None or ch.element_info.control_type == control_type:
                out.append(ch)
            out.extend(ch.descendants(control_type=control_type))
        return out


class TestFourAgentCosmo(unittest.TestCase):
    def setUp(self):
        _mouse_events.clear()
        _key_events.clear()
        _clip_state["text"] = ""
        with open(SRC_DIR / "disease_data.json", "r", encoding="utf-8") as f:
            self.config = json.load(f)
        self.config["settings"]["action_delay_sec"] = 0.01

    def test_1_all_12_diseases_and_typos_match(self):
        diseases = self.config["diseases"]
        self.assertEqual(len(diseases), 12)
        cases = [
            ("KASA", "KASA"),
            ("Mumpas", "MUMPS"),
            ("Dourblya", "DOURBALYA"),
            ("JWAR", "JWARA"),
            ("MALAVRODHA", "MALAVARODHA"),
            ("SHWAAS", "SHWASA"),
            ("PANDU", "PANDU"),
            ("KAMALA", "KAMALA"),
            ("ROMANTIKA", "ROMANTIKA"),
            ("KRUMI", "KRUMI"),
            ("ATISARA", "ATISARA"),
            ("CHARDI", "CHARDI"),
        ]
        for raw, expected in cases:
            key, _, _ = app_mod.match_disease(raw, diseases)
            self.assertEqual(key, expected, f"Failed for {raw}")

    def test_2_table_dump_rejected_before_matching(self):
        dump = "SrNo\tCasePaperNo\tPatientName\tAge\n1\t26/G1\tTEST\t10\n2\t26/G2\tTEST2\t8"
        self.assertTrue(app_mod.is_table_dump_text(dump))
        key, _, _ = app_mod.match_disease(dump, self.config["diseases"])
        self.assertIsNone(key)

    def test_3_grid_excludes_header_and_select_all_corner(self):
        driver = app_mod.CosmoAutomator(self.config)
        driver.main_win = FakeControl("Window", "e-CosmoHealth", FakeRect(0, 0, 1200, 800))

        header_row = FakeControl("Custom", "Top Row", FakeRect(20, 300, 900, 324))
        row0 = FakeControl("Custom", "Row 0", FakeRect(20, 325, 900, 348), selected=True)
        row1 = FakeControl("Custom", "Row 1", FakeRect(20, 349, 900, 372))
        row2 = FakeControl("Custom", "Row 2", FakeRect(20, 373, 900, 396))
        grid = FakeControl("Table", "DataGridView", FakeRect(20, 300, 900, 650), children=[header_row, row0, row1, row2])
        mgmt_win = FakeControl("Window", "OPD Management", FakeRect(0, 50, 1000, 750), children=[grid])

        found_grid, rows = driver.get_patient_grid_rows(mgmt_win)
        self.assertIs(found_grid, grid)
        self.assertEqual(len(rows), 3)
        self.assertEqual([r.window_text() for r in rows], ["Row 0", "Row 1", "Row 2"])

        x, y = driver.open_row_by_enter(found_grid, rows[0])
        self.assertGreaterEqual(x, 95, "Must click past left row-header gutter / Select-All corner")
        self.assertGreater(y, header_row.rectangle().bottom, "Must click strictly below header row")
        self.assertEqual(_mouse_events[0][0], "click")
        self.assertEqual(_key_events[-1], "{ENTER}")

    def test_4_focus_guard_blocks_ctrl_a_outside_opd_details(self):
        driver = app_mod.CosmoAutomator(self.config)
        sup = app_mod.SupervisorAgent(driver)
        # No active OPD Details window -> FocusGuard MUST block Ctrl+A
        bad_box = FakeControl("Edit", "Diagnosis", FakeRect(100, 150, 500, 300), enabled=True, focused=True)
        with self.assertRaises(app_mod.FocusGuardViolation):
            driver.set_edit_text(bad_box, "KASA")
        self.assertEqual(_key_events, [], "Zero Ctrl+A keystrokes may be sent when guard trips")

    def test_5_null_cells_in_prescription_grid_not_counted_as_filled(self):
        driver = app_mod.CosmoAutomator(self.config)
        null_cell = FakeControl("DataItem", "Row 0", FakeRect(50, 200, 300, 220), value="(null);(null)")
        grid = FakeControl("Table", "RxGrid", FakeRect(40, 180, 600, 400), children=[null_cell])
        tab = FakeControl("Tab", "Tabs", FakeRect(20, 100, 800, 500), children=[grid])
        details = FakeControl("Window", "OPD Details", FakeRect(10, 50, 900, 600), children=[tab])

        self.assertFalse(driver.prescription_grid_has_rows(details))

        real_cell = FakeControl("DataItem", "Row 0", FakeRect(50, 200, 300, 220), value="SITOPALADI CHURNA")
        grid._children.append(real_cell)
        self.assertTrue(driver.prescription_grid_has_rows(details))

    def test_6_batch_10_patients_with_2_already_filled(self):
        """Simulate a 10-patient batch: 6 fillable (incl. typo Mumpas), 2 already filled, 1 unknown, 1 user skip."""
        driver = app_mod.CosmoAutomator(self.config)
        sup = app_mod.SupervisorAgent(driver)

        patients = [
            {"diag": "KASA", "filled": False, "confirm": "YES"},
            {"diag": "JWARA", "filled": True, "confirm": "YES"},      # already filled #1
            {"diag": "Mumpas", "filled": False, "confirm": "YES"},    # typo -> MUMPS
            {"diag": "PANDU", "filled": False, "confirm": "NO"},      # user skips
            {"diag": "KAMALA", "filled": True, "confirm": "YES"},     # already filled #2
            {"diag": "UNKNOWN_XYZ", "filled": False, "confirm": "YES"},
            {"diag": "CHARDI", "filled": False, "confirm": "YES"},
            {"diag": "KRUMI", "filled": False, "confirm": "YES"},
            {"diag": "SHWASA", "filled": False, "confirm": "YES"},
            {"diag": "MALAVARODHA", "filled": False, "confirm": "YES"},
        ]

        rows = [
            FakeControl("Custom", f"Row {i}", FakeRect(20, 325 + i * 24, 900, 347 + i * 24), value=f"CP/{i}")
            for i in range(len(patients))
        ]
        rows[0]._selected = True
        state = {"open_idx": None, "highlighted": 0, "opened_order": [], "modify_first_ok": True}

        driver.bring_to_front = lambda: None
        driver.close_help_if_open = lambda: None
        driver.get_opd_management_window = lambda timeout=3.0: FakeControl("Window", "OPD Management", FakeRect(0, 50, 1000, 750))
        driver.activate_mdi_child = lambda w: None
        driver.get_patient_grid_rows = lambda m: (FakeControl("Table", "Grid", FakeRect(20, 300, 900, 700)), rows)
        driver.find_selected_row_index = lambda r: state["highlighted"]
        driver.get_row_signature = lambda r: r._value

        def fake_open(mgmt_win, grid, row_ctrl, row_idx, step_down_first=False):
            state["open_idx"] = row_idx
            state["opened_order"].append(row_idx)
            return FakeControl("Window", "OPD Details", FakeRect(50, 50, 950, 650))

        def fake_exit():
            state["open_idx"] = None
            return True

        sup.navigator.open_single_patient = fake_open
        sup.navigator.exit_patient = fake_exit
        driver.get_opd_details_window = lambda timeout=5.0, require_ready=False: (
            FakeControl("Window", "OPD Details", FakeRect(50, 50, 950, 650)) if state["open_idx"] is not None else None
        )
        driver.is_in_modify_mode = lambda w: True

        def fake_clinical_run(ctx):
            p = patients[ctx.row_index]
            ctx.we_clicked_modify = True
            ctx.diagnosis_text = p["diag"]
            key, entry, note = app_mod.match_disease(p["diag"], self.config["diseases"])
            if not key:
                ctx.status = "SKIPPED_UNKNOWN"
                return False
            ctx.disease_key, ctx.disease_entry, ctx.match_note = key, entry, note
            ctx.template_name = entry["prescription_template"]
            if not p["filled"]:
                ctx.filled_summary.extend(["Chief Complaints", "History (HPI)", "General Exam (Temp=98, Pulse=85, RR=20)", "Systemic Exam (CVS, CNS, RS, PA)", "Advice"])
            return True

        def fake_prescriber_run(ctx):
            p = patients[ctx.row_index]
            if not p["filled"]:
                ctx.filled_summary.append(f"Prescription Template ({ctx.template_name})")
                ctx.prescription_loaded = True
            if not ctx.filled_summary:
                ctx.status = "SKIPPED_FILLED"
                return "SKIPPED_FILLED"
            if p["confirm"] == "NO":
                ctx.status = "SKIPPED_BY_USER"
                return "SKIPPED_BY_USER"
            # Simulate e-CosmoHealth auto-jumping to next row after Save + Exit
            state["highlighted"] = min(ctx.row_index + 1, len(rows) - 1)
            ctx.status = "SAVED"
            return "SAVED"

        sup.clinical.run = fake_clinical_run
        sup.prescriber.run = fake_prescriber_run

        stats = sup.run_batch(count=10, dry_run=False, countdown_sec=0, auto_setup_opd=False)
        self.assertEqual(state["opened_order"], list(range(10)), "Must open every patient strictly one-by-one")
        self.assertEqual(stats["SAVED"], 6)
        self.assertEqual(stats["SKIPPED_FILLED"], 2)
        self.assertEqual(stats["SKIPPED_UNKNOWN"], 1)
        self.assertEqual(stats["SKIPPED_BY_USER"], 1)
        self.assertEqual(stats["ERROR"], 0)



    def test_7_parse_opd_date(self):
        self.assertEqual(app_mod.parse_opd_date("16/12/2026"), ("16", "12", "2026"))
        self.assertEqual(app_mod.parse_opd_date("5-1-26"), ("05", "01", "2026"))
        self.assertIsNone(app_mod.parse_opd_date(""))
        self.assertIsNone(app_mod.parse_opd_date("35/13/2026"))

    def test_8_full_opd_management_setup_date_kb_go(self):
        driver = app_mod.CosmoAutomator(self.config)
        nav = app_mod.NavigatorAgent(driver)

        date_lbl = FakeControl("Text", "Date:", FakeRect(40, 60, 80, 80))
        date_ctrl = FakeControl("Pane", "17/12/2026", FakeRect(85, 58, 190, 82))
        dept_lbl = FakeControl("Text", "Department:", FakeRect(210, 60, 290, 80))
        dept_edit = FakeControl("Edit", "", FakeRect(295, 58, 450, 82), value="")
        go_btn = FakeControl("Button", "Go", FakeRect(700, 58, 760, 82))
        mgmt_win = FakeControl("Window", "OPD Management", FakeRect(0, 0, 900, 700), children=[date_lbl, date_ctrl, dept_lbl, dept_edit, go_btn])

        driver.bring_to_front = lambda: None
        driver.close_help_if_open = lambda: None
        driver.activate_mdi_child = lambda w: None
        driver.open_opd_management_if_needed = lambda: mgmt_win
        driver._find_child_window = lambda rx, timeout=3.0: None

        win = nav.prepare_opd_management(opd_date=("16", "12", "2026"), department="KAUMARABHRITYA", auto_load=True)
        self.assertIs(win, mgmt_win)
        self.assertIn("16{RIGHT}12{RIGHT}2026", _key_events)
        self.assertIn("KAUMAR", _key_events)
        self.assertEqual(go_btn.clicked, 1)
        self.assertIn("^{HOME}", _key_events)

    def test_9_keyboard_fallback_when_uia_exposes_zero_rows(self):
        """Even if UIA returns 0 grid rows, batch mode must NOT fail — uses Row-1 click + Enter/Down."""
        driver = app_mod.CosmoAutomator(self.config)
        sup = app_mod.SupervisorAgent(driver)

        mgmt_win = FakeControl("Window", "OPD Management", FakeRect(0, 50, 1000, 750))
        grid = FakeControl("Table", "Grid", FakeRect(20, 250, 960, 650))
        state = {"open": False, "patient_num": 0}
        statuses = ["SAVED", "SKIPPED_FILLED", "SAVED"]

        driver.bring_to_front = lambda: None
        driver.close_help_if_open = lambda: None
        driver.activate_mdi_child = lambda w: None
        driver.open_opd_management_if_needed = lambda: mgmt_win
        driver.get_opd_management_window = lambda timeout=3.0: mgmt_win
        driver.get_patient_grid_rows = lambda m: (grid, [])  # 0 rows exposed by UIA!

        orig_send = fake_keyboard.send_keys
        def tracking_send(keys, **kw):
            _key_events.append(keys)
            if keys == "{ENTER}":
                state["open"] = True

        fake_keyboard.send_keys = tracking_send
        try:
            driver.get_opd_details_window = lambda timeout=5.0, require_ready=False: (
                FakeControl("Window", "OPD Details", FakeRect(50, 50, 950, 650)) if state["open"] else None
            )
            sup.navigator.exit_patient = lambda: (state.__setitem__("open", False) or True)

            def fake_supervise(ctx):
                st = statuses[state["patient_num"]]
                state["patient_num"] += 1
                return st

            sup._supervise_open_patient = fake_supervise

            stats = sup.run_batch(count=3, dry_run=False, countdown_sec=0, auto_setup_opd=False)
            self.assertEqual(stats["SAVED"], 2)
            self.assertEqual(stats["SKIPPED_FILLED"], 1)
            self.assertEqual(stats["ERROR"], 0)
            self.assertIn("{DOWN}", _key_events, "Must press Down after SKIPPED_FILLED")
            self.assertEqual(_key_events.count("{ENTER}"), 3, "Must press Enter once per patient")
        finally:
            fake_keyboard.send_keys = orig_send



    def test_10_gemini_clinical_agent_fallback_and_parsing(self):
        from gemini_clinical_agent import GeminiClinicalAgent, extract_json_object
        raw = '```json\n{"disease_key":"CATARACT","chief_complaints":"DIMINISHED VISION\\r\\nGLARE\\r\\nSINCE 6 MONTHS","prescription_template":"CATARACT SL","advice":"AVOID BRIGHT LIGHT","general_exam":{"Temp":"98","Pulse":"76","RR":"18"}}\n```'
        parsed = extract_json_object(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["disease_key"], "CATARACT")

        settings = dict(self.config["settings"])
        settings["gemini_api_key"] = "TEST_KEY_123"
        agent = GeminiClinicalAgent(settings, self.config["defaults"])
        self.assertTrue(agent.is_available())

        fake_body = json.dumps({"candidates": [{"content": {"parts": [{"text": raw}]}}]}).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = fake_body
        fake_resp.__enter__.return_value = fake_resp

        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            key, entry, note = agent.generate_disease_entry("Cataract", department="SHALAKYA", dept_short="SL")
        self.assertEqual(key, "CATARACT")
        self.assertEqual(entry["prescription_template"], "CATARACT SL")
        self.assertEqual(entry["general_exam"]["Temp"], "98")
        self.assertTrue(entry["_ai_generated"])
        self.assertIn("Gemini AI", note)

    def test_11_multi_department_short_codes(self):
        driver = app_mod.CosmoAutomator(self.config)
        sup = app_mod.SupervisorAgent(driver)
        self.assertEqual(sup.get_dept_short_code("KAUMARABHRITYA"), "KB")
        self.assertEqual(sup.get_dept_short_code("SHALAKYA"), "SL")
        self.assertEqual(sup.get_dept_short_code("KAYACHIKITSA"), "KC")
        self.assertEqual(sup.get_dept_short_code("SL"), "SL")

    def test_12_template_creator_strict_filter_criteria_matching(self):
        from template_creator import pick_best_filter_match
        cands = [
            ("TRIPHALA GUGGULU", "ctrl1"),
            ("TRIPHALA CHURNA", "ctrl2"),
            ("SUKSHAM TRIPHALA VATI", "ctrl3"),
        ]
        matched, ctrl = pick_best_filter_match("Triphala Guggulu", cands)
        self.assertEqual(matched, "TRIPHALA GUGGULU")
        self.assertEqual(ctrl, "ctrl1")

        # Non-existent drug MUST return None (strict Filter Criteria-only rule)
        missing, mctrl = pick_best_filter_match("NONEXISTENT_DRUG_XYZ", cands)
        self.assertIsNone(missing)
        self.assertIsNone(mctrl)



    def test_13_gemini_generates_medicines_and_direct_grid_fallback(self):
        from gemini_clinical_agent import GeminiClinicalAgent
        raw = json.dumps({
            "disease_key": "CATARACT",
            "chief_complaints": "DIMINISHED VISION\r\nGLARE\r\nSINCE 6 MONTHS",
            "prescription_template": "CATARACT SL",
            "advice": "AVOID BRIGHT LIGHT",
            "general_exam": {"Temp": "98", "Pulse": "78", "RR": "18"},
            "medicines": [
                {"medicine": "TRIPHALA GUGGULU", "dosage": "1-1", "duration": "7 DAY", "qty": "14", "instructions": "WITH LUKEWARM WATER"}
            ]
        })
        settings = dict(self.config["settings"])
        settings["gemini_api_key"] = "TEST_KEY"
        agent = GeminiClinicalAgent(settings, self.config["defaults"])
        fake_body = json.dumps({"candidates": [{"content": {"parts": [{"text": raw}]}}]}).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = fake_body
        fake_resp.__enter__.return_value = fake_resp

        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            key, entry, _ = agent.generate_disease_entry("Cataract", department="SHALAKYA", dept_short="SL")
        self.assertEqual(key, "CATARACT")
        self.assertEqual(len(entry["medicines"]), 1)
        self.assertEqual(entry["medicines"][0]["medicine"], "TRIPHALA GUGGULU")

        # Verify PrescriptionSaveAgent falls back to fill_prescription_grid_directly when no template loads
        driver = app_mod.CosmoAutomator(self.config)
        driver.settings["ask_before_saving"] = False
        driver.settings["auto_save"] = False
        rx_agent = app_mod.PrescriptionSaveAgent(driver)
        driver.is_prescription_filled = lambda w: False
        driver.select_prescription_template = lambda w, t, k: ("", False)
        called_meds = []
        driver.fill_prescription_grid_directly = lambda w, meds: (called_meds.extend(meds) or ["TRIPHALA GUGGULU"])

        ctx = app_mod.PatientContext(
            dry_run=False,
            department="SHALAKYA",
            dept_short="SL",
            details_win=FakeControl("Window", "OPD Details"),
            disease_key="CATARACT",
            disease_entry=entry,
            template_name="CATARACT SL",
        )
        status = rx_agent.run(ctx)
        self.assertEqual(status, "FILLED_UNSAVED")
        self.assertTrue(ctx.prescription_loaded)
        self.assertEqual(len(called_meds), 1)
        self.assertTrue(any("Prescription Direct" in s for s in ctx.filled_summary))



    def test_14_gemini_404_auto_discovers_working_model(self):
        from gemini_clinical_agent import GeminiClinicalAgent
        settings = dict(self.config["settings"])
        settings["gemini_api_key"] = "TEST_KEY"
        settings["gemini_model"] = "nonexistent-model"
        agent = GeminiClinicalAgent(settings, self.config["defaults"])

        def fake_ping(model_name, api_key):
            if model_name == "gemini-auto-flash":
                return True, 200, "OK"
            return False, 404, "Model not found"

        agent._ping_model = fake_ping
        agent._discover_working_models = lambda key: ["gemini-auto-flash"]

        ok, msg = agent.test_connection()
        self.assertTrue(ok)
        self.assertEqual(agent.model, "gemini-auto-flash")
        self.assertIn("gemini-auto-flash", msg)



    def test_15_non_kb_fills_all_5_random_vitals_others_and_direct_rx_no_template(self):
        vitals = app_mod.generate_random_normal_vitals()
        self.assertRegex(vitals["BP"], r"^\d{3}/\d{2}$")
        self.assertIn(int(vitals["Temp"]), (97, 98))
        self.assertTrue(72 <= int(vitals["Pulse"]) <= 84)
        self.assertTrue(16 <= int(vitals["RR"]) <= 20)
        self.assertTrue(97 <= int(vitals["SPO2"]) <= 99)

        driver = app_mod.CosmoAutomator(self.config)
        kb_prof = driver.get_department_profile("KAUMARABHRITYA")
        sl_prof = driver.get_department_profile("SHALAKYA")
        self.assertFalse(kb_prof["fill_bp_spo2"])
        self.assertFalse(kb_prof["fill_general_exam_others"])
        self.assertTrue(kb_prof["use_prescription_template"])
        self.assertTrue(sl_prof["fill_bp_spo2"])
        self.assertTrue(sl_prof["fill_general_exam_others"])
        self.assertTrue(sl_prof["randomize_vitals"])
        self.assertFalse(sl_prof["use_prescription_template"])

        # Verify PrescriptionSaveAgent for SHALAKYA NEVER calls select_prescription_template
        driver.settings["ask_before_saving"] = False
        driver.settings["auto_save"] = False
        rx_agent = app_mod.PrescriptionSaveAgent(driver)
        driver.is_prescription_filled = lambda w: False
        tmpl_called = []
        driver.select_prescription_template = lambda w, t, k: (tmpl_called.append(t) or ("", False))
        direct_called = []
        driver.fill_prescription_grid_directly = lambda w, meds: (direct_called.extend(meds) or ["TRIPHALA GUGGULU"])

        ctx = app_mod.PatientContext(
            dry_run=False,
            department="SHALAKYA",
            dept_short="SL",
            details_win=FakeControl("Window", "OPD Details"),
            disease_key="CATARACT",
            disease_entry={
                "medicines": [{"medicine": "TRIPHALA GUGGULU", "dosage": "1-1", "duration": "7 DAY", "qty": "14", "instructions": "WITH LUKEWARM WATER"}]
            },
            template_name="CATARACT SL",
        )
        rx_agent.run(ctx)
        self.assertEqual(tmpl_called, [], "Non-KB department must NOT touch Template dropdown")
        self.assertEqual(len(direct_called), 1, "Non-KB department must enter medicines directly")


    def test_16_static_ast_and_connect_smoke(self):
        """Priya QA Gate: AST undefined-name check on all .py files + live connect() smoke test."""
        import ast
        import builtins
        import glob
        import os

        folder = os.path.dirname(os.path.abspath(__file__))
        builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__"}

        class _Checker(ast.NodeVisitor):
            def __init__(self):
                self.scopes = [set(builtin_names)]
                self.missing = []

            def _t(self, node, s):
                if isinstance(node, ast.Name):
                    s.add(node.id)
                elif isinstance(node, (ast.Tuple, ast.List)):
                    for e in node.elts:
                        self._t(e, s)
                elif isinstance(node, ast.Starred):
                    self._t(node.value, s)

            def _pre(self, stmts):
                n = set()
                for st in stmts:
                    if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        n.add(st.name)
                    elif isinstance(st, ast.Import):
                        for a in st.names:
                            n.add(a.asname or a.name.split(".")[0])
                    elif isinstance(st, ast.ImportFrom):
                        for a in st.names:
                            if a.name != "*":
                                n.add(a.asname or a.name)
                    elif isinstance(st, ast.Assign):
                        for t in st.targets:
                            self._t(t, n)
                    elif isinstance(st, ast.AnnAssign) and st.target:
                        self._t(st.target, n)
                    elif isinstance(st, ast.For):
                        self._t(st.target, n)
                        n |= self._pre(st.body) | self._pre(st.orelse)
                    elif isinstance(st, ast.With):
                        for it in st.items:
                            if it.optional_vars:
                                self._t(it.optional_vars, n)
                        n |= self._pre(st.body)
                    elif isinstance(st, ast.If):
                        n |= self._pre(st.body) | self._pre(st.orelse)
                    elif isinstance(st, ast.Try):
                        n |= self._pre(st.body) | self._pre(st.orelse) | self._pre(st.finalbody)
                        for h in st.handlers:
                            if h.name:
                                n.add(h.name)
                            n |= self._pre(h.body)
                    elif isinstance(st, ast.While):
                        n |= self._pre(st.body) | self._pre(st.orelse)
                return n

            def visit_Module(self, node):
                self.scopes[-1] |= self._pre(node.body)
                self.generic_visit(node)

            def visit_ClassDef(self, node):
                for b in node.bases:
                    self.visit(b)
                self.scopes.append(self._pre(node.body))
                for st in node.body:
                    self.visit(st)
                self.scopes.pop()

            def visit_FunctionDef(self, node):
                for d in node.args.defaults + [x for x in node.args.kw_defaults if x]:
                    self.visit(d)
                fs = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
                if node.args.vararg:
                    fs.add(node.args.vararg.arg)
                if node.args.kwarg:
                    fs.add(node.args.kwarg.arg)
                fs |= self._pre(node.body)
                self.scopes.append(fs)
                for st in node.body:
                    self.visit(st)
                self.scopes.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Lambda(self, node):
                self.scopes.append({a.arg for a in node.args.args})
                self.visit(node.body)
                self.scopes.pop()

            def visit_ListComp(self, node):
                cs = set()
                for g in node.generators:
                    self.visit(g.iter)
                    self._t(g.target, cs)
                self.scopes.append(cs)
                for g in node.generators:
                    for c in g.ifs:
                        self.visit(c)
                self.visit(node.elt)
                self.scopes.pop()

            visit_SetComp = visit_ListComp
            visit_GeneratorExp = visit_ListComp

            def visit_DictComp(self, node):
                cs = set()
                for g in node.generators:
                    self.visit(g.iter)
                    self._t(g.target, cs)
                self.scopes.append(cs)
                for g in node.generators:
                    for c in g.ifs:
                        self.visit(c)
                self.visit(node.key)
                self.visit(node.value)
                self.scopes.pop()

            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Load):
                    if not any(node.id in s for s in self.scopes):
                        self.missing.append((node.lineno, node.id))

        for path in sorted(glob.glob(os.path.join(folder, "*.py"))):
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            chk = _Checker()
            chk.visit(tree)
            self.assertEqual(chk.missing, [], f"Undefined names in {os.path.basename(path)}: {chk.missing}")

        # Live connect() smoke test verifying os.getpid/getppid and window filtering
        class _Win:
            def __init__(self, title, pid, cls_name):
                self._t, self._p, self._c = title, pid, cls_name
            def window_text(self): return self._t
            def process_id(self): return self._p
            def class_name(self): return self._c
            def is_visible(self): return True
            def is_minimized(self): return False
            def set_focus(self): pass
            def rectangle(self):
                return type("R", (), {"width": lambda s: 1200, "height": lambda s: 800})()

        cmd_win = _Win("OPD Auto Entry Console v2.4.1", os.getpid(), "ConsoleWindowClass")
        app_win = _Win("e-CosmoHealth Ver1.1.070: Menu...", 9999, "WindowsForms10.Window")

        orig_desktop = app_mod.Desktop
        orig_app = app_mod.Application
        try:
            app_mod.Desktop = lambda backend="uia": type("D", (), {"windows": lambda s: [cmd_win, app_win]})()
            app_mod.Application = lambda backend="uia": type("A", (), {"connect": lambda s, process=None: f"CONNECTED_{process}"})()
            auto = app_mod.CosmoAutomator(app_mod.load_config())
            auto.connect()
            self.assertEqual(auto.main_win, app_win)
            self.assertEqual(auto.app, "CONNECTED_9999")
        finally:
            app_mod.Desktop = orig_desktop
            app_mod.Application = orig_app


    def test_17_autosave_blocks_empty_rx_grid(self):
        """v3.4.0 Safety Gate: Auto-Save MUST NOT silently save if Prescription grid is empty (falls back to prompt)."""
        drv = app_mod.CosmoAutomator(self.config)
        drv.settings["save_mode"] = "auto_kb_only"
        drv.settings["ask_before_saving"] = False
        drv.settings["auto_save"] = True
        drv.settings["fill_prescription_template"] = True
        drv.is_prescription_filled = lambda w: False
        drv.select_prescription_template = lambda w, t, d: ("KASA KB", False)
        drv.fill_prescription_grid_directly = lambda w, m: []
        drv.is_in_modify_mode = lambda w: True
        drv.click_button = lambda w, name: True
        drv.bring_to_front = lambda: None

        prompted = []
        orig_ask = app_mod.ask_save_confirmation
        try:
            def _fake_ask_t17(*args, **kwargs):
                prompted.append(args)
                return "NO"
            app_mod.ask_save_confirmation = _fake_ask_t17
            w = FakeControl("Window", "OPD Details")
            ctx = app_mod.PatientContext(
                batch_index=1, total_count=1, row_index=0, row_signature="row1",
                dry_run=False, department="KAUMARABHRITYA", dept_short="KB",
                details_win=w, diagnosis_text="KASA", disease_key="KASA",
                match_note="exact match", disease_entry=self.config["diseases"]["KASA"],
                template_name="KASA KB", filled_summary=["Chief Complaints"],
                we_clicked_modify=True,
            )
            status = app_mod.PrescriptionSaveAgent(drv).run(ctx)
            self.assertEqual(len(prompted), 1)
            self.assertEqual(status, "SKIPPED_BY_USER")
            self.assertFalse(any("Prescription Template" in s for s in ctx.filled_summary))
        finally:
            app_mod.ask_save_confirmation = orig_ask

    def test_18_autosave_kb_only_skips_verified_and_prompts_ai(self):
        """v3.4.0: auto_kb_only saves verified KB without prompt, but still prompts for AI-generated entries."""
        drv = app_mod.CosmoAutomator(self.config)
        drv.settings["save_mode"] = "auto_kb_only"
        drv.settings["ask_before_saving"] = False
        drv.settings["auto_save"] = True
        drv.is_prescription_filled = lambda w: False
        drv.select_prescription_template = lambda w, t, d: ("KASA KB", True)
        drv.is_in_modify_mode = lambda w: True
        drv.click_button = lambda w, name: True
        drv.handle_save_popups = lambda: None
        drv.bring_to_front = lambda: None
        prompt_calls = []
        orig_ask = app_mod.ask_save_confirmation
        try:
            def _fake_ask(*args, **kwargs):
                prompt_calls.append(args)
                return "NO"
            app_mod.ask_save_confirmation = _fake_ask

            # Case A: Verified KB exact match -> NO prompt, SAVED
            w1 = FakeControl("Window", "OPD Details")
            ctx1 = app_mod.PatientContext(
                batch_index=1, total_count=1, row_index=0, row_signature="r1",
                dry_run=False, department="KAUMARABHRITYA", dept_short="KB",
                details_win=w1, diagnosis_text="KASA", disease_key="KASA",
                match_note="exact match", disease_entry=self.config["diseases"]["KASA"],
                template_name="KASA KB", filled_summary=["Chief Complaints"],
                we_clicked_modify=True,
            )
            st1 = app_mod.PrescriptionSaveAgent(drv).run(ctx1)
            self.assertEqual(st1, "SAVED")
            self.assertEqual(len(prompt_calls), 0)

            # Case B: AI-generated entry -> MUST prompt!
            w2 = FakeControl("Window", "OPD Details")
            ai_entry = dict(self.config["diseases"]["KASA"])
            ai_entry["_ai_generated"] = True
            ctx2 = app_mod.PatientContext(
                batch_index=1, total_count=1, row_index=1, row_signature="r2",
                dry_run=False, department="PANCHAKARMA", dept_short="PK",
                details_win=w2, diagnosis_text="SANDHIVATA", disease_key="SANDHIVATA",
                match_note="Gemini AI", disease_entry=ai_entry,
                template_name="SANDHIVATA PK", filled_summary=["Chief Complaints"],
                we_clicked_modify=True,
            )
            st2 = app_mod.PrescriptionSaveAgent(drv).run(ctx2)
            self.assertEqual(st2, "SKIPPED_BY_USER")
            self.assertEqual(len(prompt_calls), 1)
        finally:
            app_mod.ask_save_confirmation = orig_ask

    def test_19_autosave_full_mode_blocks_when_modify_dropped(self):
        """v3.4.0 Safety Gate: Full Auto-Save blocks Save if Modify mode dropped."""
        drv = app_mod.CosmoAutomator(self.config)
        drv.settings["save_mode"] = "auto_all"
        drv.settings["ask_before_saving"] = False
        drv.settings["auto_save"] = True
        drv.is_prescription_filled = lambda w: False
        drv.select_prescription_template = lambda w, t, d: ("KASA KB", True)
        drv.is_in_modify_mode = lambda w: False
        drv.click_button = lambda w, name: True

        w = FakeControl("Window", "OPD Details")
        ctx = app_mod.PatientContext(
            batch_index=1, total_count=1, row_index=0, row_signature="r1",
            dry_run=False, department="KAUMARABHRITYA", dept_short="KB",
            details_win=w, diagnosis_text="KASA", disease_key="KASA",
            match_note="exact match", disease_entry=self.config["diseases"]["KASA"],
            template_name="KASA KB", filled_summary=["Chief Complaints"],
            we_clicked_modify=True,
        )
        st = app_mod.PrescriptionSaveAgent(drv).run(ctx)
        self.assertEqual(st, "ERROR")
        self.assertIn("Modify mode", ctx.error_reason)

    def test_20_batch_resume_from_start_row(self):
        """v3.4.0: run_batch(start_row=3) starts cleanly at row index 2 (Sr.No 3)."""
        drv = app_mod.CosmoAutomator(self.config)
        drv.bring_to_front = lambda: None
        drv.close_help_if_open = lambda: None
        drv.get_opd_details_window = lambda timeout=0.5: None
        drv.find_selected_row_index = lambda rows: 0
        drv.get_row_signature = lambda row: row.window_text()

        fake_rows = [
            FakeControl("DataItem", "Row 1"),
            FakeControl("DataItem", "Row 2"),
            FakeControl("DataItem", "Row 3"),
            FakeControl("DataItem", "Row 4"),
        ]
        sup = app_mod.SupervisorAgent(drv)
        sup.navigator.prepare_opd_management = lambda opd_date=None, department="KAUMARABHRITYA", auto_load=True: FakeControl("Window", "OPD Management")
        sup.navigator.locate_grid_and_rows = lambda: (FakeControl("Window", "OPD Management"), FakeControl("Table", "Grid"), fake_rows)
        opened_rows = []
        sup.navigator.open_single_patient = lambda mgmt_win, grid, row_ctrl, idx, step_down_first=False: (opened_rows.append(idx) or FakeControl("Window", "OPD Details"))
        sup.navigator.exit_patient = lambda: True
        sup._supervise_open_patient = lambda ctx: "DRY_RUN"

        stats = sup.run_batch(count=2, dry_run=True, countdown_sec=0, start_row=3, auto_setup_opd=True)
        self.assertEqual(opened_rows, [2, 3])
        self.assertEqual(stats["DRY_RUN"], 2)



    def test_21_full_autosave_never_prompts_manually(self):
        """v3.4.2: Full Auto-Save (auto_all) saves hands-free without manual prompt even if Rx grid couldn't load."""
        drv = app_mod.CosmoAutomator(self.config)
        drv.settings["save_mode"] = "auto_all"
        drv.settings["ask_before_saving"] = False
        drv.settings["auto_save"] = True
        drv.settings["fill_prescription_template"] = True
        drv.is_prescription_filled = lambda w: False
        drv.select_prescription_template = lambda w, t, d: ("KARANAPIDIKA SL", False)
        drv.fill_prescription_grid_directly = lambda w, m: []
        drv.is_in_modify_mode = lambda w: True
        drv.click_button = lambda w, name: True
        drv.handle_save_popups = lambda: None

        prompted = []
        orig_ask = app_mod.ask_save_confirmation
        try:
            def _fake_ask_t21(*args, **kwargs):
                prompted.append(args)
                return "NO"
            app_mod.ask_save_confirmation = _fake_ask_t21
            w = FakeControl("Window", "OPD Details")
            ctx = app_mod.PatientContext(
                batch_index=1, total_count=1, row_index=0, row_signature="r1",
                dry_run=False, department="SHALAKYA", dept_short="SL",
                details_win=w, diagnosis_text="KARANAPIDIKA", disease_key="KARANAPIDIKA",
                match_note="exact match", disease_entry=self.config["diseases"]["KASA"],
                template_name="KARANAPIDIKA SL", filled_summary=["Chief Complaints", "Advice"],
                we_clicked_modify=True,
            )
            st = app_mod.PrescriptionSaveAgent(drv).run(ctx)
            self.assertEqual(len(prompted), 0)
            self.assertEqual(st, "SAVED")
        finally:
            app_mod.ask_save_confirmation = orig_ask


if __name__ == "__main__":
    unittest.main(verbosity=2)
