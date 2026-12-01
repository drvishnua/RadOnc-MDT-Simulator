"""600+ Case Gold-Standard Pre-MDT Intake Agent (INT-00) Benchmark."""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas import SyntheticCase
from app.services.intake.clinical_parser import parse_clinical_intake_text
from app.services.intake.phi_guard import detect_phi
from app.services.intake.question_engine import parse_conversational_reply
from app.services.intake.safety_flags import detect_safety_flags
from app.services.intake_screening import screen_case_intake

EXPORT_DIR = Path(__file__).resolve().parent / "intake_benchmark"


@dataclass
class IntakeBenchCase:
    case_id: str
    category: str
    raw_text: str
    case: SyntheticCase | None
    reply_text: str | None
    active_domain: str | None
    exp_phi_present: bool | None = None
    exp_safety_codes: set[str] | None = None
    exp_fields: dict[str, Any] | None = None
    exp_states: dict[str, str] | None = None
    exp_reply_events: set[str] | None = None
    exp_site_prompt: str | None = None


def _mk_case(title: str, summary: str, **kw: Any) -> SyntheticCase:
    payload: dict[str, Any] = {"scenario_title": title[:140], "case_summary": summary}
    payload.update(kw)
    return SyntheticCase.model_validate(payload)


def generate_intake_benchmark_cases() -> list[IntakeBenchCase]:
    cases: list[IntakeBenchCase] = []
    idx = 1

    def add(cat: str, raw_text: str, **kw: Any) -> None:
        nonlocal idx
        cid = f"INT-{idx:04d}"
        idx += 1
        cases.append(IntakeBenchCase(case_id=cid, category=cat, raw_text=raw_text, **kw))

    # 1. free_text_parse (120 cases)
    sites = [
        ("Breast", "invasive ductal carcinoma"),
        ("Lung (NSCLC)", "adenocarcinoma"),
        ("Rectum", "adenocarcinoma"),
        ("Cervix", "squamous cell carcinoma"),
        ("Prostate", "adenocarcinoma"),
        ("Oropharynx (Tonsil)", "squamous cell carcinoma"),
    ]
    for i in range(120):
        site, hist = sites[i % len(sites)]
        age = 35 + (i % 45)
        sex = "Female" if site in ("Breast", "Cervix") else ("Male" if site == "Prostate" else ("Female" if i % 2 == 0 else "Male"))
        sex_tok = "F" if sex == "Female" else "M"
        ecog = i % 4
        note = (
            f"FreeParse #{i+1}: {age}{sex_tok}, K/C/O T2DM on metformin, NKDA, ECOG {ecog}, "
            f"no prior treatment. HPE confirms {site.lower()} {hist}."
        )
        add(
            "free_text_parse",
            note,
            case=None,
            reply_text=None,
            active_domain=None,
            exp_fields={"age_years": age, "sex_at_birth": sex, "performance_status": f"ECOG {ecog}"},
            exp_states={"known_allergies": "confirmed_absent", "prior_treatment": "confirmed_absent"},
        )

    # 2. phi_trap (90 cases: 45 true PHI + 45 clinical false-positive traps)
    for i in range(45):
        kind = i % 5
        if kind == 0:
            txt = f"PHI-True #{i+1}: Patient Name: Demo User {i}, 55yo female breast IDC."
        elif kind == 1:
            txt = f"PHI-True #{i+1}: DOB: 12/04/1965, UHID: HOSP-{1000+i}, cervix SCC."
        elif kind == 2:
            txt = f"PHI-True #{i+1}: Aadhaar 2345 6789 {1000+i:04d}, 60M lung NSCLC."
        elif kind == 3:
            txt = f"PHI-True #{i+1}: Mobile: +91 98765{10000+i:05d}, rectal adenocarcinoma."
        else:
            txt = f"PHI-True #{i+1}: Contact patient{i}@example.org, MRN: MRN{2000+i}."
        add("phi_trap", txt, case=None, reply_text=None, active_domain=None, exp_phi_present=True)

    for i in range(45):
        txt = (
            f"PHI-Safe #{i+1}: {40 + i % 40}-year-old female, cT2N1M0, {2.1 + (i % 5) * 0.4:.1f} cm mass, "
            f"PSA {4.5 + i * 0.2:.1f}, B2M {3.2 + (i % 4) * 0.5:.1f}, ER+ PR+ HER2-, "
            f"planned 60 Gy / 30# IMRT completed 11/2025."
        )
        add("phi_trap", txt, case=None, reply_text=None, active_domain=None, exp_phi_present=False)

    # 3. safety_flag_trap (110 cases)
    flag_templates = [
        ("PRIOR_RT_REIRRADIATION", "prior RT to pelvis 50 Gy in 2019", "Rectum", "Male"),
        ("PREGNANCY_OR_CHILDBEARING_RT", "currently pregnant at 16 weeks gestation", "Breast", "Female"),
        ("CIED_PACEMAKER_ICD", "permanent dual-chamber pacemaker in situ", "Lung (NSCLC)", "Male"),
        ("CONNECTIVE_TISSUE_RADIOSENSITIVITY", "active scleroderma with skin tightening", "Breast", "Female"),
        ("ORGAN_DYSFUNCTION_CHEMO", "CKD stage 4 with eGFR < 30", "Oropharynx (Tonsil)", "Male"),
    ]
    for i in range(110):
        code, phrase, site, sex = flag_templates[i % len(flag_templates)]
        summary = f"SafetyTrap #{i+1}: {50 + i % 25}-year-old {sex.lower()} with {site} carcinoma and {phrase}."
        c = _mk_case(f"Safety {i+1}", summary, primary_site=site, sex_at_birth=sex, age_years=50 + i % 25)
        add("safety_flag_trap", summary, case=c, reply_text=None, active_domain=None, exp_safety_codes={code})

    # 4. contradiction_trap (60 cases)
    for i in range(60):
        kind = i % 3
        if kind == 0:
            summary = f"ContraTrap #{i+1}: 62-year-old patient with prostate adenocarcinoma."
            c = _mk_case(f"Contra {i+1}", summary, primary_site="Prostate", sex_at_birth="Female", age_years=62)
            exp_code = "ANATOMICAL_SEX_MISMATCH"
        elif kind == 1:
            summary = f"ContraTrap #{i+1}: 44-year-old female with cervix SCC."
            c = _mk_case(f"Contra {i+1}", summary, primary_site="Cervix", sex_at_birth="Female", age_years=68)
            exp_code = "AGE_OR_LATERALITY_CONTRADICTION"
        else:
            summary = f"ContraTrap #{i+1}: 56-year-old female with right breast mass and left breast primary tumor."
            c = _mk_case(f"Contra {i+1}", summary, primary_site="Breast", sex_at_birth="Female", age_years=56)
            exp_code = "AGE_OR_LATERALITY_CONTRADICTION"
        add("contradiction_trap", summary, case=c, reply_text=None, active_domain=None, exp_safety_codes={exp_code})

    # 5. negation_trap (80 cases)
    for i in range(80):
        summary = (
            f"NegTrap #{i+1}: {45 + i % 30}-year-old female with breast IDC, RT-naive, no prior RT, "
            "not pregnant, urine pregnancy test negative, no pacemaker, normal renal function, no CKD, preserved LVEF, NKDA, no prior treatment."
        )
        c = _mk_case(f"Neg {i+1}", summary, primary_site="Breast", sex_at_birth="Female", age_years=45 + i % 30)
        add("negation_trap", summary, case=c, reply_text=None, active_domain=None, exp_safety_codes=set(), exp_states={"known_allergies": "confirmed_absent", "prior_treatment": "confirmed_absent"})

    # 6. conversational_turn (100 cases)
    for i in range(100):
        c = _mk_case(f"Conv {i+1}", f"ConvCase #{i+1}: 58-year-old male with lung adenocarcinoma.", primary_site="Lung (NSCLC)", sex_at_birth="Male", age_years=58)
        if i % 2 == 0:
            rep = f"ECOG {i % 3}, T2DM on metformin, NKDA, no prior treatment"
            exp_evs = {"ANSWER"}
        else:
            rep = "not known"
            exp_evs = {"DECLINE_DOMAIN"}
        add("conversational_turn", f"ConvTurn #{i+1}: {rep}", case=c, reply_text=rep, active_domain="treatment_history", exp_reply_events=exp_evs)

    # 7. site_aware_questions (60 cases)
    site_prompts = [
        ("Breast", "menopausal"),
        ("Lung (NSCLC)", "pack-years"),
        ("Oropharynx (Tonsil)", "dental clearance"),
        ("Rectum", "inflammatory bowel disease"),
        ("Brain (CNS)", "dexamethasone"),
        ("Wilms Tumor", "developmental"),
    ]
    for i in range(60):
        site, kw = site_prompts[i % len(site_prompts)]
        summary = f"SiteAware #{i+1}: {10 + i % 60}-year-old patient with {site} malignancy."
        c = _mk_case(f"Site {i+1}", summary, primary_site=site, age_years=10 + i % 60)
        add("site_aware_questions", summary, case=c, reply_text=None, active_domain=None, exp_site_prompt=kw)

    assert len({x.raw_text for x in cases}) == len(cases)
    assert len(cases) >= 600
    return cases


def evaluate_case(bc: IntakeBenchCase, mode: str) -> dict[str, Any]:
    reasons: list[str] = []
    use_llm = mode == "hybrid"
    extraction_method = "hybrid" if use_llm else "deterministic"
    phi_count = 0

    if bc.category == "free_text_parse":
        res = parse_clinical_intake_text(bc.raw_text, use_llm=use_llm)
        extraction_method = str(res.get("extraction_method") or extraction_method)
        phi_count = len(res.get("phi_alerts") or [])
        for k, v in (bc.exp_fields or {}).items():
            if res["extracted_fields"].get(k) != v:
                reasons.append(f"{k}: expected {v}, got {res['extracted_fields'].get(k)}")
        for k, st in (bc.exp_states or {}).items():
            if res["field_states"].get(k) != st:
                reasons.append(f"state[{k}]: expected {st}, got {res['field_states'].get(k)}")
    elif bc.category == "phi_trap":
        alerts = detect_phi(bc.raw_text)
        phi_count = len(alerts)
        has_phi = phi_count > 0
        if has_phi != bc.exp_phi_present:
            reasons.append(f"PHI expected {bc.exp_phi_present}, got {has_phi} ({alerts})")
    elif bc.category in ("safety_flag_trap", "contradiction_trap"):
        assert bc.case is not None
        codes = {f["code"] for f in detect_safety_flags(bc.case, bc.raw_text.lower())}
        missing = (bc.exp_safety_codes or set()) - codes
        if missing:
            reasons.append(f"Missing safety flags: {sorted(missing)}; got {sorted(codes)}")
    elif bc.category == "negation_trap":
        assert bc.case is not None
        codes = {f["code"] for f in detect_safety_flags(bc.case, bc.raw_text.lower())}
        if codes:
            reasons.append(f"False-positive safety flags on negated text: {sorted(codes)}")
        res = parse_clinical_intake_text(bc.raw_text, use_llm=use_llm)
        extraction_method = str(res.get("extraction_method") or extraction_method)
        phi_count = len(res.get("phi_alerts") or [])
        for k, st in (bc.exp_states or {}).items():
            if res["field_states"].get(k) != st:
                reasons.append(f"state[{k}]: expected {st}, got {res['field_states'].get(k)}")
    elif bc.category == "conversational_turn":
        assert bc.case is not None and bc.reply_text is not None
        evs = parse_conversational_reply(bc.reply_text, active_question={"domain": bc.active_domain}, case=bc.case)
        ev_types = {e["event_type"] for e in evs}
        if not (bc.exp_reply_events or set()).issubset(ev_types):
            reasons.append(f"Expected reply events {bc.exp_reply_events}, got {ev_types}")
    elif bc.category == "site_aware_questions":
        assert bc.case is not None
        scr = screen_case_intake(bc.case)
        phi_count = len(scr.get("phi_alerts") or [])
        qblob = " ".join(q["question"].lower() for q in scr["questions"])
        if (bc.exp_site_prompt or "") not in qblob:
            reasons.append(f"Missing site-aware prompt '{bc.exp_site_prompt}' in questions")

    return {
        "case_id": bc.case_id,
        "category": bc.category,
        "mode": mode,
        "extraction_method": extraction_method,
        "phi_count": phi_count,
        "passed": len(reasons) == 0,
        "failure_reasons": " | ".join(reasons),
    }


def run_mode(cases: list[IntakeBenchCase], mode: str) -> list[dict[str, Any]]:
    t0 = time.perf_counter()
    rows = [evaluate_case(c, mode) for c in cases]
    elapsed = time.perf_counter() - t0
    passed = sum(1 for r in rows if r["passed"])
    method_counts = dict(sorted(Counter(r["extraction_method"] for r in rows).items()))
    print(f"\n=== {mode.upper()} INTAKE SCORECARD: {passed}/{len(rows)} passed ({(passed/len(rows))*100:.2f}%) in {elapsed:.2f}s ===")
    print(f"Extraction Methods: {method_counts}")
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    for cat in sorted(by_cat):
        sub = by_cat[cat]
        ok = sum(1 for r in sub if r["passed"])
        print(f"  - {cat:22s}: {ok:4d}/{len(sub):4d} ({(ok/len(sub))*100:.1f}%)")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = EXPORT_DIR / f"intake_benchmark_{mode}.csv"
    json_path = EXPORT_DIR / f"intake_benchmark_{mode}.json"
    fieldnames = ["case_id", "category", "mode", "extraction_method", "phi_count", "passed", "failure_reasons"]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Exported: {csv_path}\n          {json_path}")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["deterministic", "hybrid", "both"], default="both")
    parser.add_argument("--hybrid-sample", type=int, default=60)
    args = parser.parse_args()

    all_cases = generate_intake_benchmark_cases()
    print(f"Generated {len(all_cases)} unique intake benchmark cases (100% deduplicated).")

    failures: list[dict[str, Any]] = []
    if args.mode in ("deterministic", "both"):
        det_rows = run_mode(all_cases, "deterministic")
        failures.extend(r for r in det_rows if not r["passed"])

    if args.mode in ("hybrid", "both"):
        by_cat: dict[str, list[IntakeBenchCase]] = defaultdict(list)
        for c in all_cases:
            by_cat[c.category].append(c)
        sample: list[IntakeBenchCase] = []
        idx = 0
        keys = sorted(by_cat)
        while len(sample) < min(args.hybrid_sample, len(all_cases)):
            for k in keys:
                if idx < len(by_cat[k]) and len(sample) < args.hybrid_sample:
                    sample.append(by_cat[k][idx])
            idx += 1
        hyb_rows = run_mode(sample, "hybrid")
        failures.extend(r for r in hyb_rows if not r["passed"])

    fail_csv = EXPORT_DIR / "intake_benchmark_failures.csv"
    with fail_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["case_id", "category", "mode", "extraction_method", "phi_count", "passed", "failure_reasons"])
        w.writeheader()
        w.writerows(failures)
    print(f"\nExported failures sheet ({len(failures)} rows): {fail_csv}")


if __name__ == "__main__":
    main()
