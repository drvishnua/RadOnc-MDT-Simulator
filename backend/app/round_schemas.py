"""Schemas for MDT debate, adversarial review, and chair synthesis."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas import StrictModel


Position = Literal["supports", "opposes", "conditional", "insufficient_information"]
StanceStatus = Literal["initial", "refined", "concur", "dissent"]


class ResolvedRedFlag(StrictModel):
    agent_id: str = Field(min_length=2, max_length=32)
    issue: str = Field(min_length=2, max_length=500)
    resolution: str = Field(min_length=2, max_length=700)


class ChairSummaryCards(StrictModel):
    radiation_plan: str = Field(default="", max_length=600)
    systemic_therapy: str = Field(default="", max_length=600)
    surgical_plan: str = Field(default="", max_length=600)
    consensus_percent: int = Field(default=0, ge=0, le=100)


class RtPrescriptionOarRow(StrictModel):
    target_or_oar: str = Field(min_length=1, max_length=160)
    entry_type: Literal["target", "oar"] = "target"
    dose_or_constraint: str = Field(min_length=1, max_length=160)
    fractionation_or_metric: str = Field(default="", max_length=160)
    technique_or_guideline: str = Field(default="", max_length=160)
    clinical_note: str = Field(default="", max_length=400)


class StructuredDissentItem(StrictModel):
    dissenting_roles: list[str] = Field(default_factory=list, max_length=12)
    core_clinical_disagreement: str = Field(min_length=2, max_length=600)
    evidence_or_safety_basis: str = Field(default="", max_length=500)
    resolution_or_clinical_trigger: str = Field(default="", max_length=500)


class CitationAuditScorecard(StrictModel):
    total_citations_detected: int = Field(default=0, ge=0)
    verified_count: int = Field(default=0, ge=0)
    unverified_count: int = Field(default=0, ge=0)
    verification_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    verified_ids: list[str] = Field(default_factory=list, max_length=100)
    flagged_ids: list[str] = Field(default_factory=list, max_length=100)
    audit_status: Literal["verified", "partial", "flagged", "none"] = "none"


class RoundTextRepairItem(StrictModel):
    """One server-selected narrative field to repair after a clinical-integrity flag."""

    field_path: str = Field(min_length=1, max_length=160)
    replacement_text: str = Field(min_length=20, max_length=1600)


class RoundTextRepairDraft(StrictModel):
    """A bounded repair response; the server validates exact path coverage."""

    replacements: list[RoundTextRepairItem] = Field(max_length=12)


class RoundContributionDraft(StrictModel):
    position: Position
    provisional_conclusion: str = Field(min_length=20, max_length=900)
    response_to_other_perspectives: str = Field(min_length=20, max_length=1600)
    agreements: list[str] = Field(default_factory=list, max_length=8)
    substantive_challenges: list[str] = Field(default_factory=list, max_length=8)
    position_changes: list[str] = Field(default_factory=list, max_length=5)
    remaining_unknowns: list[str] = Field(default_factory=list, max_length=8)
    risk_flags: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0.0, le=1.0)
    spoken_statement: str = Field(default="", max_length=4200)
    simplified_conclusion: str = Field(default="", max_length=900)
    citations: list[str] = Field(default_factory=list, max_length=15)
    red_flag: bool = False
    red_flag_reason: str | None = Field(default=None, max_length=500)
    stance_status: StanceStatus = "refined"


class Round2SourceOpinionResponseDraft(StrictModel):
    source_id: str = Field(min_length=8, max_length=100)
    position_on_source_opinion: Literal[
        "supports", "opposes", "conditional", "insufficient_information"
    ] | None = Field(
        default=None,
        description=(
            "The role's model-reported position on this exact server-identified attributed opinion. "
            "This is not the original source author's position, an endorsement, a vote, or a clinical "
            "determination. Use conditional when the role's view depends on prerequisites stated in "
            "analysis; those prerequisites remain unknown unless the supplied case explicitly confirms them. "
            "Use insufficient_information when no defensible stance can be stated."
        ),
    )
    analysis: str = Field(
        min_length=20,
        max_length=700,
        description=(
            "Address this attributed opinion separately. Retain its distinct option and every "
            "stated prerequisite, then explain how it relates to your own R1 position and the "
            "selected peer views. Missing prerequisites remain unknown; do not imply suitability."
        ),
    )
    comparison: str = Field(
        min_length=10,
        max_length=400,
        description="Concise comparison with the role's own R1 position and the selected R1 peers.",
    )


class Round2ContributionDraft(RoundContributionDraft):
    # Required even when empty: models must explicitly return [] when no attributed opinions exist.
    source_opinion_responses: list[Round2SourceOpinionResponseDraft] = Field(max_length=4)


class Round2SourceOpinionResponsesRepairDraft(StrictModel):
    # Used only to ask the model for server-identified opinion records omitted from its first R2 response.
    source_opinion_responses: list[Round2SourceOpinionResponseDraft] = Field(max_length=4)


class Round2SourceOpinionResponse(Round2SourceOpinionResponseDraft):
    source_excerpt: str = Field(
        default="",
        max_length=400,
        description="Exact case-summary excerpt bound by the server using source_id; never model-authored.",
    )


class SourceOpinionReview(StrictModel):
    # Keep model-authored content parseable even when its provenance is incomplete.
    # Semantic requirements are checked deterministically after parsing and persisted
    # as source_reference_integrity_flags; a weak review must not erase the whole role.
    source_id: str = Field(min_length=8, max_length=100)
    opinion_label: str = Field(default="", max_length=120)
    source_excerpt: str = Field(
        default="",
        max_length=400,
        description=(
            "Server-bound exact contiguous excerpt from the original case_summary. The server "
            "attaches this immutable source text using source_id after model output validation; "
            "it is not model-authored."
        ),
    )
    option_status: Literal["preserved", "partly_preserved", "omitted", "unclear"] = Field(
        description=(
            "Representation fidelity only: whether the attributed option is faithfully retained "
            "in the actual supplied Round-2 contribution text. This does not assess clinical "
            "appropriateness, eligibility, or whether case prerequisites are fulfilled. A conditional "
            "option remains represented when its option and conditional wording are retained, even "
            "if the required MRI, staging, fitness, or other case information is missing. If Round 2 "
            "names the option and then says it cannot be assessed, selected, or acted on until a "
            "prerequisite is known, the option is still preserved in the text; do not label it omitted "
            "solely because it is not actionable. Use omitted only when supplied Round-2 text itself "
            "drops or materially distorts the option; use unclear when the supplied material is "
            "insufficient to assess."
        )
    )
    conditions_status: Literal["preserved", "partly_preserved", "omitted", "unclear"] = Field(
        description=(
            "Representation fidelity only: whether the prerequisite/condition attached to the "
            "attributed opinion is faithfully retained in the actual supplied Round-2 text. Do not "
            "confuse representation with fulfilment: an unknown or unmet clinical prerequisite is "
            "not an omission if Round 2 retains the condition, even when the peer says the option "
            "cannot yet be assessed or acted on. Use omitted only when the supplied Round-2 text "
            "itself drops or materially changes the condition."
        )
    )
    review_basis: str = Field(
        default="",
        max_length=600,
        description=(
            "Explain the comparison between the attributed source opinion and the supplied Round-2 "
            "text. Separate representation fidelity from missing/unfulfilled case prerequisites; "
            "do not infer clinical appropriateness."
        ),
    )
    source_reference_ids: list[str] = Field(default_factory=list, max_length=8)
    evidence_peer_id: str = Field(default="", max_length=100)
    model_reported_evidence_peer_id: str = Field(
        default="",
        max_length=100,
        description="Original model-authored evidence peer ID retained for audit; do not author this field.",
    )
    evidence_peer_selection_method: Literal[
        "model_reported",
        "server_bound_review_basis_reference",
        "server_bound_structured_source_reference",
        "missing",
        "invalid",
    ] = Field(
        default="missing",
        description="Server-computed peer selection provenance. Structured source_reference_ids or review_basis references are selection hints only; the peer must be in the actual supplied-peer allowlist and its exact source-specific excerpt must still be independently bound.",
    )
    evidence_excerpt: str = Field(default="", max_length=180)
    model_reported_evidence_excerpt: str = Field(default="", max_length=180, description="Original model-authored quote retained for audit; the server binds evidence_excerpt to supplied peer text.")
    evidence_excerpt_binding_method: Literal["exact_model_quote", "server_bound_contiguous_match", "server_selected_source_match", "missing", "invalid"] = Field(default="missing", description="Server-computed excerpt binding method. server_selected_source_match means the server selected an exact contiguous passage from the chosen peer's unique structured response for the same CASE source ID; it does not validate semantic interpretation or clinical correctness.")
    evidence_validation_status: Literal["verified", "invalid", "missing"] = Field(
        default="missing",
        description="Server-computed result of checking evidence_peer_id and evidence_excerpt against the exact R2 peer material supplied to this role. Model-authored values are ignored.",
    )
    model_reported_option_status: str = Field(
        default="",
        max_length=40,
        description="Server-preserved original model label for audit; do not author this field.",
    )
    model_reported_conditions_status: str = Field(
        default="",
        max_length=40,
        description="Server-preserved original model label for audit; do not author this field.",
    )
    model_reported_source_reference_ids: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Server-preserved original model references for audit; do not author this field.",
    )
    challenge: str = Field(
        default="",
        max_length=700,
        description=(
            "Source-linked challenge only when supplied Round-2 text actually omits, weakens, "
            "conflates, or materially distorts the attributed option or condition. Do not create "
            "a challenge solely because a clinical prerequisite is missing or unknown in the case."
        ),
    )


class AdversarialSourceOpinionReviewsRepairDraft(StrictModel):
    # Used only for missing entries in the server-identified R3 review register.
    source_opinion_reviews: list[SourceOpinionReview] = Field(max_length=4)


class AdversarialContributionDraft(RoundContributionDraft):
    # Required even when empty: absence of review data must be explicit in R3.
    source_opinion_reviews: list[SourceOpinionReview] = Field(max_length=4)


class RoundContribution(StrictModel):
    agent_id: str = Field(pattern=r"^[A-Z]{2}-[0-9]{2}$")
    round_number: Literal[2, 3]
    position: Position
    provisional_conclusion: str = Field(min_length=20, max_length=900)
    # Saved R2 text may include the server-bound source opinion register appended
    # after the model-authored narrative; R3 remains model-authored and shorter.
    response_to_other_perspectives: str = Field(min_length=20, max_length=4200)
    agreements: list[str] = Field(default_factory=list, max_length=8)
    substantive_challenges: list[str] = Field(default_factory=list, max_length=8)
    source_opinion_responses: list[Round2SourceOpinionResponse] = Field(default_factory=list, max_length=4)
    source_opinion_reviews: list[SourceOpinionReview] = Field(default_factory=list, max_length=4)
    model_reported_source_opinion_reviews: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=4,
        description="Server-preserved raw model reviews excluded from canonical reviews when no server-owned case-opinion register exists; unverified and not for Chair consensus.",
    )
    model_reported_substantive_challenges: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Server-preserved raw model challenge list before exact placeholder filtering; not a verified finding.",
    )
    model_reported_source_review_challenges: list[dict[str, str]] = Field(
        default_factory=list,
        max_length=4,
        description="Server-preserved raw model source-review challenge values by CASE source ID before exact placeholder filtering.",
    )
    source_opinion_repair_attempted: bool = False
    source_opinion_repair_status: Literal["not_needed", "completed", "incomplete", "failed"] = "not_needed"
    source_opinion_repaired_ids: list[str] = Field(default_factory=list, max_length=4)
    # One narrowly scoped correction may touch only text fields selected by the
    # deterministic prerequisite audit. Original and proposed text remain auditable.
    integrity_repair_attempted: bool = False
    integrity_repair_status: Literal["not_needed", "completed", "blocked", "failed"] = "not_needed"
    integrity_repair_original_text: dict[str, str] = Field(default_factory=dict, max_length=12)
    integrity_repair_proposed_text: dict[str, str] = Field(default_factory=dict, max_length=12)
    integrity_repair_original_flags: list[str] = Field(default_factory=list, max_length=20)
    integrity_repair_applied_paths: list[str] = Field(default_factory=list, max_length=12)
    integrity_repair_flags: list[str] = Field(default_factory=list, max_length=20)
    position_changes: list[str] = Field(default_factory=list, max_length=5)
    remaining_unknowns: list[str] = Field(default_factory=list, max_length=8)
    risk_flags: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0.0, le=1.0)
    case_data_integrity_flags: list[str] = Field(default_factory=list, max_length=20)
    # Deterministic orchestration metadata: exact peer records supplied to this role.
    source_peer_ids: list[str] = Field(default_factory=list, max_length=15)
    # Generated round-qualified references are audited against the actual prompt inputs.
    source_reference_integrity_flags: list[str] = Field(default_factory=list, max_length=20)
    spoken_statement: str = Field(default="", max_length=4200)
    simplified_conclusion: str = Field(default="", max_length=900)
    citations: list[str] = Field(default_factory=list, max_length=15)
    red_flag: bool = False
    red_flag_reason: str | None = Field(default=None, max_length=500)
    stance_status: StanceStatus = "refined"
    safety_boundary: Literal["educational_simulation_only"] = "educational_simulation_only"
    not_a_treatment_instruction: Literal[True] = True

    @model_validator(mode="after")
    def _sync_4stage_fields(self) -> "RoundContribution":
        if not self.spoken_statement.strip():
            self.spoken_statement = (self.response_to_other_perspectives or self.provisional_conclusion).strip()[:4200]
        if not self.simplified_conclusion.strip():
            self.simplified_conclusion = self.provisional_conclusion.strip()[:900]
        if self.red_flag and not (self.red_flag_reason and self.red_flag_reason.strip()) and self.risk_flags:
            self.red_flag_reason = self.risk_flags[0][:500]
        return self


class FinalReportDraft(StrictModel):
    report_title: str = Field(min_length=5, max_length=180)
    consensus_status: Literal["consensus", "qualified_consensus", "no_consensus", "insufficient_information"]
    chair_conclusion: str = Field(min_length=30, max_length=1500)
    overall_educational_synthesis: str = Field(min_length=50, max_length=5000)
    consensus_points: list[str] = Field(default_factory=list, max_length=15)
    unresolved_disagreements: list[str] = Field(default_factory=list, max_length=15)
    minority_and_dissenting_views: list[str] = Field(default_factory=list, max_length=15)
    major_uncertainties: list[str] = Field(default_factory=list, max_length=20)
    missing_information_before_real_world_review: list[str] = Field(default_factory=list, max_length=20)
    patient_and_family_considerations: list[str] = Field(default_factory=list, max_length=15)
    feasibility_and_resource_considerations: list[str] = Field(default_factory=list, max_length=15)
    governance_and_safeguarding_considerations: list[str] = Field(default_factory=list, max_length=15)
    evidence_limitations: list[str] = Field(default_factory=list, max_length=15)
    chair_reflection: str = Field(min_length=30, max_length=1800)
    primary_recommendation: str = Field(default="", max_length=2500)
    clinical_rationale: str = Field(default="", max_length=4000)
    clinical_rationale_synthesis: str = Field(default="", max_length=4000)
    specialty_weighting: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    dissenting_views: list[str] = Field(default_factory=list, max_length=20)
    dissenting_alternative_views: list[str] = Field(default_factory=list, max_length=20)
    resolved_red_flags: list[ResolvedRedFlag] = Field(default_factory=list, max_length=40)
    follow_up_plan: list[str] = Field(default_factory=list, max_length=20)
    follow_up_plan_next_steps: list[str] = Field(default_factory=list, max_length=20)
    summary_cards: ChairSummaryCards | None = None
    rt_prescription_and_oar_table: list[RtPrescriptionOarRow] = Field(default_factory=list, max_length=25)
    structured_dissent_report: list[StructuredDissentItem] = Field(default_factory=list, max_length=20)


class FinalMDTReport(StrictModel):
    run_id: str
    round_number: Literal[4] = 4
    report_title: str
    consensus_status: Literal["consensus", "qualified_consensus", "no_consensus", "insufficient_information"]
    chair_conclusion: str
    overall_educational_synthesis: str
    consensus_points: list[str]
    recorded_agreements: list[str] = Field(default_factory=list, max_length=120)
    source_opinion_review_coverage: list[str] = Field(default_factory=list, max_length=15)
    source_opinion_position_summary: list[str] = Field(default_factory=list, max_length=4)
    unresolved_disagreements: list[str]
    minority_and_dissenting_views: list[str]
    major_uncertainties: list[str]
    missing_information_before_real_world_review: list[str]
    patient_and_family_considerations: list[str]
    feasibility_and_resource_considerations: list[str]
    governance_and_safeguarding_considerations: list[str]
    evidence_limitations: list[str]
    chair_reflection: str
    primary_recommendation: str = Field(default="", max_length=2500)
    clinical_rationale: str = Field(default="", max_length=4000)
    clinical_rationale_synthesis: str = Field(default="", max_length=4000)
    specialty_weighting: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    dissenting_views: list[str] = Field(default_factory=list, max_length=20)
    dissenting_alternative_views: list[str] = Field(default_factory=list, max_length=20)
    resolved_red_flags: list[ResolvedRedFlag] = Field(default_factory=list, max_length=40)
    follow_up_plan: list[str] = Field(default_factory=list, max_length=20)
    follow_up_plan_next_steps: list[str] = Field(default_factory=list, max_length=20)
    summary_cards: ChairSummaryCards | None = None
    rt_prescription_and_oar_table: list[RtPrescriptionOarRow] = Field(default_factory=list, max_length=25)
    structured_dissent_report: list[StructuredDissentItem] = Field(default_factory=list, max_length=20)
    citation_audit_scorecard: CitationAuditScorecard | None = None
    case_data_integrity_flags: list[str] = Field(default_factory=list, max_length=20)
    evidence_retrieval_connected: bool = True
    safety_boundary: Literal["educational_simulation_only"] = "educational_simulation_only"
    not_a_treatment_instruction: Literal[True] = True

    @model_validator(mode="before")
    @classmethod
    def _reconcile_evidence_retrieval_connected(cls, data: Any) -> Any:
        if isinstance(data, dict):
            limitations = data.get("evidence_limitations") or []
            if any(
                "evidence retrieval is not connected" in str(x).lower()
                or "no evidence retrieval is connected" in str(x).lower()
                for x in limitations
            ):
                if data.get("evidence_retrieval_connected") is None or "evidence_retrieval_connected" not in data:
                    data = dict(data)
                    data["evidence_retrieval_connected"] = False
        return data
