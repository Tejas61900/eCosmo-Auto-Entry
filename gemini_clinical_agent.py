"""
GeminiClinicalAgent (Hybrid Online Fallback — Pure Python Stdlib, Zero Extra Packages)
--------------------------------------------------------------------------------------
Called automatically by ClinicalEntryAgent ONLY when a patient's Provisional Diagnosis
is NOT found in disease_data.json and a Gemini API key is configured (either via
settings.gemini_api_key in disease_data.json or the GEMINI_API_KEY environment variable).

After the doctor reviews and approves the generated entry in the Confirm Save dialog,
cache_approved_disease() saves it into disease_data.json so future patients with that
diagnosis run instantly and offline.
"""

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_GEMINI_TIMEOUT_SEC = 45.0


def get_user_secrets_path() -> Path:
    """Cross-upgrade user profile storage so API key persists across new EXE versions."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "eCosmoAutoEntry" / "user_secrets.json"
    return Path.home() / ".ecosmo_auto_entry" / "user_secrets.json"


def load_persisted_secrets() -> Dict[str, str]:
    """Load saved Gemini API key and model from user profile storage."""
    try:
        sp = get_user_secrets_path()
        if sp.exists():
            data = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "gemini_api_key": str(data.get("gemini_api_key") or "").strip(),
                    "gemini_model": str(data.get("gemini_model") or "").strip(),
                }
    except Exception:
        pass
    return {"gemini_api_key": "", "gemini_model": ""}


def save_persisted_secrets(api_key: str, model_name: Optional[str] = None) -> None:
    """Mirror Gemini API key and working model to user profile storage."""
    try:
        sp = get_user_secrets_path()
        sp.parent.mkdir(parents=True, exist_ok=True)
        existing = load_persisted_secrets()
        if api_key is not None and api_key.strip():
            existing["gemini_api_key"] = api_key.strip()
        if model_name and model_name.strip():
            existing["gemini_model"] = model_name.strip()
        sp.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    except Exception:
        pass


def resolve_api_key(settings: Dict[str, Any]) -> str:
    """Return Gemini API key from settings, persisted user profile, or GEMINI_API_KEY env."""
    key = (settings.get("gemini_api_key") or "").strip()
    if key:
        return key
    persisted = load_persisted_secrets().get("gemini_api_key", "")
    if persisted:
        return persisted
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Safely extract a JSON object from Gemini response text (strips markdown fences if any)."""
    text = (raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


class GeminiClinicalAgent:
    """Generates structured BAMS OPD clinical fields for unknown diagnoses via Gemini REST API."""

    def __init__(self, settings: Dict[str, Any], defaults: Dict[str, Any]):
        self.settings = settings
        self.defaults = defaults
        self.model = (settings.get("gemini_model") or load_persisted_secrets().get("gemini_model") or DEFAULT_GEMINI_MODEL).strip()
        raw_timeout = float(settings.get("gemini_timeout_sec", DEFAULT_GEMINI_TIMEOUT_SEC))
        self.timeout = max(30.0, raw_timeout)

    def is_available(self) -> bool:
        if not self.settings.get("gemini_fallback_enabled", True):
            return False
        return bool(resolve_api_key(self.settings))

    def build_prompt(self, diagnosis: str, department: str, dept_short: str) -> str:
        dept_upper = (department or "").strip().upper()
        short_upper = (dept_short or "").strip().upper()
        is_panchakarma = (dept_upper == "PANCHAKARMA" or short_upper == "PK")

        pk_rules = ""
        others_desc = (
            "UPPERCASE disease-specific local/clinical examination and findings separated by \\r\\n "
            "(e.g. for eye/ENT/dental/systemic exam)"
        )
        if is_panchakarma:
            others_desc = (
                "ASHTAVIDHA PARIKSHA in UPPERCASE separated by \\r\\n with all 8 parameters: "
                "ASHTAVIDHA PARIKSHA:\\r\\nNADI: ...\\r\\nMUTRA: ...\\r\\nMALA: ...\\r\\n"
                "JIHVA: ...\\r\\nSHABDA: ...\\r\\nSPARSHA: ...\\r\\nDRIK: ...\\r\\nAKRITI: ..."
            )
            pk_rules = (
                "- PANCHAKARMA DEPARTMENT RULE (STRICT): Use ONLY classical Ayurvedic Sanskrit/BAMS clinical terms "
                "(NO modern Western medical jargon) across chief_complaints, general_exam_others, and advice "
                "(e.g., Shoola, Stambha, Graha, Shotha, Vata-Kaphaja, Abhyanga, Swedana, Nasya, Basti, Patra Pinda Sweda).\n"
                "- PANCHAKARMA GENERAL EXAM OTHERS (MANDATORY): Must be complete ASHTAVIDHA PARIKSHA "
                "(NADI, MUTRA, MALA, JIHVA, SHABDA, SPARSHA, DRIK, AKRITI) with realistic Ayurvedic findings for this Vyadhi.\n"
                "- PANCHAKARMA ADVICE (MANDATORY): Prescribe 2 specific Panchakarma procedures appropriate for this disease "
                "WITH the exact Ayurvedic oil/kwatha/medicine used, separated by \\r\\n in UPPERCASE, matching this exact hospital format:\n"
                "  STHANIK ABHYANGA WITH KSHEERABALA TAILA\\r\\nSTHANIK NADI SWEDA WITH DASHMOOL KWATH\n"
                "  (e.g., GREEVA BASTI WITH MAHANARAYANA TAILA, PATRA PINDA SWEDA WITH NIRGUNDI PATRA, KATI BASTI WITH SAHACHARADI TAILA, NASYA WITH ANU TAILA, MATRA BASTI WITH DHANWANTARAM TAILA).\n"
            )

        return (
            "You are a BAMS Ayurveda clinical documentation assistant for an Indian Ayurveda hospital OPD.\n"
            f"Department: {department} ({dept_short})\n"
            f"Provisional Diagnosis: {diagnosis}\n\n"
            "Return ONLY a valid JSON object with these exact keys:\n"
            "{\n"
            '  "disease_key": "UPPERCASE_SHORT_KEY",\n'
            '  "chief_complaints": "UPPERCASE concise complaints separated by \\r\\n, ending with duration like SINCE 5 DAYS",\n'
            '  "prescription_template": "DISEASE_NAME ' + dept_short + '",\n'
            '  "advice": "UPPERCASE concise Pathya/Apathya diet & lifestyle advice",\n'
            '  "general_exam": {"Temp": "98", "Pulse": "85", "RR": "20"},\n'
            f'  "general_exam_others": "{others_desc}",\n'
            '  "medicines": [\n'
            '    {"medicine": "TRIPHALA GUGGULU", "dosage": "1-1", "duration": "7 DAY", "qty": "14", "instructions": "WITH LUKEWARM WATER"}\n'
            "  ]\n"
            "}\n"
            "Rules:\n"
            + pk_rules +
            "- Temp, Pulse, RR, and qty MUST be digits only (no units).\n"
            "- Include 2-3 standard, widely stocked classical Ayurvedic formulations in 'medicines' using common hospital names (e.g., TRIPHALA GUGGULU, YOGARAJ GUGGULU, MAHANARAYANA TAILA, TRIPHALA CHURNA, SITOPALADI CHURNA, SUDARSHAN GHANVATI, SHANKHA VATI, PUNARNAVADI MANDURA, MAHATIKTAKA GHRITA).\n"
            "- Use ONLY exact e-CosmoHealth hospital master-list dosages: '1-1' (for twice daily/BD — NEVER write '1-0-1'), '1-1-1' (thrice daily), '1-1 BEFORE FOOD', '10 ML BD', '15ML-BD', '10 ml after food', '10 ml before food', '1tsp bd after food', '1 tsp HS', '10 ML HS'.\n"
            "- Use standard durations (7 DAY, 10 DAY, 15 DAY, 1 MONTH).\n"
            "- Keep chief_complaints realistic, concise (3-5 short lines), matching standard BAMS OPD style.\n"
            "- Do not include markdown fences or any extra commentary."
        )

    def generate_disease_entry(
        self,
        diagnosis: str,
        department: str = "KAUMARABHRITYA",
        dept_short: str = "KB",
    ) -> Tuple[Optional[str], Optional[Dict[str, Any]], str]:
        """
        Call Gemini API for an unknown Provisional Diagnosis.
        Returns (disease_key, disease_entry_dict, match_note) or (None, None, error_reason).
        """
        api_key = resolve_api_key(self.settings)
        if not api_key:
            return None, None, "no_api_key"

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={api_key}"
        )
        payload = {
            "contents": [
                {"parts": [{"text": self.build_prompt(diagnosis, department, dept_short)}]}
            ],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 1024,
                "responseMimeType": "application/json",
            },
        }
        encoded = json.dumps(payload).encode("utf-8")

        body = None
        last_exc: Optional[Exception] = None
        timeouts = [self.timeout, max(self.timeout + 15.0, 60.0)]
        for attempt_idx, attempt_timeout in enumerate(timeouts):
            req = urllib.request.Request(
                url,
                data=encoded,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=attempt_timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in (400, 401, 403, 404):
                    break
                if attempt_idx + 1 < len(timeouts):
                    time.sleep(1.0)
            except (urllib.error.URLError, TimeoutError, socket.timeout, Exception) as exc:
                last_exc = exc
                if attempt_idx + 1 < len(timeouts):
                    time.sleep(1.0)

        if body is None:
            return None, None, f"api_error: {last_exc}"

        try:
            parts = body["candidates"][0]["content"]["parts"]
            raw_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        except Exception:
            return None, None, "empty_response"

        parsed = extract_json_object(raw_text)
        if not parsed or not parsed.get("chief_complaints"):
            return None, None, "invalid_json"

        raw_key = str(parsed.get("disease_key") or diagnosis).strip().upper()
        disease_key = re.sub(r"[^A-Z0-9 ]+", "", raw_key).strip() or "UNKNOWN"

        gen_raw = parsed.get("general_exam") if isinstance(parsed.get("general_exam"), dict) else {}
        def_gen = self.defaults.get("general_exam", {})
        clean_gen = {
            "Temp": re.sub(r"[^0-9]", "", str(gen_raw.get("Temp") or def_gen.get("Temp", "98"))) or "98",
            "Pulse": re.sub(r"[^0-9]", "", str(gen_raw.get("Pulse") or def_gen.get("Pulse", "85"))) or "85",
            "RR": re.sub(r"[^0-9]", "", str(gen_raw.get("RR") or def_gen.get("RR", "20"))) or "20",
        }

        cc = str(parsed["chief_complaints"]).replace("\r\n", "\n").replace("\n", "\r\n").strip()
        tmpl = str(parsed.get("prescription_template") or f"{disease_key} {dept_short}").strip().upper()
        advice = str(parsed.get("advice") or self.defaults.get("advice", "")).strip()

        clean_meds = []
        raw_meds = parsed.get("medicines")
        if isinstance(raw_meds, list):
            for m in raw_meds[:4]:
                if not isinstance(m, dict):
                    continue
                med_name = str(m.get("medicine") or "").strip().upper()
                if not med_name:
                    continue
                clean_meds.append({
                    "medicine": med_name,
                    "dosage": str(m.get("dosage") or "1-1").strip(),
                    "duration": str(m.get("duration") or "7 DAY").strip().upper(),
                    "qty": re.sub(r"[^0-9]", "", str(m.get("qty") or "14")) or "14",
                    "instructions": str(m.get("instructions") or "WITH LUKEWARM WATER").strip().upper(),
                })

        others_exam = str(parsed.get("general_exam_others") or "").replace("\r\n", "\n").replace("\n", "\r\n").strip()

        entry: Dict[str, Any] = {
            "aliases": list({diagnosis.strip().lower(), disease_key.lower()}),
            "chief_complaints": cc,
            "prescription_template": tmpl,
            "advice": advice,
            "general_exam": clean_gen,
            "general_exam_others": others_exam,
            "medicines": clean_meds,
            "_ai_generated": True,
        }
        return disease_key, entry, f"Gemini AI ({self.model}) — REVIEW CAREFULLY"

    def _discover_working_models(self, api_key: str):
        """Query Gemini ListModels API to find available generateContent-capable models on this key."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        req = urllib.request.Request(url, method="GET")
        discovered = []
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for m in data.get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                name = str(m.get("name") or "")
                if "generateContent" in methods and name.startswith("models/"):
                    short = name.split("/", 1)[1]
                    if "gemini" in short.lower():
                        discovered.append(short)
        except Exception:
            pass
        # Prefer stable fast flash models first, then preview flash models, then other gemini models
        def _rank(s: str):
            low = s.lower()
            is_flash = "flash" in low
            is_preview = "preview" in low or "exp" in low
            if is_flash and not is_preview:
                return (0, s)
            if is_flash:
                return (1, s)
            return (2, s)
        discovered.sort(key=_rank)
        return discovered

    def _ping_model(self, model_name: str, api_key: str) -> Tuple[bool, int, str]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={api_key}"
        )
        payload = {"contents": [{"parts": [{"text": "Reply with OK"}]}]}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                txt = data["candidates"][0]["content"]["parts"][0].get("text", "").strip()
                return True, 200, txt[:40]
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                err_body = json.loads(exc.read().decode("utf-8"))
                detail = err_body.get("error", {}).get("message", "")
            except Exception:
                pass
            return False, exc.code, detail or str(exc)
        except Exception as exc:
            return False, 0, str(exc)

    def test_connection(self) -> Tuple[bool, str]:
        """
        Verify the configured Gemini API key works.
        If the default model returns HTTP 404, automatically discovers and selects
        the best available Flash model on this API key via ListModels.
        """
        api_key = resolve_api_key(self.settings)
        if not api_key:
            return False, "No API key configured."

        candidates = [self.model, "gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
        seen = set()
        ordered = []
        for c in candidates:
            if c and c not in seen:
                seen.add(c)
                ordered.append(c)

        last_err = ""
        for m in ordered:
            ok, code, msg = self._ping_model(m, api_key)
            if ok:
                self.model = m
                return True, f"Connected ({m}): {msg}"
            last_err = f"HTTP {code}: {msg}" if code else msg
            if code in (400, 401, 403):
                return False, f"API key rejected ({last_err})"

        # Auto-discover models available on this exact key
        discovered = self._discover_working_models(api_key)
        for m in discovered[:6]:
            if m in seen:
                continue
            ok, code, msg = self._ping_model(m, api_key)
            if ok:
                self.model = m
                return True, f"Connected ({m}): {msg}"
            last_err = f"HTTP {code}: {msg}" if code else msg

        return False, f"Connection failed ({last_err})"


def save_api_key_to_config(config_path: Path, api_key: str, model_name: Optional[str] = None) -> bool:
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        settings = data.setdefault("settings", {})
        if api_key is not None:
            settings["gemini_api_key"] = api_key.strip()
        if model_name:
            settings["gemini_model"] = model_name.strip()
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        save_persisted_secrets(api_key, model_name)
        return True
    except Exception:
        return False


def cache_approved_disease(config_path: Path, disease_key: str, entry: Dict[str, Any]) -> bool:
    """Persist a doctor-approved AI-generated disease into disease_data.json for instant offline reuse."""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        diseases = data.setdefault("diseases", {})
        if disease_key in diseases:
            return False
        clean_entry = {k: v for k, v in entry.items() if not k.startswith("_")}
        diseases[disease_key] = clean_entry
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False
