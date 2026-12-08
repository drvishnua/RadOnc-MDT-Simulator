"""SQLite-backed configurable Evidence Grid API provider settings store."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from app.services import run_store
from app.services.llm.settings_store import _mask_api_key, validate_provider_base_url

SUPPORTED_ADAPTER_TYPES: tuple[str, ...] = (
    "pubmed",
    "clinicaltrials",
    "europepmc",
    "crossref",
    "openalex",
    "semantic_scholar",
    "custom_json",
    "openfda",
    "dailymed",
    "civic",
)

BUILTIN_EVIDENCE_API_DEFAULTS: tuple[dict[str, Any], ...] = (
    {
        "provider_id": "pubmed",
        "display_name": "PubMed (NCBI E-Utilities)",
        "adapter_type": "pubmed",
        "base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
        "default_base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
        "enabled": True,
        "env_var": "NCBI_API_KEY",
        "supports_api_key": True,
        "supports_contact_email": False,
        "is_builtin": True,
        "sort_order": 1,
    },
    {
        "provider_id": "clinicaltrials",
        "display_name": "ClinicalTrials.gov API v2",
        "adapter_type": "clinicaltrials",
        "base_url": "https://clinicaltrials.gov/api/v2",
        "default_base_url": "https://clinicaltrials.gov/api/v2",
        "enabled": True,
        "env_var": None,
        "supports_api_key": False,
        "supports_contact_email": False,
        "is_builtin": True,
        "sort_order": 2,
    },
    {
        "provider_id": "europepmc",
        "display_name": "Europe PMC",
        "adapter_type": "europepmc",
        "base_url": "https://www.ebi.ac.uk/europepmc/webservices/rest",
        "default_base_url": "https://www.ebi.ac.uk/europepmc/webservices/rest",
        "enabled": True,
        "env_var": None,
        "supports_api_key": False,
        "supports_contact_email": False,
        "is_builtin": True,
        "sort_order": 3,
    },
    {
        "provider_id": "crossref",
        "display_name": "Crossref",
        "adapter_type": "crossref",
        "base_url": "https://api.crossref.org",
        "default_base_url": "https://api.crossref.org",
        "enabled": True,
        "env_var": None,
        "supports_api_key": False,
        "supports_contact_email": True,
        "is_builtin": True,
        "sort_order": 4,
    },
)

OPTIONAL_ADAPTER_DEFAULTS: dict[str, dict[str, str]] = {
    "pubmed": {
        "display_name": "Custom PubMed / NCBI Mirror",
        "base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
    },
    "clinicaltrials": {
        "display_name": "Custom ClinicalTrials.gov Mirror",
        "base_url": "https://clinicaltrials.gov/api/v2",
    },
    "europepmc": {
        "display_name": "Custom Europe PMC Mirror",
        "base_url": "https://www.ebi.ac.uk/europepmc/webservices/rest",
    },
    "crossref": {
        "display_name": "Custom Crossref Mirror",
        "base_url": "https://api.crossref.org",
    },
    "openalex": {
        "display_name": "OpenAlex",
        "base_url": "https://api.openalex.org",
    },
    "semantic_scholar": {
        "display_name": "Semantic Scholar",
        "base_url": "https://api.semanticscholar.org/graph/v1",
    },
    "custom_json": {
        "display_name": "Custom Biomedical JSON API",
        "base_url": "",
    },
    "openfda": {
        "display_name": "openFDA Drug Labels & Safety",
        "base_url": "https://api.fda.gov",
    },
    "dailymed": {
        "display_name": "DailyMed (NIH Drug SPLs)",
        "base_url": "https://dailymed.nlm.nih.gov/dailymed/services/v2",
    },
    "civic": {
        "display_name": "CIViC Oncology Biomarkers",
        "base_url": "https://civicdb.org/api/graphql",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect():
    run_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(run_store.DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def initialize_evidence_api_settings_table() -> None:
    """Create and seed built-in Evidence API provider rows if empty."""
    with _connect() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS evidence_api_settings (
                provider_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                adapter_type TEXT NOT NULL,
                base_url TEXT NOT NULL,
                default_base_url TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                api_key TEXT NOT NULL DEFAULT '',
                contact_email TEXT NOT NULL DEFAULT '',
                is_builtin INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 100,
                updated_at TEXT NOT NULL
            )
            """
        )
        now = _now()
        for entry in BUILTIN_EVIDENCE_API_DEFAULTS:
            db.execute(
                """
                INSERT OR IGNORE INTO evidence_api_settings (
                    provider_id, display_name, adapter_type, base_url, default_base_url,
                    enabled, api_key, contact_email, is_builtin, sort_order, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, '', '', ?, ?, ?)
                """,
                (
                    entry["provider_id"],
                    entry["display_name"],
                    entry["adapter_type"],
                    entry["base_url"],
                    entry["default_base_url"],
                    1 if entry["enabled"] else 0,
                    1 if entry["is_builtin"] else 0,
                    entry["sort_order"],
                    now,
                ),
            )


def _row_to_provider_dict(row: sqlite3.Row, *, include_secrets: bool) -> dict[str, Any]:
    pid = str(row["provider_id"])
    adapter_type = str(row["adapter_type"])
    meta = next((d for d in BUILTIN_EVIDENCE_API_DEFAULTS if d["provider_id"] == pid), None)
    stored_key = str(row["api_key"] or "").strip()
    if meta:
        env_var = meta.get("env_var")
    elif adapter_type == "semantic_scholar":
        env_var = "SEMANTIC_SCHOLAR_API_KEY"
    elif adapter_type == "openfda":
        env_var = "OPENFDA_API_KEY"
    else:
        env_var = None
    env_key = str(os.getenv(env_var) or "").strip() if env_var else ""
    effective_key = stored_key or env_key

    out: dict[str, Any] = {
        "provider_id": pid,
        "display_name": str(row["display_name"]),
        "adapter_type": adapter_type,
        "base_url": str(row["base_url"]),
        "default_base_url": str(row["default_base_url"]),
        "enabled": bool(row["enabled"]),
        "has_api_key": bool(effective_key),
        "api_key_masked": _mask_api_key(effective_key),
        "using_env_key": bool(not stored_key and env_key),
        "contact_email": str(row["contact_email"] or ""),
        "supports_api_key": bool(meta["supports_api_key"]) if meta else adapter_type in ("pubmed", "semantic_scholar", "openfda", "custom_json"),
        "supports_contact_email": bool(meta["supports_contact_email"]) if meta else adapter_type in ("crossref", "openalex", "custom_json"),
        "is_builtin": bool(row["is_builtin"]),
        "sort_order": int(row["sort_order"]),
        "updated_at": str(row["updated_at"]),
    }
    if include_secrets:
        out["api_key"] = effective_key
    return out


def list_evidence_api_settings(*, include_secrets: bool = False) -> list[dict[str, Any]]:
    """Return all configured Evidence API providers ordered by sort_order."""
    initialize_evidence_api_settings_table()
    with _connect() as db:
        rows = db.execute(
            "SELECT * FROM evidence_api_settings ORDER BY sort_order ASC, provider_id ASC"
        ).fetchall()
    return [_row_to_provider_dict(r, include_secrets=include_secrets) for r in rows]


def get_evidence_api_provider(provider_id: str, *, include_secrets: bool = False) -> dict[str, Any] | None:
    """Fetch a single configured Evidence API provider by ID."""
    initialize_evidence_api_settings_table()
    with _connect() as db:
        row = db.execute(
            "SELECT * FROM evidence_api_settings WHERE provider_id = ? LIMIT 1",
            (provider_id.strip(),),
        ).fetchone()
    return _row_to_provider_dict(row, include_secrets=include_secrets) if row else None


def upsert_evidence_api_settings(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate and persist updates, custom additions, or custom deletions for Evidence APIs."""
    if not isinstance(payload, dict):
        raise ValueError("Evidence API settings payload must be an object.")
    initialize_evidence_api_settings_table()

    delete_ids = [str(x).strip() for x in (payload.get("delete_ids") or []) if str(x or "").strip()]
    providers_patch = payload.get("providers") or []
    if not isinstance(providers_patch, list):
        raise ValueError("'providers' must be a list.")

    now = _now()
    with _connect() as db:
        for del_id in delete_ids:
            row = db.execute(
                "SELECT is_builtin FROM evidence_api_settings WHERE provider_id = ?",
                (del_id,),
            ).fetchone()
            if row is not None:
                if int(row["is_builtin"]) == 1:
                    raise ValueError(f"Built-in provider '{del_id}' cannot be deleted; disable it instead.")
                db.execute("DELETE FROM evidence_api_settings WHERE provider_id = ?", (del_id,))

        for idx, item in enumerate(providers_patch):
            if not isinstance(item, dict):
                raise ValueError("Each provider entry must be an object.")
            pid = str(item.get("provider_id") or "").strip()
            if not pid:
                raise ValueError("provider_id cannot be blank.")

            existing = db.execute(
                "SELECT * FROM evidence_api_settings WHERE provider_id = ?",
                (pid,),
            ).fetchone()

            if existing is None:
                adapter_type = str(item.get("adapter_type") or "custom_json").strip().lower()
                if adapter_type not in SUPPORTED_ADAPTER_TYPES:
                    raise ValueError(f"Unsupported adapter_type: {adapter_type}")
                defaults = OPTIONAL_ADAPTER_DEFAULTS.get(adapter_type, {})
                display_name = str(item.get("display_name") or defaults.get("display_name") or pid).strip()
                raw_url = str(item.get("base_url") or defaults.get("base_url") or "").strip()
                validated_url = validate_provider_base_url(raw_url)
                if not validated_url:
                    raise ValueError(f"Provider '{pid}' requires a valid http:// or https:// base_url.")
                default_url = str(item.get("default_base_url") or validated_url).strip().rstrip("/")
                enabled = bool(item.get("enabled", True))
                raw_key = str(item.get("api_key") or "").strip()
                if "••" in raw_key:
                    raw_key = ""
                contact_email = str(item.get("contact_email") or "").strip()
                db.execute(
                    """
                    INSERT INTO evidence_api_settings (
                        provider_id, display_name, adapter_type, base_url, default_base_url,
                        enabled, api_key, contact_email, is_builtin, sort_order, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        pid,
                        display_name,
                        adapter_type,
                        validated_url,
                        default_url,
                        1 if enabled else 0,
                        raw_key,
                        contact_email,
                        100 + idx,
                        now,
                    ),
                )
            else:
                display_name = str(item.get("display_name") or existing["display_name"]).strip()
                if "base_url" in item and item["base_url"] is not None:
                    validated_url = validate_provider_base_url(str(item["base_url"]))
                    if not validated_url:
                        raise ValueError(f"Provider '{pid}' base_url cannot be blank.")
                else:
                    validated_url = str(existing["base_url"])

                enabled = bool(item.get("enabled")) if "enabled" in item else bool(existing["enabled"])
                contact_email = (
                    str(item["contact_email"]).strip()
                    if "contact_email" in item and item["contact_email"] is not None
                    else str(existing["contact_email"] or "")
                )

                if item.get("clear_api_key") is True:
                    api_key = ""
                elif "api_key" in item and item["api_key"] is not None:
                    cand = str(item["api_key"]).strip()
                    api_key = str(existing["api_key"] or "") if (not cand or "••" in cand) else cand
                else:
                    api_key = str(existing["api_key"] or "")

                db.execute(
                    """
                    UPDATE evidence_api_settings
                    SET display_name = ?, base_url = ?, enabled = ?, api_key = ?, contact_email = ?, updated_at = ?
                    WHERE provider_id = ?
                    """,
                    (
                        display_name,
                        validated_url,
                        1 if enabled else 0,
                        api_key,
                        contact_email,
                        now,
                        pid,
                    ),
                )

    return list_evidence_api_settings(include_secrets=False)
