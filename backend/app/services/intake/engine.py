"""Gold-Standard Pre-MDT Intake Engine (INT-00) orchestrating screening, PHI guard, safety flags, and priority questions."""
from __future__ import annotations

import re
from typing import Any

from app.schemas import SyntheticCase
from app.services.intake.phi_guard import detect_phi
from app.services.intake.question_engine import generate_prioritized_questions
from app.services.intake.safety_flags import detect_safety_flags
from app.services.staging.clinical_normalizer import is_explicitly_answered_none, normalize_clinical_text


def screen_case_intake_v3(
    case: SyntheticCase,
    *,
    declined_domains: list[str] | None = None,
    screening_domains_spec: tuple[dict[str, Any], ...],
    use_llm_questions: bool = True,
    answered_question_keys: set[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic completeness screening + PHI guard + safety flags + prioritized questions."""
    declined = set(declined_domains or [])
    unknown_domains = declined.difference(item["domain"] for item in screening_domains_spec)
    if unknown_domains:
        raise ValueError("Unknown declined intake domain(s): " + ", ".join(sorted(unknown_domains)))

    # Normalize combined free text non-destructively
    raw_blob = " ".join(
        p for p in (case.case_summary, case.imaging_summary, case.pathology_summary) if p
    )
    norm = normalize_clinical_text(raw_blob, site_hint=case.primary_site)

    # 1. Clinical conflicts
    conflicts: list[dict[str, Any]] = []
    if getattr(case, "clinical_field_conflicts", None):
        for field_name, conflict_list in case.clinical_field_conflicts.items():
            if conflict_list:
                formatted_entries = [
                    c.model_dump(exclude_none=True) if hasattr(c, "model_dump") else c
                    for c in conflict_list
                ]
                conflicts.append({
                    "field_id": field_name,
                    "status": "UNRESOLVED",
                    "conflict_count": len(conflict_list),
                    "competing_entries": formatted_entries,
                })

    # 2. Domain completeness
    gaps: list[dict[str, str]] = []
    domain_results: list[dict[str, Any]] = []
    domain_questions: dict[str, str] = {}
    perf_val = str(getattr(case, "performance_status", None) or "").strip()
    has_named_perf_scale = bool(re.match(r"^(?:ecog|kps|karnofsky)\b", perf_val, re.IGNORECASE))
    comorb_list = getattr(case, "relevant_comorbidities", None) or []
    has_comorb_documented = bool([x for x in comorb_list if str(x or "").strip()])
    has_goals_or_willingness = bool(
        [x for x in (getattr(case, "patient_goals", None) or []) if str(x or "").strip()]
        or str(getattr(case, "patient_willingness", None) or "").strip()
    )

    for item in screening_domains_spec:
        domain_questions[item["domain"]] = item["question"]
        missing = []
        for field in item["fields"]:
            if field == "performance_status_scale" and has_named_perf_scale:
                continue
            if item["domain"] == "comorbidity_and_medications" and has_comorb_documented and field in ("current_medications", "known_allergies"):
                continue
            if item["domain"] in ("patient_preferences", "treatment_willingness") and has_goals_or_willingness:
                continue
            val = getattr(case, field, None)
            if is_explicitly_answered_none(val):
                continue
            if val is None or val == "" or (isinstance(val, list) and not val):
                missing.append(field)
        status = "DECLINED" if item["domain"] in declined else ("NEEDS_REVIEW" if missing else "DOCUMENTED")
        domain_results.append({
            "domain": item["domain"],
            "status": status,
            "missing_fields": missing,
        })
        if missing:
            gaps.extend({"domain": item["domain"], "field_id": field, "status": status} for field in missing)

    # 3. Pre-MDT Staging Audit (STG-00)
    staging_audit_payload: dict[str, Any] | None = None
    try:
        from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent
        stg = run_pre_mdt_staging_agent(case)
        staging_audit_payload = stg.model_dump(mode="json")
    except Exception:
        staging_audit_payload = None

    # 4. PHI Guard & RadOnc Safety Red Flags
    phi_alerts = detect_phi(raw_blob)
    safety_flags = detect_safety_flags(case, norm.normalized_text)

    # 5. Prioritized questions
    prioritized_questions = generate_prioritized_questions(
        case=case,
        screening_domains=domain_results,
        safety_flags=safety_flags,
        declined_domains=declined,
        staging_audit=staging_audit_payload,
        domain_questions=domain_questions,
        use_llm_questions=use_llm_questions,
        answered_question_keys=answered_question_keys,
    )

    documented_count = sum(1 for d in domain_results if d["status"] == "DOCUMENTED")
    readiness_score = round((documented_count / max(1, len(domain_results))) * 100.0, 1)

    return {
        "screening_version": "2.0.0",
        "case_snapshot": case.model_dump(exclude_none=True),
        "domains": domain_results,
        "gaps": gaps,
        "conflicts": conflicts,
        "questions": prioritized_questions,
        "declined_domains": sorted(declined),
        "staging_audit": staging_audit_payload,
        "ready_to_accept_with_gaps": True,
        "disclaimer": (
            "Completeness screening only; not clinical validation. Missing information remains unknown. "
            "Declining a question records a gap and does not imply a negative or normal finding."
        ),
        "phi_alerts": phi_alerts,
        "safety_flags": safety_flags,
        "next_question": prioritized_questions[0] if prioritized_questions else None,
        "intake_readiness_score": readiness_score,
        "normalizer_trace": norm.expansions_applied,
    }
