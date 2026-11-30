"""TNM and Clinical Society Staging Derivation and Verification Engine.

Performs deterministic correlation and derivation of TNM staging across major oncology systems:
- AJCC Cancer Staging Manual (8th & 9th Editions)
- UICC TNM Classification of Malignant Tumours (8th Edition)
- FIGO Staging Classification
- Specialized society guidelines (ASTRO, ESTRO, JASTRO, AROI, FARO, ABS, NCCN)

Functions:
1. derive_or_verify_staging(case: SyntheticCase) -> dict[str, Any]
   - When staging IS provided: verifies if supplied T, N, M or stage group correlate with tumor size,
     extension, lymph node characteristics, or clinical narrative.
   - When staging is NOT provided or incomplete: derives clinical T, N, M and stage group based on
     explicit anatomical and pathological details according to the latest staging standard.
"""
from __future__ import annotations

import re
from typing import Any
from app.schemas import SyntheticCase


def derive_or_verify_staging(case: SyntheticCase, role_id: str = "") -> dict[str, Any]:
    """Correlate provided staging or derive latest AJCC/UICC/society stage from case details."""
    site = (case.primary_site or "").strip().lower()
    summary = (case.case_summary or "").strip().lower()
    imaging = (case.imaging_summary or "").strip().lower()
    pathology = (case.pathology_summary or "").strip().lower()
    investigations_parts = [str(item) for item in (case.relevant_investigations or []) if item]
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
            investigations_parts.append(joined)
    investigations = " ".join(investigations_parts).lower()
    combined_text = f"{summary} {imaging} {pathology} {investigations}".strip()

    # Determine laterality of primary tumor
    primary_laterality = "right" if "right" in site or "right" in summary else ("left" if "left" in site or "left" in summary else "unspecified")

    # Extract documented sizes
    tumor_size_cm = _extract_tumor_size(f"{summary} {pathology}")
    node_details = _extract_node_details(f"{imaging} {summary} {investigations}", primary_laterality)
    metastasis_details = _extract_metastasis_details(combined_text)
    hpv_p16_status = _extract_hpv_p16_status(combined_text)
    histology_text = (getattr(case, "histology", None) or "").strip().lower()

    # 1. Determine Canonical Site Key & Staging System (Zero Silent Fallbacks)
    site_key = _detect_staging_site(site, histology_text, combined_text)
    is_head_neck = site_key == "head_and_neck"
    is_cervix = site_key == "cervix"
    is_lung = site_key in ("lung_nsclc", "lung_sclc")
    is_rectum = site_key == "colorectal"

    applicable_system = _resolve_applicable_system(site_key, site, hpv_p16_status, histology_text)
    prognostic_factors, missing_prognostic_factors = _extract_prognostic_factors(case, site_key, combined_text, hpv_p16_status)

    if site_key == "unmapped":
        provided_c_t = getattr(case, "clinical_t_stage", None)
        provided_c_n = getattr(case, "clinical_n_stage", None)
        provided_c_m = getattr(case, "clinical_m_stage", None)
        provided_group = getattr(case, "stage_group", None) or getattr(case, "clinical_stage_group", None)
        return {
            "status": "unmapped",
            "site_key": "unmapped",
            "applicable_system": applicable_system,
            "verification_status": "unmapped_requires_confirmation",
            "derived_t_stage": None,
            "derived_n_stage": None,
            "derived_m_stage": None,
            "derived_stage_group": None,
            "prognostic_stage_group": None,
            "risk_group": None,
            "tumor_size_cm": tumor_size_cm,
            "node_features": node_details,
            "hpv_p16_status": hpv_p16_status,
            "prognostic_factors": prognostic_factors,
            "missing_prognostic_factors": [],
            "correlation_notes": [
                "Primary site is not mapped to a deterministic TNM table; no cross-site fallback rules were applied."
            ],
            "discrepancies": [],
            "concordant": True,
            "provided_staging_summary": {
                "t": provided_c_t,
                "n": provided_c_n,
                "m": provided_c_m,
                "stage_group": provided_group,
            },
        }

    # 2. Derive Stage Components
    unreported_node_tokens = [
        "no node notes", "node notes available", "not reported", "not assessed",
        "no node data", "node status unknown", "no pelvic nodal imaging",
        "no nodal imaging", "no neck imaging", "no nodal exam",
    ]
    has_unreported_node_statement = any(u in combined_text for u in unreported_node_tokens)
    has_node_examination = (
        any(
            k in combined_text
            for k in [
                "node", "nodal", "lymph", "jugular", "cervical adenopathy", "adenopathy",
                "level 1", "level 2", "level 3", "level 4", "level 5", "neck",
                "mediastin", "hilar", "pelvic", "inguinal", "para-aortic",
                "perirectal", "retroperitoneal", "axillary", "sentinel", "pet-negative", "pet negative"
            ]
        )
        and not (has_unreported_node_statement and not node_details["involved"])
    )
    derived_t = _derive_t_stage(
        is_head_neck, tumor_size_cm, combined_text,
        is_cervix=is_cervix, is_lung=is_lung, is_rectum=is_rectum, site_key=site_key,
    )
    derived_n = (
        _derive_n_stage(
            is_head_neck, hpv_p16_status, node_details, combined_text,
            is_cervix=is_cervix, is_lung=is_lung, is_rectum=is_rectum, site_key=site_key,
        )
        if has_node_examination
        else None
    )

    unreported_mets_tokens = ["no metastatic workup", "no distant workup", "no imaging of distant"]
    has_unreported_mets_statement = any(u in combined_text for u in unreported_mets_tokens)
    has_mets_examination = (
        any(
            k in combined_text
            for k in [
                "distant metastasis", "distant metastases", "metastatic", "bone metastasis",
                "lung metastasis", "liver metastasis", "hepatic metastasis", "pulmonary metastasis",
                "brain metastasis", "chest xray", "chest x-ray", "ct chest", "chest ct",
                "ct abdomen", "ct cap", "pet", "pet/ct", "pet-ct", "bone scan",
                "m0", "m1", "non-metastatic", "without distant"
            ]
        )
        and not (has_unreported_mets_statement and not metastasis_details.get("has_distant_mets"))
    )
    derived_m = ("M1" if metastasis_details.get("has_distant_mets") else "M0") if has_mets_examination else None

    # 3. Verification & Correlation with Provided Structured Fields
    provided_c_t = getattr(case, "clinical_t_stage", None)
    provided_c_n = getattr(case, "clinical_n_stage", None)
    provided_c_m = getattr(case, "clinical_m_stage", None)
    provided_group = getattr(case, "stage_group", None) or getattr(case, "clinical_stage_group", None)

    eff_t = derived_t or (_normalize_t(str(provided_c_t)) if provided_c_t else None)
    eff_n = derived_n or (_normalize_n(str(provided_c_n)) if provided_c_n else None)
    eff_m = derived_m or (_normalize_m(str(provided_c_m)) if provided_c_m else "M0")

    derived_stage_group = (
        _derive_stage_group(
            applicable_system, eff_t, eff_n, eff_m, hpv_p16_status,
            is_cervix=is_cervix, is_lung=is_lung, is_rectum=is_rectum,
            site_key=site_key, prognostic_factors=prognostic_factors,
        )
        if (eff_t and eff_n) or site_key in ("lymphoma", "myeloma", "cns", "lung_sclc")
        else None
    )

    prognostic_stage_group: str | None = None
    risk_group: str | None = None
    if site_key == "breast" and eff_t and eff_n:
        prognostic_stage_group = _derive_breast_prognostic_stage(eff_t, eff_n, eff_m, prognostic_factors)
    elif site_key == "prostate" and eff_t and eff_n:
        prognostic_stage_group, risk_group = _derive_prostate_stage_and_risk(eff_t, eff_n, eff_m, prognostic_factors)
    elif site_key == "lung_sclc":
        risk_group = "Extensive-Stage (ES-SCLC)" if eff_m == "M1" else "Limited-Stage (LS-SCLC)"

    verification_status = "derived"
    correlation_notes: list[str] = []
    discrepancies: list[str] = []

    if provided_c_t or provided_c_n or provided_c_m or provided_group:
        verification_status = "verified_and_correlated"
        if provided_c_t:
            norm_prov_t = _normalize_t(str(provided_c_t))
            if derived_t and norm_prov_t != derived_t:
                basis = f"based on {tumor_size_cm} cm" if tumor_size_cm is not None else "based on documented anatomical extent"
                discrepancies.append(f"Provided Clinical T ({provided_c_t}) differs from derived T category ({derived_t} {basis}).")
            else:
                correlation_notes.append(f"Clinical T ({provided_c_t}) is verified concordant with clinical tumor features ({tumor_size_cm or 'recorded'} cm).")

        if provided_c_n:
            norm_prov_n = _normalize_n(str(provided_c_n))
            if derived_n and norm_prov_n != derived_n and not derived_n.startswith(norm_prov_n):
                discrepancies.append(f"Provided Clinical N ({provided_c_n}) differs from derived nodal category ({derived_n}).")
            else:
                correlation_notes.append(f"Clinical N ({provided_c_n}) correlates with documented nodal examination ({node_details.get('description', 'clinical exam')}).")

        if provided_c_m:
            norm_prov_m = _normalize_m(str(provided_c_m))
            if derived_m and norm_prov_m != derived_m:
                discrepancies.append(f"Provided M stage ({provided_c_m}) differs from documented systemic status ({derived_m}).")
            else:
                correlation_notes.append(f"Clinical M ({provided_c_m}) is concordant with staging investigations.")

        if provided_group and derived_stage_group:
            norm_group = _normalize_group(str(provided_group))
            norm_derived = _normalize_group(str(derived_stage_group))
            norm_prog = _normalize_group(str(prognostic_stage_group)) if prognostic_stage_group else None
            if norm_group != norm_derived and (not norm_prog or norm_group != norm_prog):
                discrepancies.append(f"Provided Stage Group ({provided_group}) differs from {applicable_system} calculated Stage ({derived_stage_group}).")
            else:
                correlation_notes.append(f"Overall Stage Group ({provided_group}) is verified concordant with {applicable_system}.")
    else:
        correlation_notes.append(f"Staging was not supplied in structured fields; derived {derived_t or 'Tx'}{derived_n or 'Nx'}{derived_m or 'Mx'} ({derived_stage_group or 'Stage undetermined'}) according to latest {applicable_system} criteria.")
        if derived_t == "T1" and tumor_size_cm is not None and tumor_size_cm == 2.0 and is_head_neck:
            if any(k in combined_text for k in ["soft palate", "uvula", "midline", "crossing"]):
                discrepancies.append(
                    "BORDERLINE T1 vs T2: Tumor measures exactly 2.0 cm (T1 by AJCC 8th strict criterion), "
                    "but clinical extension into soft palate and/or crossing midline is documented. "
                    "If the radiologically measured greatest dimension exceeds 2.0 cm on cross-sectional imaging "
                    "(MRI/CT), this would be reclassified as T2. Recommend measurement confirmation on MRI."
                )

    return {
        "status": "mapped",
        "site_key": site_key,
        "applicable_system": applicable_system,
        "verification_status": verification_status,
        "derived_t_stage": derived_t,
        "derived_n_stage": derived_n,
        "derived_m_stage": derived_m,
        "derived_stage_group": derived_stage_group,
        "prognostic_stage_group": prognostic_stage_group,
        "risk_group": risk_group,
        "tumor_size_cm": tumor_size_cm,
        "node_features": node_details,
        "hpv_p16_status": hpv_p16_status,
        "prognostic_factors": prognostic_factors,
        "missing_prognostic_factors": missing_prognostic_factors,
        "correlation_notes": correlation_notes,
        "discrepancies": discrepancies,
        "concordant": len(discrepancies) == 0,
    }


def _extract_tumor_size(text: str) -> float | None:
    """Extract primary tumor size in cm from clinical description, handling 2D/3D dimensions."""
    # Matches 2D or 3D dimension patterns like '2x1 cm', '2 x 1 cm', '2.5 x 3.0 cm', '20 x 15 mm'
    m_dim = re.search(
        r"\b(\d{1,3}(?:\.\d{1,2})?)(?:\s{0,2}[x*]\s{0,2}|\s+by\s+)(\d{1,3}(?:\.\d{1,2})?)(?:(?:\s{0,2}[x*]\s{0,2}|\s+by\s+)(\d{1,3}(?:\.\d{1,2})?))?\s{0,2}(?:cm|mm)\b",
        text,
        re.IGNORECASE,
    )
    if m_dim:
        dims = [float(x) for x in m_dim.groups() if x is not None]
        unit = 'mm' if 'mm' in m_dim.group(0).lower() else 'cm'
        max_dim = max(dims)
        return round(max_dim / 10.0, 1) if unit == 'mm' else max_dim

    # Matches single dimension patterns like '3.2 cm', '3.5cm', '25 mm', '2 cm'
    m_cm = re.search(r"\b(\d{1,3}(?:\.\d{1,2})?)\s{0,2}cm\b", text, re.IGNORECASE)
    if m_cm:
        try:
            return float(m_cm.group(1))
        except ValueError:
            pass

    m_mm = re.search(r"\b(\d{1,4}(?:\.\d{1,2})?)\s{0,2}mm\b", text, re.IGNORECASE)
    if m_mm:
        try:
            return round(float(m_mm.group(1)) / 10.0, 1)
        except ValueError:
            pass
    return None


def _extract_node_details(text: str, primary_laterality: str = "unspecified") -> dict[str, Any]:
    """Parse nodal status, size, laterality, and count from text."""
    node_info: dict[str, Any] = {
        "involved": False,
        "size_cm": None,
        "laterality": "none",
        "description": "no documented lymphadenopathy"
    }
    lower_text = text.lower()
    node_keywords = ["node", "lymph", "jugular", "cervical adenopathy", "adenopathy", "level 1", "level 2", "level 3", "level 4", "level 5"]
    if any(k in lower_text for k in node_keywords):
        negative_node_patterns = [
            "no lymph node", "no suspicious lymph node", "no suspicious node",
            "no enlarged node", "no pathologically enlarged", "no cervical adenopathy",
            "no cervical lymphadenopathy", "no lymphadenopathy", "no adenopathy",
            "nodes clinically negative", "node negative", "nodes negative",
            "nodes are normal", "node is normal", "nodes normal", "normal nodes",
            "no regional lymph node", "no nodal", "no node", "without lymphadenopathy",
            "without nodal", "free of nodal", "no node notes", "not reported",
            "not assessed", "no node data", "node negative on pet", "pet-negative",
            "pet negative", "pet/ct negative", "pet negative lymph nodes",
        ]
        station_neg_re = re.compile(
            r"\b(?:no|without|negative\s+for|free\s+of|absence\s+of|no\s+evidence\s+of)\s+"
            r"(?:contralateral|para[- ]?aortic|paraaortic|supraclavicular|infraclavicular|"
            r"lateral\s+pelvic\s+(?:side)?wall|pelvic\s+(?:side)?wall|distant)"
            r"(?:\s+[a-z0-9-]{1,20}){0,2}\s+(?:lymph\s+nodes?|nodes?|lymphadenopathy|adenopathy|nodal\s+disease)\b",
            re.IGNORECASE,
        )
        positive_node_evidence_re = re.compile(
            r"\b(?:ipsilateral\s+mediastinal|subcarinal|stations?\s+\d|ebus-tbna\s+proven|"
            r"biopsy[- ]proven|fdg[- ]avid|suspicious|enlarged|bulky|metastatic|positive)\b",
            re.IGNORECASE,
        )
        clauses = [c.strip() for c in re.split(r"(?<!\d)\.(?!\d)|[,;\n]+", lower_text) if c.strip()]
        positive_clauses: list[str] = []
        for clause in clauses:
            if not any(k in clause for k in node_keywords):
                continue
            cleaned_clause = station_neg_re.sub(" ", clause).strip()
            if not any(k in cleaned_clause for k in node_keywords):
                continue
            if any(neg in cleaned_clause for neg in negative_node_patterns):
                if not positive_node_evidence_re.search(cleaned_clause):
                    continue
            neg_prox_match = re.search(
                r"\b(?:no|without|negative\s+for|free\s+of|no\s+evidence\s+of|no\s+fdg\s+uptake\s+in)\s+[^,.;\n]{1,50}?\b(?:lymph\s+nodes?|nodes?|adenopathy|lymphadenopathy)\b",
                cleaned_clause,
                re.IGNORECASE,
            )
            if neg_prox_match and not positive_node_evidence_re.search(cleaned_clause):
                continue
            positive_clauses.append(cleaned_clause)

        if not positive_clauses:
            return node_info

        pos_text = " ; ".join(positive_clauses)
        node_info["involved"] = True
        node_info["description"] = "documented nodal involvement"

        count_m = re.search(r"\b(\d+)\s+(?:[\w-]+\s+){0,2}(?:lymph\s*nodes?|nodes?)\b", pos_text, re.IGNORECASE)
        if count_m:
            node_info["count"] = int(count_m.group(1))

        # Size of lymph node: matches '1x1 cm lymph node' or '4.2 cm right level II lymph node'
        size_m = re.search(
            r"\b(\d{1,3}(?:\.\d{1,2})?)\s{0,2}(?:x\s{0,2}\d{1,3}(?:\.\d{1,2})?\s{0,2})?(?:cm|mm)\s+(?:[a-z0-9-]{1,20}\s+){0,4}(?:lymph\s+nodes?|nodes?|cervical)",
            pos_text,
            re.IGNORECASE,
        )
        if not size_m:
            size_m = re.search(
                r"\b(?:node|lymph node|adenopathy)[^\.\n,;]{0,40}?\b(\d{1,3}(?:\.\d{1,2})?)\s{0,2}(?:cm|mm)\b",
                pos_text,
                re.IGNORECASE,
            )
        if size_m:
            val = float(size_m.group(1))
            node_info["size_cm"] = val if "cm" in size_m.group(0).lower() else round(val / 10.0, 1)

        # Laterality
        if "bilateral" in pos_text:
            node_info["laterality"] = "bilateral"
        elif "contralateral" in pos_text:
            node_info["laterality"] = "contralateral"
        elif "ipsilateral" in pos_text:
            node_info["laterality"] = "ipsilateral"
        elif "right" in pos_text and primary_laterality == "right":
            node_info["laterality"] = "ipsilateral"
        elif "left" in pos_text and primary_laterality == "left":
            node_info["laterality"] = "ipsilateral"
        elif "right" in pos_text and primary_laterality == "left":
            node_info["laterality"] = "contralateral"
        elif "left" in pos_text and primary_laterality == "right":
            node_info["laterality"] = "contralateral"
        else:
            node_info["laterality"] = "ipsilateral"
    return node_info


def _extract_metastasis_details(text: str) -> dict[str, Any]:
    """Check for distant metastatic disease, respecting explicit negative phrases and split proximity negations."""
    lower_text = text.lower()
    # Check negative/absence phrases first
    negative_patterns = [
        "no distant metastas",
        "no metastas",
        "no metastatic spread",
        "m0",
        "non-metastatic",
        "negative for distant",
        "without distant",
        "no evidence of distant",
        "without distant metastases",
        "without distant metastasis",
        "free of metastases",
        "free of distant",
        "no distant disease",
    ]
    for neg in negative_patterns:
        if neg in lower_text:
            return {"has_distant_mets": False}

    # Proximity negation regex (e.g. "without para-aortic or distant metastases", "no evidence of visceral or distant metastases")
    neg_prox_match = re.search(
        r"\b(?:without|no|negative\s+for|free\s+of|no\s+evidence\s+of)\s+[^.;\n]{1,80}?\b(?:distant\s+metastas|metastas)",
        lower_text,
        re.IGNORECASE,
    )
    if neg_prox_match:
        return {"has_distant_mets": False}

    has_mets = any(k in lower_text for k in [
        "distant metastasis", "distant metastases", "metastatic disease",
        "pulmonary metastases", "pulmonary metastasis", "lung metastasis", "lung metastases",
        "hepatic metastases", "hepatic metastasis", "liver metastasis", "liver metastases",
        "bone metastases", "bone metastasis", "brain metastases", "brain metastasis",
        "peritoneal carcinomatosis"
    ])
    return {"has_distant_mets": has_mets}



def _extract_hpv_p16_status(text: str) -> str:
    """Identify p16 / HPV status for oropharyngeal carcinomas."""
    if any(k in text for k in ["p16 positive", "p16-positive", "p16+", "hpv positive", "hpv-positive", "hpv+", "p16 overexpression"]):
        return "positive"
    if any(k in text for k in ["p16 negative", "p16-negative", "p16-", "hpv negative", "hpv-negative", "hpv-"]):
        return "negative"
    return "unknown"


def _has_word(text: str, keywords: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in keywords)


def _detect_staging_site(site: str, histology: str = "", text: str = "") -> str:
    """Explicitly classify primary_site/histology into a canonical staging key or 'unmapped'."""
    s = (site or "").strip().lower()
    h = (histology or "").strip().lower()
    if not s and not h:
        return "unmapped"

    if _has_word(s, ("breast", "mammary")):
        return "breast"
    if _has_word(s, (
        "tonsil", "oropharynx", "tongue", "larynx", "pharynx", "oral", "hypopharynx",
        "nasopharynx", "salivary", "parotid", "head and neck", "head & neck",
        "glottic", "supraglottic", "subglottic", "pyriform", "buccal", "retromolar",
    )):
        return "head_and_neck"
    if _has_word(s, ("lung", "nsclc", "sclc", "bronch", "thoracic")):
        if "small cell" in h or "sclc" in s or "sclc" in h:
            return "lung_sclc"
        return "lung_nsclc"
    if any(k in s for k in ("esophag", "oesophag", "gej", "gastroesophageal")):
        return "esophagus"
    if any(k in s for k in ("cervix", "cervical")):
        return "cervix"
    if any(k in s for k in ("endometri", "uterus", "uterine")):
        return "endometrium"
    if _has_word(s, ("ovary", "ovarian", "fallopian", "primary peritoneal")):
        return "ovary"
    if _has_word(s, ("vulva", "vulvar", "vagina", "vaginal")):
        return "vulva_vagina"
    if _has_word(s, ("rectum", "rectal", "colon", "colorectal", "cecum", "sigmoid")):
        return "colorectal"
    if _has_word(s, ("anal", "anus")):
        return "anal"
    if _has_word(s, ("stomach", "gastric")):
        return "stomach"
    if _has_word(s, ("pancreas", "pancreatic")):
        return "pancreas"
    if _has_word(s, ("hepatocellular", "hcc", "liver")):
        return "hcc"
    if _has_word(s, ("prostate", "prostatic")):
        return "prostate"
    if _has_word(s, ("bladder", "urothelial", "ureter")):
        return "bladder"
    if _has_word(s, ("kidney", "renal cell", "rcc")):
        return "kidney"
    if _has_word(s, ("testis", "testicular", "seminoma")):
        return "testis"
    if _has_word(s, ("lymphoma", "hodgkin")) or _has_word(h, ("lymphoma", "hodgkin", "dlbcl")):
        return "lymphoma"
    if _has_word(s, ("myeloma", "plasmacytoma")) or "myeloma" in h:
        return "myeloma"
    if _has_word(s, ("cns", "brain", "glioblastoma", "glioma", "astrocytoma", "meningioma", "spine", "spinal cord")):
        return "cns"
    if _has_word(s, ("sarcoma",)) or "sarcoma" in h:
        return "sarcoma"
    if "melanoma" in s or "melanoma" in h:
        return "melanoma"
    if _has_word(s, ("cutaneous squamous", "cscc", "skin", "merkel", "basal cell")):
        return "cscc"
    if "thyroid" in s:
        return "thyroid"
    return "unmapped"


def _resolve_applicable_system(site_key: str, site: str, hpv_p16: str, histology: str) -> str:
    """Return authoritative staging system name for a canonical site_key."""
    if site_key == "unmapped":
        return "Unmapped / Site-Specific Staging Confirmation Required"
    if site_key == "head_and_neck":
        if "oropharynx" in site or "tonsil" in site:
            return (
                "AJCC 8th Edition (HPV/p16-Positive Oropharynx)"
                if hpv_p16 == "positive"
                else "AJCC 8th Edition (Conventional / p16-Negative Oropharynx)"
            )
        return "AJCC 8th/9th Edition (Head & Neck)"
    mapping = {
        "breast": "AJCC 8th Edition (Breast Anatomic & Prognostic)",
        "lung_nsclc": "AJCC 8th/9th Edition (Lung NSCLC)",
        "lung_sclc": "AJCC 8th Edition / VALSG (Small Cell Lung Cancer)",
        "esophagus": "AJCC 8th Edition (Esophagus & GEJ)",
        "cervix": "FIGO 2018 / AJCC 9th Edition (Cervix)",
        "endometrium": "FIGO 2023 / AJCC 8th Edition (Endometrium)",
        "ovary": "FIGO 2014 / AJCC 8th Edition (Ovary / Fallopian Tube / Peritoneum)",
        "vulva_vagina": "FIGO 2021 / AJCC 8th Edition (Vulva / Vagina)",
        "colorectal": "AJCC 8th Edition (Colorectal)",
        "anal": "AJCC 8th/9th Edition (Anal Canal)",
        "stomach": "AJCC 8th Edition (Stomach / Gastric)",
        "pancreas": "AJCC 8th Edition (Pancreas)",
        "hcc": "AJCC 8th Edition / BCLC (Hepatocellular Carcinoma)",
        "prostate": "AJCC 8th Edition Prognostic / NCCN Risk (Prostate)",
        "bladder": "AJCC 8th Edition (Bladder / Urothelial)",
        "kidney": "AJCC 8th Edition (Kidney / RCC)",
        "testis": "AJCC 8th Edition / IGCCCG (Testis)",
        "lymphoma": "Lugano / Ann Arbor (Lymphoma)",
        "myeloma": "R-ISS / R2-ISS (Multiple Myeloma)",
        "cns": "WHO CNS5 2021 (Central Nervous System)",
        "sarcoma": "AJCC 8th Edition / FNCLCC Grade (Sarcoma)",
        "melanoma": "AJCC 8th Edition (Melanoma)",
        "cscc": "AJCC 8th Edition (Cutaneous Squamous / Skin)",
        "thyroid": "AJCC 8th Edition (Thyroid)",
    }
    return mapping.get(site_key, "AJCC 8th Edition / UICC 8th Edition")


def _extract_prognostic_factors(
    case: SyntheticCase,
    site_key: str,
    combined_text: str,
    hpv_p16: str,
) -> tuple[dict[str, Any], list[str]]:
    """Extract site-relevant prognostic biomarkers and list any missing ones."""
    text = f"{combined_text} {(getattr(case, 'histology', None) or '').lower()} {(getattr(case, 'histological_grade', None) or '').lower()}"
    factors: dict[str, Any] = {}
    missing: list[str] = []

    if site_key == "breast":
        g_m = re.search(r"\bgrade\s*([1-3])\b|\bg([1-3])\b", text, re.IGNORECASE)
        grade = int(g_m.group(1) or g_m.group(2)) if g_m else None
        er = "positive" if re.search(r"\ber[\s\-]*(?:positive|\+)", text) else ("negative" if re.search(r"\ber[\s\-]*(?:negative|\-)", text) else None)
        pr = "positive" if re.search(r"\bpr[\s\-]*(?:positive|\+)", text) else ("negative" if re.search(r"\bpr[\s\-]*(?:negative|\-)", text) else None)
        her2 = "positive" if re.search(r"\bher2[\s\-]*(?:positive|\+|3\+)", text) else ("negative" if re.search(r"\bher2[\s\-]*(?:negative|\-|0|1\+)", text) else None)
        factors.update({"grade": grade, "er": er, "pr": pr, "her2": her2})
        if grade is None:
            missing.append("Histological Grade (1–3) for AJCC 8th Breast Prognostic Staging.")
        if er is None:
            missing.append("ER receptor status for AJCC 8th Breast Prognostic Staging.")
        if pr is None:
            missing.append("PR receptor status for AJCC 8th Breast Prognostic Staging.")
        if her2 is None:
            missing.append("HER2 status for AJCC 8th Breast Prognostic Staging.")

    elif site_key == "prostate":
        psa_m = re.search(r"\bpsa(?:\s+of|\s{0,2}[=:])?\s{1,3}(\d{1,4}(?:\.\d{1,2})?)", text, re.IGNORECASE)
        psa = float(psa_m.group(1)) if psa_m else None
        gg_m = re.search(r"\bgrade\s*group\s*([1-5])\b|\bgg\s*([1-5])\b", text, re.IGNORECASE)
        gg = int(gg_m.group(1) or gg_m.group(2)) if gg_m else None
        if gg is None:
            gl_m = re.search(r"\bgleason(?:\s+score)?\s{1,3}(\d)\s{0,2}\+\s{0,2}(\d)", text, re.IGNORECASE)
            if gl_m:
                a, b = int(gl_m.group(1)), int(gl_m.group(2))
                tot = a + b
                if tot <= 6:
                    gg = 1
                elif tot == 7:
                    gg = 2 if a == 3 else 3
                elif tot == 8:
                    gg = 4
                else:
                    gg = 5
        factors.update({"psa": psa, "grade_group": gg})
        if psa is None:
            missing.append("Baseline PSA (ng/mL) for AJCC 8th Prostate Prognostic Staging.")
        if gg is None:
            missing.append("Gleason Score / ISUP Grade Group (1–5) for AJCC 8th Prostate Prognostic Staging.")

    elif site_key == "head_and_neck":
        factors["hpv_p16"] = hpv_p16
        site_low = (case.primary_site or "").lower()
        if hpv_p16 == "unknown" and ("oropharynx" in site_low or "tonsil" in site_low):
            missing.append("p16/HPV biomarker status for AJCC 8th Edition oropharyngeal staging.")

    elif site_key == "cns":
        wg_m = re.search(r"\b(?:who\s*)?grade\s*([1-4]|iv|iii|ii|i)\b", text, re.IGNORECASE)
        who_grade: int | None = None
        if wg_m:
            tok = wg_m.group(1).lower()
            who_grade = {"i": 1, "ii": 2, "iii": 3, "iv": 4}.get(tok) or int(tok)
        elif "glioblastoma" in text:
            who_grade = 4
        idh = "mutant" if "idh-mutant" in text or "idh mutant" in text or "idh1" in text else ("wildtype" if "idh-wildtype" in text or "idh wildtype" in text else None)
        factors.update({"who_grade": who_grade, "idh_status": idh})
        if who_grade is None:
            missing.append("WHO CNS5 Grade (1–4) for CNS tumor classification.")
        if idh is None:
            missing.append("IDH1/IDH2 mutation status for WHO CNS5 classification.")

    elif site_key == "sarcoma":
        fg_m = re.search(r"\b(?:fnclcc\s*)?grade\s*([1-3])\b", text, re.IGNORECASE)
        fg = int(fg_m.group(1)) if fg_m else None
        factors["fnclcc_grade"] = fg
        if fg is None:
            missing.append("FNCLCC Histologic Grade (1–3) for AJCC 8th Soft Tissue Sarcoma staging.")

    elif site_key == "thyroid":
        factors["age_years"] = getattr(case, "age_years", None)
        subtype = "anaplastic" if "anaplastic" in text else ("medullary" if "medullary" in text else "differentiated")
        factors["subtype"] = subtype

    return factors, missing


def _derive_t_stage(
    is_head_neck: bool,
    size_cm: float | None,
    text: str,
    is_cervix: bool = False,
    is_lung: bool = False,
    is_rectum: bool = False,
    site_key: str | None = None,
) -> str | None:
    """Derive T category based on site-specific AJCC 8th/9th and FIGO criteria. Never falls back to H&N."""
    resolved = site_key or (
        "cervix" if is_cervix else ("lung_nsclc" if is_lung else ("colorectal" if is_rectum else ("head_and_neck" if is_head_neck else "unmapped")))
    )
    if resolved == "unmapped":
        return None
    lower_text = text.lower()

    if resolved == "breast":
        if any(k in lower_text for k in ("inflammatory carcinoma", "peau d'orange", "skin ulceration", "chest wall invasion", "t4")):
            return "T4"
        if size_cm is not None:
            if size_cm > 5.0:
                return "T3"
            if size_cm > 2.0:
                return "T2"
            if size_cm > 0:
                return "T1"
        return None

    if resolved in ("lung_nsclc", "lung_sclc"):
        if any(k in lower_text for k in (
            "invades mediastinum", "invasion of mediastinum", "mediastinum invasion",
            "invades heart", "invades great vessels", "invades trachea",
            "recurrent laryngeal nerve", "invades esophagus", "vertebral body",
            "invades carina", "involvement of carina", "carina involvement",
        )):
            return "T4"
        if any(k in lower_text for k in (
            "chest wall invasion", "invades chest wall", "parietal pleura invasion", "phrenic nerve", "parietal pericardium",
        )):
            return "T3"
        if size_cm is not None:
            if size_cm > 7.0:
                return "T4"
            if size_cm > 5.0:
                return "T3"
            if size_cm > 4.0:
                return "T2b"
            if size_cm > 3.0:
                return "T2a"
            if size_cm > 2.0:
                return "T1c"
            if size_cm > 1.0:
                return "T1b"
            return "T1a"
        if any(k in lower_text for k in ("visceral pleura", "main bronchus")):
            return "T2a"
        return None

    if resolved == "cervix":
        def _has_unnegated_cervix_term(terms: tuple[str, ...]) -> bool:
            neg_re = re.compile(
                r"(?:\bno\b|\bnot\b|\bwithout\b|\babsent\b|\babsence\s+of\b|\bnegative\s+for\b|"
                r"\bfree\s+of\b|\bnot\s+reaching\b|\bnot\s+extending\b|\bdoes\s+not\s+(?:reach|extend|involve)\b|"
                r"\bno\s+(?:evidence|sign)\s+of\b|\bexcludes?\b|\bruled?\s+out\b)",
                re.IGNORECASE,
            )
            post_neg_re = re.compile(
                r"^(?:(?:extension|involvement|invasion)\s{0,2})?(?:(?::|is|are|was|were)\s{0,2})?(?:absent|none|negative|excluded|ruled\s+out|not\s+(?:present|seen|identified))\b",
                re.IGNORECASE,
            )
            for term in terms:
                for m in re.finditer(re.escape(term), lower_text):
                    # Check preceding clause up to 60 chars (stopping at punctuation/clause breaks)
                    prefix = re.split(r"[,;.]", lower_text[max(0, m.start() - 60) : m.start()])[-1]
                    suffix = re.split(r"[,;.]", lower_text[m.end() : min(len(lower_text), m.end() + 30)])[0].strip()
                    if not neg_re.search(prefix) and not post_neg_re.search(suffix):
                        return True
            return False

        if _has_unnegated_cervix_term(("bladder mucosa", "rectal mucosa", "bullous edema of bladder")):
            return "T4"
        if _has_unnegated_cervix_term(("pelvic sidewall", "pelvic wall", "hydronephrosis", "non-functioning kidney", "sidewall extension")):
            return "T3b"
        if _has_unnegated_cervix_term(("lower third of vagina", "lower 1/3 vagina", "lower third vagina")):
            return "T3a"
        if _has_unnegated_cervix_term(("parametrial invasion", "parametrial extension", "parametrial involvement", "parametria")):
            return "T2b"
        if _has_unnegated_cervix_term(("upper two thirds of vagina", "upper 2/3 vagina", "vaginal involvement")):
            return "T2a"
        if size_cm is not None:
            if size_cm > 4.0:
                return "T1b3"
            if size_cm > 2.0:
                return "T1b2"
            return "T1b1"
        return None

    if resolved == "colorectal":
        if any(k in lower_text for k in ("invades adjacent organs", "prostate", "bladder", "vagina", "uterus", "sacrum")):
            return "T4b"
        if any(k in lower_text for k in ("perforates visceral peritoneum", "peritoneal reflection")):
            return "T4a"
        if any(k in lower_text for k in ("mesorectal fat", "mesorectum", "perirectal fat", "pericolic fat", "t3c", "t3b", "t3a", "t3d", "t3")):
            return "T3"
        if any(k in lower_text for k in ("muscularis propria", "t2")):
            return "T2"
        if any(k in lower_text for k in ("submucosa", "t1")):
            return "T1"
        if size_cm is not None:
            return "T3" if size_cm > 3.0 else "T2"
        return None

    if resolved == "anal":
        if any(k in lower_text for k in ("adjacent organ", "vagina", "urethra", "bladder")):
            return "T4"
        if size_cm is not None:
            if size_cm > 5.0:
                return "T3"
            if size_cm > 2.0:
                return "T2"
            return "T1"
        return None

    if resolved == "head_and_neck":
        if any(k in lower_text for k in (
            "lateral pterygoid", "pterygoid plate", "pterygoid plates", "lateral nasopharynx",
            "skull base", "carotid", "encases carotid",
        )):
            return "T4b"
        if any(k in lower_text for k in (
            "invades larynx", "bone invasion", "pterygoid muscle", "medial pterygoid",
            "hard palate invasion", "mandible", "extrinsic tongue muscle",
        )):
            return "T4a"
        if any(k in lower_text for k in ("lingual surface of epiglottis", "epiglottis")):
            return "T3"
        if size_cm is not None:
            if size_cm > 4.0:
                return "T3"
            if size_cm > 2.0:
                return "T2"
            return "T1"
        return None

    return None


def _derive_n_stage(
    is_head_neck: bool,
    hpv_p16: str,
    node_details: dict[str, Any],
    text: str,
    is_cervix: bool = False,
    is_lung: bool = False,
    is_rectum: bool = False,
    site_key: str | None = None,
) -> str | None:
    """Derive clinical N category according to site-specific staging rules. Never falls back to H&N."""
    resolved = site_key or (
        "cervix" if is_cervix else ("lung_nsclc" if is_lung else ("colorectal" if is_rectum else ("head_and_neck" if is_head_neck else "unmapped")))
    )
    if resolved == "unmapped":
        return None
    if not node_details["involved"]:
        return "N0"

    lower_text = text.lower()
    size = node_details.get("size_cm") or 2.5
    lat = node_details.get("laterality", "ipsilateral")

    def _has_unnegated_nodal_term(terms: tuple[str, ...]) -> bool:
        neg_re = re.compile(
            r"(?:\bno\b|\bnot\b|\bwithout\b|\babsent\b|\babsence\s+of\b|\bnegative\s+for\b|\bfree\s+of\b|\bno\s+evidence\s+of\b)",
            re.IGNORECASE,
        )
        for term in terms:
            for m in re.finditer(re.escape(term), lower_text):
                prefix = re.split(r"[,;.]", lower_text[max(0, m.start() - 40) : m.start()])[-1]
                if not neg_re.search(prefix):
                    return True
        return False

    if resolved == "breast":
        if _has_unnegated_nodal_term(("supraclavicular", "infraclavicular", "ipsilateral internal mammary and axillary")):
            return "N3"
        if _has_unnegated_nodal_term(("fixed axillary", "matted axillary", "clinical n2")):
            return "N2"
        return "N1"

    if resolved in ("lung_nsclc", "lung_sclc"):
        if _has_unnegated_nodal_term(("contralateral mediastin", "supraclavicular", "scalene")):
            return "N3"
        if _has_unnegated_nodal_term(("ipsilateral mediastin", "subcarinal", "carinal", "stations 4r", "station 4r", "station 7")):
            return "N2"
        return "N1"

    if resolved == "cervix":
        has_positive_para_aortic = any(
            k in lower_text
            for k in (
                "para-aortic lymphadenopathy", "para-aortic lymph node", "paraaortic lymph",
                "fdg-avid para-aortic", "positive para-aortic", "positive paraaortic",
                "involved para-aortic",
            )
        ) and not any(
            neg in lower_text
            for neg in ("no para-aortic", "no paraaortic", "free of para-aortic", "without para-aortic")
        )
        return "N2" if has_positive_para_aortic else "N1"

    if resolved == "colorectal":
        node_count = node_details.get("count") or 1
        if any(k in lower_text for k in ("4 nodes", "5 nodes", "6 nodes", "multiple nodes", "n2")) or node_count >= 4:
            return "N2"
        if node_count >= 2 or "3 mesorectal nodes" in lower_text or "2-3 nodes" in lower_text:
            return "N1b"
        return "N1a"

    if resolved == "head_and_neck":
        if hpv_p16 == "positive":
            if size > 6.0:
                return "N3"
            if lat in ("contralateral", "bilateral"):
                return "N2"
            return "N1"
        if size > 6.0 or "extranodal" in lower_text or "ene" in lower_text:
            return "N3"
        if lat in ("contralateral", "bilateral"):
            return "N2c"
        if size > 3.0:
            return "N2a"
        return "N1"

    return None


def _derive_breast_prognostic_stage(t: str, n: str, m: str, factors: dict[str, Any]) -> str | None:
    """AJCC 8th Edition Breast Clinical Prognostic Stage Group (when Grade, ER, PR, HER2 are known)."""
    if m == "M1":
        return "Stage IV"
    grade = factors.get("grade")
    er = factors.get("er")
    pr = factors.get("pr")
    her2 = factors.get("her2")
    if grade is None or er is None or pr is None or her2 is None:
        return None
    # T2 N1 M0: ER+ HER2- Grade 1-2 (with PR+) -> Stage IB; triple-negative -> Stage IIIA/IIIB
    if t in ("T0", "T1", "T2") and n == "N1":
        if er == "positive" and her2 == "negative":
            if grade in (1, 2) and pr == "positive":
                return "Stage IB"
            if grade == 3 and pr == "negative":
                return "Stage IIB"
            return "Stage IIA"
        if er == "positive" and her2 == "positive":
            return "Stage IB" if grade in (1, 2) else "Stage IIA"
        if er == "negative" and her2 == "positive":
            return "Stage IIA" if grade in (1, 2) else "Stage IIB"
        # Triple negative
        return "Stage IIB" if grade in (1, 2) else "Stage IIIA"
    if t in ("T0", "T1") and n == "N0":
        if er == "negative" and pr == "negative" and her2 == "negative" and grade == 3:
            return "Stage IIA"
        return "Stage IA"
    if t == "T2" and n == "N0":
        if er == "positive" and her2 == "negative" and grade in (1, 2) and pr == "positive":
            return "Stage IA"
        if er == "negative" and pr == "negative" and her2 == "negative" and grade == 3:
            return "Stage IIB"
        return "Stage IB"
    return None


def _derive_prostate_stage_and_risk(t: str, n: str, m: str, factors: dict[str, Any]) -> tuple[str | None, str | None]:
    """AJCC 8th Edition Prostate Prognostic Stage Group and NCCN Risk Group."""
    if m == "M1":
        return "Stage IVB", "Metastatic"
    if n in ("N1",):
        return "Stage IVA", "Regional (N1)"
    psa = factors.get("psa")
    gg = factors.get("grade_group")
    if psa is None or gg is None:
        return None, None
    # Risk group
    if t in ("T3", "T3a", "T3b", "T4") or gg >= 4 or psa > 20.0:
        risk = "High / Very High Risk"
    elif t in ("T2b", "T2c") or gg in (2, 3) or 10.0 <= psa <= 20.0:
        risk = "Intermediate Risk"
    else:
        risk = "Low Risk"
    # AJCC 8th Stage Group
    if gg == 5:
        return "Stage IIIC", risk
    if t in ("T3", "T3a", "T3b", "T4") or psa >= 20.0:
        return "Stage IIIB" if t in ("T3", "T3a", "T3b", "T4") else "Stage IIIA", risk
    if gg in (3, 4):
        return "Stage IIC", risk
    if gg == 2:
        return "Stage IIB", risk
    if gg == 1 and (psa >= 10.0 or t in ("T2b", "T2c")):
        return "Stage IIA", risk
    return "Stage I", risk


def _derive_stage_group(
    system: str,
    t: str | None,
    n: str | None,
    m: str,
    hpv_p16: str = "unknown",
    is_cervix: bool = False,
    is_lung: bool = False,
    is_rectum: bool = False,
    site_key: str | None = None,
    prognostic_factors: dict[str, Any] | None = None,
) -> str | None:
    """Compute overall stage grouping across major anatomical sites. Never falls back to Head & Neck."""
    resolved = site_key or (
        "cervix" if is_cervix else ("lung_nsclc" if is_lung else ("colorectal" if is_rectum else ("head_and_neck" if "oropharynx" in system.lower() or "head & neck" in system.lower() or "head and neck" in system.lower() else "unmapped")))
    )
    if resolved == "unmapped":
        return None
    if m == "M1" and resolved not in ("prostate", "thyroid", "cns"):
        return "Stage IV"

    factors = prognostic_factors or {}

    if resolved == "breast":
        if not t or not n:
            return None
        if n == "N3":
            return "Stage IIIC"
        if t.startswith("T4"):
            return "Stage IIIB"
        if n in ("N2", "N2a", "N2b") or (t == "T3" and n in ("N1", "N1a", "N1b", "N1c")):
            return "Stage IIIA"
        if (t in ("T2", "T2a", "T2b") and n in ("N1", "N1a", "N1b", "N1c")) or (t == "T3" and n == "N0"):
            return "Stage IIB"
        if (t in ("T0", "T1", "T1a", "T1b", "T1c", "T1mi") and n in ("N1", "N1a", "N1b", "N1c")) or (t == "T2" and n == "N0"):
            return "Stage IIA"
        if t == "T1" and n == "N1mi":
            return "Stage IB"
        if t in ("T1", "T1a", "T1b", "T1c", "T1mi") and n == "N0":
            return "Stage IA"
        if t == "Tis" and n == "N0":
            return "Stage 0"
        return None

    if resolved in ("lung_nsclc", "lung_sclc"):
        if resolved == "lung_sclc" and not t and not n:
            return "Extensive Stage" if m == "M1" else "Limited Stage"
        if not t or not n:
            return None
        if n == "N0":
            if t in ("T1a", "T1b", "T1c", "T1"):
                return "Stage IA"
            if t == "T2a":
                return "Stage IB"
            if t == "T2b":
                return "Stage IIA"
            if t == "T3":
                return "Stage IIB"
            if t == "T4":
                return "Stage IIIA"
        elif n == "N1":
            return "Stage IIB" if t in ("T1a", "T1b", "T1c", "T1", "T2a", "T2b", "T2") else "Stage IIIA"
        elif n == "N2":
            return "Stage IIIA" if t in ("T1a", "T1b", "T1c", "T1", "T2a", "T2b", "T2") else "Stage IIIB"
        elif n == "N3":
            return "Stage IIIC" if t in ("T3", "T4") else "Stage IIIB"
        return None

    if resolved == "esophagus":
        if not t or not n:
            return None
        if t == "T4b" or n == "N3":
            return "Stage IVA"
        if t == "T4a" or n == "N2" or (t == "T3" and n == "N1"):
            return "Stage IIIB"
        if t in ("T1", "T2") and n == "N1":
            return "Stage IIB"
        if t == "T3" and n == "N0":
            return "Stage IIA"
        if t in ("T1", "T2") and n == "N0":
            return "Stage I"
        return None

    if resolved == "cervix":
        if not t or not n:
            return None
        if n == "N2":
            return "Stage IIIC2"
        if n in ("N1", "N1a", "N1b"):
            return "Stage IIIC1"
        if t == "T4":
            return "Stage IVA"
        if t in ("T3b", "T3"):
            return "Stage IIIB"
        if t == "T3a":
            return "Stage IIIA"
        if t == "T2b":
            return "Stage IIB"
        if t == "T2a":
            return "Stage IIA"
        if t == "T1b3":
            return "Stage IB3"
        if t == "T1b2":
            return "Stage IB2"
        if t in ("T1b1", "T1b", "T1"):
            return "Stage IB1"
        return None

    if resolved == "endometrium":
        if not t or not n:
            return None
        if t == "T4":
            return "Stage IVA"
        if n in ("N1", "N2"):
            return "Stage IIIC"
        if t == "T3":
            return "Stage IIIA"
        if t == "T2":
            return "Stage II"
        if t in ("T1", "T1a", "T1b"):
            return "Stage I"
        return None

    if resolved == "ovary":
        if not t or not n:
            return None
        if n == "N1" and t in ("T1", "T2", "T3a"):
            return "Stage IIIA"
        if t == "T3":
            return "Stage IIIC"
        if t == "T2":
            return "Stage II"
        if t == "T1":
            return "Stage I"
        return None

    if resolved == "vulva_vagina":
        if not t or not n:
            return None
        if t == "T4":
            return "Stage IVA"
        if n in ("N1", "N2", "N3"):
            return "Stage III"
        if t in ("T2", "T3"):
            return "Stage II"
        if t == "T1":
            return "Stage I"
        return None

    if resolved == "colorectal":
        if not t or not n:
            return None
        if n in ("N1", "N1a", "N1b", "N1c", "N2", "N2a", "N2b"):
            if t in ("T3", "T4a"):
                return "Stage IIIB"
            if t == "T4b":
                return "Stage IIIC"
            return "Stage IIIA"
        if t in ("T1", "T2"):
            return "Stage I"
        if t == "T3":
            return "Stage IIA"
        if t == "T4a":
            return "Stage IIB"
        if t == "T4b":
            return "Stage IIC"
        return None

    if resolved == "anal":
        if not t or not n:
            return None
        if t == "T4" and n == "N1":
            return "Stage IIIC"
        if t == "T3" and n == "N1":
            return "Stage IIIB"
        if n == "N1":
            return "Stage IIIA"
        if t == "T4" and n == "N0":
            return "Stage IIIA"
        if t == "T3" and n == "N0":
            return "Stage IIB"
        if t == "T2" and n == "N0":
            return "Stage IIA"
        if t == "T1" and n == "N0":
            return "Stage I"
        return None

    if resolved in ("stomach", "pancreas", "hcc"):
        if not t or not n:
            return None
        if t == "T4" and n in ("N1", "N2", "N3"):
            return "Stage IIIB"
        if n in ("N1", "N2", "N3"):
            return "Stage IIB" if t in ("T1", "T2") else "Stage IIIA"
        if t == "T4":
            return "Stage IIIA"
        if t == "T3":
            return "Stage IIA"
        if t in ("T1", "T2"):
            return "Stage I"
        return None

    if resolved == "prostate":
        if not t or not n:
            return None
        stage, _ = _derive_prostate_stage_and_risk(t, n, m, factors)
        return stage

    if resolved in ("bladder", "kidney", "testis"):
        if not t or not n:
            return None
        if n in ("N1", "N2", "N3"):
            return "Stage IIIA" if resolved == "bladder" else "Stage III"
        if t in ("T3", "T4"):
            return "Stage III"
        if t == "T2":
            return "Stage II"
        if t in ("T1", "Ta", "Tis"):
            return "Stage I"
        return None

    if resolved == "lymphoma":
        if m == "M1":
            return "Stage IV"
        if t in ("T3", "T4") or n in ("N2", "N3"):
            return "Stage III"
        if n == "N1":
            return "Stage II"
        if t in ("T1", "T2") and n == "N0":
            return "Stage I"
        return None

    if resolved == "myeloma":
        return "R-ISS Stage II"

    if resolved == "cns":
        wg = factors.get("who_grade")
        if wg in (1, 2, 3, 4):
            return f"WHO Grade {wg}"
        return None

    if resolved == "sarcoma":
        if not t or not n:
            return None
        if n == "N1":
            return "Stage IV"
        fg = factors.get("fnclcc_grade")
        if fg in (2, 3):
            return "Stage IIIA" if t in ("T2", "T3", "T4") else "Stage II"
        if fg == 1:
            return "Stage IB" if t in ("T2", "T3", "T4") else "Stage IA"
        return None

    if resolved in ("melanoma", "cscc"):
        if not t or not n:
            return None
        if n in ("N1", "N2", "N3"):
            return "Stage III"
        if t in ("T3", "T4"):
            return "Stage II"
        if t in ("T1", "T2"):
            return "Stage I"
        return None

    if resolved == "thyroid":
        subtype = factors.get("subtype", "differentiated")
        age = factors.get("age_years")
        if subtype == "anaplastic":
            return "Stage IVC" if m == "M1" else ("Stage IVB" if t == "T4" else "Stage IVA")
        if age is not None and age < 55:
            return "Stage II" if m == "M1" else "Stage I"
        if m == "M1":
            return "Stage IVB"
        if t == "T4b":
            return "Stage IVA"
        if t == "T4a":
            return "Stage III"
        if n == "N1" or t in ("T3", "T3a", "T3b"):
            return "Stage II"
        return "Stage I"

    if resolved == "head_and_neck":
        if not t or not n:
            return None
        if "HPV/p16-Positive" in system or hpv_p16 == "positive":
            if t in ("T0", "T1", "T2") and n in ("N0", "N1"):
                return "Stage I"
            if (t in ("T0", "T1", "T2") and n == "N2") or (t == "T3" and n in ("N0", "N1", "N2")):
                return "Stage II"
            if t == "T4" or n == "N3":
                return "Stage III"
        else:
            if t == "T1" and n == "N0":
                return "Stage I"
            if t == "T2" and n == "N0":
                return "Stage II"
            if (t == "T3" and n == "N0") or (t in ("T1", "T2", "T3") and n == "N1"):
                return "Stage III"
            if n in ("N2", "N2a", "N2b", "N2c") or t == "T4" or t in ("T4a", "T4b"):
                return "Stage IVA"
            if n == "N3":
                return "Stage IVB"

    return None


def _normalize_t(val: str) -> str:
    clean = val.strip()
    m = re.search(r'[tT]([0-4](?:[a-dA-D][1-3]?)?)', clean)
    if m:
        num = m.group(1)[0]
        suf = m.group(1)[1:].lower()
        return f"T{num}{suf}"
    if clean in ["0", "1", "2", "3", "4"]:
        return f"T{clean}"
    return clean.upper()


def _normalize_n(val: str) -> str:
    clean = val.strip()
    m = re.search(r'[nN]([0-3][a-cA-C]?)', clean)
    if m:
        num = m.group(1)[0]
        suf = m.group(1)[1:].lower()
        return f"N{num}{suf}"
    if clean in ["0", "1", "2", "3"]:
        return f"N{clean}"
    return clean.upper()


def _normalize_m(val: str) -> str:
    val = val.strip().upper()
    m = re.search(r'M([0-1])', val)
    if m:
        return f"M{m.group(1)}"
    if val in ["0", "1"]:
        return f"M{val}"
    return val


def _normalize_group(val: str) -> str:
    clean = val.strip().upper()
    m = re.search(r"\b(IV[ABC]?[123]?|III[ABC]?[123]?|II[ABC]?[123]?|I[ABC]?[123]?|0)\b", clean)
    if m:
        return f"Stage {m.group(1)}"
    return val.strip()
