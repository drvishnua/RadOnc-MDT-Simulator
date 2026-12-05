"""Hybrid LLM + Negation-Aware Deterministic Feature Extractor for STG-00.

Extracts ONLY explicitly documented clinical, imaging, and pathology facts into
a strict Pydantic StagingFeaturePayload. Never computes final TNM/FIGO/WHO/Lugano
stage groups; all staging math runs in deterministic Python modules.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas import SyntheticCase
from app.services.staging.clinical_normalizer import normalize_clinical_text

logger = logging.getLogger(__name__)


class StagingBiomarkers(BaseModel):
    """Explicitly documented tumor biomarkers and host/staging factors."""

    er: Literal["positive", "negative", "not_reported"] = "not_reported"
    pr: Literal["positive", "negative", "not_reported"] = "not_reported"
    her2: Literal["positive", "negative", "equivocal", "not_reported"] = "not_reported"
    grade: Literal["G1", "G2", "G3", "G4", "not_reported"] = "not_reported"
    p16_hpv: Literal["positive", "negative", "not_reported"] = "not_reported"
    ebv: Literal["positive", "negative", "not_reported"] = "not_reported"
    psa: float | None = None
    gleason_grade_group: int | None = None
    idh: Literal["mutant", "wildtype", "not_reported"] = "not_reported"
    codeletion_1p19q: Literal["codeleted", "intact", "not_reported"] = "not_reported"
    mgmt: Literal["methylated", "unmethylated", "not_reported"] = "not_reported"
    pole_mut: Literal["mutated", "wildtype", "not_reported"] = "not_reported"
    mmr_status: Literal["dmmr_msi_h", "pmmr_mss", "not_reported"] = "not_reported"
    p53_abn: Literal["abnormal", "wildtype", "not_reported"] = "not_reported"
    b_symptoms: Literal["present", "absent", "not_reported"] = "not_reported"
    bulky_disease: bool | None = None
    child_pugh: Literal["A", "B", "C", "not_reported"] = "not_reported"
    ecog: int | None = None
    ldh: Literal["elevated", "normal", "not_reported"] = "not_reported"
    beta2_microglobulin: Literal["high", "intermediate", "low", "not_reported"] = "not_reported"
    albumin: Literal["low", "normal", "not_reported"] = "not_reported"
    high_risk_fish: Literal["present", "absent", "not_reported"] = "not_reported"
    afp_hcg_ldh_s_stage: Literal["S0", "S1", "S2", "S3", "not_reported"] = "not_reported"
    mrf_status: Literal["involved", "threatened", "clear", "not_reported"] = "not_reported"
    emvi_status: Literal["positive", "negative", "not_reported"] = "not_reported"
    age_years: int | None = None


class StagingFeaturePayload(BaseModel):
    """Structured clinical, imaging, and pathology facts extracted for deterministic staging."""

    primary_site: str | None = None
    subsite: str | None = None
    histology: str | None = None
    tumor_size_cm: float | None = None
    depth_of_invasion_mm: float | None = None
    local_invasion_flags: list[str] = Field(default_factory=list)
    nodal_positive: bool | None = None
    nodal_count: int | None = None
    nodal_max_cm: float | None = None
    nodal_laterality: Literal["ipsilateral", "contralateral", "bilateral", "not_reported"] = "not_reported"
    nodal_stations: list[str] = Field(default_factory=list)
    extranodal_extension: bool | None = None
    distant_metastasis: bool | None = None
    metastatic_sites: list[str] = Field(default_factory=list)
    prior_treatment_context: Literal[
        "treatment_naive", "post_surgery", "post_neoadjuvant", "recurrent", "not_reported"
    ] = "not_reported"
    biomarkers: StagingBiomarkers = Field(default_factory=StagingBiomarkers)
    workup_completed: dict[str, bool] = Field(default_factory=dict)


def collect_case_text(case: SyntheticCase) -> tuple[str, str, str, str, str]:
    """Return (site, summary, imaging, pathology, combined_text) lowercased after non-destructive normalization."""
    site = (case.primary_site or "").strip().lower()
    summary = normalize_clinical_text(case.case_summary or "", site_hint=case.primary_site).normalized_text.strip().lower()
    imaging = normalize_clinical_text(case.imaging_summary or "", site_hint=case.primary_site).normalized_text.strip().lower()
    pathology = normalize_clinical_text(case.pathology_summary or "", site_hint=case.primary_site).normalized_text.strip().lower()
    inv_parts = [str(item) for item in (case.relevant_investigations or []) if item]
    for rec in getattr(case, "investigation_records", None) or []:
        if isinstance(rec, dict):
            parts = [rec.get("test_name"), rec.get("title"), rec.get("summary"), rec.get("findings"), rec.get("result")]
        else:
            parts = [
                getattr(rec, "test_name", None),
                getattr(rec, "title", None),
                getattr(rec, "summary", None),
                getattr(rec, "findings", None),
                getattr(rec, "result", None),
            ]
        joined = " ".join(str(p) for p in parts if p)
        if joined:
            inv_parts.append(joined)
    investigations = normalize_clinical_text(" ".join(inv_parts), site_hint=case.primary_site).normalized_text.lower()
    combined = f"{summary} {imaging} {pathology} {investigations}".strip()
    return site, summary, imaging, pathology, combined


def extract_tumor_size_cm(text: str) -> float | None:
    """Extract primary tumor size in cm (converting mm to cm) while ignoring nodal sizes."""
    if not text:
        return None
    cleaned = re.sub(
        r"(?:\b\d{1,4}(?:\.\d{1,3})?|\.\d{1,3})\s{0,3}(?:cm|mm)?\s{0,3}(?:node|nodes|lymph\s+node|adenopathy|level\s+[ivx1-6]+|station)",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:node|nodes|lymph\s+node|adenopathy|largest)(?:\s+(?:measuring|is|of)|:)?\s*(?:up\s+to\s+)?(?:\d+(?:\.\d{1,3})?)\s{0,3}(?:cm|mm)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b\d+(?:\.\d{1,3})?\s{0,3}(?:cm|mm)\s+(?:from|above|below|to)\s+(?:the\s+)?(?:anal\s+verge|dentate\s+line|carina|vocal\s+cord|midline|margin)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    for m_dim in re.finditer(
        r"(\d+\.?\d*)\s*[x×]\s*(\d+\.?\d*)(?:\s*[x×]\s*(\d+\.?\d*))?\s*cm\b",
        cleaned,
        re.IGNORECASE,
    ):
        dims = [float(g) for g in m_dim.groups() if g is not None]
        val = max(dims)
        if 0.1 <= val <= 40.0:
            return val
    for pat in (
        r"(?:primary\s+(?:tumor|mass|lesion)\s*(?:measuring|size|is|of|:)?\s*)(\d+\.?\d*)\s*cm",
        r"(\d+\.?\d*)\s*cm\s*(?:primary|tumor|mass|lesion|carcinoma|adenocarcinoma|scc)",
        r"(\d+\.?\d*)\s*cm\b",
    ):
        m = re.search(pat, cleaned, re.IGNORECASE)
        if m:
            try:
                val = float(m.group(1))
                if 0.1 <= val <= 40.0:
                    return val
            except ValueError:
                pass
    m_mm = re.search(r"(\d+(?:\.\d{1,3})?)\s{0,3}mm\s+(?:primary|tumor|mass|lesion)", cleaned, re.IGNORECASE)
    if m_mm:
        try:
            val = round(float(m_mm.group(1)) / 10.0, 2)
            if 0.05 <= val <= 40.0:
                return val
        except ValueError:
            pass
    return None


def extract_doi_mm(text: str) -> float | None:
    """Extract oral cavity / mucosal depth of invasion (DOI) in mm."""
    if not text:
        return None
    for pat in (
        r"(?:depth\s+of\s+invasion|doi)\s*(?:of|is|:|=)?\s*(\d+\.?\d*)\s*mm",
        r"(\d+\.?\d*)\s*mm\s*(?:depth\s+of\s+invasion|doi)",
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return None


def _extract_nodal_details(text: str, primary_laterality: str) -> dict[str, Any]:
    """Negation-aware nodal extractor preserving regional positivity when higher stations are negated."""
    if not text:
        return {
            "involved": None,
            "count": None,
            "max_size_cm": None,
            "laterality": "not_reported",
            "stations": [],
            "ene": None,
        }

    # Positive regional nodal evidence
    pos_patterns = (
        r"\b(?:ipsilateral|regional|mediastinal|mesorectal|perirectal|retroperitoneal|pelvic|hilar|supraclavicular|para[\s\-]?aortic|level\s+[ivx1-6]+|axillary|cervical|inguinal)\s+(?:lymph\s+nodes?|lymphadenopathy|adenopathy|nodes?)\b",
        r"\b(?:ebus-tbna\s+proven|biopsy-proven|fna-proven|pathologically\s+proven|fdg-avid|suspicious|enlarged|bulky)\s+(?:[a-z0-9\-\s]{0,30})\b(?:nodes?|lymphadenopathy|adenopathy)\b",
        r"\bstations?\s+[0-9lr,\s]+(?:and\s+[0-9lr]+)?\b",
        r"\b\d+\s+(?:suspicious|positive|involved|enlarged|pathologic|ipsilateral|mesorectal)\s+(?:[a-z\-\s]{0,20})nodes?\b",
        r"\bnodal\s+metastas(?:is|es)\b",
        r"\bnode[\s\-]positive\b",
    )
    # Global nodal negations (true N0)
    global_neg_patterns = (
        r"\b(?:c|p|yc|yp|r)?N0\b",
        r"\b0/\d{1,3}\s*(?:positive\s+|involved\s+)?(?:[a-z]+\s+){0,2}(?:ln|lymph\s*nodes?|nodes?)(?:\s+positive)?\b",
        r"\b(?:slnb|sentinel\s+lymph\s+node(?:\s+biopsy)?)\s+negative\b",
        r"\bno\s+(?:axillary|mediastinal|cervical|pelvic|inguinal|regional)\s+(?:ln|lymph\s*nodes?)\b",
        r"\bno\s+(?:regional\s+or\s+distant\s+)?lymphadenopathy\b",
        r"\bno\s+(?:pelvic|axillary|cervical|mediastinal|regional)\s+(?:or\s+distant\s+)?(?:lymphadenopathy|nodal\s+(?:disease|metastas))\b",
        r"\b(?:no|without)\s+(?:regional\s+)?(?:nodal|lymphadenopathy)\s+(?:or|and)\s+(?:distant\s+)?metastas(?:is|es)\b",
        r"\bnegative\s+for\s+(?:[a-z\-]+\s+)*(?:lymphadenopathy|nodal\s+(?:disease|metastas)|lymph\s+nodes?)\b",
        r"\bno\s+pathologic(?:al)?\s+(?:or\s+enlarged\s+)?lymph\s+nodes?\b",
        r"\bnode[\s\-]negative\b",
        r"\bnegative\s+(?:sentinel\s+lymph\s+nodes?|slnb|axillary\s+nodes?|lymph\s+nodes?)\b",
    )
    # Strip explicit global nodal negations before checking positive regional nodal phrases
    stripped_for_pos = text
    for npat in global_neg_patterns:
        stripped_for_pos = re.sub(npat, " ", stripped_for_pos, flags=re.IGNORECASE)

    has_positive_regional = any(re.search(p, stripped_for_pos, re.IGNORECASE) for p in pos_patterns)
    # Station-specific negations only exclude higher stations, NOT already-documented regional nodes
    station_neg_patterns = (
        r"\bno\s+contralateral\s+(?:mediastinal\s+)?nodes?\b",
        r"\bno\s+para[\s\-]?aortic\s+nodes?\b",
        r"\bno\s+(?:palpable\s+|suspicious\s+|fdg-avid\s+)?supraclavicular\s+nodes?\b",
        r"\bno\s+lateral\s+pelvic\s+(?:sidewall\s+)?nodes?\b",
        r"\bno\s+distant\s+nodal\s+disease\b",
    )
    has_global_neg = any(re.search(p, text, re.IGNORECASE) for p in global_neg_patterns)
    has_station_neg = any(re.search(p, text, re.IGNORECASE) for p in station_neg_patterns)

    involved: bool | None
    if has_positive_regional:
        involved = True
    elif has_global_neg:
        involved = False
    elif has_station_neg and not has_positive_regional:
        involved = None
    elif re.search(r"\bno\s+(?:suspicious\s+)?(?:lymph\s+)?nodes?\b", text, re.IGNORECASE):
        involved = False
    else:
        involved = None

    count: int | None = None
    m_count = re.search(
        r"\b(\d+)\s+(?:(?:suspicious|positive|involved|enlarged|ipsilateral|mesorectal|axillary|regional|pelvic|inguinal|supraclavicular|cervical|mediastinal|retroperitoneal|para-aortic|pathologic|level\s+[ivx1-6]+)\s+){0,3}(?:lymph\s+)?nodes?\b",
        text,
        re.IGNORECASE,
    )
    if m_count:
        try:
            count = int(m_count.group(1))
        except ValueError:
            count = None

    max_size_cm: float | None = None
    for pat in (
        r"(?:largest|node|nodes|lymph\s+node)\s*(?:measuring|is|of|:)?\s*(\d+\.?\d*)\s*cm",
        r"(\d+\.?\d*)\s*cm\s*(?:lymph\s+node|node|adenopathy)",
    ):
        m_ns = re.search(pat, text, re.IGNORECASE)
        if m_ns:
            try:
                max_size_cm = float(m_ns.group(1))
                break
            except ValueError:
                pass

    # Laterality
    laterality: Literal["ipsilateral", "contralateral", "bilateral", "not_reported"] = "not_reported"
    if "bilateral" in text and "no bilateral" not in text:
        laterality = "bilateral"
    elif "contralateral" in text and not re.search(r"\bno\s+contralateral\b", text, re.IGNORECASE):
        laterality = "contralateral"
    elif "ipsilateral" in text or (involved is True and primary_laterality in ("left", "right")):
        laterality = "ipsilateral"

    # ENE
    ene: bool | None = None
    if re.search(
        r"\b(?:no|without|negative\s+for)\s+(?:definite\s+|clear\s+)?(?:radiographic\s+)?(?:extranodal\s+extension|ene|extracapsular\s+extension)\b",
        text,
        re.IGNORECASE,
    ):
        ene = False
    elif re.search(r"\b(?:extranodal\s+extension|ene\+|extracapsular\s+extension|ene\s+present)\b", text, re.IGNORECASE):
        ene = True

    stations: list[str] = []
    for st in re.findall(r"\b(?:station\s*\d+[lr]?|level\s*[ivx1-6]+[ab]?|4r|4l|7|10r|10l|para-aortic|mesorectal|pelvic|supraclavicular|internal\s+mammary)\b", text, re.IGNORECASE):
        norm = st.strip().lower()
        if norm not in stations:
            stations.append(norm)

    return {
        "involved": involved,
        "count": count,
        "max_size_cm": max_size_cm,
        "laterality": laterality,
        "stations": stations,
        "ene": ene,
    }


def _extract_metastasis_details(text: str) -> tuple[bool | None, list[str]]:
    if not text:
        return None, []
    neg_pats = (
        r"\bno\s+[^,.;\n]{1,60}?\bmetastas(?:is|es)\b",
        r"\bnegative\s+for\s+[^,.;\n]{1,60}?\bmetastas(?:is|es)\b",
        r"\b(?:distant\s+)?metastas(?:is|es)\s*(?::|is|=)?\s*(?:absent|none|negative|no|not\s+present)\b",
        r"\bm0\b",
        r"\b(?:c|p|yc|yp)?t[0-4][a-d]?n[0-3][a-c]?m0\b",
        r"\bnon[\s\-]?metastatic\b",
        r"\bdistant\s+organs?\s+(?:are\s+)?clear\b",
        r"\b(?:contrast\s+)?mri\s+brain\s+normal\b",
        r"\blungs?\s+clear\b",
    )
    pos_pats = (
        r"\bdistant\s+metastas(?:is|es)\b",
        r"\bmetastatic\s+(?:disease|lesions?|deposits?)\b",
        r"\b(?:bone|brain|liver|hepatic|lung|pulmonary|skin|adrenal|peritoneal)(?:\s+(?:and|or)\s+(?:bone|brain|liver|hepatic|lung|pulmonary|skin|adrenal|peritoneal))?\s+metastas(?:is|es)\b",
        r"\boligometastatic\b",
        r"\bm1[a-c]?\b",
    )
    has_neg = any(re.search(p, text, re.IGNORECASE) for p in neg_pats)
    # Strip negated phrases before checking positive metastasis
    stripped = text
    for p in neg_pats:
        stripped = re.sub(p, " ", stripped, flags=re.IGNORECASE)
    has_pos = any(re.search(p, stripped, re.IGNORECASE) for p in pos_pats)

    if has_pos:
        sites = [
            s
            for s in ("bone", "brain", "liver", "lung", "adrenal", "peritoneum", "pleura")
            if re.search(rf"\b{s}\s+metastas", stripped, re.IGNORECASE)
        ]
        return True, sites
    if has_neg:
        return False, []
    return None, []


def _extract_prior_treatment_context(case: SyntheticCase, combined: str) -> Literal[
    "treatment_naive", "post_surgery", "post_neoadjuvant", "recurrent", "not_reported"
]:
    prior_list = " ".join(getattr(case, "prior_treatment", None) or []).lower()
    blob = f"{prior_list} {combined}"
    if "recurrent" in blob or "recurrence" in blob:
        return "recurrent"

    # Strip planned/desired/negated neoadjuvant phrases ("wants TNT", "for neoadjuvant", "no prior ...")
    completed_nact_blob = re.sub(
        r"\b(?:wants?|desires?|planned|candidate\s+for|considered\s+for|for\s+upfront|no\s+prior)\b[^.;\n]{0,60}",
        " ",
        blob,
        flags=re.IGNORECASE,
    )
    has_completed_nact = bool(
        re.search(
            r"\b(?:completed\s+(?:neoadjuvant|ddac|paclitaxel|nact|nacrt|tnt)|post[\s\-]?neoadjuvant|after\s+neoadjuvant|following\s+neoadjuvant|neoadjuvant\s+(?:ddac|paclitaxel|chemotherapy)[^.;\n]{0,40}(?:followed\s+by|then))\b",
            completed_nact_blob,
            re.IGNORECASE,
        )
        or "neoadjuvant ddac" in prior_list
        or "neoadjuvant paclitaxel" in prior_list
        or "neoadjuvant chemotherapy" in prior_list
        or bool(re.search(r"\b(?:yp[tnc][0-4]|pcr|pathologic\s+complete\s+response)\b", completed_nact_blob, re.IGNORECASE))
    )
    if has_completed_nact:
        return "post_neoadjuvant"

    # Exclude diagnostic biopsies (TRUS biopsy, core biopsy, incisional/punch biopsy, FNAC/FNA) from surgical resection
    resection_blob = re.sub(
        r"\b(?:trus|core|punch|incisional|excisional|needle|diagnostic)\s+biops(?:y|ies)\b|\bfnac\b|\bfna\b",
        " ",
        blob,
        flags=re.IGNORECASE,
    )
    if any(
        k in resection_blob
        for k in (
            "resected", "post-op", "postoperative",
            "lumpectomy", "mastectomy", "colectomy", "prostatectomy", "hysterectomy",
            "resection completed", "wide local excision", "total abdominal hysterectomy",
            "low anterior resection", "abdominoperineal resection", "modified radical mastectomy",
            "breast-conserving surgery", "glossectomy",
        )
    ) and "biopsy only" not in blob and "no prior surgery" not in blob:
        return "post_surgery"
    if any(k in blob for k in ("treatment-naive", "treatment naive", "biopsy only", "no prior treatment", "no prior surgery", "no prior radiotherapy", "untreated", "trus biopsy")):
        return "treatment_naive"
    return "not_reported"


def _extract_biomarkers(case: SyntheticCase, combined: str) -> StagingBiomarkers:
    hist = (getattr(case, "histology", None) or "").lower()
    grade_field = (getattr(case, "histological_grade", None) or "").lower()
    blob = f"{hist} {grade_field} {combined}"

    er: Literal["positive", "negative", "not_reported"] = "not_reported"
    if re.search(r"\b(?:er|estrogen\s+receptor)\b[^.;,\n]{0,25}\b(?:positive|pos)\b|(?<![a-z])er\+(?=[\s,;:/\)]|$)", blob) or "hr-positive" in blob:
        er = "positive"
    elif re.search(r"\b(?:er|estrogen\s+receptor)\b[^.;,\n]{0,25}\b(?:negative|neg)\b|(?<![a-z])er\-(?=[\s,;:/\)]|$)", blob) or "triple-negative" in blob:
        er = "negative"

    pr: Literal["positive", "negative", "not_reported"] = "not_reported"
    if re.search(r"\b(?:pr|progesterone\s+receptor)\b[^.;,\n]{0,25}\b(?:negative|neg)\b|(?<![a-z])pr\-(?=[\s,;:/\)]|$)", blob) or "triple-negative" in blob:
        pr = "negative"
    elif re.search(r"\b(?:pr|progesterone\s+receptor)\b[^.;,\n]{0,25}\b(?:positive|pos)\b|(?<![a-z])pr\+(?=[\s,;:/\)]|$)", blob):
        pr = "positive"

    her2: Literal["positive", "negative", "equivocal", "not_reported"] = "not_reported"
    if (
        re.search(r"\bher2\b[^.;,\n]{0,30}\b(?:negative|neg|0|1\+)\b|her2\-(?=[\s,;:/\)]|$)", blob)
        or "triple-negative" in blob
        or "ihc 0" in blob
        or "ihc 1+" in blob
        or "immunohistochemistry 0" in blob
        or "immunohistochemistry 1+" in blob
    ):
        her2 = "negative"
    elif (
        re.search(r"\bher2\b[^.;,\n]{0,30}\b(?:positive|pos|3\+)\b|her2\+(?=[\s,;:/\)]|$)", blob)
        or "ihc 3+" in blob
        or "immunohistochemistry 3+" in blob
        or "fish+" in blob
    ):
        her2 = "positive"
    elif "her2 equivocal" in blob or "ihc 2+" in blob or "immunohistochemistry 2+" in blob:
        her2 = "equivocal"

    grade: Literal["G1", "G2", "G3", "G4", "not_reported"] = "not_reported"
    if re.search(r"\b(?:grade\s*4|g4|who\s*grade\s*4|glioblastoma)\b", blob):
        grade = "G4"
    elif re.search(r"\b(?:grade\s*3|g3|poorly\s+differentiated|high[\s\-]grade|who\s*grade\s*3)\b", blob):
        grade = "G3"
    elif re.search(r"\b(?:grade\s*2|g2|moderately\s+differentiated|intermediate[\s\-]grade|who\s*grade\s*2)\b", blob):
        grade = "G2"
    elif re.search(r"\b(?:grade\s*1|g1|well\s+differentiated|low[\s\-]grade)\b", blob):
        grade = "G1"

    p16_hpv: Literal["positive", "negative", "not_reported"] = "not_reported"
    if re.search(r"\b(?:p16|hpv)[\s\-]*(?:negative|neg)(?:\b|$)|(?:p16|hpv)\-(?=[\s,;:/\)]|$)", blob):
        p16_hpv = "negative"
    elif re.search(r"\b(?:p16|hpv)[\s\-]*(?:positive|pos|associated)(?:\b|$)|(?:p16|hpv)\+(?=[\s,;:/\)]|$)", blob):
        p16_hpv = "positive"

    ebv: Literal["positive", "negative", "not_reported"] = "not_reported"
    if re.search(r"\bebv[\s\-]*(?:positive|pos|\+)\b", blob) or "eber+" in blob:
        ebv = "positive"
    elif re.search(r"\bebv[\s\-]*(?:negative|neg|\-)\b", blob) or "eber-" in blob:
        ebv = "negative"

    psa: float | None = None
    m_psa = re.search(r"\bpsa(?:\s+(?:of|is)|[:=])?\s*(\d{1,5}(?:\.\d{1,3})?)\b", blob)
    if m_psa:
        try:
            psa = float(m_psa.group(1))
        except ValueError:
            pass

    ggg: int | None = None
    m_ggg = re.search(r"\b(?:isup\s*)?grade\s*group\s*([1-5])\b", blob)
    if m_ggg:
        ggg = int(m_ggg.group(1))
    else:
        m_gl = re.search(r"\bgleason\s*(?:score\s*)?(\d)\s*\+\s*(\d)\s*(?:=\s*(\d+))?", blob)
        if m_gl:
            g1, g2 = int(m_gl.group(1)), int(m_gl.group(2))
            total = g1 + g2
            if total <= 6:
                ggg = 1
            elif g1 == 3 and g2 == 4:
                ggg = 2
            elif g1 == 4 and g2 == 3:
                ggg = 3
            elif total == 8:
                ggg = 4
            elif total >= 9:
                ggg = 5

    idh: Literal["mutant", "wildtype", "not_reported"] = "not_reported"
    if re.search(r"\bidh[\s\-]*(?:wild[\s\-]?type|wt|negative)\b", blob):
        idh = "wildtype"
    elif re.search(r"\bidh(?:\s*[-/]?[12])?[\s\-]{1,3}(?:mutant|mutated|mut|positive)\b", blob):
        idh = "mutant"

    codel: Literal["codeleted", "intact", "not_reported"] = "not_reported"
    if re.search(r"\b1p/?19q[\s\-]*(?:co[\s\-]?deleted|codeleted|positive|loss)\b", blob):
        codel = "codeleted"
    elif re.search(r"\b1p/?19q[\s\-]*(?:intact|non[\s\-]?codeleted|negative)\b", blob):
        codel = "intact"

    mgmt: Literal["methylated", "unmethylated", "not_reported"] = "not_reported"
    if "mgmt" in blob:
        if "unmethylated" in blob:
            mgmt = "unmethylated"
        elif "methylated" in blob:
            mgmt = "methylated"

    pole_mut: Literal["mutated", "wildtype", "not_reported"] = "not_reported"
    if re.search(r"\bpole[\s\-]*(?:mut|mutated|ultramutated|exonuclease\s+domain\s+mut)\b", blob):
        pole_mut = "mutated"
    elif re.search(r"\bpole[\s\-]*(?:wildtype|wt|negative)\b", blob):
        pole_mut = "wildtype"

    mmr: Literal["dmmr_msi_h", "pmmr_mss", "not_reported"] = "not_reported"
    if any(k in blob for k in ("dmmr", "mmrd", "msi-h", "msi high", "mmr-deficient", "mmr deficient")):
        mmr = "dmmr_msi_h"
    elif any(k in blob for k in ("pmmr", "mss", "mmr-proficient", "mmr proficient", "microsatellite stable")):
        mmr = "pmmr_mss"

    p53_abn: Literal["abnormal", "wildtype", "not_reported"] = "not_reported"
    if re.search(r"\bp53[\s\-]*(?:abn|abnormal|mutant|mutated|null|overexpression)\b", blob):
        p53_abn = "abnormal"
    elif re.search(r"\bp53[\s\-]*(?:wildtype|wild[\s\-]?type|wt|normal)\b", blob):
        p53_abn = "wildtype"

    b_symp: Literal["present", "absent", "not_reported"] = "not_reported"
    if re.search(r"\bno\s+b[\s\-]?symptoms\b|\bb[\s\-]?symptoms\s+absent\b", blob):
        b_symp = "absent"
    elif re.search(r"\bb[\s\-]?symptoms\b", blob):
        b_symp = "present"

    bulky: bool | None = None
    if re.search(r"\bno\s+bulky\b|\bnon[\s\-]?bulky\b", blob):
        bulky = False
    elif re.search(r"\bbulky\b", blob):
        bulky = True

    cp: Literal["A", "B", "C", "not_reported"] = "not_reported"
    m_cp = re.search(r"\bchild[\s\-]?pugh\s*(?:class\s*)?([abc])\b", blob)
    if m_cp:
        cp = m_cp.group(1).upper()  # type: ignore[assignment]

    ecog: int | None = None
    m_ecog = re.search(r"\becog\s*(?:ps\s*)?([0-4])\b", f"{getattr(case, 'performance_status', '') or ''} {blob}".lower())
    if m_ecog:
        ecog = int(m_ecog.group(1))

    ldh: Literal["elevated", "normal", "not_reported"] = "not_reported"
    if re.search(r"\b(?:elevated|high)\s+ldh\b|\bldh\s+(?:elevated|high|>)\b", blob):
        ldh = "elevated"
    elif re.search(r"\bnormal\s+ldh\b|\bldh\s+normal\b", blob):
        ldh = "normal"

    b2m: Literal["high", "intermediate", "low", "not_reported"] = "not_reported"
    m_b2m_num = re.search(r"\b(?:beta[\s\-]?2[\s\-]?microglobulin|b2m)\s{0,3}(?:(?:is|=|:|of)\s{0,3})?(\d{1,2}(?:\.\d{1,2})?)\b", blob)
    if m_b2m_num:
        b2m_val = float(m_b2m_num.group(1))
        b2m = "high" if b2m_val >= 5.5 else ("intermediate" if b2m_val >= 3.5 else "low")
    elif re.search(r"\b(?:beta[\s\-]?2[\s\-]?microglobulin|b2m)\s*(?:>=|>|high|elevated)\s*(?:5\.5)?\b", blob) and (">= 5.5" in blob or ">5.5" in blob or "high" in blob or "elevated" in blob):
        b2m = "high"
    elif re.search(r"\bintermediate\s+(?:beta[\s\-]?2[\s\-]?microglobulin|b2m)\b|\b(?:beta[\s\-]?2[\s\-]?microglobulin|b2m)\s*(?:intermediate|3\.5[\s\-]+5\.5)\b", blob):
        b2m = "intermediate"
    elif re.search(r"\b(?:beta[\s\-]?2[\s\-]?microglobulin|b2m)\s*(?:<|low|normal)\s*(?:3\.5)?\b", blob):
        b2m = "low"

    alb: Literal["low", "normal", "not_reported"] = "not_reported"
    m_alb_num = re.search(r"\balbumin\s{0,3}(?:(?:is|=|:|of)\s{0,3})?(\d{1,2}(?:\.\d{1,2})?)\b", blob)
    if m_alb_num:
        alb = "normal" if float(m_alb_num.group(1)) >= 3.5 else "low"
    elif re.search(r"\b(?:low\s+albumin|hypoalbuminemia|albumin\s*<\s*3\.5)\b", blob):
        alb = "low"
    elif re.search(r"\bnormal\s+albumin\b|\balbumin\s*(?:>=|>)\s*3\.5\b", blob):
        alb = "normal"

    hr_fish: Literal["present", "absent", "not_reported"] = "not_reported"
    if any(k in blob for k in ("del(17p)", "t(4;14)", "t(14;16)", "high-risk fish", "high risk fish")):
        hr_fish = "present"
    elif "standard-risk fish" in blob or "no high-risk fish" in blob:
        hr_fish = "absent"

    mrf: Literal["involved", "threatened", "clear", "not_reported"] = "not_reported"
    if re.search(r"\bmrf\s*(?:involved|positive|\+)\b|\bmesorectal\s+fascia\s+(?:involved|invaded)\b", blob):
        mrf = "involved"
    elif re.search(r"\bmrf\s*(?:threatened|close)\b|\bmesorectal\s+fascia\s+(?:threatened|close)\b", blob):
        mrf = "threatened"
    elif re.search(r"\bmrf\s*(?:clear|negative|uninvolved|free)\b|\bmesorectal\s+fascia\s+(?:clear|intact)\b", blob):
        mrf = "clear"

    emvi: Literal["positive", "negative", "not_reported"] = "not_reported"
    if re.search(r"\bemvi\s*(?:positive|\+|present)\b|\bemvi\+", blob):
        emvi = "positive"
    elif re.search(r"\bemvi\s*(?:negative|\-|absent)\b|\bemvi\-", blob):
        emvi = "negative"

    return StagingBiomarkers(
        er=er,
        pr=pr,
        her2=her2,
        grade=grade,
        p16_hpv=p16_hpv,
        ebv=ebv,
        psa=psa,
        gleason_grade_group=ggg,
        idh=idh,
        codeletion_1p19q=codel,
        mgmt=mgmt,
        pole_mut=pole_mut,
        mmr_status=mmr,
        p53_abn=p53_abn,
        b_symptoms=b_symp,
        bulky_disease=bulky,
        child_pugh=cp,
        ecog=ecog,
        ldh=ldh,
        beta2_microglobulin=b2m,
        albumin=alb,
        high_risk_fish=hr_fish,
        mrf_status=mrf,
        emvi_status=emvi,
        age_years=getattr(case, "age_years", None),
    )


def extract_features_deterministic(case: SyntheticCase) -> StagingFeaturePayload:
    """Negation-aware deterministic extraction of explicitly documented staging facts."""
    site, summary, imaging, pathology, combined = collect_case_text(case)
    primary_laterality = (
        "right" if ("right" in site or "right" in summary) else ("left" if ("left" in site or "left" in summary) else "unspecified")
    )
    tumor_size_cm = extract_tumor_size_cm(f"{summary} {pathology} {imaging}")
    doi_mm = extract_doi_mm(f"{summary} {pathology}")
    nodal = _extract_nodal_details(f"{imaging} {summary} {pathology} {combined}", primary_laterality)
    distant_met, met_sites = _extract_metastasis_details(combined)
    prior_ctx = _extract_prior_treatment_context(case, combined)
    biomarkers = _extract_biomarkers(case, combined)

    invasion_keywords = (
        "parietal pleura", "chest wall", "mediastin", "diaphragm", "pericard",
        "skin", "ulceration", "pectoral", "parametrium", "parametrial",
        "pelvic wall", "pelvic sidewall", "bladder", "rectum", "vagina",
        "extracapsular extension", "seminal vesicle", "bone", "mandible", "maxilla",
        "carotid", "prevertebral", "sphincter", "levator", "peritoneum",
    )
    local_flags = [kw for kw in invasion_keywords if kw in combined and f"no {kw}" not in combined and f"without {kw}" not in combined]

    workup_completed = {
        "pet_ct": any(k in combined for k in ("pet-ct", "pet/ct", "fdg-pet", "psma pet")),
        "brain_mri": "brain mri" in combined or "mri brain" in combined,
        "pelvic_mri": bool(re.search(r"\b(?:rectal\s+mri|pelvic\s+mri|mri\s+pelvis|mri\s+rectum|multiparametric\s+pelvic\s+mri|mesorectal\s+fascia|mrf|emvi|\d+\s*mm\s+emi)\b", combined)),
        "ct_chest": "ct chest" in combined or "chest ct" in combined,
        "cect": "contrast-enhanced ct" in combined or "cect" in combined,
        "ultrasound": "ultrasound" in combined,
        "mri_spine": "spine mri" in combined or "mri spine" in combined or "whole spine" in combined,
        "csf_cytology": "csf" in combined,
        "mibg": "mibg" in combined,
        "ebus_or_biopsy": any(k in combined for k in ("biopsy", "ebus-tbna", "trus", "fna")),
    }

    return StagingFeaturePayload(
        primary_site=case.primary_site,
        subsite=getattr(case, "anatomical_subsite", None),
        histology=getattr(case, "histology", None),
        tumor_size_cm=tumor_size_cm,
        depth_of_invasion_mm=doi_mm,
        local_invasion_flags=local_flags,
        nodal_positive=nodal["involved"],
        nodal_count=nodal["count"],
        nodal_max_cm=nodal["max_size_cm"],
        nodal_laterality=nodal["laterality"],
        nodal_stations=nodal["stations"],
        extranodal_extension=nodal["ene"],
        distant_metastasis=distant_met,
        metastatic_sites=met_sites,
        prior_treatment_context=prior_ctx,
        biomarkers=biomarkers,
        workup_completed=workup_completed,
    )


def _cross_verify_against_negations(
    llm_payload: StagingFeaturePayload,
    det_payload: StagingFeaturePayload,
    combined_text: str,
) -> StagingFeaturePayload:
    """Never allow an LLM extraction to override explicit negations in the case text."""
    merged = llm_payload.model_copy(deep=True)
    # Cross-check distant metastasis against explicit negations
    if det_payload.distant_metastasis is False and merged.distant_metastasis is True:
        merged.distant_metastasis = False
        merged.metastatic_sites = []
    # Cross-check nodal positivity against explicit global N0 negation
    if det_payload.nodal_positive is False and merged.nodal_positive is True:
        merged.nodal_positive = False
        merged.nodal_count = None
    # Cross-check contralateral/bilateral laterality against explicit negation
    if merged.nodal_laterality in ("contralateral", "bilateral") and re.search(r"\bno\s+contralateral\b", combined_text, re.IGNORECASE):
        merged.nodal_laterality = det_payload.nodal_laterality
    # Fill any unextracted deterministic fields
    if merged.tumor_size_cm is None and det_payload.tumor_size_cm is not None:
        merged.tumor_size_cm = det_payload.tumor_size_cm
    if merged.depth_of_invasion_mm is None and det_payload.depth_of_invasion_mm is not None:
        merged.depth_of_invasion_mm = det_payload.depth_of_invasion_mm
    if merged.nodal_positive is None and det_payload.nodal_positive is not None:
        merged.nodal_positive = det_payload.nodal_positive
    if merged.distant_metastasis is None and det_payload.distant_metastasis is not None:
        merged.distant_metastasis = det_payload.distant_metastasis
    for field_name in type(merged.biomarkers).model_fields:
        if getattr(merged.biomarkers, field_name) in (None, "not_reported", "") and getattr(det_payload.biomarkers, field_name) not in (None, "not_reported", ""):
            setattr(merged.biomarkers, field_name, getattr(det_payload.biomarkers, field_name))
    merged.workup_completed = {
        k: bool(merged.workup_completed.get(k) or det_payload.workup_completed.get(k))
        for k in set(merged.workup_completed) | set(det_payload.workup_completed)
    }
    if merged.prior_treatment_context in (None, "not_reported", "") and det_payload.prior_treatment_context != "not_reported":
        merged.prior_treatment_context = det_payload.prior_treatment_context
    if merged.nodal_count is None and det_payload.nodal_count is not None:
        merged.nodal_count = det_payload.nodal_count
    if det_payload.nodal_laterality == "bilateral" and merged.nodal_laterality in (None, "not_reported", "ipsilateral"):
        merged.nodal_laterality = "bilateral"
    return merged


def extract_features_hybrid(
    case: SyntheticCase,
    *,
    ollama_client: Any = None,
    enable_llm: bool | None = None,
    timeout_s: float = 8.0,
) -> tuple[StagingFeaturePayload, Literal["hybrid_llm_verified", "deterministic_fallback"]]:
    """Run hybrid LLM structured extraction with automatic negation-aware deterministic fallback."""
    det_payload = extract_features_deterministic(case)
    _, _, _, _, combined_text = collect_case_text(case)
    use_llm = enable_llm if enable_llm is not None else (os.getenv("RADONC_HYBRID_STAGING_LLM", "0") == "1")

    if not use_llm and ollama_client is None:
        return det_payload, "deterministic_fallback"

    try:
        norm_summary = normalize_clinical_text(case.case_summary or "", site_hint=case.primary_site).normalized_text
        norm_imaging = normalize_clinical_text(case.imaging_summary or "", site_hint=case.primary_site).normalized_text
        norm_pathology = normalize_clinical_text(case.pathology_summary or "", site_hint=case.primary_site).normalized_text
        prompt = (
            "Extract ONLY explicitly documented staging facts from this clinical case into JSON. "
            "Do NOT guess or infer unstated fields (leave null or 'not_reported'). "
            "Do NOT compute TNM or stage groups.\n\n"
            f"Primary Site: {case.primary_site}\n"
            f"Histology: {case.histology}\n"
            f"Case Summary: {norm_summary}\n"
            f"Imaging: {norm_imaging or None}\n"
            f"Pathology: {norm_pathology or None}\n"
        )
        if ollama_client is not None:
            raw_json = ollama_client(
                prompt=prompt,
                schema=StagingFeaturePayload.model_json_schema(),
                temperature=0.0,
                timeout=timeout_s,
            )
            if isinstance(raw_json, dict):
                llm_payload = StagingFeaturePayload.model_validate(raw_json)
            else:
                llm_payload = StagingFeaturePayload.model_validate_json(str(raw_json))
        else:
            from app.services.llm.router import generate_structured_sync
            from app.services.llm.settings_store import resolve_tier_route

            if resolve_tier_route("staging_extractor").get("provider") != "ollama":
                llm_payload, _ = generate_structured_sync(
                    "staging_extractor",
                    prompt,
                    StagingFeaturePayload,
                    temperature=0.0,
                    num_predict=600,
                    timeout_s=timeout_s,
                    phi_scan_text=combined_text,
                )
            else:
                import httpx
                from app.config import settings

                resp = httpx.post(
                    f"{settings.ollama_base_url.rstrip('/')}/api/generate",
                    json={
                        "model": settings.ollama_model,
                        "prompt": prompt,
                        "stream": False,
                        "think": False,
                        "format": StagingFeaturePayload.model_json_schema(),
                        "options": {"temperature": 0.0, "num_predict": 600},
                    },
                    timeout=timeout_s,
                )
                resp.raise_for_status()
                raw_json = resp.json().get("response", "")
                llm_payload = StagingFeaturePayload.model_validate_json(str(raw_json))

        verified = _cross_verify_against_negations(llm_payload, det_payload, combined_text)
        return verified, "hybrid_llm_verified"
    except Exception as exc:
        logger.debug("Hybrid staging LLM extractor fell back to deterministic mode: %s", exc)
        return det_payload, "deterministic_fallback"
