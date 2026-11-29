import asyncio
import hashlib
from collections import Counter
import json

from fastapi.testclient import TestClient

from app.agent_schemas import AgentAssessment
from app.agents.catalog import AGENT_PROFILES, PARTICIPATING_AGENT_PROFILES
from app.main import app
from app.services import batch_runner, run_store
from app.services.ollama import AgentGenerationError
from app.schemas import SyntheticCase

client = TestClient(app)


def _fake_assessment(profile, case, round_number):
    return AgentAssessment(
        agent_id=profile["agent_id"],
        round_number=round_number,
        position="conditional",
        provisional_conclusion="A provisional educational conclusion is conditional because important case details remain unknown.",
        preferred_educational_option="No option can be preferred until the outstanding details are clarified.",
        perspective_summary=f"Independent educational assessment from {profile['name']} for a synthetic case.",
        confidence=0.5,
        evidence_gaps=["No evidence retrieval source is connected in this test."],
    )


def _case_payload():
    return {
        "scenario_title": "Synthetic HN batch test",
        "case_summary": "Fictional head-and-neck case used only for automated batch-run testing.",
        "age_years": 59,
        "primary_site": "Oropharynx",
        "histology": "Squamous cell carcinoma",
    }


def _start_accepted_case_run(case_payload, patient_name="Synthetic Batch Test"):
    intake_response = client.post("/api/intakes", json={"case": case_payload})
    assert intake_response.status_code == 200
    session_id = intake_response.json()["session_id"]

    accepted_response = client.post(
        f"/api/intakes/{session_id}/accept",
        json={"confirmed": True},
    )
    assert accepted_response.status_code == 200

    promoted_response = client.post(
        f"/api/intakes/{session_id}/promote",
        json={"patient_name": patient_name},
    )
    assert promoted_response.status_code == 200
    patient = promoted_response.json()
    case_version_id = patient["versions"][0]["case_version_id"]

    run_response = client.post(
        f"/api/patients/{patient['patient_id']}/runs",
        json={"case_version_id": case_version_id},
    )
    assert run_response.status_code == 200
    return run_response.json()


def test_batch_run_executes_all_45_agents_independently(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "batch.sqlite3")
    calls = []

    async def fake_generate(profile, case, round_number, max_tokens=1100):
        calls.append((profile["agent_id"], case.model_dump_json(), round_number, max_tokens))
        return _fake_assessment(profile, case, round_number)

    monkeypatch.setattr(batch_runner, "generate_agent_assessment", fake_generate)
    run = _start_accepted_case_run(_case_payload())

    run_id = run["run_id"]
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "completed"
    assert run["total_agents"] == len(PARTICIPATING_AGENT_PROFILES)
    assert run["completed_count"] == len(PARTICIPATING_AGENT_PROFILES)
    assert run["failed_count"] == 0
    assert run["progress_percent"] == 100.0
    assert len(calls) == len(PARTICIPATING_AGENT_PROFILES)
    assert len({call[0] for call in calls}) == len(PARTICIPATING_AGENT_PROFILES)
    assert len({call[1] for call in calls}) == 1
    assert {call[2] for call in calls} == {1}
    assert {call[3] for call in calls} == {1100}

    case_response = client.get(f"/api/runs/{run_id}/case")
    assert case_response.status_code == 200
    case_snapshot = case_response.json()
    assert json.loads(case_snapshot["case_snapshot_json"])["scenario_title"] == "Synthetic HN batch test"
    assert hashlib.sha256(case_snapshot["case_snapshot_json"].encode("utf-8")).hexdigest() == case_snapshot["case_snapshot_sha256"]
    assert case_snapshot["case"]["primary_site"] == "Oropharynx"

    results_response = client.get(f"/api/runs/{run_id}/results")
    assert results_response.status_code == 200
    results = results_response.json()["results"]
    assert len(results) == len(PARTICIPATING_AGENT_PROFILES)
    assert all(item["status"] == "completed" for item in results)
    assert all(item["assessment"]["not_a_treatment_instruction"] is True for item in results)
    assert all(item["assessment"]["provisional_conclusion"] for item in results)


def test_batch_continues_after_failure_and_resume_runs_only_failed_agent(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "resume.sqlite3")
    calls = Counter()
    fail_first_ro01 = {"enabled": True}

    async def fake_generate(profile, case, round_number, max_tokens=1100):
        calls[profile["agent_id"]] += 1
        if profile["agent_id"] == "RO-01" and fail_first_ro01["enabled"]:
            fail_first_ro01["enabled"] = False
            raise RuntimeError("intentional test failure")
        return _fake_assessment(profile, case, round_number)

    monkeypatch.setattr(batch_runner, "generate_agent_assessment", fake_generate)
    run = _start_accepted_case_run(_case_payload(), "Synthetic Batch Resume Test")

    run_id = run["run_id"]
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "completed_with_errors"
    assert run["completed_count"] == len(PARTICIPATING_AGENT_PROFILES) - 1
    assert run["failed_count"] == 1
    assert calls["RO-01"] == 1
    assert all(calls[p["agent_id"]] == 1 for p in PARTICIPATING_AGENT_PROFILES if p["agent_id"] != "RO-01")

    resume_response = client.post(f"/api/runs/{run_id}/resume")
    assert resume_response.status_code == 200
    resumed = client.get(f"/api/runs/{run_id}").json()
    assert resumed["status"] == "completed"
    assert resumed["completed_count"] == len(PARTICIPATING_AGENT_PROFILES)
    assert resumed["failed_count"] == 0
    assert calls["RO-01"] == 2
    assert all(calls[p["agent_id"]] == 1 for p in PARTICIPATING_AGENT_PROFILES if p["agent_id"] != "RO-01")




def test_internal_batch_worker_rejects_unlinked_run_before_inference(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "unlinked_batch_worker.sqlite3")
    run = run_store.create_run(SyntheticCase.model_validate(_case_payload()))

    async def unexpected_generation(*args, **kwargs):
        raise AssertionError("Unlinked runs must be rejected before model inference.")

    monkeypatch.setattr(batch_runner, "generate_agent_assessment", unexpected_generation)
    try:
        asyncio.run(batch_runner.run_independent_assessments(run["run_id"]))
    except ValueError as exc:
        assert "no accepted intake provenance" in str(exc)
    else:
        raise AssertionError("Unlinked run must be rejected before batch inference.")

def test_batch_status_for_unknown_run_returns_404(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "missing.sqlite3")
    response = client.get("/api/runs/not-a-real-run")
    assert response.status_code == 404


def test_schema_retry_increases_output_budget(monkeypatch) -> None:
    budgets = []

    async def fake_generate(profile, case, round_number, max_tokens):
        budgets.append(max_tokens)
        if len(budgets) == 1:
            raise AgentGenerationError("intentional truncated JSON test")
        return _fake_assessment(profile, case, round_number)

    monkeypatch.setattr(batch_runner, "generate_agent_assessment", fake_generate)
    case = SyntheticCase(
        scenario_title="Synthetic retry test",
        case_summary="Fictional case used only to test adaptive structured-output retries.",
    )
    result = asyncio.run(
        batch_runner._generate_with_schema_retry(AGENT_PROFILES[0], case)
    )
    assert result.agent_id == AGENT_PROFILES[0]["agent_id"]
    assert budgets == [1100, 1500]
