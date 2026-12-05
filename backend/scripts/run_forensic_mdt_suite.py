"""Full 6-case human-style clinical history MDT forensic suite runner.

Runs each verbatim clinical narrative through:
  INT-00 (/api/intakes/parse -> /api/intakes -> /accept -> /promote)
  -> Pre-MDT Save verification (GET /api/patients)
  -> STG-00 (/api/cases/screen-intake)
  -> Full 38-role x 4-round MDT simulation (/api/patients/{id}/runs)
  -> Complete forensic JSON dossier export under backend/scripts/mdt_forensic_audit/
"""

from __future__ import annotations

import json
import pathlib
import sys
import time
from typing import Any

import httpx

BASE_URL = "http://127.0.0.1:8000"
OUT_DIR = pathlib.Path(__file__).resolve().parent / "mdt_forensic_audit"

CASES: list[dict[str, str]] = [
    {
        "case_id": "CASE-01-ORAL-TONGUE",
        "filename": "case_01_oral_tongue.json",
        "patient_name": "Forensic Case 01 (Oral Tongue)",
        "fallback_title": "cT3N1M0 Right Lateral Oral Tongue SCC",
        "fallback_site": "Head and Neck",
        "fallback_histology": "Moderately differentiated squamous cell carcinoma",
        "narrative": (
            "50/M daily-wage construction worker, chronic bidi smoker and alcoholic for the past 30+ years, "
            "known T2DM and SHTN patient for 10 years on regular metformin, glimepiride, and amlodipine, ECOG 2, "
            "presented with c/o painful non-healing ulcer over right side of tongue for 3 months with odynophagia "
            "and 5 kg weight loss. O/E, 3.5 x 2.5 cm ulceroproliferative growth noted in right lateral border of "
            "oral tongue extending anteriorly toward tip of tongue and posteriorly toward posterior 1/3rd, not crossing "
            "midline over dorsum, mild ankyloglossia, clinical DOI ~12 mm. O/E neck, single 2.5 x 1.5 cm firm mobile "
            "right cervical level II node. Punch biopsy HPE: moderately differentiated squamous cell carcinoma. "
            "CECT neck and thorax revealed 3.4 x 2.2 cm enhancing right lateral tongue lesion (DOI 13 mm) with 2.2 cm "
            "right level II node without definite radiographic ENE; lungs clear and CXR normal. Labs: Hb 10.8 g/dL, "
            "serum creatinine 1.1 mg/dL, HbA1c 8.4%, LFT normal. No known drug allergies, no prior surgery or radiation. "
            "Lives 65 km away with wife and two school-going children, sole breadwinner, covered under state government "
            "health insurance (CMCHIS), fears losing speech and swallowing function and cannot afford prolonged "
            "uncompensated hospitalization."
        ),
    },
    {
        "case_id": "CASE-02-LUNG-EGFR",
        "filename": "case_02_lung_egfr.json",
        "patient_name": "Forensic Case 02 (Lung EGFR+)",
        "fallback_title": "Unresectable Stage IIIB RUL EGFR+ Lung Adenocarcinoma",
        "fallback_site": "Lung",
        "fallback_histology": "TTF-1 positive lung adenocarcinoma (EGFR exon 19 deletion)",
        "narrative": (
            "58/M retired bank clerk, ex-smoker (30 pack-years, quit 4 years ago), known SHTN on telmisartan 40 mg OD "
            "and mild COPD on tiotropium inhaler, ECOG 1, presented with c/o dry cough and exertional dyspnea for 2 months, "
            "no hemoptysis or chest pain. O/E, mildly reduced air entry in right upper zone, no palpable supraclavicular nodes. "
            "CECT thorax and whole-body PET-CT showed a 5.4 cm RUL lung mass abutting mediastinal pleura with bulky FDG-avid "
            "ipsilateral mediastinal stations 4R and 7 lymph nodes (up to 2.4 cm), unresectable stage IIIB (cT3N2M0), "
            "no distant metastases; contrast MRI brain normal. EBUS-TBNA and biopsy HPE: TTF-1 positive lung adenocarcinoma; "
            "molecular NGS positive for EGFR exon 19 deletion, ALK and ROS1 negative, PD-L1 TPS 10%. PFT: FEV1 1.9 L (68% predicted), "
            "DLCO 64%; 2D ECHO LVEF 60%; CrCl 78 mL/min, Hb 12.9 g/dL. No drug allergies, no prior thoracic RT or lung surgery. "
            "Lives in the city with supportive wife and son, covered by corporate health insurance, strongly desires curative-intent "
            "treatment and specifically asks about oral targeted therapy versus immunotherapy after chemoradiation."
        ),
    },
    {
        "case_id": "CASE-03-BREAST-B51",
        "filename": "case_03_breast_b51.json",
        "patient_name": "Forensic Case 03 (Breast ypT0N0)",
        "fallback_title": "Left Breast IDC Post-NACT BCS ypT0 ypN0 (B-51 Eligible)",
        "fallback_site": "Breast",
        "fallback_histology": "Grade 2 invasive ductal carcinoma (ER 90%, PR 70%, HER2 1+)",
        "narrative": (
            "46/F homemaker, premenopausal, non-smoker and non-alcoholic, known hypothyroid on levothyroxine 50 mcg OD, "
            "no DM or SHTN, ECOG 0. Initially presented 6 months ago with a 3.2 cm left upper outer quadrant breast lump and a "
            "single mobile FNAC-proven left axillary node (initial cT2N1M0). Core biopsy HPE: Grade 2 invasive ductal carcinoma, "
            "ER 90% positive, PR 70% positive, HER2 IHC 1+ (negative), Ki-67 28%. Completed 4 cycles dose-dense AC followed by "
            "4 cycles paclitaxel neoadjuvant chemotherapy with good tolerance; pre- and post-chemo 2D ECHO LVEF 62%. Underwent left "
            "breast-conserving surgery with sentinel lymph node biopsy (3 clipped/sentinel nodes excised) 4 weeks ago. Post-op HPE: "
            "complete pathologic response in both breast and axilla (ypT0 ypN0, 0/3 nodes positive), all surgical margins clear "
            "(closest 5 mm), no LVI or PNI. CBC/RFT/LFT normal, no drug allergies, no prior radiotherapy. Lives 25 km away with "
            "supportive husband and teenage daughter, middle-income family with partial insurance and self-pay, very anxious about "
            "long-term cardiac toxicity and arm lymphedema, and asks whether regional nodal irradiation can be safely omitted."
        ),
    },
    {
        "case_id": "CASE-04-PROSTATE-CIED",
        "filename": "case_04_prostate_cied.json",
        "patient_name": "Forensic Case 04 (Prostate CIED)",
        "fallback_title": "Unfavorable Intermediate-Risk Prostate Adenocarcinoma with CIED",
        "fallback_site": "Prostate",
        "fallback_histology": "Acinar adenocarcinoma Gleason 4+3=7 (ISUP Grade Group 3)",
        "narrative": (
            "71/M retired mechanical engineer, non-smoker, occasional social alcohol, known CAD s/p dual-chamber permanent "
            "cardiac pacemaker (CIED, non-pacemaker-dependent) implanted 4 years ago, T2DM on metformin, SHTN on ramipril and "
            "low-dose aspirin, moderate BPH (IPSS 16, nocturia 3x/night on tamsulosin), ECOG 1. Presented with rising serum PSA "
            "of 14.2 ng/mL (up from 9.8 ng/mL one year ago). DRE: firm nodule in left prostate lobe, clinically organ-confined "
            "(cT2b). mpMRI pelvis: 1.6 cm PI-RADS 5 lesion in left peripheral zone, no definite ECE or SVI, no pelvic lymphadenopathy, "
            "prostate volume 58 cc. TRUS 12-core biopsy HPE: acinar adenocarcinoma Gleason 4+3=7 (ISUP Grade Group 3) in 5/12 cores "
            "(max 65% involvement). PSMA PET-CT: FDG/PSMA-avid left prostate primary only, N0 M0. Labs: Hb 13.4 g/dL, creatinine 1.0 mg/dL, "
            "baseline testosterone 340 ng/dL. No drug allergies, no prior pelvic RT or surgery. Lives with supportive wife, financially "
            "comfortable with pension and private insurance, prefers non-surgical curative management in the shortest safe schedule "
            "(asks about 5-fraction SBRT versus standard RT) and wants to minimize urinary worsening and prolonged hormone-related fatigue."
        ),
    },
    {
        "case_id": "CASE-05-CERVIX-IIIC1",
        "filename": "case_05_cervix_iiic1.json",
        "patient_name": "Forensic Case 05 (Cervix IIIC1)",
        "fallback_title": "FIGO Stage IIIC1 Cervical Squamous Cell Carcinoma",
        "fallback_site": "Cervix",
        "fallback_histology": "Non-keratinizing squamous cell carcinoma",
        "narrative": (
            "49/F agricultural laborer, multiparous (P3L3), non-smoker, no DM or SHTN, ECOG 1, presented with c/o post-coital "
            "bleeding and foul-smelling vaginal discharge for 4 months with dull lower abdominal pain. O/E per speculum and "
            "bimanual/rectal examination: 4.8 cm friable exophytic cervical growth involving upper one-third of vagina and bilateral "
            "medial parametria not reaching pelvic sidewall; rectal mucosa free. Cervical biopsy HPE: non-keratinizing squamous cell "
            "carcinoma. MRI pelvis and PET-CT: 4.8 x 3.9 cm cervical mass with bilateral medial parametrial extension and 2 FDG-avid "
            "pelvic lymph nodes (right internal iliac 1.8 cm, left internal iliac 1.5 cm); para-aortic nodes and distant organs clear "
            "(FIGO 2018 Stage IIIC1). Labs: Hb 9.8 g/dL (microcytic anemia), serum creatinine 0.9 mg/dL (CrCl 72 mL/min), LFT normal, "
            "viral serology negative. No drug allergies, no prior pelvic surgery or RT. Lives 110 km away in a rural village with "
            "elderly mother and married daughter, low income, covered under government health scheme (Ayushman Bharat / CMCHIS), "
            "worried about travel/lodging for 7-8 weeks of treatment and cannot afford out-of-pocket immunotherapy."
        ),
    },
    {
        "case_id": "CASE-06-RECTAL-TNT",
        "filename": "case_06_rectal_tnt.json",
        "patient_name": "Forensic Case 06 (Rectal TNT)",
        "fallback_title": "Locally Advanced Low Rectal Adenocarcinoma (cT3bN1, MRF+, EMVI+)",
        "fallback_site": "Rectum",
        "fallback_histology": "Moderately differentiated adenocarcinoma (pMMR/MSS)",
        "narrative": (
            "66/M small grocery shop owner, ex-smoker (15 pack-years), known T2DM on metformin and vildagliptin, mild knee "
            "osteoarthritis, ECOG 1, presented with c/o bleeding per rectum, tenesmus, and altered bowel habits for 3 months. "
            "O/E and rigid proctoscopy: semi-circumferential ulceroproliferative low rectal mass starting 4 cm from anal verge, "
            "mobile posteriorly, slightly tethered anteriorly. Complete colonoscopy: no synchronous lesions. Biopsy HPE: moderately "
            "differentiated adenocarcinoma, pMMR/MSS on IHC. High-resolution MRI rectum: 4.5 cm low rectal tumor (4 cm from anal verge), "
            "cT3b (4 mm extramural invasion), threatened anterior mesorectal fascia (<1 mm), EMVI positive, 2 suspicious mesorectal "
            "lymph nodes (cN1), no lateral pelvic nodes. CECT chest/abdomen: no liver or lung metastases; baseline CEA 8.6 ng/mL. "
            "Labs: Hb 11.9 g/dL, creatinine 0.95 mg/dL, LFT normal. No drug allergies, no prior pelvic RT or surgery. Lives with "
            "supportive wife and son who can cover the shop, modest savings plus state health insurance, strongly wishes to avoid "
            "a permanent colostomy and asks about Total Neoadjuvant Therapy and Watch-and-Wait organ preservation."
        ),
    },
]


def _build_case_payload(spec: dict[str, str], parsed: dict[str, Any]) -> dict[str, Any]:
    extracted = dict(parsed.get("extracted_fields") or {})
    allowed_keys = {
        "age_years",
        "sex_at_birth",
        "performance_status",
        "performance_status_scale",
        "primary_site",
        "histology",
        "clinical_t_stage",
        "clinical_n_stage",
        "clinical_m_stage",
        "stage_group",
        "imaging_summary",
        "pathology_summary",
        "relevant_comorbidities",
        "current_medications",
        "prior_treatment",
        "known_allergies",
        "patient_goals",
        "smoking_history",
        "alcohol_history",
        "social_context",
    }
    payload: dict[str, Any] = {
        "scenario_title": spec["fallback_title"],
        "primary_site": str(extracted.get("primary_site") or spec["fallback_site"]),
        "histology": str(extracted.get("histology") or spec["fallback_histology"]),
        "case_summary": spec["narrative"],
    }
    for key in allowed_keys:
        if key in extracted and extracted[key] not in (None, "", []):
            payload.setdefault(key, extracted[key])
    return payload


def run_case(client: httpx.Client, spec: dict[str, str]) -> dict[str, Any]:
    cid = spec["case_id"]
    print(f"\n=== [{cid}] Starting INT-00 -> Pre-MDT Save -> STG-00 -> 38-Role x 4-Round MDT ===", flush=True)
    t0 = time.perf_counter()

    # 1. INT-00 Parse
    parse_res = client.post(
        f"{BASE_URL}/api/intakes/parse",
        json={"raw_text": spec["narrative"], "use_llm": False},
    )
    parse_res.raise_for_status()
    parsed = parse_res.json()
    case_payload = _build_case_payload(spec, parsed)

    # 2. INT-00 Create -> Accept -> Promote
    intake_res = client.post(f"{BASE_URL}/api/intakes", json={"case": case_payload})
    intake_res.raise_for_status()
    session_id = intake_res.json()["session_id"]

    accept_res = client.post(
        f"{BASE_URL}/api/intakes/{session_id}/accept",
        json={"confirmed": True},
    )
    accept_res.raise_for_status()

    promote_res = client.post(
        f"{BASE_URL}/api/intakes/{session_id}/promote",
        json={"patient_name": spec["patient_name"]},
    )
    promote_res.raise_for_status()
    patient_detail = promote_res.json()
    patient_id = patient_detail["patient_id"]
    version_id = patient_detail["versions"][0]["case_version_id"]

    # 3. Verify Pre-MDT Save in GET /api/patients BEFORE starting MDT run
    patients_res = client.get(f"{BASE_URL}/api/patients")
    patients_res.raise_for_status()
    matched = next(
        (p for p in patients_res.json()["patients"] if p["patient_id"] == patient_id),
        None,
    )
    pre_mdt_saved_verified = bool(
        matched is not None
        and matched.get("simulation_count") == 0
        and matched.get("pre_mdt_saved") is True
        and matched.get("latest_run_status") == "pre_mdt_saved"
    )
    print(f"[{cid}] Pre-MDT saved verified={pre_mdt_saved_verified}", flush=True)
    if not pre_mdt_saved_verified:
        raise AssertionError(
            f"Pre-MDT save verification failed for {cid} (status={matched.get('latest_run_status') if matched else None})"
        )

    # 4. STG-00 Staging & Workup Audit
    stg_res = client.post(
        f"{BASE_URL}/api/cases/screen-intake",
        json={"case": case_payload, "declined_domains": []},
    )
    stg_res.raise_for_status()
    staging_audit = stg_res.json()

    # 5. Launch full 38-role x 4-round MDT simulation (concurrency=1 for local GPU)
    run_res = client.post(
        f"{BASE_URL}/api/patients/{patient_id}/runs",
        json={
            "case_version_id": version_id,
            "full_simulation": True,
            "batch_concurrency": 1,
            "pause_between_rounds": False,
        },
    )
    run_res.raise_for_status()
    run_id = run_res.json()["run_id"]
    print(f"[{cid}] Launched full MDT run_id={run_id}", flush=True)

    # 6. Poll until Chair (Round 4) completes or fails
    deadline = time.perf_counter() + 2400.0
    last_log = ""
    run_status: dict[str, Any] = {}
    while time.perf_counter() < deadline:
        st_res = client.get(f"{BASE_URL}/api/runs/{run_id}")
        st_res.raise_for_status()
        run_status = st_res.json()
        r_stat = run_status.get("round_status") or {}
        overall = run_status.get("status")
        msg = f"status={overall} r1={r_stat.get('1')} r2={r_stat.get('2')} r3={r_stat.get('3')} r4={r_stat.get('4')}"
        if msg != last_log:
            print(f"[{cid}] {msg} ({time.perf_counter() - t0:.1f}s)", flush=True)
            last_log = msg
        if r_stat.get("4") in ("completed", "failed") or overall in ("failed", "stopped"):
            break
        if overall == "completed" and r_stat.get("4") is None and run_status.get("final_report_ready"):
            break
        time.sleep(3.0)

    r1_res = client.get(f"{BASE_URL}/api/runs/{run_id}/results")
    r2_res = client.get(f"{BASE_URL}/api/runs/{run_id}/rounds/2/results")
    r3_res = client.get(f"{BASE_URL}/api/runs/{run_id}/rounds/3/results")
    rep_res = client.get(f"{BASE_URL}/api/runs/{run_id}/report")
    qa_res = client.get(f"{BASE_URL}/api/runs/{run_id}/rounds/3/quality-audit")

    r1_data = r1_res.json() if r1_res.status_code == 200 else {}
    r2_data = r2_res.json() if r2_res.status_code == 200 else {}
    r3_data = r3_res.json() if r3_res.status_code == 200 else {}
    chair_report = rep_res.json() if rep_res.status_code == 200 else None
    quality_audit = qa_res.json() if qa_res.status_code == 200 else None

    elapsed = round(time.perf_counter() - t0, 1)
    dossier = {
        "case_id": cid,

        "case_version_id": version_id,
        "run_id": run_id,
        "elapsed_seconds": elapsed,
        "pre_mdt_saved_verified": pre_mdt_saved_verified,
        "intake_parse": parsed,
        "case_payload": case_payload,
        "staging_audit": staging_audit,
        "run_status": run_status,
        "round1_results": r1_data,
        "round2_results": r2_data,
        "round3_results": r3_data,
        "chair_report": chair_report,
        "quality_audit": quality_audit,
    }

    def _sanitize_for_audit_export(obj: Any) -> Any:
        sensitive_keys = {
            "patient_id",
            "sex_at_birth",
            "sex",
            "patient_name",
            "patient_identifier",
            "age_years",
            "social_context",
            "dob",
            "ssn",
            "password",
            "token",
            "secret",
            "api_key",
        }
        if isinstance(obj, dict):
            return {
                k: _sanitize_for_audit_export(v)
                for k, v in obj.items()
                if str(k).lower() not in sensitive_keys
            }
        if isinstance(obj, list):
            return [_sanitize_for_audit_export(v) for v in obj]
        return obj

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / spec["filename"]
    out_file.write_text(
        json.dumps(_sanitize_for_audit_export(dossier), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[{cid}] Exported dossier -> {out_file} ({elapsed}s)", flush=True)

    scorecard = (chair_report or {}).get("citation_audit_scorecard") or {}
    return {
        "case_id": cid,
        "patient_id": patient_id,
        "run_id": run_id,
        "pre_mdt_saved_verified": pre_mdt_saved_verified,
        "elapsed_seconds": elapsed,
        "consensus_status": (chair_report or {}).get("consensus_status"),
        "r1_completed": len([r for r in (r1_data.get("results") or []) if r.get("status") == "completed"]),
        "r2_completed": len([r for r in (r2_data.get("results") or []) if r.get("status") == "completed"]),
        "r3_completed": len([r for r in (r3_data.get("results") or []) if r.get("status") == "completed"]),
        "rt_table_rows": len((chair_report or {}).get("rt_prescription_and_oar_table") or []),
        "dissent_items": len((chair_report or {}).get("structured_dissent_report") or []),
        "citation_audit_status": scorecard.get("audit_status"),
        "citation_verification_rate": scorecard.get("verification_rate"),
        "output_file": str(out_file),
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", nargs="*", default=None, help="Optional case_id filter")
    args = parser.parse_args()

    selected = (
        [spec for spec in CASES if spec["case_id"] in set(args.cases)]
        if args.cases
        else CASES
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary: list[dict[str, Any]] = []
    with httpx.Client(timeout=30.0) as client:
        health = client.get(f"{BASE_URL}/health")
        health.raise_for_status()
        for spec in selected:
            summary.append(run_case(client, spec))

    summary_name = "mdt_forensic_rerun_01_03_summary.json" if args.cases else "mdt_forensic_summary.json"
    summary_path = OUT_DIR / summary_name
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n=== SELECTED CASES COMPLETE -> {summary_path} ===", flush=True)
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
