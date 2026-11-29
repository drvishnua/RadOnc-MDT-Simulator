"""Regression tests for forensic audit fixes (run_c6c7106a)."""

from __future__ import annotations

import asyncio
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.catalog import PP_AGENTS
from app.config import AppSettings, OLLAMA_NUM_CTX
from app.round_schemas import ChairSummaryCards, FinalReportDraft, ResolvedRedFlag, RoundContributionDraft
from app.schemas import SyntheticCase
from app.services.case_integrity import audit_unverified_case_claims
from app.services.chair_report_quality import ensure_chair_report_completeness
from app.services.mdt_chair_reconciler import reconcile_chair_report_draft
from app.services.mdt_llm_client import _context_window_for_schema, _generate_structured
from app.services.output_guards import ensure_r2_peer_engagement


def _breast_case() -> SyntheticCase:
    return SyntheticCase(
        scenario_title="Audit Breast Case",
        age_years=52,
        sex_at_birth="female",
        primary_site="Breast",
        anatomical_subsite="Left upper outer quadrant",
        histology="Invasive ductal carcinoma, ER-positive (90%), PR-positive (70%), HER2-negative (IHC 1+)",
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage IIB",
        performance_status="ECOG 0",
        case_summary=(
            "52-year-old female with left breast invasive ductal carcinoma, ER-positive, PR-positive, "
            "HER2-negative (IHC 1+), cT2 cN1 cM0 (Stage IIB), ECOG 0."
        ),
        known_unknowns=["Oncotype DX recurrence score pending"],
    )


def test_ollama_num_ctx_config_clamping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADONC_OLLAMA_NUM_CTX", raising=False)
    assert AppSettings.from_env().ollama_num_ctx == 8192

    monkeypatch.setenv("RADONC_OLLAMA_NUM_CTX", "2048")
    assert AppSettings.from_env().ollama_num_ctx == 4096

    monkeypatch.setenv("RADONC_OLLAMA_NUM_CTX", "32768")
    assert AppSettings.from_env().ollama_num_ctx == 16384


def test_context_window_for_schema_never_drops_below_ollama_num_ctx() -> None:
    assert _context_window_for_schema(RoundContributionDraft) >= OLLAMA_NUM_CTX
    assert _context_window_for_schema(FinalReportDraft) >= OLLAMA_NUM_CTX


def test_generate_structured_propagates_num_ctx_and_warns_near_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    captured_bodies: list[dict] = []
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "response": json.dumps({
            "position": "conditional",
            "provisional_conclusion": "Proceed pending Oncotype DX.",
            "response_to_other_perspectives": "Aligned with peers pending Oncotype DX.",
            "confidence": 0.75,
            "spoken_statement": "Proceed pending Oncotype DX.",
            "simplified_conclusion": "Proceed pending Oncotype DX.",
            "citations": [],
            "red_flag": False,
            "red_flag_reason": None,
            "stance_status": "refined",
        }),
        "prompt_eval_count": OLLAMA_NUM_CTX - 10,
        "eval_count": 50,
    }

    async def fake_post(url: str, json: dict | None = None):  # noqa: A002
        captured_bodies.append(json or {})
        return mock_response

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    mock_client.post = fake_post

    with patch("app.services.mdt_llm_client.httpx.AsyncClient", return_value=mock_client):
        with caplog.at_level(logging.WARNING, logger="app.services.mdt_llm_client"):
            asyncio.run(_generate_structured("Test prompt", RoundContributionDraft, 800))

    assert captured_bodies[0]["options"]["num_ctx"] >= OLLAMA_NUM_CTX
    assert any("context truncation may occur" in rec.message for rec in caplog.records)


def test_stage4_chair_preserves_sg07_synthesis_red_flags_and_r3_dissent() -> None:
    case = _breast_case()
    r1 = [
        {"agent_id": "RO-01", "agent_name": "Guideline Purist", "status": "completed", "assessment": {"position": "supports", "provisional_conclusion": "Recommend adjuvant WBI + RNI."}},
        {"agent_id": "MO-01", "agent_name": "Medical Oncologist", "status": "completed", "assessment": {"position": "conditional", "provisional_conclusion": "Systemic therapy pending Oncotype DX."}},
        {"agent_id": "SO-01", "agent_name": "Surgical Oncologist", "status": "completed", "assessment": {"position": "conditional", "provisional_conclusion": "Breast-conserving surgery with SLNB."}},
    ]
    r2 = [
        {"agent_id": "RO-01", "agent_name": "Guideline Purist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "WBI + RNI pending surgical pathology.", "red_flag": True, "red_flag_reason": "Verify Oncotype DX and nodal pathology."}},
        {"agent_id": "MO-01", "agent_name": "Medical Oncologist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "Endocrine therapy +/- chemo pending Oncotype DX."}},
        {"agent_id": "SO-01", "agent_name": "Surgical Oncologist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "BCS + SLNB with axillary assessment."}},
    ]
    r3 = [
        {"agent_id": "RO-01", "agent_name": "Guideline Purist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "Adjuvant WBI + RNI with DIBH.", "simplified_conclusion": "Adjuvant WBI + RNI with DIBH.", "citations": ["NCCN-BREAST-2025"]}},
        {"agent_id": "MO-01", "agent_name": "Medical Oncologist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "Aromatase inhibitor +/- chemo per RxPONDER.", "simplified_conclusion": "Aromatase inhibitor +/- chemo per RxPONDER.", "citations": ["RxPONDER"]}},
        {"agent_id": "SO-01", "agent_name": "Surgical Oncologist", "status": "completed", "result": {"position": "conditional", "provisional_conclusion": "BCS with SLNB and margin confirmation.", "simplified_conclusion": "BCS with SLNB and margin confirmation.", "citations": ["ACOSOG-Z0011"]}},
    ]
    draft = FinalReportDraft(
        report_title="Breast MDT Case",
        consensus_status="qualified_consensus",
        chair_conclusion="Multidisciplinary breast-conserving surgery followed by risk-adapted systemic therapy and adjuvant radiotherapy.",
        overall_educational_synthesis="All 3 modalities aligned conditionally on genomic assay.",
        chair_reflection="Educational simulation synthesis.",
        primary_recommendation="Multidisciplinary breast-conserving surgery followed by risk-adapted systemic therapy and adjuvant radiotherapy.",
        clinical_rationale="ER+/PR+/HER2- cT2 cN1 M0 breast cancer.<br>Requires multidisciplinary sequencing.",
        clinical_rationale_synthesis="ER+/PR+/HER2- cT2 cN1 M0 breast cancer.<br/>Requires multidisciplinary sequencing.",
        resolved_red_flags=[
            ResolvedRedFlag(
                agent_id="RO-01",
                issue="Verify Oncotype DX and nodal pathology.",
                resolution="Scheduled multidisciplinary pathology & genomic assay review prior to systemic/RT lock.",
            )
        ],
        summary_cards=ChairSummaryCards(
            radiation_plan="Adjuvant WBI with RNI and DIBH heart sparing.<br>Dose 40.05 Gy/15 fx.",
            systemic_therapy="Endocrine therapy with AI +/- chemotherapy based on Oncotype DX.",
            surgical_plan="Breast-conserving surgery with SLNB and margin assessment.",
            consensus_percent=100,
        ),
    )

    reconciled = reconcile_chair_report_draft("run-1", case, r1, r2, r3, draft)
    final = ensure_chair_report_completeness(reconciled, case, r1, r2, r3)

    assert final.consensus_status == "qualified_consensus"
    assert "No treatment recommendation can be made" not in final.chair_conclusion
    assert "Evidence retrieval and citation verification are not connected." not in final.evidence_limitations
    assert len(final.resolved_red_flags) == 1
    assert "Scheduled multidisciplinary pathology" in final.resolved_red_flags[0].resolution
    assert "<br" not in final.clinical_rationale.lower()
    assert "\n" in final.clinical_rationale
    assert "<br" not in final.summary_cards.radiation_plan.lower()
    # RO-01 converged from supports (R1) to conditional (R3), so it must NOT be listed in dissenting_views
    assert not any("RO-01" in v for v in final.dissenting_views)
    # Distinct specialty summary cards
    assert final.summary_cards.radiation_plan != final.summary_cards.systemic_therapy
    assert final.summary_cards.systemic_therapy != final.summary_cards.surgical_plan


def test_output_guards_no_empty_option_clause() -> None:
    payload = {
        "position": "conditional",
        "agreements": [],
        "substantive_challenges": [],
    }
    peers_with_simplified = [
        {"role": "MO-01", "position": "supports", "preferred_educational_option": "", "simplified_conclusion": "Start endocrine therapy."}
    ]
    out1 = ensure_r2_peer_engagement(dict(payload), peers_with_simplified)
    assert "option ''" not in " ".join(out1["substantive_challenges"])
    assert "Start endocrine therapy." in " ".join(out1["substantive_challenges"])

    peers_all_empty = [
        {"role": "MO-01", "position": "supports", "preferred_educational_option": "", "provisional_conclusion": ""}
    ]
    out2 = ensure_r2_peer_engagement(dict(payload), peers_all_empty)
    assert "option ''" not in " ".join(out2["substantive_challenges"])


def test_case_integrity_biomarker_variants_citations_and_age_check() -> None:
    case = _breast_case()
    # ER/PR positive and PR positive should match ER-positive, PR-positive without flagging
    ok_payload = {
        "spoken_statement": "This ER/PR positive, HER2-negative tumor (PR positive) warrants endocrine therapy discussion.",
        "citations": ["ACOSOG-Z0011 (clinically node-negative eligibility)"],
    }
    assert audit_unverified_case_claims(case, ok_payload) == []

    # Quoting ACOSOG Z0011 clinically negative nodes in narrative should not trigger node-negative patient flag
    trial_payload = {
        "spoken_statement": "Per ACOSOG Z0011, axillary dissection omission applies to patients with clinically negative nodes, unlike this cN1 case.",
    }
    assert audit_unverified_case_claims(case, trial_payload) == []

    # Real age mismatch (54 vs 52) MUST still be caught
    age_mismatch_payload = {
        "spoken_statement": "For this 54-year-old female patient, proceed with breast-conserving therapy.",
    }
    flags = audit_unverified_case_claims(case, age_mismatch_payload)
    assert any("age" in f.lower() or "54" in f for f in flags)


def test_pp04_prompt_has_no_site_specific_procedure_examples() -> None:
    pp04_prompt = PP_AGENTS["PP-04"]["prompt"].lower()
    assert "feeding tubes" not in pp04_prompt
    assert "stomas" not in pp04_prompt
    assert "do not invent or attribute unstated patient preferences" in pp04_prompt


def test_summary_cards_reject_generic_concurrence_and_high_jaccard_overlap() -> None:
    case = SyntheticCase(
        scenario_title="Cervix IIIC1",
        age_years=48,
        sex_at_birth="female",
        primary_site="Uterine Cervix",
        histology="Squamous cell carcinoma",
        clinical_t_stage="cT2b",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="IIIC1",
        case_summary="48-year-old female with cervix SCC cT2b N1 M0 (Stage IIIC1).",
    )
    r1 = [
        {"agent_id": "RO-06", "agent_name": "Brachytherapy", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Pelvic IMRT/VMAT 45-50.4 Gy followed by MRI-guided HDR brachytherapy boost."}},
        {"agent_id": "MO-01", "agent_name": "Medical Oncology", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Concurrent weekly cisplatin 40 mg/m2 during pelvic RT."}},
        {"agent_id": "SO-01", "agent_name": "Surgical Oncology", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Non-surgical definitive chemoradiation; surgery reserved only for salvage."}},
    ]
    r2 = [{"agent_id": r["agent_id"], "agent_name": r["agent_name"], "status": "completed", "result": {"position": "conditional", "simplified_conclusion": r["assessment"]["simplified_conclusion"]}} for r in r1]
    r3 = [
        {"agent_id": "RO-01", "agent_name": "RO", "status": "completed", "result": {"position": "conditional", "simplified_conclusion": "I concur with the MDT consensus for definitive chemoradiation."}},
        {"agent_id": "RO-06", "agent_name": "Brachytherapy", "status": "completed", "result": {"position": "conditional", "simplified_conclusion": "Pelvic IMRT/VMAT 45-50.4 Gy plus MRI-guided HDR brachytherapy HR-CTV D90 >= 85 Gy."}},
        {"agent_id": "MO-01", "agent_name": "Medical Oncology", "status": "completed", "result": {"position": "conditional", "simplified_conclusion": "Concurrent weekly cisplatin 40 mg/m2 with renal monitoring."}},
        {"agent_id": "SO-01", "agent_name": "Surgical Oncology", "status": "completed", "result": {"position": "conditional", "simplified_conclusion": "No upfront hysterectomy; surgical role limited to salvage if persistent disease."}},
    ]
    draft = FinalReportDraft(
        report_title="Cervix IIIC1",
        consensus_status="qualified_consensus",
        chair_conclusion="Definitive CCRT with MRI-guided brachytherapy.",
        overall_educational_synthesis="Definitive concurrent chemoradiation with weekly cisplatin and MRI-guided HDR brachytherapy.",
        chair_reflection="Educational simulation synthesis only; clinical review required.",
        primary_recommendation="Definitive CCRT with weekly cisplatin and MRI-guided HDR brachytherapy.",
        clinical_rationale="Standard of care for FIGO IIIC1.",
        summary_cards=ChairSummaryCards(
            radiation_plan="I concur with the MDT consensus for definitive concurrent chemoradiation as the standard of care for this Stage IIIC1 cervical cancer patient.",
            systemic_therapy="I concur with the MDT consensus that definitive concurrent chemoradiation is the standard of care for this Stage IIIC1 cervical cancer patient.",
            surgical_plan="I concur with the MDT consensus for definitive concurrent chemoradiation as the standard of care for this Stage IIIC1 cervical cancer case.",
            consensus_percent=92,
        ),
    )
    report = reconcile_chair_report_draft("run-cervix", case, r1, r2, r3, draft)
    assert "brachytherapy" in report.summary_cards.radiation_plan.lower()
    assert "cisplatin" in report.summary_cards.systemic_therapy.lower()
    assert "salvage" in report.summary_cards.surgical_plan.lower() or "hysterectomy" in report.summary_cards.surgical_plan.lower()
    assert report.summary_cards.radiation_plan != report.summary_cards.systemic_therapy
    assert report.summary_cards.systemic_therapy != report.summary_cards.surgical_plan


def test_summary_cards_jaccard_near_duplicates_fall_back_to_distinct_modalities() -> None:
    from app.round_schemas import ChairSummaryCards, FinalReportDraft
    from app.services.mdt_chair_reconciler import reconcile_chair_report_draft

    case = SyntheticCase(
        scenario_title="Cervix IIIC1",
        primary_site="Uterine Cervix",
        histology="Squamous cell carcinoma",
        clinical_t_stage="cT2b",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="IIIC1",
        case_summary="48-year-old female with cervix SCC cT2b N1 M0 (Stage IIIC1).",
    )
    r1 = [
        {"agent_id": "RO-01", "agent_name": "RO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Pelvic IMRT 45 Gy plus MRI-guided HDR brachytherapy boost."}},
        {"agent_id": "MO-01", "agent_name": "MO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Concurrent weekly cisplatin 40 mg/m2."}},
        {"agent_id": "SO-01", "agent_name": "SO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Non-surgical management; salvage hysterectomy only if residual disease."}},
    ]
    r2 = [{"agent_id": r["agent_id"], "agent_name": r["agent_name"], "status": "completed", "result": {"position": "supports", "simplified_conclusion": r["assessment"]["simplified_conclusion"]}} for r in r1]
    r3 = [{"agent_id": r["agent_id"], "agent_name": r["agent_name"], "status": "completed", "result": {"position": "supports", "simplified_conclusion": r["assessment"]["simplified_conclusion"]}} for r in r1]
    near_dup = "Definitive concurrent chemoradiation with pelvic IMRT and weekly cisplatin for Stage IIIC1."
    draft = FinalReportDraft(
        report_title="Cervix IIIC1",
        consensus_status="consensus",
        chair_conclusion="Definitive CCRT with MRI-guided brachytherapy.",
        overall_educational_synthesis="Definitive concurrent chemoradiation with weekly cisplatin and MRI-guided HDR brachytherapy.",
        chair_reflection="Educational simulation synthesis only.",
        primary_recommendation="Definitive CCRT.",
        clinical_rationale="Standard of care.",
        summary_cards=ChairSummaryCards(
            radiation_plan=near_dup,
            systemic_therapy=near_dup,
            surgical_plan=near_dup,
            consensus_percent=95,
        ),
    )
    report = reconcile_chair_report_draft("run-jaccard", case, r1, r2, r3, draft)
    assert "imrt" in report.summary_cards.radiation_plan.lower()
    assert "cisplatin" in report.summary_cards.systemic_therapy.lower()
    assert "salvage" in report.summary_cards.surgical_plan.lower()
    assert report.summary_cards.radiation_plan != report.summary_cards.systemic_therapy
    assert report.summary_cards.systemic_therapy != report.summary_cards.surgical_plan
