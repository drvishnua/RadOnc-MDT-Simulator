"""Prioritized RadOnc Pre-MDT question generator & conversational reply parser (INT-00)."""
from __future__ import annotations

import os
import re
from typing import Any

from pydantic import BaseModel, Field

from app.schemas import SyntheticCase
from app.services.intake.clinical_parser import parse_clinical_intake_text
from app.services.staging.clinical_normalizer import is_explicitly_answered_none

_CORE_FIELDS = ("age_years", "sex_at_birth", "primary_site", "histology", "performance_status")

_UNKNOWN_REPLY_RE = re.compile(
    r"^(?:not\s+known|unknown|not\s+reported|cannot\s+provide|skip|n/?a|na)[.!]?$",
    re.IGNORECASE,
)


class _AuditQuestionItem(BaseModel):
    domain: str
    field_id: str
    priority: str = "medium"
    question: str


class _AuditQuestionList(BaseModel):
    questions: list[_AuditQuestionItem] = Field(default_factory=list, max_length=5)


def _site_aware_prompts(case: SyntheticCase, declined_domains: set[str]) -> list[dict[str, Any]]:
    if "site_specific_history" in declined_domains:
        return []
    site = (case.primary_site or "").lower()
    blob = (
        f"{case.case_summary or ''} {case.imaging_summary or ''} {case.pathology_summary or ''} "
        f"{' '.join(getattr(case, 'relevant_investigations', None) or [])}"
    ).lower()
    prompts: list[dict[str, Any]] = []

    is_oropharynx = any(k in site for k in ("oropharynx", "tonsil", "base of tongue", "soft palate")) or bool(
        re.search(r"\bbot\b", site)
    )
    is_oral_cavity = (not is_oropharynx) and (
        any(
            k in site
            for k in (
                "oral",
                "tongue",
                "ca tongue",
                "anterior tongue",
                "tip of tongue",
                "lateral tongue",
                "buccal",
                "floor of mouth",
                "gingiva",
                "alveolus",
                "retromolar trigone",
                "hard palate",
            )
        )
        or bool(re.search(r"\brmt\b", site))
    )

    if "breast" in site:
        if not any(k in blob for k in ("er+", "er-", "estrogen receptor", "pr+", "pr-", "her2", "ki-67", "ki67")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "high",
                "question": "Please confirm ER, PR, HER2 (IHC/FISH), Ki-67, and histologic grade/margins.",
            })
        if not any(k in blob for k in ("menopausal", "premenopausal", "postmenopausal")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "case_summary",
                "priority": "medium",
                "question": "What is the patient's menopausal status, and is baseline LVEF available if left-sided or anthracycline-planned?",
            })
    elif is_oral_cavity:
        if not any(k in blob for k in ("doi", "depth of invasion", "depth")):
            prompts.append({
                "question_key": "site_specific_history:pathology_summary:oral_doi",
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "high",
                "question": "For Oral Cavity SCC, what is the clinical/pathologic Depth of Invasion (DOI in mm)?",
            })
        if not any(k in blob for k in ("cect", "mri", "mandible", "floor of mouth", "extrinsic", "ene", "extranodal")):
            prompts.append({
                "question_key": "site_specific_history:imaging_summary:oral_neck_cect_mri",
                "domain": "site_specific_history",
                "field_id": "imaging_summary",
                "priority": "high",
                "question": "Please provide CECT/MRI neck details: mandibular/FOM/extrinsic-muscle invasion and radiographic ENE.",
            })
        if not any(k in blob for k in ("grade", "differentiated", "pni", "perineural", "lvi", "lymphovascular")):
            prompts.append({
                "question_key": "site_specific_history:pathology_summary:oral_grade_pni_lvi",
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "medium",
                "question": "Are histologic grade, perineural invasion (PNI), or lymphovascular invasion (LVI) documented?",
            })
        if not any(k in blob for k in ("dental", "trismus", "tobacco", "smoking", "betel", "gutka", "alcohol")):
            prompts.append({
                "question_key": "site_specific_history:social_context:oral_dental_habits",
                "domain": "site_specific_history",
                "field_id": "social_context",
                "priority": "medium",
                "question": "Please confirm baseline dental/trismus assessment and tobacco/betel-quid/alcohol history.",
            })
        if not any(k in blob for k in ("creatinine", "egfr", "crcl", "hemoglobin", "hb")):
            prompts.append({
                "question_key": "site_specific_history:relevant_investigations:oral_labs",
                "domain": "site_specific_history",
                "field_id": "relevant_investigations",
                "priority": "medium",
                "question": "Are baseline renal function (Cr/eGFR) and hemoglobin (Hb) available prior to multimodal therapy?",
            })
    elif is_oropharynx:
        if not any(k in blob for k in ("p16", "hpv")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "high",
                "question": "For Oropharyngeal SCC, what is the p16/HPV status?",
            })
        if not any(k in blob for k in ("pack-year", "smoking", "tobacco")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "social_context",
                "priority": "medium",
                "question": "What is the smoking history (pack-years)?",
            })
        if not any(k in blob for k in ("cect", "pet", "dental", "swallow")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "imaging_summary",
                "priority": "medium",
                "question": "Please confirm CECT/PET-CT neck/chest findings and baseline swallowing/dental status.",
            })
    elif any(k in site for k in ("larynx", "hypopharynx", "nasopharynx", "head and neck", "head & neck")):
        if not any(k in blob for k in ("dental", "swallow", "peg", "airway", "ebv", "p16")):
            prompts.append({
                "question_key": "site_specific_history:relevant_investigations:hn_airway_swallow_viral",
                "domain": "site_specific_history",
                "field_id": "relevant_investigations",
                "priority": "medium",
                "question": "For Head & Neck cancer, please confirm dental clearance, airway/swallowing baseline, and relevant viral markers (p16/EBV).",
            })
    elif any(k in site for k in ("lung", "nsclc", "sclc")):
        if not any(k in blob for k in ("egfr", "alk", "ros1", "pd-l1", "pdl1")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "high",
                "question": "For NSCLC, what are the EGFR, ALK, ROS1, and PD-L1 biomarker results?",
            })
        if not any(k in blob for k in ("fev1", "pft", "dlco", "mri brain", "brain mri")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "relevant_investigations",
                "priority": "high",
                "question": "Please provide baseline PFTs (FEV1/DLCO), Brain MRI, and mediastinal nodal staging (EBUS/PET-CT).",
            })
    elif "cervix" in site or "cervical" in site:
        if not any(k in blob for k in ("parametrial", "parametrium", "sidewall", "para-aortic", "mri", "pet")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "imaging_summary",
                "priority": "high",
                "question": "Please confirm FIGO parametrial/pelvic sidewall/para-aortic nodal status on MRI pelvis or PET-CT.",
            })
        if not any(k in blob for k in ("hemoglobin", "hb", "creatinine", "crcl", "egfr")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "relevant_investigations",
                "priority": "medium",
                "question": "What are the baseline Hemoglobin (Hb) and renal clearance (Cr/CrCl) values?",
            })
    elif "prostate" in site:
        if not any(k in blob for k in ("psa", "gleason", "grade group")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "high",
                "question": "Please confirm baseline PSA and Gleason score / ISUP Grade Group.",
            })
        if not any(k in blob for k in ("mpmri", "psma", "ipss", "pacemaker", "cied")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "relevant_investigations",
                "priority": "medium",
                "question": "Are mpMRI prostate / PSMA PET-CT, IPSS/urinary symptom score, and CIED status documented?",
            })
    elif "rectum" in site or "rectal" in site:
        if not any(k in blob for k in ("mrf", "emvi", "anal verge", "mesorectal")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "imaging_summary",
                "priority": "high",
                "question": "Please confirm rectal MRI distance from anal verge, MRF involvement, and EMVI status.",
            })
        if not any(k in blob for k in ("mmr", "msi", "cea")):
            prompts.append({
                "domain": "site_specific_history",
                "field_id": "pathology_summary",
                "priority": "medium",
                "question": "Are MMR/MSI status and baseline CEA documented?",
            })
    elif any(k in site for k in ("brain", "cns", "glioblastoma", "glioma", "medulloblastoma")) and not any(
        k in blob for k in ("dexamethasone", "steroid", "seizure", "deficit")
    ):
        prompts.append({
            "domain": "site_specific_history",
            "field_id": "current_medications",
            "priority": "medium",
            "question": "For CNS tumors, please document current corticosteroid (dexamethasone) dose, seizure history, and baseline neurologic deficits.",
        })
    return prompts


def _maybe_llm_audit_questions(
    case: SyntheticCase,
    staging_audit: dict[str, Any] | None,
    declined_domains: set[str],
    fallback_questions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Use PHI-gated intake_parser LLM tier when running live; fall back deterministically."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return fallback_questions[:5]
    try:
        from app.services.llm.router import generate_structured_sync

        stg_label = (staging_audit or {}).get("provisional_stage_label") or "Pending"
        prompt = (
            "You are a Radiation Oncology attending preparing a case for MDT review. "
            "Given the entered clinical case and STG-00 staging output, list at most 5 concise, high-yield, "
            "site-specific missing workup or clinical questions. NEVER ask for fields already provided "
            "(including 'None'/'Nil'), and NEVER ask cross-site biomarkers (e.g., never ask ER/PR/HER2/Ki-67 for Head & Neck).\n\n"
            f"Primary Site: {case.primary_site}\nHistology: {case.histology}\n"
            f"T/N/M: {case.clinical_t_stage}/{case.clinical_n_stage}/{case.clinical_m_stage} | STG-00: {stg_label}\n"
            f"Summary: {case.case_summary}\nImaging: {case.imaging_summary}\nPathology: {case.pathology_summary}\n"
            f"Comorbidities: {case.relevant_comorbidities} | Performance: {case.performance_status}\n"
            f"Prior Tx: {case.prior_treatment} | Goals: {case.patient_goals}\n"
            f"Declined Domains: {sorted(declined_domains)}"
        )
        res, _meta = generate_structured_sync(
            "intake_parser",
            prompt,
            _AuditQuestionList,
            temperature=0.1,
            num_predict=500,
            timeout_s=8.0,
            phi_scan_text=f"{case.case_summary or ''} {case.imaging_summary or ''} {case.pathology_summary or ''}",
        )
        if res and res.questions:
            return [q.model_dump() for q in res.questions[:5]]
    except Exception:
        pass
    return fallback_questions[:5]


def generate_prioritized_questions(
    case: SyntheticCase,
    screening_domains: list[dict[str, Any]],
    safety_flags: list[dict[str, str]],
    declined_domains: set[str],
    staging_audit: dict[str, Any] | None = None,
    domain_questions: dict[str, str] | None = None,
    use_llm_questions: bool = True,
    answered_question_keys: set[str] | None = None,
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
    has_tnm_and_imaging = bool(
        getattr(case, "clinical_t_stage", None)
        and getattr(case, "clinical_n_stage", None)
        and getattr(case, "clinical_m_stage", None)
        and getattr(case, "imaging_summary", None)
    )
    core_domains: list[dict[str, Any]] = []
    other_domains: list[dict[str, Any]] = []
    core_labels = {
        "age_years": "age",
        "sex_at_birth": "sex at birth",
        "primary_site": "primary cancer site",
        "histology": "histology",
        "performance_status": "performance status (ECOG/KPS)",
    }
    for dom in screening_domains:
        if dom["status"] == "DECLINED" or not dom["missing_fields"]:
            continue
        if dom["domain"] == "staging_and_investigations" and has_tnm_and_imaging:
            continue
        missing_core = [f for f in dom["missing_fields"] if f in _CORE_FIELDS]
        has_core = bool(missing_core)
        q_text = qmap.get(dom["domain"], f"Please provide details for {dom['domain']}.")
        if has_core:
            labels = ", ".join(core_labels.get(f, f) for f in missing_core)
            q_text = f"Please provide the patient's {labels}."
        elif dom["domain"] == "performance_and_function" and dom["missing_fields"] == ["social_context"]:
            q_text = "Please provide any relevant functional, family, or social context (e.g., tobacco/alcohol history, caregiver support), if available."
        entry = {
            "domain": dom["domain"],
            "field_id": missing_core[0] if missing_core else dom["missing_fields"][0],
            "priority": "high" if has_core else "low",
            "question": q_text,
        }
        if has_core:
            core_domains.append(entry)
        else:
            other_domains.append(entry)

    questions.extend(core_domains)

    # Tier 4: Site-aware RadOnc clinical history prompts (prefer over generic low-priority prompts)
    site_prompts = _site_aware_prompts(case, declined_domains)
    questions.extend(site_prompts)

    # Tier 5: Staging audit missing factors; only include generic domain prompts if primary_site is unknown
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

    if not (case.primary_site or "").strip():
        questions.extend(other_domains)
    answered_keys = answered_question_keys or set()
    for idx, q in enumerate(questions):
        if not q.get("question_key"):
            q["question_key"] = f"{q.get('domain', 'general')}:{q.get('field_id', 'field')}:{idx}"
    if answered_keys:
        questions = [q for q in questions if q.get("question_key") not in answered_keys]
    if not use_llm_questions:
        return questions
    return _maybe_llm_audit_questions(case, staging_audit, declined_domains, questions)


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

    list_fields = {
        "relevant_comorbidities",
        "current_medications",
        "known_allergies",
        "prior_treatment",
        "patient_goals",
        "relevant_investigations",
        "social_context",
    }
    target_field = (active_question or {}).get("field_id")
    target_domain = (active_question or {}).get("domain") or "site_specific_history"

    if is_explicitly_answered_none(text) and target_field and hasattr(case, target_field):
        none_val: Any = ["None"] if target_field in list_fields else "None"
        return [{
            "event_type": "CORRECTION" if _has_recorded_value(case, target_field) else "ANSWER",
            "field_id": target_field,
            "value": none_val,
            "domain": target_domain,
            "data_state": "confirmed_absent",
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

    if target_field and target_field in (
        "pathology_summary",
        "imaging_summary",
        "relevant_investigations",
        "social_context",
        "patient_willingness",
        "case_summary",
    ) and not any(e["field_id"] == target_field for e in events):
        q_text_low = str((active_question or {}).get("question") or "").lower()
        q_key = str((active_question or {}).get("question_key") or "")
        non_pathology_reply = bool(
            re.search(
                r"\b(?:airway|swallowing|swallow|dysphagia|odynophagia|voice|hoarseness|stridor|tracheostomy|aspiration|dental|diet|feeding|peg|ryles|ecog|kps|karnofsky|performance\s+status)\b",
                text,
                re.IGNORECASE,
            )
        )
        explicit_pathology_reply = bool(
            re.search(
                r"\b(?:biopsy|histolog|hpe|scc|squamous|adenocarcinoma|carcinoma|grade|differentiated|doi|depth\s+of\s+invasion|pni|perineural|lvi|lymphovascular|margin|p16|hpv|ebv|er\b|pr\b|her2|ki-67|egfr|alk|ros1|pd-l1|gleason)\b",
                text,
                re.IGNORECASE,
            )
        )
        lab_or_workup_reply = bool(
            re.search(
                r"\b(?:creatinine|egfr|crcl|hb|hemoglobin|cbc|lft|rft|pft|fev1|dlco|p16|hpv|ebv|psa|cea|ca-?125|dental\s+clearance|biopsy|pet|cect|mri|ct)\b",
                text,
                re.IGNORECASE,
            )
        )
        effective_target = target_field
        if target_field == "pathology_summary" and not explicit_pathology_reply and (
            non_pathology_reply
            or any(
                w in q_text_low
                for w in ("airway", "swallowing", "swallow", "voice", "stridor", "tracheostomy", "organ_function", "dental")
            )
        ):
            effective_target = "case_summary"
        elif target_field == "relevant_investigations" and non_pathology_reply and not lab_or_workup_reply:
            effective_target = "case_summary"

        formatted_text = text
        if effective_target == "pathology_summary" and (
            q_key.endswith(":oral_doi") or "depth of invasion" in q_text_low or "doi" in q_text_low
        ):
            if not re.search(r"\b(?:doi|depth\s+of\s+invasion)\b", text, re.IGNORECASE):
                m_num = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:mm)?", text.strip(), re.IGNORECASE)
                formatted_text = f"DOI: {m_num.group(1)} mm" if m_num else f"DOI: {text}"
        existing = getattr(case, effective_target, None)
        if effective_target in list_fields:
            cur_list = list(existing or []) if isinstance(existing, list) else []
            if any(str(x).strip().lower() == formatted_text.strip().lower() for x in cur_list):
                merged_val: Any = cur_list
            else:
                merged_val = [*cur_list, formatted_text]
        else:
            if existing and formatted_text.strip().lower() in str(existing).lower():
                merged_val = str(existing)
            elif effective_target == "case_summary":
                merged_val = f"{existing}\n{formatted_text}".strip() if existing else formatted_text
            else:
                merged_val = f"{existing} | {formatted_text}".strip(" |") if existing else formatted_text
        events.append({
            "event_type": "CORRECTION" if _has_recorded_value(case, effective_target) else "ANSWER",
            "field_id": effective_target,
            "value": merged_val,
            "domain": target_domain,
            "data_state": "present",
        })

    return events
