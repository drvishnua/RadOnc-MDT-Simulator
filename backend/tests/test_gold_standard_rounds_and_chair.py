"""Unit tests for Phase 1 Gold-Standard Rounds 1-4 prompts, catalog rigor, and Chair synthesis."""

from __future__ import annotations

from app.agents.catalog import (
    AGENT_PROFILES,
    EXPECTED_AGENT_COUNT,
    compose_agent_system_prompt,
)
from app.round_schemas import (
    CitationAuditScorecard,
    FinalMDTReport,
    FinalReportDraft,
    RtPrescriptionOarRow,
    StructuredDissentItem,
)
from app.schemas import SyntheticCase
from app.services.evidence.store import initialize_evidence_tables, seed_curated_landmark_trials
from app.services.mdt_chair_reconciler import (
    _build_citation_audit_scorecard,
    reconcile_chair_report_draft,
)


def _sample_case() -> SyntheticCase:
    return SyntheticCase(
        scenario_title="Stage III Oropharyngeal SCC",
        primary_site="Head and Neck",
        histology="Squamous cell carcinoma",
        case_summary=(
            "60-year-old adult with p16+ cT3N2M0 squamous cell carcinoma of the right tonsil, "
            "ECOG 1, no prior radiotherapy."
        ),
    )


def _minimal_draft(**overrides) -> FinalReportDraft:
    base = {
        "report_title": "MDT Educational Synthesis: Head and Neck SCC",
        "consensus_status": "qualified_consensus",
        "chair_conclusion": "Concurrent chemoradiation is the primary educational option pending dental clearance.",
        "overall_educational_synthesis": (
            "Across Rounds 1-3, Radiation Oncology and Medical Oncology converged on definitive IMRT "
            "with concurrent cisplatin, contingent on dental clearance and OAR sparing."
        ),
        "chair_reflection": "Preserved all safety flags and resource constraints across the 38-role deliberation.",
    }
    base.update(overrides)
    return FinalReportDraft(**base)


def test_catalog_38_roles_unique_and_radonc_rigor():
    assert len(AGENT_PROFILES) == EXPECTED_AGENT_COUNT == 38
    prompts = [p["prompt"] for p in AGENT_PROFILES]
    assert len(prompts) == len(set(prompts))
    for p in AGENT_PROFILES:
        assert len(p["prompt"]) >= 320, f"{p['agent_id']} prompt too short: {len(p['prompt'])}"

    ro01 = next(p for p in AGENT_PROFILES if p["agent_id"] == "RO-01")
    sg02 = next(p for p in AGENT_PROFILES if p["agent_id"] == "SG-02")
    mo01 = next(p for p in AGENT_PROFILES if p["agent_id"] == "MO-01")

    ro_sys = compose_agent_system_prompt(ro01)
    sg02_sys = compose_agent_system_prompt(sg02)
    mo_sys = compose_agent_system_prompt(mo01)

    assert "RADONC CLINICAL RIGOR" in ro_sys
    assert "GTV/CTV/PTV" in ro_sys
    assert "QUANTEC/HyTEC/PENTEC" in ro_sys
    assert "RADONC CLINICAL RIGOR" in sg02_sys
    assert "MULTIDISCIPLINARY CLINICAL RIGOR" in mo_sys


def test_chair_schemas_backwards_compatibility():
    legacy_draft = _minimal_draft()
    assert legacy_draft.rt_prescription_and_oar_table == []
    assert legacy_draft.structured_dissent_report == []

    legacy_report = FinalMDTReport(
        run_id="run-legacy",
        report_title=legacy_draft.report_title,
        consensus_status=legacy_draft.consensus_status,
        chair_conclusion=legacy_draft.chair_conclusion,
        overall_educational_synthesis=legacy_draft.overall_educational_synthesis,
        consensus_points=[],
        unresolved_disagreements=[],
        minority_and_dissenting_views=[],
        major_uncertainties=[],
        missing_information_before_real_world_review=[],
        patient_and_family_considerations=[],
        feasibility_and_resource_considerations=[],
        governance_and_safeguarding_considerations=[],
        evidence_limitations=[],
        chair_reflection=legacy_draft.chair_reflection,
    )
    assert legacy_report.rt_prescription_and_oar_table == []
    assert legacy_report.structured_dissent_report == []
    assert legacy_report.citation_audit_scorecard is None

    rich_draft = _minimal_draft(
        rt_prescription_and_oar_table=[
            RtPrescriptionOarRow(
                target_or_oar="PTV_70 (High-risk)",
                entry_type="target",
                dose_or_constraint="70 Gy",
                fractionation_or_metric="35 fx (2.0 Gy/fx)",
                technique_or_guideline="VMAT / SIB-IMRT",
            )
        ],
        structured_dissent_report=[
            StructuredDissentItem(
                dissenting_roles=["RO-02"],
                core_clinical_disagreement="Favors 3D-CRT if VMAT QA is unavailable.",
                resolution_or_clinical_trigger="Verify AAPM TG-218 QA availability.",
            )
        ],
    )
    assert len(rich_draft.rt_prescription_and_oar_table) == 1
    assert rich_draft.structured_dissent_report[0].dissenting_roles == ["RO-02"]


def test_citation_audit_scorecard_verified_and_flagged(tmp_path, monkeypatch):
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "test_evidence.sqlite3")
    initialize_evidence_tables()
    seed_curated_landmark_trials()

    clean_draft = _minimal_draft(
        chair_conclusion="Consolidation durvalumab per [source_id: PACIFIC] is supported after CCRT."
    )
    score_ok = _build_citation_audit_scorecard(clean_draft, [], [], [])
    assert isinstance(score_ok, CitationAuditScorecard)
    assert score_ok.total_citations_detected >= 1
    assert score_ok.unverified_count == 0
    assert score_ok.verification_rate == 1.0
    assert score_ok.audit_status == "verified"

    mixed_draft = _minimal_draft(
        chair_conclusion=(
            "Consider [source_id: PACIFIC] alongside fabricated PMID: 99999999 and [source_id: FAKE-2099]."
        )
    )
    score_partial = _build_citation_audit_scorecard(mixed_draft, [], [], [])
    assert score_partial.verified_count >= 1
    assert score_partial.unverified_count >= 2
    assert score_partial.audit_status == "partial"

    bad_draft = _minimal_draft(
        chair_conclusion="Based solely on PMID: 99999999 and [source_id: FAKE-2099]."
    )
    score_flagged = _build_citation_audit_scorecard(bad_draft, [], [], [])
    assert score_flagged.verified_count == 0
    assert score_flagged.unverified_count >= 2
    assert score_flagged.audit_status == "flagged"


def test_reconciler_backfills_oar_table_and_structured_dissent(tmp_path, monkeypatch):
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "test_chair.sqlite3")
    initialize_evidence_tables()
    seed_curated_landmark_trials()

    case = _sample_case()
    draft = _minimal_draft(
        minority_and_dissenting_views=[
            "RO-10: Parotid mean dose must remain <=26 Gy to prevent severe xerostomia."
        ],
    )
    r1_views = [
        {
            "agent_id": "RO-01",
            "agent_name": "Guideline RO",
            "status": "completed",
            "assessment": {
                "position": "conditional",
                "provisional_conclusion": "Definitive IMRT 70 Gy/35 fx with cisplatin if fit.",
                "preferred_educational_option": "Definitive CCRT",
                "citations": ["RTOG-1016"],
                "red_flag": False,
            },
        }
    ]
    r2_views = [
        {
            "agent_id": "RO-10",
            "agent_name": "OAR Auditor",
            "status": "completed",
            "result": {
                "position": "conditional",
                "provisional_conclusion": "Protect spinal cord and parotids.",
                "response_to_other_perspectives": "Require strict parotid sparing.",
                "substantive_challenges": ["RO-10: Parotid mean dose constraint must be enforced."],
                "red_flag": True,
                "red_flag_reason": "Spinal cord Dmax <=45 Gy must be respected.",
            },
        }
    ]
    r3_views = [
        {
            "agent_id": "RO-10",
            "agent_name": "OAR Auditor",
            "status": "completed",
            "result": {
                "position": "conditional",
                "provisional_conclusion": "Conditional on OAR limits.",
                "response_to_other_perspectives": "Concur if QUANTEC parotid/cord limits met.",
                "substantive_challenges": [],
                "red_flag": True,
                "red_flag_reason": "Spinal cord Dmax <=45 Gy must be respected.",
            },
        }
    ]

    report = reconcile_chair_report_draft("run-1", case, r1_views, r2_views, r3_views, draft)
    assert any(row.entry_type == "oar" for row in report.rt_prescription_and_oar_table)
    assert len(report.structured_dissent_report) >= 1
    assert any("RO-10" in item.dissenting_roles for item in report.structured_dissent_report)
    assert report.citation_audit_scorecard is not None


def test_pre_mdt_saved_case_appears_in_patients_before_run(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    db_path = tmp_path / "test_pre_mdt.sqlite3"
    monkeypatch.setattr(run_store, "DB_PATH", db_path)
    run_store.initialize_database()

    with TestClient(app) as client:
        create_res = client.post("/api/intakes", json={"case": _sample_case().model_dump()})
        assert create_res.status_code == 200
        session_id = create_res.json()["session_id"]

        accept_res = client.post(f"/api/intakes/{session_id}/accept", json={"confirmed": True})
        assert accept_res.status_code == 200

        promote_res = client.post(
            f"/api/intakes/{session_id}/promote",
            json={"patient_name": "Pre-MDT Test Patient"},
        )
        assert promote_res.status_code == 200
        pid = promote_res.json()["patient_id"]

        list_res = client.get("/api/patients")
        assert list_res.status_code == 200
        patients = list_res.json()["patients"]
        match = next((p for p in patients if p["patient_id"] == pid), None)
        assert match is not None
        assert match["simulation_count"] == 0
        assert match["pre_mdt_saved"] is True
        assert match["latest_run_status"] == "pre_mdt_saved"

