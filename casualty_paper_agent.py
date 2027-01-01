"""
Casualty Written OPD Paper Agent (v3.5.0)
-----------------------------------------
Handles written Casualty OPD paper intake (pasted text or JPG/PNG photos via
Gemini Vision OCR + deterministic offline text parser), strict patient name
matching (exact, middle-initial, reordered, and guarded fuzzy typo matching),
and field-merging into the standard e-CosmoHealth clinical entry schema.

Zero extra third-party dependencies — pure Python standard library only.
Isolated strictly to CASUALTY department runs (zero impact on other departments).
"""

import base64
import difflib
import json
from pathlib import Path
import re
import socket
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from gemini_clinical_agent import (
    DEFAULT_GEMINI_MODEL,
    extract_json_object,
    resolve_api_key,
)


HONORIFIC_TOKENS = {
    "MR",
    "MRS",
    "MS",
    "MISS",
    "SMT",
    "SHRI",
    "SHREE",
    "DR",
    "MASTER",
    "MAST",
    "BABY",
    "KU",
    "KUM",
    "KUMARI",
    "SOU",
    "SAU",
    "PT",
    "PATIENT",
    "NAME",
}

GEMINI_PAPER_SYSTEM_PROMPT = (
    "You are a clinical medical transcription assistant for an Indian hospital Casualty OPD.\n"
    "Extract structured patient data from the provided written OPD paper text or photo.\n"
    "A single input may contain ONE or MULTIPLE patients.\n"
    "Return ONLY valid JSON with this exact root structure:\n"
    "{\n"
    '  "patients": [\n'
    "    {\n"
    '      "patient_name": "FULL PATIENT NAME IN UPPERCASE",\n'
    '      "provisional_diagnosis": "PROVISIONAL DIAGNOSIS IN UPPERCASE",\n'
    '      "chief_complaints": "MULTILINE CHIEF COMPLAINTS",\n'
    '      "history": "HISTORY OF PRESENT ILLNESS (OR EMPTY STRING)",\n'
    '      "general_exam": {\n'
    '        "BP": "120/80",\n'
    '        "Temp": "98",\n'
    '        "Pulse": "84",\n'
    '        "RR": "20",\n'
    '        "SPO2": "98",\n'
    '        "Others": "OTHER GENERAL EXAM FINDINGS OR EMPTY"\n'
    "      },\n"
    '      "systemic_exam": {\n'
    '        "CVS": "S1S2 CLEAR",\n'
    '        "CNS": "CONSCIOUS AND ORIENTED",\n'
    '        "RS": "AEBE CLEAR",\n'
    '        "PA": "SOFT ABD"\n'
    "      },\n"
    '      "medicines": [\n'
    "        {\n"
    '          "medicine": "MEDICINE NAME IN UPPERCASE",\n'
    '          "dosage": "1-0-1 OR 1-1 OR 1-1-1",\n'
    '          "duration": "5",\n'
    '          "qty": "10",\n'
    '          "instructions": "AFTER FOOD"\n'
    "        }\n"
    "      ],\n"
    '      "advice": "ADVICE TEXT OR EMPTY"\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "Rules:\n"
    "- Preserve exact patient name as written (strip Mr/Mrs/Smt/Shri prefixes).\n"
    "- Leave any unreadable or absent field as empty string \"\" (never invent vitals or medicines).\n"
    "- For dosage, normalize BD/twice daily to '1-1', TDS to '1-1-1', OD to '1-0-0', HS to '0-0-1'.\n"
    "- For instructions/anupana, ALWAYS translate Ayurvedic/regional/clinical shorthand to standard e-CosmoHealth English terms: Su. Ushna / Koshna Jala / Sukhoshna Jala / Ushnodaka -> LUKEWARM WATER, Dugdha / Ksheera -> WITH MILK, Madhu -> WITH HONEY, Ghrita -> WITH GHEE, Pragbhakta / Abhakta / AC -> BEFORE FOOD, Pashchatbhakta / PC -> AFTER FOOD, Ratri / HS -> AT BED TIME, Lepa / Bahya / LA -> LOCAL APPLICATION.\n"
    "- Return JSON only, no markdown fences or commentary."
)


def normalize_patient_name(name: str) -> str:
    """Uppercase, strip punctuation and leading honorifics, collapse spaces."""
    cleaned = re.sub(r"[^A-Za-z0-9\s]", " ", str(name or "")).upper()
    raw_tokens = [tok for tok in cleaned.split() if tok]
    tokens: List[str] = []
    for idx, tok in enumerate(raw_tokens):
        if idx == 0 and tok in HONORIFIC_TOKENS:
            continue
        if idx == 1 and not tokens and tok in HONORIFIC_TOKENS:
            continue
        tokens.append(tok)
    return " ".join(tokens).strip()


def tokenize_patient_name(name: str) -> List[str]:
    norm = normalize_patient_name(name)
    return [tok for tok in norm.split() if tok]


def _token_sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _score_name_pair(ecosmo_name: str, paper_name: str) -> Tuple[float, str]:
    """
    Compute strict similarity between an e-CosmoHealth patient name and a paper name.
    Handles:
      - Exact normalized match (1.0)
      - Missing middle initial / middle name (e.g. RAHUL D SHIROLE <-> RAHUL SHIROLE) (0.95)
      - Reordered first/last name (e.g. SHIROLE RAHUL <-> RAHUL SHIROLE) (0.92)
      - Minor OCR / spelling typos with strict first AND last token guard (>= 0.80 each)
    Strictly rejects unrelated names sharing only one token (e.g. RAHUL PATIL vs RAHUL SHIROLE).
    """
    norm_a = normalize_patient_name(ecosmo_name)
    norm_b = normalize_patient_name(paper_name)
    if not norm_a or not norm_b:
        return 0.0, ""
    if norm_a == norm_b:
        return 1.0, "exact"

    toks_a = norm_a.split()
    toks_b = norm_b.split()

    # Single-token edge case: require near-exact match and length >= 4
    if len(toks_a) == 1 or len(toks_b) == 1:
        if len(toks_a) == 1 and len(toks_b) == 1 and min(len(toks_a[0]), len(toks_b[0])) >= 4:
            sim = _token_sim(toks_a[0], toks_b[0])
            return (sim, "single-token") if sim >= 0.90 else (0.0, "")
        return 0.0, ""

    first_a, last_a = toks_a[0], toks_a[-1]
    first_b, last_b = toks_b[0], toks_b[-1]

    # Direct first+last alignment (allows missing/expanded middle name or initial)
    direct_first = _token_sim(first_a, first_b)
    direct_last = _token_sim(last_a, last_b)

    # Check middle-initial/middle-name compatibility when both have middle tokens
    mid_a = toks_a[1:-1]
    mid_b = toks_b[1:-1]
    middle_conflict = False
    if mid_a and mid_b:
        ma = mid_a[0]
        mb = mid_b[0]
        if ma != mb and not (len(ma) == 1 and mb.startswith(ma)) and not (len(mb) == 1 and ma.startswith(mb)):
            if _token_sim(ma, mb) < 0.75:
                middle_conflict = True

    if direct_first == 1.0 and direct_last == 1.0 and not middle_conflict:
        return 0.95, "middle-name"

    # Reordered first/last name (e.g. "SHIROLE RAHUL" vs "RAHUL D SHIROLE")
    rev_first = _token_sim(first_a, last_b)
    rev_last = _token_sim(last_a, first_b)
    if rev_first == 1.0 and rev_last == 1.0:
        return 0.92, "reordered"

    # Fuzzy typo match — MUST satisfy >= 0.80 on BOTH first and last tokens (no single-token false positives)
    best_score = 0.0
    best_note = ""
    if direct_first >= 0.80 and direct_last >= 0.80 and not middle_conflict:
        avg_fl = (direct_first + direct_last) / 2.0
        full_ratio = difflib.SequenceMatcher(None, f"{first_a} {last_a}", f"{first_b} {last_b}").ratio()
        score = round(0.6 * avg_fl + 0.4 * full_ratio, 4)
        if score > best_score:
            best_score = score
            best_note = "fuzzy"

    if rev_first >= 0.85 and rev_last >= 0.85:
        score = round(((rev_first + rev_last) / 2.0) * 0.94, 4)
        if score > best_score:
            best_score = score
            best_note = "fuzzy-reordered"

    return best_score, best_note


def match_patient_name(
    ecosmo_name: str,
    records: List[Dict[str, Any]],
    min_score: float = 0.84,
) -> Optional[Tuple[Dict[str, Any], float, str]]:
    """
    Find the single best matching Casualty paper record for `ecosmo_name`.
    Returns (record, score, match_note) or None if no confident unique match exists.
    Rejects ambiguous ties (top_score - second_score < 0.08).
    """
    if not ecosmo_name or not records:
        return None

    scored: List[Tuple[float, str, Dict[str, Any]]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        paper_name = str(rec.get("patient_name") or "").strip()
        if not paper_name:
            continue
        score, note = _score_name_pair(ecosmo_name, paper_name)
        if score >= min_score:
            scored.append((score, note, rec))

    if not scored:
        return None

    scored.sort(key=lambda item: item[0], reverse=True)
    top_score, top_note, top_rec = scored[0]
    if len(scored) >= 2:
        second_score = scored[1][0]
        if (top_score - second_score) < 0.08:
            # Ambiguous tie between two different paper records -> refuse to guess
            return None

    return top_rec, round(top_score, 3), top_note



def normalize_instruction_shorthand(raw_text: str) -> str:
    """Normalize Ayurvedic/clinical shorthand (e.g. Su. Ushna / Koshna Jala) to e-CosmoHealth master-list form."""
    txt = str(raw_text or "").strip()
    if not txt:
        return "AFTER FOOD"
    low = re.sub(r"\s+", " ", txt.lower()).strip()
    mapping = [
        (("sukhoshna", "sukoshna", "su. ushna", "su.ushna", "su ushna", "koshna", "koshan", "ushnodaka", "ushna jal", "lukewarm", "warm water", "komat pani", "garam pani"), "LUKEWARM WATER"),
        (("dugdha", "ksheera", "kshira", "dudh", "milk"), "WITH MILK"),
        (("madhu", "shahad", "honey"), "WITH HONEY"),
        (("ghrita", "ghrut", "ghee"), "WITH GHEE"),
        (("pragbhakta", "abhakta", "nirahar", "empty stomach", "before food", "before meal", "a.c."), "BEFORE FOOD"),
        (("pashchatbhakta", "adhobhakta", "after food", "after meal", "p.c."), "AFTER FOOD"),
        (("nishi", "ratrou", "ratri", "bed time", "bedtime", "at night", "h.s."), "AT BED TIME"),
        (("lepa", "bahya", "local application", "apply locally", "external", "l/a"), "LOCAL APPLICATION"),
        (("gandusha", "kavala", "gargle"), "FOR GARGLE"),
    ]
    for keys, canonical in mapping:
        for k in keys:
            if k in low:
                return canonical
    return txt.upper()

def normalize_casualty_record(raw: Dict[str, Any], source: str = "text") -> Dict[str, Any]:
    """Normalize a parsed Casualty OPD paper dict into canonical schema."""
    if not isinstance(raw, dict):
        raw = {}

    raw_gen = raw.get("general_exam") if isinstance(raw.get("general_exam"), dict) else {}
    raw_sys = raw.get("systemic_exam") if isinstance(raw.get("systemic_exam"), dict) else {}
    raw_meds = raw.get("medicines") if isinstance(raw.get("medicines"), list) else []

    clean_meds: List[Dict[str, str]] = []
    for med in raw_meds:
        if isinstance(med, str) and med.strip():
            clean_meds.append({
                "medicine": med.strip().upper(),
                "dosage": "1-1",
                "duration": "5",
                "qty": "10",
                "instructions": "AFTER FOOD",
            })
        elif isinstance(med, dict):
            m_name = str(med.get("medicine") or med.get("name") or "").strip().upper()
            if not m_name:
                continue
            clean_meds.append({
                "medicine": m_name,
                "dosage": str(med.get("dosage") or med.get("dose") or "1-1").strip(),
                "duration": re.sub(r"[^0-9]", "", str(med.get("duration") or "5")) or "5",
                "qty": re.sub(r"[^0-9]", "", str(med.get("qty") or "10")) or "10",
                "instructions": normalize_instruction_shorthand(str(med.get("instructions") or "AFTER FOOD")),
            })

    patient_name = normalize_patient_name(str(raw.get("patient_name") or raw.get("name") or ""))
    diagnosis = str(raw.get("provisional_diagnosis") or raw.get("diagnosis") or "").strip().upper()
    cc = str(raw.get("chief_complaints") or raw.get("cc") or "").strip()
    history = str(raw.get("history") or raw.get("hpi") or "").strip()
    advice = str(raw.get("advice") or "").strip()

    general_exam = {
        "BP": str(raw_gen.get("BP") or raw_gen.get("bp") or "").strip(),
        "Temp": str(raw_gen.get("Temp") or raw_gen.get("temp") or "").strip(),
        "Pulse": str(raw_gen.get("Pulse") or raw_gen.get("pulse") or "").strip(),
        "RR": str(raw_gen.get("RR") or raw_gen.get("rr") or "").strip(),
        "SPO2": str(raw_gen.get("SPO2") or raw_gen.get("spo2") or "").strip(),
        "Others": str(raw_gen.get("Others") or raw_gen.get("others") or raw.get("general_exam_others") or "").strip(),
    }
    systemic_exam = {
        "CVS": str(raw_sys.get("CVS") or raw_sys.get("cvs") or "").strip(),
        "CNS": str(raw_sys.get("CNS") or raw_sys.get("cns") or "").strip(),
        "RS": str(raw_sys.get("RS") or raw_sys.get("rs") or "").strip(),
        "PA": str(raw_sys.get("PA") or raw_sys.get("pa") or "").strip(),
    }

    return {
        "patient_name": patient_name,
        "provisional_diagnosis": diagnosis,
        "chief_complaints": cc,
        "history": history,
        "general_exam": general_exam,
        "systemic_exam": systemic_exam,
        "medicines": clean_meds,
        "advice": advice,
        "source": str(raw.get("source") or source),
        "match_status": str(raw.get("match_status") or "PENDING"),
    }


def _parse_single_block_offline(block: str) -> Optional[Dict[str, Any]]:
    """Deterministic offline parser for structured/semi-structured pasted OPD paper text."""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if not lines:
        return None

    rec: Dict[str, Any] = {
        "patient_name": "",
        "provisional_diagnosis": "",
        "chief_complaints": "",
        "history": "",
        "general_exam": {"BP": "", "Temp": "", "Pulse": "", "RR": "", "SPO2": "", "Others": ""},
        "systemic_exam": {"CVS": "", "CNS": "", "RS": "", "PA": ""},
        "medicines": [],
        "advice": "",
    }

    section = ""
    cc_lines: List[str] = []
    hist_lines: List[str] = []
    adv_lines: List[str] = []
    med_lines: List[str] = []

    for line in lines:
        low = line.lower()

        m_name = re.match(r"^(?:patient\s*name|pt\.?\s*name|name)\s*[:\-]\s*(.+)$", line, re.IGNORECASE)
        if m_name:
            rec["patient_name"] = m_name.group(1).strip()
            section = ""
            continue

        m_diag = re.match(r"^(?:provisional\s*diagnosis|diagnosis|dx|diag)\s*[:\-]\s*(.+)$", line, re.IGNORECASE)
        if m_diag:
            rec["provisional_diagnosis"] = m_diag.group(1).strip()
            section = ""
            continue

        m_cc = re.match(r"^(?:chief\s*complaints?|c/o|complaints?)\s*[:\-]?\s*(.*)$", line, re.IGNORECASE)
        if m_cc and (":" in line or "-" in line or low.startswith("c/o") or low.startswith("chief complaint")):
            if m_cc.group(1).strip():
                cc_lines.append(m_cc.group(1).strip())
            section = "cc"
            continue

        m_hpi = re.match(r"^(?:history|hpi|h/o)\s*[:\-]?\s*(.*)$", line, re.IGNORECASE)
        if m_hpi and (":" in line or "-" in line or low.startswith("h/o") or low.startswith("history")):
            if m_hpi.group(1).strip():
                hist_lines.append(m_hpi.group(1).strip())
            section = "history"
            continue

        m_rx = re.match(r"^(?:rx|medicines?|treatment|prescription)\s*[:\-]?\s*(.*)$", line, re.IGNORECASE)
        if m_rx and (":" in line or "-" in line or low in ("rx", "medicines", "treatment", "prescription")):
            if m_rx.group(1).strip():
                med_lines.append(m_rx.group(1).strip())
            section = "rx"
            continue

        m_adv = re.match(r"^(?:advice|adv)\s*[:\-]\s*(.*)$", line, re.IGNORECASE)
        if m_adv:
            if m_adv.group(1).strip():
                adv_lines.append(m_adv.group(1).strip())
            section = "advice"
            continue

        # Inline vitals extraction (BP, Temp, Pulse, RR, SPO2)
        vital_hit = False
        bp_m = re.search(r"\bBP\s*[:=\-]?\s*(\d{2,3}\s*/\s*\d{2,3})", line, re.IGNORECASE)
        if bp_m:
            rec["general_exam"]["BP"] = bp_m.group(1).replace(" ", "")
            vital_hit = True
        temp_m = re.search(r"\b(?:Temp|T)\s*[:=\-]?\s*(\d{2,3}(?:\.\d+)?)", line, re.IGNORECASE)
        if temp_m:
            rec["general_exam"]["Temp"] = temp_m.group(1).split(".")[0]
            vital_hit = True
        pulse_m = re.search(r"\b(?:Pulse|PR|P)\s*[:=\-]?\s*(\d{2,3})", line, re.IGNORECASE)
        if pulse_m:
            rec["general_exam"]["Pulse"] = pulse_m.group(1)
            vital_hit = True
        rr_m = re.search(r"\bRR\s*[:=\-]?\s*(\d{1,2})", line, re.IGNORECASE)
        if rr_m:
            rec["general_exam"]["RR"] = rr_m.group(1)
            vital_hit = True
        spo2_m = re.search(r"\bSPO2\s*[:=\-]?\s*(\d{2,3})", line, re.IGNORECASE)
        if spo2_m:
            rec["general_exam"]["SPO2"] = spo2_m.group(1)
            vital_hit = True
        if vital_hit:
            continue

        # Systemic exam inline extraction
        sys_hit = False
        for key in ("CVS", "CNS", "RS", "PA"):
            sm = re.match(rf"^{key}\s*[:=\-]\s*(.+)$", line, re.IGNORECASE)
            if sm:
                rec["systemic_exam"][key] = sm.group(1).strip().upper()
                sys_hit = True
                break
        if sys_hit:
            continue

        # Append to current open section
        if section == "cc":
            cc_lines.append(line)
        elif section == "history":
            hist_lines.append(line)
        elif section == "advice":
            adv_lines.append(line)
        elif section == "rx":
            med_lines.append(line)
        elif re.match(r"^(?:tab\.?|cap\.?|syp\.?|inj\.?|churna|vati|ghrita|\d+[\.\)])\s+", line, re.IGNORECASE):
            med_lines.append(line)

    rec["chief_complaints"] = "\n".join(cc_lines).strip()
    rec["history"] = "\n".join(hist_lines).strip()
    rec["advice"] = "\n".join(adv_lines).strip()

    for mline in med_lines:
        clean_m = re.sub(r"^\d+[\.\)]\s*", "", mline).strip()
        if not clean_m:
            continue
        dosage = "1-1"
        dm = re.search(r"\b(\d-\d(?:-\d)?|BD|TDS|OD|SOS)\b", clean_m, re.IGNORECASE)
        if dm:
            raw_d = dm.group(1).upper()
            if raw_d == "BD":
                dosage = "1-1"
            elif raw_d == "TDS":
                dosage = "1-1-1"
            elif raw_d == "OD":
                dosage = "1-0-0"
            else:
                dosage = raw_d
            clean_m = (clean_m[:dm.start()] + clean_m[dm.end():]).strip(" ,|-")

        dur = "5"
        dur_m = re.search(r"(?:x|for)?\s*(\d{1,2})\s*(?:days?|d)\b", clean_m, re.IGNORECASE)
        if dur_m:
            dur = dur_m.group(1)
            clean_m = (clean_m[:dur_m.start()] + clean_m[dur_m.end():]).strip(" ,|-")

        # Extract inline anupana / instruction phrase (e.g. "with Koshna Jala", "before food")
        instr = "AFTER FOOD"
        im = re.search(r"\b(?:with|anupan[a]?|before\s+food|after\s+food|sukhoshna|koshna|su\.?\s*ushna|ushnodak[a]?|lukewarm|warm\s+water|madhu|dugdha|ghrita|lepa|at\s+night|bed\s*time)\b.*$", clean_m, re.IGNORECASE)
        if im:
            instr = normalize_instruction_shorthand(im.group(0))
            clean_m = clean_m[:im.start()].strip(" ,|-")

        # Keep clean medicine name
        med_name = re.sub(r"\s{2,}", " ", clean_m).strip(" ,|-").upper()
        if med_name:
            rec["medicines"].append({
                "medicine": med_name,
                "dosage": dosage,
                "duration": dur,
                "qty": "10",
                "instructions": instr,
            })

    if not rec["patient_name"] and not rec["provisional_diagnosis"] and not rec["chief_complaints"]:
        return None
    return normalize_casualty_record(rec, source="text-offline")


def _parse_opd_paper_text_offline(text: str) -> List[Dict[str, Any]]:
    """Split pasted text into one or more patient blocks and parse deterministically."""
    if not text or not text.strip():
        return []
    # Split on horizontal separators or repeated Patient Name headers
    chunks = re.split(r"(?:\n\s*---+\s*\n|\n(?=(?:patient\s*name|pt\.?\s*name|name)\s*[:\-]))", text.strip(), flags=re.IGNORECASE)
    results: List[Dict[str, Any]] = []
    for chunk in chunks:
        parsed = _parse_single_block_offline(chunk)
        if parsed and parsed.get("patient_name"):
            results.append(parsed)
    return results


def _call_gemini_paper_api(parts: List[Dict[str, Any]], settings: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
    """Call Gemini REST API with text or inline_data image parts."""
    api_key = resolve_api_key(settings)
    if not api_key:
        return [], "no Gemini API key configured"

    model = str(settings.get("gemini_model") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    timeout = float(settings.get("gemini_timeout_sec", 45.0))
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    payload = {
        "systemInstruction": {"parts": [{"text": GEMINI_PAPER_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return [], f"Gemini HTTP {exc.code}"
    except (urllib.error.URLError, socket.timeout, OSError) as exc:
        return [], f"network error: {exc}"

    try:
        body_json = json.loads(raw_body)
        candidates = body_json.get("candidates") or []
        if not candidates:
            return [], "empty Gemini candidates"
        cand_parts = candidates[0].get("content", {}).get("parts") or []
        text_out = "".join(str(p.get("text") or "") for p in cand_parts).strip()
        parsed_obj = extract_json_object(text_out)
        if not isinstance(parsed_obj, dict):
            return [], "invalid JSON response from Gemini"
        patients = parsed_obj.get("patients")
        if not isinstance(patients, list):
            if parsed_obj.get("patient_name"):
                patients = [parsed_obj]
            else:
                return [], "no patients list in Gemini response"
        return [p for p in patients if isinstance(p, dict)], "ok"
    except Exception as exc:
        return [], f"parse error: {exc}"


def parse_opd_paper_text(
    text: str,
    settings: Optional[Dict[str, Any]] = None,
    use_ai: bool = True,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Parse pasted Casualty OPD paper text (1 or multiple patients).
    Uses Gemini AI when available and enabled; automatically falls back to
    deterministic offline regex parsing so it works even offline.
    """
    settings = settings or {}
    if not text or not text.strip():
        return [], "empty text"

    if use_ai and resolve_api_key(settings):
        raw_patients, note = _call_gemini_paper_api(
            [{"text": f"Extract all patients from this Casualty OPD paper text:\n\n{text.strip()}"}],
            settings,
        )
        if raw_patients:
            normalized = [normalize_casualty_record(p, source="text-ai") for p in raw_patients]
            normalized = [r for r in normalized if r.get("patient_name")]
            if normalized:
                return normalized, f"Parsed {len(normalized)} patient(s) via Gemini AI"

    offline = _parse_opd_paper_text_offline(text)
    if offline:
        return offline, f"Parsed {len(offline)} patient(s) via offline text parser"
    return [], "Could not detect any patient records in pasted text (include 'Patient Name: ...')"


def parse_opd_paper_image(
    image_path: str,
    settings: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Parse a written Casualty OPD paper photo (.jpg/.jpeg/.png) via Gemini Vision OCR.
    """
    settings = settings or {}
    path = Path(image_path)
    if not path.exists():
        return [], f"Image file not found: {image_path}"

    ext = path.suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    try:
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError as exc:
        return [], f"Could not read image: {exc}"

    parts = [
        {"text": "Transcribe and extract all structured patient OPD data from this written Casualty OPD paper photo."},
        {"inline_data": {"mime_type": mime, "data": b64}},
    ]
    raw_patients, note = _call_gemini_paper_api(parts, settings)
    if not raw_patients:
        return [], f"Image OCR failed ({note})"

    normalized = [normalize_casualty_record(p, source=f"photo:{path.name}") for p in raw_patients]
    normalized = [r for r in normalized if r.get("patient_name")]
    if not normalized:
        return [], f"No patient name detected in {path.name}"
    return normalized, f"Extracted {len(normalized)} patient(s) from {path.name}"


def build_casualty_disease_entry(
    paper_record: Dict[str, Any],
    defaults: Optional[Dict[str, Any]] = None,
    kb_entry: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any], str]:
    """
    Merge a matched Casualty written OPD paper into the standard `disease_entry` format.
    Strict precedence:
      1. Non-empty value from written OPD paper
      2. Optional matched disease_data.json entry (for missing secondary fields)
      3. Standard defaults
    """
    defaults = defaults or {}
    kb_entry = kb_entry or {}
    rec = normalize_casualty_record(paper_record)

    diag = rec.get("provisional_diagnosis") or str(kb_entry.get("provisional_diagnosis") or "").strip().upper()
    if not diag:
        diag = "CASUALTY OPD"

    cc = rec.get("chief_complaints") or str(kb_entry.get("chief_complaints") or "").strip()
    history = rec.get("history") or cc

    # Vitals merge: paper non-empty -> kb -> defaults
    default_gen = defaults.get("general_exam", {}) if isinstance(defaults.get("general_exam"), dict) else {}
    kb_gen = kb_entry.get("general_exam", {}) if isinstance(kb_entry.get("general_exam"), dict) else {}
    paper_gen = rec.get("general_exam", {}) if isinstance(rec.get("general_exam"), dict) else {}
    merged_gen: Dict[str, str] = {}
    for k in ("BP", "Temp", "Pulse", "RR", "SPO2"):
        val = str(paper_gen.get(k) or "").strip()
        if not val:
            val = str(kb_gen.get(k) or "").strip()
        if not val:
            val = str(default_gen.get(k) or "").strip()
        merged_gen[k] = val

    others_exam = str(paper_gen.get("Others") or kb_entry.get("general_exam_others") or "").strip()

    # Systemic exam merge: paper non-empty -> defaults
    default_sys = defaults.get("systemic_exam", {}) if isinstance(defaults.get("systemic_exam"), dict) else {}
    paper_sys = rec.get("systemic_exam", {}) if isinstance(rec.get("systemic_exam"), dict) else {}
    merged_sys: Dict[str, str] = {}
    for k in ("CVS", "CNS", "RS", "PA"):
        val = str(paper_sys.get(k) or "").strip()
        if not val:
            val = str(default_sys.get(k) or "").strip()
        merged_sys[k] = val

    advice = rec.get("advice") or str(kb_entry.get("advice") or "").strip() or str(defaults.get("advice") or "").strip()
    meds = rec.get("medicines") or list(kb_entry.get("medicines") or [])

    entry: Dict[str, Any] = {
        "provisional_diagnosis": diag,
        "chief_complaints": cc,
        "history": history,
        "general_exam": merged_gen,
        "general_exam_others": others_exam,
        "systemic_exam": merged_sys,
        "advice": advice,
        "medicines": meds,
        "prescription_template": f"{diag} CA",
        "_casualty_paper": True,
        "_patient_name": rec.get("patient_name", ""),
    }
    return diag, entry, f"Casualty Paper ({rec.get('patient_name', 'matched')})"
