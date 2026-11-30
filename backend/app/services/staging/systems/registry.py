"""Explicit Pan-Oncology Site Router (Zero Silent Cross-Site Fallbacks)."""
from __future__ import annotations

import re

from app.schemas import SyntheticCase
from app.services.staging.feature_extractor import StagingFeaturePayload, collect_case_text
from app.services.staging.systems.base import SiteStagingResult
from app.services.staging.systems.breast import stage_breast
from app.services.staging.systems.cns_heme_other import stage_cns_heme_other
from app.services.staging.systems.gi import stage_gi
from app.services.staging.systems.gu import stage_gu
from app.services.staging.systems.gyn import stage_gyn
from app.services.staging.systems.head_and_neck import stage_head_and_neck
from app.services.staging.systems.thoracic import stage_thoracic


def detect_staging_site(site: str, histology: str, combined: str) -> str:
    """Explicitly detect canonical disease site key; return 'unmapped' if unrecognized."""
    s = f"{site} {histology}".lower()
    if any(k in s for k in ("breast", "ductal carcinoma", "lobular carcinoma", "dcis")):
        return "breast"
    if re.search(r"\b(?:small\s+cell\s+lung|sclc)\b", s):
        return "lung_sclc"
    if re.search(r"\b(?:lung|nsclc|bronchogenic|pulmonary\s+adenocarcinoma|pulmonary\s+squamous)\b", s):
        return "lung_nsclc"
    if any(k in s for k in ("oropharynx", "tonsil", "base of tongue", "hypopharynx", "nasopharynx", "larynx", "glott", "oral cavity", "oral tongue", "buccal", "salivary", "parotid", "head and neck", "head & neck")):
        return "head_and_neck"
    if any(k in s for k in ("hepatocellular", "hcc", "cholangiocarcinoma", "liver")):
        return "hcc"
    if any(k in s for k in ("anal", "anus")):
        return "anal"
    if any(k in s for k in ("rectum", "rectal", "colon", "colorectal", "sigmoid")):
        return "colorectal"
    if "esophag" in s:
        return "esophagus"
    if any(k in s for k in ("gastric", "stomach")):
        return "gastric"
    if "pancrea" in s:
        return "pancreas"
    if "prostate" in s:
        return "prostate"
    if any(k in s for k in ("bladder", "urothelial")):
        return "bladder"
    if any(k in s for k in ("kidney", "renal cell", "rcc")):
        return "kidney"
    if any(k in s for k in ("testis", "testicular", "seminoma")):
        return "testis"
    if re.search(r"\b(?:cervix|cervical)\b", s):
        return "cervix"
    if re.search(r"\b(?:endometri\w*|uterine|uterus)\b", s):
        return "endometrium"
    if re.search(r"\bvulva\w*\b", s):
        return "vulva"
    if re.search(r"\bvagina\b", s):
        return "vagina"
    if re.search(r"\bovar\w*\b", s):
        return "ovary"
    if any(k in s for k in ("glioma", "glioblastoma", "gbm", "astrocytoma", "oligodendroglioma", "brain", "cns")):
        return "cns"
    if any(k in s for k in ("lymphoma", "hodgkin", "dlbcl")):
        return "lymphoma"
    if "myeloma" in s:
        return "myeloma"
    if "melanoma" in s:
        return "melanoma"
    if any(k in s for k in ("soft-tissue sarcoma", "soft tissue sarcoma", "liposarcoma", "leiomyosarcoma", "synovial sarcoma", "undifferentiated pleomorphic sarcoma")):
        return "sarcoma"
    if "thyroid" in s:
        return "thyroid"
    return "unmapped"


def run_site_staging(case: SyntheticCase, features: StagingFeaturePayload) -> SiteStagingResult:
    """Route explicitly to the matching deterministic staging module or return 'unmapped'."""
    site, _, _, _, combined = collect_case_text(case)
    hist = (getattr(case, "histology", None) or "").lower()
    site_key = detect_staging_site(site, hist, combined)

    if site_key == "unmapped":
        return SiteStagingResult(
            status="unmapped",
            site_key="unmapped",
            applicable_system="Unmapped Primary Site (No Deterministic TNM Table)",
            t=None,
            n=None,
            m=None,
            stage_group=None,
            label="Unmapped — Manual Staging Confirmation Required",
            rule_citation="Zero-fallback safety rule",
            correlation_notes=[
                "Primary site is not mapped to a deterministic TNM table; no cross-site fallback rules were applied."
            ],
        )

    if site_key == "breast":
        return stage_breast(case, features)
    if site_key in ("lung_nsclc", "lung_sclc"):
        return stage_thoracic(case, features, is_sclc=(site_key == "lung_sclc"))
    if site_key == "head_and_neck":
        return stage_head_and_neck(case, features)
    if site_key in ("colorectal", "anal", "esophagus", "gastric", "pancreas", "hcc"):
        return stage_gi(case, features, site_key)
    if site_key in ("prostate", "bladder", "kidney", "testis"):
        return stage_gu(case, features, site_key)
    if site_key in ("cervix", "endometrium", "vulva", "vagina", "ovary"):
        return stage_gyn(case, features, site_key)
    return stage_cns_heme_other(case, features, site_key)
