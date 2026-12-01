"""1,000+ Unique-Case Pan-Oncology STG-00 Staging Benchmark & Exporter.

Runs deterministic and/or live hybrid (Ollama + deterministic) staging evaluations
across all 7 domain modules (25+ cancer sites), multi-prefix workflows (c, p, yc, yp, r),
and adversarial edge cases, then exports CSV/JSON results and a filtered failures CSV
to `backend/scripts/staging_benchmark/`.

Usage:
    python backend/scripts/run_staging_benchmark.py --mode both --hybrid-sample 100
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.schemas import SyntheticCase
from app.services.staging.engine import derive_or_verify_staging
from app.services.staging.systems.thoracic import _nsclc_stage_group

OUT_DIR = Path(__file__).resolve().parent / "staging_benchmark"

CSV_COLUMNS = [
    "case_id",
    "mode",
    "site",
    "subsite",
    "case_category",
    "prefix",
    "case_summary",
    "provided_t",
    "provided_n",
    "provided_m",
    "provided_stage",
    "expected_stage",
    "derived_stage",
    "expected_prognostic",
    "derived_prognostic",
    "expected_risk_group",
    "derived_risk_group",
    "expected_discrepancy",
    "actual_discrepancy_count",
    "prefix_status",
    "missing_mandatory_workup",
    "unexpected_missing_workup",
    "extraction_method",
    "overall_pass",
    "mismatch_reason",
]


@dataclass
class BenchmarkCase:
    case_id: str
    site: str
    subsite: str
    case_category: str  # standard | prefix_trap | negation_trap | discrepancy_trap | workup_trap | unmapped
    prefix: str  # c | p | yc | yp | r | none
    case: SyntheticCase
    expected_status: str = "mapped"
    expected_stage: str | None = None
    expected_prognostic: str | None = None
    expected_risk_group: str | None = None
    expected_discrepancy: bool = False
    expected_prefix_status: str | None = None
    expected_missing_workup: list[str] = field(default_factory=list)


def _mk_case(
    *,
    title: str,
    site: str,
    subsite: str | None = None,
    histology: str | None = None,
    summary: str,
    age_years: int | None = 60,
    pt: str | None = None,
    pn: str | None = None,
    pm: str | None = None,
    p_stage: str | None = None,
    prior_treatment: list[str] | None = None,
) -> SyntheticCase:
    return SyntheticCase.model_validate(
        {
            "scenario_title": title[:160],
            "primary_site": site,
            "anatomical_subsite": subsite,
            "histology": histology,
            "age_years": age_years,
            "case_summary": summary,
            "clinical_t_stage": pt,
            "clinical_n_stage": pn,
            "clinical_m_stage": pm,
            "stage_group": p_stage,
            "prior_treatment": prior_treatment or [],
        }
    )


def _norm_stage(s: str | None) -> str:
    if not s:
        return ""
    return (
        s.upper()
        .replace("FIGO ", "")
        .replace("STAGE ", "")
        .replace("AJCC ", "")
        .strip()
    )


def _breast_anatomic_truth(t: str, n: str, m: str) -> str:
    if m == "M1":
        return "Stage IV"
    if n == "N3":
        return "Stage IIIC"
    if t == "T4":
        return "Stage IIIB"
    if n == "N2" or (t == "T3" and n == "N1"):
        return "Stage IIIA"
    if (t == "T3" and n == "N0") or (t == "T2" and n == "N1"):
        return "Stage IIB"
    if (t == "T2" and n == "N0") or (t == "T1" and n == "N1"):
        return "Stage IIA"
    return "Stage IA"


def _breast_prog_truth(t: str, n: str, m: str, g: str, er: str, pr: str, her2: str) -> str:
    anat = _breast_anatomic_truth(t, n, m)
    if m == "M1":
        return "Stage IV"
    t_num = int(t[1])
    n_num = int(n[1])
    if er == "negative" and pr == "negative" and her2 == "negative":
        if t_num == 1 and n_num == 0:
            return "Stage IA" if g == "G1" else "Stage IB"
        if (t_num == 2 and n_num == 0) or (t_num <= 1 and n_num == 1):
            return "Stage IIA" if g in ("G1", "G2") else "Stage IIB"
        if t_num == 2 and n_num == 1:
            return "Stage IIB" if g == "G1" else "Stage IIIA"
        if t_num == 3 and n_num == 0:
            return "Stage IIB" if g == "G1" else "Stage IIIA"
        if n_num == 2 or (t_num == 3 and n_num == 1):
            return "Stage IIIB"
        return "Stage IIIC"
    if er == "positive" and pr == "positive" and her2 == "negative":
        if t_num == 1 and n_num == 0:
            return "Stage IA"
        if (t_num == 2 and n_num == 0) or (t_num <= 1 and n_num == 1):
            return "Stage IA" if g == "G1" else "Stage IB"
        if t_num == 2 and n_num == 1:
            return "Stage IB" if g in ("G1", "G2") else "Stage IIB"
        if t_num == 3 and n_num == 0:
            return "Stage IB" if g == "G1" else "Stage IIA"
        if t_num <= 2 and n_num == 2:
            return "Stage IB" if g == "G1" else ("Stage IIA" if g == "G2" else "Stage IIIA")
        if t_num == 3 and n_num == 1:
            return "Stage IIA" if g in ("G1", "G2") else "Stage IIIA"
        if t_num == 3 and n_num == 2:
            return "Stage IIA" if g == "G1" else ("Stage IIIA" if g == "G2" else "Stage IIIB")
        if t_num == 4 and n_num == 0:
            return "Stage IIIA" if g in ("G1", "G2") else "Stage IIIB"
        if t_num == 4 and n_num in (1, 2):
            return "Stage IIIA" if g == "G1" else "Stage IIIB"
        if n_num == 3:
            return "Stage IIIB" if g in ("G1", "G2") else "Stage IIIC"
    if her2 == "positive" and er == "positive":
        if t_num == 1 and n_num == 0:
            return "Stage IA"
        if t_num == 2 and n_num == 0:
            return "Stage IA" if g in ("G1", "G2") else "Stage IB"
        if t_num <= 2 and n_num == 1:
            return "Stage IA" if g == "G1" else "Stage IB"
        if t_num == 3 and n_num == 0:
            return "Stage IB" if g in ("G1", "G2") else "Stage IIA"
        if n_num == 2 and t_num <= 2:
            return "Stage IIA" if g in ("G1", "G2") else "Stage IIB"
    return anat


def generate_benchmark_cases() -> list[BenchmarkCase]:
    cases: list[BenchmarkCase] = []
    idx = 1

    def add(
        site: str,
        subsite: str,
        category: str,
        prefix: str,
        summary: str,
        *,
        histology: str | None = None,
        age: int | None = 60,
        pt: str | None = None,
        pn: str | None = None,
        pm: str | None = None,
        p_stage: str | None = None,
        prior: list[str] | None = None,
        exp_status: str = "mapped",
        exp_stage: str | None = None,
        exp_prog: str | None = None,
        exp_risk: str | None = None,
        exp_disc: bool = False,
        exp_prefix_status: str | None = None,
        exp_missing_workup: list[str] | None = None,
    ) -> None:
        nonlocal idx
        cid = f"STG-{idx:04d}"
        idx += 1
        cases.append(
            BenchmarkCase(
                case_id=cid,
                site=site,
                subsite=subsite,
                case_category=category,
                prefix=prefix,
                case=_mk_case(
                    title=f"{cid} {site} {subsite}",
                    site=site,
                    subsite=subsite,
                    histology=histology,
                    summary=summary,
                    age_years=age,
                    pt=pt,
                    pn=pn,
                    pm=pm,
                    p_stage=p_stage,
                    prior_treatment=prior,
                ),
                expected_status=exp_status,
                expected_stage=exp_stage,
                expected_prognostic=exp_prog,
                expected_risk_group=exp_risk,
                expected_discrepancy=exp_disc,
                expected_prefix_status=exp_prefix_status,
                expected_missing_workup=exp_missing_workup or [],
            )
        )

    # 1. BREAST COMBINATORIAL SWEEP (288 c + 12 p/yp/yc/r = 300 cases)
    t_map = {
        "T1": "1.5 cm primary breast mass",
        "T2": "3.2 cm primary breast mass",
        "T3": "6.1 cm primary breast mass",
        "T4": "4.0 cm breast mass with skin ulceration and chest wall fixation",
    }
    n_map = {
        "N0": "no axillary lymphadenopathy",
        "N1": "1 biopsy-proven ipsilateral axillary lymph node",
        "N2": "5 matted ipsilateral axillary lymph nodes",
        "N3": "ipsilateral supraclavicular lymphadenopathy",
    }
    m_map = {
        "M0": "no distant metastases (M0)",
        "M1": "bone metastases present (M1)",
    }
    bio_map = [
        ("positive", "positive", "negative", "ER+, PR+, HER2-"),
        ("negative", "negative", "negative", "ER-, PR-, HER2- (triple-negative)"),
        ("positive", "positive", "positive", "ER+, PR+, HER2+"),
    ]
    for t_tok, t_desc in t_map.items():
        for n_tok, n_desc in n_map.items():
            for m_tok, m_desc in m_map.items():
                for g_tok in ("G1", "G2", "G3"):
                    for er, pr, her2, bio_desc in bio_map:
                        anat = _breast_anatomic_truth(t_tok, n_tok, m_tok)
                        prog = _breast_prog_truth(t_tok, n_tok, m_tok, g_tok, er, pr, her2)
                        add(
                            "Breast",
                            "Invasive Ductal",
                            "standard",
                            "c",
                            f"55-year-old female with {t_desc}, {n_desc}, and {m_desc}. {bio_desc}, Grade {g_tok[-1]}.",
                            histology=f"Invasive ductal carcinoma, {bio_desc}, Grade {g_tok[-1]}",
                            exp_stage=anat,
                            exp_prog=prog,
                        )

    # Multi-prefix Breast (p, yp, yc, r) across T1/T2/T3
    for sz_cm, t_tok in [(1.6, "T1"), (2.8, "T2"), (5.4, "T3")]:
        anat_mp = "Stage IIA" if t_tok == "T1" else ("Stage IIB" if t_tok == "T2" else "Stage IIIA")
        for pref, ctx_desc, prior_list in [
            ("p", f"post-lumpectomy surgical pathology showing {sz_cm} cm tumor, 1 positive sentinel node, M0.", ["Lumpectomy completed"]),
            ("yp", f"post-neoadjuvant mastectomy specimen showing {sz_cm} cm residual tumor, 1 positive axillary node, M0.", ["Neoadjuvant chemotherapy"]),
            ("yc", f"post-neoadjuvant clinical breast MRI showing {sz_cm} cm residual mass, 1 ipsilateral axillary node, M0.", ["Neoadjuvant chemotherapy"]),
            ("r", f"local mastectomy-scar recurrence after prior mastectomy: {sz_cm} cm mass, 1 ipsilateral axillary node, M0.", ["Prior mastectomy; recurrent disease"]),
        ]:
            for g_tok in ("G1", "G2", "G3"):
                exp_prog = _breast_prog_truth(t_tok, "N1", "M0", g_tok, "positive", "positive", "negative")
                add(
                    "Breast",
                    f"MultiPrefix {pref} {t_tok}",
                    "standard",
                    pref,
                    f"Breast invasive ductal carcinoma ({pref} {t_tok}): {ctx_desc} ER+, PR+, HER2-, Grade {g_tok[-1]}.",
                    histology=f"Invasive ductal carcinoma, ER+, PR+, HER2-, Grade {g_tok[-1]}",
                    pt=f"{pref}{t_tok}", pn=f"{pref}N1", pm=f"{pref}M0", p_stage=anat_mp,
                    prior=prior_list,
                    exp_stage=anat_mp,
                    exp_prog=exp_prog,
                    exp_prefix_status="valid",
                )

    # 2. THORACIC: NSCLC (112 c + 6 p/yc/yp/r) + SCLC (18 distinct cases) = 136 cases
    nsclc_t = [
        ("T1a", "0.8 cm peripheral lung nodule"),
        ("T1b", "1.6 cm peripheral lung nodule"),
        ("T1c", "2.6 cm lung mass"),
        ("T2a", "3.5 cm lung mass"),
        ("T2b", "4.5 cm lung mass"),
        ("T3", "5.6 cm lung mass invading parietal pleura"),
        ("T4", "7.8 cm lung mass with mediastinal invasion"),
    ]
    nsclc_n = [
        ("N0", "no regional lymphadenopathy"),
        ("N1", "ipsilateral hilar lymphadenopathy"),
        ("N2", "ipsilateral mediastinal stations 4R and 7 lymphadenopathy, no contralateral nodes"),
        ("N3", "contralateral mediastinal lymphadenopathy"),
    ]
    nsclc_m = [
        ("M0", "PET-CT and brain MRI show no distant metastases (M0)"),
        ("M1b", "solitary adrenal metastasis on PET-CT and negative brain MRI (M1b)"),
    ]
    for t_tok, t_desc in nsclc_t:
        for n_tok, n_desc in nsclc_n:
            for m_tok, m_desc in nsclc_m:
                sg = _nsclc_stage_group(t_tok, n_tok, m_tok)
                for hist in ("Lung adenocarcinoma", "Lung squamous cell carcinoma"):
                    add(
                        "Lung (NSCLC)",
                        hist,
                        "standard",
                        "c",
                        f"64-year-old patient with {hist.lower()}: {t_desc}, {n_desc}, and {m_desc}.",
                        histology=hist,
                        exp_stage=sg,
                    )

    for pref, prior_l, pt_t, pn_t, pm_t, desc_extra, exp_sg in [
        ("p", ["Lobectomy completed"], "pT2a", "pN1", "pM0", "3.5 cm lobectomy specimen with ipsilateral hilar node, PET-CT and brain MRI show no distant metastases (M0)", "Stage IIB"),
        ("yp", ["Neoadjuvant chemoimmunotherapy"], "ypT2a", "ypN1", "ypM0", "3.5 cm post-neoadjuvant resection with ipsilateral hilar node, PET-CT and brain MRI show no distant metastases (M0)", "Stage IIB"),
        ("yc", ["Neoadjuvant chemotherapy"], "ycT3", "ycN2", "ycM0", "5.6 cm post-neoadjuvant mass invading parietal pleura, ipsilateral mediastinal station 4R lymphadenopathy, PET-CT and brain MRI show no distant metastases (M0)", "Stage IIIB"),
        ("r", ["Prior SBRT; recurrent disease"], "rT2a", "rN0", "rM0", "3.4 cm local recurrence, no regional lymphadenopathy, PET-CT and brain MRI show no distant metastases (M0)", "Stage IB"),
    ]:
        add("Lung (NSCLC)", f"MultiPrefix {pref}", "standard", pref, f"NSCLC ({pref}): {desc_extra}.", histology="Lung adenocarcinoma", pt=pt_t, pn=pn_t, pm=pm_t, p_stage=exp_sg, prior=prior_l, exp_stage=exp_sg, exp_prefix_status="valid")

    for sz in (2.2, 3.4, 4.8):
        for n_desc, exp_sg, exp_valg in [
            ("no regional lymphadenopathy", "Stage IIA" if sz > 4.0 else ("Stage IB" if sz > 3.0 else "Stage IA3"), "Limited-Stage SCLC (LS-SCLC)"),
            ("ipsilateral hilar lymphadenopathy", "Stage IIB", "Limited-Stage SCLC (LS-SCLC)"),
            ("ipsilateral mediastinal station 4R lymphadenopathy", "Stage IIIA", "Limited-Stage SCLC (LS-SCLC)"),
            ("contralateral mediastinal lymphadenopathy", "Stage IIIC" if sz > 5.0 else "Stage IIIB", "Extensive-Stage SCLC (ES-SCLC)"),
            ("ipsilateral mediastinal lymphadenopathy and liver metastasis on CT (M1b)", "Stage IVA", "Extensive-Stage SCLC (ES-SCLC)"),
            ("contralateral mediastinal lymphadenopathy and multiple bone and liver metastases (M1c)", "Stage IVB", "Extensive-Stage SCLC (ES-SCLC)"),
        ]:
            m_txt = "" if "M1" in n_desc else ", PET-CT and brain MRI show no distant metastases (M0)"
            add("Lung (SCLC)", f"SCLC {sz}cm", "standard", "c", f"62-year-old smoker with {sz} cm SCLC mass, {n_desc}{m_txt}.", histology="Small cell lung cancer (SCLC)", exp_stage=exp_sg, exp_risk=exp_valg)

    # 3. HEAD & NECK (Oropharynx 48 + Oral Cavity DOI 15 + Larynx 12 + Hypopharynx 6 + Nasopharynx 12 + Salivary 8 + CUP 8 = 109 cases)
    for sz in (1.5, 2.8, 4.5):
        for n_desc, exp_n_pos, exp_n_neg in [
            ("no cervical lymphadenopathy", "N0", "N0"),
            ("1 ipsilateral level II node measuring 2.2 cm", "N1", "N1"),
            ("2 ipsilateral level II nodes (largest 3.2 cm), no extranodal extension", "N1", "N2b"),
            ("bilateral cervical lymphadenopathy (largest 3.5 cm)", "N2", "N2c"),
        ]:
            t_tok = "T1" if sz <= 2.0 else ("T2" if sz <= 4.0 else "T3")
            sg_pos = "Stage II" if (t_tok == "T3" or exp_n_pos == "N2") else "Stage I"
            sg_neg = "Stage IVA" if exp_n_neg in ("N2b", "N2c") else ("Stage III" if (t_tok == "T3" or exp_n_neg == "N1") else ("Stage II" if t_tok == "T2" else "Stage I"))
            for sub in ("Oropharynx (Tonsil)", "Oropharynx (Base of Tongue)"):
                add(sub, "HPV+ Oropharynx", "standard", "c", f"56-year-old with {sz} cm {sub} primary, p16-positive, {n_desc}, no distant metastases (M0).", histology="Squamous cell carcinoma, p16-positive", exp_stage=sg_pos)
                add(sub, "HPV- Oropharynx", "standard", "c", f"64-year-old with {sz} cm {sub} primary, p16-negative, {n_desc}, no distant metastases (M0).", histology="Squamous cell carcinoma, p16-negative", exp_stage=sg_neg)

    for sub in ("Oral Cavity (Oral Tongue)", "Oral Cavity (Floor of Mouth)", "Oral Cavity (Buccal Mucosa)"):
        for sz, doi, exp_sg in [(1.4, 3.5, "Stage I"), (1.8, 7.0, "Stage II"), (1.9, 12.0, "Stage III"), (3.2, 4.0, "Stage II"), (3.5, 11.5, "Stage III")]:
            add(sub, f"DOI {doi}mm", "standard", "c", f"{sub} SCC measuring {sz} cm with depth of invasion {doi} mm, no cervical lymphadenopathy, M0.", histology="Squamous cell carcinoma", exp_stage=exp_sg)

    for sub in ("Larynx (Glottic)", "Larynx (Supraglottic)", "Larynx (Subglottic)"):
        for desc, exp_sg in [
            ("1.2 cm lesion with mobile vocal cords, no cervical lymphadenopathy, M0.", "Stage I"),
            ("2.0 cm lesion with impaired vocal cord mobility, no cervical lymphadenopathy, M0.", "Stage II"),
            ("2.5 cm tumor with vocal cord fixation, no cervical lymphadenopathy, M0.", "Stage III"),
            ("3.2 cm tumor with thyroid cartilage invasion, no cervical lymphadenopathy, M0.", "Stage IVA"),
        ]:
            add(sub, sub, "standard", "c", f"{sub} squamous cell carcinoma: {desc}", histology="Squamous cell carcinoma", exp_stage=exp_sg)

    for sz, n_desc, exp_sg in [
        (1.8, "no cervical lymphadenopathy, M0", "Stage I"),
        (2.8, "no cervical lymphadenopathy, M0", "Stage II"),
        (4.4, "no cervical lymphadenopathy, M0", "Stage III"),
        (2.8, "1 ipsilateral level III node measuring 2.2 cm, M0", "Stage III"),
        (3.5, "2 ipsilateral level III nodes measuring 3.4 cm, M0", "Stage IVA"),
        (4.5, "ipsilateral node with extranodal extension, M0", "Stage IVB"),
    ]:
        add("Hypopharynx", f"Hypopharynx {sz}cm", "standard", "c", f"{sz} cm pyriform sinus hypopharyngeal SCC, {n_desc}.", histology="Squamous cell carcinoma", exp_stage=exp_sg)

    for sz, n_desc, exp_sg in [
        (2.0, "no cervical lymphadenopathy, EBV-positive, M0", "Stage I"),
        (2.5, "1 ipsilateral retropharyngeal node measuring 2.0 cm, EBV-positive, M0", "Stage II"),
        (3.0, "bilateral cervical lymphadenopathy measuring 3.5 cm, EBV-positive, M0", "Stage III"),
        (3.5, "supraclavicular lymphadenopathy measuring 4.0 cm, EBV-positive, M0", "Stage IVA"),
        (3.0, "carotid encasement with bilateral cervical lymphadenopathy, EBV-positive, M0", "Stage IVA"),
        (2.8, "1 ipsilateral level II node measuring 2.5 cm, bone metastases present (M1)", "Stage IVB"),
    ]:
        add("Nasopharynx", f"NPC {exp_sg}", "standard", "c", f"{sz} cm nasopharyngeal carcinoma, {n_desc}.", histology="Non-keratinizing nasopharyngeal carcinoma", exp_stage=exp_sg)

    for sz, n_desc, exp_sg in [
        (1.6, "no cervical lymphadenopathy, M0", "Stage I"),
        (2.6, "no cervical lymphadenopathy, M0", "Stage II"),
        (4.5, "no cervical lymphadenopathy, M0", "Stage III"),
        (3.0, "2 ipsilateral level II nodes measuring 2.8 cm, M0", "Stage IVA"),
    ]:
        add("Major Salivary Gland (Parotid)", f"Parotid {exp_sg}", "standard", "c", f"{sz} cm mucoepidermoid carcinoma of parotid gland, {n_desc}.", histology="Mucoepidermoid carcinoma", exp_stage=exp_sg)

    for mark, n_desc, exp_sg in [
        ("p16-positive", "1 ipsilateral level II node measuring 2.5 cm, M0", "Stage I"),
        ("p16-positive", "2 ipsilateral level II nodes measuring 3.5 cm, M0", "Stage I"),
        ("p16-positive", "bilateral cervical lymphadenopathy measuring 4.0 cm, M0", "Stage II"),
        ("p16-positive", "ipsilateral level II node measuring 6.5 cm, M0", "Stage III"),
        ("ebv-positive", "1 ipsilateral level II node measuring 2.5 cm, M0", "Stage II"),
        ("ebv-positive", "bilateral cervical lymphadenopathy measuring 3.5 cm, M0", "Stage III"),
    ]:
        add("Head and Neck Unknown Primary", f"CUP {mark}", "standard", "c", f"Occult primary (CUP) cervical node, {mark}, {n_desc}.", histology="Squamous cell carcinoma", exp_stage=exp_sg)

    # 4. GI: RECTUM (48 c + 4 yp/p) + ANAL (12) + ESOPHAGUS (14) + GASTRIC (12) + PANCREAS (12) + HCC (24) = 126 cases
    for t_desc, t_tok in [("tumor confined to muscularis propria", "T2"), ("mesorectal invasion", "T3"), ("peritoneal involvement", "T4a"), ("adjacent organ invasion", "T4b")]:
        for n_desc, n_cnt in [("no regional lymphadenopathy", 0), ("1 suspicious mesorectal lymph node", 1), ("2 suspicious mesorectal lymph nodes, no lateral pelvic sidewall nodes", 2), ("5 suspicious mesorectal lymph nodes", 5)]:
            for m_desc, m_tok in [("pelvic MRI and CT show no distant metastases (M0)", "M0"), ("pelvic MRI completed; liver metastasis present (M1)", "M1")]:
                if m_tok == "M1":
                    sg = "Stage IV"
                elif n_cnt >= 4 and t_tok in ("T3", "T4a", "T4b"):
                    sg = "Stage IIIC"
                elif (t_tok in ("T3", "T4a") and n_cnt in (1, 2)) or (t_tok in ("T2", "T4b") and n_cnt >= 4) or (t_tok == "T4b" and n_cnt >= 1):
                    sg = "Stage IIIB"
                elif t_tok == "T2" and n_cnt in (1, 2):
                    sg = "Stage IIIA"
                elif t_tok == "T4b":
                    sg = "Stage IIC"
                elif t_tok == "T4a":
                    sg = "Stage IIB"
                elif t_tok == "T3":
                    sg = "Stage IIA"
                else:
                    sg = "Stage I"
                add("Rectum", "Rectal Adenocarcinoma", "standard", "c", f"58-year-old with rectal adenocarcinoma with {t_desc}, {n_desc}, {m_desc}. MRF threatened, EMVI positive.", histology="Rectal adenocarcinoma, pMMR/MSS", exp_stage=sg)

    for pref, prior_l, pt_t, pn_t, pm_t, desc_t, exp_sg in [
        ("yp", ["Neoadjuvant TNT"], "ypT2", "ypN0", "ypM0", "tumor confined to muscularis propria, no regional lymphadenopathy", "Stage I"),
        ("yp", ["Neoadjuvant CRT"], "ypT3", "ypN1a", "ypM0", "mesorectal invasion with 1 suspicious mesorectal lymph node", "Stage IIIB"),
        ("p", ["TME resection completed"], "pT3", "pN0", "pM0", "mesorectal invasion, no regional lymphadenopathy", "Stage IIA"),
        ("r", ["Prior TME; pelvic recurrence"], "rT3", "rN0", "rM0", "local pelvic recurrence with mesorectal invasion, no regional lymphadenopathy", "Stage IIA"),
    ]:
        add("Rectum", f"MultiPrefix {pref}", "standard", pref, f"Rectal adenocarcinoma ({pref}): {desc_t}, pelvic MRI shows no distant metastases (M0). MRF clear, EMVI negative.", histology="Rectal adenocarcinoma", pt=pt_t, pn=pn_t, pm=pm_t, p_stage=exp_sg, prior=prior_l, exp_stage=exp_sg, exp_prefix_status="valid")

    for sz, n_desc, m_desc, exp_sg in [
        (1.8, "no regional lymphadenopathy", "M0", "Stage I"),
        (3.2, "no regional lymphadenopathy", "M0", "Stage IIA"),
        (5.8, "no regional lymphadenopathy", "M0", "Stage IIB"),
        (2.4, "1 inguinal lymph node", "M0", "Stage IIIA"),
        (3.6, "2 perirectal lymph nodes", "M0", "Stage IIIA"),
        (5.6, "1 inguinal lymph node", "M0", "Stage IIIC"),
        (4.0, "vagina invasion with 1 inguinal lymph node", "M0", "Stage IIIC"),
        (3.5, "no regional lymphadenopathy", "liver metastasis present (M1)", "Stage IV"),
    ]:
        add("Anal Canal", f"Anal {sz}cm {exp_sg}", "standard", "c", f"{sz} cm anal canal SCC, {n_desc}, {m_desc}.", histology="Squamous cell carcinoma", exp_stage=exp_sg)

    for hist in ("Esophageal adenocarcinoma", "Esophageal squamous cell carcinoma"):
        for inv, n_desc, m_desc, exp_sg in [
            ("invading submucosa", "no regional lymphadenopathy", "M0", "Stage I"),
            ("invading muscularis propria", "no regional lymphadenopathy", "M0", "Stage I"),
            ("invading adventitia", "no regional lymphadenopathy", "M0", "Stage IIB"),
            ("invading muscularis propria", "1 regional lymph node", "M0", "Stage IIIA"),
            ("invading adventitia", "2 regional lymph nodes", "M0", "Stage IIIB"),
            ("invading pleura", "1 regional lymph node", "M0", "Stage IIIB"),
            ("invading adventitia", "no regional lymphadenopathy", "liver metastasis present (M1)", "Stage IV"),
        ]:
            add("Esophagus", f"{hist} {exp_sg}", "standard", "c", f"{hist} {inv} with {n_desc}, {m_desc}.", histology=hist, exp_stage=exp_sg)

    for inv, n_desc, m_desc, exp_sg in [
        ("invading submucosa", "no regional lymphadenopathy", "M0", "Stage I"),
        ("invading muscularis propria", "no regional lymphadenopathy", "M0", "Stage I"),
        ("invading subserosa", "no regional lymphadenopathy", "M0", "Stage IIA"),
        ("invading peritoneal serosa", "no regional lymphadenopathy", "M0", "Stage IIB"),
        ("invading adjacent organ", "no regional lymphadenopathy", "M0", "Stage IIC"),
        ("invading muscularis propria", "2 regional lymph nodes", "M0", "Stage IIIA"),
        ("invading subserosa", "2 regional lymph nodes", "M0", "Stage IIIB"),
        ("invading subserosa", "5 regional lymph nodes", "M0", "Stage IIIC"),
        ("invading subserosa", "1 regional lymph node", "liver metastasis present (M1)", "Stage IV"),
    ]:
        add("Gastric (Stomach)", f"Gastric {exp_sg}", "standard", "c", f"Gastric adenocarcinoma {inv}, {n_desc}, {m_desc}.", histology="Adenocarcinoma", exp_stage=exp_sg)

    for desc, exp_sg in [
        ("1.6 cm pancreatic head adenocarcinoma, no regional lymphadenopathy, M0.", "Stage IA"),
        ("2.8 cm pancreatic head adenocarcinoma, no regional lymphadenopathy, M0.", "Stage IB"),
        ("4.6 cm pancreatic body adenocarcinoma, no regional lymphadenopathy, M0.", "Stage IIA"),
        ("2.8 cm pancreatic head adenocarcinoma with 1 regional lymph node, M0.", "Stage IIB"),
        ("3.4 cm pancreatic head adenocarcinoma with 2 regional lymph nodes, M0.", "Stage IIB"),
        ("3.2 cm pancreatic body adenocarcinoma with 5 regional lymph nodes, M0.", "Stage III"),
        ("3.8 cm pancreatic head adenocarcinoma encasing celiac axis, no regional lymphadenopathy, M0.", "Stage III"),
        ("3.5 cm pancreatic tail adenocarcinoma with liver metastasis present (M1).", "Stage IV"),
    ]:
        add("Pancreas", f"Pancreas {exp_sg}", "standard", "c", desc, histology="Pancreatic ductal adenocarcinoma", exp_stage=exp_sg)

    for cp, ecog, sz, pv, m_desc, exp_bclc in [
        ("A", 0, 1.8, "", "no nodal or distant metastases (M0)", "BCLC Stage A (Early)"),
        ("A", 0, 2.4, "", "no nodal or distant metastases (M0)", "BCLC Stage A (Early)"),
        ("A", 0, 5.5, "", "no nodal or distant metastases (M0)", "BCLC Stage B (Intermediate)"),
        ("B", 0, 6.2, "", "no nodal or distant metastases (M0)", "BCLC Stage B (Intermediate)"),
        ("A", 1, 4.0, "with portal vein tumor thrombus", "no nodal or distant metastases (M0)", "BCLC Stage C (Advanced)"),
        ("B", 2, 4.8, "", "bone metastases present (M1)", "BCLC Stage C (Advanced)"),
        ("C", 3, 5.0, "", "no nodal or distant metastases (M0)", "BCLC Stage D (Terminal)"),
        ("C", 1, 3.2, "", "no nodal or distant metastases (M0)", "BCLC Stage D (Terminal)"),
    ]:
        hcc_exp_sg = "Stage IA" if (sz <= 2.0 and not pv and "M1" not in m_desc) else ("Stage IB" if (sz <= 3.0 and not pv and "M1" not in m_desc) else None)
        add("Liver (HCC)", f"HCC {cp} {sz}cm", "standard", "c", f"{sz} cm HCC {pv}, Child-Pugh {cp}, ECOG {ecog}, {m_desc}.".strip(), histology="Hepatocellular carcinoma", exp_stage=hcc_exp_sg, exp_risk=exp_bclc)

    # 5. GU: PROSTATE (144) + BLADDER (6) + KIDNEY (6) + TESTIS (4) = 160 cases
    for t_desc, t_tok in [
        ("biopsy-proven non-palpable cT1c prostate adenocarcinoma", "T1c"),
        ("MRI shows organ-confined cT2a nodule", "T2a"),
        ("multiparametric pelvic MRI shows unilateral extracapsular extension without seminal vesicle invasion (cT3a)", "T3a"),
        ("pelvic MRI shows seminal vesicle invasion", "T3b"),
    ]:
        for n_desc, n_tok in [("PSMA PET-CT negative for pelvic lymphadenopathy", "N0"), ("2 FDG-avid pelvic lymph nodes", "N1")]:
            for m_desc, m_tok in [("no distant metastases (M0)", "M0"), ("bone metastases (M1)", "M1")]:
                for psa in (6.5, 14.0, 26.0):
                    for gl_str, ggg in [("3+3=6", 1), ("4+3=7", 3), ("4+4=8", 4)]:
                        if m_tok == "M1":
                            sg = "Stage IVB"
                            risk = "NCCN Metastatic (M1)"
                        elif n_tok == "N1":
                            sg = "Stage IVA"
                            risk = "NCCN Regional (N1)"
                        else:
                            risk = None
                            if t_tok in ("T3a", "T3b"):
                                sg = "Stage IIIB"
                            elif psa >= 20.0:
                                sg = "Stage IIIA"
                            elif ggg in (3, 4):
                                sg = "Stage IIC"
                            elif psa >= 10.0:
                                sg = "Stage IIA"
                            else:
                                sg = "Stage I"
                        add(
                            "Prostate",
                            "Acinar Adenocarcinoma",
                            "standard",
                            "c",
                            f"67-year-old male with prostate adenocarcinoma, Gleason {gl_str} (Grade Group {ggg}), PSA {psa}, {t_desc}, {n_desc}, {m_desc}.",
                            histology=f"Prostate acinar adenocarcinoma, Gleason {gl_str}",
                            exp_stage=sg,
                            exp_prog=sg,
                            exp_risk=risk,
                        )

    for desc, exp_sg in [
        ("Non-muscle-invasive T1 urothelial carcinoma, no regional lymphadenopathy, M0.", "Stage I"),
        ("Muscle-invasive urothelial carcinoma invading muscularis propria, no regional lymphadenopathy, M0.", "Stage II"),
        ("Perivesical fat invasion on pelvic MRI, no regional lymphadenopathy, M0.", "Stage IIIA"),
        ("Bladder urothelial carcinoma invading prostate stroma, no regional lymphadenopathy, M0.", "Stage IIIA"),
        ("Muscle-invasive urothelial carcinoma with 1 pelvic lymph node, M0.", "Stage IIIA"),
        ("Urothelial carcinoma with bone metastases present (M1).", "Stage IVB"),
    ]:
        add("Urinary Bladder", f"Bladder {exp_sg}", "standard", "c", desc, histology="Urothelial carcinoma", exp_stage=exp_sg)

    for sz, desc, exp_sg in [
        (3.2, "no regional lymphadenopathy, M0", "Stage I"),
        (5.6, "no regional lymphadenopathy, M0", "Stage I"),
        (8.2, "no regional lymphadenopathy, M0", "Stage II"),
        (5.5, "renal vein thrombus, no regional lymphadenopathy, M0", "Stage III"),
        (6.4, "perinephric fat invasion with 1 regional lymph node, M0", "Stage III"),
        (7.5, "lung metastases present (M1)", "Stage IV"),
    ]:
        add("Kidney (RCC)", f"Kidney {sz}cm {exp_sg}", "standard", "c", f"{sz} cm clear cell RCC with {desc}.", histology="Clear cell RCC", exp_stage=exp_sg)

    for desc, prior_l, exp_sg in [
        ("Testicular seminoma confined to testis (S0), no regional lymphadenopathy, M0.", ["Orchiectomy completed"], "Stage I"),
        ("Non-seminomatous germ cell tumor with lymphovascular invasion (S1), no regional lymphadenopathy, M0.", ["Orchiectomy completed"], "Stage I"),
        ("Testicular seminoma with 2.4 cm retroperitoneal lymph node, M0.", ["Orchiectomy completed"], "Stage II"),
        ("Testicular NSGCT with retroperitoneal lymphadenopathy and lung metastases (M1).", ["Orchiectomy completed"], "Stage III"),
    ]:
        add("Testis", f"Testis {exp_sg}", "standard", "p", desc, histology="Germ cell tumor", prior=prior_l, exp_stage=exp_sg)

    # 6. GYN: CERVIX (16) + ENDOMETRIUM FIGO 2023 (18) + VULVA (6) + VAGINA (6) + OVARY (6) = 52 cases
    for desc, exp_sg in [
        ("1.8 cm cervical tumor, no parametrial invasion, no lymphadenopathy, pelvic MRI and PET-CT negative for distant metastases (M0).", "Stage IB1"),
        ("3.2 cm cervical tumor, no parametrial invasion, no lymphadenopathy, pelvic MRI and PET-CT negative for distant metastases (M0).", "Stage IB2"),
        ("4.4 cm cervical tumor, no parametrial invasion, no lymphadenopathy, pelvic MRI and PET-CT negative for distant metastases (M0).", "Stage IB3"),
        ("4.5 cm cervical tumor with bilateral parametrial involvement (not reaching pelvic sidewall), no hydronephrosis, no lymphadenopathy, pelvic MRI and PET-CT show M0.", "Stage IIB"),
        ("4.2 cm cervical tumor involving lower third of the vagina, no lymphadenopathy, pelvic MRI and PET-CT show M0.", "Stage IIIA"),
        ("4.8 cm cervical tumor with pelvic sidewall involvement, no lymphadenopathy, pelvic MRI and PET-CT show M0.", "Stage IIIB"),
        ("4.8 cm cervical tumor with bilateral parametrial involvement and 2 FDG-avid pelvic lymph nodes, no para-aortic or distant metastases (M0). Pelvic MRI completed.", "Stage IIIC1"),
        ("5.0 cm cervical tumor with pelvic sidewall involvement and para-aortic lymphadenopathy, pelvic MRI and PET-CT show M0.", "Stage IIIC2"),
        ("5.2 cm cervical tumor with lung metastases on PET-CT (M1), pelvic MRI completed.", "Stage IVB"),
    ]:
        add("Uterine Cervix", f"Cervix {exp_sg}", "standard", "c", desc, histology="Squamous cell carcinoma", exp_stage=exp_sg)

    for mol_str, desc_extra, exp_sg in [
        ("POLEmut", "Superficial myometrial invasion, POLEmut, no lymphadenopathy, M0.", "Stage IAm_POLEmut"),
        ("POLEmut", "Deep >=50% myometrial invasion, POLEmut, no lymphadenopathy, M0.", "Stage IAm_POLEmut"),
        ("p53abn", "Myometrial invasion present, p53abn, no lymphadenopathy, M0.", "Stage IICm_p53abn"),
        ("p53abn", "Deep >=50% myometrial invasion, p53abn, no lymphadenopathy, M0.", "Stage IICm_p53abn"),
        ("MMRd", "Superficial myometrial invasion, dMMR/MSI-H, no lymphadenopathy, M0.", "Stage IA (MMRd)"),
        ("MMRd", "Deep >=50% myometrial invasion, dMMR/MSI-H, no lymphadenopathy, M0.", "Stage IB (MMRd)"),
        ("NSMP", "Deep >=50% myometrial invasion, p53-wildtype, pMMR/MSS, no lymphadenopathy, M0.", "Stage IB"),
        ("NSMP", "Cervical stroma invasion, p53-wildtype, pMMR/MSS, no lymphadenopathy, M0.", "Stage IIB"),
        ("NSMP", "Pelvic nodal metastasis, p53-wildtype, pMMR/MSS, M0.", "Stage IIIC"),
    ]:
        add("Endometrium", f"Endometrium {mol_str} {exp_sg}", "standard", "p", desc_extra, histology=f"Endometrioid carcinoma, {mol_str}", prior=["Hysterectomy completed"], exp_stage=exp_sg)

    for site_gyn, d1, d2, d3 in [
        ("Vulva", "2.5 cm vulvar SCC, no regional lymphadenopathy, M0.", "3.2 cm vulvar SCC with 1 positive inguinal lymph node, M0.", "4.0 cm vulvar SCC with distant metastases (M1)."),
        ("Vagina", "2.8 cm vaginal SCC, no regional lymphadenopathy, M0. Pelvic MRI and PET-CT done.", "3.5 cm vaginal SCC with 1 positive pelvic lymph node, M0. Pelvic MRI and PET-CT done.", "4.2 cm vaginal SCC with lung metastases (M1). Pelvic MRI and PET-CT done."),
        ("Ovary", "High-grade serous ovarian carcinoma confined to ovary, no regional lymphadenopathy, M0.", "High-grade serous ovarian carcinoma with pelvic nodal metastasis, M0.", "High-grade serous ovarian carcinoma with liver parenchymal metastasis (M1)."),
    ]:
        add(site_gyn, f"{site_gyn} I", "standard", "c", d1, exp_stage="FIGO Stage I")
        add(site_gyn, f"{site_gyn} III", "standard", "c", d2, exp_stage="FIGO Stage III")
        add(site_gyn, f"{site_gyn} IV", "standard", "c", d3, exp_stage="FIGO Stage IVB" if site_gyn == "Vagina" else "FIGO Stage IV")

    # 7. CNS / HEME / OTHER (CNS 12 + Lymphoma 12 + Myeloma 12 + Thyroid 12 + Sarcoma 8 + Melanoma 8 = 64 cases)
    for hist, desc, exp_sg in [
        ("Glioblastoma, IDH-wildtype", "Right frontal glioblastoma, IDH-wildtype, 1p/19q intact, MGMT methylated.", "WHO Grade 4"),
        ("Glioblastoma, IDH-wildtype", "Left temporal glioblastoma, IDH-wildtype, 1p/19q intact, MGMT unmethylated.", "WHO Grade 4"),
        ("Oligodendroglioma, IDH-mutant, 1p/19q-codeleted", "Left frontal IDH-mutant, 1p/19q-codeleted Grade 2 oligodendroglioma, MGMT methylated.", "WHO Grade 2"),
        ("Oligodendroglioma, IDH-mutant, 1p/19q-codeleted, Grade 3", "Right parietal IDH-mutant, 1p/19q-codeleted anaplastic Grade 3 oligodendroglioma, MGMT methylated.", "WHO Grade 3"),
        ("Astrocytoma, IDH-mutant, Grade 2", "Insular IDH-mutant Grade 2 astrocytoma, 1p/19q intact, MGMT unmethylated.", "WHO Grade 2"),
        ("Astrocytoma, IDH-mutant, Grade 3", "Temporal lobe IDH-mutant Grade 3 astrocytoma, 1p/19q intact, MGMT unmethylated.", "WHO Grade 3"),
    ]:
        add("Brain (CNS)", hist, "standard", "p", desc, histology=hist, prior=["Craniotomy resection completed"], exp_stage=exp_sg)

    for desc, exp_sg, exp_risk in [
        ("Stage I with no B-symptoms and non-bulky cervical node, PET-CT completed.", "Stage IA", "Standard Risk"),
        ("Stage II with B-symptoms and bulky mediastinal mass, PET-CT completed.", "Stage IIB", "Unfavorable Early-Stage"),
        ("Stage II with no B-symptoms and non-bulky mediastinal nodes, PET-CT completed.", "Stage IIA", "Standard Risk"),
        ("Stage III nodes on both sides of the diaphragm with B-symptoms, non-bulky disease, PET-CT completed.", "Stage IIIB", "Standard Risk"),
        ("Stage IV extranodal bone marrow involvement with B-symptoms, non-bulky disease, PET-CT completed.", "Stage IVB", "Standard Risk"),
        ("Stage IV liver involvement with no B-symptoms and non-bulky disease, PET-CT completed.", "Stage IVA", "Standard Risk"),
    ]:
        add("Lymphoma", f"HL {exp_sg}", "standard", "c", desc, histology="Classic Hodgkin Lymphoma", exp_stage=exp_sg, exp_risk=exp_risk)

    for desc, exp_sg in [
        ("Beta-2 microglobulin low (<3.5), normal albumin (>=3.5), normal LDH, standard-risk FISH.", "R-ISS Stage I"),
        ("Intermediate beta-2 microglobulin, normal albumin (>=3.5), normal LDH, standard-risk FISH.", "R-ISS Stage II"),
        ("Beta-2 microglobulin >= 5.5 (high), normal albumin (>=3.5), elevated LDH, standard-risk FISH.", "R-ISS Stage III"),
        ("Beta-2 microglobulin >= 5.5 (high), low albumin (<3.5), normal LDH, del(17p) high-risk FISH.", "R-ISS Stage III"),
        ("Beta-2 microglobulin >= 5.5 (high), normal albumin (>=3.5), elevated LDH, t(4;14) high-risk FISH.", "R-ISS Stage III"),
    ]:
        add("Multiple Myeloma", exp_sg, "standard", "c", desc, histology="Plasma cell myeloma", exp_stage=exp_sg)

    for age, n_desc, m_desc, exp_sg in [
        (42, "no cervical lymphadenopathy", "M0", "Stage I"),
        (42, "ipsilateral cervical lymphadenopathy", "M0", "Stage I"),
        (42, "ipsilateral cervical lymphadenopathy", "lung metastases present (M1)", "Stage II"),
        (64, "no cervical lymphadenopathy", "M0", "Stage I"),
        (64, "ipsilateral cervical lymphadenopathy", "M0", "Stage II"),
        (64, "ipsilateral cervical lymphadenopathy", "bone metastases present (M1)", "Stage IVB"),
    ]:
        add("Thyroid", f"Thyroid {age} {exp_sg}", "standard", "c", f"{age}-year-old with 3.0 cm papillary thyroid carcinoma, {n_desc}, {m_desc}.", histology="Papillary thyroid carcinoma", age=age, exp_stage=exp_sg)

    for sz, g_str, n_desc, m_desc, exp_sg in [
        (3.5, "Grade 1", "no nodal or distant metastases (M0)", "", "Stage IA"),
        (7.5, "Grade 3", "no nodal or distant metastases (M0)", "", "Stage IIIA"),
        (12.0, "Grade 3", "no nodal or distant metastases (M0)", "", "Stage IIIB"),
        (16.0, "Grade 3", "no nodal or distant metastases (M0)", "", "Stage IIIB"),
        (9.0, "Grade 3", "1 positive regional lymph node", "M0", "Stage IV"),
        (11.0, "Grade 3", "no regional lymphadenopathy", "lung metastases present (M1)", "Stage IV"),
    ]:
        add("Soft-Tissue Sarcoma", f"Sarcoma {sz}cm", "standard", "c", f"{sz} cm deep thigh {g_str} liposarcoma, {n_desc} {m_desc}.".strip(), histology=f"Liposarcoma, {g_str}", exp_stage=exp_sg)

    for sz, n_desc, m_desc, exp_sg in [
        (1.5, "no regional lymphadenopathy", "M0", "Stage II"),
        (3.0, "no regional lymphadenopathy", "M0", "Stage II"),
        (2.4, "1 positive sentinel lymph node", "M0", "Stage III"),
        (3.2, "2 positive regional lymph nodes", "M0", "Stage III"),
        (2.8, "no regional lymphadenopathy", "brain metastasis present (M1)", "Stage IV"),
    ]:
        add("Cutaneous Melanoma", f"Melanoma {sz}cm {exp_sg}", "standard", "c", f"{sz} cm cutaneous melanoma with {n_desc}, {m_desc}.", histology="Cutaneous melanoma", exp_stage=exp_sg)

    # 8. UNMAPPED / RARE SITES (5 truly unmapped cases)
    for site, desc in [
        ("Mesothelioma of Tunica Vaginalis", "3.0 cm paratesticular tunica vaginalis mesothelioma with no distant metastases."),
        ("Primary Cardiac Angiosarcoma", "4.2 cm right atrial primary cardiac angiosarcoma with pericardial effusion."),
        ("Esthesioneuroblastoma", "Kadish C olfactory neuroblastoma extending through cribriform plate."),
        ("Chordoma of Clivus", "3.5 cm clival chordoma abutting brainstem without distant metastases."),
        ("Desmoid Fibromatosis", "6.0 cm intra-abdominal desmoid tumor without metastatic potential."),
    ]:
        add(site, "Rare Site", "unmapped", "none", desc, exp_status="unmapped", exp_stage=None)

    # 9. ADVERSARIAL EDGE CASES (Distinct summaries via case index & clinical nuance)
    for k in range(1, 16):
        add(
            "Oral Cavity (Tongue)",
            f"PrefixTrap Naive pT #{k}",
            "prefix_trap",
            "p",
            f"Treatment-naive biopsy only (case #{k}), {2.2 + k * 0.05:.2f} cm tongue SCC, DOI 6 mm, no cervical lymphadenopathy, M0.",
            histology="Squamous cell carcinoma",
            pt="pT2", pn="cN0", pm="cM0", p_stage="Stage II",
            prior=["Core needle biopsy only"],
            exp_stage="Stage II",
            exp_disc=True,
            exp_prefix_status="mismatch",
        )
        add(
            "Rectum",
            f"PrefixTrap PostNACT pT #{k}",
            "prefix_trap",
            "p",
            f"Rectal adenocarcinoma after neoadjuvant chemoradiation (case #{k}) followed by TME showing mesorectal invasion, no lymphadenopathy, M0. Pelvic MRI completed.",
            histology="Rectal adenocarcinoma",
            pt="pT3", pn="pN0", pm="pM0", p_stage="Stage IIA",
            prior=["Neoadjuvant chemoradiation"],
            exp_stage="Stage IIA",
            exp_disc=True,
            exp_prefix_status="mismatch",
        )

    for k in range(1, 11):
        add(
            "Lung (NSCLC)",
            f"NegTrap NSCLC #{k}",
            "negation_trap",
            "c",
            f"NSCLC negation case #{k}: {5.1 + k * 0.1:.1f} cm lung adenocarcinoma invading parietal pleura, EBUS-TBNA proven stations 4R and 7 ipsilateral mediastinal lymphadenopathy, no contralateral mediastinal nodes, PET-CT and brain MRI show no distant metastases (M0).",
            histology="Lung adenocarcinoma",
            pt="cT3", pn="cN2", pm="cM0", p_stage="Stage IIIB",
            exp_stage="Stage IIIB",
            exp_disc=False,
        )
        add(
            "Rectum",
            f"NegTrap Rectum #{k}",
            "negation_trap",
            "c",
            f"Rectum negation case #{k}: rectal adenocarcinoma with mesorectal invasion and 2 suspicious mesorectal lymph nodes, no lateral pelvic sidewall nodes, pelvic MRI shows no distant metastases (M0).",
            histology="Rectal adenocarcinoma",
            pt="cT3", pn="cN1b", pm="cM0", p_stage="Stage IIIB",
            exp_stage="Stage IIIB",
            exp_disc=False,
        )
        add(
            "Uterine Cervix",
            f"NegTrap Cervix #{k}",
            "negation_trap",
            "c",
            f"Cervix negation case #{k}: {4.2 + k * 0.1:.1f} cm cervical SCC with bilateral parametrial involvement (not reaching pelvic sidewall), pelvic sidewall extension: absent, hydronephrosis: none, 2 FDG-avid pelvic lymph nodes, no para-aortic or distant metastases (M0). Pelvic MRI completed.",
            histology="Squamous cell carcinoma",
            pt="cT2b", pn="cN1", pm="cM0", p_stage="Stage IIIC1",
            exp_stage="Stage IIIC1",
            exp_disc=False,
        )

    for k in range(1, 16):
        add(
            "Lung (NSCLC)",
            f"DiscTrap NSCLC #{k}",
            "discrepancy_trap",
            "c",
            f"NSCLC discrepancy case #{k}: {5.1 + k * 0.1:.1f} cm lung adenocarcinoma invading parietal pleura with ipsilateral mediastinal station 4R lymphadenopathy, PET-CT and brain MRI show no distant metastases (M0).",
            histology="Lung adenocarcinoma",
            pt="cT1a", pn="cN0", pm="cM0", p_stage="Stage IA1",
            exp_stage="Stage IIIB",
            exp_disc=True,
        )
        add(
            "Prostate",
            f"DiscTrap Prostate #{k}",
            "discrepancy_trap",
            "c",
            f"Prostate discrepancy case #{k}: Gleason 4+4=8 (Grade Group 4), PSA {21.0 + k * 0.5:.1f}, multiparametric pelvic MRI shows extracapsular extension without seminal vesicle invasion (cT3a), PSMA PET-CT negative for pelvic lymphadenopathy or distant metastases (M0).",
            histology="Prostate adenocarcinoma",
            pt="cT1c", pn="cN0", pm="cM0", p_stage="Stage I",
            exp_stage="Stage IIIB",
            exp_disc=True,
        )

    for k in range(1, 11):
        add(
            "Oropharynx (Tonsil)",
            f"WorkupTrap Missing p16 #{k}",
            "workup_trap",
            "c",
            f"Workup trap #{k}: {2.1 + k * 0.1:.1f} cm tonsil SCC with 1 ipsilateral level II node (2.2 cm), no distant metastases (M0).",
            histology="Squamous cell carcinoma",
            exp_stage="Stage III",
            exp_missing_workup=["p16 / HPV Status"],
        )
        add(
            "Lung (NSCLC)",
            f"WorkupTrap Missing BrainMRI #{k}",
            "workup_trap",
            "c",
            f"Workup trap #{k}: {4.1 + k * 0.05:.2f} cm right upper lobe lung adenocarcinoma with ipsilateral mediastinal station 4R lymphadenopathy, no distant metastases (M0).",
            histology="Lung adenocarcinoma",
            exp_stage="Stage IIIA",
            exp_missing_workup=["FDG PET-CT", "Brain MRI"],
        )
        add(
            "Prostate",
            f"WorkupTrap Missing PSA #{k}",
            "workup_trap",
            "c",
            f"Workup trap #{k}: prostate adenocarcinoma with extracapsular extension (cT3a), no pelvic lymphadenopathy, M0 (PSA/GG pending).",
            histology="Prostate adenocarcinoma",
            exp_stage="Stage IIIB",
            exp_missing_workup=["Baseline PSA", "Gleason / ISUP Grade Group"],
        )

    for k in range(1, 16):
        add(
            "Breast",
            f"X-Category #{k}",
            "prefix_trap",
            "c",
            f"Unassessed nodal/metastatic breast case #{k}: {2.5 + k * 0.1:.1f} cm breast mass; no nodal imaging and no distant metastatic workup performed.",
            histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
            exp_stage="Stage Pending (Insufficient TNM)",
            exp_prefix_status="warning",
        )

    # 10. ABBREVIATION TRAP CASES (26 distinct Indian RadOnc shorthand cases)
    abbr_cases = [
        ("Breast", "IDC", "c", "AbbrevTrap #1: Rt. breast 1.8 cm IDC, ER+, PR+, HER2-, Grade 1, HPE confirmed, no axillary LN, M0. PET-CT done.", "Stage IA"),
        ("Breast", "IDC", "p", "AbbrevTrap #2: s/p MRM for Lt. breast 3.2 cm IDC, ER+, PR+, HER2-, Grade 2, 2 positive axillary LN, M0.", "Stage IIB"),
        ("Breast", "IDC", "p", "AbbrevTrap #3: s/p BCS for Rt. breast 1.5 cm IDC, ER-, PR-, HER2+, Grade 3, SLNB negative (N0), M0.", "Stage IA"),
        ("Lung (NSCLC)", "Adenocarcinoma", "c", "AbbrevTrap #4: CECT thorax shows 2.8 cm Rt. lung adenocarcinoma, no mediastinal LN, M0. PET-CT and brain MRI done.", "Stage IA3"),
        ("Lung (NSCLC)", "Adenocarcinoma", "c", "AbbrevTrap #5: Lt. lung 4.5 cm NSCLC with solitary ring-enhancing BM planned for SRS, N0. PET-CT and brain MRI done.", "Stage IVA"),
        ("Lung (NSCLC)", "Squamous", "c", "AbbrevTrap #6: Rt. lung 6.2 cm squamous NSCLC invading chest wall, ipsilateral hilar LN+, no distant mets (M0). PET-CT and brain MRI done.", "Stage IIIA"),
        ("Cervix", "SCC", "c", "AbbrevTrap #7: Biopsy shows SCC cervix, 3.5 cm, confined to cervix, CEMRI pelvis shows no parametrial invasion or LN, PET-CT M0.", "Stage IB2"),
        ("Cervix", "SCC", "c", "AbbrevTrap #8: Cervix SCC with parametrial invasion and PET-avid para-aortic lymphadenopathy, M0. CEMRI pelvis and PET-CT done.", "Stage IIIC2"),
        ("Rectum", "Adenocarcinoma", "p", "AbbrevTrap #9: s/p LAR for rectal adenocarcinoma invading muscularis propria, LVI+, PNI+, 0/16 LN, M0. Pelvic MRI done.", "Stage I"),
        ("Rectum", "Adenocarcinoma", "p", "AbbrevTrap #10: s/p APR for low rectal adenocarcinoma, PR bleed history, invading perirectal fat, 2 positive perirectal LN, M0. Pelvic MRI done.", "Stage IIIB"),
        ("Prostate", "Adenocarcinoma", "c", "AbbrevTrap #11: Prostate adenocarcinoma, PSA 7.2 ng/mL, Gleason 3+3=6 (GG1), cT1c, N0, M0.", "Stage I"),
        ("Prostate", "Adenocarcinoma", "c", "AbbrevTrap #12: Prostate adenocarcinoma, PSA 28 ng/mL, Gleason 4+4=8 (GG4), CEMRI pelvis shows SVI+ and EPE+, N0, M0.", "Stage IIIB"),
        ("Multiple Myeloma", "Plasma Cell", "c", "AbbrevTrap #13: BM aspirate shows 45% plasma cells, B2M 6.2 mg/L, albumin 3.0 g/dL, LDH elevated, t(4;14) FISH positive.", "R-ISS Stage III"),
        ("Multiple Myeloma", "Plasma Cell", "c", "AbbrevTrap #14: BM biopsy shows 30% plasma cells, B2M 2.4 mg/L, albumin 4.1 g/dL, normal LDH, standard-risk FISH.", "R-ISS Stage I"),
        ("Lymphoma", "DLBCL", "c", "AbbrevTrap #15: DLBCL stage II, cervical and mediastinal LN, B symptoms absent, bulky disease absent, PET-CT done.", "Stage IIA"),
        ("Lymphoma", "Hodgkin", "c", "AbbrevTrap #16: Classic Hodgkin lymphoma with PET-avid cervical and abdominal LN on both sides of diaphragm, B symptoms present, non-bulky.", "Stage IIIB"),
        ("Oral Cavity (Tongue)", "SCC", "p", "AbbrevTrap #17: s/p WLE Rt. lateral tongue, HPE shows 2.4 cm SCC, DOI 7 mm, ENE-, 0/22 LN, M0.", "Stage II"),
        ("Oral Cavity (Buccal)", "SCC", "p", "AbbrevTrap #18: s/p WLE Lt. buccal mucosa, HPE shows 3.5 cm SCC, DOI 12 mm, PNI+, 1 ipsilateral LN with ENE+, M0.", "Stage IVB"),
        ("Oropharynx (Tonsil)", "SCC", "c", "AbbrevTrap #19: Rt. tonsil p16-positive SCC, 3.0 cm, 2 ipsilateral cervical LN 4 cm, M0. PET-CT done.", "Stage I"),
        ("Endometrium", "Endometrioid", "p", "AbbrevTrap #20: s/p TAH-BSO, HPE shows Grade 1 endometrioid carcinoma invading <50% myometrium, MMRd, N0, M0.", "Stage IA (MMRd)"),
        ("Endometrium", "Serous", "p", "AbbrevTrap #21: s/p TAH-BSO, HPE shows p53abn serous endometrial carcinoma invading myometrium, N0, M0.", "Stage IICm_p53abn"),
        ("Testis", "Seminoma", "p", "AbbrevTrap #22: Rt. orchidectomy HPE shows seminoma, AFP 4, bHCG 12, LDH normal, RPLN 2.5 cm, M0.", "Stage II"),
        ("Kidney (RCC)", "Clear Cell", "p", "AbbrevTrap #23: Lt. radical nephrectomy, 5.5 cm clear cell RCC confined to kidney, N0, M0.", "Stage I"),
        ("Bladder", "Urothelial", "c", "AbbrevTrap #24: TURBT HPE shows urothelial carcinoma invading muscularis propria, CECT abdomen/pelvis shows N0, M0.", "Stage II"),
        ("Pancreas", "Adenocarcinoma", "c", "AbbrevTrap #25: 3.2 cm pancreatic head adenocarcinoma, CECT shows no celiac/SMA encasement, N0, M0.", "Stage IB"),
        ("Esophagus", "SCC", "c", "AbbrevTrap #26: Mid-thoracic esophageal SCC invading adventitia, 4 cycles neo-CT planned, 2 regional LN+, M0. PET-CT done.", "Stage IIIB"),
        ("Breast", "IDC", "c", "AbbrevTrap #27: Rt. breast 2.2 cm IDC, ER+, PR+, HER2-, Grade 2, HPE confirmed, no axillary LN, M0. PET-CT done.", "Stage IIA"),
        ("Lung (NSCLC)", "Adenocarcinoma", "c", "AbbrevTrap #28: Lt. lung 3.4 cm adenocarcinoma, CECT thorax shows no mediastinal LN, M0. PET-CT and brain MRI done.", "Stage IB"),
        ("Prostate", "Adenocarcinoma", "c", "AbbrevTrap #29: Prostate adenocarcinoma, PSA 14.5 ng/mL, Gleason 3+4=7 (GG2), cT2a, N0, M0.", "Stage IIB"),
        ("Cervix", "SCC", "c", "AbbrevTrap #30: Biopsy shows SCC cervix, 4.5 cm, confined to cervix, CEMRI pelvis shows N0, PET-CT M0.", "Stage IB3"),
    ]
    for site, subsite, pref, desc, exp_sg in abbr_cases:
        add(site, subsite, "abbreviation_trap", pref, desc, exp_stage=exp_sg)

    # 11. 13 RARE SUBSITES (52 distinct cases, 4 per subsite)
    rare_cases = [
        # Thymic (4)
        ("Thymic Carcinoma", "Thymus", "c", "RareThymic #1: 4.0 cm encapsulated thymoma without capsular invasion, N0, M0. CECT chest done.", "Stage I"),
        ("Thymic Carcinoma", "Thymus", "c", "RareThymic #2: 5.2 cm anterior mediastinal thymic carcinoma invading pericardium, N0, M0. CECT chest done.", "Stage II"),
        ("Thymic Carcinoma", "Thymus", "c", "RareThymic #3: 6.5 cm thymic carcinoma invading great vessels/aorta, N0, M0. CECT chest done.", "Stage IIIB"),
        ("Thymic Carcinoma", "Thymus", "c", "RareThymic #4: 7.0 cm thymic carcinoma with pleural implants and distant lung metastases. CECT chest done.", "Stage IVB"),
        # Pleural Mesothelioma (4)
        ("Pleural Mesothelioma", "Pleura", "c", "RareMeso #1: Right epithelioid pleural mesothelioma limited to ipsilateral pleura, N0, M0. CECT chest and biopsy done.", "Stage IA"),
        ("Pleural Mesothelioma", "Pleura", "c", "RareMeso #2: Left pleural mesothelioma invading pericardium and ipsilateral mediastinal LN+, M0. CECT chest and biopsy done.", "Stage IIIA"),
        ("Pleural Mesothelioma", "Pleura", "c", "RareMeso #3: Right biphasic pleural mesothelioma with diffuse chest wall invasion, N0, M0. CECT chest and biopsy done.", "Stage IIIB"),
        ("Pleural Mesothelioma", "Pleura", "c", "RareMeso #4: Left sarcomatoid pleural mesothelioma with contralateral lung metastases. CECT chest and biopsy done.", "Stage IV"),
        # Penile (4)
        ("Penile Cancer", "Penis", "c", "RarePenile #1: 2.0 cm penile SCC confined to glans without corpus spongiosum invasion, N0, M0. Inguinal ultrasound done.", "Stage I"),
        ("Penile Cancer", "Penis", "c", "RarePenile #2: 3.0 cm penile SCC invading corpus spongiosum, N0, M0. Inguinal ultrasound done.", "Stage IIA"),
        ("Penile Cancer", "Penis", "c", "RarePenile #3: 3.5 cm penile SCC invading corpus cavernosum, 2 positive inguinal LN, M0. Inguinal ultrasound done.", "Stage IIIB"),
        ("Penile Cancer", "Penis", "c", "RarePenile #4: 4.5 cm penile SCC with bilateral inguinal LN and distant lung metastases. CECT chest/pelvis done.", "Stage IV"),
        # Adrenocortical (4)
        ("Adrenocortical Carcinoma", "Adrenal", "c", "RareACC #1: 4.0 cm adrenocortical carcinoma confined to adrenal, cortisol excess, N0, M0. CECT chest/abdomen done.", "Stage I"),
        ("Adrenocortical Carcinoma", "Adrenal", "c", "RareACC #2: 7.5 cm adrenocortical carcinoma confined to adrenal, functional cortisol excess, N0, M0. CECT chest/abdomen done.", "Stage II"),
        ("Adrenocortical Carcinoma", "Adrenal", "c", "RareACC #3: 8.5 cm adrenocortical carcinoma with renal vein invasion and regional LN+, M0. Hormonal workup and CECT chest/abdomen done.", "Stage III"),
        ("Adrenocortical Carcinoma", "Adrenal", "c", "RareACC #4: 10.0 cm adrenocortical carcinoma with liver metastases, hormonal workup done. CECT chest/abdomen done.", "Stage IV"),
        # Vagina (4)
        ("Vagina", "Vagina", "c", "RareVagina #1: 2.0 cm vaginal SCC confined to vaginal wall, N0, M0. Pelvic MRI and PET-CT done.", "FIGO Stage I"),
        ("Vagina", "Vagina", "c", "RareVagina #2: 3.2 cm vaginal SCC with paravaginal tissue extension, N0, M0. Pelvic MRI and PET-CT done.", "FIGO Stage II"),
        ("Vagina", "Vagina", "c", "RareVagina #3: 4.5 cm vaginal SCC extending to pelvic sidewall, N0, M0. Pelvic MRI and PET-CT done.", "FIGO Stage III"),
        ("Vagina", "Vagina", "c", "RareVagina #4: 5.0 cm vaginal SCC invading bladder mucosa, N0, M0. Pelvic MRI and PET-CT done.", "FIGO Stage IVA"),
        # GTN (4)
        ("Gestational Trophoblastic Neoplasia", "Uterus", "c", "RareGTN #1: Post-molar GTN confined to uterus, beta-hCG 3500, WHO score 3, pelvic Doppler US and CXR done.", "FIGO Stage I"),
        ("Gestational Trophoblastic Neoplasia", "Uterus", "c", "RareGTN #2: Post-molar GTN extending to vagina, beta-hCG 8000, WHO score 5, pelvic Doppler US and CXR done.", "FIGO Stage II"),
        ("Gestational Trophoblastic Neoplasia", "Uterus", "c", "RareGTN #3: Post-molar GTN with lung metastases on chest CT, beta-hCG 18000, WHO score 8, pelvic Doppler US done.", "FIGO Stage III"),
        ("Gestational Trophoblastic Neoplasia", "Uterus", "c", "RareGTN #4: Choriocarcinoma with brain and liver metastases, beta-hCG 95000, WHO score 15, pelvic Doppler US and chest CT done.", "FIGO Stage IV"),
        # Appendix (4)
        ("Appendix", "Appendix", "p", "RareAppendix #1: Low-grade appendiceal mucinous neoplasm (LAMN) confined to appendix, N0, M0. CECT abdomen done.", "Stage 0"),
        ("Appendix", "Appendix", "p", "RareAppendix #2: Appendiceal adenocarcinoma invading subserosa, N0, M0. CECT abdomen done.", "Stage IIA"),
        ("Appendix", "Appendix", "p", "RareAppendix #3: Appendiceal adenocarcinoma perforating visceral peritoneum, 2 positive LN, M0. CECT abdomen done.", "Stage IIIB"),
        ("Appendix", "Appendix", "p", "RareAppendix #4: Appendiceal mucinous adenocarcinoma with peritoneal carcinomatosis. CECT abdomen done.", "Stage IVB"),
        # Merkel Cell (4)
        ("Merkel Cell Carcinoma", "Skin", "c", "RareMerkel #1: 1.6 cm Merkel cell carcinoma on forearm, SLNB negative, M0. PET-CT done.", "Stage I"),
        ("Merkel Cell Carcinoma", "Skin", "c", "RareMerkel #2: 3.4 cm Merkel cell carcinoma on cheek, SLNB negative, M0. PET-CT done.", "Stage IIA"),
        ("Merkel Cell Carcinoma", "Skin", "c", "RareMerkel #3: 2.8 cm Merkel cell carcinoma on scalp invading fascia, N0, M0. PET-CT done.", "Stage IIB"),
        ("Merkel Cell Carcinoma", "Skin", "c", "RareMerkel #4: 4.0 cm Merkel cell carcinoma on leg with inguinal LN+, M0. PET-CT done.", "Stage III"),
        # Uveal Melanoma (4)
        ("Uveal Melanoma", "Choroid", "c", "RareUveal #1: Choroidal uveal melanoma with basal diameter 10 mm and thickness 2.8 mm, no ciliary body or extraocular extension, M0. B-scan ultrasound and liver MRI done.", "Stage I"),
        ("Uveal Melanoma", "Choroid", "c", "RareUveal #2: Choroidal uveal melanoma with basal diameter 14 mm and thickness 5.2 mm, no ciliary body or extraocular extension, M0. B-scan ultrasound and liver MRI done.", "Stage IIA"),
        ("Uveal Melanoma", "Choroid", "c", "RareUveal #3: Choroidal uveal melanoma with basal diameter 16 mm and thickness 10.5 mm, no ciliary body or extraocular extension, M0. B-scan ultrasound and liver MRI done.", "Stage IIB"),
        ("Uveal Melanoma", "Choroid", "c", "RareUveal #4: Ciliary body uveal melanoma with basal diameter 19 mm and thickness 16 mm, extraocular extension, M0. B-scan ultrasound and liver MRI done.", "Stage IIIC"),
        # Wilms (4)
        ("Wilms Tumor", "Kidney", "p", "RareWilms #1: 3-year-old with unilateral Wilms tumor limited to kidney, completely excised, N0, M0. Abdominal US and chest CT done.", "Stage I"),
        ("Wilms Tumor", "Kidney", "p", "RareWilms #2: 4-year-old with Wilms tumor extending into renal sinus, completely excised, N0, M0. Abdominal US and chest CT done.", "Stage II"),
        ("Wilms Tumor", "Kidney", "p", "RareWilms #3: 5-year-old with Wilms tumor with intraoperative tumor spill and positive hilar LN, M0. Abdominal US and chest CT done.", "Stage III"),
        ("Wilms Tumor", "Kidney", "c", "RareWilms #4: 4-year-old with bilateral Wilms tumor, no distant metastases. Abdominal US and chest CT done.", "Stage V"),
        # Neuroblastoma (4)
        ("Neuroblastoma", "Adrenal", "c", "RareNB #1: 2-year-old with localized adrenal neuroblastoma, no IDRF, M0. MIBG and bone marrow biopsy done.", "Stage L1"),
        ("Neuroblastoma", "Adrenal", "c", "RareNB #2: 3-year-old with retroperitoneal neuroblastoma encasing aorta (IDRF positive), M0. MIBG and bone marrow biopsy done.", "Stage L2"),
        ("Neuroblastoma", "Adrenal", "c", "RareNB #3: 4-year-old with adrenal neuroblastoma and cortical bone metastases. MIBG and bone marrow biopsy done.", "Stage M"),
        ("Neuroblastoma", "Adrenal", "c", "RareNB #4: 8-month-old infant with adrenal neuroblastoma and liver and skin metastases only, no bone metastases. MIBG and bone marrow biopsy done.", "Stage MS"),
        # Medulloblastoma (4)
        ("Medulloblastoma", "Posterior Fossa", "p", "RareMedullo #1: 8-year-old with posterior fossa medulloblastoma, GTR, negative CSF cytology, M0 on craniospinal MRI.", "Chang M0 (Average Risk)"),
        ("Medulloblastoma", "Posterior Fossa", "p", "RareMedullo #2: 6-year-old with medulloblastoma, subtotal resection with > 1.5 cm2 residual, M0 on craniospinal MRI, negative CSF.", "Chang M0 (High Risk)"),
        ("Medulloblastoma", "Posterior Fossa", "p", "RareMedullo #3: 9-year-old with medulloblastoma, positive CSF cytology (M1), craniospinal MRI without drop metastases.", "Chang M1 (High Risk)"),
        ("Medulloblastoma", "Posterior Fossa", "p", "RareMedullo #4: 5-year-old with medulloblastoma and spinal drop metastases on MRI brain and spine, CSF done.", "Chang M3 (High Risk)"),
        # Rhabdomyosarcoma (4)
        ("Rhabdomyosarcoma", "Orbit", "p", "RareRMS #1: 6-year-old with 3.0 cm orbital embryonal rhabdomyosarcoma, complete resection, N0, M0. MRI orbit and chest CT done.", "Stage 1 / IRS Group I"),
        ("Rhabdomyosarcoma", "Extremity", "p", "RareRMS #2: 10-year-old with 4.2 cm extremity embryonal rhabdomyosarcoma, microscopic residual (R1), N0, M0. MRI and chest CT done.", "Stage 2 / IRS Group II"),
        ("Rhabdomyosarcoma", "Parameningeal", "c", "RareRMS #3: 7-year-old with 6.5 cm parameningeal alveolar rhabdomyosarcoma, biopsy only, N1, M0. MRI and chest CT done.", "Stage 3 / IRS Group III"),
        ("Rhabdomyosarcoma", "Pelvis", "c", "RareRMS #4: 12-year-old with 8.0 cm pelvic alveolar rhabdomyosarcoma with bilateral lung metastases. MRI pelvis and chest CT done.", "Stage 4 / IRS Group IV"),
    ]
    for site, subsite, pref, desc, exp_sg in rare_cases:
        add(site, subsite, "rare_subsite", pref, desc, exp_stage=exp_sg)

    # Ensure 100% unique case summaries and >= 1,080 cases
    unique_summaries = {c.case.case_summary for c in cases}
    if len(unique_summaries) != len(cases):
        dups = [k for k, v in Counter(c.case.case_summary for c in cases).items() if v > 1]
        raise AssertionError(f"Duplicate summaries found ({len(cases) - len(unique_summaries)}): {dups}")
    assert len(cases) >= 1080, f"Expected >= 1080 cases, got {len(cases)}"
    return cases


def stratified_sample(cases: list[BenchmarkCase], n: int) -> list[BenchmarkCase]:
    """Deterministically sample `n` cases stratified across site + case_category."""
    if n >= len(cases):
        return list(cases)
    buckets: dict[tuple[str, str], list[BenchmarkCase]] = defaultdict(list)
    for c in cases:
        buckets[(c.site, c.case_category)].append(c)
    selected: list[BenchmarkCase] = []
    keys = sorted(buckets.keys())
    round_idx = 0
    while len(selected) < n:
        progressed = False
        for k in keys:
            if round_idx < len(buckets[k]):
                selected.append(buckets[k][round_idx])
                progressed = True
                if len(selected) >= n:
                    break
        if not progressed:
            break
        round_idx += 1
    return selected


def evaluate_case(bc: BenchmarkCase, mode: str) -> dict[str, Any]:
    enable_llm = mode == "hybrid"
    res = derive_or_verify_staging(bc.case, enable_llm=enable_llm)

    derived_stage = res.get("derived_stage_group")
    derived_prog = res.get("prognostic_stage_group")
    derived_risk = res.get("risk_group")
    disc_count = len(res.get("structured_discrepancies") or res.get("discrepancies") or [])
    prefix_status = (res.get("prefix_validation") or {}).get("status", "")
    missing_workup = [
        w["item"]
        for w in (res.get("mandatory_workup_audit") or [])
        if w.get("status") == "missing_mandatory"
    ]
    unexpected_missing = (
        [m for m in missing_workup if m not in bc.expected_missing_workup]
        if bc.case_category != "workup_trap"
        else []
    )
    extraction_method = res.get("extraction_method", "deterministic_fallback")

    reasons: list[str] = []
    if bc.expected_status == "unmapped":
        if res.get("status") != "unmapped" or derived_stage is not None:
            reasons.append(f"Expected unmapped/None, got {res.get('status')}/{derived_stage}")
    else:
        if bc.expected_stage and _norm_stage(derived_stage) != _norm_stage(bc.expected_stage):
            reasons.append(f"Stage mismatch: expected '{bc.expected_stage}', got '{derived_stage}'")
        if bc.expected_prognostic and _norm_stage(derived_prog) != _norm_stage(bc.expected_prognostic):
            reasons.append(f"Prognostic mismatch: expected '{bc.expected_prognostic}', got '{derived_prog}'")
        if bc.expected_risk_group and (derived_risk or "").lower() != bc.expected_risk_group.lower():
            reasons.append(f"Risk mismatch: expected '{bc.expected_risk_group}', got '{derived_risk}'")
        if bc.expected_discrepancy and disc_count == 0:
            reasons.append("Expected discrepancy but got 0")
        if not bc.expected_discrepancy and bc.case_category == "negation_trap" and disc_count > 0:
            reasons.append(f"Negation trap triggered unexpected discrepancy: {res.get('discrepancies')}")
        if bc.expected_prefix_status and prefix_status != bc.expected_prefix_status:
            reasons.append(f"Prefix status mismatch: expected '{bc.expected_prefix_status}', got '{prefix_status}'")
        for req in bc.expected_missing_workup:
            if req not in missing_workup:
                reasons.append(f"Missing expected workup flag '{req}' (got {missing_workup})")
        if unexpected_missing:
            reasons.append(f"Unexpected missing workup: {unexpected_missing}")

    overall_pass = len(reasons) == 0
    return {
        "case_id": bc.case_id,
        "mode": mode,
        "site": bc.site,
        "subsite": bc.subsite,
        "case_category": bc.case_category,
        "prefix": bc.prefix,
        "case_summary": bc.case.case_summary,
        "provided_t": bc.case.clinical_t_stage or "",
        "provided_n": bc.case.clinical_n_stage or "",
        "provided_m": bc.case.clinical_m_stage or "",
        "provided_stage": bc.case.stage_group or "",
        "expected_stage": bc.expected_stage or "",
        "derived_stage": derived_stage or "",
        "expected_prognostic": bc.expected_prognostic or "",
        "derived_prognostic": derived_prog or "",
        "expected_risk_group": bc.expected_risk_group or "",
        "derived_risk_group": derived_risk or "",
        "expected_discrepancy": bc.expected_discrepancy,
        "actual_discrepancy_count": disc_count,
        "prefix_status": prefix_status,
        "missing_mandatory_workup": "; ".join(missing_workup),
        "unexpected_missing_workup": "; ".join(unexpected_missing),
        "extraction_method": extraction_method,
        "overall_pass": overall_pass,
        "mismatch_reason": " | ".join(reasons),
    }


def write_exports(mode: str, rows: list[dict[str, Any]]) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / f"staging_benchmark_{mode}.csv"
    json_path = OUT_DIR / f"staging_benchmark_{mode}.json"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return csv_path, json_path


def print_scorecard(mode: str, rows: list[dict[str, Any]], elapsed_s: float) -> None:
    total = len(rows)
    passed = sum(1 for r in rows if r["overall_pass"])
    pct = (100.0 * passed / total) if total else 0.0
    pref_dist = dict(sorted(Counter(r["prefix"] for r in rows).items()))
    unexp_workup_cnt = sum(1 for r in rows if r["unexpected_missing_workup"])
    ext_dist = dict(Counter(r["extraction_method"] for r in rows))
    print(f"\n=== {mode.upper()} SCORECARD: {passed}/{total} passed ({pct:.2f}%) in {elapsed_s:.2f}s ===")
    print(f"Prefix Distribution: {pref_dist}")
    print(f"Extraction Methods:  {ext_dist}")
    print(f"Unexpected Workup False-Positives: {unexp_workup_cnt}")

    by_cat: dict[str, list[bool]] = defaultdict(list)
    by_site: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_cat[r["case_category"]].append(bool(r["overall_pass"]))
        by_site[r["site"]].append(bool(r["overall_pass"]))

    print("By Category:")
    for cat in sorted(by_cat):
        vals = by_cat[cat]
        p = sum(vals)
        print(f"  - {cat:18s}: {p:4d}/{len(vals):4d} ({100.0 * p / len(vals):.1f}%)")

    print("By Site:")
    for site in sorted(by_site):
        vals = by_site[site]
        p = sum(vals)
        if p < len(vals):
            print(f"  - {site:32s}: {p:4d}/{len(vals):4d} ({100.0 * p / len(vals):.1f}%) [FAILURES]")
        else:
            print(f"  - {site:32s}: {p:4d}/{len(vals):4d} (100.0%)")

    failures = [r for r in rows if not r["overall_pass"]]
    if failures:
        patterns = Counter(r["mismatch_reason"] for r in failures)
        print("Top Failure Patterns:")
        for msg, cnt in patterns.most_common(10):
            print(f"  [{cnt}x] {msg}")


def main() -> None:
    parser = argparse.ArgumentParser(description="1,000+ Unique-Case Pan-Oncology STG-00 Staging Benchmark")
    parser.add_argument("--mode", choices=["deterministic", "hybrid", "both"], default="both")
    parser.add_argument("--hybrid-sample", type=int, default=100)
    args = parser.parse_args()

    all_cases = generate_benchmark_cases()
    print(f"Generated {len(all_cases)} unique benchmark cases (100% deduplicated) across pan-oncology domains & edge cases.")

    all_failures: list[dict[str, Any]] = []

    if args.mode in ("deterministic", "both"):
        t0 = time.perf_counter()
        det_rows = [evaluate_case(bc, "deterministic") for bc in all_cases]
        dt = time.perf_counter() - t0
        csv_p, json_p = write_exports("deterministic", det_rows)
        print_scorecard("deterministic", det_rows, dt)
        print(f"Exported: {csv_p}\n          {json_p}")
        all_failures.extend(r for r in det_rows if not r["overall_pass"])

    if args.mode in ("hybrid", "both"):
        sample = stratified_sample(all_cases, args.hybrid_sample)
        print(f"\nRunning Hybrid LLM mode on {len(sample)} stratified cases...")
        t0 = time.perf_counter()
        hyb_rows = [evaluate_case(bc, "hybrid") for bc in sample]
        dt = time.perf_counter() - t0
        csv_p, json_p = write_exports("hybrid", hyb_rows)
        print_scorecard("hybrid", hyb_rows, dt)
        print(f"Exported: {csv_p}\n          {json_p}")
        all_failures.extend(r for r in hyb_rows if not r["overall_pass"])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fail_csv = OUT_DIR / "staging_benchmark_failures.csv"
    with fail_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(all_failures)
    print(f"\nExported failures sheet ({len(all_failures)} rows): {fail_csv}")


if __name__ == "__main__":
    main()
