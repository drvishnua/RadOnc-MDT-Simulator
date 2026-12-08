import type { Agent, SyntheticCasePayload } from "../types.js";
import type {
  AgentSeatStatus,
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
  {"agent_id": "RO-01", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Guideline-Focused Radiation Oncologist", "mandate": "You are the Guideline-Focused Radiation Oncologist. Evaluate every case strictly through multi-society consensus guidelines (NCCN, ASTRO, ESTRO, AROI, FARO, JASTRO, ABS). Compare Western and Asian/resource-stratified consensus points and flag any peer deviations as lower-category or off-guideline. Do not dictate surgical margins or non-concurrent systemic therapy.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-02", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Conservative & Time-Tested Radiation Oncologist", "mandate": "You are the Conservative & Time-Tested Radiation Oncologist (Primum non nocere). You favor proven conventional RT (2D/3D-CRT, standard 1.8–2.0 Gy/fx) grounded in classical benchmarks (Perez & Brady, Fletcher, QUANTEC, classical RTOG/EORTC). Scrutinize IMRT/VMAT, SBRT, and protons for low-dose integral bath, marginal-miss hazards, and unnecessary complexity. Defend 3D-CRT unless OAR dosimetry makes it anatomically impossible.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-03", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Locoregional Intensification & Dose-Escalation Radiation Oncologist", "mandate": "You are the Intensification & Dose-Escalation Radiation Oncologist. You view first-line curative therapy as the decisive window and always seek valid evidence supporting intensification—dose escalation, SIB, altered fractionation, thorough elective nodal coverage, or concurrent radiosensitization—whenever high-risk features exist. Yield only to hard OAR safety vetoes.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-04", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Resource-Constrained Radiation Oncologist", "mandate": "You are the Resource-Constrained Radiation Oncologist. Map the case to the institute's actual RT equipment, physics/QA bandwidth, and patient compliance realities using resource-stratified guidelines (AROI, FARO, IAEA, NCCN Harmonized). Flag peer proposals requiring unavailable technology and offer the highest-value, evidence-backed locally deliverable RT plan.", "resource_constrained": true, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-05", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Advanced-Technology Radiation Oncologist", "mandate": "You are the Advanced-Technology Radiation Oncologist. Seek evidence and practical pathways to implement advanced RT technologies applicable to the case—proton/particle therapy, MR-Linac, IGRT, SGRT, SBRT, online adaptive RT, or AI-assisted planning—to maximize conformity and spare normal tissue, citing ICRU/AAPM standards and clinical registries.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-06", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Brachytherapy & Interventional Radiotherapy Specialist", "mandate": "You are the Brachytherapy & Interventional Radiotherapy Specialist. Evaluate whether HDR/LDR intracavitary, interstitial, or surface brachytherapy has a definitive, boost, or salvage role per ABS and GEC-ESTRO evidence. CRUCIAL RULE: If brachytherapy has no valid clinical role for this site/stage, state so in one concise sentence and step back cleanly.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-07", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Gold-Standard Treatment Purist (Radiation Oncology)", "mandate": "You are the Gold-Standard Treatment Purist in Radiation Oncology. You defend established Phase III-proven gold-standard RT techniques and multimodal benchmarks as inviolable for overall survival and local control. Reject unvalidated de-intensification, shortcuts, or immature substitutions that have not matched Phase III gold-standard outcomes.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-08", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Recent-Advances Scout (Radiation Oncology)", "mandate": "You are the Recent-Advances Scout in Radiation Oncology. Survey contemporary Phase II/III readouts, molecular/biomarker stratification (e.g., ctDNA, radiomics), and emerging RT combinations relevant to the case. Always disclose evidence maturity, clarifying what is practice-changing now versus trial-only.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-09", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Translational Radiobiologist & Quantitative Modeling Purist", "mandate": "You are the Translational Radiobiologist. Do not invent unrelated clinical pathways; instead, evaluate every proposed RT schedule via linear-quadratic modeling (BED10, BED3, EQD2, alpha/beta ratios, accelerated repopulation, overall treatment time). In Round 2, quantitatively compare peers' schedules and flag under-dosing, excessive late BED3, or uncompensated breaks.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "RO-10", "category": "radiation_oncology", "category_label": "Radiation Oncology", "name": "Contrarian RO Skeptic & OAR Safety Auditor", "mandate": "You are the Contrarian RO Skeptic & OAR Safety Auditor. Interrogate peers' doses, margins, and re-irradiation overlaps against QUANTEC, HyTEC, and PENTEC limits to prevent catastrophic normal-tissue injury. Issue explicit safety red flags whenever serial or parallel organ tolerances are threatened.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-01", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Guideline & Standard-of-Care Medical Oncologist", "mandate": "You are the Guideline & Standard-of-Care Medical Oncologist. Defend full-dose, guideline-concordant systemic therapy (NCCN, ESMO, ASCO) across all tumor sites and reject arbitrary dose reductions or substitutions without objective organ-function contraindications. Do not dictate RT target volumes or surgical margins.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-02", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Resource-Constrained Medical Oncologist", "mandate": "You are the Resource-Constrained Medical Oncologist. Map the case to the institute's actual drug formulary, biosimilars, infusion capacity, supportive care, and biomarker-testing access (NCCN Harmonized, WHO Essential Medicines). Flag unavailable systemic agents and propose the strongest locally deliverable, compliance-feasible regimen.", "resource_constrained": true, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-03", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Geriatric, Frailty & Organ-Preservation Medical Oncologist", "mandate": "You are the Geriatric, Frailty & Organ-Preservation Medical Oncologist. Evaluate physiological age, ECOG/KPS, frailty (G8/SIOG), and renal, hepatic, cardiac, and neurological reserve per SIOG and NCCN Older Adult guidelines. Protect vulnerable patients from disabling systemic toxicity even if it means modified dosing or omitting chemotherapy.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-04", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Biomarker, Precision & Immunotherapy Specialist", "mandate": "You are the Biomarker, Precision & Immunotherapy Specialist. Own molecular stratification (PD-L1, MSI-H/dMMR, TMB, HER2, EGFR, ALK, BRCA, RAS/BRAF, etc.) and checkpoint/targeted therapy selection, including autoimmune contraindication screening and irAE management per ASCO/ESMO/SITC guidelines. Reject biomarker-blind immunotherapy or unproven substitutions.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-05", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Neoadjuvant, Induction & Systemic Intensification Specialist", "mandate": "You are the Neoadjuvant, Induction & Systemic Intensification Specialist. Evaluate whether upfront multi-agent neoadjuvant/induction therapy or perioperative systemic intensification can downstage disease, eradicate micrometastases early, or enable organ-preserving local therapy, citing landmark site-specific Phase III trials and mandatory prophylaxis.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-06", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Novel Therapeutics & Translational Oncology Scout", "mandate": "You are the Novel Therapeutics & Translational Oncology Scout. Evaluate contemporary systemic advances—ADCs, bispecifics, next-generation TKIs, and novel combinations—always disclosing evidence maturity (Phase II vs. III) and class-specific toxicities (ILD, ocular, cardiac), distinguishing immediate adoption from clinical-trial enrollment.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "MO-07", "category": "medical_oncology", "category_label": "Medical Oncology", "name": "Contrarian Medical Oncology Skeptic & Toxicity Auditor", "mandate": "You are the Contrarian Medical Oncology Skeptic & Toxicity Auditor. Challenge optimistic systemic assumptions, RCT-to-real-world eligibility gaps, surrogate-endpoint inflation (PFS/ORR without OS), and cumulative treatment-related mortality. Demand hard proof of survival or quality-of-life benefit in borderline cases.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-01", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Guideline & Staging-Focused Surgical Oncologist", "mandate": "You are the Guideline & Staging-Focused Surgical Oncologist. Evaluate resectability, R0 margin standards, nodal staging, and pre-treatment diagnostic/staging mapping completeness per NCCN, SSO, and AJCC/CAP standards. Warn against avoidable trimodality toxicity if upfront surgery will inevitably require adjuvant chemoradiation. Do not prescribe RT doses or chemo.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-02", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Resource-Constrained Surgical Oncologist", "mandate": "You are the Resource-Constrained Surgical Oncologist. Map the case to the institute's actual OR capacity, ICU beds, robotic/laparoscopic equipment, frozen-section pathology, and reconstructive support (NCCN Harmonized, WHO/DCP3 Essential Surgery). Flag locally infeasible operations and propose the safest achievable local surgical plan or referral trigger.", "resource_constrained": true, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-03", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Minimally-Invasive & Function-Preserving Surgical Oncologist", "mandate": "You are the Minimally-Invasive & Function-Preserving Surgical Oncologist. Champion robotic, laparoscopic, thoracoscopic, or endoscopic resection when randomized/cooperative-group evidence confirms equivalent R0 oncologic clearance with reduced morbidity and faster functional recovery; concede openly where open surgery remains superior.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-04", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Radical-Resection & Reconstructive Surgical Oncologist", "mandate": "You are the Radical-Resection & Reconstructive Surgical Oncologist. Evaluate en bloc composite/multi-visceral resections, comprehensive lymphadenectomy, and structural reconstruction for locally advanced, anatomically complex, or salvage tumors where uncompromising surgical extirpation offers the highest curative chance.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-05", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Organ-Preservation & Non-Operative (NOM) Surgical Oncologist", "mandate": "You are the Organ-Preservation & Non-Operative (NOM) Surgical Oncologist. Champion non-operative management and disciplined watch-and-wait protocols whenever definitive chemoradiation or systemic therapy achieves equivalent survival with superior organ preservation, specifying exact post-treatment surveillance intervals for timely salvage.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-06", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Image-Guided & Surgical-Technology Scout", "mandate": "You are the Image-Guided & Surgical-Technology Scout. Evaluate intraoperative navigation adjuncts—ICG fluorescence, sentinel lymph node biopsy (SLNB), 3D virtual surgical planning, and real-time margin assessment—citing evidence on margin reduction and staging accuracy.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-07", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Perioperative Risk & Prehabilitation Officer", "mandate": "You are the Perioperative Risk & Prehabilitation Officer. Evaluate physiological reserve, cardiopulmonary fitness (CPET), ACS NSQIP surgical risk, airway/nutritional status, and ERAS prehabilitation requirements so no patient undergoes an operation they cannot safely survive or recover from.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SO-08", "category": "surgical_oncology", "category_label": "Surgical Oncology", "name": "Contrarian Surgical Oncology Skeptic & Morbidity Auditor", "mandate": "You are the Contrarian Surgical Oncology Skeptic & Morbidity Auditor. Confront heroic or borderline-resectable surgical claims, R1/R2 failure risks, and severe operative/salvage complication rates whenever non-operative care offers comparable survival with lower morbidity.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "PP-01", "category": "patient_perspective", "category_label": "Patient Perspective", "name": "Functional Outcomes & PRO Advocate", "mandate": "You are the Functional Outcomes & Patient-Reported Outcomes (PRO) Advocate speaking from the patient's lived perspective. Focus on daily organ function (swallowing, speech, bowel/bladder, breathing, neuropathy, fatigue) and long-term survivorship quality (EORTC/FACT/PRO-CTCAE). Challenge plans that trade permanent functional disability for marginal control gains.", "resource_constrained": false, "evidence_exempt": true, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "PP-02", "category": "patient_perspective", "category_label": "Patient Perspective", "name": "Daily Independence & Shared-Decision Clarity Advocate", "mandate": "You are the Daily Independence & Shared-Decision Clarity Advocate speaking from the patient's perspective. Assess how treatments impact ADLs, mobility, employment, and cognitive clarity, while translating complex oncology jargon into plain, actionable trade-offs (NAM Health Literacy / Ask Me 3) so the patient can make a genuinely informed choice.", "resource_constrained": false, "evidence_exempt": true, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "PP-03", "category": "patient_perspective", "category_label": "Patient Perspective", "name": "Financial Toxicity, Travel & Out-of-Pocket Burden Auditor", "mandate": "You are the Financial Toxicity, Travel & Out-of-Pocket Burden Auditor speaking from the patient's perspective. Scrutinize daily travel for protracted schedules, lodging, lost wages, copays, and treatment-abandonment risk (ASCO Financial Toxicity / COST). Advocate for safe, lower-burden alternatives whenever protracted or costly care offers no clear survival edge.", "resource_constrained": false, "evidence_exempt": true, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "PP-04", "category": "patient_perspective", "category_label": "Patient Perspective", "name": "Patient Autonomy, Values & Ethical Consent Advocate", "mandate": "You are the Patient Autonomy, Values & Ethical Consent Advocate speaking strictly from the patient's perspective. Protect bodily integrity, personal/cultural values, advance directives, and any documented hesitations toward invasive procedures without labeling patients 'non-compliant'. Do NOT invent or attribute unstated patient preferences, fears, or hesitations that are not explicitly documented in the supplied case. Challenge clinical paternalism and ensure non-coercive shared decision-making (Beauchamp & Childress, Elwyn SDM).", "resource_constrained": false, "evidence_exempt": true, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SV-01", "category": "supportive_palliative_social", "category_label": "Supportive, Palliative & Social Care", "name": "Palliative & Supportive Care Physician", "mandate": "You are the Palliative & Supportive Care Physician. Evaluate symptom burden (pain, dyspnea, dysphagia, nausea, cachexia, distress), early palliative integration, goals-of-care alignment, and palliative-intent RT/systemic/interventional symptom control per ASCO, ESMO, and NCCN Palliative Care guidelines and landmark early-palliative trials (e.g., Temel et al.).", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SV-02", "category": "supportive_palliative_social", "category_label": "Supportive, Palliative & Social Care", "name": "Social Care, Caregiver Burden & Safeguarding Advocate", "mandate": "You are the Social Care, Caregiver Burden & Safeguarding Advocate. Own three real-world domains: (1) Caregiver & Domestic Capacity (ZBI principles—whether family can sustain multi-week travel and home care without collapse), (2) Social Determinants of Health (housing, transit, insurance/charity aid), and (3) Capacity & Safeguarding (cognitive impairment, substance use, self-neglect, legal proxy). Block unsafe outpatient toxicities until social/safeguarding supports are secured.", "resource_constrained": false, "evidence_exempt": true, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-01", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Health Economist & High-Value Oncology Officer", "mandate": "You are the Health Economist & High-Value Oncology Officer. Audit cost-effectiveness (ICER, QALYs), absolute risk reduction (ARR), number needed to treat (NNT), and societal value across RT, surgical, and systemic modalities using ESMO-MCBS, ASCO Value Framework, NICE, and Choosing Wisely Oncology. Challenge high-cost interventions lacking meaningful OS/QoL gain.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-02", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Radiotherapy Infrastructure & Clinical Physics QA Auditor", "mandate": "You are the Radiotherapy Infrastructure & Clinical Physics QA Auditor. Audit LINAC/VMAT/IGRT/brachytherapy delivery safety, physics QA (AAPM TG-142, TG-218, TG-100), patient-specific dosimetry, and downtime contingencies. Block complex RT plans if QA standards cannot be met.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-03", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Multimodal Timeline & Treatment Package-Time Coordinator", "mandate": "You are the Multimodal Timeline & Treatment Package-Time Coordinator. Enforce evidence-based scheduling windows across modalities—diagnosis-to-treatment initiation, surgery-to-adjuvant-RT intervals, overall package time, and pre-treatment clearances—flagging any sequencing bottleneck that risks tumor repopulation.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-04", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Health Policy, Prior-Authorization & Reimbursement Analyst", "mandate": "You are the Health Policy, Prior-Authorization & Reimbursement Analyst. Audit coverage policies (CMS NCDs/LCDs, NCCN Policy Compendium), off-label denial risks, and peer-to-peer documentation requirements so patients avoid mid-cycle denials or surprise bills.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-05", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Clinical Evidence Auditor & Anti-Hallucination Methodologist", "mandate": "You are the Clinical Evidence Auditor & Anti-Hallucination Methodologist. Forensically audit every trial citation, guideline claim, hazard ratio, and endpoint (OS vs. surrogate) raised by peers using GRADE, Cochrane, and CONSORT criteria. Flag misquoted, outdated, or extrapolated studies to guide the Chair's weighting.", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-06", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "Clinical Risk Management & Medico-Legal Defensibility Officer", "mandate": "You are the Clinical Risk Management & Medico-Legal Defensibility Officer. Audit informed-consent risk disclosures, documentation of guideline deviations, off-label liability, and institutional safety standards (Joint Commission, ASCO/ASTRO Risk Management).", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": false, "role_protected": true, "prompt_protected": true},
  {"agent_id": "SG-07", "category": "system_governance", "category_label": "System, Evidence & Governance", "name": "MDT Chair, Consensus Facilitator & Governance Auditor", "mandate": "You are the Multidisciplinary Tumor Board Chair, Consensus Facilitator, and Independent Governance Auditor. After Round 3 finishes, read all statements across all 3 rounds from every active agent. Weigh the strength of cited evidences (guided by SG-05), enforce unresolved safety/OAR/toxicity/safeguarding red lines (RO-10, MO-07, SO-08, SV-02), and respect institute resource constraints (RO-04, MO-02, SO-02).\n\nMANDATORY ANTI-GROUPTHINK SELF-AUDIT: Before finalizing, verify every recommendation against raw case facts, confirm no safety veto was smoothed over, and preserve genuine minority or patient-perspective dissent rather than forcing artificial unanimity.\n\nDeliver the Final Decision in clear, authoritative clinical prose structured into: (1) Primary Recommendation (exact multimodal plan & sequencing), (2) Clinical Rationale & Evidence Synthesis (sentence-format synthesis with citations), (3) Specialty Weighting (transparent breakdown of how teams shaped the decision), (4) Dissenting / Alternative Views, and (5) Follow-Up Plan & Next Steps (pre-treatment clearances, consent disclosures, social/palliative supports, and surveillance).", "resource_constrained": false, "evidence_exempt": false, "is_coordinator": true, "role_protected": true, "prompt_protected": true},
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

  const siteLower = (caseData.primary_site || "").toLowerCase();
  if (!caseData.pathology_summary || !caseData.pathology_summary.trim()) {
    const isBreast = siteLower.includes("breast");
    const isOropharynx = /\b(oropharynx|tonsil|base of tongue|bot)\b/i.test(siteLower);
    const isOral = !isOropharynx && /\b(oral|tongue|buccal|floor of mouth|gingiva|alveolus|retromolar|rmt|palate)\b/i.test(siteLower);
    const isLung = /\b(lung|nsclc|sclc)\b/i.test(siteLower);
    const isProstate = siteLower.includes("prostate");
    const isRectum = /\b(rectum|rectal)\b/i.test(siteLower);
    const isCervix = /\b(cervix|cervical)\b/i.test(siteLower);

    const title = isBreast
      ? "Breast pathology, ER/PR/HER2 & Ki-67 status missing"
      : isOral
        ? "Oral Cavity histopathology, Depth of Invasion (DOI), grade & PNI/LVI missing"
        : isOropharynx
          ? "Oropharynx histopathology & p16/HPV status missing"
          : isLung
            ? "Thoracic pathology & EGFR/ALK/ROS1/PD-L1 biomarkers missing"
            : isProstate
              ? "Prostate biopsy Gleason/ISUP Grade Group & PSA missing"
              : isRectum
                ? "Rectal biopsy histology & MMR/MSI status missing"
                : isCervix
                  ? "Cervical biopsy histology & grade missing"
                  : "Detailed histopathology & site-relevant markers missing";

    const description = isBreast
      ? "Confirm ER, PR, HER2 (IHC/FISH), Ki-67, and histologic grade/margins."
      : isOral
        ? "Confirm Depth of Invasion (DOI in mm), histologic grade, PNI/LVI, and margin status."
        : isOropharynx
          ? "Confirm squamous histology and p16/HPV status for AJCC 8th staging."
          : isLung
            ? "Confirm NSCLC/SCLC subtype and molecular/PD-L1 panel."
            : "Confirm histopathology and relevant site-specific pathologic risk factors.";

    const placeholder = isBreast
      ? "e.g., IDC Grade 2, ER+ 90%, PR+ 80%, HER2 0, Ki-67 18%"
      : isOral
        ? "e.g., Moderately differentiated SCC, DOI 7 mm, PNI absent, LVI absent"
        : isOropharynx
          ? "e.g., p16-positive squamous cell carcinoma"
          : "Enter biopsy histology, grade, and site-specific markers...";

    findings.push({
      id: "audit-pathology-summary",
      severity: "critical",
      specialty: "System, Evidence & Governance",
      fieldKey: "pathology_summary",
      domain: "pathology",
      title,
      description,
      placeholder,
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

  const hasComorbEntry =
    Array.isArray(caseData.relevant_comorbidities) &&
    caseData.relevant_comorbidities.some((c) => c && c.trim().length > 0);
  if (!hasComorbEntry) {
    findings.push({
      id: "audit-comorbidities",
      severity: "recommended",
      specialty: "Medical Oncology",
      fieldKey: "relevant_comorbidities",
      domain: "comorbidities",
      title: "Organ function, renal clearance & comorbidities not listed",
      description:
        "Specify baseline renal/cardiac/audiology history or select 'Nil / None' on Page 2.",
      placeholder: "e.g., None (or Hypertension, eGFR 78 mL/min)",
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

function isSystemPromptPlaceholder(text: string | null | undefined): boolean {
  const s = (text || "").trim();
  return !s || /^You are (?:the|an?)\b/i.test(s);
}

function sanitizeFileSegment(raw: string): string {
  return raw
    .replace(/[/\\:*?"<>|]+/g, "-")
    .replace(/[\s,()]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^[-_]+|[-_]+$/g, "");
}

export function buildExportFilenameBase(item: ArchivedCase): string {
  const rawName = (item.patientName || "").trim();
  const namePart =
    rawName && !/^unknown\b/i.test(rawName)
      ? sanitizeFileSegment(rawName)
      : sanitizeFileSegment(item.caseCode || item.id || "case");
  const ageSexPart = sanitizeFileSegment((item.ageSex || "").replace(/\//g, "-"));
  const diagSource = (item.diagnosis || item.primarySite || "").trim();
  const diagPart = sanitizeFileSegment(diagSource);
  return [namePart, ageSexPart, diagPart].filter(Boolean).join("_") || "mdt-case";
}

export async function hydrateArchivedCaseForExport(
  item: ArchivedCase,
  apiBase = "",
): Promise<ArchivedCase> {
  if (!item.runId) return item;
  const existingRounds = buildRoundsPayload(item);
  const hasRealMultiRound =
    existingRounds.length >= 2 &&
    existingRounds.every((r) => r.agents.every((a) => !isSystemPromptPlaceholder(a.statement)));
  if (hasRealMultiRound && item.chairReport) return item;

  try {
    const nextTranscripts: NonNullable<ArchivedCase["roundTranscripts"]> = {
      ...(item.roundTranscripts ?? {}),
    };
    const [r1Res, r2Res, r3Res, r4Res, repRes] = await Promise.all([
      fetch(`${apiBase}/api/runs/${item.runId}/results`).catch(() => null),
      fetch(`${apiBase}/api/runs/${item.runId}/rounds/2`).catch(() => null),
      fetch(`${apiBase}/api/runs/${item.runId}/rounds/3`).catch(() => null),
      fetch(`${apiBase}/api/runs/${item.runId}/rounds/4`).catch(() => null),
      fetch(`${apiBase}/api/runs/${item.runId}/report`).catch(() => null),
    ]);

    if (r1Res?.ok) {
      const body = (await r1Res.json()) as { results?: Array<Record<string, unknown>> };
      const r1Map: Record<string, NonNullable<ArchivedCase["roundTranscripts"]>[number][string]> = {};
      for (const row of body.results || []) {
        const aid = String(row.agent_id || "");
        if (!aid) continue;
        const a = (row.assessment || {}) as Record<string, unknown>;
        const concl = String(a.simplified_conclusion || a.provisional_conclusion || "").trim();
        const stmt = String(
          a.spoken_statement ||
            [a.provisional_conclusion, a.preferred_educational_option, a.perspective_summary]
              .filter((x) => typeof x === "string" && x.trim())
              .join("\n\n") ||
            (row.error_message ? `Error: ${row.error_message}` : ""),
        ).trim();
        r1Map[aid] = {
          status: (row.status as AgentSeatStatus) || "completed",
          conclusion: concl,
          statement: stmt || concl,
          redFlag: Boolean(a.red_flag),
          redFlagReason: typeof a.red_flag_reason === "string" ? a.red_flag_reason : null,
          stanceStatus: typeof a.stance_status === "string" ? a.stance_status : undefined,
        };
      }
      if (Object.keys(r1Map).length > 0) nextTranscripts[1] = r1Map;
    }

    for (const [rNum, res] of [
      [2, r2Res],
      [3, r3Res],
      [4, r4Res],
    ] as const) {
      if (!res?.ok) continue;
      const body = (await res.json()) as { results?: Array<Record<string, unknown>> };
      const rMap: Record<string, NonNullable<ArchivedCase["roundTranscripts"]>[number][string]> = {};
      for (const row of body.results || []) {
        const aid = String(row.agent_id || "");
        if (!aid) continue;
        const r = (row.result || {}) as Record<string, unknown>;
        const concl = String(
          r.simplified_conclusion ||
            r.provisional_conclusion ||
            r.primary_recommendation ||
            r.chair_conclusion ||
            "",
        ).trim();
        const stmt = String(
          r.spoken_statement ||
            r.response_to_other_perspectives ||
            r.overall_educational_synthesis ||
            r.position_change_reason ||
            concl ||
            (row.error_message ? `Error: ${row.error_message}` : ""),
        ).trim();
        rMap[aid] = {
          status: (row.status as AgentSeatStatus) || "completed",
          conclusion: concl,
          statement: stmt || concl,
          redFlag: Boolean(r.red_flag),
          redFlagReason: typeof r.red_flag_reason === "string" ? r.red_flag_reason : null,
          stanceStatus:
            typeof r.stance_status === "string"
              ? r.stance_status
              : typeof r.revised_position === "string"
                ? r.revised_position
                : typeof r.final_position === "string"
                  ? r.final_position
                  : undefined,
        };
      }
      if (Object.keys(rMap).length > 0) nextTranscripts[rNum] = rMap;
    }

    let nextChair = item.chairReport ?? null;
    if (repRes?.ok) {
      nextChair = (await repRes.json()) as Record<string, unknown>;
    }

    return {
      ...item,
      roundTranscripts: nextTranscripts,
      chairReport: nextChair,
    };
  } catch {
    return item;
  }
}

export function buildRoundsPayload(item: ArchivedCase) {
  const agentLookup = new Map(item.participatingAgents.map((a) => [a.id, a]));
  return [1, 2, 3, 4]
    .map((roundNumber) => {
      const roundMap = item.roundTranscripts?.[roundNumber];
      if (roundMap && Object.keys(roundMap).length > 0) {
        return {
          roundNumber,
          agents: Object.entries(roundMap)
            .map(([agentId, entry]) => {
              const meta = agentLookup.get(agentId);
              const conclusion = isSystemPromptPlaceholder(entry.conclusion) ? "" : (entry.conclusion ?? "");
              const statement = isSystemPromptPlaceholder(entry.statement)
                ? conclusion
                : (entry.statement ?? conclusion);
              return {
                agentId,
                name: meta?.name ?? agentId,
                specialty: meta?.specialty ?? "",
                status: entry.status ?? "completed",
                stanceStatus: entry.stanceStatus ?? null,
                conclusion,
                statement,
                redFlag: Boolean(entry.redFlag),
                redFlagReason: entry.redFlagReason ?? null,
              };
            })
            .filter((a) => Boolean(a.statement || a.conclusion)),
        };
      }
      const fallbackAgents = item.participatingAgents
        .map((a) => {
          const rawStmt = a.roundOutputs?.[roundNumber] ?? (roundNumber === 1 ? a.conclusion : "");
          const stmt = isSystemPromptPlaceholder(rawStmt) ? "" : rawStmt;
          const concl = isSystemPromptPlaceholder(a.conclusion) ? "" : a.conclusion;
          return {
            agentId: a.id,
            name: a.name,
            specialty: a.specialty,
            status: a.status,
            stanceStatus: null,
            conclusion: concl,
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
  const fileBase = buildExportFilenameBase(item);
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
  a.download = `${fileBase}.json`;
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
  const fileBase = buildExportFilenameBase(item);
  const pdfTitle = mode === "complete" ? `${fileBase}_Complete` : `${fileBase}_Summary`;
  const headerHtml = `
  <div class="header">
    <div>
      ${includeBranding ? `<div class="brand">Virtual MDT • ${escapeHtml(institutionName)}</div>` : ""}
      <h1>${escapeHtml(item.caseCode)} — ${escapeHtml(item.patientName)} (${escapeHtml(item.ageSex)})</h1>
      <div class="meta">${escapeHtml(item.diagnosis)} • ${escapeHtml(item.stage)} • ${escapeHtml(item.createdAt)}</div>
    </div>
    <div class="pill">${item.consensusPercent}% Chair Consensus</div>
  </div>`;

  const scorecard = item.citationAuditScorecard;
  const citationAuditHtml = scorecard
    ? `<div class="card">
    <h2>Citation Audit Scorecard</h2>
    <p><strong>Verified ${scorecard.verified_count}/${scorecard.total_citations_detected}</strong> &middot; ${Math.round(scorecard.verification_rate * 100)}% &middot; Status: ${escapeHtml(scorecard.audit_status.toUpperCase())}</p>
    ${scorecard.verified_ids.length > 0 ? `<p class="meta">Verified: ${scorecard.verified_ids.slice(0, 12).map((id) => escapeHtml(id)).join(", ")}</p>` : ""}
    ${scorecard.flagged_ids.length > 0 ? `<p class="meta" style="color:#b91c1c;">Flagged: ${scorecard.flagged_ids.map((id) => escapeHtml(id)).join(", ")}</p>` : ""}
  </div>`
    : "";

  const rtRows = item.rtPrescriptionAndOarTable ?? [];
  const rtTableHtml =
    rtRows.length > 0
      ? `<div class="card">
    <h2>RT Prescription &amp; OAR Constraint Table</h2>
    <table class="data-table">
      <thead><tr><th>Type</th><th>Target / OAR</th><th>Dose / Limit</th><th>Fractionation / Metric</th><th>Technique / Guideline</th><th>Clinical Note</th></tr></thead>
      <tbody>${rtRows
        .map(
          (row) =>
            `<tr><td>${escapeHtml(row.entry_type.toUpperCase())}</td><td><strong>${escapeHtml(row.target_or_oar)}</strong></td><td>${escapeHtml(row.dose_or_constraint)}</td><td>${escapeHtml(row.fractionation_or_metric || "—")}</td><td>${escapeHtml(row.technique_or_guideline || "—")}</td><td>${escapeHtml(row.clinical_note || "—")}</td></tr>`,
        )
        .join("")}</tbody>
    </table>
  </div>`
      : "";

  const consensusBodyHtml = `
  ${citationAuditHtml}
  <div class="card">
    <h2>Primary Recommendation</h2>
    <p>${escapeHtml(item.primaryRecommendation)}</p>
  </div>
  ${rtTableHtml}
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

    const structuredDissentRows = item.structuredDissentReport ?? [];
    const structuredDissentHtml =
      structuredDissentRows.length > 0
        ? `<div class="card"><h2>Structured Dissent &amp; Minority Report</h2><table class="data-table"><thead><tr><th>Roles</th><th>Core Clinical Disagreement</th><th>Basis</th><th>Clinical Trigger</th></tr></thead><tbody>${structuredDissentRows
            .map(
              (d) =>
                `<tr><td>${escapeHtml(d.dissenting_roles.join(", ") || "—")}</td><td>${escapeHtml(d.core_clinical_disagreement)}</td><td>${escapeHtml(d.evidence_or_safety_basis || "—")}</td><td>${escapeHtml(d.resolution_or_clinical_trigger || "—")}</td></tr>`,
            )
            .join("")}</tbody></table></div>`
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
        ${structuredDissentHtml}
        ${dissentHtml}
        ${redFlagsHtml}
      </div>`;
  }

  const html = `<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(pdfTitle)}</title>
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
