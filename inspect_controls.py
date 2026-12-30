"""
Helper tool: Dumps the exact Windows UI control tree of e-CosmoHealth
to controls_dump.txt so any custom textbox/button/grid can be mapped 100%.
"""

import io
import re
from contextlib import redirect_stdout
from pathlib import Path
from pywinauto import Desktop

OUT_FILE = Path(__file__).resolve().parent / "controls_dump.txt"


def main():
    print("Searching for e-CosmoHealth windows...")
    matches = []
    for w in Desktop(backend="uia").windows():
        try:
            t = w.window_text() or ""
            if re.search(r".*e-CosmoHealth.*", t, re.IGNORECASE) and w.is_visible():
                matches.append(w)
        except Exception:
            continue

    if not matches:
        print("[ERROR] No visible e-CosmoHealth window found.")
        input("\nPress Enter to close...")
        return

    chosen = None
    for w in matches:
        t = (w.window_text() or "").lower()
        if "ver." in t or "menu" in t:
            chosen = w
            break
    if chosen is None:
        chosen = matches[0]

    print(f"Connected to: {chosen.window_text()} (out of {len(matches)} matching windows)")
    print("Dumping control tree (this takes a few seconds)...")

    buf = io.StringIO()
    with redirect_stdout(buf):
        chosen.print_control_identifiers(depth=6)

    OUT_FILE.write_text(buf.getvalue(), encoding="utf-8")
    print(f"\nDone! Saved control tree to:\n  {OUT_FILE}")
    print("If anything in ecosmo_auto_entry.py misses a field, share controls_dump.txt with Gemini.")
    input("\nPress Enter to close...")


if __name__ == "__main__":
    main()
