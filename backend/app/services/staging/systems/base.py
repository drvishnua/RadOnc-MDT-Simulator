"""Shared base types for per-domain deterministic staging modules."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class SiteStagingResult:
    """Deterministic output from a site-specific staging module."""

    status: Literal["mapped", "unmapped"] = "mapped"
    site_key: str = "unmapped"
    applicable_system: str = ""
    t: str | None = None
    n: str | None = None
    m: str | None = None
    stage_group: str | None = None
    label: str = ""
    rule_citation: str = ""
    prognostic_stage: dict[str, Any] | None = None
    clinical_risk_group: dict[str, Any] | None = None
    findings_used: list[str] = field(default_factory=list)
    missing_prognostic_factors: list[str] = field(default_factory=list)
    correlation_notes: list[str] = field(default_factory=list)
    high_risk_flags: list[str] = field(default_factory=list)
