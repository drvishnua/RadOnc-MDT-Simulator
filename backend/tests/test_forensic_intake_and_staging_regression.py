"""Deterministic regression tests for the 6 forensic human-style clinical histories (no LLM calls)."""

from __future__ import annotations

import importlib.util
import pathlib

from fastapi.testclient import TestClient

from app.main import app
from app.round_schemas import FinalReportDraft
from app.schemas import SyntheticCase
from app.services import run_store
from app.services.case_integrity import (
    audit_unverified_case_claims,
    build_source_case_facts,
)
from app.services.evidence.citation_gate import (
    extract_citation_tokens,
    verify_citations_against_grid,
)
from app.services.evidence_retrieval import get_evidence_retrieval_engine
from app.services.intake.clinical_parser import parse_clinical_intake_text
from app.services.mdt_chair_reconciler import (
    _build_citation_audit_scorecard,
    reconcile_chair_report_draft,
)
from app.services.organ_constraints import get_constraints_for_site
from app.services.intake_screening import screen_case_intake
from app.services.reference_catalogue import get_active_reference_catalogue
from app.services.staging.clinical_normalizer import normalize_clinical_text
from app.services.staging.feature_extractor import extract_tumor_size_cm


def stage_case_deterministic(case: SyntheticCase) -> dict:
    return screen_case_intake(case)["staging_audit"]


def _load_forensic_cases() -> dict[str, dict]:
    script_path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "run_forensic_mdt_suite.py"
    spec = importlib.util.spec_from_file_location("run_forensic_mdt_suite", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {c["case_id"]: c for c in mod.CASES}


def test_forensic_6_cases_intake_and_staging_regression():
    cases = _load_forensic_cases()

    # Case 01: Oral Tongue
    c1 = cases["CASE-01-ORAL-TONGUE"]
    p1 = parse_clinical_intake_text(c1["narrative"], use_llm=False)
    e1 = p1["extracted_fields"]
    assert "Oral" in e1["primary_site"] or "Tongue" in e1["primary_site"]
    assert e1["primary_site"] != "Cervix"
    assert e1["age_years"] == 50
    assert e1["sex_at_birth"] == "Male"
    assert e1["performance_status"] == "ECOG 2"
    assert "3.4 x 2.2 cm" in e1["imaging_summary"]
    stg1 = stage_case_deterministic(
        SyntheticCase(
            scenario_title=c1["fallback_title"],
            primary_site=e1["primary_site"],
            histology=e1.get("histology"),
            case_summary=c1["narrative"],
            age_years=e1["age_years"],
            sex_at_birth=e1["sex_at_birth"],
            imaging_summary=e1.get("imaging_summary"),
            pathology_summary=e1.get("pathology_summary"),
        )
    )
    assert stg1["provisional_tnm"]["t"] == "T3"
    assert stg1["provisional_tnm"]["n"] == "N1"
    assert stg1["provisional_tnm"]["m"] == "M0"
    assert stg1["prefix_validation"]["expected_prefix"] == "c"
    assert stg1["provisional_stage_label"].startswith("cT3")
    assert (extract_tumor_size_cm(c1["narrative"]) or 0.0) >= 3.4

    # Case 02: Lung EGFR+
    c2 = cases["CASE-02-LUNG-EGFR"]
    p2 = parse_clinical_intake_text(c2["narrative"], use_llm=False)
    e2 = p2["extracted_fields"]
    assert e2["primary_site"] == "Lung (NSCLC)"
    assert e2["age_years"] == 58
    assert e2["sex_at_birth"] == "Male"
    assert e2["performance_status"] == "ECOG 1"
    assert "5.4 cm" in e2["imaging_summary"]
    assert any("EGFR" in b for b in e2.get("biomarkers", []))
    assert any("PD-L1" in b for b in e2.get("biomarkers", []))
    stg2 = stage_case_deterministic(
        SyntheticCase(
            scenario_title=c2["fallback_title"],
            primary_site=e2["primary_site"],
            histology=e2.get("histology"),
            case_summary=c2["narrative"],
            age_years=e2["age_years"],
            sex_at_birth=e2["sex_at_birth"],
            imaging_summary=e2.get("imaging_summary"),
            pathology_summary=e2.get("pathology_summary"),
        )
    )
    assert stg2["provisional_tnm"]["t"] == "T3"
    assert stg2["provisional_tnm"]["n"] == "N2"
    assert stg2["provisional_tnm"]["m"] == "M0"
    assert len(get_constraints_for_site(e2["primary_site"], sex_at_birth=e2["sex_at_birth"])) > 0

    # Case 03: Breast ypT0 ypN0
    c3 = cases["CASE-03-BREAST-B51"]
    p3 = parse_clinical_intake_text(c3["narrative"], use_llm=False)
    e3 = p3["extracted_fields"]
    assert e3["primary_site"] == "Breast"
    assert e3["age_years"] == 46
    assert e3["sex_at_birth"] == "Female"
    assert e3["performance_status"] == "ECOG 0"
    assert "Type 2 diabetes mellitus" not in (e3.get("relevant_comorbidities") or [])
    assert "Hypertension" not in (e3.get("relevant_comorbidities") or [])
    assert len(e3.get("prior_treatment") or []) >= 2
    assert "Prior radiotherapy" not in (e3.get("prior_treatment") or [])
    assert not any(f.get("code") == "PRIOR_RT_REIRRADIATION" for f in (p3.get("safety_flags") or []))
    assert {"ER: positive", "PR: positive", "HER2: negative"}.issubset(set(e3.get("biomarkers") or []))
    stg3 = stage_case_deterministic(
        SyntheticCase(
            scenario_title=c3["fallback_title"],
            primary_site=e3["primary_site"],
            histology=e3.get("histology"),
            case_summary=c3["narrative"],
            age_years=e3["age_years"],
            sex_at_birth=e3["sex_at_birth"],
            prior_treatment=e3.get("prior_treatment") or [],
            pathology_summary=e3.get("pathology_summary"),
        )
    )
    assert stg3["provisional_tnm"]["t"] == "T0"
    assert stg3["provisional_tnm"]["n"] == "N0"
    assert stg3["provisional_tnm"]["m"] == "M0"
    assert "ypT0" in stg3["provisional_stage_label"]
    breast_oars = get_constraints_for_site("Breast", sex_at_birth="Female")
    assert any(c.organ == "Heart" and c.limit_value <= 4.0 for c in breast_oars)
    assert all("esophagus" not in c.organ.lower() for c in breast_oars)
    assert all(not (c.organ == "Heart" and c.limit_value >= 26.0) for c in breast_oars)
    assert any(e.source_id.upper() == "NSABP-B51" for e in get_active_reference_catalogue())

    # Case 04: Prostate CIED
    c4 = cases["CASE-04-PROSTATE-CIED"]
    p4 = parse_clinical_intake_text(c4["narrative"], use_llm=False)
    e4 = p4["extracted_fields"]
    assert e4["primary_site"] == "Prostate"
    assert e4["age_years"] == 71
    assert e4["sex_at_birth"] == "Male"
    assert e4["performance_status"] == "ECOG 1"
    assert "1.6 cm" in e4["imaging_summary"]
    norm4 = normalize_clinical_text(c4["narrative"], site_hint="Prostate")
    assert "extranodal extension" not in norm4.normalized_text.lower()
    assert "extracapsular extension" in norm4.normalized_text.lower()
    stg4 = stage_case_deterministic(
        SyntheticCase(
            scenario_title=c4["fallback_title"],
            primary_site=e4["primary_site"],
            histology=e4.get("histology"),
            case_summary=c4["narrative"],
            age_years=e4["age_years"],
            sex_at_birth=e4["sex_at_birth"],
        )
    )
    assert stg4["provisional_tnm"]["t"] == "T2b"
    assert stg4["provisional_tnm"]["n"] == "N0"
    assert stg4["provisional_tnm"]["m"] == "M0"

    # Case 05: Cervix IIIC1
    c5 = cases["CASE-05-CERVIX-IIIC1"]
    p5 = parse_clinical_intake_text(c5["narrative"], use_llm=False)
    e5 = p5["extracted_fields"]
    assert e5["primary_site"] == "Cervix"
    assert e5["age_years"] == 49
    assert e5["sex_at_birth"] == "Female"
    assert e5["performance_status"] == "ECOG 1"
    assert "4.8 x 3.9 cm" in e5["imaging_summary"]
    assert "Type 2 diabetes mellitus" not in (e5.get("relevant_comorbidities") or [])
    assert "Hypertension" not in (e5.get("relevant_comorbidities") or [])
    cervix_oars = get_constraints_for_site("Cervix", sex_at_birth="Female")
    assert all("penile bulb" not in c.organ.lower() for c in cervix_oars)

    # Case 06: Rectum TNT
    c6 = cases["CASE-06-RECTAL-TNT"]
    p6 = parse_clinical_intake_text(c6["narrative"], use_llm=False)
    e6 = p6["extracted_fields"]
    assert e6["primary_site"] == "Rectum"
    assert e6["age_years"] == 66
    assert e6["sex_at_birth"] == "Male"
    assert e6["performance_status"] == "ECOG 1"
    assert "4.5 cm" in e6["imaging_summary"]
    assert any("MSS" in b or "pMMR" in b for b in e6.get("biomarkers", []))
    stg6 = stage_case_deterministic(
        SyntheticCase(
            scenario_title=c6["fallback_title"],
            primary_site=e6["primary_site"],
            histology=e6.get("histology"),
            case_summary=c6["narrative"],
            age_years=e6["age_years"],
            sex_at_birth=e6["sex_at_birth"],
            imaging_summary=e6.get("imaging_summary"),
            pathology_summary=e6.get("pathology_summary"),
        )
    )
    assert stg6["provisional_tnm"]["t"] in ("T3", "T3b")
    assert stg6["provisional_tnm"]["n"] in ("N1", "N1b")
    assert stg6["provisional_tnm"]["m"] == "M0"


def test_chair_conclusion_and_evidence_exempt_scorecard():
    case = SyntheticCase(
        scenario_title="FIGO IIIC1 Cervical SCC",
        primary_site="Cervix",
        sex_at_birth="Female",
        case_summary="49/F with FIGO IIIC1 cervical SCC.",
    )
    draft = FinalReportDraft(
        report_title="Cervix IIIC1 Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="Definitive chemoradiation plus IGABT is recommended.",
        primary_recommendation="",
        overall_educational_synthesis="Multidisciplinary tumor board supports definitive concurrent chemoradiation followed by IGABT.",
        chair_reflection="All safety boundaries preserved.",
    )
    report = reconcile_chair_report_draft("run-1", case, [], [], [], draft)
    assert "No treatment recommendation can be made" not in report.chair_conclusion
    assert all("penile bulb" not in r.target_or_oar.lower() for r in report.rt_prescription_and_oar_table)

    scorecard = _build_citation_audit_scorecard(
        draft,
        [({"agent_id": "PP-01"}, {"citations": ["PRO-QOL-FRAMEWORK"], "spoken_statement": "[source_id: ...]"})],
        [],
        [],
    )
    assert scorecard.unverified_count == 0


def test_past_cases_api_unified_patient_transition(tmp_path, monkeypatch):
    db_path = tmp_path / "test_past_cases_unified.sqlite3"
    monkeypatch.setattr(run_store, "DB_PATH", db_path)
    run_store.initialize_database()

    with TestClient(app) as client:
        case_payload = {
            "scenario_title": "FIGO IIIC1 Cervical SCC",
            "primary_site": "Cervix",
            "histology": "Squamous cell carcinoma",
            "age_years": 49,
            "sex_at_birth": "Female",
            "case_summary": "49/F with FIGO IIIC1 cervical SCC.",
        }
        sid = client.post("/api/intakes", json={"case": case_payload}).json()["session_id"]
        assert client.post(f"/api/intakes/{sid}/accept", json={"confirmed": True}).status_code == 200
        res = client.post(f"/api/intakes/{sid}/promote", json={"patient_name": "49/F Cervical SCC"})
        assert res.status_code == 200
        pid = res.json()["patient_id"]
        vid = res.json()["versions"][0]["case_version_id"]

        before = [p for p in client.get("/api/patients").json()["patients"] if p["patient_id"] == pid]
        assert len(before) == 1
        assert before[0]["latest_run_status"] == "pre_mdt_saved"
        assert before[0]["age_years"] == 49
        assert "Eleanor" not in before[0]["patient_name"]

        run_store.create_run_for_case_version(pid, vid)
        after = [p for p in client.get("/api/patients").json()["patients"] if p["patient_id"] == pid]
        assert len(after) == 1
        assert after[0]["simulation_count"] == 1
        assert after[0]["latest_run_status"] != "pre_mdt_saved"


def test_case_integrity_no_false_positive_quarantines():
    cases = _load_forensic_cases()
    c1 = cases["CASE-01-ORAL-TONGUE"]
    p1 = parse_clinical_intake_text(c1["narrative"], use_llm=False)
    e1 = p1["extracted_fields"]
    case1 = SyntheticCase(
        scenario_title=c1["fallback_title"],
        primary_site=e1["primary_site"],
        histology=e1.get("histology"),
        age_years=e1["age_years"],
        sex_at_birth=e1["sex_at_birth"],
        performance_status=e1["performance_status"],
        performance_status_scale=e1["performance_status_scale"],
        case_summary=c1["narrative"],
        imaging_summary=e1.get("imaging_summary"),
        pathology_summary=e1.get("pathology_summary"),
    )
    flags1 = audit_unverified_case_claims(
        case1,
        {
            "provisional_conclusion": (
                "For this cT3 N1 M0 oral tongue SCC, upfront surgery is standard; "
                "monitor for grade 3+ mucositis if adjuvant CRT is needed and proceed if patient improves to ECOG 0-1."
            )
        },
    )
    assert not any("T-stage" in f or "N-stage" in f or "M-stage" in f for f in flags1)
    assert not any("performance-status" in f.lower() for f in flags1)
    assert not any("grade 3" in f.lower() for f in flags1)


def test_chair_sanitizes_unanimity_and_excludes_concur_from_dissent():
    case = SyntheticCase(
        scenario_title="cT3 N1 M0 Oral Tongue SCC",
        primary_site="Oral Cavity (Tongue)",
        sex_at_birth="Male",
        case_summary="50/M with cT3 N1 M0 oral tongue SCC.",
    )
    draft = FinalReportDraft(
        report_title="Oral Tongue Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="The MDT unanimously recommends primary surgical resection.",
        primary_recommendation="The MDT unanimously recommends primary surgical resection followed by risk-adapted PORT.",
        overall_educational_synthesis="Qualified consensus supporting primary surgical resection followed by risk-adapted adjuvant radiotherapy.",
        chair_reflection="Educational simulation only; all safety and staging boundaries preserved.",
    )
    r3 = [
        {"agent_id": "RO-01", "agent_name": "Lead RO", "status": "completed", "result": {"position": "supports", "stance_status": "concur", "simplified_conclusion": "Agree with upfront surgery."}},
        {"agent_id": "MO-01", "agent_name": "Lead MO", "status": "completed", "result": {"position": "conditional", "stance_status": "conditional", "simplified_conclusion": "Add cisplatin only if ENE or positive margin."}},
    ]
    report = reconcile_chair_report_draft("run-2", case, [], [], r3, draft)
    assert "No treatment recommendation can be made" not in report.chair_conclusion
    assert "unanimously" not in report.chair_conclusion.lower()
    assert "predominantly" in report.chair_conclusion.lower()
    assert all("RO-01" not in item.dissenting_roles for item in report.structured_dissent_report)


def test_run3_forensic_fixes_regression():
    cases = _load_forensic_cases()

    # 1. RO-01 Oral Cavity template in ollama.py uses primary surgery + neck dissection, no ASTRO-HN-2024
    ollama_src = (pathlib.Path(__file__).resolve().parents[1] / "app" / "services" / "ollama.py").read_text(encoding="utf-8")
    assert "is_oral_cavity_case" in ollama_src
    assert "NCCN-ORAL-CAVITY-2026" in ollama_src

    # 2. Chair fallback from clinical_rationale_synthesis when primary_recommendation is empty
    case1 = SyntheticCase(
        scenario_title="cT3 N1 M0 Oral Tongue SCC",
        primary_site="Oral Cavity (Tongue)",
        sex_at_birth="Male",
        case_summary="50/M with cT3 N1 M0 oral tongue SCC.",
    )
    draft_empty_rec = FinalReportDraft(
        report_title="Oral Tongue Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="The MDT unanimously supports multidisciplinary care.",
        primary_recommendation="",
        clinical_rationale_synthesis="Primary surgical resection with selective neck dissection followed by risk-adapted PORT is recommended.",
        overall_educational_synthesis="Qualified consensus supporting primary surgical resection followed by risk-adapted adjuvant radiotherapy.",
        chair_reflection="Educational simulation only; all safety and staging boundaries preserved.",
    )
    rep_fallback = reconcile_chair_report_draft("run-3", case1, [], [], [], draft_empty_rec)
    assert "No treatment recommendation can be made" not in rep_fallback.chair_conclusion
    assert "Primary surgical resection" in rep_fallback.chair_conclusion
    assert "Primary surgical resection" in rep_fallback.primary_recommendation

    # 3. Prior radiotherapy: Confirmed absent in case_facts, Hypothyroidism extracted, NSABP-B51 retrieved for Case 03
    c3 = cases["CASE-03-BREAST-B51"]
    p3 = parse_clinical_intake_text(c3["narrative"], use_llm=False)
    e3 = p3["extracted_fields"]
    assert "Hypothyroidism" in (e3.get("relevant_comorbidities") or [])
    case3 = SyntheticCase(
        scenario_title=c3["fallback_title"],
        primary_site=e3["primary_site"],
        histology=e3.get("histology"),
        age_years=e3["age_years"],
        sex_at_birth=e3["sex_at_birth"],
        case_summary=c3["narrative"],
        relevant_comorbidities=e3.get("relevant_comorbidities") or [],
        prior_treatment=e3.get("prior_treatment") or [],
        pathology_summary=e3.get("pathology_summary"),
    )
    facts3 = build_source_case_facts(case3)
    assert any("Prior radiotherapy: Confirmed absent" in f for f in facts3)
    b51_passages = get_evidence_retrieval_engine().retrieve_evidence_for_role(
        "RO-01",
        case3,
        limit=5,
    )
    assert any(p.source_id.upper() == "NSABP-B51" for p in b51_passages)

    # 4. case_integrity & citation_gate regex edge cases
    flags_t4 = audit_unverified_case_claims(
        case3,
        {
            "provisional_conclusion": (
                "Check TSH and free T4 prior to endocrine therapy; "
                "condition this on confirmed absence of residual nodal disease."
            )
        },
    )
    assert not any("T-stage" in f for f in flags_t4)
    assert not any("prerequisite" in f.lower() for f in flags_t4)

    tokens = extract_citation_tokens("Per [source_id: R2:SV-01] and [source_id: NSABP-B51] and [source_id: 1].")
    assert [t["value"] for t in tokens] == ["NSABP-B51"]
    audit = verify_citations_against_grid("Per [source_id: R2:SV-01] and [source_id: NSABP-B51].")
    assert audit["unverified_citations"] == []
    assert audit["verification_rate"] == 1.0
