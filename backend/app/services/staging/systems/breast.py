"""Breast Cancer Deterministic Staging (AJCC 8th Edition Anatomic + Clinical/Pathologic Prognostic)."""
from __future__ import annotations

import re
from typing import Any

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def _derive_anatomic_stage(t: str, n: str, m: str) -> str:
    if m == "M1":
        return "Stage IV"
    if t == "Tis" and n == "N0" and m == "M0":
        return "Stage 0"
    if t == "TX" or n == "NX" or m == "MX":
        return "Stage Pending (Insufficient TNM)"
    if n == "N3":
        return "Stage IIIC"
    if t == "T4":
        return "Stage IIIB"
    if n == "N2":
        return "Stage IIIA"
    if t == "T3" and n in ("N1", "N2"):
        return "Stage IIIA"
    if t == "T3" and n == "N0":
        return "Stage IIB"
    if t == "T2" and n == "N1":
        return "Stage IIB"
    if t == "T2" and n == "N0":
        return "Stage IIA"
    if t in ("T0", "T1", "T1mi", "T1a", "T1b", "T1c") and n == "N1":
        return "Stage IIA"
    if t in ("T1", "T1mi", "T1a", "T1b", "T1c") and n == "N0":
        return "Stage IA"
    return "Stage Pending"


def _derive_prognostic_stage(
    anatomic: str, t: str, n: str, m: str, grade: str, er: str, pr: str, her2: str
) -> tuple[str | None, list[str]]:
    missing: list[str] = []
    if grade == "not_reported":
        missing.append("Histologic Grade (G1/G2/G3)")
    if er == "not_reported":
        missing.append("ER status")
    if pr == "not_reported":
        missing.append("PR status")
    if her2 in ("not_reported", "equivocal"):
        missing.append("HER2 status")
    if m == "M1":
        return "Stage IV", missing
    if t == "Tis":
        return "Stage 0", missing
    if missing or t == "TX" or n == "NX" or m == "MX":
        return None, missing

    t_num = 1 if t.startswith("T1") else (2 if t == "T2" else (3 if t == "T3" else (4 if t == "T4" else 0)))
    n_num = 0 if n == "N0" else (1 if n == "N1" else (2 if n == "N2" else 3))

    # Triple-negative (ER-, PR-, HER2-) -> typically upstaged
    if er == "negative" and pr == "negative" and her2 == "negative":
        if t_num == 1 and n_num == 0:
            return ("Stage IA" if grade == "G1" else "Stage IB"), []
        if (t_num == 2 and n_num == 0) or (t_num <= 1 and n_num == 1):
            return ("Stage IIA" if grade in ("G1", "G2") else "Stage IIB"), []
        if t_num == 2 and n_num == 1:
            return ("Stage IIB" if grade == "G1" else "Stage IIIA"), []
        if t_num == 3 and n_num == 0:
            return ("Stage IIB" if grade == "G1" else "Stage IIIA"), []
        if n_num == 2 or (t_num == 3 and n_num == 1):
            return "Stage IIIB", []
        if t_num == 4 or n_num == 3:
            return "Stage IIIC", []

    # HER2-positive or ER+/PR+ favorable biology
    if er == "positive" and pr == "positive" and her2 == "negative":
        if t_num == 1 and n_num == 0:
            return "Stage IA", []
        if (t_num == 2 and n_num == 0) or (t_num <= 1 and n_num == 1):
            return ("Stage IA" if grade == "G1" else "Stage IB"), []
        if t_num == 2 and n_num == 1:
            return ("Stage IB" if grade in ("G1", "G2") else "Stage IIB"), []
        if t_num == 3 and n_num == 0:
            return ("Stage IB" if grade == "G1" else "Stage IIA"), []
        if t_num <= 2 and n_num == 2:
            return ("Stage IB" if grade == "G1" else ("Stage IIA" if grade == "G2" else "Stage IIIA")), []
        if t_num == 3 and n_num == 1:
            return ("Stage IIA" if grade in ("G1", "G2") else "Stage IIIA"), []
        if t_num == 3 and n_num == 2:
            return ("Stage IIA" if grade == "G1" else ("Stage IIIA" if grade == "G2" else "Stage IIIB")), []
        if t_num == 4 and n_num == 0:
            return ("Stage IIIA" if grade in ("G1", "G2") else "Stage IIIB"), []
        if t_num == 4 and n_num in (1, 2):
            return ("Stage IIIA" if grade == "G1" else "Stage IIIB"), []
        if n_num == 3:
            return ("Stage IIIB" if grade in ("G1", "G2") else "Stage IIIC"), []

    if her2 == "positive" and er == "positive":
        if t_num == 1 and n_num == 0:
            return "Stage IA", []
        if t_num == 2 and n_num == 0:
            return ("Stage IA" if grade in ("G1", "G2") else "Stage IB"), []
        if t_num <= 2 and n_num == 1:
            return ("Stage IA" if grade == "G1" else "Stage IB"), []
        if t_num == 3 and n_num == 0:
            return ("Stage IB" if grade in ("G1", "G2") else "Stage IIA"), []
        if n_num == 2 and t_num <= 2:
            return ("Stage IIA" if grade in ("G1", "G2") else "Stage IIB"), []

    return anatomic, []


def stage_breast(case: SyntheticCase, features: StagingFeaturePayload) -> SiteStagingResult:
    _, summary, imaging, pathology, combined = collect_case_text(case)
    findings: list[str] = []

    if (
        features.prior_treatment_context == "post_neoadjuvant"
        and any(k in combined for k in ("ypt0", "complete pathologic response", "pathologic complete response"))
    ):
        t = "T0"
        findings.append("Post-NACT pathologic complete response in breast (ypT0)")
    elif "inflammatory" in combined or "peau d'orange" in combined:
        t = "T4d"
        findings.append("Inflammatory breast carcinoma features (T4d)")
    elif any(k in combined for k in ("skin ulceration", "satellite skin", "chest wall", "pectoral")):
        t = "T4"
        findings.append("Chest wall/skin invasion (T4)")
    elif "dcis" in combined and "invasive" not in combined:
        t = "Tis"
        findings.append("Ductal carcinoma in situ (Tis)")
    elif features.tumor_size_cm is not None:
        sz = features.tumor_size_cm
        findings.append(f"Primary tumor {sz} cm")
        if sz <= 2.0:
            t = "T1"
        elif sz <= 5.0:
            t = "T2"
        else:
            t = "T3"
    else:
        t = "TX"

    if (
        features.prior_treatment_context == "post_neoadjuvant"
        and any(k in combined for k in ("ypn0", "complete pathologic response in both breast and axilla", "0/3 nodes positive"))
    ):
        n = "N0"
        findings.append("Post-NACT nodal pathologic complete response (ypN0)")
    elif features.nodal_positive is False:
        n = "N0"
        findings.append("No regional nodal involvement (N0)")
    elif features.nodal_positive is True:
        if "internal mammary" in combined and "supraclavicular" in combined or "supraclavicular" in combined or (features.nodal_count is not None and features.nodal_count >= 10):
            n = "N3"
        elif "fixed" in combined or "matted" in combined or (features.nodal_count is not None and 4 <= features.nodal_count <= 9):
            n = "N2"
        else:
            n = "N1"
        findings.append(f"Regional nodal involvement ({n})")
    else:
        n = "NX"

    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
    if t == "T0" and n == "N0":
        anatomic = "ypT0 ypN0 (pCR)"
    else:
        anatomic = _derive_anatomic_stage(t, n, m)

    b = features.biomarkers
    prog_group, missing_prog = _derive_prognostic_stage(
        anatomic, t, n, m, b.grade, b.er, b.pr, b.her2
    )
    prefix = "p" if features.prior_treatment_context == "post_surgery" else ("yp" if features.prior_treatment_context == "post_neoadjuvant" else "c")
    if t == "T0" and n == "N0" and features.prior_treatment_context == "post_neoadjuvant":
        label = f"ypT0 ypN0 {m} (pCR)"
    else:
        label = f"{prefix}{t} {n} {m} ({anatomic})"

    prog_dict: dict[str, Any] | None = None
    if prog_group:
        prog_dict = {
            "system": "AJCC 8th Edition Breast Prognostic Stage",
            "stage_group": prog_group,
            "label": f"{prog_group} (ER:{b.er}, PR:{b.pr}, HER2:{b.her2}, {b.grade})",
            "factors_used": [f"ER={b.er}", f"PR={b.pr}", f"HER2={b.her2}", f"Grade={b.grade}"],
            "rule_citation": "AJCC 8th Ed. Ch. 48 Breast Prognostic Staging",
        }

    return SiteStagingResult(
        status="mapped",
        site_key="breast",
        applicable_system="AJCC 8th Edition Breast (Anatomic + Prognostic)",
        t=t,
        n=n,
        m=m,
        stage_group=anatomic,
        label=label,
        rule_citation="AJCC 8th Edition Breast Cancer Staging (Ch. 48)",
        prognostic_stage=prog_dict,
        findings_used=findings,
        missing_prognostic_factors=missing_prog,
    )
