"""Non-destructive, context-safe clinical abbreviation normalizer for STG-00."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class NormalizationResult:
    """Result of normalizing clinical shorthand while preserving original raw text."""

    raw_text: str
    normalized_text: str
    expansions_applied: list[str] = field(default_factory=list)


_UNAMBIGUOUS_SLASH_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"(?<!\w)P/R(?!\w)", re.IGNORECASE), "per rectal examination", "P/R"),
    (re.compile(r"(?<!\w)P/V(?!\w)", re.IGNORECASE), "per vaginal examination", "P/V"),
    (re.compile(r"(?<!\w)P/S(?!\w)", re.IGNORECASE), "per speculum examination", "P/S"),
    (re.compile(r"(?<!\w)K/C/O(?!\w)", re.IGNORECASE), "known case of", "K/C/O"),
    (re.compile(r"(?<!\w)H/O(?!\w)", re.IGNORECASE), "history of", "H/O"),
    (re.compile(r"(?<!\w)C/O(?!\w)", re.IGNORECASE), "complaining of", "C/O"),
    (re.compile(r"(?<!\w)O/E(?!\w)", re.IGNORECASE), "on examination", "O/E"),
    (re.compile(r"(?<!\w)L/E(?!\w)", re.IGNORECASE), "local examination", "L/E"),
    (re.compile(r"(?<!\w)S/P(?!\w)", re.IGNORECASE), "status post", "S/P"),
    (re.compile(r"(?<!\w)B/L(?!\w)", re.IGNORECASE), "bilateral", "B/L"),
    (re.compile(r"(?<!\w)U/L(?!\w)", re.IGNORECASE), "unilateral", "U/L"),
    (re.compile(r"(?<!\w)C/L(?!\w)", re.IGNORECASE), "contralateral", "C/L"),
    (re.compile(r"(?<!\w)I/L(?!\w)", re.IGNORECASE), "ipsilateral", "I/L"),
    (
        re.compile(r"(?<!\w)TAH[\-+ ]BSO(?!\w)", re.IGNORECASE),
        "total abdominal hysterectomy with bilateral salpingo-oophorectomy",
        "TAH-BSO",
    ),
    (re.compile(r"\bPET[\-]?CT\b", re.IGNORECASE), "FDG PET-CT", "PET-CT"),
)

_UNAMBIGUOUS_WORD_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bHPE\b", re.IGNORECASE), "histopathological examination", "HPE"),
    (re.compile(r"\bFNAC\b", re.IGNORECASE), "fine needle aspiration cytology", "FNAC"),
    (re.compile(r"\bFNA\b", re.IGNORECASE), "fine needle aspiration cytology", "FNA"),
    (re.compile(r"\bCECT\b", re.IGNORECASE), "contrast-enhanced CT", "CECT"),
    (re.compile(r"\bHRCT\b", re.IGNORECASE), "high-resolution CT", "HRCT"),
    (re.compile(r"\bNCCT\b", re.IGNORECASE), "non-contrast CT", "NCCT"),
    (re.compile(r"\bCEMRI\b", re.IGNORECASE), "contrast-enhanced MRI", "CEMRI"),
    (re.compile(r"\bmpMRI\b", re.IGNORECASE), "multiparametric MRI", "mpMRI"),
    (re.compile(r"\bUSG\b", re.IGNORECASE), "ultrasound", "USG"),
    (re.compile(r"\bIHC\b", re.IGNORECASE), "immunohistochemistry", "IHC"),
    (re.compile(r"\bEUS\b", re.IGNORECASE), "endoscopic ultrasound", "EUS"),
    (re.compile(r"\bEBUS\b", re.IGNORECASE), "endobronchial ultrasound", "EBUS"),
    (re.compile(r"\bDLS\b", re.IGNORECASE), "direct laryngoscopy", "DLS"),
    (re.compile(r"\bEUA\b", re.IGNORECASE), "examination under anesthesia", "EUA"),
    (re.compile(r"\bLVI\b", re.IGNORECASE), "lymphovascular invasion", "LVI"),
    (re.compile(r"\bLVSI\b", re.IGNORECASE), "lymphovascular space invasion", "LVSI"),
    (re.compile(r"\bPNI\b", re.IGNORECASE), "perineural invasion", "PNI"),
    (re.compile(r"\bENE\b", re.IGNORECASE), "extranodal extension", "ENE"),
    (re.compile(r"\bDOI\b", re.IGNORECASE), "depth of invasion", "DOI"),
    (re.compile(r"\bNACT\b", re.IGNORECASE), "neoadjuvant chemotherapy", "NACT"),
    (re.compile(r"\bNACRT\b", re.IGNORECASE), "neoadjuvant chemoradiotherapy", "NACRT"),
    (re.compile(r"\b(?:CCRT|CTRT)\b", re.IGNORECASE), "concurrent chemoradiotherapy", "CCRT/CTRT"),
    (re.compile(r"\bPORT\b", re.IGNORECASE), "post-operative radiotherapy", "PORT"),
    (re.compile(r"\bWLE\b", re.IGNORECASE), "wide local excision", "WLE"),
    (re.compile(r"\bMRM\b", re.IGNORECASE), "modified radical mastectomy", "MRM"),
    (re.compile(r"\bBCS\b", re.IGNORECASE), "breast-conserving surgery", "BCS"),
    (re.compile(r"\bSLNB\b", re.IGNORECASE), "sentinel lymph node biopsy", "SLNB"),
    (re.compile(r"\bALND\b", re.IGNORECASE), "axillary lymph node dissection", "ALND"),
    (re.compile(r"\bRPLND\b", re.IGNORECASE), "retroperitoneal lymph node dissection", "RPLND"),
    (re.compile(r"\bPLND\b", re.IGNORECASE), "pelvic lymph node dissection", "PLND"),
    (re.compile(r"\bLAR\b", re.IGNORECASE), "low anterior resection", "LAR"),
    (re.compile(r"\bAPR\b", re.IGNORECASE), "abdominoperineal resection", "APR"),
    (re.compile(r"\bTME\b", re.IGNORECASE), "total mesorectal excision", "TME"),
    (re.compile(r"\bRP\b"), "radical prostatectomy", "RP"),
    (re.compile(r"\bICBT\b", re.IGNORECASE), "intracavitary brachytherapy", "ICBT"),
    (re.compile(r"\bISBT\b", re.IGNORECASE), "interstitial brachytherapy", "ISBT"),
    (re.compile(r"\bLNs\b"), "lymph nodes", "LNs"),
    (re.compile(r"\bLN\b"), "lymph node", "LN"),
    (re.compile(r"\bSCLN\b", re.IGNORECASE), "supraclavicular lymph node", "SCLN"),
    (re.compile(r"\bRPLN\b", re.IGNORECASE), "retroperitoneal lymph node", "RPLN"),
    (re.compile(r"\bSVI\b", re.IGNORECASE), "seminal vesicle invasion", "SVI"),
    (re.compile(r"\bEPE\b", re.IGNORECASE), "extraprostatic extension", "EPE"),
    (re.compile(r"\bNED\b", re.IGNORECASE), "no evidence of disease", "NED"),
)

_ANAT_SITES = (
    "breast|lung|tonsil|kidney|ovary|cheek|tongue|neck|axilla|lobe|parotid|testis|eye|orbit|ureter|pleura|adrenal"
)
_RT_LAT_RE = re.compile(rf"\bRt\.?\s+({_ANAT_SITES})\b", re.IGNORECASE)
_LT_LAT_RE = re.compile(rf"\bLt\.?\s+({_ANAT_SITES})\b", re.IGNORECASE)


def _window_has(text: str, start: int, end: int, tokens: tuple[str, ...], window: int = 65) -> bool:
    snippet = text[max(0, start - window) : min(len(text), end + window)].lower()
    return any(tok in snippet for tok in tokens)


def normalize_clinical_text(text: str, site_hint: str | None = None) -> NormalizationResult:
    """Expand unambiguous and context-verified clinical abbreviations without mutating raw_text."""
    if not text:
        return NormalizationResult(raw_text=text, normalized_text=text, expansions_applied=[])

    out = text
    expansions: list[str] = []
    hint = (site_hint or "").lower()

    # 1. Lateralizing Rt./Lt. before anatomical sites
    if _RT_LAT_RE.search(out):
        out = _RT_LAT_RE.sub(r"right \1", out)
        expansions.append("Rt.->right")
    if _LT_LAT_RE.search(out):
        out = _LT_LAT_RE.sub(r"left \1", out)
        expansions.append("Lt.->left")

    # 1b. Site-aware ECE expansion (prostate/pelvis -> extracapsular extension; H&N/other -> extranodal extension)
    ece_re = re.compile(r"\bECE\b", re.IGNORECASE)
    if ece_re.search(out):
        def _replace_ece(match: re.Match[str]) -> str:
            is_prostate_ctx = any(k in hint for k in ("prostate", "pelv", "gu")) or _window_has(
                out,
                match.start(),
                match.end(),
                ("prostate", "svi", "seminal", "mpmri", "pi-rads", "gleason", "psa", "epe", "capsule"),
                window=100,
            )
            return "extracapsular extension" if is_prostate_ctx else "extranodal extension"

        out = ece_re.sub(_replace_ece, out)
        expansions.append("ECE->context_aware")

    # 2. Unambiguous slash & word-boundary rules
    for pattern, repl, label in _UNAMBIGUOUS_SLASH_RULES + _UNAMBIGUOUS_WORD_RULES:
        if pattern.search(out):
            out = pattern.sub(repl, out)
            expansions.append(f"{label}->{repl}")

    # 3. Strict context-gated disambiguation
    def _sub_bm(m: re.Match[str]) -> str:
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("biopsy", "aspirate", "myeloma", "lymphoma", "leukemia", "plasma cell", "trephine")) or any(
            k in hint for k in ("myeloma", "lymphoma", "leukemia")
        ):
            expansions.append("BM->bone marrow")
            return "bone marrow"
        if _window_has(out, s, e, ("edema", "ring-enhancing", "srs", "wbrt", "intracranial", "metast")):
            expansions.append("BM->brain metastases")
            return "brain metastases"
        return m.group(0)

    out = re.sub(r"\bBM\b", _sub_bm, out)

    def _sub_pr(m: re.Match[str]) -> str:
        tok = m.group(0)
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("bleed", "rectal", "digital")):
            expansions.append("PR->per rectal")
            return "per rectal"
        if tok.upper() == "PR+":
            expansions.append("PR+->PR-positive (progesterone receptor positive)")
            return "PR-positive (progesterone receptor positive)"
        if tok.upper() == "PR-":
            expansions.append("PR-->PR-negative (progesterone receptor negative)")
            return "PR-negative (progesterone receptor negative)"
        if _window_has(out, s, e, ("er/", "er+", "er-", "estrogen receptor", "her2", "immunohistochemistry", "ihc", "positive", "negative")) or "breast" in hint:
            expansions.append("PR->progesterone receptor")
            return "progesterone receptor"
        if _window_has(out, s, e, ("recist", "neoadjuvant", "post-chemo", "response")):
            expansions.append("PR->partial response")
            return "partial response"
        return tok

    out = re.sub(r"\bPR[+\-]?(?=\s|,|;|$)", _sub_pr, out)

    def _sub_rt(m: re.Match[str]) -> str:
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("gy", "fraction", "#", "adjuvant", "concurrent", "definitive", "post-op", "chemo")):
            expansions.append("RT->radiotherapy")
            return "radiotherapy"
        return m.group(0)

    out = re.sub(r"\bRT\b", _sub_rt, out)

    def _sub_ct(m: re.Match[str]) -> str:
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("contrast-enhanced", "high-resolution", "non-contrast", "chest", "pet"), window=25):
            return m.group(0)
        if _window_has(out, s, e, ("scan", "abdomen", "pelvis", "neck", "brain", "thorax")):
            expansions.append("CT->computed tomography")
            return "computed tomography"
        if _window_has(out, s, e, ("cycle", "neoadjuvant", "adjuvant", "concurrent", "platinum", "cisplatin", "paclitaxel")):
            expansions.append("CT->chemotherapy")
            return "chemotherapy"
        return m.group(0)

    out = re.sub(r"(?<!-)\bCT\b", _sub_ct, out)

    def _sub_scc(m: re.Match[str]) -> str:
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("biopsy", "histology", "pathology", "histopathological", "keratinizing", "differentiated", "grade")):
            expansions.append("SCC->squamous cell carcinoma")
            return "squamous cell carcinoma"
        if _window_has(out, s, e, ("epidural", "cord", "weakness", "paraparesis", "mscc", "thoracic spine")):
            expansions.append("SCC->spinal cord compression")
            return "spinal cord compression"
        return m.group(0)

    out = re.sub(r"\bSCC\b", _sub_scc, out)

    def _sub_cr(m: re.Match[str]) -> str:
        s, e = m.start(), m.end()
        if _window_has(out, s, e, ("recist", "clinical", "pathologic", "neoadjuvant", "post-treatment")):
            expansions.append("CR->complete response")
            return "complete response"
        return m.group(0)

    out = re.sub(r"\bCR\b", _sub_cr, out)

    return NormalizationResult(
        raw_text=text,
        normalized_text=out,
        expansions_applied=expansions,
    )


_TNM_SHORTHAND_RE = re.compile(
    r"^(yc|yp|c|p|r|a)?(?:([tnm]))?([0-4][a-c]?|is|x)$",
    re.IGNORECASE,
)
_EXPLICIT_NONE_RE = re.compile(
    r"^(?:nil|none|no|n/?a|nkda|no\s{1,3}known\s{1,3}(?:comorbidit(?:y|ies)|allergies)|not\s{1,3}applicable|none\s{1,3}reported|nil\s{1,3}known)[.!]?$",
    re.IGNORECASE,
)


def normalize_tnm_component(value: str | None, component: str) -> str:
    """Normalize shorthand or prefixed T, N, or M category (e.g., '1' -> 'T1', '2c' -> 'N2c', '0' -> 'M0')."""
    raw = (value or "").strip()
    if not raw:
        return ""
    comp = component.strip().upper()
    if comp not in ("T", "N", "M"):
        return raw
    m = _TNM_SHORTHAND_RE.match(raw)
    if not m:
        return raw
    prefix = (m.group(1) or "").lower()
    explicit_comp = (m.group(2) or "").upper()
    if explicit_comp and explicit_comp != comp:
        return raw
    suffix = m.group(3).lower()
    return f"{prefix}{comp}{suffix}"


def is_explicitly_answered_none(val: Any) -> bool:
    """Return True when a field or reply explicitly states None/Nil/No/NA/NKDA."""
    if isinstance(val, str):
        return bool(_EXPLICIT_NONE_RE.match(val.strip()))
    if isinstance(val, (list, tuple, set)):
        items = [x for x in val if str(x or "").strip()]
        return bool(items) and all(is_explicitly_answered_none(str(x)) for x in items)
    return False

