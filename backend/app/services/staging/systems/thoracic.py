"""Thoracic Deterministic Staging: NSCLC (AJCC 8th/9th) & SCLC (AJCC + VALG Limited/Extensive)."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def _nsclc_stage_group(t: str, n: str, m: str) -> str:
    if m in ("M1a", "M1b", "M1"):
        return "Stage IVA"
    if m == "M1c":
        return "Stage IVB"
    if t == "TX" or n == "NX" or m == "MX":
        return "Stage Pending (Insufficient TNM)"
    if t in ("T3", "T4") and n == "N3":
        return "Stage IIIC"
    if (t in ("T1", "T1a", "T1b", "T1c", "T2", "T2a", "T2b") and n == "N3") or (t == "T3" and n == "N2") or (t == "T4" and n == "N2"):
        return "Stage IIIB"
    if (t in ("T1", "T1a", "T1b", "T1c", "T2", "T2a", "T2b") and n == "N2") or (t == "T3" and n == "N1") or (t == "T4" and n in ("N0", "N1")):
        return "Stage IIIA"
    if (t == "T2b" and n == "N1") or (t == "T3" and n == "N0"):
        return "Stage IIB"
    if t in ("T1", "T1a", "T1b", "T1c", "T2a") and n == "N1":
        return "Stage IIB"
    if t == "T2b" and n == "N0":
        return "Stage IIA"
    if t == "T2a" and n == "N0":
        return "Stage IB"
    if t == "T1a" and n == "N0":
        return "Stage IA1"
    if t == "T1b" and n == "N0":
        return "Stage IA2"
    if t in ("T1c", "T1") and n == "N0":
        return "Stage IA3"
    return "Stage Pending"


def stage_thoracic(case: SyntheticCase, features: StagingFeaturePayload, is_sclc: bool = False) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    findings: list[str] = []

    if any(k in combined for k in ("mediastinal invasion", "invading the mediastinum", "mediastinal structure", "diaphragm", "heart", "great vessel", "carina", "esophagus", "vertebra")) and "no mediastinal invasion" not in combined:
        t = "T4"
        findings.append("Mediastinal/central structure invasion (T4)")
    elif any(k in combined for k in ("parietal pleura", "chest wall", "phrenic nerve", "parietal pericardium")):
        t = "T3"
        findings.append("Parietal pleura / chest wall invasion (T3)")
    elif features.tumor_size_cm is not None:
        sz = features.tumor_size_cm
        findings.append(f"Primary tumor {sz} cm")
        if sz <= 1.0:
            t = "T1a"
        elif sz <= 2.0:
            t = "T1b"
        elif sz <= 3.0:
            t = "T1c"
        elif sz <= 4.0:
            t = "T2a"
        elif sz <= 5.0:
            t = "T2b"
        elif sz <= 7.0:
            t = "T3"
        else:
            t = "T4"
    else:
        t = "TX"

    if features.nodal_positive is False:
        n = "N0"
        findings.append("No regional lymphadenopathy (N0)")
    elif features.nodal_positive is True:
        import re
        if features.nodal_laterality in ("contralateral", "bilateral") or (
            "supraclavicular" in combined
            and not re.search(r"\bno\s+(?:palpable\s+|suspicious\s+|fdg-avid\s+)?supraclavicular\b", combined)
        ):
            n = "N3"
        elif any(k in combined for k in ("mediastinal lymphadenopathy", "mediastinal lymph node", "mediastinal node", "station 4r", "station 4l", "stations 4r", "station 7", "subcarinal")) and features.nodal_laterality != "contralateral":
            n = "N2"
        else:
            n = "N1"
        findings.append(f"Regional nodal involvement ({n})")
    else:
        n = "NX"

    if features.distant_metastasis is True:
        m = "M1c" if len(features.metastatic_sites) > 1 or "multiple" in combined else "M1b"
        findings.append("Distant metastases present")
    elif features.distant_metastasis is False:
        m = "M0"
        findings.append("No distant metastases (M0)")
    else:
        m = "MX"

    stage_group = _nsclc_stage_group(t, n, m)
    prefix = "p" if features.prior_treatment_context == "post_surgery" else "c"
    label = f"{prefix}{t} {n} {m} ({stage_group})"

    risk_dict = None
    if is_sclc:
        valg = "Extensive-Stage SCLC (ES-SCLC)" if (m.startswith("M1") or n == "N3") else "Limited-Stage SCLC (LS-SCLC)"
        risk_dict = {
            "system": "VALG Two-Stage SCLC Classification",
            "risk_group": valg,
            "criteria_met": ["Confined to hemithorax / tolerable RT port" if "Limited" in valg else "Distant metastases or disease beyond single RT port"],
            "rule_citation": "VALG / NCCN SCLC Staging",
        }

    return SiteStagingResult(
        status="mapped",
        site_key="lung_sclc" if is_sclc else "lung_nsclc",
        applicable_system="AJCC 8th/9th Edition SCLC + VALG" if is_sclc else "AJCC 8th/9th Edition NSCLC",
        t=t,
        n=n,
        m=m,
        stage_group=stage_group,
        label=label,
        rule_citation="AJCC 8th/9th Edition Thoracic Staging",
        clinical_risk_group=risk_dict,
        findings_used=findings,
    )


def stage_thymic(case: SyntheticCase, features: StagingFeaturePayload) -> SiteStagingResult:
    """AJCC 8th/9th Thymoma / Thymic Carcinoma TNM + Modified Masaoka-Koga Staging."""
    _, _, _, _, combined = collect_case_text(case)
    findings: list[str] = []

    if any(k in combined for k in ("aorta", "arch vessel", "myocardium", "trachea", "esophagus")):
        t = "T4"
    elif any(k in combined for k in ("lung", "brachiocephalic vein", "svc", "superior vena cava", "chest wall", "phrenic nerve")):
        t = "T3"
    elif "pericardium" in combined or "pericardial invasion" in combined:
        t = "T2"
    elif "mediastinal pleura" in combined:
        t = "T1b"
    else:
        t = "T1a"
    findings.append(f"Thymic {t}")

    if features.nodal_positive is True:
        n = "N2" if any(k in combined for k in ("deep intrathoracic", "cervical", "supraclavicular")) else "N1"
    elif features.nodal_positive is False:
        n = "N0"
    else:
        n = "NX"

    if features.distant_metastasis is True:
        m = "M1b" if any(k in combined for k in ("pulmonary nodule", "distant", "liver", "bone", "brain")) else "M1a"
    elif "pleural nodule" in combined or "pericardial nodule" in combined:
        m = "M1a"
    elif features.distant_metastasis is False:
        m = "M0"
    else:
        m = "MX"

    if m == "M1b":
        sg = "Stage IVB"
    elif m == "M1a" or n == "N2":
        sg = "Stage IVA"
    elif t == "T4" or n == "N1":
        sg = "Stage IIIB"
    elif t == "T3":
        sg = "Stage IIIA"
    elif t == "T2":
        sg = "Stage II"
    else:
        sg = "Stage I"

    if m == "M1b" or n in ("N1", "N2"):
        mk = "Stage IVB"
    elif m == "M1a":
        mk = "Stage IVA"
    elif t in ("T2", "T3", "T4"):
        mk = "Stage III"
    elif "macroscopic capsular" in combined or t == "T1b":
        mk = "Stage IIB"
    elif "microscopic capsular" in combined:
        mk = "Stage IIA"
    else:
        mk = "Stage I"

    return SiteStagingResult(
        status="mapped",
        site_key="thymic",
        applicable_system="AJCC 8th/9th Edition Thymic + Modified Masaoka-Koga",
        t=t,
        n=n,
        m=m,
        stage_group=sg,
        label=f"c{t} {n} {m} ({sg}; Masaoka-Koga {mk})",
        rule_citation="AJCC 8th/9th Edition Thymic & Modified Masaoka-Koga",
        prognostic_stage={
            "system": "Modified Masaoka-Koga Staging",
            "stage_group": mk,
            "label": f"Masaoka-Koga {mk}",
            "factors_used": [f"T={t}", f"N={n}", f"M={m}"],
            "rule_citation": "Modified Masaoka-Koga (Koga et al., Cancer 1994)",
        },
        findings_used=findings,
    )


def stage_mesothelioma(case: SyntheticCase, features: StagingFeaturePayload) -> SiteStagingResult:
    """AJCC 8th Edition Pleural Mesothelioma Staging."""
    _, _, _, _, combined = collect_case_text(case)
    if ("chest wall" in combined and "diffuse" in combined) or any(k in combined for k in ("mediastinal organ", "spine", "transmural pericardium")):
        t = "T4"
    elif any(k in combined for k in ("endothoracic fascia", "mediastinal fat", "pericardium", "solitary chest wall")):
        t = "T3"
    elif any(k in combined for k in ("diaphragm", "lung parenchyma", "confluent")):
        t = "T2"
    else:
        t = "T1"

    if features.nodal_positive is True:
        n = "N2" if ("contralateral" in combined or "supraclavicular" in combined) else "N1"
    elif features.nodal_positive is False:
        n = "N0"
    else:
        n = "NX"

    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")

    if m == "M1":
        sg = "Stage IV"
    elif t == "T4" or n == "N2":
        sg = "Stage IIIB"
    elif t == "T3" and n == "N1":
        sg = "Stage IIIA"
    elif t == "T3" and n == "N0":
        sg = "Stage IB"
    elif t in ("T1", "T2") and n == "N1":
        sg = "Stage II"
    elif t == "T2" and n == "N0":
        sg = "Stage IB"
    else:
        sg = "Stage IA"

    return SiteStagingResult(
        status="mapped",
        site_key="mesothelioma",
        applicable_system="AJCC 8th Edition Pleural Mesothelioma",
        t=t,
        n=n,
        m=m,
        stage_group=sg,
        label=f"c{t} {n} {m} ({sg})",
        rule_citation="AJCC 8th Edition Pleural Mesothelioma",
        findings_used=[f"Pleural mesothelioma {t} {n} {m}"],
    )
