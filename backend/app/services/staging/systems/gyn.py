"""GYN Deterministic Staging: Cervix (FIGO 2018), Endometrium (FIGO 2023 Molecular), Vulva (FIGO 2021), Vagina, Ovary."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def stage_gyn(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    b = features.biomarkers
    findings: list[str] = []

    if subsite_key == "endometrium":
        # FIGO 2023 Anatomic + Molecular up/down-staging
        has_myo = "myometrial" in combined or "invasion" in combined
        deep_myo = ">=50%" in combined or "outer half" in combined or ">50%" in combined
        cervical_stroma = "cervical stroma" in combined
        if features.distant_metastasis is True:
            anat = "Stage IVB"
        elif any(k in combined for k in ("bladder", "bowel mucosa")):
            anat = "Stage IVA"
        elif features.nodal_positive is True:
            anat = "Stage IIIC"
        elif cervical_stroma:
            anat = "Stage IIB"
        elif deep_myo:
            anat = "Stage IB"
        else:
            anat = "Stage IA"

        mol_stage: str | None = None
        if b.pole_mut == "mutated" and anat in ("Stage IA", "Stage IB", "Stage II", "Stage IIB"):
            mol_stage = "Stage IAm_POLEmut"
            findings.append("POLEmut molecular favorable down-staging to Stage IAm_POLEmut")
        elif b.p53_abn == "abnormal" and has_myo and anat in ("Stage IA", "Stage IB", "Stage II", "Stage IIB"):
            mol_stage = "Stage IICm_p53abn"
            findings.append("p53abn with myometrial invasion up-staged to Stage IICm_p53abn")
        elif b.mmr_status == "dmmr_msi_h":
            mol_stage = f"{anat} (MMRd)"
            findings.append("MMRd molecular subtype")

        final_sg = mol_stage or anat
        prog_dict = None
        if mol_stage:
            prog_dict = {
                "system": "FIGO 2023 Molecular Endometrial Staging",
                "stage_group": mol_stage,
                "label": mol_stage,
                "factors_used": [f"POLE={b.pole_mut}", f"MMR={b.mmr_status}", f"p53={b.p53_abn}"],
                "rule_citation": "FIGO 2023 Endometrial Cancer Staging",
            }
        return SiteStagingResult(
            status="mapped",
            site_key="endometrium",
            applicable_system="FIGO 2023 Endometrium (Anatomic + Molecular)",
            t="T1" if "IA" in anat or "IB" in anat else "T2",
            n="N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX"),
            m="M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX"),
            stage_group=final_sg,
            label=final_sg,
            rule_citation="FIGO 2023 Endometrial Cancer Staging",
            prognostic_stage=prog_dict,
            findings_used=findings or [f"Anatomic {anat}"],
        )

    if subsite_key == "cervix":
        # Negation-aware FIGO 2018 cervix rules
        pelvic_wall_pos = (
            bool(re.search(r"\b(?:pelvic\s+sidewall|pelvic\s+wall|hydronephrosis)\b", combined))
            and not bool(
                re.search(
                    r"\b(?:no|without|free\s+of|negative\s+for)\s+(?:extension\s+to\s+)?(?:the\s+)?(?:pelvic\s+sidewall|pelvic\s+wall|hydronephrosis)\b",
                    combined,
                )
            )
            and not bool(
                re.search(
                    r"\b(?:pelvic\s+sidewall|pelvic\s+wall|hydronephrosis)(?:\s+extension)?(?:\s*[:=]\s*|\s+is\s+|\s+)(?:absent|none|negative|no|not\s+present)\b",
                    combined,
                )
            )
        )
        parametrial_pos = bool(re.search(r"\bparametrial\s+(?:invasion|involvement|extension)\b", combined)) and not bool(
            re.search(r"\bno\s+parametrial\b", combined)
        )
        lower_vagina_pos = "lower third of the vagina" in combined and "no lower" not in combined

        if pelvic_wall_pos:
            t = "T3b"
        elif lower_vagina_pos:
            t = "T3a"
        elif parametrial_pos:
            t = "T2b"
        elif (features.tumor_size_cm or 0) > 4.0:
            t = "T1b3"
        elif (features.tumor_size_cm or 0) > 2.0:
            t = "T1b2"
        else:
            t = "T1b1" if features.tumor_size_cm else "TX"

        para_aortic = "para-aortic" in combined and not re.search(r"\bno\s+para[\s\-]?aortic\b", combined)
        if features.nodal_positive is True:
            n = "N2" if para_aortic else "N1"
        elif features.nodal_positive is False:
            n = "N0"
        else:
            n = "NX"

        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")

        _cervix_t_map = {
            "T1a1": "Stage IA1",
            "T1a2": "Stage IA2",
            "T1b1": "Stage IB1",
            "T1b2": "Stage IB2",
            "T1b3": "Stage IB3",
            "T2a1": "Stage IIA1",
            "T2a2": "Stage IIA2",
            "T2b": "Stage IIB",
            "T3a": "Stage IIIA",
            "T3b": "Stage IIIB",
            "T4": "Stage IVA",
        }
        if m == "M1":
            figo = "Stage IVB"
        elif n == "N2":
            figo = "Stage IIIC2"
        elif n == "N1":
            figo = "Stage IIIC1"
        else:
            figo = _cervix_t_map.get(t, "Stage Pending")

        return SiteStagingResult(
            status="mapped",
            site_key="cervix",
            applicable_system="FIGO 2018 / AJCC 9th Edition Cervix",
            t=t, n=n, m=m, stage_group=figo,
            label=f"{figo} (c{t} {n} {m})",
            rule_citation="FIGO 2018 Cervical Cancer Staging",
            findings_used=[f"Cervix {figo} ({t} {n} {m})"],
        )

    # Vulva (FIGO 2021), Vagina, Ovary (FIGO 2014)
    n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
    sg = "FIGO Stage IV" if m == "M1" else ("FIGO Stage III" if n == "N1" else "FIGO Stage I")
    sys_map = {
        "vulva": "FIGO 2021 Vulvar Cancer",
        "vagina": "FIGO / AJCC 8th Vaginal Cancer",
        "ovary": "FIGO 2014 Ovarian Cancer",
    }
    return SiteStagingResult(
        status="mapped",
        site_key=subsite_key,
        applicable_system=sys_map.get(subsite_key, "FIGO Gynecologic Staging"),
        t="T1", n=n, m=m, stage_group=sg,
        label=sg,
        rule_citation=sys_map.get(subsite_key, "FIGO Staging"),
        findings_used=[f"{subsite_key.title()} {sg}"],
    )
