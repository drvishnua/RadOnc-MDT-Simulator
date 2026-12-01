"""Negation-aware Radiation Oncology safety red-flag detector for Pre-MDT Intake (INT-00)."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase

_PRIOR_RT_NEG_RE = re.compile(
    r"\b(?:no\s+prior\s+(?:rt|radiotherapy|radiation)|rt[\s-]?naive|radiation[\s-]?naive|never\s+received\s+(?:rt|radiation|radiotherapy))\b",
    re.IGNORECASE,
)
_PRIOR_RT_POS_RE = re.compile(
    r"\b(?:prior\s+(?:rt|radiotherapy|radiation|ebrt|brachytherapy|sbrt|cyberknife)|previous\s+(?:rt|radiotherapy|radiation)|re-?irradiation|history\s+of\s+(?:rt|radiotherapy|radiation))\b",
    re.IGNORECASE,
)

_PREG_NEG_RE = re.compile(
    r"\b(?:not\s+pregnant|non-?pregnant|urine\s+pregnancy\s+test\s+negative|upt\s+negative|pregnancy\s+(?:test\s+)?negative|postmenopausal)\b",
    re.IGNORECASE,
)
_PREG_POS_RE = re.compile(
    r"\b(?:pregnant|pregnancy|gravid|gestation|intrauterine\s+pregnancy)\b",
    re.IGNORECASE,
)

_CIED_NEG_RE = re.compile(r"\b(?:no|without)\s+(?:pacemaker|icd|crt-d|crt-p|cied)\b", re.IGNORECASE)
_CIED_POS_RE = re.compile(
    r"\b(?:pacemaker|icd|crt-d|crt-p|cied|cardiac\s+implantable\s+electronic\s+device)\b",
    re.IGNORECASE,
)

_CTD_NEG_RE = re.compile(
    r"\b(?:no|without)\s+(?:scleroderma|systemic\s+sclerosis|sle|ataxia-telangiectasia|li-fraumeni|fanconi)\b",
    re.IGNORECASE,
)
_CTD_POS_RE = re.compile(
    r"\b(?:scleroderma|systemic\s+sclerosis|active\s+sle|systemic\s+lupus\s+erythematosus|ataxia[- ]telangiectasia|li[- ]fraumeni|fanconi\s+anemia)\b",
    re.IGNORECASE,
)

_ORGAN_NEG_RE = re.compile(
    r"\b(?:normal\s+renal|no\s+ckd|preserved\s+lvef|normal\s+lvef|no\s+cirrhosis)\b",
    re.IGNORECASE,
)
_ORGAN_POS_RE = re.compile(
    r"\b(?:ckd|chronic\s+kidney\s+disease|dialysis|hemodialysis|egfr\s{0,2}<\s{0,2}(?:45|40|35|30|25|20|15)|crcl\s{0,2}<\s{0,2}(?:50|45|40|35|30)|child[- ]pugh\s{0,2}[bc]|decompensated\s+cirrhosis|lvef\s{0,2}<\s{0,2}(?:50|45|40|35|30|25)|severe\s+chf|oxygen[- ]dependent|severe\s+copd)\b",
    re.IGNORECASE,
)

_MALE_ONLY_SITES = ("prostate", "penile", "penis", "testis", "testicular", "seminoma")
_FEMALE_ONLY_SITES = ("cervix", "cervical", "endometrium", "endometrial", "uterus", "uterine", "vulva", "vagina", "ovary", "ovarian", "gtn", "gestational trophoblastic")
_UNILATERAL_SITES = ("breast", "lung", "nsclc", "sclc", "kidney", "renal", "parotid", "tonsil", "eye", "uveal", "testis")

_TEXT_AGE_RE = re.compile(r"\b(\d{1,3})\s{0,2}(?:-|\s)?(?:year|yr)s?[ -]old\b", re.IGNORECASE)


def detect_safety_flags(case: SyntheticCase, normalized_text: str) -> list[dict[str, str]]:
    """Detect negation-aware Radiation Oncology safety red flags for Pre-MDT review."""
    prior_str = " ".join(case.prior_treatment or [])
    comorb_str = " ".join(case.relevant_comorbidities or [])
    combined = f"{case.case_summary or ''} {case.imaging_summary or ''} {case.pathology_summary or ''} {comorb_str} {prior_str} {normalized_text}".lower()
    site_l = (case.primary_site or "").lower()
    sex_l = (case.sex_at_birth or "").strip().lower()

    flags: list[dict[str, str]] = []

    # 1. PRIOR_RT_REIRRADIATION
    rt_stripped = _PRIOR_RT_NEG_RE.sub(" ", combined)
    if _PRIOR_RT_POS_RE.search(rt_stripped) or any("radiotherapy" in p.lower() or "radiation" in p.lower() for p in (case.prior_treatment or []) if "no prior" not in p.lower()):
        flags.append({
            "code": "PRIOR_RT_REIRRADIATION",
            "severity": "high",
            "title": "Prior Radiotherapy / Re-Irradiation Risk",
            "detail": "Prior radiotherapy history detected; cumulative OAR dose, prior field, and interval must be verified.",
            "domain": "treatment_history",
        })

    # 2. PREGNANCY_OR_CHILDBEARING_RT
    preg_stripped = _PREG_NEG_RE.sub(" ", combined)
    is_gtn_or_germ = any(k in site_l for k in ("gtn", "gestational trophoblastic", "choriocarcinoma", "testis", "testicular", "seminoma"))
    has_hcg_preg = not is_gtn_or_germ and bool(re.search(r"\b(?:positive|elevated)\s+(?:beta-?hcg|bhcg|hcg)\b", preg_stripped))
    if _PREG_POS_RE.search(preg_stripped) or has_hcg_preg:
        flags.append({
            "code": "PREGNANCY_OR_CHILDBEARING_RT",
            "severity": "critical",
            "title": "Pregnancy / Childbearing Safety Alert",
            "detail": "Pregnancy or positive non-GTN hCG mentioned; fetal dose constraints and teratogenic therapy contraindications apply.",
            "domain": "patient_and_disease",
        })

    # 3. CIED_PACEMAKER_ICD
    cied_stripped = _CIED_NEG_RE.sub(" ", combined)
    if _CIED_POS_RE.search(cied_stripped):
        flags.append({
            "code": "CIED_PACEMAKER_ICD",
            "severity": "high",
            "title": "Cardiac Implantable Electronic Device (CIED)",
            "detail": "Pacemaker/ICD/CRT-D detected; AAPM TG-203 CIED dose limits, beam energy, and cardiology monitoring apply.",
            "domain": "comorbidity_and_medications",
        })

    # 4. CONNECTIVE_TISSUE_RADIOSENSITIVITY
    ctd_stripped = _CTD_NEG_RE.sub(" ", combined)
    if _CTD_POS_RE.search(ctd_stripped):
        flags.append({
            "code": "CONNECTIVE_TISSUE_RADIOSENSITIVITY",
            "severity": "high",
            "title": "Radiosensitivity / Connective Tissue Disorder",
            "detail": "Connective tissue or genetic radiosensitivity disorder detected; heightened severe late toxicity risk.",
            "domain": "comorbidity_and_medications",
        })

    # 5. ORGAN_DYSFUNCTION_CHEMO
    org_stripped = _ORGAN_NEG_RE.sub(" ", combined)
    if _ORGAN_POS_RE.search(org_stripped):
        flags.append({
            "code": "ORGAN_DYSFUNCTION_CHEMO",
            "severity": "high",
            "title": "Organ Dysfunction / Systemic Therapy Contraindication",
            "detail": "Renal, hepatic, cardiac, or pulmonary dysfunction detected; cisplatin/chemo eligibility and OAR tolerances require review.",
            "domain": "comorbidity_and_medications",
        })

    # 6. ANATOMICAL_SEX_MISMATCH
    if sex_l == "female" and any(k in site_l for k in _MALE_ONLY_SITES):
        flags.append({
            "code": "ANATOMICAL_SEX_MISMATCH",
            "severity": "critical",
            "title": "Anatomical Sex vs. Primary Site Mismatch",
            "detail": f"Structured sex_at_birth='female' conflicts with primary_site='{case.primary_site}'.",
            "domain": "clinical_conflicts",
        })
    elif sex_l == "male" and any(k in site_l for k in _FEMALE_ONLY_SITES):
        flags.append({
            "code": "ANATOMICAL_SEX_MISMATCH",
            "severity": "critical",
            "title": "Anatomical Sex vs. Primary Site Mismatch",
            "detail": f"Structured sex_at_birth='male' conflicts with primary_site='{case.primary_site}'.",
            "domain": "clinical_conflicts",
        })

    # 7. AGE_OR_LATERALITY_CONTRADICTION
    age_mismatch = False
    if case.age_years is not None and case.case_summary:
        text_ages = {int(m.group(1)) for m in _TEXT_AGE_RE.finditer(case.case_summary)}
        if text_ages and text_ages != {case.age_years}:
            age_mismatch = True

    lat_mismatch = False
    if any(k in site_l for k in _UNILATERAL_SITES) and "bilateral" not in combined:
        has_right = bool(re.search(r"\bright\s+(?:breast|lung|kidney|renal|parotid|tonsil|eye|testis)\b", combined))
        has_left = bool(re.search(r"\bleft\s+(?:breast|lung|kidney|renal|parotid|tonsil|eye|testis)\b", combined))
        if has_right and has_left:
            lat_mismatch = True

    if age_mismatch or lat_mismatch:
        reasons = []
        if age_mismatch:
            reasons.append("structured age_years conflicts with free-text age")
        if lat_mismatch:
            reasons.append("conflicting right and left laterality for a single unilateral primary")
        flags.append({
            "code": "AGE_OR_LATERALITY_CONTRADICTION",
            "severity": "high",
            "title": "Age or Laterality Contradiction",
            "detail": "; ".join(reasons).capitalize() + ".",
            "domain": "clinical_conflicts",
        })

    return flags
