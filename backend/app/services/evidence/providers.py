"""Dynamic Live Research Providers (PubMed, ClinicalTrials.gov v2, Europe PMC, Crossref, OpenAlex, Semantic Scholar, Custom JSON)."""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.services.evidence.api_settings_store import (
    get_evidence_api_provider,
    list_evidence_api_settings,
)
from app.services.evidence.store import canonicalize_disease_site
from app.services.llm.settings_store import validate_provider_base_url

_HEADERS = {"User-Agent": "RadOnc-MDT-Simulator/1.0 (Educational Research)"}
_TIMEOUT = 10.0
_TEST_TIMEOUT = 8.0
_EUROPEPMC_TIMEOUT = 12.0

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


def _sanitize_error(err: Exception, secret: str | None = None) -> str:
    msg = str(err)
    if secret and secret.strip():
        msg = msg.replace(secret.strip(), "[REDACTED]")
    return msg


def _resolve_base_url(provider_id: str, explicit_url: str | None) -> str:
    if explicit_url is not None and explicit_url.strip():
        return validate_provider_base_url(explicit_url)
    cfg = get_evidence_api_provider(provider_id, include_secrets=False)
    if cfg and cfg.get("base_url"):
        return validate_provider_base_url(str(cfg["base_url"]))
    raise ValueError(f"No configured base_url for provider '{provider_id}'.")


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    retries: int = 1,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an HTTP request with clean retry on transient httpx.ReadTimeout."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            if method.upper() == "POST":
                return client.post(url, **kwargs)
            return client.get(url, **kwargs)
        except httpx.ReadTimeout as exc:
            last_exc = exc
            if attempt >= retries:
                raise
    assert last_exc is not None
    raise last_exc


def fetch_pubmed_trials(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "pubmed",
) -> dict[str, Any]:
    """Fetch trial/study metadata from NCBI PubMed E-utilities."""
    base_q = f"{_site_term(disease_site)} {query or ''}".strip()
    term = f"({base_q}) AND {_RADONC_JOURNAL_FILTER}"
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        eff_key = api_key
        if eff_key is None:
            cfg = get_evidence_api_provider(provider_id, include_secrets=True)
            eff_key = str((cfg or {}).get("api_key") or "").strip() or None

        search_params: dict[str, Any] = {
            "db": "pubmed",
            "retmode": "json",
            "retmax": max_results,
            "term": term,
        }
        sum_params: dict[str, Any] = {"db": "pubmed", "retmode": "json"}
        if eff_key:
            search_params["api_key"] = eff_key
            sum_params["api_key"] = eff_key

        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            r_search = client.get(f"{resolved_base}/esearch.fcgi", params=search_params)
            r_search.raise_for_status()
            idlist = (r_search.json().get("esearchresult") or {}).get("idlist") or []
            if not idlist:
                return {"provider": provider_id, "status": "ok", "error": None, "items": []}

            sum_params["id"] = ",".join(str(i) for i in idlist)
            r_sum = client.get(f"{resolved_base}/esummary.fcgi", params=sum_params)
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
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_clinicaltrials_v2(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "clinicaltrials",
) -> dict[str, Any]:
    """Fetch active/completed clinical trials from ClinicalTrials.gov API v2."""
    cond = _site_term(disease_site)
    params: dict[str, Any] = {"query.cond": cond, "pageSize": max_results, "format": "json"}
    if query:
        params["query.term"] = query
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(f"{resolved_base}/studies", params=params)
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
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_europe_pmc(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 15,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "europepmc",
) -> dict[str, Any]:
    """Fetch literature metadata and abstracts from Europe PMC REST API."""
    q = f"{_site_term(disease_site)} {query or ''} radiotherapy".strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        with httpx.Client(timeout=_EUROPEPMC_TIMEOUT, headers=_HEADERS) as client:
            resp = _request_with_retry(
                client,
                "GET",
                f"{resolved_base}/search",
                retries=1,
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
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_crossref_works(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "crossref",
) -> dict[str, Any]:
    """Fetch DOI-resolved oncology works from Crossref API."""
    q = f"{_site_term(disease_site)} {query or ''} radiation oncology".strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        params: dict[str, Any] = {"rows": max_results, "query": q}
        headers = dict(_HEADERS)
        if contact_email and contact_email.strip():
            params["mailto"] = contact_email.strip()
            headers["User-Agent"] = f"RadOnc-MDT-Simulator/1.0 (mailto:{contact_email.strip()})"
        with httpx.Client(timeout=_TIMEOUT, headers=headers) as client:
            resp = client.get(f"{resolved_base}/works", params=params)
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
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_openalex_works(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "openalex",
) -> dict[str, Any]:
    """Fetch scholarly works from OpenAlex API."""
    q = f"{_site_term(disease_site)} {query or ''} radiotherapy".strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        params: dict[str, Any] = {"search": q, "per-page": max_results}
        if contact_email and contact_email.strip():
            params["mailto"] = contact_email.strip()
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(f"{resolved_base}/works", params=params)
            resp.raise_for_status()
            records = resp.json().get("results") or []
            items: list[dict[str, Any]] = []
            for rec in records:
                doi_raw = str(rec.get("doi") or "").strip()
                doi = doi_raw.replace("https://doi.org/", "").replace("http://doi.org/", "") or None
                oid = str(rec.get("id") or "").rstrip("/").split("/")[-1]
                ev_id = doi or oid
                if not ev_id:
                    continue
                src = (rec.get("primary_location") or {}).get("source") or {}
                items.append({
                    "evidence_id": ev_id,
                    "source_type": "openalex",
                    "doi": doi,
                    "title": str(rec.get("title") or ev_id),
                    "journal_or_org": src.get("display_name"),
                    "publication_year": rec.get("publication_year"),
                    "url": rec.get("doi") or rec.get("id"),
                    "disease_site": canonicalize_disease_site(disease_site),
                    "raw_source": rec,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_semantic_scholar_papers(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "semantic_scholar",
) -> dict[str, Any]:
    """Fetch scholarly papers from Semantic Scholar Graph API."""
    q = f"{_site_term(disease_site)} {query or ''} radiotherapy".strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        headers = dict(_HEADERS)
        if api_key and api_key.strip():
            headers["x-api-key"] = api_key.strip()
        with httpx.Client(timeout=_TIMEOUT, headers=headers) as client:
            resp = client.get(
                f"{resolved_base}/paper/search",
                params={"query": q, "limit": max_results, "fields": "title,year,venue,externalIds,url,abstract"},
            )
            resp.raise_for_status()
            records = resp.json().get("data") or []
            items: list[dict[str, Any]] = []
            for rec in records:
                ext = rec.get("externalIds") or {}
                pmid = str(ext.get("PubMed") or "").strip() or None
                doi = str(ext.get("DOI") or "").strip() or None
                ev_id = f"PMID-{pmid}" if pmid else (doi or str(rec.get("paperId") or ""))
                if not ev_id:
                    continue
                items.append({
                    "evidence_id": ev_id,
                    "source_type": "semantic_scholar",
                    "pmid": pmid,
                    "doi": doi,
                    "title": str(rec.get("title") or ev_id),
                    "journal_or_org": rec.get("venue") or None,
                    "publication_year": rec.get("year"),
                    "url": rec.get("url"),
                    "disease_site": canonicalize_disease_site(disease_site),
                    "abstract_snippet": str(rec.get("abstract") or "")[:600] or None,
                    "raw_source": rec,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_custom_json_evidence(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "custom_json",
) -> dict[str, Any]:
    """Fetch normalized JSON list/items from a user-configured biomedical JSON endpoint."""
    q = f"{_site_term(disease_site)} {query or ''}".strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        headers = dict(_HEADERS)
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        with httpx.Client(timeout=_TIMEOUT, headers=headers) as client:
            resp = client.get(resolved_base, params={"query": q, "limit": max_results})
            resp.raise_for_status()
            payload = resp.json()
            raw_list = payload if isinstance(payload, list) else (payload.get("items") or payload.get("results") or [])
            items: list[dict[str, Any]] = []
            for rec in raw_list[:max_results]:
                if not isinstance(rec, dict):
                    continue
                ev_id = str(rec.get("evidence_id") or rec.get("id") or rec.get("doi") or rec.get("pmid") or "").strip()
                title = str(rec.get("title") or ev_id).strip()
                if not ev_id or not title:
                    continue
                items.append({
                    "evidence_id": ev_id,
                    "source_type": "custom_json",
                    "pmid": rec.get("pmid"),
                    "doi": rec.get("doi"),
                    "title": title,
                    "journal_or_org": rec.get("journal_or_org") or rec.get("source"),
                    "publication_year": rec.get("publication_year") or rec.get("year"),
                    "url": rec.get("url"),
                    "disease_site": canonicalize_disease_site(disease_site),
                    "abstract_snippet": str(rec.get("abstract_snippet") or rec.get("abstract") or "")[:600] or None,
                    "raw_source": rec,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_openfda_labels(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "openfda",
) -> dict[str, Any]:
    """Fetch antineoplastic drug labels and safety metadata from openFDA."""
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        eff_key = api_key
        if eff_key is None:
            cfg = get_evidence_api_provider(provider_id, include_secrets=True)
            eff_key = str((cfg or {}).get("api_key") or "").strip() or None
        search_expr = "indications_and_usage:(carcinoma+OR+lymphoma+OR+sarcoma+OR+leukemia+OR+melanoma)"
        if query and query.strip():
            safe_q = query.strip().replace('"', "")
            search_expr = f"({search_expr}) AND ({safe_q})"
        params: dict[str, Any] = {"search": search_expr, "limit": max(1, min(25, max_results))}
        if eff_key:
            params["api_key"] = eff_key
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(f"{resolved_base}/drug/label.json", params=params)
            if resp.status_code == 404:
                return {"provider": provider_id, "status": "ok", "error": None, "items": []}
            resp.raise_for_status()
            records = resp.json().get("results") or []
            items: list[dict[str, Any]] = []
            for idx, rec in enumerate(records):
                if not isinstance(rec, dict):
                    continue
                openfda_meta = rec.get("openfda") or {}
                set_id = str(rec.get("set_id") or rec.get("id") or idx).strip()
                brand = (openfda_meta.get("brand_name") or [None])[0]
                generic = (openfda_meta.get("generic_name") or [None])[0]
                title = str(brand or generic or f"openFDA Drug Label {set_id}").strip()
                indications = rec.get("indications_and_usage") or rec.get("warnings") or []
                snippet = str(indications[0])[:600] if isinstance(indications, list) and indications else None
                items.append({
                    "evidence_id": f"OPENFDA-{set_id}",
                    "source_type": "openfda",
                    "title": title,
                    "journal_or_org": "openFDA / FDA Drug Labels",
                    "publication_year": None,
                    "url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}" if rec.get("set_id") else None,
                    "disease_site": canonicalize_disease_site(disease_site),
                    "abstract_snippet": snippet,
                    "raw_source": rec,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_dailymed_spls(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "dailymed",
) -> dict[str, Any]:
    """Fetch structured product labels (SPLs) from NIH DailyMed v2."""
    drug_q = (query or "cisplatin").strip()
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        params: dict[str, Any] = {"drug_name": drug_q, "pagesize": max(1, min(25, max_results))}
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(f"{resolved_base}/spls.json", params=params)
            resp.raise_for_status()
            records = resp.json().get("data") or []
            items: list[dict[str, Any]] = []
            for idx, rec in enumerate(records):
                if not isinstance(rec, dict):
                    continue
                setid = str(rec.get("setid") or idx).strip()
                title = str(rec.get("title") or f"DailyMed SPL {setid}").strip()
                pub_date = str(rec.get("published_date") or "")
                year = int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None
                items.append({
                    "evidence_id": f"DAILYMED-{setid}",
                    "source_type": "dailymed",
                    "title": title,
                    "journal_or_org": "NIH DailyMed",
                    "publication_year": year,
                    "url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={setid}",
                    "disease_site": canonicalize_disease_site(disease_site),
                    "abstract_snippet": f"SPL version {rec.get('spl_version')}" if rec.get("spl_version") is not None else None,
                    "raw_source": rec,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


def fetch_civic_biomarkers(
    disease_site: str | None = None,
    query: str | None = None,
    max_results: int = 10,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    contact_email: str | None = None,
    provider_id: str = "civic",
) -> dict[str, Any]:
    """Fetch curated oncology biomarker evidence items from CIViC GraphQL API."""
    first_n = max(1, min(25, max_results))
    gql = (
        f"query {{ evidenceItems(first: {first_n}) {{ nodes {{ "
        "id name description evidenceLevel evidenceType "
        "disease { name } therapies { name } source { citation sourceUrl } "
        "} } }"
    )
    try:
        resolved_base = _resolve_base_url(provider_id, base_url).rstrip("/")
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.post(resolved_base, json={"query": gql})
            resp.raise_for_status()
            nodes = ((resp.json().get("data") or {}).get("evidenceItems") or {}).get("nodes") or []
            items: list[dict[str, Any]] = []
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                nid = str(node.get("id") or "").strip()
                if not nid:
                    continue
                disease_name = ((node.get("disease") or {}).get("name")) if isinstance(node.get("disease"), dict) else None
                therapies = [
                    str(t.get("name"))
                    for t in (node.get("therapies") or [])
                    if isinstance(t, dict) and t.get("name")
                ]
                src = node.get("source") if isinstance(node.get("source"), dict) else {}
                title = str(node.get("name") or f"CIViC EID{nid}").strip()
                if therapies:
                    title = f"{title} ({', '.join(therapies[:3])})"
                items.append({
                    "evidence_id": f"CIVIC-{nid}",
                    "source_type": "civic",
                    "title": title,
                    "journal_or_org": str(src.get("citation") or "CIViC"),
                    "publication_year": None,
                    "url": src.get("sourceUrl") or f"https://civicdb.org/links/evidence/{nid}",
                    "disease_site": canonicalize_disease_site(disease_name or disease_site),
                    "abstract_snippet": str(node.get("description") or "")[:600] or None,
                    "level_of_evidence": str(node.get("evidenceLevel") or node.get("evidenceType") or "") or None,
                    "modalities": therapies,
                    "raw_source": node,
                })
            return {"provider": provider_id, "status": "ok", "error": None, "items": items}
    except Exception as exc:
        return {"provider": provider_id, "status": "error", "error": _sanitize_error(exc, api_key), "items": []}


ADAPTER_FETCHERS: dict[str, Any] = {
    "pubmed": fetch_pubmed_trials,
    "clinicaltrials": fetch_clinicaltrials_v2,
    "europepmc": fetch_europe_pmc,
    "crossref": fetch_crossref_works,
    "openalex": fetch_openalex_works,
    "semantic_scholar": fetch_semantic_scholar_papers,
    "openfda": fetch_openfda_labels,
    "dailymed": fetch_dailymed_spls,
    "civic": fetch_civic_biomarkers,
    "custom_json": fetch_custom_json_evidence,
}


def _probe_single_evidence_api(
    *,
    provider_id: str,
    display_name: str,
    adapter_type: str,
    base_url: str,
    api_key: str | None = None,
    contact_email: str | None = None,
) -> dict[str, Any]:
    validated_url = validate_provider_base_url(base_url)
    if not validated_url:
        raise ValueError("base_url cannot be blank.")
    base = validated_url.rstrip("/")
    headers = dict(_HEADERS)
    if contact_email and contact_email.strip():
        headers["User-Agent"] = f"RadOnc-MDT-Simulator/1.0 (mailto:{contact_email.strip()})"

    probe_url = base
    probe_method = "GET"
    params: dict[str, Any] = {}
    json_body: dict[str, Any] | None = None
    probe_timeout = _TEST_TIMEOUT
    probe_retries = 0
    if adapter_type == "pubmed":
        probe_url = f"{base}/esearch.fcgi"
        params = {"db": "pubmed", "retmode": "json", "retmax": 1, "term": "radiotherapy"}
        if api_key and api_key.strip():
            params["api_key"] = api_key.strip()
    elif adapter_type == "clinicaltrials":
        probe_url = f"{base}/studies"
        params = {"query.cond": "radiotherapy", "pageSize": 1, "format": "json"}
    elif adapter_type == "europepmc":
        probe_url = f"{base}/search"
        params = {"query": "radiotherapy", "resultType": "idlist", "pageSize": 1, "format": "json"}
        probe_timeout = _EUROPEPMC_TIMEOUT
        probe_retries = 1
    elif adapter_type == "crossref":
        probe_url = f"{base}/works"
        params = {"rows": 1, "query": "radiotherapy"}
        if contact_email and contact_email.strip():
            params["mailto"] = contact_email.strip()
    elif adapter_type == "openalex":
        probe_url = f"{base}/works"
        params = {"search": "radiotherapy", "per-page": 1}
        if contact_email and contact_email.strip():
            params["mailto"] = contact_email.strip()
    elif adapter_type == "semantic_scholar":
        probe_url = f"{base}/paper/search"
        params = {"query": "radiotherapy", "limit": 1, "fields": "title"}
        if api_key and api_key.strip():
            headers["x-api-key"] = api_key.strip()
    elif adapter_type == "openfda":
        probe_url = f"{base}/drug/label.json"
        params = {"search": "indications_and_usage:carcinoma", "limit": 1}
        if api_key and api_key.strip():
            params["api_key"] = api_key.strip()
    elif adapter_type == "dailymed":
        probe_url = f"{base}/spls.json"
        params = {"drug_name": "cisplatin", "pagesize": 1}
    elif adapter_type == "civic":
        probe_url = base
        probe_method = "POST"
        json_body = {"query": "{ __typename }"}
    elif adapter_type == "custom_json":
        probe_url = base
        params = {"query": "radiotherapy", "limit": 1}
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

    started = time.perf_counter()
    try:
        with httpx.Client(timeout=probe_timeout, headers=headers) as client:
            req_kwargs: dict[str, Any] = {"json": json_body} if json_body is not None else {"params": params}
            resp = _request_with_retry(
                client,
                probe_method,
                probe_url,
                retries=probe_retries,
                **req_kwargs,
            )
            latency_ms = int(round((time.perf_counter() - started) * 1000))
            if resp.status_code >= 400:
                return {
                    "provider_id": provider_id,
                    "display_name": display_name,
                    "adapter_type": adapter_type,
                    "ok": False,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "message": f"HTTP {resp.status_code}",
                    "sample_count": 0,
                }
            data = resp.json()
            sample_count = 0
            if isinstance(data, list):
                sample_count = len(data)
            elif isinstance(data, dict):
                if "esearchresult" in data:
                    sample_count = len((data.get("esearchresult") or {}).get("idlist") or [])
                elif "studies" in data:
                    sample_count = len(data.get("studies") or [])
                elif "resultList" in data:
                    sample_count = len((data.get("resultList") or {}).get("result") or [])
                elif "message" in data and isinstance(data["message"], dict):
                    sample_count = len(data["message"].get("items") or [])
                elif "results" in data:
                    sample_count = len(data.get("results") or [])
                elif "data" in data:
                    d = data.get("data")
                    if isinstance(d, list):
                        sample_count = len(d)
                    elif isinstance(d, dict) and d.get("__typename"):
                        sample_count = 1
                elif "items" in data:
                    sample_count = len(data.get("items") or [])
            return {
                "provider_id": provider_id,
                "display_name": display_name,
                "adapter_type": adapter_type,
                "ok": True,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "message": f"Connected ({resp.status_code}) • {latency_ms} ms",
                "sample_count": sample_count,
            }
    except httpx.TimeoutException:
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        return {
            "provider_id": provider_id,
            "display_name": display_name,
            "adapter_type": adapter_type,
            "ok": False,
            "status_code": None,
            "latency_ms": latency_ms,
            "message": "Request timed out",
            "sample_count": 0,
        }
    except httpx.ConnectError:
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        return {
            "provider_id": provider_id,
            "display_name": display_name,
            "adapter_type": adapter_type,
            "ok": False,
            "status_code": None,
            "latency_ms": latency_ms,
            "message": "Unable to reach host",
            "sample_count": 0,
        }
    except Exception as exc:
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        return {
            "provider_id": provider_id,
            "display_name": display_name,
            "adapter_type": adapter_type,
            "ok": False,
            "status_code": None,
            "latency_ms": latency_ms,
            "message": f"Probe failed ({type(exc).__name__})",
            "sample_count": 0,
        }


def test_evidence_api_connections(
    *,
    provider_id: str | None = None,
) -> list[dict[str, Any]]:
    """Test live connectivity for one saved provider or all enabled providers."""
    if provider_id:
        cfg = get_evidence_api_provider(provider_id, include_secrets=True)
        if cfg is None:
            raise ValueError(f"Unknown Evidence API provider: {provider_id}")
        return [
            _probe_single_evidence_api(
                provider_id=cfg["provider_id"],
                display_name=cfg["display_name"],
                adapter_type=cfg["adapter_type"],
                base_url=cfg["base_url"],
                api_key=cfg.get("api_key"),
                contact_email=cfg.get("contact_email"),
            )
        ]

    enabled = [c for c in list_evidence_api_settings(include_secrets=True) if c.get("enabled")]
    return [
        _probe_single_evidence_api(
            provider_id=cfg["provider_id"],
            display_name=cfg["display_name"],
            adapter_type=cfg["adapter_type"],
            base_url=cfg["base_url"],
            api_key=cfg.get("api_key"),
            contact_email=cfg.get("contact_email"),
        )
        for cfg in enabled
    ]
