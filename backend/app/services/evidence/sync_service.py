"""Evidence Grid Sync Orchestrator & Non-Blocking Startup Freshness."""
from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.evidence.api_settings_store import list_evidence_api_settings
from app.services.evidence.providers import ADAPTER_FETCHERS
from app.services.evidence.store import (
    get_last_completed_sync_at,
    initialize_evidence_tables,
    log_sync_run,
    seed_curated_landmark_trials,
    upsert_evidence_item,
)

_PROVIDER_ALIAS = {
    "clinical_trial": "clinicaltrials",
    "europe_pmc": "europepmc",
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
    """Run enabled live research providers from SQLite settings, upsert items, and log sync runs."""
    initialize_evidence_tables()
    configured = list_evidence_api_settings(include_secrets=True)
    enabled_configs = [c for c in configured if c.get("enabled")]

    if providers:
        wanted = {_PROVIDER_ALIAS.get(p, p) for p in providers}
        selected_configs = [
            c
            for c in enabled_configs
            if c["provider_id"] in wanted or c["adapter_type"] in wanted
        ]
    else:
        selected_configs = enabled_configs

    items_fetched = 0
    items_upserted = 0
    provider_results: list[dict[str, Any]] = []
    any_error = False

    for cfg in selected_configs:
        pid = str(cfg["provider_id"])
        adapter_type = str(cfg["adapter_type"])
        fn = ADAPTER_FETCHERS.get(adapter_type)
        if fn is None:
            provider_results.append({
                "provider": pid,
                "status": "error",
                "error": f"Unknown adapter_type: {adapter_type}",
                "fetched": 0,
                "upserted": 0,
            })
            any_error = True
            continue
        started = _now()
        res = fn(
            disease_site=disease_site,
            query=query,
            max_results=max_per_provider,
            base_url=cfg["base_url"],
            api_key=cfg.get("api_key") or None,
            contact_email=cfg.get("contact_email") or None,
            provider_id=pid,
        )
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
            provider=pid,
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
            "provider": pid,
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

    def _worker() -> None:
        try:
            initialize_evidence_tables()
            seed_curated_landmark_trials()
            for site in _CORE_SITES:
                sync_evidence(disease_site=site, max_per_provider=8)
        except Exception:
            pass

    t = threading.Thread(target=_worker, name="evidence-freshness-sync", daemon=True)
    t.start()
    return True
