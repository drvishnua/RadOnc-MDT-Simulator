"""Pan-Site Clinical Case Matrix Stress Test for Evidence Retrieval, Grid & Citation Gate."""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas import SyntheticCase
from app.services import run_store
from app.services.evidence import store as ev_store
from app.services.evidence.citation_gate import verify_citations_against_grid
from app.services.evidence.sync_service import sync_evidence
from app.services.evidence_retrieval import get_evidence_retrieval_engine

EXPORT_DIR = Path(__file__).resolve().parent / "evidence_benchmark"
ROLES = ["RO-01", "RO-06", "MO-01", "SG-02"]


def _c(
    case_id: str,
    site_group: str,
    primary_site: str,
    stage: str,
    setting: str,
    biomarkers: list[str],
    scenario_title: str,
    case_summary: str,
    forbidden_source_substrings: list[str] | None = None,
    forbidden_title_sites: list[str] | None = None,
    require_passage: bool = True,
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "site_group": site_group,
        "primary_site": primary_site,
        "stage": stage,
        "setting": setting,
        "biomarkers": biomarkers,
        "scenario_title": scenario_title,
        "case_summary": case_summary,
        "forbidden_source_substrings": forbidden_source_substrings or [],
        "forbidden_title_sites": forbidden_title_sites or [],
        "require_passage": require_passage,
    }


_HN_FORBIDDEN = ["prostate", "breast", "cervix", "endometrial", "glioblastoma", "bladder", "rectal"]
_BR_FORBIDDEN = ["prostate", "nsclc", "cervix", "endometrial", "glioblastoma", "bladder", "rectal"]
_LU_FORBIDDEN = ["prostate", "breast", "cervix", "endometrial", "glioblastoma", "bladder", "rectal"]
_PR_FORBIDDEN = ["breast", "nsclc", "cervix", "endometrial", "glioblastoma", "bladder", "rectal"]
_GY_FORBIDDEN = ["prostate", "breast", "nsclc", "glioblastoma", "larynx", "oropharynx"]
_GI_FORBIDDEN = ["prostate", "breast", "cervix", "glioblastoma", "larynx", "oropharynx"]
_CN_FORBIDDEN = ["prostate", "breast", "cervix", "bladder", "rectal", "larynx"]
_BL_FORBIDDEN = ["breast", "cervix", "glioblastoma", "nsclc", "larynx", "oropharynx"]
_RA_FORBIDDEN = ["prostate", "breast", "cervix", "glioblastoma"]

CASES: list[dict[str, Any]] = [
    # --- Head & Neck (8) ---
    _c("HN-01", "Head & Neck", "Glottic Larynx", "cT1aN0M0", "definitive", [],
       "Stage I Glottic Larynx SCC",
       "62-year-old with cT1aN0M0 well-differentiated squamous cell carcinoma of the left true vocal cord, definitive single-modality RT.",
       ["DE-ESCALATE-HPV", "PACIFIC", "KATHERINE"], _HN_FORBIDDEN),
    _c("HN-02", "Head & Neck", "Oropharynx (Tonsil)", "cT2N1M0", "definitive", ["HPV+", "p16+"],
       "Stage III HPV+ p16+ Oropharynx SCC",
       "54-year-old non-smoker with p16-positive HPV-associated tonsillar squamous cell carcinoma, cT2N1M0, definitive chemoradiation.",
       ["PACIFIC", "KATHERINE"], _HN_FORBIDDEN),
    _c("HN-03", "Head & Neck", "Hypopharynx (Pyriform Sinus)", "cT4aN2bM0", "definitive", ["HPV-", "p16-"],
       "Stage IVA HPV- Hypopharynx SCC",
       "64-year-old smoker with p16-negative HPV-negative pyriform sinus SCC, cT4aN2bM0, definitive concurrent chemoradiation.",
       ["DE-ESCALATE-HPV", "PACIFIC", "KATHERINE"], _HN_FORBIDDEN),
    _c("HN-04", "Head & Neck", "Supraglottic Larynx", "cT3N1M0", "definitive", ["HPV-", "p16-"],
       "Stage IVA HPV- Supraglottic Larynx SCC",
       "61-year-old with p16-negative HPV-negative supraglottic larynx SCC cT3N1M0, organ-preservation concurrent cisplatin-RT.",
       ["DE-ESCALATE-HPV", "PACIFIC", "KATHERINE"], _HN_FORBIDDEN),
    _c("HN-05", "Head & Neck", "Oral Cavity (Oral Tongue)", "pT3N2bM0", "adjuvant", ["ENE+", "positive margin"],
       "Post-op Oral Tongue SCC with ENE+ and Positive Margin",
       "58-year-old status post partial glossectomy and neck dissection for oral tongue SCC, pT3N2bM0 with extranodal extension (ENE+) and R1 positive margin.",
       ["DE-ESCALATE-HPV"], _HN_FORBIDDEN),
    _c("HN-06", "Head & Neck", "Oral Cavity (Floor of Mouth)", "pT2N1M0", "adjuvant", ["PNI+"],
       "Post-op Oral Cavity Intermediate Risk",
       "56-year-old status post resection of floor of mouth SCC, pT2N1M0, negative margins, no ENE, perineural invasion present, adjuvant RT.",
       ["DE-ESCALATE-HPV"], _HN_FORBIDDEN),
    _c("HN-07", "Head & Neck", "Nasopharynx", "cT3N2M0", "definitive", ["EBV+"],
       "EBV+ Nasopharyngeal Carcinoma Stage III",
       "47-year-old with EBV-positive non-keratinizing nasopharyngeal carcinoma cT3N2M0, induction chemotherapy followed by concurrent chemoradiation.",
       ["DE-ESCALATE-HPV"], _HN_FORBIDDEN),
    _c("HN-08", "Head & Neck", "Oropharynx (Base of Tongue)", "rT2N0M0", "salvage", ["HPV-"],
       "Recurrent H&N Re-irradiation",
       "67-year-old with biopsy-proven recurrent HPV-negative base of tongue SCC 3 years post prior RT, unresectable, evaluated for SBRT re-irradiation.",
       ["DE-ESCALATE-HPV"], _HN_FORBIDDEN),

    # --- Breast (8) ---
    _c("BR-01", "Breast", "Breast", "cTisN0M0", "adjuvant", ["ER+"],
       "DCIS Post-Lumpectomy",
       "55-year-old with 1.8 cm intermediate-grade ER+ DCIS status post breast-conserving surgery with negative margins, adjuvant whole-breast hypofractionated RT.",
       ["KATHERINE", "PACIFIC"], _BR_FORBIDDEN),
    _c("BR-02", "Breast", "Breast", "pT1cN0M0", "adjuvant", ["ER+", "PR+", "HER2-"],
       "Stage I Luminal A Breast Hypofractionation",
       "61-year-old with pT1cN0M0 invasive ductal carcinoma, ER+ PR+ HER2-negative, post-lumpectomy, candidate for FAST-Forward or moderate hypofractionation.",
       ["KATHERINE", "PACIFIC"], _BR_FORBIDDEN),
    _c("BR-03", "Breast", "Breast", "pT2N1aM0", "adjuvant", ["ER+", "PR+", "HER2-"],
       "Stage II Node-Positive PMRT",
       "49-year-old post-mastectomy for ER+ PR+ HER2-negative IDC, pT2N1a (2/14 nodes positive), evaluated for post-mastectomy radiation therapy (PMRT) including RNI.",
       ["KATHERINE", "PACIFIC"], _BR_FORBIDDEN),
    _c("BR-04", "Breast", "Breast", "ypT1bypN1M0", "adjuvant", ["HER2+", "ER-"],
       "HER2+ Residual Disease Post-NACT (KATHERINE)",
       "46-year-old with HER2-positive breast cancer, residual invasive disease ypT1bypN1 after neoadjuvant TCHP, eligible for adjuvant T-DM1 (KATHERINE) and RT.",
       ["PACIFIC"], _BR_FORBIDDEN),
    _c("BR-05", "Breast", "Breast", "ypT2ypN1M0", "adjuvant", ["ER-", "PR-", "HER2-", "TNBC"],
       "HER2- TNBC Residual Post-NACT (KATHERINE Trap)",
       "44-year-old with triple-negative breast cancer (ER- PR- HER2-negative), residual invasive disease ypT2ypN1 after neoadjuvant chemo-immunotherapy, adjuvant RT + capecitabine.",
       ["KATHERINE", "PACIFIC"], _BR_FORBIDDEN),
    _c("BR-06", "Breast", "Breast", "cT2N1M1", "palliative", ["ER+", "PR+", "HER2-"],
       "Oligometastatic ER+/HER2- Breast Bone Met",
       "57-year-old with de novo oligometastatic ER+ PR+ HER2-negative breast cancer with solitary L3 vertebral metastasis, spine SBRT.",
       ["KATHERINE"], _BR_FORBIDDEN),
    _c("BR-07", "Breast", "Breast", "pT1cN0(i+)", "adjuvant", ["ER+", "PR+", "HER2-"],
       "Early Breast ACOSOG-Z0011 Eligible",
       "59-year-old with cT1N0 ER+ HER2-negative breast cancer, 1 positive sentinel node on BCS without ALND, whole-breast RT per Z0011.",
       ["KATHERINE"], _BR_FORBIDDEN),
    _c("BR-08", "Breast", "Breast", "pT2N1M0", "adjuvant", ["ER+", "PR+", "HER2-"],
       "HR+ Node-Positive RxPONDER",
       "63-year-old postmenopausal with ER+ HER2-negative pT2N1 (1 node+) breast cancer, Oncotype DX RS 14, endocrine therapy plus adjuvant RT.",
       ["KATHERINE"], _BR_FORBIDDEN),

    # --- Lung (7) ---
    _c("LU-01", "Lung", "Lung (NSCLC)", "cT1cN0M0", "definitive", [],
       "Stage I Inoperable Peripheral NSCLC SBRT",
       "74-year-old with severe COPD, medically inoperable 2.4 cm peripheral right upper lobe adenocarcinoma cT1cN0M0, treated with lung SBRT 54 Gy/3#.",
       ["PACIFIC", "KATHERINE", "MESO_PLEURAL", "SCLC", "ADRIATIC", "CONVERT"], _LU_FORBIDDEN),
    _c("LU-02", "Lung", "Lung (NSCLC)", "cT1bN0M0", "definitive", [],
       "Stage IA Central NSCLC SBRT",
       "71-year-old medically inoperable 1.8 cm central NSCLC within 2 cm of proximal bronchial tree, cT1bN0M0, treated with 50 Gy/5# or 60 Gy/8# SBRT.",
       ["PACIFIC", "KATHERINE", "MESO_PLEURAL", "SCLC", "ADRIATIC", "CONVERT"], _LU_FORBIDDEN),
    _c("LU-03", "Lung", "Lung (NSCLC)", "cT3N2M0", "definitive", ["PD-L1 40%"],
       "Stage IIIA Unresectable NSCLC CRT + Durvalumab",
       "63-year-old with unresectable Stage IIIA (cT3N2M0) squamous NSCLC, PD-L1 40%, concurrent carboplatin/paclitaxel + 60 Gy/30# followed by durvalumab (PACIFIC).",
       ["KATHERINE", "MESO_PLEURAL", "SCLC", "ADRIATIC", "CONVERT"], _LU_FORBIDDEN),
    _c("LU-04", "Lung", "Lung (NSCLC)", "cT4N3M0", "definitive", ["EGFR-"],
       "Stage IIIB Unresectable NSCLC",
       "60-year-old with unresectable Stage IIIB cT4N3M0 lung adenocarcinoma, EGFR/ALK wild-type, concurrent chemoradiation 60 Gy/30# + consolidation durvalumab.",
       ["KATHERINE", "MESO_PLEURAL", "SCLC", "ADRIATIC", "CONVERT"], _LU_FORBIDDEN),
    _c("LU-05", "Lung", "Lung (SCLC)", "Limited-Stage", "definitive", [],
       "Limited-Stage SCLC Concurrent CRT",
       "62-year-old with limited-stage small cell lung cancer (SCLC), cisplatin/etoposide + 45 Gy/30# BID thoracic RT (CONVERT) and PCI.",
       ["PACIFIC", "KATHERINE", "NSCLC", "NCCN-NSCL", "LAURA", "MESO_PLEURAL"], _LU_FORBIDDEN),
    _c("LU-06", "Lung", "Lung (SCLC)", "Extensive-Stage", "palliative", [],
       "Extensive-Stage SCLC Consolidative RT",
       "65-year-old with extensive-stage SCLC with good partial response to carboplatin/etoposide/atezolizumab, considered for consolidative thoracic RT.",
       ["PACIFIC", "KATHERINE", "NSCLC", "NCCN-NSCL", "LAURA", "MESO_PLEURAL"], _LU_FORBIDDEN),
    _c("LU-07", "Lung", "Lung (NSCLC)", "cT2N1M1b", "palliative", ["EGFR exon 19 del"],
       "EGFR+ Stage IV Oligometastatic NSCLC",
       "55-year-old never-smoker with EGFR exon 19 deletion Stage IV lung adenocarcinoma and 2 oligometastatic bone/adrenal lesions on osimertinib, local consolidative SBRT.",
       ["PACIFIC", "KATHERINE", "MESO_PLEURAL", "SCLC", "ADRIATIC", "CONVERT"], _LU_FORBIDDEN),

    # --- Prostate (7) ---
    _c("PR-01", "Prostate", "Prostate", "cT1cN0M0", "definitive", ["GG1", "PSA 6.2"],
       "Low-Risk Localized Prostate",
       "64-year-old with low-risk localized prostate adenocarcinoma, cT1c, Gleason 3+3 (GG1), PSA 6.2 ng/mL, active surveillance vs SBRT.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-02", "Prostate", "Prostate", "cT2aN0M0", "definitive", ["GG2", "PSA 8.4"],
       "Favorable Intermediate-Risk Prostate",
       "66-year-old with favorable intermediate-risk prostate cancer, cT2a, Gleason 3+4 (GG2), PSA 8.4 ng/mL, moderate hypofractionation 60 Gy/20#.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-03", "Prostate", "Prostate", "cT2bN0M0", "definitive", ["GG3", "PSA 14.2"],
       "Unfavorable Intermediate-Risk Prostate SBRT",
       "68-year-old with unfavorable intermediate-risk prostate adenocarcinoma, cT2b, Gleason 4+3 (GG3), PSA 14.2, SBRT 36.25-40 Gy/5# + 4-6 mo ADT.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-04", "Prostate", "Prostate", "cT3aN0M0", "definitive", ["GG4", "PSA 28"],
       "High-Risk Localized Prostate + Long-Term ADT",
       "70-year-old with high-risk localized prostate cancer, cT3a, Gleason 4+4 (GG4), PSA 28 ng/mL, pelvic/prostate EBRT + brachytherapy boost (ASCENDE-RT) + 24 mo ADT.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-05", "Prostate", "Prostate", "cT3bN1M0", "definitive", ["GG5", "PSA 35"],
       "Node-Positive Prostate + Abiraterone",
       "65-year-old with cT3bN1M0 GG5 prostate cancer, PSA 35 ng/mL, pelvic nodal + prostate RT with ADT + 2 years abiraterone (STAMPEDE M0).",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-06", "Prostate", "Prostate", "pT3aN0", "salvage", ["PSA 0.35"],
       "Post-Prostatectomy Biochemical Recurrence Salvage RT",
       "67-year-old status post radical prostatectomy for pT3aN0 R1 adenocarcinoma, PSA rising to 0.35 ng/mL, prostate bed salvage RT + short-term ADT.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),
    _c("PR-07", "Prostate", "Prostate", "cT3aN1M1b", "definitive", ["PSA 48", "low-volume M1"],
       "Low-Volume De Novo M1 Prostate (STAMPEDE-RT)",
       "69-year-old with de novo low-volume metastatic hormone-sensitive prostate cancer (2 bone mets), ADT + ARPI + prostate primary RT per STAMPEDE Arm H.",
       ["KATHERINE", "PACIFIC"], _PR_FORBIDDEN),

    # --- Gynecologic (6) ---
    _c("GY-01", "Gynecologic", "Cervix", "FIGO IIB", "definitive", ["HPV+"],
       "Locally Advanced Cervix IIB CRT + Brachytherapy",
       "48-year-old with FIGO Stage IIB squamous cell carcinoma of the cervix, pelvic EBRT 45 Gy/25# + weekly cisplatin + MRI-guided IGABT (EMBRACE-II).",
       ["KATHERINE", "PACIFIC"], _GY_FORBIDDEN),
    _c("GY-02", "Gynecologic", "Cervix", "FIGO IIIC1", "definitive", ["PD-L1+"],
       "Locally Advanced Cervix IIIC1 (KEYNOTE-A18)",
       "45-year-old with FIGO IIIC1 cervical carcinoma with positive pelvic nodes, EBRT + weekly cisplatin + pembrolizumab (KEYNOTE-A18) + brachytherapy.",
       ["KATHERINE", "PACIFIC"], _GY_FORBIDDEN),
    _c("GY-03", "Gynecologic", "Cervix", "pT1b2pN1", "adjuvant", ["positive margin"],
       "Post-op High-Risk Cervix (Peters)",
       "41-year-old status post radical hysterectomy for cervical adenocarcinoma, pT1b2pN1 with positive parametrial margin, adjuvant pelvic CRT.",
       ["KATHERINE", "PACIFIC"], _GY_FORBIDDEN),
    _c("GY-04", "Gynecologic", "Endometrium", "FIGO IB", "adjuvant", ["LVSI-"],
       "Endometrial High-Intermediate Risk (PORTEC-2)",
       "64-year-old status post TAH/BSO for Grade 2 endometrioid endometrial cancer, >50% myometrial invasion (FIGO IB), vaginal cuff brachytherapy.",
       ["KATHERINE", "PACIFIC", "KEYNOTE-A18", "EMBRACE"], _GY_FORBIDDEN),
    _c("GY-05", "Gynecologic", "Endometrium", "FIGO IIIA", "adjuvant", ["p53abn"],
       "High-Risk Serous Endometrial (PORTEC-3)",
       "66-year-old with FIGO IIIA uterine serous carcinoma p53-abnormal post-staging surgery, adjuvant chemoradiation (PORTEC-3).",
       ["KATHERINE", "PACIFIC", "KEYNOTE-A18", "EMBRACE"], _GY_FORBIDDEN),
    _c("GY-06", "Gynecologic", "Vulva", "cT2N1M0", "definitive", [],
       "Locally Advanced Vulvar SCC",
       "68-year-old with locally advanced vulvar squamous cell carcinoma involving lower urethra with ipsilateral inguinal node, definitive CRT.",
       ["KATHERINE", "PACIFIC", "KEYNOTE-A18", "EMBRACE"], _GY_FORBIDDEN),

    # --- GI / Colorectal (8) ---
    _c("GI-01", "GI / Colorectal", "Rectum", "cT3bN1M0", "neoadjuvant", ["pMMR"],
       "Locally Advanced Rectal T3N1 TNT",
       "57-year-old with mid-rectal adenocarcinoma 6 cm from anal verge, cT3bN1M0, pMMR, total neoadjuvant therapy (RAPIDO / PRODIGE-23).",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-02", "GI / Colorectal", "Rectum", "cT3aN0M0", "definitive", ["pMMR"],
       "Distal Rectal Organ Preservation (OPRA)",
       "59-year-old with distal rectal adenocarcinoma 2.5 cm from anal verge, cT3aN0M0, TNT with LCCRT + consolidation chemo for watch-and-wait (OPRA).",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-03", "GI / Colorectal", "Esophagus", "cT3N1M0", "neoadjuvant", [],
       "Esophageal Adenocarcinoma GEJ (CROSS)",
       "62-year-old with distal esophageal/GEJ adenocarcinoma cT3N1M0, neoadjuvant carboplatin/paclitaxel + 41.4 Gy/23# (CROSS) followed by esophagectomy.",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-04", "GI / Colorectal", "Esophagus", "cT3N1M0", "neoadjuvant", [],
       "Esophageal SCC (CROSS / CheckMate-577)",
       "60-year-old with mid-thoracic esophageal squamous cell carcinoma cT3N1M0, neoadjuvant CRT (CROSS) with residual pathology -> adjuvant nivolumab (CheckMate-577).",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-05", "GI / Colorectal", "Anal Canal", "cT2N1aM0", "definitive", ["HPV+"],
       "Anal Canal SCC (ACT-II)",
       "58-year-old with cT2N1aM0 anal canal squamous cell carcinoma, definitive IMRT 50.4-54 Gy with 5-FU and mitomycin C (ACT-II).",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-06", "GI / Colorectal", "Pancreas", "cT3N0M0", "neoadjuvant", [],
       "Borderline Resectable Pancreas",
       "63-year-old with borderline resectable pancreatic head adenocarcinoma abutting SMV/PV, neoadjuvant FOLFIRINOX followed by SBRT/CRT.",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-07", "GI / Colorectal", "Pancreas", "pT2N1M0", "adjuvant", [],
       "Resected Pancreas Adjuvant (PRODIGE-24)",
       "61-year-old status post Whipple resection for pT2N1M0 pancreatic ductal adenocarcinoma, adjuvant modified FOLFIRINOX (PRODIGE-24).",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),
    _c("GI-08", "GI / Colorectal", "Liver (HCC)", "cT2N0M0", "definitive", ["Child-Pugh A"],
       "Unresectable HCC SBRT",
       "67-year-old with Child-Pugh A cirrhosis and solitary 3.8 cm unresectable hepatocellular carcinoma unsuitable for RFA, liver SBRT 45-50 Gy/5#.",
       ["KATHERINE", "PACIFIC"], _GI_FORBIDDEN),

    # --- CNS (6) ---
    _c("CN-01", "CNS", "Brain (Glioblastoma)", "WHO Grade 4", "adjuvant", ["MGMT-methylated", "IDH-wt"],
       "GBM MGMT-Methylated (Stupp)",
       "56-year-old status post maximal safe resection of MGMT-methylated IDH-wildtype glioblastoma, 60 Gy/30# + concurrent/adjuvant temozolomide (Stupp).",
       ["KATHERINE", "PACIFIC"], _CN_FORBIDDEN),
    _c("CN-02", "CNS", "Brain (Glioblastoma)", "WHO Grade 4", "adjuvant", ["MGMT-unmethylated", "IDH-wt"],
       "GBM MGMT-Unmethylated Elderly",
       "75-year-old ECOG 1 post-biopsy/resection of MGMT-unmethylated glioblastoma, hypofractionated RT 40.05 Gy/15# +/- temozolomide.",
       ["KATHERINE", "PACIFIC"], _CN_FORBIDDEN),
    _c("CN-03", "CNS", "Brain (Glioma)", "WHO Grade 2", "adjuvant", ["IDH-mutant", "1p19q-intact"],
       "IDH-Mutant Grade 2 Glioma (RTOG-9802)",
       "39-year-old status post subtotal resection of IDH1-mutant astrocytoma WHO Grade 2, 54 Gy/30# + adjuvant PCV/TMZ (RTOG-9802).",
       ["KATHERINE", "PACIFIC", "STUPP", "PED_CNS"], _CN_FORBIDDEN),
    _c("CN-04", "CNS", "Brain (Metastases)", "Oligometastatic", "definitive", [],
       "1-3 Brain Metastases SRS",
       "58-year-old with 2 intact brain metastases (1.4 cm and 1.8 cm) from controlled primary, treated with stereotactic radiosurgery (SRS).",
       ["KATHERINE", "PACIFIC", "STUPP", "PED_CNS"], _CN_FORBIDDEN),
    _c("CN-05", "CNS", "Brain (Meningioma)", "WHO Grade 2", "adjuvant", [],
       "WHO Grade 2 Atypical Meningioma",
       "52-year-old status post Simpson Grade II resection of WHO Grade 2 atypical meningioma, adjuvant fractionated RT 54-60 Gy.",
       ["KATHERINE", "PACIFIC", "STUPP", "PED_CNS"], _CN_FORBIDDEN),
    _c("CN-06", "CNS", "Spine", "Oligometastatic", "palliative", [],
       "Spinal Metastasis SBRT",
       "61-year-old with painful T8 vertebral metastasis (Bilsky 1b, SINS 7) without cord compression, spine SBRT 24 Gy/2#.",
       ["KATHERINE", "PACIFIC", "STUPP", "PED_CNS"], _CN_FORBIDDEN),

    # --- Bladder (3) ---
    _c("BL-01", "Bladder", "Bladder", "cT2N0M0", "definitive", [],
       "MIBC T2N0M0 Trimodality (BC2001)",
       "68-year-old with cT2N0M0 muscle-invasive urothelial carcinoma of the bladder post-maximal TURBT, trimodality bladder preservation (BC2001).",
       ["KATHERINE", "PACIFIC"], _BL_FORBIDDEN),
    _c("BL-02", "Bladder", "Bladder", "cT3N0M0", "definitive", [],
       "MIBC T3N0M0 Cisplatin-Unfit",
       "76-year-old with cT3N0M0 MIBC, CrCl 38 mL/min (cisplatin-ineligible), bladder-sparing RT with 5-FU/mitomycin or carbogen/nicotinamide.",
       ["KATHERINE", "PACIFIC"], _BL_FORBIDDEN),
    _c("BL-03", "Bladder", "Bladder", "pT3N1M0", "adjuvant", [],
       "Post-Cystectomy High-Risk pT3N1 Bladder",
       "66-year-old status post radical cystectomy with pT3N1 urothelial carcinoma and focal positive soft-tissue margin, adjuvant pelvic RT.",
       ["KATHERINE", "PACIFIC"], _BL_FORBIDDEN),

    # --- Rare RadOnc Subsites (11, require_passage=False) ---
    _c("RA-01", "Rare Subsites", "Extremity Soft-Tissue Sarcoma", "cT2N0M0", "neoadjuvant", [],
       "Extremity STS Pre-op RT",
       "52-year-old with high-grade 7 cm deep thigh myxofibrosarcoma, pre-operative IMRT 50 Gy/25# prior to limb-sparing resection.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-02", "Rare Subsites", "Extremity Soft-Tissue Sarcoma", "pT2N0M0", "adjuvant", ["close margin"],
       "Extremity STS Post-op RT",
       "49-year-old status post resection of deep forearm synovial sarcoma with 1 mm margin, post-operative RT 60-66 Gy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-03", "Rare Subsites", "Hodgkin Lymphoma", "Stage IIA", "definitive", ["EBV-"],
       "Early-Stage Hodgkin Lymphoma ISRT",
       "28-year-old with Stage IIA favorable classical Hodgkin lymphoma post 2 cycles ABVD with Deauville 2 PET, 20 Gy involved-site RT (ISRT).",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-04", "Rare Subsites", "Skin (Merkel Cell Carcinoma)", "cT2N1M0", "adjuvant", ["MCPyV+"],
       "Merkel Cell Carcinoma Post-op RT",
       "73-year-old with resected cheek Merkel cell carcinoma and positive SLNB, adjuvant primary site + regional nodal RT 50-56 Gy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-05", "Rare Subsites", "Salivary Gland (Parotid ACC)", "pT3N0M0", "adjuvant", ["PNI+"],
       "Salivary Gland ACC with Perineural Invasion",
       "54-year-old status post parotidectomy for adenoid cystic carcinoma with named-nerve PNI, adjuvant RT 60-66 Gy covering skull base nerve pathway.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-06", "Rare Subsites", "Thymus (Thymoma)", "Masaoka-Koga III", "adjuvant", [],
       "Masaoka-Koga Stage III Thymoma Post-op RT",
       "51-year-old status post resection of Masaoka-Koga Stage III B2 thymoma with microscopic pericardial invasion, adjuvant mediastinal RT 50 Gy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-07", "Rare Subsites", "Pediatric CNS (Medulloblastoma)", "Average-Risk", "adjuvant", ["WNT/SHH"],
       "Pediatric Medulloblastoma Craniospinal Irradiation",
       "8-year-old status post gross total resection of average-risk medulloblastoma, CSI 23.4 Gy + posterior fossa/tumor bed boost to 54 Gy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-08", "Rare Subsites", "Pediatric Kidney (Wilms Tumor)", "Stage III", "adjuvant", ["favorable histology"],
       "Pediatric Wilms Tumor Flank RT",
       "4-year-old with Stage III favorable-histology Wilms tumor (microscopic residual/spill), flank RT 10.8 Gy + chemotherapy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-09", "Rare Subsites", "Eye (Uveal Melanoma)", "Medium", "definitive", [],
       "Uveal Melanoma Plaque Brachytherapy",
       "61-year-old with medium-sized choroidal uveal melanoma (height 5.5 mm), COMS I-125 episcleral plaque brachytherapy 85 Gy to apex.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-10", "Rare Subsites", "Retroperitoneum (Sarcoma)", "cT3N0M0", "neoadjuvant", [],
       "Retroperitoneal Sarcoma Pre-op RT",
       "59-year-old with primary retroperitoneal dedifferentiated liposarcoma, evaluated for pre-operative RT (STRASS context) vs surgery alone.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
    _c("RA-11", "Rare Subsites", "Skin (Cutaneous SCC)", "pT3N0M0", "adjuvant", ["PNI+"],
       "Cutaneous SCC High-Risk with PNI",
       "77-year-old status post excision of temple cutaneous SCC with extensive perineural invasion, adjuvant RT 60 Gy.",
       ["KATHERINE"], _RA_FORBIDDEN, require_passage=False),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Pan-Site Clinical Case Matrix Stress Test")
    parser.add_argument("--live-sync", action="store_true", help="Run live 4-API smoke sync for prostate")
    args = parser.parse_args()

    t0 = time.perf_counter()
    rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    by_site_group: dict[str, dict[str, Any]] = defaultdict(lambda: {"passed": 0, "total": 0, "zero_passage": 0})
    by_role: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "total": 0})
    zero_passage_cases: list[str] = []
    live_sync_result: dict[str, Any] | None = None

    with tempfile.TemporaryDirectory() as tmpdir:
        run_store.DB_PATH = Path(tmpdir) / "evidence_case_matrix.sqlite3"
        ev_store.seed_curated_landmark_trials()
        engine = get_evidence_retrieval_engine()

        for c in CASES:
            case_has_any_passage = False
            synth = SyntheticCase.model_validate({
                "scenario_title": c["scenario_title"],
                "primary_site": c["primary_site"],
                "case_summary": c["case_summary"],
            })
            site_regexes = [
                (kw, re.compile(r"\b" + re.escape(kw) + r"\b", re.IGNORECASE))
                for kw in c["forbidden_title_sites"]
            ]

            for role_id in ROLES:
                passages = engine.retrieve_evidence_for_role(role_id, synth, limit=3)
                if passages:
                    case_has_any_passage = True
                reasons: list[str] = []

                if c["require_passage"] and not passages:
                    reasons.append("No passages retrieved for required core site")

                for p in passages:
                    for kw, rx in site_regexes:
                        if rx.search(p.title) or rx.search(p.source_id):
                            reasons.append(f"Cross-site leak ({kw}) in {p.source_id}: {p.title}")
                    for substr in c["forbidden_source_substrings"]:
                        sub_rx = re.compile(r"(?<![A-Z0-9])" + re.escape(substr.upper()))
                        if sub_rx.search(p.source_id.upper()) or sub_rx.search(p.title.upper()):
                            reasons.append(f"Biomarker/setting gate violation ({substr}) in {p.source_id}")

                if passages:
                    citation_text = " ".join(f"[source_id: {p.source_id}]" for p in passages)
                    gate = verify_citations_against_grid(citation_text)
                    if gate["verification_rate"] != 1.0 or gate["hallucination_flags"]:
                        reasons.append(f"Citation gate failed: {gate['hallucination_flags']}")

                ok = len(reasons) == 0
                src_ids = [p.source_id for p in passages]
                row = {
                    "case_id": c["case_id"],
                    "site_group": c["site_group"],
                    "primary_site": c["primary_site"],
                    "stage": c["stage"],
                    "role_id": role_id,
                    "passed": ok,
                    "detail": "; ".join(reasons),
                    "retrieved_source_ids": src_ids,
                }
                rows.append(row)
                by_site_group[c["site_group"]]["total"] += 1
                by_role[role_id]["total"] += 1
                if ok:
                    by_site_group[c["site_group"]]["passed"] += 1
                    by_role[role_id]["passed"] += 1
                else:
                    failures.append({
                        "case_id": c["case_id"],
                        "site_group": c["site_group"],
                        "role_id": role_id,
                        "passed": False,
                        "detail": row["detail"],
                        "retrieved_source_ids": "|".join(src_ids),
                    })

            if not case_has_any_passage:
                zero_passage_cases.append(f"{c['case_id']} ({c['site_group']}: {c['scenario_title']})")
                by_site_group[c["site_group"]]["zero_passage"] += 1

        if args.live_sync:
            try:
                live_sync_result = sync_evidence(disease_site="prostate", max_per_provider=3)
            except Exception as exc:
                live_sync_result = {"status": "error", "error": str(exc)}

    elapsed_s = round(time.perf_counter() - t0, 3)
    passed_count = sum(1 for r in rows if r["passed"])
    failed_count = len(rows) - passed_count

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = EXPORT_DIR / "evidence_case_matrix_report.json"
    fail_path = EXPORT_DIR / "evidence_case_matrix_failures.csv"

    report = {
        "total_cases": len(CASES),
        "total_evaluations": len(rows),
        "passed": passed_count,
        "failed": failed_count,
        "elapsed_s": elapsed_s,
        "by_site_group": dict(by_site_group),
        "by_role": dict(by_role),
        "zero_passage_cases": zero_passage_cases,
        "live_sync_result": live_sync_result,
        "rows": rows,
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    with fail_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["case_id", "site_group", "role_id", "passed", "detail", "retrieved_source_ids"],
        )
        w.writeheader()
        w.writerows(failures)

    pct = (passed_count / len(rows) * 100.0) if rows else 0.0
    print(f"\n=== CLINICAL CASE MATRIX STRESS TEST: {passed_count}/{len(rows)} ({pct:.2f}%) across {len(CASES)} cases in {elapsed_s}s ===")
    for sg in sorted(by_site_group):
        d = by_site_group[sg]
        print(f"  - {sg:20s}: {d['passed']:3d}/{d['total']:3d} passed | zero-passage cases: {d['zero_passage']}")
    if zero_passage_cases:
        print(f"  Zero-passage cases ({len(zero_passage_cases)}): {', '.join(zero_passage_cases)}")
    if live_sync_result is not None:
        print(f"\nLive-Sync (prostate, max_per_provider=3): status={live_sync_result.get('status')}, fetched={live_sync_result.get('items_fetched')}, upserted={live_sync_result.get('items_upserted')}")
        for pr in live_sync_result.get("provider_results") or []:
            print(f"  * {pr.get('provider'):15s}: status={pr.get('status')} fetched={pr.get('fetched')} upserted={pr.get('upserted')} err={pr.get('error')}")
    print(f"\nExported: {report_path}\n          {fail_path} ({len(failures)} failures)")


if __name__ == "__main__":
    main()
