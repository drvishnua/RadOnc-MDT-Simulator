"""GU Deterministic Staging: Prostate (AJCC 8th Prognostic + NCCN Risk Group), Bladder, Kidney (RCC), Testis."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def _nccn_prostate_risk(t: str, psa: float | None, ggg: int | None, n: str = "NX", m: str = "M0") -> tuple[str, list[str]]:
    criteria: list[str] = []
    
    # Handle metastatic (M1) and regional nodal (N1) disease first - these are non-localized
    if m == "M1":
        return ("Metastatic (M1)", ["Distant metastasis (M1)"])
    if n == "N1":
        return ("Regional (N1)", ["Regional pelvic nodal metastasis (N1)"])
    
    # Localized risk stratification applies only to N0 M0 cases
    if t in ("T3b", "T4") or ggg == 5:
        if t in ("T3b", "T4"):
            criteria.append(f"Clinical stage {t}")
        if ggg == 5:
            criteria.append("Grade Group 5 (Gleason 9-10)")
        return "Very High Risk", criteria
    high_feats = []
    if t == "T3a":
        high_feats.append("cT3a (extracapsular extension)")
    if ggg in (4, 5):
        high_feats.append(f"Grade Group {ggg}")
    if psa is not None and psa > 20.0:
        high_feats.append(f"PSA {psa} ng/mL (>20)")
    if len(high_feats) >= 2:
        return "Very High Risk" if len(high_feats) >= 3 else "High Risk", high_feats
    if high_feats:
        return "High Risk", high_feats
    if (ggg in (2, 3)) or (psa is not None and 10.0 <= psa <= 20.0) or t in ("T2b", "T2c"):
        if ggg == 3:
            return "Unfavorable Intermediate Risk", ["Grade Group 3 (Gleason 4+3)"]
        return "Favorable Intermediate Risk", ["Intermediate-risk localized features"]
    return "Low Risk", ["cT1-T2a, Grade Group 1, PSA < 10 ng/mL"]


def stage_gu(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    b = features.biomarkers
    findings: list[str] = []

    if subsite_key == "prostate":
        if any(k in combined for k in ("bladder", "rectum", "levator", "pelvic wall")) and "no bladder" not in combined:
            t = "T4"
        elif "seminal vesicle" in combined and "without seminal vesicle" not in combined and "no seminal vesicle" not in combined:
            t = "T3b"
        elif "extracapsular extension" in combined or "ct3a" in combined:
            t = "T3a"
            findings.append("Unilateral/extracapsular extension (cT3a)")
        elif "bilateral" in combined:
            t = "T2c"
        elif "palpable" in combined or "mri" in combined:
            t = "T2a"
        else:
            t = "T1c"

        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")

        missing_prog: list[str] = []
        if b.psa is None:
            missing_prog.append("Baseline PSA")
        if b.gleason_grade_group is None:
            missing_prog.append("Gleason / ISUP Grade Group")

        if m == "M1":
            sg = "Stage IVB"
        elif n == "N1":
            sg = "Stage IVA"
        elif t == "TX" or n == "NX" or m == "MX":
            sg = "Stage Pending (Insufficient TNM)"
        elif b.gleason_grade_group == 5:
            sg = "Stage IIIC"
        elif t in ("T3", "T3a", "T3b", "T4"):
            sg = "Stage IIIB"
        elif b.psa is not None and b.psa >= 20.0:
            sg = "Stage IIIA"
        elif b.gleason_grade_group in (3, 4):
            sg = "Stage IIC"
        elif b.gleason_grade_group == 2:
            sg = "Stage IIB"
        elif (b.psa is not None and 10.0 <= b.psa < 20.0) or t in ("T2b", "T2c", "pT2"):
            sg = "Stage IIA"
        else:
            sg = "Stage I"

        nccn_risk, nccn_crit = _nccn_prostate_risk(t, b.psa, b.gleason_grade_group, n=n, m=m)
        if b.psa is not None:
            findings.append(f"PSA {b.psa} ng/mL")
        if b.gleason_grade_group is not None:
            findings.append(f"ISUP Grade Group {b.gleason_grade_group}")

        return SiteStagingResult(
            status="mapped",
            site_key="prostate",
            applicable_system="AJCC 8th Edition Prostate (Prognostic) + NCCN Risk",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"c{t} {n} {m} ({sg})",
            rule_citation="AJCC 8th Edition Prostate Cancer (Ch. 58)",
            prognostic_stage={
                "system": "AJCC 8th Edition Prostate Prognostic Stage",
                "stage_group": sg,
                "label": f"{sg} (PSA={b.psa}, GG={b.gleason_grade_group})",
                "factors_used": [f"PSA={b.psa}", f"Grade Group={b.gleason_grade_group}"],
                "rule_citation": "AJCC 8th Ed. Ch. 58",
            },
            clinical_risk_group={
                "system": "NCCN Prostate Risk Stratification",
                "risk_group": f"NCCN {nccn_risk}",
                "criteria_met": nccn_crit,
                "rule_citation": "NCCN Prostate Cancer Guidelines",
            },
            findings_used=findings,
            missing_prognostic_factors=missing_prog,
        )

    if subsite_key == "bladder":
        t = "T4a" if any(k in combined for k in ("prostate", "uterus", "vagina")) else ("T3" if "perivesical" in combined else ("T2" if (("muscle-invasive" in combined and "non-muscle-invasive" not in combined) or "muscularis propria" in combined) else "T1"))
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        sg = "Stage IVB" if m == "M1" else ("Stage IIIA" if n != "N0" or t in ("T3", "T4a") else ("Stage II" if t == "T2" else "Stage I"))
        return SiteStagingResult(
            status="mapped",
            site_key="bladder",
            applicable_system="AJCC 8th Edition Urinary Bladder",
            t=t, n=n, m=m, stage_group=sg,
            label=f"c{t} {n} {m} ({sg})",
            rule_citation="AJCC 8th Ed. Urinary Bladder",
            findings_used=[f"Bladder {t} {n} {m}"],
        )

    if subsite_key == "kidney":
        sz = features.tumor_size_cm or 4.0
        t = "T3a" if "renal vein" in combined or "perinephric" in combined else ("T2a" if sz > 7.0 else ("T1b" if sz > 4.0 else "T1a"))
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        sg = "Stage IV" if m == "M1" else ("Stage III" if t == "T3a" or n == "N1" else ("Stage II" if t.startswith("T2") else "Stage I"))
        return SiteStagingResult(
            status="mapped",
            site_key="kidney",
            applicable_system="AJCC 8th Edition Kidney (RCC)",
            t=t, n=n, m=m, stage_group=sg,
            label=f"c{t} {n} {m} ({sg})",
            rule_citation="AJCC 8th Ed. Kidney",
            findings_used=[f"Renal mass {sz} cm"],
        )

    # Testis (TNMS)
    t = "pT2" if "lymphovascular" in combined or "tunica vaginalis" in combined else "pT1"
    n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
    s_tok = b.afp_hcg_ldh_s_stage if b.afp_hcg_ldh_s_stage != "not_reported" else "S0"
    sg = "Stage III" if m == "M1" else ("Stage II" if n != "N0" else "Stage I")
    return SiteStagingResult(
        status="mapped",
        site_key="testis",
        applicable_system="AJCC 8th Edition Testis (TNMS)",
        t=t, n=n, m=m, stage_group=sg,
        label=f"{t} {n} {m} {s_tok} ({sg})",
        rule_citation="AJCC 8th Ed. Testis (TNMS)",
        findings_used=[f"Testis {t} {n} {m} {s_tok}"],
    )
