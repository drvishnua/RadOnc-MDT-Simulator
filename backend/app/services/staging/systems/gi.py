"""GI Deterministic Staging: Colorectal/Rectum (AJCC 8th + MRF/EMVI), Anal (AJCC 9th), Esophagus, Gastric, Pancreas, HCC (AJCC + BCLC)."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult


def stage_gi(case: SyntheticCase, features: StagingFeaturePayload, subsite_key: str) -> SiteStagingResult:
    _, _, _, _, combined = collect_case_text(case)
    b = features.biomarkers
    findings: list[str] = []
    high_risk: list[str] = []

    if subsite_key == "hcc":
        cp = b.child_pugh
        ecog = b.ecog if b.ecog is not None else 0
        sz = features.tumor_size_cm or 3.0
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        n = "N1" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        t = "T4" if ("portal vein" in combined or "vascular invasion" in combined) else ("T2" if ("multiple" in combined and sz <= 5.0) else ("T1a" if sz <= 2.0 else "T1b"))
        if cp == "C" or ecog >= 3:
            bclc = "BCLC Stage D (Terminal)"
        elif m == "M1" or n == "N1" or "portal vein" in combined or ecog in (1, 2):
            bclc = "BCLC Stage C (Advanced)"
        elif sz <= 3.0 and cp == "A":
            bclc = "BCLC Stage A (Early)"
        else:
            bclc = "BCLC Stage B (Intermediate)"
        sg = "Stage IVB" if m == "M1" else ("Stage IVA" if n == "N1" else ("Stage IIIB" if t == "T4" else ("Stage II" if t == "T2" else ("Stage IA" if t == "T1a" else "Stage IB"))))
        return SiteStagingResult(
            status="mapped",
            site_key="hcc",
            applicable_system="AJCC 8th Edition HCC + BCLC + Child-Pugh",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"c{t} {n} {m} ({sg}; {bclc})",
            rule_citation="AJCC 8th HCC / BCLC 2022 Staging",
            clinical_risk_group={
                "system": "BCLC + Child-Pugh",
                "risk_group": bclc,
                "criteria_met": [f"Child-Pugh {cp}", f"ECOG {ecog}"],
                "rule_citation": "BCLC 2022 Hepatocellular Carcinoma",
            },
            findings_used=[f"Primary {sz} cm", f"Child-Pugh {cp}"],
        )

    if subsite_key == "appendix":
        if "lamn" in combined and not any(k in combined for k in ("t4", "perforat", "subserosa", "muscularis propria")):
            t = "Tis(LAMN)"
        elif "adjacent organ" in combined:
            t = "T4b"
        elif "perforat" in combined or "visceral peritoneum" in combined or ("acellular mucin" in combined and "serosa" in combined):
            t = "T4a"
        elif "subserosa" in combined or "mesoappendix" in combined:
            t = "T3"
        elif "muscularis propria" in combined:
            t = "T2"
        elif "submucosa" in combined:
            t = "T1"
        else:
            t = "TX"
        n = "N2" if ((features.nodal_count or 1) >= 4 and features.nodal_positive) else ("N1" if features.nodal_positive else ("N0" if features.nodal_positive is False else "NX"))
        if any(k in combined for k in ("non-peritoneal", "liver metast", "lung metast")):
            m = "M1c"
        elif "intraperitoneal tumor" in combined or "peritoneal carcinomatosis" in combined:
            m = "M1b"
        elif "acellular mucin" in combined:
            m = "M1a"
        elif features.distant_metastasis:
            m = "M1b"
        elif features.distant_metastasis is False:
            m = "M0"
        else:
            m = "MX"
        if m == "M1c":
            sg = "Stage IVC"
        elif m == "M1b":
            sg = "Stage IVB"
        elif m == "M1a":
            sg = "Stage IVA"
        elif t == "Tis(LAMN)" and n == "N0" and m == "M0":
            sg = "Stage 0"
        elif n == "N2":
            sg = "Stage IIIC"
        elif n == "N1" and t in ("T3", "T4a", "T4b"):
            sg = "Stage IIIB"
        elif n == "N1":
            sg = "Stage IIIA"
        elif t == "T4b":
            sg = "Stage IIC"
        elif t == "T4a":
            sg = "Stage IIB"
        elif t == "T3":
            sg = "Stage IIA"
        elif t in ("T1", "T2"):
            sg = "Stage I"
        else:
            sg = "Stage Pending"
        return SiteStagingResult(
            status="mapped",
            site_key="appendix",
            applicable_system="AJCC 8th Edition Appendiceal Carcinoma / LAMN",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"{t} {n} {m} ({sg})",
            rule_citation="AJCC 8th Edition Appendiceal Carcinoma / LAMN",
            findings_used=findings,
        )

    if subsite_key == "anal":
        sz = features.tumor_size_cm
        t = "T4" if any(k in combined for k in ("vagina", "urethra", "bladder")) else ("T3" if (sz and sz > 5.0) else ("T2" if (sz and sz > 2.0) else ("T1" if sz else "TX")))
        n = "N1a" if features.nodal_positive is True else ("N0" if features.nodal_positive is False else "NX")
        m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")
        sg = "Stage IV" if m == "M1" else ("Stage IIIA" if (t in ("T1", "T2") and n != "N0") else ("Stage IIIC" if (t in ("T3", "T4") and n != "N0") else ("Stage IIB" if t == "T3" else ("Stage I" if t == "T1" else "Stage IIA"))))
        return SiteStagingResult(
            status="mapped",
            site_key="anal",
            applicable_system="AJCC 9th Edition Anal Canal",
            t=t,
            n=n,
            m=m,
            stage_group=sg,
            label=f"c{t} {n} {m} ({sg})",
            rule_citation="AJCC 9th Edition Anal Canal",
            findings_used=[f"Anal canal {t} {n} {m}"],
        )

    # Colorectal / Rectum / Esophagus / Gastric / Pancreas
    if subsite_key == "pancreas":
        sz = features.tumor_size_cm
        has_vasc_neg = any(k in combined for k in ("no celiac", "no sma", "no superior mesenteric", "no common hepatic", "no vascular encasement", "without celiac", "without sma", "without vascular"))
        if not has_vasc_neg and any(k in combined for k in ("celiac axis", "superior mesenteric artery", "sma ", "common hepatic artery")):
            t = "T4"
        elif sz is not None:
            t = "T3" if sz > 4.0 else ("T2" if sz > 2.0 else "T1")
        else:
            t = "TX"
    elif subsite_key == "esophagus":
        if any(k in combined for k in ("aorta", "vertebral body", "vertebra", "trachea")):
            t = "T4b"
        elif any(k in combined for k in ("pleura", "pericardium", "diaphragm")):
            t = "T4a"
        elif "adventitia" in combined:
            t = "T3"
        elif "muscularis propria" in combined:
            t = "T2"
        elif "lamina propria" in combined or "submucosa" in combined:
            t = "T1"
        else:
            t = "TX"
    else:
        if any(k in combined for k in ("adjacent organ", "prostate", "bladder", "sacrum")) or (
            any(k in combined for k in ("pelvic wall", "pelvic sidewall")) and "no lateral pelvic sidewall" not in combined
        ):
            t = "T4b"
        elif ("peritoneum" in combined or "peritoneal" in combined) and "no peritoneal" not in combined:
            t = "T4a"
        elif any(k in combined for k in ("mesorectal invasion", "mesorectal fat", "perirectal invasion", "perirectal fat", "subserosa", "extramural invasion", "ct3b", "ct3")) or ("muscularis propria" in combined and "through" in combined):
            t = "T3"
            findings.append("Extension beyond muscularis propria / into mesorectum (T3)")
        elif "muscularis propria" in combined:
            t = "T2"
        elif "submucosa" in combined:
            t = "T1"
        else:
            t = "TX"

    if features.nodal_positive is False:
        n = "N0"
    elif features.nodal_positive is True:
        cnt = features.nodal_count
        if cnt is not None:
            if cnt >= 7:
                n = "N2b"
            elif cnt >= 4:
                n = "N2a"
            elif cnt >= 2:
                n = "N1b"
            else:
                n = "N1a"
        else:
            n = "N1"
        findings.append(f"Regional nodal involvement ({n}, count={cnt})")
    else:
        n = "NX"

    m = "M1" if features.distant_metastasis is True else ("M0" if features.distant_metastasis is False else "MX")

    if b.mrf_status in ("involved", "threatened"):
        high_risk.append(f"MRF {b.mrf_status}")
    if b.emvi_status == "positive":
        high_risk.append("EMVI positive")

    if m == "M1":
        sg = "Stage IV"
    elif t == "TX" or n == "NX" or m == "MX":
        sg = "Stage Pending (Insufficient TNM)"
    elif subsite_key == "pancreas":
        if n in ("N2", "N2a", "N2b") or t == "T4":
            sg = "Stage III"
        elif n != "N0":
            sg = "Stage IIB"
        elif t == "T3":
            sg = "Stage IIA"
        elif t == "T2":
            sg = "Stage IB"
        else:
            sg = "Stage IA"
    elif subsite_key == "esophagus":
        if t in ("T3", "T4a") and n != "N0":
            sg = "Stage IIIB"
        elif n != "N0":
            sg = "Stage IIIA"
        elif t == "T3":
            sg = "Stage IIB"
        else:
            sg = "Stage I"
    elif n in ("N2", "N2a", "N2b") and t in ("T3", "T4", "T4a", "T4b"):
        sg = "Stage IIIC"
    elif (t in ("T3", "T4a") and n in ("N1", "N1a", "N1b", "N1c")) or (t in ("T2", "T4b") and n != "N0" and n in ("N2", "N2a", "N2b")) or (t == "T4b" and n != "N0"):
        sg = "Stage IIIB"
    elif t in ("T1", "T2") and n in ("N1", "N1a", "N1b", "N1c"):
        sg = "Stage IIIA"
    elif t == "T4b" and n == "N0":
        sg = "Stage IIC"
    elif t == "T4a" and n == "N0":
        sg = "Stage IIB"
    elif t == "T3" and n == "N0":
        sg = "Stage IIA"
    else:
        sg = "Stage I"

    prefix = "p" if features.prior_treatment_context == "post_surgery" else ("yp" if features.prior_treatment_context == "post_neoadjuvant" else "c")
    sys_name = {
        "colorectal": "AJCC 8th Edition Colorectal / Rectum",
        "esophagus": "AJCC 8th Edition Esophagus",
        "gastric": "AJCC 8th Edition Gastric",
        "pancreas": "AJCC 8th Edition Pancreas",
    }.get(subsite_key, "AJCC 8th Edition GI")

    return SiteStagingResult(
        status="mapped",
        site_key=subsite_key,
        applicable_system=sys_name,
        t=t,
        n=n,
        m=m,
        stage_group=sg,
        label=f"{prefix}{t} {n} {m} ({sg})",
        rule_citation=sys_name,
        findings_used=findings,
        high_risk_flags=high_risk,
    )
