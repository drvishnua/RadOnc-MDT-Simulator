"""SQLite-backed multi-provider LLM settings and role-scoped routing store."""

from __future__ import annotations

import ipaddress
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app import config as app_config
from app.services import run_store

ROLE_TIERS: tuple[str, ...] = (
    "intake_parser",
    "staging_extractor",
    "evidence_manager",
    "mdt_panelists",
    "mdt_chair",
)


def _dedupe_models(models: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in models:
        cleaned = str(item or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def _build_provider_catalog() -> dict[str, dict[str, Any]]:
    ollama_model = app_config.OLLAMA_MODEL
    ollama_base = app_config.OLLAMA_BASE_URL
    return {
        "ollama": {
            "id": "ollama",
            "label": "Ollama (Local)",
            "kind": "local",
            "default_base_url": ollama_base,
            "requires_key": False,
            "env_var": None,
            "default_models": _dedupe_models(
                [ollama_model, "qwen3.5:4b", "qwen2.5-coder:7b", "llama3.1:8b"]
            ),
        },
        "gemini": {
            "id": "gemini",
            "label": "Google Gemini (AI Studio)",
            "kind": "cloud",
            "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
            "requires_key": True,
            "env_var": "GEMINI_API_KEY",
            "default_models": [
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
                "gemini-2.5-pro",
            ],
        },
        "groq": {
            "id": "groq",
            "label": "Groq Cloud",
            "kind": "cloud",
            "default_base_url": "https://api.groq.com/openai/v1",
            "requires_key": True,
            "env_var": "GROQ_API_KEY",
            "default_models": [
                "llama-3.3-70b-versatile",
                "llama-3.1-8b-instant",
                "qwen/qwen3-32b",
            ],
        },
        "openrouter": {
            "id": "openrouter",
            "label": "OpenRouter",
            "kind": "cloud",
            "default_base_url": "https://openrouter.ai/api/v1",
            "requires_key": True,
            "env_var": "OPENROUTER_API_KEY",
            "default_models": [
                "google/gemini-2.5-flash",
                "meta-llama/llama-3.3-70b-instruct:free",
                "deepseek/deepseek-r1:free",
            ],
        },
        "openai_compatible": {
            "id": "openai_compatible",
            "label": "OpenAI-Compatible Custom",
            "kind": "cloud",
            "default_base_url": "",
            "requires_key": False,
            "env_var": "OPENAI_COMPATIBLE_API_KEY",
            "default_models": [],
        },
    }


SUPPORTED_PROVIDERS: tuple[str, ...] = (
    "ollama",
    "gemini",
    "groq",
    "openrouter",
    "openai_compatible",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect():
    db_path = Path(run_store.DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=30000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_llm_settings_table() -> None:
    """Create the singleton llm_settings table if it does not exist."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                settings_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def validate_provider_base_url(raw_url: str) -> str:
    """Validate provider base_url against unsafe schemes and cloud metadata SSRF targets."""
    cleaned = str(raw_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower()
    if scheme not in {"http", "https"} or not host:
        raise ValueError("Provider base_url must use http:// or https:// with a valid hostname.")
    if host in {"metadata.google.internal", "metadata.goog"}:
        raise ValueError(f"Blocked unsafe metadata hostname in base_url: {host}")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local or ip_obj.is_unspecified:
            raise ValueError(f"Blocked unsafe link-local/unspecified IP in base_url: {host}")
    except ValueError as exc:
        if "Blocked unsafe" in str(exc):
            raise
    return cleaned


def _mask_api_key(key: str | None) -> str | None:
    cleaned = str(key or "").strip()
    if not cleaned:
        return None
    if len(cleaned) >= 4:
        return f"••••{cleaned[-4:]}"
    return "••••"


def _default_raw_settings() -> dict[str, Any]:
    catalog = _build_provider_catalog()
    return {
        "providers": {
            pid: {
                "base_url": meta["default_base_url"],
                "api_key": "",
            }
            for pid, meta in catalog.items()
        },
        "tiers": {
            tier: {"provider": "ollama", "model": app_config.OLLAMA_MODEL}
            for tier in ROLE_TIERS
        },
        "enforce_cloud_phi_gate": True,
        "fallback_to_local_ollama": True,
    }


def _load_raw_settings() -> tuple[dict[str, Any], str | None]:
    initialize_llm_settings_table()
    defaults = _default_raw_settings()
    with _connect() as conn:
        row = conn.execute(
            "SELECT settings_json, updated_at FROM llm_settings WHERE id = 1"
        ).fetchone()
    if row is None:
        return defaults, None
    try:
        stored = json.loads(row["settings_json"])
    except (TypeError, json.JSONDecodeError):
        return defaults, row["updated_at"]
    if not isinstance(stored, dict):
        return defaults, row["updated_at"]

    merged = _default_raw_settings()
    stored_providers = stored.get("providers") or {}
    if isinstance(stored_providers, dict):
        for pid in SUPPORTED_PROVIDERS:
            entry = stored_providers.get(pid)
            if isinstance(entry, dict):
                if "base_url" in entry and isinstance(entry["base_url"], str):
                    merged["providers"][pid]["base_url"] = entry["base_url"].strip()
                if "api_key" in entry and isinstance(entry["api_key"], str):
                    merged["providers"][pid]["api_key"] = entry["api_key"].strip()

    stored_tiers = stored.get("tiers") or {}
    if isinstance(stored_tiers, dict):
        for tier in ROLE_TIERS:
            entry = stored_tiers.get(tier)
            if isinstance(entry, dict):
                provider = str(entry.get("provider") or "").strip()
                model = str(entry.get("model") or "").strip()
                if provider in SUPPORTED_PROVIDERS:
                    merged["tiers"][tier]["provider"] = provider
                if model:
                    merged["tiers"][tier]["model"] = model

    if isinstance(stored.get("enforce_cloud_phi_gate"), bool):
        merged["enforce_cloud_phi_gate"] = stored["enforce_cloud_phi_gate"]
    if isinstance(stored.get("fallback_to_local_ollama"), bool):
        merged["fallback_to_local_ollama"] = stored["fallback_to_local_ollama"]
    return merged, row["updated_at"]


def get_provider_catalog() -> list[dict[str, Any]]:
    """Return metadata for all supported LLM providers."""
    catalog = _build_provider_catalog()
    return [catalog[pid] for pid in SUPPORTED_PROVIDERS]


def get_llm_settings(include_secrets: bool = False) -> dict[str, Any]:
    """Return persisted LLM settings, masking API keys unless include_secrets=True."""
    raw, updated_at = _load_raw_settings()
    catalog = _build_provider_catalog()
    providers_out: dict[str, dict[str, Any]] = {}

    for pid in SUPPORTED_PROVIDERS:
        meta = catalog[pid]
        saved = raw["providers"][pid]
        stored_key = str(saved.get("api_key") or "").strip()
        env_var = meta.get("env_var")
        env_key = str(os.getenv(env_var) or "").strip() if env_var else ""
        effective_key = stored_key or env_key
        base_url = str(saved.get("base_url") or "").strip() or meta["default_base_url"]

        entry: dict[str, Any] = {
            "base_url": base_url,
            "has_api_key": bool(effective_key),
            "masked_key": _mask_api_key(effective_key),
            "using_env_key": bool(not stored_key and env_key),
            "default_models": list(meta["default_models"]),
        }
        if include_secrets:
            entry["api_key"] = effective_key
        providers_out[pid] = entry

    return {
        "providers": providers_out,
        "tiers": raw["tiers"],
        "enforce_cloud_phi_gate": bool(raw["enforce_cloud_phi_gate"]),
        "fallback_to_local_ollama": bool(raw["fallback_to_local_ollama"]),
        "updated_at": updated_at,
    }


def update_llm_settings(patch: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist partial updates to LLM provider and tier settings."""
    if not isinstance(patch, dict):
        raise ValueError("Settings update payload must be an object.")

    raw, _ = _load_raw_settings()

    patch_providers = patch.get("providers")
    if patch_providers is not None:
        if not isinstance(patch_providers, dict):
            raise ValueError("'providers' must be an object.")
        for pid, p_patch in patch_providers.items():
            if pid not in SUPPORTED_PROVIDERS:
                raise ValueError(f"Unsupported LLM provider: {pid}")
            if not isinstance(p_patch, dict):
                raise ValueError(f"Provider settings for '{pid}' must be an object.")
            if p_patch.get("clear_api_key") is True:
                raw["providers"][pid]["api_key"] = ""
            elif "api_key" in p_patch and p_patch["api_key"] is not None:
                candidate_key = str(p_patch["api_key"]).strip()
                if candidate_key:
                    raw["providers"][pid]["api_key"] = candidate_key
            if "base_url" in p_patch and p_patch["base_url"] is not None:
                raw["providers"][pid]["base_url"] = validate_provider_base_url(str(p_patch["base_url"]))

    patch_tiers = patch.get("tiers")
    if patch_tiers is not None:
        if not isinstance(patch_tiers, dict):
            raise ValueError("'tiers' must be an object.")
        for tier_name, t_patch in patch_tiers.items():
            if tier_name not in ROLE_TIERS:
                raise ValueError(f"Unsupported role tier: {tier_name}")
            if not isinstance(t_patch, dict):
                raise ValueError(f"Tier config for '{tier_name}' must be an object.")
            if "provider" in t_patch and t_patch["provider"] is not None:
                provider = str(t_patch["provider"]).strip()
                if provider not in SUPPORTED_PROVIDERS:
                    raise ValueError(f"Unsupported LLM provider for tier '{tier_name}': {provider}")
                raw["tiers"][tier_name]["provider"] = provider
            if "model" in t_patch and t_patch["model"] is not None:
                model = str(t_patch["model"]).strip()
                if not model:
                    raise ValueError(f"Model for tier '{tier_name}' cannot be blank.")
                raw["tiers"][tier_name]["model"] = model

    if "enforce_cloud_phi_gate" in patch and patch["enforce_cloud_phi_gate"] is not None:
        raw["enforce_cloud_phi_gate"] = bool(patch["enforce_cloud_phi_gate"])
    if "fallback_to_local_ollama" in patch and patch["fallback_to_local_ollama"] is not None:
        raw["fallback_to_local_ollama"] = bool(patch["fallback_to_local_ollama"])

    now = _now()
    initialize_llm_settings_table()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO llm_settings (id, settings_json, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                settings_json = excluded.settings_json,
                updated_at = excluded.updated_at
            """,
            (json.dumps(raw, ensure_ascii=False), now),
        )
    return get_llm_settings(include_secrets=False)


def resolve_tier_route(tier_name: str) -> dict[str, Any]:
    """Resolve the active provider, model, base_url, api_key, and safety flags for a tier."""
    if tier_name not in ROLE_TIERS:
        raise ValueError(f"Unsupported role tier: {tier_name}")
    full = get_llm_settings(include_secrets=True)
    tier_cfg = full["tiers"][tier_name]
    provider = tier_cfg["provider"]
    model = tier_cfg["model"]
    provider_cfg = full["providers"][provider]
    return {
        "tier": tier_name,
        "provider": provider,
        "model": model,
        "base_url": provider_cfg["base_url"],
        "api_key": provider_cfg.get("api_key", ""),
        "enforce_cloud_phi_gate": bool(full["enforce_cloud_phi_gate"]),
        "fallback_to_local_ollama": bool(full["fallback_to_local_ollama"]),
    }
