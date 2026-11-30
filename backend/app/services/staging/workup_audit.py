"""Site-Specific Mandatory Staging Workup Audit for STG-00."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text


def _item(name: str, status: str, rationale: str) -> dict[str, str]:
    return {"item": name, "status": status, "rationale": rationale}


def audit_mandatory_workup(
    site_key: str,
    features: StagingFeaturePayload,
    case: SyntheticCase,
) -> list[dict[str, str]]:
    """Return structured per-site staging workup checklist (present / missing_mandatory / missing_recommended)."""
    _, _, _, _, combined = collect_case_text(case)
    w = features.workup_completed
    has_pet_ct = bool(w.get("pet_ct") or any(k in combined for k in ("fdg-avid", "fdg avid", "suvmax")))
    b = features.biomarkers
    audit: list[dict[str, str]] = []

    if site_key == "head_and_neck":
        sub = f"{features.primary_site or ''} {features.subsite or ''} {combined}".lower()
        if any(k in sub for k in ("oropharynx", "tonsil", "base of tongue")):
            audit.append(
                _item(
                    "p16 / HPV Status",
                    "present" if b.p16_hpv != "not_reported" else "missing_mandatory",
                    "Mandatory to select AJCC 8th HPV-positive vs. HPV-negative oropharyngeal staging.",
                )
            )
        is_oropharynx = any(k in sub for k in ("oropharynx", "tonsil", "base of tongue", "soft palate"))
        if not is_oropharynx and any(k in sub for k in ("oral", "tongue", "buccal", "floor of mouth", "gingiva")):
            audit.append(
                _item(
                    "Depth of Invasion (DOI, mm)",
                    "present" if features.depth_of_invasion_mm is not None else "missing_mandatory",
                    "Mandatory for AJCC 8th Oral Cavity T-category (<=5 mm, >5-10 mm, >10 mm).",
                )
            )
    elif site_key == "colorectal":
        audit.append(
            _item(
                "Pelvic / Rectal MRI",
                "present" if w.get("pelvic_mri") else "missing_mandatory",
                "Mandatory for local T/N and mesorectal fascia assessment in rectal cancer.",
            )
        )
        audit.append(
            _item(
                "MRF & EMVI Status",
                "present" if (b.mrf_status != "not_reported" and b.emvi_status != "not_reported") else "missing_recommended",
                "MRF and EMVI refine neoadjuvant TNT vs. CRT risk stratification.",
            )
        )
        audit.append(
            _item(
                "MMR / MSI Status",
                "present" if b.mmr_status != "not_reported" else "missing_recommended",
                "Guides immunotherapy vs. standard TNT eligibility.",
            )
        )
    elif site_key == "lung_nsclc":
        audit.append(
            _item(
                "FDG PET-CT",
                "present" if has_pet_ct else "missing_mandatory",
                "Mandatory for mediastinal nodal and occult distant metastasis staging in locally advanced NSCLC.",
            )
        )
        audit.append(
            _item(
                "Brain MRI",
                "present" if w.get("brain_mri") else "missing_mandatory",
                "Mandatory to exclude occult CNS metastases in Stage II-III NSCLC.",
            )
        )
    elif site_key == "prostate":
        audit.append(
            _item(
                "Baseline PSA",
                "present" if b.psa is not None else "missing_mandatory",
                "Mandatory for AJCC 8th Prognostic Stage Group and NCCN Risk Stratification.",
            )
        )
        audit.append(
            _item(
                "Gleason / ISUP Grade Group",
                "present" if b.gleason_grade_group is not None else "missing_mandatory",
                "Mandatory for AJCC 8th Prognostic Stage Group and NCCN Risk Stratification.",
            )
        )
    elif site_key == "breast":
        missing = [
            lbl
            for lbl, val in (
                ("ER", b.er),
                ("PR", b.pr),
                ("HER2", b.her2),
                ("Grade", b.grade),
            )
            if val == "not_reported"
        ]
        audit.append(
            _item(
                "ER / PR / HER2 / Histologic Grade",
                "present" if not missing else "missing_mandatory",
                "Mandatory for AJCC 8th Clinical/Pathologic Prognostic Staging"
                + (f" (missing: {', '.join(missing)})." if missing else "."),
            )
        )
    elif site_key == "cervix":
        audit.append(
            _item(
                "Pelvic MRI",
                "present" if w.get("pelvic_mri") else "missing_mandatory",
                "Mandatory for parametrial, vaginal, and tumor size assessment (FIGO 2018).",
            )
        )
        audit.append(
            _item(
                "FDG PET-CT",
                "present" if has_pet_ct else "missing_mandatory",
                "Mandatory for pelvic/para-aortic nodal (IIIC1/IIIC2) and distant staging.",
            )
        )
    elif site_key == "endometrium":
        audit.append(
            _item(
                "Molecular Profile (POLE / MMR / p53)",
                "present"
                if (b.pole_mut != "not_reported" or b.mmr_status != "not_reported" or b.p53_abn != "not_reported")
                else "missing_mandatory",
                "Required for FIGO 2023 molecular up/down-staging (POLEmut, p53abn, MMRd).",
            )
        )
    elif site_key == "cns":
        missing = [
            lbl
            for lbl, val in (("IDH", b.idh), ("1p/19q", b.codeletion_1p19q), ("MGMT", b.mgmt))
            if val == "not_reported"
        ]
        audit.append(
            _item(
                "WHO 2021 Molecular Markers (IDH / 1p19q / MGMT)",
                "present" if not missing else "missing_mandatory",
                "Required for WHO 2021 integrated CNS tumor classification"
                + (f" (missing: {', '.join(missing)})." if missing else "."),
            )
        )
    elif site_key == "lymphoma":
        audit.append(
            _item(
                "FDG PET-CT",
                "present" if has_pet_ct else "missing_mandatory",
                "Mandatory for Lugano staging.",
            )
        )
        audit.append(
            _item(
                "B-Symptoms & Bulky Disease Assessment",
                "present" if (b.b_symptoms != "not_reported" and b.bulky_disease is not None) else "missing_mandatory",
                "Required for A/B designation and favorable vs. unfavorable stratification.",
            )
        )
    elif site_key == "myeloma":
        missing = [
            lbl
            for lbl, val in (
                ("LDH", b.ldh),
                ("Beta-2 Microglobulin", b.beta2_microglobulin),
                ("Albumin", b.albumin),
                ("High-Risk FISH", b.high_risk_fish),
            )
            if val == "not_reported"
        ]
        audit.append(
            _item(
                "R-ISS Labs & Cytogenetics (LDH / B2M / Albumin / FISH)",
                "present" if not missing else "missing_mandatory",
                "Mandatory for R-ISS Stage I-III derivation"
                + (f" (missing: {', '.join(missing)})." if missing else "."),
            )
        )

    return audit
