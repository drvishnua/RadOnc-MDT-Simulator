"""Head & Neck Deterministic Staging (AJCC 8th/9th: HPV+/HPV- Oropharynx, Oral Cavity DOI, Larynx, Hypopharynx, Nasopharynx, Salivary, CUP)."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase
from app.services.staging.clinical_normalizer import normalize_tnm_component
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def stage_head_and_neck(case: SyntheticCase, features: StagingFeaturePayload) -> SiteStagingResult:
    site, _, _, _, combined = collect_case_text(case)
    sub_blob = f"{site} {features.subsite or ''} {combined}".lower()
    b = features.biomarkers
    findings: list[str] = []

    is_nasopharynx = "nasopharynx" in sub_blob or ("unknown primary" in sub_blob and b.ebv == "positive")
    is_oropharynx = any(k in sub_blob for k in ("oropharynx", "tonsil", "base of tongue", "soft palate")) or bool(
        re.search(r"\bbot\b", sub_blob)
    )
    is_cup = "unknown primary" in sub_blob or "cup" in sub_blob
    is_hpv_pos = (is_oropharynx or is_cup) and b.p16_hpv == "positive"
    is_oral_cavity = (not is_oropharynx) and (
        any(
            k in sub_blob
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
        or bool(re.search(r"\brmt\b", sub_blob))
    )
    is_larynx = any(k in sub_blob for k in ("larynx", "glott", "supraglott", "subglott", "vocal cord"))

    # T category
    if is_cup:
        t = "T0"
        findings.append("Occult primary (T0)")
    elif is_oral_cavity and features.depth_of_invasion_mm is not None:
        sz = features.tumor_size_cm or 2.0
        doi = features.depth_of_invasion_mm
        findings.append(f"Oral cavity tumor {sz} cm, DOI {doi} mm")
        if any(k in combined for k in ("mandible", "maxilla", "skin", "masticator")):
            t = "T4a"
        elif sz > 4.0 or doi > 10.0:
            t = "T3"
        elif sz > 2.0 or doi > 5.0:
            t = "T2"
        else:
            t = "T1"
    elif is_larynx:
        if "cartilage" in combined or "extrinsic" in combined:
            t = "T4a"
        elif "vocal cord fixation" in combined or "fixed vocal cord" in combined or "paraglottic" in combined:
            t = "T3"
        elif (
            "impaired vocal cord" in combined
            or ("glott" in sub_blob and ("supraglott" in combined or "subglott" in combined))
            or ("supraglott" in combined and "extension" in combined)
        ):
            t = "T2"
        else:
            t = "TX"
        if t != "TX":
            findings.append(f"Laryngeal T-category ({t})")
    elif any(k in combined for k in ("carotid", "prevertebral", "mediastin")):
        t = "T4b"
    elif any(k in combined for k in ("mandible", "pterygoid", "hard palate", "extrinsic tongue")):
        t = "T4a"
    elif features.tumor_size_cm is not None:
        sz = features.tumor_size_cm
        findings.append(f"Primary tumor {sz} cm")
        if sz <= 2.0:
            t = "T1"
        elif sz <= 4.0:
            t = "T2"
        else:
            t = "T3"
    else:
        t = "TX"

    # N category
    if features.nodal_positive is False:
        n = "N0"
        findings.append("No cervical lymphadenopathy (N0)")
    elif features.nodal_positive is True:
        nsz = features.nodal_max_cm or 2.0
        if is_hpv_pos:
            if features.nodal_laterality in ("contralateral", "bilateral"):
                n = "N2"
            elif nsz > 6.0:
                n = "N3"
            else:
                n = "N1"
        elif is_nasopharynx:
            if "supraclavicular" in combined or nsz > 6.0:
                n = "N3"
            elif features.nodal_laterality == "bilateral":
                n = "N2"
            else:
                n = "N1"
        else:
            if features.extranodal_extension is True or nsz > 6.0:
                n = "N3b" if features.extranodal_extension else "N3a"
            elif features.nodal_laterality in ("contralateral", "bilateral"):
                n = "N2c"
            elif (features.nodal_count or 1) > 1:
                n = "N2b"
            elif nsz > 3.0:
                n = "N2a"
            else:
                n = "N1"
        findings.append(f"Cervical nodal involvement ({n})")
    else:
        n = "NX"

    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")

    if t == "TX":
        raw_t = getattr(case, "clinical_t_stage", None) or getattr(case, "pathological_t_stage", None)
        norm_t = normalize_tnm_component(raw_t, "T")
        stripped_t = re.sub(r"^(?:yc|yp|c|p|r|a)", "", norm_t, flags=re.IGNORECASE)
        if stripped_t and stripped_t.upper() != "TX":
            t = stripped_t
            findings.append(f"Using entered T-category ({t})")
    if n == "NX":
        raw_n = getattr(case, "clinical_n_stage", None) or getattr(case, "pathological_n_stage", None)
        norm_n = normalize_tnm_component(raw_n, "N")
        stripped_n = re.sub(r"^(?:yc|yp|c|p|r|a)", "", norm_n, flags=re.IGNORECASE)
        if stripped_n and stripped_n.upper() != "NX":
            n = stripped_n
            findings.append(f"Using entered N-category ({n})")
    if m == "MX":
        raw_m = getattr(case, "clinical_m_stage", None) or getattr(case, "pathological_m_stage", None)
        norm_m = normalize_tnm_component(raw_m, "M")
        stripped_m = re.sub(r"^(?:yc|yp|c|p|r|a)", "", norm_m, flags=re.IGNORECASE)
        if stripped_m and stripped_m.upper() != "MX":
            m = stripped_m
            findings.append(f"Using entered M-category ({m})")

    if m == "M1":
        sg = "Stage IVB" if is_nasopharynx else ("Stage IV" if is_hpv_pos else "Stage IVC")
    elif t == "TX" or n == "NX" or m == "MX":
        sg = "Stage Pending (Insufficient TNM)"
    elif is_nasopharynx:
        if t in ("T4", "T4a", "T4b") or n in ("N3", "N3a", "N3b"):
            sg = "Stage IVA"
        elif t == "T3" or n == "N2":
            sg = "Stage III"
        elif (t in ("T0", "T1") and n == "N1") or (t == "T2" and n in ("N0", "N1")):
            sg = "Stage II"
        else:
            sg = "Stage I"
    elif is_hpv_pos:
        if t in ("T4", "T4a", "T4b") or n == "N3":
            sg = "Stage III"
        elif (t == "T3" and n in ("N0", "N1", "N2")) or (t in ("T0", "T1", "T2") and n == "N2"):
            sg = "Stage II"
        else:
            sg = "Stage I"
    else:
        if t == "T4b" or n in ("N3", "N3a", "N3b"):
            sg = "Stage IVB"
        elif t == "T4a" or n in ("N2", "N2a", "N2b", "N2c"):
            sg = "Stage IVA"
        elif t == "T3" or n == "N1":
            sg = "Stage III"
        elif t == "T2" and n == "N0":
            sg = "Stage II"
        else:
            sg = "Stage I"

    system_name = (
        "AJCC 8th Edition HPV-Positive (p16+) Oropharynx"
        if is_hpv_pos
        else (
            "AJCC 8th/9th Edition Nasopharynx"
            if is_nasopharynx
            else (
                "AJCC 8th Edition Oral Cavity"
                if is_oral_cavity and not is_larynx
                else "AJCC 8th Edition Head & Neck"
            )
        )
    )
    prefix = "p" if features.prior_treatment_context == "post_surgery" else "c"
    return SiteStagingResult(
        status="mapped",
        site_key="head_and_neck",
        applicable_system=system_name,
        t=t,
        n=n,
        m=m,
        stage_group=sg,
        label=f"{prefix}{t} {n} {m} ({sg})",
        rule_citation=f"{system_name}",
        findings_used=findings,
    )
