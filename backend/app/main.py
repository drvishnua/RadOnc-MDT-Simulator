"""Initial API surface: runtime, agent catalogue, and educational case assessment."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.agent_schemas import AgentAssessment
from pydantic import BaseModel

from app.agents.catalog import AGENT_PROFILES, EXPECTED_AGENT_COUNT
from app.config import APP_NAME, APP_VERSION, CORS_ORIGINS
from app.clinical_fields import require_supported_registry_version
from app.schemas import (
    AgentAssessmentRequest, BatchRunRequest, CaseValidationResult,
    PatientCaseUpdateRequest, PatientRegistrationRequest, PatientRunRequest, SelectedAgentsRequest, SyntheticCase, CaseIntakeScreenRequest,
    IntakeSessionCreateRequest, IntakeEventRequest, IntakeAcceptRequest, IntakePromoteRequest,
    IntakeParseRequest, IntakeReplyRequest,
    EvidenceItemOut, EvidenceSearchResponse, EvidenceSyncRequest, EvidenceSyncResponse,
    EvidenceStatsResponse, CitationVerifyRequest, CitationVerifyResponse,
    LlmProviderCatalogResponse, LlmProviderTestRequest, LlmProviderTestResponse,
    LlmSettingsResponse, LlmSettingsUpdateRequest,
)
from app.services.case_integrity import build_case_validation_warnings
from app.services.intake_screening import screen_case_intake
from app.services.intake_store import (
    accept_intake_with_gaps, create_intake_session, get_intake_session, record_intake_event,
    promote_accepted_intake_to_patient,
)
from app.services import run_store
from app.services.batch_runner import batch_is_running, run_independent_assessments, validate_resume_state
from app.services.mdt_rounds import prepare_round_resume, round_is_running, run_mdt_round
from app.services.simulation_controller import get_simulation_controller
from contextlib import asynccontextmanager

from app.services.ollama import (
    AgentGenerationError,
    OllamaUnavailable,
    ensure_local_ollama_preflight,
    ensure_ollama_service_and_model,
    generate_agent_assessment,
    get_ollama_status,
)
from app.services.resource_guard import (
    ResourceBudgetExceeded,
    apply_process_cpu_cap,
    enforce_preflight_resource_budgets,
    get_resource_snapshot,
)

logger = logging.getLogger("radonc.agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    apply_process_cpu_cap()
    try:
        reconciled = run_store.reconcile_orphaned_running_runs()
        if reconciled > 0:
            logger.info("Reconciled %d orphaned running/queued simulation run(s) on startup.", reconciled)
    except Exception as exc:
        logger.warning("Orphaned run reconciliation warning: %s", exc)
    try:
        from app.services.evidence.store import initialize_evidence_tables, seed_curated_landmark_trials
        from app.services.evidence.sync_service import maybe_start_background_freshness_sync

        initialize_evidence_tables()
        seed_curated_landmark_trials()
        maybe_start_background_freshness_sync()
    except Exception as exc:
        logger.warning("Evidence grid startup non-blocking warning: %s", exc)
    try:
        from app.services.llm.settings_store import initialize_llm_settings_table

        initialize_llm_settings_table()
    except Exception as exc:
        logger.warning("LLM settings startup non-blocking warning: %s", exc)
    # Ensure Ollama daemon is running and model is verified on startup
    try:
        status = await ensure_ollama_service_and_model(auto_pull=True)
        logger.info(
            "Ollama startup check: reachable=%s, model_installed=%s",
            status.get("reachable"),
            status.get("configured_model_installed"),
        )
    except Exception as exc:
        logger.warning("Ollama startup verification non-blocking warning: %s", exc)
    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
        "Educational simulation backend. Fictional training cases only; not clinical decision support."
    ),
    lifespan=lifespan,
)


# Allow only configured local/explicit origins. Do not expose the API to arbitrary sites.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "application": APP_NAME,
        "version": APP_VERSION,
        "mode": "education_simulation_only",
    }


@app.get("/api/runtime")
async def runtime_status() -> dict[str, object]:
    return {
        "ollama": await get_ollama_status(),
        "resources": get_resource_snapshot(),
    }


@app.get("/api/agents")
async def list_agents() -> dict[str, object]:
    return {
        "expected_agent_count": EXPECTED_AGENT_COUNT,
        "returned_agent_count": len(AGENT_PROFILES),
        "all_roles_required": True,
        "agents": AGENT_PROFILES,
    }


@app.post("/api/agents/{agent_id}/assess", response_model=AgentAssessment)
async def assess_with_agent(
    agent_id: str,
    request: AgentAssessmentRequest,
) -> AgentAssessment:
    profile = next(
        (item for item in AGENT_PROFILES if item["agent_id"] == agent_id),
        None,
    )
    if profile is None:
        raise HTTPException(status_code=404, detail="Unknown agent profile.")

    # This compatibility endpoint accepts only raw case payloads and therefore
    # cannot prove accepted-intake provenance. All new R1 assessments must use
    # a saved immutable patient case version created from an accepted intake.
    raise HTTPException(
        status_code=409,
        detail=(
            "Direct assessment of an unlinked case is disabled. Complete and accept "
            "the pre-MDT intake, promote it to an immutable patient case version, "
            "then start the assessment from that saved version."
        ),
    )




@app.get("/api/patients")
async def list_training_patients() -> dict[str, object]:
    return {"patients": run_store.list_patients(), "training_records_only": True}


@app.post("/api/patients")
async def create_training_patient(request: PatientRegistrationRequest) -> dict[str, object]:
    """Save a fictional registry profile and a separate de-identified case snapshot."""
    return run_store.create_patient(request.patient_name, request.case)


@app.get("/api/patients/{patient_id}")
async def get_training_patient(patient_id: str) -> dict[str, object]:
    try:
        return run_store.get_patient(patient_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient record not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Saved case-version integrity check failed.") from exc


@app.post("/api/patients/{patient_id}/versions")
async def save_training_case_version(patient_id: str, request: PatientCaseUpdateRequest) -> dict[str, object]:
    """Update the registry profile and append a new immutable case version."""
    try:
        return run_store.create_case_version(patient_id, request.patient_name, request.case)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient record not found.") from exc


@app.delete("/api/patients")
async def delete_all_training_patients() -> dict[str, object]:
    """Delete all saved patients, versions, runs, and intake sessions when no run is active."""
    if batch_is_running() or round_is_running():
        raise HTTPException(
            status_code=409,
            detail="Stop the active MDT run before deleting all cases.",
        )
    try:
        deleted_count = run_store.delete_all_patients(allow_stale_running=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"deleted_patients": deleted_count, "status": "ok"}


@app.delete("/api/patients/{patient_id}")
async def delete_training_patient(patient_id: str) -> dict[str, object]:
    """Delete a training patient and its linked simulation outputs."""
    if batch_is_running() or round_is_running():
        raise HTTPException(status_code=409, detail="Wait until active MDT inference has stopped before deleting a patient.")
    try:
        run_store.delete_patient(patient_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient record not found.") from exc
    return {"deleted": True, "patient_id": patient_id}


@app.post("/api/patients/{patient_id}/runs")
async def create_patient_simulation(
    patient_id: str,
    request: PatientRunRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Run only a case version already saved under this training record."""
    if batch_is_running() or round_is_running():
        raise HTTPException(status_code=409, detail="Another local model run is already active.")
    await ensure_local_ollama_preflight()
    try:
        enforce_preflight_resource_budgets()
    except ResourceBudgetExceeded as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        record = run_store.create_run_for_case_version(patient_id, request.case_version_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient or saved case version not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    controller = get_simulation_controller()
    controller.configure_run(
        record["run_id"],
        batch_concurrency=request.batch_concurrency,
        pause_between_rounds=request.pause_between_rounds,
    )
    if request.full_simulation:
        background_tasks.add_task(controller.run_full_simulation, record["run_id"])
    elif request.selected_agent_ids:
        background_tasks.add_task(run_independent_assessments, record["run_id"], request.selected_agent_ids)
    else:
        background_tasks.add_task(run_independent_assessments, record["run_id"])
    return record


@app.post("/api/patients/{patient_id}/versions/{case_version_id}/assess/RO-01")
async def assess_saved_patient_case(patient_id: str, case_version_id: str) -> dict[str, object]:
    """Generate and persist the standalone RO-01 assessment against a saved version."""
    if batch_is_running() or round_is_running():
        raise HTTPException(status_code=409, detail="Another local model run is already active.")
    await ensure_local_ollama_preflight()
    try:
        enforce_preflight_resource_budgets()
    except ResourceBudgetExceeded as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        version = run_store.require_intake_backed_case_version(patient_id, case_version_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient or saved case version not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        require_supported_registry_version(version["clinical_field_registry_version"])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    profile = next(item for item in AGENT_PROFILES if item["agent_id"] == "RO-01")
    case = SyntheticCase.model_validate(version["case"])
    try:
        assessment = await generate_agent_assessment(profile=profile, case=case, round_number=1)
    except OllamaUnavailable as exc:
        raise HTTPException(status_code=503, detail="The local Ollama service is unavailable.") from exc
    except AgentGenerationError as exc:
        logger.warning("Saved-case RO-01 generation rejected: %s", exc)
        raise HTTPException(status_code=502, detail="The local model output did not meet the required educational assessment schema.") from exc
    return run_store.save_patient_assessment(
        patient_id, case_version_id, "RO-01", 1,
        assessment.model_dump_json(exclude_none=True),
    )


@app.get("/api/patients/{patient_id}/versions/{case_version_id}/assessments")
async def get_saved_patient_assessments(patient_id: str, case_version_id: str) -> dict[str, object]:
    try:
        return {
            "patient_id": patient_id,
            "case_version_id": case_version_id,
            "assessments": run_store.list_patient_assessments(patient_id, case_version_id),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Patient or saved case version not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Saved case-version integrity check failed.") from exc



@app.post("/api/runs")
async def create_independent_batch(
    request: BatchRunRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Reject unlinked case payloads; R1 must start from a verified saved version."""
    raise HTTPException(
        status_code=409,
        detail=(
            "Direct runs from unlinked case payloads are disabled. Complete and accept "
            "the pre-MDT intake, promote it to an immutable patient case version, "
            "then start R1 from that saved version."
        ),
    )


@app.get("/api/runs/active")
async def get_active_run() -> dict[str, object]:
    """Return the latest active or paused simulation run only when a live worker is active."""
    if not (batch_is_running() or round_is_running()):
        return {"active": False, "run": None}
    run_store.initialize_database()
    active_run_id: str | None = None
    with run_store._connect() as db:
        run_store._ensure_round_tables(db)
        row = db.execute(
            """
            SELECT sr.run_id
            FROM simulation_runs sr
            LEFT JOIN round_runs rr
              ON rr.run_id = sr.run_id
             AND rr.round_number = (
                 SELECT MAX(r2.round_number)
                 FROM round_runs r2
                 WHERE r2.run_id = sr.run_id
             )
            WHERE sr.status IN ('queued', 'running', 'paused')
               OR rr.status IN ('queued', 'running', 'paused')
            ORDER BY COALESCE(rr.updated_at, sr.updated_at) DESC, sr.created_at DESC, sr.rowid DESC
            LIMIT 1
            """
        ).fetchone()
        if row is not None:
            active_run_id = row["run_id"]
    if active_run_id is None:
        return {"active": False, "run": None}
    return {"active": True, "run": run_store.get_run(active_run_id)}


@app.get("/api/runs/{run_id}")
async def get_independent_batch(run_id: str) -> dict[str, object]:
    try:
        return run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc


@app.get("/api/runs/{run_id}/case")
async def get_run_case_snapshot(run_id: str) -> dict[str, object]:
    """Return the exact case snapshot saved when this run was created."""
    try:
        case_json = run_store.get_case_json(run_id)
        case = run_store.get_case(run_id)
        summary = run_store.get_run(run_id)
        return {
            "run_id": run_id,
            "case_snapshot_sha256": summary["case_snapshot_sha256"],
            "clinical_field_registry_version": summary["clinical_field_registry_version"],
            "case_snapshot_json": case_json,
            "case": case.model_dump(exclude_none=True),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc


@app.get("/api/runs/{run_id}/results")
async def get_independent_batch_results(run_id: str) -> dict[str, object]:
    try:
        return {"run_id": run_id, "results": run_store.list_results(run_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc


@app.post("/api/runs/{run_id}/resume")
async def resume_independent_batch(
    run_id: str,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Resume failed/interrupted agents while preserving already completed outputs."""
    try:
        summary = run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc

    try:
        run_store.require_run_registry_version(run_id)
        run_store.require_run_intake_provenance(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if batch_is_running():
        raise HTTPException(status_code=409, detail="Another MDT batch is currently running.")
    if summary["status"] == "completed":
        raise HTTPException(status_code=409, detail="All MDT agents have already completed.")
    if summary["completed_count"] == summary["total_agents"] and summary["failed_count"] == 0:
        raise HTTPException(
            status_code=409,
            detail=(
                "All independent assessments are complete; resume the failed MDT round "
                "instead of restarting Round 1."
            ),
        )

    updated = validate_resume_state(run_id)
    background_tasks.add_task(run_independent_assessments, run_id)
    return updated


@app.post("/api/runs/{run_id}/run-full")
async def trigger_full_simulation(
    run_id: str,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Execute all 4 simulation rounds (R1, R2, R3, R4) sequentially on single click."""
    if batch_is_running() or round_is_running():
        raise HTTPException(status_code=409, detail="Another local model run is already active.")
    await ensure_local_ollama_preflight()
    try:
        enforce_preflight_resource_budgets()
    except ResourceBudgetExceeded as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        run_store.require_run_registry_version(run_id)
        run_store.require_run_intake_provenance(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    controller = get_simulation_controller()
    background_tasks.add_task(controller.run_full_simulation, run_id)
    return {"status": "queued", "run_id": run_id, "mode": "full_simulation_all_4_rounds"}


@app.post("/api/runs/{run_id}/pause")
async def pause_simulation_run(run_id: str) -> dict[str, object]:
    """Pause the active simulation run across all rounds."""
    try:
        run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc
    controller = get_simulation_controller()
    controller.pause_simulation(run_id)
    return {"status": "paused", "run_id": run_id}


@app.post("/api/runs/{run_id}/unpause")
async def unpause_simulation_run(run_id: str) -> dict[str, object]:
    """Resume a paused simulation run."""
    try:
        run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc
    controller = get_simulation_controller()
    controller.resume_simulation(run_id)
    return {"status": "resumed", "run_id": run_id}


@app.post("/api/runs/{run_id}/stop")
async def stop_simulation_run(run_id: str) -> dict[str, object]:
    """Stop the entire simulation run, cancelling queued and running agents."""
    try:
        run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc
    controller = get_simulation_controller()
    controller.stop_simulation(run_id)
    return {"status": "stopped", "run_id": run_id}


def _validate_round_number(round_number: int) -> None:
    if round_number not in (1, 2, 3, 4):
        raise HTTPException(status_code=422, detail="round_number must be between 1 and 4.")


def _require_run_exists(run_id: str) -> dict[str, object]:
    try:
        return run_store.get_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc


@app.post("/api/runs/{run_id}/restart")
async def restart_simulation_run(
    run_id: str,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Reset all 4 rounds and restart the entire simulation fresh."""
    _require_run_exists(run_id)
    if batch_is_running() or round_is_running():
        raise HTTPException(
            status_code=409,
            detail="Another local model run is currently active. Stop it and wait for the current step to finish before restarting.",
        )
    controller = get_simulation_controller()
    controller.clear_stopped_simulation(run_id)
    run_store.restart_simulation(run_id)
    # Restart R1
    background_tasks.add_task(run_independent_assessments, run_id)
    return {"status": "queued", "run_id": run_id, "message": "Simulation restarted from Round 1."}


@app.post("/api/runs/{run_id}/rounds/{round_number}/pause")
async def pause_specific_round(run_id: str, round_number: int) -> dict[str, object]:
    """Pause execution of a specific round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    controller = get_simulation_controller()
    controller.pause_round(run_id, round_number)
    return {"status": "paused", "run_id": run_id, "round_number": round_number}


@app.post("/api/runs/{run_id}/rounds/{round_number}/unpause")
async def unpause_specific_round(run_id: str, round_number: int) -> dict[str, object]:
    """Resume execution of a paused round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    controller = get_simulation_controller()
    controller.resume_round(run_id, round_number)
    return {"status": "resumed", "run_id": run_id, "round_number": round_number}


@app.post("/api/runs/{run_id}/rounds/{round_number}/stop")
async def stop_specific_round(run_id: str, round_number: int) -> dict[str, object]:
    """Stop execution of a specific round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    controller = get_simulation_controller()
    controller.stop_round(run_id, round_number)
    return {"status": "stopped", "run_id": run_id, "round_number": round_number}


@app.post("/api/runs/{run_id}/rounds/{round_number}/restart")
async def restart_specific_round(
    run_id: str,
    round_number: int,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Reset and re-run all agents in a specific round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    if batch_is_running() or round_is_running():
        raise HTTPException(
            status_code=409,
            detail="Another local model run is currently active. Stop it and wait for the current step to finish before restarting.",
        )
    controller = get_simulation_controller()
    controller.clear_stopped_round(run_id, round_number)
    run_store.restart_round(run_id, round_number)
    if round_number == 1:
        background_tasks.add_task(run_independent_assessments, run_id)
    else:
        background_tasks.add_task(run_mdt_round, run_id, round_number)
    return {"status": "queued", "run_id": run_id, "round_number": round_number}


@app.post("/api/runs/{run_id}/rounds/{round_number}/run-selected")
async def run_selected_agents(
    run_id: str,
    round_number: int,
    request: SelectedAgentsRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Run only a specified subset of agents in a given round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    if not request.agent_ids:
        raise HTTPException(status_code=400, detail="No agent IDs provided.")
    if batch_is_running() or round_is_running():
        raise HTTPException(
            status_code=409,
            detail="Another local model run is already active.",
        )
    controller = get_simulation_controller()
    for aid in request.agent_ids:
        controller.clear_stopped_agent(run_id, round_number, aid)
        run_store.restart_agent(run_id, round_number, aid)
    if round_number == 1:
        background_tasks.add_task(run_independent_assessments, run_id, request.agent_ids)
    else:
        background_tasks.add_task(run_mdt_round, run_id, round_number, request.agent_ids)
    return {
        "status": "queued",
        "run_id": run_id,
        "round_number": round_number,
        "selected_agents": request.agent_ids,
    }


@app.post("/api/runs/{run_id}/rounds/{round_number}/agents/{agent_id}/run")
async def run_individual_agent(
    run_id: str,
    round_number: int,
    agent_id: str,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    """Run or re-run a single agent in a specific round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    if batch_is_running() or round_is_running():
        raise HTTPException(
            status_code=409,
            detail="Another local model run is already active.",
        )
    controller = get_simulation_controller()
    controller.clear_stopped_agent(run_id, round_number, agent_id)
    run_store.restart_agent(run_id, round_number, agent_id)
    if round_number == 1:
        background_tasks.add_task(run_independent_assessments, run_id, [agent_id])
    else:
        background_tasks.add_task(run_mdt_round, run_id, round_number, [agent_id])
    return {
        "status": "queued",
        "run_id": run_id,
        "round_number": round_number,
        "agent_id": agent_id,
    }


@app.post("/api/runs/{run_id}/rounds/{round_number}/agents/{agent_id}/stop")
async def stop_individual_agent(
    run_id: str,
    round_number: int,
    agent_id: str,
) -> dict[str, object]:
    """Stop/cancel a single agent in a specific round."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    controller = get_simulation_controller()
    controller.stop_agent(run_id, round_number, agent_id)
    return {
        "status": "stopped",
        "run_id": run_id,
        "round_number": round_number,
        "agent_id": agent_id,
    }


@app.post("/api/runs/{run_id}/rounds/{round_number}/agents/{agent_id}/prioritize")
async def prioritize_individual_agent(
    run_id: str,
    round_number: int,
    agent_id: str,
) -> dict[str, object]:
    """Move a queued agent to the front of the active round batch queue."""
    _validate_round_number(round_number)
    _require_run_exists(run_id)
    controller = get_simulation_controller()
    controller.prioritize_agent(run_id, round_number, agent_id)
    return {
        "status": "prioritized",
        "run_id": run_id,
        "round_number": round_number,
        "agent_id": agent_id,
    }


@app.post("/api/runs/{run_id}/rounds/{round_number}")
async def start_mdt_round(
    run_id: str,
    round_number: int,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    if round_is_running() or batch_is_running():
        raise HTTPException(status_code=409, detail="Another local model run is already active.")
    await ensure_local_ollama_preflight()
    try:
        enforce_preflight_resource_budgets()
    except ResourceBudgetExceeded as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        summary = run_store.create_round_job(run_id, round_number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run or preceding round not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background_tasks.add_task(run_mdt_round, run_id, round_number)
    return summary


@app.get("/api/runs/{run_id}/rounds/{round_number}")
async def get_mdt_round(run_id: str, round_number: int) -> dict[str, object]:
    try:
        return run_store.get_round_summary(run_id, round_number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="MDT round not found.") from exc


@app.get("/api/runs/{run_id}/rounds/{round_number}/results")
async def get_mdt_round_results(run_id: str, round_number: int) -> dict[str, object]:
    try:
        return {
            "run_id": run_id,
            "round_number": round_number,
            "results": run_store.list_round_results(run_id, round_number),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="MDT round not found.") from exc


@app.get("/api/runs/{run_id}/rounds/{round_number}/quality-audit")
async def get_mdt_round_quality_audit(run_id: str, round_number: int) -> dict[str, object]:
    """Retrieve post-round quality audit results (U05-U08 flags) for a completed round."""
    try:
        # Verify run and round exist
        if round_number == 1:
            run_store.get_run(run_id)
        else:
            run_store.get_round_summary(run_id, round_number)
        audit = run_store.get_round_quality_audit(run_id, round_number)
        return {
            "run_id": run_id,
            "round_number": round_number,
            "quality_audit": audit,
            "has_audit": audit is not None,
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Run or round not found.") from exc


@app.post("/api/runs/{run_id}/rounds/{round_number}/resume")
async def resume_mdt_round(
    run_id: str,
    round_number: int,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    if round_is_running() or batch_is_running():
        raise HTTPException(status_code=409, detail="Another local model run is already active.")
    await ensure_local_ollama_preflight()
    try:
        enforce_preflight_resource_budgets()
    except ResourceBudgetExceeded as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        summary = run_store.get_round_summary(run_id, round_number)
        run_store.require_run_registry_version(run_id)
        if summary["status"] == "completed":
            raise HTTPException(status_code=409, detail="This round is already complete.")
        updated = prepare_round_resume(run_id, round_number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="MDT round not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    background_tasks.add_task(run_mdt_round, run_id, round_number)
    return updated


@app.get("/api/runs/{run_id}/report")
async def get_final_mdt_report(run_id: str) -> dict[str, object]:
    try:
        report = run_store.get_final_report(run_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Final Chair synthesis is not available yet.")
        return report
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Simulation run not found.") from exc






@app.post("/api/intakes")
async def create_pre_mdt_intake(request: IntakeSessionCreateRequest) -> dict[str, object]:
    """Start a new persisted, auditable pre-MDT intake session."""
    return create_intake_session(request.case)


@app.post("/api/cases/parse-intake")
@app.post("/api/intakes/parse")
async def parse_pre_mdt_intake_text(request: IntakeParseRequest) -> dict[str, object]:
    """Parse unstructured clinical text into structured intake fields, PHI alerts, and safety flags."""
    from app.services.intake.clinical_parser import parse_clinical_intake_text

    return parse_clinical_intake_text(request.raw_text, use_llm=request.use_llm)


@app.post("/api/intakes/{session_id}/reply")
async def reply_to_pre_mdt_intake(
    session_id: str, request: IntakeReplyRequest,
) -> dict[str, object]:
    """Parse a natural-language reply and append verified events into the intake audit chain."""
    from app.services.intake.question_engine import parse_conversational_reply

    try:
        session = get_intake_session(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Intake audit integrity verification failed.") from exc

    case = SyntheticCase.model_validate(session["case"])
    active_q = session["screening"].get("next_question")
    if request.active_domain:
        matched_q = next(
            (
                q
                for q in (session["screening"].get("questions") or [])
                if q.get("domain") == request.active_domain
                and (not request.active_field_id or q.get("field_id") == request.active_field_id)
            ),
            None,
        )
        active_q = matched_q or {"domain": request.active_domain, "field_id": request.active_field_id}
    active_q_key = active_q.get("question_key") if isinstance(active_q, dict) else None
    events = parse_conversational_reply(request.reply_text, active_question=active_q, case=case)
    try:
        for ev in events:
            session = record_intake_event(
                session_id,
                event_type=ev["event_type"],
                field_id=ev.get("field_id"),
                value=ev.get("value"),
                domain=ev.get("domain"),
                source_text=request.reply_text,
                question_key=active_q_key,
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    from app.services.intake.clinical_parser import parse_clinical_intake_text

    parsed_reply = parse_clinical_intake_text(request.reply_text, use_llm=False)
    extracted_updates: dict[str, object] = {
        ev["field_id"]: ev.get("value")
        for ev in events
        if ev.get("field_id")
    }
    reply_name = (parsed_reply.get("extracted_fields") or {}).get("patient_name") or session.get("extracted_patient_name")
    if reply_name:
        extracted_updates["patient_name"] = reply_name

    screening = session.get("screening") or {}
    return {
        "session": session,
        "applied_events": events,
        "extracted_updates": extracted_updates,
        "next_question": screening.get("next_question"),
        "phi_alerts": screening.get("phi_alerts", []),
        "safety_flags": screening.get("safety_flags", []),
    }


@app.patch("/api/intakes/{session_id}/sync-form")
@app.post("/api/intakes/{session_id}/sync")
async def sync_pre_mdt_intake_form(
    session_id: str, payload: dict[str, Any] = Body(...),
) -> dict[str, object]:
    """Sync live Page 2 form edits into an active INT-00 session and advance next_question."""
    from app.services.intake_store import sync_intake_session_form

    try:
        return sync_intake_session_form(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/intakes/{session_id}")
async def get_pre_mdt_intake(session_id: str) -> dict[str, object]:
    """Return current intake snapshot, screening and verified append-only event history."""
    try:
        return get_intake_session(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Intake audit integrity verification failed.") from exc


@app.post("/api/intakes/{session_id}/events")
async def append_pre_mdt_intake_event(
    session_id: str, request: IntakeEventRequest,
) -> dict[str, object]:
    """Record an answer, correction or explicit domain decline without overwriting history."""
    try:
        return record_intake_event(
            session_id,
            event_type=request.event_type,
            field_id=request.field_id,
            value=request.value,
            domain=request.domain,
            source_text=request.source_text,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/intakes/{session_id}/accept")
async def accept_pre_mdt_intake(
    session_id: str, request: IntakeAcceptRequest,
) -> dict[str, object]:
    """Explicitly accept a saved case while preserving all outstanding gaps."""
    try:
        return accept_intake_with_gaps(session_id, confirmed=request.confirmed)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc




@app.post("/api/intakes/{session_id}/promote")
async def promote_pre_mdt_intake(
    session_id: str, request: IntakePromoteRequest,
) -> dict[str, object]:
    """Create an immutable patient case version from an accepted, audited intake."""
    try:
        return promote_accepted_intake_to_patient(
            session_id,
            patient_name=request.patient_name,
            patient_id=request.patient_id or request.existing_patient_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Intake session not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/cases/screen-intake")
async def screen_pre_mdt_intake(request: CaseIntakeScreenRequest) -> dict[str, object]:
    """Identify missing intake information before MDT; never infer or fill values."""
    try:
        return screen_case_intake(
            request.case,
            declined_domains=request.declined_domains,
            use_llm_questions=request.use_llm_questions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/cases/validate", response_model=CaseValidationResult)
async def validate_case(case: SyntheticCase) -> CaseValidationResult:
    warnings = build_case_validation_warnings(case)
    if not case.known_unknowns:
        warnings.append("No explicit known-unknowns were listed; review for missing case details.")
    return CaseValidationResult(valid=True, warnings=warnings)


@app.get("/api/evidence/stats", response_model=EvidenceStatsResponse)
async def evidence_stats() -> EvidenceStatsResponse:
    from app.services.evidence.store import get_evidence_stats, initialize_evidence_tables, seed_curated_landmark_trials

    initialize_evidence_tables()
    if get_evidence_stats()["total_items"] == 0:
        seed_curated_landmark_trials()
    return EvidenceStatsResponse(**get_evidence_stats())


@app.get("/api/evidence", response_model=EvidenceSearchResponse)
async def list_evidence(
    query: str | None = None,
    disease_site: str | None = None,
    source_type: str | None = None,
    biomarker: str | None = None,
    modality: str | None = None,
    year_min: int | None = None,
    year_max: int | None = None,
    curated_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> EvidenceSearchResponse:
    from app.services.evidence.store import initialize_evidence_tables, search_evidence, seed_curated_landmark_trials

    initialize_evidence_tables()
    res = search_evidence(
        query=query,
        disease_site=disease_site,
        source_type=source_type,
        biomarker=biomarker,
        modality=modality,
        year_min=year_min,
        year_max=year_max,
        curated_only=curated_only,
        limit=max(1, min(200, limit)),
        offset=max(0, offset),
    )
    if res["total"] == 0 and not any((query, disease_site, source_type, biomarker, modality, year_min, year_max)):
        seed_curated_landmark_trials()
        res = search_evidence(limit=max(1, min(200, limit)), offset=max(0, offset))
    return EvidenceSearchResponse(**res)


class _EvidenceApiUpdateRequest(BaseModel):
    providers: list[dict[str, Any]] = []
    delete_ids: list[str] = []


class _EvidenceApiTestRequest(BaseModel):
    provider_id: str | None = None


@app.get("/api/evidence/apis")
async def get_evidence_apis() -> dict[str, object]:
    """Return configured Evidence Grid API providers with masked secrets."""
    from app.services.evidence.api_settings_store import list_evidence_api_settings

    return {"providers": list_evidence_api_settings(include_secrets=False)}


@app.put("/api/evidence/apis")
async def save_evidence_apis(request: _EvidenceApiUpdateRequest) -> dict[str, object]:
    """Save Evidence API toggles, base URLs, masked keys, emails, and custom providers."""
    from app.services.evidence.api_settings_store import upsert_evidence_api_settings

    try:
        updated = upsert_evidence_api_settings(request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"providers": updated}


@app.post("/api/evidence/apis/test")
async def test_evidence_apis(request: _EvidenceApiTestRequest) -> dict[str, object]:
    """Test live connectivity for one saved Evidence API provider or all enabled providers."""
    from app.services.evidence.providers import test_evidence_api_connections

    try:
        results = test_evidence_api_connections(provider_id=request.provider_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"results": results}


@app.get("/api/evidence/{evidence_id}", response_model=EvidenceItemOut)
async def get_evidence_detail(evidence_id: str) -> EvidenceItemOut:
    from app.services.evidence.store import get_evidence_item, initialize_evidence_tables

    initialize_evidence_tables()
    item = get_evidence_item(evidence_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Evidence item not found.")
    return EvidenceItemOut(**item)


@app.post("/api/evidence/sync", response_model=EvidenceSyncResponse)
async def trigger_evidence_sync(request: EvidenceSyncRequest) -> EvidenceSyncResponse:
    from app.services.evidence.sync_service import sync_evidence

    res = sync_evidence(
        disease_site=request.disease_site,
        query=request.query,
        providers=request.providers,
        max_per_provider=request.max_per_provider,
    )
    return EvidenceSyncResponse(**res)


class _EvidenceResolveRequest(BaseModel):
    source_ids: list[str] = []


@app.post("/api/evidence/resolve")
async def resolve_evidence_batch(request: _EvidenceResolveRequest) -> dict[str, object]:
    """Resolve multiple cited source_ids against SQLite evidence_items and ReferenceCatalogue."""
    from app.services.evidence.citation_gate import normalize_source_id
    from app.services.evidence.store import find_evidence_by_identifier, initialize_evidence_tables
    from app.services.reference_catalogue import get_active_reference_catalogue

    initialize_evidence_tables()
    cat_entries = get_active_reference_catalogue()
    cat_lookup: dict[str, Any] = {}
    for entry in cat_entries:
        cat_lookup[entry.source_id.upper()] = entry
        for alias in entry.aliases or []:
            cat_lookup[alias.upper()] = entry

    items: dict[str, dict[str, object]] = {}
    unresolved_ids: list[str] = []

    for raw_id in request.source_ids:
        norm_id = normalize_source_id(raw_id)
        if not norm_id:
            continue
        db_row = find_evidence_by_identifier(norm_id)
        if db_row is not None:
            items[raw_id] = EvidenceItemOut(**db_row).model_dump()
            continue
        cat_entry = cat_lookup.get(norm_id.upper())
        if cat_entry is not None:
            pub_year = int(cat_entry.publication_date[:4]) if cat_entry.publication_date[:4].isdigit() else None
            passages = [
                str(p.get("summary") or p.get("passage") or "").strip()
                for p in (cat_entry.key_passages or [])[:2]
                if isinstance(p, dict)
            ]
            rec_text = "; ".join(p for p in passages if p) or None
            doi_or_url = cat_entry.doi_or_url or ""
            resolved = EvidenceItemOut(
                evidence_id=cat_entry.source_id,
                source_type=cat_entry.source_type,
                title=cat_entry.title,
                short_name=cat_entry.source_id,
                journal_or_org=cat_entry.organization,
                publication_year=pub_year,
                publication_date=cat_entry.publication_date,
                doi=doi_or_url if doi_or_url.startswith("10.") else None,
                url=doi_or_url if doi_or_url.startswith("http") else None,
                disease_site=", ".join(cat_entry.topics[:2]) if cat_entry.topics else "Oncology",
                level_of_evidence=cat_entry.edition_or_version,
                clinical_recommendation=rec_text,
                abstract_snippet=rec_text,
                fetched_at=cat_entry.update_date or cat_entry.publication_date or "catalogue",
            )
            items[raw_id] = resolved.model_dump()
            continue
        unresolved_ids.append(raw_id)

    return {"items": items, "unresolved_ids": unresolved_ids}


@app.post("/api/evidence/verify-citations", response_model=CitationVerifyResponse)
async def verify_evidence_citations(request: CitationVerifyRequest) -> CitationVerifyResponse:
    from app.services.evidence.citation_gate import verify_citations_against_grid

    res = verify_citations_against_grid(
        request.text,
        allowed_ids=set(request.allowed_ids or []),
    )
    return CitationVerifyResponse(**res)


@app.get("/api/llm/settings", response_model=LlmSettingsResponse)
async def read_llm_settings() -> LlmSettingsResponse:
    from app.services.llm.settings_store import get_llm_settings

    return LlmSettingsResponse(**get_llm_settings(include_secrets=False))


@app.put("/api/llm/settings", response_model=LlmSettingsResponse)
async def save_llm_settings(request: LlmSettingsUpdateRequest) -> LlmSettingsResponse:
    from app.services.llm.settings_store import update_llm_settings

    try:
        updated = update_llm_settings(request.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return LlmSettingsResponse(**updated)


@app.get("/api/llm/providers", response_model=LlmProviderCatalogResponse)
async def list_llm_providers() -> LlmProviderCatalogResponse:
    from app.services.llm.settings_store import get_provider_catalog

    return LlmProviderCatalogResponse(providers=get_provider_catalog())


@app.post("/api/llm/test-provider", response_model=LlmProviderTestResponse)
async def test_llm_provider(request: LlmProviderTestRequest) -> LlmProviderTestResponse:
    from app.services.llm.router import test_provider_connection
    from app.services.llm.settings_store import validate_provider_base_url

    if request.base_url:
        try:
            validate_provider_base_url(request.base_url)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    res = await test_provider_connection(
        request.provider,
        model=request.model,
        api_key=request.api_key,
        base_url=request.base_url,
    )
    return LlmProviderTestResponse(**res)


def mount_frontend_assets(application: FastAPI, dist_directory: Path) -> bool:
    """Mount a completed Vite build after API routes; return False when no build exists."""
    index_file = dist_directory / "index.html"
    if not index_file.is_file():
        return False
    application.mount(
        "/",
        StaticFiles(directory=str(dist_directory), html=True),
        name="frontend",
    )
    return True


def _frontend_dist_directory() -> Path:
    """Resolve frontend assets in both source and PyInstaller onedir layouts."""
    if getattr(sys, "frozen", False):
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    else:
        bundle_root = Path(__file__).resolve().parents[2]
    return bundle_root / "frontend" / "dist"


# In development the Vite server owns the UI. In an installed build the bundled
# static assets are served by this same FastAPI process on the API origin.
FRONTEND_STATIC_MOUNTED = mount_frontend_assets(app, _frontend_dist_directory())
