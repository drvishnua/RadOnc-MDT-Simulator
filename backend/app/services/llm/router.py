"""Multi-provider structured JSON LLM router with PHI gate and local Ollama fallback."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app import config as app_config
from app.services.gpu_telemetry import record_current_telemetry
from app.services.llm.phi_gate import CloudPhiBlockedError, check_cloud_phi_gate
from app.services.llm.settings_store import (
    SUPPORTED_PROVIDERS,
    get_llm_settings,
    resolve_tier_route,
)
from app.services.resource_guard import get_cpu_budget

T = TypeVar("T", bound=BaseModel)

logger = logging.getLogger(__name__)

_KEY_REQUIRED_PROVIDERS = {"gemini", "groq", "openrouter"}


class _PingSchema(BaseModel):
    status: str


def _strip_markdown_fences(raw: str) -> str:
    """Strip leading/trailing markdown code fences in linear time."""
    text = (raw or "").strip()
    if text.startswith("```"):
        newline_idx = text.find("\n")
        if newline_idx != -1:
            text = text[newline_idx + 1 :]
        else:
            text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def _build_schema_prompt(prompt: str, schema_type: type[BaseModel]) -> str:
    schema_json = json.dumps(
        schema_type.model_json_schema(),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (
        f"{prompt}\n\n"
        "Return ONLY a single valid JSON object matching this JSON Schema (no markdown or extra prose):\n"
        f"{schema_json}"
    )


def _validate_provider_inputs(provider: str, base_url: str, api_key: str) -> None:
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported LLM provider: {provider}")
    if provider == "openai_compatible" and not base_url.strip():
        raise ValueError("openai_compatible provider requires a non-empty base_url.")
    if provider in _KEY_REQUIRED_PROVIDERS and not api_key.strip():
        raise ValueError(f"Provider '{provider}' requires an API key.")


def _build_provider_request(
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    prompt: str,
    schema_type: type[BaseModel],
    *,
    system_prompt: str | None,
    temperature: float,
    num_predict: int,
    num_ctx: int | None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    _validate_provider_inputs(provider, base_url, api_key)
    root = base_url.strip().rstrip("/")

    if provider == "ollama":
        url = f"{root}/api/generate"
        headers = {"Content-Type": "application/json"}
        body: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "format": schema_type.model_json_schema(),
            "stream": False,
            "think": False,
            "keep_alive": app_config.RADONC_OLLAMA_KEEP_ALIVE,
            "options": {
                "temperature": temperature,
                "num_predict": num_predict,
                "num_ctx": num_ctx or app_config.OLLAMA_NUM_CTX,
                "num_thread": get_cpu_budget(),
            },
        }
        if system_prompt:
            body["system"] = system_prompt
        return url, headers, body

    if provider == "gemini":
        url = f"{root}/models/{model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key.strip(),
        }
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": _build_schema_prompt(prompt, schema_type)}],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": num_predict,
                "responseMimeType": "application/json",
            },
        }
        if system_prompt:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        return url, headers, body

    # groq, openrouter, openai_compatible
    url = f"{root}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": _build_schema_prompt(prompt, schema_type)})
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": num_predict,
        "response_format": {"type": "json_object"},
    }
    return url, headers, body


def _parse_provider_response(
    provider: str,
    payload: dict[str, Any],
    schema_type: type[T],
) -> T:
    raw_text: Any = None
    if provider == "ollama":
        record_current_telemetry(payload)
        raw_text = payload.get("response")
    elif provider == "gemini":
        candidates = payload.get("candidates") or []
        if isinstance(candidates, list) and candidates:
            parts = (candidates[0].get("content") or {}).get("parts") or []
            if isinstance(parts, list) and parts:
                raw_text = parts[0].get("text")
    else:
        choices = payload.get("choices") or []
        if isinstance(choices, list) and choices:
            raw_text = (choices[0].get("message") or {}).get("content")

    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError(f"Provider '{provider}' returned an empty response.")

    cleaned = _strip_markdown_fences(raw_text)
    return schema_type.model_validate_json(cleaned)


async def _dispatch_async(
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    prompt: str,
    schema_type: type[T],
    *,
    system_prompt: str | None,
    temperature: float,
    num_predict: int,
    num_ctx: int | None,
    timeout_s: float,
) -> T:
    url, headers, body = _build_provider_request(
        provider,
        model,
        base_url,
        api_key,
        prompt,
        schema_type,
        system_prompt=system_prompt,
        temperature=temperature,
        num_predict=num_predict,
        num_ctx=num_ctx,
    )
    from app.services.ollama import is_local_ollama_url

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_s, connect=5.0),
        trust_env=not (provider == "ollama" and is_local_ollama_url(base_url)),
    ) as client:
        response = await client.post(url, headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()
    return _parse_provider_response(provider, payload, schema_type)


def _dispatch_sync(
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    prompt: str,
    schema_type: type[T],
    *,
    system_prompt: str | None,
    temperature: float,
    num_predict: int,
    num_ctx: int | None,
    timeout_s: float,
) -> T:
    url, headers, body = _build_provider_request(
        provider,
        model,
        base_url,
        api_key,
        prompt,
        schema_type,
        system_prompt=system_prompt,
        temperature=temperature,
        num_predict=num_predict,
        num_ctx=num_ctx,
    )
    from app.services.ollama import is_local_ollama_url

    with httpx.Client(
        timeout=httpx.Timeout(timeout_s, connect=5.0),
        trust_env=not (provider == "ollama" and is_local_ollama_url(base_url)),
    ) as client:
        response = client.post(url, headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()
    return _parse_provider_response(provider, payload, schema_type)


async def generate_structured_async(
    tier: str,
    prompt: str,
    schema_type: type[T],
    *,
    system_prompt: str | None = None,
    temperature: float = 0.2,
    num_predict: int = 1800,
    num_ctx: int | None = None,
    timeout_s: float = 180.0,
    phi_scan_text: str | None = None,
) -> tuple[T, dict[str, Any]]:
    """Route an async structured JSON LLM call according to role tier, PHI gate, and fallback policy."""
    route = resolve_tier_route(tier)
    provider = route["provider"]
    model = route["model"]
    base_url = route["base_url"]
    api_key = route.get("api_key", "")
    enforce_gate = bool(route["enforce_cloud_phi_gate"])
    allow_fallback = bool(route["fallback_to_local_ollama"])

    scan_input = phi_scan_text if phi_scan_text is not None else prompt
    gate = check_cloud_phi_gate(provider, scan_input, enforce_gate, allow_fallback)
    if gate.get("reroute_local"):
        local_model = app_config.OLLAMA_MODEL
        local_base = app_config.OLLAMA_BASE_URL
        result = await _dispatch_async(
            "ollama",
            local_model,
            local_base,
            "",
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": "ollama",
            "model": local_model,
            "fell_back_to_local": True,
            "fallback_reason": gate.get("reason", "phi_detected_rerouted_local"),
            "phi_rerouted": True,
            "phi_alerts": gate.get("phi_alerts", []),
        }

    try:
        result = await _dispatch_async(
            provider,
            model,
            base_url,
            api_key,
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": provider,
            "model": model,
            "fell_back_to_local": False,
            "fallback_reason": None,
            "phi_rerouted": False,
            "phi_alerts": [],
        }
    except (httpx.HTTPError, ValueError, ValidationError, json.JSONDecodeError) as exc:
        if provider == "ollama" or not allow_fallback:
            raise
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
        logger.warning(
            "Cloud LLM tier '%s' (provider=%s, model=%s) failed (%s); falling back to local Ollama.",
            tier,
            provider,
            model,
            reason,
        )
        local_model = app_config.OLLAMA_MODEL
        local_base = app_config.OLLAMA_BASE_URL
        result = await _dispatch_async(
            "ollama",
            local_model,
            local_base,
            "",
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": "ollama",
            "model": local_model,
            "fell_back_to_local": True,
            "fallback_reason": reason,
            "phi_rerouted": False,
            "phi_alerts": [],
        }


def generate_structured_sync(
    tier: str,
    prompt: str,
    schema_type: type[T],
    *,
    system_prompt: str | None = None,
    temperature: float = 0.2,
    num_predict: int = 1800,
    num_ctx: int | None = None,
    timeout_s: float = 180.0,
    phi_scan_text: str | None = None,
) -> tuple[T, dict[str, Any]]:
    """Route a synchronous structured JSON LLM call according to role tier, PHI gate, and fallback policy."""
    route = resolve_tier_route(tier)
    provider = route["provider"]
    model = route["model"]
    base_url = route["base_url"]
    api_key = route.get("api_key", "")
    enforce_gate = bool(route["enforce_cloud_phi_gate"])
    allow_fallback = bool(route["fallback_to_local_ollama"])

    scan_input = phi_scan_text if phi_scan_text is not None else prompt
    gate = check_cloud_phi_gate(provider, scan_input, enforce_gate, allow_fallback)
    if gate.get("reroute_local"):
        local_model = app_config.OLLAMA_MODEL
        local_base = app_config.OLLAMA_BASE_URL
        result = _dispatch_sync(
            "ollama",
            local_model,
            local_base,
            "",
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": "ollama",
            "model": local_model,
            "fell_back_to_local": True,
            "fallback_reason": gate.get("reason", "phi_detected_rerouted_local"),
            "phi_rerouted": True,
            "phi_alerts": gate.get("phi_alerts", []),
        }

    try:
        result = _dispatch_sync(
            provider,
            model,
            base_url,
            api_key,
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": provider,
            "model": model,
            "fell_back_to_local": False,
            "fallback_reason": None,
            "phi_rerouted": False,
            "phi_alerts": [],
        }
    except (httpx.HTTPError, ValueError, ValidationError, json.JSONDecodeError) as exc:
        if provider == "ollama" or not allow_fallback:
            raise
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
        logger.warning(
            "Cloud LLM tier '%s' (provider=%s, model=%s) failed (%s); falling back to local Ollama.",
            tier,
            provider,
            model,
            reason,
        )
        local_model = app_config.OLLAMA_MODEL
        local_base = app_config.OLLAMA_BASE_URL
        result = _dispatch_sync(
            "ollama",
            local_model,
            local_base,
            "",
            prompt,
            schema_type,
            system_prompt=system_prompt,
            temperature=temperature,
            num_predict=num_predict,
            num_ctx=num_ctx,
            timeout_s=timeout_s,
        )
        return result, {
            "tier": tier,
            "provider": "ollama",
            "model": local_model,
            "fell_back_to_local": True,
            "fallback_reason": reason,
            "phi_rerouted": False,
            "phi_alerts": [],
        }


async def test_provider_connection(
    provider: str,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Send a lightweight JSON ping to verify provider connectivity and credentials."""
    if provider not in SUPPORTED_PROVIDERS:
        return {
            "ok": False,
            "provider": provider,
            "model": model or "",
            "latency_ms": 0.0,
            "error": f"Unsupported provider: {provider}",
        }

    saved = get_llm_settings(include_secrets=True)["providers"][provider]
    resolved_base = (base_url or "").strip() or saved["base_url"]
    resolved_key = (api_key or "").strip() or saved.get("api_key", "")
    default_models = saved.get("default_models") or []
    resolved_model = (model or "").strip() or (
        default_models[0] if default_models else app_config.OLLAMA_MODEL
    )

    started = time.perf_counter()
    try:
        ping = await _dispatch_async(
            provider,
            resolved_model,
            resolved_base,
            resolved_key,
            'Return {"status": "ok"} as JSON.',
            _PingSchema,
            system_prompt="Return only valid JSON.",
            temperature=0.0,
            num_predict=32,
            num_ctx=2048 if provider == "ollama" else None,
            timeout_s=15.0,
        )
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return {
            "ok": bool(ping.status),
            "provider": provider,
            "model": resolved_model,
            "latency_ms": latency_ms,
            "error": None,
        }
    except (httpx.HTTPError, ValueError, ValidationError, json.JSONDecodeError) as exc:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return {
            "ok": False,
            "provider": provider,
            "model": resolved_model,
            "latency_ms": latency_ms,
            "error": f"{type(exc).__name__}: {str(exc)[:200]}",
        }
