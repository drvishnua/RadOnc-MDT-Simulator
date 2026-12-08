import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  API_BASE,
  buildSmartScenarioTitle,
  CASE_DRAFT_KEY,
  caseSnapshotToForm,
  emptyForm,
  linesToList,
  optionalText,
  replyToIntakeSessionApi,
} from "./caseFormHelpers.js";
import TopNavbar from "./components/vmdt/TopNavbar.js";
import UserProfileDrawer from "./components/vmdt/UserProfileDrawer.js";
import { useVmdtTheme } from "./hooks/useVmdtTheme.js";
import Page1Hall from "./pages/Page1Hall.js";
import Page2Intake from "./pages/Page2Intake.js";
import Page3Audit from "./pages/Page3Audit.js";
import Page4Simulation from "./pages/Page4Simulation.js";
import Page5Decision from "./pages/Page5Decision.js";
import Page6PastCases from "./pages/Page6PastCases.js";
import PageEvidenceGrid from "./pages/PageEvidenceGrid.js";
import Page7Agents from "./pages/Page7Agents.js";
import Page8Settings, { type SettingsCategoryId } from "./pages/Page8Settings.js";
import type {
  Agent,
  BatchAgentResult,
  BatchRunSummary,
  FinalMDTReport,
  IntakeScreening,
  IntakeSessionState,
  PatientDetail,
  PreMDTStagingAssessment,
  RoundAgentResult,
  RoundSummary,
  Runtime,
  StagingUserResolution,
  SyntheticCasePayload,
} from "./types.js";
import {
  buildDefaultAuditFindings,
  exportCaseAsJson,
  exportCaseAsPdf,
  hydrateArchivedCaseForExport,
  mapBackendAgentsToVmdtConfigs,
  SEED_ARCHIVED_CASES,
  TEAM_DEFINITIONS,
} from "./utils/vmdtRoster.js";
import {
  DEFAULT_PROFILE,
  DEFAULT_SETTINGS,
  type AgentSeatStatus,
  type ArchivedCase,
  type AuditFinding,
  type SeatRedFlagMeta,
  type TeamId,
  type UserProfile,
  type VmdtAgentConfig,
  type VmdtPageId,
  type VmdtSettings,
} from "./virtualMdtTypes.js";

const SETTINGS_KEY = "vmdt-settings-v1";
const PROFILE_KEY = "vmdt-profile-v1";
const ARCHIVE_KEY = "vmdt-archived-cases-v1";
const AGENT_OVERRIDES_KEY = "vmdt-agent-overrides-v3";

function loadJson<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

async function readApiError(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown; message?: string };
    const detail = body.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item) => {
          if (typeof item === "string") return item;
          if (item && typeof item === "object") {
            const rec = item as { loc?: unknown[]; msg?: string };
            const loc = Array.isArray(rec.loc) ? rec.loc.filter((p) => p !== "body").join(".") : "";
            return loc && rec.msg ? `${loc}: ${rec.msg}` : rec.msg || JSON.stringify(item);
          }
          return String(item);
        })
        .join("; ");
    }
    if (detail && typeof detail === "object") {
      const rec = detail as { message?: string; msg?: string };
      return rec.message || rec.msg || JSON.stringify(detail);
    }
    return body.message || fallback;
  } catch {
    return fallback;
  }
}

const ACTIVE_RUN_SESSION_KEY = "radonc_vmdt_active_run_v1";

interface ActiveRunMeta {
  runId: string;
  status: "running" | "paused";
  activeRound: 1 | 2 | 3 | 4;
  activeSpeakerId: string | null;
  completedCount: number;
  totalCount: number;
  patientId?: string | null;
  caseVersionId?: string | null;
  patientName?: string;
  ageSex?: string;
  primarySite?: string;
  diagnosis?: string;
  stage?: string;
  createdAt?: string;
  caseSnapshot?: Record<string, unknown>;
}

function loadActiveRunSession(): ActiveRunMeta | null {
  try {
    const raw = window.sessionStorage.getItem(ACTIVE_RUN_SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ActiveRunMeta;
    return parsed?.runId ? parsed : null;
  } catch {
    return null;
  }
}

function saveActiveRunSession(meta: ActiveRunMeta | null): void {
  try {
    if (meta) {
      const safeMeta: Omit<ActiveRunMeta, "patientId" | "patientName" | "ageSex" | "caseSnapshot"> = {
        runId: meta.runId,
        status: meta.status,
        activeRound: meta.activeRound,
        activeSpeakerId: meta.activeSpeakerId,
        completedCount: meta.completedCount,
        totalCount: meta.totalCount,
        caseVersionId: meta.caseVersionId,
        primarySite: meta.primarySite,
        diagnosis: meta.diagnosis,
        stage: meta.stage,
        createdAt: meta.createdAt,
      };
      window.sessionStorage.setItem(ACTIVE_RUN_SESSION_KEY, JSON.stringify(safeMeta));
    } else {
      window.sessionStorage.removeItem(ACTIVE_RUN_SESSION_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export function App() {
  const { resolvedTheme, setThemeMode, toggleTheme } = useVmdtTheme();

  const [currentPage, setCurrentPage] = useState<VmdtPageId>("hall");
  const [settingsInitialCategory, setSettingsInitialCategory] = useState<SettingsCategoryId>("defaults");
  const [profileOpen, setProfileOpen] = useState(false);

  const [settings, setSettings] = useState<VmdtSettings>(() => {
    const loadedSettings = loadJson<VmdtSettings>(SETTINGS_KEY, DEFAULT_SETTINGS);
    const loadedProfile = loadJson<UserProfile>(PROFILE_KEY, DEFAULT_PROFILE);
    const defaultInst = DEFAULT_SETTINGS.institutionName;
    const settingsInst = (loadedSettings.institutionName || "").trim();
    const profileInst = (loadedProfile.institution || "").trim();
    if (
      profileInst &&
      profileInst !== defaultInst &&
      (!settingsInst || settingsInst === defaultInst)
    ) {
      return { ...loadedSettings, institutionName: profileInst };
    }
    return loadedSettings;
  });
  const [userProfile, setUserProfile] = useState<UserProfile>(() => {
    const loadedProfile = loadJson<UserProfile>(PROFILE_KEY, DEFAULT_PROFILE);
    const loadedSettings = loadJson<VmdtSettings>(SETTINGS_KEY, DEFAULT_SETTINGS);
    const defaultInst = DEFAULT_PROFILE.institution;
    const profileInst = (loadedProfile.institution || "").trim();
    const settingsInst = (loadedSettings.institutionName || "").trim();
    if (
      settingsInst &&
      settingsInst !== defaultInst &&
      (!profileInst || profileInst === defaultInst)
    ) {
      return { ...loadedProfile, institution: settingsInst };
    }
    return loadedProfile;
  });
  const [archivedCases, setArchivedCases] = useState<ArchivedCase[]>(() =>
    loadJson<ArchivedCase[]>(ARCHIVE_KEY, SEED_ARCHIVED_CASES),
  );

  const [availableModels, setAvailableModels] = useState<string[]>(["qwen3.5:4b", "qwen2.5-coder:7b"]);
  const [agents, setAgents] = useState<VmdtAgentConfig[]>(() => {
    const base = mapBackendAgentsToVmdtConfigs(
      [],
      settings.availableFacilities,
      settings.unavailableFacilities,
      settings.defaultModel,
    );
    const saved = loadJson<Record<string, Partial<VmdtAgentConfig>>>(AGENT_OVERRIDES_KEY, {});
    return base.map((a) => (saved[a.id] ? { ...a, ...saved[a.id] } : a));
  });

  const [form, setForm] = useState<Record<string, string>>(() => {
    const {
      sex_at_birth: _omitSexAtBirth,
      sex: _omitSex,
      patient_name: _omitPatientName,
      patient_identifier: _omitPatientIdentifier,
      age_years: _omitAgeYears,
      ...safeDraft
    } = loadJson<Record<string, string>>(CASE_DRAFT_KEY, {});
    return {
      ...emptyForm,
      ...safeDraft,
    };
  });

  const [auditFindings, setAuditFindings] = useState<AuditFinding[]>([]);
  const [isScanningAudit, setIsScanningAudit] = useState(false);
  const [isConvening, setIsConvening] = useState(false);
  const [conveneError, setConveneError] = useState<string | null>(null);
  const [activeIntakeSession, setActiveIntakeSession] = useState<IntakeSessionState | null>(null);
  const [activePatientId, setActivePatientId] = useState<string | null>(null);
  const [activeCaseVersionId, setActiveCaseVersionId] = useState<string | null>(null);
  const [intakeBusy, setIntakeBusy] = useState(false);

  // Page 4 real simulation state
  const [simState, setSimState] = useState<"idle" | "running" | "paused" | "completed" | "stopped">("idle");
  const [simError, setSimError] = useState<string | null>(null);
  const [liveRound, setLiveRound] = useState<1 | 2 | 3 | 4>(1);
  const [userSelectedRound, setUserSelectedRound] = useState<1 | 2 | 3 | 4 | null>(null);
  const viewedRound = userSelectedRound ?? liveRound;
  const [completedRounds, setCompletedRounds] = useState<number[]>([]);
  const [preMdtStaging, setPreMdtStaging] = useState<PreMDTStagingAssessment | null>(null);
  const [stagingResolution, setStagingResolution] = useState<StagingUserResolution | null>(null);
  const [verifiedStageOverride, setVerifiedStageOverride] = useState<string | null>(null);
  const [roundSeatStatuses, setRoundSeatStatuses] = useState<Record<number, Record<string, AgentSeatStatus>>>({});
  const [roundSeatConclusions, setRoundSeatConclusions] = useState<Record<number, Record<string, string>>>({});
  const [roundSeatArguments, setRoundSeatArguments] = useState<Record<number, Record<string, string>>>({});
  const [roundSeatRedFlags, setRoundSeatRedFlags] = useState<Record<number, Record<string, SeatRedFlagMeta>>>({});
  const [activeSpeakerId, setActiveSpeakerId] = useState<string | null>(null);
  const [selectedSimAgentId, setSelectedSimAgentId] = useState<string | null>(null);
  const [isTranscriptReadOnly, setIsTranscriptReadOnly] = useState(false);
  const [activeDecisionCase, setActiveDecisionCase] = useState<ArchivedCase>(
    archivedCases[0] ?? SEED_ARCHIVED_CASES[0],
  );

  const pollTimerRef = useRef<number | null>(null);
  const activeRunIdRef = useRef<string | null>(loadActiveRunSession()?.runId ?? null);
  const archivedRunIdsRef = useRef<Set<string>>(new Set());
  const lastAutoRoundRef = useRef<number>(1);
  const syncFormTimerRef = useRef<number | null>(null);
  const suppressNextSyncFormRef = useRef(false);
  const [activeRunMeta, setActiveRunMeta] = useState<ActiveRunMeta | null>(() =>
    loadActiveRunSession(),
  );

  useEffect(() => {
    saveActiveRunSession(activeRunMeta);
  }, [activeRunMeta]);

  useEffect(() => {
    try {
      window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
    } catch {
      // ignore
    }
  }, [settings]);

  useEffect(() => {
    try {
      window.localStorage.setItem(PROFILE_KEY, JSON.stringify(userProfile));
    } catch {
      // ignore
    }
  }, [userProfile]);

  useEffect(() => {
    try {
      window.localStorage.setItem(ARCHIVE_KEY, JSON.stringify(archivedCases));
    } catch {
      // ignore
    }
  }, [archivedCases]);

  useEffect(() => {
    try {
      const {
        sex_at_birth: _omitSexAtBirth,
        sex: _omitSex,
        patient_name: _omitPatientName,
        patient_identifier: _omitPatientIdentifier,
        age_years: _omitAgeYears,
        ...nonSensitiveDraft
      } = form;
      window.localStorage.setItem(CASE_DRAFT_KEY, JSON.stringify(nonSensitiveDraft));
    } catch {
      // ignore
    }
  }, [form]);

  type BackendPatientSummary = {
    patient_id: string;
    patient_identifier?: string | null;
    patient_name: string;
    age_years?: number | null;
    stage_group?: string | null;
    created_at: string;
    updated_at?: string;
    latest_run_status?: string;
    latest_case_version_id?: string | null;
    scenario_title?: string;
    case_snapshot?: Record<string, unknown> | null;
  };

  const mapBackendStatus = (raw?: string): ArchivedCase["status"] => {
    if (raw === "running" || raw === "queued") return "Running";
    if (raw === "paused") return "Paused";
    if (raw === "failed") return "Failed";
    if (raw === "stopped") return "Stopped Early";
    if (raw === "completed" || raw === "completed_with_errors") return "Completed";
    return "Pre-MDT Saved";
  };

  const formatBackendPatientAsCase = useCallback((p: BackendPatientSummary): ArchivedCase => {
    const snap = p.case_snapshot ?? {};
    const mappedStatus = mapBackendStatus(p.latest_run_status);
    const sexRaw = String(snap.sex_at_birth || snap.sex || "").trim();
    const sexShort = sexRaw.toUpperCase().startsWith("F")
      ? "F"
      : sexRaw.toUpperCase().startsWith("M")
        ? "M"
        : sexRaw || "N/A";
    const ageStr = p.age_years ?? (snap.age_years as number | string | undefined) ?? "N/A";
    const stageStr =
      p.stage_group ||
      String(snap.stage_group || "").trim() ||
      [snap.clinical_t_stage, snap.clinical_n_stage, snap.clinical_m_stage].filter(Boolean).join(" ") ||
      "Pending";
    return {
      id: mappedStatus === "Pre-MDT Saved" ? `pre-${p.patient_id}` : `pat-${p.patient_id}`,
      caseCode: p.patient_identifier || p.patient_id.slice(0, 10),
      patientName: p.patient_name || p.scenario_title || "Unknown Patient",
      ageSex: `${ageStr}${sexShort && sexShort !== "N/A" ? sexShort : " / N/A"}`,
      primarySite: String(snap.primary_site || "Unassigned"),
      diagnosis: String(snap.histology || p.scenario_title || "Oncology Case"),
      stage: stageStr,
      status: mappedStatus,
      patientId: p.patient_id,
      caseVersionId: p.latest_case_version_id ?? null,
      consensusPercent: mappedStatus === "Completed" ? 85 : 0,
      createdAt: (p.updated_at || p.created_at).slice(0, 16).replace("T", " "),
      primaryRecommendation:
        mappedStatus === "Pre-MDT Saved"
          ? "Pre-MDT intake saved. Resume case to run STG-00 and 4-round MDT."
          : mappedStatus === "Running" || mappedStatus === "Paused"
            ? "MDT simulation currently in progress across 38 oncology specialists."
            : mappedStatus === "Failed"
              ? "Simulation run encountered an error. Review or clone & re-run."
              : "MDT simulation recorded in backend registry. Open Decision or Review Transcript.",
      clinicalRationale: [],
      followUpPlan: [],
      dissentingViews: [],
      radiationPlan: mappedStatus === "Pre-MDT Saved" ? "Pending MDT" : "See MDT transcript",
      systemicPlan: mappedStatus === "Pre-MDT Saved" ? "Pending MDT" : "See MDT transcript",
      surgicalPlan: mappedStatus === "Pre-MDT Saved" ? "Pending MDT" : "See MDT transcript",
      evidenceSummary:
        mappedStatus === "Pre-MDT Saved"
          ? "Pre-MDT saved in backend registry."
          : "Synced from backend patient registry.",
      specialtyWeighting: [],
      participatingAgents: [],
      caseSnapshot: snap,
    };
  }, []);

  const mergeBackendPatientsIntoArchive = useCallback(
    (backendPatients: BackendPatientSummary[]) => {
      if (!backendPatients.length) return;
      setArchivedCases((prev) => {
        const next = [...prev];
        for (const p of backendPatients) {
          const incoming = formatBackendPatientAsCase(p);
          const idxByPatient = next.findIndex(
            (c) => c.patientId === p.patient_id || c.id === `pre-${p.patient_id}` || c.id === `pat-${p.patient_id}`,
          );
          if (idxByPatient === -1) {
            next.unshift(incoming);
          } else {
            const existing = next[idxByPatient];
            // Preserve richer completed report if already archived for this patient with same status
            if (existing.status === "Completed" && incoming.status === "Completed" && existing.chairReport) {
              continue;
            }
            if (existing.status !== incoming.status) {
              next[idxByPatient] = {
                ...existing,
                id: incoming.id,
                status: incoming.status,
                patientName: incoming.patientName,
                ageSex: incoming.ageSex,
                primarySite: incoming.primarySite,
                diagnosis: incoming.diagnosis,
                stage: incoming.stage,
                createdAt: incoming.createdAt,
                primaryRecommendation:
                  existing.chairReport || existing.participatingAgents.length > 0
                    ? existing.primaryRecommendation
                    : incoming.primaryRecommendation,
              };
            }
          }
        }
        return next;
      });
    },
    [formatBackendPatientAsCase],
  );

  // Fetch live 38 agents, Ollama runtime & any active run on startup
  useEffect(() => {
    let active = true;
    void Promise.all([
      fetch(`${API_BASE}/api/agents`).then((r) => (r.ok ? r.json() : null)),
      fetch(`${API_BASE}/api/runtime`).then((r) => (r.ok ? r.json() : null)),
      fetch(`${API_BASE}/api/runs/active`).then((r) => (r.ok ? r.json() : null)),
      fetch(`${API_BASE}/api/patients`).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([agentsRes, runtimeRes, activeRunRes, patientsRes]) => {
        if (!active) return;
        const backendPatients =
          (patientsRes as { patients?: BackendPatientSummary[] } | null)?.patients ?? [];
        mergeBackendPatientsIntoArchive(backendPatients);

        const rawAgents = (agentsRes as { agents?: Agent[] } | null)?.agents ?? [];
        const runtimeWrapper = runtimeRes as (Runtime & { ollama?: Runtime }) | null;
        const discoveredModels = runtimeWrapper?.ollama?.models ?? runtimeWrapper?.models ?? [];
        if (discoveredModels.length > 0) {
          setAvailableModels(discoveredModels);
        }
        if (rawAgents.length > 0) {
          const mapped = mapBackendAgentsToVmdtConfigs(
            rawAgents,
            settings.availableFacilities,
            settings.unavailableFacilities,
            settings.defaultModel,
          );
          const overrides = loadJson<Record<string, Partial<VmdtAgentConfig>>>(AGENT_OVERRIDES_KEY, {});
          setAgents(mapped.map((a) => (overrides[a.id] ? { ...a, ...overrides[a.id] } : a)));
        }
        const activePayload = activeRunRes as { active?: boolean; run?: BatchRunSummary | null } | null;
        const activeRun = activePayload?.run;
        if (activePayload?.active && activeRun?.run_id) {
          const roundMap = (activeRun as BatchRunSummary & { round_status?: Record<string, string> }).round_status;
          const highestRound = roundMap
            ? (Math.max(1, ...Object.keys(roundMap).map((k) => Number(k) || 1)) as 1 | 2 | 3 | 4)
            : 1;
          const matchedPatient = backendPatients.find(
            (p) => p.latest_case_version_id === activeRun.case_version_id || p.patient_id === activeRun.patient_id,
          );
          activeRunIdRef.current = activeRun.run_id;
          setActiveRunMeta((prev) => ({
            runId: activeRun.run_id,
            status: activeRun.status === "paused" ? "paused" : "running",
            activeRound: prev?.runId === activeRun.run_id ? Math.max(prev.activeRound, highestRound) as 1 | 2 | 3 | 4 : highestRound,
            activeSpeakerId: activeRun.current_agent_id ?? null,
            completedCount: activeRun.completed_count ?? 0,
            totalCount: activeRun.total_agents ?? 38,
            patientId: activeRun.patient_id ?? matchedPatient?.patient_id ?? prev?.patientId ?? null,
            caseVersionId: activeRun.case_version_id ?? matchedPatient?.latest_case_version_id ?? prev?.caseVersionId ?? null,
            patientName: matchedPatient?.patient_name ?? prev?.patientName,
            ageSex: matchedPatient
              ? `${matchedPatient.age_years ?? "N/A"}${String(matchedPatient.case_snapshot?.sex_at_birth || matchedPatient.case_snapshot?.sex || "").slice(0, 1).toUpperCase()}`
              : prev?.ageSex,
            primarySite: matchedPatient ? String(matchedPatient.case_snapshot?.primary_site || "Unassigned") : prev?.primarySite,
            diagnosis: matchedPatient ? String(matchedPatient.case_snapshot?.histology || matchedPatient.scenario_title || "Oncology Case") : prev?.diagnosis,
            stage: matchedPatient ? (matchedPatient.stage_group || String(matchedPatient.case_snapshot?.stage_group || "Pending")) : prev?.stage,
            createdAt: activeRun.created_at?.slice(0, 16).replace("T", " ") ?? prev?.createdAt,
            caseSnapshot: matchedPatient?.case_snapshot ?? prev?.caseSnapshot,
          }));
          if (!isTranscriptReadOnly) {
            setSimState(activeRun.status === "paused" ? "paused" : "running");
          }
          void pollBackendRun(activeRun.run_id);
          if (pollTimerRef.current !== null) {
            window.clearInterval(pollTimerRef.current);
          }
          pollTimerRef.current = window.setInterval(() => {
            void pollBackendRun(activeRun.run_id);
          }, 1500);
        }
      })
      .catch(() => {
        // Keep initial mapped roster & sessionStorage activeRunMeta when backend is offline
      });
    return () => {
      active = false;
    };
  }, []);

  const buildCasePayload = useCallback(
    (sourceForm: Record<string, string> = form): SyntheticCasePayload => {
      const ageRaw = Number(sourceForm.age_years);
      const rawTitle = (sourceForm.scenario_title || "").trim();
      const smartTitle = buildSmartScenarioTitle(sourceForm);
      const scenarioTitle =
        rawTitle.length >= 3 && rawTitle !== "Multidisciplinary oncology case"
          ? rawTitle.slice(0, 160)
          : (smartTitle || `${rawTitle ? `${rawTitle} — ` : ""}MDT Educational Oncology Consultation`).slice(0, 160);
      const rawSummary = (sourceForm.case_summary || "").trim();
      const fallbackSummary = `${sourceForm.primary_site || "Primary oncology"} case (${scenarioTitle}) submitted for multidisciplinary review.`;
      const caseSummary = rawSummary.length >= 10 ? rawSummary : rawSummary ? `${rawSummary} — ${fallbackSummary}` : fallbackSummary;
      return {
        scenario_title: scenarioTitle,
        case_summary: caseSummary,
        age_years: Number.isFinite(ageRaw) && ageRaw > 0 ? Math.min(120, Math.round(ageRaw)) : null,
        sex_at_birth: optionalText(sourceForm.sex_at_birth || ""),
        primary_site: optionalText(sourceForm.primary_site || ""),
        histology: optionalText(sourceForm.histology || ""),
        clinical_t_stage: optionalText(sourceForm.clinical_t_stage || ""),
        clinical_n_stage: optionalText(sourceForm.clinical_n_stage || ""),
        clinical_m_stage: optionalText(sourceForm.clinical_m_stage || ""),
        stage_group: optionalText(sourceForm.stage_group || ""),
        performance_status: optionalText(sourceForm.performance_status || ""),
        pathology_summary: optionalText(sourceForm.pathology_summary || ""),
        imaging_summary: optionalText(sourceForm.imaging_summary || ""),
        relevant_comorbidities: linesToList(sourceForm.relevant_comorbidities || ""),
        prior_treatment: linesToList(sourceForm.prior_treatment || ""),
        patient_goals: linesToList(sourceForm.patient_goals || ""),
        social_context: linesToList(sourceForm.social_context || ""),
        resource_context: [...settings.availableFacilities],
        unavailable_resources: [...settings.unavailableFacilities],
        known_unknowns: linesToList(sourceForm.known_unknowns || ""),
        ...(verifiedStageOverride ? { verified_stage: verifiedStageOverride } : {}),
        ...(stagingResolution ? { staging_resolution: stagingResolution } : {}),
      };
    },
    [form, settings.availableFacilities, settings.unavailableFacilities, stagingResolution, verifiedStageOverride],
  );

  // Page 2 -> Page 3 Audit logic (/api/cases/screen-intake + deterministic team checks)
  const runCaseAudit = useCallback(
    async (customForm?: Record<string, string>) => {
      setIsScanningAudit(true);
      setStagingResolution(null);
      setVerifiedStageOverride(null);
      const payload = buildCasePayload(customForm ?? form);
      const localFindings = buildDefaultAuditFindings(payload, agents);

      try {
        const res = await fetch(`${API_BASE}/api/cases/screen-intake`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            case: payload,
            declined_domains: activeIntakeSession?.declined_domains ?? [],
          }),
        });
        if (res.ok) {
          const screening = (await res.json()) as IntakeScreening;
          setPreMdtStaging(screening.staging_audit ?? null);
          const backendQuestions = screening.questions || [];
          const merged: AuditFinding[] = [];
          for (const q of backendQuestions.slice(0, 5)) {
            merged.push({
              id: `screen-${q.question_key || `${q.domain}-${q.field_id || "field"}-${merged.length}`}`,
              severity: q.priority === "high" ? "critical" : "recommended",
              specialty: q.domain.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
              fieldKey: q.field_id || "case_summary",
              domain: q.domain,
              title: q.question,
              description: `Site-aware pre-MDT audit (${q.domain.replace(/_/g, " ")}).`,
              placeholder: `Provide ${q.field_id || q.domain} details...`,
            });
          }
          for (const lf of localFindings) {
            if (merged.length >= 5) break;
            if (!merged.some((m) => m.fieldKey === lf.fieldKey)) {
              merged.push(lf);
            }
          }
          setAuditFindings(merged);
        } else {
          setAuditFindings(localFindings);
        }
      } catch {
        setAuditFindings(localFindings);
      } finally {
        window.setTimeout(() => setIsScanningAudit(false), 900);
      }
    },
    [agents, buildCasePayload, form],
  );

  const handleResolveFinding = (
    id: string,
    fieldKey: string,
    value: string,
    markNA = false,
  ) => {
    const matchedFinding = auditFindings.find((f) => f.id === id);
    setAuditFindings((prev) =>
      prev.map((f) =>
        f.id === id ? { ...f, resolvedValue: markNA ? undefined : value, markedNA: markNA } : f,
      ),
    );
    if (!markNA && value) {
      const trimmed = value.trim();
      if (!trimmed) return;
      const isDoiFinding =
        id.includes("oral_doi") ||
        (matchedFinding?.title || "").toLowerCase().includes("depth of invasion");
      const formUpdateVal =
        isDoiFinding && !/\b(?:doi|depth\s+of\s+invasion)\b/i.test(trimmed)
          ? /^\d+(?:\.\d+)?\s*(?:mm)?$/i.test(trimmed)
            ? `DOI: ${trimmed.replace(/\s*mm$/i, "").trim()} mm`
            : `DOI: ${trimmed}`
          : trimmed;
      const aliasMap: Record<string, string> = {
        personal_history: "social_context",
        comorbidities: "relevant_comorbidities",
        staging_imaging: "imaging_summary",
        clinical_history: "case_summary",
      };
      const rawTargetKey = aliasMap[fieldKey] ?? fieldKey;
      const isNonPathologyFunctional =
        /\b(?:airway|swallowing|swallow|dysphagia|odynophagia|voice|hoarseness|stridor|tracheostomy|aspiration|dental|diet|feeding|peg|ecog|kps|karnofsky|performance\s+status)\b/i.test(
          formUpdateVal,
        ) &&
        !/\b(?:biopsy|histolog|hpe|scc|squamous|adenocarcinoma|carcinoma|grade|differentiated|doi|depth\s+of\s+invasion|pni|perineural|lvi|lymphovascular|margin|p16|hpv|ebv|er\b|pr\b|her2|ki-67|egfr|alk|ros1|pd-l1|gleason)\b/i.test(
          formUpdateVal,
        );
      const targetKey =
        rawTargetKey === "pathology_summary" && isNonPathologyFunctional
          ? "case_summary"
          : rawTargetKey;
      const appendKeys = new Set(["pathology_summary", "imaging_summary", "case_summary"]);
      const listKeys = new Set([
        "relevant_comorbidities",
        "relevant_investigations",
        "prior_treatment",
        "patient_goals",
        "social_context",
      ]);

      if (targetKey === "clinical_t_stage" && /\bT[0-4]/i.test(formUpdateVal)) {
        const t = formUpdateVal.match(/\b(?:c|p)?(T[0-4][a-c]?)/i)?.[1];
        const n = formUpdateVal.match(/\b(N[0-3][a-c]?)/i)?.[1];
        const m = formUpdateVal.match(/\b(M[01xX])/i)?.[1];
        setForm((prev) => ({
          ...prev,
          ...(t ? { clinical_t_stage: t.toUpperCase() } : {}),
          ...(n ? { clinical_n_stage: n.toUpperCase() } : {}),
          ...(m ? { clinical_m_stage: m.toUpperCase() } : {}),
        }));
      } else {
        setForm((prev) => {
          const existing = (prev[targetKey] || "").trim();
          let nextVal = formUpdateVal;
          if (appendKeys.has(targetKey) && existing) {
            nextVal = existing.toLowerCase().includes(formUpdateVal.toLowerCase())
              ? existing
              : `${existing} | ${formUpdateVal}`;
          } else if (listKeys.has(targetKey) && existing && !/^(?:none|nil|n\/a|na)$/i.test(existing)) {
            const parts = existing.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean);
            if (!parts.some((p) => p.toLowerCase() === formUpdateVal.toLowerCase())) {
              nextVal = [...parts, formUpdateVal].join(", ");
            } else {
              nextVal = existing;
            }
          }
          return { ...prev, [targetKey]: nextVal };
        });
      }

      if (activeIntakeSession?.session_id && activeIntakeSession.state === "SCREENING") {
        void fetch(`${API_BASE}/api/intakes/${activeIntakeSession.session_id}/sync-form`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ [targetKey]: formUpdateVal }),
        })
          .then((r) => (r.ok ? r.json() : null))
          .then((data: { session?: IntakeSessionState } | null) => {
            if (data?.session) {
              setActiveIntakeSession(data.session);
            }
          })
          .catch(() => {});
      }
    }
  };

  const finalizeAndArchiveCase = useCallback(
    (
      status: "Completed" | "Stopped Early",
      conclusionsMap: Record<string, string>,
      statusesMap: Record<string, AgentSeatStatus>,
      backendReport?: FinalMDTReport | null,
      runId?: string | null,
      staging?: PreMDTStagingAssessment | null,
      runCaseSnapshot?: SyntheticCasePayload | null,
    ) => {
      if (runId && archivedRunIdsRef.current.has(runId)) return;
      if (runId) archivedRunIdsRef.current.add(runId);

      const payload = runCaseSnapshot ?? buildCasePayload();
      const activeList = agents.filter((a) => a.active);
      const completedCount = Object.values(statusesMap).filter((s) => s === "completed").length;
      const cardConsensus = backendReport?.summary_cards?.consensus_percent;
      const consensusPct =
        typeof cardConsensus === "number" && cardConsensus > 0
          ? Math.round(cardConsensus)
          : status === "Completed"
            ? backendReport?.consensus_status?.toLowerCase().includes("broad") ||
              backendReport?.consensus_status?.toLowerCase().includes("strong")
              ? 92
              : 84
            : Math.max(40, Math.round((completedCount / Math.max(1, activeList.length)) * 80));

      const stageStr =
        staging?.provisional_stage_label ||
        [payload.clinical_t_stage, payload.clinical_n_stage, payload.clinical_m_stage]
          .filter(Boolean)
          .join(" ") ||
        payload.stage_group ||
        "Stage Pending";

      const caseCode = `MDT-${new Date().getFullYear()}-${String(
        Math.floor(1000 + Math.random() * 8999),
      )}`;
      const nowStr = new Date().toISOString().slice(0, 16).replace("T", " ");

      const rationaleStr =
        backendReport?.clinical_rationale || backendReport?.clinical_rationale_synthesis || "";
      const rationaleList = rationaleStr
        ? rationaleStr
            .split(/(?<=\.)\s+/)
            .map((s) => s.trim())
            .filter(Boolean)
            .slice(0, 5)
        : backendReport?.consensus_points?.length
          ? backendReport.consensus_points
          : backendReport?.recorded_agreements?.slice(0, 4) ?? [
              `STG-00 Stage: ${stageStr}`,
              `${completedCount} specialists recorded round outputs.`,
            ];

      const resolvedPatientName = runCaseSnapshot
        ? runCaseSnapshot.scenario_title || "Unknown"
        : (form.patient_name || "").trim() || payload.scenario_title || "Unknown";

      const newRecord: ArchivedCase = {
        id: runId ? `run-${runId}` : `case-${Date.now()}`,
        caseCode,
        patientName: resolvedPatientName,
        ageSex: `${payload.age_years ?? "—"}${
          payload.sex_at_birth?.toUpperCase().startsWith("F")
            ? "F"
            : payload.sex_at_birth?.toUpperCase().startsWith("M")
              ? "M"
              : ""
        }`,
        primarySite: payload.primary_site || "Unknown",
        diagnosis: payload.histology || payload.scenario_title || "Unknown",
        stage: stageStr,
        status,
        patientId: activePatientId,
        caseVersionId: activeCaseVersionId,
        consensusPercent: consensusPct,
        createdAt: nowStr,
        primaryRecommendation:
          backendReport?.primary_recommendation ||
          backendReport?.chair_conclusion ||
          backendReport?.overall_educational_synthesis ||
          "Simulation stopped before Chair synthesis completed.",
        clinicalRationale: rationaleList,
        followUpPlan:
          backendReport?.follow_up_plan?.length
            ? backendReport.follow_up_plan
            : backendReport?.follow_up_plan_next_steps?.length
              ? backendReport.follow_up_plan_next_steps
              : backendReport?.missing_information_before_real_world_review?.length
                ? backendReport.missing_information_before_real_world_review
                : backendReport?.major_uncertainties ?? [
                    "Verify missing diagnostic biomarkers and imaging findings prior to clinical review.",
                  ],
        dissentingViews:
          backendReport?.dissenting_views?.length
            ? backendReport.dissenting_views
            : backendReport?.dissenting_alternative_views?.length
              ? backendReport.dissenting_alternative_views
              : backendReport?.minority_and_dissenting_views ?? [],
        resolvedRedFlags: backendReport?.resolved_red_flags ?? [],
        rtPrescriptionAndOarTable: backendReport?.rt_prescription_and_oar_table ?? [],
        structuredDissentReport: backendReport?.structured_dissent_report ?? [],
        citationAuditScorecard: backendReport?.citation_audit_scorecard ?? null,
        radiationPlan:
          backendReport?.summary_cards?.radiation_plan ||
          conclusionsMap["RO-01"] ||
          conclusionsMap["RO-02"] ||
          "Review Radiation Oncology R1–R3 outputs in transcript.",
        systemicPlan:
          backendReport?.summary_cards?.systemic_therapy ||
          conclusionsMap["MO-01"] ||
          conclusionsMap["MO-02"] ||
          "Review Medical Oncology R1–R3 outputs in transcript.",
        surgicalPlan:
          backendReport?.summary_cards?.surgical_plan ||
          conclusionsMap["SO-01"] ||
          "Review Surgical Oncology R1–R3 outputs in transcript.",
        evidenceSummary:
          backendReport?.consensus_status ||
          `${consensusPct}% agreement across ${completedCount} specialists (${status}).`,
        specialtyWeighting:
          backendReport?.specialty_weighting?.length
            ? backendReport.specialty_weighting.map((item, idx) => {
                const palette = ["#38BDF8", "#818CF8", "#34D399", "#F472B6", "#A78BFA", "#FBBF24"];
                return {
                  team: item.team,
                  weight: Math.round(item.weight_percent ?? item.weight ?? 0),
                  color: item.color || palette[idx % palette.length],
                  ...((item.driver || item.rationale) ? { rationale: item.driver || item.rationale } : {}),
                };
              })
            : [
                { team: "Radiation Oncology", weight: 34, color: "#38BDF8" },
                { team: "Medical Oncology", weight: 28, color: "#818CF8" },
                { team: "Surgical Oncology", weight: 22, color: "#34D399" },
                { team: "System, Evidence & Governance", weight: 16, color: "#FBBF24" },
              ],
        participatingAgents: activeList.map((a) => {
          const roundOutputs: Record<number, string> = {};
          for (const rNum of [1, 2, 3, 4]) {
            const stmt = roundSeatArguments[rNum]?.[a.id] || roundSeatConclusions[rNum]?.[a.id];
            if (stmt) roundOutputs[rNum] = stmt;
          }
          return {
            id: a.id,
            name: a.displayName,
            specialty: a.specialty,
            position: statusesMap[a.id] === "completed" ? "supports" : "conditional",
            conclusion: conclusionsMap[a.id] || "",
            status: statusesMap[a.id] || "completed",
            roundOutputs,
          };
        }),
        auditDetails: auditFindings,
        stagingDetails: (staging ?? preMdtStaging ?? null) as Record<string, unknown> | null,
        chairReport: (backendReport ?? null) as unknown as Record<string, unknown> | null,
        roundTranscripts: Object.fromEntries(
          [1, 2, 3, 4].map((rNum) => {
            const rStatuses = roundSeatStatuses[rNum] ?? {};
            const rConclusions = roundSeatConclusions[rNum] ?? {};
            const rArgs = roundSeatArguments[rNum] ?? {};
            const rFlags = roundSeatRedFlags[rNum] ?? {};
            const ids = Array.from(
              new Set([
                ...Object.keys(rStatuses),
                ...Object.keys(rConclusions),
                ...Object.keys(rArgs),
              ]),
            );
            return [
              rNum,
              Object.fromEntries(
                ids.map((id) => [
                  id,
                  {
                    status: rStatuses[id],
                    conclusion: rConclusions[id],
                    statement: rArgs[id],
                    redFlag: rFlags[id]?.redFlag ?? false,
                    redFlagReason: rFlags[id]?.reason ?? null,
                    stanceStatus: rFlags[id]?.stanceStatus,
                  },
                ]),
              ),
            ];
          }),
        ),
        caseSnapshot: payload as unknown as Record<string, unknown>,
        runId,
      };

      setArchivedCases((prev) => [
        newRecord,
        ...prev.filter(
          (p) =>
            p.id !== newRecord.id &&
            !(
              activePatientId &&
              (p.patientId === activePatientId || p.id === `pre-${activePatientId}`)
            ),
        ),
      ]);
      setActiveDecisionCase(newRecord);
      return newRecord;
    },
    [
      agents,
      auditFindings,
      buildCasePayload,
      form.patient_name,
      preMdtStaging,
      roundSeatArguments,
      roundSeatConclusions,
      roundSeatRedFlags,
      roundSeatStatuses,
    ],
  );

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  useEffect(() => () => stopPolling(), [stopPolling]);

  // Real backend polling across R1 (/api/runs/{id}) -> R2/R3/R4 (/api/runs/{id}/rounds/{r}) -> /report
  const pollBackendRun = useCallback(
    async (runId: string) => {
      if (activeRunIdRef.current !== runId) return;
      try {
        const [r1Res, r1ResultsRes] = await Promise.all([
          fetch(`${API_BASE}/api/runs/${runId}`),
          fetch(`${API_BASE}/api/runs/${runId}/results`),
        ]);
        if (!r1Res.ok) return;

        const r1Summary = (await r1Res.json()) as BatchRunSummary;
        if (r1Summary.pre_mdt_staging) {
          setPreMdtStaging(r1Summary.pre_mdt_staging);
        }

        if (r1ResultsRes.ok) {
          const r1Body = (await r1ResultsRes.json()) as { results?: BatchAgentResult[] };
          const st1: Record<string, AgentSeatStatus> = {};
          const conc1: Record<string, string> = {};
          const arg1: Record<string, string> = {};
          const rf1: Record<string, SeatRedFlagMeta> = {};
          for (const row of r1Body.results || []) {
            st1[row.agent_id] = row.status === "stopped" ? "paused" : row.status;
            if (row.assessment) {
              conc1[row.agent_id] =
                row.assessment.simplified_conclusion || row.assessment.provisional_conclusion;
              arg1[row.agent_id] =
                row.assessment.spoken_statement ||
                `${row.assessment.provisional_conclusion}\n\nPreferred option: ${row.assessment.preferred_educational_option}\n\n${row.assessment.perspective_summary}`.trim();
              if (row.assessment.red_flag || row.assessment.stance_status || row.assessment.citations?.length) {
                rf1[row.agent_id] = {
                  redFlag: Boolean(row.assessment.red_flag),
                  reason: row.assessment.red_flag_reason ?? null,
                  citations: row.assessment.citations,
                  stanceStatus: row.assessment.stance_status,
                };
              }
            } else if (row.error_message) {
              arg1[row.agent_id] = `Error: ${row.error_message}`;
            }
          }
          setRoundSeatStatuses((prev) => ({ ...prev, 1: st1 }));
          setRoundSeatConclusions((prev) => ({ ...prev, 1: conc1 }));
          setRoundSeatArguments((prev) => ({ ...prev, 1: arg1 }));
          setRoundSeatRedFlags((prev) => ({ ...prev, 1: rf1 }));
        }

        const roundStatusMap = (
          r1Summary as BatchRunSummary & { round_status?: Record<string, string> }
        ).round_status;
        const hasRound2Plus = Boolean(
          roundStatusMap && Object.keys(roundStatusMap).some((k) => Number(k) >= 2),
        );
        const allR1Finished =
          r1Summary.total_agents > 0 &&
          r1Summary.completed_count + r1Summary.failed_count >= r1Summary.total_agents;
        const r1Done =
          r1Summary.status === "completed" ||
          r1Summary.status === "completed_with_errors" ||
          hasRound2Plus ||
          allR1Finished;
        const doneRounds: number[] = r1Done ? [1] : [];
        let liveRound: 1 | 2 | 3 | 4 = 1;
        let currentSpeaker: string | null = r1Summary.current_agent_id;
        let latestStatus = r1Summary.status;
        let liveCompletedCount = r1Summary.completed_count ?? 0;
        let liveTotalCount = r1Summary.total_agents ?? 38;

        if (r1Done) {
          for (const roundNum of [2, 3, 4] as const) {
            const roundRes = await fetch(`${API_BASE}/api/runs/${runId}/rounds/${roundNum}`);
            if (!roundRes.ok) break;
            const roundSum = (await roundRes.json()) as RoundSummary;
            liveRound = roundNum;
            latestStatus = roundSum.status;
            liveCompletedCount = roundSum.completed_count ?? 0;
            liveTotalCount = roundSum.total_agents ?? (roundNum === 4 ? 1 : 38);
            if (roundSum.current_agent_id) {
              currentSpeaker = roundSum.current_agent_id;
            }

            const rrRes = await fetch(`${API_BASE}/api/runs/${runId}/rounds/${roundNum}/results`);
            if (rrRes.ok) {
              const rrBody = (await rrRes.json()) as { results?: RoundAgentResult[] };
              const stR: Record<string, AgentSeatStatus> = {};
              const concR: Record<string, string> = {};
              const argR: Record<string, string> = {};
              const rfR: Record<string, SeatRedFlagMeta> = {};
              for (const row of rrBody.results || []) {
                stR[row.agent_id] = row.status === "stopped" ? "paused" : row.status;
                if (row.result) {
                  const resObj = row.result as Record<string, unknown>;
                  const chairPrimary =
                    typeof resObj.primary_recommendation === "string"
                      ? resObj.primary_recommendation
                      : "";
                  const chairConclusion =
                    typeof resObj.chair_conclusion === "string"
                      ? resObj.chair_conclusion
                      : "";
                  const chairSynthesis =
                    typeof resObj.overall_educational_synthesis === "string"
                      ? resObj.overall_educational_synthesis
                      : "";
                  const concl =
                    row.result.simplified_conclusion ||
                    row.result.provisional_conclusion ||
                    chairPrimary ||
                    chairConclusion;
                  const resp =
                    row.result.spoken_statement ||
                    row.result.response_to_other_perspectives ||
                    chairSynthesis ||
                    "";
                  concR[row.agent_id] = concl;
                  argR[row.agent_id] = resp || concl;
                  if (row.result.red_flag || row.result.stance_status || row.result.citations?.length) {
                    rfR[row.agent_id] = {
                      redFlag: Boolean(row.result.red_flag),
                      reason: row.result.red_flag_reason ?? null,
                      citations: row.result.citations,
                      stanceStatus: row.result.stance_status,
                    };
                  }
                } else if (row.error_message) {
                  argR[row.agent_id] = `Error: ${row.error_message}`;
                }
              }
              setRoundSeatStatuses((prev) => ({ ...prev, [roundNum]: stR }));
              setRoundSeatConclusions((prev) => ({ ...prev, [roundNum]: concR }));
              setRoundSeatArguments((prev) => ({ ...prev, [roundNum]: argR }));
              setRoundSeatRedFlags((prev) => ({ ...prev, [roundNum]: rfR }));
            }

            if (roundSum.status === "completed" || roundSum.status === "completed_with_errors") {
              doneRounds.push(roundNum);
            } else {
              break;
            }
          }
        }

        setCompletedRounds(doneRounds);
        if (!isTranscriptReadOnly) {
          setLiveRound(liveRound);
        }
        if (liveRound !== lastAutoRoundRef.current) {
          lastAutoRoundRef.current = liveRound;
        }
        if (!isTranscriptReadOnly) {
          setActiveSpeakerId(currentSpeaker);
        }

        if (latestStatus === "paused") {
          if (!isTranscriptReadOnly) setSimState("paused");
          setActiveRunMeta((prev) => ({
            ...(prev ?? { runId }),
            runId,
            status: "paused",
            activeRound: liveRound,
            activeSpeakerId: currentSpeaker,
            completedCount: liveCompletedCount,
            totalCount: liveTotalCount,
            patientId: r1Summary.patient_id ?? prev?.patientId ?? null,
            caseVersionId: r1Summary.case_version_id ?? prev?.caseVersionId ?? null,
          }));
        } else if (latestStatus === "stopped") {
          stopPolling();
          activeRunIdRef.current = null;
          setActiveRunMeta(null);
          if (!isTranscriptReadOnly) setSimState("stopped");
        } else if (doneRounds.includes(4)) {
          stopPolling();
          activeRunIdRef.current = null;
          setActiveRunMeta(null);
          if (!isTranscriptReadOnly) {
            setSimState("completed");
            setActiveSpeakerId(null);
          }
          const [repRes, caseRes] = await Promise.all([
            fetch(`${API_BASE}/api/runs/${runId}/report`),
            fetch(`${API_BASE}/api/runs/${runId}/case`),
          ]);
          const rep = repRes.ok ? ((await repRes.json()) as FinalMDTReport) : null;
          const caseBody = caseRes.ok
            ? ((await caseRes.json()) as { case?: SyntheticCasePayload })
            : null;
          finalizeAndArchiveCase(
            "Completed",
            roundSeatConclusions[1] ?? {},
            roundSeatStatuses[1] ?? {},
            rep,
            runId,
            r1Summary.pre_mdt_staging ?? preMdtStaging,
            caseBody?.case ?? null,
          );
          if (settings.autoTransitionToDecision) {
            setCurrentPage("decision");
          }
        } else {
          if (!isTranscriptReadOnly) setSimState("running");
          setActiveRunMeta((prev) => ({
            ...(prev ?? { runId }),
            runId,
            status: "running",
            activeRound: liveRound,
            activeSpeakerId: currentSpeaker,
            completedCount: liveCompletedCount,
            totalCount: liveTotalCount,
            patientId: r1Summary.patient_id ?? prev?.patientId ?? null,
            caseVersionId: r1Summary.case_version_id ?? prev?.caseVersionId ?? null,
          }));
        }
      } catch {
        // Transient network hiccup; keep polling and preserve activeRunMeta
      }
    },
    [finalizeAndArchiveCase, isTranscriptReadOnly, preMdtStaging, roundSeatConclusions, roundSeatStatuses, settings.autoTransitionToDecision, stopPolling],
  );

  // Lightweight background sync of /api/runs/active + /api/patients when an active run exists or viewing Past Cases
  useEffect(() => {
    if (!activeRunMeta && currentPage !== "past-cases") return;
    let cancelled = false;

    const syncLive = async () => {
      try {
        const [activeRunRes, patientsRes] = await Promise.all([
          fetch(`${API_BASE}/api/runs/active`).then((r) => (r.ok ? r.json() : null)),
          fetch(`${API_BASE}/api/patients`).then((r) => (r.ok ? r.json() : null)),
        ]);
        if (cancelled) return;

        const backendPatients =
          (patientsRes as { patients?: BackendPatientSummary[] } | null)?.patients ?? [];
        if (backendPatients.length > 0) {
          mergeBackendPatientsIntoArchive(backendPatients);
        }

        const activePayload = activeRunRes as { active?: boolean; run?: BatchRunSummary | null } | null;
        const activeRun = activePayload?.run;
        if (activePayload?.active && activeRun?.run_id) {
          const roundMap = (activeRun as BatchRunSummary & { round_status?: Record<string, string> }).round_status;
          const highestRound = roundMap
            ? (Math.max(1, ...Object.keys(roundMap).map((k) => Number(k) || 1)) as 1 | 2 | 3 | 4)
            : 1;
          const matchedPatient = backendPatients.find(
            (p) => p.latest_case_version_id === activeRun.case_version_id || p.patient_id === activeRun.patient_id,
          );
          setActiveRunMeta((prev) => ({
            runId: activeRun.run_id,
            status: activeRun.status === "paused" ? "paused" : "running",
            activeRound: prev?.runId === activeRun.run_id ? (Math.max(prev.activeRound, highestRound) as 1 | 2 | 3 | 4) : highestRound,
            activeSpeakerId: activeRun.current_agent_id ?? prev?.activeSpeakerId ?? null,
            completedCount: activeRun.completed_count ?? prev?.completedCount ?? 0,
            totalCount: activeRun.total_agents ?? prev?.totalCount ?? 38,
            patientId: activeRun.patient_id ?? matchedPatient?.patient_id ?? prev?.patientId ?? null,
            caseVersionId: activeRun.case_version_id ?? matchedPatient?.latest_case_version_id ?? prev?.caseVersionId ?? null,
            patientName: matchedPatient?.patient_name ?? prev?.patientName,
            ageSex: matchedPatient
              ? `${matchedPatient.age_years ?? "N/A"}${String(matchedPatient.case_snapshot?.sex_at_birth || matchedPatient.case_snapshot?.sex || "").slice(0, 1).toUpperCase()}`
              : prev?.ageSex,
            primarySite: matchedPatient ? String(matchedPatient.case_snapshot?.primary_site || "Unassigned") : prev?.primarySite,
            diagnosis: matchedPatient ? String(matchedPatient.case_snapshot?.histology || matchedPatient.scenario_title || "Oncology Case") : prev?.diagnosis,
            stage: matchedPatient ? (matchedPatient.stage_group || String(matchedPatient.case_snapshot?.stage_group || "Pending")) : prev?.stage,
            createdAt: activeRun.created_at?.slice(0, 16).replace("T", " ") ?? prev?.createdAt,
            caseSnapshot: matchedPatient?.case_snapshot ?? prev?.caseSnapshot,
          }));
          if (activeRunIdRef.current !== activeRun.run_id) {
            activeRunIdRef.current = activeRun.run_id;
            void pollBackendRun(activeRun.run_id);
            if (pollTimerRef.current !== null) window.clearInterval(pollTimerRef.current);
            pollTimerRef.current = window.setInterval(() => {
              void pollBackendRun(activeRun.run_id);
            }, 1500);
          }
        } else if (activePayload && activePayload.active === false && activeRunMeta?.runId) {
          // Confirm terminal state on /api/runs/{id} before clearing activeRunMeta (ignore transient errors)
          const checkRes = await fetch(`${API_BASE}/api/runs/${activeRunMeta.runId}`).catch(() => null);
          if (!cancelled && checkRes?.ok) {
            const runData = (await checkRes.json()) as BatchRunSummary;
            const roundMap = (runData as BatchRunSummary & { round_status?: Record<string, string> }).round_status;
            const r4Status = roundMap?.["4"];
            const isTerminal =
              runData.status === "stopped" ||
              r4Status === "completed" ||
              r4Status === "completed_with_errors";
            if (isTerminal) {
              activeRunIdRef.current = null;
              setActiveRunMeta(null);
            }
          }
        }
      } catch {
        // Ignore transient network errors; keep existing activeRunMeta
      }
    };

    void syncLive();
    const timer = window.setInterval(() => {
      void syncLive();
    }, 4500);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeRunMeta?.runId, currentPage, mergeBackendPatientsIntoArchive, pollBackendRun]);

  const syncSessionToForm = useCallback(
    (sess: IntakeSessionState, extractedUpdates?: Record<string, unknown>) => {
      if (syncFormTimerRef.current !== null) {
        window.clearTimeout(syncFormTimerRef.current);
        syncFormTimerRef.current = null;
      }
      suppressNextSyncFormRef.current = true;
      setActiveIntakeSession(sess);
      if (sess.case) {
        const mapped = caseSnapshotToForm(sess.case);
        const appendKeys = new Set(["pathology_summary", "imaging_summary", "case_summary"]);
        const extractedName = String(
          extractedUpdates?.patient_name ?? sess.extracted_patient_name ?? "",
        ).trim();
        setForm((prev) => {
          const next = { ...prev };
          if (extractedName && !(prev.patient_name || "").trim()) {
            next.patient_name = extractedName;
          }
          for (const [k, rawV] of Object.entries(mapped)) {
            if (k === "patient_name") continue;
            const v = String(rawV || "").trim();
            if (!v) continue;
            const prevVal = String(prev[k] || "").trim();
            if (
              appendKeys.has(k) &&
              prevVal &&
              !v.toLowerCase().includes(prevVal.toLowerCase()) &&
              !prevVal.toLowerCase().includes(v.toLowerCase())
            ) {
              next[k] = k === "case_summary" ? `${prevVal}\n${v}` : `${prevVal} | ${v}`;
            } else {
              next[k] = v;
            }
          }
          return next;
        });
      }
    },
    [],
  );

  const handleStartIntakeSession = async () => {
    if (syncFormTimerRef.current !== null) {
      window.clearTimeout(syncFormTimerRef.current);
      syncFormTimerRef.current = null;
    }
    setIntakeBusy(true);
    try {
      const payload = buildCasePayload();
      const res = await fetch(`${API_BASE}/api/intakes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case: payload }),
      });
      if (res.ok) {
        const sess = (await res.json()) as IntakeSessionState;
        syncSessionToForm(sess);
      }
    } finally {
      setIntakeBusy(false);
    }
  };

  const handleSendIntakeReply = async (replyText: string) => {
    if (!activeIntakeSession) return;
    if (syncFormTimerRef.current !== null) {
      window.clearTimeout(syncFormTimerRef.current);
      syncFormTimerRef.current = null;
    }
    setIntakeBusy(true);
    try {
      const nextQ = activeIntakeSession.screening?.next_question;
      const resp = await replyToIntakeSessionApi(activeIntakeSession.session_id, {
        reply_text: replyText,
        active_domain: nextQ?.domain ?? null,
        active_field_id: nextQ?.field_id ?? null,
      });
      syncSessionToForm(resp.session, resp.extracted_updates);
    } finally {
      setIntakeBusy(false);
    }
  };

  const handleDeclineIntakeDomain = async (domain: string) => {
    if (!activeIntakeSession) return;
    if (syncFormTimerRef.current !== null) {
      window.clearTimeout(syncFormTimerRef.current);
      syncFormTimerRef.current = null;
    }
    setIntakeBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/intakes/${activeIntakeSession.session_id}/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_type: "DECLINE_DOMAIN", domain }),
      });
      if (res.ok) {
        const sess = (await res.json()) as IntakeSessionState;
        syncSessionToForm(sess);
      }
    } finally {
      setIntakeBusy(false);
    }
  };

  useEffect(() => {
    if (!activeIntakeSession?.session_id || activeIntakeSession.state !== "SCREENING") {
      return;
    }
    if (suppressNextSyncFormRef.current) {
      suppressNextSyncFormRef.current = false;
      return;
    }
    const controller = new AbortController();
    syncFormTimerRef.current = window.setTimeout(async () => {
      try {
        const body = {
          scenario_title: (form.scenario_title || "").trim() || undefined,
          case_summary: (form.case_summary || "").trim() || undefined,
          age_years: (form.age_years || "").trim() || undefined,
          sex_at_birth: (form.sex_at_birth || "").trim() || undefined,
          primary_site: (form.primary_site || "").trim() || undefined,
          histology: (form.histology || "").trim() || undefined,
          clinical_t_stage: (form.clinical_t_stage || "").trim() || undefined,
          clinical_n_stage: (form.clinical_n_stage || "").trim() || undefined,
          clinical_m_stage: (form.clinical_m_stage || "").trim() || undefined,
          stage_group: (form.stage_group || "").trim() || undefined,
          performance_status: (form.performance_status || "").trim() || undefined,
          relevant_comorbidities: (form.relevant_comorbidities || "").trim() || undefined,
          prior_treatment: (form.prior_treatment || "").trim() || undefined,
          patient_goals: (form.patient_goals || "").trim() || undefined,
          social_context: (form.social_context || "").trim() || undefined,
          imaging_summary: (form.imaging_summary || "").trim() || undefined,
          pathology_summary: (form.pathology_summary || "").trim() || undefined,
        };
        const res = await fetch(
          `${API_BASE}/api/intakes/${activeIntakeSession.session_id}/sync-form`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            signal: controller.signal,
            body: JSON.stringify(body),
          },
        );
        if (!res.ok) return;
        const data = (await res.json()) as {
          session?: IntakeSessionState;
          applied_fields?: string[];
        };
        if (data.session && data.applied_fields && data.applied_fields.length > 0) {
          setActiveIntakeSession(data.session);
        }
      } catch {
        // ignore abort or transient network errors
      }
    }, 400);
    return () => {
      controller.abort();
      if (syncFormTimerRef.current !== null) {
        window.clearTimeout(syncFormTimerRef.current);
        syncFormTimerRef.current = null;
      }
    };
  }, [
    activeIntakeSession?.session_id,
    activeIntakeSession?.state,
    form.scenario_title,
    form.case_summary,
    form.age_years,
    form.sex_at_birth,
    form.primary_site,
    form.histology,
    form.clinical_t_stage,
    form.clinical_n_stage,
    form.clinical_m_stage,
    form.stage_group,
    form.performance_status,
    form.relevant_comorbidities,
    form.prior_treatment,
    form.patient_goals,
    form.social_context,
    form.imaging_summary,
    form.pathology_summary,
  ]);

  const ensurePreMdtSavedCase = async (
    forceFreshIntake = false,
  ): Promise<{ patientId: string; versionId: string }> => {
    const payload = buildCasePayload();
    const rawName = (form.patient_name || "").trim();
    const patientName =
      rawName.length >= 2 ? rawName : payload.scenario_title.slice(0, 80) || "Synthetic Patient";

    if (!forceFreshIntake && activePatientId && activeCaseVersionId) {
      return { patientId: activePatientId, versionId: activeCaseVersionId };
    }

    let sessionId =
      activeIntakeSession && activeIntakeSession.state === "SCREENING"
        ? activeIntakeSession.session_id
        : null;
    if (sessionId) {
      const syncRes = await fetch(`${API_BASE}/api/intakes/${sessionId}/sync-form`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!syncRes.ok) {
        sessionId = null;
      }
    }
    if (!sessionId) {
      const intakeRes = await fetch(`${API_BASE}/api/intakes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case: payload }),
      });
      if (!intakeRes.ok) {
        throw new Error(await readApiError(intakeRes, "Failed to create pre-MDT intake session."));
      }
      const intakeData = (await intakeRes.json()) as { session_id: string };
      sessionId = intakeData.session_id;
    }

    const acceptRes = await fetch(`${API_BASE}/api/intakes/${sessionId}/accept`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmed: true }),
    });
    if (!acceptRes.ok) {
      throw new Error(await readApiError(acceptRes, "Failed to accept pre-MDT intake."));
    }

    const promoteRes = await fetch(`${API_BASE}/api/intakes/${sessionId}/promote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        patient_name: patientName,
        ...(activePatientId ? { existing_patient_id: activePatientId } : {}),
      }),
    });
    setActiveIntakeSession(null);
    if (!promoteRes.ok) {
      throw new Error(await readApiError(promoteRes, "Failed to promote case to patient version."));
    }
    const patientDetail = (await promoteRes.json()) as PatientDetail & {
      versions?: Array<{ case_version_id: string; intake_session_id?: string | null }>;
    };
    const patientId = patientDetail.patient_id;
    const versions = patientDetail.versions ?? [];
    const matchedVersion =
      versions.find((v) => v.intake_session_id === sessionId) ??
      versions[0] ??
      versions[versions.length - 1];
    const versionId = matchedVersion?.case_version_id ?? null;
    if (!patientId || !versionId) {
      throw new Error("Promoted patient record did not return a case_version_id.");
    }
    setActivePatientId(patientId);
    setActiveCaseVersionId(versionId);

    void fetch(`${API_BASE}/api/patients`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: { patients?: BackendPatientSummary[] } | null) => {
        if (data?.patients) {
          mergeBackendPatientsIntoArchive(data.patients);
        }
      })
      .catch(() => {});

    const preRecord: ArchivedCase = {
      id: `pre-${patientId}`,
      caseCode: `PRE-${patientId.slice(0, 6).toUpperCase()}`,
      patientName,
      ageSex: `${payload.age_years ?? "N/A"} / ${form.sex_at_birth || "N/A"}`,
      primarySite: payload.primary_site || "Unassigned",
      diagnosis: payload.histology || payload.scenario_title || "Pre-MDT Case",
      stage: payload.stage_group || "Pending",
      status: "Pre-MDT Saved",
      patientId,
      caseVersionId: versionId,
      consensusPercent: 0,
      createdAt: new Date().toISOString().slice(0, 16).replace("T", " "),
      primaryRecommendation: "Pre-MDT intake saved. Resume case to run STG-00 and 4-round MDT.",
      clinicalRationale: [],
      followUpPlan: [],
      dissentingViews: [],
      radiationPlan: "Pending MDT",
      systemicPlan: "Pending MDT",
      surgicalPlan: "Pending MDT",
      evidenceSummary: "Pre-MDT saved in backend registry.",
      specialtyWeighting: [],
      participatingAgents: [],
      caseSnapshot: payload as unknown as Record<string, unknown>,
    };
    setArchivedCases((prev) => [
      preRecord,
      ...prev.filter((item) => item.id !== preRecord.id && item.patientId !== patientId),
    ]);
    return { patientId, versionId };
  };

  // Real pipeline: /api/intakes -> /accept -> /promote -> /api/patients/{id}/runs (full_simulation: true)
  const handleStartSimulation = async () => {
    setSimError(null);
    setIsTranscriptReadOnly(false);
    stopPolling();

    const activeList = agents.filter((a) => a.active);
    const initStatuses: Record<string, AgentSeatStatus> = {};
    activeList.forEach((a) => {
      initStatuses[a.id] = "queued";
    });
    setRoundSeatStatuses({ 1: initStatuses });
    setRoundSeatConclusions({});
    setRoundSeatArguments({});
    setRoundSeatRedFlags({});
    setCompletedRounds([]);
    lastAutoRoundRef.current = 1;
    setLiveRound(1);
    setUserSelectedRound(null);
    setPreMdtStaging(null);
    setSimState("running");

    try {
      const { patientId, versionId } = await ensurePreMdtSavedCase();

      // 4. Launch full 4-round simulation (STG-00 + R1 -> R2 -> R3 -> R4 Chair)
      const runRes = await fetch(`${API_BASE}/api/patients/${patientId}/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          case_version_id: versionId,
          full_simulation: true,
          batch_concurrency: settings.batchConcurrency ?? 4,
          pause_between_rounds: settings.pauseBetweenRounds,
        }),
      });
      if (!runRes.ok) {
        throw new Error(await readApiError(runRes, "Failed to start 4-round MDT simulation."));
      }
      const runSummary = (await runRes.json()) as BatchRunSummary;
      activeRunIdRef.current = runSummary.run_id;
      const startPayload = buildCasePayload();
      const sexShort = startPayload.sex_at_birth?.toUpperCase().startsWith("F")
        ? "F"
        : startPayload.sex_at_birth?.toUpperCase().startsWith("M")
          ? "M"
          : "N/A";
      setActiveRunMeta({
        runId: runSummary.run_id,
        status: "running",
        activeRound: 1,
        activeSpeakerId: runSummary.current_agent_id ?? null,
        completedCount: 0,
        totalCount: activeList.length || 38,
        patientId,
        caseVersionId: versionId,
        patientName: (form.patient_name || "").trim() || startPayload.scenario_title || "Active MDT Case",
        ageSex: `${startPayload.age_years ?? "N/A"}${sexShort !== "N/A" ? sexShort : ""}`,
        primarySite: startPayload.primary_site || "Unassigned",
        diagnosis: startPayload.histology || startPayload.scenario_title || "Oncology Case",
        stage:
          runSummary.pre_mdt_staging?.provisional_stage_label ||
          startPayload.stage_group ||
          "Pending",
        createdAt: new Date().toISOString().slice(0, 16).replace("T", " "),
        caseSnapshot: startPayload as unknown as Record<string, unknown>,
      });
      if (runSummary.pre_mdt_staging) {
        setPreMdtStaging(runSummary.pre_mdt_staging);
      }

      void pollBackendRun(runSummary.run_id);
      pollTimerRef.current = window.setInterval(() => {
        void pollBackendRun(runSummary.run_id);
      }, 1500);
    } catch (err) {
      setSimState("idle");
      setActiveRunMeta(null);
      setSimError(
        err instanceof Error
          ? err.message
          : "Unable to reach the FastAPI/Ollama simulation backend.",
      );
    }
  };

  const handlePauseToggle = async () => {
    const runId = activeRunIdRef.current;
    if (!runId) return;
    if (simState === "running") {
      setSimState("paused");
      setActiveRunMeta((prev) => (prev ? { ...prev, status: "paused" } : prev));
      await fetch(`${API_BASE}/api/runs/${runId}/pause`, { method: "POST" }).catch(() => {});
    } else if (simState === "paused") {
      setSimState("running");
      setActiveRunMeta((prev) => (prev ? { ...prev, status: "running" } : prev));
      await fetch(`${API_BASE}/api/runs/${runId}/unpause`, { method: "POST" }).catch(() => {});
    }
  };

  const handleStopSimulation = async () => {
    const runId = activeRunIdRef.current;
    stopPolling();
    if (runId) {
      await fetch(`${API_BASE}/api/runs/${runId}/stop`, { method: "POST" }).catch(() => {});
      const r1Conc = roundSeatConclusions[1] ?? {};
      const r1Stat = roundSeatStatuses[1] ?? {};
      if (Object.keys(r1Conc).length > 0) {
        finalizeAndArchiveCase("Stopped Early", r1Conc, r1Stat, null, runId, preMdtStaging);
      }
    }
    activeRunIdRef.current = null;
    setActiveRunMeta(null);
    setSimState("idle");
    setLiveRound(1);
    setUserSelectedRound(null);
    setCompletedRounds([]);
    setRoundSeatStatuses({});
    setRoundSeatConclusions({});
    setRoundSeatArguments({});
    setRoundSeatRedFlags({});
    setActiveSpeakerId(null);
    setSelectedSimAgentId(null);
  };

  const handleRestartSimulation = async () => {
    const runId = activeRunIdRef.current;
    stopPolling();
    if (runId) {
      await fetch(`${API_BASE}/api/runs/${runId}/restart`, { method: "POST" }).catch(() => {});
    }
    await handleStartSimulation();
  };

  const handleRunFirst = async (agentId: string) => {
    const runId = activeRunIdRef.current;
    if (!runId) return;
    await fetch(`${API_BASE}/api/runs/${runId}/rounds/${liveRound}/agents/${agentId}/prioritize`, {
      method: "POST",
    }).catch(() => {});
  };

  const handleRetryAgent = async (agentId: string) => {
    const runId = activeRunIdRef.current;
    if (!runId) return;
    setRoundSeatStatuses((prev) => ({
      ...prev,
      [liveRound]: { ...(prev[liveRound] || {}), [agentId]: "queued" },
    }));
    await fetch(`${API_BASE}/api/runs/${runId}/rounds/${liveRound}/agents/${agentId}/run`, {
      method: "POST",
    }).catch(() => {});
  };

  const handlePauseAgent = async (agentId: string) => {
    const runId = activeRunIdRef.current;
    if (!runId) return;
    setRoundSeatStatuses((prev) => ({
      ...prev,
      [liveRound]: { ...(prev[liveRound] || {}), [agentId]: "paused" },
    }));
    await fetch(`${API_BASE}/api/runs/${runId}/rounds/${liveRound}/agents/${agentId}/stop`, {
      method: "POST",
    }).catch(() => {});
  };

  const handleUpdateAgent = (id: string, patch: Partial<VmdtAgentConfig>) => {
    setAgents((prev) => {
      const next = prev.map((a) => (a.id === id ? { ...a, ...patch } : a));
      const overrides: Record<string, Partial<VmdtAgentConfig>> = {};
      next.forEach((a) => {
        overrides[a.id] = {
          displayName: a.displayName,
          teamId: a.teamId,
          specialty: a.specialty,
          active: a.active,
          avatarVariant: a.avatarVariant,
          availableResources: a.availableResources,
          unavailableResources: a.unavailableResources,
          model: a.model,
          temperature: a.temperature,
          extraInstructions: a.extraInstructions,
        };
      });
      try {
        window.localStorage.setItem(AGENT_OVERRIDES_KEY, JSON.stringify(overrides));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const handleAddCustomAgent = (teamId: TeamId): string => {
    const newId = `CUSTOM-${Math.floor(100 + Math.random() * 899)}`;
    const newAgent: VmdtAgentConfig = {
      id: newId,
      backendAgentId: newId,
      displayName: `Dr. Custom Specialist (${newId})`,
      specialty: TEAM_DEFINITIONS[teamId].label,
      subspecialty: "Custom User-Added Consultant",
      teamId,
      innatePersonality: "Custom multidisciplinary advisory lens added by clinic lead.",
      personalitySummary: "Custom Specialty Advisor • Local Clinic Context",
      active: true,
      resourceConstrained: true,
      availableResources: [...settings.availableFacilities],
      unavailableResources: [...settings.unavailableFacilities],
      model: settings.defaultModel,
      temperature: 0.25,
      extraInstructions: "",
      avatarVariant: Math.floor(Math.random() * 8),
      scrubColor: TEAM_DEFINITIONS[teamId].accentDark,
      hasGlasses: false,
      propType: "tablet",
      isCustom: true,
    };
    setAgents((prev) => [...prev, newAgent]);
    return newId;
  };

  const handleResetAgentsToDefaults = () => {
    try {
      window.localStorage.removeItem(AGENT_OVERRIDES_KEY);
    } catch {
      // ignore
    }
    setAgents(
      mapBackendAgentsToVmdtConfigs(
        [],
        settings.availableFacilities,
        settings.unavailableFacilities,
        settings.defaultModel,
      ),
    );
  };

  const handleExportAllCasesJson = () => {
    const blob = new Blob([JSON.stringify(archivedCases, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `virtual-mdt-archive-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const currentSeatStatuses = roundSeatStatuses[viewedRound] ?? {};
  const currentSeatConclusions = roundSeatConclusions[viewedRound] ?? {};
  const currentSeatArguments = roundSeatArguments[viewedRound] ?? {};
  const currentSeatRedFlags = roundSeatRedFlags[viewedRound] ?? {};
  const maxReachedRound =
    isTranscriptReadOnly || simState === "completed"
      ? settings.rounds
      : Math.min(settings.rounds, Math.max(liveRound, ...completedRounds, 1));
  const isViewingHistoricalRound =
    viewedRound < liveRound &&
    !isTranscriptReadOnly &&
    (simState === "running" || simState === "paused");
  const allRedFlags = useMemo(() => {
    const list: Array<{ agentId: string; roundNumber: number; reason: string; stanceStatus?: string }> = [];
    for (const rNum of [1, 2, 3, 4]) {
      const map = roundSeatRedFlags[rNum] ?? {};
      for (const [aid, meta] of Object.entries(map)) {
        if (meta.redFlag) {
          list.push({
            agentId: aid,
            roundNumber: rNum,
            reason: meta.reason || "Safety or evidence concern raised.",
            stanceStatus: meta.stanceStatus,
          });
        }
      }
    }
    return list;
  }, [roundSeatRedFlags]);

  const handleReturnToActiveRun = useCallback(() => {
    if (activeRunMeta) {
      activeRunIdRef.current = activeRunMeta.runId;
      setIsTranscriptReadOnly(false);
      setSimState(activeRunMeta.status);
      setLiveRound(activeRunMeta.activeRound);
      setUserSelectedRound(null);
      void pollBackendRun(activeRunMeta.runId);
    }
    setCurrentPage("simulation");
  }, [activeRunMeta, pollBackendRun]);

  const unifiedPastCases = useMemo<ArchivedCase[]>(() => {
    const statusPriority: Record<ArchivedCase["status"], number> = {
      Running: 5,
      Paused: 4,
      Completed: 3,
      "Stopped Early": 2,
      Failed: 2,
      "Pre-MDT Saved": 1,
    };

    const byKey = new Map<string, ArchivedCase>();
    for (const item of archivedCases) {
      const key = item.patientId ? `pat:${item.patientId}` : item.runId ? `run:${item.runId}` : `id:${item.id}`;
      const existing = byKey.get(key);
      if (!existing || statusPriority[item.status] >= statusPriority[existing.status]) {
        byKey.set(key, item);
      }
    }

    if (activeRunMeta) {
      const liveRound = activeRunMeta.activeRound;
      const rStatuses = roundSeatStatuses[liveRound] ?? roundSeatStatuses[1] ?? {};
      const rConclusions = roundSeatConclusions[liveRound] ?? roundSeatConclusions[1] ?? {};
      const agentMap = new Map(agents.map((a) => [a.id, a]));
      const activeSpeakerAgent = activeRunMeta.activeSpeakerId
        ? agentMap.get(activeRunMeta.activeSpeakerId)
        : undefined;

      const livePartialOpinions = Object.entries(rConclusions)
        .filter(([, conc]) => Boolean(conc && conc.trim()))
        .slice(-6)
        .reverse()
        .map(([aid, conc]) => ({
          agentId: aid,
          agentName: agentMap.get(aid)?.displayName || aid,
          conclusion: conc,
          status: rStatuses[aid] || "completed",
        }));

      const liveKey = activeRunMeta.patientId
        ? `pat:${activeRunMeta.patientId}`
        : `run:${activeRunMeta.runId}`;
      const existingForLive = byKey.get(liveKey);

      const liveCase: ArchivedCase = {
        ...(existingForLive ?? {
          caseCode: activeRunMeta.patientId
            ? `MDT-${activeRunMeta.patientId.slice(0, 6).toUpperCase()}`
            : `RUN-${activeRunMeta.runId.slice(0, 8).toUpperCase()}`,
          patientName: activeRunMeta.patientName || "Active MDT Case",
          ageSex: activeRunMeta.ageSex || "N/A",
          primarySite: activeRunMeta.primarySite || "Unassigned",
          diagnosis: activeRunMeta.diagnosis || "Oncology Case",
          stage: activeRunMeta.stage || "Pending",
          consensusPercent: 0,
          createdAt: activeRunMeta.createdAt || new Date().toISOString().slice(0, 16).replace("T", " "),
          clinicalRationale: [],
          followUpPlan: [],
          dissentingViews: [],
          radiationPlan: "In progress (live MDT)",
          systemicPlan: "In progress (live MDT)",
          surgicalPlan: "In progress (live MDT)",
          evidenceSummary: "Live simulation running across 38 oncology specialists.",
          specialtyWeighting: [],
          participatingAgents: [],
          caseSnapshot: activeRunMeta.caseSnapshot ?? {},
        }),
        id: `run-${activeRunMeta.runId}`,
        runId: activeRunMeta.runId,
        patientId: activeRunMeta.patientId ?? existingForLive?.patientId ?? null,
        caseVersionId: activeRunMeta.caseVersionId ?? existingForLive?.caseVersionId ?? null,
        status: activeRunMeta.status === "paused" ? "Paused" : "Running",
        activeRound: liveRound,
        activeSpeakerId: activeRunMeta.activeSpeakerId,
        activeSpeakerName: activeSpeakerAgent?.displayName ?? activeRunMeta.activeSpeakerId ?? null,
        completedAgentsCount: activeRunMeta.completedCount,
        totalAgentsCount: activeRunMeta.totalCount,
        livePartialOpinions,
        primaryRecommendation: `Round ${liveRound} of 4 in progress (${activeRunMeta.completedCount}/${activeRunMeta.totalCount} specialists completed).${
          activeSpeakerAgent ? ` Currently speaking: ${activeSpeakerAgent.id} (${activeSpeakerAgent.displayName}).` : ""
        }`,
      };
      byKey.set(liveKey, liveCase);
    }

    return Array.from(byKey.values());
  }, [activeRunMeta, agents, archivedCases, roundSeatConclusions, roundSeatStatuses]);

  const profileStats = useMemo(() => {
    const convenedList = unifiedPastCases.filter((c) => c.status !== "Pre-MDT Saved");
    const completedList = convenedList.filter((c) => c.status === "Completed");
    const numericConsensus = completedList
      .map((c) => c.consensusPercent)
      .filter((v): v is number => typeof v === "number" && Number.isFinite(v) && v > 0);
    const avgConsensus =
      completedList.length > 0 && numericConsensus.length > 0
        ? Math.round(numericConsensus.reduce((acc, v) => acc + v, 0) / numericConsensus.length)
        : null;
    return { convened: convenedList.length, completed: completedList.length, avgConsensus };
  }, [unifiedPastCases]);

  const hasLiveActiveRun = Boolean(activeRunMeta) || simState === "running" || simState === "paused";
  const liveBannerRound = activeRunMeta?.activeRound ?? liveRound;
  const liveBannerPaused = activeRunMeta ? activeRunMeta.status === "paused" : simState === "paused";

  return (
    <div className="flex h-dvh w-screen flex-col overflow-hidden bg-gradient-to-br from-[#F8FAFC] to-[#E2E8F0] text-[#0F172A] transition-colors duration-300 dark:from-[#070B14] dark:to-[#0D1526] dark:text-[#F8FAFC]">
      <TopNavbar
        currentPage={currentPage}
        onNavigate={(page) => setCurrentPage(page)}
        resolvedTheme={resolvedTheme}
        onToggleTheme={toggleTheme}
        userProfile={userProfile}
        onOpenProfile={() => setProfileOpen(true)}
        profileOpen={profileOpen}
        hasActiveRun={hasLiveActiveRun}
        activeRunRound={liveBannerRound}
        activeRunPaused={liveBannerPaused}
        onReturnToActiveRun={handleReturnToActiveRun}
      />

      <main className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
        <AnimatePresence mode="wait">
          <motion.div
            key={currentPage}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.18 }}
            className="flex min-h-0 flex-1 flex-col overflow-hidden"
          >
            {currentPage === "hall" && (
              <Page1Hall
                agents={agents}
                cameraPanMode={settings.cameraPanMode ?? "auto"}
                hasActiveRun={hasLiveActiveRun}
                activeRunRound={liveBannerRound}
                activeRunPaused={liveBannerPaused}
                onReturnToActiveRun={handleReturnToActiveRun}
                onSubmitCase={() => setCurrentPage("intake")}
              />
            )}

            {currentPage === "intake" && (
              <Page2Intake
                form={form}
                voiceLanguage={settings.voiceLanguage}
                intakeSession={activeIntakeSession}
                intakeBusy={intakeBusy}
                onStartIntakeSession={() => void handleStartIntakeSession()}
                onSendIntakeReply={(txt) => void handleSendIntakeReply(txt)}
                onDeclineIntakeDomain={(dom) => void handleDeclineIntakeDomain(dom)}
                onChangeField={(k, v) => setForm((prev) => ({ ...prev, [k]: v }))}
                onLoadPreset={(presetForm) => {
                  setActiveIntakeSession(null);
                  setActivePatientId(null);
                  setActiveCaseVersionId(null);
                  setForm({ ...emptyForm, ...presetForm });
                }}
                onResetForm={() => {
                  setActiveIntakeSession(null);
                  setActivePatientId(null);
                  setActiveCaseVersionId(null);
                  setForm({ ...emptyForm });
                }}
                onBackToHall={() => setCurrentPage("hall")}
                onProceedToAudit={() => {
                  setConveneError(null);
                  setCurrentPage("audit");
                  void ensurePreMdtSavedCase(true).catch(() => {});
                  void runCaseAudit();
                }}
              />
            )}

            {currentPage === "audit" && (
              <Page3Audit
                findings={auditFindings}
                preMdtStaging={preMdtStaging}
                isScanning={isScanningAudit}
                isConvening={isConvening}
                conveneError={conveneError}
                onBackToIntake={() => setCurrentPage("intake")}
                onReAudit={() => void runCaseAudit()}
                onResolveFinding={handleResolveFinding}
                onAcceptDerivedStage={() => {
                  if (!preMdtStaging) return;
                  const tVal = preMdtStaging.provisional_tnm?.t || "";
                  const nVal = preMdtStaging.provisional_tnm?.n || "";
                  const mVal = preMdtStaging.provisional_tnm?.m || "";
                  const sgVal = preMdtStaging.provisional_tnm?.stage_group || "";
                  const resObj: StagingUserResolution = {
                    action: "accepted_derived",
                    override_reason: null,
                    resolved_at: new Date().toISOString(),
                  };
                  setForm((prev) => ({
                    ...prev,
                    ...(tVal ? { clinical_t_stage: tVal } : {}),
                    ...(nVal ? { clinical_n_stage: nVal } : {}),
                    ...(mVal ? { clinical_m_stage: mVal } : {}),
                    ...(sgVal ? { stage_group: sgVal } : {}),
                  }));
                  setVerifiedStageOverride(preMdtStaging.provisional_stage_label);
                  setStagingResolution(resObj);
                  setPreMdtStaging((prev) => (prev ? { ...prev, user_resolution: resObj, discrepancies: [], structured_discrepancies: [] } : prev));
                  setAuditFindings((prev) =>
                    prev.map((f) =>
                      f.fieldKey === "stage_group"
                        ? { ...f, resolvedValue: preMdtStaging.provisional_stage_label }
                        : f,
                    ),
                  );
                }}
                onKeepProvidedOverride={(reason: string) => {
                  const resObj: StagingUserResolution = {
                    action: "kept_provided_override",
                    override_reason: reason,
                    resolved_at: new Date().toISOString(),
                  };
                  setStagingResolution(resObj);
                  setPreMdtStaging((prev) => (prev ? { ...prev, user_resolution: resObj } : prev));
                  setAuditFindings((prev) =>
                    prev.map((f) =>
                      f.fieldKey === "stage_group"
                        ? { ...f, resolvedValue: `Override: ${reason}` }
                        : f,
                    ),
                  );
                }}
                onConveneBoard={() => {
                  void (async () => {
                    setIsConvening(true);
                    setConveneError(null);
                    try {
                      await ensurePreMdtSavedCase(true);
                      setIsTranscriptReadOnly(false);
                      setSimError(null);
                      setSimState("idle");
                      setCurrentPage("simulation");
                    } catch (err) {
                      setConveneError(
                        err instanceof Error ? err.message : "Failed to accept and promote intake.",
                      );
                    } finally {
                      setIsConvening(false);
                    }
                  })();
                }}
              />
            )}

            {currentPage === "simulation" && (
              <Page4Simulation
                agents={agents}
                cameraPanMode={settings.cameraPanMode ?? "auto"}
                simState={simState}
                activeRound={viewedRound}
                liveRound={liveRound}
                maxReachedRound={maxReachedRound}
                isViewingHistoricalRound={isViewingHistoricalRound}
                onJumpToLive={() => setUserSelectedRound(null)}
                maxRounds={settings.rounds}
                completedRounds={completedRounds}
                preMdtStaging={preMdtStaging}
                simError={simError}
                seatStatuses={currentSeatStatuses}
                seatConclusions={currentSeatConclusions}
                seatArguments={currentSeatArguments}
                seatRedFlags={currentSeatRedFlags}
                redFlags={allRedFlags}
                activeSpeakerId={activeSpeakerId}
                selectedAgentId={selectedSimAgentId}
                isReadOnly={isTranscriptReadOnly}
                onSelectAgent={setSelectedSimAgentId}
                onSelectRound={(r) => {
                  if (r <= maxReachedRound) {
                    setUserSelectedRound(r === liveRound ? null : r);
                  }
                }}
                onStart={() => void handleStartSimulation()}
                onPauseToggle={() => void handlePauseToggle()}
                onRestart={() => void handleRestartSimulation()}
                onStop={() => void handleStopSimulation()}
                onRunFirst={(id) => void handleRunFirst(id)}
                onRetryAgent={(id) => void handleRetryAgent(id)}
                onPauseAgent={(id) => void handlePauseAgent(id)}
                onBackToAudit={() =>
                  setCurrentPage(isTranscriptReadOnly ? "past-cases" : "audit")
                }
                onViewConsensus={() => setCurrentPage("decision")}
              />
            )}

            {currentPage === "decision" && (
              <Page5Decision
                caseRecord={activeDecisionCase}
                onBackToSimulation={() => setCurrentPage("simulation")}
                onExportPdf={() => {
                  void hydrateArchivedCaseForExport(activeDecisionCase, API_BASE).then((hydrated) =>
                    exportCaseAsPdf(
                      hydrated,
                      settings.institutionName,
                      settings.pdfBranding,
                      "summary",
                    ),
                  );
                }}
                onExportCompletePdf={() => {
                  void hydrateArchivedCaseForExport(activeDecisionCase, API_BASE).then((hydrated) =>
                    exportCaseAsPdf(
                      hydrated,
                      settings.institutionName,
                      settings.pdfBranding,
                      "complete",
                    ),
                  );
                }}
                onExportJson={() => {
                  void hydrateArchivedCaseForExport(activeDecisionCase, API_BASE).then((hydrated) =>
                    exportCaseAsJson(hydrated),
                  );
                }}
                onExploreEvidenceGrid={() => setCurrentPage("evidence")}
                onStartNewCase={() => {
                  setActiveIntakeSession(null);
                  setForm({ ...emptyForm });
                  setSimState("idle");
                  setCurrentPage("intake");
                }}
              />
            )}

            {currentPage === "past-cases" && (
              <Page6PastCases
                cases={unifiedPastCases}
                onBackToHall={() => setCurrentPage("hall")}
                onJumpToLiveHall={() => handleReturnToActiveRun()}
                onOpenDecision={(c) => {
                  setActiveDecisionCase(c);
                  setCurrentPage("decision");
                }}
                onReviewTranscript={(c) => {
                  const stMap: Record<string, AgentSeatStatus> = {};
                  const concMap: Record<string, string> = {};
                  c.participatingAgents.forEach((p) => {
                    stMap[p.id] = p.status;
                    concMap[p.id] = p.conclusion;
                  });
                  setRoundSeatStatuses({ 1: stMap, 2: stMap, 3: stMap, 4: stMap });
                  setRoundSeatConclusions({ 1: concMap, 2: concMap, 3: concMap, 4: concMap });
                  setRoundSeatArguments({ 1: concMap, 2: concMap, 3: concMap, 4: concMap });
                  setCompletedRounds([1, 2, 3, 4]);
                  setLiveRound(4);
                  setUserSelectedRound(null);
                  setSimState("completed");
                  setIsTranscriptReadOnly(true);
                  setActiveDecisionCase(c);
                  setCurrentPage("simulation");
                }}
                onCloneRerun={(c) => {
                  setActiveIntakeSession(null);
                  setActivePatientId(null);
                  setActiveCaseVersionId(null);
                  const hydrated = caseSnapshotToForm(c.caseSnapshot as unknown as SyntheticCasePayload);
                  if (c.patientName && !/^unknown\b/i.test(c.patientName.trim())) {
                    hydrated.patient_name = c.patientName.trim();
                  }
                  setForm(hydrated);
                  setCurrentPage("intake");
                }}
                onResumePreMdt={(c) => {
                  setActiveIntakeSession(null);
                  setActivePatientId(c.patientId ?? null);
                  setActiveCaseVersionId(c.caseVersionId ?? null);
                  const hydrated = caseSnapshotToForm(c.caseSnapshot as unknown as SyntheticCasePayload);
                  if (c.patientName && !/^unknown\b/i.test(c.patientName.trim())) {
                    hydrated.patient_name = c.patientName.trim();
                  }
                  setForm(hydrated);
                  setCurrentPage("audit");
                  void runCaseAudit();
                }}
                onExportPdf={(c) => {
                  void hydrateArchivedCaseForExport(c, API_BASE).then((hydrated) =>
                    exportCaseAsPdf(hydrated, settings.institutionName, settings.pdfBranding, "summary"),
                  );
                }}
                onExportCompletePdf={(c) => {
                  void hydrateArchivedCaseForExport(c, API_BASE).then((hydrated) =>
                    exportCaseAsPdf(hydrated, settings.institutionName, settings.pdfBranding, "complete"),
                  );
                }}
                onExportJson={(c) => {
                  void hydrateArchivedCaseForExport(c, API_BASE).then((hydrated) =>
                    exportCaseAsJson(hydrated),
                  );
                }}
                onDeleteCase={(id) => {
                  void (async () => {
                    const target = archivedCases.find((item) => item.id === id);
                    if (target?.patientId) {
                      const res = await fetch(`${API_BASE}/api/patients/${target.patientId}`, {
                        method: "DELETE",
                      });
                      if (!res.ok && res.status !== 404) {
                        const msg = await readApiError(res, "Failed to delete case.");
                        throw new Error(msg);
                      }
                    }
                    setArchivedCases((prev) => prev.filter((item) => item.id !== id));
                    if (target?.patientId && target.patientId === activePatientId) {
                      setActivePatientId(null);
                      setActiveCaseVersionId(null);
                      setActiveIntakeSession(null);
                    }
                  })();
                }}
                onDeleteAllCases={async () => {
                  const res = await fetch(`${API_BASE}/api/patients`, {
                    method: "DELETE",
                  });
                  if (!res.ok) {
                    const msg = await readApiError(res, "Stop the active MDT run before deleting all cases.");
                    throw new Error(msg);
                  }
                  activeRunIdRef.current = null;
                  setActiveRunMeta(null);
                  setArchivedCases([]);
                  setActivePatientId(null);
                  setActiveCaseVersionId(null);
                  setActiveIntakeSession(null);
                }}
              />
            )}

            {currentPage === "evidence" && (
              <PageEvidenceGrid
                onBackToHall={() => setCurrentPage("hall")}
                onConfigureApis={() => {
                  setSettingsInitialCategory("evidence");
                  setCurrentPage("settings");
                }}
              />
            )}

            {currentPage === "agents" && (
              <Page7Agents
                agents={agents}
                availableModels={availableModels}
                onUpdateAgent={handleUpdateAgent}
                onAddCustomAgent={handleAddCustomAgent}
                onResetDefaults={handleResetAgentsToDefaults}
                onBackToHall={() => setCurrentPage("hall")}
              />
            )}

            {currentPage === "settings" && (
              <Page8Settings
                settings={settings}
                availableModels={availableModels}
                initialCategory={settingsInitialCategory}
                onUpdateSettings={(patch) => {
                  setSettings((prev) => ({ ...prev, ...patch }));
                  if (typeof patch.institutionName === "string") {
                    setUserProfile((prev) =>
                      prev.institution === patch.institutionName
                        ? prev
                        : { ...prev, institution: patch.institutionName! },
                    );
                  }
                  if (patch.defaultTheme) {
                    setThemeMode(patch.defaultTheme);
                  }
                }}
                onExportAllCases={handleExportAllCasesJson}
                onClearAllCases={() => {
                  void (async () => {
                    const res = await fetch(`${API_BASE}/api/patients`, {
                      method: "DELETE",
                    });
                    if (!res.ok) {
                      return;
                    }
                    activeRunIdRef.current = null;
                    setActiveRunMeta(null);
                    setArchivedCases([]);
                    setActivePatientId(null);
                    setActiveCaseVersionId(null);
                    setActiveIntakeSession(null);
                  })();
                }}
                onResetAllSettings={() => {
                  setSettings(DEFAULT_SETTINGS);
                  setUserProfile((prev) => ({
                    ...prev,
                    institution: DEFAULT_SETTINGS.institutionName,
                  }));
                  setThemeMode(DEFAULT_SETTINGS.defaultTheme);
                }}
                onBackToHall={() => setCurrentPage("hall")}
              />
            )}
          </motion.div>
        </AnimatePresence>
      </main>

      <UserProfileDrawer
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        profile={userProfile}
        onSaveProfile={(next) => {
          setUserProfile(next);
          if (typeof next.institution === "string") {
            setSettings((prev) =>
              prev.institutionName === next.institution
                ? prev
                : { ...prev, institutionName: next.institution },
            );
          }
        }}
        stats={profileStats}
        resolvedTheme={resolvedTheme}
        onToggleTheme={toggleTheme}
        onOpenSettings={() => setCurrentPage("settings")}
        onSignOutReset={() => {
          setUserProfile(DEFAULT_PROFILE);
          setSettings((prev) => ({
            ...prev,
            institutionName: DEFAULT_PROFILE.institution,
          }));
        }}
      />
    </div>
  );
}

export default App;
