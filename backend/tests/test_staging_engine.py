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
