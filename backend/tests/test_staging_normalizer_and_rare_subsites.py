"""Unit tests for clinical_normalizer, 13 rare subsites, workup audits, and unmapped safety."""
from __future__ import annotations

import pytest

from app.schemas import SyntheticCase
from app.services.staging.clinical_normalizer import normalize_clinical_text
from app.services.staging.feature_extractor import extract_features_deterministic
from app.services.staging.systems.registry import run_site_staging
from app.services.staging.workup_audit import audit_mandatory_workup


def _make_case(
    primary_site: str,
    summary: str,
    imaging: str = "",
    pathology: str = "",
    investigations: list[str] | None = None,
    histology: str | None = None,
) -> SyntheticCase:
    return SyntheticCase.model_validate(
        {
            "scenario_title": f"Test {primary_site}",
            "primary_site": primary_site,
            "case_summary": summary,
            "imaging_summary": imaging or None,
            "pathology_summary": pathology or None,
            "relevant_investigations": investigations or [],
            "histology": histology,
        }
    )


def test_unambiguous_shorthand_and_raw_text_preserved() -> None:
    raw = (
        "HPE confirms IDC; CECT thorax + CEMRI pelvis; s/p WLE / TAH-BSO / LAR / APR / MRM / BCS; "
        "LN+, LVI+, PNI+, ENE+, ECE+; B2M 4.2, LDH elevated, PSA 8.5, AFP 120, bHCG 500, KPS 80, ECOG 1."
    )
    res = normalize_clinical_text(raw)
    assert res.raw_text == raw
    low = res.normalized_text.lower()
    for expected in (
        "histopathological examination",
        "contrast-enhanced ct",
        "contrast-enhanced mri",
        "wide local excision",
        "total abdominal hysterectomy",
        "low anterior resection",
        "abdominoperineal resection",
        "modified radical mastectomy",
        "breast-conserving surgery",
        "lymph node",
        "lymphovascular invasion",
        "perineural invasion",
        "extranodal extension",
    ):
        assert expected in low, f"Missing expansion: {expected} in {low}"


def test_context_gated_disambiguation() -> None:
    bm_marrow = normalize_clinical_text("BM aspirate shows 40% plasma cells", site_hint="Multiple Myeloma")
    assert "bone marrow" in bm_marrow.normalized_text.lower()

    bm_brain = normalize_clinical_text("NSCLC with solitary ring-enhancing BM planned for SRS", site_hint="Lung")
    assert "brain metastas" in bm_brain.normalized_text.lower()

    pr_hormone = normalize_clinical_text("ER/PR positive IDC", site_hint="Breast")
    assert "progesterone receptor" in pr_hormone.normalized_text.lower()
    assert "per rectal" not in pr_hormone.normalized_text.lower()

    pr_rectal = normalize_clinical_text("PR bleed on P/R exam", site_hint="Rectum")
    assert "per rectal" in pr_rectal.normalized_text.lower()
    assert "progesterone receptor" not in pr_rectal.normalized_text.lower()

    rt_tx = normalize_clinical_text("Adjuvant RT to pelvis")
    assert "radiotherapy" in rt_tx.normalized_text.lower()

    lat = normalize_clinical_text("Rt. breast mass and Lt. lung nodule")
    low_lat = lat.normalized_text.lower()
    assert "right" in low_lat and "left" in low_lat

    ct_img = normalize_clinical_text("CT thorax shows 3 cm mass")
    assert "computed tomography" in ct_img.normalized_text.lower()

    ct_chemo = normalize_clinical_text("4 cycles of neoadjuvant CT completed")
    assert "chemotherapy" in ct_chemo.normalized_text.lower()

    scc_hist = normalize_clinical_text("Biopsy shows SCC of lateral tongue", site_hint="Oral Cavity")
    assert "squamous cell carcinoma" in scc_hist.normalized_text.lower()

    scc_cord = normalize_clinical_text("Thoracic spine SCC with paraparesis and cord compression")
    assert "spinal cord compression" in scc_cord.normalized_text.lower()

    cr_resp = normalize_clinical_text("Pathologic CR post neoadjuvant R-CHOP", site_hint="Lymphoma")
    assert "complete response" in cr_resp.normalized_text.lower()

    cr_gi = normalize_clinical_text("CR adenocarcinoma", site_hint="Colon")
    assert "complete response" not in cr_gi.normalized_text.lower()


@pytest.mark.parametrize(
    ("primary_site", "summary", "expected_site_key", "expected_stage_substr"),
    [
        ("Thymic Carcinoma", "5.2 cm anterior mediastinal thymic carcinoma invading pericardium, no nodal or distant metastasis. CECT chest done.", "thymic", "Stage"),
        ("Pleural Mesothelioma", "Right epithelioid pleural mesothelioma involving visceral and parietal pleura, no nodal or distant metastasis. CECT chest done.", "mesothelioma", "Stage"),
        ("Penile Cancer", "3.0 cm penile SCC invading corpus spongiosum, no inguinal lymphadenopathy, M0. Ultrasound inguinal nodes done.", "penile", "Stage"),
        ("Adrenocortical Carcinoma", "6.5 cm adrenocortical carcinoma with cortisol excess, confined to adrenal, no nodal or distant metastasis. CECT chest/abdomen done.", "adrenocortical", "Stage"),
        ("Vagina", "2.5 cm vaginal SCC confined to vaginal wall, no pelvic lymphadenopathy, M0. Pelvic MRI and PET-CT done.", "vagina", "Stage"),
        ("Gestational Trophoblastic Neoplasia", "Post-molar GTN with lung metastases on chest CT, beta-hCG 12000, WHO score 8, pelvic Doppler US done.", "gtn", "Stage"),
        ("Appendix", "2.4 cm appendiceal adenocarcinoma invading subserosa, no nodal or distant metastasis. CECT abdomen done.", "appendix", "Stage"),
        ("Merkel Cell Carcinoma", "2.5 cm cutaneous Merkel cell carcinoma on cheek, SLNB negative, M0. PET-CT done.", "merkel_cell", "Stage"),
        ("Uveal Melanoma", "Choroidal uveal melanoma with basal diameter 11 mm and thickness 4.5 mm, no ciliary body or extraocular extension, M0. B-scan ultrasound and liver MRI done.", "uveal_melanoma", "Stage"),
        ("Wilms Tumor", "4-year-old with unilateral Wilms tumor limited to kidney, completely excised, negative nodes, M0. Abdominal US and chest CT done.", "wilms", "Stage"),
        ("Neuroblastoma", "14-month-old with adrenal neuroblastoma, no IDRF, localized, M0. MIBG and bone marrow biopsy done.", "neuroblastoma", "Stage"),
        ("Medulloblastoma", "7-year-old with posterior fossa medulloblastoma, GTR, negative CSF cytology, M0 on craniospinal MRI.", "medulloblastoma", "Chang M0"),
        ("Rhabdomyosarcoma", "6-year-old with 3.5 cm orbital embryonal rhabdomyosarcoma, N0, M0, complete resection. MRI orbit and chest CT done.", "rhabdomyosarcoma", "Stage 1"),
    ],
)
def test_rare_subsites_and_workup_audit(
    primary_site: str,
    summary: str,
    expected_site_key: str,
    expected_stage_substr: str,
) -> None:
    case = _make_case(primary_site, summary)
    features = extract_features_deterministic(case)
    res = run_site_staging(case, features)
    assert res.status == "mapped"
    assert res.site_key == expected_site_key
    assert res.stage_group is not None
    assert expected_stage_substr in res.stage_group
    audit = audit_mandatory_workup(res.site_key, features, case)
    assert isinstance(audit, list) and len(audit) >= 1
    if expected_site_key == "thymic":
        assert res.prognostic_stage is not None
        assert "Masaoka-Koga" in res.prognostic_stage["system"]
    if expected_site_key == "gtn":
        assert res.clinical_risk_group is not None
        assert "WHO" in res.clinical_risk_group["system"]


@pytest.mark.parametrize(
    "entity",
    [
        "Primary Cardiac Angiosarcoma",
        "Ameloblastoma",
        "Mesothelioma of Tunica Vaginalis",
        "Esthesioneuroblastoma",
    ],
)
def test_truly_unmapped_entities(entity: str) -> None:
    case = _make_case(entity, f"4.0 cm {entity} without distant metastasis.")
    features = extract_features_deterministic(case)
    res = run_site_staging(case, features)
    assert res.status == "unmapped"
    assert res.stage_group is None


@pytest.mark.parametrize(
    ("primary_site", "summary", "expected_stage"),
    [
        (
            "Endometrium",
            "s/p TAH-BSO, HPE shows p53abn serous endometrial carcinoma invading myometrium, N0, M0.",
            "Stage IICm_p53abn",
        ),
        (
            "Pancreas",
            "3.2 cm pancreatic head adenocarcinoma, CECT shows no celiac/SMA encasement, N0, M0.",
            "Stage IB",
        ),
        (
            "Penile Cancer",
            "3.5 cm penile SCC invading corpus cavernosum, 2 positive inguinal LN, M0. Inguinal ultrasound done.",
            "Stage IIIB",
        ),
        (
            "Neuroblastoma",
            "8-month-old infant with adrenal neuroblastoma and liver and skin metastases only, no bone metastases. MIBG and bone marrow biopsy done.",
            "Stage MS",
        ),
    ],
)
def test_round2_regression_edge_cases(primary_site: str, summary: str, expected_stage: str) -> None:
    case = _make_case(primary_site, summary)
    features = extract_features_deterministic(case)
    res = run_site_staging(case, features)
    assert res.status == "mapped"
    assert res.stage_group == expected_stage
