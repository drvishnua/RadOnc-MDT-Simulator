"""Deterministic regression suite v2 covering WS-1 through WS-7 forensic audit fixes."""

from __future__ import annotations

import importlib.util
import pathlib

from app.round_schemas import FinalReportDraft, StructuredDissentItem
from app.schemas import SyntheticCase
from app.services.case_integrity import (
    audit_critical_dosing_and_modality_safety,
    audit_unverified_case_claims,
)
from app.services.evidence.citation_gate import (
    normalize_source_id,
    verify_citations_against_grid,
)
from app.services.evidence_retrieval import get_evidence_retrieval_engine
from app.services.intake.clinical_parser import parse_clinical_intake_text
from app.services.intake.safety_flags import detect_safety_flags
from app.services.intake_screening import screen_case_intake
from app.services.mdt_chair_reconciler import reconcile_chair_report_draft
from app.services.mdt_llm_client import _compact
from app.services.mdt_rounds import _run_post_round_quality_gates
from app.services.ollama import build_compact_case_fact_sheet
from app.services.organ_constraints import get_constraints_for_site
from app.services.reference_catalogue import ReferenceEntry
from app.services.staging.feature_extractor import extract_features_deterministic
from app.services.staging.workup_audit import audit_mandatory_workup


def _load_forensic_cases() -> dict[str, dict]:
    script_path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "run_forensic_mdt_suite.py"
    spec = importlib.util.spec_from_file_location("run_forensic_mdt_suite", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {c["case_id"]: c for c in mod.CASES}


def test_ws1_cervix_negation_prefixes_rectal_workup_and_polarity():
    cases = _load_forensic_cases()

    # Case 05: Cervix negation scoping -> cT2b N1 M0 (Stage IIIC1)
    c5 = cases["CASE-05-CERVIX-IIIC1"]
    p5 = parse_clinical_intake_text(c5["narrative"], use_llm=False)
    e5 = p5["extracted_fields"]
    stg5 = screen_case_intake(
        SyntheticCase(
            scenario_title=c5["fallback_title"],
            primary_site=e5["primary_site"],
            histology=e5.get("histology"),
            case_summary=c5["narrative"],
            age_years=e5["age_years"],
            sex_at_birth=e5["sex_at_birth"],
            imaging_summary=e5.get("imaging_summary"),
            pathology_summary=e5.get("pathology_summary"),
        )
    )["staging_audit"]
    assert stg5["provisional_tnm"]["t"] == "T2b"
    assert stg5["provisional_tnm"]["n"] == "N1"
    assert stg5["provisional_tnm"]["stage_group"] == "Stage IIIC1"

    # Case 06: Rectal treatment-naive prefix='c' + Pelvic/Rectal MRI & MRF/EMVI present
    c6 = cases["CASE-06-RECTAL-TNT"]
    p6 = parse_clinical_intake_text(c6["narrative"], use_llm=False)
    e6 = p6["extracted_fields"]
    case6 = SyntheticCase(
        scenario_title=c6["fallback_title"],
        primary_site=e6["primary_site"],
        histology=e6.get("histology"),
        case_summary=c6["narrative"],
        age_years=e6["age_years"],
        sex_at_birth=e6["sex_at_birth"],
        imaging_summary=e6.get("imaging_summary"),
        pathology_summary=e6.get("pathology_summary"),
    )
    stg6 = screen_case_intake(case6)["staging_audit"]
    assert stg6["prefix_validation"]["expected_prefix"] == "c"
    workup6 = {w["item"]: w["status"] for w in audit_mandatory_workup("colorectal", extract_features_deterministic(case6), case6)}
    assert workup6["Pelvic / Rectal MRI"] == "present"
    assert workup6["MRF & EMVI Status"] == "present"

    # Case 04: Prostate TRUS biopsy -> prefix='c' (never 'p')
    c4 = cases["CASE-04-PROSTATE-CIED"]
    p4 = parse_clinical_intake_text(c4["narrative"], use_llm=False)
    e4 = p4["extracted_fields"]
    stg4 = screen_case_intake(
        SyntheticCase(
            scenario_title=c4["fallback_title"],
            primary_site=e4["primary_site"],
            histology=e4.get("histology"),
            case_summary=c4["narrative"],
            age_years=e4["age_years"],
            sex_at_birth=e4["sex_at_birth"],
        )
    )["staging_audit"]
    assert stg4["prefix_validation"]["expected_prefix"] == "c"

    # Case 03: Breast pCR label never emits 'cT0 N0 M0 (ypT0 ypN0 (pCR))'
    c3 = cases["CASE-03-BREAST-B51"]
    p3 = parse_clinical_intake_text(c3["narrative"], use_llm=False)
    e3 = p3["extracted_fields"]
    stg3 = screen_case_intake(
        SyntheticCase(
            scenario_title=c3["fallback_title"],
            primary_site=e3["primary_site"],
            histology=e3.get("histology"),
            case_summary=c3["narrative"],
            age_years=e3["age_years"],
            sex_at_birth=e3["sex_at_birth"],
            prior_treatment=e3.get("prior_treatment") or [],
            pathology_summary=e3.get("pathology_summary"),
        )
    )["staging_audit"]
    assert stg3["provisional_stage_label"] == "ypT0 ypN0 M0 (pCR)"

    # Case 02: Explicit biomarker polarity + SDOH/labs
    c2 = cases["CASE-02-LUNG-EGFR"]
    p2 = parse_clinical_intake_text(c2["narrative"], use_llm=False)
    bm2 = p2["extracted_fields"].get("biomarkers") or []
    assert "EGFR exon 19 deletion: positive" in bm2
    assert "ALK: negative" in bm2
    assert "ROS1: negative" in bm2
    assert any(b.startswith("PD-L1 TPS: 10%") for b in bm2)


def test_ws2_locked_clinical_facts_block():
    cases = _load_forensic_cases()
    c4 = cases["CASE-04-PROSTATE-CIED"]
    p4 = parse_clinical_intake_text(c4["narrative"], use_llm=False)
    e4 = p4["extracted_fields"]
    case4 = SyntheticCase(
        scenario_title=c4["fallback_title"],
        primary_site=e4["primary_site"],
        histology=e4.get("histology"),
        age_years=e4["age_years"],
        sex_at_birth=e4["sex_at_birth"],
        performance_status=e4["performance_status"],
        performance_status_scale=e4["performance_status_scale"],
        case_summary=c4["narrative"],
    )
    block = build_compact_case_fact_sheet(case4)
    assert "=== LOCKED CLINICAL FACTS (DO NOT CONTRADICT OR CLAIM AS MISSING) ===" in block
    assert "Never claim a biomarker, lab value, imaging study, or staging workup is missing" in block
    assert "Unspecified" not in block
    assert "CIED_PACEMAKER_ICD" in block


def test_ws3_whitelist_conditional_exclusion_and_prose_sanitization():
    case_nsclc = SyntheticCase(
        scenario_title="EGFR+ Stage IIIB NSCLC",
        primary_site="Lung (NSCLC)",
        histology="Adenocarcinoma",
        performance_status="ECOG 2",
        performance_status_scale="ECOG",
        case_summary="58/M with Stage IIIB NSCLC, ECOG 2, EGFR exon 19 deletion positive.",
    )
    flags = audit_unverified_case_claims(
        case_nsclc,
        {
            "provisional_conclusion": (
                "For this NSCLC patient with ECOG performance status 2, "
                "if final pathology shows positive margins, consider adjuvant boost."
            )
        },
    )
    assert not any("histological diagnosis" in f.lower() for f in flags)
    assert not any("performance-status" in f.lower() for f in flags)
    assert not any("positive margins" in f.lower() for f in flags)

    draft = FinalReportDraft(
        report_title="Prose Sanitization",
        consensus_status="qualified_consensus",
        chair_conclusion="Recommend definitive RT [flagged unsupported staging assertion] with OAR sparing.",
        primary_recommendation="Definitive RT [flagged unsupported staging assertion].",
        overall_educational_synthesis="Qualified consensus supporting definitive radiotherapy with standard OAR sparing.",
        chair_reflection="Educational simulation only; all safety and staging boundaries preserved.",
    )
    rep = reconcile_chair_report_draft("run-ws3", case_nsclc, [], [], [], draft)
    assert "[flagged" not in rep.chair_conclusion.lower()
    assert "[flagged" not in rep.primary_recommendation.lower()


def test_ws4_citation_normalization_and_round_audit_populated():
    assert normalize_source_id("[source_id: NCCN-CERVIX-2026]") == "NCCN-CERVIX-2026"
    assert normalize_source_id("source_id: ASTRO-CERVIX-RT") == "ASTRO-CERVIX-RT"

    r2_rows = [{"agent_id": "RO-01", "status": "completed", "result": {"spoken_statement": "Concur.", "citations": []}}]
    audit = _run_post_round_quality_gates("run-ws4", 2, r2_rows)
    assert isinstance(audit["citation_audit"], dict)
    assert "valid" in audit["citation_audit"]
    assert audit["citation_audit"]["total_citations"] == 0


def test_ws5_evidence_gating_and_trial_pinning(monkeypatch):
    engine = get_evidence_retrieval_engine()
    synthetic_entries = [
        ReferenceEntry(
            source_id="HARRISONS-GERIATRIC-FITNESS-2022",
            title="Geriatric Fitness Assessment",
            organization="Harrisons",
            source_type="textbook",
            edition_or_version="21st",
            publication_date="2022-01-01",
            specialties=["radiation_oncology"],
            topics=["lung", "nsclc", "breast", "rectum"],
            doi_or_url="https://example.org/geriatric",
        ),
        ReferenceEntry(
            source_id="ADA-WASHMAN-DIABETES-2022",
            title="Diabetes Management in Oncology",
            organization="ADA",
            source_type="guideline",
            edition_or_version="2022",
            publication_date="2022-01-01",
            specialties=["medical_oncology"],
            topics=["lung", "nsclc", "breast", "rectum"],
            doi_or_url="https://example.org/diabetes",
        ),
        ReferenceEntry(
            source_id="NCCN-ANAL-2026",
            title="NCCN Anal Carcinoma",
            organization="NCCN",
            source_type="guideline",
            edition_or_version="2026",
            publication_date="2026-01-01",
            specialties=["radiation_oncology"],
            topics=["rectum", "anal"],
            doi_or_url="https://example.org/anal",
        ),
        ReferenceEntry(
            source_id="LAURA-TRIAL-2024",
            title="LAURA: Osimertinib After Chemoradiation in EGFR-Mutated Stage III NSCLC",
            organization="NEJM",
            source_type="trial",
            edition_or_version="2024",
            publication_date="2024-06-01",
            specialties=["medical_oncology", "radiation_oncology"],
            topics=["lung", "nsclc", "egfr"],
            doi_or_url="https://example.org/laura",
        ),
        ReferenceEntry(
            source_id="PACIFIC-TRIAL",
            title="PACIFIC Durvalumab in Stage III NSCLC",
            organization="NEJM",
            source_type="trial",
            edition_or_version="2018",
            publication_date="2018-01-01",
            specialties=["medical_oncology", "radiation_oncology"],
            topics=["lung", "nsclc"],
            doi_or_url="https://example.org/pacific",
        ),
        ReferenceEntry(
            source_id="OPRA-TRIAL-2022",
            title="OPRA Organ Preservation in Rectal Adenocarcinoma",
            organization="JCO",
            source_type="trial",
            edition_or_version="2022",
            publication_date="2022-01-01",
            specialties=["radiation_oncology"],
            topics=["rectum", "tnt", "watch-and-wait"],
            doi_or_url="https://example.org/opra",
        ),
        ReferenceEntry(
            source_id="PROSPECT-TRIAL-2023",
            title="PROSPECT Neoadjuvant FOLFOX in Rectal Cancer",
            organization="NEJM",
            source_type="trial",
            edition_or_version="2023",
            publication_date="2023-01-01",
            specialties=["medical_oncology"],
            topics=["rectum"],
            doi_or_url="https://example.org/prospect",
        ),
    ]
    monkeypatch.setattr("app.services.reference_catalogue.get_active_reference_catalogue", lambda *a, **k: synthetic_entries)
    monkeypatch.setattr(engine, "retrieve_pubmed_conservative_evidence", lambda *a, **k: [])

    case_egfr = SyntheticCase(
        scenario_title="EGFR+ NSCLC",
        primary_site="Lung (NSCLC)",
        age_years=58,
        relevant_comorbidities=[],
        case_summary="58/M with unresectable Stage IIIB NSCLC, EGFR exon 19 deletion positive.",
    )
    res_egfr = engine.retrieve_evidence_for_role("MO-01", case_egfr, limit=5)
    ids_egfr = [p.source_id for p in res_egfr]
    assert "HARRISONS-GERIATRIC-FITNESS-2022" not in ids_egfr
    assert "ADA-WASHMAN-DIABETES-2022" not in ids_egfr
    assert "LAURA" in ids_egfr[0]
    pac = next((p for p in res_egfr if "pacific" in p.source_id.lower()), None)
    if pac is not None:
        assert "EGFR CAUTION" in pac.snippet

    case_rect = SyntheticCase(
        scenario_title="Low Rectal TNT",
        primary_site="Rectum",
        age_years=60,
        case_summary="60/M with low rectal adenocarcinoma 3 cm from anal verge, MRF threatened, EMVI+, wants Watch-and-Wait.",
    )
    res_rect = engine.retrieve_evidence_for_role("MO-01", case_rect, limit=5)
    ids_rect = [p.source_id for p in res_rect]
    assert "NCCN-ANAL-2026" not in ids_rect
    assert any("OPRA" in sid for sid in ids_rect)
    prosp = next((p for p in res_rect if p.source_id == "PROSPECT-TRIAL-2023"), None)
    if prosp:
        assert "INELIGIBLE FOR PROSPECT" in prosp.snippet


def test_ws6_critical_safety_guardrails_cied_and_cervix_oars():
    case_hn = SyntheticCase(scenario_title="Tongue", primary_site="Oral Cavity (Tongue)", case_summary="50/M oral tongue SCC.")
    alerts_hn = audit_critical_dosing_and_modality_safety(
        case_hn, {"spoken_statement": "Give weekly cisplatin 100 mg/m2 and perform ALND."}
    )
    codes_hn = {a["code"] for a in alerts_hn}
    assert "UNSAFE_WEEKLY_CISPLATIN_DOSE" in codes_hn
    assert "OFFSITE_HN_TERMINOLOGY" in codes_hn

    case_rect = SyntheticCase(scenario_title="Rectum", primary_site="Rectum", case_summary="66/M rectal cancer.")
    alerts_rect = audit_critical_dosing_and_modality_safety(
        case_rect, {"spoken_statement": "Deliver 25 Gy in 25 fx or 45 Gy short-course RT."}
    )
    codes_rect = {a["code"] for a in alerts_rect}
    assert "INVALID_SCRT_FRACTIONATION" in codes_rect
    assert "MISLABELED_LCRT_AS_SCRT" in codes_rect

    case_pros = SyntheticCase(scenario_title="Prostate", primary_site="Prostate", case_summary="71/M cT2b N0 M0 prostate cancer with pacemaker.")
    alerts_pros = audit_critical_dosing_and_modality_safety(
        case_pros, {"spoken_statement": "Consider concurrent chemoradiation with cisplatin."}
    )
    assert any(a["code"] == "NONSTANDARD_PROSTATE_CCRT" for a in alerts_pros)
    cied_flags = detect_safety_flags(case_pros, case_pros.case_summary)
    cied_flag = next(f for f in cied_flags if f["code"] == "CIED_PACEMAKER_ICD")
    assert "6-10 MV" in cied_flag["detail"] and "< 2 Gy" in cied_flag["detail"] and "remote" in cied_flag["detail"]

    case_br = SyntheticCase(scenario_title="Left Breast", primary_site="Breast", case_summary="46/F left-sided breast cancer.")
    alerts_br = audit_critical_dosing_and_modality_safety(
        case_br, {"spoken_statement": "DIBH is unnecessary here."}
    )
    assert any(a["code"] == "LEFT_BREAST_DIBH_OMISSION" for a in alerts_br)

    cervix_oars = get_constraints_for_site("Cervix", sex_at_birth="Female")
    cervix_organs = {c.organ for c in cervix_oars}
    assert {"Bladder", "Rectum", "Sigmoid", "Bowel"}.issubset(cervix_organs)


def test_ws7_chair_dissent_validation_and_sequence_guardrails():
    # Empty dissenting_roles + blank basis should be dropped/cleaned
    case_pros = SyntheticCase(
        scenario_title="Prostate SBRT",
        primary_site="Prostate",
        case_summary="71/M cT2b N0 M0 prostate cancer, IPSS 18.",
    )
    draft_pros = FinalReportDraft(
        report_title="Prostate Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="Proceed with 5-fraction SBRT combined with androgen deprivation therapy.",
        primary_recommendation="Proceed with 5-fraction SBRT combined with androgen deprivation therapy.",
        overall_educational_synthesis="Qualified consensus supporting 5-fraction SBRT with cardiology clearance.",
        chair_reflection="Educational simulation only; all safety boundaries preserved.",
        structured_dissent_report=[
            StructuredDissentItem(
                dissenting_roles=[],
                core_clinical_disagreement="Blank role item",
                evidence_or_safety_basis="",
                resolution_or_clinical_trigger="Drop me",
            ),
            StructuredDissentItem(
                dissenting_roles=["RO-02"],
                core_clinical_disagreement="Prefer moderate hypofractionation for IPSS 18.",
                evidence_or_safety_basis="High baseline urinary symptom burden.",
                resolution_or_clinical_trigger="Discuss urinary toxicity trade-off.",
            ),
        ],
    )
    rep_pros = reconcile_chair_report_draft("run-ws7-p", case_pros, [], [], [], draft_pros)
    assert len(rep_pros.structured_dissent_report) == 1
    assert rep_pros.structured_dissent_report[0].dissenting_roles == ["RO-02"]
    assert "IPSS >= 15" in rep_pros.chair_conclusion
    assert "4-6 months short-course ADT" in rep_pros.chair_conclusion

    # Oral cavity treatment-naive must lead with Step 1 surgery
    case_oc = SyntheticCase(
        scenario_title="Oral Tongue",
        primary_site="Oral Cavity (Tongue)",
        case_summary="50/M treatment-naive cT3 N1 M0 oral tongue SCC.",
    )
    draft_oc = FinalReportDraft(
        report_title="Oral Tongue Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="Postoperative concurrent chemoradiation with cisplatin is recommended.",
        primary_recommendation="Postoperative concurrent chemoradiation with cisplatin is recommended.",
        overall_educational_synthesis="Qualified consensus supporting multimodality management of oral tongue SCC.",
        chair_reflection="Educational simulation only; all safety boundaries preserved.",
    )
    rep_oc = reconcile_chair_report_draft("run-ws7-oc", case_oc, [], [], [], draft_oc)
    assert rep_oc.chair_conclusion.startswith("Step 1: Upfront primary surgical resection")

    # Rectal TNT: Watch-and-Wait conditioned on cCR after TNT, never TNT conditioned on cCR
    case_rect = SyntheticCase(
        scenario_title="Rectal TNT",
        primary_site="Rectum",
        case_summary="66/M cT3 N1b M0 rectal cancer.",
    )
    draft_rect = FinalReportDraft(
        report_title="Rectal Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="Total Neoadjuvant Therapy (TNT) is supported, contingent upon achieving a complete clinical response to chemo.",
        primary_recommendation="Total Neoadjuvant Therapy (TNT) is supported, contingent upon achieving a complete clinical response to chemo.",
        overall_educational_synthesis="Qualified consensus supporting total neoadjuvant therapy for locally advanced rectal cancer.",
        chair_reflection="Educational simulation only; all safety boundaries preserved.",
    )
    rep_rect = reconcile_chair_report_draft("run-ws7-r", case_rect, [], [], [], draft_rect)
    assert "Watch-and-Wait conditioned on achieving a complete clinical response (cCR) after completing TNT" in rep_rect.chair_conclusion


def test_final_polish_4_gaps_regression():
    cases = _load_forensic_cases()

    # 1. Case 01: Chair dCRT drift guardrail -> Step 1 upfront surgery, patient_goals non-empty, conditional positive margins not flagged
    c1 = cases["CASE-01-ORAL-TONGUE"]
    p1 = parse_clinical_intake_text(c1["narrative"], use_llm=False)
    e1 = p1["extracted_fields"]
    assert e1["patient_goals"] and any("speech" in g.lower() for g in e1["patient_goals"])

    case1 = SyntheticCase(
        scenario_title=c1["fallback_title"],
        primary_site=e1["primary_site"],
        histology=e1.get("histology"),
        age_years=e1["age_years"],
        sex_at_birth=e1["sex_at_birth"],
        case_summary=c1["narrative"],
        patient_goals=e1["patient_goals"],
    )
    draft_dcrt = FinalReportDraft(
        report_title="Oral Tongue dCRT Drift",
        consensus_status="qualified_consensus",
        chair_conclusion="Definitive concurrent chemoradiation (dCRT) with cisplatin is the preferred primary modality over primary surgical resection.",
        primary_recommendation="Definitive concurrent chemoradiation (dCRT) with cisplatin is the preferred primary modality over primary surgical resection.",
        overall_educational_synthesis="Qualified consensus supporting multimodality care for locally advanced oral tongue SCC.",
        chair_reflection="Educational simulation only; all safety boundaries preserved.",
    )
    rep_dcrt = reconcile_chair_report_draft("run-dcrt-drift", case1, [], [], [], draft_dcrt)
    assert rep_dcrt.chair_conclusion.startswith("Step 1: Upfront primary surgical resection")

    flags_cond = audit_unverified_case_claims(
        case1,
        {"provisional_conclusion": "Positive margins, if identified on final pathology, warrant adjuvant concurrent cisplatin."},
    )
    assert not any("positive margins" in f.lower() for f in flags_cond)

    # 2. Case 05: Hb 9.8 g/dL triggers RADIONCOLOGY_ANEMIA_OPTIMIZATION and appears in LOCKED CLINICAL FACTS
    c5 = cases["CASE-05-CERVIX-IIIC1"]
    p5 = parse_clinical_intake_text(c5["narrative"], use_llm=False)
    assert any(f.get("code") == "RADIONCOLOGY_ANEMIA_OPTIMIZATION" for f in p5.get("safety_flags") or [])
    case5 = SyntheticCase(
        scenario_title=c5["fallback_title"],
        primary_site="Cervix",
        sex_at_birth="Female",
        case_summary=c5["narrative"],
    )
    fact_sheet5 = build_compact_case_fact_sheet(case5)
    assert "RADIONCOLOGY_ANEMIA_OPTIMIZATION" in fact_sheet5

    # 3. Citation ellipsis hygiene + non-zero quality_audit.citation_audit
    compacted = _compact("Recommend definitive RT [source_id: ASTRO-CERVIX-2020] for local control.", 45)
    assert "ASTRO-CERVIX…" not in compacted
    grid_res = verify_citations_against_grid("Per [source_id: NSABP-B51] and [source_id: ASTRO-LARYNX…].")
    assert all(u["value"] != "ASTRO-LARYNX…" for u in grid_res["unverified_citations"])

    r2_with_structured = [
        {"agent_id": "RO-01", "status": "completed", "result": {"spoken_statement": "Concur.", "citations": ["NCCN-BREAST-2026"]}}
    ]
    qa = _run_post_round_quality_gates("run-qa-nonzero", 2, r2_with_structured)
    assert qa["citation_audit"]["total_citations"] >= 1
    assert qa["citation_audit"]["verified_count"] >= 1


def test_oral_cavity_step1_guardrail_strips_no_recommendation_contradiction() -> None:
    """Oral Cavity Step-1 guardrail strips contradictory 'No treatment recommendation can be made' text."""
    case = SyntheticCase(
        scenario_title="cT3 N1 M0 Oral Tongue SCC",
        primary_site="Oral Cavity",
        sex_at_birth="Male",
        case_summary="58-year-old male with cT3N1M0 lateral oral tongue SCC, surgical candidate.",
    )
    fallback_text = (
        "No treatment recommendation can be made from the supplied case. "
        "No proposition-level consensus or proposition-specific disagreement can be established "
        "because the saved contributions do not identify a shared proposition. "
        "The recorded Round-3 positions remain separately traceable as 38 insufficient_information; "
        "unresolved information includes: nodal ENE status."
    )
    draft = FinalReportDraft(
        report_title="cT3 N1 M0 Oral Tongue SCC Educational MDT Synthesis",
        consensus_status="insufficient_information",
        chair_conclusion=fallback_text,
        primary_recommendation=fallback_text,
        overall_educational_synthesis="Educational synthesis supporting Step-1 surgical resection followed by risk-adapted adjuvant therapy.",
        chair_reflection="Educational simulation only; all clinical safety boundaries preserved.",
    )
    rep = reconcile_chair_report_draft("run-oral-step1-clean", case, [], [], [], draft)
    assert rep.chair_conclusion.startswith("Step 1: Upfront primary surgical resection")
    assert rep.primary_recommendation.startswith("Step 1: Upfront primary surgical resection")
    assert "No treatment recommendation can be made" not in rep.chair_conclusion
    assert "No treatment recommendation can be made" not in rep.primary_recommendation
    assert "The recorded Round-3 positions remain separately traceable" in rep.chair_conclusion
    assert "unresolved information includes:" in rep.chair_conclusion


def test_citation_audit_aligns_with_evidence_grid_and_rejects_fabricated(tmp_path, monkeypatch) -> None:
    """quality_audit.citation_audit aligns with Evidence Grid + normalized IDs and rejects fabricated IDs."""
    from app.services import run_store
    from app.services.evidence.store import upsert_evidence_item
    from app.services.mdt_rounds import _run_post_round_quality_gates

    monkeypatch.setattr(run_store, "DB_PATH", tmp_path / "test_citation_align.db")
    run_store.initialize_database()
    upsert_evidence_item(
        {
            "evidence_id": "PMID-99887766",
            "pmid": "99887766",
            "source_type": "pubmed",
            "title": "Synthetic Oral Cavity Adjuvant Trial",
            "disease_site": "head_and_neck",
        }
    )

    rows = [
        {
            "agent_id": "RO-01",
            "status": "completed",
            "result": {
                "spoken_statement": "Supported by [source_id: PMID-99887766] and [source_id: FAKE-TRIAL-9999].",
                "citations": ["[source_id: NCCN-BREAST-2026]", "RO-02"],
            },
        }
    ]
    qa = _run_post_round_quality_gates("run-grid-align", 2, rows)
    audit = qa["citation_audit"]
    verified_ids = {c["source_id"] for c in audit["verified_citations"]}
    unverified_ids = {c["source_id"] for c in audit["unverified_citations"]}

    assert "NCCN-BREAST-2026" in verified_ids
    assert "PMID-99887766" in verified_ids
    assert unverified_ids == {"FAKE-TRIAL-9999"}
    assert "RO-02" not in verified_ids
    assert "RO-02" not in unverified_ids

