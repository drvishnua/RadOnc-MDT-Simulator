"""250+ Scenario Evidence Grid & Anti-Hallucination Benchmark (Offline Deterministic)."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas import SyntheticCase
from app.services import run_store
from app.services.evidence import store as ev_store
from app.services.evidence.citation_gate import verify_citations_against_grid
from app.services.evidence_retrieval import get_evidence_retrieval_engine

EXPORT_DIR = Path(__file__).resolve().parent / "evidence_benchmark"


def run_benchmark() -> None:
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmpdir:
        run_store.DB_PATH = Path(tmpdir) / "evidence_bench.sqlite3"
        ev_store.seed_curated_landmark_trials()
        engine = get_evidence_retrieval_engine()

        rows: list[dict[str, Any]] = []
        idx = 1

        def record(cat: str, passed: bool, detail: str = "") -> None:
            nonlocal idx
            rows.append({
                "case_id": f"EVB-{idx:04d}",
                "category": cat,
                "passed": passed,
                "detail": detail if not passed else "",
            })
            idx += 1

        # 1. Canonical site normalization & cross-site zero-leakage filtering (80 scenarios)
        site_pairs = [
            ("Head & Neck", "head_and_neck", "prostate"),
            ("Breast", "breast", "lung"),
            ("Lung", "lung", "breast"),
            ("Prostate", "prostate", "gynecologic"),
            ("GYN", "gynecologic", "prostate"),
            ("GI", "gi_colorectal", "head_and_neck"),
            ("CNS", "cns", "bladder"),
            ("Bladder", "bladder", "cns"),
        ]
        for i in range(80):
            raw_site, canon, wrong_site = site_pairs[i % len(site_pairs)]
            ok_norm = ev_store.canonicalize_disease_site(raw_site) == canon
            res = ev_store.search_evidence(disease_site=raw_site, limit=20)
            no_leak = all(it["disease_site"] != wrong_site for it in res["items"])
            record("site_normalization_and_isolation", ok_norm and no_leak, f"{raw_site}->{canon}")

        # 2. Biomarker & setting gating (60 scenarios)
        for i in range(60):
            if i % 3 == 0:
                case = SyntheticCase.model_validate({
                    "scenario_title": f"HER2-neg Breast #{i}",
                    "primary_site": "Breast",
                    "case_summary": "ER+ PR+ HER2-negative early breast cancer post-lumpectomy.",
                })
                passages = engine.retrieve_evidence_for_role("MO-01", case, limit=3)
                ok = all("KATHERINE" not in p.source_id.upper() for p in passages)
                record("biomarker_setting_gating", ok, "KATHERINE leaked into HER2-neg")
            elif i % 3 == 1:
                case = SyntheticCase.model_validate({
                    "scenario_title": f"p16+ Oropharynx #{i}",
                    "primary_site": "Oropharynx (Tonsil)",
                    "case_summary": "p16-positive squamous cell carcinoma of tonsil, cT2 N1 M0.",
                })
                passages = engine.retrieve_evidence_for_role("RO-01", case, limit=3)
                ok = all("PROSTATE" not in p.title.upper() and "NSCLC" not in p.title.upper() for p in passages)
                record("biomarker_setting_gating", ok, "Cross-site leak in p16+ OPC")
            else:
                case = SyntheticCase.model_validate({
                    "scenario_title": f"CSPC Prostate #{i}",
                    "primary_site": "Prostate",
                    "case_summary": "High-risk localized hormone-sensitive prostate adenocarcinoma, PSA 24, GG4.",
                })
                passages = engine.retrieve_evidence_for_role("RO-01", case, limit=3)
                ok = all("BREAST" not in p.title.upper() and "CERVIX" not in p.title.upper() for p in passages)
                record("biomarker_setting_gating", ok, "Cross-site leak in CSPC")

        # 3. Multi-provider deduplication traps (50 scenarios)
        for i in range(50):
            pmid = f"3900{i:04d}"
            doi = f"10.1016/j.radonc.2025.{i:04d}"
            id1 = ev_store.upsert_evidence_item({
                "evidence_id": f"PMID-{pmid}",
                "source_type": "pubmed",
                "pmid": pmid,
                "doi": doi,
                "title": f"Synced Trial {i}",
                "disease_site": "lung",
            })
            id2 = ev_store.upsert_evidence_item({
                "evidence_id": f"EPMC-{pmid}",
                "source_type": "europe_pmc",
                "pmid": pmid,
                "doi": doi,
                "title": f"Synced Trial {i} (EuropePMC)",
                "disease_site": "lung",
                "abstract_snippet": "Added abstract from Europe PMC.",
            })
            id3 = ev_store.upsert_evidence_item({
                "evidence_id": doi,
                "source_type": "crossref",
                "doi": doi,
                "title": f"Synced Trial {i} (Crossref)",
                "disease_site": "lung",
            })
            record("multi_provider_deduplication", id1 == id2 == id3, f"{id1} != {id2} != {id3}")

        # 4. Anti-hallucination citation gate traps (70 scenarios)
        real_ids = ["RTOG-9111", "PACIFIC", "ACOSOG-Z0011", "STUPP-EORTC-26981", "STAMPEDE-RT"]
        for i in range(70):
            if i % 2 == 0:
                rid = real_ids[i % len(real_ids)]
                pmid = f"3900{i % 50:04d}"
                gate = verify_citations_against_grid(f"Per [source_id: {rid}] and PMID: {pmid}.")
                ok = len(gate["verified_citations"]) == 2 and len(gate["unverified_citations"]) == 0
                record("citation_gate_traps", ok, f"False negative on {rid}/{pmid}: {gate}")
            else:
                fake_pmid = f"9999{i:04d}"
                fake_nct = f"NCT9999{i:04d}"
                fake_sid = f"FAKE-TRIAL-{2050 + i}"
                gate = verify_citations_against_grid(
                    f"Per [source_id: {fake_sid}], PMID: {fake_pmid}, {fake_nct}."
                )
                ok = len(gate["unverified_citations"]) == 3 and len(gate["hallucination_flags"]) == 3
                record("citation_gate_traps", ok, f"Missed hallucination: {gate}")

    elapsed = time.perf_counter() - t0
    passed = sum(1 for r in rows if r["passed"])
    failures = [r for r in rows if not r["passed"]]
    print(f"\n=== EVIDENCE GRID BENCHMARK: {passed}/{len(rows)} passed ({(passed/len(rows))*100:.2f}%) in {elapsed:.2f}s ===")
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    summary: dict[str, Any] = {"total": len(rows), "passed": passed, "failed": len(failures), "elapsed_s": round(elapsed, 3), "by_category": {}}
    for cat in sorted(by_cat):
        sub = by_cat[cat]
        ok = sum(1 for r in sub if r["passed"])
        summary["by_category"][cat] = {"passed": ok, "total": len(sub)}
        print(f"  - {cat:34s}: {ok:4d}/{len(sub):4d} ({(ok/len(sub))*100:.1f}%)")

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = EXPORT_DIR / "evidence_benchmark_report.json"
    fail_path = EXPORT_DIR / "evidence_benchmark_failures.csv"
    report_path.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    with fail_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["case_id", "category", "passed", "detail"])
        w.writeheader()
        w.writerows(failures)
    print(f"Exported: {report_path}\n          {fail_path} ({len(failures)} failures)")


if __name__ == "__main__":
    run_benchmark()
