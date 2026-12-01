"""CNS (WHO 2021), Lymphoma (Lugano), Multiple Myeloma (R-ISS), Melanoma, Sarcoma, and Thyroid Staging."""
from __future__ import annotations
import re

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
        elif "both sides of the diaphragm" in combined or "both sides of diaphragm" in combined or "stage iii" in combined:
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

    if subsite_key == "merkel_cell":
        sz = features.tumor_size_cm or 2.0
        invades_deep = bool(re.search(r"(?:invad|infiltrat)[a-z]{0,5}\s+(?:fascia|muscle|cartilage|bone)", combined))
        t = "T4" if invades_deep else ("T3" if sz > 5.0 else ("T2" if sz > 2.0 else "T1"))
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        sg = "Stage IV" if m == "M1" else ("Stage III" if n == "N1" else ("Stage IIB" if t == "T4" else ("Stage IIA" if t in ("T2", "T3") else "Stage I")))
        return SiteStagingResult(
            status="mapped",
            site_key="merkel_cell",
            applicable_system="AJCC 8th Edition Merkel Cell Carcinoma",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"{t} {n} {m} -> {sg}",
            rule_citation="AJCC 8th Edition Merkel Cell Carcinoma",
            findings_used=[f"Tumor size: {sz} cm", f"Deep invasion: {invades_deep}", f"Nodal positive: {features.nodal_positive}"],
        )

    if subsite_key == "uveal_melanoma":
        m_lbd = re.search(r"(?:basal\s+diameter|lbd)[^0-9]{0,20}(\d{1,3}(?:\.\d{1,2})?)\s*mm", combined)
        m_thk = re.search(r"(?:thickness|height|apical\s+height)[^0-9]{0,20}(\d{1,3}(?:\.\d{1,2})?)\s*mm", combined)
        lbd_mm = float(m_lbd.group(1)) if m_lbd else ((features.tumor_size_cm * 10.0) if features.tumor_size_cm else 10.0)
        thick_mm = float(m_thk.group(1)) if m_thk else 4.0
        if thick_mm > 15.0 or lbd_mm > 18.0 or (thick_mm > 12.0 and lbd_mm > 15.0):
            base_t = "T4"
        elif thick_mm > 9.0 or (thick_mm > 6.0 and lbd_mm > 12.0) or (thick_mm > 3.0 and lbd_mm > 15.0):
            base_t = "T3"
        elif thick_mm > 6.0 or (thick_mm > 3.0 and lbd_mm > 9.0) or lbd_mm > 12.0:
            base_t = "T2"
        else:
            base_t = "T1"
        has_ciliary = "ciliary body" in combined and not re.search(r"\b(?:no|without)\s+ciliary\s+body\b", combined)
        has_extraocular = (
            ("extraocular" in combined or "extrascleral" in combined)
            and not re.search(r"\b(?:no|without)\s+(?:ciliary\s+body\s+(?:or|and)\s+)?(?:extraocular|extrascleral)\b", combined)
        )
        t = f"{base_t}d" if has_extraocular else (f"{base_t}b" if has_ciliary else f"{base_t}a")
        n = "N1" if features.nodal_positive is True else "N0"
        m = "M1" if features.distant_metastasis is True else "M0"
        if m == "M1" or n == "N1":
            sg = "Stage IV"
        elif base_t == "T4" and has_extraocular:
            sg = "Stage IIIC"
        elif base_t == "T4" and has_ciliary:
            sg = "Stage IIIB"
        elif base_t == "T4" or (base_t == "T3" and (has_ciliary or has_extraocular)):
            sg = "Stage IIIA"
        elif base_t == "T3" or (base_t == "T2" and (has_ciliary or has_extraocular)):
            sg = "Stage IIB"
        elif base_t == "T2" or (base_t == "T1" and (has_ciliary or has_extraocular)):
            sg = "Stage IIA"
        else:
            sg = "Stage I"
        return SiteStagingResult(
            status="mapped",
            site_key="uveal_melanoma",
            applicable_system="AJCC 8th Edition Uveal Melanoma",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"{t} {n} {m} -> {sg}",
            rule_citation="AJCC 8th Edition Uveal Melanoma",
            findings_used=[f"LBD: {lbd_mm} mm, Thickness: {thick_mm} mm", f"Ciliary body: {has_ciliary}, Extraocular: {has_extraocular}"],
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
