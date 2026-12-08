"""Pre-MDT Clinical & Imaging Staging Agent (STG-00).

Runs deterministically before the 49-role MDT simulation begins:
1. When no staging is provided, derives provisional clinical T/N/M (using Nx/Mx when
   nodal or metastatic imaging is not documented—never silently inventing N0).
2. When staging IS provided, checks whether provided T, N, M, and stage group match
   the documented clinical and imaging findings, flagging any discrepancies.
"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

from app.schemas import SyntheticCase
from app.services.staging_anatomy_service import load_staging_catalogue
from app.services.staging_engine import derive_or_verify_staging


class PreMDTStagingAssessment(BaseModel):
    """Structured output of the Pre-MDT Staging Agent (STG-00)."""

    agent_id: str = "STG-00"
    agent_name: str = "Pre-MDT Clinical & Imaging Staging Agent"
    staging_locked: bool = True
    status: Literal["mapped", "unmapped"] = "mapped"
    mode: Literal[
        "provisional_derived",
        "verified_concordant",
        "discrepancy_detected",
        "insufficient_staging_data",
    ]
    applicable_system: str
    staging_reference_ids: list[str] = Field(default_factory=list)
    staging_rules_applied: list[str] = Field(default_factory=list)
    provided_staging: dict[str, str | None] = Field(default_factory=dict)
    provisional_tnm: dict[str, str | None] = Field(default_factory=dict)
    provisional_stage_label: str
    prognostic_stage_label: str | None = None
    risk_group: str | None = None
    anatomic_stage: dict[str, Any] | None = None
    prognostic_stage: dict[str, Any] | None = None
    clinical_risk_group: dict[str, Any] | None = None
    extraction_method: Literal["hybrid_llm_verified", "deterministic_fallback"] = "deterministic_fallback"
    prefix_validation: dict[str, Any] = Field(default_factory=dict)
    mandatory_workup_audit: list[dict[str, str]] = Field(default_factory=list)
    structured_discrepancies: list[dict[str, str]] = Field(default_factory=list)
    user_resolution: dict[str, str | None] = Field(
        default_factory=lambda: {"action": None, "override_reason": None, "resolved_at": None}
    )
    clinical_findings_used: list[str] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)
    correlation_notes: list[str] = Field(default_factory=list)
    missing_for_complete_staging: list[str] = Field(default_factory=list)
    missing_prognostic_factors: list[str] = Field(default_factory=list)
    summary: str
    safety_boundary: str = "educational_simulation_only"


def _match_staging_catalogue_rules(
    case: SyntheticCase,
    applicable_system: str,
    t_tok: str,
    n_tok: str,
    m_tok: str,
    site_key: str = "",
) -> tuple[list[str], list[str]]:
    """Select exact AJCC/UICC/FIGO reference IDs and rules applied from staging_anatomy_catalogue."""
    entries = load_staging_catalogue()
    by_id = {str(e.get("source_id", "")).upper(): e for e in entries}
    ref_ids: list[str] = []
    rules: list[str] = []

    gen = by_id.get("UICC-AJCC-TNM-GENERAL-RULES")
    if gen:
        ref_ids.append(gen["source_id"])
        for rule in (gen.get("key_innovations") or [])[:2]:
            rules.append(str(rule))

    sys_lower = applicable_system.lower()
    site_lower = (case.primary_site or "").lower()
    site_id = None
    if site_key == "endometrium":
        site_id = "FIGO-2023-ENDOMETRIUM"
    elif site_key == "cervix":
        site_id = "FIGO-2018-AJCC-CERVIX"
    elif site_key == "head_and_neck":
        if "hpv" in sys_lower or "p16+" in sys_lower:
            site_id = "AJCC-8TH-HPV-OROPHARYNX"
        elif "nasopharynx" in sys_lower or "nasopharynx" in site_lower:
            site_id = "AJCC-8TH-NASOPHARYNX"
        elif "larynx" in site_lower or "glott" in site_lower:
            site_id = "AJCC-8TH-LARYNX"
        elif "oropharynx" in site_lower or "tonsil" in site_lower or "base of tongue" in site_lower or "hypopharynx" in site_lower:
            site_id = "AJCC-8TH-NONHPV-OROPHARYNX"
        else:
            site_id = "AJCC-8TH-ORAL-CAVITY"
    elif site_key in ("lung_nsclc", "lung_sclc"):
        site_id = "AJCC-8TH-9TH-NSCLC"
    elif site_key == "breast":
        site_id = "AJCC-8TH-BREAST"
    elif site_key == "prostate":
        site_id = "AJCC-8TH-PROSTATE"
    elif site_key == "colorectal":
        site_id = "AJCC-8TH-COLORECTAL"
    elif site_key == "esophagus":
        site_id = "AJCC-8TH-ESOPHAGUS"

    site_entry = by_id.get(site_id) if site_id else None
    if site_entry:
        ref_ids.append(site_entry["source_id"])
        t_defs = site_entry.get("t_definitions") or {}
        n_defs = site_entry.get("n_definitions") or {}
        m_defs = site_entry.get("m_definitions") or {}
        if t_tok in t_defs:
            rules.append(f"{t_tok}: {t_defs[t_tok]}")
        if n_tok in n_defs:
            rules.append(f"{n_tok}: {n_defs[n_tok]}")
        if m_tok in m_defs:
            rules.append(f"{m_tok}: {m_defs[m_tok]}")

    return ref_ids, rules


def run_pre_mdt_staging_agent(case: SyntheticCase) -> PreMDTStagingAssessment:
    """Derive provisional staging or verify provided staging against clinical and imaging findings."""
    raw = derive_or_verify_staging(case)

    provided_t = case.clinical_t_stage or None
    provided_n = case.clinical_n_stage or None
    provided_m = case.clinical_m_stage or None
    provided_group = case.stage_group or None
    verified_stage = getattr(case, "verified_stage", None)
    has_provided = any([provided_t, provided_n, provided_m, provided_group, verified_stage])

    site_status: Literal["mapped", "unmapped"] = "unmapped" if raw.get("status") == "unmapped" else "mapped"
    derived_t = raw.get("derived_t_stage")
    derived_n = raw.get("derived_n_stage")
    derived_m = raw.get("derived_m_stage")
    derived_group = raw.get("derived_stage_group")
    prognostic_stage_label = raw.get("prognostic_stage_group")
    risk_group = raw.get("risk_group")
    discrepancies: list[str] = list(raw.get("discrepancies") or [])
    correlation_notes: list[str] = list(raw.get("correlation_notes") or [])
    missing_prognostic: list[str] = list(raw.get("missing_prognostic_factors") or [])

    t_tok = derived_t or (provided_t.strip() if provided_t else "Tx")
    n_tok = derived_n or (provided_n.strip() if provided_n else "Nx")
    m_tok = derived_m or (provided_m.strip() if provided_m else "Mx")
    eff_group = verified_stage or derived_group or provided_group
    group_suffix = f" ({eff_group})" if eff_group else ""
    exp_pref = (raw.get("prefix_validation") or {}).get("expected_prefix") or "c"
    t_disp = t_tok if str(t_tok).lower().startswith(("c", "p", "yc", "yp")) else f"{exp_pref}{t_tok}"
    if not verified_stage and eff_group == "ypT0 ypN0 (pCR)":
        provisional_stage_label = f"ypT0 ypN0 {m_tok} (pCR)"
    else:
        provisional_stage_label = verified_stage or f"{t_disp} {n_tok} {m_tok}{group_suffix}"

    findings: list[str] = []
    if raw.get("tumor_size_cm") is not None:
        findings.append(f"Primary tumor dimension documented: {raw['tumor_size_cm']} cm.")
    node_details = raw.get("node_features") or {}
    if derived_n:
        findings.append(
            f"Nodal assessment: {node_details.get('description', 'documented')} -> {derived_n}."
        )
    if derived_m:
        findings.append(f"Metastatic workup: {derived_m}.")
    if case.imaging_summary:
        findings.append(f"Imaging summary: {case.imaging_summary.strip()}")

    missing: list[str] = []
    if site_status == "mapped":
        if not derived_t and not provided_t:
            missing.append("Primary tumor dimension or local anatomical extent (Tx).")
        if not derived_n and not provided_n:
            missing.append("Regional nodal imaging or examination (Nx — do not assume N0).")
        if not derived_m and not provided_m:
            missing.append("Distant metastatic workup (Mx — do not assume M0).")
        missing.extend(missing_prognostic)
    else:
        if not has_provided:
            missing.append("Site-specific staging confirmation (site not mapped to deterministic TNM table).")

    res_obj = getattr(case, "staging_resolution", None)
    res_action = getattr(res_obj, "action", None)
    res_reason = getattr(res_obj, "override_reason", None)

    if res_action == "kept_provided_override" and has_provided:
        mode = "verified_concordant"
        prov_lbl = f"{provided_t or ''} {provided_n or ''} {provided_m or ''} ({provided_group or ''})".strip()
        provisional_stage_label = verified_stage or prov_lbl or provisional_stage_label
        summary = (
            f"User retained provided staging ({provisional_stage_label}) via Page 3 override"
            + (f": {res_reason}" if res_reason else ".")
        )
        if res_reason:
            correlation_notes.append(f"User override reason: {res_reason}")
    elif verified_stage:
        mode: Literal[
            "provisional_derived",
            "verified_concordant",
            "discrepancy_detected",
            "insufficient_staging_data",
        ] = "verified_concordant"
        discrepancies = []
        summary = f"Pre-board audited and user-confirmed stage: {verified_stage}."
    elif site_status == "unmapped":
        mode = "verified_concordant" if has_provided else "insufficient_staging_data"
        summary = (
            f"Unmapped primary site ({case.primary_site or 'unspecified'}): preserving user-supplied staging ({provisional_stage_label}) without cross-site fallback."
            if has_provided
            else "Primary site is unmapped to deterministic TNM tables; confirm staging fields on Page 3 Case Audit."
        )
    elif has_provided and discrepancies:
        mode = "discrepancy_detected"
        summary = (
            f"Provided staging does not fully match clinical and imaging findings: {discrepancies[0]} "
            f"Provisional imaging-correlated staging is {provisional_stage_label} under {raw.get('applicable_system', 'AJCC 8th Edition')}."
        )
    elif has_provided:
        mode = "verified_concordant"
        summary = (
            f"Provided staging is concordant with documented clinical and imaging findings ({provisional_stage_label} "
            f"under {raw.get('applicable_system', 'AJCC 8th Edition')}). "
            f"{'All core T/N/M components are documented.' if not missing else 'Remaining gaps: ' + missing[0]}"
        )
    elif derived_t or derived_n or derived_m:
        mode = "provisional_derived"
        summary = (
            f"No formal staging was supplied; provisional pre-MDT staging derived from clinical and imaging findings is "
            f"{provisional_stage_label} ({raw.get('applicable_system', 'AJCC 8th Edition')}). "
            f"{'Unreported components remain Nx/Mx and must not be assumed negative.' if missing else 'All core components were derived from supplied findings.'}"
        )
    else:
        mode = "insufficient_staging_data"
        summary = (
            "Insufficient clinical and imaging details were supplied to derive T, N, or M staging. "
            "All specialists must treat staging as Tx Nx Mx rather than assuming early-stage or node-negative disease."
        )

    applicable_system = str(raw.get("applicable_system") or "AJCC 8th Edition")
    ref_ids, rules_applied = _match_staging_catalogue_rules(
        case, applicable_system, t_tok, n_tok, m_tok, site_key=str(raw.get("site_key") or "")
    )

    res_obj = getattr(case, "staging_resolution", None)
    user_resolution = {
        "action": getattr(res_obj, "action", None),
        "override_reason": getattr(res_obj, "override_reason", None),
        "resolved_at": getattr(res_obj, "resolved_at", None),
    }

    return PreMDTStagingAssessment(
        staging_locked=True,
        status=site_status,
        mode=mode,
        applicable_system=applicable_system,
        staging_reference_ids=ref_ids,
        staging_rules_applied=rules_applied,
        provided_staging={
            "clinical_t": provided_t,
            "clinical_n": provided_n,
            "clinical_m": provided_m,
            "stage_group": provided_group,
        },
        provisional_tnm={
            "t": derived_t,
            "n": derived_n,
            "m": derived_m,
            "stage_group": derived_group,
        },
        provisional_stage_label=provisional_stage_label,
        prognostic_stage_label=prognostic_stage_label,
        risk_group=risk_group,
        anatomic_stage=raw.get("anatomic_stage"),
        prognostic_stage=raw.get("prognostic_stage"),
        clinical_risk_group=raw.get("clinical_risk_group"),
        extraction_method=raw.get("extraction_method") or "deterministic_fallback",
        prefix_validation=raw.get("prefix_validation") or {},
        mandatory_workup_audit=list(raw.get("mandatory_workup_audit") or []),
        structured_discrepancies=list(raw.get("structured_discrepancies") or []),
        user_resolution=user_resolution,
        clinical_findings_used=findings,
        discrepancies=discrepancies,
        correlation_notes=correlation_notes,
        missing_for_complete_staging=missing,
        missing_prognostic_factors=missing_prognostic,
        summary=summary,
    )


PreMdtStagingOutput = PreMDTStagingAssessment
