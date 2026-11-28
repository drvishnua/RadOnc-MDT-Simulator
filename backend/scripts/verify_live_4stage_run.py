#!/usr/bin/env python3
"""Live end-to-end 4-stage Virtual MDT simulation verification against a running FastAPI server."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from urllib import error, request


def _http_json(method: str, url: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = request.Request(url=url, data=data, headers=headers, method=method)
    with request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def create_synthetic_case_payload() -> dict:
    return {
        "scenario_title": "Stage IIIA NSCLC 4-Stage Verification",
        "case_summary": (
            "64-year-old adult with newly diagnosed right upper lobe squamous cell carcinoma, "
            "4.2 cm primary with ipsilateral mediastinal station 4R node (cT2b N2 M0, Stage IIIA). "
            "ECOG 1, eGFR 68 mL/min. PD-L1 TPS 35%. Prior biopsy only; treatment-naive."
        ),
        "age_years": 64,
        "sex_at_birth": "Male",
        "primary_site": "Lung (Right Upper Lobe)",
        "histology": "Squamous cell carcinoma",
        "clinical_t_stage": "cT2b",
        "clinical_n_stage": "cN2",
        "clinical_m_stage": "cM0",
        "stage_group": "IIIA",
        "performance_status": "ECOG 1",
        "relevant_comorbidities": ["Mild COPD"],
        "prior_treatment": ["Diagnostic bronchoscopy biopsy only"],
        "patient_goals": ["Curative-intent multimodal management"],
        "resource_context": ["IMRT/VMAT", "Cisplatin", "PET-CT Scanner"],
        "unavailable_resources": ["Proton Beam"],
        "known_unknowns": ["Baseline PFT DLCO value not supplied"],
    }


def create_breast_case_payload() -> dict:
    return {
        "scenario_title": "Stage IIB Breast Cancer 4-Stage Verification",
        "case_summary": (
            "54-year-old female with newly diagnosed left breast invasive ductal carcinoma, "
            "3.2 cm primary with 1 biopsy-proven ipsilateral axillary lymph node (cT2 N1 M0, Stage IIB). "
            "ER-positive (90%), PR-positive (70%), HER2-negative (IHC 1+), Grade 2. "
            "ECOG 0. Controlled hypertension. Core needle biopsy and axillary FNA only; treatment-naive."
        ),
        "age_years": 54,
        "sex_at_birth": "Female",
        "primary_site": "Breast",
        "histology": "Invasive ductal carcinoma, ER-positive, PR-positive, HER2-negative, Grade 2",
        "clinical_t_stage": "cT2",
        "clinical_n_stage": "cN1",
        "clinical_m_stage": "cM0",
        "stage_group": "IIB",
        "performance_status": "ECOG 0",
        "relevant_comorbidities": ["Controlled hypertension"],
        "prior_treatment": ["Core needle biopsy and axillary FNA only"],
        "patient_goals": ["Curative-intent breast-conserving or multimodal therapy with cardiac sparing"],
        "resource_context": ["IMRT/VMAT", "Deep Inspiration Breath Hold (DIBH)", "Anthracycline/Taxane Chemotherapy", "Endocrine Therapy"],
        "unavailable_resources": ["Proton Beam"],
        "known_unknowns": ["Oncotype DX recurrence score not yet resulted"],
    }


_FORBIDDEN_SITE_MARKERS: dict[str, tuple[str, ...]] = {
    "breast": (
        "-hn-", "nccn-hn", "larynx", "oropharynx", "tonsil", "rtog 9501", "eortc 22931",
        "nsclc", "durvalumab", "pacific", "cervix", "cervical",
    ),
    "nsclc": (
        "-hn-", "nccn-hn", "larynx", "oropharynx", "tonsil", "rtog 9501", "eortc 22931",
        "cervix", "cervical",
    ),
}


def _find_cross_site_leaks(
    case_key: str,
    round_rows: list[tuple[int, list[dict], str]],
    report: dict,
) -> list[dict]:
    markers = _FORBIDDEN_SITE_MARKERS.get(case_key, ())
    leaks: list[dict] = []
    for round_num, rows, payload_key in round_rows:
        for row in rows:
            payload = row.get(payload_key)
            if not isinstance(payload, dict):
                continue
            citations = " ".join(str(c) for c in (payload.get("citations") or [])).lower()
            for marker in markers:
                if marker in citations:
                    leaks.append({
                        "round": round_num,
                        "agent_id": row.get("agent_id"),
                        "field": "citations",
                        "marker": marker,
                    })
    rec = str(report.get("primary_recommendation") or "").lower()
    for marker in markers:
        if marker in rec:
            leaks.append({"round": 4, "agent_id": "SG-07", "field": "primary_recommendation", "marker": marker})
    return leaks


def _extract_round_stats(rows: list[dict], payload_key: str) -> dict:
    red_flag_agents: list[str] = []
    stances: Counter[str] = Counter()
    completed = 0
    failed = 0
    for row in rows:
        if row.get("status") == "completed":
            completed += 1
        elif row.get("status") == "failed":
            failed += 1
        payload = row.get(payload_key)
        if not isinstance(payload, dict):
            continue
        if payload.get("red_flag"):
            red_flag_agents.append(str(row.get("agent_id") or "?"))
        stance = str(payload.get("stance_status") or "unset")
        stances[stance] += 1
    return {
        "completed": completed,
        "failed": failed,
        "red_flag_count": len(red_flag_agents),
        "red_flag_agents": red_flag_agents,
        "stance_counts": dict(stances),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--case", choices=["nsclc", "breast"], default="nsclc")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    started = time.monotonic()

    case_payload = create_breast_case_payload() if args.case == "breast" else create_synthetic_case_payload()
    patient_name = "Synthetic Breast Verify" if args.case == "breast" else "Synthetic NSCLC Verify"

    intake = _http_json("POST", f"{base}/api/intakes", {"case": case_payload})
    session_id = intake["session_id"]
    _http_json("POST", f"{base}/api/intakes/{session_id}/accept", {"confirmed": True})
    patient = _http_json("POST", f"{base}/api/intakes/{session_id}/promote", {"patient_name": patient_name})
    patient_id = patient["patient_id"]
    version_id = patient["versions"][0]["case_version_id"]

    run_resp = _http_json(
        "POST",
        f"{base}/api/patients/{patient_id}/runs",
        {
            "case_version_id": version_id,
            "full_simulation": True,
            "batch_concurrency": 4,
            "pause_between_rounds": False,
        },
    )
    run_id = run_resp["run_id"]
    print(f"Started run_id={run_id}", flush=True)

    last_line = ""
    while True:
        if time.monotonic() - started > args.timeout:
            print("TIMEOUT waiting for Round 1", file=sys.stderr)
            return 1
        r1 = _http_json("GET", f"{base}/api/runs/{run_id}")
        line = f"[Stage 1] status={r1['status']} {r1['completed_count']}+{r1['failed_count']}/{r1['total_agents']}"
        if line != last_line:
            print(line, flush=True)
            last_line = line
        if r1["completed_count"] + r1["failed_count"] >= r1["total_agents"]:
            break
        time.sleep(args.poll_interval)

    for round_num in (2, 3, 4):
        last_line = ""
        while True:
            if time.monotonic() - started > args.timeout:
                print(f"TIMEOUT waiting for Stage {round_num}", file=sys.stderr)
                return 1
            try:
                rnd = _http_json("GET", f"{base}/api/runs/{run_id}/rounds/{round_num}")
            except error.HTTPError as exc:
                if exc.code == 404:
                    time.sleep(args.poll_interval)
                    continue
                raise
            line = f"[Stage {round_num}] status={rnd['status']} {rnd['completed_count']}+{rnd['failed_count']}/{rnd['total_agents']}"
            if line != last_line:
                print(line, flush=True)
                last_line = line
            if rnd["status"] in ("completed", "completed_with_errors"):
                break
            time.sleep(args.poll_interval)

    r1_rows = _http_json("GET", f"{base}/api/runs/{run_id}/results")["results"]
    r2_rows = _http_json("GET", f"{base}/api/runs/{run_id}/rounds/2/results")["results"]
    r3_rows = _http_json("GET", f"{base}/api/runs/{run_id}/rounds/3/results")["results"]
    report = _http_json("GET", f"{base}/api/runs/{run_id}/report")

    wall_seconds = round(time.monotonic() - started, 2)
    cross_site_leaks = _find_cross_site_leaks(
        args.case,
        [(1, r1_rows, "assessment"), (2, r2_rows, "result"), (3, r3_rows, "result")],
        report,
    )
    summary = {
        "case": args.case,
        "run_id": run_id,
        "wall_seconds": wall_seconds,
        "stage_1": _extract_round_stats(r1_rows, "assessment"),
        "stage_2": _extract_round_stats(r2_rows, "result"),
        "stage_3": _extract_round_stats(r3_rows, "result"),
        "sg07_primary_recommendation": report.get("primary_recommendation"),
        "sg07_resolved_red_flags_count": len(report.get("resolved_red_flags") or []),
        "sg07_summary_cards": report.get("summary_cards"),
        "not_a_treatment_instruction": report.get("not_a_treatment_instruction"),
        "cross_site_leak_count": len(cross_site_leaks),
        "cross_site_leaks": cross_site_leaks[:10],
    }
    print(json.dumps(summary, indent=2), flush=True)
    ok = (
        bool(report.get("primary_recommendation"))
        and report.get("not_a_treatment_instruction") is True
        and summary["stage_1"]["failed"] == 0
        and summary["stage_2"]["failed"] == 0
        and summary["stage_3"]["failed"] == 0
        and len(cross_site_leaks) == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
