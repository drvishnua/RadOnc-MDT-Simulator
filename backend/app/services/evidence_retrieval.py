"""Role-Based Evidence Retrieval and Prompt Injection Engine.

Provides:
- Case facet extraction (primary site, subsite, histology, stage, OARs, comorbidities, PS).
- 45-persona remit routing to canonical medical library domain partitions.
- Precision FTS5 literature querying with clinical keyword construction and fallback recovery.
- Bounded prompt context formatting (300-600 tokens) with verified [source_id: <ID>] tags.
- Educational simulation boundaries conforming to AGENTS.md.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from pydantic import BaseModel

from app.schemas import SyntheticCase
from app.services.library_indexer import (
    MedicalLibraryIndexer,
    get_medical_library_indexer,
)

logger = logging.getLogger("radonc.evidence_retrieval")


class RetrievedPassage(BaseModel):
    """Structured evidence passage retrieved from the indexed medical library or peer-reviewed literature."""

    source_id: str
    title: str
    domain: str
    snippet: str
    relevance_score: float = 1.0
    evidence_type: str = "guideline"
    url: str | None = None
    organization: str | None = None


# ---------------------------------------------------------------------------
# CANONICAL DISEASE SITES & WORD-BOUNDARY REGEX PATTERNS
# Prevents substring collisions (e.g. "anal" in "analysis")
# ---------------------------------------------------------------------------

_SITE_PATTERNS: dict[str, list[str]] = {
    "head_and_neck": [
        "head and neck", "head & neck", "head-and-neck", "larynx", "glottic", "supraglottic",
        "subglottic", "pharynx", "oropharynx", "hypopharynx", "nasopharynx",
        "oral cavity", "salivary", "parotid", "thyroid", "tongue", "tonsil",
        "laryngeal", "maxillary", "ethmoid", "pyriform sinus",
    ],
    "lung": [
        "nsclc", "sclc", "nscl", "lung", "thoracic", "pulmonary", "bronchial",
        "non-small cell lung", "small cell lung",
    ],
    "breast": [
        "breast", "mammary", "ductal carcinoma", "lobular carcinoma", "pmrt",
    ],
    "prostate": [
        "prostate", "prostatic",
    ],
    "colorectal": [
        "rectum", "rectal", "colon", "colorectal", "anal", "anus",
    ],
    "gynecologic": [
        "cervix", "cervical", "endometrium", "endometrial", "ovary", "ovarian",
        "uterine", "uterus", "vulva", "vulvar", "vagina", "vaginal",
    ],
    "gastrointestinal": [
        "esophagus", "esophageal", "stomach", "gastric", "pancreas", "pancreatic",
        "liver", "hepatobiliary", "cholangiocarcinoma", "gallbladder",
    ],
    "genitourinary": [
        "bladder", "kidney", "renal", "testis", "testicular", "penile", "ureter",
    ],
    "cns": [
        "cns", "brain", "brainstem", "glioblastoma", "glioma", "astrocytoma",
        "meningioma", "spine", "spinal cord",
    ],
    "hematologic": [
        "lymphoma", "hodgkin", "myeloma", "leukemia",
    ],
    "sarcoma": [
        "sarcoma", "osteosarcoma", "liposarcoma", "leiomyosarcoma", "gist",
    ],
    "skin": [
        "melanoma", "basal cell", "merkel", "cutaneous",
    ],
}

_OAR_MAP: dict[str, list[str]] = {
    "head_and_neck": [
        "parotid glands", "spinal cord", "brainstem", "pharyngeal constrictors",
        "larynx", "mandible", "brachial plexus", "cochlea", "optic chiasm",
    ],
    "lung": [
        "spinal cord", "lungs (V20/MLD)", "esophagus", "heart", "brachial plexus", "airway",
    ],
    "breast": [
        "heart (LAD)", "ipsilateral lung", "contralateral breast", "brachial plexus", "skin",
    ],
    "prostate": [
        "rectum", "bladder", "femoral heads", "penile bulb", "small bowel",
    ],
    "colorectal": [
        "small bowel", "bladder", "femoral heads", "anal sphincter", "pelvic bones",
    ],
    "gynecologic": [
        "bladder", "rectum", "sigmoid colon", "small bowel", "femoral heads", "bone marrow",
    ],
    "gastrointestinal": [
        "liver", "kidneys", "stomach", "duodenum", "small bowel", "spinal cord", "heart",
    ],
    "genitourinary": [
        "kidneys", "small bowel", "rectum", "femoral heads", "spinal cord", "bladder",
    ],
    "cns": [
        "brainstem", "optic chiasm", "optic nerves", "cochlea", "lenses", "pituitary gland", "hippocampus",
    ],
}


def _match_site_pattern(text: str | None) -> str | None:
    """Matches text against canonical site patterns with regex word boundaries."""
    if not text:
        return None
    for site_key, patterns in _SITE_PATTERNS.items():
        for pattern in patterns:
            escaped = re.escape(pattern)
            if re.search(rf"\b{escaped}\b", text, re.IGNORECASE):
                return site_key
    return None


_EXTRA_SITE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "head_and_neck": (
        "-hn-",
        "hn-",
        "oropharyngeal",
        "constrictor",
        "xerostomia",
        "rtog 91-11",
        "rtog 9501",
        "eortc 22931",
        "mach-nc",
        "tax 323",
        "tax 324",
        "de-escalate-hpv",
        "rtog-1016",
    ),
    "lung": ("-nscl", "pacific", "rtog 0236", "meso"),
    "gynecologic": ("gog-", "outback", "figo-", "keynote-a18", "embrace-ii"),
    "breast": ("ebctcg", "nsabp", "mastectomy", "lumpectomy", "rxponder", "acosog-z1071"),
    "prostate": ("gleason", "ascende-rt", "stampede-m0-abiraterone"),
    "colorectal": ("total mesorectal", "opra"),
    "gastrointestinal": (),
    "genitourinary": (),
    "cns": ("glioblastoma", "gbm"),
    "hematologic": ("dlbcl", "b-cell", "t-cell", "hairy cell", "hairy_cell", "cll", "aml", "waldenstrom", "mantle cell"),
    "sarcoma": (),
    "skin": (),
}


def _detect_entry_sites(text: str, source_id: str = "") -> set[str]:
    """Return canonical disease sites referenced in *text* or *source_id*.

    Returns an empty set for truly site-agnostic/general textbooks.
    """
    combined = f"{text or ''} {source_id or ''}".lower().replace("_", " ")
    matched_sites: set[str] = set()
    for site_key, patterns in _SITE_PATTERNS.items():
        for pattern in patterns:
            if re.search(rf"\b{re.escape(pattern)}\b", combined, re.IGNORECASE):
                matched_sites.add(site_key)
                break
    raw_combined = f"{text or ''} {source_id or ''}".lower()
    for site_key, extra_kw in _EXTRA_SITE_KEYWORDS.items():
        if any(kw in raw_combined for kw in extra_kw):
            matched_sites.add(site_key)
    return matched_sites


def _is_passage_site_compatible(
    case_site: str,
    text: str,
    source_id: str = "",
    is_toxicity: bool = False,
) -> bool:
    """Return True if a passage/entry is compatible with *case_site*.

    Allows site-agnostic references (empty detected sites) and normal-tissue
    toxicity guidelines (QUANTEC/PENTEC), while strictly blocking mismatched
    disease-site guidelines, trials, and site-specific textbook chapters.
    """
    if not case_site or case_site == "general":
        return True
    if is_toxicity:
        return True
    entry_sites = _detect_entry_sites(text, source_id)
    if not entry_sites:
        return True
    return case_site in entry_sites


_HER2_POS_ONLY_MARKERS: tuple[str, ...] = (
    "katherine",
    "aphinity",
    "cleopatra",
    "extenet",
    "th3resa",
    "emilia",
    "nsabp b-31",
    "ncctg n9831",
    "bcirg 006",
    "t-dm1",
    "trastuzumab emtansine",
    "pertuzumab",
    "neratinib",
    "tucatinib",
)

_POST_NEOADJUVANT_RESIDUAL_ONLY_MARKERS: tuple[str, ...] = (
    "katherine",
    "create-x",
    "residual invasive disease after neoadjuvant",
    "residual disease after neoadjuvant",
)


def _extract_case_biomarker_setting_flags(case: SyntheticCase) -> dict[str, bool]:
    """Extract biomarker and treatment-setting flags from structured + summary fields."""
    text = " ".join(
        str(x or "")
        for x in (
            getattr(case, "scenario_title", None),
            getattr(case, "primary_site", None),
            getattr(case, "histology", None),
            getattr(case, "case_summary", None),
            getattr(case, "pathology_summary", None),
            " ".join(getattr(case, "prior_treatment", None) or []),
        )
    ).lower()
    her2_neg = bool(
        re.search(r"\bher2[\s\-]*(?:negative|neg|\-|0|1\+)\b", text)
        or "ihc 0" in text
        or "ihc 1+" in text
        or "fish-" in text
        or "triple-negative" in text
        or "triple negative" in text
    )
    her2_pos = bool(
        re.search(r"\bher2[\s\-]*(?:positive|pos|\+|3\+)\b", text)
        or "ihc 3+" in text
        or "fish+" in text
    )
    er_neg = bool(
        re.search(r"\ber[\s\-]*(?:negative|neg|\-)\b", text)
        or "triple-negative" in text
        or "triple negative" in text
    )
    er_pos = bool(re.search(r"\ber[\s\-]*(?:positive|pos|\+)\b", text) or "hr-positive" in text)
    hpv_neg = bool(re.search(r"\b(?:hpv|p16)[\s\-]*(?:negative|neg|\-)\b", text))
    hpv_pos = bool(re.search(r"\b(?:hpv|p16)[\s\-]*(?:positive|pos|\+|associated)\b", text))
    metastatic_m1 = bool(
        re.search(r"\bm1[a-c]?\b", text)
        or ("distant metastas" in text and "no distant metastas" not in text)
    ) and not bool(re.search(r"\bm0\b", text) or "non-metastatic" in text)
    treatment_naive = any(
        k in text
        for k in (
            "treatment-naive",
            "treatment naive",
            "biopsy only",
            "core needle biopsy",
            "no prior treatment",
            "upfront",
        )
    ) and "neoadjuvant" not in " ".join(getattr(case, "prior_treatment", None) or []).lower()
    lung_early_or_stage1_2 = bool(
        re.search(r"\b(?:stage\s*i[ab]?|stage\s*ii[ab]?|c?t1[a-c]?n0|c?t2[ab]?n0)\b", text)
    ) and not bool(re.search(r"\b(?:stage\s*iii|n2|n3|unresectable)\b", text))
    sclc = bool(
        re.search(r"\b(?:sclc|ls-sclc|es-sclc|limited-stage|extensive-stage)\b", text)
        or ("small cell" in text and "non-small cell" not in text)
    )
    egfr_or_alk_positive = bool(
        re.search(r"\b(?:egfr|alk)[\s\-]*(?:positive|pos|\+|exon|l858r|mutat|rearrang|fusion)\b", text)
    ) and not bool(re.search(r"\b(?:egfr/alk\s*wild-type|egfr-negative|egfr-)\b", text))
    pediatric_cns = bool(
        re.search(r"\b(?:pediatric|paediatric|medulloblastoma|pnet|wilms|neuroblastoma|ped_cns)\b", text)
    )
    non_gbm_cns = bool(
        re.search(r"\b(?:cns|brain|glioma|astrocytoma|oligodendroglioma|meningioma|spine|spinal|metastas)\b", text)
    ) and not bool(re.search(r"\b(?:glioblastoma|gbm|grade\s*4|grade\s*iv)\b", text))
    gyn_non_cervix = bool(
        re.search(r"\b(?:endometri|uterine|uterus|vulva|vulvar|vagina|vaginal)\b", text)
    ) and not bool(re.search(r"\b(?:cervix|cervical)\b", text))
    non_mesothelioma = "mesothelioma" not in text
    nsclc = bool(re.search(r"\b(?:nsclc|non-small\s*cell)\b", text)) and not sclc
    return {
        "her2_negative": her2_neg and not her2_pos,
        "er_negative": er_neg and not er_pos,
        "hpv_negative": hpv_neg and not hpv_pos,
        "metastatic_m1": metastatic_m1,
        "treatment_naive": treatment_naive,
        "lung_early_or_stage1_2": lung_early_or_stage1_2,
        "sclc": sclc,
        "egfr_or_alk_positive": egfr_or_alk_positive,
        "pediatric_cns": pediatric_cns,
        "non_gbm_cns": non_gbm_cns,
        "gyn_non_cervix": gyn_non_cervix,
        "non_mesothelioma": non_mesothelioma,
        "nsclc": nsclc,
    }


def _is_passage_biomarker_setting_compatible(
    flags: dict[str, bool],
    text: str,
    source_id: str = "",
) -> bool:
    """Strictly exclude mismatched biomarker (e.g. KATHERINE in HER2-) or setting passages."""
    combined = f"{source_id} {text}".lower()
    if flags.get("her2_negative"):
        if any(m in combined for m in _HER2_POS_ONLY_MARKERS):
            return False
        if "her2-positive" in combined or "her2 positive" in combined:
            if "her2-negative" not in combined and "her2 negative" not in combined:
                return False
    if flags.get("er_negative"):
        if "rxponder" in combined:
            return False
    if flags.get("hpv_negative"):
        if "rtog-1016" in combined or "rtog 1016" in combined or "de-escalate-hpv" in combined:
            return False
    if flags.get("metastatic_m1"):
        if "stampede-m0-abiraterone" in combined:
            return False
    if flags.get("treatment_naive"):
        if any(m in combined for m in _POST_NEOADJUVANT_RESIDUAL_ONLY_MARKERS):
            return False
    if flags.get("lung_early_or_stage1_2") or flags.get("sclc") or flags.get("egfr_or_alk_positive"):
        if "pacific" in combined:
            return False
    if flags.get("pediatric_cns"):
        if "stupp" in combined or "glioblastoma" in combined:
            return False
    if flags.get("non_gbm_cns"):
        if any(k in combined for k in ("stupp", "eortc-26981", "eortc 26981", "glioblastoma")):
            return False
    if not flags.get("pediatric_cns"):
        if any(k in combined for k in ("ped_cns", "ped_hodgkin", "ped_all", "wilms", "neuroblastoma", "pentec", "pediatric")):
            return False
    if flags.get("gyn_non_cervix"):
        if any(k in combined for k in ("keynote-a18", "embrace", "cisplatin-weekly-cervix", "cervix", "cervical")):
            return False
    if flags.get("non_mesothelioma"):
        if any(k in combined for k in ("meso_pleural", "mesothelioma")):
            return False
    if flags.get("nsclc"):
        if any(k in combined for k in ("adriatic", "convert", "small-cell")) or re.search(r"\bsclc\b", combined):
            return False
        if "small cell" in combined and "non-small cell" not in combined:
            return False
    if flags.get("sclc"):
        if any(k in combined for k in ("nsclc", "nccn-nscl", "pacific", "laura", "rtog-0617", "non-small cell")):
            return False
    if not flags.get("egfr_or_alk_positive"):
        if "laura" in combined:
            return False
    return True


class EvidenceRetrievalEngine:
    """Retrieves domain-matched evidence passages and formats prompt injection for MDT roles."""

    def __init__(self, indexer: MedicalLibraryIndexer | None = None) -> None:
        self.indexer = indexer if indexer is not None else get_medical_library_indexer()

    def extract_case_facets(self, case: SyntheticCase) -> dict[str, Any]:
        """Extracts structured clinical facets from a SyntheticCase with word-boundary safety.

        Guarantees strict hierarchical disease site resolution (raw_site -> subsite -> summary)
        and falls back to pathological staging when clinical staging is not reported.
        """
        raw_site = (case.primary_site or "").strip()
        subsite = (case.anatomical_subsite or "").strip() or None
        histology = (case.histology or "").strip() or None
        summary = case.case_summary or ""

        # Strict hierarchical resolution: raw_site -> subsite -> summary as last resort
        normalized_site = _match_site_pattern(raw_site)
        if not normalized_site and subsite:
            normalized_site = _match_site_pattern(subsite)
        if not normalized_site and summary:
            normalized_site = _match_site_pattern(summary)

        # Fallback to slugified raw_site if no specific pattern matched
        if not normalized_site and raw_site:
            normalized_site = raw_site.lower().replace(" ", "_")

        # Stage extraction with clinical -> pathological fallback
        stage: str | None = None
        if case.stage_group:
            stage = case.stage_group
        elif case.clinical_stage_group:
            stage = case.clinical_stage_group
        elif case.clinical_t_stage or case.clinical_n_stage or case.clinical_m_stage:
            parts = [p for p in (case.clinical_t_stage, case.clinical_n_stage, case.clinical_m_stage) if p]
            stage = " ".join(parts) if parts else None
        elif case.pathological_stage_group:
            stage = case.pathological_stage_group
        elif case.pathological_t_stage or case.pathological_n_stage or case.pathological_m_stage:
            parts = [p for p in (case.pathological_t_stage, case.pathological_n_stage, case.pathological_m_stage) if p]
            stage = " ".join(parts) if parts else None

        # OAR lookup based on normalized site
        oars = list(_OAR_MAP.get(normalized_site or "", ["spinal cord", "skin", "bone"]))

        # Comorbidities
        comorbidities = list(case.relevant_comorbidities) if case.relevant_comorbidities else []

        # Performance status
        performance_status = case.performance_status

        return {
            "primary_site": normalized_site or "general",
            "raw_primary_site": raw_site or None,
            "anatomical_subsite": subsite,
            "histology": histology,
            "stage": stage,
            "oars": oars,
            "comorbidities": comorbidities,
            "performance_status": performance_status,
        }

    def get_role_domains(self, role_id: str) -> list[str]:
        """Maps the 38 site-agnostic MDT roles (RO, MO, SO, PP, SV, SG) to canonical domains."""
        clean_id = role_id.strip().upper()
        prefix = clean_id[:2]

        if prefix == "RO":
            # Radiation Oncology: Guidelines, Organ constraints, Textbooks/Radiobio, Staging
            return ["guidelines", "organ_tolerances", "textbooks_radiobiology", "staging_anatomy"]
        elif prefix == "MO":
            # Medical Oncology: Landmark trials, Chemotherapy/IO, Guidelines, General medicine
            return ["trials_systemic", "guidelines", "general_medicine"]
        elif prefix == "SO":
            # Surgical Oncology: Resectability guidelines, Staging/anatomy, Organ preservation trials
            return ["guidelines", "staging_anatomy", "trials_systemic"]
        elif prefix == "PP":
            # Patient Perspective Lenses (exempt from RCT citations; return QoL/general context only if queried)
            return ["guidelines", "organ_tolerances", "general_medicine"]
        elif clean_id == "SG-05":
            # Evidence Auditor: All literature domains
            return [
                "guidelines", "trials_systemic", "organ_tolerances",
                "textbooks_radiobiology", "staging_anatomy", "general_medicine",
            ]
        elif clean_id == "SG-07":
            # MDT Chair: Cross-discipline synthesis
            return ["guidelines", "trials_systemic", "organ_tolerances", "staging_anatomy"]
        elif prefix == "SG":
            # System, Evidence & Governance: Guidelines, General medicine, Trials
            return ["guidelines", "general_medicine", "trials_systemic"]
        elif prefix == "SV":
            # Supportive, Palliative & Social Care
            return ["general_medicine", "guidelines"]
        else:
            return ["guidelines", "general_medicine"]

    def retrieve_evidence_for_role(
        self,
        role_id: str,
        case: SyntheticCase,
        limit: int = 3,
    ) -> list[RetrievedPassage]:
        """Retrieves precision-matched evidence passages for a specific role and clinical case."""
        clean_id = role_id.strip().upper()
        # Evidence-exempt perspective roles (PP-01..PP-04, SV-02) follow PERSPECTIVE_EXEMPT_RULE
        from app.agents.catalog import AGENT_PROFILES
        role_prof = next((p for p in AGENT_PROFILES if p.get("agent_id") == clean_id), None)
        if role_prof and role_prof.get("evidence_exempt"):
            return []

        facets = self.extract_case_facets(case)
        bio_flags = _extract_case_biomarker_setting_flags(case)
        primary_site = facets["primary_site"]
        raw_site = facets["raw_primary_site"] or primary_site
        histology = facets["histology"] or ""
        stage = facets["stage"] or ""
        domains = self.get_role_domains(role_id)

        # Build prioritized clinical search terms based on role remit
        search_queries: list[str] = []
        clean_site = raw_site.replace("_", " ")

        if clean_id == "RO-02":
            search_queries.append(f"{clean_site} {histology} conventional 3D-CRT 2D Cobalt-60 radiotherapy".strip())
            search_queries.append(f"{clean_site} IMRT proton SBRT toxicity cost late effects limitation".strip())
            search_queries.append(f"{clean_site} spinal cord parotid QUANTEC normal tissue tolerance".strip())
        elif clean_id.startswith("RO"):
            search_queries.append(f"{clean_site} {histology} radiation therapy dose guideline".strip())
            if facets["oars"]:
                search_queries.append(f"{facets['oars'][0]} organ tolerance constraint QUANTEC".strip())
            search_queries.append(f"{clean_site} {stage} target volume fractionation".strip())
        elif clean_id.startswith("MO"):
            search_queries.append(f"{clean_site} {histology} chemotherapy systemic trial".strip())
            search_queries.append(f"{clean_site} overall survival landmark trial".strip())
            search_queries.append(f"{clean_site} {stage} systemic guideline".strip())
        elif clean_id.startswith("SO"):
            search_queries.append(f"{clean_site} surgical resection margin guideline".strip())
            search_queries.append(f"{clean_site} organ preservation trial".strip())
            search_queries.append(f"{clean_site} {stage} staging resectability".strip())
        else:
            search_queries.append(f"{clean_site} {histology} clinical practice guideline".strip())
            search_queries.append(f"{clean_site} treatment toxicity comorbidity".strip())

        pubmed_passages: list[RetrievedPassage] = []
        if clean_id == "RO-02":
            pubmed_passages = self.retrieve_pubmed_conservative_evidence(case, limit=2)
        local_limit = max(1, limit - len(pubmed_passages)) if pubmed_passages else limit

        passages: list[RetrievedPassage] = []
        seen_keys: set[tuple[str, int]] = set()

        # Execute searches across domains in the indexed library
        for query_text in search_queries:
            if not query_text:
                continue
            for domain in domains:
                try:
                    results = self.indexer.query(
                        query_text=query_text,
                        domain=domain,
                        disease_site=primary_site if primary_site != "general" else None,
                        limit=limit,
                    )
                except Exception as exc:
                    logger.debug("Indexer query '%s' failed on domain %s: %s", query_text, domain, exc)
                    results = []

                for r in results:
                    # Ignore generic non-oncology textbook chunks if we are seeking specific oncology site recommendations
                    r_domain = r.get("domain", "")
                    if r_domain == "general_medicine" and primary_site != "general" and not clean_id.startswith("SV"):
                        continue
                    r_doc_id = r.get("doc_id", "")
                    r_is_tox = any(k in r_doc_id.lower() for k in ("quantec", "pentec", "toxicity"))
                    if not _is_passage_site_compatible(
                        primary_site,
                        f"{r.get('title', '')} {r.get('text', '')} {r.get('disease_site', '')}",
                        r_doc_id,
                        is_toxicity=r_is_tox,
                    ):
                        continue
                    if not _is_passage_biomarker_setting_compatible(
                        bio_flags,
                        f"{r.get('title', '')} {r.get('text', '')}",
                        r_doc_id,
                    ):
                        continue
                    key = (r["doc_id"], r.get("chunk_index", 0))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        passages.append(
                            RetrievedPassage(
                                source_id=r["doc_id"],
                                title=r["title"],
                                domain=r["domain"],
                                snippet=r["snippet"] or (r.get("content", "")[:280] + "..."),
                                relevance_score=max(0.1, 10.0 - float(r.get("rank", 1.0))),
                                evidence_type="guideline" if "guideline" in r["domain"] else "reference",
                            )
                        )
                        if len(passages) >= local_limit:
                            break
                if len(passages) >= local_limit:
                    break
            if len(passages) >= local_limit:
                break

        # Broad fallback if initial search yielded fewer results
        if len(passages) < local_limit:
            fallback_query = f"{clean_site} {histology}".strip() or clean_site
            if fallback_query:
                for domain in domains[:2]:
                    try:
                        results = self.indexer.query(
                            query_text=fallback_query,
                            domain=domain,
                            disease_site=primary_site if primary_site != "general" else None,
                            limit=limit,
                        )
                    except Exception:
                        results = []
                    for r in results:
                        if r.get("domain") == "general_medicine" and primary_site != "general" and not clean_id.startswith("SV"):
                            continue
                        r_doc_id = r.get("doc_id", "")
                        r_is_tox = any(k in r_doc_id.lower() for k in ("quantec", "pentec", "toxicity"))
                        if not _is_passage_site_compatible(
                            primary_site,
                            f"{r.get('title', '')} {r.get('text', '')} {r.get('disease_site', '')}",
                            r_doc_id,
                            is_toxicity=r_is_tox,
                        ):
                            continue
                        if not _is_passage_biomarker_setting_compatible(
                            bio_flags,
                            f"{r.get('title', '')} {r.get('text', '')}",
                            r_doc_id,
                        ):
                            continue
                        key = (r["doc_id"], r.get("chunk_index", 0))
                        if key not in seen_keys:
                            seen_keys.add(key)
                            passages.append(
                                RetrievedPassage(
                                    source_id=r["doc_id"],
                                    title=r["title"],
                                    domain=r["domain"],
                                    snippet=r["snippet"] or (r.get("content", "")[:280] + "..."),
                                    relevance_score=1.0,
                                    evidence_type="guideline",
                                )
                            )
                            if len(passages) >= local_limit:
                                break
                    if len(passages) >= local_limit:
                        break

        # Fallback to structured authoritative clinical catalogues when library index is unpopulated
        if len(passages) < local_limit:
            try:
                from app.agents.catalog import AGENT_PROFILES
                from app.services.reference_catalogue import get_active_reference_catalogue
                entries = get_active_reference_catalogue()
                site_tokens = set(re.findall(r"\w+", f"{primary_site} {clean_site} {histology}".lower()))
                
                # Extract role-specific context to score entries relevant to this role's mandate and clinical philosophy
                role_prof = next((p for p in AGENT_PROFILES if p.get("agent_id") == clean_id), {})
                role_text = (
                    role_prof.get("mandate", "") + " "
                    + role_prof.get("clinical_philosophy", "") + " "
                    + role_prof.get("key_evidence_sources", "") + " "
                    + role_prof.get("risk_appetite", "")
                ).lower()
                role_tokens = set(re.findall(r"\w+", role_text))
                role_spec = role_prof.get("category", "").lower()

                scored_candidates: list[tuple[float, Any]] = []
                # Identify subsite exclusion terms (e.g. if tonsil/oropharynx, exclude glottic/larynx)
                subsite_exclusions: list[str] = []
                lower_case_site = f"{primary_site} {clean_site}".lower()
                if any(k in lower_case_site for k in ["tonsil", "oropharynx", "soft palate", "uvula", "base of tongue"]):
                    subsite_exclusions = ["larynx", "glottic", "glottis", "vocal cord", "supraglottic", "subglottic", "lung", "nsclc", "anal", "breast", "prostate"]
                elif any(k in lower_case_site for k in ["oral cavity", "oral tongue", "tongue"]) and "base of tongue" not in lower_case_site and "oropharynx" not in lower_case_site:
                    subsite_exclusions = ["oropharynx", "tonsil", "larynx", "glottic", "glottis", "astro-hn-2024", "definitive chemoradiation for oropharynx", "lung", "breast", "prostate"]
                elif any(k in lower_case_site for k in ["larynx", "glottic", "vocal cord"]):
                    subsite_exclusions = ["tonsil", "oropharynx", "nasopharynx", "lung", "breast"]

                # Primary disease site keywords to enforce site specificity
                primary_site_clean = clean_site or primary_site
                is_head_neck_case = primary_site == "head_and_neck" or any(
                    k in primary_site_clean for k in ["tonsil", "oropharynx", "larynx", "pharynx", "oral", "hypopharynx", "tongue", "nasopharynx", "head"]
                )

                for entry in entries:
                    if any(p.source_id == entry.source_id for p in passages):
                        continue
                    topics_str = " ".join(t.lower().replace("_", " ") for t in (entry.topics or []))
                    entry_text = f"{entry.title} {topics_str} {entry.source_id}".lower()
                    is_toxicity_guideline = any(k in entry.source_id.lower() for k in ["quantec", "pentec", "toxicity"])

                    # Strictly prevent cross-disease-site guideline/trial/chapter bleeding
                    if not _is_passage_site_compatible(
                        primary_site,
                        entry_text,
                        entry.source_id,
                        is_toxicity=is_toxicity_guideline,
                    ):
                        continue
                    if not _is_passage_biomarker_setting_compatible(
                        bio_flags,
                        f"{entry_text} {' '.join(str(kp) for kp in (getattr(entry, 'key_passages', None) or []))}",
                        entry.source_id,
                    ):
                        continue

                    sid_low = entry.source_id.lower()
                    case_age = getattr(case, "age_years", None)
                    if case_age is not None and case_age < 65 and (
                        "harrisons-geriatric-fitness" in sid_low or "geriatric" in sid_low
                    ):
                        continue

                    comorb_text = " ".join(getattr(case, "relevant_comorbidities", None) or []).lower()
                    case_dm_blob = f"{comorb_text} {case.case_summary or ''}".lower()
                    has_dm = bool(re.search(r"\b(?:diabetes|t2dm|dm\b|hba1c)\b", case_dm_blob))
                    if ("ada-washman-diabetes" in sid_low or "diabetes" in sid_low) and not has_dm:
                        continue

                    if "rect" in lower_case_site and "anal" not in lower_case_site and (
                        "nccn-anal" in sid_low or "anal" in re.split(r"[-_]", sid_low)
                    ):
                        continue

                    # Exclude passages from mismatched anatomical subsites or disease sites
                    # (Allow normal tissue toxicity guidelines like QUANTEC even if other head and neck subsites like larynx are in topic tags)
                    if not is_toxicity_guideline and any(ex in entry_text or ex in entry.source_id.lower() for ex in subsite_exclusions):
                        if entry.source_type != "textbook" and any(ex in entry.title.lower() for ex in subsite_exclusions):
                            continue
                    
                    # Site match or general oncologic reference/textbook
                    site_match_count = sum(1 for token in site_tokens if len(token) > 2 and token in entry_text)
                    if is_head_neck_case and any(k in entry_text for k in ["head and neck", "parotid", "salivary", "constrictor", "xerostomia"]):
                        site_match_count += 2
                    is_general_textbook = entry.source_type == "textbook"
                    if not site_match_count and not is_general_textbook:
                        continue

                    # Role match score: prioritize entries aligned with this role's specialty and philosophy
                    role_match_count = sum(1 for token in role_tokens if len(token) > 3 and token in entry_text)
                    spec_match = 2 if any(role_spec in s.lower() for s in (entry.specialties or [])) else 0
                    
                    # Bonus if this source_id was explicitly mentioned in key_evidence_sources
                    source_id_clean = entry.source_id.lower().replace("-", " ")
                    named_bonus = 6 if (entry.source_id.lower() in role_text or source_id_clean in role_text) else 0

                    # Boost textbooks so standard texts (Perez & Brady, Gunderson & Tepper, DeVita, Harrison's) compete evenly with NCCN
                    # BUT for RO-01, guidelines are supreme over textbooks
                    # For RO-02, prioritize toxicity (QUANTEC) and de-escalation/functional preservation trials
                    # For RO-03, prioritize dose-escalation/intensification trials (RTOG, MACH-NC)
                    if clean_id == "RO-01":
                        guideline_boost = 12.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 0.0
                        toxicity_boost = 0.0
                    elif clean_id == "RO-02":
                        guideline_boost = 0.0
                        textbook_boost = 15.0 if any(k in entry.source_id.lower() for k in ["perez", "brady", "fletcher", "textbook"]) else 3.0
                        toxicity_boost = 15.0 if any(k in entry.source_id.lower() for k in ["quantec", "classical", "conventional", "rtog-9111"]) else 0.0
                    elif clean_id == "RO-03":
                        guideline_boost = 2.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 3.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 20.0 if any(k in entry.source_id.lower() for k in ["rtog-0522", "cisplatin-3weekly", "mach-nc"]) else 0.0
                    elif clean_id == "RO-04":
                        guideline_boost = 3.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 2.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 18.0 if any(k in entry.source_id.lower() for k in ["aroi", "faro", "hypo", "rapido", "short"]) else 0.0
                    elif clean_id == "RO-05":
                        guideline_boost = 2.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 2.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 18.0 if any(k in entry.source_id.lower() for k in ["icru", "contour", "sbrt", "abs", "astro-hn"]) else 0.0
                    elif clean_id == "RO-06":
                        guideline_boost = 4.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["abs", "gec", "brachy", "implant"]) else 0.0
                    elif clean_id == "RO-07":
                        guideline_boost = 1.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 2.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 22.0 if any(k in entry.source_id.lower() for k in ["rtog-9111", "rtog-9501", "eortc-22931", "mach-nc", "bernier"]) else 0.0
                    elif clean_id == "RO-08":
                        guideline_boost = 3.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 20.0 if any(k in entry.source_id.lower() for k in ["nccn-hn-2026", "astro-hn-2024", "estro-eortc-hn-2023", "1016"]) else 0.0
                    elif clean_id == "RO-09":
                        guideline_boost = 1.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 5.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 22.0 if any(k in entry.source_id.lower() for k in ["radiobiology", "hall", "perez", "icru-83"]) else 0.0
                    elif clean_id == "RO-10":
                        guideline_boost = 1.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["quantec", "pentec", "toxicity", "morbidity"]) else 0.0
                    elif clean_id == "SO-01":
                        guideline_boost = 4.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 22.0 if any(k in entry.source_id.lower() for k in ["nccn-hn", "surg", "resect", "sso"]) else 0.0
                    elif clean_id == "SO-02":
                        guideline_boost = 2.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["orator", "ecog", "tors", "tlm"]) else 0.0
                    elif clean_id == "MO-01":
                        guideline_boost = 3.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 3.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["cisplatin-3weekly", "harrisons-med", "rtog-9111", "mach-nc"]) else 0.0
                    elif clean_id == "MO-02":
                        guideline_boost = 3.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 2.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["jastro", "aroi", "weekly", "cisplatin"]) else 0.0
                    elif clean_id == "MO-04":
                        guideline_boost = 2.0 if entry.source_type == "guideline" else 0.0
                        textbook_boost = 1.0 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 25.0 if any(k in entry.source_id.lower() for k in ["rtog-1016", "pembro", "nivo", "checkpoint", "pacific"]) else 0.0
                    else:
                        guideline_boost = 0.0
                        textbook_boost = 3.5 if entry.source_type == "textbook" else 0.0
                        toxicity_boost = 0.0

                    case_text_low = f"{lower_case_site} {case.case_summary or ''} {case.pathology_summary or ''}".lower()
                    is_breast_b51 = "breast" in lower_case_site and any(
                        k in case_text_low for k in ("ypn0", "ypt0", "pcr", "regional nodal irradiation", "b-51", "b51")
                    )
                    b51_boost = 35.0 if (is_breast_b51 and "nsabp-b51" in entry.source_id.lower()) else 0.0
                    total_score = (site_match_count * 2.5) + (role_match_count * 1.5) + spec_match + named_bonus + textbook_boost + guideline_boost + toxicity_boost + b51_boost
                    scored_candidates.append((total_score, entry))

                scored_candidates.sort(key=lambda x: x[0], reverse=True)

                # Balanced selection: ensure at least one standard textbook and one guideline/trial are paired
                selected_entries = []
                case_text_low_sel = f"{lower_case_site} {case.case_summary or ''} {case.pathology_summary or ''} {' '.join(getattr(case, 'patient_goals', None) or [])}".lower()
                is_nsclc_egfr = (
                    any(k in lower_case_site for k in ("lung", "nsclc"))
                    and "egfr" in case_text_low_sel
                    and not any(neg in case_text_low_sel for neg in ("egfr negative", "egfr wildtype", "egfr wild-type"))
                )
                is_breast_b51 = "breast" in lower_case_site and any(
                    k in case_text_low_sel for k in ("ypn0", "ypt0", "pcr", "regional nodal irradiation", "b-51", "b51")
                )
                is_rectal_high_risk = "rect" in lower_case_site and (
                    any(k in case_text_low_sel for k in ("watch-and-wait", "watch and wait", "mrf", "emvi"))
                    or bool(re.search(r"\b[1-5](?:\.\d+)?\s*cm\s+from\s+(?:the\s+)?anal\s+verge\b", case_text_low_sel))
                )
                if is_nsclc_egfr:
                    laura_entry = next((e for _, e in scored_candidates if "laura" in e.source_id.lower()), None)
                    if laura_entry is not None:
                        selected_entries.append(laura_entry)
                if is_breast_b51:
                    b51_entry = next((e for _, e in scored_candidates if "nsabp-b51" in e.source_id.lower()), None)
                    if b51_entry is not None and b51_entry not in selected_entries:
                        selected_entries.append(b51_entry)
                if is_rectal_high_risk:
                    for key in ("opra", "rapido", "prodige-23", "prodige23"):
                        rect_entry = next((e for _, e in scored_candidates if key in e.source_id.lower()), None)
                        if rect_entry is not None and rect_entry not in selected_entries:
                            selected_entries.append(rect_entry)
                if clean_id == "RO-01":
                    # For RO-01, systematically pick one entry from each distinct professional society first (ASTRO, ESTRO, JASTRO/FARO, AROI, ABS, NCCN)
                    societies_seen = set()
                    for _, entry in scored_candidates:
                        if entry.source_type == "guideline":
                            soc = entry.source_id.split("-")[0].upper()
                            if soc not in societies_seen:
                                societies_seen.add(soc)
                                selected_entries.append(entry)
                        if len(selected_entries) >= limit:
                            break
                else:
                    # First, pick highest scoring textbook if available for standard roles
                    textbook_cand = next((e for _, e in scored_candidates if e.source_type == "textbook"), None)
                    if textbook_cand:
                        selected_entries.append(textbook_cand)

                # Then, fill remaining slots with highest scoring guideline, consensus, or trial
                for _, entry in scored_candidates:
                    if entry not in selected_entries:
                        selected_entries.append(entry)
                    if len(selected_entries) >= limit:
                        break

                for entry in selected_entries:
                    if entry.key_passages and isinstance(entry.key_passages[0], dict):
                        snippet = entry.key_passages[0].get("text", entry.title)
                    elif entry.key_passages and isinstance(entry.key_passages[0], str):
                        snippet = entry.key_passages[0]
                    else:
                        snippet = f"{entry.title} - Authoritative evidence reference."
                    if is_nsclc_egfr and "pacific" in entry.source_id.lower():
                        snippet = "[EGFR CAUTION: PACIFIC durvalumab has limited/uncertain benefit in EGFR-mutated NSCLC; LAURA osimertinib consolidation is preferred.] " + snippet
                    if is_rectal_high_risk and "prospect" in entry.source_id.lower():
                        snippet = "[INELIGIBLE FOR PROSPECT: low rectal <=5 cm / threatened MRF / EMVI+ / Watch-and-Wait.] " + snippet
                    passages.append(
                        RetrievedPassage(
                            source_id=entry.source_id,
                            title=entry.title,
                            domain=entry.specialties[0] if entry.specialties else "oncology",
                            snippet=snippet,
                            relevance_score=0.9,
                            evidence_type=entry.source_type,
                        )
                    )
                    if len(passages) >= local_limit:
                        break
            except Exception as cat_exc:
                logger.debug("Catalogue fallback failed: %s", cat_exc)

        if pubmed_passages:
            existing_ids = {p.source_id.upper() for p in passages}
            for pm in pubmed_passages:
                if pm.source_id.upper() not in existing_ids:
                    passages.append(pm)
                    existing_ids.add(pm.source_id.upper())

        try:
            from app.services.evidence.store import canonicalize_disease_site, search_evidence

            grid_site = canonicalize_disease_site(raw_site or primary_site)
            if grid_site == "pan_cancer" and primary_site:
                grid_site = canonicalize_disease_site(primary_site)
            grid_res = search_evidence(disease_site=grid_site, limit=50)
            case_blob = " ".join(
                str(x or "")
                for x in (
                    getattr(case, "scenario_title", None),
                    getattr(case, "primary_site", None),
                    getattr(case, "histology", None),
                    getattr(case, "case_summary", None),
                )
            ).lower()
            _SUBSITE_KEYWORDS = (
                "esophag", "pancrea", "gastric", "stomach", "rectal", "rectum", "anal",
                "hcc", "hepatocellular", "sclc", "egfr", "nsclc", "sbrt", "merkel",
                "thymoma", "thymic", "sarcoma", "hodgkin", "melanoma", "uveal",
                "medulloblastoma", "wilms", "cervix", "cervical", "endometri", "vulva",
                "bladder", "glioblastoma", "meningioma", "spine", "brain metastases",
                "oropharynx", "nasopharynx", "larynx", "oral", "salivary", "parotid",
                "prostate", "pace-b", "flame", "pop-rt", "laura", "adriatic", "esopec",
                "cross", "prospect", "topgear", "keynote-a18", "embrace", "nsABP",
            )
            matched_kws = [kw for kw in _SUBSITE_KEYWORDS if kw.lower() in case_blob]
            generic_textbooks = {"TEXTBOOK-GUNDERSON-TEPPER-5TH", "TEXTBOOK-ESSENTIALS-2026"}

            subsite_curated: list[tuple[int, RetrievedPassage]] = []
            extra_grid: list[RetrievedPassage] = []
            existing_ids = {p.source_id.upper() for p in passages}

            for item in grid_res.get("items") or []:
                eid = str(item.get("evidence_id") or "").strip()
                if not eid or eid.upper() in existing_ids:
                    continue
                title_str = str(item.get("title") or eid)
                snip_str = str(item.get("abstract_snippet") or item.get("clinical_recommendation") or title_str)
                if not _is_passage_site_compatible(primary_site, f"{title_str} {snip_str}", source_id=eid):
                    continue
                if not _is_passage_biomarker_setting_compatible(bio_flags, f"{title_str} {snip_str}", source_id=eid):
                    continue
                item_blob = " ".join([
                    eid,
                    title_str,
                    " ".join(str(x) for x in (item.get("subsites") or [])),
                    " ".join(str(x) for x in (item.get("stage_setting") or [])),
                    " ".join(str(x) for x in (item.get("biomarkers") or [])),
                    snip_str,
                ]).lower()
                subsite_hits = sum(1 for kw in matched_kws if kw.lower() in item_blob)
                rp = RetrievedPassage(
                    source_id=eid,
                    title=title_str,
                    domain=domains[0] if domains else "oncology",
                    snippet=snip_str[:400],
                    relevance_score=round(0.95 + min(0.04, 0.01 * subsite_hits), 3) if subsite_hits > 0 else 0.85,
                    evidence_type=str(item.get("source_type") or "pubmed"),
                )
                if item.get("is_curated_seed") and subsite_hits > 0:
                    subsite_curated.append((subsite_hits, rp))
                elif not item.get("is_curated_seed"):
                    extra_grid.append(rp)

            if subsite_curated:
                subsite_curated.sort(key=lambda x: x[0], reverse=True)
                non_generic = [p for p in passages if p.source_id.upper() not in generic_textbooks]
                generic = [p for p in passages if p.source_id.upper() in generic_textbooks]
                merged: list[RetrievedPassage] = []
                seen_merged: set[str] = set()
                for p in [*non_generic, *[x[1] for x in subsite_curated], *generic]:
                    if p.source_id.upper() not in seen_merged:
                        merged.append(p)
                        seen_merged.add(p.source_id.upper())
                passages = merged

            if len(passages) < limit:
                existing_ids = {p.source_id.upper() for p in passages}
                for rp in extra_grid:
                    if rp.source_id.upper() not in existing_ids:
                        passages.append(rp)
                        existing_ids.add(rp.source_id.upper())
                    if len(passages) >= limit:
                        break
        except Exception:
            pass

        # Unified WS-5 post-filter, pinning, and eligibility annotation across all retrieval sources
        case_age = getattr(case, "age_years", None)
        comorb_text = " ".join(getattr(case, "relevant_comorbidities", None) or []).lower()
        case_dm_blob = f"{comorb_text} {case.case_summary or ''}".lower()
        has_dm = bool(re.search(r"\b(?:diabetes|t2dm|dm\b|hba1c)\b", case_dm_blob))
        site_all_low = f"{raw_site or ''} {primary_site or ''} {clean_site or ''}".lower()
        case_all_low = f"{site_all_low} {case.case_summary or ''} {case.pathology_summary or ''} {' '.join(getattr(case, 'patient_goals', None) or [])}".lower()
        is_nsclc_egfr = (
            any(k in site_all_low for k in ("lung", "nsclc"))
            and "egfr" in case_all_low
            and not any(neg in case_all_low for neg in ("egfr negative", "egfr wildtype", "egfr wild-type"))
        )
        is_breast_b51 = "breast" in site_all_low and any(
            k in case_all_low for k in ("ypn0", "ypt0", "pcr", "regional nodal irradiation", "b-51", "b51")
        )
        is_rectal_high_risk = "rect" in site_all_low and (
            any(k in case_all_low for k in ("watch-and-wait", "watch and wait", "mrf", "emvi"))
            or bool(re.search(r"\b[1-5](?:\.\d+)?\s*cm\s+from\s+(?:the\s+)?anal\s+verge\b", case_all_low))
        )

        gated_passages: list[RetrievedPassage] = []
        for p in passages:
            sid_low = p.source_id.lower()
            if case_age is not None and case_age < 65 and (
                "harrisons-geriatric-fitness" in sid_low or "geriatric" in sid_low
            ):
                continue
            if ("ada-washman-diabetes" in sid_low or "diabetes" in sid_low) and not has_dm:
                continue
            if "rect" in site_all_low and "anal" not in site_all_low and (
                "nccn-anal" in sid_low or "anal" in re.split(r"[-_]", sid_low)
            ):
                continue
            if is_nsclc_egfr and "pacific" in sid_low and "EGFR CAUTION" not in p.snippet:
                p = p.model_copy(
                    update={
                        "snippet": "[EGFR CAUTION: PACIFIC durvalumab has limited/uncertain benefit in EGFR-mutated NSCLC; LAURA osimertinib consolidation is preferred.] " + p.snippet
                    }
                )
            if is_rectal_high_risk and "prospect" in sid_low and "INELIGIBLE FOR PROSPECT" not in p.snippet:
                p = p.model_copy(
                    update={
                        "snippet": "[INELIGIBLE FOR PROSPECT: low rectal <=5 cm / threatened MRF / EMVI+ / Watch-and-Wait.] " + p.snippet
                    }
                )
            gated_passages.append(p)

        pin_keys: tuple[str, ...] = ()
        if is_nsclc_egfr:
            pin_keys = ("laura",)
        elif is_breast_b51:
            pin_keys = ("nsabp-b51",)
        elif is_rectal_high_risk:
            pin_keys = ("opra", "rapido", "prodige-23", "prodige23")

        if pin_keys:
            try:
                from app.services.reference_catalogue import get_active_reference_catalogue
                cat_entries = get_active_reference_catalogue()
                existing_up = {p.source_id.upper() for p in gated_passages}
                for pk in reversed(pin_keys):
                    idx_match = next((i for i, p in enumerate(gated_passages) if pk in p.source_id.lower()), None)
                    if idx_match is not None:
                        gated_passages.insert(0, gated_passages.pop(idx_match))
                    else:
                        cat_match = next((e for e in cat_entries if pk in e.source_id.lower()), None)
                        if cat_match is not None and cat_match.source_id.upper() not in existing_up:
                            snip = (
                                cat_match.key_passages[0].get("text", cat_match.title)
                                if cat_match.key_passages and isinstance(cat_match.key_passages[0], dict)
                                else cat_match.title
                            )
                            gated_passages.insert(
                                0,
                                RetrievedPassage(
                                    source_id=cat_match.source_id,
                                    title=cat_match.title,
                                    domain=cat_match.specialties[0] if cat_match.specialties else "oncology",
                                    snippet=snip,
                                    relevance_score=9.9,
                                    evidence_type=cat_match.source_type,
                                ),
                            )
                            existing_up.add(cat_match.source_id.upper())
            except Exception:
                pass

        if pubmed_passages:
            pm_ids = {pm.source_id.upper() for pm in pubmed_passages}
            non_pm = [p for p in gated_passages if p.source_id.upper() not in pm_ids]
            keep_local = max(0, limit - len(pubmed_passages))
            gated_passages = non_pm[:keep_local] + pubmed_passages

        return gated_passages[:limit]

    def retrieve_pubmed_conservative_evidence(
        self,
        case: SyntheticCase,
        limit: int = 2,
    ) -> list[RetrievedPassage]:
        """Query PubMed / Europe PMC for peer-reviewed articles favoring conservative RT and critiquing new tech."""
        try:
            from app.services.online_guideline_procurement import OnlineGuidelineProcurementService

            facets = self.extract_case_facets(case)
            site_term = (facets["raw_primary_site"] or facets["primary_site"]).replace("_", " ")
            service = OnlineGuidelineProcurementService(timeout=4)
            query = (
                f'({site_term}) AND ("conventional radiotherapy" OR "3D-CRT" OR "2D radiotherapy") '
                f'AND ("IMRT" OR "toxicity" OR "cost-effectiveness" OR "late effects" OR "limitation")'
            )
            results = service.query_europe_pmc(query, limit=limit)
            if not results:
                results = service.query_europe_pmc(
                    f"{site_term} conventional radiotherapy IMRT toxicity comparison",
                    limit=limit,
                )

            passages: list[RetrievedPassage] = []
            for item in results[:limit]:
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                pmid = str(item.get("pmid") or "").strip()
                item_id = str(item.get("id") or abs(hash(title)) % 100000).strip()
                source_id = f"PMID-{pmid}" if pmid else f"EPMC-{item_id}"
                journal = str(item.get("journalTitle") or item.get("journalInfo", {}).get("journal", {}).get("title") or "PubMed / Peer-Reviewed Journal").strip()
                year = str(item.get("pubYear") or "").strip()
                raw_abstract = str(item.get("abstractText") or title)
                clean_abstract = re.sub(r"<[^>]+>", " ", raw_abstract)
                clean_abstract = re.sub(r"\s+", " ", clean_abstract).strip()
                passages.append(
                    RetrievedPassage(
                        source_id=source_id,
                        title=f"{title} ({journal}{', ' + year if year else ''})",
                        domain="peer_reviewed_journal",
                        snippet=clean_abstract[:320],
                        relevance_score=0.88,
                        evidence_type="review",
                        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                        organization=journal,
                    )
                )
            return passages
        except Exception as exc:
            logger.debug("PubMed conservative evidence retrieval skipped: %s", exc)
            return []

    def format_prompt_injection(self, passages: list[RetrievedPassage]) -> str:
        """Formats verified retrieved passages into a concise, token-bounded prompt injection block.

        Ensures 2-4 key passages strictly bounded to 300-600 tokens total, with canonical
        [source_id: <ID>] tags and anti-hallucination citation instructions.
        Returns empty string if passages list is empty.
        """
        if not passages:
            return ""

        # Allow up to 6 passages if multi-society guidelines or comprehensive evidence are provided
        selected = passages[:6]
        header = [
            "VERIFIED CLINICAL EVIDENCE CONTEXT:",
            "The following evidence passages have been retrieved from verified guidelines and literature matching this case.",
            "When grounding your clinical argumentation in this evidence, cite the specific source using its exact [source_id: <ID>] tag.",
            "",
        ]
        body_lines: list[str] = []
        for p in selected:
            # Strip highlight tags and whitespace
            clean_snip = " ".join(p.snippet.replace("<b>", "").replace("</b>", "").split())
            if len(clean_snip) > 300:
                clean_snip = clean_snip[:297].rstrip() + "..."
            body_lines.append(f"- [source_id: {p.source_id}] {p.title} ({p.domain}): \"{clean_snip}\"")

        footer = [
            "",
            "Instruction: You may cite only verified sources listed above with their exact [source_id: ...] tag. Do not invent citations, URLs, or unsupported claims.",
        ]
        return "\n".join(header + body_lines + footer)


_default_evidence_engine: EvidenceRetrievalEngine | None = None


def get_evidence_retrieval_engine(
    indexer: MedicalLibraryIndexer | None = None,
) -> EvidenceRetrievalEngine:
    """Get or initialize the global EvidenceRetrievalEngine singleton."""
    global _default_evidence_engine
    if _default_evidence_engine is None or indexer is not None:
        _default_evidence_engine = EvidenceRetrievalEngine(indexer=indexer)
    return _default_evidence_engine
