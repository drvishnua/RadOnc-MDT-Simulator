"""Round 4 Chair synthesis generation and deterministic draft reconciliation."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.catalog import PARTICIPATING_AGENT_PROFILES
from app.round_schemas import (
    ChairSummaryCards,
    CitationAuditScorecard,
    FinalMDTReport,
    FinalReportDraft,
    ResolvedRedFlag,
    RtPrescriptionOarRow,
    StructuredDissentItem,
)
from app.schemas import SyntheticCase
from app.services.evidence.citation_gate import verify_citations_against_grid
from app.services.organ_constraints import get_constraints_for_site
from app.services.case_integrity import (
    build_case_prompt_context,
    build_case_report_title,
    redact_flagged_tnm_values,
)
from app.services.chair_report_quality import (
    build_recorded_agreements,
    build_source_opinion_review_coverage,
    polish_summary_card,
)
from app.services.mdt_llm_client import (
    _compact,
    _format_position_counts,
    _generate_structured,
    _position_counts,
    _round_items,
    _unique_modal_position,
    _unique_strings,
)


_ROLE_ID_RE = re.compile(r"\b([A-Z]{2}-[0-9]{2})\b")


def _build_citation_audit_scorecard(
    draft: FinalReportDraft,
    r1_records: list[tuple[dict, dict]],
    r2_records: list[tuple[dict, dict]],
    r3_records: list[tuple[dict, dict]],
) -> CitationAuditScorecard:
    """Deterministically verify all citations across Chair draft and R1-R3 records."""
    chunks: list[str] = [
        str(draft.chair_conclusion or ""),
        str(draft.overall_educational_synthesis or ""),
        str(draft.primary_recommendation or ""),
        str(draft.clinical_rationale or ""),
        str(draft.clinical_rationale_synthesis or ""),
    ]
    for row, rec in (*r1_records, *r2_records, *r3_records):
        aid = str(row.get("agent_id") or "").upper()
        if aid.startswith("PP-"):
            continue
        for field in (
            "spoken_statement",
            "provisional_conclusion",
            "preferred_educational_option",
            "response_to_other_perspectives",
        ):
            val = rec.get(field)
            if isinstance(val, str) and val.strip():
                chunks.append(val)
        for cit in rec.get("citations") or []:
            from app.services.evidence.citation_gate import normalize_source_id
            c_str = normalize_source_id(str(cit or ""))
            if not c_str:
                continue
            low = c_str.lower()
            if (
                "pmid:" in low
                or low.startswith("nct")
                or "doi:" in low
            ):
                chunks.append(c_str)
            else:
                chunks.append(f"[source_id: {c_str}]")

    res = verify_citations_against_grid("\n".join(chunks))
    total = int(res.get("total_detected") or 0)
    verified_list = list(res.get("verified_citations") or [])
    unverified_list = list(res.get("unverified_citations") or [])
    verified_count = len(verified_list)
    unverified_count = len(unverified_list)
    rate = float(res.get("verification_rate") if total > 0 else 1.0)
    verified_ids = _unique_strings([str(item.get("value") or "") for item in verified_list], limit=100)
    flagged_ids = _unique_strings([str(item.get("value") or "") for item in unverified_list], limit=100)

    if total == 0:
        status = "none"
    elif unverified_count == 0:
        status = "verified"
    elif verified_count > 0:
        status = "partial"
    else:
        status = "flagged"

    return CitationAuditScorecard(
        total_citations_detected=total,
        verified_count=verified_count,
        unverified_count=unverified_count,
        verification_rate=rate,
        verified_ids=verified_ids,
        flagged_ids=flagged_ids,
        audit_status=status,
    )


def _backfill_rt_prescription_and_oar_table(
    draft: FinalReportDraft,
    primary_site: str,
    sex_at_birth: str | None = None,
) -> list[RtPrescriptionOarRow]:
    """Ensure site- and sex-appropriate OAR constraints are present without fabricating target doses."""
    sex_low = (sex_at_birth or "").strip().lower()
    site_low = (primary_site or "").strip().lower()
    is_pelvic_site = any(k in site_low for k in ("prostate", "rectum", "rectal", "cervix", "endometri", "bladder", "pelv", "anal", "gyn"))

    rows: list[RtPrescriptionOarRow] = []
    for row in (draft.rt_prescription_and_oar_table or []):
        if row.entry_type == "oar":
            org_low = row.target_or_oar.lower()
            if sex_low == "female" and any(m_org in org_low for m_org in ("penile bulb", "testes", "prostate")):
                continue
            if "penile bulb" in org_low and not is_pelvic_site:
                continue
        rows.append(row)

    has_oar = any(row.entry_type == "oar" for row in rows)
    if not has_oar and site_low:
        constraints = get_constraints_for_site(primary_site, sex_at_birth=sex_at_birth)[:5]
        for c in constraints:
            limit_str = f"{c.operator} {c.limit_value:g} {c.unit}"
            rows.append(
                RtPrescriptionOarRow(
                    target_or_oar=c.organ,
                    entry_type="oar",
                    dose_or_constraint=limit_str,
                    fractionation_or_metric=f"{c.metric} ({c.volume_spec})",
                    technique_or_guideline=c.source_id,
                    clinical_note=c.endpoint,
                )
            )
    return rows[:25]


def _sanitize_unanimity_overclaim(text: str) -> str:
    """Replace overclaiming 'unanimously' phrasing with 'predominantly' instead of wiping text."""
    if not text:
        return ""
    return re.sub(r"\bunanimously\b", "predominantly", text, flags=re.IGNORECASE)


def _backfill_structured_dissent_report(
    draft: FinalReportDraft,
    minority_views: list[str],
    reconciled_flags: list[ResolvedRedFlag],
    excluded_concur_roles: set[str] | None = None,
) -> list[StructuredDissentItem]:
    """Preserve structured dissent items when omitted by the LLM draft; drop empty/ungrounded rows."""
    excluded = excluded_concur_roles or set()
    r3_dissent_roles = [
        r
        for view in minority_views
        for r in _ROLE_ID_RE.findall(str(view or ""))
        if r not in excluded
    ]
    if draft.structured_dissent_report:
        filtered: list[StructuredDissentItem] = []
        for item in draft.structured_dissent_report:
            roles = [r for r in (item.dissenting_roles or []) if r not in excluded]
            if not roles:
                # Try to backfill from core_clinical_disagreement or Round 3 dissenting roles
                inferred = [r for r in _ROLE_ID_RE.findall(str(item.core_clinical_disagreement or "")) if r not in excluded]
                roles = inferred or r3_dissent_roles[:1]
            basis = str(item.evidence_or_safety_basis or "").strip()
            if not roles or not basis:
                continue
            filtered.append(
                item.model_copy(update={"dissenting_roles": roles})
                if roles != list(item.dissenting_roles or [])
                else item
            )
        if filtered:
            return filtered[:20]

    items: list[StructuredDissentItem] = []
    seen_texts: set[str] = set()
    for view in minority_views:
        cleaned = " ".join(str(view or "").split())
        if not cleaned or cleaned.casefold() in seen_texts:
            continue
        seen_texts.add(cleaned.casefold())
        roles = list(dict.fromkeys(_ROLE_ID_RE.findall(cleaned)))[:12]
        items.append(
            StructuredDissentItem(
                dissenting_roles=roles,
                core_clinical_disagreement=cleaned[:600],
                evidence_or_safety_basis="Recorded Round 2–3 minority/dissent perspective.",
                resolution_or_clinical_trigger="Review pending diagnostics/constraints before final sign-off.",
            )
        )
    for rf in reconciled_flags:
        issue = " ".join(str(rf.issue or "").split())
        if not issue or issue.casefold() in seen_texts:
            continue
        seen_texts.add(issue.casefold())
        items.append(
            StructuredDissentItem(
                dissenting_roles=[rf.agent_id],
                core_clinical_disagreement=issue[:600],
                evidence_or_safety_basis="Raised via Round 1–3 safety/evidence red flag.",
                resolution_or_clinical_trigger=str(rf.resolution or "")[:500],
            )
        )
    return items[:20]


def reconcile_chair_report_draft(
    run_id: str,
    case: SyntheticCase,
    round1_views: list[dict],
    round2_views: list[dict],
    round3_views: list[dict],
    draft: FinalReportDraft,
) -> FinalMDTReport:
    """Reconcile the Chair draft against saved records; source records win over model prose."""
    r1 = _round_items(round1_views, "assessment")
    r2 = _round_items(round2_views, "result")
    r3 = _round_items(round3_views, "result")
    counts_by_round = {
        "Round 1": _position_counts(round1_views, "assessment"),
        "Round 2": _position_counts(round2_views, "result"),
        "Round 3": _position_counts(round3_views, "result"),
    }
    final_counts = counts_by_round["Round 3"]

    consensus_status = "insufficient_information"

    distribution = "; ".join(
        f"{name}: {_format_position_counts(counts)}"
        for name, counts in counts_by_round.items()
    )

    case_unknowns = list(case.known_unknowns or [])
    assessment_unknowns = [
        item
        for _, result in r1
        for item in (result.get("unknowns") or [])
    ]
    debate_unknowns = [
        item
        for _, result in r2
        for item in (result.get("remaining_unknowns") or [])
    ]
    adversarial_unknowns = [
        item
        for _, result in r3
        for item in (result.get("remaining_unknowns") or [])
    ]
    uncertainties = _unique_strings(
        case_unknowns + assessment_unknowns + debate_unknowns + adversarial_unknowns,
        limit=20,
    )
    missing_information = _unique_strings(
        case_unknowns + assessment_unknowns + debate_unknowns + adversarial_unknowns,
        limit=20,
    )

    consensus_points: list[str] = []

    modal_position = _unique_modal_position(final_counts)
    minority_views: list[str] = []
    concur_support_roles: set[str] = set()
    for row, result in r3:
        agent = str(row.get("agent_id") or "unknown role")
        position = str(result.get("position") or "").strip().lower()
        stance_status = str(result.get("stance_status") or "").strip().lower()
        is_dissent = stance_status == "dissent" or position == "opposes"
        is_supports_concur = position == "supports" and stance_status == "concur"
        if is_supports_concur:
            concur_support_roles.add(agent)
            continue
        is_non_modal = bool(
            position
            and position != "insufficient_information"
            and (modal_position is None or position != modal_position)
        )
        if is_non_modal or is_dissent:
            role = row.get("agent_name", "Role")
            conclusion = result.get("simplified_conclusion") or result.get("provisional_conclusion") or ""
            minority_views.append(
                f"{agent} — {role} ({position or stance_status}): {_compact(conclusion, 300)}"
            )
    minority_views = minority_views[: len(PARTICIPATING_AGENT_PROFILES)]

    unresolved: list[str] = [
        "No proposition-level consensus is established by the saved free-text agreement "
        "notes; position labels and repeated wording are not counted as votes."
    ]
    if (
        re.search(r"\b(?:two|competing|contrasting)\s+(?:provisional\s+)?opinions\b", case.case_summary, re.IGNORECASE)
        and re.search(r"\bconditional\b", case.case_summary, re.IGNORECASE)
    ):
        unresolved.append(
            "Source-case attributed opinions and conditions (verbatim; not verified facts "
            "or MDT consensus): " + _compact(case.case_summary, 1200)
        )
    recorded_review_findings: list[str] = []
    for round_label, entries in (("Round 2", r2), ("Round 3", r3)):
        for row, result in entries:
            role_id = str(row.get("agent_id") or "unknown-role")
            role_name = str(row.get("agent_name") or "Role")
            for challenge in (result.get("substantive_challenges") or []):
                if isinstance(challenge, str) and challenge.strip():
                    recorded_review_findings.append(
                        f"{round_label} recorded challenge — {role_id} ({role_name}): "
                        f"{_compact(challenge, 260)}"
                    )
    source_coverage, source_review_integrity = build_source_opinion_review_coverage(
        round3_views, case.case_summary
    )
    unresolved.extend(source_review_integrity)
    unresolved.extend(_unique_strings(recorded_review_findings, limit=12))

    source_reference_findings: list[str] = []
    for round_label, entries in (("Round 2", r2), ("Round 3", r3)):
        for row, result in entries:
            flags = result.get("source_reference_integrity_flags") or []
            if flags:
                role_id = str(row.get("agent_id") or "unknown-role")
                source_reference_findings.append(
                    f"{round_label} source-reference audit — {role_id}: "
                    + "; ".join(_unique_strings(flags, limit=3))
                )
    unresolved.extend(_unique_strings(source_reference_findings, limit=12))
    r3_challenge_count = sum(
        1 for _, result in r3
        if any(isinstance(item, str) and item.strip()
               for item in (result.get("substantive_challenges") or []))
    )
    if not r3_challenge_count:
        unresolved.append(
            "No Round-3 role saved a substantive_challenges entry. Risk flags and generic "
            "warnings are not counted as source-linked adversarial challenges."
        )
    if len(final_counts) > 1:
        highest_count = max(final_counts.values())
        tied_positions = sorted(
            position for position, count in final_counts.items() if count == highest_count
        )
        if len(tied_positions) > 1:
            tied_distribution = ", ".join(
                f"{final_counts[position]}/{sum(final_counts.values())} {position}"
                for position in tied_positions
            )
            unresolved.append(
                "Round-3 position labels have no unique modal position because the highest "
                "counts are tied ("
                + tied_distribution
                + "). All non-insufficient recorded position groups are retained; the labels "
                "are not, by themselves, proof of opposing treatment views."
            )
        else:
            unresolved.append(
                "Round-3 position labels were not uniform: "
                + _format_position_counts(final_counts)
                + ". The labels are preserved as recorded and are not, by themselves, proof of opposing treatment views."
            )
    elif len(final_counts) == 1 and any(
        final_counts.get(position)
        for position in ("supports", "opposes", "conditional")
    ):
        unresolved.append(
            "Round-3 position labels were uniform ("
            + _format_position_counts(final_counts)
            + "), but the saved contributions do not establish one shared, proposition-level "
            "educational option. The report therefore does not infer consensus from labels alone."
        )
    if final_counts.get("supports") and final_counts.get("opposes"):
        unresolved.append(
            "Round 3 contains both supporting and opposing positions; the report therefore records no consensus."
        )

    patient_family: list[str] = []
    if case.patient_goals:
        patient_family.extend(
            f"Recorded patient goal/preference: {item}" for item in case.patient_goals
        )
    else:
        patient_family.append(
            "Patient goals and preferences were not supplied; no preference is inferred."
        )
    patient_family.extend(case.social_context or [])
    patient_family = _unique_strings(patient_family, limit=10)

    feasibility: list[str] = list(case.resource_context or [])
    if not feasibility:
        feasibility.append(
            "No structured resource context was supplied; resource feasibility cannot be assessed."
        )
    feasibility.extend(
        item for item in (case.social_context or [])
        if any(term in item.casefold() for term in ("support", "adher", "access", "transport", "caregiver"))
    )
    feasibility = _unique_strings(feasibility, limit=10)

    has_connected_evidence = any(
        bool(result.get("citations"))
        for round_entries in (r1, r2, r3)
        for _, result in round_entries
    )
    governance = [
        "Educational simulation only; this report is not a clinical decision or treatment instruction.",
        "Patient goals, consent, and decision-making preferences must not be inferred from missing data.",
        (
            "Local medical library evidence retrieval is connected; clinical accuracy still requires qualified clinician review."
            if has_connected_evidence
            else "No evidence retrieval was recorded in this run; clinical accuracy requires qualified clinician review."
        ),
    ]
    evidence_limitations = [
        (
            "Retrieved medical-library passages were injected for non-exempt roles; all citations remain subject to qualified clinician verification."
            if has_connected_evidence
            else "No retrieved evidence citations were recorded; model-generated evidence statements remain unverified."
        ),
        "Clinical accuracy and guideline concordance have not been evaluated.",
    ]
    evidence_gaps = [
        item
        for _, result in r1
        for item in (result.get("evidence_gaps") or [])
    ]
    evidence_limitations.extend(_unique_strings(evidence_gaps, limit=4))
    evidence_limitations = _unique_strings(evidence_limitations, limit=8)

    key_unknowns = "; ".join(uncertainties[:4]) or "none specified"

    is_prostate = "prostate" in f"{getattr(case, 'disease_site', '') or ''} {getattr(case, 'case_summary', '') or ''}".lower()

    def _best_modality_summary(prefix: str, keywords: tuple[str, ...]) -> str:
        candidates: list[tuple[int, str]] = []
        for entries in (r3, r1):
            for row, res in entries:
                aid = str(row.get("agent_id", ""))
                if not aid.startswith(prefix):
                    continue
                stmt = str(
                    res.get("simplified_conclusion")
                    or res.get("spoken_statement")
                    or res.get("provisional_conclusion")
                    or res.get("preferred_educational_option")
                    or ""
                ).strip()
                if not stmt:
                    continue
                low = stmt.lower()
                is_concur = bool(
                    re.match(r"^(?:i\s+)?(?:concur|agree)\s+with\s+(?:the\s+)?mdt\s+consensus\b", low)
                    or re.match(r"^(?:unchanged|no\s+change)\s+from\s+round\b", low)
                )
                kw_hits = sum(1 for k in keywords if k in low)
                lead_bonus = 2 if aid.endswith("-01") else 0
                prostate_penalty = (
                    -10
                    if is_prostate and ("dibh" in low or "concurrent chemoradiation (dcrt)" in low)
                    else 0
                )
                score = (0 if is_concur else 10) + kw_hits + lead_bonus + prostate_penalty
                candidates.append((score, stmt))
        if not candidates:
            return ""
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _rationale_modality_sentence(keywords: tuple[str, ...]) -> str:
        blob = " ".join(
            [
                str(draft.clinical_rationale_synthesis or ""),
                *[str(x) for x in (draft.clinical_rationale or [])],
                str(draft.primary_recommendation or ""),
            ]
        )
        for sent in re.split(r"(?<=[.!?])\s+", blob):
            s = sent.strip()
            if s and any(k in s.lower() for k in keywords):
                return _compact(s, 580)
        return ""

    ro_summary = _best_modality_summary("RO-", ("gy", "fx", "brachytherapy", "imrt", "vmat", "rt", "radiation", "irradiation", "dibh", "hr-ctv", "oar"))
    mo_summary = _best_modality_summary("MO-", ("cisplatin", "carboplatin", "chemo", "systemic", "endocrine", "cdk4/6", "tamoxifen", "aromatase", "her2", "oncotype", "immunotherapy", "pembrolizumab"))
    so_summary = _best_modality_summary("SO-", ("surg", "resect", "salvage", "non-surgical", "definitive chemoradiation", "mastectomy", "lumpectomy", "bcs", "slnb", "alnd", "axillary", "margin", "hysterectomy", "biopsy"))
    safe_draft_primary = _sanitize_unanimity_overclaim(draft.primary_recommendation or "")
    safe_draft_conclusion = (
        ""
        if (not safe_draft_primary and re.search(r"\bunanimously\b", draft.chair_conclusion or "", re.IGNORECASE))
        else _sanitize_unanimity_overclaim(draft.chair_conclusion or "")
    )
    safe_rationale_fallback = (
        ""
        if (
            not safe_draft_primary
            and not safe_draft_conclusion
            and re.search(
                r"\bunanimously\b",
                str(draft.clinical_rationale_synthesis or draft.clinical_rationale or ""),
                re.IGNORECASE,
            )
        )
        else _sanitize_unanimity_overclaim(
            str(draft.clinical_rationale_synthesis or draft.clinical_rationale or "")
        )
    )
    chair_conclusion = _compact(
        redact_flagged_tnm_values(
            safe_draft_primary
            or safe_draft_conclusion
            or safe_rationale_fallback
            or (
                f"{ro_summary} {mo_summary} {so_summary}".strip()
                if (safe_draft_primary and any((ro_summary, mo_summary, so_summary)))
                else ""
            ),
            [],
        ),
        2500,
    ) or (
        "No treatment recommendation can be made from the supplied case. No proposition-level "
        "consensus or proposition-specific disagreement can be established because the saved "
        "contributions do not identify a shared proposition. The recorded Round-3 positions remain "
        f"separately traceable ({_format_position_counts(final_counts)}); unresolved information "
        f"includes: {key_unknowns}."
    )

    overall = (
        f"Recorded position distribution — {distribution}. These are role-level labels, not "
        "votes; conditional positions are not recast as support or opposition, and a non-uniform "
        "distribution is not described as unanimous. "
        + (
            "Local medical-library evidence retrieval was active for clinical roles."
            if has_connected_evidence
            else "Clinical accuracy was not evaluated."
        )
    )
    reflection = (
        "This Chair record is reconciled against the saved Round-1, Round-2, and Round-3 "
        "contributions so that counts and minority positions remain traceable. It is a "
        "structural educational synthesis only; it does not validate clinical correctness, "
        "guideline concordance, or evidence quality."
    )

    unresolved = _unique_strings(unresolved, limit=15)

    primary_rec = _compact(
        redact_flagged_tnm_values(safe_draft_primary or safe_draft_conclusion or safe_rationale_fallback or "", []),
        2500,
    ) or chair_conclusion

    # Treatment-sequence reconciliation guardrails
    site_low_seq = (case.primary_site or "").lower()
    sum_low_seq = (case.case_summary or "").lower()
    if any(k in site_low_seq for k in ("oral", "tongue")) and not (case.prior_treatment or []) and "base of tongue" not in site_low_seq:
        is_inoperable_or_refused = bool(
            re.search(r"\b(?:medically\s+inoperable|unresectable|refus(?:es|ed)\s+surgery|declin(?:es|ed)\s+surgery)\b", sum_low_seq)
        )
        has_upfront_surg = bool(
            re.search(
                r"(?<!over\s)(?<!instead\s)(?<!of\s)\b(?:step\s*1|upfront\s+(?:primary\s+)?surg|primary\s+surgical\s+resection|partial\s+glossectomy)\b",
                chair_conclusion,
                re.IGNORECASE,
            )
            and not re.search(r"\b(?:over|instead\s+of)\s+(?:upfront\s+)?(?:primary\s+)?surgical\s+resection\b", chair_conclusion, re.IGNORECASE)
        )
        drifted_to_dcrt = bool(
            re.search(r"\b(?:postoperative|definitive\s+(?:concurrent\s+)?chemoradiation|definitive\s+rt|dcrt\b)\b", chair_conclusion, re.IGNORECASE)
        )
        if not is_inoperable_or_refused and (not has_upfront_surg or drifted_to_dcrt):
            step1_prefix = (
                "Step 1: Upfront primary surgical resection (partial glossectomy + ipsilateral selective neck dissection) "
                "is the Category 1 primary standard for resectable oral cavity SCC, with adjuvant RT (60-66 Gy) or "
                "concurrent cisplatin-RT strictly conditional on final surgical pathology (positive margins or ENE). "
            )
            if drifted_to_dcrt and re.search(
                r"\b(?:definitive\s+(?:concurrent\s+)?chemoradiation(?:\s*\(dcrt\))?|dcrt)\b[^.]{0,60}\bis\s+the\s+preferred\s+primary\s+modality",
                chair_conclusion,
                re.IGNORECASE,
            ):
                chair_conclusion = _compact(step1_prefix, 2500)
                primary_rec = _compact(step1_prefix, 2500)
            elif not has_upfront_surg:
                cleaned_tail = re.sub(
                    r"No treatment recommendation can be made from the supplied case\.\s*"
                    r"(?:No proposition-level consensus or proposition-specific disagreement can be established because the saved contributions do not identify a shared proposition\.\s*)?",
                    "",
                    chair_conclusion,
                    flags=re.IGNORECASE,
                ).strip()
                cleaned_primary_tail = re.sub(
                    r"No treatment recommendation can be made from the supplied case\.\s*"
                    r"(?:No proposition-level consensus or proposition-specific disagreement can be established because the saved contributions do not identify a shared proposition\.\s*)?",
                    "",
                    primary_rec,
                    flags=re.IGNORECASE,
                ).strip()
                chair_conclusion = _compact(step1_prefix + cleaned_tail, 2500)
                primary_rec = _compact(step1_prefix + cleaned_primary_tail, 2500)
    if "prostate" in site_low_seq:
        m_ipss = re.search(r"\bipss\s*(?:score\s*)?(?:is|of|:|=)?\s*(\d{1,2})\b", sum_low_seq)
        if m_ipss and int(m_ipss.group(1)) >= 15 and "ipss" not in chair_conclusion.lower():
            ipss_note = " Given baseline IPSS >= 15, explicitly counsel on higher urinary toxicity with 5-fx SBRT vs moderate hypofractionation, and pair with 4-6 months short-course ADT."
            chair_conclusion = _compact(chair_conclusion + ipss_note, 2500)
            primary_rec = _compact(primary_rec + ipss_note, 2500)
    if "rect" in site_low_seq and ("tnt" in chair_conclusion.lower() or "total neoadjuvant" in chair_conclusion.lower()):
        if re.search(r"(?:tnt|total neoadjuvant therapy)[^.]{0,120}(?:contingent|conditional)\s+(?:upon|on)\s+achieving\s+a\s+complete\s+clinical\s+response", chair_conclusion, re.IGNORECASE):
            chair_conclusion = re.sub(
                r"(?:contingent|conditional)\s+(?:upon|on)\s+achieving\s+a\s+complete\s+clinical\s+response[^.]*",
                "with non-operative Watch-and-Wait conditioned on achieving a complete clinical response (cCR) after completing TNT",
                chair_conclusion,
                flags=re.IGNORECASE,
            )
            primary_rec = chair_conclusion
    rationale_synth = _compact(
        redact_flagged_tnm_values(
            draft.clinical_rationale_synthesis or draft.clinical_rationale or draft.overall_educational_synthesis or "",
            [],
        ),
        4000,
    ) or overall
    rationale_text = _compact(
        redact_flagged_tnm_values(
            draft.clinical_rationale or draft.clinical_rationale_synthesis or overall,
            [],
        ),
        4000,
    ) or overall
    raw_dissent_alt = (
        _unique_strings(draft.dissenting_alternative_views or draft.dissenting_views, limit=20)
        if (draft.dissenting_alternative_views or draft.dissenting_views)
        else list(minority_views)[:20]
    )
    dissent_alt = list(raw_dissent_alt)

    if draft.follow_up_plan_next_steps or draft.follow_up_plan:
        raw_follow_up = _unique_strings(draft.follow_up_plan_next_steps or draft.follow_up_plan, limit=12)
    else:
        raw_follow_up = _unique_strings(
            list(case.known_unknowns or []) + [f"Verify/obtain: {m}" for m in missing_information[:8]],
            limit=10,
        )
    already_provided_tokens = ("ecog 0", "er 90%", "er-positive", "pr 70%", "invasive ductal carcinoma")
    seen_follow_keys: set[str] = set()
    follow_up_steps: list[str] = []
    for step in raw_follow_up:
        if any(tok in step.casefold() for tok in already_provided_tokens):
            continue
        norm_key = re.sub(r"[^a-z0-9]+", " ", step.casefold()).strip()
        if not norm_key or norm_key in seen_follow_keys:
            continue
        seen_follow_keys.add(norm_key)
        follow_up_steps.append(_compact(step, 280))
        if len(follow_up_steps) >= 8:
            break
    if not follow_up_steps:
        follow_up_steps = list(case.known_unknowns or ["Confirm pending biomarker/staging workup before final treatment."])[:8]

    specialty_weight_list = list(draft.specialty_weighting or [])
    if not specialty_weight_list or sum(int(w.get("weight_percent", 0)) for w in specialty_weight_list if isinstance(w, dict)) != 100:
        specialty_weight_list = [
            {"team": "Radiation Oncology", "weight_percent": 28, "driver": "Target volumes, fractionation, and OAR sparing"},
            {"team": "Medical Oncology", "weight_percent": 26, "driver": "Systemic therapy sequencing and biomarker-guided agents"},
            {"team": "Surgical Oncology", "weight_percent": 24, "driver": "Resectability, margin control, and nodal staging"},
            {"team": "Patient Perspective", "weight_percent": 10, "driver": "Functional outcomes, autonomy, and treatment burden"},
            {"team": "Supportive, Palliative & Social Care", "weight_percent": 6, "driver": "Symptom support, caregiver capacity, and access"},
            {"team": "System, Evidence & Governance", "weight_percent": 6, "driver": "Guideline concordance, safety, and resource feasibility"},
        ]

    # Collect all red flags raised in R1-R3, deduplicating identical/near-identical issues,
    # and reconcile against SG-07's resolved_red_flags.
    open_flags_by_key: dict[str, tuple[str, str]] = {}
    for round_entries in (r1, r2, r3):
        for row, result in round_entries:
            if not result.get("red_flag"):
                continue
            aid = str(row.get("agent_id") or "unknown").strip()
            issue = _compact(
                str(result.get("red_flag_reason") or (result.get("risk_flags") or [result.get("provisional_conclusion") or ""])[0] or "Safety or governance red flag raised."),
                500,
            )
            if aid and issue:
                norm_key = re.sub(r"[^a-z0-9]+", " ", issue.casefold()).strip()[:120]
                if norm_key not in open_flags_by_key:
                    open_flags_by_key[norm_key] = (aid, issue)

    reconciled_flags: list[ResolvedRedFlag] = []
    seen_resolved_keys: set[str] = set()
    for item in (draft.resolved_red_flags or []):
        r_key = re.sub(r"[^a-z0-9]+", " ", item.issue.casefold()).strip()[:120]
        if r_key and r_key not in seen_resolved_keys:
            seen_resolved_keys.add(r_key)
            reconciled_flags.append(item)

    resolved_agent_tokens = {
        tok.strip().upper()
        for item in reconciled_flags
        for tok in re.split(r"[,;/&\s]+", item.agent_id)
        if tok.strip()
    }
    resolved_text_blob = " ".join(
        f"{item.issue} {item.resolution}".casefold() for item in reconciled_flags
    )
    for norm_key, (aid, issue_text) in open_flags_by_key.items():
        issue_words = {w for w in norm_key.split() if len(w) >= 5}
        already_covered_by_text = bool(
            issue_words
            and sum(1 for w in issue_words if w in resolved_text_blob) >= max(2, len(issue_words) // 2)
        )
        if aid.upper() not in resolved_agent_tokens and norm_key not in seen_resolved_keys and not already_covered_by_text:
            seen_resolved_keys.add(norm_key)
            reconciled_flags.append(
                ResolvedRedFlag(
                    agent_id=aid,
                    issue=issue_text,
                    resolution=f"Action ({aid}): Verify and resolve '{_compact(issue_text, 140)}' prior to final plan sign-off.",
                )
            )

    red_flag_roles = {rf.agent_id for rf in reconciled_flags if getattr(rf, "agent_id", None)}
    excluded_concur_roles = concur_support_roles - red_flag_roles
    dissent_alt = [
        item for item in raw_dissent_alt
        if not (
            (roles_in_item := set(_ROLE_ID_RE.findall(item)))
            and roles_in_item.issubset(excluded_concur_roles)
        )
    ]

    total_r3 = max(1, sum(final_counts.values()))
    r3_supports = final_counts.get("supports", 0)
    r3_conditional = final_counts.get("conditional", 0)
    r3_concur = sum(1 for _, res in r3 if str(res.get("stance_status") or "").lower() == "concur")
    if r3_supports == total_r3 or r3_concur == total_r3:
        derived_consensus_pct = 100
    elif r3_supports + r3_conditional > 0:
        # Conditional positions reflect partial/qualified agreement rather than 100% unconditional consensus
        weighted = r3_supports + 0.75 * r3_conditional
        derived_consensus_pct = min(95, max(50, int(round(100.0 * weighted / total_r3))))
    else:
        derived_consensus_pct = 0

    def _card_jaccard(a: str, b: str) -> float:
        stop = {"the", "a", "an", "of", "in", "for", "with", "and", "to", "is", "are", "this", "that", "as"}
        ta = {w for w in re.findall(r"[a-z0-9]+", a.casefold()) if w not in stop}
        tb = {w for w in re.findall(r"[a-z0-9]+", b.casefold()) if w not in stop}
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    def _has_modality_kw(text: str, modality_keywords: tuple[str, ...]) -> bool:
        low = text.lower()
        return any(re.search(rf"\b{re.escape(k)}\b", low) for k in modality_keywords)

    def _is_generic_concur_card(text: str, modality_keywords: tuple[str, ...]) -> bool:
        low = text.strip().lower()
        return bool(
            (
                re.match(r"^(?:i\s+)?(?:concur|agree)\s+with\s+(?:the\s+)?mdt\s+consensus\b", low)
                or re.match(r"^(?:unchanged|no\s+change)\s+from\s+round\b", low)
            )
            and not _has_modality_kw(low, modality_keywords)
        )

    ro_kws = ("gy", "fx", "brachytherapy", "imrt", "vmat", "rt", "radiotherapy", "radiation", "irradiation", "dibh", "hr-ctv", "ebrt", "wbi")
    mo_kws = ("cisplatin", "carboplatin", "chemotherapy", "chemo", "endocrine", "systemic", "cdk4/6", "tamoxifen", "aromatase", "her2", "oncotype", "immunotherapy", "pembrolizumab")
    so_kws = ("surg", "surgery", "surgical", "resect", "resection", "salvage", "non-surgical", "mastectomy", "lumpectomy", "bcs", "slnb", "alnd", "axillary", "margin", "hysterectomy", "hysterectomies", "operative", "not indicated")

    ro_fallback = polish_summary_card(ro_summary, 580) or _rationale_modality_sentence(ro_kws)
    mo_fallback = polish_summary_card(mo_summary, 580) or _rationale_modality_sentence(mo_kws)
    so_fallback = polish_summary_card(so_summary, 580) or _rationale_modality_sentence(so_kws)

    if draft.summary_cards is not None:
        rad_card = polish_summary_card(draft.summary_cards.radiation_plan or ro_fallback, 580) or "Review Radiation Oncology consensus recommendations."
        sys_card = polish_summary_card(draft.summary_cards.systemic_therapy or mo_fallback, 580) or "Review Medical Oncology systemic therapy plan."
        surg_card = polish_summary_card(draft.summary_cards.surgical_plan or so_fallback, 580) or "Review Surgical Oncology operative assessment."
        if (
            _is_generic_concur_card(rad_card, ro_kws)
            or not _has_modality_kw(rad_card, ro_kws)
        ) and ro_fallback:
            rad_card = ro_fallback
        if (
            _is_generic_concur_card(sys_card, mo_kws)
            or _card_jaccard(rad_card, sys_card) > 0.55
            or not _has_modality_kw(sys_card, mo_kws)
        ) and mo_fallback:
            sys_card = mo_fallback
        if (
            _is_generic_concur_card(surg_card, so_kws)
            or _card_jaccard(rad_card, surg_card) > 0.55
            or _card_jaccard(sys_card, surg_card) > 0.55
            or any(k in surg_card.lower() for k in ("whole breast irradiation", "wbi", "hypofractionation", "gy/"))
            or not _has_modality_kw(surg_card, so_kws)
        ) and so_fallback:
            surg_card = so_fallback
        cons_pct = draft.summary_cards.consensus_percent if draft.summary_cards.consensus_percent is not None else derived_consensus_pct
        if r3_conditional > r3_supports and cons_pct == 100:
            cons_pct = derived_consensus_pct
        summary_cards = ChairSummaryCards(
            radiation_plan=re.sub(r"<br\s*/?>", "\n", rad_card, flags=re.IGNORECASE),
            systemic_therapy=re.sub(r"<br\s*/?>", "\n", sys_card, flags=re.IGNORECASE),
            surgical_plan=re.sub(r"<br\s*/?>", "\n", surg_card, flags=re.IGNORECASE),
            consensus_percent=cons_pct,
        )
    else:
        summary_cards = ChairSummaryCards(
            radiation_plan=re.sub(r"<br\s*/?>", "\n", ro_fallback or "Review Radiation Oncology consensus recommendations.", flags=re.IGNORECASE),
            systemic_therapy=re.sub(r"<br\s*/?>", "\n", mo_fallback or "Review Medical Oncology systemic therapy plan.", flags=re.IGNORECASE),
            surgical_plan=re.sub(r"<br\s*/?>", "\n", so_fallback or "Review Surgical Oncology operative assessment.", flags=re.IGNORECASE),
            consensus_percent=derived_consensus_pct,
        )

    if draft.primary_recommendation and (draft.clinical_rationale_synthesis or draft.clinical_rationale):
        if r3_supports == total_r3 and total_r3 > 0:
            consensus_status = "consensus"
        elif r3_supports + r3_conditional > 0:
            consensus_status = "qualified_consensus"
        elif sum(final_counts.values()) > 0:
            consensus_status = "no_consensus"
    elif draft.primary_recommendation:
        if r3_conditional > r3_supports or 50 <= summary_cards.consensus_percent < 85:
            consensus_status = "qualified_consensus"
        elif summary_cards.consensus_percent >= 85:
            consensus_status = "consensus"
        elif sum(final_counts.values()) > 0:
            consensus_status = "no_consensus"

    def _clean_user_prose(val: str) -> str:
        no_br = re.sub(r"<br\s*/?>", "\n", val, flags=re.IGNORECASE)
        no_flag_tags = re.sub(r"\s*\[flagged[^\]]*\]", "", no_br, flags=re.IGNORECASE)
        return re.sub(r" {2,}", " ", no_flag_tags).strip()

    chair_conclusion = _clean_user_prose(chair_conclusion)
    primary_rec = _clean_user_prose(primary_rec)
    rationale_text = _clean_user_prose(rationale_text)
    rationale_synth = _clean_user_prose(rationale_synth)
    overall = _clean_user_prose(overall)
    dissent_alt = [_clean_user_prose(v) for v in dissent_alt]
    follow_up_steps = [_clean_user_prose(v) for v in follow_up_steps]
    summary_cards = summary_cards.model_copy(
        update={
            "radiation_plan": _clean_user_prose(summary_cards.radiation_plan),
            "systemic_therapy": _clean_user_prose(summary_cards.systemic_therapy),
            "surgical_plan": _clean_user_prose(summary_cards.surgical_plan),
        }
    )

    rt_table = _backfill_rt_prescription_and_oar_table(
        draft, case.primary_site, sex_at_birth=getattr(case, "sex_at_birth", None)
    )
    structured_dissent = _backfill_structured_dissent_report(
        draft,
        minority_views,
        reconciled_flags[:40],
        excluded_concur_roles=excluded_concur_roles,
    )
    citation_scorecard = _build_citation_audit_scorecard(draft, r1, r2, r3)

    return FinalMDTReport(
        run_id=run_id,
        report_title=build_case_report_title(case),
        consensus_status=consensus_status,
        chair_conclusion=chair_conclusion,
        overall_educational_synthesis=overall,
        consensus_points=consensus_points,
        recorded_agreements=build_recorded_agreements(round2_views, round3_views, case=case),
        source_opinion_review_coverage=source_coverage,
        unresolved_disagreements=unresolved,
        minority_and_dissenting_views=minority_views,
        major_uncertainties=uncertainties,
        missing_information_before_real_world_review=missing_information,
        patient_and_family_considerations=patient_family,
        feasibility_and_resource_considerations=feasibility,
        governance_and_safeguarding_considerations=governance,
        evidence_limitations=evidence_limitations,
        chair_reflection=reflection,
        primary_recommendation=primary_rec,
        clinical_rationale=rationale_text,
        clinical_rationale_synthesis=rationale_synth,
        specialty_weighting=specialty_weight_list,
        dissenting_views=dissent_alt,
        dissenting_alternative_views=dissent_alt,
        resolved_red_flags=reconciled_flags[:40],
        follow_up_plan=follow_up_steps,
        follow_up_plan_next_steps=follow_up_steps,
        summary_cards=summary_cards,
        rt_prescription_and_oar_table=rt_table,
        structured_dissent_report=structured_dissent,
        citation_audit_scorecard=citation_scorecard,
        evidence_retrieval_connected=has_connected_evidence,
        case_data_integrity_flags=(
            _unique_strings(
                [flag for _, result in (r1 + r2 + r3) for flag in (result.get("case_data_integrity_flags") or [])],
                limit=20,
            )
            or ["No unsupported stage, demographic, or absence claim was detected by the deterministic case-data audit."]
        ),
    )


async def generate_chair_report(
    run_id: str,
    case: SyntheticCase,
    round1_views: list[dict],
    round2_views: list[dict],
    round3_views: list[dict],
    max_tokens: int = 1600,
    generate_structured_fn: Callable[[str, type[Any], int], Awaitable[Any]] | None = None,
) -> FinalMDTReport:
    chair_integrity_flags: list[str] = []
    for rows, field in (
        (round1_views, "assessment"),
        (round2_views, "result"),
        (round3_views, "result"),
    ):
        for _, result in _round_items(rows, field):
            values = result.get("case_data_integrity_flags") or []
            if isinstance(values, str):
                values = [values]
            chair_integrity_flags.extend(
                item for item in values if isinstance(item, str) and item.strip()
            )

    def chair_prompt_text(value: str, limit: int) -> str:
        return _compact(redact_flagged_tnm_values(value, chair_integrity_flags), limit)

    def digest(items: list[dict], round_key: str) -> dict:
        """Send position counts and explicit non-modal views, not truncated unanimity cues."""
        field = "assessment" if round_key == "round1" else "result"
        entries = _round_items(items, field)
        counts = Counter(
            result.get("position")
            for _, result in entries
            if result.get("position")
        )
        modal = _unique_modal_position(counts)
        grouped_views: dict[str, list[dict]] = {}
        for row, result in entries:
            position = result.get("position")
            if not position:
                continue
            entry = {
                "agent": row.get("agent_id"),
                "position": position,
                "conclusion": chair_prompt_text(result.get("provisional_conclusion", ""), 160),
            }
            if round_key in {"round2", "round3"}:
                entry["debate_or_review_narrative"] = chair_prompt_text(
                    result.get("response_to_other_perspectives", ""), 600
                )
                entry["agreements"] = [
                    chair_prompt_text(value, 100)
                    for value in (result.get("agreements") or [])[:1]
                ]
                entry["challenges"] = [
                    chair_prompt_text(value, 100)
                    for value in (result.get("substantive_challenges") or [])[:1]
                ]
            if round_key == "round2":
                entry["attributed_source_opinion_responses"] = [
                    {
                        "source_id": item.get("source_id", ""),
                        "source_excerpt": chair_prompt_text(item.get("source_excerpt", ""), 400),
                        "analysis": chair_prompt_text(item.get("analysis", ""), 700),
                        "comparison": chair_prompt_text(item.get("comparison", ""), 400),
                    }
                    for item in (result.get("source_opinion_responses") or [])[:4]
                    if isinstance(item, dict)
                ]
            if round_key == "round3":
                entry["risks"] = [
                    chair_prompt_text(value, 90)
                    for value in (result.get("risk_flags") or [])[:2]
                ]
                entry["unknowns"] = [
                    chair_prompt_text(value, 90)
                    for value in (result.get("remaining_unknowns") or [])[:2]
                ]
            grouped_views.setdefault(position, []).append(entry)

        if modal is None:
            non_modal = []
            for position in sorted(grouped_views, key=lambda value: (-counts[value], value)):
                non_modal.extend(grouped_views[position][:2])
            representative = []
        else:
            non_modal = []
            for position in sorted(
                (value for value in grouped_views if value != modal),
                key=lambda value: (-counts[value], value),
            ):
                non_modal.extend(grouped_views[position][:2])
            representative = grouped_views.get(modal, [])[:3]

        return {
            "role_count": len(entries),
            "position_counts": dict(counts),
            "non_modal_views": non_modal[:8],
            "representative_views": representative,
        }

    from app.agents.catalog import COORDINATOR_PROFILE, format_institute_resources_context

    def all_statements_digest(items: list[dict], round_key: str) -> list[dict]:
        field = "assessment" if round_key == "round1" else "result"
        entries = _round_items(items, field)
        out: list[dict] = []
        for row, result in entries:
            item: dict[str, Any] = {
                "agent": row.get("agent_id"),
                "role": row.get("agent_name"),
                "position": result.get("position"),
                "stance_status": result.get("stance_status") or ("initial" if round_key == "round1" else "refined"),
                "simplified_conclusion": chair_prompt_text(
                    result.get("simplified_conclusion") or result.get("provisional_conclusion", ""), 220
                ),
                "citations": list(result.get("citations") or [])[:5],
                "red_flag": bool(result.get("red_flag", False)),
                "red_flag_reason": result.get("red_flag_reason"),
            }
            if round_key == "round3":
                item["spoken_statement"] = chair_prompt_text(
                    result.get("spoken_statement") or result.get("response_to_other_perspectives", ""), 420
                )
            out.append(item)
        return out

    open_red_flags: list[dict[str, str]] = []
    for round_label, rows, field in (
        ("Round 1", round1_views, "assessment"),
        ("Round 2", round2_views, "result"),
        ("Round 3", round3_views, "result"),
    ):
        for row, result in _round_items(rows, field):
            if result.get("red_flag"):
                open_red_flags.append({
                    "round": round_label,
                    "agent_id": str(row.get("agent_id") or "unknown"),
                    "role": str(row.get("agent_name") or ""),
                    "issue": chair_prompt_text(
                        str(result.get("red_flag_reason") or (result.get("risk_flags") or [result.get("provisional_conclusion") or ""])[0] or ""),
                        260,
                    ),
                })

    resource_block = format_institute_resources_context(
        list(case.resource_context or []),
        list(getattr(case, "unavailable_resources", None) or []),
    )

    from app.services.ollama import build_compact_case_fact_sheet
    locked_facts_block = build_compact_case_fact_sheet(case)

    prompt = (
        f"ROUND 4 — {COORDINATOR_PROFILE['name']} (SG-07)\n"
        f"{COORDINATOR_PROFILE['prompt']}\n\n"
        f"{locked_facts_block}\n\n"
        "EDUCATIONAL SAFETY BOUNDARIES: This is an educational record, not a clinical treatment decision. "
        "Do not invent consensus, do not invent pseudo-IDs or citations (cite ONLY exact `[source_id: <ID>]` strings from the saved Evidence Bundle without ellipsis truncation), and do not silently resolve contradictory facts. "
        "Preserve the source-case's explicitly attributed opinions and every condition attached to them. Reconcile the saved R2/R3 substantive_challenges with originating role IDs and round. "
        "Treat position labels as descriptions, not votes; distinguish conditional views from support/opposition; software will retain saved Round-2 and Round-3 agreement statements separately; do not add extra JSON fields. "
        "ANTI-GROUPTHINK & RED-FLAG RESOLUTION: Explicitly resolve or acknowledge EVERY open red_flag in `resolved_red_flags` (`[{agent_id, issue, resolution}]`) before locking the synthesis. "
        "TREATMENT-SEQUENCE GUARDRAILS: (1) For treatment-naive resectable oral cavity SCC, state upfront primary surgical resection + neck dissection as Step 1, with adjuvant RT/CRT strictly conditional on final surgical pathology; "
        "(2) For localized unfavorable intermediate-risk prostate with IPSS >= 15, explicitly address urinary toxicity risk for 5-fx SBRT vs moderate hypofractionation and specify 4-6 months short-course ADT; "
        "(3) For rectal TNT, condition Watch-and-Wait on cCR after completing TNT (never condition TNT on cCR to chemo). "
        "Populate `consensus_status` ('consensus' | 'qualified_consensus' | 'no_consensus') aligned with the actual Round 3 distribution (never hardcode 100% if positions are conditional), "
        "`primary_recommendation`, `clinical_rationale`, `specialty_weighting` ([{team, weight_percent, driver}] summing to 100 across all 6 teams), "
        "`dissenting_views`, `resolved_red_flags` (deduplicated, concise, issue-specific resolutions—never echo placeholder text), `follow_up_plan` (only truly pending tests/clearances, never already-provided facts), "
        "`rt_prescription_and_oar_table` (1-2 primary/nodal target rows with entry_type='target' and dose/fx plus key site-specific OAR constraint rows with entry_type='oar' citing QUANTEC/HyTEC/PENTEC), "
        "`structured_dissent_report` (genuine minority clinical/safety/resource dissents with exact dissenting_roles IDs, core_clinical_disagreement, evidence_or_safety_basis, and resolution_or_clinical_trigger), "
        "`summary_cards` (3 DISTINCT 1-2 sentence summaries: `radiation_plan` strictly RO, `systemic_therapy` strictly MO, `surgical_plan` strictly SO, plus `consensus_percent`), plus `chair_conclusion`, `overall_educational_synthesis`, and `chair_reflection`.\n\n"
        + f"{resource_block}\n\n"
        + "SUPPLIED CASE:\n"
        + json.dumps(build_case_prompt_context(case), ensure_ascii=False, separators=(",", ":"))
        + "\nOPEN UNRESOLVED RED FLAGS TO ADDRESS:\n"
        + json.dumps(open_red_flags, ensure_ascii=False, separators=(",", ":"))
        + "\nALL AGENT STATEMENTS — ROUND 1 DIGEST:\n"
        + json.dumps(all_statements_digest(round1_views, "round1"), ensure_ascii=False, separators=(",", ":"))
        + "\nALL AGENT STATEMENTS — ROUND 2 DIGEST:\n"
        + json.dumps(all_statements_digest(round2_views, "round2"), ensure_ascii=False, separators=(",", ":"))
        + "\nALL AGENT STATEMENTS — ROUND 3 FULL STANCES:\n"
        + json.dumps(all_statements_digest(round3_views, "round3"), ensure_ascii=False, separators=(",", ":"))
        + "\nROUND 1 ASSESSMENTS:\n"
        + json.dumps(digest(round1_views, "round1"), ensure_ascii=False, separators=(",", ":"))
        + "\nROUND 2 DEBATE POSITIONS:\n"
        + json.dumps(digest(round2_views, "round2"), ensure_ascii=False, separators=(",", ":"))
        + "\nROUND 3 ADVERSARIAL REVIEW:\n"
        + json.dumps(digest(round3_views, "round3"), ensure_ascii=False, separators=(",", ":"))
        + "\nReturn a balanced synthesis. Adhere strictly to the schema."
    )
    llm_call = generate_structured_fn or _generate_structured
    draft = await llm_call(prompt, FinalReportDraft, max_tokens)
    return reconcile_chair_report_draft(
        run_id, case, round1_views, round2_views, round3_views, draft
    )
