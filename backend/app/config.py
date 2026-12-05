"""Validated environment-based configuration for RadOnc MDT Simulator."""

from __future__ import annotations

import os
from typing import ClassVar

from pydantic import BaseModel, Field, field_validator


_DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
)


class AppSettings(BaseModel):
    """Fail-fast Pydantic settings loaded from environment variables."""

    _DEFAULT_ORIGINS: ClassVar[tuple[str, ...]] = _DEFAULT_CORS_ORIGINS

    app_name: str = Field(default="RadOnc MDT Simulator", min_length=1, max_length=120)
    app_version: str = Field(default="0.1.0", min_length=1, max_length=40)
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", min_length=1)
    ollama_model: str = Field(default="qwen3.5:4b", min_length=1, max_length=120)
    ollama_num_ctx: int = Field(default=8192, ge=4096, le=16384)
    agent_concurrency: int = Field(default=4, ge=1, le=6)
    cors_origins: list[str] = Field(default_factory=lambda: list(_DEFAULT_CORS_ORIGINS), min_length=1)
    circuit_breaker_threshold: int = Field(default=5, ge=1, le=49)
    data_dir: str | None = Field(default=None)
    legacy_db_path: str | None = Field(default=None)
    library_path: str | None = Field(default=None)
    evidence_auto_sync: bool = Field(default=True)
    evidence_sync_interval_hours: int = Field(default=24, ge=1, le=720)
    resource_cap_ratio: float = Field(default=0.90, ge=0.25, le=0.95)
    min_free_disk_gb: float = Field(default=10.0, ge=1.0, le=500.0)
    enforce_resource_caps: bool = Field(default=True)
    cpu_affinity_enabled: bool = Field(default=True)
    ollama_keep_alive: str = Field(default="5m", min_length=1, max_length=20)

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("OLLAMA_BASE_URL must start with 'http://' or 'https://'.")
        return cleaned

    @field_validator("ollama_model")
    @classmethod
    def validate_ollama_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("OLLAMA_MODEL must not be blank.")
        return cleaned

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip().rstrip("/") for item in values if item.strip()]
        if not cleaned:
            raise ValueError("RADONC_CORS_ORIGINS must include at least one origin.")
        if any(item == "*" for item in cleaned):
            raise ValueError("Wildcard '*' CORS origin is forbidden; specify explicit origins.")
        return cleaned

    @classmethod
    def from_env(cls) -> "AppSettings":
        raw_concurrency = os.getenv("RADONC_AGENT_CONCURRENCY", "4").strip()
        raw_threshold = os.getenv("RADONC_CIRCUIT_BREAKER_THRESHOLD", "5").strip()
        raw_num_ctx = os.getenv("RADONC_OLLAMA_NUM_CTX", "8192").strip()
        clamped_num_ctx = max(4096, min(16384, int(raw_num_ctx)))
        raw_cors = os.getenv("RADONC_CORS_ORIGINS")
        cors_list = (
            [origin.strip() for origin in raw_cors.split(",") if origin.strip()]
            if raw_cors is not None
            else list(cls._DEFAULT_ORIGINS)
        )
        return cls(
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen3.5:4b"),
            ollama_num_ctx=clamped_num_ctx,
            agent_concurrency=int(raw_concurrency),
            cors_origins=cors_list,
            circuit_breaker_threshold=int(raw_threshold),
            data_dir=os.getenv("RADONC_DATA_DIR") or None,
            legacy_db_path=os.getenv("RADONC_LEGACY_DB_PATH") or None,
            library_path=os.getenv("RADONC_LIBRARY_PATH") or None,
            evidence_auto_sync=os.getenv("RADONC_EVIDENCE_AUTO_SYNC", "true").strip().lower() not in ("0", "false", "no"),
            evidence_sync_interval_hours=max(1, int(os.getenv("RADONC_EVIDENCE_SYNC_INTERVAL_HOURS", "24").strip())),
            resource_cap_ratio=max(0.25, min(0.95, float(os.getenv("RADONC_RESOURCE_CAP_RATIO", "0.90").strip()))),
            min_free_disk_gb=max(1.0, float(os.getenv("RADONC_MIN_FREE_DISK_GB", "10.0").strip())),
            enforce_resource_caps=os.getenv("RADONC_ENFORCE_RESOURCE_CAPS", "true").strip().lower() not in ("0", "false", "no"),
            cpu_affinity_enabled=os.getenv("RADONC_CPU_AFFINITY_ENABLED", "true").strip().lower() not in ("0", "false", "no"),
            ollama_keep_alive=os.getenv("RADONC_OLLAMA_KEEP_ALIVE", "5m").strip() or "5m",
        )


settings = AppSettings.from_env()

APP_NAME = settings.app_name
APP_VERSION = settings.app_version
OLLAMA_BASE_URL = settings.ollama_base_url
OLLAMA_MODEL = settings.ollama_model
OLLAMA_NUM_CTX = settings.ollama_num_ctx
# Keep the default at one until the local Ollama parallel benchmark demonstrates
# a reliable throughput improvement on the target GPU.
RADONC_AGENT_CONCURRENCY = settings.agent_concurrency
CORS_ORIGINS = settings.cors_origins
CIRCUIT_BREAKER_THRESHOLD = settings.circuit_breaker_threshold
RADONC_DATA_DIR = settings.data_dir
RADONC_LEGACY_DB_PATH = settings.legacy_db_path
RADONC_LIBRARY_PATH = settings.library_path
RADONC_EVIDENCE_AUTO_SYNC = settings.evidence_auto_sync
RADONC_EVIDENCE_SYNC_INTERVAL_HOURS = settings.evidence_sync_interval_hours
RADONC_RESOURCE_CAP_RATIO = settings.resource_cap_ratio
RADONC_MIN_FREE_DISK_GB = settings.min_free_disk_gb
RADONC_ENFORCE_RESOURCE_CAPS = settings.enforce_resource_caps
RADONC_CPU_AFFINITY_ENABLED = settings.cpu_affinity_enabled
RADONC_OLLAMA_KEEP_ALIVE = settings.ollama_keep_alive
