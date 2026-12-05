import type {
  CitationAuditScorecard,
  RtPrescriptionOarRow,
  StructuredDissentItem,
} from "./types.js";
export type { PreMDTStagingAssessment, StagingUserResolution } from "./types.js";
export type VmdtPageId = 'hall' | 'intake' | 'audit' | 'simulation' | 'decision' | 'past-cases' | 'evidence' | 'agents' | 'settings';
export type ThemeMode = 'light' | 'dark' | 'system';
export type ResolvedTheme = 'light' | 'dark';
export type CameraPanMode = 'auto' | 'mouse' | 'slider';
export type TeamId =
  | 'radiation_oncology'
  | 'medical_oncology'
  | 'surgical_oncology'
  | 'patient_perspective'
  | 'supportive_palliative_social'
  | 'system_governance';

export interface TeamDefinition {
  id: TeamId;
  label: string;
  shortLabel: string;
  accentDark: string;
  accentLight: string;
  backendCategories: string[];
}

export type AgentSeatStatus = 'idle' | 'queued' | 'running' | 'completed' | 'failed' | 'paused';

export interface SeatRedFlagMeta {
  redFlag: boolean;
  reason?: string | null;
  citations?: string[];
  stanceStatus?: 'initial' | 'refined' | 'concur' | 'dissent';
}

export interface VmdtAgentConfig {
  id: string;
  backendAgentId: string;
  displayName: string;
  specialty: string;
  subspecialty: string;
  teamId: TeamId;
  innatePersonality: string;
  personalitySummary: string;
  active: boolean;
  resourceConstrained: boolean;
  evidenceExempt?: boolean;
  isCoordinator?: boolean;
  roleProtected?: boolean;
  promptProtected?: boolean;
  availableResources: string[];
  unavailableResources: string[];
  model: string;
  temperature: number;
  extraInstructions: string;
  avatarVariant: number;
  scrubColor: string;
  hasGlasses: boolean;
  propType: 'tablet' | 'clipboard' | 'stethoscope' | 'none';
  isCustom?: boolean;
}

export interface AuditFinding {
  id: string;
  severity: 'critical' | 'recommended';
  specialty: string;
  fieldKey: string;
  domain: string;
  title: string;
  description: string;
  placeholder: string;
  resolvedValue?: string;
  markedNA?: boolean;
}

export interface ArchivedCase {
  id: string;
  caseCode: string;
  patientName: string;
  ageSex: string;
  primarySite: string;
  diagnosis: string;
  stage: string;
  status: 'Completed' | 'Stopped Early' | 'Pre-MDT Saved' | 'Running' | 'Paused' | 'Failed';
  patientId?: string | null;
  caseVersionId?: string | null;
  activeRound?: number;
  activeSpeakerId?: string | null;
  activeSpeakerName?: string | null;
  completedAgentsCount?: number;
  totalAgentsCount?: number;
  livePartialOpinions?: Array<{ agentId: string; agentName: string; conclusion: string; status: AgentSeatStatus }>;
  consensusPercent: number;
  createdAt: string;
  primaryRecommendation: string;
  clinicalRationale: string[];
  followUpPlan: string[];
  dissentingViews: string[];
  radiationPlan: string;
  systemicPlan: string;
  surgicalPlan: string;
  evidenceSummary: string;
  specialtyWeighting: Array<{ team: string; weight: number; color: string; rationale?: string }>;
  resolvedRedFlags?: Array<{ agent_id: string; issue: string; resolution: string }>;
  rtPrescriptionAndOarTable?: RtPrescriptionOarRow[];
  structuredDissentReport?: StructuredDissentItem[];
  citationAuditScorecard?: CitationAuditScorecard | null;
  participatingAgents: Array<{ id: string; name: string; specialty: string; position: string; conclusion: string; status: AgentSeatStatus; roundOutputs?: Record<number, string> }>;
  caseSnapshot: Record<string, unknown>;
  runId?: string | null;
    auditDetails?: AuditFinding[];
    stagingDetails?: Record<string, unknown> | null;
    roundTranscripts?: Record<number, Record<string, { status?: AgentSeatStatus; conclusion?: string; statement?: string; redFlag?: boolean; redFlagReason?: string | null; stanceStatus?: string }>>;
    chairReport?: Record<string, unknown> | null;
}

export interface VmdtSettings {
  rounds: 1 | 2 | 3 | 4;
  verbosity: 'concise' | 'standard' | 'detailed';
  pauseBetweenRounds: boolean;
  batchConcurrency?: 1 | 2 | 4 | 6;
  autoTransitionToDecision?: boolean;
  consensusThreshold: number;
  institutionName: string;
  institutionTier: string;
  availableFacilities: string[];
  unavailableFacilities: string[];
  defaultModel: string;
  apiKey: string;
  agentTimeoutSeconds: number;
  maxAutoRetries: number;
  voiceLanguage: string;
  defaultTheme: ThemeMode;
  pdfBranding: boolean;
  cameraPanMode?: CameraPanMode;
}

export interface UserProfile {
  fullName: string;
  title: string;
  specialty: string;
  institution: string;
  email: string;
  avatarPreset: number;
  customAvatarUrl?: string;
}

export const DEFAULT_TEAMS: TeamId[] = [
  'radiation_oncology',
  'medical_oncology',
  'surgical_oncology',
  'patient_perspective',
  'supportive_palliative_social',
  'system_governance',
];

export const RESOURCE_CATALOG: string[] = [
  'IMRT/VMAT',
  'CyberKnife',
  'Proton Beam',
  'Heavy Ion Therapy',
  'Cisplatin',
  'Immunotherapy / ICI',
  'PET-CT Scanner',
  'MRI Simulator',
  'NGS Genomic Panel',
  'Brachytherapy Suite',
  'Clinical Trials Office'
];

export const DEFAULT_SETTINGS: VmdtSettings = {
  rounds: 4,
  verbosity: 'standard',
  pauseBetweenRounds: false,
  batchConcurrency: 4,
  autoTransitionToDecision: false,
  consensusThreshold: 80,
  institutionName: 'Metropolitan Cancer Center',
  institutionTier: 'Tertiary Comprehensive Cancer Center',
  availableFacilities: [
    'IMRT/VMAT',
    'Cisplatin',
    'PET-CT Scanner',
    'MRI Simulator',
    'Onsite Path Lab',
    'Radiotherapy Wing',
  ],
  unavailableFacilities: ['Proton Beam', 'Heavy Ion Therapy', 'Clinical Trials Office'],
  defaultModel: 'qwen3.5:4b',
  apiKey: '',
  agentTimeoutSeconds: 300,
  maxAutoRetries: 3,
  voiceLanguage: 'en-US',
  defaultTheme: 'dark',
  pdfBranding: true,
  cameraPanMode: 'auto',
};

export const DEFAULT_PROFILE: UserProfile = {
  fullName: 'Dr. Vishnu A',
  title: 'Consultant Radiation Oncologist',
  specialty: 'Radiation Oncology',
  institution: 'Metropolitan Cancer Center',
  email: 'clinician@virtualmdt.local',
  avatarPreset: 1,
};
