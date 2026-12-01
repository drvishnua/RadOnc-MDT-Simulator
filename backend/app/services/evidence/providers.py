"""4-API Live Research Providers (PubMed, ClinicalTrials.gov v2, Europe PMC, Crossref)."""
from __future__ import annotations

from typing import Any

import httpx

from app.services.evidence.store import canonicalize_disease_site

_HEADERS = {"User-Agent": "RadOnc-MDT-Simulator/1.0 (Educational Research)"}
_TIMEOUT = 10.0

MAJOR_RADONC_JOURNALS: tuple[str, ...] = (
    "Int J Radiat Oncol Biol Phys",
    "Radiother Oncol",
    "Pract Radiat Oncol",
    "Adv Radiat Oncol",
    "Clin Transl Radiat Oncol",
    "Clin Oncol (R Coll Radiol)",
    "Brachytherapy",
    "Strahlenther Onkol",
    "Cancer Radiother",
    "J Radiosurg SBRT",
    "Med Phys",
    "Phys Med Biol",
    "J Appl Clin Med Phys",
)

MAJOR_ONCOLOGY_JOURNALS: tuple[str, ...] = (
    "N Engl J Med",
    "Lancet",
    "Lancet Oncol",
    "J Clin Oncol",
    "JAMA",
    "JAMA Oncol",
    "Ann Oncol",
    "Nat Med",
    "J Thorac Oncol",
    "Eur Urol",
    "Neuro Oncol",
    "Gynecol Oncol",
    "J Natl Cancer Inst",
)

ALL_TIER1_JOURNALS: tuple[str, ...] = MAJOR_RADONC_JOURNALS + MAJOR_ONCOLOGY_JOURNALS

_RADONC_JOURNAL_FILTER = (
    "(" + " OR ".join(f'"{j}"[Journal]' for j in ALL_TIER1_JOURNALS) + ")"
)


def _site_term(disease_site: str | None) -> str:
    if not disease_site:
        return "oncology radiotherapy"
    return disease_site.replace("_", " ").strip()


def fetch_pubmed_trials(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
) -> dict[str, Any]:
    """Fetch trial/study metadata from NCBI PubMed E-utilities."""
    base_q = f"{_site_term(disease_site)} {query or ''}".strip()
    term = f"({base_q}) AND {_RADONC_JOURNAL_FILTER}"
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            r_search = client.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                params={"db": "pubmed", "retmode": "json", "retmax": max_results, "term": term},
            )
            r_search.raise_for_status()
            idlist = (r_search.json().get("esearchresult") or {}).get("idlist") or []
            if not idlist:
                return {"provider": "pubmed", "status": "ok", "error": None, "items": []}

            r_sum = client.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                params={"db": "pubmed", "retmode": "json", "id": ",".join(str(i) for i in idlist)},
            )
            r_sum.raise_for_status()
            result = r_sum.json().get("result") or {}
            items: list[dict[str, Any]] = []
            for pmid in idlist:
                rec = result.get(str(pmid))
                if not isinstance(rec, dict):
                    continue
                doi = next(
                    (aid.get("value") for aid in (rec.get("articleids") or []) if aid.get("idtype") == "doi"),
                    None,
                )
                pubdate = str(rec.get("pubdate") or "")
                year = int(pubdate[:4]) if len(pubdate) >= 4 and pubdate[:4].isdigit() else None
                items.append({
                    "evidence_id": f"PMID-{pmid}",
                    "source_type": "pubmed",
                    "pmid": str(pmid),
                    "doi": doi,
                    "title": str(rec.get("title") or f"PubMed {pmid}").rstrip("."),
                    "journal_or_org": rec.get("fulljournalname") or rec.get("source"),
                    "publication_date": pubdate or None,
                    "publication_year": year,
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    "disease_site": canonicalize_disease_site(disease_site),
                    "raw_source": rec,
                })
            return {"provider": "pubmed", "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": "pubmed", "status": "error", "error": str(exc), "items": []}


def fetch_clinicaltrials_v2(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
) -> dict[str, Any]:
    """Fetch active/completed clinical trials from ClinicalTrials.gov API v2."""
    cond = _site_term(disease_site)
    params: dict[str, Any] = {"query.cond": cond, "pageSize": max_results, "format": "json"}
    if query:
        params["query.term"] = query
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get("https://clinicaltrials.gov/api/v2/studies", params=params)
            resp.raise_for_status()
            studies = resp.json().get("studies") or []
            items: list[dict[str, Any]] = []
            for st in studies:
                ps = st.get("protocolSection") or {}
                ident = ps.get("identificationModule") or {}
                nct_id = str(ident.get("nctId") or "").strip()
                if not nct_id:
                    continue
                status_mod = ps.get("statusModule") or {}
                design_mod = ps.get("designModule") or {}
                cond_mod = ps.get("conditionsModule") or {}
                arms_mod = ps.get("armsInterventionsModule") or {}
                out_mod = ps.get("outcomesModule") or {}
                interventions = [i.get("name") for i in (arms_mod.get("interventions") or []) if i.get("name")]
                primary_outs = [o.get("measure") for o in (out_mod.get("primaryOutcomes") or []) if o.get("measure")]
                start_dt = str((status_mod.get("startDateStruct") or {}).get("date") or "")
                year = int(start_dt[:4]) if len(start_dt) >= 4 and start_dt[:4].isdigit() else None
                items.append({
                    "evidence_id": nct_id,
                    "source_type": "clinical_trial",
                    "nct_id": nct_id,
                    "short_name": nct_id,
                    "title": ident.get("officialTitle") or ident.get("briefTitle") or nct_id,
                    "journal_or_org": (ident.get("organization") or {}).get("fullName"),
                    "publication_year": year,
                    "publication_date": start_dt or None,
                    "url": f"https://clinicaltrials.gov/study/{nct_id}",
                    "disease_site": canonicalize_disease_site(disease_site),
                    "subsites": cond_mod.get("conditions") or [],
                    "modalities": interventions,
                    "primary_endpoint": primary_outs[0] if primary_outs else None,
                    "level_of_evidence": ", ".join(design_mod.get("phases") or []) or status_mod.get("overallStatus"),
                    "raw_source": st,
                })
            return {"provider": "clinical_trial", "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": "clinical_trial", "status": "error", "error": str(exc), "items": []}


def fetch_europe_pmc(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
) -> dict[str, Any]:
    """Fetch literature metadata and abstracts from Europe PMC REST API."""
    q = f"{_site_term(disease_site)} {query or ''} radiotherapy".strip()
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(
                "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                params={"query": q, "format": "json", "resultType": "core", "pageSize": max_results},
            )
            resp.raise_for_status()
            records = (resp.json().get("resultList") or {}).get("result") or []
            items: list[dict[str, Any]] = []
            for rec in records:
                pmid = str(rec.get("pmid") or "").strip() or None
                doi = str(rec.get("doi") or "").strip() or None
                ev_id = f"PMID-{pmid}" if pmid else (doi or str(rec.get("id") or ""))
                if not ev_id:
                    continue
                pub_yr = rec.get("pubYear")
                year = int(pub_yr) if pub_yr and str(pub_yr).isdigit() else None
                abstract = str(rec.get("abstractText") or "")[:600] or None
                items.append({
                    "evidence_id": ev_id,
                    "source_type": "europe_pmc",
                    "pmid": pmid,
                    "doi": doi,
                    "title": str(rec.get("title") or ev_id).rstrip("."),
                    "journal_or_org": rec.get("journalTitle"),
                    "publication_year": year,
                    "url": f"https://europepmc.org/article/MED/{pmid}" if pmid else (f"https://doi.org/{doi}" if doi else None),
                    "disease_site": canonicalize_disease_site(disease_site),
                    "abstract_snippet": abstract,
                    "raw_source": rec,
                })
            return {"provider": "europe_pmc", "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": "europe_pmc", "status": "error", "error": str(exc), "items": []}


def fetch_crossref_works(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
) -> dict[str, Any]:
    """Fetch DOI-resolved oncology works from Crossref API."""
    q = f"{_site_term(disease_site)} {query or ''} radiation oncology".strip()
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(
                "https://api.crossref.org/works",
                params={"rows": max_results, "query": q},
            )
            resp.raise_for_status()
            records = (resp.json().get("message") or {}).get("items") or []
            items: list[dict[str, Any]] = []
            for rec in records:
                doi = str(rec.get("DOI") or "").strip()
                if not doi:
                    continue
                titles = rec.get("title") or []
                containers = rec.get("container-title") or []
                issued = ((rec.get("published") or rec.get("issued") or {}).get("date-parts") or [[None]])[0]
                year = int(issued[0]) if issued and issued[0] else None
                items.append({
                    "evidence_id": doi,
                    "source_type": "crossref",
                    "doi": doi,
                    "title": str(titles[0]) if titles else doi,
                    "journal_or_org": str(containers[0]) if containers else None,
                    "publication_year": year,
                    "url": rec.get("URL") or f"https://doi.org/{doi}",
                    "disease_site": canonicalize_disease_site(disease_site),
                    "raw_source": rec,
                })
            return {"provider": "crossref", "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": "crossref", "status": "error", "error": str(exc), "items": []}
