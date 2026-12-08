export type Health = {
  status: string;
  application: string;
  version: string;
  mode: string;
};

export type Runtime = {
  reachable: boolean;
  version?: string | null;
  configured_model: string;
  configured_model_installed: boolean;
  models: string[];
  error?: string;
};

export type Agent = {
  agent_id: string;
  category: string;
  category_label: string;
  name: string;
  mandate: string;
  clinical_philosophy?: string;
  communication_style?: string;
  key_evidence_sources?: string[];
  risk_appetite?: string;
  resource_constrained?: boolean;
  evidence_exempt?: boolean;
  is_coordinator?: boolean;
  role_protected?: boolean;
  prompt_protected?: boolean;
};

export type ValidationResult = {
  valid: boolean;
  mode: string;
  warnings: string[];
  note: string;
};

export type SyntheticCasePayload = {
  scenario_title: string;
  case_summary: string;
  age_years: number | null;
  sex_at_birth: string | null;
  primary_site: string | null;
  histology: string | null;
  clinical_t_stage: string | null;
  clinical_n_stage: string | null;
  clinical_m_stage: string | null;
  stage_group: string | null;
  performance_status: string | null;
  pathology_summary: string | null;
  imaging_summary: string | null;
  current_medications?: string[];
  known_allergies?: string[];
  relevant_investigations?: string[];
  relevant_comorbidities: string[];
  prior_treatment: string[];
  patient_goals: string[];
  social_context: string[];
  resource_context: string[];
  available_resources?: string[];
  unavailable_resources?: string[];
  known_unknowns: string[];
  verified_stage?: string | null;
  staging_resolution?: StagingUserResolution | null;
};

export type StagingUserResolution = {
  action: "accepted_derived" | "kept_provided_override" | "edited_case" | null;
  override_reason: string | null;
  resolved_at: string | null;
};

export type EvidenceSourceItem = {
  source_id: string;
  title: string;
  organization?: string | null;
  source_kind: string;
  applicability_and_limitations: string;
};

export type EvidenceClaimItem = {
  claim_text: string;
  evidence_maturity: string;
  sources: EvidenceSourceItem[];
};

export type ConditionalOptionItem = {
  condition: string;
  educational_option: string;
  prerequisites?: string[];
  unresolved_unknowns?: string[];
  limitations?: string[];
};

export type AgentAssessmentResult = {
  agent_id: string;
  round_number: number;
  position: "supports" | "opposes" | "conditional" | "insufficient_information";
  provisional_conclusion: string;
  preferred_educational_option: string;
  perspective_summary: string;
  discussion_options: string[];
  unknowns: string[];
  evidence_gaps: string[];
  uncertainty_notes: string[];
  confidence: number;
  evidence_claims: EvidenceClaimItem[];
  conditional_options?: ConditionalOptionItem[];
  case_facts?: string[];
  case_data_integrity_flags?: string[];
  spoken_statement?: string;
  simplified_conclusion?: string;
  citations?: string[];
  red_flag?: boolean;
  red_flag_reason?: string | null;
  stance_status?: "initial" | "refined" | "concur" | "dissent";
  safety_boundary: string;
  not_a_treatment_instruction: boolean;
};

export type SavedSingleAssessment = {
  version: 1;
  saved_at: string;
  case_snapshot: SyntheticCasePayload;
  assessment: AgentAssessmentResult;
  patient_id?: string;
  case_version_id?: string;
};

export type StagingWorkupItem = {
  item: string;
  status: "present" | "missing_mandatory" | "missing_recommended";
  rationale: string;
};

export type StructuredStagingDiscrepancy = {
  field: string;
  provided_value: string;
  derived_value: string;
  severity: string;
  rule_citation: string;
  explanation: string;
};

export type PreMDTStagingAssessment = {
  agent_id: string;
  agent_name: string;
  staging_locked?: boolean;
  status?: "mapped" | "unmapped";
  mode: "provisional_derived" | "verified_concordant" | "discrepancy_detected" | "insufficient_staging_data";
  applicable_system: string;
  staging_reference_ids?: string[];
  staging_rules_applied?: string[];
  provided_staging: Record<string, string | null>;
  provisional_tnm: Record<string, string | null>;
  provisional_stage_label: string;
  prognostic_stage_label?: string | null;
  risk_group?: string | null;
  anatomic_stage?: {
    system: string;
    t: string | null;
    n: string | null;
    m: string | null;
    stage_group: string | null;
    label: string;
    rule_citation: string;
  } | null;
  prognostic_stage?: {
    system: string;
    stage_group: string | null;
    label: string;
    factors_used: string[];
    rule_citation: string;
  } | null;
  clinical_risk_group?: {
    system: string;
    risk_group: string;
    criteria_met: string[];
    rule_citation: string;
  } | null;
  extraction_method?: "hybrid_llm_verified" | "deterministic_fallback";
  prefix_validation?: {
    expected_prefix?: string | null;
    provided_prefix?: string | null;
    status?: string;
    warnings?: string[];
  };
  mandatory_workup_audit?: StagingWorkupItem[];
  structured_discrepancies?: StructuredStagingDiscrepancy[];
  user_resolution?: StagingUserResolution;
  clinical_findings_used: string[];
  discrepancies: string[];
  correlation_notes: string[];
  missing_for_complete_staging: string[];
  summary: string;
  safety_boundary: string;
};

export type BatchRunSummary = {
  run_id: string;
  status: "queued" | "running" | "completed" | "completed_with_errors" | "paused" | "stopped";
  total_agents: number;
  completed_count: number;
  failed_count: number;
  queued_count: number;
  running_count: number;
  finished_count: number;
  progress_percent: number;
  current_agent_id: string | null;
  created_at: string;
  updated_at: string;
  mdt_finished_at: string | null;
  case_snapshot_sha256: string;
  pre_mdt_staging?: PreMDTStagingAssessment | null;
  patient_id?: string | null;
  case_version_id?: string | null;
  case_version_number?: number | null;
};

export type PatientRecordSummary = {
  patient_id: string;
  patient_identifier: string;
  patient_name: string | null;
  age_years: number | null;
  stage_group: string | null;
  created_at: string;
  updated_at: string;
  version_count: number;
  simulation_count: number;
  latest_case_version_id: string | null;
  latest_version_number: number | null;
  scenario_title: string;
};

export type PatientCaseVersion = {
  case_version_id: string;
  patient_id: string;
  patient_name: string | null;
  version_number: number;
  case_snapshot_sha256: string;
  created_at: string;
  intake_backed: boolean;
  intake_session_id: string | null;
  case: SyntheticCasePayload;
};

export type PhiAlert = {
  category: string;
  severity: "high" | "medium" | string;
  match_preview: string;
  reason: string;
};

export type SafetyFlag = {
  code: string;
  severity: "critical" | "high" | "medium" | string;
  title: string;
  detail: string;
  domain: string;
};

export type IntakeParseRequest = {
  raw_text: string;
  use_llm?: boolean;
};

export type IntakeParseResponse = {
  raw_text: string;
  normalized_text: string;
  normalizer_trace: string[];
  extracted_fields: Record<string, unknown>;
  field_states: Record<string, string>;
  phi_alerts: PhiAlert[];
  safety_flags: SafetyFlag[];
  extraction_method: string;
};

export type IntakeQuestion = {
  question_key?: string;
  domain: string;
  question: string;
  field_id?: string;
  priority?: string;
};
export type IntakeGap = { domain: string; field_id: string; status: string };
export type IntakeScreening = {
  questions: IntakeQuestion[];
  gaps: IntakeGap[];
  domains: { domain: string; status: string; missing_fields: string[] }[];
  case_snapshot: SyntheticCasePayload;
  staging_audit?: PreMDTStagingAssessment | null;
  disclaimer: string;
  phi_alerts?: PhiAlert[];
  safety_flags?: SafetyFlag[];
  next_question?: IntakeQuestion | null;
  intake_readiness_score?: number;
  normalizer_trace?: string[];
};

export type IntakeSessionState = {
  session_id: string;
  state: string;
  registry_version: string;
  case: SyntheticCasePayload;
  extracted_patient_name?: string | null;
  case_snapshot_sha256: string;
  declined_domains: string[];
  screening: IntakeScreening;
  events: Array<{
    event_id: string;
    sequence_number: number;
    event_type: string;
    payload: Record<string, unknown>;
    event_sha256: string;
    created_at: string;
  }>;
  event_count: number;
  created_at: string;
  updated_at: string;
  accepted_at?: string | null;
  patient_id?: string | null;
  case_version_id?: string | null;
};

export type IntakeReplyRequest = {
  reply_text: string;
  active_domain?: string | null;
  active_field_id?: string | null;
};

export type IntakeReplyEvent = {
  event_type: "ANSWER" | "CORRECTION" | "DECLINE_DOMAIN" | string;
  field_id?: string | null;
  value?: unknown;
  domain?: string | null;
  data_state: string;
};

export type IntakeReplyResponse = {
  session: IntakeSessionState;
  applied_events: IntakeReplyEvent[];
  extracted_updates?: Record<string, unknown>;
  next_question: IntakeQuestion | null;
  phi_alerts: PhiAlert[];
  safety_flags: SafetyFlag[];
};

export type PendingIntake = {
  session_id: string;
  createNewPatient: boolean;
  patientName: string;
  patientId?: string;
  screening: IntakeScreening | null;
};

export type PatientDetail = {
  patient_id: string;
  patient_identifier: string;
  patient_name: string | null;
  created_at: string;
  updated_at: string;
  versions: PatientCaseVersion[];
  runs: BatchRunSummary[];
};

export type ActiveSavedCase = PatientCaseVersion & {
  patient_id: string;
  patient_identifier: string;
};

export type PatientAssessmentRecord = {
  assessment_id: string;
  patient_id: string;
  case_version_id: string;
  agent_id: string;
  round_number: number;
  created_at: string;
  assessment: AgentAssessmentResult;
};

export type BatchAgentResult = {
  agent_id: string;
  agent_name: string;
  category_label: string;
  status: "queued" | "running" | "completed" | "failed" | "stopped";
  assessment: AgentAssessmentResult | null;
  error_message: string | null;
  duration_seconds: number | null;
};

export type RoundSummary = {
  run_id: string;
  round_number: number;
  status: "queued" | "running" | "completed" | "completed_with_errors" | "paused" | "stopped";
  total_agents: number;
  completed_count: number;
  failed_count: number;
  queued_count: number;
  running_count: number;
  finished_count: number;
  progress_percent: number;
  current_agent_id: string | null;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type RoundAgentResult = {
  agent_id: string;
  agent_name: string;
  category_label: string;
  status: "queued" | "running" | "completed" | "failed" | "stopped";
  result: {
    position: string;
    provisional_conclusion: string;
    response_to_other_perspectives: string;
    agreements: string[];
    substantive_challenges: string[];
    position_changes: string[];
    remaining_unknowns: string[];
    risk_flags: string[];
    spoken_statement?: string;
    simplified_conclusion?: string;
    citations?: string[];
    red_flag?: boolean;
    red_flag_reason?: string | null;
    stance_status?: "initial" | "refined" | "concur" | "dissent";
    case_data_integrity_flags?: string[];
    source_reference_integrity_flags?: string[];
    source_opinion_responses?: {
      source_id: string;
      source_excerpt: string;
      position_on_source_opinion?: string | null;
      analysis: string;
      comparison: string;
    }[];
    source_opinion_reviews?: {
      source_id: string;
      opinion_label?: string;
      source_excerpt?: string;
      option_status: string;
      conditions_status: string;
      review_basis?: string;
      evidence_peer_id?: string;
      evidence_excerpt?: string;
      evidence_validation_status?: string;
      challenge?: string;
    }[];
    confidence: number;
  } | null;
  error_message: string | null;
  duration_seconds: number | null;
};

export type RoundQualityAudit = {
  run_id: string;
  round_number: number;
  total_flags: number;
  reasoning_depth_flags?: Record<string, string[]>;
  role_differentiation?: {
    valid: boolean;
    flags: string[];
    pairwise_duplicates?: Array<{ role_1: string; role_2: string; similarity: number }>;
    delegation_flags?: Array<{ role_id: string; issue: string; text: string }>;
  };
  citation_audit?: {
    valid: boolean;
    total_citations: number;
    verified_count: number;
    unverified_count: number;
    concordance_rate: number;
    unverified_citations?: Array<{ role_id: string; source_id: string; claim: string }>;
  };
};

export type RtPrescriptionOarRow = {
  target_or_oar: string;
  entry_type: "target" | "oar";
  dose_or_constraint: string;
  fractionation_or_metric?: string;
  technique_or_guideline?: string;
  clinical_note?: string;
};

export type StructuredDissentItem = {
  dissenting_roles: string[];
  core_clinical_disagreement: string;
  evidence_or_safety_basis?: string;
  resolution_or_clinical_trigger?: string;
};

export type CitationAuditScorecard = {
  total_citations_detected: number;
  verified_count: number;
  unverified_count: number;
  verification_rate: number;
  verified_ids: string[];
  flagged_ids: string[];
  audit_status: "verified" | "partial" | "flagged" | "none";
};

export type FinalMDTReport = {
  run_id: string;
  round_number: 4;
  report_title: string;
  consensus_status: string;
  chair_conclusion: string;
  overall_educational_synthesis: string;
  primary_recommendation?: string;
  clinical_rationale?: string;
  clinical_rationale_synthesis?: string;
  specialty_weighting?: Array<{
    team: string;
    weight?: number;
    weight_percent?: number;
    color?: string;
    rationale?: string;
    driver?: string;
  }>;
  dissenting_views?: string[];
  dissenting_alternative_views?: string[];
  resolved_red_flags?: Array<{ agent_id: string; issue: string; resolution: string }>;
  follow_up_plan?: string[];
  follow_up_plan_next_steps?: string[];
  summary_cards?: {
    radiation_plan: string;
    systemic_therapy: string;
    surgical_plan: string;
    consensus_percent: number;
  } | null;
  rt_prescription_and_oar_table?: RtPrescriptionOarRow[];
  structured_dissent_report?: StructuredDissentItem[];
  citation_audit_scorecard?: CitationAuditScorecard | null;
  consensus_points: string[];
  recorded_agreements?: string[];
  source_opinion_review_coverage?: string[];
  source_opinion_position_summary?: string[];
  unresolved_disagreements: string[];
  minority_and_dissenting_views: string[];
  major_uncertainties: string[];
  missing_information_before_real_world_review: string[];
  patient_and_family_considerations: string[];
  feasibility_and_resource_considerations: string[];
  governance_and_safeguarding_considerations: string[];
  evidence_limitations: string[];
  chair_reflection: string;
  case_data_integrity_flags?: string[];
  evidence_retrieval_connected: false;
  not_a_treatment_instruction: true;
};

export interface EvidenceItemOut {
  evidence_id: string;
  source_type: string;
  title: string;
  short_name?: string | null;
  journal_or_org?: string | null;
  publication_year?: number | null;
  publication_date?: string | null;
  pmid?: string | null;
  doi?: string | null;
  nct_id?: string | null;
  url?: string | null;
  disease_site: string;
  subsites: string[];
  stage_setting: string[];
  biomarkers: string[];
  modalities: string[];
  rt_regimen?: string | null;
  systemic_regimen?: string | null;
  trial_arms: Array<Record<string, unknown> | string>;
  primary_endpoint?: string | null;
  key_results?: string | null;
  key_toxicity?: string | null;
  level_of_evidence?: string | null;
  guideline_tier?: string | null;
  clinical_recommendation?: string | null;
  abstract_snippet?: string | null;
  fetched_at: string;
  is_curated_seed: boolean;
}

export interface EvidenceSearchResponse {
  items: EvidenceItemOut[];
  total: number;
  facets: Record<string, Record<string, number>>;
}

export interface EvidenceSearchParams {
  query?: string;
  disease_site?: string;
  source_type?: string;
  biomarker?: string;
  modality?: string;
  year_min?: number;
  year_max?: number;
  curated_only?: boolean;
  limit?: number;
  offset?: number;
}

export interface EvidenceSyncRequest {
  disease_site?: string | null;
  query?: string | null;
  providers?: string[] | null;
  max_per_provider?: number;
}

export interface EvidenceProviderResult {
  provider: string;
  status: string;
  fetched: number;
  upserted: number;
  error?: string | null;
}

export interface EvidenceSyncResponse {
  status: string;
  items_fetched: number;
  items_upserted: number;
  provider_results: EvidenceProviderResult[];
  synced_at: string;
}

export interface EvidenceStatsResponse {
  total_items: number;
  curated_seed_count: number;
  live_synced_count: number;
  by_disease_site: Record<string, number>;
  by_source_type: Record<string, number>;
  last_sync_at?: string | null;
}

export interface CitationTokenItem {
  token_type: string;
  value: string;
  resolved_via?: string;
}

export interface CitationVerifyRequest {
  text: string;
  allowed_ids?: string[] | null;
}

export interface CitationVerifyResponse {
  verified_citations: CitationTokenItem[];
  unverified_citations: CitationTokenItem[];
  hallucination_flags: string[];
  verification_rate: number;
  total_detected: number;
}

export type LlmProviderId =
  | "ollama"
  | "gemini"
  | "groq"
  | "openrouter"
  | "openai_compatible";

export type LlmTierId =
  | "intake_parser"
  | "staging_extractor"
  | "evidence_manager"
  | "mdt_panelists"
  | "mdt_chair";

export interface TierRouteConfig {
  provider: LlmProviderId | string;
  model: string;
}

export interface ProviderConfigPublic {
  base_url: string;
  has_api_key: boolean;
  masked_key?: string | null;
  using_env_key: boolean;
  default_models: string[];
}

export interface ProviderConfigUpdate {
  base_url?: string | null;
  api_key?: string | null;
  clear_api_key?: boolean;
}

export interface LlmSettingsResponse {
  providers: Record<string, ProviderConfigPublic>;
  tiers: Record<string, TierRouteConfig>;
  enforce_cloud_phi_gate: boolean;
  fallback_to_local_ollama: boolean;
  updated_at?: string | null;
}

export interface LlmSettingsUpdateRequest {
  providers?: Record<string, ProviderConfigUpdate>;
  tiers?: Record<string, TierRouteConfig>;
  enforce_cloud_phi_gate?: boolean;
  fallback_to_local_ollama?: boolean;
}

export interface LlmProviderCatalogItem {
  id: string;
  label: string;
  kind: string;
  default_base_url: string;
  requires_key: boolean;
  env_var?: string | null;
  default_models: string[];
}

export interface LlmProviderCatalogResponse {
  providers: LlmProviderCatalogItem[];
}

export interface LlmProviderTestRequest {
  provider: string;
  model?: string | null;
  api_key?: string | null;
  base_url?: string | null;
}

export interface LlmProviderTestResponse {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  error?: string | null;
}

export type EvidenceApiAdapterType =
  | "pubmed"
  | "clinicaltrials"
  | "europepmc"
  | "crossref"
  | "openalex"
  | "semantic_scholar"
  | "openfda"
  | "dailymed"
  | "civic"
  | "custom_json";

export interface EvidenceApiProviderConfig {
  provider_id: string;
  display_name: string;
  adapter_type: EvidenceApiAdapterType;
  base_url: string;
  default_base_url: string;
  enabled: boolean;
  has_api_key: boolean;
  api_key_masked: string;
  using_env_key: boolean;
  contact_email: string;
  supports_api_key: boolean;
  supports_contact_email: boolean;
  is_builtin: boolean;
  sort_order: number;
  updated_at: string;
}

export interface EvidenceApiTestResult {
  provider_id: string;
  display_name: string;
  adapter_type: EvidenceApiAdapterType | string;
  ok: boolean;
  status_code?: number | null;
  latency_ms: number;
  message: string;
  sample_count: number;
}
