"""Backward-compatible facade for the modular Hybrid Pan-Oncology STG-00 Staging Engine.

All core implementation now lives under `backend/app/services/staging/`.
"""
from __future__ import annotations

from typing import Any

from app.services.staging.engine import derive_or_verify_staging
from app.services.staging.systems.breast import _derive_anatomic_stage as _breast_anatomic_stage
from app.services.staging.systems.thoracic import _nsclc_stage_group


def _derive_stage_group(
    applicable_system: str,
    t: str | None,
    n: str | None,
    m: str | None,
    *,
    hpv_p16: str = "not_reported",
    site_key: str = "",
    prognostic_factors: dict[str, Any] | None = None,
) -> str | None:
    """Backward-compatible stage-group lookup helper for unit tests."""
    if site_key == "unmapped" or not m:
        return None
    sys_l = (applicable_system or "").lower()
    factors = prognostic_factors or {}

    if site_key == "lung_sclc" or "valsg" in sys_l or ("sclc" in sys_l and "nsclc" not in sys_l):
        return "Extensive Stage" if str(m).upper().startswith("M1") else "Limited Stage"
    if site_key == "myeloma" or "r-iss" in sys_l:
        if factors.get("b2m_high") and (factors.get("ldh_elevated") or factors.get("high_risk_fish")):
            return "R-ISS Stage III"
        if factors.get("riss_low"):
            return "R-ISS Stage I"
        return "R-ISS Stage II"
    if site_key == "cns" or "who cns" in sys_l:
        if factors.get("idh") == "mutant" and factors.get("grade") in (2, 3, "G2", "G3"):
            return f"WHO Grade {str(factors.get('grade')).lstrip('G')}"
        return "WHO Grade 4"

    if not t or not n:
        return None

    if site_key == "breast" or "breast" in sys_l:
        return _breast_anatomic_stage(t, n, m)
    if site_key == "lung_nsclc" or "nsclc" in sys_l:
        return _nsclc_stage_group(t, n, m)
    if site_key == "cervix" or "cervix" in sys_l:
        if m == "M1":
            return "Stage IVB"
        if n == "N2":
            return "Stage IIIC2"
        if n == "N1":
            return "Stage IIIC1"
        if t == "T3b":
            return "Stage IIIB"
        if t == "T3a":
            return "Stage IIIA"
        if t == "T2b":
            return "Stage IIB"
        return "Stage IB"
    if site_key == "endometrium":
        if m == "M1":
            return "Stage IVB"
        if n != "N0":
            return "Stage IIIC"
        if t == "T2":
            return "Stage II"
        return "Stage I"
    if site_key == "ovary":
        if m == "M1":
            return "Stage IV"
        if t == "T3" or n != "N0":
            return "Stage IIIC"
        if t == "T2":
            return "Stage II"
        return "Stage I"
    if site_key == "esophagus":
        if m == "M1":
            return "Stage IVB"
        if t == "T3" and n == "N1":
            return "Stage IIIB"
        if n != "N0":
            return "Stage IIIA"
        return "Stage II"
    if site_key == "anal":
        if m == "M1":
            return "Stage IV"
        if t in ("T3", "T4") and n != "N0":
            return "Stage IIIC"
        if n != "N0":
            return "Stage IIIA"
        if t == "T3":
            return "Stage IIB"
        return "Stage IIA"
    if site_key in ("stomach", "gastric"):
        if m == "M1":
            return "Stage IV"
        if t == "T3" and n == "N0":
            return "Stage IIA"
        return "Stage III" if n != "N0" else "Stage I"
    if site_key == "pancreas":
        if m == "M1":
            return "Stage IV"
        if t == "T2" and n == "N1":
            return "Stage IIB"
        return "Stage III" if t == "T4" else "Stage I"
    if site_key == "hcc":
        if m == "M1":
            return "Stage IVB"
        if n != "N0":
            return "Stage IVA"
        return "Stage I" if t in ("T1", "T2") else "Stage III"
    if site_key == "prostate" or "prostate" in sys_l:
        if m == "M1":
            return "Stage IVB"
        if n == "N1":
            return "Stage IVA"
        ggg = factors.get("gleason_grade_group")
        psa = factors.get("psa")
        if ggg == 5:
            return "Stage IIIC"
        if t in ("T3", "T3a", "T3b", "T4"):
            return "Stage IIIB"
        if psa is not None and float(psa) >= 20.0:
            return "Stage IIIA"
        if ggg in (3, 4):
            return "Stage IIC"
        if ggg == 2 or t in ("T2b", "T2c"):
            return "Stage IIB"
        return "Stage I"
    if site_key == "bladder":
        if m == "M1":
            return "Stage IVB"
        if n != "N0" or t == "T4":
            return "Stage IIIA"
        return "Stage II" if t == "T2" else "Stage I"
    if site_key == "kidney":
        if m == "M1":
            return "Stage IV"
        if t.startswith("T3") or n != "N0":
            return "Stage III"
        return "Stage II" if t.startswith("T2") else "Stage I"
    if site_key == "testis":
        if m == "M1":
            return "Stage III"
        return "Stage II" if n != "N0" else "Stage I"
    if site_key == "lymphoma":
        return "Stage IV" if m == "M1" else ("Stage III" if n == "N2" else ("Stage II" if t == "T2" else "Stage I"))
    if site_key == "sarcoma":
        if m == "M1" or n != "N0":
            return "Stage IV"
        return "Stage IIIA" if t == "T3" else "Stage II"
    if site_key == "melanoma":
        if m == "M1":
            return "Stage IV"
        return "Stage III" if n != "N0" else "Stage II"
    if site_key == "thyroid":
        age = factors.get("age_years") or 45
        if age < 55:
            return "Stage II" if m == "M1" else "Stage I"
        return "Stage IVB" if m == "M1" else ("Stage II" if n != "N0" else "Stage I")
    if site_key == "colorectal" or "colorectal" in sys_l or "rectal" in sys_l:
        if m == "M1":
            return "Stage IV"
        if n in ("N2", "N2a", "N2b") and t in ("T3", "T4", "T4a", "T4b"):
            return "Stage IIIC"
        if (t in ("T3", "T4a") and n in ("N1", "N1a", "N1b", "N1c")) or (t == "T4b" and n != "N0"):
            return "Stage IIIB"
        if t in ("T1", "T2") and n in ("N1", "N1a", "N1b", "N1c"):
            return "Stage IIIA"
        if t == "T3" and n == "N0":
            return "Stage IIA"
        return "Stage I"
    if site_key == "head_and_neck" or "oropharynx" in sys_l or "head" in sys_l:
        is_hpv = "hpv/p16-positive" in sys_l or "hpv-positive" in sys_l or hpv_p16 == "positive"
        if m == "M1":
            return "Stage IV" if is_hpv else "Stage IVC"
        if is_hpv:
            if t in ("T4", "T4a", "T4b") or n == "N3":
                return "Stage III"
            if (t == "T3" and n in ("N0", "N1", "N2")) or (t in ("T0", "T1", "T2") and n == "N2"):
                return "Stage II"
            return "Stage I"
        if t == "T4b" or n in ("N3", "N3a", "N3b"):
            return "Stage IVB"
        if t == "T4a" or n in ("N2", "N2a", "N2b", "N2c"):
            return "Stage IVA"
        if t == "T3" or n == "N1":
            return "Stage III"
        if t == "T2" and n == "N0":
            return "Stage II"
        return "Stage I"
    return None


__all__ = ["_derive_stage_group", "derive_or_verify_staging"]
