"""Round 4 Chair synthesis generation and deterministic draft reconciliation."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.catalog import PARTICIPATING_AGENT_PROFILES
from app.round_schemas import ChairSummaryCards, FinalMDTReport, FinalReportDraft, ResolvedRedFlag
from app.schemas import SyntheticCase
from app.services.case_integrity import (
    build_case_prompt_context,
    build_case_report_title,
    redact_flagged_tnm_values,
)
from app.services.chair_report_quality import (
    build_recorded_agreements,
    build_source_opinion_review_coverage,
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
    for row, result in r3:
        position = result.get("position")
        if position and position != "insufficient_information" and position != modal_position:
            agent = row.get("agent_id", "unknown role")
            role = row.get("agent_name", "Role")
            conclusion = result.get("provisional_conclusion", "")
            minority_views.append(
                f"{agent} — {role} ({position}): {_compact(conclusion, 300)}"
            )
    if not minority_views:
        for row, result in r1:
            position = result.get("position")
            if (
                position
                and position != "insufficient_information"
                and modal_position is not None
                and position != modal_position
            ):
                minority_views.append(
                    f"{row.get('agent_id', 'unknown role')} — "
                    f"{row.get('agent_name', 'Role')} ({position}, Round 1): "
                    f"{_compact(result.get('provisional_conclusion', ''), 300)}"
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

    governance = [
        "Educational simulation only; this report is not a clinical decision or treatment instruction.",
        "Patient goals, consent, and decision-making preferences must not be inferred from missing data.",
        "No evidence retrieval or citation verification is connected to this run.",
    ]
    evidence_limitations = [
        "Evidence retrieval and citation verification are not connected; model-generated evidence statements are unverified.",
        "Clinical accuracy and guideline concordance have not been evaluated.",
    ]
    evidence_gaps = [
        item
        for _, result in r1
        for item in (result.get("evidence_gaps") or [])
    ]
    evidence_limitations.extend(_unique_strings(evidence_gaps, limit=4))
    evidence_limitations = _unique_strings(evidence_limitations, limit=8)

    key_unknowns = "; ".join(uncertainties[:4]) or "critical clinical information is not supplied"
    chair_conclusion = (
        "No treatment recommendation can be made from the supplied case. No proposition-level "
        "consensus or proposition-specific disagreement can be established because the saved "
        "contributions do not identify a shared proposition. The recorded Round-3 positions remain "
        f"separately traceable ({_format_position_counts(final_counts)}); unresolved information "
        f"includes: {key_unknowns}."
    )

    overall = (
        f"Recorded position distribution — {distribution}. These are role-level labels, not "
        "votes; conditional positions are not recast as support or opposition, and a non-uniform "
        "distribution is not described as unanimous. The source case and role contributions "
        "identify the missing information and social/resource context listed below. Evidence "
        "retrieval is not connected, and clinical accuracy was not evaluated."
    )
    reflection = (
        "This Chair record is reconciled against the saved Round-1, Round-2, and Round-3 "
        "contributions so that counts and minority positions remain traceable. It is a "
        "structural educational synthesis only; it does not validate clinical correctness, "
        "guideline concordance, or evidence quality."
    )

    unresolved = _unique_strings(unresolved, limit=15)

    primary_rec = _compact(
        redact_flagged_tnm_values(draft.primary_recommendation or draft.chair_conclusion or "", []),
        2500,
    ) or chair_conclusion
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
    dissent_alt = (
        _unique_strings(draft.dissenting_alternative_views or draft.dissenting_views, limit=20)
        if (draft.dissenting_alternative_views or draft.dissenting_views)
        else list(minority_views)[:20]
    )
    follow_up_steps = (
        _unique_strings(draft.follow_up_plan_next_steps or draft.follow_up_plan, limit=20)
        if (draft.follow_up_plan_next_steps or draft.follow_up_plan)
        else list(missing_information)[:20]
    )
    specialty_weight_list = list(draft.specialty_weighting or [])

    # Collect all red flags raised in R1-R3 and reconcile against SG-07's resolved_red_flags.
    open_flags_by_key: dict[tuple[str, str], str] = {}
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
                open_flags_by_key.setdefault((aid, issue.casefold()), issue)

    reconciled_flags: list[ResolvedRedFlag] = list(draft.resolved_red_flags or [])
    resolved_agents = {item.agent_id.strip().upper() for item in reconciled_flags}
    for (aid, _), issue_text in open_flags_by_key.items():
        if aid.upper() not in resolved_agents:
            reconciled_flags.append(
                ResolvedRedFlag(
                    agent_id=aid,
                    issue=issue_text,
                    resolution="Flagged during MDT discussion and preserved for real-world clinical governance review prior to treatment commitment.",
                )
            )

    r3_support_like = final_counts.get("supports", 0) + final_counts.get("conditional", 0)
    derived_consensus_pct = (
        int(round(100.0 * r3_support_like / max(1, sum(final_counts.values()))))
        if sum(final_counts.values()) > 0
        else 0
    )
    summary_cards = draft.summary_cards or ChairSummaryCards(
        radiation_plan=_compact(
            next(
                (
                    str(res.get("simplified_conclusion") or res.get("provisional_conclusion") or "")
                    for row, res in (r3 or r1)
                    if str(row.get("agent_id", "")).startswith("RO-")
                ),
                "Review Radiation Oncology consensus recommendations.",
            ),
            580,
        ),
        systemic_therapy=_compact(
            next(
                (
                    str(res.get("simplified_conclusion") or res.get("provisional_conclusion") or "")
                    for row, res in (r3 or r1)
                    if str(row.get("agent_id", "")).startswith("MO-")
                ),
                "Review Medical Oncology systemic therapy plan.",
            ),
            580,
        ),
        surgical_plan=_compact(
            next(
                (
                    str(res.get("simplified_conclusion") or res.get("provisional_conclusion") or "")
                    for row, res in (r3 or r1)
                    if str(row.get("agent_id", "")).startswith("SO-")
                ),
                "Review Surgical Oncology operative assessment.",
            ),
            580,
        ),
        consensus_percent=derived_consensus_pct,
    )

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

    prompt = (
        f"ROUND 4 — {COORDINATOR_PROFILE['name']} (SG-07)\n"
        f"{COORDINATOR_PROFILE['prompt']}\n\n"
        "EDUCATIONAL SAFETY BOUNDARIES: This is an educational record, not a clinical treatment decision. "
        "Do not invent consensus, do not invent citations, and do not silently resolve contradictory facts. "
        "Preserve the source-case's explicitly attributed opinions and every condition attached to them. Reconcile the saved R2/R3 substantive_challenges with originating role IDs and round. "
        "Treat position labels as descriptions, not votes; distinguish conditional views from support/opposition; software will retain saved Round-2 and Round-3 agreement statements separately; do not add extra JSON fields. "
        "ANTI-GROUPTHINK & RED-FLAG RESOLUTION: Explicitly resolve or acknowledge EVERY open red_flag in `resolved_red_flags` (`[{agent_id, issue, resolution}]`) before locking the synthesis. "
        "The saved contribution schema has no normalized shared-proposition identifier: set consensus_status to insufficient_information and consensus_points to [] when no common proposition is established, while populating `primary_recommendation`, `clinical_rationale`, `specialty_weighting` ([{team, weight_percent, driver}]), `dissenting_views`, `resolved_red_flags`, `follow_up_plan`, `summary_cards` ({radiation_plan, systemic_therapy, surgical_plan, consensus_percent}), plus `chair_conclusion`, `overall_educational_synthesis`, and `chair_reflection`.\n\n"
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
