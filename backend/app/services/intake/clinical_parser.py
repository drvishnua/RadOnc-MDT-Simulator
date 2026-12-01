"""Deterministic-first + optional hybrid LLM clinical intake parser (INT-00)."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import OLLAMA_BASE_URL, OLLAMA_MODEL
from app.schemas import SyntheticCase
from app.services.intake.phi_guard import detect_phi
from app.services.intake.safety_flags import detect_safety_flags
from app.services.staging.clinical_normalizer import normalize_clinical_text

_AGE_RE = re.compile(
    r"\b(\d{1,3})\s{0,2}(?:-|\s)?(?:year|yr)s?[ -]old\b|\b(\d{1,2})\s{0,1}(?:M|F)\b",
    re.IGNORECASE,
)
_ECOG_RE = re.compile(r"\becog\s{0,2}(?:ps|performance\s{1,2}status)?\s{0,2}[:=]?\s{0,2}([0-4])\b", re.IGNORECASE)
_KPS_RE = re.compile(r"\b(?:karnofsky\s{1,2}performance\s{1,2}status|karnofsky|kps)\s{0,2}[:=]?\s{0,2}(100|[1-9]0)\b", re.IGNORECASE)
_ALLERGY_NEG_RE = re.compile(
    r"\b(?:nkda|no\s+known\s+(?:drug\s+)?allergies|no\s+drug\s+allergies)\b",
    re.IGNORECASE,
)
_ALLERGY_POS_RE = re.compile(
    r"\ballerg(?:ic|y)\s+to\s+([A-Za-z0-9 ,/-]{2,60}?)(?=[.;,\n]|$)",
    re.IGNORECASE,
)
_PRIOR_TX_NEG_RE = re.compile(
    r"\b(?:no\s+prior\s+(?:cancer[- ]directed\s+)?(?:treatment|rt|radiotherapy|radiation)|treatment[- ]naive|untreated)\b",
    re.IGNORECASE,
)
_COMORB_NEG_RE = re.compile(
    r"\b(?:no\s+(?:known\s+)?comorbidit(?:y|ies)|nil\s+comorbidit(?:y|ies))\b",
    re.IGNORECASE,
)

_SITE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("breast", "Breast"),
    ("nsclc", "Lung (NSCLC)"),
    ("sclc", "Lung (SCLC)"),
    ("lung", "Lung (NSCLC)"),
    ("rectum", "Rectum"),
    ("rectal", "Rectum"),
    ("colon", "Colon"),
    ("colorectal", "Colorectal"),
    ("cervix", "Cervix"),
    ("cervical", "Cervix"),
    ("endometrium", "Endometrium"),
    ("endometrial", "Endometrium"),
    ("prostate", "Prostate"),
    ("oropharynx", "Oropharynx"),
    ("tonsil", "Oropharynx (Tonsil)"),
    ("base of tongue", "Oropharynx (Base of Tongue)"),
    ("oral cavity", "Oral Cavity"),
    ("tongue", "Oral Cavity (Tongue)"),
    ("larynx", "Larynx"),
    ("esophagus", "Esophagus"),
    ("esophageal", "Esophagus"),
    ("pancreas", "Pancreas"),
    ("pancreatic", "Pancreas"),
    ("glioblastoma", "Brain (CNS)"),
    ("medulloblastoma", "Medulloblastoma"),
    ("wilms", "Wilms Tumor"),
    ("neuroblastoma", "Neuroblastoma"),
    ("bladder", "Urinary Bladder"),
    ("kidney", "Kidney (RCC)"),
)

_HISTOLOGY_PATTERNS: tuple[str, ...] = (
    "invasive ductal carcinoma",
    "invasive lobular carcinoma",
    "squamous cell carcinoma",
    "adenocarcinoma",
    "glioblastoma",
    "small cell carcinoma",
    "urothelial carcinoma",
    "clear cell renal cell carcinoma",
    "merkel cell carcinoma",
    "thymic carcinoma",
    "pleural mesothelioma",
)

_COMORBIDITY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:type\s{1,2}2\s+diabetes(?:\s+mellitus)?|t2dm|diabetes\s+mellitus|dm)\b", "Type 2 diabetes mellitus"),
    (r"\b(?:hypertension|htn|shtn)\b", "Hypertension"),
    (r"\b(?:coronary\s+artery\s+disease|cad|ihd)\b", "Coronary artery disease"),
    (r"\b(?:chronic\s+kidney\s+disease|ckd)\b", "Chronic kidney disease"),
    (r"\b(?:copd|chronic\s+obstructive\s+pulmonary\s+disease)\b", "COPD"),
    (r"\bhypothyroidism\b", "Hypothyroidism"),
)

_MED_KEYWORDS: tuple[str, ...] = (
    "metformin",
    "amlodipine",
    "aspirin",
    "atorvastatin",
    "insulin",
    "dexamethasone",
    "levetiracetam",
    "warfarin",
    "clopidogrel",
    "telmisartan",
)

_PRIOR_TX_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("wide local excision", "Wide local excision"),
    ("modified radical mastectomy", "Modified radical mastectomy"),
    ("breast-conserving surgery", "Breast-conserving surgery"),
    ("total abdominal hysterectomy", "Total abdominal hysterectomy"),
    ("low anterior resection", "Low anterior resection"),
    ("abdominoperineal resection", "Abdominoperineal resection"),
    ("neoadjuvant chemotherapy", "Neoadjuvant chemotherapy"),
    ("prior radiotherapy", "Prior radiotherapy"),
    ("previous radiotherapy", "Prior radiotherapy"),
    ("prior radiation", "Prior radiotherapy"),
)

_GOAL_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("organ preservation", "Organ preservation"),
    ("breast conservation", "Breast conservation"),
    ("curative", "Curative-intent therapy"),
    ("symptom palliation", "Symptom palliation"),
    ("palliative", "Symptom control / palliation"),
)


def _extract_llm_missing_fields(raw_text: str, missing_fields: list[str]) -> dict[str, Any]:
    if not missing_fields:
        return {}
    prompt = (
        "Extract ONLY explicitly stated clinical values from the note below for these fields: "
        + ", ".join(missing_fields)
        + ". Return JSON object with only fields explicitly present in the text; omit unreported fields. "
        "Never invent values.\n\nNote:\n"
        + raw_text[:3000]
    )
    try:
        from app.services.llm.router import generate_structured_sync
        from app.services.llm.settings_store import resolve_tier_route

        if resolve_tier_route("intake_parser").get("provider") != "ollama":
            from pydantic import BaseModel, ConfigDict

            class _IntakeFieldsEnvelope(BaseModel):
                model_config = ConfigDict(extra="allow")

            model_obj, _ = generate_structured_sync(
                "intake_parser",
                prompt,
                _IntakeFieldsEnvelope,
                temperature=0.0,
                num_predict=600,
                timeout_s=12.0,
                phi_scan_text=raw_text,
            )
            parsed = model_obj.model_dump()
        else:
            with httpx.Client(timeout=12.0) as client:
                resp = client.post(
                    f"{OLLAMA_BASE_URL}/api/chat",
                    json={
                        "model": OLLAMA_MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        "format": "json",
                        "stream": False,
                        "options": {"temperature": 0.0},
                    },
                )
                resp.raise_for_status()
                content = resp.json().get("message", {}).get("content", "{}")
                parsed = json.loads(content)
        if not isinstance(parsed, dict):
            return {}
        raw_low = raw_text.lower()
        verified: dict[str, Any] = {}
        for k in missing_fields:
            v = parsed.get(k)
            if v in (None, "", []):
                continue
            if isinstance(v, str) and v.lower() not in raw_low and k in ("primary_site", "histology", "patient_goals"):
                continue
            verified[k] = v
        return verified
    except Exception:
        return {}


def parse_clinical_intake_text(raw_text: str, *, use_llm: bool = False) -> dict[str, Any]:
    """Parse unstructured clinical intake text non-destructively with optional hybrid LLM backfill."""
    norm = normalize_clinical_text(raw_text or "")
    normalized_text = norm.normalized_text
    low = normalized_text.lower()

    extracted: dict[str, Any] = {}
    field_states: dict[str, str] = {}

    # 1. Age
    m_age = _AGE_RE.search(normalized_text)
    if m_age:
        val = int(m_age.group(1) or m_age.group(2))
        if 0 < val <= 115:
            extracted["age_years"] = val
            field_states["age_years"] = "present"
        else:
            field_states["age_years"] = "not_reported"
    else:
        field_states["age_years"] = "not_reported"

    # 2. Sex at birth
    if re.search(r"\bfemale\b|\bwoman\b|\b\d{1,2}F\b", normalized_text, re.IGNORECASE):
        extracted["sex_at_birth"] = "Female"
        field_states["sex_at_birth"] = "present"
    elif re.search(r"\bmale\b|\bman\b|\b\d{1,2}M\b", normalized_text, re.IGNORECASE):
        extracted["sex_at_birth"] = "Male"
        field_states["sex_at_birth"] = "present"
    else:
        field_states["sex_at_birth"] = "not_reported"

    # 3. Primary site
    site_found: str | None = None
    for kw, canonical in _SITE_PATTERNS:
        if re.search(rf"\b{re.escape(kw)}\b", low):
            site_found = canonical
            break
    if site_found:
        extracted["primary_site"] = site_found
        field_states["primary_site"] = "present"
    else:
        field_states["primary_site"] = "not_reported"

    # 4. Histology
    hist_found = next((h.title() for h in _HISTOLOGY_PATTERNS if h in low), None)
    if hist_found:
        extracted["histology"] = hist_found
        field_states["histology"] = "present"
    else:
        field_states["histology"] = "not_reported"

    # 5. Performance status
    m_ecog = _ECOG_RE.search(normalized_text)
    m_kps = _KPS_RE.search(normalized_text)
    if m_ecog:
        extracted["performance_status"] = f"ECOG {m_ecog.group(1)}"
        extracted["performance_status_scale"] = "ECOG"
        field_states["performance_status"] = "present"
        field_states["performance_status_scale"] = "present"
    elif m_kps:
        extracted["performance_status"] = f"KPS {m_kps.group(1)}"
        extracted["performance_status_scale"] = "Karnofsky"
        field_states["performance_status"] = "present"
        field_states["performance_status_scale"] = "present"
    else:
        field_states["performance_status"] = "not_reported"
        field_states["performance_status_scale"] = "not_reported"

    # 6. Comorbidities
    comorbs = [label for pat, label in _COMORBIDITY_PATTERNS if re.search(pat, low)]
    if comorbs:
        extracted["relevant_comorbidities"] = comorbs
        field_states["relevant_comorbidities"] = "present"
    elif _COMORB_NEG_RE.search(low):
        extracted["relevant_comorbidities"] = []
        field_states["relevant_comorbidities"] = "confirmed_absent"
    else:
        field_states["relevant_comorbidities"] = "not_reported"

    # 7. Medications
    meds = [m.title() for m in _MED_KEYWORDS if re.search(rf"\b{re.escape(m)}\b", low)]
    if meds:
        extracted["current_medications"] = meds
        field_states["current_medications"] = "present"
    else:
        field_states["current_medications"] = "not_reported"

    # 8. Allergies
    if _ALLERGY_NEG_RE.search(low):
        extracted["known_allergies"] = []
        field_states["known_allergies"] = "confirmed_absent"
    else:
        m_all = _ALLERGY_POS_RE.search(normalized_text)
        if m_all:
            extracted["known_allergies"] = [m_all.group(1).strip()]
            field_states["known_allergies"] = "present"
        else:
            field_states["known_allergies"] = "not_reported"

    # 9. Prior treatment
    if _PRIOR_TX_NEG_RE.search(low):
        extracted["prior_treatment"] = []
        field_states["prior_treatment"] = "confirmed_absent"
    else:
        ptx = [label for kw, label in _PRIOR_TX_KEYWORDS if kw in low]
        if ptx:
            extracted["prior_treatment"] = list(dict.fromkeys(ptx))
            field_states["prior_treatment"] = "present"
        else:
            field_states["prior_treatment"] = "not_reported"

    # 10. Patient goals & willingness
    goals = [label for kw, label in _GOAL_KEYWORDS if kw in low]
    if goals:
        extracted["patient_goals"] = goals
        field_states["patient_goals"] = "present"
    else:
        field_states["patient_goals"] = "not_reported"

    # 11. Imaging & pathology snippets
    sentences = [s.strip() for s in re.split(r"[.;\n]+", normalized_text) if s.strip()]
    img_s = [s for s in sentences if re.search(r"\b(?:mri|ct|pet-ct|ultrasound|scan|imaging)\b", s, re.IGNORECASE)]
    path_s = [s for s in sentences if re.search(r"\b(?:histopathological|biopsy|carcinoma|grade|er\+|pr\+|her2|p16|ki-67)\b", s, re.IGNORECASE)]
    if img_s:
        extracted["imaging_summary"] = "; ".join(img_s[:3])
        field_states["imaging_summary"] = "present"
    else:
        field_states["imaging_summary"] = "not_reported"
    if path_s:
        extracted["pathology_summary"] = "; ".join(path_s[:3])
        field_states["pathology_summary"] = "present"
    else:
        field_states["pathology_summary"] = "not_reported"

    extraction_method = "deterministic"
    if use_llm:
        missing = [k for k, v in field_states.items() if v == "not_reported"]
        llm_fill = _extract_llm_missing_fields(raw_text, missing)
        if llm_fill:
            extraction_method = "hybrid_llm"
            for k, v in llm_fill.items():
                extracted[k] = v
                field_states[k] = "present"

    temp_case = SyntheticCase.model_validate(
        {
            "scenario_title": f"{extracted.get('primary_site', 'Oncology')} Intake Draft",
            "case_summary": raw_text or "Pending case summary",
            "age_years": extracted.get("age_years"),
            "sex_at_birth": extracted.get("sex_at_birth"),
            "primary_site": extracted.get("primary_site"),
            "histology": extracted.get("histology"),
            "performance_status": extracted.get("performance_status"),
            "performance_status_scale": extracted.get("performance_status_scale"),
            "relevant_comorbidities": extracted.get("relevant_comorbidities", []),
            "current_medications": extracted.get("current_medications", []),
            "known_allergies": extracted.get("known_allergies", []),
            "prior_treatment": extracted.get("prior_treatment", []),
            "patient_goals": extracted.get("patient_goals", []),
            "imaging_summary": extracted.get("imaging_summary"),
            "pathology_summary": extracted.get("pathology_summary"),
        }
    )

    return {
        "raw_text": raw_text,
        "normalized_text": normalized_text,
        "normalizer_trace": norm.expansions_applied,
        "extracted_fields": extracted,
        "field_states": field_states,
        "phi_alerts": detect_phi(raw_text),
        "safety_flags": detect_safety_flags(temp_case, normalized_text),
        "extraction_method": extraction_method,
    }
