"""Deterministic tests for Track 2: Intelligent Intake, STG-00 Shorthand/Site Mapping & Guided Q&A."""
from __future__ import annotations

from app.schemas import SyntheticCase
from app.services.intake.question_engine import parse_conversational_reply
from app.services.intake_screening import screen_case_intake
from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent
from app.services.staging.clinical_normalizer import (
    is_explicitly_answered_none,
    normalize_tnm_component,
)


def test_tongue_and_ca_tongue_resolve_to_oral_cavity_stage_iva() -> None:
    """'tongue' and 'ca tongue' + T2 N2c M0 must map to Oral Cavity cT2 N2c M0 (Stage IVA), never Unmapped."""
    for site_label in ("tongue", "ca tongue", "lateral tongue", "anterior tongue", "rmt"):
        case = SyntheticCase(
            scenario_title=f"38M {site_label} SCC",
            primary_site=site_label,
            histology="Squamous cell carcinoma",
            clinical_t_stage="T2",
            clinical_n_stage="N2c",
            clinical_m_stage="M0",
            case_summary="38-year-old male with squamous cell carcinoma of the tongue, cT2 N2c M0.",
        )
        stg = run_pre_mdt_staging_agent(case)
        assert stg.status == "mapped"
        assert "Unmapped" not in stg.applicable_system
        assert "Oral Cavity" in stg.applicable_system
        assert stg.anatomic_stage is not None
        assert stg.anatomic_stage["stage_group"] == "Stage IVA"
        assert stg.provisional_stage_label == "cT2 N2c M0 (Stage IVA)"


def test_shorthand_tnm_component_normalization() -> None:
    """Bare and prefixed T/N/M shorthands normalize deterministically."""
    assert normalize_tnm_component("1", "T") == "T1"
    assert normalize_tnm_component("4a", "T") == "T4a"
    assert normalize_tnm_component("is", "T") == "Tis"
    assert normalize_tnm_component("x", "T") == "Tx"
    assert normalize_tnm_component("cT2", "T") == "cT2"
    assert normalize_tnm_component("2c", "N") == "N2c"
    assert normalize_tnm_component("3b", "N") == "N3b"
    assert normalize_tnm_component("ypN0", "N") == "ypN0"
    assert normalize_tnm_component("0", "M") == "M0"
    assert normalize_tnm_component("1a", "M") == "M1a"


def test_explicit_none_and_ecog_never_reasked_in_audit_or_qa() -> None:
    """Explicit 'nil'/'None' comorbidities, willingness, and 'ECOG 1' must never be re-asked."""
    assert is_explicitly_answered_none("nil") is True
    assert is_explicitly_answered_none(["None"]) is True
    assert is_explicitly_answered_none("no known comorbidities") is True
    assert is_explicitly_answered_none("Hypertension") is False

    case = SyntheticCase(
        scenario_title="Raja 38M Ca tongue cT2 N2c M0",
        age_years=38,
        sex_at_birth="Male",
        primary_site="tongue",
        histology="Squamous cell carcinoma",
        clinical_t_stage="T2",
        clinical_n_stage="N2c",
        clinical_m_stage="M0",
        performance_status="ECOG 1",
        relevant_comorbidities=["None"],
        prior_treatment=["None"],
        patient_goals=["Cure and organ preservation"],
        patient_willingness="Yes, willing for surgery and adjuvant therapy",
        imaging_summary="CECT neck shows 2.5 cm right tongue lesion with bilateral level II nodes, no ENE, no mandible invasion.",
        pathology_summary="Moderately differentiated SCC, DOI 7 mm, PNI absent, LVI absent.",
        case_summary="38-year-old male with ca tongue SCC cT2 N2c M0, ECOG 1, nil comorbidities.",
    )
    res = screen_case_intake(case)
    domains_by_name = {d["domain"]: d for d in res["domains"]}
    assert domains_by_name["comorbidity_and_medications"]["status"] == "DOCUMENTED"
    assert domains_by_name["performance_and_function"]["status"] == "DOCUMENTED" or "performance_status_scale" not in domains_by_name["performance_and_function"]["missing_fields"]
    assert domains_by_name["treatment_history"]["status"] == "DOCUMENTED"
    assert domains_by_name["treatment_willingness"]["status"] == "DOCUMENTED"

    all_q_text = " ".join(q["question"].lower() for q in res["questions"])
    assert "comorbidit" not in all_q_text
    assert "prior cancer-directed" not in all_q_text
    assert "willingness" not in all_q_text
    assert "performance status" not in all_q_text


def test_oral_tongue_audit_never_asks_breast_markers_and_caps_at_5() -> None:
    """Oral Tongue SCC audit never asks Ki-67/HER2/ER/PR and returns <= 5 site-specific gaps."""
    case = SyntheticCase(
        scenario_title="38M Ca tongue cT2 N2c M0",
        age_years=38,
        sex_at_birth="Male",
        primary_site="tongue",
        histology="Squamous cell carcinoma",
        clinical_t_stage="T2",
        clinical_n_stage="N2c",
        clinical_m_stage="M0",
        performance_status="ECOG 1",
        relevant_comorbidities=["None"],
        case_summary="38M Ca tongue SCC, cT2 N2c M0, no comorbidities.",
    )
    res = screen_case_intake(case)
    questions = res["questions"]
    assert 1 <= len(questions) <= 5
    joined = " ".join(q["question"].lower() for q in questions)
    assert "ki-67" not in joined
    assert "her2" not in joined
    assert "er/pr" not in joined
    assert "doi" in joined or "depth of invasion" in joined or "cect/mri" in joined


def test_guided_qa_one_question_per_turn_and_updates_fields() -> None:
    """Guided Q&A exposes 1 next_question per turn and updates structured fields on reply."""
    case = SyntheticCase(
        scenario_title="38M Ca tongue",
        age_years=38,
        sex_at_birth="Male",
        primary_site="tongue",
        histology="Squamous cell carcinoma",
        case_summary="38-year-old male with ca tongue SCC.",
    )
    res = screen_case_intake(case)
    next_q = res["next_question"]
    assert isinstance(next_q, dict)
    assert isinstance(next_q.get("question"), str) and len(next_q["question"]) > 10

    # Replying 'nil' to a comorbidity/prior_tx prompt records confirmed_absent
    nil_events = parse_conversational_reply(
        "nil",
        active_question={"domain": "comorbidity_and_medications", "field_id": "relevant_comorbidities"},
        case=case,
    )
    assert len(nil_events) == 1
    assert nil_events[0]["field_id"] == "relevant_comorbidities"
    assert nil_events[0]["value"] == ["None"]
    assert nil_events[0]["data_state"] == "confirmed_absent"

    # Replying with DOI updates pathology_summary
    doi_events = parse_conversational_reply(
        "DOI 7 mm, moderately differentiated, PNI absent",
        active_question={"domain": "site_specific_history", "field_id": "pathology_summary"},
        case=case,
    )
    assert any(ev["field_id"] == "pathology_summary" and "DOI 7 mm" in str(ev["value"]) for ev in doi_events)


def test_screen_intake_endpoint_tongue_t1_n2c_m0_stage_iva() -> None:
    """POST /api/cases/screen-intake with shorthand tongue + T1 N2c M0 returns Stage IVA (never Unmapped)."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    resp = client.post(
        "/api/cases/screen-intake",
        json={
            "primary_site": "tongue",
            "diagnosis": "Ca tongue",
            "histology": "Squamous cell carcinoma",
            "t_stage": "T1",
            "n_stage": "N2c",
            "m_stage": "M0",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    stg = data["staging_audit"]
    assert stg["status"] == "mapped"
    assert "Unmapped" not in stg["applicable_system"]
    assert "Oral Cavity" in stg["applicable_system"]
    assert stg["anatomic_stage"]["stage_group"] == "Stage IVA"
    assert stg["provisional_stage_label"] == "cT1 N2c M0 (Stage IVA)"


def test_screen_intake_structured_fields_zero_redundant_questions() -> None:
    """Populated ECOG/comorbidities/prior_tx/goals/personal_history produce zero redundant generic questions."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    resp = client.post(
        "/api/cases/screen-intake",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "t_stage": "T1",
                "n_stage": "N2c",
                "m_stage": "M0",
                "performance_status": "ECOG 1",
                "comorbidities": "None",
                "prior_treatment": "None",
                "patient_goals": "Speech & Swallowing Preservation",
                "personal_history": "Tobacco Smoking",
                "staging_imaging": "X-Ray Chest: negative; 3x2 cm tip of tongue infiltrating floor of mouth",
                "case_summary": "38-year-old male with Ca tongue cT1 N2c M0, ECOG 1, no comorbidities.",
            },
            "declined_domains": [],
        },
    )
    assert resp.status_code == 200
    questions = resp.json()["questions"]
    assert 1 <= len(questions) <= 5
    joined = " ".join(q["question"].lower() for q in questions)
    assert "ecog" not in joined
    assert "performance status" not in joined
    assert "comorbidit" not in joined
    assert "prior cancer-directed" not in joined
    assert "stated goals" not in joined
    assert "ki-67" not in joined
    assert "doi" in joined or "depth of invasion" in joined


def test_sync_form_endpoint_advances_guided_qa_immediately(tmp_path, monkeypatch) -> None:
    """PATCH /api/intakes/{session_id}/sync-form with ECOG 1 removes ECOG prompt and advances next_question."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "sync_form_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    create_res = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    )
    assert create_res.status_code == 200
    sess = create_res.json()
    session_id = sess["session_id"]
    first_q = sess["screening"]["next_question"]
    assert first_q is not None
    assert "performance status" in first_q["question"].lower()

    sync_res = client.patch(
        f"/api/intakes/{session_id}/sync-form",
        json={"performance_status": "ECOG 1", "comorbidities": "None"},
    )
    assert sync_res.status_code == 200
    sync_data = sync_res.json()
    assert "performance_status" in sync_data["applied_fields"]
    next_q = sync_data["next_question"]
    assert next_q is not None
    assert "performance status" not in next_q["question"].lower()


def test_full_intake_sync_accept_promote_provenance_handoff(tmp_path, monkeypatch) -> None:
    """POST /api/intakes -> PATCH sync-form -> POST accept -> POST promote yields verified R1 provenance."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "provenance_handoff_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    create_res = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    )
    assert create_res.status_code == 200
    session_id = create_res.json()["session_id"]

    sync_res = client.patch(
        f"/api/intakes/{session_id}/sync-form",
        json={
            "primary_site": "tongue",
            "t_stage": "T1",
            "n_stage": "N2c",
            "m_stage": "M0",
            "performance_status": "ECOG 1",
            "comorbidities": "None",
        },
    )
    assert sync_res.status_code == 200

    acc_res = client.post(f"/api/intakes/{session_id}/accept", json={"confirmed": True})
    assert acc_res.status_code == 200

    prom_res = client.post(f"/api/intakes/{session_id}/promote", json={"patient_name": "Raja"})
    assert prom_res.status_code == 200
    patient_detail = prom_res.json()
    patient_id = patient_detail["patient_id"]
    case_version_id = patient_detail["versions"][0]["case_version_id"]

    verified_version = run_store.require_intake_backed_case_version(patient_id, case_version_id)
    assert verified_version["intake_session_id"] == session_id
    assert verified_version["case"]["clinical_t_stage"] == "T1"
    assert verified_version["case"]["clinical_n_stage"] == "N2c"
    assert verified_version["case"]["clinical_m_stage"] == "M0"


def test_promote_with_existing_patient_id_updates_in_place_without_duplicates(tmp_path, monkeypatch) -> None:
    """Promoting a second accepted intake with existing_patient_id updates the same patient in-place."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "update_existing_patient_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    # 1. Initial promote on Page 2 -> Page 3 (Pre-MDT Saved)
    s1 = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "clinical_t_stage": "T1",
                "clinical_n_stage": "N2c",
                "clinical_m_stage": "M0",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    ).json()["session_id"]
    assert client.post(f"/api/intakes/{s1}/accept", json={"confirmed": True}).status_code == 200
    p1 = client.post(f"/api/intakes/{s1}/promote", json={"patient_name": "Raja"}).json()
    patient_id_1 = p1["patient_id"]

    # 2. User adds DOI 8 mm on Page 3 Audit -> Convene Board promotes with existing_patient_id
    s2 = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "clinical_t_stage": "T1",
                "clinical_n_stage": "N2c",
                "clinical_m_stage": "M0",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    ).json()["session_id"]
    assert client.patch(
        f"/api/intakes/{s2}/sync-form",
        json={"pathology_summary": "Moderately differentiated SCC, DOI 8 mm"},
    ).status_code == 200
    assert client.post(f"/api/intakes/{s2}/accept", json={"confirmed": True}).status_code == 200
    p2 = client.post(
        f"/api/intakes/{s2}/promote",
        json={"patient_name": "Raja", "existing_patient_id": patient_id_1},
    )
    assert p2.status_code == 200
    detail2 = p2.json()
    assert detail2["patient_id"] == patient_id_1
    assert len(detail2["versions"]) == 2
    latest_ver = detail2["versions"][0]
    assert latest_ver["version_number"] == 2
    assert "DOI 8 mm" in (latest_ver["case"].get("pathology_summary") or "")

    verified = run_store.require_intake_backed_case_version(patient_id_1, latest_ver["case_version_id"])
    assert verified["intake_session_id"] == s2

    patients = client.get("/api/patients").json()["patients"]
    assert len([p for p in patients if p["patient_id"] == patient_id_1]) == 1
    assert len(patients) == 1


def test_delete_all_patients_endpoint_clears_sqlite_and_returns_empty_list(tmp_path, monkeypatch) -> None:
    """DELETE /api/patients clears all patients/versions/runs/intakes cleanly and GET /api/patients returns []."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "delete_all_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    s1 = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    ).json()["session_id"]
    assert client.post(f"/api/intakes/{s1}/accept", json={"confirmed": True}).status_code == 200
    assert client.post(f"/api/intakes/{s1}/promote", json={"patient_name": "Raja"}).status_code == 200
    assert len(client.get("/api/patients").json()["patients"]) == 1

    del_res = client.delete("/api/patients")
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted_patients": 1, "status": "ok"}
    assert client.get("/api/patients").json()["patients"] == []


def test_delete_all_patients_ignores_stale_zombie_running_row_and_startup_reconciles(tmp_path, monkeypatch) -> None:
    """Stale SQLite status='running' rows without an active in-memory runner do not block DELETE /api/patients."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "zombie_running_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    s1 = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "Raja 38M Ca tongue",
                "age_years": 38,
                "sex_at_birth": "Male",
                "primary_site": "tongue",
                "histology": "Squamous cell carcinoma",
                "case_summary": "38-year-old male with Ca tongue SCC.",
            }
        },
    ).json()["session_id"]
    assert client.post(f"/api/intakes/{s1}/accept", json={"confirmed": True}).status_code == 200
    promote_res = client.post(f"/api/intakes/{s1}/promote", json={"patient_name": "Raja"})
    assert promote_res.status_code == 200
    promoted = promote_res.json()
    patient_id = promoted["patient_id"]
    case_version_id = promoted["versions"][0]["case_version_id"]

    now = run_store._now()
    with run_store._connect() as db:
        db.execute(
            """
            INSERT INTO simulation_runs (
                run_id, case_json, status, total_agents, patient_id, case_version_id, created_at, updated_at
            ) VALUES (?, ?, 'running', 45, ?, ?, ?, ?)
            """,
            ("zombie-run-1", "{}", patient_id, case_version_id, now, now),
        )

    assert run_store.reconcile_orphaned_running_runs() == 1
    with run_store._connect() as db:
        row = db.execute("SELECT status FROM simulation_runs WHERE run_id = 'zombie-run-1'").fetchone()
        assert row is not None and row["status"] == "stopped"

    with run_store._connect() as db:
        db.execute(
            """
            INSERT INTO simulation_runs (
                run_id, case_json, status, total_agents, patient_id, case_version_id, created_at, updated_at
            ) VALUES (?, ?, 'running', 45, ?, ?, ?, ?)
            """,
            ("zombie-run-2", "{}", patient_id, case_version_id, now, now),
        )

    del_res = client.delete("/api/patients")
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted_patients": 1, "status": "ok"}
    assert client.get("/api/patients").json()["patients"] == []


def test_parse_shorthand_name_and_histology() -> None:
    """'raja, 45/m, ca tongue, scc' parses patient_name='Raja', age=45, sex='Male', Oral Cavity, and SCC."""
    from app.services.intake.clinical_parser import parse_clinical_intake_text

    parsed = parse_clinical_intake_text("raja, 45/m, ca tongue, scc", use_llm=False)
    ef = parsed["extracted_fields"]
    assert ef.get("patient_name") == "Raja"
    assert ef.get("age_years") == 45
    assert ef.get("sex_at_birth") == "Male"
    assert "Oral Cavity" in (ef.get("primary_site") or "")
    assert ef.get("histology") == "Squamous cell carcinoma"


def test_ecog_reply_normalizes_and_advances_on_first_reply(tmp_path, monkeypatch) -> None:
    """Replying 'ecog 1' normalizes to 'ECOG 1' and immediately advances next_question on the first reply."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "ecog_first_reply.db")
    run_store.initialize_database()
    client = TestClient(app)

    sess = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "45/M • Oral Cavity (Tongue) SCC",
                "age_years": 45,
                "sex_at_birth": "Male",
                "primary_site": "Oral Cavity (Tongue)",
                "histology": "Squamous cell carcinoma",
                "case_summary": "raja, 45/m, ca tongue, scc",
            }
        },
    ).json()
    sid = sess["session_id"]
    first_q = sess["screening"]["next_question"]
    assert first_q["field_id"] == "performance_status"

    r1 = client.post(
        f"/api/intakes/{sid}/reply",
        json={
            "reply_text": "ecog 1",
            "active_domain": first_q["domain"],
            "active_field_id": first_q["field_id"],
        },
    )
    assert r1.status_code == 200
    body = r1.json()
    assert body["session"]["case"]["performance_status"] == "ECOG 1"
    assert body["extracted_updates"]["performance_status"] == "ECOG 1"
    assert body["extracted_updates"]["patient_name"] == "Raja"
    assert body["next_question"] is not None
    assert body["next_question"]["field_id"] != "performance_status"


def test_doi_reply_stores_context_never_repeats_and_keeps_grade_pending(tmp_path, monkeypatch) -> None:
    """Replying '10' to DOI stores 'DOI: 10 mm', never repeats DOI, and leaves Grade/PNI/LVI un-answered."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "doi_no_repeat.db")
    run_store.initialize_database()
    client = TestClient(app)

    sess = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "45/M • Oral Cavity (Tongue) SCC",
                "age_years": 45,
                "sex_at_birth": "Male",
                "primary_site": "Oral Cavity (Tongue)",
                "histology": "Squamous cell carcinoma",
                "performance_status": "ECOG 1",
                "case_summary": "raja, 45/m, ca tongue, scc",
            }
        },
    ).json()
    sid = sess["session_id"]
    doi_q = sess["screening"]["next_question"]
    assert "doi" in doi_q["question"].lower() or "depth of invasion" in doi_q["question"].lower()

    r1 = client.post(
        f"/api/intakes/{sid}/reply",
        json={
            "reply_text": "10",
            "active_domain": doi_q["domain"],
            "active_field_id": doi_q["field_id"],
        },
    )
    assert r1.status_code == 200
    body = r1.json()
    assert "DOI: 10 mm" in (body["session"]["case"].get("pathology_summary") or "")
    remaining_questions = body["session"]["screening"]["questions"]
    assert not any("depth of invasion" in q["question"].lower() for q in remaining_questions)
    assert any("grade" in q["question"].lower() or "perineural" in q["question"].lower() for q in remaining_questions)


def test_parse_intake_glottis_concatenated_tnm_imaging_comorbs_and_habits() -> None:
    """POST /api/cases/parse-intake extracts glottis, t2n0m0 -> Stage II, sentence-scoped imaging, comorbidities, and habits."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    raw = (
        "Ram, 54/m, smoker and alcoholic, t2dm and cad, case of ca glottis t2n0m0. "
        "Ct and vdl examination tell that the lesion is involving both vocal cords and supraglottic. "
        "Cxr normal. Ecog 2. Blood parameters normal."
    )
    res = client.post("/api/cases/parse-intake", json={"raw_text": raw, "use_llm": False})
    assert res.status_code == 200
    ef = res.json()["extracted_fields"]

    assert ef["patient_name"] == "Ram"
    assert ef["age_years"] == 54
    assert ef["sex_at_birth"] == "Male"
    assert ef["performance_status"] == "ECOG 2"
    assert "Glottis" in ef["primary_site"] and "Larynx" in ef["primary_site"]
    assert ef["clinical_t_stage"] == "cT2"
    assert ef["clinical_n_stage"] == "cN0"
    assert ef["clinical_m_stage"] == "cM0"
    assert ef["stage_group"] == "Stage II"
    assert not ef.get("histology")
    assert not ef.get("pathology_summary")

    imaging = ef["imaging_findings"]
    assert "vocal cords" in imaging.lower()
    assert "cxr normal" in imaging.lower()
    assert "ram, 54/m" not in imaging.lower()
    assert "smoker" not in imaging.lower()

    assert "T2DM" in ef["comorbidities"]
    assert "CAD / IHD" in ef["comorbidities"]
    assert "Tobacco Smoking (Cigarettes / Beedi)" in ef["personal_history"]
    assert "Alcohol Use" in ef["personal_history"]
    assert any("blood parameters normal" in item.lower() for item in ef["relevant_investigations"])


def test_airway_swallowing_reply_never_pollutes_pathology_summary(tmp_path, monkeypatch) -> None:
    """Answering an airway/swallowing INT-00 question updates clinical history and leaves pathology_summary empty."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "airway_guard_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    sess = client.post(
        "/api/intakes",
        json={
            "case": {
                "scenario_title": "54/M • Larynx (Glottis) • cT2 cN0 cM0 (Stage II)",
                "age_years": 54,
                "sex_at_birth": "Male",
                "primary_site": "Larynx (Glottis)",
                "clinical_t_stage": "cT2",
                "clinical_n_stage": "cN0",
                "clinical_m_stage": "cM0",
                "performance_status": "ECOG 2",
                "case_summary": "Ram, 54/m, ca glottis t2n0m0.",
            }
        },
    ).json()
    sid = sess["session_id"]

    # Even if active_field_id were mistakenly pathology_summary or relevant_investigations,
    # airway/swallowing functional status must route to case_summary and leave pathology_summary empty.
    r1 = client.post(
        f"/api/intakes/{sid}/reply",
        json={
            "reply_text": "Airway and swallowing adequate",
            "active_domain": "site_specific_history",
            "active_field_id": "pathology_summary",
        },
    )
    assert r1.status_code == 200
    body = r1.json()
    assert body["extracted_updates"].get("patient_name") == "Ram"
    assert body["session"].get("extracted_patient_name") == "Ram"
    case_out = body["session"]["case"]
    assert not case_out.get("pathology_summary")
    assert "airway and swallowing adequate" in (case_out.get("case_summary") or "").lower()

    assert client.post(f"/api/intakes/{sid}/accept", json={"confirmed": True}).status_code == 200
    prom = client.post(f"/api/intakes/{sid}/promote", json={"patient_name": "Ram"})
    assert prom.status_code == 200
    prom_data = prom.json()
    assert prom_data["patient_name"] == "Ram"
    latest_case = prom_data["versions"][0]["case"]
    assert not latest_case.get("pathology_summary")
    assert "airway and swallowing adequate" in (latest_case.get("case_summary") or "").lower()


def test_simulation_controller_enforces_single_concurrency_for_local_ollama(monkeypatch) -> None:
    """Local Ollama runs strictly clamp batch_concurrency=1 even when UI Settings requests 4x."""
    from app.services.simulation_controller import SimulationController
    from app.services.llm import settings_store

    monkeypatch.setattr(
        settings_store,
        "resolve_tier_route",
        lambda tier: {"provider": "ollama", "model": "qwen3.5:4b"},
    )
    ctrl = SimulationController()
    ctrl.configure_run("run-ollama-1", batch_concurrency=4)
    assert ctrl.get_batch_concurrency("run-ollama-1", fallback=4) == 1

    monkeypatch.setattr(
        settings_store,
        "resolve_tier_route",
        lambda tier: {"provider": "gemini", "model": "gemini-2.5-flash"},
    )
    ctrl.configure_run("run-cloud-1", batch_concurrency=4)
    assert ctrl.get_batch_concurrency("run-cloud-1", fallback=4) == 4


def test_ensure_ollama_running_probes_spawns_and_skips_remote(monkeypatch) -> None:
    """ensure_ollama_running skips spawn when reachable or remote, and spawns detached with shell=False when stopped."""
    import subprocess
    from app.services import ollama
    from app.services.llm import settings_store

    popen_calls: list[tuple[list[str], dict]] = []

    class _DummyProc:
        pass

    def _fake_popen(cmd, **kwargs):
        popen_calls.append((cmd, kwargs))
        return _DummyProc()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(ollama, "_find_ollama_binary", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(
        ollama,
        "resolve_tier_route",
        lambda tier: {"provider": "ollama", "base_url": "http://127.0.0.1:11434"},
    )

    # 1. Already running -> no Popen
    monkeypatch.setattr(ollama, "_probe_ollama_tags_sync", lambda url: True)
    res_up = ollama.ensure_ollama_running(allow_in_pytest=True)
    assert res_up == {"running": True, "started": False, "error": None}
    assert len(popen_calls) == 0

    # 2. Unreachable on 127.0.0.1 -> spawns [ollama_bin, "serve"] with shell=False once and waits for readiness
    probe_seq = iter([False, False, True])
    monkeypatch.setattr(ollama, "_probe_ollama_tags_sync", lambda url: next(probe_seq, True))
    res_spawn = ollama.ensure_ollama_running(timeout_s=2.0, allow_in_pytest=True)
    assert res_spawn == {"running": True, "started": True, "error": None}
    assert len(popen_calls) == 1
    assert popen_calls[0][0] == ["/usr/bin/ollama", "serve"]
    assert popen_calls[0][1]["shell"] is False

    # 3. Remote hostname -> never triggers local subprocess.Popen
    popen_calls.clear()
    monkeypatch.setattr(
        ollama,
        "resolve_tier_route",
        lambda tier: {"provider": "ollama", "base_url": "https://remote-ollama.example.com:11434"},
    )
    res_remote = ollama.ensure_ollama_running(allow_in_pytest=True)
    assert res_remote["skipped_remote"] is True
    assert len(popen_calls) == 0
    assert ollama.is_local_ollama_url("http://127.0.0.1:11434") is True
    assert ollama.is_local_ollama_url("http://localhost:11434") is True
    assert ollama.is_local_ollama_url("https://remote-ollama.example.com:11434") is False


def test_cors_allows_patch_preflight_on_intake_sync_form() -> None:
    """CORS preflight for PATCH /api/intakes/{id}/sync-form succeeds and exposes PATCH."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    res = client.options(
        "/api/intakes/test-session/sync-form",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert res.status_code == 200
    allow_methods = res.headers.get("access-control-allow-methods", "")
    assert "PATCH" in allow_methods


def test_llm_settings_rejects_ssrf_and_invalid_schemes(tmp_path, monkeypatch) -> None:
    """PUT /api/llm/settings blocks file:// and link-local metadata SSRF URLs while allowing 127.0.0.1."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "llm_ssrf_test.db")
    run_store.initialize_database()
    client = TestClient(app)

    bad_file = client.put(
        "/api/llm/settings",
        json={"providers": {"openai_compatible": {"base_url": "file:///etc/passwd"}}},
    )
    assert bad_file.status_code in (400, 422)

    bad_meta = client.put(
        "/api/llm/settings",
        json={"providers": {"openai_compatible": {"base_url": "http://169.254.169.254/latest/meta-data/"}}},
    )
    assert bad_meta.status_code in (400, 422)

    good_local = client.put(
        "/api/llm/settings",
        json={"providers": {"ollama": {"base_url": "http://127.0.0.1:11434"}}},
    )
    assert good_local.status_code == 200
    assert good_local.json()["providers"]["ollama"]["base_url"] == "http://127.0.0.1:11434"


def test_ensure_local_ollama_preflight_runs_without_nameerror(monkeypatch) -> None:
    """ensure_local_ollama_preflight() invokes ensure_ollama_running cleanly for local ollama."""
    import asyncio
    from app.services import ollama

    called: list[bool] = []
    monkeypatch.setattr(
        ollama,
        "resolve_tier_route",
        lambda tier: {"provider": "ollama", "base_url": "http://127.0.0.1:11434"},
    )
    monkeypatch.setattr(
        ollama,
        "ensure_ollama_running",
        lambda: called.append(True) or {"running": True, "started": False, "error": None},
    )
    asyncio.run(ollama.ensure_local_ollama_preflight())
    assert called == [True]


def test_evidence_resolve_batch_resolves_catalogue_and_sqlite_without_404(tmp_path, monkeypatch) -> None:
    """POST /api/evidence/resolve resolves SQLite + ReferenceCatalogue IDs in one 200 OK response."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import run_store
    from app.services.evidence.store import initialize_evidence_tables, seed_curated_landmark_trials

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "evidence_resolve_test.db")
    run_store.initialize_database()
    initialize_evidence_tables()
    seed_curated_landmark_trials()

    client = TestClient(app)
    res = client.post(
        "/api/evidence/resolve",
        json={"source_ids": ["PEREZ-BRADY-2026", "ASTRO-HN-2024", "RTOG-9111", "NONEXISTENT-XYZ"]},
    )
    assert res.status_code == 200
    body = res.json()
    items = body["items"]
    assert "RTOG-9111" in items
    assert "PEREZ-BRADY-2026" in items
    assert "ASTRO-HN-2024" in items
    assert items["PEREZ-BRADY-2026"]["title"]
    assert "NONEXISTENT-XYZ" in body["unresolved_ids"]










