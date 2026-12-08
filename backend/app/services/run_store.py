"""SQLite-backed persistence for resumable independent agent runs."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from app.agents.catalog import AGENT_PROFILES, COORDINATOR_PROFILE, PARTICIPATING_AGENT_PROFILES
from app.clinical_fields import CLINICAL_FIELD_REGISTRY_VERSION, require_supported_registry_version
from app.config import RADONC_DATA_DIR, RADONC_LEGACY_DB_PATH
from app.schemas import SyntheticCase

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"
DATA_DIR = Path(RADONC_DATA_DIR or str(DEFAULT_DATA_DIR)).expanduser().resolve()
DB_PATH = DATA_DIR / "simulation_runs.sqlite3"
LEGACY_DB_PATH = Path(RADONC_LEGACY_DB_PATH).expanduser().resolve() if RADONC_LEGACY_DB_PATH else None


def _migrate_legacy_database_if_needed() -> bool:
    """Copy an explicitly selected legacy SQLite database without altering its source."""
    if LEGACY_DB_PATH is None or not LEGACY_DB_PATH.is_file():
        return False
    if DB_PATH.exists() or LEGACY_DB_PATH == DB_PATH:
        return False

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = DB_PATH.with_name(
        f".{DB_PATH.name}.{uuid.uuid4().hex}.migration"
    )
    source = sqlite3.connect(LEGACY_DB_PATH, timeout=30)
    try:
        source_check = source.execute("PRAGMA integrity_check").fetchone()
        if not source_check or source_check[0] != "ok":
            raise sqlite3.DatabaseError("Legacy database failed SQLite integrity_check.")
        destination = sqlite3.connect(temporary_path, timeout=30)
        try:
            source.backup(destination)
            destination_check = destination.execute("PRAGMA integrity_check").fetchone()
            if not destination_check or destination_check[0] != "ok":
                raise sqlite3.DatabaseError("Migrated database failed SQLite integrity_check.")
        finally:
            destination.close()
    finally:
        source.close()

    try:
        # Never replace an existing destination. If another process created it
        # during the backup, retain both files and let the existing destination win.
        if DB_PATH.exists():
            return False
        try:
            temporary_path.replace(DB_PATH)
            return True
        except (PermissionError, FileExistsError):
            if DB_PATH.exists():
                return False
            raise
    finally:
        temporary_path.unlink(missing_ok=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect():
    """Open a short-lived SQLite connection and always close it."""
    _migrate_legacy_database_if_needed()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=30000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with _connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS simulation_runs (
                run_id TEXT PRIMARY KEY,
                case_json TEXT NOT NULL,
                status TEXT NOT NULL,
                total_agents INTEGER NOT NULL,
                current_agent_id TEXT,
                patient_id TEXT,
                case_version_id TEXT,
                case_version_number INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                mdt_finished_at TEXT,
                clinical_field_registry_version TEXT NOT NULL DEFAULT 'legacy-unversioned'
            );

            CREATE TABLE IF NOT EXISTS synthetic_patients (
                patient_id TEXT PRIMARY KEY,
                patient_name TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            -- Keep allocations after deletion; training IDs are never reissued.
            CREATE TABLE IF NOT EXISTS patient_registry_numbers (
                registry_number INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS patient_case_versions (
                case_version_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                patient_name TEXT,
                version_number INTEGER NOT NULL CHECK(version_number > 0),
                case_json TEXT NOT NULL,
                case_snapshot_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                clinical_field_registry_version TEXT NOT NULL DEFAULT 'legacy-unversioned',
                intake_session_id TEXT,
                intake_event_chain_sha256 TEXT,
                UNIQUE(patient_id, version_number),
                FOREIGN KEY (patient_id) REFERENCES synthetic_patients(patient_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS patient_case_assessments (
                assessment_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                case_version_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                assessment_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES synthetic_patients(patient_id) ON DELETE CASCADE,
                FOREIGN KEY (case_version_id) REFERENCES patient_case_versions(case_version_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS agent_run_results (
                run_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                category_label TEXT NOT NULL,
                status TEXT NOT NULL,
                assessment_json TEXT,
                error_message TEXT,
                started_at TEXT,
                completed_at TEXT,
                duration_seconds REAL,
                PRIMARY KEY (run_id, agent_id),
                FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_run_results_run_status
            ON agent_run_results(run_id, status);

            CREATE INDEX IF NOT EXISTS idx_patient_case_versions_patient
            ON patient_case_versions(patient_id, version_number DESC);
            CREATE INDEX IF NOT EXISTS idx_patient_assessments_version
            ON patient_case_assessments(case_version_id, created_at DESC);
            """
        )
        # Additive migration for agent_run_results telemetry fields.
        agent_run_columns = {row["name"] for row in db.execute("PRAGMA table_info(agent_run_results)")}
        for column, sql_type in (
            ("prompt_tokens", "INTEGER"),
            ("output_tokens", "INTEGER"),
            ("tokens_per_second", "REAL"),
            ("retries", "INTEGER DEFAULT 0"),
            ("schema_failures", "INTEGER DEFAULT 0"),
        ):
            if column not in agent_run_columns:
                db.execute(f"ALTER TABLE agent_run_results ADD COLUMN {column} {sql_type}")
        # Additive migration for databases created before patient-linked simulations.
        run_columns = {row["name"] for row in db.execute("PRAGMA table_info(simulation_runs)")}
        for column, sql_type in (
            ("patient_id", "TEXT"),
            ("case_version_id", "TEXT"),
            ("case_version_number", "INTEGER"),
            ("mdt_finished_at", "TEXT"),
            ("clinical_field_registry_version", "TEXT NOT NULL DEFAULT 'legacy-unversioned'"),
        ):
            if column not in run_columns:
                db.execute(f"ALTER TABLE simulation_runs ADD COLUMN {column} {sql_type}")
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_simulation_runs_patient "
            "ON simulation_runs(patient_id, created_at DESC)"
        )
        patient_columns = {row["name"] for row in db.execute("PRAGMA table_info(synthetic_patients)")}
        if "patient_name" not in patient_columns:
            db.execute("ALTER TABLE synthetic_patients ADD COLUMN patient_name TEXT")
        version_columns = {row["name"] for row in db.execute("PRAGMA table_info(patient_case_versions)")}
        if "patient_name" not in version_columns:
            db.execute("ALTER TABLE patient_case_versions ADD COLUMN patient_name TEXT")
        if "clinical_field_registry_version" not in version_columns:
            db.execute("ALTER TABLE patient_case_versions ADD COLUMN clinical_field_registry_version TEXT NOT NULL DEFAULT 'legacy-unversioned'")
        if "intake_session_id" not in version_columns:
            db.execute("ALTER TABLE patient_case_versions ADD COLUMN intake_session_id TEXT")
        if "intake_event_chain_sha256" not in version_columns:
            db.execute("ALTER TABLE patient_case_versions ADD COLUMN intake_event_chain_sha256 TEXT")
        # Only insert genuinely missing allocations: INSERT OR IGNORE would still
        # advance SQLite AUTOINCREMENT for conflicts on every initialization.
        db.execute(
            """INSERT INTO patient_registry_numbers(patient_id, created_at)
            SELECT p.patient_id, p.created_at FROM synthetic_patients AS p
            WHERE NOT EXISTS (
                SELECT 1 FROM patient_registry_numbers AS n WHERE n.patient_id = p.patient_id
            ) ORDER BY p.created_at, p.patient_id"""
        )
        # Migrate names written into case JSON by the short-lived earlier schema.
        legacy_profiles = db.execute(
            """SELECT p.patient_id, p.patient_name, v.case_json
            FROM synthetic_patients AS p
            LEFT JOIN patient_case_versions AS v ON v.case_version_id = (
                SELECT latest.case_version_id FROM patient_case_versions AS latest
                WHERE latest.patient_id = p.patient_id
                ORDER BY latest.version_number DESC LIMIT 1
            )"""
        ).fetchall()
        for profile in legacy_profiles:
            if not profile["patient_name"] and profile["case_json"]:
                legacy_case = json.loads(profile["case_json"])
                legacy_name = legacy_case.get("patient_name")
                if isinstance(legacy_name, str) and legacy_name.strip():
                    db.execute(
                        "UPDATE synthetic_patients SET patient_name = ? WHERE patient_id = ?",
                        (legacy_name.strip(), profile["patient_id"]),
                    )

        # Backfill version-specific display names without changing the original
        # case JSON or its hash. Embedded legacy names are the strongest source;
        # versions without one receive the current registry name as best available.
        version_profiles = db.execute(
            """SELECT v.case_version_id, v.case_json, p.patient_name AS registry_name
            FROM patient_case_versions AS v
            JOIN synthetic_patients AS p ON p.patient_id = v.patient_id
            WHERE v.patient_name IS NULL OR TRIM(v.patient_name) = ''"""
        ).fetchall()
        for version in version_profiles:
            version_case = json.loads(version["case_json"])
            embedded_name = version_case.get("patient_name")
            version_name = (
                embedded_name.strip()
                if isinstance(embedded_name, str) and embedded_name.strip()
                else (version["registry_name"] or "").strip()
            )
            if version_name:
                db.execute(
                    "UPDATE patient_case_versions SET patient_name = ? WHERE case_version_id = ?",
                    (version_name, version["case_version_id"]),
                )
        sim_cols = {
            r["name"] for r in db.execute("PRAGMA table_info(simulation_runs)").fetchall()
        }
        if "pre_mdt_staging_json" not in sim_cols:
            db.execute("ALTER TABLE simulation_runs ADD COLUMN pre_mdt_staging_json TEXT")


def _case_json_and_hash(case: SyntheticCase) -> tuple[str, str]:
    case_json = case.model_dump_json(exclude_none=True)
    return case_json, hashlib.sha256(case_json.encode("utf-8")).hexdigest()


def create_patient(patient_name: str, case: SyntheticCase) -> dict[str, Any]:
    """Create a fictional training patient and immutable case version 1 atomically."""
    initialize_database()
    patient_id = str(uuid.uuid4())
    case_version_id = str(uuid.uuid4())
    now = _now()
    case_json, digest = _case_json_and_hash(case)
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO synthetic_patients(patient_id, patient_name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (patient_id, patient_name, now, now),
        )
        db.execute(
            "INSERT INTO patient_registry_numbers(patient_id, created_at) VALUES (?, ?)",
            (patient_id, now),
        )
        db.execute(
            """INSERT INTO patient_case_versions
            (case_version_id, patient_id, patient_name, version_number, case_json, case_snapshot_sha256, created_at, clinical_field_registry_version)
            VALUES (?, ?, ?, 1, ?, ?, ?, ?)""",
            (case_version_id, patient_id, patient_name, case_json, digest, now, CLINICAL_FIELD_REGISTRY_VERSION),
        )
    return get_patient(patient_id)


def create_case_version(patient_id: str, patient_name: str, case: SyntheticCase) -> dict[str, Any]:
    """Update registry name and append an immutable case version atomically."""
    initialize_database()
    case_version_id = str(uuid.uuid4())
    now = _now()
    case_json, digest = _case_json_and_hash(case)
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        patient = db.execute(
            "SELECT patient_id FROM synthetic_patients WHERE patient_id = ?", (patient_id,)
        ).fetchone()
        if patient is None:
            raise KeyError(patient_id)
        version_number = db.execute(
            "SELECT COALESCE(MAX(version_number), 0) + 1 AS next_version "
            "FROM patient_case_versions WHERE patient_id = ?", (patient_id,)
        ).fetchone()["next_version"]
        db.execute(
            """INSERT INTO patient_case_versions
            (case_version_id, patient_id, patient_name, version_number, case_json, case_snapshot_sha256, created_at, clinical_field_registry_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (case_version_id, patient_id, patient_name, version_number, case_json, digest, now, CLINICAL_FIELD_REGISTRY_VERSION),
        )
        db.execute(
            "UPDATE synthetic_patients SET patient_name = ?, updated_at = ? WHERE patient_id = ?",
            (patient_name, now, patient_id),
        )
    return get_patient(patient_id)


def _version_record(row: sqlite3.Row) -> dict[str, Any]:
    case_json = str(row["case_json"])
    digest = hashlib.sha256(case_json.encode("utf-8")).hexdigest()
    if digest != row["case_snapshot_sha256"]:
        raise ValueError("Saved case-version hash verification failed.")
    case_data = json.loads(case_json)
    # Earlier registry prototype versions embedded the display name in the case JSON.
    # Keep its original bytes/hash for audit, but exclude the name from all agent payloads.
    case_data.pop("patient_name", None)
    case = SyntheticCase.model_validate(case_data)
    return {
        "case_version_id": row["case_version_id"],
        "patient_id": row["patient_id"],
        "patient_name": row["patient_name"],
        "version_number": row["version_number"],
        "case_snapshot_sha256": digest,
        "created_at": row["created_at"],
        "clinical_field_registry_version": row["clinical_field_registry_version"],
        "intake_session_id": row["intake_session_id"],
        "intake_event_chain_sha256": row["intake_event_chain_sha256"],
        "intake_backed": bool(row["intake_session_id"] and row["intake_event_chain_sha256"]),
        "case": case.model_dump(exclude_none=True),
    }


def get_patient_case_version(patient_id: str, case_version_id: str) -> dict[str, Any]:
    initialize_database()
    with _connect() as db:
        row = db.execute(
            """SELECT * FROM patient_case_versions
            WHERE patient_id = ? AND case_version_id = ?""",
            (patient_id, case_version_id),
        ).fetchone()
    if row is None:
        raise KeyError((patient_id, case_version_id))
    return _version_record(row)


def get_patient(patient_id: str) -> dict[str, Any]:
    initialize_database()
    with _connect() as db:
        patient = db.execute(
            "SELECT * FROM synthetic_patients WHERE patient_id = ?", (patient_id,)
        ).fetchone()
        if patient is None:
            raise KeyError(patient_id)
        registry_row = db.execute(
            "SELECT registry_number FROM patient_registry_numbers WHERE patient_id = ?",
            (patient_id,),
        ).fetchone()
        version_rows = db.execute(
            "SELECT * FROM patient_case_versions WHERE patient_id = ? ORDER BY version_number DESC",
            (patient_id,),
        ).fetchall()
        run_ids = [row["run_id"] for row in db.execute(
            "SELECT run_id FROM simulation_runs WHERE patient_id = ? ORDER BY created_at DESC",
            (patient_id,),
        ).fetchall()]
    return {
        "patient_id": patient["patient_id"],
        "patient_identifier": f"RAD-{int(registry_row['registry_number']):06d}" if registry_row else None,
        "patient_name": patient["patient_name"],
        "created_at": patient["created_at"],
        "updated_at": patient["updated_at"],
        "versions": [_version_record(row) for row in version_rows],
        "runs": [get_run(run_id) for run_id in run_ids],
    }


def list_patients() -> list[dict[str, Any]]:
    initialize_database()
    with _connect() as db:
        patient_rows = db.execute(
            """
            SELECT p.patient_id, p.patient_name, p.created_at, p.updated_at, r.registry_number
            FROM synthetic_patients p
            LEFT JOIN patient_registry_numbers r ON r.patient_id = p.patient_id
            ORDER BY p.updated_at DESC, p.patient_id
            """
        ).fetchall()
        version_counts = {
            row["patient_id"]: row["version_count"]
            for row in db.execute(
                "SELECT patient_id, COUNT(*) AS version_count FROM patient_case_versions GROUP BY patient_id"
            ).fetchall()
        }
        latest_version_rows = {
            row["patient_id"]: row
            for row in db.execute(
                """
                SELECT v.*
                FROM patient_case_versions v
                JOIN (
                    SELECT patient_id, MAX(version_number) AS max_version
                    FROM patient_case_versions
                    GROUP BY patient_id
                ) latest ON latest.patient_id = v.patient_id AND latest.max_version = v.version_number
                """
            ).fetchall()
        }
        run_counts = {
            row["patient_id"]: row["simulation_count"]
            for row in db.execute(
                "SELECT patient_id, COUNT(*) AS simulation_count FROM simulation_runs WHERE patient_id IS NOT NULL GROUP BY patient_id"
            ).fetchall()
        }
        latest_run_statuses = {
            row["patient_id"]: row["status"]
            for row in db.execute(
                """
                SELECT s.patient_id, s.status
                FROM simulation_runs s
                JOIN (
                    SELECT patient_id, MAX(created_at) AS max_created
                    FROM simulation_runs
                    WHERE patient_id IS NOT NULL
                    GROUP BY patient_id
                ) latest ON latest.patient_id = s.patient_id AND latest.max_created = s.created_at
                """
            ).fetchall()
        }

    patients: list[dict[str, Any]] = []
    for patient in patient_rows:
        patient_id = patient["patient_id"]
        latest_row = latest_version_rows.get(patient_id)
        latest = _version_record(latest_row) if latest_row is not None else None
        reg_num = patient["registry_number"]
        sim_count = run_counts.get(patient_id, 0)
        latest_status = (
            latest_run_statuses.get(patient_id) or "running"
            if sim_count > 0
            else "pre_mdt_saved"
        )
        patients.append({
            "patient_id": patient_id,
            "patient_identifier": f"RAD-{int(reg_num):06d}" if reg_num is not None else None,
            "patient_name": patient["patient_name"],
            "age_years": latest["case"].get("age_years") if latest else None,
            "stage_group": latest["case"].get("stage_group") if latest else None,
            "created_at": patient["created_at"],
            "updated_at": patient["updated_at"],
            "version_count": version_counts.get(patient_id, 0),
            "simulation_count": sim_count,
            "pre_mdt_saved": latest is not None,
            "latest_run_status": latest_status,
            "latest_case_version_id": latest["case_version_id"] if latest else None,
            "latest_version_number": latest["version_number"] if latest else None,
            "scenario_title": latest["case"]["scenario_title"] if latest else "No saved case",
            "case_snapshot": latest["case"] if latest else None,
        })
    return patients


def delete_patient(patient_id: str) -> None:
    """Delete a training record and linked simulation outputs; never recycle its serial."""
    initialize_database()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT patient_id FROM synthetic_patients WHERE patient_id = ?", (patient_id,)
        ).fetchone()
        if existing is None:
            raise KeyError(patient_id)
        db.execute("DELETE FROM simulation_runs WHERE patient_id = ?", (patient_id,))
        db.execute("DELETE FROM synthetic_patients WHERE patient_id = ?", (patient_id,))


def reconcile_orphaned_running_runs() -> int:
    """Mark any simulation runs stuck in running/queued as stopped on startup."""
    initialize_database()
    now = _now()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            """
            UPDATE simulation_runs
            SET status = 'stopped', updated_at = ?
            WHERE status IN ('running', 'queued')
            """,
            (now,),
        )
        return int(cursor.rowcount or 0)


def delete_all_patients(allow_stale_running: bool = False) -> int:
    """Delete all training patients, versions, runs, and intake sessions in FK-safe order."""
    initialize_database()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not allow_stale_running:
            active_row = db.execute(
                "SELECT COUNT(*) AS cnt FROM simulation_runs WHERE status IN ('running', 'queued')"
            ).fetchone()
            if active_row and int(active_row["cnt"]) > 0:
                raise RuntimeError("Stop the active MDT run before deleting all cases.")
        count_row = db.execute("SELECT COUNT(*) AS cnt FROM synthetic_patients").fetchone()
        deleted_count = int(count_row["cnt"]) if count_row else 0
        existing_tables = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        if "intake_events" in existing_tables:
            db.execute("DELETE FROM intake_events")
        if "intake_sessions" in existing_tables:
            db.execute("DELETE FROM intake_sessions")
        db.execute("DELETE FROM simulation_runs")
        if "patient_case_versions" in existing_tables:
            db.execute("DELETE FROM patient_case_versions")
        if "patient_registry_numbers" in existing_tables:
            db.execute("DELETE FROM patient_registry_numbers")
        db.execute("DELETE FROM synthetic_patients")
        return deleted_count


def require_intake_backed_case_version(patient_id: str, case_version_id: str) -> dict[str, Any]:
    """Require a hash-verified accepted intake as the source of every saved-case R1 run."""
    version = get_patient_case_version(patient_id, case_version_id)
    if not version.get("intake_session_id") or not version.get("intake_event_chain_sha256"):
        raise ValueError(
            "This case version has no accepted intake provenance. Complete and accept a pre-MDT intake, then promote it to a patient case version before starting R1."
        )
    from app.services.intake_store import get_intake_session

    session = get_intake_session(version["intake_session_id"])
    events = session["events"]
    if (
        session["state"] != "ACCEPTED_WITH_GAPS"
        or session.get("patient_id") != patient_id
        or session.get("case_version_id") != case_version_id
        or session["case_snapshot_sha256"] != version["case_snapshot_sha256"]
        or not events
        or events[-1]["event_sha256"] != version["intake_event_chain_sha256"]
        or events[-1]["event_type"] != "PROMOTED_TO_PATIENT_VERSION"
        or events[-1]["payload"].get("patient_id") != patient_id
        or events[-1]["payload"].get("case_version_id") != case_version_id
        or events[-1]["payload"].get("case_snapshot_sha256") != version["case_snapshot_sha256"]
        or events[-1]["payload"].get("registry_version") != version["clinical_field_registry_version"]
    ):
        raise ValueError("Accepted intake provenance does not match this immutable patient case version.")
    return version


def create_run_for_case_version(patient_id: str, case_version_id: str) -> dict[str, Any]:
    """Create a run only from an accepted-intake-backed immutable case version."""
    version = get_patient_case_version(patient_id, case_version_id)
    require_supported_registry_version(version["clinical_field_registry_version"])
    version = require_intake_backed_case_version(patient_id, case_version_id)
    case = SyntheticCase.model_validate(version["case"])
    return create_run(
        case,
        patient_id=patient_id,
        case_version_id=case_version_id,
        case_version_number=version["version_number"],
        clinical_field_registry_version=version["clinical_field_registry_version"],
    )


def save_patient_assessment(
    patient_id: str, case_version_id: str, agent_id: str, round_number: int,
    assessment_json: str,
) -> dict[str, Any]:
    get_patient_case_version(patient_id, case_version_id)
    record_id = str(uuid.uuid4())
    created_at = _now()
    with _connect() as db:
        db.execute(
            """INSERT INTO patient_case_assessments
            (assessment_id, patient_id, case_version_id, agent_id, round_number, assessment_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (record_id, patient_id, case_version_id, agent_id, round_number, assessment_json, created_at),
        )
    return {
        "assessment_id": record_id, "patient_id": patient_id,
        "case_version_id": case_version_id, "agent_id": agent_id,
        "round_number": round_number, "created_at": created_at,
        "assessment": json.loads(assessment_json),
    }


def list_patient_assessments(patient_id: str, case_version_id: str) -> list[dict[str, Any]]:
    get_patient_case_version(patient_id, case_version_id)
    with _connect() as db:
        rows = db.execute(
            """SELECT * FROM patient_case_assessments
            WHERE patient_id = ? AND case_version_id = ? ORDER BY created_at DESC, rowid DESC""",
            (patient_id, case_version_id),
        ).fetchall()
    return [{
        "assessment_id": row["assessment_id"], "patient_id": row["patient_id"],
        "case_version_id": row["case_version_id"], "agent_id": row["agent_id"],
        "round_number": row["round_number"], "created_at": row["created_at"],
        "assessment": json.loads(row["assessment_json"]),
    } for row in rows]


def create_run(case: SyntheticCase, *, patient_id: str | None = None,
               case_version_id: str | None = None,
               case_version_number: int | None = None,
               clinical_field_registry_version: str = CLINICAL_FIELD_REGISTRY_VERSION) -> dict[str, Any]:
    initialize_database()
    run_id = str(uuid.uuid4())
    now = _now()
    case_json, _ = _case_json_and_hash(case)
    with _connect() as db:
        db.execute(
            """
            INSERT INTO simulation_runs
            (run_id, case_json, status, total_agents, current_agent_id,
             patient_id, case_version_id, case_version_number, created_at, updated_at, clinical_field_registry_version)
            VALUES (?, ?, 'queued', ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (run_id, case_json, len(PARTICIPATING_AGENT_PROFILES), patient_id, case_version_id,
             case_version_number, now, now, clinical_field_registry_version),
        )
        db.executemany(
            """
            INSERT INTO agent_run_results
            (run_id, agent_id, agent_name, category_label, status)
            VALUES (?, ?, ?, ?, 'queued')
            """,
            [
                (run_id, p["agent_id"], p["name"], p["category_label"])
                for p in PARTICIPATING_AGENT_PROFILES
            ],
        )
    return get_run(run_id)


def get_case_json(run_id: str) -> str:
    """Return the exact serialized case snapshot captured when the run was created."""
    with _connect() as db:
        row = db.execute(
            "SELECT case_json FROM simulation_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    if row is None:
        raise KeyError(run_id)
    return str(row["case_json"])


def get_case(run_id: str) -> SyntheticCase:
    return SyntheticCase.model_validate_json(get_case_json(run_id))


def get_run(run_id: str) -> dict[str, Any]:
    initialize_database()
    with _connect() as db:
        _ensure_round_tables(db)
        row = db.execute(
            "SELECT * FROM simulation_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise KeyError(run_id)
        counts = {
            item["status"]: item["count"]
            for item in db.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM agent_run_results WHERE run_id = ? GROUP BY status
                """,
                (run_id,),
            ).fetchall()
        }
        round_status = {
            r["round_number"]: r["status"]
            for r in db.execute(
                "SELECT round_number, status FROM round_runs WHERE run_id = ? ORDER BY round_number",
                (run_id,),
            ).fetchall()
        }

    completed = counts.get("completed", 0)
    failed = counts.get("failed", 0)
    queued = counts.get("queued", 0)
    running = counts.get("running", 0)
    total = row["total_agents"]
    finished = completed + failed
    wall_clock_runtime_seconds: float | None = None
    if row["mdt_finished_at"] and row["created_at"]:
        try:
            finished_str = str(row["mdt_finished_at"]).strip().replace("Z", "+00:00")
            created_str = str(row["created_at"]).strip().replace("Z", "+00:00")
            finished_dt = datetime.fromisoformat(finished_str)
            created_dt = datetime.fromisoformat(created_str)
            if finished_dt.tzinfo is None:
                finished_dt = finished_dt.replace(tzinfo=timezone.utc)
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)
            wall_clock_runtime_seconds = round(max(0.0, (finished_dt - created_dt).total_seconds()), 3)
        except (ValueError, TypeError):
            wall_clock_runtime_seconds = None

    return {
        "run_id": row["run_id"],
        "patient_id": row["patient_id"],
        "case_version_id": row["case_version_id"],
        "case_version_number": row["case_version_number"],
        "status": row["status"],
        "total_agents": total,
        "completed_count": completed,
        "failed_count": failed,
        "queued_count": queued,
        "running_count": running,
        "finished_count": finished,
        "progress_percent": round((finished / total) * 100, 1) if total else 0,
        "current_agent_id": row["current_agent_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "mdt_finished_at": row["mdt_finished_at"],
        "completed_at": row["mdt_finished_at"],
        "round_status": round_status,
        "wall_clock_runtime_seconds": wall_clock_runtime_seconds,
        "clinical_field_registry_version": row["clinical_field_registry_version"],
        "case_snapshot_sha256": hashlib.sha256(row["case_json"].encode("utf-8")).hexdigest(),
        "pre_mdt_staging": (
            json.loads(row["pre_mdt_staging_json"])
            if "pre_mdt_staging_json" in row.keys() and row["pre_mdt_staging_json"]
            else None
        ),
        "all_agents_required": True,
        "independent_assessments": True,
    }


def save_pre_mdt_staging(run_id: str, staging_payload: dict[str, Any]) -> None:
    """Persist the Pre-MDT Staging Agent (STG-00) assessment for a simulation run."""
    initialize_database()
    with _connect() as db:
        db.execute(
            "UPDATE simulation_runs SET pre_mdt_staging_json = ?, updated_at = ? WHERE run_id = ?",
            (json.dumps(staging_payload, ensure_ascii=False), _now(), run_id),
        )


def list_results(run_id: str) -> list[dict[str, Any]]:
    initialize_database()
    with _connect() as db:
        exists = db.execute(
            "SELECT 1 FROM simulation_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if exists is None:
            raise KeyError(run_id)
        rows = db.execute(
            """
            SELECT * FROM agent_run_results
            WHERE run_id = ?
            ORDER BY rowid ASC
            """,
            (run_id,),
        ).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        assessment = (
            json.loads(row["assessment_json"]) if row["assessment_json"] else None
        )
        row_keys = row.keys()
        results.append(
            {
                "agent_id": row["agent_id"],
                "agent_name": row["agent_name"],
                "category_label": row["category_label"],
                "status": row["status"],
                "assessment": assessment,
                "error_message": row["error_message"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "duration_seconds": row["duration_seconds"],
                "prompt_tokens": row["prompt_tokens"] if "prompt_tokens" in row_keys else None,
                "output_tokens": row["output_tokens"] if "output_tokens" in row_keys else None,
                "tokens_per_second": row["tokens_per_second"] if "tokens_per_second" in row_keys else None,
                "retries": row["retries"] if "retries" in row_keys else 0,
                "schema_failures": row["schema_failures"] if "schema_failures" in row_keys else 0,
            }
        )
    return results


def mark_run_running(run_id: str) -> None:
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE simulation_runs SET status = 'running', updated_at = ?
            WHERE run_id = ?
            """,
            (now, run_id),
        )


def mark_agent_running(run_id: str, agent_id: str) -> None:
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'running', assessment_json = NULL, error_message = NULL,
                started_at = ?, completed_at = NULL
            WHERE run_id = ? AND agent_id = ? AND status != 'completed'
            """,
            (now, run_id, agent_id),
        )
        db.execute(
            """
            UPDATE simulation_runs
            SET current_agent_id = ?, updated_at = ?
            WHERE run_id = ?
            """,
            (agent_id, now, run_id),
        )


def save_agent_success(
    run_id: str,
    agent_id: str,
    assessment_json: str,
    duration_seconds: float,
    *,
    prompt_tokens: int | None = None,
    output_tokens: int | None = None,
    tokens_per_second: float | None = None,
    retries: int = 0,
    schema_failures: int = 0,
) -> None:
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'completed', assessment_json = ?, error_message = NULL,
                completed_at = ?, duration_seconds = ?,
                prompt_tokens = ?, output_tokens = ?, tokens_per_second = ?,
                retries = ?, schema_failures = ?
            WHERE run_id = ? AND agent_id = ?
            """,
            (
                assessment_json,
                now,
                duration_seconds,
                prompt_tokens,
                output_tokens,
                tokens_per_second,
                retries,
                schema_failures,
                run_id,
                agent_id,
            ),
        )
        db.execute(
            "UPDATE simulation_runs SET updated_at = ? WHERE run_id = ?",
            (now, run_id),
        )


def save_agent_failure(
    run_id: str,
    agent_id: str,
    error_message: str,
    duration_seconds: float,
    *,
    retries: int = 0,
    schema_failures: int = 0,
) -> None:
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'failed', assessment_json = NULL, error_message = ?,
                completed_at = ?, duration_seconds = ?,
                retries = ?, schema_failures = ?
            WHERE run_id = ? AND agent_id = ?
            """,
            (
                error_message[:500],
                now,
                duration_seconds,
                retries,
                schema_failures,
                run_id,
                agent_id,
            ),
        )
        db.execute(
            "UPDATE simulation_runs SET updated_at = ? WHERE run_id = ?",
            (now, run_id),
        )


def mark_run_finished(run_id: str) -> None:
    summary = get_run(run_id)
    if summary["queued_count"] or summary["running_count"]:
        status = "queued"
    elif summary["failed_count"]:
        status = "completed_with_errors"
    else:
        status = "completed"
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE simulation_runs
            SET status = ?, current_agent_id = NULL, updated_at = ?
            WHERE run_id = ?
            """,
            (status, now, run_id),
        )


def reset_interrupted_agents(run_id: str) -> None:
    """Return an interrupted in-progress agent to queued while preserving successes."""
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'queued', assessment_json = NULL, started_at = NULL, error_message = NULL
            WHERE run_id = ? AND status = 'running'
            """,
            (run_id,),
        )
        db.execute(
            """
            UPDATE simulation_runs SET status = 'queued', current_agent_id = NULL, updated_at = ?
            WHERE run_id = ?
            """,
            (now, run_id),
        )



def _ensure_round_tables(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS round_runs (
            run_id TEXT NOT NULL,
            round_number INTEGER NOT NULL,
            status TEXT NOT NULL,
            total_agents INTEGER NOT NULL,
            current_agent_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            PRIMARY KEY (run_id, round_number),
            FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS agent_round_results (
            run_id TEXT NOT NULL,
            round_number INTEGER NOT NULL,
            agent_id TEXT NOT NULL,
            agent_name TEXT NOT NULL,
            category_label TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT,
            error_message TEXT,
            started_at TEXT,
            completed_at TEXT,
            duration_seconds REAL,
            PRIMARY KEY (run_id, round_number, agent_id),
            FOREIGN KEY (run_id, round_number)
                REFERENCES round_runs(run_id, round_number) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_agent_round_results_status
        ON agent_round_results(run_id, round_number, status);
        """
    )
    # Additive migration for round timing and telemetry fields on existing SQLite databases.
    round_columns = {row["name"] for row in db.execute("PRAGMA table_info(round_runs)")}
    for column, sql_type in (
        ("started_at", "TEXT"),
        ("finished_at", "TEXT"),
        ("total_prompt_tokens", "INTEGER"),
        ("total_output_tokens", "INTEGER"),
        ("avg_tokens_per_second", "REAL"),
        ("total_retries", "INTEGER DEFAULT 0"),
        ("total_schema_failures", "INTEGER DEFAULT 0"),
        ("wall_clock_seconds", "REAL"),
    ):
        if column not in round_columns:
            db.execute(f"ALTER TABLE round_runs ADD COLUMN {column} {sql_type}")

    round_agent_columns = {row["name"] for row in db.execute("PRAGMA table_info(agent_round_results)")}
    for column, sql_type in (
        ("prompt_tokens", "INTEGER"),
        ("output_tokens", "INTEGER"),
        ("tokens_per_second", "REAL"),
        ("retries", "INTEGER DEFAULT 0"),
        ("schema_failures", "INTEGER DEFAULT 0"),
    ):
        if column not in round_agent_columns:
            db.execute(f"ALTER TABLE agent_round_results ADD COLUMN {column} {sql_type}")


def require_run_registry_version(run_id: str) -> None:
    """Reject resuming a run whose original registry version is unavailable."""
    run = get_run(run_id)
    require_supported_registry_version(run["clinical_field_registry_version"])


def require_run_intake_provenance(run_id: str) -> dict[str, Any]:
    """Require an immutable run to remain linked to its accepted intake source.

    Historical unlinked runs remain readable, but cannot be resumed or advanced.
    """
    run = get_run(run_id)
    patient_id = run.get("patient_id")
    case_version_id = run.get("case_version_id")
    if not patient_id or not case_version_id:
        raise ValueError(
            "This historical run has no accepted intake provenance and is read-only. "
            "Complete and accept a new pre-MDT intake, promote it to an immutable "
            "patient case version, and start a new R1 run."
        )

    try:
        version = require_intake_backed_case_version(patient_id, case_version_id)
    except KeyError as exc:
        raise ValueError(
            "The patient case version linked to this run is unavailable; the run is read-only."
        ) from exc
    if (
        run.get("case_snapshot_sha256") != version.get("case_snapshot_sha256")
        or run.get("case_version_number") != version.get("version_number")
        or run.get("clinical_field_registry_version")
        != version.get("clinical_field_registry_version")
    ):
        raise ValueError(
            "Run snapshot or version metadata does not match its accepted intake provenance."
        )
    return version


def create_round_job(run_id: str, round_number: int) -> dict[str, Any]:
    """Create a round only when the preceding required stage is fully complete."""
    if round_number not in (2, 3, 4):
        raise ValueError("Only rounds 2, 3, and 4 can be advanced here.")
    run = get_run(run_id)
    require_supported_registry_version(run["clinical_field_registry_version"])
    require_run_intake_provenance(run_id)
    if round_number == 2:
        first = get_run(run_id)
        if first["completed_count"] != first["total_agents"] or first["failed_count"]:
            raise ValueError(f"Round 1 must have all {first['total_agents']} successful independent assessments.")
        total = len(PARTICIPATING_AGENT_PROFILES)
        profiles = PARTICIPATING_AGENT_PROFILES
    elif round_number == 3:
        try:
            previous = get_round_summary(run_id, 2)
        except KeyError as exc:
            raise ValueError("Round 2 must be completed before Round 3.") from exc
        if previous["status"] != "completed":
            raise ValueError("Round 2 must be completed before Round 3.")
        total = len(PARTICIPATING_AGENT_PROFILES)
        profiles = PARTICIPATING_AGENT_PROFILES
    else:
        try:
            previous = get_round_summary(run_id, 3)
        except KeyError as exc:
            raise ValueError("Round 3 must be completed before Round 4.") from exc
        if previous["status"] != "completed":
            raise ValueError("Round 3 must be completed before Round 4.")
        total = 1
        chair = COORDINATOR_PROFILE
        profiles = [{**chair, "category_label": "Final MDT report"}]

    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        existing = db.execute(
            "SELECT status FROM round_runs WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        ).fetchone()
        if existing:
            raise ValueError(
                f"Round {round_number} already exists with status {existing['status']}; use its resume endpoint if it has errors."
            )
        db.execute(
            """
            INSERT INTO round_runs
            (run_id, round_number, status, total_agents, current_agent_id, created_at, updated_at, started_at, finished_at)
            VALUES (?, ?, 'queued', ?, NULL, ?, ?, NULL, NULL)
            ON CONFLICT(run_id, round_number) DO UPDATE SET
                status = 'queued', total_agents = excluded.total_agents,
                current_agent_id = NULL, created_at = excluded.created_at,
                updated_at = excluded.updated_at, started_at = NULL, finished_at = NULL
            """,
            (run_id, round_number, total, now, now),
        )
        db.execute(
            "DELETE FROM agent_round_results WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        )
        db.executemany(
            """
            INSERT INTO agent_round_results
            (run_id, round_number, agent_id, agent_name, category_label, status)
            VALUES (?, ?, ?, ?, ?, 'queued')
            """,
            [
                (run_id, round_number, p["agent_id"], p["name"], p["category_label"])
                for p in profiles
            ],
        )
    return get_round_summary(run_id, round_number)


def get_round_summary(run_id: str, round_number: int) -> dict[str, Any]:
    with _connect() as db:
        _ensure_round_tables(db)
        row = db.execute(
            "SELECT * FROM round_runs WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        ).fetchone()
        if row is None:
            raise KeyError((run_id, round_number))
        counts = {
            item["status"]: item["count"]
            for item in db.execute(
                """
                SELECT status, COUNT(*) AS count FROM agent_round_results
                WHERE run_id = ? AND round_number = ? GROUP BY status
                """,
                (run_id, round_number),
            ).fetchall()
        }
        completed_results = db.execute(
            """
            SELECT result_json FROM agent_round_results
            WHERE run_id = ? AND round_number = ? AND status = 'completed' AND result_json IS NOT NULL
            """,
            (run_id, round_number),
        ).fetchall()

    position_distribution: dict[str, int] = {}
    for cr in completed_results:
        try:
            parsed = json.loads(cr["result_json"])
            pos = parsed.get("position")
            if pos:
                clean_pos = str(pos).strip().lower().replace("-", "_")
                position_distribution[clean_pos] = position_distribution.get(clean_pos, 0) + 1
        except Exception as exc:
            logger.debug("Failed to parse result_json for position distribution: %s", exc)

    completed = counts.get("completed", 0)
    failed = counts.get("failed", 0)
    queued = counts.get("queued", 0)
    running = counts.get("running", 0)
    total = row["total_agents"]
    finished = completed + failed

    row_keys = row.keys()
    wall_clock_seconds = row["wall_clock_seconds"] if "wall_clock_seconds" in row_keys else None
    if wall_clock_seconds is None and row["finished_at"] and row["started_at"]:
        try:
            f_dt = datetime.fromisoformat(str(row["finished_at"]).replace("Z", "+00:00"))
            s_dt = datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00"))
            wall_clock_seconds = round(max(0.0, (f_dt - s_dt).total_seconds()), 3)
        except Exception:
            wall_clock_seconds = None

    return {
        "run_id": row["run_id"],
        "round_number": row["round_number"],
        "status": row["status"],
        "total_agents": total,
        "completed_count": completed,
        "failed_count": failed,
        "queued_count": queued,
        "running_count": running,
        "finished_count": finished,
        "progress_percent": round(finished * 100 / total, 1) if total else 0,
        "current_agent_id": row["current_agent_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "wall_clock_seconds": wall_clock_seconds,
        "total_prompt_tokens": row["total_prompt_tokens"] if "total_prompt_tokens" in row_keys else None,
        "total_output_tokens": row["total_output_tokens"] if "total_output_tokens" in row_keys else None,
        "avg_tokens_per_second": row["avg_tokens_per_second"] if "avg_tokens_per_second" in row_keys else None,
        "total_retries": row["total_retries"] if ("total_retries" in row_keys and row["total_retries"] is not None) else 0,
        "total_schema_failures": row["total_schema_failures"] if ("total_schema_failures" in row_keys and row["total_schema_failures"] is not None) else 0,
        "position_distribution": position_distribution,
    }




def list_round_results(run_id: str, round_number: int) -> list[dict[str, Any]]:
    with _connect() as db:
        _ensure_round_tables(db)
        rows = db.execute(
            """
            SELECT * FROM agent_round_results
            WHERE run_id = ? AND round_number = ? ORDER BY rowid
            """,
            (run_id, round_number),
        ).fetchall()
        if not rows and not db.execute(
            "SELECT 1 FROM round_runs WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        ).fetchone():
            raise KeyError((run_id, round_number))
    results: list[dict[str, Any]] = []
    for row in rows:
        row_keys = row.keys()
        results.append(
            {
                "agent_id": row["agent_id"],
                "agent_name": row["agent_name"],
                "category_label": row["category_label"],
                "status": row["status"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error_message": row["error_message"],
                "duration_seconds": row["duration_seconds"],
                "prompt_tokens": row["prompt_tokens"] if "prompt_tokens" in row_keys else None,
                "output_tokens": row["output_tokens"] if "output_tokens" in row_keys else None,
                "tokens_per_second": row["tokens_per_second"] if "tokens_per_second" in row_keys else None,
                "retries": row["retries"] if "retries" in row_keys else 0,
                "schema_failures": row["schema_failures"] if "schema_failures" in row_keys else 0,
            }
        )
    return results


def get_round_result(run_id: str, round_number: int, agent_id: str) -> dict[str, Any] | None:
    with _connect() as db:
        _ensure_round_tables(db)
        row = db.execute(
            """
            SELECT result_json FROM agent_round_results
            WHERE run_id = ? AND round_number = ? AND agent_id = ? AND status = 'completed'
            """,
            (run_id, round_number, agent_id),
        ).fetchone()
    return json.loads(row["result_json"]) if row and row["result_json"] else None


def mark_round_running(run_id: str, round_number: int) -> None:
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        db.execute(
            "UPDATE round_runs SET status = 'running', started_at = COALESCE(started_at, ?), finished_at = NULL, updated_at = ? WHERE run_id = ? AND round_number = ?",
            (now, now, run_id, round_number),
        )


def mark_round_agent_running(run_id: str, round_number: int, agent_id: str) -> None:
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        db.execute(
            """
            UPDATE agent_round_results SET status = 'running', result_json = NULL,
                error_message = ?, started_at = ?, completed_at = NULL, duration_seconds = NULL
            WHERE run_id = ? AND round_number = ? AND agent_id = ?
            """,
            (None, now, run_id, round_number, agent_id),
        )
        db.execute(
            "UPDATE round_runs SET current_agent_id = ?, updated_at = ? WHERE run_id = ? AND round_number = ?",
            (agent_id, now, run_id, round_number),
        )


def save_round_success(
    run_id: str,
    round_number: int,
    agent_id: str,
    result_json: str,
    duration_seconds: float,
    *,
    prompt_tokens: int | None = None,
    output_tokens: int | None = None,
    tokens_per_second: float | None = None,
    retries: int = 0,
    schema_failures: int = 0,
) -> None:
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        db.execute(
            """
            UPDATE agent_round_results SET status = 'completed', result_json = ?,
                error_message = NULL, completed_at = ?, duration_seconds = ?,
                prompt_tokens = ?, output_tokens = ?, tokens_per_second = ?,
                retries = ?, schema_failures = ?
            WHERE run_id = ? AND round_number = ? AND agent_id = ?
            """,
            (
                result_json,
                now,
                duration_seconds,
                prompt_tokens,
                output_tokens,
                tokens_per_second,
                retries,
                schema_failures,
                run_id,
                round_number,
                agent_id,
            ),
        )
        db.execute(
            "UPDATE round_runs SET updated_at = ? WHERE run_id = ? AND round_number = ?",
            (now, run_id, round_number),
        )


def save_round_failure(
    run_id: str,
    round_number: int,
    agent_id: str,
    error_message: str,
    duration_seconds: float,
    *,
    retries: int = 0,
    schema_failures: int = 0,
) -> None:
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        db.execute(
            """
            UPDATE agent_round_results SET status = 'failed', result_json = NULL,
                error_message = ?, completed_at = ?, duration_seconds = ?,
                retries = ?, schema_failures = ?
            WHERE run_id = ? AND round_number = ? AND agent_id = ?
            """,
            (
                error_message[:500],
                now,
                duration_seconds,
                retries,
                schema_failures,
                run_id,
                round_number,
                agent_id,
            ),
        )
        db.execute(
            "UPDATE round_runs SET updated_at = ? WHERE run_id = ? AND round_number = ?",
            (now, run_id, round_number),
        )


def mark_round_finished(run_id: str, round_number: int) -> None:
    summary = get_round_summary(run_id, round_number)
    if summary["queued_count"] or summary["running_count"]:
        status = "queued"
    elif summary["failed_count"]:
        status = "completed_with_errors"
    else:
        status = "completed"
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        started_row = db.execute(
            "SELECT started_at FROM round_runs WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        ).fetchone()
        started_at = started_row["started_at"] if started_row else None
        wall_clock_seconds = None
        if started_at:
            try:
                s_dt = datetime.fromisoformat(str(started_at).replace("Z", "+00:00"))
                n_dt = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
                wall_clock_seconds = round(max(0.0, (n_dt - s_dt).total_seconds()), 3)
            except Exception:
                wall_clock_seconds = None

        telemetry_stats = db.execute(
            """
            SELECT
                SUM(prompt_tokens) AS sum_prompt,
                SUM(output_tokens) AS sum_output,
                AVG(tokens_per_second) AS avg_tps,
                SUM(retries) AS sum_retries,
                SUM(schema_failures) AS sum_schema_failures
            FROM agent_round_results
            WHERE run_id = ? AND round_number = ? AND status = 'completed'
            """,
            (run_id, round_number),
        ).fetchone()

        db.execute(
            """
            UPDATE round_runs SET status = ?, current_agent_id = NULL, updated_at = ?,
                finished_at = CASE WHEN ? IN ('completed', 'completed_with_errors') THEN ? ELSE NULL END,
                total_prompt_tokens = ?, total_output_tokens = ?,
                avg_tokens_per_second = ?, total_retries = ?, total_schema_failures = ?,
                wall_clock_seconds = ?
            WHERE run_id = ? AND round_number = ?
            """,
            (
                status,
                now,
                status,
                now,
                telemetry_stats["sum_prompt"] if telemetry_stats else None,
                telemetry_stats["sum_output"] if telemetry_stats else None,
                round(telemetry_stats["avg_tps"], 2) if (telemetry_stats and telemetry_stats["avg_tps"]) else None,
                telemetry_stats["sum_retries"] if (telemetry_stats and telemetry_stats["sum_retries"] is not None) else 0,
                telemetry_stats["sum_schema_failures"] if (telemetry_stats and telemetry_stats["sum_schema_failures"] is not None) else 0,
                wall_clock_seconds,
                run_id,
                round_number,
            ),
        )
        # The parent timestamp represents the terminal state of the full four-round MDT,
        # not completion of the initial R1 batch.
        if round_number == 4 and status in {"completed", "completed_with_errors"}:
            overall_status = "completed" if status == "completed" else "completed_with_errors"
            db.execute(
                "UPDATE simulation_runs SET status = ?, updated_at = ?, mdt_finished_at = ? WHERE run_id = ?",
                (overall_status, now, now, run_id),
            )
        elif round_number == 4:
            db.execute(
                "UPDATE simulation_runs SET updated_at = ?, mdt_finished_at = NULL WHERE run_id = ?",
                (now, run_id),
            )
        else:
            db.execute("UPDATE simulation_runs SET updated_at = ? WHERE run_id = ?", (now, run_id))


def reset_failed_round_agents(run_id: str, round_number: int) -> None:
    now = _now()
    with _connect() as db:
        _ensure_round_tables(db)
        db.execute(
            """
            UPDATE agent_round_results
            SET status = 'queued', result_json = NULL, error_message = NULL, started_at = NULL,
                completed_at = NULL, duration_seconds = NULL
            WHERE run_id = ? AND round_number = ? AND status IN ('failed', 'running')
            """,
            (run_id, round_number),
        )
        db.execute(
            """
            UPDATE round_runs SET status = 'queued', current_agent_id = NULL, started_at = NULL,
                finished_at = NULL, updated_at = ?
            WHERE run_id = ? AND round_number = ?
            """,
            (now, run_id, round_number),
        )
        if round_number == 4:
            db.execute(
                "UPDATE simulation_runs SET mdt_finished_at = NULL, updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )


def get_final_report(run_id: str) -> dict[str, Any] | None:
    result = get_round_result(run_id, 4, "SG-07")
    return result


def save_round_quality_audit(
    run_id: str,
    round_number: int,
    audit: dict[str, Any],
) -> None:
    """Persist the deterministic post-round quality audit (U05-U08 flags).

    Creates the quality_audits table on first use (additive migration).
    Audit data is advisory and does not affect round status.
    """
    import json as _json

    now = _now()
    total_flags = audit.get("total_flags", 0)
    with _connect() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS quality_audits (
                run_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                audit_json TEXT NOT NULL,
                total_flags INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY (run_id, round_number)
            )
            """
        )
        db.execute(
            """
            INSERT OR REPLACE INTO quality_audits
                (run_id, round_number, audit_json, total_flags, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, round_number, _json.dumps(audit), total_flags, now),
        )


def get_round_quality_audit(
    run_id: str,
    round_number: int,
) -> dict[str, Any] | None:
    """Retrieve the saved quality audit for a round, or None if not yet run."""
    import json as _json

    with _connect() as db:
        # Table may not exist yet on fresh databases.
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "quality_audits" not in tables:
            return None
        row = db.execute(
            "SELECT audit_json FROM quality_audits WHERE run_id = ? AND round_number = ?",
            (run_id, round_number),
        ).fetchone()
        if row is None:
            return None
        return _json.loads(row[0])

def reset_failed_agents(run_id: str) -> None:
    now = _now()
    with _connect() as db:
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'queued', error_message = NULL, started_at = NULL,
                completed_at = NULL, duration_seconds = NULL
            WHERE run_id = ? AND status = 'failed'
            """,
            (run_id,),
        )
        db.execute(
            """
            UPDATE simulation_runs SET status = 'queued', current_agent_id = NULL, updated_at = ?
            WHERE run_id = ?
            """,
            (now, run_id),
        )


def mark_run_status(run_id: str, status: str) -> None:
    """Explicitly set simulation run status (e.g. paused, stopped, running)."""
    now = _now()
    with _connect() as db:
        db.execute(
            "UPDATE simulation_runs SET status = ?, updated_at = ? WHERE run_id = ?",
            (status, now, run_id),
        )


def mark_round_status(run_id: str, round_number: int, status: str) -> None:
    """Explicitly set round status (e.g. paused, stopped, running)."""
    now = _now()
    with _connect() as db:
        db.execute(
            "UPDATE round_runs SET status = ?, updated_at = ? WHERE run_id = ? AND round_number = ?",
            (status, now, run_id, round_number),
        )


def mark_agent_status(run_id: str, round_number: int, agent_id: str, status: str) -> None:
    """Explicitly set an agent's status (e.g. stopped, queued) for a specific round."""
    now = _now()
    with _connect() as db:
        if round_number == 1:
            db.execute(
                "UPDATE agent_run_results SET status = ? WHERE run_id = ? AND agent_id = ?",
                (status, run_id, agent_id),
            )
        else:
            db.execute(
                "UPDATE agent_round_results SET status = ? WHERE run_id = ? AND round_number = ? AND agent_id = ?",
                (status, run_id, round_number, agent_id),
            )


def restart_simulation(run_id: str) -> None:
    """Reset the entire simulation (all 4 rounds) back to clean initial queued state."""
    now = _now()
    with _connect() as db:
        # Reset R1 agents
        db.execute(
            """
            UPDATE agent_run_results
            SET status = 'queued', assessment_json = NULL, error_message = NULL,
                started_at = NULL, completed_at = NULL, duration_seconds = NULL,
                prompt_tokens = NULL, output_tokens = NULL, tokens_per_second = NULL,
                retries = 0, schema_failures = 0
            WHERE run_id = ?
            """,
            (run_id,),
        )
        # Delete downstream rounds so they can be re-created fresh
        db.execute("DELETE FROM agent_round_results WHERE run_id = ?", (run_id,))
        db.execute("DELETE FROM round_runs WHERE run_id = ?", (run_id,))
        db.execute("DELETE FROM quality_audits WHERE run_id = ?", (run_id,))
        # Reset top-level simulation run
        db.execute(
            """
            UPDATE simulation_runs
            SET status = 'queued', current_agent_id = NULL, mdt_finished_at = NULL, updated_at = ?
            WHERE run_id = ?
            """,
            (now, run_id),
        )


def restart_round(run_id: str, round_number: int) -> None:
    """Reset a single round's agents back to queued state."""
    now = _now()
    with _connect() as db:
        if round_number == 1:
            db.execute(
                """
                UPDATE agent_run_results
                SET status = 'queued', assessment_json = NULL, error_message = NULL,
                    started_at = NULL, completed_at = NULL, duration_seconds = NULL,
                    prompt_tokens = NULL, output_tokens = NULL, tokens_per_second = NULL,
                    retries = 0, schema_failures = 0
                WHERE run_id = ?
                """,
                (run_id,),
            )
            db.execute(
                "UPDATE simulation_runs SET status = 'queued', current_agent_id = NULL, updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )
        else:
            db.execute(
                """
                UPDATE agent_round_results
                SET status = 'queued', result_json = NULL, error_message = NULL,
                    started_at = NULL, completed_at = NULL, duration_seconds = NULL,
                    prompt_tokens = NULL, output_tokens = NULL, tokens_per_second = NULL,
                    retries = 0, schema_failures = 0
                WHERE run_id = ? AND round_number = ?
                """,
                (run_id, round_number),
            )
            db.execute(
                """
                UPDATE round_runs
                SET status = 'queued', current_agent_id = NULL, started_at = NULL,
                    finished_at = NULL, updated_at = ?
                WHERE run_id = ? AND round_number = ?
                """,
                (now, run_id, round_number),
            )


def restart_agent(run_id: str, round_number: int, agent_id: str) -> None:
    """Reset a single agent's result back to queued state for re-execution."""
    with _connect() as db:
        if round_number == 1:
            db.execute(
                """
                UPDATE agent_run_results
                SET status = 'queued', assessment_json = NULL, error_message = NULL,
                    started_at = NULL, completed_at = NULL, duration_seconds = NULL,
                    prompt_tokens = NULL, output_tokens = NULL, tokens_per_second = NULL,
                    retries = 0, schema_failures = 0
                WHERE run_id = ? AND agent_id = ?
                """,
                (run_id, agent_id),
            )
        else:
            db.execute(
                """
                UPDATE agent_round_results
                SET status = 'queued', result_json = NULL, error_message = NULL,
                    started_at = NULL, completed_at = NULL, duration_seconds = NULL,
                    prompt_tokens = NULL, output_tokens = NULL, tokens_per_second = NULL,
                    retries = 0, schema_failures = 0
                WHERE run_id = ? AND round_number = ? AND agent_id = ?
                """,
                (run_id, round_number, agent_id),
            )


def mark_queued_agents_stopped(run_id: str, round_number: int | None = None) -> None:
    """Mark all currently queued or interrupted agents as stopped."""
    with _connect() as db:
        if round_number is None or round_number == 1:
            db.execute(
                """
                UPDATE agent_run_results
                SET status = 'stopped'
                WHERE run_id = ? AND status in ('queued', 'running')
                """,
                (run_id,),
            )
        if round_number is None or round_number > 1:
            if round_number is not None:
                db.execute(
                    """
                    UPDATE agent_round_results
                    SET status = 'stopped'
                    WHERE run_id = ? AND round_number = ? AND status in ('queued', 'running')
                    """,
                    (run_id, round_number),
                )
            else:
                db.execute(
                    """
                    UPDATE agent_round_results
                    SET status = 'stopped'
                    WHERE run_id = ? AND status in ('queued', 'running')
                    """,
                    (run_id,),
                )
