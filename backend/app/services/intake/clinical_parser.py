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
from app.services.staging.clinical_normalizer import is_explicitly_answered_none, normalize_clinical_text

_AGE_RE = re.compile(
    r"\b(\d{1,3})\s{0,2}(?:-|\s)?(?:year|yr)s?[ -]old\b|\b(\d{1,2})\s*/?\s*(?:M|F)\b",
    re.IGNORECASE,
)
_LEADING_NAME_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z .]{1,28}?)\s*,\s*\d{1,3}\s*(?:/\s*[MFmf]|[MFmf]|-?\s*(?:year|yr)s?\b)",
    re.IGNORECASE,
)
_ECOG_RE = re.compile(
    r"\b(?:ecog(?:\s{0,2}(?:ps|performance\s{1,2}status))?|ps)\s{0,2}[-:=]?\s{0,2}([0-4])\b",
    re.IGNORECASE,
)
_KPS_RE = re.compile(
    r"\b(?:karnofsky\s{1,2}performance\s{1,2}status|karnofsky|kps)\s{0,2}[-:=]?\s{0,2}(100|[1-9]0)\b",
    re.IGNORECASE,
)
_TNM_FULL_RE = re.compile(
    r"\b(yc|yp|c|p|r|a)?t([0-4][a-c]?|is|x)\s{0,3}(yc|yp|c|p|r|a)?n([0-3][a-c]?|x)\s{0,3}(yc|yp|c|p|r|a)?m([01][a-c]?|x)\b",
    re.IGNORECASE,
)
_ALLERGY_NEG_RE = re.compile(
    r"\b(?:nkda|no\s+known\s+(?:drug\s+)?allergies|no\s+drug\s+allergies)\b",
    re.IGNORECASE,
)
_ALLERGY_POS_RE = re.compile(
    r"\ballerg(?:ic|y)\s+to\s+([A-Za-z0-9 ,/-]{2,60}?)(?=[.;,\n]|$)",
    re.IGNORECASE,
)
_PRIOR_TX_NEG_RE = re.compile(
    r"\b(?:no\s+prior\s+(?:[^.;\n]{0,50}\b)?(?:treatment|rt|radiotherapy|radiation|surgery|chemotherapy))\b|\b(?:no\s+prior\s+(?:cancer[- ]directed\s+)?(?:treatment|rt|radiotherapy|radiation)|treatment[- ]naive|untreated)\b",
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
    ("endometrium", "Endometrium"),
    ("endometrial", "Endometrium"),
    ("prostate", "Prostate"),
    ("oropharynx", "Oropharynx"),
    ("tonsil", "Oropharynx (Tonsil)"),
    ("base of tongue", "Oropharynx (Base of Tongue)"),
    ("oral cavity", "Oral Cavity"),
    ("oral tongue", "Oral Cavity (Tongue)"),
    ("tongue", "Oral Cavity (Tongue)"),
    ("ca glottis", "Larynx (Glottis)"),
    ("glottis", "Larynx (Glottis)"),
    ("glottic", "Larynx (Glottis)"),
    ("vocal cords", "Larynx (Glottis)"),
    ("vocal cord", "Larynx (Glottis)"),
    ("supraglottis", "Larynx (Supraglottis)"),
    ("supraglottic", "Larynx (Supraglottis)"),
    ("subglottis", "Larynx (Subglottis)"),
    ("subglottic", "Larynx (Subglottis)"),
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

_CERVICAL_NODE_RE = re.compile(
    r"\bcervical\s+(?:level\s+[ivx1-6]+|lymph\s+nodes?|nodes?|adenopathy|lymphadenopathy)\b",
    re.IGNORECASE,
)
_CERVIX_PRIMARY_RE = re.compile(
    r"\b(?:cervix|cervical\s+(?:growth|mass|lesion|biopsy|tumor|carcinoma|cancer|malignancy))\b",
    re.IGNORECASE,
)
_NEG_CLAUSE_RE = re.compile(
    r"\b(?:no|without|negative\s+for|free\s+of|clear\s+of|absence\s+of)\s+[^,.;\n]{1,90}"
    r"|\b[a-z0-9\s/-]{1,45}\s+(?:is|are|was|were)?\s*(?:free|clear|normal|unremarkable)\b",
    re.IGNORECASE,
)

_HISTOLOGY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:invasive\s+ductal\s+carcinoma|idc)\b", "Invasive ductal carcinoma (IDC)"),
    (r"\b(?:invasive\s+lobular\s+carcinoma|ilc)\b", "Invasive lobular carcinoma (ILC)"),
    (r"\b(?:squamous\s+cell\s+carcinoma|scc|sqcc)\b", "Squamous cell carcinoma"),
    (r"\b(?:adenocarcinoma|adenoca|adeno|aca)\b", "Adenocarcinoma"),
    (r"\b(?:small\s+cell\s+carcinoma|sclc)\b", "Small cell carcinoma"),
    (r"\b(?:urothelial\s+carcinoma|ucc|tcc)\b", "Urothelial carcinoma"),
    (r"\b(?:glioblastoma(?:\s*\(idh-wildtype\))?|gbm)\b", "Glioblastoma (IDH-wildtype)"),
    (r"\b(?:lymphoma\s*\(dlbcl\s*/\s*hodgkin\)|dlbcl|hodgkin(?:'s)?\s+lymphoma)\b", "Lymphoma (DLBCL / Hodgkin)"),
    (r"\b(?:neuroendocrine\s+tumor|net)\b", "Neuroendocrine tumor"),
    (r"\bclear\s+cell\s+renal\s+cell\s+carcinoma\b", "Clear cell renal cell carcinoma"),
    (r"\bmerkel\s+cell\s+carcinoma\b", "Merkel cell carcinoma"),
    (r"\bthymic\s+carcinoma\b", "Thymic carcinoma"),
    (r"\bpleural\s+mesothelioma\b", "Pleural mesothelioma"),
)

_COMORBIDITY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:type\s{1,2}2\s+diabetes(?:\s+mellitus)?|t2dm|diabetes\s+mellitus|dm)\b", "Type 2 diabetes mellitus"),
    (r"\b(?:hypertension|htn|shtn)\b", "Hypertension"),
    (r"\b(?:coronary\s+artery\s+disease|cad|ihd)\b", "Coronary artery disease"),
    (r"\b(?:chronic\s+kidney\s+disease|ckd)\b", "Chronic kidney disease"),
    (r"\b(?:copd|chronic\s+obstructive\s+pulmonary\s+disease)\b", "COPD"),
    (r"\bhypothyroid(?:ism)?\b", "Hypothyroidism"),
)

_CANONICAL_COMORBIDITY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:type\s{1,2}2\s+diabetes(?:\s+mellitus)?|t2dm|diabetes\s+mellitus|dm)\b", "T2DM"),
    (r"\b(?:hypertension|htn|shtn)\b", "Hypertension"),
    (r"\b(?:coronary\s+artery\s+disease|ischemic\s+heart\s+disease|cad|ihd)\b", "CAD / IHD"),
    (r"\b(?:cied|pacemaker|icd)\b", "CIED / Pacemaker / ICD"),
    (r"\b(?:copd|chronic\s+obstructive\s+pulmonary\s+disease|asthma)\b", "COPD / Asthma"),
    (r"\b(?:chronic\s+kidney\s+disease|ckd|renal\s+impairment)\b", "CKD / Renal Impairment"),
    (r"\b(?:chronic\s+liver\s+disease|cld|cirrhosis)\b", "CLD / Cirrhosis"),
    (r"\bhypothyroid(?:ism)?\b", "Hypothyroidism"),
    (r"\b(?:immunocompromised|hiv)\b", "Immunocompromised / HIV"),
    (r"\banticoagulat(?:ion|ed)\b", "Anticoagulation"),
)

_HABIT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:smoker|smoking|cigarettes?|beedi|bidi|pack[\s-]?years?)\b", "Tobacco Smoking (Cigarettes / Beedi)"),
    (
        r"\b(?:gutkha|gutka|pan\s+masala|paan|betel(?:\s+quid)?|khaini|smokeless\s+tobacco|chewing\s+tobacco)\b",
        "Smokeless Tobacco / Gutkha / Betel Quid",
    ),
    (r"\b(?:alcoholic|alcohol(?:\s+use|\s+abuse|\s+intake)?|ethanol|drinker)\b", "Alcohol Use"),
)

_MED_KEYWORDS: tuple[str, ...] = (
    "metformin",
    "glimepiride",
    "vildagliptin",
    "amlodipine",
    "ramipril",
    "aspirin",
    "atorvastatin",
    "insulin",
    "dexamethasone",
    "levetiracetam",
    "warfarin",
    "clopidogrel",
    "telmisartan",
    "tiotropium",
    "tamsulosin",
    "levothyroxine",
)

_PRIOR_TX_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("wide local excision", "Wide local excision"),
    ("modified radical mastectomy", "Modified radical mastectomy"),
    ("breast-conserving surgery", "Breast-conserving surgery"),
    ("sentinel lymph node biopsy", "Sentinel lymph node biopsy"),
    ("total abdominal hysterectomy", "Total abdominal hysterectomy"),
    ("low anterior resection", "Low anterior resection"),
    ("abdominoperineal resection", "Abdominoperineal resection"),
    ("neoadjuvant chemotherapy", "Neoadjuvant chemotherapy"),
    ("dose-dense ac", "Neoadjuvant ddAC chemotherapy"),
    ("paclitaxel", "Neoadjuvant paclitaxel"),
    ("prior radiotherapy", "Prior radiotherapy"),
    ("previous radiotherapy", "Prior radiotherapy"),
    ("prior radiation", "Prior radiotherapy"),
)

_GOAL_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("organ preservation", "Organ preservation"),
    ("watch-and-wait", "Watch-and-Wait / non-operative organ preservation"),
    ("avoid permanent stoma", "Avoid permanent stoma"),
    ("avoid colostomy", "Avoid permanent stoma"),
    ("breast conservation", "Breast conservation"),
    ("total neoadjuvant", "Total neoadjuvant therapy (TNT)"),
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
            from app.services.ollama import is_local_ollama_url

            with httpx.Client(
                timeout=12.0,
                trust_env=not is_local_ollama_url(OLLAMA_BASE_URL),
            ) as client:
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

    # 0. Leading patient name/alias before ", <age>/<sex>"
    m_name = _LEADING_NAME_RE.match(normalized_text)
    if m_name:
        candidate = m_name.group(1).strip().strip(".")
        if candidate and candidate.lower() not in {"patient", "case", "male", "female", "mr", "mrs", "ms", "dr"}:
            extracted["patient_name"] = candidate.title() if candidate.islower() else candidate
            field_states["patient_name"] = "present"
        else:
            field_states["patient_name"] = "not_reported"
    else:
        field_states["patient_name"] = "not_reported"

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
    if re.search(r"\bfemale\b|\bwoman\b|\b\d{1,2}\s*/?\s*F\b", normalized_text, re.IGNORECASE):
        extracted["sex_at_birth"] = "Female"
        field_states["sex_at_birth"] = "present"
    elif re.search(r"\bmale\b|\bman\b|\b\d{1,2}\s*/?\s*M\b", normalized_text, re.IGNORECASE):
        extracted["sex_at_birth"] = "Male"
        field_states["sex_at_birth"] = "present"
    else:
        field_states["sex_at_birth"] = "not_reported"

    # 3. Primary site (negation-aware, biopsy/HPE-anchored, cervical node disambiguated)
    def _match_site(snippet: str) -> str | None:
        cleaned = _CERVICAL_NODE_RE.sub(" ", snippet)
        cleaned = _NEG_CLAUSE_RE.sub(" ", cleaned).lower()
        if _CERVIX_PRIMARY_RE.search(cleaned):
            return "Cervix"
        for kw, canonical in _SITE_PATTERNS:
            if re.search(rf"\b{re.escape(kw)}\b", cleaned):
                return canonical
        return None

    raw_clauses = [c.strip() for c in re.split(r"\.(?!\d)|[;\n]+", normalized_text) if c.strip()]
    primary_clauses = [
        c
        for c in raw_clauses
        if re.search(
            r"\b(?:ca|biopsy|histopathological|hpe|primary|ulceroproliferative|mass|lesion|growth|tumor|carcinoma|adenocarcinoma|squamous)\b",
            c,
            re.IGNORECASE,
        )
    ]
    site_found = _match_site(" . ".join(primary_clauses)) if primary_clauses else None
    if not site_found:
        site_found = _match_site(normalized_text)
    if site_found:
        extracted["primary_site"] = site_found
        field_states["primary_site"] = "present"
    else:
        field_states["primary_site"] = "not_reported"

    # 4. Histology
    hist_found = next(
        (label for pat, label in _HISTOLOGY_PATTERNS if re.search(pat, normalized_text, re.IGNORECASE)),
        None,
    )
    if hist_found:
        extracted["histology"] = hist_found
        field_states["histology"] = "present"
    else:
        field_states["histology"] = "not_reported"

    # 4b. TNM Stage tokens (spaced or concatenated)
    m_tnm = _TNM_FULL_RE.search(normalized_text)
    if m_tnm:
        t_pref = (m_tnm.group(1) or "c").lower()
        n_pref = (m_tnm.group(3) or t_pref).lower()
        m_pref = (m_tnm.group(5) or t_pref).lower()
        extracted["clinical_t_stage"] = f"{t_pref}T{m_tnm.group(2).lower()}"
        extracted["clinical_n_stage"] = f"{n_pref}N{m_tnm.group(4).lower()}"
        extracted["clinical_m_stage"] = f"{m_pref}M{m_tnm.group(6).lower()}"
        field_states["clinical_t_stage"] = "present"
        field_states["clinical_n_stage"] = "present"
        field_states["clinical_m_stage"] = "present"
    else:
        field_states["clinical_t_stage"] = "not_reported"
        field_states["clinical_n_stage"] = "not_reported"
        field_states["clinical_m_stage"] = "not_reported"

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

    # 6. Comorbidities (clause-level negation aware)
    comorb_text = _NEG_CLAUSE_RE.sub(" ", low)
    comorbs = [label for pat, label in _COMORBIDITY_PATTERNS if re.search(pat, comorb_text)]
    canonical_comorbs = list(
        dict.fromkeys(label for pat, label in _CANONICAL_COMORBIDITY_PATTERNS if re.search(pat, comorb_text))
    )
    if comorbs or canonical_comorbs:
        extracted["relevant_comorbidities"] = comorbs or canonical_comorbs
        extracted["comorbidities"] = canonical_comorbs or comorbs
        field_states["relevant_comorbidities"] = "present"
        field_states["comorbidities"] = "present"
    elif _COMORB_NEG_RE.search(low) or re.search(r"\bno\s+(?:dm|diabetes|htn|shtn|hypertension)\b", low):
        extracted["relevant_comorbidities"] = []
        extracted["comorbidities"] = []
        field_states["relevant_comorbidities"] = "confirmed_absent"
        field_states["comorbidities"] = "confirmed_absent"
    else:
        field_states["relevant_comorbidities"] = "not_reported"
        field_states["comorbidities"] = "not_reported"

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

    # 9. Prior treatment (strip negated clauses before matching positive keywords)
    ptx_positive_text = re.sub(
        r"\b(?:no\s+prior|without\s+prior|never\s+received|denies\s+prior|rt[\s-]?naive|radiation[\s-]?naive)\b[^.;\n]{0,80}",
        " ",
        low,
        flags=re.IGNORECASE,
    )
    ptx = [label for kw, label in _PRIOR_TX_KEYWORDS if kw in ptx_positive_text]
    if ptx:
        extracted["prior_treatment"] = list(dict.fromkeys(ptx))
        field_states["prior_treatment"] = "present"
    elif _PRIOR_TX_NEG_RE.search(low):
        extracted["prior_treatment"] = []
        field_states["prior_treatment"] = "confirmed_absent"
    else:
        field_states["prior_treatment"] = "not_reported"

    # 10. Patient goals & willingness
    goals = [label for kw, label in _GOAL_KEYWORDS if kw in low]
    for pat, label in (
        (r"\bfears?\s+losing\s+speech\b|\bspeech(?:\s+and|\s*/)\s*swallowing\b|\bpreserve\s+speech\b", "Preserve speech and swallowing function"),
        (r"\bprefers?\s+(?:5-fx|five-fraction)?\s*sbrt\b", "Prefers 5-fraction SBRT"),
        (r"\banxious\s+about\s+cardiac\b", "Minimize cardiac toxicity"),
        (r"\banxious\s+about\s+lymphedema\b", "Minimize lymphedema risk"),
    ):
        if re.search(pat, low, re.IGNORECASE):
            goals.append(label)
    goals = list(dict.fromkeys(goals))
    if goals:
        extracted["patient_goals"] = goals
        field_states["patient_goals"] = "present"
    else:
        extracted["patient_goals"] = []
        field_states["patient_goals"] = "not_reported"

    # 11. Imaging & pathology snippets (decimal-safe sentence splitting; preserve semicolons)
    sentences = [s.strip() for s in re.split(r"\.(?!\d)|[;\n]+", normalized_text) if s.strip()]
    img_s = [
        s
        for s in sentences
        if re.search(
            r"\b(?:mri|ct|cect|pet[\s-]?ct|pet|psma|cxr|x-?ray|usg|ultrasound|vdl|dl\s+scopy|direct\s+laryngoscopy|laryngoscopy|bronchoscopy|endoscopy|colonoscopy|mammogram|scan|imaging)\b",
            s,
            re.IGNORECASE,
        )
    ]
    path_s = [
        s
        for s in sentences
        if re.search(
            r"\b(?:histopathological|biopsy|carcinoma|adenocarcinoma|grade|er\b|pr\b|her2|p16|ki-67|egfr|alk|ros1|pd-l1|pmmr|mss|gleason)\b",
            s,
            re.IGNORECASE,
        )
    ]
    if img_s:
        img_joined = ". ".join(img_s[:4])
        extracted["imaging_summary"] = img_joined
        extracted["imaging_findings"] = img_joined
        field_states["imaging_summary"] = "present"
        field_states["imaging_findings"] = "present"
    else:
        field_states["imaging_summary"] = "not_reported"
        field_states["imaging_findings"] = "not_reported"
    if path_s:
        extracted["pathology_summary"] = ". ".join(path_s[:3])
        field_states["pathology_summary"] = "present"
    else:
        field_states["pathology_summary"] = "not_reported"

    # 12. Biomarkers list (with explicit positive/negative polarity)
    bm_list: list[str] = []
    if re.search(r"\b(?:er|estrogen\s+receptor)\s*(?:\d{1,3}%\s*)?(?:positive|\+)", normalized_text, re.IGNORECASE):
        bm_list.append("ER: positive")
    elif re.search(r"\b(?:er|estrogen\s+receptor)\s*(?:negative|\-)", normalized_text, re.IGNORECASE):
        bm_list.append("ER: negative")

    if re.search(r"\b(?:pr|progesterone\s+receptor)\s*(?:\d{1,3}%\s*)?(?:positive|\+)", normalized_text, re.IGNORECASE):
        bm_list.append("PR: positive")
    elif re.search(r"\b(?:pr|progesterone\s+receptor)\s*(?:negative|\-)", normalized_text, re.IGNORECASE):
        bm_list.append("PR: negative")

    if re.search(r"\bher2\s*(?:(?:ihc|immunohistochemistry)\s*)?(?:1\+|0|negative|-)(?:\s*\(negative\))?", normalized_text, re.IGNORECASE):
        bm_list.append("HER2: negative")
    elif re.search(r"\bher2\s*(?:(?:ihc|immunohistochemistry)\s*)?(?:3\+|positive|\+)", normalized_text, re.IGNORECASE):
        bm_list.append("HER2: positive")

    if re.search(r"\begfr\s+exon\s*19\s+deletion", normalized_text, re.IGNORECASE):
        bm_list.append("EGFR exon 19 deletion: positive")
    elif re.search(r"\begfr\s+(?:negative|wildtype|wild-type)", normalized_text, re.IGNORECASE):
        bm_list.append("EGFR: negative")

    if re.search(r"\balk\s*(?:rearrangement\s*)?(?:negative|non-rearranged|-)", normalized_text, re.IGNORECASE) or re.search(r"\balk\s*(?:and|&|/)\s*ros1\s+(?:negative|non-rearranged|-)", normalized_text, re.IGNORECASE):
        bm_list.append("ALK: negative")
    elif re.search(r"\balk\s*(?:positive|rearranged|\+)", normalized_text, re.IGNORECASE):
        bm_list.append("ALK: positive")

    if re.search(r"\bros1\s*(?:negative|-)", normalized_text, re.IGNORECASE) or re.search(r"\balk\s*(?:and|&|/)\s*ros1\s+(?:negative|non-rearranged|-)", normalized_text, re.IGNORECASE):
        bm_list.append("ROS1: negative")
    elif re.search(r"\bros1\s*(?:positive|\+)", normalized_text, re.IGNORECASE):
        bm_list.append("ROS1: positive")

    m_pdl1 = re.search(r"\bpd[\s-]?l1\s*(?:tps\s*)?(\d{1,3}%)", normalized_text, re.IGNORECASE)
    if m_pdl1:
        bm_list.append(f"PD-L1 TPS: {m_pdl1.group(1)}")

    for pat, label in (
        (r"\bki[\s-]?67\s*\d{1,3}%", "Ki-67"),
        (r"\bpmmr\s*/?\s*mss\b|\bmss\b", "pMMR/MSS"),
        (r"\bp16\s*(?:positive|\+)", "p16: positive"),
        (r"\bgleason\s*\d\s*\+\s*\d", "Gleason"),
    ):
        m_bm = re.search(pat, normalized_text, re.IGNORECASE)
        if m_bm:
            bm_list.append(m_bm.group(0).strip() if label in ("Ki-67", "Gleason") else label)
    if bm_list:
        extracted["biomarkers"] = list(dict.fromkeys(bm_list))
        field_states["biomarkers"] = "present"

    # 13. Social context / SDOH & Personal Habits
    habit_positive_text = re.sub(
        r"\b(?:non-?smoker|never\s+smoked|no\s+(?:smoking|tobacco|alcohol)|non-?alcoholic|denies\s+(?:smoking|tobacco|alcohol))\b[^.;,\n]{0,40}",
        " ",
        low,
        flags=re.IGNORECASE,
    )
    habits = list(dict.fromkeys(label for pat, label in _HABIT_PATTERNS if re.search(pat, habit_positive_text)))
    if habits:
        extracted["personal_history"] = habits
        field_states["personal_history"] = "present"
    else:
        field_states["personal_history"] = "not_reported"

    social_items: list[str] = list(habits)
    for pat in (
        r"\b(?:lives|resides|travels?)\s+\d{1,4}\s*km\b[^.;\n]{0,60}",
        r"\b\d{1,4}\s*km\s+(?:away|from\s+(?:the\s+)?(?:center|hospital|clinic))\b[^.;\n]{0,50}",
        r"\b(?:cmchis|ayushman\s+bharat|pmjay|esi|cghs|insurance|insured|uninsured|out-of-pocket)\b[^.;\n]{0,70}",
        r"\b(?:occupation|works\s+as|retired|farmer|teacher|driver|daily\s+wage|homemaker|clerk|engineer)\b[^.;\n]{0,50}",
    ):
        for m_soc in re.finditer(pat, raw_text, re.IGNORECASE):
            social_items.append(m_soc.group(0).strip())
    if social_items:
        extracted["social_context"] = list(dict.fromkeys(social_items))
        field_states["social_context"] = "present"
    else:
        field_states["social_context"] = "not_reported"

    # 14. Relevant investigations / labs (Hb, Cr, CrCl, HbA1c, LVEF, FEV1, DLCO, PSA, CEA, IPSS, PSMA PET-CT, MRI brain)
    inv_items: list[str] = []
    for pat in (
        r"\b(?:hb|hemoglobin)\s*(?:is|of|:|=)?\s*\d{1,2}(?:\.\d+)?\s*(?:g/dl|g%)?",
        r"\b(?:creatinine|s\.?\s*cr|cr)\s*(?:is|of|:|=)?\s*\d+(?:\.\d+)?\s*(?:mg/dl)?",
        r"\b(?:crcl|creatinine\s+clearance|egfr)\s*(?:is|of|:|=)?\s*\d{1,3}(?:\.\d+)?\s*(?:ml/min(?:/1\.73\s*m2)?)?",
        r"\bhba1c\s*(?:is|of|:|=)?\s*\d{1,2}(?:\.\d+)?\s*%?",
        r"\blvef\s*(?:is|of|:|=)?\s*\d{2,3}\s*%",
        r"\bfev1\s*(?:is|of|:|=)?\s*\d{1,3}(?:\.\d+)?\s*(?:%|l)",
        r"\bdlco\s*(?:is|of|:|=)?\s*\d{1,3}(?:\.\d+)?\s*%",
        r"\bpsa\s*(?:is|of|:|=)?\s*\d{1,4}(?:\.\d+)?\s*(?:ng/ml)?",
        r"\bcea\s*(?:is|of|:|=)?\s*\d{1,4}(?:\.\d+)?\s*(?:ng/ml)?",
        r"\bipss\s*(?:score\s*)?(?:is|of|:|=)?\s*\d{1,2}",
        r"\bpsma\s+pet[\s/-]?ct\b[^.;\n]{0,60}",
        r"\b(?:mri\s+brain|brain\s+mri)\b[^.;\n]{0,60}",
        r"\b(?:blood\s+parameters|routine\s+bloods?|labs?|cbc|lft|rft)\s+(?:are\s+|is\s+|were\s+)?(?:normal|within\s+normal\s+limits|wnl)\b",
    ):
        for m_inv in re.finditer(pat, normalized_text, re.IGNORECASE):
            inv_items.append(m_inv.group(0).strip())
    if inv_items:
        extracted["relevant_investigations"] = list(dict.fromkeys(inv_items))
        field_states["relevant_investigations"] = "present"
    else:
        field_states["relevant_investigations"] = "not_reported"

    extraction_method = "deterministic"
    if use_llm:
        missing = [k for k, v in field_states.items() if v == "not_reported"]
        llm_fill = _extract_llm_missing_fields(raw_text, missing)
        if llm_fill:
            extraction_method = "hybrid_llm"
            for k, v in llm_fill.items():
                extracted[k] = v
                field_states[k] = "present"

    raw_summary = (raw_text or "").strip()
    temp_case = SyntheticCase.model_validate(
        {
            "scenario_title": f"{extracted.get('primary_site', 'Oncology')} Intake Draft",
            "case_summary": raw_summary if len(raw_summary) >= 10 else f"{raw_summary} — Pending case summary".strip(" —"),
            "age_years": extracted.get("age_years"),
            "sex_at_birth": extracted.get("sex_at_birth"),
            "primary_site": extracted.get("primary_site"),
            "histology": extracted.get("histology"),
            "clinical_t_stage": extracted.get("clinical_t_stage"),
            "clinical_n_stage": extracted.get("clinical_n_stage"),
            "clinical_m_stage": extracted.get("clinical_m_stage"),
            "performance_status": extracted.get("performance_status"),
            "performance_status_scale": extracted.get("performance_status_scale"),
            "relevant_comorbidities": extracted.get("relevant_comorbidities") if isinstance(extracted.get("relevant_comorbidities"), list) else [],
            "current_medications": extracted.get("current_medications") if isinstance(extracted.get("current_medications"), list) else [],
            "known_allergies": extracted.get("known_allergies") if isinstance(extracted.get("known_allergies"), list) else [],
            "prior_treatment": extracted.get("prior_treatment") if isinstance(extracted.get("prior_treatment"), list) else [],
            "patient_goals": extracted.get("patient_goals") if isinstance(extracted.get("patient_goals"), list) else [],
            "social_context": extracted.get("social_context") if isinstance(extracted.get("social_context"), list) else [],
            "relevant_investigations": extracted.get("relevant_investigations") if isinstance(extracted.get("relevant_investigations"), list) else [],
            "imaging_summary": extracted.get("imaging_summary"),
            "pathology_summary": extracted.get("pathology_summary"),
        }
    )

    if (
        extracted.get("primary_site")
        and extracted.get("clinical_t_stage")
        and extracted.get("clinical_n_stage")
        and extracted.get("clinical_m_stage")
    ):
        try:
            from app.services.staging.engine import derive_or_verify_staging

            stg = derive_or_verify_staging(temp_case, enable_llm=False)
            sg = stg.get("derived_stage_group")
            if stg.get("status") == "mapped" and isinstance(sg, str) and sg and "pending" not in sg.lower():
                extracted["stage_group"] = sg
                field_states["stage_group"] = "present"
        except Exception:
            pass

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
