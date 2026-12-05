"""GYN Deterministic Staging: Cervix (FIGO 2018), Endometrium (FIGO 2023 Molecular), Vulva (FIGO 2021), Vagina, Ovary."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


_CERVIX_NEG_MARKERS = re.compile(
    r"\b(?:no|not|without|free\s+of|clear|negative|uninvolved|absent|sparing|not\s+reaching)\b",
    re.IGNORECASE,
)


def _has_unnegated_match(text: str, pattern: str) -> bool:
    """Return True if at least one match lacks a negation marker within +/- 6 tokens."""
    for m in re.finditer(pattern, text, re.IGNORECASE):
        pre_tokens = re.findall(r"\b[a-z0-9-]+\b", text[: m.start()].lower())[-6:]
        post_tokens = re.findall(r"\b[a-z0-9-]+\b", text[m.end() :].lower())[:6]
        window_str = " ".join(pre_tokens + post_tokens)
        if not _CERVIX_NEG_MARKERS.search(window_str):
            return True
    return False


def stage_gyn(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    b = features.biomarkers
    findings: list[str] = []

    if subsite_key == "endometrium":
        # FIGO 2023 Anatomic + Molecular up/down-staging
        has_myo = (any(k in combined for k in ("myometrial", "myometrium", "invasion")) and not any(k in combined for k in ("no myometrial invasion", "without myometrial invasion", "confined to endometrium")))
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
        # Negation-aware FIGO 2018 cervix rules (+/-6 token window)
        pelvic_wall_pos = _has_unnegated_match(
            combined, r"\b(?:pelvic\s+sidewall|pelvic\s+wall|hydronephrosis)\b"
        )
        parametrial_pos = bool(
            re.search(
                r"\b(?:parametrial\s+(?:invasion|involvement|extension)|(?:medial\s+|bilateral\s+)?parametr(?:ia|ium))\b",
                combined,
                re.IGNORECASE,
            )
        ) and not bool(
            re.search(
                r"\b(?:no|without|free\s+of|negative\s+for|uninvolved|absent)\s+(?:bilateral\s+|medial\s+)?parametr(?:ia|ium|ial)\b",
                combined,
                re.IGNORECASE,
            )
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

        para_aortic = _has_unnegated_match(
            combined, r"\bpara[\s\-]?aortic(?:\s+(?:lymph\s+)?nodes?)?\b"
        )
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

    if subsite_key == "vagina":
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        if m == "M1":
            sg, t = "FIGO Stage IVB", "T1"
        elif any(k in combined for k in ("bladder mucosa", "rectal mucosa", "beyond true pelvis")):
            sg, t = "FIGO Stage IVA", "T4"
        elif "pelvic wall" in combined or "pelvic sidewall" in combined or n == "N1":
            sg, t = "FIGO Stage III", ("T3" if "pelvic" in combined else "T1")
        elif "paravaginal" in combined:
            sg, t = "FIGO Stage II", "T2"
        else:
            sg, t = "FIGO Stage I", "T1"
        return SiteStagingResult(
            status="mapped",
            site_key="vagina",
            applicable_system="FIGO / AJCC 8th Edition Vaginal Carcinoma",
            t=t, n=n, m=m, stage_group=sg,
            label=f"{sg} (c{t} {n} {m})",
            rule_citation="FIGO / AJCC 8th Edition Vaginal Carcinoma",
            findings_used=[f"Vagina {sg}"],
        )

    if subsite_key == "gtn":
        if any(k in combined for k in ("brain", "liver", "gastrointestinal", "kidney", "spleen", "other distant")):
            figo_gtn = "FIGO Stage IV"
        elif "lung" in combined or "pulmonary" in combined:
            figo_gtn = "FIGO Stage III"
        elif any(k in combined for k in ("vagina", "pelvis", "adnexa", "broad ligament")):
            figo_gtn = "FIGO Stage II"
        else:
            figo_gtn = "FIGO Stage I"
        m_score = re.search(r"\bwho\s{1,3}(?:prognostic\s{1,3})?(?:risk\s{1,3})?score(?:\s+of|[:=])?\s*(\d{1,2})\b", combined)
        risk_lbl: str | None = None
        if m_score:
            sc = int(m_score.group(1))
            if sc >= 13:
                risk_lbl = f"Ultra-High Risk (WHO Score {sc})"
            elif sc >= 7:
                risk_lbl = f"High Risk (WHO Score {sc})"
            else:
                risk_lbl = f"Low Risk (WHO Score {sc})"
        elif "ultra-high risk" in combined:
            risk_lbl = "Ultra-High Risk (WHO >=13)"
        elif "high risk" in combined or "high-risk" in combined:
            risk_lbl = "High Risk (WHO 7-12)"
        elif "low risk" in combined or "low-risk" in combined:
            risk_lbl = "Low Risk (WHO <=6)"
        return SiteStagingResult(
            status="mapped",
            site_key="gtn",
            applicable_system="FIGO GTN + WHO Prognostic Scoring System",
            t="NA", n="NA", m="NA", stage_group=figo_gtn,
            label=f"{figo_gtn}" + (f" ({risk_lbl})" if risk_lbl else ""),
            rule_citation="FIGO 2000/2021 GTN + WHO Risk Score",
            clinical_risk_group=(
                {
                    "system": "WHO Prognostic Scoring System (GTN)",
                    "risk_group": risk_lbl,
                    "criteria_met": [figo_gtn, risk_lbl],
                    "rule_citation": "FIGO / WHO GTN",
                }
                if risk_lbl
                else None
            ),
            findings_used=[figo_gtn] + ([risk_lbl] if risk_lbl else []),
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
