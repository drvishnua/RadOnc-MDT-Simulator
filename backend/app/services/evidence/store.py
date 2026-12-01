"""SQLite Evidence Grid persistence (`evidence_items` & `evidence_sync_runs`)."""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services import run_store

_LANDMARK_TRIALS_PATH = Path(__file__).resolve().parents[2] / "evidence_catalogues" / "landmark_trials.json"

_CANONICAL_SITE_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("head & neck", "head_and_neck", "head and neck", "oropharynx", "tonsil", "larynx", "hypopharynx", "nasopharynx", "oral cavity", "tongue", "salivary", "parotid"), "head_and_neck"),
    (("breast", "dcis", "ductal carcinoma", "lobular carcinoma"), "breast"),
    (("lung", "nsclc", "sclc", "thoracic", "mesothelioma", "thymic", "thymoma"), "lung"),
    (("prostate",), "prostate"),
    (("gyn", "gynecologic", "cervix", "cervical", "endometri", "uterus", "uterine", "vulva", "vagina", "ovary", "ovarian", "gtn"), "gynecologic"),
    (("gi", "gi_colorectal", "colorectal", "rectum", "rectal", "colon", "anal", "esophag", "gastric", "stomach", "pancrea", "hcc", "liver", "hepatocellular", "appendix"), "gi_colorectal"),
    (("cns", "brain", "glioma", "glioblastoma", "gbm", "astrocytoma", "oligodendroglioma", "medulloblastoma"), "cns"),
    (("bladder", "urothelial"), "bladder"),
    (("sarcoma", "rhabdomyosarcoma"), "sarcoma"),
    (("lymphoma", "hodgkin", "dlbcl", "myeloma"), "lymphoma"),
    (("skin", "melanoma", "merkel", "uveal"), "skin"),
    (("pediatric", "wilms", "neuroblastoma"), "pediatric"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonicalize_disease_site(raw_site: str | None) -> str:
    """Normalize mixed-case disease site labels into canonical snake_case keys."""
    if not raw_site or not raw_site.strip():
        return "pan_cancer"
    low = raw_site.strip().lower()
    for tokens, canonical in _CANONICAL_SITE_RULES:
        if low in tokens or any(tok in low for tok in tokens):
            return canonical
    return "pan_cancer"


@contextmanager
def _connect():
    run_store.initialize_database()
    conn = sqlite3.connect(run_store.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS evidence_items (
            evidence_id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            title TEXT NOT NULL,
            short_name TEXT,
            journal_or_org TEXT,
            publication_year INTEGER,
            publication_date TEXT,
            pmid TEXT,
            doi TEXT,
            nct_id TEXT,
            url TEXT,
            disease_site TEXT NOT NULL,
            subsites_json TEXT NOT NULL,
            stage_setting_json TEXT NOT NULL,
            biomarkers_json TEXT NOT NULL,
            modalities_json TEXT NOT NULL,
            rt_regimen TEXT,
            systemic_regimen TEXT,
            trial_arms_json TEXT NOT NULL,
            primary_endpoint TEXT,
            key_results TEXT,
            key_toxicity TEXT,
            level_of_evidence TEXT,
            guideline_tier TEXT,
            clinical_recommendation TEXT,
            abstract_snippet TEXT,
            raw_source_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            is_curated_seed INTEGER NOT NULL DEFAULT 0
        )
        """)
        conn.execute("""
        CREATE TABLE IF NOT EXISTS evidence_sync_runs (
            sync_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            disease_site TEXT,
            query_text TEXT,
            items_fetched INTEGER NOT NULL DEFAULT 0,
            items_upserted INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            error_message TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT
        )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_site ON evidence_items(disease_site)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_pmid ON evidence_items(pmid)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_nct ON evidence_items(nct_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_doi ON evidence_items(doi)")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_evidence_tables() -> None:
    """Ensure evidence_items and evidence_sync_runs tables exist."""
    with _connect():
        pass


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for col, out_key in (
        ("subsites_json", "subsites"),
        ("stage_setting_json", "stage_setting"),
        ("biomarkers_json", "biomarkers"),
        ("modalities_json", "modalities"),
        ("trial_arms_json", "trial_arms"),
    ):
        try:
            d[out_key] = json.loads(d.pop(col) or "[]")
        except Exception:
            d[out_key] = []
    d.pop("raw_source_json", None)
    d["is_curated_seed"] = bool(d.get("is_curated_seed"))
    return d


def _norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    clean = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE)
    return clean.lower() or None


def upsert_evidence_item(item: dict[str, Any]) -> str:
    """Insert or merge an evidence item with deduplication priority: pmid -> nct_id -> doi -> evidence_id."""
    pmid = (str(item.get("pmid")).strip() if item.get("pmid") else None) or None
    nct_id = (str(item.get("nct_id")).strip().upper() if item.get("nct_id") else None) or None
    doi = _norm_doi(item.get("doi"))
    incoming_id = str(item.get("evidence_id") or "").strip() or (f"PMID-{pmid}" if pmid else (nct_id or (doi or str(uuid.uuid4()))))

    with _connect() as db:
        existing: sqlite3.Row | None = None
        for col, val in (("pmid", pmid), ("nct_id", nct_id), ("doi", doi), ("evidence_id", incoming_id)):
            if val:
                existing = db.execute(f"SELECT * FROM evidence_items WHERE {col} = ? LIMIT 1", (val,)).fetchone()
                if existing is not None:
                    break

        now = _now()
        subsites_j = json.dumps(item.get("subsites") or [], ensure_ascii=False)
        stage_j = json.dumps(item.get("stage_setting") or [], ensure_ascii=False)
        bio_j = json.dumps(item.get("biomarkers") or [], ensure_ascii=False)
        mod_j = json.dumps(item.get("modalities") or [], ensure_ascii=False)
        arms_j = json.dumps(item.get("trial_arms") or [], ensure_ascii=False)
        raw_j = json.dumps(item.get("raw_source") or item, ensure_ascii=False)
        site = canonicalize_disease_site(item.get("disease_site"))

        if existing is None:
            db.execute(
                """INSERT INTO evidence_items (
                    evidence_id, source_type, title, short_name, journal_or_org,
                    publication_year, publication_date, pmid, doi, nct_id, url,
                    disease_site, subsites_json, stage_setting_json, biomarkers_json,
                    modalities_json, rt_regimen, systemic_regimen, trial_arms_json,
                    primary_endpoint, key_results, key_toxicity, level_of_evidence,
                    guideline_tier, clinical_recommendation, abstract_snippet,
                    raw_source_json, fetched_at, is_curated_seed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    incoming_id,
                    str(item.get("source_type") or "pubmed"),
                    str(item.get("title") or incoming_id),
                    item.get("short_name"),
                    item.get("journal_or_org"),
                    item.get("publication_year"),
                    item.get("publication_date"),
                    pmid,
                    doi,
                    nct_id,
                    item.get("url"),
                    site,
                    subsites_j,
                    stage_j,
                    bio_j,
                    mod_j,
                    item.get("rt_regimen"),
                    item.get("systemic_regimen"),
                    arms_j,
                    item.get("primary_endpoint"),
                    item.get("key_results"),
                    item.get("key_toxicity"),
                    item.get("level_of_evidence"),
                    item.get("guideline_tier"),
                    item.get("clinical_recommendation"),
                    item.get("abstract_snippet"),
                    raw_j,
                    item.get("fetched_at") or now,
                    1 if item.get("is_curated_seed") else 0,
                ),
            )
            return incoming_id

        ex_id = str(existing["evidence_id"])
        is_seed = bool(existing["is_curated_seed"])
        merged = {
            "short_name": existing["short_name"] if (is_seed and existing["short_name"]) else (item.get("short_name") or existing["short_name"]),
            "journal_or_org": existing["journal_or_org"] or item.get("journal_or_org"),
            "publication_year": existing["publication_year"] or item.get("publication_year"),
            "publication_date": existing["publication_date"] or item.get("publication_date"),
            "pmid": existing["pmid"] or pmid,
            "doi": existing["doi"] or doi,
            "nct_id": existing["nct_id"] or nct_id,
            "url": existing["url"] or item.get("url"),
            "disease_site": existing["disease_site"] if is_seed else (site if site != "pan_cancer" else existing["disease_site"]),
            "primary_endpoint": existing["primary_endpoint"] or item.get("primary_endpoint"),
            "key_results": existing["key_results"] or item.get("key_results"),
            "clinical_recommendation": existing["clinical_recommendation"] or item.get("clinical_recommendation"),
            "abstract_snippet": existing["abstract_snippet"] or item.get("abstract_snippet"),
            "fetched_at": now,
        }
        db.execute(
            """UPDATE evidence_items SET
                short_name = ?, journal_or_org = ?, publication_year = ?, publication_date = ?,
                pmid = ?, doi = ?, nct_id = ?, url = ?, disease_site = ?,
                primary_endpoint = ?, key_results = ?, clinical_recommendation = ?,
                abstract_snippet = ?, fetched_at = ?
            WHERE evidence_id = ?""",
            (
                merged["short_name"],
                merged["journal_or_org"],
                merged["publication_year"],
                merged["publication_date"],
                merged["pmid"],
                merged["doi"],
                merged["nct_id"],
                merged["url"],
                merged["disease_site"],
                merged["primary_endpoint"],
                merged["key_results"],
                merged["clinical_recommendation"],
                merged["abstract_snippet"],
                merged["fetched_at"],
                ex_id,
            ),
        )
        return ex_id


def seed_curated_landmark_trials() -> int:
    """Idempotently seed all entries from landmark_trials.json preserving source_id as evidence_id."""
    initialize_evidence_tables()
    if not _LANDMARK_TRIALS_PATH.is_file():
        return 0
    raw = json.loads(_LANDMARK_TRIALS_PATH.read_text(encoding="utf-8"))
    entries = raw.get("entries") or raw.get("trials") or []
    count = 0
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("source_id"):
            continue
        pub_date = str(entry.get("publication_date") or "")
        pub_year = int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None
        doi_url = str(entry.get("doi_or_url") or "")
        doi = _norm_doi(doi_url) if "10." in doi_url else None
        passages = entry.get("key_passages") or []
        snippet = ""
        if passages:
            p0 = passages[0]
            snippet = p0.get("text", "") if isinstance(p0, dict) else str(p0)
        endpoints = entry.get("endpoints") or {}
        primary_ep = endpoints.get("primary_endpoint") if isinstance(endpoints, dict) else None
        topics = [str(t) for t in (entry.get("topics") or [])]
        upsert_evidence_item(
            {
                "evidence_id": str(entry["source_id"]),
                "source_type": "landmark_trial",
                "title": entry.get("title") or entry["source_id"],
                "short_name": str(entry["source_id"]),
                "journal_or_org": entry.get("organization"),
                "publication_year": pub_year,
                "publication_date": pub_date or None,
                "doi": doi,
                "url": doi_url or None,
                "disease_site": entry.get("disease_site"),
                "subsites": topics,
                "stage_setting": [entry["stage_criteria"]] if entry.get("stage_criteria") else [],
                "biomarkers": [],
                "modalities": [str(s) for s in (entry.get("specialties") or [])],
                "trial_arms": entry.get("trial_arms") or [],
                "primary_endpoint": primary_ep,
                "key_results": json.dumps(endpoints, ensure_ascii=False)[:600] if endpoints else None,
                "level_of_evidence": entry.get("level_of_evidence"),
                "clinical_recommendation": entry.get("clinical_recommendation"),
                "abstract_snippet": snippet[:800] or None,
                "raw_source": entry,
                "is_curated_seed": True,
            }
        )
        count += 1
    from app.services.evidence.curated_registry import get_curated_registry_entries

    for reg_entry in get_curated_registry_entries():
        upsert_evidence_item(reg_entry)
        count += 1
    return count


def search_evidence(
    query: str | None = None,
    disease_site: str | None = None,
    source_type: str | None = None,
    biomarker: str | None = None,
    modality: str | None = None,
    year_min: int | None = None,
    year_max: int | None = None,
    curated_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Query the SQLite Evidence Grid with faceted filters."""
    where: list[str] = []
    params: list[Any] = []
    if query and query.strip():
        q = f"%{query.strip().lower()}%"
        where.append(
            "(LOWER(title) LIKE ? OR LOWER(COALESCE(short_name,'')) LIKE ? OR LOWER(COALESCE(abstract_snippet,'')) LIKE ? OR LOWER(COALESCE(clinical_recommendation,'')) LIKE ? OR LOWER(evidence_id) LIKE ?)"
        )
        params.extend([q, q, q, q, q])
    if disease_site and disease_site.strip():
        where.append("disease_site = ?")
        params.append(canonicalize_disease_site(disease_site))
    if source_type and source_type.strip():
        where.append("source_type = ?")
        params.append(source_type.strip().lower())
    if biomarker and biomarker.strip():
        b = f"%{biomarker.strip().lower()}%"
        where.append("(LOWER(biomarkers_json) LIKE ? OR LOWER(COALESCE(abstract_snippet,'')) LIKE ? OR LOWER(title) LIKE ?)")
        params.extend([b, b, b])
    if modality and modality.strip():
        m = f"%{modality.strip().lower()}%"
        where.append("(LOWER(modalities_json) LIKE ? OR LOWER(COALESCE(rt_regimen,'')) LIKE ? OR LOWER(COALESCE(systemic_regimen,'')) LIKE ?)")
        params.extend([m, m, m])
    if year_min is not None:
        where.append("publication_year >= ?")
        params.append(int(year_min))
    if year_max is not None:
        where.append("publication_year <= ?")
        params.append(int(year_max))
    if curated_only:
        where.append("is_curated_seed = 1")

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    with _connect() as db:
        total = int(db.execute(f"SELECT COUNT(*) FROM evidence_items {clause}", params).fetchone()[0])
        rows = db.execute(
            f"SELECT * FROM evidence_items {clause} ORDER BY is_curated_seed DESC, COALESCE(publication_year, 0) DESC, evidence_id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        site_facets = {
            r[0]: r[1]
            for r in db.execute("SELECT disease_site, COUNT(*) FROM evidence_items GROUP BY disease_site").fetchall()
        }
        type_facets = {
            r[0]: r[1]
            for r in db.execute("SELECT source_type, COUNT(*) FROM evidence_items GROUP BY source_type").fetchall()
        }
    return {
        "items": [_row_to_dict(r) for r in rows],
        "total": total,
        "facets": {"disease_sites": site_facets, "source_types": type_facets},
    }


def get_evidence_item(evidence_id: str) -> dict[str, Any] | None:
    with _connect() as db:
        row = db.execute("SELECT * FROM evidence_items WHERE evidence_id = ? LIMIT 1", (evidence_id,)).fetchone()
        return _row_to_dict(row) if row else None


def get_evidence_stats() -> dict[str, Any]:
    with _connect() as db:
        total = int(db.execute("SELECT COUNT(*) FROM evidence_items").fetchone()[0])
        curated = int(db.execute("SELECT COUNT(*) FROM evidence_items WHERE is_curated_seed = 1").fetchone()[0])
        sites = {r[0]: r[1] for r in db.execute("SELECT disease_site, COUNT(*) FROM evidence_items GROUP BY disease_site").fetchall()}
        types = {r[0]: r[1] for r in db.execute("SELECT source_type, COUNT(*) FROM evidence_items GROUP BY source_type").fetchall()}
        last_row = db.execute(
            "SELECT completed_at FROM evidence_sync_runs WHERE status = 'completed' ORDER BY completed_at DESC LIMIT 1"
        ).fetchone()
    return {
        "total_items": total,
        "curated_seed_count": curated,
        "live_synced_count": max(0, total - curated),
        "by_disease_site": sites,
        "by_source_type": types,
        "last_sync_at": last_row[0] if last_row else None,
    }


def log_sync_run(
    *,
    provider: str,
    disease_site: str | None,
    query_text: str | None,
    items_fetched: int,
    items_upserted: int,
    status: str,
    error_message: str | None,
    started_at: str,
    completed_at: str,
) -> str:
    sync_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute(
            """INSERT INTO evidence_sync_runs (
                sync_id, provider, disease_site, query_text, items_fetched,
                items_upserted, status, error_message, started_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (sync_id, provider, disease_site, query_text, items_fetched, items_upserted, status, error_message, started_at, completed_at),
        )
    return sync_id


def get_last_completed_sync_at() -> str | None:
    with _connect() as db:
        row = db.execute(
            "SELECT completed_at FROM evidence_sync_runs WHERE status = 'completed' ORDER BY completed_at DESC LIMIT 1"
        ).fetchone()
        return str(row[0]) if row and row[0] else None


def find_evidence_by_identifier(token: str) -> dict[str, Any] | None:
    """Lookup an evidence item by evidence_id, pmid, nct_id, or doi."""
    clean = token.strip()
    if not clean:
        return None
    up = clean.upper()
    norm_doi = _norm_doi(clean)
    with _connect() as db:
        row = db.execute(
            """SELECT * FROM evidence_items
            WHERE UPPER(evidence_id) = ? OR pmid = ? OR UPPER(COALESCE(nct_id,'')) = ? OR LOWER(COALESCE(doi,'')) = ?
            LIMIT 1""",
            (up, clean, up, norm_doi or ""),
        ).fetchone()
        return _row_to_dict(row) if row else None
