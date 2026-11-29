"""Regression tests for the 4-Stage Virtual MDT Architecture."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from app.agent_schemas import AgentAssessment, AgentDraft
from app.agents.catalog import PARTICIPATING_AGENT_PROFILES
from app.main import app
from app.round_schemas import FinalReportDraft, RoundContribution
from app.schemas import SyntheticCase
from app.services import mdt_generation, mdt_rounds, ollama, run_store
from app.services.mdt_chair_reconciler import generate_chair_report
from app.services.simulation_controller import SimulationController

client = TestClient(app)


def test_agent_and_round_schemas_sync_four_stage_fields() -> None:
    draft = AgentDraft(
        position="conditional",
        provisional_conclusion="Hypofractionated EBRT is conditional on baseline OAR dosimetry.",
        preferred_educational_option="Offer moderate hypofractionation if cord Dmax constraint holds.",
        perspective_summary="Balances local control and transport burden.",
        confidence=0.8,
        citations=["ASTRO-2024"],
        red_flag=True,
        red_flag_reason="Cord Dmax nears tolerance.",
        stance_status="initial",
    )
    assert draft.spoken_statement == "Offer moderate hypofractionation if cord Dmax constraint holds."
    assert draft.simplified_conclusion.startswith("Hypofractionated EBRT")
    assert draft.red_flag is True

    contrib = RoundContribution(
        agent_id="RO-10",
        round_number=2,
        position="opposes",
        provisional_conclusion="Rejects uncompensated dose escalation above QUANTEC limits.",
        response_to_other_perspectives="I appreciate RO-03's intent, though spinal cord constraints require de-escalation.",
        confidence=0.9,
        red_flag=True,
        risk_flags=["Spinal cord Dmax > 45 Gy exceeded"],
        stance_status="dissent",
    )
    assert contrib.spoken_statement.startswith("I appreciate RO-03")
    assert contrib.red_flag_reason == "Spinal cord Dmax > 45 Gy exceeded"


def test_r1_smart_auditor_baseline_and_r2_r3_digests(monkeypatch) -> None:
    captured: dict[str, dict] = {}

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "response": json.dumps({
                    "position": "conditional",
                    "provisional_conclusion": "Maintain EQD2 <= 66 Gy and monitor OTT <= 42 days.",
                    "preferred_educational_option": "Keep overall treatment time strictly within 6 weeks per LQ modeling.",
                    "perspective_summary": "LQ baseline constraint recorded for Round 2 quantitative audit.",
                    "spoken_statement": "Keep overall treatment time strictly within 6 weeks per LQ modeling.",
                    "simplified_conclusion": "Maintain OTT <= 42 days; full BED calculations follow in Round 2.",
                    "citations": ["Fowler LQ"],
                    "red_flag": False,
                    "red_flag_reason": None,
                    "stance_status": "initial",
                    "assumptions": [],
                    "unknowns": [],
                    "discussion_options": [],
                    "conditional_options": [],
                    "evidence_gaps": [],
                    "uncertainty_notes": [],
                    "disagreement_notes": [],
                    "confidence": 0.75,
                })
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, _path, json=None):
            captured["req"] = json
            return FakeResp()

    monkeypatch.setattr(ollama.httpx, "AsyncClient", FakeClient)
    case = SyntheticCase(
        scenario_title="Stage III NSCLC LQ baseline check",
        case_summary="65-year-old adult with locally advanced lung carcinoma.",
        primary_site="Lung",
        histology="Non-small cell carcinoma",
    )
    ro09 = next(p for p in PARTICIPATING_AGENT_PROFILES if p["agent_id"] == "RO-09")
    result = asyncio.run(ollama.generate_agent_assessment(ro09, case, 1))
    assert "SMART AUDITOR BASELINE (ROUND 1)" in captured["req"]["prompt"]
    assert result.simplified_conclusion.startswith("Maintain OTT")

    digest = mdt_rounds._build_round_digest(
        [
            {
                "agent_id": "RO-10",
                "agent_name": "Contrarian RO Skeptic",
                "status": "completed",
                "result": {
                    "position": "opposes",
                    "provisional_conclusion": "Opposes dose above OAR tolerance.",
                    "simplified_conclusion": "OAR Dmax constraint violated.",
                    "citations": ["QUANTEC"],
                    "red_flag": True,
                    "red_flag_reason": "Brainstem Dmax exceeded.",
                    "stance_status": "dissent",
                },
            }
        ],
        2,
    )
    assert digest[0]["red_flag"] is True
    assert digest[0]["red_flag_reason"] == "Brainstem Dmax exceeded."

    r3_prompts: list[str] = []

    async def fake_gen(prompt: str, schema_cls, _max_tokens: int):
        r3_prompts.append(prompt)
        extra = {"source_opinion_reviews": []} if "source_opinion_reviews" in schema_cls.model_fields else {}
        return schema_cls(
            position="conditional",
            provisional_conclusion="Concurs with safe OAR-bounded RT plan pending PFTs.",
            response_to_other_perspectives="I concur with RO-10 and RO-01 once PFT metrics are verified.",
            spoken_statement="I concur with RO-10 and RO-01 once PFT metrics are verified.",
            simplified_conclusion="Concurs pending baseline PFT confirmation.",
            citations=["QUANTEC"],
            red_flag=False,
            stance_status="concur",
            agreements=["RO-10 OAR constraint respected."],
            substantive_challenges=[],
            position_changes=[],
            remaining_unknowns=[],
            risk_flags=[],
            confidence=0.85,
            **extra,
        )

    monkeypatch.setattr(mdt_generation, "_generate_structured", fake_gen)
    asyncio.run(
        mdt_generation.generate_adversarial_contribution(
            ro09,
            case,
            {"position": "conditional", "provisional_conclusion": "Baseline LQ check."},
            {"position": "conditional", "provisional_conclusion": "LQ check completed."},
            [{"agent_id": "RO-10", "agent_name": "Contrarian RO Skeptic", "result": {"position": "opposes", "provisional_conclusion": "OAR safety check.", "response_to_other_perspectives": "OAR limits apply."}}],
            round_digest=digest,
        )
    )
    assert "CONCISE CONCURRENCE RULE (STAGE 3)" in r3_prompts[0]
    assert "COMPACT ROUND-2 DIGEST" in r3_prompts[0]
    assert "Brainstem Dmax exceeded." in r3_prompts[0]


def test_chair_resolves_open_red_flags_and_prioritize_endpoint(monkeypatch, tmp_path) -> None:
    case = SyntheticCase(
        scenario_title="Red-Flag Chair Resolution Test",
        case_summary="60-year-old adult with locally advanced pelvic tumor.",
        primary_site="Pelvis",
        histology="Adenocarcinoma",
    )
    r1 = [
        {
            "agent_id": "RO-04",
            "agent_name": "Resource-Constrained Radiation Oncologist",
            "status": "completed",
            "assessment": {
                "position": "conditional",
                "provisional_conclusion": "Refer externally if IMRT unavailable.",
                "simplified_conclusion": "Requires IMRT or external referral.",
                "red_flag": True,
                "red_flag_reason": "IMRT unavailable locally per settings.",
                "stance_status": "initial",
            },
        }
    ]
    r2 = [
        {
            "agent_id": "RO-10",
            "agent_name": "Contrarian RO Skeptic",
            "status": "completed",
            "result": {
                "position": "opposes",
                "provisional_conclusion": "Opposes high dose without daily IGRT.",
                "response_to_other_perspectives": "RO-10 objects without IGRT QA.",
                "red_flag": True,
                "red_flag_reason": "Bowel Dmax tolerance hazard.",
                "stance_status": "dissent",
            },
        }
    ]
    r3 = list(r2)

    captured_prompts: list[str] = []

    async def fake_chair_llm(prompt: str, schema_cls, _max_tokens: int):
        captured_prompts.append(prompt)
        return FinalReportDraft(
            report_title="MDT Chair Synthesis",
            consensus_status="insufficient_information",
            chair_conclusion="Educational summary with open resource and organ-at-risk constraints documented.",
            overall_educational_synthesis="Addresses all open resource constraints and OAR governance red flags across active roles.",
            chair_reflection="Audited structural record preserving all dissenting views and red flags.",
            primary_recommendation="Refer to IMRT-capable center or use OAR-safe 3D plan.",
            clinical_rationale="Respects bowel tolerance and local equipment availability.",
            specialty_weighting=[{"team": "Radiation Oncology", "weight_percent": 40, "driver": "Primary local modality"}],
            resolved_red_flags=[{"agent_id": "RO-04", "issue": "IMRT unavailable locally", "resolution": "Triggered external referral option"}],
        )

    report = asyncio.run(
        generate_chair_report("rf-test", case, r1, r2, r3, generate_structured_fn=fake_chair_llm)
    )
    assert "OPEN UNRESOLVED RED FLAGS TO ADDRESS" in captured_prompts[0]
    flag_ids = {f.agent_id for f in report.resolved_red_flags}
    assert {"RO-04", "RO-10"}.issubset(flag_ids)
    assert report.summary_cards is not None
    assert report.primary_recommendation.startswith("Refer to IMRT-capable")

    # Prioritize queue unit & API check
    ctrl = SimulationController()
    pending = ["RO-01", "RO-02", "SG-06"]
    ctrl.prioritize_agent("r1", 1, "SG-06")
    assert ctrl.pop_next_agent("r1", 1, pending) == "SG-06"
    assert ctrl.pop_next_agent("r1", 1, pending) == "RO-01"

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "prio.sqlite3")
    monkeypatch.setattr(run_store, "LEGACY_DB_PATH", None)
    run_store.initialize_database()
    intake = client.post("/api/intakes", json={"case": case.model_dump(mode="json", exclude_none=True)}).json()
    client.post(f"/api/intakes/{intake['session_id']}/accept", json={"confirmed": True})
    patient = client.post(f"/api/intakes/{intake['session_id']}/promote", json={"patient_name": "Prio Patient"}).json()
    run = run_store.create_run_for_case_version(patient["patient_id"], patient["versions"][0]["case_version_id"])
    prio_res = client.post(f"/api/runs/{run['run_id']}/rounds/1/agents/SG-06/prioritize")
    assert prio_res.status_code == 200
    assert prio_res.json()["status"] == "prioritized"
