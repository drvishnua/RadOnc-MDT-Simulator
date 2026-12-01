"""Offline unit tests for multi-provider LLM settings, PHI gate, router, and API endpoints."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.main import app
from app.services import run_store
from app.services.llm.phi_gate import CloudPhiBlockedError
from app.services.llm.router import generate_structured_async, generate_structured_sync
from app.services.llm.settings_store import (
    ROLE_TIERS,
    get_llm_settings,
    initialize_llm_settings_table,
    resolve_tier_route,
    update_llm_settings,
)


class _SampleOut(BaseModel):
    answer: str
    confidence: float


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_llm_router.sqlite3"
    monkeypatch.setattr(run_store, "DB_PATH", db_path)
    initialize_llm_settings_table()
    return db_path


def _make_mock_async_client(handler):
    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            return handler(url, headers or {}, json or {})

    return _FakeAsyncClient


def _make_response(url: str, status_code: int, payload: dict) -> httpx.Response:
    req = httpx.Request("POST", url)
    return httpx.Response(status_code=status_code, json=payload, request=req)


def test_settings_persistence_and_key_masking(tmp_db):
    update_llm_settings(
        {
            "providers": {
                "gemini": {"api_key": "dummy-0000-1234"},  # gitleaks:allow
            }
        }
    )
    public = get_llm_settings(include_secrets=False)
    gemini_pub = public["providers"]["gemini"]
    assert gemini_pub["has_api_key"] is True
    assert gemini_pub["masked_key"] == "••••1234"
    assert "api_key" not in gemini_pub

    # Updating base_url or passing blank api_key preserves saved key
    update_llm_settings(
        {
            "providers": {
                "gemini": {
                    "base_url": "https://generativelanguage.googleapis.com/v1beta",
                    "api_key": "   ",
                }
            }
        }
    )
    public_after = get_llm_settings(include_secrets=False)
    assert public_after["providers"]["gemini"]["has_api_key"] is True
    assert public_after["providers"]["gemini"]["masked_key"] == "••••1234"

    # Explicit clear removes saved key (unless env var is set)
    update_llm_settings({"providers": {"gemini": {"clear_api_key": True}}})
    secrets_after_clear = get_llm_settings(include_secrets=True)
    assert secrets_after_clear["providers"]["gemini"]["api_key"] == ""


def test_role_scoped_tier_resolution(tmp_db):
    update_llm_settings(
        {
            "providers": {
                "gemini": {"api_key": "gem-key-1111"},
                "groq": {"api_key": "groq-key-2222"},
                "openrouter": {"api_key": "or-key-3333"},
                "openai_compatible": {"base_url": "https://custom.llm.local/v1", "api_key": "cust-4444"},
            },
            "tiers": {
                "intake_parser": {"provider": "ollama", "model": "qwen3.5:4b"},
                "staging_extractor": {"provider": "groq", "model": "llama-3.3-70b-versatile"},
                "evidence_manager": {"provider": "openrouter", "model": "google/gemini-2.5-flash"},
                "mdt_panelists": {"provider": "openai_compatible", "model": "local-vllm-70b"},
                "mdt_chair": {"provider": "gemini", "model": "gemini-2.5-pro"},
            },
        }
    )
    assert set(ROLE_TIERS) == {
        "intake_parser",
        "staging_extractor",
        "evidence_manager",
        "mdt_panelists",
        "mdt_chair",
    }
    assert resolve_tier_route("intake_parser")["provider"] == "ollama"
    assert resolve_tier_route("staging_extractor")["provider"] == "groq"
    assert resolve_tier_route("staging_extractor")["model"] == "llama-3.3-70b-versatile"
    assert resolve_tier_route("evidence_manager")["provider"] == "openrouter"
    assert resolve_tier_route("mdt_panelists")["provider"] == "openai_compatible"
    assert resolve_tier_route("mdt_chair")["provider"] == "gemini"
    assert resolve_tier_route("mdt_chair")["model"] == "gemini-2.5-pro"


def test_hard_cloud_phi_gate_reroutes_and_blocks(tmp_db, monkeypatch):
    update_llm_settings(
        {
            "providers": {"gemini": {"api_key": "gem-key-1234"}},
            "tiers": {"mdt_panelists": {"provider": "gemini", "model": "gemini-2.5-flash"}},
            "enforce_cloud_phi_gate": True,
            "fallback_to_local_ollama": True,
        }
    )
    called_hosts: list[str] = []

    def handler(url: str, headers: dict, body: dict) -> httpx.Response:
        host = (urlparse(str(url)).hostname or "").lower()
        called_hosts.append(host)
        if host == "127.0.0.1":
            return _make_response(
                url,
                200,
                {"response": json.dumps({"answer": "local safe", "confidence": 0.9})},
            )
        raise AssertionError(f"Unexpected cloud call to {host}")

    monkeypatch.setattr(httpx, "AsyncClient", _make_mock_async_client(handler))

    phi_case = "Patient Name: John Doe, MRN: 998877, Aadhaar 2345 6789 0123, phone +91 9876543210."
    result, meta = asyncio.run(
        generate_structured_async("mdt_panelists", phi_case, _SampleOut)
    )
    assert result.answer == "local safe"
    assert called_hosts == ["127.0.0.1"]
    assert meta["phi_rerouted"] is True
    assert meta["fell_back_to_local"] is True
    assert meta["provider"] == "ollama"
    assert len(meta["phi_alerts"]) >= 2

    # When fallback_to_local_ollama=False, CloudPhiBlockedError must be raised
    update_llm_settings({"fallback_to_local_ollama": False})
    with pytest.raises(CloudPhiBlockedError) as exc_info:
        asyncio.run(generate_structured_async("mdt_panelists", phi_case, _SampleOut))
    assert len(exc_info.value.phi_alerts) >= 2


def test_cloud_provider_adapters_structured_json(tmp_db, monkeypatch):
    update_llm_settings(
        {
            "providers": {
                "gemini": {"api_key": "dummy-0000-1111"},  # gitleaks:allow
                "groq": {"api_key": "dummy-0000-5678"},  # gitleaks:allow
                "openrouter": {"api_key": "dummy-0000-3333"},  # gitleaks:allow
                "openai_compatible": {"base_url": "https://custom.llm.local/v1", "api_key": "dummy-0000-4444"},  # gitleaks:allow
            },
            "enforce_cloud_phi_gate": True,
            "fallback_to_local_ollama": False,
        }
    )

    def handler(url: str, headers: dict, body: dict) -> httpx.Response:
        host = (urlparse(str(url)).hostname or "").lower()
        if host == "generativelanguage.googleapis.com":
            assert headers.get("x-goog-api-key") == "dummy-0000-1111"  # gitleaks:allow
            return _make_response(
                url,
                200,
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": '```json\n{"answer": "gemini ok", "confidence": 0.95}\n```'}
                                ]
                            }
                        }
                    ]
                },
            )
        if host == "api.groq.com":
            assert headers.get("Authorization") == "Bearer dummy-0000-5678"  # gitleaks:allow
            return _make_response(
                url,
                200,
                {"choices": [{"message": {"content": '{"answer": "groq ok", "confidence": 0.9}'}}]},
            )
        if host == "openrouter.ai":
            assert headers.get("Authorization") == "Bearer dummy-0000-3333"  # gitleaks:allow
            return _make_response(
                url,
                200,
                {"choices": [{"message": {"content": '{"answer": "openrouter ok", "confidence": 0.88}'}}]},
            )
        if host == "custom.llm.local":
            assert headers.get("Authorization") == "Bearer dummy-0000-4444"  # gitleaks:allow
            return _make_response(
                url,
                200,
                {"choices": [{"message": {"content": '{"answer": "custom ok", "confidence": 0.85}'}}]},
            )
        raise AssertionError(f"Unexpected host: {host}")

    monkeypatch.setattr(httpx, "AsyncClient", _make_mock_async_client(handler))

    for provider, model, expected in [
        ("gemini", "gemini-2.5-flash", "gemini ok"),
        ("groq", "llama-3.3-70b-versatile", "groq ok"),
        ("openrouter", "google/gemini-2.5-flash", "openrouter ok"),
        ("openai_compatible", "custom-70b", "custom ok"),
    ]:
        update_llm_settings({"tiers": {"mdt_chair": {"provider": provider, "model": model}}})
        res, meta = asyncio.run(
            generate_structured_async(
                "mdt_chair",
                "62-year-old adult with Stage III HPV+ oropharyngeal SCC.",
                _SampleOut,
            )
        )
        assert res.answer == expected
        assert meta["fell_back_to_local"] is False
        assert meta["provider"] == provider


def test_cloud_http_429_and_timeout_fallback_to_ollama(tmp_db, monkeypatch):
    update_llm_settings(
        {
            "providers": {"groq": {"api_key": "dummy-0000-5678"}},  # gitleaks:allow
            "tiers": {"mdt_panelists": {"provider": "groq", "model": "llama-3.3-70b-versatile"}},
            "fallback_to_local_ollama": True,
        }
    )

    mode = {"error": "429"}

    def handler(url: str, headers: dict, body: dict) -> httpx.Response:
        host = (urlparse(str(url)).hostname or "").lower()
        if host == "api.groq.com":
            if mode["error"] == "429":
                return _make_response(url, 429, {"error": "rate_limited"})
            raise httpx.ReadTimeout("timed out", request=httpx.Request("POST", url))
        if host == "127.0.0.1":
            return _make_response(
                url,
                200,
                {"response": json.dumps({"answer": "ollama fallback", "confidence": 0.77})},
            )
        raise AssertionError(f"Unexpected host: {host}")

    monkeypatch.setattr(httpx, "AsyncClient", _make_mock_async_client(handler))

    res1, meta1 = asyncio.run(
        generate_structured_async("mdt_panelists", "De-identified case.", _SampleOut)
    )
    assert res1.answer == "ollama fallback"
    assert meta1["fell_back_to_local"] is True
    assert meta1["provider"] == "ollama"
    assert "HTTPStatusError" in (meta1["fallback_reason"] or "")

    mode["error"] = "timeout"
    res2, meta2 = asyncio.run(
        generate_structured_async("mdt_panelists", "De-identified case.", _SampleOut)
    )
    assert res2.answer == "ollama fallback"
    assert meta2["fell_back_to_local"] is True
    assert "ReadTimeout" in (meta2["fallback_reason"] or "")


def test_llm_api_endpoints(tmp_db, monkeypatch):
    def handler(url: str, headers: dict, body: dict) -> httpx.Response:
        host = (urlparse(str(url)).hostname or "").lower()
        if host == "api.groq.com":
            return _make_response(
                url,
                200,
                {"choices": [{"message": {"content": '{"status": "ok"}'}}]},
            )
        raise AssertionError(f"Unexpected host: {host}")

    monkeypatch.setattr(httpx, "AsyncClient", _make_mock_async_client(handler))

    with TestClient(app) as client:
        prov_res = client.get("/api/llm/providers")
        assert prov_res.status_code == 200
        ids = [p["id"] for p in prov_res.json()["providers"]]
        assert ids == ["ollama", "gemini", "groq", "openrouter", "openai_compatible"]

        put_res = client.put(
            "/api/llm/settings",
            json={
                "providers": {"groq": {"api_key": "dummy-0000-9876"}},  # gitleaks:allow
                "tiers": {"mdt_chair": {"provider": "groq", "model": "llama-3.3-70b-versatile"}},
            },
        )
        assert put_res.status_code == 200
        assert "dummy-0000-9876" not in put_res.text  # gitleaks:allow
        assert put_res.json()["providers"]["groq"]["masked_key"] == "••••9876"
        assert put_res.json()["tiers"]["mdt_chair"]["provider"] == "groq"

        get_res = client.get("/api/llm/settings")
        assert get_res.status_code == 200
        assert "dummy-0000-9876" not in get_res.text  # gitleaks:allow
        assert get_res.json()["providers"]["groq"]["has_api_key"] is True

        test_res = client.post("/api/llm/test-provider", json={"provider": "groq"})
        assert test_res.status_code == 200
        body = test_res.json()
        assert body["ok"] is True
        assert body["provider"] == "groq"
