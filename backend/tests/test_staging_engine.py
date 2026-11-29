"""Unit tests for Pan-Cancer Staging Engine, STG-00, and Page 3 Case Audit."""
from __future__ import annotations

import pytest

from app.schemas import SyntheticCase
from app.services.intake_screening import screen_case_intake
from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent
from app.services.staging_engine import _derive_stage_group, derive_or_verify_staging


def _case(**kwargs) -> SyntheticCase:
    base = {
        "scenario_title": "Pan-Cancer Staging Test",
        "case_summary": "Synthetic oncology case for deterministic staging verification.",
    }
    base.update(kwargs)
    return SyntheticCase.model_validate(base)


def test_breast_anatomic_and_prognostic_staging() -> None:
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER-positive, PR-positive, HER2-negative, Grade 2",
        case_summary=(
            "54-year-old female with 3.2 cm left breast mass and 1 biopsy-proven ipsilateral axillary lymph node. "
            "CT/bone scan negative for distant metastases (M0). ER+, PR+, HER2-, Grade 2."
        ),
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage IIB",
    )
    res = derive_or_verify_staging(case)
    assert res["status"] == "mapped"
    assert res["site_key"] == "breast"
    assert res["derived_t_stage"] == "T2"
    assert res["derived_n_stage"] == "N1"
    assert res["derived_m_stage"] == "M0"
    assert res["derived_stage_group"] == "Stage IIB"
    assert res["prognostic_stage_group"] == "Stage IB"
    assert res["concordant"] is True
    assert res["discrepancies"] == []
    assert res["missing_prognostic_factors"] == []


def test_breast_missing_prognostic_factors_surfaced_on_page3() -> None:
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma",
        case_summary="3.0 cm breast tumor with positive axillary lymph node and no distant metastases.",
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage IIB",
    )
    audit = screen_case_intake(case)
    stg = audit["staging_audit"]
    assert stg["status"] == "mapped"
    assert stg["mode"] == "verified_concordant"
    assert len(stg["missing_prognostic_factors"]) == 4
    assert any(q["domain"] == "staging_audit" for q in audit["questions"])


@pytest.mark.parametrize(
    "site_key,system,t,n,m,hpv,factors,expected",
    [
        ("breast", "AJCC 8th Edition", "T2", "N1", "M0", "unknown", {}, "Stage IIB"),
        ("head_and_neck", "AJCC 8th Edition (HPV/p16-Positive Oropharynx)", "T2", "N1", "M0", "positive", {}, "Stage I"),
        ("head_and_neck", "AJCC 8th Edition (Conventional / p16-Negative Oropharynx)", "T2", "N1", "M0", "negative", {}, "Stage III"),
        ("lung_nsclc", "AJCC 8th/9th Edition (Lung NSCLC)", "T2b", "N2", "M0", "unknown", {}, "Stage IIIA"),
        ("lung_sclc", "AJCC 8th Edition / VALSG", None, None, "M0", "unknown", {}, "Limited Stage"),
        ("esophagus", "AJCC 8th Edition (Esophagus & GEJ)", "T3", "N1", "M0", "unknown", {}, "Stage IIIB"),
        ("cervix", "FIGO 2018 / AJCC 9th Edition", "T2b", "N1", "M0", "unknown", {}, "Stage IIIC1"),
        ("endometrium", "FIGO 2023 / AJCC 8th Edition", "T2", "N0", "M0", "unknown", {}, "Stage II"),
        ("ovary", "FIGO 2014 / AJCC 8th Edition", "T3", "N0", "M0", "unknown", {}, "Stage IIIC"),
        ("colorectal", "AJCC 8th Edition (Colorectal)", "T3", "N1a", "M0", "unknown", {}, "Stage IIIB"),
        ("anal", "AJCC 8th/9th Edition (Anal Canal)", "T2", "N0", "M0", "unknown", {}, "Stage IIA"),
        ("stomach", "AJCC 8th Edition (Stomach / Gastric)", "T3", "N0", "M0", "unknown", {}, "Stage IIA"),
        ("pancreas", "AJCC 8th Edition (Pancreas)", "T2", "N1", "M0", "unknown", {}, "Stage IIB"),
        ("hcc", "AJCC 8th Edition / BCLC", "T2", "N0", "M0", "unknown", {}, "Stage I"),
        ("prostate", "AJCC 8th Edition Prognostic", "T2b", "N0", "M0", "unknown", {"psa": 14.0, "grade_group": 2}, "Stage IIB"),
        ("bladder", "AJCC 8th Edition (Bladder)", "T2", "N0", "M0", "unknown", {}, "Stage II"),
        ("kidney", "AJCC 8th Edition (Kidney / RCC)", "T3", "N0", "M0", "unknown", {}, "Stage III"),
        ("testis", "AJCC 8th Edition / IGCCCG", "T1", "N0", "M0", "unknown", {}, "Stage I"),
        ("lymphoma", "Lugano / Ann Arbor", "T2", "N1", "M0", "unknown", {}, "Stage II"),
        ("myeloma", "R-ISS / R2-ISS", None, None, "M0", "unknown", {}, "R-ISS Stage II"),
        ("cns", "WHO CNS5 2021", None, None, "M0", "unknown", {"who_grade": 4}, "WHO Grade 4"),
        ("sarcoma", "AJCC 8th Edition / FNCLCC", "T3", "N0", "M0", "unknown", {"fnclcc_grade": 3}, "Stage IIIA"),
        ("melanoma", "AJCC 8th Edition (Melanoma)", "T2", "N1", "M0", "unknown", {}, "Stage III"),
        ("thyroid", "AJCC 8th Edition (Thyroid)", "T2", "N1", "M0", "unknown", {"age_years": 42, "subtype": "differentiated"}, "Stage I"),
    ],
)
def test_pan_cancer_stage_groups(
    site_key: str,
    system: str,
    t: str | None,
    n: str | None,
    m: str,
    hpv: str,
    factors: dict,
    expected: str,
) -> None:
    assert _derive_stage_group(
        system, t, n, m, hpv_p16=hpv, site_key=site_key, prognostic_factors=factors
    ) == expected


def test_unmapped_site_never_falls_back_to_head_and_neck() -> None:
    assert _derive_stage_group("Unknown System", "T2", "N1", "M0", site_key="unmapped") is None

    rare_case = _case(
        primary_site="Mesothelioma of Tunica Vaginalis",
        histology="Epithelioid",
        case_summary="3.0 cm paratesticular mass with 1 ipsilateral regional lymph node and no distant metastases (M0).",
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage II",
    )
    res = derive_or_verify_staging(rare_case)
    assert res["status"] == "unmapped"
    assert res["site_key"] == "unmapped"
    assert res["derived_t_stage"] is None
    assert res["derived_n_stage"] is None
    assert res["derived_stage_group"] is None
    assert res["discrepancies"] == []

    stg = run_pre_mdt_staging_agent(rare_case)
    assert stg.status == "unmapped"
    assert stg.mode == "verified_concordant"
    assert stg.discrepancies == []


def test_verified_stage_locks_on_page3_without_discrepancy() -> None:
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="3.2 cm breast mass, positive axillary node, M0.",
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage IIB",
        verified_stage="cT2 N1 M0 (Anatomic Stage IIB / Prognostic Stage IB)",
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.mode == "verified_concordant"
    assert stg.provisional_stage_label == "cT2 N1 M0 (Anatomic Stage IIB / Prognostic Stage IB)"
    assert stg.discrepancies == []


def test_integrity_auditor_whitelists_trial_ranges_prognostic_stage_and_biomarker_exclusions() -> None:
    from app.services.case_integrity import audit_unverified_case_claims

    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER-positive, PR-positive, HER2-negative, Grade 2",
        case_summary="54-year-old female with 3.2 cm left breast mass, 1 positive axillary node, M0.",
        age_years=54,
        sex_at_birth="Female",
        clinical_t_stage="cT2",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="Stage IIB",
    )
    payload = {
        "spoken_statement": (
            "Although ACOSOG Z0011 evaluated T1-T2 cN0-N1 patients with 1-2 positive sentinel nodes, "
            "this patient has clinical stage IIB (cT2 cN1 M0; AJCC 8th Prognostic Stage IB). "
            "Brachytherapy is not indicated, and T-DM1 is not indicated in HER2-negative disease."
        ),
        "simplified_conclusion": "Recommend WBI plus RNI; brachytherapy is not indicated and T-DM1 is contraindicated for HER2-negative disease.",
    }
    flags = audit_unverified_case_claims(case, payload)
    assert flags == []


def test_chair_quality_preserves_conditional_consensus_and_connected_evidence() -> None:
    from app.round_schemas import FinalMDTReport
    from app.services.chair_report_quality import ensure_chair_report_completeness

    report_obj = FinalMDTReport(
        run_id="run-q-1",
        report_title="Breast Cancer MDT Synthesis",
        consensus_status="qualified_consensus",
        chair_conclusion="Proceed with BCS + SLNB followed by systemic therapy and WBI+RNI.",
        overall_educational_synthesis="Multidisciplinary conditional consensus.",
        chair_reflection="Balanced educational synthesis.",
        primary_recommendation="BCS + SLNB, Oncotype DX, systemic therapy, WBI + RNI.",
        clinical_rationale_synthesis="Grounded in NCCN Breast, RxPONDER, and MA.20.",
        consensus_points=[],
        unresolved_disagreements=[],
        minority_and_dissenting_views=[],
        major_uncertainties=[],
        missing_information_before_real_world_review=[],
        patient_and_family_considerations=[],
        feasibility_and_resource_considerations=[],
        governance_and_safeguarding_considerations=[],
        evidence_retrieval_connected=True,
        evidence_limitations=["Citations require clinician review."],
    )
    cleaned = ensure_chair_report_completeness(report_obj, case=_case(primary_site="Breast"), round1_rows=[], round2_rows=[], round3_rows=[])
    assert cleaned.consensus_status == "qualified_consensus"
    assert "evidence retrieval is not connected" not in cleaned.overall_educational_synthesis.lower()
    assert "local medical-library evidence retrieval was connected" in cleaned.overall_educational_synthesis.lower()


def test_digest_mode_r2_strips_legacy_source_opinion_responses_and_excludes_self_for_pp(monkeypatch) -> None:
    import asyncio
    from app.agents.catalog import AGENT_PROFILES
    from app.round_schemas import RoundContributionDraft
    from app.services import mdt_generation

    pp01 = next(p for p in AGENT_PROFILES if p["agent_id"] == "PP-01")
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="54-year-old female, cT2 N1 M0.",
    )
    captured_schemas = []

    async def fake_generate_structured(prompt, schema_cls, max_tokens=900):
        captured_schemas.append(schema_cls)
        assert "INDIVIDUAL PERSPECTIVE MANDATE (PP-01" in prompt
        assert "SERVER-IDENTIFIED ATTRIBUTED SOURCE OPINIONS" not in prompt
        return RoundContributionDraft(
            position="conditional",
            provisional_conclusion="Focus on functional recovery and work/daily life clarity.",
            response_to_other_perspectives="I appreciate Surgical Oncology's plan and emphasize arm mobility.",
            agreements=[],
            substantive_challenges=[],
            position_changes=[],
            remaining_unknowns=[],
            risk_flags=[],
            confidence=0.8,
            spoken_statement="From the patient quality-of-life lens, preserving arm function and clear timelines matters most.",
            simplified_conclusion="Prioritize functional recovery and transparent scheduling.",
            citations=[],
            red_flag=False,
            red_flag_reason=None,
            stance_status="refined",
        )

    monkeypatch.setattr(mdt_generation, "_generate_structured", fake_generate_structured)
    res = asyncio.run(
        mdt_generation.generate_debate_contribution(
            profile=pp01,
            case=case,
            own_independent_assessment={"position": "conditional", "provisional_conclusion": "Preserve QoL."},
            peer_views=[
                {"agent_id": "PP-01", "agent_name": "PP-01", "assessment": {"position": "conditional", "provisional_conclusion": "Self"}},
                {"agent_id": "SO-01", "agent_name": "SO-01", "assessment": {"position": "supports", "provisional_conclusion": "BCS + SLNB."}},
            ],
            round_digest=[{"agent_id": "SO-01", "simplified_conclusion": "BCS + SLNB."}],
        )
    )
    assert captured_schemas == [RoundContributionDraft]
    assert "PP-01" not in res.source_peer_ids
    assert "SO-01" in res.source_peer_ids


def test_parallel_batch_default_and_chair_synthesis_reconciliation() -> None:
    from app.round_schemas import FinalReportDraft
    from app.schemas import PatientRunRequest
    from app.services.mdt_chair_reconciler import reconcile_chair_report_draft

    req = PatientRunRequest(case_version_id="11111111-1111-4111-8111-111111111111")
    assert req.batch_concurrency == 4

    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="54-year-old female, cT2 N1 M0.",
        known_unknowns=["Oncotype DX recurrence score pending"],
    )
    r1 = [
        {"agent_id": "RO-01", "agent_name": "RO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "WBI + RNI with DIBH.", "citations": ["NCCN-BREAST-2026"]}},
        {"agent_id": "MO-01", "agent_name": "MO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "Adjuvant chemo + endocrine therapy.", "citations": ["RxPONDER"]}},
        {"agent_id": "SO-01", "agent_name": "SO", "status": "completed", "assessment": {"position": "supports", "simplified_conclusion": "BCS with SLNB/TAD.", "citations": ["ACOSOG-Z0011"]}},
    ]
    r2 = [
        {"agent_id": "RO-01", "agent_name": "RO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "WBI + RNI with DIBH.", "citations": ["NCCN-BREAST-2026"], "red_flag": True, "red_flag_reason": "Verify mean heart dose < 4 Gy with DIBH."}},
        {"agent_id": "MO-01", "agent_name": "MO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "Adjuvant chemo + endocrine therapy.", "citations": ["RxPONDER"]}},
        {"agent_id": "SO-01", "agent_name": "SO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "BCS with SLNB/TAD.", "citations": ["ACOSOG-Z0011"]}},
    ]
    r3 = [
        {"agent_id": "RO-01", "agent_name": "RO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "WBI + RNI with DIBH.", "citations": ["NCCN-BREAST-2026"]}},
        {"agent_id": "MO-01", "agent_name": "MO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "Adjuvant chemo + endocrine therapy.", "citations": ["RxPONDER"]}},
        {"agent_id": "SO-01", "agent_name": "SO", "status": "completed", "result": {"position": "supports", "simplified_conclusion": "BCS with SLNB/TAD.", "citations": ["ACOSOG-Z0011"]}},
    ]
    draft = FinalReportDraft(
        report_title="Breast Cancer (cT2 N1 M0) MDT Educational Synthesis",
        primary_recommendation="BCS followed by adjuvant systemic therapy and WBI + RNI with DIBH.",
        clinical_rationale="Multimodal therapy grounded in NCCN Breast, RxPONDER, and ACOSOG Z0011.",
        consensus_status="consensus",
        chair_conclusion="Unified multimodal educational plan across surgery, medical oncology, and radiation oncology.",
        overall_educational_synthesis="All specialties align on curative-intent multimodal therapy with cardiac-sparing DIBH radiotherapy.",
        chair_reflection="Balanced educational synthesis.",
    )
    report = reconcile_chair_report_draft("run-test", case, r1, r2, r3, draft)
    assert report.consensus_status == "consensus"
    assert sum(w["weight_percent"] for w in report.specialty_weighting) == 100
    assert "BCS" in report.summary_cards.surgical_plan
    assert "WBI" in report.summary_cards.radiation_plan
    assert len(report.resolved_red_flags) == 1
    assert "RO-01" in report.resolved_red_flags[0].resolution
    assert not any("evidence retrieval is not connected" in s.lower() for s in report.evidence_limitations)


def test_cervix_negated_sidewall_and_hydronephrosis_resolve_to_ct2b() -> None:
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    case = _case(
        primary_site="Uterine Cervix",
        histology="Squamous cell carcinoma",
        clinical_t_stage="cT2b",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="IIIC1",
        case_summary=(
            "48-year-old female with newly diagnosed squamous cell carcinoma of the uterine cervix, "
            "4.8 cm primary tumor with bilateral parametrial involvement (not reaching pelvic sidewall) "
            "and 2 FDG-avid pelvic lymph nodes, no para-aortic or distant metastases, no hydronephrosis "
            "(FIGO 2018 Stage IIIC1 / cT2b N1 M0)."
        ),
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.provisional_stage_label == "cT2b N1 M0 (Stage IIIC1)"
    assert stg.discrepancies == []


@pytest.mark.parametrize(
    "phrase",
    [
        "bilateral parametrial involvement without pelvic sidewall involvement/extension and without hydronephrosis",
        "parametrial invasion with no pelvic sidewall extension and no hydronephrosis",
        "parametrial extension, pelvic sidewall extension: absent, hydronephrosis: none",
    ],
)
def test_cervix_negated_sidewall_variants_do_not_trigger_t3b(phrase: str) -> None:
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    case = _case(
        primary_site="Cervix",
        histology="Squamous cell carcinoma",
        clinical_t_stage="cT2b",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="IIIC1",
        case_summary=f"4.8 cm cervical tumor with {phrase}, 2 FDG-avid positive pelvic lymph nodes, no para-aortic or distant metastases.",
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.provisional_tnm["t"] == "T2b"
    assert not any("T3b" in d for d in stg.discrepancies)


def test_nsclc_station_negation_preserves_n2_stage_iiib() -> None:
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    case = _case(
        primary_site="Lung (Right Upper Lobe)",
        histology="Adenocarcinoma",
        clinical_t_stage="cT3",
        clinical_n_stage="cN2",
        clinical_m_stage="cM0",
        stage_group="IIIB",
        case_summary=(
            "64-year-old male with newly diagnosed unresectable right upper lobe lung adenocarcinoma, "
            "5.6 cm primary tumor invading the parietal pleura with multi-station bulky ipsilateral "
            "mediastinal lymphadenopathy (stations 4R and 7, EBUS-TBNA proven), no contralateral "
            "mediastinal nodes and no distant metastases on PET-CT and brain MRI (cT3 N2 M0, Stage IIIB)."
        ),
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.provisional_stage_label == "cT3 N2 M0 (Stage IIIB)"
    assert stg.discrepancies == []


def test_rectal_station_negation_preserves_n1_stage_iiib() -> None:
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    case = _case(
        primary_site="Rectum",
        histology="Adenocarcinoma",
        clinical_t_stage="cT3",
        clinical_n_stage="cN1",
        clinical_m_stage="cM0",
        stage_group="IIIB",
        case_summary=(
            "58-year-old male with mid-to-low rectal adenocarcinoma, 4.5 cm primary tumor invading 4 mm "
            "into mesorectal fat (cT3b) with 2 suspicious mesorectal lymph nodes on pelvic MRI, MRF clear, "
            "EMVI-negative, no lateral pelvic sidewall nodes, and no distant metastases (cT3 N1 M0, Stage IIIB)."
        ),
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.provisional_stage_label == "cT3 N1b M0 (Stage IIIB)"
    assert stg.discrepancies == []


def test_true_n0_lymphadenopathy_still_derives_n0() -> None:
    from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent

    case = _case(
        primary_site="Lung (Right Upper Lobe)",
        histology="Adenocarcinoma",
        clinical_t_stage="cT3",
        clinical_n_stage="cN0",
        clinical_m_stage="cM0",
        stage_group="IIB",
        case_summary=(
            "62-year-old male with 5.4 cm right upper lobe lung adenocarcinoma, "
            "no regional or distant lymphadenopathy and no distant metastases on PET-CT (cT3 N0 M0, Stage IIB)."
        ),
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.provisional_tnm["n"] == "N0"
    assert stg.discrepancies == []
