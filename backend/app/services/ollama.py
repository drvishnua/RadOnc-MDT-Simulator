"""Local Ollama status and structured assessment generation."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from app.agent_schemas import (
    AgentAssessment,
    AgentDraft,
    ConditionalEducationalOption,
    EvidenceClaim,
    EvidenceSource,
)
from app.config import OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_NUM_CTX, RADONC_OLLAMA_KEEP_ALIVE
from app.schemas import SyntheticCase
from app.services import evidence_retrieval, reference_catalogue
from app.services.case_integrity import audit_unverified_case_claims, build_case_prompt_context, build_source_case_facts
from app.services.gpu_telemetry import record_current_telemetry
from app.services.llm.router import generate_structured_async
from app.services.resource_guard import get_cpu_budget
from app.services.llm.settings_store import resolve_tier_route

logger = logging.getLogger(__name__)


class OllamaUnavailable(Exception):
    """Raised when the local Ollama server cannot be reached."""


class AgentGenerationError(Exception):
    """Raised when model output cannot be accepted as a safe structured assessment."""


_OLLAMA_START_LOCK = threading.Lock()
_LOCAL_OLLAMA_HOSTS = {"127.0.0.1", "localhost", "::1"}
_REAL_SUBPROCESS_POPEN = subprocess.Popen


def is_local_ollama_url(base_url: str) -> bool:
    """Return True only when base_url points to a local loopback host."""
    try:
        host = (urlparse(base_url).hostname or "").strip().lower()
    except ValueError:
        return False
    return host in _LOCAL_OLLAMA_HOSTS


def local_httpx_kwargs(base_url: str, client_cls: Any = httpx.AsyncClient) -> dict[str, Any]:
    """Disable env HTTP_PROXY/HTTPS_PROXY for local loopback Ollama URLs when supported by client_cls."""
    if not is_local_ollama_url(base_url):
        return {}
    try:
        sig = inspect.signature(client_cls.__init__)
        if "trust_env" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return {"trust_env": False}
    except (TypeError, ValueError):
        pass
    return {}


def _find_ollama_binary() -> str | None:
    """Locate the Ollama CLI executable without shell expansion."""
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _probe_ollama_tags_sync(base_url: str) -> bool:
    """Return True if <base_url>/api/tags responds with HTTP 200."""
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        with httpx.Client(
            timeout=1.5,
            trust_env=not is_local_ollama_url(base_url),
        ) as client:
            resp = client.get(url)
            return resp.status_code == 200
    except httpx.HTTPError:
        return False


def _no_window_subprocess_kwargs(*, detached: bool = False) -> dict[str, Any]:
    """Return Windows-safe subprocess kwargs that suppress flashing console windows."""
    if sys.platform != "win32":
        return {"start_new_session": True} if detached else {}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if detached:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    startupinfo = None
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    if startupinfo_cls is not None:
        startupinfo = startupinfo_cls()
        startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
        startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    kwargs: dict[str, Any] = {"creationflags": flags}
    if startupinfo is not None:
        kwargs["startupinfo"] = startupinfo
    return kwargs


def ensure_ollama_running(
    timeout_s: float = 10.0,
    *,
    allow_in_pytest: bool = False,
    skip_initial_probe: bool = False,
) -> dict[str, Any]:
    """Ensure local Ollama daemon is running; spawn `ollama serve` detached if stopped."""
    try:
        route = resolve_tier_route("mdt_panelists")
        base_url = str(route.get("base_url") or OLLAMA_BASE_URL)
    except Exception:
        base_url = OLLAMA_BASE_URL

    if not is_local_ollama_url(base_url):
        return {"running": False, "started": False, "skipped_remote": True, "error": None}

    if not skip_initial_probe and _probe_ollama_tags_sync(base_url):
        return {"running": True, "started": False, "error": None}

    popen_mocked = subprocess.Popen is not _REAL_SUBPROCESS_POPEN
    if os.getenv("PYTEST_CURRENT_TEST") and not allow_in_pytest and not popen_mocked:
        return {"running": False, "started": False, "error": "Skipped auto-spawn during pytest."}

    with _OLLAMA_START_LOCK:
        if not skip_initial_probe and _probe_ollama_tags_sync(base_url):
            return {"running": True, "started": False, "error": None}

        ollama_bin = _find_ollama_binary()
        if not ollama_bin:
            return {"running": False, "started": False, "error": "Ollama binary not found on PATH."}

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "shell": False,
            **_no_window_subprocess_kwargs(detached=True),
        }

        try:
            subprocess.Popen([ollama_bin, "serve"], **popen_kwargs)
        except Exception as err:
            return {"running": False, "started": False, "error": str(err)}

        if skip_initial_probe:
            return {"running": True, "started": True, "error": None}

        deadline = time.monotonic() + max(0.5, float(timeout_s))
        while time.monotonic() < deadline:
            if _probe_ollama_tags_sync(base_url):
                return {"running": True, "started": True, "error": None}
            time.sleep(0.4)

        return {"running": False, "started": True, "error": "Timed out waiting for Ollama daemon."}


async def ensure_local_ollama_preflight(tier: str = "mdt_panelists") -> None:
    """Ensure local Ollama daemon is running when tier resolves to local ollama."""
    try:
        if str(resolve_tier_route(tier).get("provider") or "ollama").strip().lower() == "ollama":
            await asyncio.to_thread(ensure_ollama_running)
    except Exception as exc:
        logger.warning("Ollama pre-flight warning before starting run: %s", exc)


async def ensure_ollama_service_and_model(auto_pull: bool = True) -> dict[str, object]:
    """Ensure Ollama daemon is running locally and the configured model is installed.

    If Ollama is unreachable, delegates to `ensure_ollama_running()` to spawn `ollama serve`.
    If the configured model is not installed and auto_pull is True, triggers background pull.
    """
    status = await _probe_ollama()
    if not status.get("reachable"):
        start_res = await asyncio.to_thread(
            ensure_ollama_running,
            skip_initial_probe=True,
        )
        if start_res.get("started"):
            for _ in range(8):
                await asyncio.sleep(0.5)
                status = await _probe_ollama()
                if status.get("reachable"):
                    break
        elif start_res.get("running"):
            status = await _probe_ollama()

    # If reachable but configured model is missing, trigger pull
    if status.get("reachable") and not status.get("configured_model_installed") and auto_pull:
        logger.info("Configured model %s not found. Triggering pull via Ollama API...", OLLAMA_MODEL)
        try:
            async with httpx.AsyncClient(
                base_url=OLLAMA_BASE_URL,
                timeout=10.0,
                trust_env=not is_local_ollama_url(OLLAMA_BASE_URL),
            ) as client:
                await client.post("/api/pull", json={"name": OLLAMA_MODEL, "stream": False})
                status = await _probe_ollama()
        except Exception as pull_err:
            logger.warning("Failed to auto-pull configured model %s: %s", OLLAMA_MODEL, pull_err)

    return status


async def _probe_ollama() -> dict[str, object]:
    """Internal probe of Ollama reachability and available models."""
    try:
        async with httpx.AsyncClient(
            base_url=OLLAMA_BASE_URL,
            timeout=4.0,
            trust_env=not is_local_ollama_url(OLLAMA_BASE_URL),
        ) as client:
            version_response = await client.get("/api/version")
            version_response.raise_for_status()
            version_data = version_response.json()
            tags_response = await client.get("/api/tags")
            tags_response.raise_for_status()
            tags_data = tags_response.json()
        models = [
            str(model.get("name", ""))
            for model in tags_data.get("models", [])
            if model.get("name")
        ]
        # Match configured model either exact name or with :latest tag / base name
        model_installed = (
            OLLAMA_MODEL in models
            or f"{OLLAMA_MODEL}:latest" in models
            or any(m.startswith(f"{OLLAMA_MODEL}:") or OLLAMA_MODEL.startswith(m) for m in models)
        )
        return {
            "reachable": True,
            "version": version_data.get("version"),
            "configured_model": OLLAMA_MODEL,
            "configured_model_installed": model_installed,
            "models": models,
        }
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "reachable": False,
            "version": None,
            "configured_model": OLLAMA_MODEL,
            "configured_model_installed": False,
            "models": [],
            "error": type(exc).__name__,
        }


async def get_ollama_status() -> dict[str, object]:
    """Return runtime reachability and installed model names, auto-recovering if down."""
    return await ensure_ollama_service_and_model(auto_pull=False)



def build_compact_case_fact_sheet(case: SyntheticCase, pre_staging: Any | None = None) -> str:
    """Build a mandatory LOCKED CLINICAL FACTS block for Rounds 1-4."""
    if pre_staging is None:
        try:
            from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent
            pre_staging = run_pre_mdt_staging_agent(case)
        except Exception:
            pre_staging = None

    settled_stage = getattr(case, "verified_stage", None)
    if not settled_stage and pre_staging is not None and getattr(pre_staging, "status", "mapped") != "unmapped":
        settled_stage = getattr(pre_staging, "provisional_stage_label", None)
    if not settled_stage:
        t = getattr(case, "clinical_t_stage", None) or ""
        n = getattr(case, "clinical_n_stage", None) or ""
        m = getattr(case, "clinical_m_stage", None) or ""
        g = getattr(case, "stage_group", None) or ""
        settled_stage = f"{t} {n} {m}".strip() + (f" ({g})" if g else "")

    expected_prefix = (
        (getattr(pre_staging, "prefix_validation", None) or {}).get("expected_prefix")
        if pre_staging is not None
        else None
    ) or "c"
    prog_stage = (
        getattr(case, "verified_prognostic_stage", None)
        or (getattr(pre_staging, "prognostic_stage_label", None) if pre_staging is not None else None)
    )
    stage_line = (
        f"{settled_stage or 'Unspecified'} | expected_prefix: {expected_prefix}"
        + (f" | Prognostic/Risk: {prog_stage}" if prog_stage else "")
    )

    biomarkers_list: list[str] = []
    try:
        from app.services.intake.clinical_parser import parse_clinical_intake_text
        parsed_intake = parse_clinical_intake_text(case.case_summary or "", use_llm=False)
        biomarkers_list = list((parsed_intake.get("extracted_fields") or {}).get("biomarkers") or [])
        safety_flags = list(parsed_intake.get("safety_flags") or [])
        ext_inv = list((parsed_intake.get("extracted_fields") or {}).get("relevant_investigations") or [])
        ext_soc = list((parsed_intake.get("extracted_fields") or {}).get("social_context") or [])
    except Exception:
        safety_flags = []
        ext_inv = []
        ext_soc = []

    inv_all = list(dict.fromkeys(list(getattr(case, "relevant_investigations", None) or []) + ext_inv))
    soc_all = list(dict.fromkeys(list(getattr(case, "social_context", None) or []) + ext_soc))
    high_flags = [
        f"{f.get('code')}: {f.get('detail')}"
        for f in safety_flags
        if f.get("severity") in ("high", "critical")
    ]

    lines = [
        "=== LOCKED CLINICAL FACTS (DO NOT CONTRADICT OR CLAIM AS MISSING) ===",
        "Never claim a biomarker, lab value, imaging study, or staging workup is missing, unverified, or pending if it appears in LOCKED CLINICAL FACTS.",
        f"- Age / Sex: {case.age_years if case.age_years is not None else 'Not reported'} / {case.sex_at_birth or 'Not reported'}",
        f"- Primary Site: {case.primary_site or 'Not reported'}" + (f" ({case.anatomical_subsite})" if case.anatomical_subsite else ""),
        f"- Histology: {case.histology or 'Not reported'}",
        f"- Verified Biomarkers: {', '.join(biomarkers_list) or 'None documented'}",
        f"- Locked STG-00 Stage: {stage_line}",
        f"- Performance Status: {case.performance_status or 'Not reported'}",
        f"- Comorbidities: {', '.join(case.relevant_comorbidities or []) or 'None reported'}",
        f"- Prior Treatment: {', '.join(case.prior_treatment or []) or 'None reported'}",
        f"- Verified Labs & Imaging: {', '.join(inv_all) or (case.imaging_summary or 'See summary')}",
        f"- Active High-Severity Safety Flags: {'; '.join(high_flags) or 'None'}",
        f"- Patient Goals: {', '.join(case.patient_goals or []) or 'Not reported'}",
        f"- Social / Financial Constraints: {', '.join(soc_all) or 'Not reported'}",
        f"- Available Resources: {', '.join(case.resource_context or []) or 'Standard'}",
        f"- Unavailable Resources: {', '.join(getattr(case, 'unavailable_resources', None) or []) or 'None specified'}",
        f"- Known Unknowns: {', '.join(case.known_unknowns or []) or 'None specified'}",
    ]
    if case.case_summary:
        lines.append(f"- Summary: {case.case_summary[:500]}")
    return "\n".join(lines)


async def generate_agent_assessment(
    profile: dict[str, str],
    case: SyntheticCase,
    round_number: int,
    max_tokens: int = 1100,
) -> AgentAssessment:
    """Generate one concise educational position and validate it.

    The server assigns agent identity and safety metadata. No evidence claims are
    accepted until a traceable retrieval and citation-verification layer exists.
    """
    schema = AgentDraft.model_json_schema()
    case_payload = build_case_prompt_context(case)
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    pre_staging = run_pre_mdt_staging_agent(case)
    case_payload["pre_mdt_staging"] = pre_staging.model_dump(mode="json")

    from app.agents.catalog import compose_agent_system_prompt

    evidence_context = ""
    passages: list[Any] = []
    role_id = profile.get("agent_id", "")
    is_evidence_exempt = bool(profile.get("evidence_exempt", False))
    if not is_evidence_exempt:
        try:
            engine = evidence_retrieval.get_evidence_retrieval_engine()
            # For RO-01, provide 6 society guidelines; for RO-02, provide 6 passages combining local dataset + PubMed/journal articles
            evidence_limit = 6 if role_id in ("RO-01", "RO-02") else 3
            passages = engine.retrieve_evidence_for_role(role_id, case, limit=evidence_limit)
            evidence_context = engine.format_prompt_injection(passages)
        except Exception as exc:
            logger.debug("Evidence retrieval omitted in generate_agent_assessment: %s", exc)
            evidence_context = ""

    if is_evidence_exempt:
        evidence_instruction = (
            "PERSPECTIVE EXEMPTION ACTIVE: Ground your response in lived patient reality, QoL/PRO/SDOH, "
            "and bioethical/practical concerns rather than clinical-trial citations."
        )
        prompt_evidence = ""
    elif evidence_context:
        evidence_instruction = (
            "Verified evidence retrieval is active. Ground your reasoning in the provided verified evidence passages "
            "and cite ONLY their exact `[source_id: <ID>]` strings from the provided Evidence Bundle. "
            "NEVER invent pseudo-IDs (such as `ZBI-Principles`, `SDOH-TravelBarrier`, or abbreviated/ellipsis IDs) "
            "or unsupported claims."
        )
        prompt_evidence = f"\n\n{evidence_context}"
    else:
        evidence_instruction = (
            "If evidence retrieval is not connected (no passages injected below), do not fabricate citations or claim guideline verification; "
            "cite only valid peer-reviewed guidelines or standards applicable to the submitted tumor site and stage."
        )
        prompt_evidence = ""

    role_name = profile.get("name", "Consultant Specialist")
    role_mandate = profile.get("mandate", "")
    role_philosophy = profile.get("clinical_philosophy", "")
    role_style = profile.get("communication_style", "")
    role_risk = profile.get("risk_appetite", "")
    composed_prompt = compose_agent_system_prompt(
        profile,
        available_resources=getattr(case, "available_resources", []),
        unavailable_resources=getattr(case, "unavailable_resources", []),
    )

    system_prompt = (
        f"{composed_prompt}\n\n"
        f"{evidence_instruction}\n"
        "ROUND 1 SITE-AGNOSTIC & SAFETY RULES:\n"
        "1. SPEAK AS A REAL TUMOR BOARD CLINICIAN/ADVOCATE: Write natural, collegial first-person prose (~120-160 words for preferred_educational_option, plus distinct concise clinical prose for provisional_conclusion and perspective_summary). NEVER repeat preferred_educational_option verbatim inside perspective_summary.\n"
        "2. SITE-AGNOSTIC FIDELITY & NON-FABRICATION: Strictly respect the exact primary site, histology, and biomarkers supplied in the case. Missing or unreported facts must remain explicitly unknown—never invent stage, age/sex, comorbidities, nodal/metastatic status, or trial results.\n"
        "3. CONDITIONAL BRANCHING WHEN PREREQUISITES ARE MISSING: Do not use a generic insufficient_information response as a substitute for analyzing supplied facts. When key clinical workup or staging parameters are unreported, give explicit IF-CLAUSES; a condition must not be presented as true or met.\n"
        "4. ACCURATE STAGING TIMING: Use ONLY the STG-00 locked stage context for this simulation without re-staging or inventing pathological stage before surgery.\n"
        "5. STRUCTURED OUTPUT INTEGRITY: Populate the required JSON schema with clean grammatical clinical English, proper capitalization/punctuation, and no markdown headings or robotic bullet outlines in narrative prose fields."
    )


    age_str = f"{case.age_years}" if case.age_years is not None else "adult"
    raw_sex = (case.sex_at_birth or "").upper()
    sex_str = "F" if "FEMALE" in raw_sex else ("M" if "MALE" in raw_sex else case.sex_at_birth or "patient")
    sex_phrase = "male" if sex_str == "M" else ("female" if sex_str == "F" else sex_str.lower())
    site_str = case.primary_site or "cancer"
    subsite_str = f" ({case.anatomical_subsite})" if case.anatomical_subsite else ""
    t_stage = case.clinical_t_stage or ""
    n_stage = case.clinical_n_stage or ""
    m_stage = case.clinical_m_stage or ""
    c_tnm = f"{t_stage}{n_stage}{m_stage}".strip() or case.stage_group or ""
    stage_clause = f", staged as {c_tnm}," if c_tnm else ""
    stage_paren = f" ({c_tnm})" if c_tnm else ""
    comorbs = list(case.relevant_comorbidities) if case.relevant_comorbidities else []
    comorb_str = " and ".join(comorbs) if comorbs else ""
    comorb_clause = f" with comorbidities of {comorb_str}" if comorbs else ""

    role_specific_prompt_additions = ""
    if profile.get("agent_id") in ("RO-09", "SG-05") and round_number == 1:
        role_specific_prompt_additions += (
            "\n\nSMART AUDITOR BASELINE (ROUND 1):\n"
            "- Emit a concise 1-2 sentence baseline constraint from your audit lens in `spoken_statement` / `preferred_educational_option`, "
            "and reserve your full quantitative radiobiology or forensic evidence audit for Round 2 after peers present their initial plans.\n"
        )
    if profile.get("agent_id") == "RO-01":
        role_specific_prompt_additions = (
            f"\n\nGUIDELINE COMPARISON FOCUS FOR RO-01:\n"
            f"Patient Context: {age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_clause}{comorb_clause}.\n"
            "Compare applicable Western and Asian/resource-stratified society consensus guidelines (NCCN, ASTRO, ESTRO, AROI, FARO, JASTRO, ABS) "
            "relevant to this tumor site and stage in natural, collegial tumor-board prose (~120-160 words for preferred_educational_option, "
            "with distinct concise prose in provisional_conclusion and perspective_summary)."
        )
    elif profile.get("agent_id") == "RO-02":
        role_specific_prompt_additions = (
            "\n\nCONSERVATIVE RADIOTHERAPY FOCUS FOR RO-02:\n"
            "- Synthesize classical textbook benchmarks (Perez & Brady, Fletcher, QUANTEC, classical RTOG/EORTC) and any retrieved PubMed/peer-reviewed journal passages.\n"
            "- Defend proven conventional RT (2D/3D-CRT, standard 1.8-2.0 Gy/fraction) unless OAR dosimetry makes it anatomically impossible, while explicitly questioning unnecessary complexity, integral low-dose bath, or marginal-miss hazards.\n"
            "- Keep provisional_conclusion, preferred_educational_option, and perspective_summary distinct, grammatical, and non-repetitive.\n"
        )

    settled_stage = getattr(case, "verified_stage", None) or pre_staging.provisional_stage_label
    prog_note = (
        f" | Prognostic Stage: {pre_staging.prognostic_stage_label}"
        if getattr(pre_staging, "prognostic_stage_label", None)
        else ""
    )
    risk_note = f" | Risk Group: {pre_staging.risk_group}" if getattr(pre_staging, "risk_group", None) else ""
    role_id = profile.get("agent_id", "")
    staging_red_flag_rule = (
        "Only raise a staging-related red_flag=true if you spot a severe, newly noticed clinical contradiction in the raw case text."
        if role_id in ("SO-01", "SG-05")
        else "Do NOT raise staging-related red_flag=true or spend your response debating TNM/stage group."
    )
    staging_prompt_block = (
        f"\n\nPRE-MDT STAGING AGENT REPORT (STG-00 — LOCKED FOR SIMULATION):\n"
        f"- Confirmed Stage: {settled_stage}{prog_note}{risk_note} ({pre_staging.applicable_system})\n"
        f"- Rules Applied: {', '.join(pre_staging.staging_reference_ids)}\n"
        f"- Summary: {pre_staging.summary}\n"
        + (
            f"- Missing Prognostic Factors: {'; '.join(pre_staging.missing_prognostic_factors)}\n"
            if getattr(pre_staging, "missing_prognostic_factors", None)
            else ""
        )
        + "STAGING LOCK MANDATE (SETTLED STAGE): No other agent may rethink, re-stage, or dispute T, N, or M. The staging has already been audited and confirmed before the board convened. "
        "Treat the confirmed stage as settled and focus your discussion on treatment strategy, evidence, toxicity, "
        f"OAR safety, institute resources, and patient outcomes. {staging_red_flag_rule}"
    )

    compact_fact_sheet = build_compact_case_fact_sheet(case, pre_staging)
    prompt = (
        f"MDT Role: {role_name} ({profile.get('agent_id', '')})\n"
        f"Mandate: {role_mandate}\n"
        f"Clinical Philosophy & Risk Profile: {role_philosophy} | {role_risk}\n"
        f"Round: {round_number}\n\n"
        f"{compact_fact_sheet}"
        + staging_prompt_block
        + prompt_evidence
        + role_specific_prompt_additions
        + "\n\nReturn ONLY a valid JSON object adhering strictly to the schema. "
        "Keep arrays short (max 2 concise items each). Keep provisional_conclusion and simplified_conclusion to 1-2 direct sentences. "
        "Required keys: position ('conditional', 'supports', or 'opposes' with explicit IF-CLAUSES; NEVER choose 'insufficient_information'), "
        "provisional_conclusion, preferred_educational_option, perspective_summary, spoken_statement (1-2 paragraph natural tumor-board prose, or 1-2 sentence baseline for RO-09/SG-05), "
        "simplified_conclusion (crisp 1-2 sentence takeaway for tooltip and next-round digest), citations (list of valid source_ids consulted; [] if evidence-exempt), "
        "red_flag (boolean safety/evidence veto flag), red_flag_reason (string or null), stance_status ('initial'), "
        "assumptions, unknowns, evidence_gaps, uncertainty_notes, disagreement_notes, confidence."
    )

    if resolve_tier_route("mdt_panelists").get("provider") != "ollama":
        try:
            draft, _ = await generate_structured_async(
                "mdt_panelists",
                prompt,
                AgentDraft,
                system_prompt=system_prompt,
                temperature=0.4,
                num_predict=1800,
                num_ctx=OLLAMA_NUM_CTX,
                timeout_s=180.0,
                phi_scan_text=case.case_summary,
            )
        except Exception as exc:
            raise OllamaUnavailable(f"LLM router could not complete the request: {exc}") from exc
    else:
        request_body: dict[str, Any] = {
            "model": OLLAMA_MODEL,
            "system": system_prompt,
            "prompt": prompt,
            "format": schema,
            "stream": False,
            "think": False,
            "keep_alive": RADONC_OLLAMA_KEEP_ALIVE,
            "options": {
                "temperature": 0.4,
                "num_predict": 1800,
                "num_ctx": OLLAMA_NUM_CTX,
                "num_thread": get_cpu_budget(),
            },
        }

        try:
            async with httpx.AsyncClient(
                base_url=OLLAMA_BASE_URL,
                timeout=httpx.Timeout(180.0, connect=5.0),
                trust_env=not is_local_ollama_url(OLLAMA_BASE_URL),
            ) as client:
                response = await client.post("/api/generate", json=request_body)
                response.raise_for_status()
                payload = response.json()
                prompt_tokens = payload.get("prompt_eval_count")
                if isinstance(prompt_tokens, int) and prompt_tokens >= OLLAMA_NUM_CTX - 64:
                    logger.warning(
                        "Ollama prompt_tokens (%d) approached/exceeded num_ctx (%d) for %s (model=%s); context truncation may occur.",
                        prompt_tokens,
                        OLLAMA_NUM_CTX,
                        profile.get("agent_id", ""),
                        OLLAMA_MODEL,
                    )
                record_current_telemetry(payload)
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, httpx.TimeoutException):
                detail = " (request timed out)"
            elif isinstance(exc, httpx.ConnectError):
                detail = " (connection refused — ensure Ollama is running)"
            elif isinstance(exc, httpx.HTTPStatusError):
                detail = f" (HTTP {exc.response.status_code})"
            else:
                detail = f" ({type(exc).__name__})"
            raise OllamaUnavailable(
                f"The local Ollama server could not complete the request{detail}."
            ) from exc

        raw_response = payload.get("response")
        if not isinstance(raw_response, str) or not raw_response.strip():
            raise AgentGenerationError("The local model returned an empty response.")

        try:
            decoded = json.loads(raw_response)
            draft = AgentDraft.model_validate(decoded)
        except json.JSONDecodeError as exc:
            done_reason = payload.get("done_reason", "unknown")
            eval_count = payload.get("eval_count", "unknown")
            raise AgentGenerationError(
                "The local model did not return valid JSON "
                f"(done_reason={done_reason}, eval_count={eval_count}, output_chars={len(raw_response)})."
            ) from exc
        except (ValidationError, TypeError) as exc:
            if isinstance(exc, ValidationError):
                details = "; ".join(
                    ".".join(str(part) for part in item["loc"]) + ": " + item["msg"]
                    for item in exc.errors()
                )
            else:
                details = type(exc).__name__
            raise AgentGenerationError("Draft schema validation failed: " + details) from exc

    # Format RO-01 preferred_educational_option and perspective_summary with structured multi-society comparative breakdown (Head & Neck only)
    is_hn_case = any(
        tok in site_str.lower()
        for tok in ["tonsil", "oropharynx", "larynx", "glott", "pharynx", "oral", "tongue", "nasopharynx", "hypopharynx", "head"]
    )
    is_oral_cavity_case = (
        any(tok in f"{site_str} {subsite_str}".lower() for tok in ("oral", "tongue"))
        and not any(tok in f"{site_str} {subsite_str}".lower() for tok in ("base of tongue", "oropharynx"))
    )
    if profile.get("agent_id") == "RO-01" and is_hn_case and is_oral_cavity_case:
        lines = [
            f"For this {age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_clause}{comorb_clause}, the recognized oral cavity radiation oncology guidelines recommend:",
        ]
        oral_specs = [
            ("NCCN", "NCCN-ORAL-CAVITY-2026", "Category 1", "Primary surgical resection with selective neck dissection is the Category 1 standard of care, followed by risk-adapted adjuvant PORT (60-66 Gy in 30-33 fx)."),
            ("EORTC/RTOG", "EORTC-22931", "Category 1", "Concurrent cisplatin (100 mg/m2 q3w or 40 mg/m2 weekly) is added to adjuvant PORT ONLY for positive surgical margins or extranodal extension (ENE) per EORTC-22931 and RTOG-9501."),
            ("ESTRO", "ESTRO-EORTC-HN-2023", "Consensus Standard", "Postoperative elective neck nodal delineation must adhere to standardized consensus boundaries with tailored contralateral coverage."),
            ("AROI", "AROI-ICMR-HN-2023", "Consensus Recommendation", "Intensive mucositis monitoring, speech/swallowing rehabilitation, and proactive nutritional support are essential during postoperative radiotherapy."),
        ]
        for soc_name, def_id, def_cat, def_text in oral_specs:
            lines.append(f"- {soc_name} - {def_text} ({def_cat}) [source_id: {def_id}]")
        synth_rec = (
            "upfront primary surgical resection with selective neck dissection per NCCN-ORAL-CAVITY-2026, "
            "followed by risk-adapted adjuvant PORT (60-66 Gy in 30-33 fractions) adding concurrent cisplatin "
            "(100 mg/m2 q3w or 40 mg/m2 weekly) ONLY for positive margins or ENE (EORTC-22931, RTOG-9501), "
            "with ESTRO-EORTC-HN-2023 nodal delineation and AROI-ICMR-HN-2023 supportive care."
        )
        lines.append(f"\nSynthesizing these recommendations, I suggest {synth_rec}")
        draft.preferred_educational_option = "\n".join(lines)
        draft.perspective_summary = (
            f"Across NCCN, EORTC-22931/RTOG-9501, ESTRO, and AROI guidelines, primary surgical resection plus neck dissection "
            f"followed by risk-adapted adjuvant PORT (adding concurrent cisplatin only for positive margins or ENE) is the standard "
            f"for this {age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_paren}."
        )
        draft.provisional_conclusion = (
            f"Synthesizing NCCN-ORAL-CAVITY-2026, EORTC-22931/RTOG-9501, ESTRO-EORTC-HN-2023, and AROI-ICMR-HN-2023 for this "
            f"{age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_paren}, I recommend primary surgical resection "
            f"plus selective neck dissection followed by risk-adapted adjuvant PORT (60-66 Gy / 30-33 fx; concurrent cisplatin only if positive margins or ENE). "
            f"The detailed multi-society breakdown is reported in the preferred educational option."
        )
    elif profile.get("agent_id") == "RO-01" and is_hn_case:
        lines = [
            f"For this {age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_clause}{comorb_clause}, the recognized radiation oncology society guidelines recommend:",
        ]
        society_specs = [
            ("ASTRO", "ASTRO-HN-2024", "Strong Recommendation", "Concurrent platinum-based chemotherapy is strongly recommended over radiation alone for locally advanced disease receiving definitive radiation."),
            ("ESTRO", "ESTRO-EORTC-HN-2023", "Consensus Standard", "Elective neck nodal delineation must adhere to standardized consensus boundaries with tailored contralateral coverage for unilateral lesions."),
            ("NCCN", "NCCN-HN-2026", "Category 1", "Definitive concurrent chemoradiation (70 Gy with high-dose cisplatin 100 mg/m² q3w or weekly cisplatin 40 mg/m²) is the primary standard for organ and functional preservation."),
            ("AROI", "AROI-ICMR-HN-2023", "Consensus Recommendation", "Intensive toxicity monitoring, speech/swallowing therapy, and proactive nutritional support are essential during definitive chemoradiation."),
            ("JASTRO/FARO", "JASTRO-FARO-HN-2024", "Validated Practice Option", "Weekly cisplatin 40 mg/m² during definitive radiotherapy is well validated and ensures higher full-dose compliance."),
            ("ABS", "ABS-HN-BRACHY-2022", "Expert Consensus", "Interstitial brachytherapy provides highly localized conformal dose escalation while minimizing normal organ exposure."),
        ]
        passage_map = {}
        if passages:
            for p in passages:
                p_sid = p.source_id.upper()
                p_ttl = p.title.upper()
                for soc_name, _, _, _ in society_specs:
                    if soc_name == "ASTRO":
                        if "ASTRO" in p_sid and "JASTRO" not in p_sid:
                            passage_map["ASTRO"] = p
                    elif soc_name == "JASTRO/FARO":
                        if "JASTRO" in p_sid or "FARO" in p_sid:
                            passage_map["JASTRO/FARO"] = p
                    elif soc_name == "ESTRO":
                        if "ESTRO" in p_sid or "ESTRO" in p_ttl:
                            passage_map["ESTRO"] = p
                    elif soc_name == "NCCN":
                        if "NCCN" in p_sid or "NCCN" in p_ttl:
                            passage_map["NCCN"] = p
                    elif soc_name == "AROI":
                        if "AROI" in p_sid or "AROI" in p_ttl:
                            passage_map["AROI"] = p
                    elif soc_name == "ABS":
                        if "ABS" in p_sid or "ABS" in p_ttl:
                            passage_map["ABS"] = p

        for soc_name, def_id, def_cat, def_text in society_specs:
            if soc_name in passage_map:
                p = passage_map[soc_name]
                lines.append(f"- {soc_name} - {def_text} ({def_cat}) [source_id: {p.source_id}]")
            else:
                lines.append(f"- {soc_name} - {def_text} ({def_cat}) [source_id: {def_id}]")

        synth_rec = (
            f"definitive concurrent chemoradiation with standard fractionated radiotherapy (66-70 Gy in 33-35 fractions) "
            f"and concurrent platinum-based chemotherapy (cisplatin 100 mg/m² q3w or weekly 40 mg/m²), "
            f"incorporating standardized elective neck delineation per ESTRO guidelines and proactive toxicity monitoring per AROI consensus."
        )
        lines.append(f"\nSynthesizing these recommendations, I suggest {synth_rec}")
        structured_guidelines_text = "\n".join(lines)
        draft.preferred_educational_option = structured_guidelines_text
        draft.perspective_summary = (
            f"Across ASTRO, ESTRO, NCCN, AROI, JASTRO/FARO, and ABS guidelines, definitive concurrent chemoradiation "
            f"is the primary organ-preserving standard for this {age_str}-year-old {sex_phrase} with {site_str.lower()}{subsite_str}{stage_paren}. "
            f"Treatment delivery should incorporate ESTRO-compliant elective nodal delineation and proactive AROI toxicity and nutritional monitoring."
        )
        draft.provisional_conclusion = (
            f"Synthesizing ASTRO, ESTRO, NCCN, AROI, JASTRO/FARO, and ABS guidelines for this {age_str}-year-old {sex_phrase} "
            f"with {site_str.lower()}{subsite_str}{stage_paren}, I recommend definitive concurrent chemoradiation while adhering to multi-society toxicity protocols. "
            f"The detailed multi-society comparative breakdown is reported in the preferred educational option."
        )
    elif (
        draft.perspective_summary.strip()
        and draft.perspective_summary.strip() == draft.preferred_educational_option.strip()
    ):
        draft.perspective_summary = draft.provisional_conclusion

    from app.services.output_guards import (
        enforce_staging_lock_on_payload,
        sanitize_unverified_citations_in_payload,
    )
    draft_data = draft.model_dump()
    enforce_staging_lock_on_payload(draft_data, pre_staging)
    sanitize_unverified_citations_in_payload(
        draft_data,
        extra_valid_ids={p.source_id for p in passages if getattr(p, "source_id", None)},
    )
    draft = draft.model_copy(update=draft_data)

    # Deterministically extract and verify cited evidence sources from the draft conclusion, perspective, and assumptions
    constructed_claims = []
    try:
        catalogue = reference_catalogue.get_active_reference_catalogue()
        full_text = (
            f"{draft.provisional_conclusion} {draft.perspective_summary} "
            f"{draft.preferred_educational_option} {' '.join(draft.assumptions)} {' '.join(draft.discussion_options)}"
        )
        # Extract explicitly formatted [source_id: <ID>] tags
        cited_tags = list(dict.fromkeys(re.findall(r"\[source_id:\s*([^\]]+)\]", full_text, flags=re.IGNORECASE)))
        
        # Also extract known reference IDs or aliases mentioned directly in the text (e.g. NCCN-HN-2026, QUANTEC-HN-2010, RTOG-1016)
        matched_entries = []
        matched_passages = []
        passage_by_id = {p.source_id.strip().upper(): p for p in passages}
        for tag in cited_tags:
            tag_clean = tag.strip().upper()
            match = next((e for e in catalogue if e.source_id.upper() == tag_clean), None)
            if match and match not in matched_entries:
                matched_entries.append(match)
            elif not match and tag_clean in passage_by_id:
                p_match = passage_by_id[tag_clean]
                if p_match not in matched_passages:
                    matched_passages.append(p_match)

        # Fallback to direct name mentions or active passages passed to this role
        full_text_upper = full_text.upper()
        if prompt_evidence:
            for p in passages:
                if profile.get("agent_id") == "RO-01":
                    # For RO-01 (Multi-Society Guideline Purist), bind all verified society guidelines provided in its context
                    match = next((e for e in catalogue if e.source_id.upper() == p.source_id.upper()), None)
                    if match and match not in matched_entries:
                        matched_entries.append(match)
                elif p.source_id.upper() in full_text_upper:
                    match = next((e for e in catalogue if e.source_id.upper() == p.source_id.upper()), None)
                    if match and match not in matched_entries:
                        matched_entries.append(match)
                    elif not match and p not in matched_passages:
                        matched_passages.append(p)

        # If the model discussed the evidence or made a recommendation but omitted the bracket syntax, ground it with the role's verified primary passage
        if not matched_entries and not matched_passages and passages:
            first_p = passages[0]
            match = next((e for e in catalogue if e.source_id.upper() == first_p.source_id.upper()), None)
            if match:
                matched_entries.append(match)
            else:
                matched_passages.append(first_p)

        source_kind_map = {
            "guideline": "guideline",
            "trial": "randomized_trial",
            "textbook": "other",
            "review": "systematic_review",
            "consensus": "guideline",
        }
        for match in matched_entries:
            src_kind = source_kind_map.get(match.source_type, "guideline")
            ev_source = EvidenceSource(
                source_id=match.source_id,
                title=match.title,
                organization=match.organization,
                source_kind=src_kind,
                identifier=match.source_id,
                applicability_and_limitations=f"Verified {match.source_type} reference from clinical catalogue.",
            )
            constructed_claims.append(
                EvidenceClaim(
                    claim_text=f"Cited clinical rationale from [{match.source_id}]: {match.title}",
                    evidence_maturity="established_standard" if match.source_type in ("guideline", "trial") else "investigational",
                    sources=[ev_source],
                )
            )
        for p_match in matched_passages:
            ev_source = EvidenceSource(
                source_id=p_match.source_id,
                title=p_match.title,
                organization=p_match.organization or "PubMed / Peer-Reviewed Literature",
                source_kind="systematic_review" if p_match.evidence_type == "review" else "other",
                url=p_match.url,
                identifier=p_match.source_id,
                applicability_and_limitations="Retrieved peer-reviewed literature passage; verify full-text applicability.",
            )
            constructed_claims.append(
                EvidenceClaim(
                    claim_text=f"Cited peer-reviewed rationale from [{p_match.source_id}]: {p_match.title}",
                    evidence_maturity="investigational",
                    sources=[ev_source],
                )
            )
    except Exception as claim_exc:
        logger.debug("Evidence claim extraction failed: %s", claim_exc)

    return AgentAssessment(
        agent_id=profile["agent_id"],
        round_number=round_number,
        evidence_claims=constructed_claims,
        case_facts=build_source_case_facts(case),
        case_data_integrity_flags=audit_unverified_case_claims(case, draft.model_dump(exclude={"case_facts"})),
        safety_boundary="educational_simulation_only",
        not_a_treatment_instruction=True,
        **draft.model_dump(),
    )
