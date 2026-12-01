"""Pediatric Solid Tumor & CNS Staging (COG Wilms, INRGSS Neuroblastoma, Chang Medulloblastoma, COG RMS)."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def _extract_age_years(text: str) -> float | None:
    m_yr = re.search(r"\b(\d{1,2})\s*(?:-|\s)?(?:year|yr)s?(?:\s*old)?\b", text)
    if m_yr:
        return float(m_yr.group(1))
    m_mo = re.search(r"\b(\d{1,3})\s*(?:-|\s)?(?:month|mo)s?(?:\s*old)?\b", text)
    if m_mo:
        return float(m_mo.group(1)) / 12.0
    return None


def stage_pediatric(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    age_years = _extract_age_years(combined)

    if subsite_key == "wilms":
        if "bilateral" in combined:
            sg = "Stage V"
        elif features.distant_metastasis is True or any(
            k in combined for k in ("lung metastas", "pulmonary metastas", "liver metastas", "hematogenous metastas", "distant metastas")
        ):
            sg = "Stage IV"
        elif features.nodal_positive is True or any(
            k in combined for k in ("spill", "rupture", "peritoneal implant", "positive margin", "incomplete resection", "residual tumor", "biopsy")
        ):
            sg = "Stage III"
        elif any(k in combined for k in ("beyond kidney", "renal sinus", "capsular invasion", "renal vein", "extracapsular")):
            sg = "Stage II"
        else:
            sg = "Stage I"
        return SiteStagingResult(
            status="mapped",
            site_key="wilms",
            applicable_system="COG Wilms Tumor Staging",
            stage_group=sg,
            label=f"COG {sg}",
            rule_citation="COG / NWTS Wilms Tumor Staging",
            findings_used=[f"COG stage derived: {sg}"],
        )

    if subsite_key == "neuroblastoma":
        m_mo = re.search(r"\b(\d{1,3})\s*(?:-|\s)?(?:month|mo)s?(?:\s*old)?\b", combined)
        age_months = float(m_mo.group(1)) if m_mo else (age_years * 12.0 if age_years is not None else None)
        is_ms_age = (age_months is not None and age_months < 18.0) or "infant" in combined
        has_idrf = (
            not any(k in combined for k in ("no idrf", "idrf negative", "without idrf"))
            and any(k in combined for k in ("idrf", "image-defined risk factor", "encasing", "encasement", "intraspinal", "infiltrat"))
        )
        has_bone_or_cns = (
            not re.search(r"\b(?:no|without)\s+(?:cortical\s+)?bone\s+metastas", combined)
            and any(k in combined for k in ("bone metastas", "cortical bone", "cns metastas", "brain metastas", "lung metastas"))
        )
        has_ms_sites = (
            is_ms_age
            and not has_bone_or_cns
            and any(k in combined for k in ("liver", "skin", "bone marrow"))
            and "metastas" in combined
        )
        if features.distant_metastasis is True or has_ms_sites or "stage m" in combined or "stage ms" in combined or "stage 4s" in combined:
            if "stage ms" in combined or "stage 4s" in combined or (
                is_ms_age and not has_bone_or_cns and any(k in combined for k in ("liver", "skin", "bone marrow"))
            ):
                sg = "Stage MS"
            else:
                sg = "Stage M"
        elif has_idrf:
            sg = "Stage L2"
        else:
            sg = "Stage L1"
        return SiteStagingResult(
            status="mapped",
            site_key="neuroblastoma",
            applicable_system="INRGSS Neuroblastoma Staging",
            stage_group=sg,
            label=f"INRGSS {sg}",
            rule_citation="INRGSS (International Neuroblastoma Risk Group Staging System)",
            findings_used=[f"INRGSS stage derived: {sg}", f"IDRF present: {has_idrf}"],
        )

    if subsite_key == "medulloblastoma":
        stripped_med = re.sub(
            r"\b(?:no|without)\s+(?:spinal\s+)?drop\s+metastas(?:is|es)?\b",
            " ",
            combined,
        )
        if "extraneural" in stripped_med or re.search(r"\bm4\b", stripped_med):
            m_cat = "M4"
        elif any(k in stripped_med for k in ("spinal drop", "spinal seed", "drop metastas", "spinal subarachnoid")) or re.search(r"\bm3\b", stripped_med):
            m_cat = "M3"
        elif any(k in stripped_med for k in ("cerebellar seed", "cerebral seed", "ventricular seed", "leptomeningeal")) or re.search(r"\bm2\b", stripped_med):
            m_cat = "M2"
        elif any(k in stripped_med for k in ("positive csf", "csf cytology positive", "csf positive")) or re.search(r"\bm1\b", stripped_med):
            m_cat = "M1"
        else:
            m_cat = "M0"

        high_risk = (
            m_cat != "M0"
            or any(k in combined for k in ("subtotal", "> 1.5", ">1.5", "gross residual", "anaplastic", "large cell"))
            or (age_years is not None and age_years < 3.0)
            or "< 3 year" in combined
        )
        risk = "High Risk" if high_risk else "Average Risk"
        sg = f"Chang {m_cat} ({risk})"
        return SiteStagingResult(
            status="mapped",
            site_key="medulloblastoma",
            applicable_system="Chang Staging & Pediatric Medulloblastoma Risk",
            m=m_cat,
            stage_group=sg,
            label=sg,
            rule_citation="Chang Staging System / COG Medulloblastoma Risk",
            clinical_risk_group={"system": "COG Medulloblastoma Risk", "group": risk},
            findings_used=[f"Chang M: {m_cat}", f"Risk stratification: {risk}"],
        )

    # Rhabdomyosarcoma (COG TNM Stage 1-4 + IRS Clinical Group I-IV)
    sz = features.tumor_size_cm or 4.0
    favorable = (
        any(k in combined for k in ("orbit", "non-parameningeal", "biliary", "paratesticular", "vagina", "vulva"))
        and "parameningeal" not in combined
    )
    n = "N1" if features.nodal_positive is True else "N0"
    m = "M1" if features.distant_metastasis is True else "M0"
    stage_num = "Stage 4" if m == "M1" else ("Stage 1" if favorable else ("Stage 2" if (sz <= 5.0 and n == "N0") else "Stage 3"))
    if m == "M1":
        irs_group = "Group IV"
    elif any(k in combined for k in ("biopsy only", "gross residual", "unresectable", "group iii")):
        irs_group = "Group III"
    elif n == "N1" or any(k in combined for k in ("microscopic residual", "r1", "group ii")):
        irs_group = "Group II"
    else:
        irs_group = "Group I"

    is_alveolar = "alveolar" in combined or "foxo1" in combined
    risk = (
        "High Risk"
        if m == "M1"
        else ("Low Risk" if (not is_alveolar and (stage_num == "Stage 1" or irs_group in ("Group I", "Group II"))) else "Intermediate Risk")
    )
    sg = f"{stage_num} / IRS {irs_group}"
    return SiteStagingResult(
        status="mapped",
        site_key="rhabdomyosarcoma",
        applicable_system="COG Rhabdomyosarcoma TNM & IRS Grouping",
        n=n,
        m=m,
        stage_group=sg,
        label=f"{sg} ({risk})",
        rule_citation="COG Soft Tissue Sarcoma / IRS Clinical Grouping",
        clinical_risk_group={"system": "COG RMS Risk", "group": risk},
        findings_used=[f"{stage_num}", f"IRS {irs_group}", f"Risk: {risk}"],
    )
