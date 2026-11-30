"""CNS (WHO 2021), Lymphoma (Lugano), Multiple Myeloma (R-ISS), Melanoma, Sarcoma, and Thyroid Staging."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def stage_cns_heme_other(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    b = features.biomarkers

    if subsite_key == "cns":
        if b.idh == "wildtype" or "glioblastoma" in combined:
            grade_lbl = "WHO Grade 4 (Glioblastoma, IDH-wildtype)"
            sg = "WHO Grade 4"
        elif b.idh == "mutant" and b.codeletion_1p19q == "codeleted":
            g = "3" if ("anaplastic" in combined or b.grade == "G3") else "2"
            grade_lbl = f"WHO Grade {g} (Oligodendroglioma, IDH-mutant, 1p/19q-codeleted)"
            sg = f"WHO Grade {g}"
        elif b.idh == "mutant":
            g = "4" if b.grade == "G4" else ("3" if b.grade == "G3" else "2")
            grade_lbl = f"WHO Grade {g} (Astrocytoma, IDH-mutant)"
            sg = f"WHO Grade {g}"
        else:
            grade_lbl = "WHO Grade Pending (IDH/1p19q required)"
            sg = "WHO Grade Pending"

        return SiteStagingResult(
            status="mapped",
            site_key="cns",
            applicable_system="WHO 2021 CNS Integrated Molecular Classification",
            t="NA", n="NA", m="NA",
            stage_group=sg,
            label=f"{grade_lbl}; MGMT {b.mgmt}",
            rule_citation="WHO 2021 Classification of Tumours of the Central Nervous System",
            prognostic_stage={
                "system": "WHO 2021 CNS Molecular Integration",
                "stage_group": sg,
                "label": f"{grade_lbl} (MGMT: {b.mgmt})",
                "factors_used": [f"IDH={b.idh}", f"1p/19q={b.codeletion_1p19q}", f"MGMT={b.mgmt}"],
                "rule_citation": "WHO 2021 CNS5",
            },
            findings_used=[grade_lbl],
        )

    if subsite_key == "lymphoma":
        if any(k in combined for k in ("stage iv", "extranodal", "bone marrow", "liver involvement", "diffuse")):
            stage = "Stage IV"
        elif "both sides of the diaphragm" in combined or "stage iii" in combined:
            stage = "Stage III"
        elif "two or more" in combined or "stage ii" in combined:
            stage = "Stage II"
        else:
            stage = "Stage I"
        ab = "B" if b.b_symptoms == "present" else ("A" if b.b_symptoms == "absent" else "")
        bulky_tok = "X (Bulky)" if b.bulky_disease is True else ""
        label = f"Lugano {stage}{ab} {bulky_tok}".strip()
        risk = "Unfavorable Early-Stage" if (stage in ("Stage I", "Stage II") and (b.bulky_disease or b.b_symptoms == "present")) else "Standard Risk"
        return SiteStagingResult(
            status="mapped",
            site_key="lymphoma",
            applicable_system="Lugano / Ann Arbor Classification",
            t="NA", n="NA", m="NA",
            stage_group=f"{stage}{ab}",
            label=label,
            rule_citation="Lugano Classification (Cheson et al., JCO 2014)",
            clinical_risk_group={
                "system": "Lugano / EORTC-NCCN Stratification",
                "risk_group": risk,
                "criteria_met": [f"B-symptoms={b.b_symptoms}", f"Bulky={b.bulky_disease}"],
                "rule_citation": "NCCN / EORTC Lymphoma Guidelines",
            },
            findings_used=[label],
        )

    if subsite_key == "myeloma":
        if b.beta2_microglobulin == "high" and (b.ldh == "elevated" or b.high_risk_fish == "present"):
            riss = "R-ISS Stage III"
        elif b.beta2_microglobulin == "low" and b.albumin == "normal" and b.ldh == "normal" and b.high_risk_fish == "absent":
            riss = "R-ISS Stage I"
        else:
            riss = "R-ISS Stage II"
        return SiteStagingResult(
            status="mapped",
            site_key="myeloma",
            applicable_system="Revised International Staging System (R-ISS)",
            t="NA", n="NA", m="NA",
            stage_group=riss,
            label=riss,
            rule_citation="IMWG R-ISS (Palumbo et al., JCO 2015)",
            findings_used=[riss],
        )

    if subsite_key == "thyroid":
        age = b.age_years or 45
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        t = "T3" if (features.tumor_size_cm or 0) > 4.0 else "T2"
        if "anaplastic" in combined:
            sg = "Stage IVC" if m == "M1" else "Stage IVB"
        elif age < 55:
            sg = "Stage II" if m == "M1" else "Stage I"
        else:
            sg = "Stage IVB" if m == "M1" else ("Stage II" if (n == "N1" or t == "T3") else "Stage I")
        return SiteStagingResult(
            status="mapped",
            site_key="thyroid",
            applicable_system="AJCC 8th Edition Thyroid",
            t=t, n=n, m=m, stage_group=sg,
            label=f"c{t} {n} {m} ({sg}, age {age})",
            rule_citation="AJCC 8th Ed. Thyroid (Age cutoff 55 yrs)",
            findings_used=[f"Age {age}", f"Thyroid {sg}"],
        )

    # Melanoma / Soft-Tissue Sarcoma
    n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
    sz = features.tumor_size_cm or 3.0
    if subsite_key == "sarcoma":
        t = "T4" if sz > 15.0 else ("T3" if sz > 10.0 else ("T2" if sz > 5.0 else "T1"))
        sg = "Stage IV" if m == "M1" or n == "N1" else ("Stage IIIB" if b.grade == "G3" and t in ("T3", "T4") else ("Stage IIIA" if b.grade == "G3" else ("Stage IA" if t == "T1" else "Stage IB")))
        sys_name = "AJCC 8th Edition Soft-Tissue Sarcoma (FNCLCC)"
    else:
        t = "T3" if sz > 2.0 else "T1"
        sg = "Stage IV" if m == "M1" else ("Stage III" if n == "N1" else "Stage II")
        sys_name = "AJCC 8th Edition Cutaneous Melanoma"

    return SiteStagingResult(
        status="mapped",
        site_key=subsite_key,
        applicable_system=sys_name,
        t=t, n=n, m=m, stage_group=sg,
        label=f"c{t} {n} {m} ({sg})",
        rule_citation=sys_name,
        findings_used=[f"{subsite_key.title()} {sg}"],
    )
