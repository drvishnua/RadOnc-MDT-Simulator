"""Completeness and consistency safeguards for the final Chair report."""

from __future__ import annotations

from collections import Counter, defaultdict
import re

from app.agents.catalog import AGENT_PROFILES, PARTICIPATING_AGENT_PROFILES
from app.round_schemas import FinalMDTReport
from app.schemas import SyntheticCase
from app.services.case_integrity import (
    audit_unverified_case_claims,
    build_case_report_title,
    extract_attributed_note_opinions,
    is_empty_challenge_placeholder,
)


ROUND_SOURCES = (
    (1, "assessment"),
    (2, "result"),
    (3, "result"),
)

SECTION_LIMITS = {
    "consensus_points": 15,
    "recorded_agreements": 2 * len(AGENT_PROFILES),
    "source_opinion_review_coverage": 15,
    "source_opinion_position_summary": 4,
    "unresolved_disagreements": 15,
    "minority_and_dissenting_views": len(AGENT_PROFILES),
    "major_uncertainties": 20,
    "missing_information_before_real_world_review": 20,
    "patient_and_family_considerations": 15,
    "feasibility_and_resource_considerations": 15,
    "governance_and_safeguarding_considerations": 15,
    "evidence_limitations": 15,
    "case_data_integrity_flags": 20,
}


def _entries(rows: list[dict], field: str) -> list[tuple[dict, dict]]:
    return [
        (row, row[field])
        for row in rows
        if row.get("status") == "completed" and isinstance(row.get(field), dict)
    ]

EXPECTED_MDT_ROLE_COUNT = len(PARTICIPATING_AGENT_PROFILES)


def _round_completion_disclosures(
    rows: list[dict],
    field: str,
    round_number: int,
    expected_role_ids: set[str] | None = None,
) -> list[str]:
    """Describe absent, failed, and unexpected role rows without conflating them."""
    role_ids = {
        str(row.get("agent_id") or "").strip().upper()
        for row in rows
        if str(row.get("agent_id") or "").strip()
    }
    completed_ids = {
        str(row.get("agent_id") or "").strip().upper()
        for row, _ in _distinct_role_entries(rows, field, f"Round {round_number}")
        if str(row.get("agent_id") or "").strip()
    }
    noncompleted_by_status: dict[str, list[str]] = defaultdict(list)
    duplicate_unusable_by_status: dict[str, list[str]] = defaultdict(list)
    unidentified_noncompleted = 0
    for row in rows:
        if row.get("status") == "completed" and isinstance(row.get(field), dict):
            continue
        status = str(row.get("status") or "missing_status").strip().casefold()
        role_id = str(row.get("agent_id") or "").strip().upper()
        if role_id:
            # A failed or malformed duplicate must not make a role appear to have
            # no usable contribution when another saved row for that role completed.
            target = (
                duplicate_unusable_by_status
                if role_id in completed_ids
                else noncompleted_by_status
            )
            target[status].append(role_id)
        else:
            unidentified_noncompleted += 1

    disclosures: list[str] = []
    if expected_role_ids is None:
        # Backward-compatible fallback for isolated callers without a roster.
        if len(role_ids) < EXPECTED_MDT_ROLE_COUNT:
            disclosures.append(
                f"Round {round_number}: the Chair input contains {len(role_ids)} distinct identified "
                f"role rows of {EXPECTED_MDT_ROLE_COUNT} configured roles. At least "
                f"{EXPECTED_MDT_ROLE_COUNT - len(role_ids)} role row(s) are absent from the supplied "
                "input; their identities and contribution status cannot be inferred."
            )
    else:
        canonical_expected_ids = {
            str(role_id).strip().upper()
            for role_id in expected_role_ids
            if isinstance(role_id, str) and role_id.strip()
        }
        absent_ids = sorted(canonical_expected_ids - role_ids)
        unexpected_ids = sorted(role_ids - canonical_expected_ids)
        if absent_ids:
            shown = ", ".join(absent_ids[:12])
            suffix = f", and {len(absent_ids) - 12} more" if len(absent_ids) > 12 else ""
            disclosures.append(
                f"Round {round_number}: {len(absent_ids)} configured role row(s) are absent "
                f"from the Chair input: {shown}{suffix}. These roles have no saved row in this "
                "round; their contribution status cannot be inferred."
            )
        if unexpected_ids:
            shown = ", ".join(unexpected_ids[:12])
            suffix = f", and {len(unexpected_ids) - 12} more" if len(unexpected_ids) > 12 else ""
            disclosures.append(
                f"Round {round_number}: {len(unexpected_ids)} unexpected role ID(s) appear in "
                f"the Chair input: {shown}{suffix}. They are not part of the configured roster "
                "and must not be treated as configured specialist contributions."
            )
    for status, identifiers in sorted(noncompleted_by_status.items()):
        unique_ids = sorted(set(identifiers))
        shown = ", ".join(unique_ids[:12])
        suffix = f", and {len(unique_ids) - 12} more" if len(unique_ids) > 12 else ""
        disclosures.append(
            f"Round {round_number}: {len(unique_ids)} distinct role(s) have no usable completed "
            f"{field} contribution (status {status}): {shown}{suffix}. These roles were excluded "
            "from position counts and synthesis."
        )
    for status, identifiers in sorted(duplicate_unusable_by_status.items()):
        unique_ids = sorted(set(identifiers))
        shown = ", ".join(unique_ids[:12])
        suffix = f", and {len(unique_ids) - 12} more" if len(unique_ids) > 12 else ""
        disclosures.append(
            f"Round {round_number}: {len(unique_ids)} role(s) have an additional non-usable row "
            f"(status {status}) despite also having a usable completed {field} contribution: "
            f"{shown}{suffix}. Their completed contribution remains eligible for position counts "
            "and synthesis; the additional row was excluded."
        )
    if unidentified_noncompleted:
        disclosures.append(
            f"Round {round_number}: {unidentified_noncompleted} non-completed role row(s) lack "
            "an agent_id and cannot be attributed."
        )
    # A completed payload without a stable identifier cannot be included in distinct-role counts.
    unidentified_completed = sum(
        1 for row, _ in _entries(rows, field)
        if not str(row.get("agent_id") or "").strip()
    )
    if unidentified_completed:
        disclosures.append(
            f"Round {round_number}: {unidentified_completed} completed {field} row(s) lack "
            "an agent_id and were excluded from distinct-role summaries."
        )
    return disclosures


def _unique(values: list[str], limit: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        cleaned = " ".join(value.split())
        key = cleaned.casefold()
        if cleaned and key not in seen:
            result.append(cleaned)
            seen.add(key)
        if len(result) >= limit:
            break
    return result


def validate_consensus_points(report: dict) -> None:
    """Require explicit empty consensus until proposition-level support is implemented."""
    points = report.get("consensus_points")
    if not isinstance(points, list):
        raise ValueError("Chair consensus_points must be a list.")
    if points:
        raise ValueError(
            "Chair consensus_points must remain empty until proposition-level support is implemented."
        )


_POSITIVE_CONSENSUS_PATTERN = re.compile(
    r"\b(?:unanimous(?:ly)?|all\s+(?:\d+\s+)?roles?|every\s+role|all\s+specialists|"
    r"the\s+majority|majority|most\s+(?:roles|specialists))\b.{0,120}\b"
    r"(?:agree(?:s|d)?|support(?:s|ed)?|endorse(?:s|d)?|approve(?:s|ed)?|"
    r"recommend(?:s|ed)?|back(?:s|ed)?|favour(?:s|ed)?|favor(?:s|ed)?)\b"
    r"|\b(?:consensus|unanimity)\s+(?:was|has\s+been|is)\s+"
    r"(?:reached|achieved|established|confirmed)\b",
    re.IGNORECASE,
)


_NEGATED_CONSENSUS_PATTERN = re.compile(
    r"\b(?:no|not|never|without|cannot|could\s+not|did\s+not|has\s+not|was\s+not)\b"
    r"[^.!?;]{0,100}\b(?:consensus|unanimity|unanimous\s+agreement|majority\s+agreement)\b",
    re.IGNORECASE,
)
_OVERBROAD_PEER_AGREEMENT_PATTERN = re.compile(
    r"\b(?:all|every|most|(?:the\s+)?majority\s+of)\s+"
    r"(?:selected\s+)?(?:peers?|peer\s+positions?|roles?|specialists?)\b",
    re.IGNORECASE,
)
_ROUND_REFERENCE_PATTERN = re.compile(r"\bR([123]):([A-Z]{2}-[0-9]{2})\b", re.IGNORECASE)
_ROUND_REFERENCE_RANGE_PATTERN = re.compile(
    r"\bR([123]):([A-Z]{2}-[0-9]{2})\s*(?:through|thru|to|[-–—])\s*"
    r"(?:R\1:)?([A-Z]{2}-[0-9]{2})\b",
    re.IGNORECASE,
)


def _is_overbroad_peer_agreement(value: str) -> bool:
    for match in _OVERBROAD_PEER_AGREEMENT_PATTERN.finditer(value):
        prefix = value[max(0, match.start() - 40):match.start()]
        if not re.search(
            r"\b(?:not|no|never|without|cannot|could\s+not|do\s+not|does\s+not|should\s+not)\s*$",
            prefix,
            re.IGNORECASE,
        ):
            return True
    return False


def _is_positive_consensus_claim(value: str) -> bool:
    """Reject unnegated positive consensus claims without proposition provenance."""
    positive_matches = list(_POSITIVE_CONSENSUS_PATTERN.finditer(value))
    if not positive_matches:
        return False
    negated_matches = list(_NEGATED_CONSENSUS_PATTERN.finditer(value))
    return any(
        not any(
            negative.start() <= positive.start() < negative.end()
            for negative in negated_matches
        )
        for positive in positive_matches
    )


def _note_quarantined_claims(
    integrity_flags: list[str] | None,
    source_label: str,
    findings: list[str],
) -> None:
    if integrity_flags is None:
        return
    integrity_flags.extend(
        f"Quarantined {source_label}: {finding}"
        for finding in findings
    )


def _safe_text_items(
    case: SyntheticCase,
    values: object,
    field: str,
    integrity_flags: list[str] | None = None,
    source_label: str = "Chair text",
) -> list[str]:
    """Keep only individually auditable strings; retain quarantine findings."""
    safe: list[str] = []
    if not isinstance(values, (list, tuple)):
        return safe
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        if _is_positive_consensus_claim(value):
            _note_quarantined_claims(
                integrity_flags,
                source_label,
                ["Positive model-authored consensus assertion withheld; proposition-level consensus is not established by the saved report contract."],
            )
            continue
        findings = audit_unverified_case_claims(case, {field: value})
        if findings:
            _note_quarantined_claims(integrity_flags, source_label, findings)
            continue
        safe.append(value)
    return safe


def _safe_role_text_items(
    case: SyntheticCase,
    payload: dict,
    field: str,
    integrity_flags: list[str] | None = None,
    source_label: str = "role contribution",
) -> list[str]:
    """Exclude unsupported role text without altering the saved contribution."""
    return _safe_text_items(
        case,
        payload.get(field),
        field,
        integrity_flags=integrity_flags,
        source_label=source_label,
    )


def _saved_payload_identity_issues(
    row: dict,
    payload: dict,
    round_label: str,
) -> list[str]:
    """Detect disagreement between immutable row identity and saved payload metadata."""
    row_agent_id = str(row.get("agent_id") or "").strip().upper()
    issues: list[str] = []
    payload_agent_id = payload.get("agent_id")
    if payload_agent_id is not None:
        if not isinstance(payload_agent_id, str) or not payload_agent_id.strip():
            issues.append(
                f"{round_label} saved row {row_agent_id} has an invalid payload agent_id; "
                "the contribution was excluded from Chair-derived summaries."
            )
        elif payload_agent_id.strip().upper() != row_agent_id:
            issues.append(
                f"{round_label} saved row {row_agent_id} identifies payload agent_id "
                f"{payload_agent_id.strip().upper()}; the contribution was excluded from "
                "Chair-derived summaries."
            )

    payload_round_number = payload.get("round_number")
    if payload_round_number is not None:
        try:
            expected_round_number = int(round_label.rsplit(" ", 1)[-1])
        except (TypeError, ValueError):
            expected_round_number = None
        if (
            expected_round_number is not None
            and (
                isinstance(payload_round_number, bool)
                or not isinstance(payload_round_number, int)
                or payload_round_number != expected_round_number
            )
        ):
            issues.append(
                f"{round_label} saved row {row_agent_id} identifies payload "
                f"round_number {payload_round_number!r}; expected {expected_round_number}. "
                "The contribution was excluded from Chair-derived summaries."
            )
    return issues


def _distinct_role_entries(rows: list[dict], field: str, round_label: str, integrity_flags: list[str] | None = None) -> list[tuple[dict, dict]]:
    """Return at most one unambiguous identity-consistent completed contribution per role."""
    grouped: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for row, item in _entries(rows, field):
        raw_agent_id = str(row.get("agent_id") or "").strip()
        if not raw_agent_id:
            if integrity_flags is not None:
                integrity_flags.append(f"{round_label} completed contribution has no agent_id and was excluded from distinct-role summaries.")
            continue
        identity_issues = _saved_payload_identity_issues(row, item, round_label)
        if identity_issues:
            if integrity_flags is not None:
                integrity_flags.extend(identity_issues)
            continue
        # Role identifiers are canonical uppercase codes (for example RO-01).
        # Normalise only the grouping key; the saved source row is left unchanged.
        grouped[raw_agent_id.upper()].append((row, item))
    output: list[tuple[dict, dict]] = []
    for agent_id, entries in grouped.items():
        if len(entries) > 1:
            positions = {item.get("position") for _, item in entries}
            if len(positions) > 1:
                if integrity_flags is not None:
                    values = sorted(str(value) for value in positions)
                    integrity_flags.append(f"{round_label} contains duplicate completed records for {agent_id} with conflicting positions {values}; the role was excluded from deterministic position counts and derived role summaries.")
                continue
            if integrity_flags is not None:
                integrity_flags.append(f"{round_label} contains {len(entries)} completed records for {agent_id} with the same position; the role was counted once and the first record retained.")
        output.append(entries[0])
    return output

def count_distinct_role_positions(rows: list[dict], field: str, round_label: str = "Round", integrity_flags: list[str] | None = None) -> Counter:
    """Count one unambiguous position per distinct completed role."""
    return Counter(item.get("position") for _, item in _distinct_role_entries(rows, field, round_label, integrity_flags) if item.get("position"))

def _position_counts(rows: list[dict], field: str, round_label: str = "Round", integrity_flags: list[str] | None = None) -> Counter:
    return count_distinct_role_positions(rows, field, round_label, integrity_flags)

_SOURCE_OPINION_SOURCE_ID_PATTERN = re.compile(r"^CASE:case_summary#([1-9][0-9]*)$")
_SOURCE_OPINION_STATUSES = {"preserved", "partly_preserved", "omitted", "unclear"}


def build_source_opinion_review_coverage(
    round3_rows: list[dict],
    case_summary: str,
) -> tuple[list[str], list[str]]:
    """Rebuild source-opinion review coverage from distinct, completed saved R3 roles.

    Statuses are model-reported representation labels only. They are not clinical
    findings, evidence of prerequisite fulfilment, votes, or consensus.
    """
    integrity: list[str] = []
    entries = _distinct_role_entries(
        round3_rows, "result", "Round 3", integrity
    )
    id_to_excerpt: dict[str, str] = {}
    excerpt_to_id: dict[str, str] = {}
    roles_by_source: dict[str, dict[str, list[dict]]] = defaultdict(
        lambda: defaultdict(list)
    )
    labels_by_source: dict[str, set[str]] = defaultdict(set)
    conflicting_ids: set[str] = set()

    for row, result in entries:
        role_id = str(row.get("agent_id") or "").strip().upper()
        reviews = result.get("source_opinion_reviews") or []
        if not isinstance(reviews, (list, tuple)):
            integrity.append(
                f"R3 source-opinion reviews from {role_id} are not a list and were excluded."
            )
            continue
        # RoundContribution serializes source_peer_ids inside the saved result
        # payload, not beside the outer database row metadata.
        supplied_peer_refs = {
            f"R2:{str(peer_id).strip().upper()}"
            for peer_id in (result.get("source_peer_ids") or [])
            if isinstance(peer_id, str) and peer_id.strip()
        }
        for review in reviews:
            if not isinstance(review, dict):
                integrity.append(
                    f"R3 source-opinion review from {role_id} is not a structured object and was excluded."
                )
                continue
            source_id = str(review.get("source_id") or "").strip()
            excerpt = str(review.get("source_excerpt") or "")
            match = _SOURCE_OPINION_SOURCE_ID_PATTERN.fullmatch(source_id)
            if not match:
                integrity.append(
                    f"R3 source-opinion review from {role_id} has invalid source identifier "
                    f"{source_id or '(missing)'}; expected CASE:case_summary#N."
                )
                continue
            if not excerpt or excerpt not in case_summary:
                integrity.append(
                    f"R3 source-opinion review {source_id} from {role_id} lacks an exact "
                    "contiguous excerpt from the saved case_summary."
                )
                continue
            # Detect inconsistent source-ID mappings before citation validation.
            # An invalidly cited review must not hide a conflicting excerpt assignment
            # made elsewhere for the same source ID.
            prior_excerpt = id_to_excerpt.get(source_id)
            if prior_excerpt is not None and prior_excerpt != excerpt:
                conflicting_ids.add(source_id)
                integrity.append(
                    f"R3 source identifier {source_id} maps to more than one exact case-summary excerpt."
                )
            prior_id = excerpt_to_id.get(excerpt)
            if prior_id is not None and prior_id != source_id:
                conflicting_ids.update({prior_id, source_id})
                integrity.append(
                    f"An exact case-summary excerpt is assigned both {prior_id} and {source_id}."
                )
            id_to_excerpt[source_id] = excerpt
            excerpt_to_id[excerpt] = source_id

            reference_ids = {
                str(reference).strip()
                for reference in (review.get("source_reference_ids") or [])
                if isinstance(reference, str) and reference.strip()
            }
            if source_id not in reference_ids:
                integrity.append(
                    f"R3 source-opinion review {source_id} from {role_id} omits its exact CASE source ID."
                )
                continue
            if not (reference_ids & supplied_peer_refs):
                integrity.append(
                    f"R3 source-opinion review {source_id} from {role_id} does not cite an R2 peer "
                    "recorded as supplied to that role."
                )
                continue
            evidence_peer_id = str(review.get("evidence_peer_id") or "")
            evidence_excerpt = str(review.get("evidence_excerpt") or "").strip()
            if (
                review.get("evidence_validation_status") != "verified"
                or evidence_peer_id not in supplied_peer_refs
                or evidence_peer_id not in reference_ids
                or not evidence_excerpt
            ):
                integrity.append(
                    f"R3 source-opinion review {source_id} from {role_id} lacks a server-verified "
                    "exact excerpt from one of that role's supplied R2 peers; excluded from status coverage."
                )
                continue

            roles_by_source[source_id][role_id].append(review)
            label = " ".join(str(review.get("opinion_label") or "").split())
            if label:
                if _is_positive_consensus_claim(label):
                    integrity.append(
                        f"R3 source-opinion review {source_id} from {role_id} has a model-reported "
                        "opinion label containing a positive consensus assertion; the label was withheld."
                    )
                else:
                    labels_by_source[source_id].add(label)

    valid_numbers = sorted(
        int(match.group(1))
        for source_id in id_to_excerpt
        if (match := _SOURCE_OPINION_SOURCE_ID_PATTERN.fullmatch(source_id))
    )
    if valid_numbers and valid_numbers != list(range(1, max(valid_numbers) + 1)):
        integrity.append(
            "R3 source-opinion identifiers are not sequential from CASE:case_summary#1; "
            "one or more attributed source identifiers may be missing or inconsistently numbered."
        )

    coverage: list[str] = []
    for source_id in sorted(
        roles_by_source,
        key=lambda value: int(_SOURCE_OPINION_SOURCE_ID_PATTERN.fullmatch(value).group(1)),
    ):
        if source_id in conflicting_ids:
            integrity.append(
                f"R3 coverage for {source_id} was excluded because its identifier-to-excerpt mapping conflicts."
            )
            continue

        option_counts: Counter = Counter()
        condition_counts: Counter = Counter()
        option_conflicts: list[str] = []
        condition_conflicts: list[str] = []
        for role_id, reviews in sorted(roles_by_source[source_id].items()):
            if len(reviews) > 1:
                integrity.append(
                    f"R3 source-opinion review {source_id} has {len(reviews)} records for "
                    f"distinct role {role_id}; each status is counted at most once."
                )
            for field, counts, label in (
                ("option_status", option_counts, "option"),
                ("conditions_status", condition_counts, "condition"),
            ):
                statuses = {
                    str(review.get(field) or "").strip()
                    for review in reviews
                }
                invalid = statuses - _SOURCE_OPINION_STATUSES
                if invalid:
                    integrity.append(
                        f"R3 source-opinion review {source_id} from {role_id} has missing or "
                        f"invalid {label} status {sorted(invalid)}; excluded from that status count."
                    )
                    continue
                if len(statuses) > 1:
                    integrity.append(
                        f"R3 source-opinion review {source_id} has conflicting {label} statuses "
                        f"for {role_id}; that role was excluded from the {label} status count."
                    )
                    (option_conflicts if field == "option_status" else condition_conflicts).append(role_id)
                    continue
                if statuses:
                    counts[next(iter(statuses))] += 1

        labels = sorted(labels_by_source.get(source_id, set()))
        label_note = (
            f"model-reported label(s) {labels}; labels are not independently verified"
            if labels else "no model-reported label"
        )
        source_excerpt = " ".join(id_to_excerpt[source_id].split())
        if len(source_excerpt) > 180:
            source_excerpt = source_excerpt[:179].rstrip() + "…"
        coverage.append(
            "R3 source-opinion review coverage (distinct roles; model-reported "
            "representation labels only, not clinical findings or consensus) — "
            f"{source_id} (exact saved-case excerpt: \"{source_excerpt}\"; {label_note}; "
            f"reviewing role IDs: {sorted(roles_by_source[source_id])}): "
            f"{len(roles_by_source[source_id])}/{len(entries)} roles supplied "
            "an exact source-bound review; option status role counts "
            f"{dict(sorted(option_counts.items()))}; condition status role counts "
            f"{dict(sorted(condition_counts.items()))}; "
            f"conflicting duplicate-role reviews excluded (option: {option_conflicts}; "
            f"conditions: {condition_conflicts})."
        )

    # Keep high-volume deterministic findings visible under the final report's
    # 20-item integrity-flag limit. Summarise repeated categories by distinct role,
    # then retain a few concrete role-attributed examples for audit navigation.
    review_issue_categories = (
        (
            "lacks an exact contiguous excerpt",
            "R3 source-opinion exact-excerpt audit",
        ),
        (
            "omits its exact CASE source ID",
            "R3 source-opinion CASE-reference audit",
        ),
        (
            "does not cite an R2 peer recorded as supplied",
            "R3 source-opinion supplied-peer audit",
        ),
        (
            "has invalid source identifier",
            "R3 source-opinion source-identifier audit",
        ),
    )
    summarized_integrity: list[str] = []
    remaining_integrity = list(integrity)
    for marker, label in review_issue_categories:
        matching = [item for item in remaining_integrity if marker in item]
        if not matching:
            continue
        roles = sorted({
            match.group(1)
            for item in matching
            if (match := re.search(r"\bfrom ([A-Z]{2}-[0-9]{2})\b", item))
        })
        role_note = (
            f" across {len(roles)} distinct role(s): {roles[:8]}"
            + (f" and {len(roles) - 8} more" if len(roles) > 8 else "")
            if roles else ""
        )
        summarized_integrity.append(
            f"{label}: {len(matching)} finding(s){role_note}."
        )
        summarized_integrity.extend(matching[:3])
        remaining_integrity = [
            item for item in remaining_integrity if marker not in item
        ]

    return coverage, _unique(
        [*summarized_integrity, *remaining_integrity],
        EXPECTED_MDT_ROLE_COUNT,
    )



def _format_position_counts(counts: Counter) -> str:
    total = sum(counts.values())
    if not total:
        return "no valid positions recorded"
    labels = {
        "insufficient_information": "insufficient-information",
        "conditional": "conditional",
        "supports": "supports",
        "opposes": "opposes",
    }
    return ", ".join(
        f"{count}/{total} {labels.get(position, position)}"
        for position, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    )


def _unique_modal_position(counts: Counter) -> str | None:
    """Return a modal label only when one position is uniquely most frequent."""
    if not counts:
        return None
    highest = max(counts.values())
    modes = [position for position, count in counts.items() if count == highest]
    return modes[0] if len(modes) == 1 else None


def _minority_history(
    round1_rows: list[dict],
    round2_rows: list[dict],
    round3_rows: list[dict],
    case: SyntheticCase | None = None,
    integrity_flags: list[str] | None = None,
) -> list[str]:
    """Keep role-position history while quarantining unsupported conclusions.

    Stable insufficient-information roles are uncertainty contributors, not dissenters.
    Original role records remain stored unchanged.
    """
    by_agent: dict[str, dict[str, Any]] = defaultdict(lambda: {"name": "Role", "positions": [], "events": [], "rationales": [], "challenges": []})
    for round_number, rows, field in ((1, round1_rows, "assessment"), (2, round2_rows, "result"), (3, round3_rows, "result")):
        for row, item in _distinct_role_entries(rows, field, f"Round {round_number}", integrity_flags):
            agent_id = str(row.get("agent_id") or "unknown-role")
            record = by_agent[agent_id]
            record["name"] = row.get("agent_name") or record["name"]
            raw_pos = item.get("position")
            if not raw_pos:
                continue
            position = str(raw_pos).strip().lower().replace("-", "_")
            prev_position = record["positions"][-1] if record["positions"] else None
            record["positions"].append(position)

            # Trace position change rationale when position changes across rounds
            if round_number > 1 and prev_position is not None and position != prev_position:
                raw_changes = item.get("position_changes")
                found_rationale = False
                if isinstance(raw_changes, (list, tuple)) and raw_changes:
                    for change_entry in raw_changes:
                        if not isinstance(change_entry, str) or not change_entry.strip():
                            continue
                        cleaned_change = " ".join(change_entry.split())
                        withheld_change = False
                        if _is_positive_consensus_claim(cleaned_change):
                            withheld_change = True
                            _note_quarantined_claims(
                                integrity_flags,
                                f"R{round_number} {agent_id} position-change rationale",
                                ["Positive consensus assertion withheld; one role's text cannot establish shared agreement."],
                            )
                        elif case is not None:
                            findings = audit_unverified_case_claims(case, {"rationale": cleaned_change})
                            if findings:
                                withheld_change = True
                                _note_quarantined_claims(
                                    integrity_flags,
                                    f"R{round_number} {agent_id} position-change rationale",
                                    findings,
                                )
                        if withheld_change:
                            record["rationales"].append(
                                f"Round {round_number - 1} → Round {round_number}: {prev_position} → {position}. "
                                "Rationale withheld by deterministic case-integrity audit"
                            )
                        else:
                            if len(cleaned_change) > 220:
                                cleaned_change = cleaned_change[:219].rstrip() + "…"
                            record["rationales"].append(cleaned_change)
                        found_rationale = True
                        break

                if not found_rationale:
                    # Fallback to debate response or provisional conclusion
                    debate_resp = item.get("response_to_other_perspectives") or item.get("provisional_conclusion")
                    if debate_resp and isinstance(debate_resp, str) and debate_resp.strip():
                        cleaned_resp = " ".join(debate_resp.split())
                        withheld_resp = False
                        if _is_positive_consensus_claim(cleaned_resp):
                            withheld_resp = True
                            _note_quarantined_claims(
                                integrity_flags,
                                f"R{round_number} {agent_id} position-change rationale",
                                ["Positive consensus assertion withheld; one role's text cannot establish shared agreement."],
                            )
                        elif case is not None:
                            findings = audit_unverified_case_claims(case, {"rationale": cleaned_resp})
                            if findings:
                                withheld_resp = True
                                _note_quarantined_claims(
                                    integrity_flags,
                                    f"R{round_number} {agent_id} position-change rationale",
                                    findings,
                                )
                        if withheld_resp:
                            record["rationales"].append(
                                f"Round {round_number - 1} → Round {round_number}: {prev_position} → {position}. "
                                "Rationale: rationale withheld by deterministic case-integrity audit"
                            )
                        else:
                            if len(cleaned_resp) > 220:
                                cleaned_resp = cleaned_resp[:219].rstrip() + "…"
                            record["rationales"].append(
                                f"Round {round_number - 1} → Round {round_number}: {prev_position} → {position}. "
                                f"Rationale: {cleaned_resp}"
                            )
                    else:
                        record["rationales"].append(
                            f"Round {round_number - 1} → Round {round_number}: {prev_position} → {position}."
                        )

            conclusion = " ".join(str(item.get("provisional_conclusion") or "").split())
            withheld = False
            if conclusion and _is_positive_consensus_claim(conclusion):
                withheld = True
                _note_quarantined_claims(
                    integrity_flags,
                    f"R{round_number} {agent_id} minority-history conclusion",
                    ["Positive consensus assertion withheld; one role's text cannot establish shared proposition-level agreement."],
                )
            if conclusion and not withheld and case is not None:
                findings = audit_unverified_case_claims(case, {"provisional_conclusion": conclusion})
                if findings:
                    withheld = True
                    _note_quarantined_claims(
                        integrity_flags,
                        f"R{round_number} {agent_id} minority-history conclusion",
                        findings,
                    )
            if len(conclusion) > 180:
                conclusion = conclusion[:179].rstrip() + "…"
            event = f"Round {round_number}: {position}"
            if withheld:
                event += " — provisional conclusion withheld by deterministic case-integrity audit"
            elif conclusion:
                event += f" — {conclusion}"
            record["events"].append(event)

            substantive = item.get("substantive_challenges") or []
            if isinstance(substantive, (list, tuple)):
                for ch in substantive:
                    if isinstance(ch, str) and ch.strip() and not is_empty_challenge_placeholder(ch):
                        cleaned_ch = " ".join(ch.split())
                        if len(cleaned_ch) > 180:
                            cleaned_ch = cleaned_ch[:179].rstrip() + "…"
                        record["challenges"].append(f"R{round_number} challenge: {cleaned_ch}")

    round3_counts = _position_counts(round3_rows, "result", "Round 3", integrity_flags)
    final_modal = _unique_modal_position(round3_counts)
    output: list[tuple[int, str]] = []
    for agent_id in sorted(by_agent):
        record = by_agent[agent_id]
        positions = record["positions"]
        if not positions:
            continue
        changed = len(set(positions)) > 1
        final_position = positions[-1]
        has_material_challenges = bool(record.get("challenges"))
        qualified_minority = (
            final_position in {"conditional", "supports", "opposes"}
            and (final_modal is None or final_position != final_modal)
        )
        if not (changed or qualified_minority or (has_material_challenges and final_position != "insufficient_information")):
            continue
        transition = "Position evolution: " + " → ".join(positions) + ". " if changed else ""
        if changed and record.get("rationales"):
            transition += "Position-change rationales: " + "; ".join(record["rationales"]) + ". "
        challenge_text = (" Challenges: " + "; ".join(record["challenges"]) + ".") if record.get("challenges") else ""
        priority = 0 if qualified_minority else 1
        output.append((priority, f"{agent_id} — {record['name']}: " + transition + "; ".join(record["events"]) + challenge_text))
    return [item for _, item in sorted(output)][:EXPECTED_MDT_ROLE_COUNT]


def _merge_minority_views(
    history: list[str],
    existing: list[str],
    limit: int = EXPECTED_MDT_ROLE_COUNT,
) -> list[str]:
    """Prefer complete source-derived round histories and retain unmatched Chair entries."""
    agent_pattern = re.compile(r"^([A-Z]{2}-[0-9]{2})\s+—")
    merged: list[str] = []
    seen_agents: set[str] = set()
    seen_text: set[str] = set()

    for entry in history:
        cleaned = " ".join(str(entry).split())
        if not cleaned:
            continue
        match = agent_pattern.match(cleaned)
        if match:
            seen_agents.add(match.group(1))
        key = cleaned.casefold()
        if key not in seen_text:
            merged.append(cleaned)
            seen_text.add(key)

    for entry in existing:
        cleaned = " ".join(str(entry).split())
        if not cleaned:
            continue
        lowered = cleaned.casefold()
        if "insufficient_information" in lowered or "insufficient information" in lowered:
            # Stable uncertainty roles are uncertainty contributors, never dissenters
            continue
        match = agent_pattern.match(cleaned)
        if match and match.group(1) in seen_agents:
            # The source-derived entry already contains that role's complete history.
            continue
        key = cleaned.casefold()
        if key not in seen_text:
            merged.append(cleaned)
            seen_text.add(key)
        if len(merged) >= limit:
            break

    return merged[:limit]


def build_source_opinion_position_summary(
    round2_rows: list[dict],
    case_summary: str,
) -> tuple[list[str], list[str]]:
    """Summarise model-reported R2 stances against exact server-owned source opinions.

    Source IDs/excerpts are server-derived. Model-reported position labels are never
    used to set consensus_status or consensus_points.
    """
    source_register = extract_attributed_note_opinions(case_summary)
    if not source_register:
        return [
            "No server-identified attributed case-summary opinions were supplied; "
            "no per-opinion Round-2 positions can be summarised."
        ], []

    expected_by_id = {
        str(item["source_id"]): str(item["source_excerpt"])
        for item in source_register
    }
    integrity: list[str] = []
    entries = _distinct_role_entries(round2_rows, "result", "Round 2", integrity)
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    role_ids: list[str] = []

    for row, payload in entries:
        role_id = str(row.get("agent_id") or "").strip().upper()
        if not role_id:
            continue
        role_ids.append(role_id)
        raw_responses = payload.get("source_opinion_responses") or []
        if not isinstance(raw_responses, (list, tuple)):
            integrity.append(
                f"R2 attributed source-opinion responses from {role_id} are not a list; excluded from the position summary."
            )
            continue
        for response in raw_responses:
            if not isinstance(response, dict):
                integrity.append(
                    f"R2 attributed source-opinion response from {role_id} is not a structured object; excluded."
                )
                continue
            source_id = str(response.get("source_id") or "").strip()
            if source_id not in expected_by_id:
                integrity.append(
                    f"R2 {role_id} returned an unregistered source-opinion ID "
                    f"{source_id or '(missing)'}; it was excluded from the position summary."
                )
                continue
            grouped[source_id][role_id].append(response)

    positions = ("supports", "opposes", "conditional", "insufficient_information")
    summary: list[str] = []
    for source_id, source_excerpt in expected_by_id.items():
        role_positions: dict[str, list[str]] = {position: [] for position in positions}
        no_response: list[str] = []
        position_not_reported: list[str] = []
        ambiguous: list[str] = []
        invalid_excerpt: list[str] = []

        for role_id in sorted(set(role_ids)):
            responses = grouped[source_id].get(role_id, [])
            if not responses:
                no_response.append(role_id)
                continue
            if len(responses) != 1:
                ambiguous.append(role_id)
                integrity.append(
                    f"R2 {role_id} returned {len(responses)} records for {source_id}; "
                    "the ambiguous source-opinion position was excluded."
                )
                continue
            response = responses[0]
            if response.get("source_excerpt") != source_excerpt:
                invalid_excerpt.append(role_id)
                integrity.append(
                    f"R2 {role_id} source-opinion response {source_id} is not bound to "
                    "the exact server-owned source excerpt; its position was excluded."
                )
                continue
            position = response.get("position_on_source_opinion")
            if position not in positions:
                position_not_reported.append(role_id)
                integrity.append(
                    f"R2 {role_id} did not report a valid position_on_source_opinion "
                    f"for {source_id}; no stance was inferred."
                )
                continue
            role_positions[position].append(role_id)

        excerpt = " ".join(source_excerpt.split())
        if len(excerpt) > 220:
            excerpt = excerpt[:219].rstrip() + "…"
        position_parts = [
            f"{position} {len(role_positions[position])} "
            f"[{', '.join(role_positions[position]) if role_positions[position] else 'none'}]"
            for position in positions
        ]
        summary.append(
            "Round 2 position on attributed source opinion — model-reported role labels only; "
            "not a vote, verified clinical finding, or consensus. "
            f"{source_id} (exact server-bound excerpt: “{excerpt}”): "
            + "; ".join(position_parts)
            + f"; no response {len(no_response)} "
            f"[{', '.join(no_response) if no_response else 'none'}]"
            + f"; position not reported {len(position_not_reported)} "
            f"[{', '.join(position_not_reported) if position_not_reported else 'none'}]"
            + f"; ambiguous duplicate response {len(ambiguous)} "
            f"[{', '.join(ambiguous) if ambiguous else 'none'}]"
            + f"; invalid excerpt binding {len(invalid_excerpt)} "
            f"[{', '.join(invalid_excerpt) if invalid_excerpt else 'none'}]."
        )

    return _unique(summary, SECTION_LIMITS["source_opinion_position_summary"]), _unique(
        integrity, EXPECTED_MDT_ROLE_COUNT
    )


def build_recorded_agreements(
    round2_rows: list[dict],
    round3_rows: list[dict],
    case: SyntheticCase | None = None,
    integrity_flags: list[str] | None = None,
) -> list[str]:
    """Preserve only auditable, role-attributed agreement statements, never consensus."""
    output: list[str] = []
    for round_number, rows in ((2, round2_rows), (3, round3_rows)):
        for row, item in _distinct_role_entries(rows, "result", f"Round {round_number}", integrity_flags):
            role_id = str(row.get("agent_id") or "unknown-role")
            role_name = str(row.get("agent_name") or "Role")
            statements: list[str] = []
            seen: set[str] = set()
            for value in item.get("agreements") or []:
                if not isinstance(value, str):
                    continue
                cleaned = " ".join(value.split())
                key = cleaned.casefold()
                if not cleaned or key in seen:
                    continue
                seen.add(key)
                source_label = f"R{round_number} {role_id} agreement"
                if (
                    _is_positive_consensus_claim(cleaned)
                    or _is_overbroad_peer_agreement(cleaned)
                ):
                    _note_quarantined_claims(
                        integrity_flags,
                        source_label,
                        ["Overbroad peer/consensus assertion withheld; one role-authored statement cannot establish agreement by unshown roles."],
                    )
                    continue

                allowed_references = (
                    {("R1", role_id)}
                    | {
                        ("R1", str(peer_id).strip().upper())
                        for peer_id in (item.get("source_peer_ids") or [])
                        if isinstance(peer_id, str) and peer_id.strip()
                    }
                    if round_number == 2
                    else {
                        ("R1", role_id),
                        ("R2", role_id),
                    }
                    | {
                        ("R2", str(peer_id).strip().upper())
                        for peer_id in (item.get("source_peer_ids") or [])
                        if isinstance(peer_id, str) and peer_id.strip()
                    }
                )
                cited_references = {
                    (f"R{round_ref.upper()}", agent_ref.upper())
                    for round_ref, agent_ref in _ROUND_REFERENCE_PATTERN.findall(cleaned)
                }
                has_role_range = bool(_ROUND_REFERENCE_RANGE_PATTERN.search(cleaned))
                unsupported_references = cited_references - allowed_references
                citation_only = re.sub(_ROUND_REFERENCE_PATTERN, "", cleaned)
                citation_only = re.sub(r"[\W_]+", "", citation_only)
                if has_role_range or unsupported_references or not citation_only:
                    reasons = []
                    if has_role_range:
                        reasons.append("broad role range is not an attributable individual citation")
                    if unsupported_references:
                        reasons.append("one or more cited roles were not supplied to this contribution")
                    if not citation_only:
                        reasons.append("statement contains only source identifiers and no substantive proposition")
                    _note_quarantined_claims(
                        integrity_flags,
                        source_label,
                        ["; ".join(reasons) + "; original source contribution remains available in the audit record."],
                    )
                    continue
                if case is not None:
                    findings = audit_unverified_case_claims(case, {"agreement": cleaned})
                    if findings:
                        _note_quarantined_claims(
                            integrity_flags,
                            f"R{round_number} {role_id} agreement",
                            findings,
                        )
                        continue
                statements.append(cleaned)
            if statements:
                output.append(
                    f"Round {round_number} — {role_id} ({role_name}); "
                    "role-recorded agreement statements, not independently validated "
                    "as a shared proposition: " + " | ".join(statements)
                )
    return output[:SECTION_LIMITS["recorded_agreements"]]

def _saved_round_contribution_highlights(
    rows: list[dict],
    field: str,
    round_number: int,
    case: SyntheticCase,
    integrity_flags: list[str],
) -> str:
    """Create an attributed, non-exhaustive position summary from actual saved rows."""
    entries = _distinct_role_entries(
        rows, field, f"Round {round_number}", integrity_flags
    )
    if not entries:
        return (
            f"Round {round_number}: no usable completed role contributions were "
            "available for this summary."
        )

    grouped: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for row, payload in entries:
        position = str(payload.get("position") or "position_not_recorded")
        grouped[position].append((row, payload))

    parts: list[str] = []
    for position in sorted(grouped, key=lambda item: (-len(grouped[item]), item)):
        members = sorted(
            grouped[position],
            key=lambda pair: str(pair[0].get("agent_id") or "").upper(),
        )
        role_ids = [
            str(row.get("agent_id") or "").strip().upper()
            for row, _ in members
            if str(row.get("agent_id") or "").strip()
        ]
        role_list = ", ".join(role_ids) if role_ids else "unattributed role rows"
        example = "No conclusion excerpt passed the deterministic case-claim audit."
        for row, payload in members:
            raw_conclusion = payload.get("provisional_conclusion")
            safe = _safe_text_items(
                case,
                [raw_conclusion] if isinstance(raw_conclusion, str) else [],
                "provisional_conclusion",
                integrity_flags=integrity_flags,
                source_label=(
                    f"R{round_number} {str(row.get('agent_id') or 'unknown-role')} "
                    "saved contribution highlight"
                ),
            )
            if safe:
                excerpt = " ".join(safe[0].split())
                if len(excerpt) > 170:
                    excerpt = excerpt[:169].rstrip() + "…"
                role_id = str(row.get("agent_id") or "unknown-role")
                example = f"Example {role_id}: “{excerpt}”"
                break
        parts.append(
            f"{position}: {len(members)} distinct role(s) [{role_list}]. {example}"
        )

    return (
        f"Round {round_number} saved role positions and attributed examples "
        "(all listed IDs are from completed, distinct-role records; one safe example "
        "per position is illustrative, not exhaustive): "
        + " | ".join(parts)
    )


def ensure_chair_report_completeness(
    report: FinalMDTReport,
    case: SyntheticCase,
    round1_rows: list[dict],
    round2_rows: list[dict],
    round3_rows: list[dict],
    expected_role_ids: set[str] | None = None,
) -> FinalMDTReport:
    """Rebuild the Chair report from saved records and quarantine unsupported text.

    This is the final report boundary. It never rewrites source contributions; it
    removes an unsafe statement only from the derived Chair view and records why.
    """
    data = report.model_dump()
    data["report_title"] = build_case_report_title(case)
    rows_by_round = (round1_rows, round2_rows, round3_rows)
    quarantine_flags: list[str] = []
    stored_integrity_flags: list[str] = []
    source_reference_audit_summaries: list[str] = []
    counts_by_round = {
        round_number: _position_counts(rows, field, f"Round {round_number}", quarantine_flags)
        for (round_number, field), rows in zip(ROUND_SOURCES, rows_by_round)
    }
    final_counts = counts_by_round[3]

    for round_number, rows, field in (
        (1, round1_rows, "assessment"),
        (2, round2_rows, "result"),
        (3, round3_rows, "result"),
    ):
        # Preserve source integrity flags from every completed record, including
        # duplicate/conflicting role rows that are excluded from derived summaries.
        for row, item in _entries(rows, field):
            role_id = str(row.get("agent_id") or "unknown-role")
            for flag in item.get("case_data_integrity_flags") or []:
                if isinstance(flag, str) and flag.strip():
                    stored_integrity_flags.append(f"R{round_number} {role_id}: {flag}")

    # Do not let the Chair draft decide whether persisted source-reference audit
    # findings are visible. Collect flags from every completed source row (including
    # duplicate rows), but count role incidence only once per canonical role ID.
    for round_number, rows in ((2, round2_rows), (3, round3_rows)):
        distinct_entries = _distinct_role_entries(
            rows, "result", f"Round {round_number}", quarantine_flags
        )
        all_role_ids: set[str] = set()
        flags_by_role: dict[str, set[str]] = defaultdict(set)
        roles_by_flag: dict[str, set[str]] = defaultdict(set)
        unidentified_flag_records = 0
        for row, item in _entries(rows, "result"):
            raw_role_id = str(row.get("agent_id") or "").strip()
            role_id = raw_role_id.upper()
            if role_id:
                all_role_ids.add(role_id)
            raw_flags = item.get("source_reference_integrity_flags") or []
            if not isinstance(raw_flags, (list, tuple)):
                if raw_flags:
                    quarantine_flags.append(
                        f"Round {round_number} {role_id or 'unknown-role'} has malformed "
                        "source_reference_integrity_flags; the original saved payload was retained."
                    )
                continue
            clean_flags = {
                " ".join(flag.split())
                for flag in raw_flags
                if isinstance(flag, str) and flag.strip()
            }
            if not clean_flags:
                continue
            if not role_id:
                unidentified_flag_records += 1
                continue
            flags_by_role[role_id].update(clean_flags)
            for flag in clean_flags:
                roles_by_flag[flag].add(role_id)

        flagged_role_ids = set(flags_by_role)
        if flagged_role_ids:
            total_flags = sum(len(values) for values in flags_by_role.values())
            source_reference_audit_summaries.append(
                f"Round {round_number} source-reference audit: {len(flagged_role_ids)}/"
                f"{len(all_role_ids)} distinct completed roles have {total_flags} "
                "unique saved source-reference integrity finding(s)."
            )
            for flag, role_ids in sorted(roles_by_flag.items()):
                shown_roles = sorted(role_ids)
                role_note = ", ".join(shown_roles[:8])
                if len(shown_roles) > 8:
                    role_note += f", and {len(shown_roles) - 8} more"
                stored_integrity_flags.append(
                    f"Round {round_number} source-reference detail "
                    f"({len(role_ids)} distinct role(s): {role_note}): {flag}"
                )
        if unidentified_flag_records:
            stored_integrity_flags.append(
                f"Round {round_number} has source-reference integrity flags in "
                f"{unidentified_flag_records} completed record(s) without an agent_id; "
                "those findings cannot be attributed to a distinct role."
            )

    # The saved contribution schema has no normalized proposition identifier.
    # The Chair cannot prove that role-level labels address the same proposition,
    # so it must not infer either consensus or no_consensus from their distribution.
    # Keep the positions visible in the attributed history and unresolved notes.
    data["consensus_points"] = []
    has_sg07_synthesis = bool(
        str(data.get("primary_recommendation") or "").strip()
        and (
            str(data.get("clinical_rationale_synthesis") or "").strip()
            or str(data.get("clinical_rationale") or "").strip()
        )
    )
    if not has_sg07_synthesis:
        data["consensus_status"] = "insufficient_information"
        data["chair_conclusion"] = (
            "No treatment recommendation can be made from the supplied case. No proposition-level "
            "consensus or proposition-specific disagreement can be established because the saved "
            "structured contributions do not identify a shared proposition. Recorded role positions "
            "are preserved separately for review."
        )
    else:
        total_r3 = sum(final_counts.values())
        r3_supports = final_counts.get("supports", 0)
        r3_conditional = final_counts.get("conditional", 0)
        if total_r3 > 0:
            if r3_supports == total_r3:
                data["consensus_status"] = "consensus"
            elif r3_supports + r3_conditional > 0:
                data["consensus_status"] = "qualified_consensus"
            else:
                data["consensus_status"] = "no_consensus"
        if not str(data.get("chair_conclusion") or "").strip():
            data["chair_conclusion"] = str(
                data.get("primary_recommendation")
                or data.get("clinical_rationale_synthesis")
                or data.get("clinical_rationale")
                or ""
            ).strip()

    for field, limit in SECTION_LIMITS.items():
        data[field] = _unique(data.get(field) or [], limit)

    # Agreements remain individually attributed and are excluded when their text
    # asserts a case finding not supported by the saved case snapshot.
    data["recorded_agreements"] = build_recorded_agreements(
        round2_rows,
        round3_rows,
        case=case,
        integrity_flags=quarantine_flags,
    )

    # Rebuild R2 stances against each exact server-owned attributed source opinion.
    # These are model-reported role positions, not votes or consensus.
    position_summary, position_integrity = build_source_opinion_position_summary(
        round2_rows, case.case_summary
    )
    quarantine_flags.extend(position_integrity)
    data["source_opinion_position_summary"] = _unique(
        position_summary, SECTION_LIMITS["source_opinion_position_summary"]
    )

    # Rebuild source-opinion review coverage from the saved R3 role records at
    # the final Chair boundary. Earlier reconciliation/model prose is not its source.
    source_review_coverage, source_review_integrity = build_source_opinion_review_coverage(
        round3_rows, case.case_summary
    )
    quarantine_flags.extend(source_review_integrity)
    data["source_opinion_review_coverage"] = _unique(
        source_review_coverage, SECTION_LIMITS["source_opinion_review_coverage"]
    )

    # Reconstruct source-linked challenge entries from the actual saved R2/R3 rows.
    # This makes the final boundary independently reconcile challenges rather than
    # trusting an earlier Chair draft/reconciliation string.
    saved_challenge_items: list[str] = []
    saved_round3_challenge_count = 0
    for round_number, rows in ((2, round2_rows), (3, round3_rows)):
        for row, item in _distinct_role_entries(rows, "result", f"Round {round_number}", quarantine_flags):
            role_id = str(row.get("agent_id") or "unknown-role")
            role_name = str(row.get("agent_name") or "Role")
            safe_challenges = [
                challenge
                for challenge in _safe_role_text_items(
                    case,
                    item,
                    "substantive_challenges",
                    quarantine_flags,
                    f"R{round_number} {role_id} substantive challenge",
                )
                if not is_empty_challenge_placeholder(challenge)
            ]
            if round_number == 3:
                saved_round3_challenge_count += len(safe_challenges)
            for challenge in safe_challenges:
                cleaned = " ".join(challenge.split())
                if len(cleaned) > 260:
                    cleaned = cleaned[:259].rstrip() + "…"
                saved_challenge_items.append(
                    f"Round {round_number} recorded challenge — {role_id} ({role_name}): {cleaned}"
                )
    # Discard model-authored coverage and all earlier derived challenge/position
    # summaries. The final Chair boundary rebuilds these exclusively from saved rows.
    stale_derived_markers = (
        "r3 source-opinion review coverage",
        "r3 source-opinion coverage",
        "source review coverage",
        "no round-3 role saved a substantive_challenges entry",
        "round 2 recorded challenge —",
        "round 3 recorded challenge —",
        "round-3 positions were non-uniform",
        "round-3 positions have no unique modal label",
        "round-3 positions were uniform",
        "no non-uniform position labels were recorded",
        "no proposition-level consensus is established by",
    )
    draft_disagreements = [
        item
        for item in (data.get("unresolved_disagreements") or [])
        if isinstance(item, str)
        and not any(marker in item.casefold() for marker in stale_derived_markers)
    ]

    # Always rebuild a position-distribution/history note, even when genuine
    # disagreements or the zero-challenge disclosure are also present.
    if len(final_counts) > 1:
        distribution = ", ".join(
            f"{count}/{sum(final_counts.values())} {position.replace('_', '-')}"
            for position, count in sorted(final_counts.items())
        )
        highest_count = max(final_counts.values())
        tied_positions = sorted(
            position for position, count in final_counts.items() if count == highest_count
        )
        if len(tied_positions) > 1:
            position_note = (
                "Round-3 positions have no unique modal label because the highest "
                "counts are tied (" + distribution + "). All non-insufficient position "
                "groups are retained; the labels do not by themselves establish opposing treatment views."
            )
        else:
            position_note = (
                "Round-3 positions were non-uniform (" + distribution
                + "); these labels do not by themselves establish opposing treatment views."
            )
    elif len(final_counts) == 1 and any(
        final_counts.get(position)
        for position in ("supports", "opposes", "conditional")
    ):
        distribution = ", ".join(
            f"{count}/{sum(final_counts.values())} {position.replace('_', '-')}"
            for position, count in sorted(final_counts.items())
        )
        position_note = (
            "Round-3 positions were uniform (" + distribution
            + "), but the saved contributions do not establish one shared, "
            "proposition-level educational option. Uniform labels alone do not prove consensus."
        )
    else:
        earlier_variation = any(
            len(counts_by_round[round_number]) > 1
            for round_number in (1, 2)
        )
        if earlier_variation:
            position_note = (
                "Round-3 position labels were uniform, while at least one earlier "
                "round contained differing positions. Earlier role-level variation "
                "is retained in the minority-view history; uniform labels do not "
                "prove that clinical questions are resolved."
            )
        else:
            position_note = (
                "No non-uniform position labels were recorded across the completed "
                "rounds. This absence of recorded label variation is not proof of "
                "clinical unanimity or clinical validity."
            )

    r3_challenge_disclosure = [] if saved_round3_challenge_count else [
        "No Round-3 role saved a substantive_challenges entry; this is a report of the saved records, not evidence that no risks or defects exist."
    ]
    completion_disclosures = [
        disclosure
        for round_number, rows, field in (
            (1, round1_rows, "assessment"),
            (2, round2_rows, "result"),
            (3, round3_rows, "result"),
        )
        for disclosure in _round_completion_disclosures(
            rows, field, round_number, expected_role_ids=expected_role_ids
        )
    ]
    quarantine_flags.extend(completion_disclosures)
    if completion_disclosures:
        # Keep failed/absent contribution accounting in the primary Chair response,
        # not only in a secondary audit/disagreement section.
        completion_text = " ".join(completion_disclosures)
        current_conclusion = str(data.get("chair_conclusion") or "").strip()
        data["chair_conclusion"] = (
            (current_conclusion + " " if current_conclusion else "")
            + "Saved-input completeness: "
            + completion_text
        )
    proposition_consensus_note = (
        "No proposition-level consensus is established by free-text agreement notes; "
        "position labels and repeated wording are not counted as votes."
    )
    data["unresolved_disagreements"] = _unique(
        [
            position_note,
            *completion_disclosures,
            *r3_challenge_disclosure,
            proposition_consensus_note,
            *saved_challenge_items,
            *draft_disagreements,
        ],
        SECTION_LIMITS["unresolved_disagreements"],
    )

    # Challenges are useful only when their case claims pass the same deterministic
    # case-integrity audit applied to role-authored uncertainty and evidence-gap text.
    data["unresolved_disagreements"] = _unique(
        _safe_text_items(
            case,
            data["unresolved_disagreements"],
            "unresolved_disagreement",
            integrity_flags=quarantine_flags,
            source_label="Chair unresolved disagreement",
        ),
        SECTION_LIMITS["unresolved_disagreements"],
    )
    if not data["unresolved_disagreements"]:
        data["unresolved_disagreements"] = [
            "No auditable unresolved-disagreement text was retained. This is not evidence that all clinical questions are resolved.",
            "No proposition-level consensus is established by free-text agreement notes; position labels and repeated wording are not counted as votes.",
        ]

    history = _minority_history(
        round1_rows,
        round2_rows,
        round3_rows,
        case=case,
        integrity_flags=quarantine_flags,
    )
    data["minority_and_dissenting_views"] = history or [
        "No genuine conditional/minority position or position change was identified in the saved rounds. "
        "Stable insufficient-information roles are represented in uncertainty sections, not as dissent."
    ]

    uncertainty_items = list(case.known_unknowns or [])
    missing_items = list(case.known_unknowns or [])
    patient_items = [
        f"Recorded patient goal/preference: {item}"
        for item in (case.patient_goals or [])
    ]
    patient_items.extend(case.social_context or [])
    feasibility_items = list(case.resource_context or [])
    feasibility_items.extend(
        item
        for item in (case.social_context or [])
        if any(
            term in item.casefold()
            for term in ("support", "adher", "access", "transport", "caregiver")
        )
    )
    evidence_items: list[str] = []

    for round_number, rows, field in (
        (1, round1_rows, "assessment"),
        (2, round2_rows, "result"),
        (3, round3_rows, "result"),
    ):
        for row, item in _entries(rows, field):
            role_id = str(row.get("agent_id") or "unknown-role")
            source_label = f"R{round_number} {role_id}"
            role_unknowns = _safe_role_text_items(
                case, item, "unknowns", quarantine_flags, source_label
            )
            role_remaining_unknowns = _safe_role_text_items(
                case, item, "remaining_unknowns", quarantine_flags, source_label
            )
            role_uncertainty_notes = _safe_role_text_items(
                case, item, "uncertainty_notes", quarantine_flags, source_label
            )
            uncertainty_items.extend(role_unknowns)
            uncertainty_items.extend(role_remaining_unknowns)
            uncertainty_items.extend(role_uncertainty_notes)
            missing_items.extend(role_unknowns)
            missing_items.extend(role_remaining_unknowns)
            evidence_items.extend(
                _safe_role_text_items(
                    case, item, "evidence_gaps", quarantine_flags, source_label
                )
            )
            for candidate in role_unknowns + role_remaining_unknowns:
                lowered = candidate.casefold()
                if any(term in lowered for term in ("patient", "family", "preference", "goal", "support")):
                    patient_items.append(candidate)

    safe_chair_uncertainties = _safe_text_items(
        case,
        data.get("major_uncertainties"),
        "major_uncertainty",
        integrity_flags=quarantine_flags,
        source_label="Chair major uncertainty",
    )
    safe_chair_missing = _safe_text_items(
        case,
        data.get("missing_information_before_real_world_review"),
        "missing_information",
        integrity_flags=quarantine_flags,
        source_label="Chair missing-information item",
    )
    data["major_uncertainties"] = _unique(
        [*uncertainty_items, *safe_chair_uncertainties],
        SECTION_LIMITS["major_uncertainties"],
    ) or [
        "No explicit uncertainty item was recorded in the case snapshot or role "
        "contributions; this does not establish that uncertainty is absent."
    ]
    data["missing_information_before_real_world_review"] = _unique(
        [*missing_items, *safe_chair_missing],
        SECTION_LIMITS["missing_information_before_real_world_review"],
    ) or [
        "No specific missing-information item was recorded. Completeness of the "
        "supplied case has not been independently verified."
    ]

    # These sections are reconstructed from structured case fields and safe role
    # unknowns; pre-existing Chair prose is never allowed to replace their sources.
    data["patient_and_family_considerations"] = _unique(
        patient_items,
        SECTION_LIMITS["patient_and_family_considerations"],
    ) or [
        "Patient goals, preferences, and family context were not supplied; none "
        "should be inferred from this simulation."
    ]
    data["feasibility_and_resource_considerations"] = _unique(
        feasibility_items,
        SECTION_LIMITS["feasibility_and_resource_considerations"],
    ) or [
        "No structured resource or access context was supplied; feasibility cannot "
        "be assessed from the saved case."
    ]
    data["governance_and_safeguarding_considerations"] = [
        "Educational simulation only; not a clinical decision or treatment instruction.",
        "Consent, patient preferences, safeguarding, and documentation require qualified review in any real setting.",
        "No real-patient data should be entered into this educational workflow.",
    ]
    evidence_connected = bool(data.get("evidence_retrieval_connected"))
    base_evidence_limitations = (
        [
            "Retrieved medical-library passages were injected for non-exempt roles; all citations remain subject to qualified clinician verification.",
            "Clinical accuracy and guideline concordance have not been evaluated.",
        ]
        if evidence_connected
        else [
            "Evidence retrieval and citation verification are not connected.",
            "Clinical accuracy and guideline concordance have not been evaluated.",
        ]
    )
    data["evidence_limitations"] = _unique(
        [
            *base_evidence_limitations,
            *evidence_items,
        ],
        SECTION_LIMITS["evidence_limitations"],
    )

    round_distribution = "; ".join(
        f"Round {round_number}: {_format_position_counts(counts_by_round[round_number])}"
        for round_number in (1, 2, 3)
    )
    saved_round_highlights = [
        _saved_round_contribution_highlights(
            rows, field, round_number, case, quarantine_flags
        )
        for round_number, rows, field in (
            (1, round1_rows, "assessment"),
            (2, round2_rows, "result"),
            (3, round3_rows, "result"),
        )
    ]
    completion_summary = (
        " Saved-input completeness: " + " ".join(completion_disclosures)
        if completion_disclosures else
        " No missing or failed role rows were identified in the supplied Chair inputs; "
        "this is not proof that upstream data collection was complete."
    )
    data["overall_educational_synthesis"] = (
        f"Recorded position distribution — {round_distribution}. These are role-level labels, not "
        "votes; conditional positions are not recast as support or opposition, and a non-uniform "
        "distribution is not described as unanimous. The following saved-contribution excerpts "
        "are directly attributed to their original round and role; they illustrate recorded "
        "views but are not an exhaustive summary, consensus, verified clinical facts, or "
        "treatment recommendations. "
        + " ".join(saved_round_highlights)
        + completion_summary
        + (
            " Local medical-library evidence retrieval was connected; clinical accuracy requires qualified clinician review."
            if data.get("evidence_retrieval_connected", True)
            else " Evidence retrieval is not connected, and clinical accuracy was not evaluated."
        )
    )
    data["chair_reflection"] = (
        "This Chair record is reconciled against the saved Round-1, Round-2, and Round-3 "
        "contributions so that counts and minority positions remain traceable. Unsupported "
        "role-authored assertions are withheld from the Chair view and retained in the "
        "source contribution/audit history. This is a structural educational synthesis only; "
        "it does not validate clinical correctness, guideline concordance, or evidence quality."
    )

    data["case_data_integrity_flags"] = _unique(
        [
            *source_reference_audit_summaries,
            *quarantine_flags,
            *stored_integrity_flags,
        ],
        SECTION_LIMITS["case_data_integrity_flags"],
    ) or [
        "No case-data integrity flags were recorded in completed role contributions by the deterministic checks that ran. "
        "These checks are limited in scope and do not establish the absence of unsupported claims; manual review remains necessary."
    ]

    def _clean_html_breaks(value: Any) -> Any:
        if isinstance(value, str):
            return re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
        if isinstance(value, list):
            return [_clean_html_breaks(item) for item in value]
        if isinstance(value, dict):
            return {k: _clean_html_breaks(v) for k, v in value.items()}
        return value

    for text_field in (
        "chair_conclusion",
        "primary_recommendation",
        "clinical_rationale",
        "clinical_rationale_synthesis",
        "overall_educational_synthesis",
        "chair_reflection",
        "summary_cards",
        "dissenting_views",
        "dissenting_alternative_views",
        "resolved_red_flags",
        "follow_up_plan",
        "follow_up_plan_next_steps",
    ):
        if text_field in data and data[text_field] is not None:
            data[text_field] = _clean_html_breaks(data[text_field])

    if isinstance(data.get("summary_cards"), dict):
        for card_key in ("radiation_plan", "systemic_therapy", "surgical_plan"):
            if data["summary_cards"].get(card_key):
                data["summary_cards"][card_key] = polish_summary_card(data["summary_cards"][card_key], 580)

    validate_consensus_points(data)
    return FinalMDTReport.model_validate(data)


def polish_summary_card(text: Any, limit: int = 580) -> str:
    """Strip raw [source_id: ...] tags, normalize <br>, and truncate cleanly at a sentence boundary."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*\[source_id:[^\]]*\]", "", s, flags=re.IGNORECASE)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([.,;!?])", r"\1", s).strip()
    if len(s) <= limit:
        return s
    window = s[:limit]
    last_end = -1
    for match in re.finditer(r"[.!?](?=\s|$)", window):
        last_end = match.end()
    if last_end >= max(60, limit // 3):
        return window[:last_end].rstrip()
    last_space = window.rfind(" ")
    if last_space >= 40:
        trimmed = window[:last_space].rstrip(" ,;:-")
        return trimmed + ("." if trimmed and trimmed[-1] not in ".!?" else "")
    return window.rstrip()
