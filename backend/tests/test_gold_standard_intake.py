"""Unit & API tests for Gold-Standard Pre-MDT Intake Agent (INT-00)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import SyntheticCase
from app.services import intake_store, run_store
from app.services.intake.clinical_parser import parse_clinical_intake_text
from app.services.intake.phi_guard import detect_phi
from app.services.intake.question_engine import generate_prioritized_questions, parse_conversational_reply
from app.services.intake.safety_flags import detect_safety_flags
from app.services.intake_screening import screen_case_intake


def _mk_case(**overrides) -> SyntheticCase:
    payload = {
        "scenario_title": "INT-00 Test Case",
        "case_summary": "55-year-old female with breast invasive ductal carcinoma.",
        "age_years": 55,
        "sex_at_birth": "Female",
        "primary_site": "Breast",
        "histology": "Invasive ductal carcinoma",
    }
    payload.update(overrides)
    return SyntheticCase.model_validate(payload)


def test_phi_guard_true_positives_and_clinical_false_positive_guards() -> None:
    phi_text = (
        "Patient Name: Ramesh Kumar, DOB: 14/05/1968, UHID: AIIMS-998877, "
        "Aadhaar 2345 6789 0123, Mobile: +91 9876543210, email ramesh.k@example.com."
    )
    alerts = detect_phi(phi_text)
    cats = {a["category"] for a in alerts}
    assert {"patient_name", "dob", "medical_record_id", "aadhaar", "phone", "email"}.issubset(cats)
    assert all("9876543210" not in a["match_preview"] for a in alerts)
    assert all("2345 6789 0123" not in a["match_preview"] for a in alerts)

    digit_name_alerts = detect_phi("PHI-True #1: Patient Name: Demo User 0, 55yo female breast IDC.")
    assert any(a["category"] == "patient_name" for a in digit_name_alerts)

    safe_clinical = (
        "55-year-old female, cT2N1M0, 3.2 cm mass, PSA 14.5, B2M 6.2, ER+ PR+ HER2-, "
        "planned for 60 Gy / 30# IMRT completed 12/2025."
    )
    assert detect_phi(safe_clinical) == []


def test_safety_flags_and_negation_guards() -> None:
    # Positive flags
    c1 = _mk_case(
        primary_site="Prostate",
        sex_at_birth="Female",
        age_years=65,
        case_summary=(
            "52-year-old with prior RT to pelvis, dual-chamber pacemaker, scleroderma, "
            "CKD eGFR < 30, pregnant."
        ),
    )
    codes1 = {f["code"] for f in detect_safety_flags(c1, c1.case_summary.lower())}
    assert {
        "PRIOR_RT_REIRRADIATION",
        "CIED_PACEMAKER_ICD",
        "CONNECTIVE_TISSUE_RADIOSENSITIVITY",
        "ORGAN_DYSFUNCTION_CHEMO",
        "PREGNANCY_OR_CHILDBEARING_RT",
        "ANATOMICAL_SEX_MISMATCH",
        "AGE_OR_LATERALITY_CONTRADICTION",
    }.issubset(codes1)

    # Negated flags must NOT trigger
    c2 = _mk_case(
        case_summary=(
            "55-year-old female, RT-naive, no prior RT, not pregnant, urine pregnancy test negative, "
            "no pacemaker, normal renal function, no CKD, preserved LVEF."
        ),
    )
    assert detect_safety_flags(c2, c2.case_summary.lower()) == []


def test_clinical_parser_indian_shorthand_and_confirmed_absent() -> None:
    raw = (
        "58M, K/C/O T2DM on metformin, HTN on amlodipine, NKDA, ECOG 1, no prior treatment. "
        "HPE confirms SCC tongue; CECT neck done."
    )
    parsed = parse_clinical_intake_text(raw, use_llm=False)
    assert parsed["raw_text"] == raw
    assert parsed["extracted_fields"]["age_years"] == 58
    assert parsed["extracted_fields"]["sex_at_birth"] == "Male"
    assert parsed["extracted_fields"]["performance_status"] == "ECOG 1"
    assert parsed["field_states"]["known_allergies"] == "confirmed_absent"
    assert parsed["field_states"]["prior_treatment"] == "confirmed_absent"
    assert parsed["extracted_fields"]["known_allergies"] == []
    assert "Type 2 diabetes mellitus" in parsed["extracted_fields"]["relevant_comorbidities"]
    assert "Metformin" in parsed["extracted_fields"]["current_medications"]


def test_conversational_reply_and_non_fabrication() -> None:
    case = _mk_case(age_years=None, performance_status=None)
    evs = parse_conversational_reply(
        "ECOG 1, T2DM on metformin, NKDA, no prior RT, prefers organ preservation",
        active_question={"domain": "performance_and_function"},
        case=case,
    )
    by_field = {e["field_id"]: e for e in evs}
    assert by_field["performance_status"]["value"] == "ECOG 1"
    assert by_field["known_allergies"]["data_state"] == "confirmed_absent"
    assert by_field["prior_treatment"]["data_state"] == "confirmed_absent"

    # Unknown reply must decline, never fabricate
    unk = parse_conversational_reply(
        "not known",
        active_question={"domain": "treatment_history"},
        case=case,
    )
    assert len(unk) == 1
    assert unk[0]["event_type"] == "DECLINE_DOMAIN"
    assert unk[0]["domain"] == "treatment_history"


def test_intake_parse_and_reply_endpoints(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "intake_api_test.db"
    monkeypatch.setattr(run_store, "DB_PATH", db_file)
    monkeypatch.setattr(intake_store.run_store, "DB_PATH", db_file)

    client = TestClient(app)
    r_parse = client.post(
        "/api/intakes/parse",
        json={"raw_text": "62F breast IDC, ECOG 0, NKDA, CECT chest done.", "use_llm": False},
    )
    assert r_parse.status_code == 200
    body = r_parse.json()
    assert body["extracted_fields"]["age_years"] == 62
    assert body["field_states"]["known_allergies"] == "confirmed_absent"

    r_create = client.post(
        "/api/intakes",
        json={"case": {"scenario_title": "API Reply Test", "case_summary": "54-year-old female with cervix SCC."}},
    )
    assert r_create.status_code == 200
    sid = r_create.json()["session_id"]

    r_reply = client.post(
        f"/api/intakes/{sid}/reply",
        json={"reply_text": "ECOG 1, NKDA, no prior treatment"},
    )
    assert r_reply.status_code == 200
    rep = r_reply.json()
    assert any(e["field_id"] == "performance_status" for e in rep["applied_events"])
    assert rep["session"]["case"]["performance_status"] == "ECOG 1"
    assert rep["session"]["event_count"] >= 2

    # Additive keys preserved in screen_case_intake
    screened = screen_case_intake(_mk_case())
    for k in ("phi_alerts", "safety_flags", "next_question", "intake_readiness_score", "normalizer_trace"):
        assert k in screened
    assert generate_prioritized_questions(_mk_case(), screened["domains"], [], set()) is not None
