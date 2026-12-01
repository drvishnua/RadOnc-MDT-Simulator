"""Prioritized RadOnc Pre-MDT question generator & conversational reply parser (INT-00)."""
from __future__ import annotations

import re
from typing import Any

from app.schemas import SyntheticCase
from app.services.intake.clinical_parser import parse_clinical_intake_text

_CORE_FIELDS = ("age_years", "sex_at_birth", "primary_site", "histology", "performance_status")

_UNKNOWN_REPLY_RE = re.compile(
    r"^\s*(?:not\s+known|unknown|not\s+reported|cannot\s+provide|skip|n/?a|na)\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _site_aware_prompts(case: SyntheticCase, declined_domains: set[str]) -> list[dict[str, Any]]:
    if "site_specific_history" in declined_domains:
        return []
    site = (case.primary_site or "").lower()
    blob = f"{case.case_summary or ''} {case.imaging_summary or ''} {case.pathology_summary or ''}".lower()
    prompts: list[dict[str, Any]] = []

    if "breast" in site and not any(k in blob for k in ("menopausal", "premenopausal", "postmenopausal", "er+", "er-", "her2")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "pathology_summary",
            "priority": "medium",
            "question": "For breast cancer, please confirm menopausal status and ER/PR/HER2 receptor & histologic grade if known.",
        })
    elif any(k in site for k in ("lung", "nsclc", "sclc")) and not any(k in blob for k in ("pack-year", "smoking", "fev1", "pft", "dlco")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "relevant_investigations",
            "priority": "medium",
            "question": "For thoracic malignancy, please provide smoking pack-years and baseline PFTs (FEV1/DLCO) if available.",
        })
    elif any(k in site for k in ("oropharynx", "tonsil", "oral", "larynx", "hypopharynx", "nasopharynx", "head and neck")) and not any(k in blob for k in ("dental", "swallow", "peg", "p16", "hpv")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "relevant_investigations",
            "priority": "medium",
            "question": "For head & neck cancer, please confirm dental clearance, baseline swallowing/airway status, and p16/HPV status if applicable.",
        })
    elif any(k in site for k in ("rectum", "rectal", "colon", "cervix", "endometrium", "prostate", "bladder", "vagina", "vulva")) and not any(k in blob for k in ("ibd", "crohn", "ulcerative colitis", "pelvic surgery", "hysterectomy", "colectomy")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "relevant_comorbidities",
            "priority": "medium",
            "question": "For pelvic/GI/GYN radiotherapy planning, is there any history of inflammatory bowel disease (IBD) or prior pelvic surgery?",
        })
    elif any(k in site for k in ("brain", "cns", "glioblastoma", "glioma", "medulloblastoma")) and not any(k in blob for k in ("dexamethasone", "steroid", "seizure", "deficit")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "current_medications",
            "priority": "medium",
            "question": "For CNS tumors, please document current corticosteroid (dexamethasone) dose, seizure history, and baseline neurologic deficits.",
        })
    elif any(k in site for k in ("wilms", "neuroblastoma", "rhabdomyosarcoma", "pediatric")) and not any(k in blob for k in ("growth", "developmental", "fertility", "organ-sparing")):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "patient_goals",
            "priority": "medium",
            "question": "For pediatric oncology, please document developmental/growth-plate and organ-sparing considerations.",
        })
    return prompts


def generate_prioritized_questions(
    case: SyntheticCase,
    screening_domains: list[dict[str, Any]],
    safety_flags: list[dict[str, str]],
    declined_domains: set[str],
    staging_audit: dict[str, Any] | None = None,
    domain_questions: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Generate 5-tier prioritized Pre-MDT questions (conflicts -> safety -> core -> site-aware -> remaining)."""
    questions: list[dict[str, Any]] = []
    qmap = domain_questions or {}

    # Tier 1: Clinical conflicts, staging discrepancies, anatomical sex / age / laterality contradictions
    if getattr(case, "clinical_field_conflicts", None):
        for field_name, conflict_list in case.clinical_field_conflicts.items():
            if conflict_list:
                questions.append({
                    "domain": "clinical_conflicts",
                    "field_id": field_name,
                    "priority": "high",
                    "question": (
                        f"There is conflicting documentation for '{field_name}'. "
                        "Which source or value is correct, or should both remain recorded as conflicting for MDT review?"
                    ),
                })

    if staging_audit and staging_audit.get("discrepancies"):
        questions.append({
            "domain": "staging_audit",
            "field_id": "stage_group",
            "priority": "high",
            "question": (
                f"Staging mismatch detected ({staging_audit['discrepancies'][0]}). "
                f"Accept calculated stage '{staging_audit.get('provisional_stage_label')}' or confirm your entered stage before convening the board?"
            ),
        })

    for flag in safety_flags:
        if flag["code"] in ("ANATOMICAL_SEX_MISMATCH", "AGE_OR_LATERALITY_CONTRADICTION"):
            questions.append({
                "domain": "clinical_conflicts",
                "field_id": "sex_at_birth" if flag["code"] == "ANATOMICAL_SEX_MISMATCH" else "age_years",
                "priority": "high",
                "question": f"{flag['title']}: {flag['detail']} Please reconcile before convening the board.",
            })

    # Tier 2: Non-conflict RadOnc safety flags
    safety_prompts = {
        "PRIOR_RT_REIRRADIATION": "Prior radiotherapy detected: what were the prior target site, total dose/fractionation, and completion date?",
        "CIED_PACEMAKER_ICD": "Pacemaker/ICD detected: what is the device type, pacing-dependence status, and distance from the planned target?",
        "PREGNANCY_OR_CHILDBEARING_RT": "Pregnancy/hCG alert: please confirm pregnancy status and gestational age before any radiation planning.",
        "ORGAN_DYSFUNCTION_CHEMO": "Organ dysfunction detected: please provide baseline eGFR/CrCl, LVEF, or Child-Pugh score for systemic therapy safety.",
        "CONNECTIVE_TISSUE_RADIOSENSITIVITY": "Radiosensitivity disorder detected: please confirm disease activity and rheumatology/genetics input.",
    }
    for flag in safety_flags:
        code = flag["code"]
        if code in safety_prompts and flag["domain"] not in declined_domains:
            questions.append({
                "domain": flag["domain"],
                "field_id": "prior_treatment" if code == "PRIOR_RT_REIRRADIATION" else "relevant_comorbidities",
                "priority": "high",
                "question": safety_prompts[code],
            })

    # Tier 3 & 5: Domain-based missing fields (core first, then remaining)
    core_domains: list[dict[str, Any]] = []
    other_domains: list[dict[str, Any]] = []
    for dom in screening_domains:
        if dom["status"] == "DECLINED" or not dom["missing_fields"]:
            continue
        has_core = any(f in _CORE_FIELDS for f in dom["missing_fields"])
        entry = {
            "domain": dom["domain"],
            "priority": "high" if has_core else "low",
            "question": qmap.get(dom["domain"], f"Please provide details for {dom['domain']}."),
        }
        if has_core:
            core_domains.append(entry)
        else:
            other_domains.append(entry)

    questions.extend(core_domains)

    # Tier 4: Site-aware RadOnc clinical history prompts
    questions.extend(_site_aware_prompts(case, declined_domains))

    # Tier 5: Remaining missing domains & staging audit missing factors
    questions.extend(other_domains)
    if staging_audit:
        for factor_msg in staging_audit.get("missing_prognostic_factors") or []:
            questions.append({
                "domain": "staging_audit",
                "field_id": "prognostic_factors",
                "priority": "medium",
                "question": f"Missing prognostic factor for complete staging: {factor_msg}",
            })
        if staging_audit.get("status") == "unmapped" and not getattr(case, "verified_stage", None):
            questions.append({
                "domain": "staging_audit",
                "field_id": "verified_stage",
                "priority": "medium",
                "question": (
                    "Primary site is not mapped to a deterministic TNM table. "
                    "Please confirm the staging system and stage group on Page 3 before convening the board."
                ),
            })

    return questions


def _has_recorded_value(case: SyntheticCase, field_id: str) -> bool:
    val = getattr(case, field_id, None)
    return val not in (None, "") and val != []


def parse_conversational_reply(
    reply_text: str,
    *,
    active_question: dict[str, Any] | None,
    case: SyntheticCase,
) -> list[dict[str, Any]]:
    """Convert a natural-language user reply into structured intake events without fabrication."""
    text = (reply_text or "").strip()
    if not text:
        return []

    if _UNKNOWN_REPLY_RE.match(text):
        dom = (active_question or {}).get("domain") or "patient_and_disease"
        if dom == "clinical_conflicts":
            return []
        return [{
            "event_type": "DECLINE_DOMAIN",
            "field_id": None,
            "value": None,
            "domain": dom,
            "data_state": "not_reported",
        }]

    parsed = parse_clinical_intake_text(text, use_llm=False)
    extracted = parsed["extracted_fields"]
    states = parsed["field_states"]
    events: list[dict[str, Any]] = []

    field_domain_map = {
        "age_years": "patient_and_disease",
        "sex_at_birth": "patient_and_disease",
        "primary_site": "patient_and_disease",
        "histology": "patient_and_disease",
        "performance_status": "performance_and_function",
        "performance_status_scale": "performance_and_function",
        "relevant_comorbidities": "comorbidity_and_medications",
        "current_medications": "comorbidity_and_medications",
        "known_allergies": "comorbidity_and_medications",
        "prior_treatment": "treatment_history",
        "patient_goals": "patient_preferences",
    }

    for field_id, domain in field_domain_map.items():
        state = states.get(field_id, "not_reported")
        if state in ("present", "confirmed_absent") and field_id in extracted:
            ev_type = "CORRECTION" if _has_recorded_value(case, field_id) else "ANSWER"
            events.append({
                "event_type": ev_type,
                "field_id": field_id,
                "value": extracted[field_id],
                "domain": domain,
                "data_state": state,
            })

    return events
