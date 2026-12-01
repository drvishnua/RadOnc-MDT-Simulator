"""Unit & API tests for Clinical Evidence Grid (PR #31 Phase 1, 100% offline mocked)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.services import run_store
from app.services.evidence import providers as ev_providers
from app.services.evidence import store as ev_store
from app.services.evidence import sync_service as ev_sync
from app.services.evidence.citation_gate import verify_citations_against_grid


def _use_tmp_db(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "evidence_grid_test.db"
    monkeypatch.setattr(run_store, "DB_PATH", db_path)


def test_seed_36_trials_and_canonicalize_13_sites(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    seeded = ev_store.seed_curated_landmark_trials()
    assert seeded >= 110
    # Idempotent second call
    assert ev_store.seed_curated_landmark_trials() == seeded
    stats = ev_store.get_evidence_stats()
    assert stats["total_items"] == 110
    assert stats["curated_seed_count"] == 110
    assert ev_store.find_evidence_by_identifier("LAURA") is not None
    assert ev_store.find_evidence_by_identifier("ADRIATIC") is not None
    assert ev_store.find_evidence_by_identifier("PACE-B") is not None

    site_map = {
        "Bladder": "bladder",
        "Breast": "breast",
        "breast": "breast",
        "CNS": "cns",
        "GI": "gi_colorectal",
        "colorectal": "gi_colorectal",
        "GYN": "gynecologic",
        "gynecologic": "gynecologic",
        "Head & Neck": "head_and_neck",
        "head_and_neck": "head_and_neck",
        "Lung": "lung",
        "Prostate": "prostate",
    }
    for raw, canonical in site_map.items():
        assert ev_store.canonicalize_disease_site(raw) == canonical

    item = ev_store.get_evidence_item("RTOG-9111")
    assert item is not None
    assert item["disease_site"] == "head_and_neck"


def test_multi_provider_dedup_and_mocked_sync(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    ev_store.seed_curated_landmark_trials()

    class _FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._payload

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, params=None):
            from urllib.parse import urlparse

            parsed = urlparse(str(url))
            host = (parsed.hostname or "").lower()
            path = parsed.path.lower()
            if host == "eutils.ncbi.nlm.nih.gov" and path.endswith("/esearch.fcgi"):
                return _FakeResp({"esearchresult": {"idlist": ["38123456"]}})
            if host == "eutils.ncbi.nlm.nih.gov" and path.endswith("/esummary.fcgi"):
                return _FakeResp({
                    "result": {
                        "38123456": {
                            "title": "NRG-HN005 De-intensification Phase II/III Trial.",
                            "source": "J Clin Oncol",
                            "pubdate": "2024 Oct 01",
                            "articleids": [{"idtype": "doi", "value": "10.1200/JCO.24.00001"}],
                        }
                    }
                })
            if host == "clinicaltrials.gov":
                return _FakeResp({
                    "studies": [{
                        "protocolSection": {
                            "identificationModule": {"nctId": "NCT03952585", "officialTitle": "NRG-HN005 De-intensified RT"},
                            "statusModule": {"overallStatus": "COMPLETED", "startDateStruct": {"date": "2019-06"}},
                            "designModule": {"phases": ["PHASE2", "PHASE3"]},
                            "conditionsModule": {"conditions": ["Oropharyngeal Cancer"]},
                            "armsInterventionsModule": {"interventions": [{"name": "Cisplatin"}]},
                            "outcomesModule": {"primaryOutcomes": [{"measure": "PFS"}]},
                        }
                    }]
                })
            if host == "www.ebi.ac.uk" and "/europepmc/" in path:
                return _FakeResp({
                    "resultList": {
                        "result": [{
                            "pmid": "38123456",
                            "doi": "10.1200/JCO.24.00001",
                            "title": "NRG-HN005 De-intensification Phase II/III Trial",
                            "journalTitle": "J Clin Oncol",
                            "pubYear": "2024",
                            "abstractText": "p16-positive oropharyngeal carcinoma de-escalation results.",
                        }]
                    }
                })
            if host == "api.crossref.org":
                return _FakeResp({
                    "message": {
                        "items": [{
                            "DOI": "10.1200/JCO.24.00001",
                            "title": ["NRG-HN005 De-intensification Phase II/III Trial"],
                            "container-title": ["Journal of Clinical Oncology"],
                            "published": {"date-parts": [[2024]]},
                            "URL": "https://doi.org/10.1200/JCO.24.00001",
                        }]
                    }
                })
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(ev_providers.httpx, "Client", _FakeClient)
    sync_res = ev_sync.sync_evidence(disease_site="head_and_neck", max_per_provider=5)
    assert sync_res["status"] == "ok"
    assert sync_res["items_fetched"] == 4
    # PubMed + Europe PMC + Crossref share PMID 38123456 / DOI 10.1200/JCO.24.00001 -> deduplicated to 1 row + 1 NCT row = 112 total
    assert ev_store.get_evidence_stats()["total_items"] == 112
    assert ev_store.find_evidence_by_identifier("38123456") is not None
    assert ev_store.find_evidence_by_identifier("NCT03952585") is not None


def test_providers_handle_offline_timeouts_gracefully(monkeypatch) -> None:
    class _TimeoutClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, params=None):
            raise httpx.ReadTimeout("Simulated offline timeout")

    monkeypatch.setattr(ev_providers.httpx, "Client", _TimeoutClient)
    for fn in (
        ev_providers.fetch_pubmed_trials,
        ev_providers.fetch_clinicaltrials_v2,
        ev_providers.fetch_europe_pmc,
        ev_providers.fetch_crossref_works,
    ):
        res = fn("breast")
        assert res["status"] == "error"
        assert res["items"] == []
        assert "timeout" in (res["error"] or "").lower()


def test_citation_gate_catches_fabricated_and_verifies_real(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    ev_store.seed_curated_landmark_trials()
    ev_store.upsert_evidence_item({
        "evidence_id": "PMID-31234567",
        "source_type": "pubmed",
        "pmid": "31234567",
        "nct_id": "NCT01234567",
        "doi": "10.1016/j.ijrobp.2024.01.001",
        "title": "Real Synced Trial",
        "disease_site": "breast",
    })

    text = (
        "Based on [source_id: RTOG-9111], PMID: 31234567, NCT01234567, and 10.1016/j.ijrobp.2024.01.001. "
        "Fabricated claims: [source_id: FAKE-TRIAL-2099], PMID: 99999999, NCT99999999."
    )
    gate = verify_citations_against_grid(text)
    assert gate["total_detected"] == 7
    assert len(gate["verified_citations"]) == 4
    assert len(gate["unverified_citations"]) == 3
    assert "UNVERIFIED_SOURCE_ID:FAKE-TRIAL-2099" in gate["hallucination_flags"]
    assert "UNVERIFIED_PMID:99999999" in gate["hallucination_flags"]
    assert "UNVERIFIED_NCT_ID:NCT99999999" in gate["hallucination_flags"]


def test_evidence_fastapi_endpoints_and_startup_guard(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    client = TestClient(app)

    r_stats = client.get("/api/evidence/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["total_items"] == 110

    r_list = client.get("/api/evidence", params={"disease_site": "head_and_neck"})
    assert r_list.status_code == 200
    assert r_list.json()["total"] >= 1

    r_one = client.get("/api/evidence/RTOG-9111")
    assert r_one.status_code == 200
    assert r_one.json()["evidence_id"] == "RTOG-9111"

    r_verify = client.post(
        "/api/evidence/verify-citations",
        json={"text": "[source_id: RTOG-9111] and [source_id: FAKE-TRIAL-2099]"},
    )
    assert r_verify.status_code == 200
    assert len(r_verify.json()["verified_citations"]) == 1
    assert len(r_verify.json()["unverified_citations"]) == 1

    monkeypatch.setattr(
        ev_sync,
        "sync_evidence",
        lambda **kw: {
            "status": "ok",
            "items_fetched": 2,
            "items_upserted": 2,
            "provider_results": [{"provider": "pubmed", "status": "ok", "fetched": 2, "upserted": 2}],
            "synced_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    r_sync = client.post("/api/evidence/sync", json={"disease_site": "breast", "max_per_provider": 5})
    assert r_sync.status_code == 200
    assert r_sync.json()["items_upserted"] == 2

    # Startup guard under pytest & 24h freshness interval
    assert ev_sync.maybe_start_background_freshness_sync() is False
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("RADONC_EVIDENCE_AUTO_SYNC", "true")
    recent = datetime.now(timezone.utc) - timedelta(hours=2)
    monkeypatch.setattr(ev_sync, "get_last_completed_sync_at", lambda: recent.isoformat())
    assert ev_sync.maybe_start_background_freshness_sync() is False
