import type { Agent, SyntheticCasePayload } from "../types.js";
import type {
  ArchivedCase,
  AuditFinding,
  TeamDefinition,
  TeamId,
  VmdtAgentConfig,
} from "../virtualMdtTypes.js";

export const TEAM_DEFINITIONS: Record<TeamId, TeamDefinition> = {
  radiation_oncology: {
    id: "radiation_oncology",
    label: "Radiation Oncology",
    shortLabel: "Radiation Oncology",
    accentDark: "#38BDF8",
    accentLight: "#2563EB",
    backendCategories: ["radiation_oncology"],
  },
  medical_oncology: {
    id: "medical_oncology",
    label: "Medical Oncology",
    shortLabel: "Medical Oncology",
    accentDark: "#818CF8",
    accentLight: "#4F46E5",
    backendCategories: ["medical_oncology"],
  },
  surgical_oncology: {
    id: "surgical_oncology",
    label: "Surgical Oncology",
    shortLabel: "Surgical Oncology",
    accentDark: "#34D399",
    accentLight: "#059669",
    backendCategories: ["surgical_oncology"],
  },
  patient_perspective: {
    id: "patient_perspective",
    label: "Patient Perspective",
    shortLabel: "Patient Perspective",
    accentDark: "#F472B6",
    accentLight: "#DB2777",
    backendCategories: ["patient_perspective"],
  },
  supportive_palliative_social: {
    id: "supportive_palliative_social",
    label: "Supportive, Palliative & Social Care",
    shortLabel: "Supportive & Social Care",
    accentDark: "#A78BFA",
    accentLight: "#7C3AED",
    backendCategories: ["supportive_palliative_social"],
  },
  system_governance: {
    id: "system_governance",
    label: "System, Evidence & Governance",
    shortLabel: "System & Governance",
    accentDark: "#FBBF24",
    accentLight: "#D97706",
    backendCategories: ["system_governance"],
  },
};

const SCRUB_PALETTE = ["#38BDF8", "#10B981", "#818CF8", "#F472B6", "#A78BFA", "#FBBF24"];
const PROPS: Array<"tablet" | "clipboard" | "stethoscope" | "none"> = [
  "tablet",
  "clipboard",
  "stethoscope",
  "none",
];

function resolveTeamForAgent(agent: Agent): TeamId {
  const cat = agent.category as TeamId;
  if (cat in TEAM_DEFINITIONS) return cat;
  const id = agent.agent_id.toUpperCase();
  if (id.startsWith("RO-")) return "radiation_oncology";
  if (id.startsWith("MO-")) return "medical_oncology";
  if (id.startsWith("SO-")) return "surgical_oncology";
  if (id.startsWith("PP-")) return "patient_perspective";
  if (id.startsWith("SV-")) return "supportive_palliative_social";
  return "system_governance";
}

function hashId(input: string): number {
  let acc = 0;
  for (let i = 0; i < input.length; i += 1) {
    acc = (acc * 31 + input.charCodeAt(i)) >>> 0;
  }
  return acc;
}

const FALLBACK_BACKEND_AGENTS: Agent[] = [
  { agent_id: "RO-01", category: "radiation_oncology", category_label: "Radiation Oncology", name: "Guideline-Focused Radiation Oncologist", mandate: "Evaluates case through multi-society consensus guidelines (NCCN, ASTRO, ESTRO, AROI, FARO, JASTRO, ABS).", resource_constrained: false, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "RO-04", category: "radiation_oncology", category_label: "Radiation Oncology", name: "Resource-Constrained Radiation Oncologist", mandate: "Maps RT delivery to institute equipment, QA bandwidth, and resource-stratified guidelines.", resource_constrained: true, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "MO-01", category: "medical_oncology", category_label: "Medical Oncology", name: "Guideline & Standard-of-Care Medical Oncologist", mandate: "Defends standard-of-care systemic therapy protocols and dose-intensity criteria.", resource_constrained: false, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "MO-02", category: "medical_oncology", category_label: "Medical Oncology", name: "Resource-Constrained Medical Oncologist", mandate: "Audits systemic drug formulary availability, infusion capacity, and external referral triggers.", resource_constrained: true, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SO-01", category: "surgical_oncology", category_label: "Surgical Oncology", name: "Guideline-Focused Surgical Oncologist", mandate: "Evaluates resectability, R0 margins, and guideline-concordant staging surgery.", resource_constrained: false, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SO-02", category: "surgical_oncology", category_label: "Surgical Oncology", name: "Resource-Constrained Surgeon", mandate: "Maps operative complexity to OR, ICU, frozen-section, and reconstructive capacity.", resource_constrained: true, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "PP-01", category: "patient_perspective", category_label: "Patient Perspective", name: "Organ, Function & Quality-of-Life Advocate", mandate: "Centers functional preservation, swallowing/voice/continence, and lived QoL.", resource_constrained: false, evidence_exempt: true, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SV-01", category: "supportive_palliative_social", category_label: "Supportive, Palliative & Social Care", name: "Palliative Care, Symptom & Supportive Care Specialist", mandate: "Integrates early supportive/palliative care alongside curative or palliative plans.", resource_constrained: false, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SV-02", category: "supportive_palliative_social", category_label: "Supportive, Palliative & Social Care", name: "Medical Social Worker & Financial/Caregiver Navigator", mandate: "Addresses financial toxicity, travel burden, and caregiver support.", resource_constrained: false, evidence_exempt: true, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SG-01", category: "system_governance", category_label: "System, Evidence & Governance", name: "Medical Physics, Radiation Safety & Dosimetry Specialist", mandate: "Audits delivery physics, OAR tolerances, and machine QA.", resource_constrained: false, evidence_exempt: false, is_coordinator: false, role_protected: true, prompt_protected: true },
  { agent_id: "SG-07", category: "system_governance", category_label: "System, Evidence & Governance", name: "MDT Coordinator & Chair Consensus Synthesizer", mandate: "Synthesizes all 37 active agents across Rounds 1–3 into the final structured Chair decision.", resource_constrained: false, evidence_exempt: false, is_coordinator: true, role_protected: true, prompt_protected: true },
];

export function mapBackendAgentsToVmdtConfigs(
  agents: Agent[],
  availableFacilities: string[],
  unavailableFacilities: string[],
  defaultModel = "qwen3.5:4b",
): VmdtAgentConfig[] {
  const source = agents.length > 0 ? agents : FALLBACK_BACKEND_AGENTS;
  return source.map((agent) => {
    const teamId = resolveTeamForAgent(agent);
    const seed = hashId(agent.agent_id);
    const isResourceConstrained =
      typeof agent.resource_constrained === "boolean"
        ? agent.resource_constrained
        : ["RO-04", "MO-02", "SO-02"].includes(agent.agent_id);
    const isEvidenceExempt = Boolean(agent.evidence_exempt);
    const isCoordinator =
      typeof agent.is_coordinator === "boolean"
        ? agent.is_coordinator
        : agent.agent_id === "SG-07";

    return {
      id: agent.agent_id,
      backendAgentId: agent.agent_id,
      displayName: `${agent.agent_id} • ${agent.name}`,
      specialty: agent.category_label || TEAM_DEFINITIONS[teamId].label,
      subspecialty: agent.name,
      teamId,
      innatePersonality: `${agent.mandate}${agent.clinical_philosophy ? ` Philosophy: ${agent.clinical_philosophy}` : ""}`,
      personalitySummary:
        agent.clinical_philosophy ||
        agent.mandate.split(".")[0] ||
        "Guideline-grounded multidisciplinary specialist",
      active: true,
      resourceConstrained: isResourceConstrained,
      evidenceExempt: isEvidenceExempt,
      isCoordinator,
      roleProtected: agent.role_protected ?? true,
      promptProtected: agent.prompt_protected ?? true,
      availableResources: isResourceConstrained ? [...availableFacilities] : [],
      unavailableResources: isResourceConstrained ? [...unavailableFacilities] : [],
      model: defaultModel,
      temperature: 0.25,
      extraInstructions: "",
      avatarVariant: seed % 8,
      scrubColor: SCRUB_PALETTE[seed % SCRUB_PALETTE.length],
      hasGlasses: seed % 3 === 0,
      propType: PROPS[seed % PROPS.length],
    };
  });
}

export function buildDefaultAuditFindings(
  caseData: SyntheticCasePayload,
  _activeAgents: VmdtAgentConfig[],
): AuditFinding[] {
  const findings: AuditFinding[] = [];

  if (!caseData.pathology_summary || !caseData.pathology_summary.trim()) {
    findings.push({
      id: "audit-pathology-summary",
      severity: "critical",
      specialty: "System, Evidence & Governance",
      fieldKey: "pathology_summary",
      domain: "pathology",
      title: "Histopathology, receptor / biomarker panel, or Ki-67 status missing",
      description:
        "Confirm detailed histopathology, margin/grade markers (e.g., Ki-67, HER2, ER/PR, or p16/HPV status) so systemic and radiation plans align accurately.",
      placeholder: "Enter Ki-67 proliferation index, IHC/p16/HER2 status, or biopsy details...",
    });
  }

  if (!caseData.clinical_t_stage || !caseData.clinical_n_stage || !caseData.clinical_m_stage) {
    findings.push({
      id: "audit-tnm-stage",
      severity: "critical",
      specialty: "Radiation Oncology",
      fieldKey: "clinical_t_stage",
      domain: "staging",
      title: "Explicit clinical T / N / M staging fields incomplete",
      description:
        "Specify cT, cN, and cM categories so STG-00 can cross-verify clinical and imaging findings before locking stage.",
      placeholder: "e.g., cT2 N1 M0",
    });
  }

  if (!caseData.imaging_summary || !caseData.imaging_summary.trim()) {
    findings.push({
      id: "audit-imaging-summary",
      severity: "critical",
      specialty: "Radiation Oncology",
      fieldKey: "imaging_summary",
      domain: "imaging",
      title: "Cross-sectional staging imaging (CT / MRI / PET-CT) not documented",
      description:
        "Document primary extent, nodal size/level/ENE, and distant metastasis workup so STG-00 and the board can validate nodal status.",
      placeholder: "Enter CECT / MRI / PET-CT findings and nodal status...",
    });
  }

  if (!caseData.performance_status || !caseData.performance_status.trim()) {
    findings.push({
      id: "audit-performance-status",
      severity: "recommended",
      specialty: "Medical Oncology",
      fieldKey: "performance_status",
      domain: "fitness",
      title: "Baseline performance status (ECOG / KPS) not recorded",
      description:
        "Provide ECOG or Karnofsky score with named scale to inform fitness for concurrent chemotherapy vs single-modality therapy.",
      placeholder: "e.g., ECOG 1",
    });
  }

  if (!caseData.relevant_comorbidities || caseData.relevant_comorbidities.length === 0) {
    findings.push({
      id: "audit-comorbidities",
      severity: "recommended",
      specialty: "Medical Oncology",
      fieldKey: "relevant_comorbidities",
      domain: "comorbidities",
      title: "Organ function, renal clearance & comorbidities not listed",
      description:
        "Specify baseline renal/cardiac/audiology history or state 'None reported' for cisplatin vs carboplatin eligibility.",
      placeholder: "e.g., Hypertension, eGFR 78 mL/min, no baseline neuropathy",
    });
  }

  if (!caseData.prior_treatment || caseData.prior_treatment.length === 0) {
    findings.push({
      id: "audit-prior-tx",
      severity: "recommended",
      specialty: "Radiation Oncology",
      fieldKey: "prior_treatment",
      domain: "prior_therapy",
      title: "Prior radiation dose records or systemic therapy history missing",
      description:
        "Document prior surgery, systemic regimens, or previous radiation fields (or confirm treatment-naive).",
      placeholder: "e.g., Treatment-naive; no prior RT or chemotherapy",
    });
  }

  if (!caseData.patient_goals || caseData.patient_goals.length === 0) {
    findings.push({
      id: "audit-patient-goals",
      severity: "recommended",
      specialty: "Patient Perspective Lenses",
      fieldKey: "patient_goals",
      domain: "patient_goals",
      title: "Documented patient priorities & organ-preservation goals",
      description:
        "Capture patient preferences regarding organ/voice/cosmetic preservation vs surgical cure and travel constraints.",
      placeholder: "e.g., Prioritizes organ and swallowing preservation",
    });
  }

  return findings;
}

export const SEED_ARCHIVED_CASES: ArchivedCase[] = [
  {
    id: "case-seed-0412",
    caseCode: "MDT-2026-0412",
    patientName: "Synthetic Case 0412",
    ageSex: "62F",
    primarySite: "Left Breast (Upper Outer Quadrant)",
    diagnosis: "Invasive Ductal Carcinoma",
    stage: "Stage IIB",
    status: "Completed",
    consensusPercent: 94,
    createdAt: "2026-11-26 10:42",
    primaryRecommendation:
      "Neoadjuvant AC-T chemotherapy followed by breast-conserving surgery, sentinel lymph node biopsy / axillary evaluation, and adjuvant whole-breast hypofractionated radiotherapy with tumor bed boost.",
    clinicalRationale: [
      "Receptor profile (ER+/PR+/HER2-) and nodal burden favor downstaging with neoadjuvant systemic therapy to optimize breast conservation.",
      "Biopsy and imaging review confirmed unifocal disease amenable to hypofractionated WBI (40 Gy / 15 fractions + sequential boost) following margin-negative resection.",
      "NCCN and ESTRO guidelines support endocrine maintenance post-radiotherapy for durable locoregional and distant control.",
    ],
    followUpPlan: [
      "Complete baseline echocardiogram & hepatic/renal panel before neoadjuvant AC-T cycle 1.",
      "Restaging breast MRI after 4 cycles to confirm partial/complete response for surgical planning.",
      "Deep-inspiration breath hold (DIBH) CT simulation post-operatively for cardiac sparing.",
    ],
    dissentingViews: [
      "SO-01 noted upfront mastectomy remains an alternative if post-neoadjuvant MRI reveals multifocal residual disease.",
    ],
    radiationPlan: "Hypofractionated WBI 40.05 Gy / 15 fx + 10 Gy boost with DIBH cardiac sparing",
    systemicPlan: "Neoadjuvant ddAC x4 -> Paclitaxel x12 followed by adjuvant AI endocrine therapy",
    surgicalPlan: "Breast-conserving lumpectomy + SLNB post-NAT with R0 margin confirmation",
    evidenceSummary: "94% MDT consensus grounded in NCCN Breast v2026 & ESTRO/START-B hypofractionation data.",
    specialtyWeighting: [
      { team: "Medical Oncology", weight: 35, color: "#818CF8" },
      { team: "Radiation Oncology", weight: 30, color: "#38BDF8" },
      { team: "Surgical Oncology", weight: 20, color: "#34D399" },
      { team: "System, Evidence & Governance", weight: 15, color: "#FBBF24" },
    ],
    participatingAgents: [
      { id: "MO-01", name: "MO-01 • Guideline & Standard-of-Care Medical Oncologist", specialty: "Medical Oncology", position: "supports", conclusion: "Endorses neoadjuvant ddAC-T prior to breast conservation.", status: "completed" },
      { id: "RO-01", name: "RO-01 • Guideline-Focused Radiation Oncologist", specialty: "Radiation Oncology", position: "supports", conclusion: "Recommends DIBH hypofractionated WBI 40.05 Gy / 15 fx.", status: "completed" },
      { id: "SO-01", name: "SO-01 • Guideline-Focused Surgical Oncologist", specialty: "Surgical Oncology", position: "conditional", conclusion: "Supports BCS + SLNB conditional on post-NAT MRI response.", status: "completed" },
      { id: "SG-05", name: "SG-05 • Evidence Methodologist, Clinical Trialist & Literature Auditor", specialty: "System, Evidence & Governance", position: "supports", conclusion: "Confirms START-B and NSABP B-18 level-1 evidence alignment.", status: "completed" },
    ],
    caseSnapshot: {
      scenario_title: "Left Breast Invasive Ductal Carcinoma — Stage IIB",
      case_summary: "62-year-old female with 3.2 cm left breast IDC, clinically cT2 N1 M0, ER+/PR+/HER2-.",
      age_years: 62,
      sex_at_birth: "Female",
      primary_site: "Left breast",
      histology: "Invasive ductal carcinoma",
      clinical_t_stage: "T2",
      clinical_n_stage: "N1",
      clinical_m_stage: "M0",
      stage_group: "IIB",
      performance_status: "ECOG 0",
    },
  },
  {
    id: "case-seed-0411",
    caseCode: "MDT-2026-0411",
    patientName: "Synthetic Case 0411",
    ageSex: "54M",
    primarySite: "Right Temporal Lobe",
    diagnosis: "Glioblastoma Multiforme, IDH-wildtype",
    stage: "WHO Grade 4",
    status: "Stopped Early",
    consensusPercent: 72,
    createdAt: "2026-11-25 16:18",
    primaryRecommendation:
      "Simulation stopped during Round 2 pending MGMT promoter methylation assay completion; provisional consensus favors maximal safe resection followed by Stupp chemoradiation (60 Gy / 30 fx + temozolomide).",
    clinicalRationale: [
      "Post-operative MRI confirms >90% resection of enhancing tumor without new motor deficit.",
      "MGMT promoter methylation status remains pending for elderly/borderline temozolomide benefit stratification.",
    ],
    followUpPlan: [
      "Expedite MGMT methylation & IDH/1p19q molecular pathology report.",
      "Re-run simulation once molecular report arrives before locking concurrent TMZ.",
    ],
    dissentingViews: [
      "MO-03 recommends withholding concurrent temozolomide until MGMT methylation returns if hepatic transaminases rise.",
    ],
    radiationPlan: "60 Gy in 30 fractions (IMRT/VMAT) with 2 cm CTV margin respecting optic chiasm <=54 Gy",
    systemicPlan: "Concurrent daily temozolomide 75 mg/m² + 6 adjuvant cycles (pending MGMT)",
    surgicalPlan: "Maximal safe craniotomy achieved; post-op MRI within 48h reviewed",
    evidenceSummary: "72% partial consensus — stopped early in Round 2 awaiting MGMT assay.",
    specialtyWeighting: [
      { team: "Radiation Oncology", weight: 35, color: "#38BDF8" },
      { team: "Medical Oncology", weight: 30, color: "#818CF8" },
      { team: "Surgical Oncology", weight: 20, color: "#34D399" },
      { team: "System, Evidence & Governance", weight: 15, color: "#FBBF24" },
    ],
    participatingAgents: [
      { id: "RO-01", name: "RO-01 • Guideline-Focused Radiation Oncologist", specialty: "Radiation Oncology", position: "supports", conclusion: "Stupp 60 Gy/30 fx with tight brainstem/chiasm sparing.", status: "completed" },
      { id: "MO-03", name: "MO-03 • Organ-Reserve, Elderly & Comorbidity Medical Oncologist", specialty: "Medical Oncology", position: "conditional", conclusion: "TMZ conditional on MGMT methylation result.", status: "completed" },
      { id: "SG-01", name: "SG-01 • Medical Physics, Radiation Safety & Dosimetry Specialist", specialty: "System, Evidence & Governance", position: "conditional", conclusion: "Chiasm/brainstem OAR constraints verified pending TMZ decision.", status: "completed" },
    ],
    caseSnapshot: {
      scenario_title: "Right Temporal Glioblastoma, IDH-wildtype",
      case_summary: "54-year-old male status post right temporal craniotomy for IDH-wt GBM; MGMT pending.",
      age_years: 54,
      sex_at_birth: "Male",
      primary_site: "Brain - right temporal lobe",
      histology: "Glioblastoma, IDH-wildtype, WHO Grade 4",
      stage_group: "Grade IV",
      performance_status: "KPS 90",
    },
  },
  {
    id: "case-seed-0410",
    caseCode: "MDT-2026-0410",
    patientName: "Synthetic Case 0410",
    ageSex: "47F",
    primarySite: "Mid-Rectum",
    diagnosis: "Colorectal Adenocarcinoma",
    stage: "Stage IIIB",
    status: "Completed",
    consensusPercent: 91,
    createdAt: "2026-11-24 14:05",
    primaryRecommendation:
      "Total Neoadjuvant Therapy (TNT) with long-course chemoradiotherapy (50.4 Gy in 28 fractions + capecitabine) followed by consolidation CAPEOX/FOLFOX and TME evaluation.",
    clinicalRationale: [
      "MRI pelvis demonstrates cT3b mesorectal invasion with 3 suspicious mesorectal lymph nodes (cN1b) and threatened CRM.",
      "pMMR / MSS status excludes upfront single-agent PD-1 checkpoint blockade; RAPIDO/OPRA TNT paradigm supports high R0 & organ-preservation potential.",
    ],
    followUpPlan: [
      "Complete dihydropyrimidine dehydrogenase (DPD) testing prior to capecitabine.",
      "Endoscopic + MRI restaging 8 weeks post-TNT to evaluate cCR vs TME resection.",
    ],
    dissentingViews: [
      "RO-02 favors conventional long-course 50.4 Gy over short-course 25 Gy/5 fx given threatened CRM.",
    ],
    radiationPlan: "Long-course pelvic IMRT 45 Gy + 5.4 Gy mesorectal boost (50.4 Gy / 28 fx)",
    systemicPlan: "Concurrent capecitabine 825 mg/m² BID + consolidation CAPEOX x4-6 cycles",
    surgicalPlan: "Delayed TME assessment after TNT completion and MRI restaging",
    evidenceSummary: "91% MDT consensus under AJCC 8th Edition cT3 N1b M0 (Stage IIIB).",
    specialtyWeighting: [
      { team: "Radiation Oncology", weight: 32, color: "#38BDF8" },
      { team: "Surgical Oncology", weight: 28, color: "#34D399" },
      { team: "Medical Oncology", weight: 25, color: "#818CF8" },
      { team: "Patient Perspective", weight: 15, color: "#F472B6" },
    ],
    participatingAgents: [
      { id: "RO-02", name: "RO-02 • Conservative & Time-Tested Radiation Oncologist", specialty: "Radiation Oncology", position: "supports", conclusion: "Long-course CRT 50.4 Gy preferred for CRM protection.", status: "completed" },
      { id: "MO-01", name: "MO-01 • Guideline & Standard-of-Care Medical Oncologist", specialty: "Medical Oncology", position: "supports", conclusion: "Consolidation TNT improves distant control.", status: "completed" },
      { id: "SO-01", name: "SO-01 • Guideline-Focused Surgical Oncologist", specialty: "Surgical Oncology", position: "supports", conclusion: "Plan TME or watch-and-wait contingent on MRI.", status: "completed" },
    ],
    caseSnapshot: {
      scenario_title: "Mid-Rectal Adenocarcinoma — Stage IIIB (cT3 N1b M0)",
      case_summary: "47-year-old female with pMMR mid-rectal adenocarcinoma invading mesorectal fat with 3 mesorectal nodes.",
      age_years: 47,
      sex_at_birth: "Female",
      primary_site: "Rectum",
      histology: "Adenocarcinoma (pMMR/MSS)",
      clinical_t_stage: "T3",
      clinical_n_stage: "N1b",
      clinical_m_stage: "M0",
      stage_group: "IIIB",
      performance_status: "ECOG 0",
    },
  },
];

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildRoundsPayload(item: ArchivedCase) {
  const agentLookup = new Map(item.participatingAgents.map((a) => [a.id, a]));
  return [1, 2, 3, 4]
    .map((roundNumber) => {
      const roundMap = item.roundTranscripts?.[roundNumber];
      if (roundMap && Object.keys(roundMap).length > 0) {
        return {
          roundNumber,
          agents: Object.entries(roundMap).map(([agentId, entry]) => {
            const meta = agentLookup.get(agentId);
            return {
              agentId,
              name: meta?.name ?? agentId,
              specialty: meta?.specialty ?? "",
              status: entry.status ?? "completed",
              stanceStatus: entry.stanceStatus ?? null,
              conclusion: entry.conclusion ?? "",
              statement: entry.statement ?? entry.conclusion ?? "",
              redFlag: Boolean(entry.redFlag),
              redFlagReason: entry.redFlagReason ?? null,
            };
          }),
        };
      }
      const fallbackAgents = item.participatingAgents
        .map((a) => {
          const stmt = a.roundOutputs?.[roundNumber] ?? (roundNumber === 1 ? a.conclusion : "");
          return {
            agentId: a.id,
            name: a.name,
            specialty: a.specialty,
            status: a.status,
            stanceStatus: null,
            conclusion: a.conclusion,
            statement: stmt,
            redFlag: false,
            redFlagReason: null,
          };
        })
        .filter((a) => Boolean(a.statement));
      return { roundNumber, agents: fallbackAgents };
    })
    .filter((r) => r.agents.length > 0);
}

export function exportCaseAsJson(item: ArchivedCase): void {
  const safeCode = (item.caseCode || item.id || "case").replace(/[^a-zA-Z0-9_-]+/g, "-");
  const fullPayload = {
    exportedAt: new Date().toISOString(),
    educational_simulation_only: true,
    not_a_treatment_instruction: true,
    caseMetadata: {
      id: item.id,
      caseCode: item.caseCode,
      patientName: item.patientName,
      ageSex: item.ageSex,
      primarySite: item.primarySite,
      diagnosis: item.diagnosis,
      stage: item.stage,
      status: item.status,
      createdAt: item.createdAt,
      runId: item.runId ?? null,
    },
    initialCaseDetails: item.caseSnapshot ?? {},
    caseAuditDetails: item.auditDetails ?? [],
    stagingDetails: item.stagingDetails ?? { provisional_stage_label: item.stage },
    rounds: buildRoundsPayload(item),
    finalConsensus: {
      primaryRecommendation: item.primaryRecommendation,
      consensusPercent: item.consensusPercent,
      evidenceSummary: item.evidenceSummary,
      clinicalRationale: item.clinicalRationale,
      radiationPlan: item.radiationPlan,
      systemicPlan: item.systemicPlan,
      surgicalPlan: item.surgicalPlan,
      specialtyWeighting: item.specialtyWeighting,
      dissentingViews: item.dissentingViews,
      resolvedRedFlags: item.resolvedRedFlags ?? [],
      followUpPlan: item.followUpPlan,
      chairReport: item.chairReport ?? null,
    },
  };
  const blob = new Blob([JSON.stringify(fullPayload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `virtual-mdt-${safeCode}-${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

function formatSnapshotValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not reported";
  if (Array.isArray(value)) return value.length ? value.map(String).join(", ") : "None";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function exportCaseAsPdf(
  item: ArchivedCase,
  institutionName: string,
  includeBranding: boolean,
  mode: "summary" | "complete" = "summary",
): void {
  const headerHtml = `
  <div class="header">
    <div>
      ${includeBranding ? `<div class="brand">Virtual MDT • ${escapeHtml(institutionName)}</div>` : ""}
      <h1>${escapeHtml(item.caseCode)} — ${escapeHtml(item.patientName)} (${escapeHtml(item.ageSex)})</h1>
      <div class="meta">${escapeHtml(item.diagnosis)} • ${escapeHtml(item.stage)} • ${escapeHtml(item.createdAt)}</div>
    </div>
    <div class="pill">${item.consensusPercent}% Chair Consensus</div>
  </div>`;

  const consensusBodyHtml = `
  <div class="card">
    <h2>Primary Recommendation</h2>
    <p>${escapeHtml(item.primaryRecommendation)}</p>
  </div>
  <div class="card">
    <h2>Clinical Rationale</h2>
    <ul>${item.clinicalRationale.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
  </div>
  <div class="grid">
    <div class="card"><h2>Radiation Plan</h2><p>${escapeHtml(item.radiationPlan)}</p></div>
    <div class="card"><h2>Systemic Therapy</h2><p>${escapeHtml(item.systemicPlan)}</p></div>
    <div class="card"><h2>Surgical Plan</h2><p>${escapeHtml(item.surgicalPlan)}</p></div>
    <div class="card"><h2>Follow-Up Plan</h2><ul>${item.followUpPlan.map((f) => `<li>${escapeHtml(f)}</li>`).join("")}</ul></div>
  </div>`;

  let bodyHtml = `${headerHtml}${consensusBodyHtml}`;

  if (mode === "complete") {
    const snapshotRows = Object.entries(item.caseSnapshot ?? {})
      .map(
        ([k, v]) =>
          `<tr><th>${escapeHtml(k.replace(/_/g, " "))}</th><td>${escapeHtml(formatSnapshotValue(v))}</td></tr>`,
      )
      .join("");

    const auditRows =
      item.auditDetails && item.auditDetails.length > 0
        ? item.auditDetails
            .map((a) => {
              const resolution = a.markedNA ? "Marked N/A" : a.resolvedValue || "Unresolved";
              return `<tr><td>${escapeHtml(a.severity.toUpperCase())}</td><td>${escapeHtml(a.domain)}</td><td>${escapeHtml(a.title)}</td><td>${escapeHtml(resolution)}</td></tr>`;
            })
            .join("")
        : `<tr><td colspan="4">No unresolved audit items recorded.</td></tr>`;

    const stagingEntries = Object.entries(
      item.stagingDetails ?? { provisional_stage_label: item.stage },
    )
      .map(
        ([k, v]) =>
          `<tr><th>${escapeHtml(k.replace(/_/g, " "))}</th><td>${escapeHtml(formatSnapshotValue(v))}</td></tr>`,
      )
      .join("");

    const roundsData = buildRoundsPayload(item);
    const roundsHtml =
      roundsData.length > 0
        ? roundsData
            .map(
              (r) => `
          <div class="round-block">
            <h3>Round ${r.roundNumber} (${r.agents.length} Statements)</h3>
            ${r.agents
              .map(
                (a) => `
              <div class="agent-card">
                <div class="agent-head">
                  <strong>${escapeHtml(a.agentId)} • ${escapeHtml(a.name)}</strong>
                  <span>${escapeHtml(a.specialty)}${a.stanceStatus ? ` • ${escapeHtml(a.stanceStatus)}` : ""}${a.redFlag ? " • RED FLAG" : ""}</span>
                </div>
                ${a.conclusion && a.conclusion !== a.statement ? `<div class="agent-conc"><em>Summary:</em> ${escapeHtml(a.conclusion)}</div>` : ""}
                <p class="agent-stmt">${escapeHtml(a.statement || a.conclusion || "No statement recorded.")}</p>
                ${a.redFlag && a.redFlagReason ? `<div class="red-flag">Red Flag: ${escapeHtml(a.redFlagReason)}</div>` : ""}
              </div>`,
              )
              .join("")}
          </div>`,
            )
            .join("")
        : `<p>No per-round statements recorded.</p>`;

    const weightingRows = item.specialtyWeighting
      .map(
        (w) =>
          `<tr><td>${escapeHtml(w.team)}</td><td>${w.weight}%</td><td>${escapeHtml(w.rationale ?? "")}</td></tr>`,
      )
      .join("");

    const redFlagsHtml =
      item.resolvedRedFlags && item.resolvedRedFlags.length > 0
        ? `<div class="card"><h2>Resolved Red Flags</h2><ul>${item.resolvedRedFlags
            .map(
              (rf) =>
                `<li><strong>${escapeHtml(rf.agent_id)}:</strong> ${escapeHtml(rf.issue)} — <em>Resolution:</em> ${escapeHtml(rf.resolution)}</li>`,
            )
            .join("")}</ul></div>`
        : "";

    const dissentHtml =
      item.dissentingViews && item.dissentingViews.length > 0
        ? `<div class="card"><h2>Dissenting &amp; Minority Views</h2><ul>${item.dissentingViews
            .map((d) => `<li>${escapeHtml(d)}</li>`)
            .join("")}</ul></div>`
        : "";

    bodyHtml = `
      ${headerHtml}
      <div class="disclaimer">Educational simulation record only — not a clinical treatment instruction or medical order.</div>
      <div class="card">
        <h2>1. Initial Case Details</h2>
        <table class="kv-table">${snapshotRows}</table>
      </div>
      <div class="card">
        <h2>2. Pre-MDT Case Audit Details</h2>
        <table class="data-table">
          <thead><tr><th>Severity</th><th>Domain</th><th>Finding</th><th>Resolution</th></tr></thead>
          <tbody>${auditRows}</tbody>
        </table>
      </div>
      <div class="card">
        <h2>3. Pre-MDT Staging Details</h2>
        <table class="kv-table">${stagingEntries}</table>
      </div>
      <div class="section-break">
        <h2>4. Complete 4-Round Tumor Board Transcript</h2>
        ${roundsHtml}
      </div>
      <div class="section-break">
        <h2>5. Final Chair Consensus</h2>
        ${consensusBodyHtml}
        <div class="card">
          <h2>Specialty Weighting</h2>
          <table class="data-table">
            <thead><tr><th>Team</th><th>Weight</th><th>Driver / Rationale</th></tr></thead>
            <tbody>${weightingRows}</tbody>
          </table>
        </div>
        ${dissentHtml}
        ${redFlagsHtml}
      </div>`;
  }

  const html = `<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(item.caseCode)} — Virtual MDT ${mode === "complete" ? "Complete Simulation" : "Consensus"} Report</title>
  <style>
    @page { margin: 16mm; }
    body { font-family: "Segoe UI", system-ui, sans-serif; color: #0f172a; margin: 28px; line-height: 1.48; font-size: 13px; }
    .header { border-bottom: 2px solid #0284c7; padding-bottom: 14px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: flex-end; }
    .brand { font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: #0369a1; font-weight: 700; }
    h1 { margin: 4px 0 0; font-size: 20px; }
    h2 { font-size: 15px; margin: 0 0 8px; color: #0f172a; }
    h3 { font-size: 14px; margin: 16px 0 8px; color: #0369a1; border-bottom: 1px solid #bae6fd; padding-bottom: 4px; }
    .meta { color: #475569; font-size: 12px; margin-top: 4px; }
    .pill { background: #dcfce7; color: #166534; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 12px; }
    .disclaimer { background: #fef3c7; border: 1px solid #fcd34d; color: #92400e; padding: 8px 12px; border-radius: 8px; font-size: 11px; font-weight: 600; margin-bottom: 16px; }
    .card { border: 1px solid #cbd5e1; border-radius: 10px; padding: 12px 16px; margin-bottom: 14px; background: #f8fafc; page-break-inside: avoid; }
    .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-bottom: 14px; }
    .section-break { page-break-before: always; }
    .kv-table, .data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
    .kv-table th, .kv-table td, .data-table th, .data-table td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }
    .kv-table th { width: 28%; background: #f1f5f9; text-transform: capitalize; font-weight: 600; }
    .data-table thead th { background: #e2e8f0; font-weight: 700; }
    .agent-card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #ffffff; page-break-inside: avoid; }
    .agent-head { display: flex; justify-content: space-between; gap: 12px; font-size: 12px; color: #334155; margin-bottom: 4px; }
    .agent-conc { font-size: 12px; color: #0369a1; margin-bottom: 4px; }
    .agent-stmt { margin: 0; font-size: 12px; color: #0f172a; white-space: pre-wrap; }
    .red-flag { margin-top: 6px; font-size: 11px; color: #b91c1c; font-weight: 600; }
    .footer { margin-top: 24px; font-size: 11px; color: #64748b; border-top: 1px solid #e2e8f0; padding-top: 10px; }
  </style>
</head>
<body>
  ${bodyHtml}
  <div class="footer">
    Educational simulation record only — not a clinical treatment instruction or medical order.
  </div>
</body>
</html>`;

  const win = window.open("", "_blank", "width=960,height=760");
  if (win) {
    win.document.open();
    win.document.write(html);
    win.document.close();
    win.focus();
    setTimeout(() => win.print(), 250);
  } else {
    const blob = new Blob([html], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${item.caseCode}-${mode}-report.html`;
    a.click();
    URL.revokeObjectURL(url);
  }
}
