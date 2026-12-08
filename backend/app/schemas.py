"""Strict request and response schemas for educational MDT training cases."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.clinical_fields import CLINICAL_FIELD_REGISTRY, DataState

AgentIdStr = Annotated[str, Field(pattern=r"^[A-Z]{2}-[0-9]{2}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClinicalFieldProvenance(StrictModel):
    """Source metadata for one supplied clinical field value or explicit state."""

    source_type: Literal[
        "CASE_SUMMARY",
        "STRUCTURED_CASE_INPUT",
        "PATIENT_REPORT",
        "FAMILY_REPORT",
        "PATHOLOGY_REPORT",
        "IMAGING_REPORT",
        "INVESTIGATION_REPORT",
        "CLINICIAN_NOTE",
        "MEDICAL_RECORD",
        "OTHER",
    ]
    source_reference: str = Field(min_length=1, max_length=300)
    source_excerpt: str = Field(min_length=1, max_length=100000)
    verification_status: Literal["user_supplied_not_independently_verified"] = "user_supplied_not_independently_verified"
    observed_at: datetime | None = None
    recorded_at: datetime | None = None
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def verify_source_hash(self) -> "ClinicalFieldProvenance":
        if self.source_sha256:
            actual = hashlib.sha256(self.source_excerpt.encode("utf-8")).hexdigest()
            if actual != self.source_sha256:
                raise ValueError("source_sha256 does not match the preserved source_excerpt.")
        return self


class ClinicalFieldConflict(StrictModel):
    """One source-specific value retained when two or more sources disagree."""

    raw_value: Any
    provenance: ClinicalFieldProvenance


class InvestigationRecord(StrictModel):
    """Typed investigation record; missing results are never treated as normal."""

    investigation_name: str = Field(min_length=1, max_length=160)
    result_summary: str | None = Field(default=None, max_length=4000)
    status: Literal["COMPLETED", "PENDING", "NOT_AVAILABLE", "DECLINED"] = "COMPLETED"
    performed_on: date | None = None
    reported_on: date | None = None
    source_reference: str | None = Field(default=None, max_length=300)
    source_excerpt: str | None = Field(default=None, max_length=100000)


class StagingUserResolution(StrictModel):
    """Explicit Page 3 STG-00 discrepancy resolution persisted into the run/case snapshot."""

    action: Literal["accepted_derived", "kept_provided_override", "edited_case"] | None = None
    override_reason: str | None = Field(default=None, max_length=500)
    resolved_at: str | None = Field(default=None, max_length=64)


class SyntheticCase(StrictModel):
    """De-identified clinical case payload passed to specialist agents.

    Flat fields remain backward-compatible. The v2 state/provenance maps add
    explicit epistemic status without rewriting the original structured values.
    """

    scenario_title: str = Field(min_length=3, max_length=160)
    case_summary: str = Field(min_length=10, max_length=12000)
    age_years: int | None = Field(default=None, ge=0, le=120)
    sex_at_birth: str | None = Field(default=None, max_length=40)
    primary_site: str | None = Field(default=None, max_length=160)
    anatomical_subsite: str | None = Field(default=None, max_length=160)
    laterality: Literal["LEFT", "RIGHT", "BILATERAL", "MIDLINE", "NOT_LATERALIZED"] | None = None
    histology: str | None = Field(default=None, max_length=160)
    histological_grade: str | None = Field(default=None, max_length=80)
    clinical_t_stage: str | None = Field(default=None, max_length=40)
    clinical_n_stage: str | None = Field(default=None, max_length=40)
    clinical_m_stage: str | None = Field(default=None, max_length=40)
    pathological_t_stage: str | None = Field(default=None, max_length=40)
    pathological_n_stage: str | None = Field(default=None, max_length=40)
    pathological_m_stage: str | None = Field(default=None, max_length=40)
    stage_group: str | None = Field(default=None, max_length=80)
    clinical_stage_group: str | None = Field(default=None, max_length=80)
    pathological_stage_group: str | None = Field(default=None, max_length=80)
    staging_system: str | None = Field(default=None, max_length=120)
    staging_edition: str | None = Field(default=None, max_length=80)
    verified_stage: str | None = Field(default=None, max_length=160)
    verified_prognostic_stage: str | None = Field(default=None, max_length=160)
    staging_resolution: StagingUserResolution | None = None
    performance_status: str | None = Field(default=None, max_length=80)
    performance_status_scale: str | None = Field(default=None, max_length=80)
    diagnosis_date: date | None = None
    pathology_summary: str | None = Field(default=None, max_length=6000)
    imaging_summary: str | None = Field(default=None, max_length=6000)
    current_medications: list[str] = Field(default_factory=list, max_length=40)
    known_allergies: list[str] = Field(default_factory=list, max_length=40)
    relevant_investigations: list[str] = Field(default_factory=list, max_length=60)
    investigation_records: list[InvestigationRecord] = Field(default_factory=list, max_length=60)
    relevant_comorbidities: list[str] = Field(default_factory=list, max_length=30)
    prior_treatment: list[str] = Field(default_factory=list, max_length=30)
    family_history: list[str] = Field(default_factory=list, max_length=40)
    family_caregiver_context: list[str] = Field(default_factory=list, max_length=30)
    patient_goals: list[str] = Field(default_factory=list, max_length=30)
    patient_preferences: list[str] = Field(default_factory=list, max_length=30)
    patient_willingness: str | None = Field(default=None, max_length=1000)
    patient_consent_status: Literal["NOT_ASKED", "PENDING", "GIVEN", "DECLINED", "WITHDRAWN"] | None = None
    social_context: list[str] = Field(default_factory=list, max_length=30)
    resource_context: list[str] = Field(default_factory=list, max_length=30)
    unavailable_resources: list[str] = Field(default_factory=list, max_length=40)
    known_unknowns: list[str] = Field(default_factory=list, max_length=40)

    # Metadata maps are intentionally not registry fields: they describe the
    # epistemic state and lineage of the clinical values above.
    clinical_field_states: dict[str, DataState] = Field(default_factory=dict)
    clinical_field_provenance: dict[str, list[ClinicalFieldProvenance]] = Field(default_factory=dict)
    clinical_field_conflicts: dict[str, list[ClinicalFieldConflict]] = Field(default_factory=dict)

    @field_validator(
        "relevant_comorbidities",
        "prior_treatment",
        "patient_goals",
        "patient_preferences",
        "family_history",
        "family_caregiver_context",
        "social_context",
        "resource_context",
        "unavailable_resources",
        "known_unknowns",
        "current_medications",
        "known_allergies",
        "relevant_investigations",
    )
    @classmethod
    def reject_blank_list_items(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values]
        if any(not item for item in cleaned):
            raise ValueError("List items must not be blank.")
        return cleaned

    @model_validator(mode="after")
    def validate_clinical_field_metadata(self) -> "SyntheticCase":
        known_fields = set(CLINICAL_FIELD_REGISTRY)
        metadata_maps = (
            ("clinical_field_states", self.clinical_field_states),
            ("clinical_field_provenance", self.clinical_field_provenance),
            ("clinical_field_conflicts", self.clinical_field_conflicts),
        )
        for map_name, entries in metadata_maps:
            unknown = sorted(set(entries) - known_fields)
            if unknown:
                raise ValueError(f"{map_name} contains unknown canonical field ID(s): {', '.join(unknown)}")

        def has_value(value: Any) -> bool:
            if value is None or value == "":
                return False
            if isinstance(value, (list, tuple, dict)):
                return bool(value)
            return True

        for field_id, state in self.clinical_field_states.items():
            definition = CLINICAL_FIELD_REGISTRY[field_id]
            if state not in definition.allowed_states:
                raise ValueError(f"{field_id} does not allow clinical data state {state!r}.")
            value_present = has_value(getattr(self, field_id))
            sources = self.clinical_field_provenance.get(field_id, [])
            conflicts = self.clinical_field_conflicts.get(field_id, [])

            if state == "PRESENT" and not value_present:
                raise ValueError(f"{field_id} cannot be PRESENT without a supplied value.")
            if state == "CONFIRMED_ABSENT":
                if value_present:
                    raise ValueError(f"{field_id} cannot carry a positive value while marked CONFIRMED_ABSENT.")
                if not sources or not any(source.source_excerpt.strip() for source in sources):
                    raise ValueError(f"{field_id} CONFIRMED_ABSENT requires explicit source provenance.")
            if state in {"UNKNOWN", "NOT_REPORTED", "NOT_ASSESSED", "PENDING", "DECLINED", "NOT_APPLICABLE"} and value_present:
                raise ValueError(f"{field_id} cannot carry a supplied value while marked {state}.")
            if state == "CONFLICTING":
                if len(conflicts) < 2:
                    raise ValueError(f"{field_id} CONFLICTING requires at least two source-specific conflict values.")
                distinct = {
                    json.dumps(item.raw_value, ensure_ascii=False, sort_keys=True, default=str)
                    for item in conflicts
                }
                if len(distinct) < 2:
                    raise ValueError(f"{field_id} CONFLICTING requires at least two distinct raw values.")

        for field_id, conflicts in self.clinical_field_conflicts.items():
            if self.clinical_field_states.get(field_id) != "CONFLICTING":
                raise ValueError(f"{field_id} conflict values require clinical_field_states[{field_id!r}]='CONFLICTING'.")
            if len(conflicts) < 2:
                raise ValueError(f"{field_id} requires at least two conflict values.")

        # Persist a minimal, hash-bound provenance record for every supplied
        # value that lacks an explicit source reference. It identifies the
        # actual request field as its source and explicitly does NOT claim
        # independent document verification.
        provenance = dict(self.clinical_field_provenance)
        serialised_values = self.model_dump(mode="json", exclude_none=True)
        for field_id in CLINICAL_FIELD_REGISTRY:
            value = getattr(self, field_id)
            state = self.clinical_field_states.get(
                field_id,
                "PRESENT" if value is not None and value != "" and (not isinstance(value, list) or bool(value)) else "NOT_REPORTED",
            )
            if field_id in provenance or state not in {"PRESENT", "INVALID"}:
                continue
            if value is None or value == "" or (isinstance(value, list) and not value):
                continue
            serialised = serialised_values.get(field_id)
            excerpt = serialised if isinstance(serialised, str) else json.dumps(
                serialised, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            source_excerpt = excerpt
            source_hash = hashlib.sha256(source_excerpt.encode("utf-8")).hexdigest()
            provenance[field_id] = [
                ClinicalFieldProvenance(
                    source_type="CASE_SUMMARY" if field_id == "case_summary" else "STRUCTURED_CASE_INPUT",
                    source_reference=f"SyntheticCase.{field_id}",
                    source_excerpt=source_excerpt,
                    source_sha256=source_hash,
                    verification_status="user_supplied_not_independently_verified",
                )
            ]
        self.clinical_field_provenance = provenance

        return self


class PatientRegistrationRequest(StrictModel):
    """Registry identity plus a separate de-identified clinical case."""

    patient_name: str = Field(min_length=2, max_length=120)
    case: SyntheticCase


class PatientCaseUpdateRequest(StrictModel):
    """Update registry identity and append a de-identified clinical case version."""

    patient_name: str = Field(min_length=2, max_length=120)
    case: SyntheticCase


class CaseValidationResult(StrictModel):
    valid: bool
    mode: str = "fictional_educational_case"
    warnings: list[str] = Field(default_factory=list)
    note: str = (
        "Schema validation only. This is not clinical validation or a treatment recommendation."
    )


class AgentAssessmentRequest(StrictModel):
    case: SyntheticCase
    round_number: int = Field(default=1, ge=1, le=4)


class BatchRunRequest(StrictModel):
    case: SyntheticCase


class PatientRunRequest(StrictModel):
    """Start a simulation from an already-saved immutable patient case version."""

    case_version_id: str = Field(
        min_length=36,
        max_length=36,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$",
    )
    full_simulation: bool = Field(default=False)
    batch_concurrency: int = Field(default=4, ge=1, le=6)
    pause_between_rounds: bool = Field(default=False)
    selected_agent_ids: list[AgentIdStr] | None = Field(default=None, min_length=1, max_length=60)


class SelectedAgentsRequest(StrictModel):
    """Strict list of agent IDs for selective execution in a simulation round."""

    agent_ids: list[AgentIdStr] = Field(min_length=1, max_length=60)


class CaseIntakeScreenRequest(StrictModel):
    """Deterministic screening request; accepts flexible shorthand keys and normalizes into SyntheticCase."""

    case: SyntheticCase
    declined_domains: list[str] = Field(default_factory=list, max_length=6)
    use_llm_questions: bool = True

    @model_validator(mode="before")
    @classmethod
    def _normalize_flexible_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        declined = data.get("declined_domains", [])
        use_llm_q = data.get("use_llm_questions", True)
        raw_case = data.get("case") if isinstance(data.get("case"), dict) else {
            k: v for k, v in data.items() if k not in ("declined_domains", "use_llm_questions")
        }
        if not isinstance(raw_case, dict):
            return data
        c = dict(raw_case)
        alias_map = {
            "t_stage": "clinical_t_stage",
            "n_stage": "clinical_n_stage",
            "m_stage": "clinical_m_stage",
            "comorbidities": "relevant_comorbidities",
            "staging_imaging": "imaging_summary",
            "personal_history": "social_context",
        }
        for old_k, new_k in alias_map.items():
            if old_k in c and new_k not in c:
                c[new_k] = c.pop(old_k)
        diag = str(c.pop("diagnosis", "") or "").strip()
        site = str(c.get("primary_site") or "").strip()
        if not str(c.get("scenario_title") or "").strip():
            c["scenario_title"] = diag or (f"{site} MDT Case" if site else "Pre-MDT Case")
        if len(str(c.get("case_summary") or "").strip()) < 10:
            parts = [p for p in (diag, site, str(c.get("histology") or "").strip(), str(c.get("clinical_t_stage") or "").strip(), str(c.get("clinical_n_stage") or "").strip(), str(c.get("clinical_m_stage") or "").strip()) if p]
            summary = " ".join(parts).strip()
            c["case_summary"] = summary if len(summary) >= 10 else f"Pre-MDT intake case: {c['scenario_title']}."
        for list_k in ("relevant_comorbidities", "prior_treatment", "patient_goals", "social_context", "relevant_investigations"):
            if isinstance(c.get(list_k), str):
                c[list_k] = [s.strip() for s in c[list_k].replace("\n", ",").split(",") if s.strip()]
        return {"case": c, "declined_domains": declined, "use_llm_questions": bool(use_llm_q)}


class IntakeSessionCreateRequest(StrictModel):
    """Create a new auditable pre-MDT intake session."""

    case: SyntheticCase


class IntakeEventRequest(StrictModel):
    """Append one answer, correction or declined-domain event."""

    event_type: str = Field(min_length=1, max_length=64)
    field_id: str | None = Field(default=None, max_length=80)
    value: object | None = None
    domain: str | None = Field(default=None, max_length=80)
    source_text: str | None = Field(default=None, max_length=4000)


class IntakeAcceptRequest(StrictModel):
    """Explicit user confirmation to accept an incomplete intake."""

    confirmed: bool = False


class IntakePromoteRequest(StrictModel):
    """Promote an accepted intake to a fictional patient registry record/version."""

    patient_name: str = Field(min_length=2, max_length=120)
    patient_id: str | None = Field(default=None, min_length=36, max_length=36, pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")
    existing_patient_id: str | None = Field(default=None, min_length=36, max_length=36, pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")


class IntakeParseRequest(StrictModel):
    """Parse unstructured clinical text into structured intake fields, PHI alerts, and safety flags."""

    raw_text: str = Field(min_length=1, max_length=20000)
    use_llm: bool = False


class IntakeReplyRequest(StrictModel):
    """Parse a conversational user reply and append structured events to an intake session."""

    reply_text: str = Field(min_length=1, max_length=4000)
    active_domain: str | None = Field(default=None, max_length=80)
    active_field_id: str | None = Field(default=None, max_length=80)


class EvidenceItemOut(StrictModel):
    evidence_id: str
    source_type: str
    title: str
    short_name: str | None = None
    journal_or_org: str | None = None
    publication_year: int | None = None
    publication_date: str | None = None
    pmid: str | None = None
    doi: str | None = None
    nct_id: str | None = None
    url: str | None = None
    disease_site: str
    subsites: list[str] = Field(default_factory=list)
    stage_setting: list[str] = Field(default_factory=list)
    biomarkers: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    rt_regimen: str | None = None
    systemic_regimen: str | None = None
    trial_arms: list[dict[str, object] | str] = Field(default_factory=list)
    primary_endpoint: str | None = None
    key_results: str | None = None
    key_toxicity: str | None = None
    level_of_evidence: str | None = None
    guideline_tier: str | None = None
    clinical_recommendation: str | None = None
    abstract_snippet: str | None = None
    fetched_at: str
    is_curated_seed: bool = False


class EvidenceSearchResponse(StrictModel):
    items: list[EvidenceItemOut] = Field(default_factory=list)
    total: int = 0
    facets: dict[str, dict[str, int]] = Field(default_factory=dict)


class EvidenceSyncRequest(StrictModel):
    disease_site: str | None = Field(default=None, max_length=80)
    query: str | None = Field(default=None, max_length=300)
    providers: list[str] | None = None
    max_per_provider: int = Field(default=10, ge=1, le=50)


class EvidenceSyncResponse(StrictModel):
    status: str
    items_fetched: int
    items_upserted: int
    provider_results: list[dict[str, object]] = Field(default_factory=list)
    synced_at: str


class EvidenceStatsResponse(StrictModel):
    total_items: int
    curated_seed_count: int
    live_synced_count: int
    by_disease_site: dict[str, int] = Field(default_factory=dict)
    by_source_type: dict[str, int] = Field(default_factory=dict)
    last_sync_at: str | None = None


class CitationVerifyRequest(StrictModel):
    text: str = Field(min_length=1, max_length=50000)
    allowed_ids: list[str] | None = None


class CitationVerifyResponse(StrictModel):
    verified_citations: list[dict[str, str]] = Field(default_factory=list)
    unverified_citations: list[dict[str, str]] = Field(default_factory=list)
    hallucination_flags: list[str] = Field(default_factory=list)
    verification_rate: float = 1.0
    total_detected: int = 0


class TierRouteConfig(StrictModel):
    provider: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=160)


class ProviderConfigPublic(StrictModel):
    base_url: str = ""
    has_api_key: bool = False
    masked_key: str | None = None
    using_env_key: bool = False
    default_models: list[str] = Field(default_factory=list)


class ProviderConfigUpdate(StrictModel):
    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=500)
    clear_api_key: bool = False


class LlmSettingsResponse(StrictModel):
    providers: dict[str, ProviderConfigPublic] = Field(default_factory=dict)
    tiers: dict[str, TierRouteConfig] = Field(default_factory=dict)
    enforce_cloud_phi_gate: bool = True
    fallback_to_local_ollama: bool = True
    updated_at: str | None = None


class LlmSettingsUpdateRequest(StrictModel):
    providers: dict[str, ProviderConfigUpdate] | None = None
    tiers: dict[str, TierRouteConfig] | None = None
    enforce_cloud_phi_gate: bool | None = None
    fallback_to_local_ollama: bool | None = None


class LlmProviderCatalogItem(StrictModel):
    id: str
    label: str
    kind: str
    default_base_url: str
    requires_key: bool
    env_var: str | None = None
    default_models: list[str] = Field(default_factory=list)


class LlmProviderCatalogResponse(StrictModel):
    providers: list[LlmProviderCatalogItem] = Field(default_factory=list)


class LlmProviderTestRequest(StrictModel):
    provider: str = Field(min_length=1, max_length=60)
    model: str | None = Field(default=None, max_length=160)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=300)


class LlmProviderTestResponse(StrictModel):
    ok: bool
    provider: str
    model: str
    latency_ms: float
    error: str | None = None
