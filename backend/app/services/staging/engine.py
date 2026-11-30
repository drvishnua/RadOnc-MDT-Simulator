"""Unified Hybrid Pan-Oncology STG-00 Staging Engine."""
from __future__ import annotations

import re
from typing import Any

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import extract_features_hybrid
from app.services.staging.prefix_validator import validate_staging_prefixes
from app.services.staging.systems.registry import run_site_staging
from app.services.staging.workup_audit import audit_mandatory_workup


def _norm_tnm_tok(val: str | None) -> str:
    if not val:
        return ""
    return re.sub(r"^(?:yc|yp|c|p|r|a)", "", val.strip(), flags=re.IGNORECASE).upper()


def _norm_stage_group(val: str | None) -> str:
    if not val:
        return ""
    s = val.strip().upper()
    s = re.sub(r"\bFIGO\b", "", s).strip()
    s = re.sub(r"\bSTAGE\b", "", s).strip()
    return re.sub(r"\s+", " ", s)


def derive_or_verify_staging(
    case: SyntheticCase,
    role_id: str = "",
    *,
    enable_llm: bool | None = None,
    ollama_client: Any = None,
) -> dict[str, Any]:
    """Correlate provided staging or derive latest AJCC/FIGO/WHO/Lugano/R-ISS stage."""
    features, extraction_method = extract_features_hybrid(
        case,
        ollama_client=ollama_client,
        enable_llm=enable_llm,
    )
    site_res = run_site_staging(case, features)

    provided_t = getattr(case, "clinical_t_stage", None) or getattr(case, "pathological_t_stage", None)
    provided_n = getattr(case, "clinical_n_stage", None) or getattr(case, "pathological_n_stage", None)
    provided_m = getattr(case, "clinical_m_stage", None) or getattr(case, "pathological_m_stage", None)
    provided_group = (
        getattr(case, "stage_group", None)
        or getattr(case, "clinical_stage_group", None)
        or getattr(case, "pathological_stage_group", None)
    )

    if site_res.status == "unmapped":
        return {
            "status": "unmapped",
            "site_key": "unmapped",
            "applicable_system": site_res.applicable_system,
            "verification_status": "unmapped_requires_confirmation",
            "extraction_method": extraction_method,
            "derived_t_stage": None,
            "derived_n_stage": None,
            "derived_m_stage": None,
            "derived_stage_group": None,
            "anatomic_stage": None,
            "prognostic_stage": None,
            "clinical_risk_group": None,
            "prognostic_stage_group": None,
            "risk_group": None,
            "tumor_size_cm": features.tumor_size_cm,
            "node_features": {
                "involved": features.nodal_positive,
                "count": features.nodal_count,
                "max_size_cm": features.nodal_max_cm,
                "laterality": features.nodal_laterality,
                "stations": features.nodal_stations,
                "ene": features.extranodal_extension,
            },
            "hpv_p16_status": features.biomarkers.p16_hpv,
            "prefix_validation": validate_staging_prefixes(case, features, None, None, None),
            "mandatory_workup_audit": [],
            "prognostic_factors": features.biomarkers.model_dump(),
            "missing_prognostic_factors": [],
            "clinical_findings_used": [],
            "correlation_notes": site_res.correlation_notes,
            "discrepancies": [],
            "structured_discrepancies": [],
            "concordant": True,
            "provided_staging_summary": {
                "t": provided_t,
                "n": provided_n,
                "m": provided_m,
                "stage_group": provided_group,
            },
        }

    prefix_validation = validate_staging_prefixes(
        case, features, site_res.t, site_res.n, site_res.m
    )
    workup_audit = audit_mandatory_workup(site_res.site_key, features, case)

    discrepancies: list[str] = []
    structured_discrepancies: list[dict[str, str]] = []

    def _add_disc(field: str, prov: str, deriv: str, explanation: str, severity: str = "high") -> None:
        discrepancies.append(f"{field}: provided '{prov}' vs. derived '{deriv}' ({explanation})")
        structured_discrepancies.append(
            {
                "field": field,
                "provided_value": prov,
                "derived_value": deriv,
                "severity": severity,
                "rule_citation": site_res.rule_citation,
                "explanation": explanation,
            }
        )

    if provided_t and site_res.t and site_res.t not in ("TX", "NA"):
        if _norm_tnm_tok(provided_t) != _norm_tnm_tok(site_res.t):
            # Allow sub-tier match e.g. T1 vs T1b
            pt, dt = _norm_tnm_tok(provided_t), _norm_tnm_tok(site_res.t)
            if not (dt.startswith(pt) or pt.startswith(dt)):
                _add_disc("T", provided_t, site_res.t, f"Documented tumor extent maps to {site_res.t}")

    if provided_n and site_res.n and site_res.n not in ("NX", "NA"):
        pn, dn = _norm_tnm_tok(provided_n), _norm_tnm_tok(site_res.n)
        if pn != dn and not (dn.startswith(pn) or pn.startswith(dn)):
            _add_disc("N", provided_n, site_res.n, f"Documented nodal findings map to {site_res.n}")

    if provided_m and site_res.m and site_res.m not in ("MX", "NA"):
        pm, dm = _norm_tnm_tok(provided_m), _norm_tnm_tok(site_res.m)
        if pm != dm and not (dm.startswith(pm) or pm.startswith(dm)):
            _add_disc("M", provided_m, site_res.m, f"Documented metastatic status maps to {site_res.m}")

    if provided_group and site_res.stage_group and "Pending" not in site_res.stage_group:
        if _norm_stage_group(provided_group) != _norm_stage_group(site_res.stage_group):
            # Also check if prognostic stage matches provided_group
            prog_sg = (site_res.prognostic_stage or {}).get("stage_group")
            if not (prog_sg and _norm_stage_group(provided_group) == _norm_stage_group(prog_sg)):
                _add_disc(
                    "Stage Group",
                    provided_group,
                    site_res.stage_group,
                    f"Derived {site_res.applicable_system} group is {site_res.stage_group}",
                )

    if prefix_validation.get("status") == "mismatch":
        for warn in prefix_validation.get("warnings") or []:
            _add_disc(
                "Prefix",
                str(prefix_validation.get("provided_prefix") or "p"),
                str(prefix_validation.get("expected_prefix") or "c"),
                warn,
                severity="medium",
            )

    anatomic_stage = {
        "system": site_res.applicable_system,
        "t": site_res.t,
        "n": site_res.n,
        "m": site_res.m,
        "stage_group": site_res.stage_group,
        "label": site_res.label,
        "rule_citation": site_res.rule_citation,
    }

    has_provided = any([provided_t, provided_n, provided_m, provided_group])
    verification_status = (
        "discrepancy_detected"
        if discrepancies
        else ("verified_concordant" if has_provided else "provisional_derived")
    )

    derived_t_out = None if site_res.t == "TX" else site_res.t
    derived_n_out = None if site_res.n == "NX" else site_res.n
    derived_m_out = None if site_res.m == "MX" else site_res.m

    return {
        "status": "mapped",
        "site_key": site_res.site_key,
        "applicable_system": site_res.applicable_system,
        "verification_status": verification_status,
        "extraction_method": extraction_method,
        "derived_t_stage": derived_t_out,
        "derived_n_stage": derived_n_out,
        "derived_m_stage": derived_m_out,
        "derived_stage_group": site_res.stage_group,
        "provisional_stage_label": site_res.label,
        "anatomic_stage": anatomic_stage,
        "prognostic_stage": site_res.prognostic_stage,
        "clinical_risk_group": site_res.clinical_risk_group,
        "prognostic_stage_group": (site_res.prognostic_stage or {}).get("stage_group"),
        "risk_group": (site_res.clinical_risk_group or {}).get("risk_group"),
        "tumor_size_cm": features.tumor_size_cm,
        "node_features": {
            "involved": features.nodal_positive,
            "count": features.nodal_count,
            "max_size_cm": features.nodal_max_cm,
            "laterality": features.nodal_laterality,
            "stations": features.nodal_stations,
            "ene": features.extranodal_extension,
        },
        "hpv_p16_status": features.biomarkers.p16_hpv,
        "prefix_validation": prefix_validation,
        "mandatory_workup_audit": workup_audit,
        "prognostic_factors": features.biomarkers.model_dump(),
        "missing_prognostic_factors": site_res.missing_prognostic_factors,
        "clinical_findings_used": site_res.findings_used,
        "correlation_notes": site_res.correlation_notes + site_res.high_risk_flags,
        "discrepancies": discrepancies,
        "structured_discrepancies": structured_discrepancies,
        "concordant": len(discrepancies) == 0,
        "provided_staging_summary": {
            "t": provided_t,
            "n": provided_n,
            "m": provided_m,
            "stage_group": provided_group,
        },
    }
