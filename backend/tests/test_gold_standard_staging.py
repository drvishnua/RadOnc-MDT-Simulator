"""Comprehensive regression tests for the Gold-Standard Hybrid Pan-Oncology STG-00 Staging Engine."""
from __future__ import annotations

import pytest

from app.schemas import StagingUserResolution, SyntheticCase
from app.services.pre_mdt_staging_agent import run_pre_mdt_staging_agent
from app.services.staging import (
    StagingFeaturePayload,
    derive_or_verify_staging,
    extract_features_hybrid,
)


def _case(**kwargs) -> SyntheticCase:
    base = {
        "scenario_title": "Gold Standard Staging Test",
        "case_summary": "Synthetic oncology case for pan-oncology staging verification.",
    }
    base.update(kwargs)
    return SyntheticCase.model_validate(base)


def test_breast_anatomic_and_prognostic_staging() -> None:
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="3.2 cm breast mass with 1 positive axillary lymph node, no distant metastases (M0).",
    )
    res = derive_or_verify_staging(case)
    assert res["anatomic_stage"]["stage_group"] == "Stage IIB"
    assert res["prognostic_stage"]["stage_group"] == "Stage IB"


def test_thoracic_nsclc_and_sclc() -> None:
    nsclc = _case(
        primary_site="Lung (Right Upper Lobe)",
        histology="Lung adenocarcinoma (NSCLC)",
        case_summary="5.6 cm primary tumor invading parietal pleura with ipsilateral stations 4R and 7 mediastinal lymphadenopathy, no contralateral nodes, no distant metastases (M0).",
    )
    r_nsclc = derive_or_verify_staging(nsclc)
    assert r_nsclc["derived_t_stage"] == "T3"
    assert r_nsclc["derived_n_stage"] == "N2"
    assert r_nsclc["derived_stage_group"] == "Stage IIIB"

    sclc = _case(
        primary_site="Lung",
        histology="Small cell lung cancer (SCLC)",
        case_summary="3.5 cm right hilar mass with ipsilateral mediastinal nodes, brain MRI and PET-CT negative for distant metastases (M0).",
    )
    r_sclc = derive_or_verify_staging(sclc)
    assert r_sclc["clinical_risk_group"]["risk_group"] == "Limited-Stage SCLC (LS-SCLC)"


def test_head_and_neck_hpv_and_oral_cavity_doi() -> None:
    hpv_pos = _case(
        primary_site="Oropharynx (Tonsil)",
        histology="Squamous cell carcinoma, p16-positive",
        case_summary="2.8 cm tonsil primary with 2 ipsilateral level II nodes (3.2 cm), no contralateral nodes, M0.",
    )
    r_pos = derive_or_verify_staging(hpv_pos)
    assert r_pos["derived_t_stage"] == "T2"
    assert r_pos["derived_n_stage"] == "N1"
    assert r_pos["derived_stage_group"] == "Stage I"

    hpv_neg = _case(
        primary_site="Oropharynx (Tonsil)",
        histology="Squamous cell carcinoma, p16-negative",
        case_summary="2.8 cm tonsil primary with 2 ipsilateral level II nodes (3.2 cm), no contralateral nodes, M0.",
    )
    r_neg = derive_or_verify_staging(hpv_neg)
    assert r_neg["derived_n_stage"] == "N2b"
    assert r_neg["derived_stage_group"] == "Stage IVA"

    oral_doi = _case(
        primary_site="Oral Cavity (Oral Tongue)",
        histology="Squamous cell carcinoma",
        case_summary="1.8 cm oral tongue lesion with depth of invasion 12 mm, no cervical lymphadenopathy, M0.",
    )
    r_oral = derive_or_verify_staging(oral_doi)
    assert r_oral["derived_t_stage"] == "T3"


def test_gi_rectum_mrf_emvi_and_hcc_bclc() -> None:
    rectum = _case(
        primary_site="Rectum",
        histology="Rectal adenocarcinoma, pMMR/MSS",
        case_summary="Mesorectal invasion with 2 suspicious mesorectal lymph nodes, no lateral pelvic sidewall nodes, M0. Pelvic MRI shows MRF threatened and EMVI positive.",
    )
    r_rec = derive_or_verify_staging(rectum)
    assert r_rec["derived_t_stage"] == "T3"
    assert r_rec["derived_n_stage"] == "N1b"
    assert r_rec["derived_stage_group"] == "Stage IIIB"
    assert any("MRF threatened" in note for note in r_rec["correlation_notes"])
    assert any("EMVI positive" in note for note in r_rec["correlation_notes"])

    hcc = _case(
        primary_site="Liver (HCC)",
        histology="Hepatocellular carcinoma",
        case_summary="2.5 cm solitary HCC, Child-Pugh A, ECOG 0, no nodal or distant metastases (M0).",
    )
    r_hcc = derive_or_verify_staging(hcc)
    assert "BCLC Stage A" in r_hcc["clinical_risk_group"]["risk_group"]


def test_gu_prostate_ajcc_and_nccn_risk() -> None:
    prostate = _case(
        primary_site="Prostate",
        histology="Prostate acinar adenocarcinoma, Gleason 4+4=8",
        case_summary="Multiparametric pelvic MRI shows unilateral extracapsular extension without seminal vesicle invasion (cT3a), PSA 24.5, PSMA PET-CT negative for pelvic lymphadenopathy or distant metastases (M0).",
    )
    r_pros = derive_or_verify_staging(prostate)
    assert r_pros["derived_t_stage"] == "T3a"
    assert r_pros["derived_n_stage"] == "N0"
    assert r_pros["derived_stage_group"] == "Stage IIIB"
    assert "High Risk" in r_pros["clinical_risk_group"]["risk_group"]


def test_gyn_cervix_figo2018_and_endometrium_figo2023_molecular() -> None:
    endo_pole = _case(
        primary_site="Endometrium",
        histology="Endometrioid adenocarcinoma, POLEmut",
        case_summary="Superficial myometrial invasion, no lymphadenopathy (N0), M0.",
    )
    r_pole = derive_or_verify_staging(endo_pole)
    assert r_pole["derived_stage_group"] == "Stage IAm_POLEmut"

    endo_p53 = _case(
        primary_site="Endometrium",
        histology="Endometrial carcinoma, p53abn",
        case_summary="Myometrial invasion present, no lymphadenopathy (N0), M0.",
    )
    r_p53 = derive_or_verify_staging(endo_p53)
    assert r_p53["derived_stage_group"] == "Stage IICm_p53abn"


def test_cns_heme_thyroid_and_unmapped() -> None:
    gbm = _case(
        primary_site="Brain (CNS)",
        histology="Glioblastoma, IDH-wildtype",
        case_summary="Right frontal glioblastoma, IDH-wildtype, MGMT methylated.",
    )
    assert derive_or_verify_staging(gbm)["derived_stage_group"] == "WHO Grade 4"

    oligo = _case(
        primary_site="Brain (CNS)",
        histology="Oligodendroglioma, IDH-mutant, 1p/19q-codeleted, Grade 2",
        case_summary="Left frontal IDH-mutant, 1p/19q-codeleted WHO Grade 2 oligodendroglioma, MGMT methylated.",
    )
    assert derive_or_verify_staging(oligo)["derived_stage_group"] == "WHO Grade 2"

    lymph = _case(
        primary_site="Lymphoma (Mediastinal)",
        histology="Classic Hodgkin Lymphoma",
        case_summary="Stage II with B-symptoms and bulky mediastinal mass.",
    )
    r_lym = derive_or_verify_staging(lymph)
    assert r_lym["derived_stage_group"] == "Stage IIB"
    assert "Unfavorable" in r_lym["clinical_risk_group"]["risk_group"]

    mm = _case(
        primary_site="Multiple Myeloma",
        histology="Plasma cell myeloma",
        case_summary="Beta-2 microglobulin >= 5.5 (high), elevated LDH, del(17p) high-risk FISH.",
    )
    assert derive_or_verify_staging(mm)["derived_stage_group"] == "R-ISS Stage III"

    thy_young = _case(
        primary_site="Thyroid",
        age_years=42,
        histology="Papillary thyroid carcinoma",
        case_summary="3.0 cm thyroid nodule with ipsilateral cervical lymphadenopathy, M0.",
    )
    assert derive_or_verify_staging(thy_young)["derived_stage_group"] == "Stage I"

    thy_older = _case(
        primary_site="Thyroid",
        age_years=62,
        histology="Papillary thyroid carcinoma",
        case_summary="3.0 cm thyroid nodule with ipsilateral cervical lymphadenopathy, M0.",
    )
    assert derive_or_verify_staging(thy_older)["derived_stage_group"] == "Stage II"

    unmapped = _case(
        primary_site="Primary Peritoneal Mesothelioma of Tunica Vaginalis",
        case_summary="Rare paratesticular mass.",
    )
    r_unm = derive_or_verify_staging(unmapped)
    assert r_unm["status"] == "unmapped"
    assert r_unm["derived_stage_group"] is None


def test_prefix_validation_and_mandatory_workup_audit() -> None:
    naive_with_pt = _case(
        primary_site="Oral Cavity (Tongue)",
        histology="Squamous cell carcinoma",
        clinical_t_stage="pT2",
        clinical_n_stage="cN0",
        clinical_m_stage="cM0",
        case_summary="Treatment-naive biopsy only, 2.5 cm tongue lesion, no cervical lymphadenopathy, M0.",
        prior_treatment=["Core needle biopsy only"],
    )
    res = derive_or_verify_staging(naive_with_pt)
    assert res["prefix_validation"]["status"] == "mismatch"
    assert any(w["item"] == "Depth of Invasion (DOI, mm)" and w["status"] == "missing_mandatory" for w in res["mandatory_workup_audit"])


def test_hybrid_llm_extractor_negation_crosscheck_and_fallback() -> None:
    case = _case(
        primary_site="Lung",
        histology="NSCLC",
        case_summary="4.5 cm lung mass with no distant metastases (M0).",
    )

    def _mock_hallucinating_llm(**kwargs) -> str:
        payload = StagingFeaturePayload(
            primary_site="Lung",
            tumor_size_cm=4.5,
            nodal_positive=False,
            distant_metastasis=True,
        )
        return payload.model_dump_json()

    verified, method = extract_features_hybrid(case, ollama_client=_mock_hallucinating_llm, enable_llm=True)
    assert method == "hybrid_llm_verified"
    assert verified.distant_metastasis is False

    def _mock_failing_llm(**kwargs) -> str:
        raise TimeoutError("Ollama timed out")

    fallback, fb_method = extract_features_hybrid(case, ollama_client=_mock_failing_llm, enable_llm=True)
    assert fb_method == "deterministic_fallback"
    assert fallback.distant_metastasis is False


def test_user_override_resolution_persisted_in_stg00() -> None:
    case = _case(
        primary_site="Lung",
        histology="NSCLC",
        clinical_t_stage="cT2a",
        clinical_n_stage="cN0",
        clinical_m_stage="cM0",
        stage_group="Stage IB",
        case_summary="5.6 cm right upper lobe lung mass invading parietal pleura, no regional lymphadenopathy, M0.",
        staging_resolution=StagingUserResolution(
            action="kept_provided_override",
            override_reason="Outside CT measured 3.8 cm without pleural invasion",
            resolved_at="2026-11-30T18:50:00Z",
        ),
    )
    stg = run_pre_mdt_staging_agent(case)
    assert stg.mode == "verified_concordant"
    assert stg.user_resolution["action"] == "kept_provided_override"
    assert "Outside CT measured 3.8 cm" in (stg.user_resolution["override_reason"] or "")


def test_benchmark_7_root_cause_regressions() -> None:
    """Regression tests for all 7 root causes surfaced by the benchmark."""
    br = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="1.5 cm breast mass, ipsilateral supraclavicular lymphadenopathy, no distant metastases (M0).",
    )
    assert derive_or_verify_staging(br)["derived_n_stage"] == "N3"
    assert derive_or_verify_staging(br)["derived_stage_group"] == "Stage IIIC"

    cx_ib2 = _case(
        primary_site="Uterine Cervix",
        case_summary="3.2 cm cervical tumor, no parametrial invasion, no lymphadenopathy, M0.",
    )
    assert derive_or_verify_staging(cx_ib2)["derived_stage_group"] == "Stage IB2"
    cx_iiic2 = _case(
        primary_site="Uterine Cervix",
        case_summary="5.0 cm cervical tumor with pelvic sidewall involvement and para-aortic lymphadenopathy, M0.",
    )
    assert derive_or_verify_staging(cx_iiic2)["derived_stage_group"] == "Stage IIIC2"

    eso = _case(
        primary_site="Esophagus",
        case_summary="Esophageal adenocarcinoma invading muscularis propria with 1 regional node, M0.",
    )
    assert derive_or_verify_staging(eso)["derived_stage_group"] == "Stage IIIA"
    panc = _case(
        primary_site="Pancreas",
        case_summary="2.8 cm pancreatic head adenocarcinoma with 1 regional node, M0.",
    )
    assert derive_or_verify_staging(panc)["derived_stage_group"] == "Stage IIB"
    rec_t4b = _case(
        primary_site="Rectum",
        case_summary="Rectal adenocarcinoma with adjacent organ invasion, 2 suspicious mesorectal lymph nodes, no lateral pelvic sidewall nodes, M0.",
    )
    assert derive_or_verify_staging(rec_t4b)["derived_t_stage"] == "T4b"
    assert derive_or_verify_staging(rec_t4b)["derived_stage_group"] == "Stage IIIB"

    cup = _case(
        primary_site="Head and Neck Unknown Primary",
        histology="Squamous cell carcinoma",
        case_summary="Occult primary (CUP) with 1 ipsilateral level II node (2.5 cm), p16-positive, M0.",
    )
    assert derive_or_verify_staging(cup)["derived_stage_group"] == "Stage I"

    nsclc = _case(
        primary_site="Lung (NSCLC)",
        histology="Lung adenocarcinoma",
        case_summary="4.5 cm right upper lobe lung adenocarcinoma with ipsilateral mediastinal station 4R lymphadenopathy, no distant metastases (M0).",
    )
    r_nsclc = derive_or_verify_staging(nsclc)
    assert r_nsclc["site_key"] == "lung_nsclc"
    missing_items = {w["item"] for w in r_nsclc["mandatory_workup_audit"] if w["status"] == "missing_mandatory"}
    assert {"FDG PET-CT", "Brain MRI"}.issubset(missing_items)

    card = _case(
        primary_site="Primary Cardiac Angiosarcoma",
        case_summary="3.0 cm Primary Cardiac Angiosarcoma mass with no distant metastases.",
    )
    assert derive_or_verify_staging(card)["status"] == "unmapped"
    assert derive_or_verify_staging(card)["derived_stage_group"] is None


def test_prostate_stage_i_and_nccn_gates() -> None:
    low = _case(primary_site="Prostate", histology="Prostate adenocarcinoma, Gleason 3+3=6", case_summary="PSA 6.5, Grade Group 1, MRI shows organ-confined cT2a nodule, PSMA PET-CT negative for pelvic lymphadenopathy, no distant metastases (M0).")
    r_low = derive_or_verify_staging(low)
    assert r_low["derived_stage_group"] == "Stage I"
    assert r_low["clinical_risk_group"]["risk_group"] == "NCCN Low Risk"
    reg = _case(primary_site="Prostate", histology="Prostate adenocarcinoma, Gleason 3+3=6", case_summary="PSA 6.5, cT2a nodule, 2 FDG-avid pelvic lymph nodes, M0.")
    r_reg = derive_or_verify_staging(reg)
    assert r_reg["derived_stage_group"] == "Stage IVA"
    assert r_reg["clinical_risk_group"]["risk_group"] == "NCCN Regional (N1)"
    met = _case(primary_site="Prostate", histology="Prostate adenocarcinoma, Gleason 3+3=6", case_summary="PSA 6.5, cT2a nodule, no pelvic lymphadenopathy, bone metastases (M1).")
    r_met = derive_or_verify_staging(met)
    assert r_met["derived_stage_group"] == "Stage IVB"
    assert r_met["clinical_risk_group"]["risk_group"] == "NCCN Metastatic (M1)"


def test_nsclc_t4_n2_iiib_and_n3_iiic() -> None:
    t4n2 = _case(primary_site="Lung (NSCLC)", histology="Lung adenocarcinoma", case_summary="7.8 cm lung mass with mediastinal invasion, ipsilateral mediastinal station 4R lymphadenopathy, PET-CT and brain MRI show no distant metastases (M0).")
    assert derive_or_verify_staging(t4n2)["derived_stage_group"] == "Stage IIIB"
    t4n3 = _case(primary_site="Lung (NSCLC)", histology="Lung adenocarcinoma", case_summary="7.8 cm lung mass with mediastinal invasion, contralateral mediastinal lymphadenopathy, PET-CT and brain MRI show no distant metastases (M0).")
    assert derive_or_verify_staging(t4n3)["derived_stage_group"] == "Stage IIIC"


def test_oropharynx_base_of_tongue_no_doi_flag() -> None:
    bot = _case(primary_site="Oropharynx (Base of Tongue)", histology="Squamous cell carcinoma, p16-positive", case_summary="2.8 cm base of tongue primary, p16-positive, 1 ipsilateral level II node, M0.")
    missing = {w["item"] for w in derive_or_verify_staging(bot)["mandatory_workup_audit"] if w["status"] == "missing_mandatory"}
    assert "Depth of Invasion (DOI, mm)" not in missing


def test_breast_clinical_prognostic_downstaging() -> None:
    for sz in ("1.5 cm", "3.2 cm"):
        c = _case(primary_site="Breast", histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 1", case_summary=f"{sz} breast mass, 5 matted ipsilateral axillary lymph nodes, M0. ER+, PR+, HER2-, Grade 1.")
        assert derive_or_verify_staging(c)["prognostic_stage"]["stage_group"] == "Stage IB"
    t4 = _case(primary_site="Breast", histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 1", case_summary="4.0 cm breast mass with chest wall fixation, no axillary lymphadenopathy, M0. ER+, PR+, HER2-, Grade 1.")
    assert derive_or_verify_staging(t4)["prognostic_stage"]["stage_group"] == "Stage IIIA"


def test_cervix_fdg_avid_no_missing_pet() -> None:
    cx = _case(primary_site="Uterine Cervix", case_summary="4.8 cm cervical tumor with bilateral parametrial involvement, 2 FDG-avid pelvic lymph nodes, pelvic MRI negative for distant metastases (M0).")
    missing = {w["item"] for w in derive_or_verify_staging(cx)["mandatory_workup_audit"] if w["status"] == "missing_mandatory"}
    assert "FDG PET-CT" not in missing


def test_hcc_and_sarcoma_combined_negation() -> None:
    hcc = _case(primary_site="Liver (HCC)", histology="Hepatocellular carcinoma", case_summary="2.4 cm HCC, Child-Pugh A, ECOG 0, no nodal or distant metastases (M0).")
    r_hcc = derive_or_verify_staging(hcc)
    assert r_hcc["derived_n_stage"] == "N0" and r_hcc["derived_m_stage"] == "M0"
    assert r_hcc["prefix_validation"]["status"] == "valid"
    sarc = _case(primary_site="Soft-Tissue Sarcoma", histology="Liposarcoma, Grade 3", case_summary="12.0 cm deep thigh liposarcoma, Grade 3, no nodal or distant metastases (M0).")
    r_sarc = derive_or_verify_staging(sarc)
    assert r_sarc["derived_n_stage"] == "N0" and r_sarc["derived_m_stage"] == "M0"
    assert r_sarc["prefix_validation"]["status"] == "valid"


def test_hybrid_backfill_drops_recovered() -> None:
    case = _case(
        primary_site="Breast",
        histology="Invasive ductal carcinoma, ER+, PR+, HER2-, Grade 2",
        case_summary="3.2 cm breast mass with bilateral lymphadenopathy, B-symptoms, high-risk FISH, PET-CT completed, M0.",
        prior_treatment=["Neoadjuvant chemotherapy"],
    )
    def _mock_sparse_llm(**kwargs) -> str:
        return StagingFeaturePayload(primary_site="Breast", tumor_size_cm=3.2, nodal_positive=True, nodal_laterality="ipsilateral", distant_metastasis=False).model_dump_json()
    verified, method = extract_features_hybrid(case, ollama_client=_mock_sparse_llm, enable_llm=True)
    assert method == "hybrid_llm_verified"
    assert verified.biomarkers.er == "positive"
    assert verified.biomarkers.pr == "positive"
    assert verified.biomarkers.her2 == "negative"
    assert verified.biomarkers.grade == "G2"
    assert verified.biomarkers.b_symptoms == "present"
    assert verified.biomarkers.high_risk_fish == "present"
    assert verified.workup_completed.get("pet_ct") is True
    assert verified.prior_treatment_context == "post_neoadjuvant"
    assert verified.nodal_laterality == "bilateral"


def test_ajcc_8th_polish_regressions() -> None:
    mm = _case(
        primary_site="Multiple Myeloma",
        histology="Plasma cell myeloma",
        case_summary="Intermediate beta-2 microglobulin, normal albumin (>=3.5), normal LDH, standard-risk FISH.",
    )
    r_mm = derive_or_verify_staging(mm)
    assert r_mm["derived_stage_group"] == "R-ISS Stage II"
    assert [w for w in r_mm["mandatory_workup_audit"] if w["status"] == "missing_mandatory"] == []

    anal = _case(primary_site="Anal Canal", histology="Squamous cell carcinoma", case_summary="1.8 cm anal canal SCC, no regional lymphadenopathy, M0.")
    assert derive_or_verify_staging(anal)["derived_stage_group"] == "Stage I"

    assert derive_or_verify_staging(_case(primary_site="Nasopharynx", histology="NPC", case_summary="2.5 cm nasopharyngeal carcinoma, 1 ipsilateral retropharyngeal node measuring 2.0 cm, EBV-positive, M0."))["derived_stage_group"] == "Stage II"
    assert derive_or_verify_staging(_case(primary_site="Nasopharynx", histology="NPC", case_summary="3.0 cm nasopharyngeal carcinoma, bilateral cervical lymphadenopathy measuring 3.5 cm, EBV-positive, M0."))["derived_stage_group"] == "Stage III"
    assert derive_or_verify_staging(_case(primary_site="Nasopharynx", histology="NPC", case_summary="2.8 cm nasopharyngeal carcinoma, 1 ipsilateral level II node measuring 2.5 cm, bone metastases present (M1)."))["derived_stage_group"] == "Stage IVB"

    sarc = _case(primary_site="Soft-Tissue Sarcoma", histology="Liposarcoma, Grade 1", case_summary="3.5 cm deep thigh Grade 1 liposarcoma, no nodal or distant metastases (M0).")
    assert derive_or_verify_staging(sarc)["derived_stage_group"] == "Stage IA"

    assert derive_or_verify_staging(_case(primary_site="Liver (HCC)", histology="HCC", case_summary="1.8 cm HCC, Child-Pugh A, ECOG 0, no nodal or distant metastases (M0)."))["derived_stage_group"] == "Stage IA"
    assert derive_or_verify_staging(_case(primary_site="Liver (HCC)", histology="HCC", case_summary="2.4 cm HCC, Child-Pugh A, ECOG 0, no nodal or distant metastases (M0)."))["derived_stage_group"] == "Stage IB"
