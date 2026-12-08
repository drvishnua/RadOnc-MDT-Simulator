"""Deterministic tests for configurable Evidence Grid API settings, SSRF validation, connection tests, and sync."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import run_store
from app.services.evidence import providers as evidence_providers
from app.services.evidence.sync_service import sync_evidence


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "evidence_api_settings_test.db"
    monkeypatch.setattr(run_store, "DB_PATH", db_path)
    return db_path


def test_get_evidence_apis_seeds_four_builtin_defaults_and_masks_keys(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NCBI_API_KEY", "super-secret-ncbi-token-9876")
    client = TestClient(app)
    resp = client.get("/api/evidence/apis")
    assert resp.status_code == 200
    data = resp.json()
    providers = data["providers"]
    ids = [p["provider_id"] for p in providers]
    assert ids == ["pubmed", "clinicaltrials", "europepmc", "crossref"]
    assert all(p["enabled"] is True for p in providers)

    pubmed = providers[0]
    assert pubmed["has_api_key"] is True
    assert pubmed["using_env_key"] is True
    assert "super-secret-ncbi-token-9876" not in pubmed["api_key_masked"]
    assert "api_key" not in pubmed


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "http://169.254.169.254/latest/meta-data",
    ],
)
def test_put_evidence_apis_rejects_ssrf_urls(
    isolated_db: Path,
    bad_url: str,
) -> None:
    client = TestClient(app)
    resp = client.put(
        "/api/evidence/apis",
        json={
            "providers": [
                {
                    "provider_id": "pubmed",
                    "display_name": "PubMed (NCBI E-Utilities)",
                    "adapter_type": "pubmed",
                    "base_url": bad_url,
                    "enabled": True,
                }
            ]
        },
    )
    assert resp.status_code in (400, 422)


def test_put_evidence_apis_persists_custom_openalex_and_masks_secret(
    isolated_db: Path,
) -> None:
    client = TestClient(app)
    resp = client.put(
        "/api/evidence/apis",
        json={
            "providers": [
                {
                    "provider_id": "pubmed",
                    "display_name": "PubMed (NCBI E-Utilities)",
                    "adapter_type": "pubmed",
                    "base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
                    "enabled": True,
                    "api_key": "000000000000",
                },
                {
                    "provider_id": "openalex_custom",
                    "display_name": "OpenAlex Custom",
                    "adapter_type": "openalex",
                    "base_url": "https://api.openalex.org",
                    "enabled": True,
                    "contact_email": "mdt@example.org",
                },
            ]
        },
    )
    assert resp.status_code == 200
    providers = {p["provider_id"]: p for p in resp.json()["providers"]}
    assert "openalex_custom" in providers
    assert providers["openalex_custom"]["contact_email"] == "mdt@example.org"
    assert providers["pubmed"]["has_api_key"] is True
    assert "000000000000" not in providers["pubmed"]["api_key_masked"]
    assert "api_key" not in providers["pubmed"]


def test_post_evidence_apis_test_latency_and_error_sanitization(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"esearchresult": {"idlist": ["12345678"]}}

    mock_client_instance = MagicMock()
    mock_client_instance.get.return_value = mock_resp
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = False

    monkeypatch.setattr(evidence_providers.httpx, "Client", lambda *a, **kw: mock_client_cm)

    client = TestClient(app)
    ok_resp = client.post(
        "/api/evidence/apis/test",
        json={"provider_id": "pubmed"},
    )
    assert ok_resp.status_code == 200
    results = ok_resp.json()["results"]
    assert len(results) == 1
    assert results[0]["ok"] is True
    assert results[0]["status_code"] == 200
    assert results[0]["sample_count"] == 1
    assert results[0]["latency_ms"] >= 0

    secret = "secret-token-xyz-999"
    sanitized = evidence_providers._sanitize_error(
        RuntimeError(f"Connection failed with api_key={secret}"),
        secret,
    )
    assert secret not in sanitized
    assert "[REDACTED]" in sanitized

    def _raise_with_secret(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"Connection failed with api_key={secret}")

    mock_client_instance.get.side_effect = _raise_with_secret
    err_resp = client.post(
        "/api/evidence/apis/test",
        json={"provider_id": "pubmed"},
    )
    assert err_resp.status_code == 200
    err_result = err_resp.json()["results"][0]
    assert err_result["ok"] is False
    assert secret not in err_result["message"]
    assert "RuntimeError" in err_result["message"]


def test_sync_evidence_skips_disabled_and_uses_custom_base_url(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(app)
    custom_base = "https://custom-pubmed-mirror.example.org/entrez/eutils"
    put_resp = client.put(
        "/api/evidence/apis",
        json={
            "providers": [
                {
                    "provider_id": "pubmed",
                    "display_name": "PubMed Mirror",
                    "adapter_type": "pubmed",
                    "base_url": custom_base,
                    "enabled": True,
                },
                {
                    "provider_id": "clinicaltrials",
                    "display_name": "ClinicalTrials.gov API v2",
                    "adapter_type": "clinicaltrials",
                    "base_url": "https://clinicaltrials.gov/api/v2",
                    "enabled": False,
                },
                {
                    "provider_id": "europepmc",
                    "display_name": "Europe PMC",
                    "adapter_type": "europepmc",
                    "base_url": "https://www.ebi.ac.uk/europepmc/webservices/rest",
                    "enabled": False,
                },
                {
                    "provider_id": "crossref",
                    "display_name": "Crossref",
                    "adapter_type": "crossref",
                    "base_url": "https://api.crossref.org",
                    "enabled": False,
                },
            ]
        },
    )
    assert put_resp.status_code == 200

    called_urls: list[str] = []

    def _fake_get(url: str, params: dict[str, Any] | None = None) -> MagicMock:
        called_urls.append(url)
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        if url.endswith("/esearch.fcgi"):
            resp.json.return_value = {"esearchresult": {"idlist": ["99999999"]}}
        else:
            resp.json.return_value = {
                "result": {
                    "99999999": {
                        "title": "Custom Mirror Study",
                        "fulljournalname": "Int J Radiat Oncol Biol Phys",
                        "pubdate": "2025 Jan",
                        "articleids": [{"idtype": "doi", "value": "10.1016/j.ijrobp.2025.001"}],
                    }
                }
            }
        return resp

    mock_client_instance = MagicMock()
    mock_client_instance.get.side_effect = _fake_get
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = False

    monkeypatch.setattr(evidence_providers.httpx, "Client", lambda *a, **kw: mock_client_cm)

    summary = sync_evidence(disease_site="head_and_neck", query="IMRT", max_per_provider=1)
    assert [r["provider"] for r in summary["provider_results"]] == ["pubmed"]
    assert summary["items_upserted"] == 1
    assert any(u.startswith(custom_base) for u in called_urls)
    assert all("eutils.ncbi.nlm.nih.gov" not in u for u in called_urls)


def test_europepmc_probe_and_sync_retry_on_read_timeout(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    seen_timeouts: list[float] = []
    seen_params: list[dict[str, Any]] = []
    calls = {"count": 0}

    def _fake_get(url: str, params: dict[str, Any] | None = None) -> MagicMock:
        calls["count"] += 1
        seen_params.append(dict(params or {}))
        if calls["count"] == 1:
            raise httpx.ReadTimeout("simulated EBI read timeout")
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "resultList": {
                "result": [
                    {
                        "pmid": "38881111",
                        "title": "Europe PMC Recovered Study",
                        "journalTitle": "Radiother Oncol",
                        "pubYear": "2025",
                    }
                ]
            }
        }
        return resp

    mock_client_instance = MagicMock()
    mock_client_instance.get.side_effect = _fake_get
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = False

    def _client_factory(*args: Any, **kwargs: Any) -> MagicMock:
        seen_timeouts.append(float(kwargs.get("timeout", 0.0)))
        return mock_client_cm

    monkeypatch.setattr(evidence_providers.httpx, "Client", _client_factory)

    client = TestClient(app)
    resp = client.post("/api/evidence/apis/test", json={"provider_id": "europepmc"})
    assert resp.status_code == 200
    res = resp.json()["results"][0]
    assert res["ok"] is True
    assert res["sample_count"] == 1
    assert calls["count"] == 2
    assert seen_timeouts[0] == 12.0
    assert seen_params[0]["resultType"] == "idlist"
    assert seen_params[0]["pageSize"] == 1
    assert seen_params[0]["format"] == "json"

    calls["count"] = 0
    sync_out = evidence_providers.fetch_europe_pmc(disease_site="head_and_neck", max_results=1)
    assert sync_out["status"] == "ok"
    assert len(sync_out["items"]) == 1
    assert sync_out["items"][0]["evidence_id"] == "PMID-38881111"
    assert calls["count"] == 2
    assert seen_timeouts[-1] == 12.0


def test_openfda_dailymed_civic_test_and_sync_normalization(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.evidence.store import search_evidence

    client = TestClient(app)
    put_resp = client.put(
        "/api/evidence/apis",
        json={
            "providers": [
                {"provider_id": "pubmed", "display_name": "PubMed (NCBI E-Utilities)", "adapter_type": "pubmed", "base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils", "enabled": False},
                {"provider_id": "clinicaltrials", "display_name": "ClinicalTrials.gov API v2", "adapter_type": "clinicaltrials", "base_url": "https://clinicaltrials.gov/api/v2", "enabled": False},
                {"provider_id": "europepmc", "display_name": "Europe PMC", "adapter_type": "europepmc", "base_url": "https://www.ebi.ac.uk/europepmc/webservices/rest", "enabled": False},
                {"provider_id": "crossref", "display_name": "Crossref", "adapter_type": "crossref", "base_url": "https://api.crossref.org", "enabled": False},
                {"provider_id": "openfda_test", "display_name": "openFDA Drug Labels & Safety", "adapter_type": "openfda", "base_url": "https://api.fda.gov", "enabled": True, "api_key": "000000000000"},
                {"provider_id": "dailymed_test", "display_name": "DailyMed (NIH Drug SPLs)", "adapter_type": "dailymed", "base_url": "https://dailymed.nlm.nih.gov/dailymed/services/v2", "enabled": True},
                {"provider_id": "civic_test", "display_name": "CIViC Oncology Biomarkers", "adapter_type": "civic", "base_url": "https://civicdb.org/api/graphql", "enabled": True},
            ]
        },
    )
    assert put_resp.status_code == 200
    saved = {p["provider_id"]: p for p in put_resp.json()["providers"]}
    assert saved["openfda_test"]["supports_api_key"] is True
    assert saved["openfda_test"]["has_api_key"] is True
    assert "000000000000" not in saved["openfda_test"]["api_key_masked"]

    def _fake_get(url: str, params: dict[str, Any] | None = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        if "/drug/label.json" in url:
            resp.json.return_value = {
                "results": [
                    {
                        "set_id": "fda-set-001",
                        "openfda": {"brand_name": ["KEYTRUDA"], "generic_name": ["pembrolizumab"]},
                        "indications_and_usage": ["Indicated for recurrent or metastatic HNSCC."],
                    }
                ]
            }
        elif "/spls.json" in url:
            resp.json.return_value = {
                "data": [
                    {
                        "setid": "dm-set-002",
                        "title": "CISPLATIN INJECTION",
                        "published_date": "2024-06-01",
                        "spl_version": 12,
                    }
                ]
            }
        return resp

    def _fake_post(url: str, json: dict[str, Any] | None = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        q = (json or {}).get("query") or ""
        if "__typename" in q:
            resp.json.return_value = {"data": {"__typename": "Query"}}
        else:
            resp.json.return_value = {
                "data": {
                    "evidenceItems": {
                        "nodes": [
                            {
                                "id": "42",
                                "name": "EID42",
                                "description": "EGFR sensitizing mutation predicts response.",
                                "evidenceLevel": "A",
                                "evidenceType": "PREDICTIVE",
                                "disease": {"name": "Lung Non-small Cell Carcinoma"},
                                "therapies": [{"name": "Osimertinib"}],
                                "source": {"citation": "NEJM 2020", "sourceUrl": "https://civicdb.org/links/evidence/42"},
                            }
                        ]
                    }
                }
            }
        return resp

    mock_client_instance = MagicMock()
    mock_client_instance.get.side_effect = _fake_get
    mock_client_instance.post.side_effect = _fake_post
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = False
    monkeypatch.setattr(evidence_providers.httpx, "Client", lambda *a, **kw: mock_client_cm)

    test_all = client.post("/api/evidence/apis/test", json={})
    assert test_all.status_code == 200
    by_id = {r["provider_id"]: r for r in test_all.json()["results"]}
    assert set(by_id.keys()) == {"openfda_test", "dailymed_test", "civic_test"}
    assert all(r["ok"] and r["sample_count"] == 1 for r in by_id.values())

    sync_res = sync_evidence(disease_site="head_and_neck", query="cisplatin", max_per_provider=1)
    assert sync_res["items_upserted"] == 3
    grid = search_evidence(limit=20)
    ids = {item["evidence_id"]: item for item in grid["items"]}
    assert ids["OPENFDA-fda-set-001"]["source_type"] == "openfda"
    assert ids["DAILYMED-dm-set-002"]["source_type"] == "dailymed"
    assert ids["CIVIC-42"]["source_type"] == "civic"
    assert ids["CIVIC-42"]["disease_site"] == "lung"


def test_openfda_probe_uses_indications_carcinoma_and_handles_404(
    isolated_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_params: list[dict[str, Any]] = []

    def _fake_get(url: str, params: dict[str, Any] | None = None) -> MagicMock:
        seen_params.append(dict(params or {}))
        resp = MagicMock()
        if len(seen_params) == 1:
            resp.status_code = 200
            resp.json.return_value = {"results": [{"set_id": "s1"}]}
        else:
            resp.status_code = 404
            resp.json.return_value = {"error": {"code": "NOT_FOUND", "message": "No matches found!"}}
        return resp

    mock_client_instance = MagicMock()
    mock_client_instance.get.side_effect = _fake_get
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = False
    monkeypatch.setattr(evidence_providers.httpx, "Client", lambda *a, **kw: mock_client_cm)

    client = TestClient(app)
    dummy_key = "000000000000"
    client.put(
        "/api/evidence/apis",
        json={
            "providers": [
                {
                    "provider_id": "openfda_probe",
                    "display_name": "openFDA Probe",
                    "adapter_type": "openfda",
                    "base_url": "https://api.fda.gov",
                    "enabled": True,
                    "api_key": dummy_key,
                }
            ]
        },
    )
    probe_resp = client.post(
        "/api/evidence/apis/test",
        json={"provider_id": "openfda_probe"},
    )
    assert probe_resp.status_code == 200
    assert probe_resp.json()["results"][0]["ok"] is True
    assert seen_params[0]["search"] == "indications_and_usage:carcinoma"
    assert seen_params[0]["limit"] == 1
    assert seen_params[0]["api_key"] == dummy_key

    sync_res = evidence_providers.fetch_openfda_labels(
        base_url="https://api.fda.gov",
        query="nonexistentdrugxyz",
    )
    assert sync_res["status"] == "ok"
    assert sync_res["items"] == []
    assert "indications_and_usage:(carcinoma+OR+lymphoma+OR+sarcoma+OR+leukemia+OR+melanoma)" in seen_params[1]["search"]


def test_ensure_ollama_running_windows_no_window_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    from app.services import ollama as ollama_svc

    captured: dict[str, Any] = {}

    def _fake_popen(cmd: list[str], **kwargs: Any) -> MagicMock:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return MagicMock()

    monkeypatch.setattr(ollama_svc.sys, "platform", "win32")
    monkeypatch.setattr(ollama_svc, "resolve_tier_route", lambda _tier: {"base_url": "http://127.0.0.1:11434"})
    monkeypatch.setattr(ollama_svc, "_find_ollama_binary", lambda: "ollama")
    monkeypatch.setattr(ollama_svc.subprocess, "Popen", _fake_popen)

    res = ollama_svc.ensure_ollama_running(skip_initial_probe=True)
    assert res["started"] is True
    flags = captured["kwargs"]["creationflags"]
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    create_new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    detached_process = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    assert flags & create_no_window
    assert flags & create_new_group
    assert not (flags & detached_process)
    if getattr(subprocess, "STARTUPINFO", None) is not None:
        si = captured["kwargs"]["startupinfo"]
        assert si.dwFlags & getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
        assert si.wShowWindow == getattr(subprocess, "SW_HIDE", 0)
