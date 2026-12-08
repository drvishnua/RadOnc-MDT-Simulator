"""Append-only, hash-chained pre-MDT intake session persistence."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from app.services import run_store
from app.clinical_fields import (
    CLINICAL_FIELD_REGISTRY, CLINICAL_FIELD_REGISTRY_VERSION, require_supported_registry_version,
)
from app.schemas import SyntheticCase
from app.services.intake_screening import screen_case_intake

_ZERO_HASH = "0" * 64


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@contextmanager
def _connect():
    run_store.initialize_database()
    connection = sqlite3.connect(run_store.DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=30000")
    try:
        connection.execute("""
        CREATE TABLE IF NOT EXISTS intake_sessions (
            session_id TEXT PRIMARY KEY,
            current_case_json TEXT NOT NULL,
            current_case_sha256 TEXT NOT NULL,
            declined_domains_json TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('SCREENING', 'ACCEPTED_WITH_GAPS')),
            registry_version TEXT NOT NULL,
            event_count INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            accepted_at TEXT,
            patient_id TEXT,
            case_version_id TEXT
        )
        """)
        connection.execute("""
        CREATE TABLE IF NOT EXISTS intake_events (
            event_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            sequence_number INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            case_snapshot_json TEXT NOT NULL,
            case_snapshot_sha256 TEXT NOT NULL,
            previous_event_sha256 TEXT NOT NULL,
            event_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(session_id, sequence_number),
            FOREIGN KEY(session_id) REFERENCES intake_sessions(session_id) ON DELETE CASCADE
        )
        """)
        session_columns = {row["name"] for row in connection.execute("PRAGMA table_info(intake_sessions)")}
        if "patient_id" not in session_columns:
            connection.execute("ALTER TABLE intake_sessions ADD COLUMN patient_id TEXT")
        if "case_version_id" not in session_columns:
            connection.execute("ALTER TABLE intake_sessions ADD COLUMN case_version_id TEXT")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _event_hash(
    *, event_id: str, session_id: str, sequence_number: int, event_type: str,
    payload_json: str, case_snapshot_sha256: str, previous_event_sha256: str,
    created_at: str,
) -> str:
    return _digest(_canonical_json({
        "event_id": event_id,
        "session_id": session_id,
        "sequence_number": sequence_number,
        "event_type": event_type,
        "payload_json": payload_json,
        "case_snapshot_sha256": case_snapshot_sha256,
        "previous_event_sha256": previous_event_sha256,
        "created_at": created_at,
    }))


def _append_event(
    db: sqlite3.Connection, *, session_id: str, event_type: str,
    payload: dict[str, Any], case_json: str, case_sha256: str,
) -> dict[str, Any]:
    previous = db.execute(
        "SELECT sequence_number, event_sha256 FROM intake_events "
        "WHERE session_id = ? ORDER BY sequence_number DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    sequence = int(previous["sequence_number"]) + 1 if previous else 1
    previous_hash = str(previous["event_sha256"]) if previous else _ZERO_HASH
    event_id = str(uuid.uuid4())
    created_at = _now()
    payload_json = _canonical_json(payload)
    event_hash = _event_hash(
        event_id=event_id, session_id=session_id, sequence_number=sequence,
        event_type=event_type, payload_json=payload_json,
        case_snapshot_sha256=case_sha256,
        previous_event_sha256=previous_hash, created_at=created_at,
    )
    db.execute(
        """INSERT INTO intake_events
        (event_id, session_id, sequence_number, event_type, payload_json,
         case_snapshot_json, case_snapshot_sha256, previous_event_sha256,
         event_sha256, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, session_id, sequence, event_type, payload_json, case_json,
         case_sha256, previous_hash, event_hash, created_at),
    )
    return {
        "event_id": event_id, "sequence_number": sequence, "event_type": event_type,
        "payload": payload, "case_snapshot_sha256": case_sha256,
        "previous_event_sha256": previous_hash, "event_sha256": event_hash,
        "created_at": created_at,
    }


def create_intake_session(case: SyntheticCase) -> dict[str, Any]:
    case_json = case.model_dump_json(exclude_none=True)
    case_sha = _digest(case_json)
    session_id = str(uuid.uuid4())
    now = _now()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO intake_sessions
            (session_id, current_case_json, current_case_sha256, declined_domains_json,
             state, registry_version, event_count, created_at, updated_at)
            VALUES (?, ?, ?, '[]', 'SCREENING', ?, 0, ?, ?)""",
            (session_id, case_json, case_sha, CLINICAL_FIELD_REGISTRY_VERSION, now, now),
        )
        _append_event(
            db, session_id=session_id, event_type="CASE_CREATED",
            payload={"case_snapshot_sha256": case_sha,
                     "registry_version": CLINICAL_FIELD_REGISTRY_VERSION},
            case_json=case_json, case_sha256=case_sha,
        )
        db.execute(
            "UPDATE intake_sessions SET event_count = 1 WHERE session_id = ?",
            (session_id,),
        )
    return get_intake_session(session_id)


def _verified_events(db: sqlite3.Connection, session_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT * FROM intake_events WHERE session_id = ? ORDER BY sequence_number",
        (session_id,),
    ).fetchall()
    previous_hash = _ZERO_HASH
    events: list[dict[str, Any]] = []
    for expected_sequence, row in enumerate(rows, start=1):
        payload_json = str(row["payload_json"])
        expected_hash = _event_hash(
            event_id=row["event_id"], session_id=session_id,
            sequence_number=int(row["sequence_number"]), event_type=row["event_type"],
            payload_json=payload_json,
            case_snapshot_sha256=row["case_snapshot_sha256"],
            previous_event_sha256=row["previous_event_sha256"],
            created_at=row["created_at"],
        )
        snapshot = str(row["case_snapshot_json"])
        if (
            int(row["sequence_number"]) != expected_sequence
            or row["previous_event_sha256"] != previous_hash
            or _digest(snapshot) != row["case_snapshot_sha256"]
            or expected_hash != row["event_sha256"]
        ):
            raise ValueError("Intake event-chain or case-snapshot integrity verification failed.")
        previous_hash = expected_hash
        events.append({
            "event_id": row["event_id"],
            "sequence_number": expected_sequence,
            "event_type": row["event_type"],
            "payload": json.loads(payload_json),
            "case_snapshot_sha256": row["case_snapshot_sha256"],
            "previous_event_sha256": row["previous_event_sha256"],
            "event_sha256": expected_hash,
            "created_at": row["created_at"],
        })
    return events


def get_intake_session(session_id: str, *, use_llm_questions: bool = False) -> dict[str, Any]:
    with _connect() as db:
        session = db.execute(
            "SELECT * FROM intake_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise KeyError(session_id)
        events = _verified_events(db, session_id)
        if len(events) != int(session["event_count"]):
            raise ValueError("Intake session event count does not match its audit history.")
        case = SyntheticCase.model_validate(json.loads(session["current_case_json"]))
        if _digest(session["current_case_json"]) != session["current_case_sha256"]:
            raise ValueError("Current intake case snapshot hash verification failed.")
        declined = json.loads(session["declined_domains_json"])
        answered_question_keys = {
            str(ev["payload"]["question_key"])
            for ev in events
            if isinstance(ev.get("payload"), dict) and ev["payload"].get("question_key")
        }
        screening = screen_case_intake(
            case,
            declined_domains=declined,
            use_llm_questions=use_llm_questions,
            answered_question_keys=answered_question_keys,
        )
        from app.services.intake.clinical_parser import parse_clinical_intake_text

        parsed_summary = parse_clinical_intake_text(case.case_summary or "", use_llm=False)
        extracted_patient_name = (parsed_summary.get("extracted_fields") or {}).get("patient_name")
        return {
            "session_id": session_id,
            "state": session["state"],
            "registry_version": session["registry_version"],
            "case": case.model_dump(exclude_none=True),
            "extracted_patient_name": extracted_patient_name,
            "answered_question_keys": sorted(answered_question_keys),
            "case_snapshot_sha256": session["current_case_sha256"],
            "declined_domains": declined,
            "screening": screening,
            "events": events,
            "event_count": len(events),
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "accepted_at": session["accepted_at"],
            "patient_id": session["patient_id"],
            "case_version_id": session["case_version_id"],
        }


def record_intake_event(
    session_id: str, *, event_type: str, field_id: str | None = None,
    value: Any = None, domain: str | None = None, source_text: str | None = None,
    question_key: str | None = None, return_session: bool = True,
) -> dict[str, Any]:
    if event_type not in {"ANSWER", "CORRECTION", "DECLINE_DOMAIN", "QUESTION_ASKED"}:
        raise ValueError("Unsupported intake event type.")
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute(
            "SELECT * FROM intake_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise KeyError(session_id)
        if session["state"] != "SCREENING":
            raise ValueError("Accepted intake sessions are immutable; create a new case version to amend.")
        case_data = json.loads(session["current_case_json"])
        declined = set(json.loads(session["declined_domains_json"]))
        payload: dict[str, Any] = {"source_text": source_text}
        case_json = str(session["current_case_json"])
        case_sha = str(session["current_case_sha256"])

        if event_type in {"ANSWER", "CORRECTION"}:
            if not isinstance(field_id, str) or field_id not in CLINICAL_FIELD_REGISTRY:
                raise ValueError("A registered clinical field_id is required.")
            current_value = case_data.get(field_id)
            current_reported = current_value not in (None, "") and current_value != []
            if event_type == "ANSWER" and current_reported:
                raise ValueError("Field already has a value; use CORRECTION to preserve the change history.")
            if event_type == "CORRECTION" and not current_reported:
                raise ValueError("Cannot correct a field that has no previously recorded value.")
            before_sha = case_sha
            case_data[field_id] = value
            updated_case = SyntheticCase.model_validate(case_data)
            case_json = updated_case.model_dump_json(exclude_none=True)
            case_sha = _digest(case_json)
            payload.update({
                "field_id": field_id, "raw_value": value,
                "prior_case_snapshot_sha256": before_sha,
                "new_case_snapshot_sha256": case_sha,
            })
            if question_key:
                payload["question_key"] = question_key
        elif event_type == "DECLINE_DOMAIN":
            if not isinstance(domain, str) or not domain.strip():
                raise ValueError("A screening domain is required.")
            screening = screen_case_intake(SyntheticCase.model_validate(case_data))
            known_domains = {item["domain"] for item in screening["domains"]}
            if domain not in known_domains:
                raise ValueError("Unknown intake screening domain.")
            declined.add(domain)
            payload["domain"] = domain
            if question_key:
                payload["question_key"] = question_key
        else:
            if not isinstance(domain, str) or not domain.strip():
                raise ValueError("A screening domain is required.")
            screening = screen_case_intake(
                SyntheticCase.model_validate(case_data),
                declined_domains=sorted(declined),
            )
            question = next(
                (item["question"] for item in screening["questions"] if item["domain"] == domain),
                None,
            )
            if question is None and domain not in declined:
                dom_state = next(
                    (d for d in screening.get("domains") or [] if d.get("domain") == domain and d.get("status") == "NEEDS_REVIEW"),
                    None,
                )
                if dom_state is not None:
                    from app.services.intake_screening import _SCREENING_DOMAINS
                    question = next(
                        (s["question"] for s in _SCREENING_DOMAINS if s["domain"] == domain),
                        None,
                    )
            if question is None:
                raise ValueError("This domain has no outstanding question or has been declined.")
            prior_questions = db.execute(
                "SELECT payload_json FROM intake_events WHERE session_id = ? AND event_type = 'QUESTION_ASKED'",
                (session_id,),
            ).fetchall()
            if any(json.loads(row["payload_json"]).get("domain") == domain for row in prior_questions):
                raise ValueError("A question for this domain has already been recorded.")
            payload.update({"domain": domain, "question": question})

        declined_json = _canonical_json(sorted(declined))
        event = _append_event(
            db, session_id=session_id, event_type=event_type, payload=payload,
            case_json=case_json, case_sha256=case_sha,
        )
        db.execute(
            """UPDATE intake_sessions SET current_case_json = ?, current_case_sha256 = ?,
            declined_domains_json = ?, event_count = event_count + 1, updated_at = ?
            WHERE session_id = ?""",
            (case_json, case_sha, declined_json, _now(), session_id),
        )
    if not return_session:
        return {"session_id": session_id, "event": event}
    return get_intake_session(session_id)


def accept_intake_with_gaps(session_id: str, *, confirmed: bool) -> dict[str, Any]:
    if confirmed is not True:
        raise ValueError("Explicit confirmation is required to accept an intake with outstanding gaps.")
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute(
            "SELECT * FROM intake_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise KeyError(session_id)
        if session["state"] != "SCREENING":
            raise ValueError("Intake session has already been accepted.")
        case_json = str(session["current_case_json"])
        case_sha = str(session["current_case_sha256"])
        declined = json.loads(session["declined_domains_json"])
        case = SyntheticCase.model_validate(json.loads(case_json))
        screening = screen_case_intake(
            case, declined_domains=declined, use_llm_questions=False
        )
        _append_event(
            db, session_id=session_id, event_type="ACCEPTED_WITH_GAPS",
            payload={
                "explicit_user_confirmation": True,
                "remaining_gap_count": len(screening["gaps"]),
                "case_snapshot_sha256": case_sha,
            },
            case_json=case_json, case_sha256=case_sha,
        )
        db.execute(
            """UPDATE intake_sessions SET state = 'ACCEPTED_WITH_GAPS',
            event_count = event_count + 1, accepted_at = ?, updated_at = ?
            WHERE session_id = ?""",
            (_now(), _now(), session_id),
        )
    return get_intake_session(session_id)


def promote_accepted_intake_to_patient(
    session_id: str, *, patient_name: str, patient_id: str | None = None,
) -> dict[str, Any]:
    """Atomically create a patient/version linked to the accepted intake audit chain."""
    if not isinstance(patient_name, str) or len(patient_name.strip()) < 2:
        raise ValueError("A fictional training display name of at least two characters is required.")
    patient_name = patient_name.strip()
    new_patient = patient_id is None
    patient_id = patient_id or str(uuid.uuid4())
    case_version_id = str(uuid.uuid4())
    now = _now()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute(
            "SELECT * FROM intake_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise KeyError(session_id)
        if session["state"] != "ACCEPTED_WITH_GAPS":
            raise ValueError("Only an explicitly accepted intake can be promoted to a patient case version.")
        if session["patient_id"] or session["case_version_id"]:
            raise ValueError("This accepted intake has already been promoted; retrieve its linked patient record.")
        require_supported_registry_version(session["registry_version"])
        case_json = str(session["current_case_json"])
        case_sha = str(session["current_case_sha256"])
        if _digest(case_json) != case_sha:
            raise ValueError("Accepted intake case snapshot hash verification failed.")
        SyntheticCase.model_validate(json.loads(case_json))
        events = _verified_events(db, session_id)
        if len(events) != int(session["event_count"]) or not events:
            raise ValueError("Accepted intake audit history is incomplete.")
        if events[-1]["event_type"] != "ACCEPTED_WITH_GAPS":
            raise ValueError("Accepted intake has no terminal acceptance event.")

        if new_patient:
            version_number = 1
            db.execute(
                "INSERT INTO synthetic_patients(patient_id, patient_name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (patient_id, patient_name, now, now),
            )
            db.execute(
                "INSERT INTO patient_registry_numbers(patient_id, created_at) VALUES (?, ?)",
                (patient_id, now),
            )
        else:
            patient = db.execute(
                "SELECT patient_id FROM synthetic_patients WHERE patient_id = ?", (patient_id,)
            ).fetchone()
            if patient is None:
                raise KeyError(patient_id)
            version_number = int(db.execute(
                "SELECT COALESCE(MAX(version_number), 0) + 1 AS next_version "
                "FROM patient_case_versions WHERE patient_id = ?", (patient_id,)
            ).fetchone()["next_version"])
            db.execute(
                "UPDATE synthetic_patients SET patient_name = ?, updated_at = ? WHERE patient_id = ?",
                (patient_name, now, patient_id),
            )
        promotion_event = _append_event(
            db, session_id=session_id, event_type="PROMOTED_TO_PATIENT_VERSION",
            payload={
                "patient_id": patient_id,
                "case_version_id": case_version_id,
                "case_snapshot_sha256": case_sha,
                "registry_version": session["registry_version"],
            },
            case_json=case_json, case_sha256=case_sha,
        )
        db.execute(
            """INSERT INTO patient_case_versions
            (case_version_id, patient_id, patient_name, version_number, case_json,
             case_snapshot_sha256, created_at, clinical_field_registry_version,
             intake_session_id, intake_event_chain_sha256)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                case_version_id, patient_id, patient_name, version_number, case_json, case_sha, now,
                session["registry_version"], session_id, promotion_event["event_sha256"],
            ),
        )
        db.execute(
            """UPDATE intake_sessions SET patient_id = ?, case_version_id = ?,
            event_count = event_count + 1, updated_at = ? WHERE session_id = ?""",
            (patient_id, case_version_id, now, session_id),
        )
    return run_store.get_patient(patient_id)


def sync_intake_session_form(session_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    """Merge live Page 2 form updates into an active intake session via hash-chained events."""
    from app.services.staging.clinical_normalizer import normalize_tnm_component

    alias_map = {
        "t_stage": "clinical_t_stage",
        "n_stage": "clinical_n_stage",
        "m_stage": "clinical_m_stage",
        "comorbidities": "relevant_comorbidities",
        "staging_imaging": "imaging_summary",
        "personal_history": "social_context",
    }
    list_fields = {
        "relevant_comorbidities",
        "prior_treatment",
        "patient_goals",
        "social_context",
        "relevant_investigations",
        "current_medications",
        "known_allergies",
    }
    tnm_fields = {
        "clinical_t_stage": "T",
        "clinical_n_stage": "N",
        "clinical_m_stage": "M",
    }
    field_domain_map = {
        "age_years": "patient_and_disease",
        "sex_at_birth": "patient_and_disease",
        "primary_site": "patient_and_disease",
        "histology": "patient_and_disease",
        "performance_status": "performance_and_function",
        "performance_status_scale": "performance_and_function",
        "social_context": "performance_and_function",
        "relevant_comorbidities": "comorbidity_and_medications",
        "current_medications": "comorbidity_and_medications",
        "known_allergies": "comorbidity_and_medications",
        "prior_treatment": "treatment_history",
        "patient_goals": "patient_preferences",
        "patient_willingness": "treatment_willingness",
        "clinical_t_stage": "staging_and_investigations",
        "clinical_n_stage": "staging_and_investigations",
        "clinical_m_stage": "staging_and_investigations",
        "stage_group": "staging_and_investigations",
        "imaging_summary": "staging_and_investigations",
        "pathology_summary": "staging_and_investigations",
        "relevant_investigations": "staging_and_investigations",
    }

    session = get_intake_session(session_id)
    current_case = session.get("case") or {}
    applied_fields: list[str] = []

    raw_updates = updates.get("case") if isinstance(updates.get("case"), dict) else updates
    for raw_k, raw_v in (raw_updates or {}).items():
        field_id = alias_map.get(str(raw_k), str(raw_k))
        if field_id not in CLINICAL_FIELD_REGISTRY or raw_v is None:
            continue
        if field_id in list_fields:
            if isinstance(raw_v, str):
                val: Any = [s.strip() for s in raw_v.replace("\n", ",").split(",") if s.strip()]
            elif isinstance(raw_v, list):
                val = [str(x).strip() for x in raw_v if str(x or "").strip()]
            else:
                continue
            if not val:
                continue
        elif field_id in tnm_fields:
            val = normalize_tnm_component(str(raw_v), tnm_fields[field_id])
            if not val:
                continue
        elif field_id == "age_years":
            try:
                val = int(raw_v)
            except (TypeError, ValueError):
                continue
        else:
            val = str(raw_v).strip()
            if not val:
                continue

        existing = current_case.get(field_id)
        if existing == val:
            continue
        ev_type = "CORRECTION" if (existing not in (None, "") and existing != []) else "ANSWER"
        record_intake_event(
            session_id,
            event_type=ev_type,
            field_id=field_id,
            value=val,
            domain=field_domain_map.get(field_id, "patient_and_disease"),
            source_text="form_sync",
            return_session=False,
        )
        current_case[field_id] = val
        applied_fields.append(field_id)

    session = get_intake_session(session_id)

    screening = session.get("screening") or {}
    return {
        "session": session,
        "applied_fields": applied_fields,
        "next_question": screening.get("next_question"),
        "intake_readiness_score": screening.get("intake_readiness_score"),
    }

