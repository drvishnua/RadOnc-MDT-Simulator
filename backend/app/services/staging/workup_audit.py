"""Site-Specific Mandatory Staging Workup Audit for STG-00."""
from __future__ import annotations

import re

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
    has_pet_ct = bool(
        w.get("pet_ct")
        or any(
            k in combined
            for k in ("pet-ct", "fdg pet", "pet/ct", "pet-avid", "fdg-avid", "fdg avid", "suvmax", "positron emission tomography")
        )
    )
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
        has_rectal_mri = bool(
            w.get("pelvic_mri")
            or re.search(
                r"\b(?:rectal\s+mri|pelvic\s+mri|mri\s+pelvis|mri\s+rectum|mesorectal\s+fascia|mrf|emvi|\d+\s*mm\s+emi)\b",
                combined,
                re.IGNORECASE,
            )
        )
        has_mrf_emvi = bool(
            (b.mrf_status != "not_reported" and b.emvi_status != "not_reported")
            or re.search(
                r"\bmrf\b|\bmesorectal\s+fascia\b|\bcrm\b|\bemvi[\+\-]?\b",
                combined,
                re.IGNORECASE,
            )
        )
        audit.append(
            _item(
                "Pelvic / Rectal MRI",
                "present" if has_rectal_mri else "missing_mandatory",
                "Mandatory for local T/N and mesorectal fascia assessment in rectal cancer.",
            )
        )
        audit.append(
            _item(
                "MRF & EMVI Status",
                "present" if has_mrf_emvi else "missing_recommended",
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
        has_mol = (
            b.pole_mut != "not_reported"
            or b.mmr_status != "not_reported"
            or b.p53_abn != "not_reported"
            or any(k in combined for k in ("mmrd", "dmmr", "pmmr", "p53abn", "p53", "polemut"))
        )
        audit.append(
            _item(
                "Molecular Profile (POLE / MMR / p53)",
                "present" if has_mol else "missing_mandatory",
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
            for lbl, val, present_in_text in (
                ("LDH", b.ldh, "ldh" in combined or "lactate dehydrogenase" in combined),
                ("Beta-2 Microglobulin", b.beta2_microglobulin, "b2m" in combined or "beta-2 microglobulin" in combined),
                ("Albumin", b.albumin, "albumin" in combined),
                ("High-Risk FISH", b.high_risk_fish, "fish" in combined),
            )
            if val == "not_reported" and not present_in_text
        ]
        audit.append(
            _item(
                "R-ISS Labs & Cytogenetics (LDH / B2M / Albumin / FISH)",
                "present" if not missing else "missing_mandatory",
                "Mandatory for R-ISS Stage I-III derivation"
                + (f" (missing: {', '.join(missing)})." if missing else "."),
            )
        )

    elif site_key == "thymic":
        has_chest = bool(w.get("ct_chest") or w.get("cect") or any(k in combined for k in ("chest ct", "ct chest", "contrast-enhanced ct", "contrast-enhanced computed tomography", "cect")))
        audit.append(_item("Contrast-Enhanced Chest CT", "present" if has_chest else "missing_mandatory", "Mandatory for thymic tumor local invasion (Masaoka-Koga / AJCC 8th-9th)."))
        audit.append(_item("Anti-AChR Antibody / Myasthenia Screening", "present" if ("achr" in combined or "myasthenia" in combined) else "missing_recommended", "Recommended paraneoplastic evaluation prior to thymectomy/RT."))
    elif site_key == "mesothelioma":
        has_chest = bool(w.get("ct_chest") or w.get("cect") or any(k in combined for k in ("chest ct", "ct chest", "contrast-enhanced ct", "contrast-enhanced computed tomography", "cect")))
        audit.append(_item("Contrast-Enhanced Chest CT", "present" if has_chest else "missing_mandatory", "Mandatory for pleural thickening, fissure/mediastinal invasion, and nodal staging."))
        audit.append(_item("Thoracoscopic Pleural Biopsy / Subtype", "present" if any(k in combined for k in ("biopsy", "thoracoscopy", "epithelioid", "sarcomatoid", "biphasic")) else "missing_mandatory", "Histologic subtype (epithelioid vs. sarcomatoid) is critical for prognosis and resectability."))
    elif site_key == "penile":
        has_nodal_img = bool(w.get("ultrasound") or w.get("pelvic_mri") or w.get("cect") or "inguinal" in combined or "contrast-enhanced ct" in combined)
        audit.append(_item("Inguinal / Pelvic Nodal Assessment", "present" if has_nodal_img else "missing_mandatory", "Mandatory for penile cN1-cN3 / pN1-pN3 stratification."))
    elif site_key == "adrenocortical":
        has_hormonal = any(k in combined for k in ("cortisol", "hormon", "functional", "dheas", "aldosterone", "metanephrine"))
        has_ct = bool(w.get("ct_chest") or w.get("cect") or any(k in combined for k in ("ct abdomen", "chest/abdomen", "contrast-enhanced ct", "contrast-enhanced computed tomography", "cect")))
        audit.append(_item("Adrenal Hormonal Workup", "present" if has_hormonal else "missing_mandatory", "Mandatory to assess Cushing/androgen excess and perioperative steroid need."))
        audit.append(_item("Contrast-Enhanced Chest/Abdomen CT", "present" if has_ct else "missing_mandatory", "Mandatory for ENSAT Stage I-IV / distant metastasis evaluation."))
    elif site_key == "vagina":
        audit.append(_item("Pelvic MRI & EUA", "present" if bool(w.get("pelvic_mri")) else "missing_mandatory", "Mandatory for paravaginal/parametrial/pelvic wall extent (FIGO II-III)."))
        audit.append(_item("FDG PET-CT", "present" if has_pet_ct else "missing_mandatory", "Mandatory for pelvic/inguinal nodal and distant metastasis evaluation."))
    elif site_key == "gtn":
        has_hcg = "hcg" in combined or "bhcg" in combined or "beta-hcg" in combined
        has_us = bool(w.get("ultrasound") or "doppler" in combined)
        has_cx = bool(w.get("ct_chest") or any(k in combined for k in ("chest ct", "ct chest", "chest x-ray", "cxr")))
        audit.append(_item("Serum Beta-hCG & Pelvic Doppler Ultrasound", "present" if (has_hcg and has_us) else "missing_mandatory", "Mandatory for WHO Prognostic Risk Score and uterine/pelvic disease assessment."))
        audit.append(_item("Chest Imaging (CXR / Chest CT)", "present" if has_cx else "missing_mandatory", "Mandatory for FIGO Stage III pulmonary metastasis screening."))
    elif site_key == "appendix":
        has_abd = bool(w.get("cect") or any(k in combined for k in ("cect", "contrast-enhanced ct", "contrast-enhanced computed tomography", "ct abdomen", "abdomen/pelvis", "peritoneal", "pci")))
        audit.append(_item("Contrast-Enhanced CT Abdomen/Pelvis & Peritoneal Assessment", "present" if has_abd else "missing_mandatory", "Mandatory for mucinous/peritoneal spread (M1a/M1b) and grade."))
    elif site_key == "merkel_cell":
        has_nodal = bool(w.get("ultrasound") or has_pet_ct or "sentinel" in combined or "slnb" in combined)
        audit.append(_item("Sentinel Lymph Node Biopsy / Nodal Ultrasound & PET-CT", "present" if has_nodal else "missing_mandatory", "Mandatory for occult regional nodal staging (N1a vs. N1b) and distant disease."))
    elif site_key == "uveal_melanoma":
        has_eye_us = bool(w.get("ultrasound") or "b-scan" in combined or "ubm" in combined)
        has_liver = bool("liver" in combined or has_pet_ct or "mri abdomen" in combined)
        audit.append(_item("Ocular Ultrasound (B-scan/UBM)", "present" if has_eye_us else "missing_mandatory", "Mandatory for AJCC 8th apical thickness and largest basal diameter measurement."))
        audit.append(_item("Hepatic Metastasis Surveillance", "present" if has_liver else "missing_mandatory", "Mandatory baseline liver imaging (MRI/US/PET) for uveal melanoma."))
    elif site_key == "wilms":
        has_abd = bool(w.get("ultrasound") or w.get("cect") or any(k in combined for k in ("abdominal us", "abdominal ultrasound", "usg abdomen", "ct abdomen", "contrast-enhanced ct")))
        has_chest = bool(w.get("ct_chest") or "chest ct" in combined or "ct chest" in combined)
        audit.append(_item("Abdominal Ultrasound / CT & Chest CT", "present" if (has_abd and has_chest) else "missing_mandatory", "Mandatory for bilateral disease (Stage V), IVC thrombus, and pulmonary metastases (Stage IV)."))
    elif site_key == "neuroblastoma":
        has_mibg = bool(w.get("mibg") or "mibg" in combined)
        has_bm = "bone marrow" in combined
        audit.append(_item("I-123 MIBG Scan & Bone Marrow Biopsy", "present" if (has_mibg and has_bm) else "missing_mandatory", "Mandatory for INRGSS L1/L2 vs. M/MS staging."))
    elif site_key == "medulloblastoma":
        has_brain = bool(w.get("mri_brain") or "mri brain" in combined or "craniospinal mri" in combined)
        has_spine = bool(w.get("mri_spine") or "mri spine" in combined or "craniospinal" in combined or ("mri" in combined and "spine" in combined))
        has_csf = bool(w.get("csf_cytology") or "csf" in combined)
        audit.append(_item("Craniospinal MRI (Brain + Spine) & CSF Cytology", "present" if (has_brain and has_spine and has_csf) else "missing_mandatory", "Mandatory for Chang M0-M4 staging and Average vs. High Risk stratification."))
    elif site_key == "rhabdomyosarcoma":
        has_local = bool("mri" in combined or w.get("cect") or "contrast-enhanced ct" in combined or "ct " in combined)
        has_chest = bool(w.get("ct_chest") or "chest ct" in combined or "ct chest" in combined)
        audit.append(_item("Primary Site MRI/CT & Chest CT", "present" if (has_local and has_chest) else "missing_mandatory", "Mandatory for COG TNM Stage 1-4 and IRS Clinical Group I-IV assignment."))

    return audit
