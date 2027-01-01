"""
e-CosmoHealth Auto Entry — v3.5.0 (Windows Desktop App)
-------------------------------------------------------
Modern Windows 11 clinical desktop GUI built purely on Python standard-library
tkinter + ttk (Python 3.8+ compatible, zero extra GUI dependencies, PyInstaller
--onefile safe).

Bridges cleanly to the verified 4-Agent backend (ecosmo_auto_entry.py,
gemini_clinical_agent.py, template_creator.py) without modifying any backend
files:
  - Runs all automation & network tasks in daemon worker threads
  - Monkey-patches app_mod.log -> thread-safe queue + automation_log.txt
  - Monkey-patches app_mod.ask_save_confirmation -> main-thread modal via
    root.after(0, ...) + threading.Event (never creates a second tk.Tk())
"""

from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import sys
import ctypes
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# PyInstaller --onefile safe path resolution
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

CONFIG_PATH = APP_DIR / "disease_data.json"
TEMPLATES_PATH = APP_DIR / "templates_to_create.json"
LOG_PATH = APP_DIR / "automation_log.txt"
ICON_PATH = APP_DIR / "app_icon.ico"

APP_TITLE = "e-CosmoHealth Auto Entry — v3.5.0 (Windows Desktop App)"
APP_VERSION = "v3.5.0"

DEFAULT_DEPARTMENTS: List[str] = [
    "KAUMARABHRITYA",
    "SHALAKYA",
    "KAYACHIKITSA",
    "PANCHAKARMA",
    "SHALYA",
    "PRASUTI",
    "CASUALTY",
]


# ---------------------------------------------------------------------------
# Multi-Theme Engine (Clinical Teal | Red Batman | Dark Knight)
# Designed by Kabir (Visual Theme Researcher) — WCAG AA verified palettes
# ---------------------------------------------------------------------------
THEMES: Dict[str, Dict[str, str]] = {
    "clinical_teal": {
        "sidebar_bg": "#0F172A",
        "sidebar_hover": "#1E293B",
        "sidebar_active": "#0D9488",
        "sidebar_text": "#CBD5E1",
        "sidebar_text_active": "#FFFFFF",
        "sidebar_muted": "#64748B",
        "sidebar_badge_fg": "#5EEAD4",
        "bg_main": "#F8FAFC",
        "card_bg": "#FFFFFF",
        "card_border": "#E2E8F0",
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "accent": "#0D9488",
        "accent_hover": "#0F766E",
        "accent_fg": "#FFFFFF",
        "accent_light": "#CCFBF1",
        "accent_dark": "#115E59",
        "btn_secondary_bg": "#E2E8F0",
        "btn_secondary_fg": "#1E293B",
        "btn_secondary_hover": "#CBD5E1",
        "btn_batch_bg": "#0F172A",
        "btn_batch_hover": "#1E293B",
        "btn_dry_bg": "#0284C7",
        "btn_dry_hover": "#0369A1",
        "btn_danger_bg": "#DC2626",
        "btn_danger_fg": "#FFFFFF",
        "btn_amber_bg": "#D97706",
        "btn_amber_fg": "#FFFFFF",
        "input_bg": "#FFFFFF",
        "input_fg": "#0F172A",
        "status_idle_bg": "#E2E8F0",
        "status_idle_fg": "#475569",
        "status_active_bg": "#CCFBF1",
        "status_active_fg": "#0F766E",
        "status_ok_bg": "#DCFCE7",
        "status_ok_fg": "#166534",
        "status_warn_bg": "#FEF3C7",
        "status_warn_fg": "#92400E",
        "status_err_bg": "#FEE2E2",
        "status_err_fg": "#B91C1C",
        "console_bg": "#0B1120",
        "console_fg": "#E2E8F0",
        "console_agent": "#38BDF8",
        "console_ok": "#4ADE80",
        "console_warn": "#FBBF24",
        "console_err": "#F87171",
        "console_muted": "#94A3B8",
    },
    "red_batman": {
        # Crimson Noir — The Batman (2022) + Batman Beyond
        "sidebar_bg": "#08080B",
        "sidebar_hover": "#1E0B10",
        "sidebar_active": "#C8102E",
        "sidebar_text": "#D1C7C4",
        "sidebar_text_active": "#FFFFFF",
        "sidebar_muted": "#A8999C",
        "sidebar_badge_fg": "#F43F5E",
        "bg_main": "#0D0D11",
        "card_bg": "#15151B",
        "card_border": "#4C111E",
        "text_primary": "#F5F0EB",
        "text_secondary": "#D1C7C4",
        "text_muted": "#9E8F93",
        "accent": "#DC143C",
        "accent_hover": "#E11D48",
        "accent_fg": "#FFFFFF",
        "accent_light": "#310B14",
        "accent_dark": "#FB7185",
        "btn_secondary_bg": "#241419",
        "btn_secondary_fg": "#F5F0EB",
        "btn_secondary_hover": "#381822",
        "btn_batch_bg": "#991B1B",
        "btn_batch_hover": "#B91C1C",
        "btn_dry_bg": "#3F1D24",
        "btn_dry_hover": "#591C2B",
        "btn_danger_bg": "#E11D48",
        "btn_danger_fg": "#FFFFFF",
        "btn_amber_bg": "#B45309",
        "btn_amber_fg": "#FFFFFF",
        "input_bg": "#0B0B0F",
        "input_fg": "#F5F0EB",
        "status_idle_bg": "#241419",
        "status_idle_fg": "#A8999C",
        "status_active_bg": "#3D0E1A",
        "status_active_fg": "#FB7185",
        "status_ok_bg": "#0A261B",
        "status_ok_fg": "#4ADE80",
        "status_warn_bg": "#2B1B08",
        "status_warn_fg": "#FBBF24",
        "status_err_bg": "#310B14",
        "status_err_fg": "#FDA4AF",
        "console_bg": "#060608",
        "console_fg": "#E8DFDD",
        "console_agent": "#FB7185",
        "console_ok": "#4ADE80",
        "console_warn": "#FBBF24",
        "console_err": "#FDA4AF",
        "console_muted": "#F43F5E",
    },
    "dark_knight": {
        # Midnight Gotham — Stealth Charcoal, Steel & Bat-Gold
        "sidebar_bg": "#0A0E17",
        "sidebar_hover": "#161E2E",
        "sidebar_active": "#253147",
        "sidebar_text": "#CBD5E1",
        "sidebar_text_active": "#F59E0B",
        "sidebar_muted": "#94A3B8",
        "sidebar_badge_fg": "#F59E0B",
        "bg_main": "#0F141F",
        "card_bg": "#161D2B",
        "card_border": "#2B374E",
        "text_primary": "#F1F5F9",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "accent": "#F59E0B",
        "accent_hover": "#D97706",
        "accent_fg": "#0A0E17",
        "accent_light": "#2D2009",
        "accent_dark": "#FCD34D",
        "btn_secondary_bg": "#1E293B",
        "btn_secondary_fg": "#F1F5F9",
        "btn_secondary_hover": "#2D3B52",
        "btn_batch_bg": "#334155",
        "btn_batch_hover": "#475569",
        "btn_dry_bg": "#1D4ED8",
        "btn_dry_hover": "#1E40AF",
        "btn_danger_bg": "#DC2626",
        "btn_danger_fg": "#FFFFFF",
        "btn_amber_bg": "#D97706",
        "btn_amber_fg": "#0A0E17",
        "input_bg": "#0B101B",
        "input_fg": "#F1F5F9",
        "status_idle_bg": "#1E293B",
        "status_idle_fg": "#94A3B8",
        "status_active_bg": "#2D2009",
        "status_active_fg": "#FBBF24",
        "status_ok_bg": "#0B2820",
        "status_ok_fg": "#34D399",
        "status_warn_bg": "#2D2009",
        "status_warn_fg": "#FBBF24",
        "status_err_bg": "#2F1016",
        "status_err_fg": "#FB7185",
        "console_bg": "#070A10",
        "console_fg": "#E2E8F0",
        "console_agent": "#38BDF8",
        "console_ok": "#34D399",
        "console_warn": "#FCD34D",
        "console_err": "#FB7185",
        "console_muted": "#F59E0B",
    },
}

THEME_UI_META: Dict[str, Dict[str, Any]] = {
    "clinical_teal": {
        "label": "Clinical Teal",
        "emblem_fill": None,
        "emblem_outline": "",
        "sidebar_badge": f"Auto Entry Suite  •  {APP_VERSION}",
        "footer_title": "4-Agent Hybrid Architecture",
        "agent_subtitles": {
            "navigator": "OPD Management & row navigation",
            "clinical": "Diagnosis, complaints & vitals",
            "prescriber": "Medicines, confirm & save popups",
            "supervisor": "FocusGuard & circuit breaker",
        },
    },
    "red_batman": {
        "label": "Red Batman",
        "emblem_fill": "#E11D48",
        "emblem_outline": "#FB7185",
        "sidebar_badge": f"BATCOMPUTER  •  GOTHAM PROTOCOL",
        "footer_title": "BATCOMPUTER • 4-AGENT OPS",
        "agent_subtitles": {
            "navigator": "GOTHAM RECON • OPD navigation",
            "clinical": "FORENSIC ANALYSIS • Clinical tabs",
            "prescriber": "ALFRED PROTOCOLS • Rx & Save",
            "supervisor": "ORACLE OVERWATCH • FocusGuard",
        },
    },
    "dark_knight": {
        "label": "Dark Knight",
        "emblem_fill": "#F59E0B",
        "emblem_outline": "#FCD34D",
        "sidebar_badge": f"WAYNE-TECH  •  NIGHT OPS",
        "footer_title": "WAYNE-TECH • 4-AGENT OPS",
        "agent_subtitles": {
            "navigator": "TACTICAL RECON • OPD navigation",
            "clinical": "CASE FORENSICS • Clinical tabs",
            "prescriber": "WAYNE PROTOCOLS • Rx & Save",
            "supervisor": "LUCIUS OVERWATCH • FocusGuard",
        },
    },
}

BAT_EMBLEM_POINTS_120X48: List[Tuple[int, int]] = [
    (60, 14), (63, 14), (65, 6), (66, 15), (74, 16), (88, 12), (114, 8),
    (102, 23), (92, 21), (84, 30), (75, 26), (68, 33), (63, 30), (60, 42),
    (57, 30), (52, 33), (45, 26), (36, 30), (28, 21), (18, 23), (6, 8),
    (32, 12), (46, 16), (54, 15), (55, 6), (57, 14),
]


def draw_bat_emblem(
    canvas: Any,
    width: int = 132,
    height: int = 50,
    fill: str = "#E11D48",
    outline: str = "",
) -> Any:
    """Render Kabir's symmetrical 27-point vector Bat-emblem on a tk.Canvas."""
    canvas.delete("bat_emblem")
    sx, sy = width / 120.0, height / 48.0
    flat_coords: List[float] = []
    for px, py in BAT_EMBLEM_POINTS_120X48:
        flat_coords.extend((px * sx, py * sy))
    return canvas.create_polygon(
        flat_coords,
        fill=fill,
        outline=outline,
        width=1 if outline else 0,
        tags="bat_emblem",
    )


COLORS: Dict[str, str] = dict(THEMES["clinical_teal"])

FONT_FAMILY = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
MONO_FAMILY = "Consolas" if sys.platform.startswith("win") else "DejaVu Sans Mono"


# ---------------------------------------------------------------------------
# Backend Module Loader (Non-destructive, PyInstaller-safe)
# ---------------------------------------------------------------------------
app_mod: Any = None
gemini_mod: Any = None
template_mod: Any = None
BACKEND_IMPORT_ERROR: Optional[str] = None

try:
    import gemini_clinical_agent as _gemini_mod
    gemini_mod = _gemini_mod
except Exception as _exc:
    BACKEND_IMPORT_ERROR = f"gemini_clinical_agent import failed: {_exc}"

try:
    import template_creator as _template_mod
    template_mod = _template_mod
    if hasattr(template_mod, "BASE_DIR"):
        template_mod.BASE_DIR = APP_DIR
    if hasattr(template_mod, "TEMPLATES_PATH"):
        template_mod.TEMPLATES_PATH = TEMPLATES_PATH
except Exception as _exc:
    if BACKEND_IMPORT_ERROR is None:
        BACKEND_IMPORT_ERROR = f"template_creator import failed: {_exc}"

try:
    import ecosmo_auto_entry as _app_mod
    app_mod = _app_mod
    app_mod.BASE_DIR = APP_DIR
    app_mod.SCRIPT_DIR = APP_DIR
    app_mod.CONFIG_PATH = CONFIG_PATH
    app_mod.TEMPLATES_PATH = TEMPLATES_PATH
    app_mod.LOG_PATH = LOG_PATH
except (ImportError, SystemExit) as _exc:
    BACKEND_IMPORT_ERROR = (
        f"e-CosmoHealth automation backend unavailable ({_exc}). "
        "Install pywinauto, pyperclip, pyautogui on Windows to run UI automation."
    )
except Exception as _exc:
    BACKEND_IMPORT_ERROR = f"ecosmo_auto_entry import failed: {_exc}"


def _fallback_parse_opd_date(raw: str) -> Optional[Tuple[str, str, str]]:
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


def parse_opd_date_safe(raw: str) -> Optional[Tuple[str, str, str]]:
    if app_mod is not None and hasattr(app_mod, "parse_opd_date"):
        return app_mod.parse_opd_date(raw)
    return _fallback_parse_opd_date(raw)


def load_json_file(path: Path, default_data: Dict[str, Any]) -> Dict[str, Any]:
    if not path.exists():
        return dict(default_data)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else dict(default_data)


def save_json_file(path: Path, data: Dict[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Main Desktop Application
# ---------------------------------------------------------------------------
class UserAbortError(Exception):
    """Raised on the worker thread when the user clicks Emergency Abort."""



SPEED_MODES: Dict[str, float] = {
    "Turbo (2.2x)": 0.45,
    "Ultra (3.5x)": 0.28,
    "Standard (1.0x)": 1.00,
}

SAVE_MODES: Dict[str, str] = {
    "Confirm Every Patient": "manual",
    "Auto-Save Verified KB Only": "auto_kb_only",
    "Full Auto-Save (Hands-Free)": "auto_all",
}


def _play_pro_chime(status_kind: str = "OK") -> None:
    """Subtle Windows audio cue on batch completion, abort, or error (no external deps)."""
    if not sys.platform.startswith("win"):
        return
    try:
        import winsound

        if status_kind == "OK":
            winsound.MessageBeep(winsound.MB_OK)
        elif status_kind in ("ABORTED", "STOPPED", "ERROR"):
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


def show_mini_toast(
    root: tk.Tk,
    message: str,
    kind: str = "OK",
    duration_ms: int = 2400,
) -> None:
    """Lightweight non-focus-stealing toast above the Floating Progress HUD."""
    try:
        toast = tk.Toplevel(root)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        if sys.platform.startswith("win"):
            try:
                toast.wm_attributes("-disabled", True)
            except Exception:
                pass
        bg = COLORS["status_ok_bg"] if kind == "OK" else COLORS["status_warn_bg"]
        fg = COLORS["status_ok_fg"] if kind == "OK" else COLORS["status_warn_fg"]
        toast.configure(bg=COLORS["accent"])
        inner = tk.Frame(toast, bg=bg, padx=12, pady=6)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        tk.Label(
            inner,
            text=message[:58],
            bg=bg,
            fg=fg,
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack()
        toast.update_idletasks()
        tw = max(240, toast.winfo_reqwidth())
        th = toast.winfo_reqheight()
        sw = toast.winfo_screenwidth()
        sh = toast.winfo_screenheight()
        x = max(20, sw - tw - 24)
        y = max(20, sh - 252 - th)
        toast.geometry(f"{tw}x{th}+{x}+{y}")
        toast.after(duration_ms, toast.destroy)
    except Exception:
        pass


class FloatingProgressHUD:
    """Always-on-top, draggable studio-grade floating progress overlay."""

    def __init__(
        self,
        root: tk.Tk,
        title: str,
        total_steps: int,
        on_abort: Callable[[], None],
        theme_key: str = "clinical_teal",
        auto_save_mode: str = "manual",
        on_toggle_pause: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.root = root
        self.total_steps = max(0, total_steps)
        self.current_step = 0
        self.start_ts = time.time()
        self.closed = False
        self._drag_x = 0
        self._drag_y = 0
        self.theme_key = theme_key
        self.auto_save_mode = auto_save_mode
        self.auto_save_armed = auto_save_mode in ("auto_kb_only", "auto_all")
        self.on_toggle_pause = on_toggle_pause
        self._pulse_on = True
        self._compact = False
        self._paused = False

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=COLORS["accent"])

        # Position cleanly at bottom-right above taskbar
        w, h = 420, 170
        try:
            sw = self.win.winfo_screenwidth()
            sh = self.win.winfo_screenheight()
            x = max(20, sw - w - 24)
            y = max(20, sh - h - 72)
            self.win.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            self.win.geometry(f"{w}x{h}+60+60")

        # Inner dark/themed body inside 2px accent border
        body = tk.Frame(self.win, bg=COLORS["card_bg"], padx=14, pady=10)
        body.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Header strip (draggable)
        hdr = tk.Frame(body, bg=COLORS["card_bg"])
        hdr.pack(fill=tk.X)
        hud_tag = (
            "BATCOMPUTER LIVE OPS"
            if theme_key == "red_batman"
            else ("WAYNE-TECH LIVE OPS" if theme_key == "dark_knight" else "e-CosmoHealth Live Progress")
        )
        self.hdr_lbl = tk.Label(
            hdr,
            text=hud_tag,
            bg=COLORS["card_bg"],
            fg=COLORS["accent"],
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        )
        self.hdr_lbl.pack(side=tk.LEFT)
        self.compact_btn = tk.Button(
            hdr,
            text="–",
            command=self.toggle_compact,
            bg=COLORS["bg_main"],
            fg=COLORS["text_secondary"],
            activebackground=COLORS["card_border"],
            activeforeground=COLORS["text_primary"],
            bd=0,
            relief=tk.FLAT,
            padx=6,
            pady=0,
            cursor="hand2",
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.compact_btn.pack(side=tk.RIGHT, padx=(6, 0))

        self.timer_lbl = tk.Label(
            hdr,
            text="00:00",
            bg=COLORS["card_bg"],
            fg=COLORS["text_muted"],
            font=(MONO_FAMILY, 9, "bold"),
            anchor="e",
        )
        self.timer_lbl.pack(side=tk.RIGHT)

        self.autosave_badge = None
        if self.auto_save_armed:
            pill_bg = COLORS["status_err_bg"] if theme_key == "red_batman" else COLORS["status_warn_bg"]
            pill_fg = COLORS["status_err_fg"] if theme_key == "red_batman" else COLORS["status_warn_fg"]
            tag_txt = " ● AUTO-KB " if self.auto_save_mode == "auto_kb_only" else " ● AUTO-SAVE "
            self.autosave_badge = tk.Label(
                hdr,
                text=tag_txt,
                bg=pill_bg,
                fg=pill_fg,
                font=(FONT_FAMILY, 7, "bold"),
                padx=4,
                pady=1,
            )
            self.autosave_badge.pack(side=tk.LEFT, padx=(8, 0))

        for drag_w in (body, hdr, self.hdr_lbl, self.timer_lbl):
            drag_w.bind("<Button-1>", self._start_drag)
            drag_w.bind("<B1-Motion>", self._on_drag)

        # Collapsible detail area (hidden in compact 300x44 mini-bar mode)
        self.detail_frame = tk.Frame(body, bg=COLORS["card_bg"])
        self.detail_frame.pack(fill=tk.BOTH, expand=True)

        # Headline + active action
        self.title_lbl = tk.Label(
            self.detail_frame,
            text=title,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        )
        self.title_lbl.pack(fill=tk.X, pady=(6, 2))

        self.step_lbl = tk.Label(
            self.detail_frame,
            text="Initializing agents... (F10 = Emergency Stop)",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        )
        self.step_lbl.pack(fill=tk.X, pady=(0, 8))

        # Progress bar
        pb_mode = "determinate" if self.total_steps > 1 else "indeterminate"
        self.pbar = ttk.Progressbar(
            self.detail_frame,
            mode=pb_mode,
            maximum=max(1, self.total_steps),
            style="Pro.Horizontal.TProgressbar",
        )
        self.pbar.pack(fill=tk.X, pady=(0, 10))
        if pb_mode == "indeterminate":
            try:
                self.pbar.start(12)
            except Exception:
                pass

        # Footer: mini counters + Pause/Resume + Abort button
        foot = tk.Frame(self.detail_frame, bg=COLORS["card_bg"])
        foot.pack(fill=tk.X)
        self.stats_lbl = tk.Label(
            foot,
            text="Saved: 0   Skipped: 0   Errors: 0",
            bg=COLORS["card_bg"],
            fg=COLORS["text_muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        )
        self.stats_lbl.pack(side=tk.LEFT)

        self.abort_btn = tk.Button(
            foot,
            text="■ ABORT",
            command=on_abort,
            bg="#DC2626",
            fg="#FFFFFF",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            bd=0,
            relief=tk.FLAT,
            padx=10,
            pady=4,
            cursor="hand2",
            font=(FONT_FAMILY, 8, "bold"),
        )
        self.abort_btn.pack(side=tk.RIGHT)

        self.pause_btn = tk.Button(
            foot,
            text="⏸ PAUSE",
            command=self._handle_pause_click,
            bg=COLORS.get("btn_amber_bg", "#D97706"),
            fg="#FFFFFF",
            activebackground=COLORS.get("btn_amber_hover", "#B45309"),
            activeforeground="#FFFFFF",
            bd=0,
            relief=tk.FLAT,
            padx=10,
            pady=4,
            cursor="hand2",
            font=(FONT_FAMILY, 8, "bold"),
        )
        self.pause_btn.pack(side=tk.RIGHT, padx=(0, 6))

        self._tick_timer()

    def _start_drag(self, event: Any) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: Any) -> None:
        try:
            nx = self.win.winfo_x() + (event.x - self._drag_x)
            ny = self.win.winfo_y() + (event.y - self._drag_y)
            self.win.geometry(f"+{nx}+{ny}")
        except Exception:
            pass

    def toggle_compact(self) -> None:
        if self.closed:
            return
        self._compact = not self._compact
        try:
            x, y = self.win.winfo_x(), self.win.winfo_y()
            if self._compact:
                self.detail_frame.pack_forget()
                self.compact_btn.configure(text="+")
                self.win.geometry(f"310x44+{x}+{y}")
            else:
                self.detail_frame.pack(fill=tk.BOTH, expand=True)
                self.compact_btn.configure(text="–")
                self.win.geometry(f"420x170+{x}+{y}")
        except Exception:
            pass

    def _handle_pause_click(self) -> None:
        if self.on_toggle_pause is None:
            return
        self._paused = bool(self.on_toggle_pause())
        try:
            if self._paused:
                self.pause_btn.configure(text="▶ RESUME", bg=COLORS["accent"])
                self.step_lbl.configure(text="PAUSED — Click ▶ RESUME or ■ ABORT")
            else:
                self.pause_btn.configure(text="⏸ PAUSE", bg=COLORS.get("btn_amber_bg", "#D97706"))
                self.step_lbl.configure(text="Resuming automation...")
        except Exception:
            pass

    def _tick_timer(self) -> None:
        if self.closed:
            return
        try:
            elapsed = int(time.time() - self.start_ts)
            mins, secs = divmod(elapsed, 60)
            self.timer_lbl.configure(text=f"{mins:02d}:{secs:02d}")
            if self.auto_save_armed:
                self._pulse_on = not self._pulse_on
                border_col = (
                    COLORS.get("btn_danger_bg", "#DC2626") if self.theme_key == "red_batman" else COLORS.get("btn_amber_bg", "#D97706")
                ) if self._pulse_on else COLORS["card_border"]
                self.win.configure(bg=border_col)
                if self.autosave_badge is not None:
                    dot = "●" if self._pulse_on else "○"
                    label = "AUTO-KB" if self.auto_save_mode == "auto_kb_only" else "AUTO-SAVE"
                    self.autosave_badge.configure(text=f" {dot} {label} ")
            self.win.after(500, self._tick_timer)
        except Exception:
            pass

    def update_status(
        self,
        headline: Optional[str] = None,
        action: Optional[str] = None,
        step: Optional[int] = None,
        saved: Optional[int] = None,
        skipped: Optional[int] = None,
        errors: Optional[int] = None,
    ) -> None:
        if self.closed:
            return
        try:
            if headline is not None:
                self.title_lbl.configure(text=headline[:48])
            if action is not None:
                self.step_lbl.configure(text=action[:56])
            if step is not None and self.total_steps > 1:
                self.current_step = min(self.total_steps, max(0, step))
                self.pbar.configure(value=self.current_step)
            if saved is not None and skipped is not None and errors is not None:
                self.stats_lbl.configure(text=f"Saved: {saved}   Skipped: {skipped}   Errors: {errors}")
        except Exception:
            pass

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.pbar.stop()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass


def show_pro_status_modal(
    root: tk.Tk,
    status_kind: str,
    title: str,
    detail: str,
    saved: int = 0,
    skipped: int = 0,
    errors: int = 0,
    elapsed_sec: float = 0.0,
) -> None:
    """Professional themed modal dialog when automation completes, stops, aborts, or errors."""
    badge_map = {
        "OK": ("✓  COMPLETED", COLORS["status_ok_bg"], COLORS["status_ok_fg"]),
        "STOPPED": ("■  STOPPED BY USER", COLORS["status_warn_bg"], COLORS["status_warn_fg"]),
        "ABORTED": ("■  ABORTED BY USER", COLORS["status_err_bg"], COLORS["status_err_fg"]),
        "ERROR": ("⚠  ERROR", COLORS["status_err_bg"], COLORS["status_err_fg"]),
    }
    badge_text, badge_bg, badge_fg = badge_map.get(status_kind, badge_map["OK"])

    dlg = tk.Toplevel(root)
    dlg.title(title)
    dlg.configure(bg=COLORS["accent"])
    dlg.resizable(False, False)
    dlg.transient(root)
    dlg.attributes("-topmost", True)

    outer = tk.Frame(dlg, bg=COLORS["card_bg"], padx=22, pady=18)
    outer.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    tk.Label(
        outer,
        text=f"  {badge_text}  ",
        bg=badge_bg,
        fg=badge_fg,
        font=(FONT_FAMILY, 9, "bold"),
        padx=8,
        pady=4,
    ).pack(anchor="w")

    tk.Label(
        outer,
        text=title,
        bg=COLORS["card_bg"],
        fg=COLORS["text_primary"],
        font=(FONT_FAMILY, 13, "bold"),
        anchor="w",
    ).pack(fill=tk.X, pady=(10, 4))

    tk.Label(
        outer,
        text=detail,
        bg=COLORS["card_bg"],
        fg=COLORS["text_secondary"],
        font=(FONT_FAMILY, 9),
        justify=tk.LEFT,
        wraplength=400,
        anchor="w",
    ).pack(fill=tk.X, pady=(0, 14))

    # 4 metric tiles
    metrics = tk.Frame(outer, bg=COLORS["card_bg"])
    metrics.pack(fill=tk.X, pady=(0, 16))
    mins, secs = divmod(int(elapsed_sec), 60)
    time_str = f"{mins:02d}:{secs:02d}"
    for idx, (mlbl, mval, mfg) in enumerate((
        ("SAVED", str(saved), COLORS["status_ok_fg"]),
        ("SKIPPED", str(skipped), COLORS["status_warn_fg"]),
        ("ERRORS", str(errors), COLORS["status_err_fg"]),
        ("TIME", time_str, COLORS["text_primary"]),
    )):
        tile = tk.Frame(metrics, bg=COLORS["bg_main"], padx=12, pady=8, highlightbackground=COLORS["card_border"], highlightthickness=1)
        tile.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 6, 0))
        metrics.columnconfigure(idx, weight=1)
        tk.Label(tile, text=mlbl, bg=COLORS["bg_main"], fg=COLORS["text_muted"], font=(FONT_FAMILY, 7, "bold")).pack()
        tk.Label(tile, text=mval, bg=COLORS["bg_main"], fg=mfg, font=(FONT_FAMILY, 12, "bold")).pack()

    btn_bar = tk.Frame(outer, bg=COLORS["card_bg"])
    btn_bar.pack(fill=tk.X)
    ok_btn = tk.Button(
        btn_bar,
        text="OK / Dismiss",
        command=dlg.destroy,
        bg=COLORS["accent"],
        fg=COLORS["accent_fg"],
        activebackground=COLORS["accent_hover"],
        activeforeground=COLORS["accent_fg"],
        bd=0,
        relief=tk.FLAT,
        padx=22,
        pady=8,
        cursor="hand2",
        font=(FONT_FAMILY, 9, "bold"),
    )
    ok_btn.pack(side=tk.RIGHT)

    dlg.bind("<Return>", lambda _e: dlg.destroy())
    dlg.bind("<Escape>", lambda _e: dlg.destroy())

    # Center on screen
    dlg.update_idletasks()
    try:
        dw, dh = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        sx = (dlg.winfo_screenwidth() - dw) // 2
        sy = (dlg.winfo_screenheight() - dh) // 2
        dlg.geometry(f"+{max(20, sx)}+{max(20, sy)}")
    except Exception:
        pass
    try:
        dlg.lift()
        dlg.focus_force()
    except Exception:
        pass


def show_pro_confirm_save_modal(
    root: tk.Tk,
    diagnosis_text: str,
    disease_key: str,
    match_note: str,
    filled_summary: List[str],
    result_box: List[str],
    done_event: threading.Event,
) -> tk.Toplevel:
    """Studio-grade custom themed Confirm Save modal (replaces plain OS messagebox)."""
    dlg = tk.Toplevel(root)
    dlg.title("Confirm Save — e-CosmoHealth Auto Entry")
    dlg.configure(bg=COLORS["accent"])
    dlg.resizable(False, False)
    dlg.transient(root)
    dlg.attributes("-topmost", True)

    def _finish(val: str) -> None:
        result_box[0] = val
        try:
            dlg.destroy()
        except Exception:
            pass
        done_event.set()

    dlg.protocol("WM_DELETE_WINDOW", lambda: _finish("STOP"))

    outer = tk.Frame(dlg, bg=COLORS["card_bg"], padx=22, pady=18)
    outer.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    tk.Label(
        outer,
        text="  CONFIRM PATIENT RECORD  ",
        bg=COLORS["accent_light"],
        fg=COLORS["accent_dark"] if COLORS["accent_dark"] != COLORS["accent_light"] else COLORS["text_primary"],
        font=(FONT_FAMILY, 8, "bold"),
        padx=8,
        pady=3,
    ).pack(anchor="w")

    tk.Label(
        outer,
        text=f"Diagnosis: {diagnosis_text or 'N/A'}",
        bg=COLORS["card_bg"],
        fg=COLORS["text_primary"],
        font=(FONT_FAMILY, 12, "bold"),
        anchor="w",
        wraplength=430,
        justify=tk.LEFT,
    ).pack(fill=tk.X, pady=(10, 2))

    note_str = f"  ({match_note})" if match_note else ""
    tk.Label(
        outer,
        text=f"Matched: {disease_key}{note_str}",
        bg=COLORS["card_bg"],
        fg=COLORS["accent"],
        font=(FONT_FAMILY, 9, "bold"),
        anchor="w",
        wraplength=430,
        justify=tk.LEFT,
    ).pack(fill=tk.X, pady=(0, 10))

    # Filled parameters box
    box = tk.Frame(outer, bg=COLORS["bg_main"], padx=12, pady=10, highlightbackground=COLORS["card_border"], highlightthickness=1)
    box.pack(fill=tk.X, pady=(0, 16))
    tk.Label(
        box,
        text="FILLED PARAMETERS",
        bg=COLORS["bg_main"],
        fg=COLORS["text_muted"],
        font=(FONT_FAMILY, 8, "bold"),
        anchor="w",
    ).pack(fill=tk.X, pady=(0, 4))
    items_text = "\n".join(f"•  {it}" for it in (filled_summary or ["No changes detected"]))
    tk.Label(
        box,
        text=items_text,
        bg=COLORS["bg_main"],
        fg=COLORS["text_primary"],
        font=(FONT_FAMILY, 9),
        justify=tk.LEFT,
        wraplength=410,
        anchor="w",
    ).pack(fill=tk.X)

    # Action buttons
    bar = tk.Frame(outer, bg=COLORS["card_bg"])
    bar.pack(fill=tk.X)

    tk.Button(
        bar,
        text="✓  Save Patient",
        command=lambda: _finish("YES"),
        bg=COLORS["accent"],
        fg=COLORS["accent_fg"],
        activebackground=COLORS["accent_hover"],
        activeforeground=COLORS["accent_fg"],
        bd=0,
        relief=tk.FLAT,
        padx=18,
        pady=9,
        cursor="hand2",
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        bar,
        text="Skip Patient",
        command=lambda: _finish("NO"),
        bg=COLORS["btn_secondary_bg"],
        fg=COLORS["btn_secondary_fg"],
        activebackground=COLORS["btn_secondary_hover"],
        activeforeground=COLORS["btn_secondary_fg"],
        bd=0,
        relief=tk.FLAT,
        padx=16,
        pady=9,
        cursor="hand2",
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        bar,
        text="■  Stop Batch",
        command=lambda: _finish("STOP"),
        bg="#DC2626",
        fg="#FFFFFF",
        activebackground="#B91C1C",
        activeforeground="#FFFFFF",
        bd=0,
        relief=tk.FLAT,
        padx=16,
        pady=9,
        cursor="hand2",
        font=(FONT_FAMILY, 9, "bold"),
    ).pack(side=tk.RIGHT)

    dlg.update_idletasks()
    try:
        dw, dh = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        sx = (dlg.winfo_screenwidth() - dw) // 2
        sy = (dlg.winfo_screenheight() - dh) // 2
        dlg.geometry(f"+{max(20, sx)}+{max(20, sy)}")
    except Exception:
        pass
    try:
        dlg.lift()
        dlg.focus_force()
    except Exception:
        pass
    return dlg


class ECosmoDesktopApp:
    """Windows 11 style clinical desktop GUI for e-CosmoHealth Auto Entry v3.5.0."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1260x800")
        self.root.minsize(1060, 680)
        self.root.configure(bg=COLORS["bg_main"])

        # Load application icon if present next to script/exe
        try:
            if ICON_PATH.exists():
                self.root.iconbitmap(str(ICON_PATH))
        except Exception:
            pass

        # Thread-safe log queue & state
        self.log_queue: "queue.Queue[str]" = queue.Queue()
        self.worker_lock = threading.Lock()
        self.is_busy = False
        self.is_connected = False
        self.abort_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self.abort_btn: Optional[tk.Button] = None

        # Backend objects
        self.config: Dict[str, Any] = {}
        self.automator: Any = None
        self.supervisor: Any = None

        # UI state variables
        self.current_theme = "clinical_teal"
        self.theme_buttons: Dict[str, tk.Button] = {}
        self.log_history: List[str] = []
        self.current_view_name = "dashboard"
        self.nav_buttons: Dict[str, tk.Button] = {}
        self.views: Dict[str, tk.Frame] = {}
        self.casualty_papers: List[Dict[str, Any]] = []
        self.casualty_photo_paths: List[str] = []

        # Dashboard controls
        self.dept_var = tk.StringVar(value="KAUMARABHRITYA")
        self.date_var = tk.StringVar(value="")
        self.batch_count_var = tk.StringVar(value="10")
        self.speed_mode_var = tk.StringVar(value="Turbo (2.2x)")
        self.save_mode_var = tk.StringVar(value="Confirm Every Patient")
        self.start_row_var = tk.StringVar(value="1")
        self.sound_alerts_var = tk.BooleanVar(value=True)
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.active_hud: Optional[FloatingProgressHUD] = None
        self.active_confirm_dlg: Optional[tk.Toplevel] = None
        self._last_task_summary: Dict[str, Any] = {}
        self.autosave_pill: Optional[tk.Label] = None
        self.batch_dry_run_var = tk.BooleanVar(value=False)
        self.auto_setup_var = tk.BooleanVar(value=True)

        # Counters
        self.saved_count = 0
        self.skipped_count = 0
        self.error_count = 0
        self.saved_var = tk.StringVar(value="0")
        self.skipped_var = tk.StringVar(value="0")
        self.error_var = tk.StringVar(value="0")

        # Agent status cards references: key -> (pill_label, action_label)
        self.agent_cards: Dict[str, Tuple[tk.Label, tk.Label]] = {}

        # Gemini setup variables
        self.gemini_key_var = tk.StringVar(value="")
        self.gemini_show_key = False
        self.gemini_model_var = tk.StringVar(value="gemini-2.5-flash")
        self.gemini_fallback_var = tk.BooleanVar(value=True)
        self.gemini_autocache_var = tk.BooleanVar(value=True)

        # Disease editor state
        self.disease_search_var = tk.StringVar(value="")
        self.disease_keys_filtered: List[str] = []
        self.selected_disease_key: Optional[str] = None
        self.disease_key_var = tk.StringVar(value="")
        self.disease_aliases_var = tk.StringVar(value="")
        self.disease_template_var = tk.StringVar(value="")
        self.gen_temp_var = tk.StringVar(value="")
        self.gen_pulse_var = tk.StringVar(value="")
        self.gen_rr_var = tk.StringVar(value="")
        self.sys_cvs_var = tk.StringVar(value="")
        self.sys_cns_var = tk.StringVar(value="")
        self.sys_rs_var = tk.StringVar(value="")
        self.sys_pa_var = tk.StringVar(value="")

        # Templates state
        self.template_dry_run_var = tk.BooleanVar(value=True)
        self.template_count_var = tk.StringVar(value="0 template(s)")

        # Action buttons list for busy-state disabling
        self.action_buttons: List[tk.Button] = []

        # Patch backend log & confirmation bridge BEFORE creating agents
        self._install_backend_bridges()

        # Load config first so saved UI theme & persisted Gemini API key apply immediately on launch
        self._load_config_from_disk()
        if gemini_mod is not None and hasattr(gemini_mod, "load_persisted_secrets"):
            sec = gemini_mod.load_persisted_secrets()
            cfg_settings = self.config.setdefault("settings", {})
            changed = False
            if not (cfg_settings.get("gemini_api_key") or "").strip() and sec.get("gemini_api_key"):
                cfg_settings["gemini_api_key"] = sec["gemini_api_key"]
                changed = True
            if sec.get("gemini_model"):
                cfg_settings["gemini_model"] = sec["gemini_model"]
                changed = True
            if changed:
                try:
                    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                        json.dump(self.config, fh, indent=2, ensure_ascii=False)
                except Exception:
                    pass
        saved_speed = (self.config.get("settings") or {}).get("speed_mode", "Turbo (2.2x)")
        if saved_speed in SPEED_MODES:
            self.speed_mode_var.set(saved_speed)
            if app_mod is not None:
                app_mod.SPEED_SCALE = SPEED_MODES[saved_speed]
        saved_save_key = (self.config.get("settings") or {}).get("save_mode", "manual")
        for sm_label, sm_key in SAVE_MODES.items():
            if sm_key == saved_save_key:
                self.save_mode_var.set(sm_label)
                break
        self.sound_alerts_var.set(bool((self.config.get("settings") or {}).get("sound_alerts", True)))
        try:
            self.root.bind_all("<F10>", lambda _e: self._on_abort())
        except Exception:
            pass
        self._start_global_f10_hotkey_thread()
        saved_theme = (self.config.get("settings") or {}).get("ui_theme", "clinical_teal")
        if saved_theme in THEMES:
            self.current_theme = saved_theme
            COLORS.clear()
            COLORS.update(THEMES[saved_theme])

        # Configure ttk styling for active theme
        self._configure_ttk_styles()

        # Build layout
        self._build_layout()

        # Populate initial data into views
        self._refresh_all_views_from_config()

        # Emit startup log messages
        self._gui_log(f"e-CosmoHealth Auto Entry {APP_VERSION} ready. App directory: {APP_DIR}")
        if BACKEND_IMPORT_ERROR:
            self._gui_log(f"[WARN] {BACKEND_IMPORT_ERROR}")
        else:
            self._gui_log("4-Agent backend loaded (Navigator | Clinical | Prescription/Save | Supervisor).")

        # Start polling log queue every 100ms
        self.root.after(100, self._poll_log_queue)

    # -----------------------------------------------------------------------
    # Styling
    # -----------------------------------------------------------------------
    def _configure_ttk_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass

        style.configure(
            "Clinical.TCombobox",
            fieldbackground=COLORS["input_bg"],
            background=COLORS["btn_secondary_bg"],
            foreground=COLORS["text_primary"],
            bordercolor=COLORS["card_border"],
            lightcolor=COLORS["card_border"],
            darkcolor=COLORS["card_border"],
            padding=5,
            font=(FONT_FAMILY, 10),
        )
        style.configure(
            "Clinical.TSpinbox",
            fieldbackground=COLORS["input_bg"],
            background=COLORS["btn_secondary_bg"],
            foreground=COLORS["text_primary"],
            bordercolor=COLORS["card_border"],
            padding=5,
            font=(FONT_FAMILY, 10),
        )
        style.configure(
            "Pro.Horizontal.TProgressbar",
            troughcolor=COLORS["bg_main"],
            background=COLORS["accent"],
            bordercolor=COLORS["card_border"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            thickness=10,
        )
        style.configure(
            "Casualty.Treeview",
            background=COLORS["input_bg"],
            fieldbackground=COLORS["input_bg"],
            foreground=COLORS["input_fg"],
            rowheight=26,
            borderwidth=0,
            font=(FONT_FAMILY, 9),
        )
        style.configure(
            "Casualty.Treeview.Heading",
            background=COLORS["btn_secondary_bg"],
            foreground=COLORS["text_primary"],
            font=(FONT_FAMILY, 9, "bold"),
            relief="flat",
        )
        style.map(
            "Casualty.Treeview",
            background=[("selected", COLORS["accent"])],
            foreground=[("selected", COLORS["accent_fg"])],
        )

    # -----------------------------------------------------------------------
    # Thread-Safe Backend Bridge (CRITICAL)
    # -----------------------------------------------------------------------
    def _gui_log(self, msg: str) -> None:
        """Unified log handler: writes to automation_log.txt and pushes to GUI queue."""
        if threading.current_thread() is self._worker_thread:
            while not self.pause_event.is_set():
                if self.abort_event.is_set():
                    raise UserAbortError("Automation aborted by user.")
                time.sleep(0.15)
            if self.abort_event.is_set():
                raise UserAbortError("Automation aborted by user.")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {msg}"
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        self.log_history.append(line)
        if len(self.log_history) > 400:
            self.log_history = self.log_history[-400:]
        self.log_queue.put(line)
        if (
            self.abort_event.is_set()
            and self._worker_thread is not None
            and threading.current_thread() is self._worker_thread
        ):
            raise UserAbortError("Automation aborted by user.")

    def _thread_safe_ask_save_confirmation(
        self,
        diagnosis_text: str,
        disease_key: str,
        match_note: str = "",
        filled_summary: Optional[List[str]] = None,
    ) -> str:
        """
        Replacement for ecosmo_auto_entry.ask_save_confirmation.
        Marshals messagebox.askyesnocancel onto the main Tk thread via
        root.after(0, ...) and blocks the worker thread on a threading.Event.
        NEVER instantiates a second tk.Tk().
        """
        if self.abort_event.is_set():
            return "STOP"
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

        result_box: List[str] = ["STOP"]
        done_event = threading.Event()

        def _prompt_on_main_thread() -> None:
            try:
                self.active_confirm_dlg = show_pro_confirm_save_modal(
                    self.root,
                    diagnosis_text=diagnosis_text,
                    disease_key=disease_key,
                    match_note=match_note,
                    filled_summary=list(filled_summary or []),
                    result_box=result_box,
                    done_event=done_event,
                )
            except Exception as exc:
                self._gui_log(f"[ERROR] Confirmation dialog error: {exc}")
                result_box[0] = "STOP"
                done_event.set()

        if threading.current_thread() is threading.main_thread():
            _prompt_on_main_thread()
        else:
            self.root.after(0, _prompt_on_main_thread)
            done_event.wait()

        return result_box[0]

    def _install_backend_bridges(self) -> None:
        if app_mod is None:
            return
        app_mod.BASE_DIR = APP_DIR
        app_mod.SCRIPT_DIR = APP_DIR
        app_mod.CONFIG_PATH = CONFIG_PATH
        app_mod.TEMPLATES_PATH = TEMPLATES_PATH
        app_mod.LOG_PATH = LOG_PATH
        app_mod.log = self._gui_log
        app_mod.ask_save_confirmation = self._thread_safe_ask_save_confirmation

    # -----------------------------------------------------------------------
    # Config Loading & Saving
    # -----------------------------------------------------------------------
    def _load_config_from_disk(self) -> None:
        default_cfg: Dict[str, Any] = {
            "settings": {
                "gemini_api_key": "",
                "gemini_model": "gemini-2.5-flash",
                "gemini_fallback_enabled": True,
                "gemini_auto_cache_approved": True,
            },
            "defaults": {
                "general_exam": {"BP": "", "Temp": "98", "Pulse": "85", "RR": "20", "SPO2": ""},
                "systemic_exam": {
                    "CVS": "S1S2 CLEAR",
                    "CNS": "CONSCIOUS AND ORIENTED",
                    "RS": "AEBE CLEAR",
                    "PA": "SOFT ABD",
                },
                "advice": "",
            },
            "diseases": {},
            "departments": {},
        }
        try:
            if app_mod is not None and CONFIG_PATH.exists():
                self.config = app_mod.load_config()
            else:
                self.config = load_json_file(CONFIG_PATH, default_cfg)
        except Exception as exc:
            self.config = default_cfg
            self._gui_log(f"[ERROR] Failed to load disease_data.json: {exc}")

    def _rebuild_backend_agents_preserving_connection(self) -> None:
        if app_mod is None:
            return
        self._install_backend_bridges()
        prev_app = getattr(self.automator, "app", None)
        prev_main = getattr(self.automator, "main_win", None)
        self.automator = app_mod.CosmoAutomator(self.config)
        if self.is_connected and prev_app is not None and prev_main is not None:
            self.automator.app = prev_app
            self.automator.main_win = prev_main
        self.supervisor = app_mod.SupervisorAgent(self.automator)

    # -----------------------------------------------------------------------
    # Layout Construction
    # -----------------------------------------------------------------------
    def _build_layout(self) -> None:
        # Left Sidebar
        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar_bg"], width=236)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        self.root.configure(bg=COLORS["bg_main"])
        theme_meta = THEME_UI_META.get(self.current_theme, THEME_UI_META["clinical_teal"])

        # Brand Header (with Vector Bat-Emblem in Batman themes)
        brand_frame = tk.Frame(self.sidebar, bg=COLORS["sidebar_bg"], padx=18, pady=18)
        brand_frame.pack(fill=tk.X)

        emblem_fill = theme_meta.get("emblem_fill")
        if emblem_fill:
            emblem_canvas = tk.Canvas(
                brand_frame,
                width=144,
                height=52,
                bg=COLORS["sidebar_bg"],
                highlightthickness=0,
                bd=0,
            )
            emblem_canvas.pack(anchor="w", pady=(0, 6))
            draw_bat_emblem(
                emblem_canvas,
                width=144,
                height=52,
                fill=emblem_fill,
                outline=theme_meta.get("emblem_outline", ""),
            )

        tk.Label(
            brand_frame,
            text="e-CosmoHealth",
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_text_active"] if self.current_theme != "dark_knight" else "#FFFFFF",
            font=(FONT_FAMILY, 15, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            brand_frame,
            text=theme_meta["sidebar_badge"],
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_badge_fg"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 0))

        # Subtle divider
        tk.Frame(self.sidebar, bg=COLORS["sidebar_hover"], height=1).pack(fill=tk.X, padx=16, pady=(0, 12))

        # Navigation items
        nav_items: List[Tuple[str, str]] = [
            ("dashboard", "  OPD Automation"),
            ("casualty", "  Casualty Papers"),
            ("gemini", "  Gemini AI Setup"),
            ("diseases", "  Disease & Clinical Data"),
            ("templates", "  Prescription Templates"),
        ]

        nav_container = tk.Frame(self.sidebar, bg=COLORS["sidebar_bg"], padx=10)
        nav_container.pack(fill=tk.X)

        for key, label in nav_items:
            btn = tk.Button(
                nav_container,
                text=label,
                anchor="w",
                padx=14,
                pady=11,
                bd=0,
                relief=tk.FLAT,
                cursor="hand2",
                font=(FONT_FAMILY, 10, "bold"),
                bg=COLORS["sidebar_bg"],
                fg=COLORS["sidebar_text"],
                activebackground=COLORS["sidebar_hover"],
                activeforeground="#FFFFFF",
                command=lambda k=key: self._switch_view(k),
            )
            btn.pack(fill=tk.X, pady=3)
            self.nav_buttons[key] = btn

        # Footer + Theme Switcher in sidebar
        footer = tk.Frame(self.sidebar, bg=COLORS["sidebar_bg"], padx=14, pady=14)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        tk.Frame(footer, bg=COLORS["sidebar_hover"], height=1).pack(fill=tk.X, pady=(0, 10))

        tk.Label(
            footer,
            text="THEME MODE",
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        self.theme_buttons = {}
        for tkey, tlabel in (
            ("clinical_teal", "Clinical Teal"),
            ("red_batman", "Red Batman"),
            ("dark_knight", "Dark Knight"),
        ):
            is_sel = (tkey == self.current_theme)
            t_bg = COLORS["sidebar_active"] if is_sel else COLORS["sidebar_hover"]
            t_fg = COLORS["sidebar_text_active"] if is_sel else COLORS["sidebar_text"]
            tbtn = tk.Button(
                footer,
                text=f"●  {tlabel}" if is_sel else f"○  {tlabel}",
                anchor="w",
                padx=10,
                pady=5,
                bd=0,
                relief=tk.FLAT,
                cursor="hand2",
                font=(FONT_FAMILY, 9, "bold" if is_sel else "normal"),
                bg=t_bg,
                fg=t_fg,
                activebackground=COLORS["sidebar_active"],
                activeforeground=COLORS["sidebar_text_active"],
                command=lambda k=tkey: self._switch_theme(k),
            )
            tbtn.pack(fill=tk.X, pady=2)
            self.theme_buttons[tkey] = tbtn

        tk.Frame(footer, bg=COLORS["sidebar_hover"], height=1).pack(fill=tk.X, pady=(10, 8))
        tk.Label(
            footer,
            text=theme_meta["footer_title"],
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            footer,
            text="Failsafe: Mouse to top-left corner",
            bg=COLORS["sidebar_bg"],
            fg=COLORS["sidebar_muted"],
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 0))

        # Main content host
        self.content_host = tk.Frame(self.root, bg=COLORS["bg_main"])
        self.content_host.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        # Build 5 views
        self.views["dashboard"] = self._build_dashboard_view(self.content_host)
        self.views["casualty"] = self._build_casualty_view(self.content_host)
        self.views["gemini"] = self._build_gemini_view(self.content_host)
        self.views["diseases"] = self._build_diseases_view(self.content_host)
        self.views["templates"] = self._build_templates_view(self.content_host)

        self._switch_view("dashboard")

    def _switch_view(self, view_name: str) -> None:
        self.current_view_name = view_name
        for key, frame in self.views.items():
            if key == view_name:
                frame.pack(fill=tk.BOTH, expand=True)
            else:
                frame.pack_forget()
        for key, btn in self.nav_buttons.items():
            if key == view_name:
                btn.configure(
                    bg=COLORS["sidebar_active"],
                    fg=COLORS["sidebar_text_active"],
                    activebackground=COLORS["accent_hover"],
                )
            else:
                btn.configure(
                    bg=COLORS["sidebar_bg"],
                    fg=COLORS["sidebar_text"],
                    activebackground=COLORS["sidebar_hover"],
                )


    def _switch_theme(self, theme_key: str) -> None:
        """Switch UI theme live (Clinical Teal | Red Batman | Dark Knight) and persist."""
        if theme_key not in THEMES or theme_key == self.current_theme:
            return
        if self.is_busy:
            messagebox.showinfo(
                "Task Running",
                "Finish or Abort the active automation task before switching themes.",
                parent=self.root,
            )
            return

        self.current_theme = theme_key
        COLORS.clear()
        COLORS.update(THEMES[theme_key])

        # Persist choice to disease_data.json without disturbing any clinical data
        try:
            self.config.setdefault("settings", {})["ui_theme"] = theme_key
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.config, fh, indent=2, ensure_ascii=False)
        except Exception:
            pass

        active_view = self.current_view_name
        was_connected = self.is_connected

        # Rebuild layout cleanly so every widget adopts the new palette
        self.action_buttons = []
        self.nav_buttons = {}
        self.views = {}
        self.agent_cards = {}
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass

        self._configure_ttk_styles()
        self._build_layout()
        self._refresh_all_views_from_config()
        self._switch_view(active_view)

        if was_connected:
            self._update_connection_pill("CONNECTED", "e-CosmoHealth")
        else:
            self._update_connection_pill("DISCONNECTED")

        # Restore recent console lines
        for hist_line in self.log_history[-150:]:
            self._append_console_line(hist_line)

        label = THEME_UI_META[theme_key]["label"]
        self._gui_log(f"[Theme] Switched interface theme to {label}.")

    def _make_card(self, parent: tk.Widget, padx: int = 16, pady: int = 14) -> tk.Frame:
        outer = tk.Frame(
            parent,
            bg=COLORS["card_bg"],
            highlightbackground=COLORS["card_border"],
            highlightthickness=1,
            bd=0,
        )
        inner = tk.Frame(outer, bg=COLORS["card_bg"], padx=padx, pady=pady)
        inner.pack(fill=tk.BOTH, expand=True)
        return outer

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        bg: str = COLORS["accent"],
        fg: str = "#FFFFFF",
        hover_bg: Optional[str] = None,
        font_size: int = 10,
        padx: int = 16,
        pady: int = 8,
        register_action: bool = False,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg or bg,
            activeforeground=fg,
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            font=(FONT_FAMILY, font_size, "bold"),
            padx=padx,
            pady=pady,
        )
        if register_action:
            self.action_buttons.append(btn)
        return btn

    # -----------------------------------------------------------------------
    # View 1: Dashboard / OPD Automation
    # -----------------------------------------------------------------------
    def _build_dashboard_view(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=COLORS["bg_main"], padx=22, pady=18)

        # Header Row: Title + Connection Status Pill + Connect Button
        header = tk.Frame(page, bg=COLORS["bg_main"])
        header.pack(fill=tk.X, pady=(0, 12))

        title_col = tk.Frame(header, bg=COLORS["bg_main"])
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            title_col,
            text="OPD Automation Dashboard",
            bg=COLORS["bg_main"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 16, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Connect to e-CosmoHealth, choose department & date, and supervise all 4 clinical agents live.",
            bg=COLORS["bg_main"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        conn_col = tk.Frame(header, bg=COLORS["bg_main"])
        conn_col.pack(side=tk.RIGHT)

        self.autosave_pill = tk.Label(
            conn_col,
            text="  MANUAL REVIEW  ",
            bg=COLORS["status_idle_bg"],
            fg=COLORS["status_idle_fg"],
            font=(FONT_FAMILY, 8, "bold"),
            padx=8,
            pady=6,
        )
        self.autosave_pill.pack(side=tk.LEFT, padx=(0, 8))

        self.conn_pill = tk.Label(
            conn_col,
            text="  DISCONNECTED  ",
            bg=COLORS["status_err_bg"],
            fg=COLORS["status_err_fg"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=6,
        )
        self.conn_pill.pack(side=tk.LEFT, padx=(0, 10))
        self._refresh_autosave_pill()

        self.btn_connect = self._make_button(
            conn_col,
            "Connect to e-CosmoHealth",
            self._on_connect_clicked,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            padx=16,
            pady=8,
            register_action=True,
        )
        self.btn_connect.pack(side=tk.LEFT)

        # Controls & Action Card
        ctrl_card = self._make_card(page, padx=16, pady=12)
        ctrl_card.pack(fill=tk.X, pady=(0, 12))
        ctrl_body = ctrl_card.winfo_children()[0]

        # Row 1: Department, OPD Date, Batch Count, Checkboxes
        inputs_row = tk.Frame(ctrl_body, bg=COLORS["card_bg"])
        inputs_row.pack(fill=tk.X, pady=(0, 12))

        # Department
        dept_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        dept_box.pack(side=tk.LEFT, padx=(0, 18))
        tk.Label(
            dept_box,
            text="Department",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.dept_combo = ttk.Combobox(
            dept_box,
            textvariable=self.dept_var,
            values=DEFAULT_DEPARTMENTS,
            state="readonly",
            width=22,
            style="Clinical.TCombobox",
        )
        self.dept_combo.pack(anchor="w")

        # OPD Date
        date_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        date_box.pack(side=tk.LEFT, padx=(0, 18))
        tk.Label(
            date_box,
            text="OPD Date (DD/MM/YYYY or blank = current)",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.date_entry = tk.Entry(
            date_box,
            textvariable=self.date_var,
            width=22,
            font=(FONT_FAMILY, 10),
            bg=COLORS["input_bg"],
            fg=COLORS["input_fg"],
            insertbackground=COLORS["input_fg"],
            relief=tk.SOLID,
            bd=1,
        )
        self.date_entry.pack(anchor="w", ipady=4)

        # Batch Count
        cnt_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        cnt_box.pack(side=tk.LEFT, padx=(0, 18))
        tk.Label(
            cnt_box,
            text="Batch Count (1–200)",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.batch_spin = ttk.Spinbox(
            cnt_box,
            from_=1,
            to=200,
            textvariable=self.batch_count_var,
            width=8,
            style="Clinical.TSpinbox",
        )
        self.batch_spin.pack(anchor="w")

        # Speed Mode
        spd_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        spd_box.pack(side=tk.LEFT, padx=(0, 18))
        tk.Label(
            spd_box,
            text="Speed Mode",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.speed_combo = ttk.Combobox(
            spd_box,
            textvariable=self.speed_mode_var,
            values=list(SPEED_MODES.keys()),
            state="readonly",
            width=16,
            style="Clinical.TCombobox",
        )
        self.speed_combo.pack(anchor="w")
        self.speed_combo.bind("<<ComboboxSelected>>", self._on_speed_mode_changed)

        # Start Sr.No (Resume from Row N)
        sr_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        sr_box.pack(side=tk.LEFT, padx=(0, 16))
        tk.Label(
            sr_box,
            text="Start Sr.No",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.start_row_spin = ttk.Spinbox(
            sr_box,
            from_=1,
            to=500,
            textvariable=self.start_row_var,
            width=6,
            style="Clinical.TSpinbox",
        )
        self.start_row_spin.pack(anchor="w")

        # Save Mode (3-Mode Hands-Free Auto-Save)
        sav_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        sav_box.pack(side=tk.LEFT, padx=(0, 14))
        tk.Label(
            sav_box,
            text="Save Mode",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.save_mode_combo = ttk.Combobox(
            sav_box,
            textvariable=self.save_mode_var,
            values=list(SAVE_MODES.keys()),
            state="readonly",
            width=24,
            style="Clinical.TCombobox",
        )
        self.save_mode_combo.pack(anchor="w")
        self.save_mode_combo.bind("<<ComboboxSelected>>", self._on_save_mode_changed)

        # Batch options
        opts_box = tk.Frame(inputs_row, bg=COLORS["card_bg"])
        opts_box.pack(side=tk.LEFT, padx=(6, 0), pady=(16, 0))
        tk.Checkbutton(
            opts_box,
            text="Auto-Open OPD Mgmt (Alt+D)",
            variable=self.auto_setup_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            activebackground=COLORS["card_bg"],
            font=(FONT_FAMILY, 9),
        ).pack(side=tk.LEFT, padx=(0, 12))
        tk.Checkbutton(
            opts_box,
            text="Batch Dry-Run Only",
            variable=self.batch_dry_run_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            activebackground=COLORS["card_bg"],
            font=(FONT_FAMILY, 9),
        ).pack(side=tk.LEFT)

        # Row 2: Action Buttons
        btn_row = tk.Frame(ctrl_body, bg=COLORS["card_bg"])
        btn_row.pack(fill=tk.X)

        self._make_button(
            btn_row,
            "Run Single Patient (Open)",
            self._on_run_single,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            padx=16,
            pady=9,
            register_action=True,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self._make_button(
            btn_row,
            "Dry-Run Audit",
            self._on_run_dry_single,
            bg=COLORS["btn_dry_bg"],
            hover_bg=COLORS["btn_dry_hover"],
            padx=16,
            pady=9,
            register_action=True,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self._make_button(
            btn_row,
            "Start Batch Automation",
            self._on_run_batch,
            bg=COLORS["btn_batch_bg"],
            hover_bg=COLORS["btn_batch_hover"],
            padx=18,
            pady=9,
            register_action=True,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self._make_button(
            btn_row,
            "Reload Config",
            self._on_reload_config,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            padx=14,
            pady=9,
            register_action=True,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.abort_btn = self._make_button(
            btn_row,
            "■ ABORT / STOP",
            self._on_abort,
            bg="#DC2626",
            fg="#FFFFFF",
            hover_bg="#B91C1C",
            padx=16,
            pady=9,
            register_action=False,
        )
        self.abort_btn.configure(state=tk.DISABLED)
        self.abort_btn.pack(side=tk.LEFT)

        # Live Batch Counters on right of action row
        counters_frame = tk.Frame(btn_row, bg=COLORS["card_bg"])
        counters_frame.pack(side=tk.RIGHT)
        self._build_counter_chip(counters_frame, "Saved", self.saved_var, COLORS["status_ok_bg"], COLORS["status_ok_fg"])
        self._build_counter_chip(counters_frame, "Skipped", self.skipped_var, COLORS["status_warn_bg"], COLORS["status_warn_fg"])
        self._build_counter_chip(counters_frame, "Errors", self.error_var, COLORS["status_err_bg"], COLORS["status_err_fg"])

        # Live 4-Agent Status Cards
        agents_row = tk.Frame(page, bg=COLORS["bg_main"])
        agents_row.pack(fill=tk.X, pady=(0, 12))
        for col_idx in range(4):
            agents_row.columnconfigure(col_idx, weight=1, uniform="agent_col")

        subs = THEME_UI_META.get(self.current_theme, THEME_UI_META["clinical_teal"])["agent_subtitles"]
        agent_defs: List[Tuple[str, str, str]] = [
            ("navigator", "Agent 1: Navigator", subs["navigator"]),
            ("clinical", "Agent 2: Clinical", subs["clinical"]),
            ("prescriber", "Agent 3: Prescription/Save", subs["prescriber"]),
            ("supervisor", "Agent 4: Supervisor", subs["supervisor"]),
        ]
        for col_idx, (akey, title, default_desc) in enumerate(agent_defs):
            card = self._make_card(agents_row, padx=12, pady=10)
            pad_r = 0 if col_idx == 3 else 10
            card.grid(row=0, column=col_idx, sticky="nsew", padx=(0, pad_r))
            inner = card.winfo_children()[0]

            top_line = tk.Frame(inner, bg=COLORS["card_bg"])
            top_line.pack(fill=tk.X)
            tk.Label(
                top_line,
                text=title,
                bg=COLORS["card_bg"],
                fg=COLORS["text_primary"],
                font=(FONT_FAMILY, 9, "bold"),
                anchor="w",
            ).pack(side=tk.LEFT)
            pill = tk.Label(
                top_line,
                text="IDLE",
                bg=COLORS["status_idle_bg"],
                fg=COLORS["status_idle_fg"],
                font=(FONT_FAMILY, 8, "bold"),
                padx=7,
                pady=2,
            )
            pill.pack(side=tk.RIGHT)

            action_lbl = tk.Label(
                inner,
                text=default_desc,
                bg=COLORS["card_bg"],
                fg=COLORS["text_muted"],
                font=(FONT_FAMILY, 8),
                anchor="w",
                justify=tk.LEFT,
                wraplength=215,
            )
            action_lbl.pack(fill=tk.X, pady=(6, 0))
            self.agent_cards[akey] = (pill, action_lbl)

        # Live Log Console Card
        console_card = self._make_card(page, padx=14, pady=12)
        console_card.pack(fill=tk.BOTH, expand=True)
        console_inner = console_card.winfo_children()[0]

        console_hdr = tk.Frame(console_inner, bg=COLORS["card_bg"])
        console_hdr.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            console_hdr,
            text="Live Automation Log Console",
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(side=tk.LEFT)

        self._make_button(
            console_hdr,
            "Copy Log",
            self._on_copy_log,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            font_size=8,
            padx=10,
            pady=4,
        ).pack(side=tk.RIGHT)

        self._make_button(
            console_hdr,
            "Clear",
            self._on_clear_log,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            font_size=8,
            padx=10,
            pady=4,
        ).pack(side=tk.RIGHT, padx=(0, 8))

        log_wrap = tk.Frame(console_inner, bg=COLORS["console_bg"])
        log_wrap.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(
            log_wrap,
            bg=COLORS["console_bg"],
            fg=COLORS["console_fg"],
            insertbackground="#FFFFFF",
            font=(MONO_FAMILY, 9),
            relief=tk.FLAT,
            wrap=tk.WORD,
            state=tk.DISABLED,
            padx=10,
            pady=8,
        )
        log_scroll = ttk.Scrollbar(log_wrap, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.log_text.tag_configure("err", foreground=COLORS["console_err"])
        self.log_text.tag_configure("warn", foreground=COLORS["console_warn"])
        self.log_text.tag_configure("ok", foreground=COLORS["console_ok"])
        self.log_text.tag_configure("agent", foreground=COLORS["console_agent"])
        self.log_text.tag_configure("muted", foreground=COLORS["console_muted"])

        return page

    def _build_counter_chip(
        self,
        parent: tk.Widget,
        label: str,
        var: tk.StringVar,
        bg: str,
        fg: str,
    ) -> None:
        chip = tk.Frame(parent, bg=bg, padx=10, pady=5)
        chip.pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(chip, text=f"{label}: ", bg=bg, fg=fg, font=(FONT_FAMILY, 9)).pack(side=tk.LEFT)
        tk.Label(chip, textvariable=var, bg=bg, fg=fg, font=(FONT_FAMILY, 10, "bold")).pack(side=tk.LEFT)

    # -----------------------------------------------------------------------
    # View 2: Gemini AI Setup
    # -----------------------------------------------------------------------
    # -----------------------------------------------------------------------
    # VIEW 1B: CASUALTY WRITTEN OPD PAPERS (v3.5.0 — 3-Theme Safe)
    # -----------------------------------------------------------------------
    def _build_casualty_view(self, parent: tk.Widget) -> tk.Frame:
        view = tk.Frame(parent, bg=COLORS["bg_main"])

        # Top Header
        hdr = tk.Frame(view, bg=COLORS["bg_main"], padx=22, pady=14)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="Casualty Written OPD Papers",
            bg=COLORS["bg_main"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 16, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            hdr,
            text="Paste written Casualty OPD paper text or import paper photo(s), parse into the patient queue, and match automatically by Patient Name.",
            bg=COLORS["bg_main"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 0))

        body = tk.Frame(view, bg=COLORS["bg_main"], padx=22)
        body.pack(fill=tk.BOTH, expand=True, pady=(0, 14))

        # Card 1: Paper Input (Paste Text or Import Photos)
        input_card = self._make_card(body, padx=14, pady=12)
        input_card.pack(fill=tk.X, pady=(0, 12))
        input_inner = input_card.winfo_children()[0]

        tk.Label(
            input_inner,
            text="1. Paste Written OPD Paper Text (1 or Multiple Patients) or Import Photo(s)",
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        txt_wrap = tk.Frame(input_inner, bg=COLORS["card_bg"])
        txt_wrap.pack(fill=tk.X)
        self.casualty_text = tk.Text(
            txt_wrap,
            height=6,
            bg=COLORS["input_bg"],
            fg=COLORS["input_fg"],
            insertbackground=COLORS["input_fg"],
            relief=tk.SOLID,
            bd=1,
            font=(FONT_FAMILY, 9),
            wrap=tk.WORD,
        )
        txt_scroll = ttk.Scrollbar(txt_wrap, orient=tk.VERTICAL, command=self.casualty_text.yview)
        self.casualty_text.configure(yscrollcommand=txt_scroll.set)
        self.casualty_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        txt_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        in_btn_row = tk.Frame(input_inner, bg=COLORS["card_bg"])
        in_btn_row.pack(fill=tk.X, pady=(10, 0))

        self._make_button(
            in_btn_row,
            "Import Paper Photo(s)",
            self._on_casualty_import_photos,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS.get("btn_secondary_hover", COLORS["card_border"]),
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self._make_button(
            in_btn_row,
            "Parse Papers (AI / Text)",
            self._on_casualty_parse_papers,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            font_size=9,
            padx=14,
            pady=6,
        ).pack(side=tk.LEFT, padx=(0, 12))

        self.casualty_photo_label_var = tk.StringVar(
            value=f"{len(self.casualty_photo_paths)} photo(s) queued" if self.casualty_photo_paths else "No photos selected"
        )
        tk.Label(
            in_btn_row,
            textvariable=self.casualty_photo_label_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_muted"],
            font=(FONT_FAMILY, 9),
        ).pack(side=tk.LEFT)

        # Card 2: Parsed Patient Queue Table
        queue_card = self._make_card(body, padx=14, pady=12)
        queue_card.pack(fill=tk.BOTH, expand=True)
        queue_inner = queue_card.winfo_children()[0]

        q_hdr = tk.Frame(queue_inner, bg=COLORS["card_bg"])
        q_hdr.pack(fill=tk.X, pady=(0, 6))
        self.casualty_queue_title_var = tk.StringVar(value=f"2. Parsed Casualty Patient Queue ({len(self.casualty_papers)} loaded)")
        tk.Label(
            q_hdr,
            textvariable=self.casualty_queue_title_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)

        tree_wrap = tk.Frame(queue_inner, bg=COLORS["card_bg"])
        tree_wrap.pack(fill=tk.BOTH, expand=True)

        cols = ("name", "diagnosis", "meds", "status")
        self.casualty_tree = ttk.Treeview(
            tree_wrap,
            columns=cols,
            show="headings",
            selectmode="browse",
            style="Casualty.Treeview",
            height=8,
        )
        self.casualty_tree.heading("name", text="Patient Name")
        self.casualty_tree.heading("diagnosis", text="Diagnosis")
        self.casualty_tree.heading("meds", text="Meds")
        self.casualty_tree.heading("status", text="Match Status")
        self.casualty_tree.column("name", width=210, anchor="w")
        self.casualty_tree.column("diagnosis", width=210, anchor="w")
        self.casualty_tree.column("meds", width=90, anchor="center")
        self.casualty_tree.column("status", width=150, anchor="center")

        tree_scroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.casualty_tree.yview)
        self.casualty_tree.configure(yscrollcommand=tree_scroll.set)
        self.casualty_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Action Bar
        act_row = tk.Frame(queue_inner, bg=COLORS["card_bg"])
        act_row.pack(fill=tk.X, pady=(10, 0))

        self._make_button(
            act_row,
            "Edit Selected",
            self._on_casualty_edit_selected,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS.get("btn_secondary_hover", COLORS["card_border"]),
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self._make_button(
            act_row,
            "Remove Selected",
            self._on_casualty_remove_selected,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS.get("btn_secondary_hover", COLORS["card_border"]),
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self._make_button(
            act_row,
            "Clear All",
            self._on_casualty_clear_all,
            bg=COLORS["btn_danger_bg"],
            fg="#FFFFFF",
            hover_bg=COLORS.get("btn_danger_hover", COLORS["btn_danger_bg"]),
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self._make_button(
            act_row,
            "Run Casualty Batch",
            self._on_casualty_run_batch,
            bg=COLORS["btn_batch_bg"],
            fg="#FFFFFF",
            hover_bg=COLORS["btn_batch_hover"],
            font_size=10,
            padx=16,
            pady=7,
        ).pack(side=tk.RIGHT)

        self._refresh_casualty_tree()
        return view

    def _refresh_casualty_tree(self) -> None:
        if not hasattr(self, "casualty_tree") or self.casualty_tree is None:
            return
        try:
            for item_id in self.casualty_tree.get_children():
                self.casualty_tree.delete(item_id)
            for idx, rec in enumerate(self.casualty_papers):
                name = str(rec.get("patient_name") or "")
                diag = str(rec.get("provisional_diagnosis") or "")
                meds_count = len(rec.get("medicines") or [])
                status = str(rec.get("match_status") or "PENDING")
                self.casualty_tree.insert("", tk.END, iid=str(idx), values=(name, diag, f"{meds_count} med(s)", status))
            if hasattr(self, "casualty_queue_title_var"):
                self.casualty_queue_title_var.set(f"2. Parsed Casualty Patient Queue ({len(self.casualty_papers)} loaded)")
        except Exception:
            pass

    def _on_casualty_import_photos(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select Written Casualty OPD Paper Photo(s)",
            filetypes=[("Image Files", "*.jpg *.jpeg *.png"), ("All Files", "*.*")],
            parent=self.root,
        )
        if not paths:
            return
        self.casualty_photo_paths = list(paths)
        if hasattr(self, "casualty_photo_label_var"):
            self.casualty_photo_label_var.set(f"{len(self.casualty_photo_paths)} photo(s) selected")
        self._gui_log(f"[Casualty] Selected {len(self.casualty_photo_paths)} OPD paper photo(s). Click 'Parse Papers (AI / Text)'.")

    def _on_casualty_parse_papers(self) -> None:
        raw_text = ""
        if hasattr(self, "casualty_text") and self.casualty_text is not None:
            raw_text = self.casualty_text.get("1.0", tk.END).strip()
        photo_paths = list(self.casualty_photo_paths)

        if not raw_text and not photo_paths:
            messagebox.showinfo(
                "Nothing to Parse",
                "Paste written OPD paper text or click 'Import Paper Photo(s)' first.",
                parent=self.root,
            )
            return

        settings = dict(self.config.get("settings", {}))

        def _task() -> None:
            import casualty_paper_agent

            parsed_new: List[Dict[str, Any]] = []
            notes: List[str] = []

            if raw_text:
                recs, note = casualty_paper_agent.parse_opd_paper_text(raw_text, settings=settings, use_ai=True)
                parsed_new.extend(recs)
                notes.append(note)
                self._gui_log(f"[Casualty] Text parse: {note}")

            for ppath in photo_paths:
                recs, note = casualty_paper_agent.parse_opd_paper_image(ppath, settings=settings)
                parsed_new.extend(recs)
                notes.append(note)
                self._gui_log(f"[Casualty] Photo parse: {note}")

            def _apply_parsed() -> None:
                if parsed_new:
                    self.casualty_papers.extend(parsed_new)
                    self.casualty_photo_paths = []
                    if hasattr(self, "casualty_photo_label_var"):
                        self.casualty_photo_label_var.set("No photos selected")
                    self._refresh_casualty_tree()
                    show_mini_toast(self.root, f"Added {len(parsed_new)} Casualty paper(s)", kind="OK")
                else:
                    messagebox.showwarning(
                        "No Patients Parsed",
                        "Could not extract any patient records.\n\n" + "\n".join(notes),
                        parent=self.root,
                    )

            self.root.after(0, _apply_parsed)

        self._run_in_worker("casualty-parse", _task)

    def _on_casualty_edit_selected(self) -> None:
        sel = self.casualty_tree.selection() if hasattr(self, "casualty_tree") else ()
        if not sel:
            messagebox.showinfo("Select Patient", "Please select a patient row in the Casualty queue first.", parent=self.root)
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self.casualty_papers):
            return
        rec = self.casualty_papers[idx]

        dlg = tk.Toplevel(self.root)
        dlg.title("Edit Casualty Paper Entry")
        dlg.configure(bg=COLORS["card_bg"])
        dlg.geometry("460x360")
        dlg.transient(self.root)
        dlg.grab_set()

        name_var = tk.StringVar(value=str(rec.get("patient_name") or ""))
        diag_var = tk.StringVar(value=str(rec.get("provisional_diagnosis") or ""))
        adv_var = tk.StringVar(value=str(rec.get("advice") or ""))

        frm = tk.Frame(dlg, bg=COLORS["card_bg"], padx=16, pady=14)
        frm.pack(fill=tk.BOTH, expand=True)

        tk.Label(frm, text="Patient Name", bg=COLORS["card_bg"], fg=COLORS["text_primary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        tk.Entry(frm, textvariable=name_var, bg=COLORS["input_bg"], fg=COLORS["input_fg"], insertbackground=COLORS["input_fg"]).pack(fill=tk.X, pady=(2, 8))

        tk.Label(frm, text="Provisional Diagnosis", bg=COLORS["card_bg"], fg=COLORS["text_primary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        tk.Entry(frm, textvariable=diag_var, bg=COLORS["input_bg"], fg=COLORS["input_fg"], insertbackground=COLORS["input_fg"]).pack(fill=tk.X, pady=(2, 8))

        tk.Label(frm, text="Chief Complaints", bg=COLORS["card_bg"], fg=COLORS["text_primary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        cc_txt = tk.Text(frm, height=4, bg=COLORS["input_bg"], fg=COLORS["input_fg"], insertbackground=COLORS["input_fg"], font=(FONT_FAMILY, 9))
        cc_txt.insert("1.0", str(rec.get("chief_complaints") or ""))
        cc_txt.pack(fill=tk.X, pady=(2, 8))

        tk.Label(frm, text="Advice", bg=COLORS["card_bg"], fg=COLORS["text_primary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        tk.Entry(frm, textvariable=adv_var, bg=COLORS["input_bg"], fg=COLORS["input_fg"], insertbackground=COLORS["input_fg"]).pack(fill=tk.X, pady=(2, 12))

        def _save_edit() -> None:
            rec["patient_name"] = name_var.get().strip().upper()
            rec["provisional_diagnosis"] = diag_var.get().strip().upper()
            rec["chief_complaints"] = cc_txt.get("1.0", tk.END).strip()
            rec["advice"] = adv_var.get().strip()
            self._refresh_casualty_tree()
            dlg.destroy()

        btn_bar = tk.Frame(frm, bg=COLORS["card_bg"])
        btn_bar.pack(fill=tk.X)
        self._make_button(
            btn_bar,
            "Save Changes",
            _save_edit,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.RIGHT, padx=(8, 0))
        self._make_button(
            btn_bar,
            "Cancel",
            dlg.destroy,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS.get("btn_secondary_hover", COLORS["card_border"]),
            font_size=9,
            padx=12,
            pady=6,
        ).pack(side=tk.RIGHT)

    def _on_casualty_remove_selected(self) -> None:
        sel = self.casualty_tree.selection() if hasattr(self, "casualty_tree") else ()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.casualty_papers):
            self.casualty_papers.pop(idx)
            self._refresh_casualty_tree()

    def _on_casualty_clear_all(self) -> None:
        self.casualty_papers = []
        self.casualty_photo_paths = []
        if hasattr(self, "casualty_photo_label_var"):
            self.casualty_photo_label_var.set("No photos selected")
        if hasattr(self, "casualty_text") and self.casualty_text is not None:
            self.casualty_text.delete("1.0", tk.END)
        self._refresh_casualty_tree()

    def _on_casualty_run_batch(self) -> None:
        if not self.casualty_papers:
            messagebox.showwarning(
                "No Casualty OPD Papers Loaded",
                "Parse at least one Casualty OPD paper before starting a Casualty batch.",
                parent=self.root,
            )
            return
        self.dept_var.set("CASUALTY")
        self._switch_view("dashboard")
        self._on_run_batch()

    def _build_gemini_view(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=COLORS["bg_main"], padx=24, pady=20)

        tk.Label(
            page,
            text="Gemini AI Clinical Fallback Setup",
            bg=COLORS["bg_main"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 16, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            page,
            text="Automatically generates BAMS OPD complaints, vitals, advice, and Ayurvedic medicines for diagnoses not yet in disease_data.json.",
            bg=COLORS["bg_main"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill=tk.X, pady=(3, 16))

        card = self._make_card(page, padx=22, pady=20)
        card.pack(fill=tk.X)
        body = card.winfo_children()[0]

        # Status Badge Row
        status_row = tk.Frame(body, bg=COLORS["card_bg"])
        status_row.pack(fill=tk.X, pady=(0, 16))
        tk.Label(
            status_row,
            text="Connection Status:",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 10))
        self.gemini_status_badge = tk.Label(
            status_row,
            text="  NOT TESTED  ",
            bg=COLORS["status_idle_bg"],
            fg=COLORS["status_idle_fg"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=4,
        )
        self.gemini_status_badge.pack(side=tk.LEFT)

        # Active Model Display
        model_row = tk.Frame(body, bg=COLORS["card_bg"])
        model_row.pack(fill=tk.X, pady=(0, 16))
        tk.Label(
            model_row,
            text="Active Gemini Model:",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(
            model_row,
            textvariable=self.gemini_model_var,
            bg=COLORS["accent_light"],
            fg=COLORS["accent_dark"],
            font=(MONO_FAMILY, 10, "bold"),
            padx=10,
            pady=3,
        ).pack(side=tk.LEFT)

        # API Key input + Show/Hide toggle
        tk.Label(
            body,
            text="Google AI Studio Gemini API Key",
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        key_row = tk.Frame(body, bg=COLORS["card_bg"])
        key_row.pack(fill=tk.X, pady=(0, 14))
        self.gemini_key_entry = tk.Entry(
            key_row,
            textvariable=self.gemini_key_var,
            show="*",
            font=(MONO_FAMILY, 10),
            bg=COLORS["input_bg"],
            fg=COLORS["input_fg"],
            insertbackground=COLORS["input_fg"],
            relief=tk.SOLID,
            bd=1,
        )
        self.gemini_key_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 10))

        self.btn_toggle_key = self._make_button(
            key_row,
            "Show",
            self._on_toggle_gemini_key,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            padx=14,
            pady=6,
        )
        self.btn_toggle_key.pack(side=tk.LEFT)

        # Checkboxes
        chk_row = tk.Frame(body, bg=COLORS["card_bg"])
        chk_row.pack(fill=tk.X, pady=(0, 18))
        tk.Checkbutton(
            chk_row,
            text="Enable Gemini AI fallback for unknown diagnoses",
            variable=self.gemini_fallback_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            activebackground=COLORS["card_bg"],
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(0, 4))
        tk.Checkbutton(
            chk_row,
            text="Auto-cache doctor-approved AI diagnoses into disease_data.json for offline reuse",
            variable=self.gemini_autocache_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            activebackground=COLORS["card_bg"],
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")

        # Save & Test button
        act_row = tk.Frame(body, bg=COLORS["card_bg"])
        act_row.pack(fill=tk.X)
        self._make_button(
            act_row,
            "Save & Test Gemini Connection",
            self._on_save_and_test_gemini,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            padx=20,
            pady=10,
            register_action=True,
        ).pack(side=tk.LEFT)

        self.gemini_detail_lbl = tk.Label(
            body,
            text="Tip: If the default model is unavailable on your key, ListModels auto-discovery will pick the fastest working Flash model.",
            bg=COLORS["card_bg"],
            fg=COLORS["text_muted"],
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=760,
        )
        self.gemini_detail_lbl.pack(fill=tk.X, pady=(14, 0))

        return page

    # -----------------------------------------------------------------------
    # View 3: Disease & Clinical Data
    # -----------------------------------------------------------------------
    def _build_diseases_view(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=COLORS["bg_main"], padx=22, pady=18)

        hdr = tk.Frame(page, bg=COLORS["bg_main"])
        hdr.pack(fill=tk.X, pady=(0, 12))
        tk.Label(
            hdr,
            text="Disease & Clinical Data Editor",
            bg=COLORS["bg_main"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 16, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            text="Edits save directly to disease_data.json",
            bg=COLORS["bg_main"],
            fg=COLORS["text_muted"],
            font=(FONT_FAMILY, 9),
        ).pack(side=tk.RIGHT, pady=(6, 0))

        split = tk.Frame(page, bg=COLORS["bg_main"])
        split.pack(fill=tk.BOTH, expand=True)

        # Left column: Search + Listbox + Add/Delete
        left_card = self._make_card(split, padx=12, pady=12)
        left_card.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 14))
        left_card.configure(width=270)
        left_card.pack_propagate(False)
        left_body = left_card.winfo_children()[0]

        tk.Label(
            left_body,
            text="Search Diseases",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 4))
        search_entry = tk.Entry(
            left_body,
            textvariable=self.disease_search_var,
            font=(FONT_FAMILY, 10),
            bg=COLORS["input_bg"],
            fg=COLORS["input_fg"],
            insertbackground=COLORS["input_fg"],
            relief=tk.SOLID,
            bd=1,
        )
        search_entry.pack(fill=tk.X, ipady=4, pady=(0, 10))
        self.disease_search_var.trace_add("write", lambda *_: self._refresh_disease_listbox())

        list_wrap = tk.Frame(left_body, bg=COLORS["card_bg"])
        list_wrap.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        self.disease_listbox = tk.Listbox(
            list_wrap,
            font=(FONT_FAMILY, 10),
            bg=COLORS["input_bg"],
            fg=COLORS["input_fg"],
            selectbackground=COLORS["accent"],
            selectforeground="#FFFFFF",
            activestyle="none",
            relief=tk.SOLID,
            bd=1,
            exportselection=False,
        )
        lb_scroll = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, command=self.disease_listbox.yview)
        self.disease_listbox.configure(yscrollcommand=lb_scroll.set)
        lb_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.disease_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.disease_listbox.bind("<<ListboxSelect>>", self._on_disease_selected)

        lb_btns = tk.Frame(left_body, bg=COLORS["card_bg"])
        lb_btns.pack(fill=tk.X)
        self._make_button(
            lb_btns,
            "+ Add Disease",
            self._on_add_disease,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            font_size=9,
            padx=10,
            pady=6,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self._make_button(
            lb_btns,
            "Delete",
            self._on_delete_disease,
            bg=COLORS["btn_danger_bg"],
            hover_bg="#B91C1C",
            font_size=9,
            padx=10,
            pady=6,
        ).pack(side=tk.LEFT)

        # Right column: Scrollable Editor Form
        right_card = self._make_card(split, padx=14, pady=12)
        right_card.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        right_body = right_card.winfo_children()[0]

        canvas = tk.Canvas(right_body, bg=COLORS["card_bg"], highlightthickness=0, bd=0)
        vscroll = ttk.Scrollbar(right_body, orient=tk.VERTICAL, command=canvas.yview)
        form = tk.Frame(canvas, bg=COLORS["card_bg"])

        form.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        form_win_id = canvas.create_window((0, 0), window=form, anchor="nw")
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(form_win_id, width=e.width),
        )
        canvas.configure(yscrollcommand=vscroll.set)

        vscroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Row 1: Disease Key & Prescription Template
        top_grid = tk.Frame(form, bg=COLORS["card_bg"])
        top_grid.pack(fill=tk.X, pady=(0, 10))
        top_grid.columnconfigure(0, weight=1)
        top_grid.columnconfigure(1, weight=1)

        f_key = tk.Frame(top_grid, bg=COLORS["card_bg"])
        f_key.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        tk.Label(f_key, text="Disease Key (UPPERCASE)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold")).pack(anchor="w")
        tk.Entry(f_key, textvariable=self.disease_key_var, font=(FONT_FAMILY, 10, "bold"), relief=tk.SOLID, bd=1).pack(fill=tk.X, ipady=4, pady=(3, 0))

        f_tmpl = tk.Frame(top_grid, bg=COLORS["card_bg"])
        f_tmpl.grid(row=0, column=1, sticky="ew")
        tk.Label(f_tmpl, text="Prescription Template", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold")).pack(anchor="w")
        tk.Entry(f_tmpl, textvariable=self.disease_template_var, font=(FONT_FAMILY, 10), relief=tk.SOLID, bd=1).pack(fill=tk.X, ipady=4, pady=(3, 0))

        # Aliases
        tk.Label(form, text="Aliases (comma-separated spellings / synonyms)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        tk.Entry(form, textvariable=self.disease_aliases_var, font=(FONT_FAMILY, 10), relief=tk.SOLID, bd=1).pack(fill=tk.X, ipady=4, pady=(3, 10))

        # Chief Complaints & HPI side-by-side
        cc_hpi = tk.Frame(form, bg=COLORS["card_bg"])
        cc_hpi.pack(fill=tk.X, pady=(0, 10))
        cc_hpi.columnconfigure(0, weight=1)
        cc_hpi.columnconfigure(1, weight=1)

        cc_frame = tk.Frame(cc_hpi, bg=COLORS["card_bg"])
        cc_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(cc_frame, text="Chief Complaints", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold")).pack(anchor="w")
        self.cc_text = tk.Text(cc_frame, height=5, font=(FONT_FAMILY, 9), relief=tk.SOLID, bd=1, wrap=tk.WORD)
        self.cc_text.pack(fill=tk.X, pady=(3, 0))

        hpi_frame = tk.Frame(cc_hpi, bg=COLORS["card_bg"])
        hpi_frame.grid(row=0, column=1, sticky="nsew")
        tk.Label(hpi_frame, text="HPI (History of Present Illness)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold")).pack(anchor="w")
        self.hpi_text = tk.Text(hpi_frame, height=5, font=(FONT_FAMILY, 9), relief=tk.SOLID, bd=1, wrap=tk.WORD)
        self.hpi_text.pack(fill=tk.X, pady=(3, 0))

        # General Exam
        tk.Label(form, text="General Exam (digits only; leave blank to use defaults)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        gen_row = tk.Frame(form, bg=COLORS["card_bg"])
        gen_row.pack(fill=tk.X, pady=(3, 10))
        for lbl_txt, var in [("Temp", self.gen_temp_var), ("Pulse", self.gen_pulse_var), ("RR", self.gen_rr_var)]:
            cell = tk.Frame(gen_row, bg=COLORS["card_bg"])
            cell.pack(side=tk.LEFT, padx=(0, 14))
            tk.Label(cell, text=lbl_txt, bg=COLORS["card_bg"], fg=COLORS["text_muted"], font=(FONT_FAMILY, 8, "bold")).pack(anchor="w")
            tk.Entry(cell, textvariable=var, width=10, font=(FONT_FAMILY, 10), relief=tk.SOLID, bd=1).pack(ipady=3)

        # General Exam Others
        tk.Label(form, text="General Exam — Others (disease-specific exam for non-KB departments)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        self.gen_others_text = tk.Text(form, height=3, font=(FONT_FAMILY, 9), relief=tk.SOLID, bd=1, wrap=tk.WORD)
        self.gen_others_text.pack(fill=tk.X, pady=(3, 10))

        # Systemic Exam
        tk.Label(form, text="Systemic Exam (leave blank to use defaults)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        sys_grid = tk.Frame(form, bg=COLORS["card_bg"])
        sys_grid.pack(fill=tk.X, pady=(3, 10))
        for idx, (lbl_txt, var) in enumerate([
            ("CVS", self.sys_cvs_var),
            ("CNS", self.sys_cns_var),
            ("RS", self.sys_rs_var),
            ("PA", self.sys_pa_var),
        ]):
            sys_grid.columnconfigure(idx, weight=1)
            cell = tk.Frame(sys_grid, bg=COLORS["card_bg"])
            cell.grid(row=0, column=idx, sticky="ew", padx=(0, 8 if idx < 3 else 0))
            tk.Label(cell, text=lbl_txt, bg=COLORS["card_bg"], fg=COLORS["text_muted"], font=(FONT_FAMILY, 8, "bold")).pack(anchor="w")
            tk.Entry(cell, textvariable=var, font=(FONT_FAMILY, 9), relief=tk.SOLID, bd=1).pack(fill=tk.X, ipady=3)

        # Advice
        tk.Label(form, text="Advice (leave blank to use default hospital advice)", bg=COLORS["card_bg"], fg=COLORS["text_secondary"], font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(fill=tk.X)
        self.advice_text = tk.Text(form, height=3, font=(FONT_FAMILY, 9), relief=tk.SOLID, bd=1, wrap=tk.WORD)
        self.advice_text.pack(fill=tk.X, pady=(3, 14))

        # Save Button Row
        save_row = tk.Frame(form, bg=COLORS["card_bg"])
        save_row.pack(fill=tk.X, pady=(0, 6))
        self._make_button(
            save_row,
            "Save Changes",
            self._on_save_disease,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            padx=20,
            pady=8,
        ).pack(side=tk.LEFT)
        self.disease_save_lbl = tk.Label(
            save_row,
            text="",
            bg=COLORS["card_bg"],
            fg=COLORS["accent_dark"],
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.disease_save_lbl.pack(side=tk.LEFT, padx=(14, 0))

        return page

    # -----------------------------------------------------------------------
    # View 4: Prescription Templates (Optional)
    # -----------------------------------------------------------------------
    def _build_templates_view(self, parent: tk.Widget) -> tk.Frame:
        page = tk.Frame(parent, bg=COLORS["bg_main"], padx=22, pady=18)

        hdr = tk.Frame(page, bg=COLORS["bg_main"])
        hdr.pack(fill=tk.X, pady=(0, 12))
        tk.Label(
            hdr,
            text="Prescription Templates Creator (Optional)",
            bg=COLORS["bg_main"],
            fg=COLORS["text_primary"],
            font=(FONT_FAMILY, 16, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            textvariable=self.template_count_var,
            bg=COLORS["accent_light"],
            fg=COLORS["accent_dark"],
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=4,
        ).pack(side=tk.RIGHT)

        card = self._make_card(page, padx=16, pady=14)
        card.pack(fill=tk.BOTH, expand=True)
        body = card.winfo_children()[0]

        tk.Label(
            body,
            text="Edit templates_to_create.json below. Medicine, Dosage, Duration, and Instructions must exist in e-CosmoHealth's Filter Criteria master list.",
            bg=COLORS["card_bg"],
            fg=COLORS["text_secondary"],
            font=(FONT_FAMILY, 9),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 10))

        editor_wrap = tk.Frame(body, bg=COLORS["card_bg"])
        editor_wrap.pack(fill=tk.BOTH, expand=True, pady=(0, 12))
        self.templates_text = tk.Text(
            editor_wrap,
            font=(MONO_FAMILY, 10),
            bg=COLORS["console_bg"],
            fg=COLORS["console_fg"],
            insertbackground=COLORS["console_fg"],
            relief=tk.FLAT,
            padx=12,
            pady=10,
            wrap=tk.NONE,
        )
        t_scroll = ttk.Scrollbar(editor_wrap, orient=tk.VERTICAL, command=self.templates_text.yview)
        self.templates_text.configure(yscrollcommand=t_scroll.set)
        t_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.templates_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        btn_row = tk.Frame(body, bg=COLORS["card_bg"])
        btn_row.pack(fill=tk.X)

        self._make_button(
            btn_row,
            "Save Templates JSON",
            self._on_save_templates_json,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            padx=14,
            pady=8,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self._make_button(
            btn_row,
            "Reload File",
            self._load_templates_into_editor,
            bg=COLORS["btn_secondary_bg"],
            fg=COLORS["btn_secondary_fg"],
            hover_bg=COLORS["btn_secondary_hover"],
            padx=14,
            pady=8,
        ).pack(side=tk.LEFT, padx=(0, 16))

        tk.Checkbutton(
            btn_row,
            text="Dry-Run Only (safe preview)",
            variable=self.template_dry_run_var,
            bg=COLORS["card_bg"],
            fg=COLORS["text_primary"],
            activebackground=COLORS["card_bg"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 16))

        self._make_button(
            btn_row,
            "Run Template Creator",
            self._on_run_template_creator,
            bg=COLORS["accent"],
            fg=COLORS["accent_fg"],
            hover_bg=COLORS["accent_hover"],
            padx=18,
            pady=8,
            register_action=True,
        ).pack(side=tk.RIGHT)

        return page

    # -----------------------------------------------------------------------
    # Log Queue Polling & Live Agent Card Updates
    # -----------------------------------------------------------------------
    def _poll_log_queue(self) -> None:
        processed = 0
        while processed < 60:
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self._append_console_line(line)
            self._parse_log_for_agent_cards_and_counters(line)
            self._update_hud_from_log(line)
            processed += 1
        self.root.after(100, self._poll_log_queue)

    def _append_console_line(self, line: str) -> None:
        tag = None
        up = line.upper()
        if "[ERROR]" in up or "[BLOCKED]" in up or "[FOCUS GUARD]" in up or "[CIRCUIT BREAKER]" in up or "[ABORT]" in up:
            tag = "err"
        elif "[WARN]" in up or "[SKIP]" in up or "[USER SKIP]" in up or "[USER STOP]" in up:
            tag = "warn"
        elif "SAVED PATIENT RECORD" in up or "CONNECTED TO WINDOW" in up or "BATCH COMPLETE" in up or "SAVED TEMPLATE" in up:
            tag = "ok"
        elif "[AGENT " in up or "[SUPERVISOR]" in up or "[TEMPLATECREATOR]" in up:
            tag = "agent"

        self.log_text.configure(state=tk.NORMAL)
        if tag:
            self.log_text.insert(tk.END, line + "\n", tag)
        else:
            self.log_text.insert(tk.END, line + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _set_agent_card(self, key: str, state: str, action_text: Optional[str] = None) -> None:
        if key not in self.agent_cards:
            return
        pill, lbl = self.agent_cards[key]
        st = state.upper()
        if st == "ACTIVE":
            pill.configure(text="ACTIVE", bg=COLORS["status_active_bg"], fg=COLORS["status_active_fg"])
        elif st == "ERROR":
            pill.configure(text="ERROR", bg=COLORS["status_err_bg"], fg=COLORS["status_err_fg"])
        else:
            pill.configure(text="IDLE", bg=COLORS["status_idle_bg"], fg=COLORS["status_idle_fg"])
        if action_text is not None:
            short = action_text.strip()
            if len(short) > 90:
                short = short[:87] + "..."
            lbl.configure(text=short)

    def _reset_all_agent_cards_idle(self) -> None:
        for k in ("navigator", "clinical", "prescriber", "supervisor"):
            self._set_agent_card(k, "IDLE")

    def _parse_log_for_agent_cards_and_counters(self, line: str) -> None:
        # Strip leading timestamp "[YYYY-MM-DD HH:MM:SS] "
        body = re.sub(r"^\[\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\]\s*", "", line).strip()
        up = body.upper()
        is_err = any(tok in up for tok in ("[ERROR]", "[BLOCKED]", "[FOCUS GUARD]", "[CIRCUIT BREAKER]", "[ABORT]"))

        if "[Agent 1: Navigator]" in body:
            clean = body.replace("[Agent 1: Navigator]", "").strip()
            self._set_agent_card("navigator", "ERROR" if is_err else "ACTIVE", clean)
            self._set_agent_card("clinical", "IDLE")
            self._set_agent_card("prescriber", "IDLE")
        elif "[Agent 2: Clinical]" in body:
            clean = body.replace("[Agent 2: Clinical]", "").strip()
            self._set_agent_card("navigator", "IDLE")
            self._set_agent_card("clinical", "ERROR" if is_err else "ACTIVE", clean)
            self._set_agent_card("prescriber", "IDLE")
        elif "[Agent 3: Prescription/Save]" in body:
            clean = body.replace("[Agent 3: Prescription/Save]", "").strip()
            self._set_agent_card("navigator", "IDLE")
            self._set_agent_card("clinical", "IDLE")
            self._set_agent_card("prescriber", "ERROR" if is_err else "ACTIVE", clean)
        elif "[TemplateCreator]" in body:
            clean = body.replace("[TemplateCreator]", "").strip()
            self._set_agent_card("prescriber", "ERROR" if is_err else "ACTIVE", clean)
        elif "[Supervisor]" in body:
            clean = body.replace("[Supervisor]", "").strip()
            if "Batch complete!" in body or "Patient audit complete" in body:
                self._reset_all_agent_cards_idle()
                self._set_agent_card("supervisor", "IDLE", clean)
            else:
                self._set_agent_card("supervisor", "ERROR" if is_err else "ACTIVE", clean)

        # Live counter updates from individual patient completion lines
        if "Patient audit complete -> status=" in body:
            status_val = body.split("status=", 1)[1].strip()
            if status_val == "SAVED":
                self.saved_count += 1
            elif status_val.startswith("SKIPPED") or status_val in ("DRY_RUN", "STOPPED_BY_USER", "FILLED_UNSAVED"):
                self.skipped_count += 1
            elif status_val == "ERROR":
                self.error_count += 1
            self._sync_counter_vars()
        elif "[Supervisor] [ERROR] Agent 1 could not open OPD Details" in body:
            self.error_count += 1
            self._sync_counter_vars()

    def _reset_counters(self) -> None:
        self.saved_count = 0
        self.skipped_count = 0
        self.error_count = 0
        self._sync_counter_vars()

    def _sync_counter_vars(self) -> None:
        self.saved_var.set(str(self.saved_count))
        self.skipped_var.set(str(self.skipped_count))
        self.error_var.set(str(self.error_count))

    # -----------------------------------------------------------------------
    # Worker Thread Helper
    # -----------------------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self.is_busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in self.action_buttons:
            try:
                btn.configure(state=state)
            except Exception:
                pass
        if self.abort_btn is not None:
            try:
                if busy:
                    self.abort_btn.configure(text="■ ABORT / STOP", state=tk.NORMAL)
                else:
                    self.abort_btn.configure(text="■ ABORT / STOP", state=tk.DISABLED)
            except Exception:
                pass

    def _start_global_f10_hotkey_thread(self) -> None:
        """Listen for system-wide F10 hotkey on Windows so Abort works even when e-CosmoHealth has focus."""
        if not sys.platform.startswith("win"):
            return

        def _hotkey_loop() -> None:
            try:
                user32 = ctypes.windll.user32
                VK_F10 = 0x79
                WM_HOTKEY = 0x0312
                HOTKEY_ID = 0xEC05
                if not user32.RegisterHotKey(None, HOTKEY_ID, 0, VK_F10):
                    return
                msg = ctypes.wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                    if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                        try:
                            self.root.after(0, self._on_abort)
                        except Exception:
                            break
                user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception:
                pass

        try:
            import ctypes.wintypes  # noqa: F401
            threading.Thread(target=_hotkey_loop, name="global-f10-hotkey", daemon=True).start()
        except Exception:
            pass

    def _refresh_autosave_pill(self) -> None:
        if self.autosave_pill is None:
            return
        sm_key = SAVE_MODES.get(self.save_mode_var.get(), "manual")
        try:
            if sm_key == "manual":
                self.autosave_pill.configure(
                    text="  MANUAL REVIEW  ",
                    bg=COLORS["status_idle_bg"],
                    fg=COLORS["status_idle_fg"],
                )
            else:
                pill_bg = COLORS["status_err_bg"] if self.current_theme == "red_batman" else COLORS["status_warn_bg"]
                pill_fg = COLORS["status_err_fg"] if self.current_theme == "red_batman" else COLORS["status_warn_fg"]
                txt = "  ● AUTO-SAVE: KB ONLY  " if sm_key == "auto_kb_only" else "  ● AUTO-SAVE ARMED  "
                self.autosave_pill.configure(text=txt, bg=pill_bg, fg=pill_fg)
        except Exception:
            pass

    def _on_save_mode_changed(self, _event: Any = None) -> None:
        label = self.save_mode_var.get()
        sm_key = SAVE_MODES.get(label, "manual")
        self._refresh_autosave_pill()
        try:
            self.config.setdefault("settings", {})["save_mode"] = sm_key
            self.config["settings"]["ask_before_saving"] = (sm_key == "manual")
            if self.automator is not None:
                self.automator.settings["save_mode"] = sm_key
                self.automator.settings["ask_before_saving"] = (sm_key == "manual")
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.config, fh, indent=2, ensure_ascii=False)
        except Exception:
            pass
        self._gui_log(f"[Save Mode] Set to '{label}' ({sm_key}).")

    def _toggle_pause(self) -> bool:
        if self.pause_event.is_set():
            self.pause_event.clear()
            self._gui_log("[Supervisor] Paused by user (HUD).")
            return True
        self.pause_event.set()
        self._gui_log("[Supervisor] Resumed by user (HUD).")
        return False

    def _on_speed_mode_changed(self, _event: Any = None) -> None:
        mode = self.speed_mode_var.get()
        scale = SPEED_MODES.get(mode, 0.45)
        if app_mod is not None:
            app_mod.SPEED_SCALE = scale
        try:
            self.config.setdefault("settings", {})["speed_mode"] = mode
            with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.config, fh, indent=2, ensure_ascii=False)
        except Exception:
            pass
        self._gui_log(f"[Speed] Engine speed set to {mode} (scale={scale}x).")

    def _update_hud_from_log(self, line: str) -> None:
        if self.active_hud is None or self.active_hud.closed:
            return
        m_pat = re.search(r"Patient\s+(\d+)/(\d+)", line)
        step_num = int(m_pat.group(1)) if m_pat else None
        headline = None
        if m_pat:
            headline = f"Patient {m_pat.group(1)} of {m_pat.group(2)}"
        m_diag = re.search(r"Provisional Diagnosis found:\s*'([^']+)'", line)
        if m_diag:
            headline = f"Processing: {m_diag.group(1)}"
        clean_action = re.sub(r"^\[[^\]]+\]\s*", "", line).strip()
        self.active_hud.update_status(
            headline=headline,
            action=clean_action,
            step=step_num,
            saved=self.saved_count,
            skipped=self.skipped_count,
            errors=self.error_count,
        )
        m_saved = re.search(r"Saved patient record\s*(?:\(([^)]+)\))?", line)
        if m_saved:
            diag_tag = m_saved.group(1) or "Patient"
            show_mini_toast(self.root, f"✓ Saved #{self.saved_count} — {diag_tag}", kind="OK")

    def _on_abort(self) -> None:
        """Immediately signal the active worker thread to halt safely."""
        if not self.is_busy:
            return
        self.abort_event.set()
        self.pause_event.set()
        if self.abort_btn is not None:
            try:
                self.abort_btn.configure(text="Stopping...", state=tk.DISABLED)
            except Exception:
                pass
        if self.active_hud is not None and not self.active_hud.closed:
            try:
                self.active_hud.abort_btn.configure(text="Stopping...", state=tk.DISABLED)
                self.active_hud.update_status(action="Emergency Abort requested — stopping...")
            except Exception:
                pass
        if self.active_confirm_dlg is not None:
            try:
                self.active_confirm_dlg.destroy()
            except Exception:
                pass
            self.active_confirm_dlg = None
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_queue.put(f"[{ts}] [ABORT] Emergency Stop requested by user — halting safely...")

    def _run_in_worker(
        self,
        task_name: str,
        fn: Callable[[], None],
        show_hud: bool = False,
        hud_title: str = "",
        total_steps: int = 1,
        show_finish_popup: bool = False,
    ) -> None:
        if self.is_busy:
            messagebox.showinfo(
                "Task Running",
                "Another automation task is currently running. Click 'ABORT / STOP' to halt it.",
                parent=self.root,
            )
            return
        # Apply active Speed Mode before launching worker
        if app_mod is not None:
            app_mod.SPEED_SCALE = SPEED_MODES.get(self.speed_mode_var.get(), 0.45)

        sm_key = SAVE_MODES.get(self.save_mode_var.get(), "manual")
        if self.automator is not None:
            self.automator.settings["save_mode"] = sm_key
            self.automator.settings["ask_before_saving"] = (sm_key == "manual")
        self.abort_event.clear()
        self.pause_event.set()
        self._set_busy(True)
        self._last_task_summary = {"status": "OK", "detail": f"{task_name} finished."}
        start_ts = time.time()

        if show_hud:
            try:
                self.active_hud = FloatingProgressHUD(
                    self.root,
                    title=hud_title or task_name,
                    total_steps=total_steps,
                    on_abort=self._on_abort,
                    theme_key=self.current_theme,
                    auto_save_mode=sm_key,
                    on_toggle_pause=self._toggle_pause,
                )
            except Exception:
                self.active_hud = None

        def _wrapper() -> None:
            status_kind = "OK"
            detail = f"{task_name} completed."
            try:
                fn()
                status_kind = str(self._last_task_summary.get("status") or "OK")
                detail = str(self._last_task_summary.get("detail") or detail)
            except UserAbortError:
                status_kind = "ABORTED"
                detail = f"{task_name} was aborted safely by the user."
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.log_queue.put(f"[{ts}] [Supervisor] {detail}")
            except Exception as exc:
                if self.abort_event.is_set():
                    status_kind = "ABORTED"
                    detail = f"{task_name} stopped safely by user."
                    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self.log_queue.put(f"[{ts}] [Supervisor] {detail}")
                else:
                    status_kind = "ERROR"
                    detail = f"{task_name} encountered an error:\n{exc}"
                    self._gui_log(f"[ERROR] {task_name} failed: {exc}")
            finally:
                elapsed = time.time() - start_ts
                self._worker_thread = None
                self.abort_event.clear()
                self.active_confirm_dlg = None

                def _on_done() -> None:
                    if self.active_hud is not None:
                        self.active_hud.close()
                        self.active_hud = None
                    self._set_busy(False)
                    if show_finish_popup or status_kind in ("ABORTED", "STOPPED", "ERROR"):
                        modal_title = {
                            "OK": f"{hud_title or task_name} — Complete",
                            "STOPPED": f"{hud_title or task_name} — Stopped",
                            "ABORTED": f"{hud_title or task_name} — Aborted",
                            "ERROR": f"{hud_title or task_name} — Error",
                        }.get(status_kind, "Automation Status")
                        if self.sound_alerts_var.get():
                            _play_pro_chime(status_kind)
                        show_pro_status_modal(
                            self.root,
                            status_kind=status_kind,
                            title=modal_title,
                            detail=detail,
                            saved=self.saved_count,
                            skipped=self.skipped_count,
                            errors=self.error_count,
                            elapsed_sec=elapsed,
                        )

                self.root.after(0, _on_done)

        t = threading.Thread(target=_wrapper, name=f"worker-{task_name}", daemon=True)
        self._worker_thread = t
        t.start()

    def _ensure_backend_and_connected(self) -> bool:
        if app_mod is None:
            messagebox.showerror(
                "Backend Unavailable",
                BACKEND_IMPORT_ERROR or "ecosmo_auto_entry.py could not be imported.",
                parent=self.root,
            )
            return False
        if not self.is_connected or self.supervisor is None:
            messagebox.showwarning(
                "Not Connected",
                "Please click 'Connect to e-CosmoHealth' first while e-CosmoHealth is open on your screen.",
                parent=self.root,
            )
            return False
        return True

    # -----------------------------------------------------------------------
    # Dashboard Actions
    # -----------------------------------------------------------------------
    def _update_connection_pill(self, status: str, detail: str = "") -> None:
        if status == "CONNECTED":
            label = f"  CONNECTED{(' — ' + detail[:28]) if detail else ''}  "
            self.conn_pill.configure(text=label, bg=COLORS["status_ok_bg"], fg=COLORS["status_ok_fg"])
        elif status == "CONNECTING":
            self.conn_pill.configure(text="  CONNECTING...  ", bg=COLORS["status_warn_bg"], fg=COLORS["status_warn_fg"])
        else:
            self.conn_pill.configure(text="  DISCONNECTED  ", bg=COLORS["status_err_bg"], fg=COLORS["status_err_fg"])

    def _on_connect_clicked(self) -> None:
        if app_mod is None:
            messagebox.showerror(
                "Backend Unavailable",
                BACKEND_IMPORT_ERROR or "ecosmo_auto_entry.py could not be imported.",
                parent=self.root,
            )
            return
        self._update_connection_pill("CONNECTING")

        def _task() -> None:
            self._install_backend_bridges()
            self._load_config_from_disk()
            automator = app_mod.CosmoAutomator(self.config)
            try:
                automator.connect()
                supervisor = app_mod.SupervisorAgent(automator)
                self.automator = automator
                self.supervisor = supervisor
                self.is_connected = True
                win_title = ""
                try:
                    win_title = automator.main_win.window_text() or ""
                except Exception:
                    pass
                self.root.after(0, lambda: self._update_connection_pill("CONNECTED", win_title))
            except Exception as exc:
                self.is_connected = False
                self._gui_log(f"[ERROR] Could not connect to e-CosmoHealth: {exc}")
                self.root.after(0, lambda: self._update_connection_pill("DISCONNECTED"))

        self._run_in_worker("connect", _task)

    def _on_run_single(self) -> None:
        if not self._ensure_backend_and_connected():
            return
        dept = (self.dept_var.get() or "KAUMARABHRITYA").strip().upper()
        if dept == "CASUALTY" and not self.casualty_papers:
            messagebox.showwarning(
                "No Casualty OPD Papers Loaded",
                "Please paste or import written Casualty OPD paper(s) in the 'Casualty Papers' tab first.",
                parent=self.root,
            )
            self._switch_view("casualty")
            return
        self._reset_counters()
        c_papers = self.casualty_papers if dept == "CASUALTY" else None

        def _task() -> None:
            self._gui_log(f"[Supervisor] Running Single Patient (Open) — dept={dept}")
            res = self.supervisor.run_single_open_patient(dry_run=False, department=dept, casualty_papers=c_papers)
            self._gui_log(f"[Supervisor] Single Patient finished -> Result: {res}")
            st = "STOPPED" if str(res) == "STOPPED_BY_USER" else ("ERROR" if str(res) == "ERROR" else "OK")
            self._last_task_summary = {"status": st, "detail": f"Department: {dept}  •  Outcome: {res}"}
            self.root.after(0, self._reload_diseases_after_possible_ai_cache)
            if dept == "CASUALTY":
                self.root.after(0, self._refresh_casualty_tree)

        self._run_in_worker(
            "single-patient",
            _task,
            show_hud=True,
            hud_title=f"Single Patient ({dept})",
            total_steps=1,
            show_finish_popup=True,
        )

    def _on_run_dry_single(self) -> None:
        if not self._ensure_backend_and_connected():
            return
        dept = (self.dept_var.get() or "KAUMARABHRITYA").strip().upper()
        if dept == "CASUALTY" and not self.casualty_papers:
            messagebox.showwarning(
                "No Casualty OPD Papers Loaded",
                "Please paste or import written Casualty OPD paper(s) in the 'Casualty Papers' tab first.",
                parent=self.root,
            )
            self._switch_view("casualty")
            return
        self._reset_counters()
        c_papers = self.casualty_papers if dept == "CASUALTY" else None

        def _task() -> None:
            self._gui_log(f"[Supervisor] Running Dry-Run Audit (Open) — dept={dept}")
            res = self.supervisor.run_single_open_patient(dry_run=True, department=dept, casualty_papers=c_papers)
            self._gui_log(f"[Supervisor] Dry-Run Audit finished -> Result: {res}")
            self._last_task_summary = {"status": "OK", "detail": f"Dry-Run Audit ({dept}) finished -> {res}"}
            if dept == "CASUALTY":
                self.root.after(0, self._refresh_casualty_tree)

        self._run_in_worker(
            "dry-run",
            _task,
            show_hud=True,
            hud_title=f"Dry-Run Audit ({dept})",
            total_steps=1,
            show_finish_popup=True,
        )

    def _on_run_batch(self) -> None:
        if not self._ensure_backend_and_connected():
            return
        dept = (self.dept_var.get() or "KAUMARABHRITYA").strip().upper()
        raw_date = (self.date_var.get() or "").strip()
        opd_date: Optional[Tuple[str, str, str]] = None
        if raw_date:
            opd_date = parse_opd_date_safe(raw_date)
            if opd_date is None:
                messagebox.showerror(
                    "Invalid OPD Date",
                    "Please enter OPD Date in DD/MM/YYYY format (e.g., 16/12/2026) or leave it blank.",
                    parent=self.root,
                )
                return

        try:
            count = int((self.batch_count_var.get() or "1").strip())
            if count < 1 or count > 200:
                raise ValueError("Out of range")
        except ValueError:
            messagebox.showerror(
                "Invalid Batch Count",
                "Batch Count must be an integer between 1 and 200.",
                parent=self.root,
            )
            return

        try:
            start_row = max(1, int((self.start_row_var.get() or "1").strip()))
        except ValueError:
            start_row = 1
        is_dry = bool(self.batch_dry_run_var.get())
        auto_setup = bool(self.auto_setup_var.get()) or (opd_date is not None)
        if dept == "CASUALTY" and not self.casualty_papers:
            messagebox.showwarning(
                "No Casualty OPD Papers Loaded",
                "Please paste or import written Casualty OPD paper(s) in the 'Casualty Papers' tab first.",
                parent=self.root,
            )
            self._switch_view("casualty")
            return
        self._reset_counters()
        c_papers = self.casualty_papers if dept == "CASUALTY" else None

        def _task() -> None:
            cd_sec = 1 if SPEED_MODES.get(self.speed_mode_var.get(), 0.45) < 1.0 else 3
            stats = self.supervisor.run_batch(
                count=count,
                dry_run=is_dry,
                countdown_sec=cd_sec,
                opd_date=opd_date,
                department=dept,
                auto_setup_opd=auto_setup,
                start_row=start_row,
                casualty_papers=c_papers,
            )
            if dept == "CASUALTY":
                self.root.after(0, self._refresh_casualty_tree)
            if isinstance(stats, dict):
                stopped_n = int(stats.get("STOPPED_BY_USER", 0))
                err_n = int(stats.get("ERROR", 0))
                b_status = "STOPPED" if stopped_n > 0 else ("ERROR" if err_n > 0 and int(stats.get("SAVED", 0)) == 0 else "OK")
                self._last_task_summary = {
                    "status": b_status,
                    "detail": f"Batch ({dept}) finished — Saved: {stats.get('SAVED', 0)}, Skipped: {stats.get('SKIPPED_FILLED', 0) + stats.get('SKIPPED_UNKNOWN', 0) + stats.get('SKIPPED_BY_USER', 0)}, Stopped: {stopped_n}, Errors: {err_n}",
                }
                saved = int(stats.get("SAVED", 0))
                skipped = (
                    int(stats.get("SKIPPED_FILLED", 0))
                    + int(stats.get("SKIPPED_UNKNOWN", 0))
                    + int(stats.get("SKIPPED_BY_USER", 0))
                    + int(stats.get("DRY_RUN", 0))
                    + int(stats.get("STOPPED_BY_USER", 0))
                )
                errs = int(stats.get("ERROR", 0))

                def _apply_final() -> None:
                    self.saved_count = saved
                    self.skipped_count = skipped
                    self.error_count = errs
                    self._sync_counter_vars()
                    self._reload_diseases_after_possible_ai_cache()

                self.root.after(0, _apply_final)

        self._run_in_worker(
            "batch",
            _task,
            show_hud=True,
            hud_title=f"Batch {count} Patients ({dept})",
            total_steps=count,
            show_finish_popup=True,
        )

    def _on_reload_config(self) -> None:
        self._load_config_from_disk()
        self._rebuild_backend_agents_preserving_connection()
        self._refresh_all_views_from_config()
        self._gui_log("Reloaded disease_data.json and refreshed all views.")

    def _reload_diseases_after_possible_ai_cache(self) -> None:
        self._load_config_from_disk()
        self._refresh_disease_listbox()

    def _on_clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _on_copy_log(self) -> None:
        content = self.log_text.get("1.0", tk.END).strip()
        if not content:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self._gui_log("Copied log console contents to clipboard.")

    # -----------------------------------------------------------------------
    # Gemini AI Setup Actions
    # -----------------------------------------------------------------------
    def _on_toggle_gemini_key(self) -> None:
        self.gemini_show_key = not self.gemini_show_key
        self.gemini_key_entry.configure(show="" if self.gemini_show_key else "*")
        self.btn_toggle_key.configure(text="Hide" if self.gemini_show_key else "Show")

    def _set_gemini_badge(self, state: str, text: str, detail: str = "") -> None:
        if state == "OK":
            self.gemini_status_badge.configure(text=f"  {text}  ", bg=COLORS["status_ok_bg"], fg=COLORS["status_ok_fg"])
        elif state == "TESTING":
            self.gemini_status_badge.configure(text=f"  {text}  ", bg=COLORS["status_warn_bg"], fg=COLORS["status_warn_fg"])
        elif state == "ERROR":
            self.gemini_status_badge.configure(text=f"  {text}  ", bg=COLORS["status_err_bg"], fg=COLORS["status_err_fg"])
        else:
            self.gemini_status_badge.configure(text=f"  {text}  ", bg=COLORS["status_idle_bg"], fg=COLORS["status_idle_fg"])
        if detail:
            self.gemini_detail_lbl.configure(text=detail)

    def _on_save_and_test_gemini(self) -> None:
        if gemini_mod is None:
            messagebox.showerror("Module Missing", "gemini_clinical_agent.py could not be imported.", parent=self.root)
            return

        key = (self.gemini_key_var.get() or "").strip()
        if not key:
            messagebox.showwarning("Missing API Key", "Please paste your Google AI Studio Gemini API key first.", parent=self.root)
            return

        fallback_enabled = bool(self.gemini_fallback_var.get())
        auto_cache = bool(self.gemini_autocache_var.get())
        self._set_gemini_badge("TESTING", "TESTING CONNECTION...", "Pinging Gemini API and discovering best available Flash model...")

        def _task() -> None:
            self._gui_log("Saving Gemini API key and testing connection...")
            settings = self.config.setdefault("settings", {})
            settings["gemini_api_key"] = key
            settings["gemini_fallback_enabled"] = fallback_enabled
            settings["gemini_auto_cache_approved"] = auto_cache
            try:
                save_json_file(CONFIG_PATH, self.config)
            except Exception as exc:
                self._gui_log(f"[ERROR] Could not save disease_data.json: {exc}")
                self.root.after(0, lambda: self._set_gemini_badge("ERROR", "SAVE FAILED", str(exc)))
                return

            agent = gemini_mod.GeminiClinicalAgent(self.config.get("settings", {}), self.config.get("defaults", {}))
            ok, msg = agent.test_connection()
            if ok:
                gemini_mod.save_api_key_to_config(CONFIG_PATH, key, model_name=agent.model)
                self._load_config_from_disk()
                self._rebuild_backend_agents_preserving_connection()
                self._gui_log(f"[OK] Gemini AI {msg}")

                def _on_ok() -> None:
                    self.gemini_model_var.set(agent.model)
                    self._set_gemini_badge("OK", "CONNECTED", msg)

                self.root.after(0, _on_ok)
            else:
                self._gui_log(f"[ERROR] Gemini AI test failed: {msg}")
                self.root.after(0, lambda: self._set_gemini_badge("ERROR", "CONNECTION FAILED", msg))

        self._run_in_worker("gemini-test", _task)

    # -----------------------------------------------------------------------
    # Disease & Clinical Data Actions
    # -----------------------------------------------------------------------
    def _refresh_all_views_from_config(self) -> None:
        # Departments dropdown
        depts_cfg = self.config.get("departments", {})
        dept_list = list(DEFAULT_DEPARTMENTS)
        for k in depts_cfg.keys():
            ku = str(k).strip().upper()
            if ku and ku not in dept_list:
                dept_list.append(ku)
        self.dept_combo.configure(values=dept_list)
        if self.dept_var.get() not in dept_list and dept_list:
            self.dept_var.set(dept_list[0])

        # Gemini settings
        settings = self.config.get("settings", {})
        self.gemini_key_var.set(str(settings.get("gemini_api_key") or ""))
        self.gemini_model_var.set(str(settings.get("gemini_model") or "gemini-2.5-flash"))
        self.gemini_fallback_var.set(bool(settings.get("gemini_fallback_enabled", True)))
        self.gemini_autocache_var.set(bool(settings.get("gemini_auto_cache_approved", True)))
        if settings.get("gemini_api_key"):
            self._set_gemini_badge("IDLE", "KEY CONFIGURED (CLICK TEST)")
        else:
            self._set_gemini_badge("IDLE", "NO API KEY")

        # Diseases list
        self._refresh_disease_listbox()

        # Templates JSON
        self._load_templates_into_editor()

    def _refresh_disease_listbox(self) -> None:
        query = (self.disease_search_var.get() or "").strip().lower()
        diseases = self.config.get("diseases", {})
        matched: List[str] = []
        for k in sorted(diseases.keys()):
            entry = diseases.get(k, {})
            aliases = " ".join(str(a) for a in entry.get("aliases", []))
            if not query or query in k.lower() or query in aliases.lower():
                matched.append(k)

        self.disease_keys_filtered = matched
        self.disease_listbox.delete(0, tk.END)
        for k in matched:
            self.disease_listbox.insert(tk.END, k)

        if self.selected_disease_key in matched:
            idx = matched.index(self.selected_disease_key)
            self.disease_listbox.selection_set(idx)
            self.disease_listbox.see(idx)
        elif matched and self.selected_disease_key is None:
            self.disease_listbox.selection_set(0)
            self._load_disease_into_form(matched[0])

    def _on_disease_selected(self, _event: Any = None) -> None:
        sel = self.disease_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self.disease_keys_filtered):
            self._load_disease_into_form(self.disease_keys_filtered[idx])

    def _set_text_widget(self, widget: tk.Text, value: str) -> None:
        widget.delete("1.0", tk.END)
        widget.insert("1.0", (value or "").replace("\r\n", "\n"))

    def _load_disease_into_form(self, key: str) -> None:
        self.selected_disease_key = key
        diseases = self.config.get("diseases", {})
        defaults = self.config.get("defaults", {})
        entry = diseases.get(key, {})

        self.disease_key_var.set(key)
        self.disease_template_var.set(str(entry.get("prescription_template") or ""))
        aliases = entry.get("aliases") or []
        self.disease_aliases_var.set(", ".join(str(a) for a in aliases))

        cc_val = str(entry.get("chief_complaints") or "")
        self._set_text_widget(self.cc_text, cc_val)

        # HPI: show disease-specific hpi if present, else mirror chief_complaints (matches backend behavior)
        hpi_val = str(entry.get("hpi") or cc_val)
        self._set_text_widget(self.hpi_text, hpi_val)

        gen_def = defaults.get("general_exam", {})
        gen_entry = entry.get("general_exam") if isinstance(entry.get("general_exam"), dict) else {}
        self.gen_temp_var.set(str(gen_entry.get("Temp") or gen_def.get("Temp", "")))
        self.gen_pulse_var.set(str(gen_entry.get("Pulse") or gen_def.get("Pulse", "")))
        self.gen_rr_var.set(str(gen_entry.get("RR") or gen_def.get("RR", "")))
        self._set_text_widget(self.gen_others_text, str(entry.get("general_exam_others") or ""))

        sys_def = defaults.get("systemic_exam", {})
        sys_entry = entry.get("systemic_exam") if isinstance(entry.get("systemic_exam"), dict) else {}
        self.sys_cvs_var.set(str(sys_entry.get("CVS") or sys_def.get("CVS", "")))
        self.sys_cns_var.set(str(sys_entry.get("CNS") or sys_def.get("CNS", "")))
        self.sys_rs_var.set(str(sys_entry.get("RS") or sys_def.get("RS", "")))
        self.sys_pa_var.set(str(sys_entry.get("PA") or sys_def.get("PA", "")))

        adv_val = str(entry.get("advice") or defaults.get("advice", ""))
        self._set_text_widget(self.advice_text, adv_val)
        self.disease_save_lbl.configure(text="")

    def _on_add_disease(self) -> None:
        self.selected_disease_key = None
        self.disease_listbox.selection_clear(0, tk.END)
        defaults = self.config.get("defaults", {})
        gen_def = defaults.get("general_exam", {})
        sys_def = defaults.get("systemic_exam", {})

        self.disease_key_var.set("NEW_DISEASE")
        self.disease_aliases_var.set("")
        self.disease_template_var.set("")
        self._set_text_widget(self.cc_text, "")
        self._set_text_widget(self.hpi_text, "")
        self.gen_temp_var.set(str(gen_def.get("Temp", "98")))
        self.gen_pulse_var.set(str(gen_def.get("Pulse", "85")))
        self.gen_rr_var.set(str(gen_def.get("RR", "20")))
        self._set_text_widget(self.gen_others_text, "")
        self.sys_cvs_var.set(str(sys_def.get("CVS", "S1S2 CLEAR")))
        self.sys_cns_var.set(str(sys_def.get("CNS", "CONSCIOUS AND ORIENTED")))
        self.sys_rs_var.set(str(sys_def.get("RS", "AEBE CLEAR")))
        self.sys_pa_var.set(str(sys_def.get("PA", "SOFT ABD")))
        self._set_text_widget(self.advice_text, str(defaults.get("advice", "")))
        self.disease_save_lbl.configure(text="Enter details and click 'Save Changes' to add.")

    def _on_save_disease(self) -> None:
        new_key = (self.disease_key_var.get() or "").strip().upper()
        if not new_key:
            messagebox.showwarning("Missing Key", "Disease Key cannot be empty.", parent=self.root)
            return

        diseases = self.config.setdefault("diseases", {})
        defaults = self.config.get("defaults", {})

        # Preserve any extra fields (such as 'medicines') from the existing record
        existing = {}
        if self.selected_disease_key and self.selected_disease_key in diseases:
            existing = dict(diseases[self.selected_disease_key])
        elif new_key in diseases:
            existing = dict(diseases[new_key])

        raw_aliases = [a.strip().lower() for a in (self.disease_aliases_var.get() or "").split(",") if a.strip()]
        if new_key.lower() not in raw_aliases:
            raw_aliases.insert(0, new_key.lower())

        cc_clean = self.cc_text.get("1.0", tk.END).strip().replace("\r\n", "\n").replace("\n", "\r\n")
        hpi_clean = self.hpi_text.get("1.0", tk.END).strip().replace("\r\n", "\n").replace("\n", "\r\n")
        others_clean = self.gen_others_text.get("1.0", tk.END).strip().replace("\r\n", "\n").replace("\n", "\r\n")
        advice_clean = self.advice_text.get("1.0", tk.END).strip()

        existing["aliases"] = raw_aliases
        existing["chief_complaints"] = cc_clean
        existing["prescription_template"] = (self.disease_template_var.get() or "").strip().upper()

        if hpi_clean and hpi_clean != cc_clean:
            existing["hpi"] = hpi_clean
        else:
            existing.pop("hpi", None)

        gen_def = defaults.get("general_exam", {})
        gen_vals = {
            "Temp": re.sub(r"[^0-9]", "", self.gen_temp_var.get().strip()),
            "Pulse": re.sub(r"[^0-9]", "", self.gen_pulse_var.get().strip()),
            "RR": re.sub(r"[^0-9]", "", self.gen_rr_var.get().strip()),
        }
        if any(gen_vals[k] and gen_vals[k] != str(gen_def.get(k, "")) for k in ("Temp", "Pulse", "RR")):
            existing["general_exam"] = {k: v for k, v in gen_vals.items() if v}
        else:
            existing.pop("general_exam", None)

        if others_clean:
            existing["general_exam_others"] = others_clean
        else:
            existing.pop("general_exam_others", None)

        sys_def = defaults.get("systemic_exam", {})
        sys_vals = {
            "CVS": self.sys_cvs_var.get().strip(),
            "CNS": self.sys_cns_var.get().strip(),
            "RS": self.sys_rs_var.get().strip(),
            "PA": self.sys_pa_var.get().strip(),
        }
        if any(sys_vals[k] and sys_vals[k] != str(sys_def.get(k, "")) for k in ("CVS", "CNS", "RS", "PA")):
            existing["systemic_exam"] = sys_vals
        else:
            existing.pop("systemic_exam", None)

        if advice_clean and advice_clean != str(defaults.get("advice", "")).strip():
            existing["advice"] = advice_clean
        else:
            existing.pop("advice", None)

        # Handle rename if key changed
        if self.selected_disease_key and self.selected_disease_key != new_key:
            diseases.pop(self.selected_disease_key, None)

        diseases[new_key] = existing
        self.selected_disease_key = new_key

        try:
            save_json_file(CONFIG_PATH, self.config)
            self._rebuild_backend_agents_preserving_connection()
            self._refresh_disease_listbox()
            self.disease_save_lbl.configure(text=f"Saved '{new_key}' to disease_data.json")
            self._gui_log(f"Saved disease '{new_key}' to disease_data.json.")
        except Exception as exc:
            messagebox.showerror("Save Error", f"Failed to write disease_data.json:\n{exc}", parent=self.root)

    def _on_delete_disease(self) -> None:
        key = self.selected_disease_key
        if not key:
            messagebox.showinfo("Select Disease", "Please select a disease from the list to delete.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Delete Disease",
            f"Delete '{key}' from disease_data.json?\nThis cannot be undone.",
            parent=self.root,
        ):
            return
        diseases = self.config.get("diseases", {})
        diseases.pop(key, None)
        self.selected_disease_key = None
        try:
            save_json_file(CONFIG_PATH, self.config)
            self._rebuild_backend_agents_preserving_connection()
            self._refresh_disease_listbox()
            self._gui_log(f"Deleted disease '{key}' from disease_data.json.")
        except Exception as exc:
            messagebox.showerror("Delete Error", f"Failed to update disease_data.json:\n{exc}", parent=self.root)

    # -----------------------------------------------------------------------
    # Prescription Templates Actions
    # -----------------------------------------------------------------------
    def _load_templates_into_editor(self) -> None:
        default_doc = {
            "note": "Add your department templates here. Medicine, Dosage, Duration, and Instructions MUST match e-CosmoHealth Filter Criteria.",
            "templates": [],
        }
        try:
            data = load_json_file(TEMPLATES_PATH, default_doc)
            formatted = json.dumps(data, indent=2, ensure_ascii=False)
            self._set_text_widget(self.templates_text, formatted)
            cnt = len(data.get("templates", [])) if isinstance(data.get("templates"), list) else 0
            self.template_count_var.set(f"{cnt} template(s)")
        except Exception as exc:
            self._set_text_widget(self.templates_text, json.dumps(default_doc, indent=2))
            self.template_count_var.set("JSON error")
            self._gui_log(f"[ERROR] Failed to read templates_to_create.json: {exc}")

    def _on_save_templates_json(self) -> bool:
        raw = self.templates_text.get("1.0", tk.END).strip()
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("templates", []), list):
                raise ValueError("Root must be a JSON object containing a 'templates' list.")
            save_json_file(TEMPLATES_PATH, parsed)
            cnt = len(parsed.get("templates", []))
            self.template_count_var.set(f"{cnt} template(s)")
            self._gui_log(f"Saved {cnt} template(s) to templates_to_create.json.")
            return True
        except Exception as exc:
            messagebox.showerror("Invalid JSON", f"Could not save templates_to_create.json:\n{exc}", parent=self.root)
            return False

    def _on_run_template_creator(self) -> None:
        if not self._on_save_templates_json():
            return
        is_dry = bool(self.template_dry_run_var.get())
        if not is_dry and not self._ensure_backend_and_connected():
            return
        if template_mod is None:
            messagebox.showerror("Module Missing", "template_creator.py could not be imported.", parent=self.root)
            return

        self._switch_view("dashboard")

        def _task() -> None:
            templates = template_mod.load_templates_file(TEMPLATES_PATH)
            self._gui_log(f"[TemplateCreator] Loaded {len(templates)} template(s) (dry_run={is_dry}).")
            if self.supervisor is not None:
                creator = self.supervisor.template_creator
            else:
                creator = template_mod.TemplateCreatorAgent(self.automator, log_fn=self._gui_log)
            for tdef in templates:
                name = tdef.get("template_name") or tdef.get("disease") or "UNNAMED"
                res = creator.create_template(tdef, dry_run=is_dry)
                self._gui_log(f"[TemplateCreator] -> {name}: {res}")
            self._gui_log("[TemplateCreator] Template Creator run finished.")

        self._run_in_worker("template-creator", _task)


def main() -> None:
    root = tk.Tk()
    ECosmoDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
