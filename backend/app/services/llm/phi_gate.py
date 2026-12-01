"""Hard Cloud PHI Gate for blocking or rerouting PHI-containing prompts away from cloud LLMs."""

from __future__ import annotations

from typing import Any

from app.services.intake.phi_guard import detect_phi



class CloudPhiBlockedError(RuntimeError):
    def __init__(self, message: str, phi_alerts: list[dict[str, str]] | None = None):
        super().__init__(message)
        self.phi_alerts = list(phi_alerts or [])


def check_cloud_phi_gate(provider: str, text_to_scan: str, enforce_gate: bool, allow_local_fallback: bool) -> dict[str, Any]:
    if provider == "ollama" or not enforce_gate:
        return {"allowed": True, "reroute_local": False, "phi_alerts": []}
    phi_alerts = detect_phi(text_to_scan or "")
    if phi_alerts:
        if allow_local_fallback:
            return {"allowed": False, "reroute_local": True, "phi_alerts": phi_alerts, "reason": "phi_detected_rerouted_local"}
        else:
            raise CloudPhiBlockedError("Cloud LLM dispatch blocked: PHI/PII detected in case text while cloud PHI gate is enabled.", phi_alerts=phi_alerts)
    return {"allowed": True, "reroute_local": False, "phi_alerts": []}
