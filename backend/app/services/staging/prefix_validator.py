"""Strict Prefix & Temporal Staging Discipline Validator (c, p, yc, yp, r, a; TX/NX/MX)."""
from __future__ import annotations

import re
from typing import Any

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload


def _extract_prefix(token: str | None) -> str | None:
    if not token:
        return None
    m = re.match(r"^\s*(yc|yp|c|p|r|a)(?:T|N|M|Stage|[IVX])", token.strip(), re.IGNORECASE)
    if m:
        return m.group(1).lower()
    m2 = re.match(r"^\s*(yc|yp|c|p|r|a)(?=[0-4Xx]|is\b)", token.strip(), re.IGNORECASE)
    return m2.group(1).lower() if m2 else None


def validate_staging_prefixes(
    case: SyntheticCase,
    features: StagingFeaturePayload,
    derived_t: str | None,
    derived_n: str | None,
    derived_m: str | None,
) -> dict[str, Any]:
    """Validate c/p/yc/yp/r/a prefixes against prior_treatment_context and enforce TX/NX/MX."""
    ctx = features.prior_treatment_context
    expected_prefix = {
        "treatment_naive": "c",
        "post_surgery": "p",
        "post_neoadjuvant": "yp",
        "recurrent": "r",
        "not_reported": "c",
    }.get(ctx, "c")

    provided_tokens = [
        getattr(case, "clinical_t_stage", None),
        getattr(case, "clinical_n_stage", None),
        getattr(case, "clinical_m_stage", None),
        getattr(case, "pathological_t_stage", None),
        getattr(case, "pathological_n_stage", None),
        getattr(case, "pathological_m_stage", None),
        getattr(case, "stage_group", None),
        getattr(case, "verified_stage", None),
    ]
    found_prefixes = [p for p in (_extract_prefix(tok) for tok in provided_tokens) if p]
    if getattr(case, "pathological_t_stage", None) and "p" not in found_prefixes and "yp" not in found_prefixes:
        found_prefixes.append("p")

    provided_prefix = found_prefixes[0] if found_prefixes else None
    warnings: list[str] = []
    status = "valid"

    if ctx == "treatment_naive" and any(p in ("p", "yp") for p in found_prefixes):
        status = "mismatch"
        warnings.append(
            "Pathologic prefix ('p'/'yp') supplied on a treatment-naive / biopsy-only case; clinical prefix ('c') is required."
        )
    elif ctx == "post_neoadjuvant" and "p" in found_prefixes and "yp" not in found_prefixes:
        status = "mismatch"
        warnings.append(
            "Pathologic prefix ('p') supplied after neoadjuvant therapy; post-neoadjuvant prefix ('yp') is required."
        )

    for label, val in (("T", derived_t), ("N", derived_n), ("M", derived_m)):
        if val and val.upper().endswith("X"):
            if status == "valid":
                status = "warning"
            warnings.append(
                f"{label} category is '{val}' (not assessed in supplied documentation; never defaulted to 0)."
            )

    return {
        "expected_prefix": expected_prefix,
        "provided_prefix": provided_prefix,
        "status": status,
        "warnings": warnings,
    }
