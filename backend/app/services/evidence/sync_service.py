"""Evidence Grid Sync Orchestrator & Non-Blocking Startup Freshness."""
from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.evidence.providers import (
    fetch_clinicaltrials_v2,
    fetch_crossref_works,
    fetch_europe_pmc,
    fetch_pubmed_trials,
)
from app.services.evidence.store import (
    get_last_completed_sync_at,
    initialize_evidence_tables,
    log_sync_run,
    seed_curated_landmark_trials,
    upsert_evidence_item,
)

PROVIDERS = {
    "pubmed": fetch_pubmed_trials,
    "clinical_trial": fetch_clinicaltrials_v2,
    "europe_pmc": fetch_europe_pmc,
    "crossref": fetch_crossref_works,
}

_CORE_SITES = ("head_and_neck", "breast", "lung", "prostate")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sync_evidence(
    disease_site: str | None = None,
    query: str | None = None,
    providers: list[str] | None = None,
    max_per_provider: int = 10,
) -> dict[str, Any]:
    """Run selected live research providers, deduplicate/upsert into SQLite, and log sync runs."""
    initialize_evidence_tables()
    selected = providers or list(PROVIDERS.keys())
    items_fetched = 0
    items_upserted = 0
    provider_results: list[dict[str, Any]] = []
    any_error = False

    for name in selected:
        fn = PROVIDERS.get(name)
        if fn is None:
            provider_results.append({"provider": name, "status": "error", "error": "Unknown provider", "fetched": 0, "upserted": 0})
            any_error = True
            continue
        started = _now()
        res = fn(disease_site=disease_site, query=query, max_results=max_per_provider)
        completed = _now()
        items = res.get("items") or []
        fetched = len(items)
        upserted = 0
        for item in items:
            upsert_evidence_item(item)
            upserted += 1
        items_fetched += fetched
        items_upserted += upserted
        status = res.get("status", "ok")
        err = res.get("error")
        if status != "ok":
            any_error = True
        log_sync_run(
            provider=name,
            disease_site=disease_site,
            query_text=query,
            items_fetched=fetched,
            items_upserted=upserted,
            status="completed" if status == "ok" else "error",
            error_message=err,
            started_at=started,
            completed_at=completed,
        )
        provider_results.append({
            "provider": name,
            "status": status,
            "error": err,
            "fetched": fetched,
            "upserted": upserted,
        })

    return {
        "status": "partial" if any_error and items_upserted > 0 else ("error" if any_error and items_upserted == 0 else "ok"),
        "items_fetched": items_fetched,
        "items_upserted": items_upserted,
        "provider_results": provider_results,
        "synced_at": _now(),
    }


def maybe_start_background_freshness_sync() -> bool:
    """Start a non-blocking daemon refresh if auto-sync is enabled and stale."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    if os.getenv("RADONC_EVIDENCE_AUTO_SYNC", "true").strip().lower() in ("0", "false", "no"):
        return False

    try:
        interval_hours = max(1, int(os.getenv("RADONC_EVIDENCE_SYNC_INTERVAL_HOURS", "24")))
    except ValueError:
        interval_hours = 24

    last_sync_iso = get_last_completed_sync_at()
    if last_sync_iso:
        try:
            last_dt = datetime.fromisoformat(last_sync_iso)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - last_dt) < timedelta(hours=interval_hours):
                return False
        except ValueError:
            pass

    def _run_refresh() -> None:
        try:
            seed_curated_landmark_trials()
            for site in _CORE_SITES:
                sync_evidence(disease_site=site, max_per_provider=5)
        except Exception:
            pass

    threading.Thread(target=_run_refresh, daemon=True, name="evidence-grid-freshness-sync").start()
    return True
