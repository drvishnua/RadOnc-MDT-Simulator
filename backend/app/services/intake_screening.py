"""Deterministic pre-MDT intake completeness screening.

This module identifies absent information and clinical contradictions only.
It never infers clinical values, interprets a missing field as a negative,
or changes the supplied case.
"""
from __future__ import annotations

from typing import Any

from app.schemas import SyntheticCase


# Each prompt is an information request, not a clinical recommendation.
_SCREENING_DOMAINS: tuple[dict[str, Any], ...] = (
    {
        "domain": "patient_and_disease",
        "fields": ("age_years", "sex_at_birth", "primary_site", "histology"),
        "question": "Could you provide the patient's age, sex at birth, primary cancer site and histology, if known?",
    },
    {
        "domain": "staging_and_investigations",
        "fields": (
            "clinical_t_stage",
            "clinical_n_stage",
            "clinical_m_stage",
            "stage_group",
            "staging_system",
            "staging_edition",
            "pathology_summary",
            "imaging_summary",
            "relevant_investigations",
        ),
        "question": "What staging information and investigation reports are available (including the TNM system/edition, if documented)?",
    },
    {
        "domain": "comorbidity_and_medications",
        "fields": ("relevant_comorbidities", "current_medications", "known_allergies"),
        "question": "Are there any known comorbidities, current medications or allergies? If none are known, please say so explicitly.",
    },
    {
        "domain": "performance_and_function",
        "fields": ("performance_status", "performance_status_scale", "social_context"),
        "question": "Is a performance status (with scale) documented, and is there relevant functional, family or social context?",
    },
    {
        "domain": "treatment_history",
        "fields": ("prior_treatment",),
        "question": "Has the patient received any prior cancer-directed treatment? Please include details if available.",
    },
    {
        "domain": "patient_preferences",
        "fields": ("patient_goals",),
        "question": "What are the patient's stated goals, preferences and willingness regarding treatment, if discussed?",
    },
    {
        "domain": "treatment_willingness",
        "fields": ("patient_willingness",),
        "question": "Has the patient expressed willingness, goals or refusal regarding specific treatment modalities (surgery, radiotherapy, systemic therapy)?",
    },
)

def screen_case_intake(
    case: SyntheticCase,
    *,
    declined_domains: list[str] | None = None,
    use_llm_questions: bool = True,
    answered_question_keys: set[str] | None = None,
) -> dict[str, Any]:
    """Return missing-field, PHI, safety-flag, and contradiction prompts while preserving the input snapshot."""
    from app.services.intake.engine import screen_case_intake_v3

    return screen_case_intake_v3(
        case,
        declined_domains=declined_domains,
        screening_domains_spec=_SCREENING_DOMAINS,
        use_llm_questions=use_llm_questions,
        answered_question_keys=answered_question_keys,
    )
