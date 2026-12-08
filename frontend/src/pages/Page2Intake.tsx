import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Circle,
  FileUp,
  Mic,
  MicOff,
  Paperclip,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { API_BASE, buildSmartScenarioTitle, normalizeTnmComponent, parseIntakeTextApi } from "../caseFormHelpers.js";
import { ConversationalIntakePanel } from "../components/ConversationalIntakePanel.js";
import { IntakeHostIllustration } from "../components/vmdt/DoctorAvatar.js";
import { PRESET_CASES } from "../presetCases.js";
import type { IntakeSessionState, PhiAlert, SafetyFlag } from "../types.js";

interface Page2IntakeProps {
  form: Record<string, string>;
  onChangeField: (key: string, val: string) => void;
  onLoadPreset: (presetForm: Record<string, string>) => void;
  onResetForm: () => void;
  onBackToHall: () => void;
  onProceedToAudit: () => void;
  voiceLanguage: string;
  intakeSession?: IntakeSessionState | null;
  intakeBusy?: boolean;
  onStartIntakeSession?: () => void;
  onSendIntakeReply?: (replyText: string) => void;
  onDeclineIntakeDomain?: (domain: string) => void;
}

type SpeechRec = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

export const Page2Intake: React.FC<Page2IntakeProps> = ({
  form,
  onChangeField,
  onLoadPreset,
  onResetForm,
  onBackToHall,
  onProceedToAudit,
  voiceLanguage,
  intakeSession = null,
  intakeBusy = false,
  onStartIntakeSession,
  onSendIntakeReply,
  onDeclineIntakeDomain,
}) => {
  const [focusedSection, setFocusedSection] = useState<string>("welcome");
  const [activeInputKey, setActiveInputKey] = useState<string>("case_summary");
  const [isListening, setIsListening] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [autoFillOpen, setAutoFillOpen] = useState(false);
  const [rawNote, setRawNote] = useState("");
  const [useLlmHybrid, setUseLlmHybrid] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  const [phiAlerts, setPhiAlerts] = useState<PhiAlert[]>([]);
  const [phiConfirmed, setPhiConfirmed] = useState(false);
  const [safetyFlags, setSafetyFlags] = useState<SafetyFlag[]>([]);
  const [perfScale, setPerfScale] = useState<"ECOG" | "KPS">(() =>
    /^kps\b/i.test((form.performance_status || "").trim()) ? "KPS" : "ECOG",
  );
  const [otherComorbOpen, setOtherComorbOpen] = useState(false);
  const [otherComorbText, setOtherComorbText] = useState("");
  const [otherGoalOpen, setOtherGoalOpen] = useState(false);
  const [otherGoalText, setOtherGoalText] = useState("");
  const [otherHabitOpen, setOtherHabitOpen] = useState(false);
  const [otherHabitText, setOtherHabitText] = useState("");
  const [habitDetails, setHabitDetails] = useState("");
  const [histologyOtherMode, setHistologyOtherMode] = useState(false);
  const [imagingRows, setImagingRows] = useState<
    Array<{ id: string; modality: string; region: string; findings: string }>
  >([]);
  const [stgAutoComputed, setStgAutoComputed] = useState(false);
  const [stageManualOverride, setStageManualOverride] = useState(false);
  const [titleManualOverride, setTitleManualOverride] = useState(false);
  const lastAutoTitleRef = useRef<string>("");
  const recognitionRef = useRef<SpeechRec | null>(null);

  const CURATED_HISTOLOGIES = [
    "Squamous cell carcinoma",
    "Adenocarcinoma",
    "Invasive ductal carcinoma (IDC)",
    "Invasive lobular carcinoma (ILC)",
    "Small cell carcinoma",
    "Urothelial carcinoma",
    "Glioblastoma (IDH-wildtype)",
    "Astrocytoma / Oligodendroglioma",
    "Meningioma",
    "Melanoma",
    "Sarcoma",
    "Lymphoma (DLBCL / Hodgkin)",
    "Neuroendocrine tumor",
  ] as const;

  const IMAGING_MODALITIES = [
    "CT",
    "CECT",
    "MRI",
    "PET-CT",
    "X-Ray",
    "USG",
    "Bone Scan",
    "Mammogram",
    "Endoscopy",
    "Other",
  ] as const;

  const IMAGING_REGIONS = [
    "Head & Neck",
    "Brain",
    "Chest / Thorax",
    "Abdomen",
    "Pelvis",
    "Whole Body",
    "Breast",
    "Spine",
    "Other",
  ] as const;

  const CURATED_GOALS = [
    "Curative Intent",
    "Organ / Function Preservation",
    "Speech & Swallowing Preservation",
    "Watch-and-Wait / Non-Operative",
    "Cardiac / Toxicity Sparing",
    "Shorter Course / Hypofractionation",
    "Fertility Preservation",
    "Financial / Travel Constraints",
    "Symptom Palliation",
  ] as const;

  const CURATED_HABITS = [
    "Tobacco Smoking (Cigarettes / Beedi)",
    "Smokeless Tobacco / Gutkha / Betel Quid",
    "Alcohol Use",
    "Prior Radiation Exposure",
    "Family History of Cancer",
  ] as const;

  const CURATED_COMORBIDITIES = [
    "T2DM",
    "Hypertension",
    "CAD / IHD",
    "CIED / Pacemaker / ICD",
    "COPD / Asthma",
    "CKD / Renal Impairment",
    "CLD / Cirrhosis",
    "Hypothyroidism",
    "Prior Radiation Therapy",
    "Immunocompromised / HIV",
    "Anticoagulation",
  ] as const;

  const ECOG_OPTIONS = [
    { value: "ECOG 0", label: "ECOG 0 (Fully active)" },
    { value: "ECOG 1", label: "ECOG 1 (Restricted strenuous activity)" },
    { value: "ECOG 2", label: "ECOG 2 (Ambulatory, capable of self-care)" },
    { value: "ECOG 3", label: "ECOG 3 (Limited self-care, >50% bed/chair)" },
    { value: "ECOG 4", label: "ECOG 4 (Completely disabled)" },
  ];
  const KPS_OPTIONS = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10].map((v) => ({
    value: `KPS ${v}`,
    label: `KPS ${v}`,
  }));

  useEffect(() => {
    if (/^kps\b/i.test((form.performance_status || "").trim())) {
      setPerfScale("KPS");
    } else if (/^ecog\b/i.test((form.performance_status || "").trim())) {
      setPerfScale("ECOG");
    }
  }, [form.performance_status]);

  useEffect(() => {
    setStageManualOverride(false);
  }, [form.primary_site, form.clinical_t_stage, form.clinical_n_stage, form.clinical_m_stage]);

  useEffect(() => {
    const smart = buildSmartScenarioTitle(form);
    if (!smart || titleManualOverride) return;
    const current = (form.scenario_title || "").trim();
    const isAutoOrGeneric =
      !current ||
      current === "Multidisciplinary oncology case" ||
      current === lastAutoTitleRef.current ||
      current.endsWith("oncology consultation");
    if (isAutoOrGeneric && current !== smart) {
      lastAutoTitleRef.current = smart;
      onChangeField("scenario_title", smart);
    }
  }, [
    form.age_years,
    form.sex_at_birth,
    form.primary_site,
    form.histology,
    form.clinical_t_stage,
    form.clinical_n_stage,
    form.clinical_m_stage,
    form.stage_group,
    form.scenario_title,
    titleManualOverride,
  ]);

  useEffect(() => {
    const site = (form.primary_site || "").trim();
    const tVal = normalizeTnmComponent(form.clinical_t_stage || "", "T");
    const nVal = normalizeTnmComponent(form.clinical_n_stage || "", "N");
    const mVal = normalizeTnmComponent(form.clinical_m_stage || "", "M");
    if (!site || !tVal || !nVal || !mVal || stageManualOverride) {
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/cases/screen-intake`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            case: {
              scenario_title: (form.scenario_title || "").trim() || `${site} ${tVal} ${nVal} ${mVal}`,
              case_summary:
                (form.case_summary || "").trim().length >= 10
                  ? form.case_summary
                  : `${site} ${form.histology || "carcinoma"} staged ${tVal} ${nVal} ${mVal}.`,
              primary_site: site,
              histology: (form.histology || "").trim() || null,
              clinical_t_stage: tVal,
              clinical_n_stage: nVal,
              clinical_m_stage: mVal,
            },
            declined_domains: [],
            use_llm_questions: false,
          }),
        });
        if (!res.ok) return;
        const data = (await res.json()) as {
          staging_audit?: {
            status?: string;
            anatomic_stage?: { stage_group?: string | null };
          };
        };
        const sg = data?.staging_audit?.anatomic_stage?.stage_group;
        if (sg && !sg.toLowerCase().includes("pending") && data?.staging_audit?.status === "mapped") {
          onChangeField("stage_group", sg);
          setStgAutoComputed(true);
        }
      } catch {
        // ignore abort or offline errors
      }
    }, 350);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [
    form.primary_site,
    form.histology,
    form.clinical_t_stage,
    form.clinical_n_stage,
    form.clinical_m_stage,
    form.scenario_title,
    form.case_summary,
    stageManualOverride,
  ]);

  const parsedComorbTokens = useMemo(
    () =>
      (form.relevant_comorbidities || "")
        .split(/[\n,;]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    [form.relevant_comorbidities],
  );
  const isNoneComorbSelected =
    parsedComorbTokens.length > 0 &&
    parsedComorbTokens.every((t) => /^(?:none|nil|no|n\/a|na|no known comorbidities)$/i.test(t));

  const toggleComorbChip = (chip: string) => {
    if (chip === "Nil / None") {
      setOtherComorbOpen(false);
      setOtherComorbText("");
      onChangeField("relevant_comorbidities", isNoneComorbSelected ? "" : "None");
      return;
    }
    const existing = parsedComorbTokens.filter(
      (t) => !/^(?:none|nil|no|n\/a|na|no known comorbidities)$/i.test(t),
    );
    const hasChip = existing.some((t) => t.toLowerCase() === chip.toLowerCase());
    const next = hasChip
      ? existing.filter((t) => t.toLowerCase() !== chip.toLowerCase())
      : [...existing, chip];
    onChangeField("relevant_comorbidities", next.join(", "));
  };

  const handleProceedNormalized = () => {
    const tNorm = normalizeTnmComponent(form.clinical_t_stage || "", "T");
    const nNorm = normalizeTnmComponent(form.clinical_n_stage || "", "N");
    const mNorm = normalizeTnmComponent(form.clinical_m_stage || "", "M");
    if (tNorm && tNorm !== form.clinical_t_stage) onChangeField("clinical_t_stage", tNorm);
    if (nNorm && nNorm !== form.clinical_n_stage) onChangeField("clinical_n_stage", nNorm);
    if (mNorm && mNorm !== form.clinical_m_stage) onChangeField("clinical_m_stage", mNorm);
    onProceedToAudit();
  };

  useEffect(() => {
    if (!(form.case_summary || "").trim()) {
      setPhiAlerts([]);
      setPhiConfirmed(false);
      setSafetyFlags([]);
    }
  }, [form.case_summary]);

  const handleLoadPreset = (presetForm: Record<string, string>) => {
    setPhiAlerts([]);
    setPhiConfirmed(false);
    setSafetyFlags([]);
    setRawNote("");
    setTitleManualOverride(false);
    lastAutoTitleRef.current = "";
    onLoadPreset(presetForm);
  };

  const handleResetForm = () => {
    setPhiAlerts([]);
    setPhiConfirmed(false);
    setSafetyFlags([]);
    setRawNote("");
    setTitleManualOverride(false);
    lastAutoTitleRef.current = "";
    onResetForm();
  };

  const demoValid = Boolean((form.patient_name || form.age_years || form.sex_at_birth).trim());
  const stageValid = Boolean((form.primary_site || form.histology || form.scenario_title).trim());
  const workupValid = Boolean((form.pathology_summary || form.imaging_summary).trim());
  const historyValid = Boolean((form.case_summary || "").trim());

  const speechMessage = useMemo(() => {
    if (isListening) return "Listening... speak the patient history, staging, or board question now.";
    if (focusedSection === "demographics") {
      return "Capture patient name/ID, age, biological sex, and ECOG/KPS performance scale.";
    }
    if (focusedSection === "staging") {
      return "Specify primary site, histology, and any clinical TNM stage — STG-00 will audit it against imaging.";
    }
    if (focusedSection === "workup") {
      return "Include exact pathology biomarkers (p16, ER/PR/HER2, Ki-67) and cross-sectional imaging findings.";
    }
    if (focusedSection === "history") {
      return "Summarize comorbidities, prior treatment, and your key MDT board question!";
    }
    if (demoValid && stageValid && historyValid) {
      return "Looking sharp! Click 'Audit Case Details >' to run STG-00 & team readiness checks.";
    }
    return "Hello! Tell me about the patient's case, or use Voice-to-Text and AI Auto-Fill below!";
  }, [isListening, focusedSection, demoValid, stageValid, historyValid]);

  const toggleVoiceToText = () => {
    if (isListening) {
      recognitionRef.current?.stop();
      setIsListening(false);
      return;
    }
    setVoiceNotice(null);
    if (typeof window !== "undefined" && !window.isSecureContext) {
      setVoiceNotice(
        "Browser Voice-to-Text requires HTTPS or localhost (and Chrome/Edge). Tip: use your device keyboard's mic icon in the AI Auto-Fill box.",
      );
      setAutoFillOpen(true);
      return;
    }
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRec;
      webkitSpeechRecognition?: new () => SpeechRec;
    };
    const SpeechCtor = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechCtor) {
      setVoiceNotice(
        "Browser Voice-to-Text is not supported in this browser. Tip: use your device keyboard's mic icon in the AI Auto-Fill box.",
      );
      setAutoFillOpen(true);
      return;
    }

    try {
      const rec = new SpeechCtor();
      rec.lang = voiceLanguage || "en-US";
      rec.continuous = false;
      rec.interimResults = false;
      rec.onresult = (ev) => {
        const spoken = ev.results?.[0]?.[0]?.transcript?.trim();
        if (spoken) {
          const cur = (form[activeInputKey] || "").trim();
          onChangeField(activeInputKey, cur ? `${cur} ${spoken}` : spoken);
        }
      };
      rec.onerror = ((ev?: { error?: string }) => {
        setIsListening(false);
        const code = ev?.error || "unknown";
        if (code === "no-speech") {
          setVoiceNotice("No speech detected. Please try again or use your device keyboard mic.");
        } else if (code === "audio-capture") {
          setVoiceNotice("No microphone detected. Check device mic permissions or use keyboard dictation.");
        } else {
          setVoiceNotice(
            `Browser Voice-to-Text unavailable (${code}). Tip: use your device keyboard's mic icon in the AI Auto-Fill box.`,
          );
          setAutoFillOpen(true);
        }
      }) as () => void;
      rec.onend = () => setIsListening(false);
      recognitionRef.current = rec;
      setIsListening(true);
      rec.start();
    } catch {
      setIsListening(false);
      setVoiceNotice(
        "Could not start browser Voice-to-Text. Tip: use your device keyboard's mic icon in the AI Auto-Fill box.",
      );
      setAutoFillOpen(true);
    }
  };

  const applyAiAutoFill = async () => {
    const text = rawNote.trim();
    if (!text) {
      setAutoFillOpen(false);
      return;
    }
    onChangeField("case_summary", text);
    setIsParsing(true);
    try {
      const parsed = await parseIntakeTextApi({ raw_text: text, use_llm: useLlmHybrid });
      const ef = (parsed.extracted_fields || {}) as Record<string, unknown>;
      const setIfEmpty = (key: string, val: unknown, joiner = "\n") => {
        if (val === null || val === undefined) return;
        if ((form[key] || "").trim()) return;
        if (Array.isArray(val)) {
          if (val.length > 0) onChangeField(key, val.map(String).join(joiner));
        } else if (String(val).trim()) {
          onChangeField(key, String(val));
        }
      };
      setIfEmpty("patient_name", ef.patient_name);
      setIfEmpty("age_years", ef.age_years);
      setIfEmpty("sex_at_birth", ef.sex_at_birth);
      setIfEmpty("primary_site", ef.primary_site);
      setIfEmpty("histology", ef.histology);
      setIfEmpty("clinical_t_stage", ef.clinical_t_stage);
      setIfEmpty("clinical_n_stage", ef.clinical_n_stage);
      setIfEmpty("clinical_m_stage", ef.clinical_m_stage);
      setIfEmpty("stage_group", ef.stage_group);
      setIfEmpty("performance_status", ef.performance_status);
      setIfEmpty("pathology_summary", ef.pathology_summary);
      setIfEmpty("imaging_summary", ef.imaging_summary ?? ef.imaging_findings);
      setIfEmpty("relevant_comorbidities", ef.comorbidities ?? ef.relevant_comorbidities, ", ");
      setIfEmpty("social_context", ef.social_context ?? ef.personal_history, ", ");
      setIfEmpty("relevant_investigations", ef.relevant_investigations);
      setIfEmpty("current_medications", ef.current_medications);
      setIfEmpty("known_allergies", ef.known_allergies);
      setIfEmpty("prior_treatment", ef.prior_treatment);
      setIfEmpty("patient_goals", ef.patient_goals);
      setPhiAlerts(parsed.phi_alerts || []);
      setPhiConfirmed(false);
      setSafetyFlags(parsed.safety_flags || []);
      setAutoFillOpen(false);
      setRawNote("");
      return;
    } catch {
      // Graceful fallback to local regex extraction if backend parse is unavailable
    } finally {
      setIsParsing(false);
    }

    const ageMatch = text.match(/\b(\d{2})\s*(?:year[- ]?old|yo|y\/o|M|F)\b/i);
    if (ageMatch && !form.age_years) onChangeField("age_years", ageMatch[1]);
    if (/\bfemale\b|\bwoman\b|\b\d{2}F\b/i.test(text) && !form.sex_at_birth) {
      onChangeField("sex_at_birth", "Female");
    } else if (/\bmale\b|\bman\b|\b\d{2}M\b/i.test(text) && !form.sex_at_birth) {
      onChangeField("sex_at_birth", "Male");
    }
    const tnmMatch = text.match(/\b(?:yc|yp|c|p)?(t[0-4][a-c]?|is|x)\s*(?:yc|yp|c|p)?(n[0-3][a-c]?|x)\s*(?:yc|yp|c|p)?(m[01xX])\b/i);
    if (tnmMatch) {
      onChangeField("clinical_t_stage", normalizeTnmComponent(tnmMatch[1], "T") || `c${tnmMatch[1].toUpperCase()}`);
      onChangeField("clinical_n_stage", normalizeTnmComponent(tnmMatch[2], "N") || `c${tnmMatch[2].toUpperCase()}`);
      onChangeField("clinical_m_stage", normalizeTnmComponent(tnmMatch[3], "M") || `c${tnmMatch[3].toUpperCase()}`);
    }
    const siteMatch = text.match(
      /\b(oropharynx|tonsil|larynx|glottis|oral cavity|tongue|breast|rectum|rectal|cervix|cervical|lung|nsclc|prostate|glioblastoma)\b/i,
    );
    if (siteMatch) {
      onChangeField("primary_site", siteMatch[1]);
      if (!form.scenario_title || form.scenario_title === "Head-and-neck oncology case") {
        onChangeField("scenario_title", `${siteMatch[1]} oncology consultation`);
      }
    }
    const imgSentence = text
      .split(/[.!?]\s+/)
      .find((s) => /\b(mri|ct|cect|pet|node|nodal|invasion|imaging|scan)\b/i.test(s));
    if (imgSentence && !form.imaging_summary) {
      onChangeField("imaging_summary", imgSentence.trim());
    }
    const pathSentence = text
      .split(/[.!?]\s+/)
      .find((s) => /\b(carcinoma|adenocarcinoma|scc|biopsy|ki-67|her2|p16|er\+|grade)\b/i.test(s));
    if (pathSentence && !form.pathology_summary) {
      onChangeField("pathology_summary", pathSentence.trim());
    }

    setAutoFillOpen(false);
    setRawNote("");
  };

  const inputClass =
    "w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 transition-colors focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-sky-400 dark:focus:ring-sky-400/20";

  return (
    <section
      aria-label="Case Intake and Submission"
      className="flex flex-1 flex-col overflow-hidden"
    >
      {/* Sub-header Breadcrumb + Quick Preset Selector */}
      <div className="flex shrink-0 items-center justify-between px-6 py-3">
        <button
          type="button"
          onClick={onBackToHall}
          className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Hall
        </button>

        <div className="flex items-center gap-2">
          <label htmlFor="preset-select" className="text-xs font-medium text-slate-500 dark:text-slate-400">
            Load Sample Case:
          </label>
          <select
            id="preset-select"
            defaultValue=""
            onChange={(e) => {
              const found = PRESET_CASES.find((p) => p.id === e.target.value);
              if (found) handleLoadPreset(found.form as unknown as Record<string, string>);
            }}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <option value="" disabled>
              Select synthetic preset...
            </option>
            {PRESET_CASES.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.badge})
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Two-Column Main Workspace */}
      <div className="grid min-h-0 flex-1 grid-cols-12 gap-6 px-6 pb-5">
        {/* Left Column (~58%): Scrollable Intake Form Card */}
        <motion.div
          initial={{ opacity: 0, x: -16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.25 }}
          className="col-span-12 flex min-h-0 flex-col rounded-2xl border border-slate-200 bg-white shadow-xl dark:border-sky-400/20 dark:bg-slate-900/78 dark:backdrop-blur-md lg:col-span-7"
        >
          <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
            <div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-slate-50">
                Enter Case Details
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Synthetic clinical fields bound directly to the Virtual MDT staging & audit schema
              </p>
            </div>
          </div>

          <div className="mdt-scroll flex-1 space-y-4 overflow-y-auto px-6 py-4">
            {(() => {
              const activePhi = phiAlerts.length > 0 ? phiAlerts : (intakeSession?.screening?.phi_alerts ?? []);
              const activeFlags = safetyFlags.length > 0 ? safetyFlags : (intakeSession?.screening?.safety_flags ?? []);
              return (
                <>
                  {activePhi.length > 0 && (
                    <div
                      role="alert"
                      aria-label="PHI Warning Banner"
                      className="rounded-xl border border-rose-400 bg-rose-50 p-3.5 text-xs text-rose-900 dark:border-rose-500/50 dark:bg-rose-950/50 dark:text-rose-100"
                    >
                      <div className="flex items-center gap-2 font-bold">
                        <ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" />
                        <span>Potential PHI / PII Detected ({activePhi.length})</span>
                      </div>
                      <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
                        {activePhi.map((a, idx) => (
                          <li key={`${a.category}-${idx}`}>
                            <strong>{a.category}</strong> ({a.match_preview}): {a.reason}
                          </li>
                        ))}
                      </ul>
                      <label className="mt-2.5 flex items-center gap-2 font-semibold">
                        <input
                          type="checkbox"
                          checked={phiConfirmed}
                          onChange={(e) => setPhiConfirmed(e.target.checked)}
                          className="rounded border-rose-400"
                        />
                        <span>Confirm case is de-identified / synthetic before proceeding</span>
                      </label>
                    </div>
                  )}
                  {activeFlags.length > 0 && (
                    <div aria-label="RadOnc Safety Flags" className="flex flex-wrap gap-2">
                      {activeFlags.map((f) => (
                        <div
                          key={f.code}
                          title={f.detail}
                          className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold ${
                            f.severity === "critical"
                              ? "border-rose-500/60 bg-rose-500/15 text-rose-800 dark:text-rose-200"
                              : "border-amber-500/60 bg-amber-500/15 text-amber-800 dark:text-amber-200"
                          }`}
                        >
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          <span>{f.title}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              );
            })()}
            {/* Section 1: Patient Summary & Demographics */}
            <div
              onFocus={() => setFocusedSection("demographics")}
              className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 dark:border-slate-800 dark:bg-slate-950/35"
            >
              <div className="mb-3 flex items-center gap-2">
                {demoValid ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : (
                  <Circle className="h-4 w-4 text-slate-400" />
                )}
                <h2 className="text-sm font-semibold">Patient Summary & Demographics</h2>
              </div>
              <div className="grid grid-cols-12 gap-3">
                <input
                  type="text"
                  value={form.patient_name || ""}
                  onFocus={() => setActiveInputKey("patient_name")}
                  onChange={(e) => onChangeField("patient_name", e.target.value)}
                  placeholder="Patient Name / ID (e.g., Synthetic Case 04)"
                  className={`${inputClass} col-span-4`}
                />
                <input
                  type="text"
                  value={form.age_years || ""}
                  onFocus={() => setActiveInputKey("age_years")}
                  onChange={(e) => onChangeField("age_years", e.target.value)}
                  placeholder="Age (e.g., 61)"
                  className={`${inputClass} col-span-2`}
                />
                <select
                  value={form.sex_at_birth || ""}
                  onChange={(e) => onChangeField("sex_at_birth", e.target.value)}
                  className={`${inputClass} col-span-2`}
                >
                  <option value="">Sex</option>
                  <option value="Female">Female</option>
                  <option value="Male">Male</option>
                </select>
                <div className="col-span-4 flex items-center gap-1.5">
                  <div
                    role="group"
                    aria-label="Performance status scale"
                    className="inline-flex shrink-0 rounded-lg border border-slate-300 bg-white p-0.5 dark:border-slate-700 dark:bg-slate-900"
                  >
                    {(["ECOG", "KPS"] as const).map((scale) => (
                      <button
                        key={scale}
                        type="button"
                        onClick={() => {
                          setPerfScale(scale);
                          if (scale === "ECOG" && !/^ecog\b/i.test(form.performance_status || "")) {
                            onChangeField("performance_status", "");
                          } else if (scale === "KPS" && !/^kps\b/i.test(form.performance_status || "")) {
                            onChangeField("performance_status", "");
                          }
                        }}
                        className={`rounded-md px-1.5 py-1 text-[10px] font-bold transition-colors ${
                          perfScale === scale
                            ? "bg-blue-600 text-white"
                            : "text-slate-600 hover:text-slate-900 dark:text-slate-300"
                        }`}
                      >
                        {scale}
                      </button>
                    ))}
                  </div>
                  <select
                    aria-label="Performance status score"
                    value={form.performance_status || ""}
                    onFocus={() => setActiveInputKey("performance_status")}
                    onChange={(e) => onChangeField("performance_status", e.target.value)}
                    className={`${inputClass} min-w-0 flex-1`}
                  >
                    <option value="">{perfScale} Score</option>
                    {(perfScale === "ECOG" ? ECOG_OPTIONS : KPS_OPTIONS).map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>

            {/* Section 2: Diagnosis & Staging */}
            <div
              onFocus={() => setFocusedSection("staging")}
              className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 dark:border-slate-800 dark:bg-slate-950/35"
            >
              <div className="mb-3 flex items-center gap-2">
                {stageValid ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : (
                  <Circle className="h-4 w-4 text-slate-400" />
                )}
                <h2 className="text-sm font-semibold">Diagnosis & Staging</h2>
              </div>
              <div className="grid grid-cols-12 gap-3">
                <input
                  type="text"
                  value={form.scenario_title || ""}
                  onFocus={() => setActiveInputKey("scenario_title")}
                  onChange={(e) => {
                    const val = e.target.value;
                    setTitleManualOverride(Boolean(val.trim()));
                    onChangeField("scenario_title", val);
                  }}
                  placeholder="Case Title (auto-generated or custom)"
                  className={`${inputClass} col-span-12`}
                />
                <input
                  type="text"
                  value={form.primary_site || ""}
                  onFocus={() => setActiveInputKey("primary_site")}
                  onChange={(e) => onChangeField("primary_site", e.target.value)}
                  placeholder="Primary Tumor Site (e.g., Right tonsil - oropharynx)"
                  className={`${inputClass} col-span-6`}
                />
                <div className="col-span-6 space-y-1.5">
                  <select
                    aria-label="Histology"
                    value={
                      histologyOtherMode ||
                      (Boolean((form.histology || "").trim()) &&
                        !CURATED_HISTOLOGIES.some((h) => h.toLowerCase() === (form.histology || "").trim().toLowerCase()))
                        ? "__other__"
                        : CURATED_HISTOLOGIES.find((h) => h.toLowerCase() === (form.histology || "").trim().toLowerCase()) || ""
                    }
                    onFocus={() => setActiveInputKey("histology")}
                    onChange={(e) => {
                      const val = e.target.value;
                      if (val === "__other__") {
                        setHistologyOtherMode(true);
                        if (CURATED_HISTOLOGIES.some((h) => h.toLowerCase() === (form.histology || "").trim().toLowerCase())) {
                          onChangeField("histology", "");
                        }
                      } else {
                        setHistologyOtherMode(false);
                        onChangeField("histology", val);
                      }
                    }}
                    className={inputClass}
                  >
                    <option value="">Select Histology...</option>
                    {CURATED_HISTOLOGIES.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                    <option value="__other__">Other (specify)</option>
                  </select>
                  {(histologyOtherMode ||
                    (Boolean((form.histology || "").trim()) &&
                      !CURATED_HISTOLOGIES.some((h) => h.toLowerCase() === (form.histology || "").trim().toLowerCase()))) && (
                    <input
                      type="text"
                      value={form.histology || ""}
                      onFocus={() => setActiveInputKey("histology")}
                      onChange={(e) => onChangeField("histology", e.target.value)}
                      placeholder="Specify custom histology (e.g., Adenoid cystic carcinoma)"
                      className={inputClass}
                    />
                  )}
                </div>
                <input
                  type="text"
                  value={form.clinical_t_stage || ""}
                  onChange={(e) => onChangeField("clinical_t_stage", e.target.value)}
                  onBlur={(e) => {
                    const norm = normalizeTnmComponent(e.target.value, "T");
                    if (norm !== e.target.value) onChangeField("clinical_t_stage", norm);
                  }}
                  placeholder="cT (e.g., T2 or 2)"
                  className={`${inputClass} col-span-3`}
                />
                <input
                  type="text"
                  value={form.clinical_n_stage || ""}
                  onChange={(e) => onChangeField("clinical_n_stage", e.target.value)}
                  onBlur={(e) => {
                    const norm = normalizeTnmComponent(e.target.value, "N");
                    if (norm !== e.target.value) onChangeField("clinical_n_stage", norm);
                  }}
                  placeholder="cN (e.g., N2c or 2c)"
                  className={`${inputClass} col-span-3`}
                />
                <input
                  type="text"
                  value={form.clinical_m_stage || ""}
                  onChange={(e) => onChangeField("clinical_m_stage", e.target.value)}
                  onBlur={(e) => {
                    const norm = normalizeTnmComponent(e.target.value, "M");
                    if (norm !== e.target.value) onChangeField("clinical_m_stage", norm);
                  }}
                  placeholder="cM (e.g., M0 or 0)"
                  className={`${inputClass} col-span-3`}
                />
                <div className="relative col-span-3">
                  <input
                    type="text"
                    value={form.stage_group || ""}
                    onChange={(e) => {
                      setStageManualOverride(true);
                      setStgAutoComputed(false);
                      onChangeField("stage_group", e.target.value);
                    }}
                    placeholder="Stage Group (auto)"
                    className={`${inputClass} pr-14`}
                  />
                  {stgAutoComputed && form.stage_group && (
                    <span
                      title="Auto-computed by STG-00"
                      className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded bg-sky-500/15 px-1.5 py-0.5 text-[9px] font-bold text-sky-700 dark:text-sky-300"
                    >
                      STG-00
                    </span>
                  )}
                </div>
              </div>
            </div>

            {/* Section 3: Pathology & Imaging */}
            <div
              onFocus={() => setFocusedSection("workup")}
              className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 dark:border-slate-800 dark:bg-slate-950/35"
            >
              <div className="mb-3 flex items-center gap-2">
                {workupValid ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : (
                  <Circle className="h-4 w-4 text-slate-400" />
                )}
                <h2 className="text-sm font-semibold">Pathology & Staging Imaging</h2>
              </div>
              <div className="space-y-3">
                <input
                  type="text"
                  value={form.pathology_summary || ""}
                  onFocus={() => setActiveInputKey("pathology_summary")}
                  onChange={(e) => onChangeField("pathology_summary", e.target.value)}
                  placeholder="Pathology summary (e.g., Moderately differentiated SCC, DOI 7 mm, PNI absent)"
                  className={inputClass}
                />
                <div className="space-y-2 rounded-lg border border-slate-200 bg-white/70 p-2.5 dark:border-slate-800 dark:bg-slate-900/50">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                      Structured Staging Imaging
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setImagingRows((prev) => [
                          ...prev,
                          {
                            id: `img-${Date.now()}-${prev.length}`,
                            modality: "CECT",
                            region: "Head & Neck",
                            findings: "",
                          },
                        ])
                      }
                      className="rounded-full border border-blue-400/50 bg-blue-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-blue-700 hover:bg-blue-500/20 dark:text-sky-300"
                    >
                      + Add Imaging
                    </button>
                  </div>
                  {imagingRows.map((row) => {
                    const syncRowsToSummary = (
                      nextRows: Array<{ id: string; modality: string; region: string; findings: string }>,
                    ) => {
                      const serialized = nextRows
                        .filter((r) => r.findings.trim().length > 0)
                        .map((r) => `${r.modality} ${r.region}: ${r.findings.trim()}`)
                        .join("; ");
                      onChangeField("imaging_summary", serialized);
                    };
                    return (
                      <div key={row.id} className="grid grid-cols-12 items-center gap-1.5">
                        <select
                          aria-label="Imaging modality"
                          value={row.modality}
                          onChange={(e) => {
                            const next = imagingRows.map((r) =>
                              r.id === row.id ? { ...r, modality: e.target.value } : r,
                            );
                            setImagingRows(next);
                            syncRowsToSummary(next);
                          }}
                          className={`${inputClass} col-span-3`}
                        >
                          {IMAGING_MODALITIES.map((m) => (
                            <option key={m} value={m}>
                              {m}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="Imaging region"
                          value={row.region}
                          onChange={(e) => {
                            const next = imagingRows.map((r) =>
                              r.id === row.id ? { ...r, region: e.target.value } : r,
                            );
                            setImagingRows(next);
                            syncRowsToSummary(next);
                          }}
                          className={`${inputClass} col-span-3`}
                        >
                          {IMAGING_REGIONS.map((reg) => (
                            <option key={reg} value={reg}>
                              {reg}
                            </option>
                          ))}
                        </select>
                        <input
                          type="text"
                          value={row.findings}
                          onChange={(e) => {
                            const next = imagingRows.map((r) =>
                              r.id === row.id ? { ...r, findings: e.target.value } : r,
                            );
                            setImagingRows(next);
                            syncRowsToSummary(next);
                          }}
                          placeholder="Findings (e.g., 3x2 cm tip of tongue, negative)"
                          className={`${inputClass} col-span-5`}
                        />
                        <button
                          type="button"
                          aria-label="Remove imaging row"
                          onClick={() => {
                            const next = imagingRows.filter((r) => r.id !== row.id);
                            setImagingRows(next);
                            syncRowsToSummary(next);
                          }}
                          className="col-span-1 flex items-center justify-center rounded-lg p-1.5 text-slate-400 hover:bg-rose-500/10 hover:text-rose-600"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    );
                  })}
                  <input
                    type="text"
                    value={form.imaging_summary || ""}
                    onFocus={() => setActiveInputKey("imaging_summary")}
                    onChange={(e) => onChangeField("imaging_summary", e.target.value)}
                    placeholder="Imaging findings summary (auto-filled from rows above or free text)"
                    className={inputClass}
                  />
                </div>
              </div>
            </div>

            {/* Section 4: Clinical History & Board Question */}
            <div
              onFocus={() => setFocusedSection("history")}
              className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 dark:border-slate-800 dark:bg-slate-950/35"
            >
              <div className="mb-3 flex items-center gap-2">
                {historyValid ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : (
                  <Circle className="h-4 w-4 text-slate-400" />
                )}
                <h2 className="text-sm font-semibold">Clinical History & Case Question</h2>
              </div>
              <textarea
                rows={3}
                value={form.case_summary || ""}
                onFocus={() => setActiveInputKey("case_summary")}
                onChange={(e) => onChangeField("case_summary", e.target.value)}
                placeholder="Summarize the patient history, comorbidities, prior treatments, and specific questions for the MDT board..."
                className={`${inputClass} resize-none`}
              />
              <div className="mt-3 space-y-2.5">
                <div>
                  <div className="mb-1.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                    Comorbidities
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => toggleComorbChip("Nil / None")}
                      className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                        isNoneComorbSelected
                          ? "border-emerald-500 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                          : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                      }`}
                    >
                      Nil / None
                    </button>
                    {CURATED_COMORBIDITIES.map((chip) => {
                      const active =
                        !isNoneComorbSelected &&
                        parsedComorbTokens.some((t) => t.toLowerCase() === chip.toLowerCase());
                      return (
                        <button
                          key={chip}
                          type="button"
                          onClick={() => toggleComorbChip(chip)}
                          className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                            active
                              ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:bg-sky-500/20 dark:text-sky-200"
                              : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                          }`}
                        >
                          {chip}
                        </button>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => setOtherComorbOpen((v) => !v)}
                      className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                        otherComorbOpen || otherComorbText.trim()
                          ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:text-sky-200"
                          : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                      }`}
                    >
                      Other
                    </button>
                  </div>
                  {otherComorbOpen && (
                    <div className="mt-2 flex gap-2">
                      <input
                        type="text"
                        value={otherComorbText}
                        onChange={(e) => setOtherComorbText(e.target.value)}
                        placeholder="Add custom comorbidity (e.g., Baseline sensorineural hearing loss)"
                        className={`${inputClass} flex-1`}
                      />
                      <button
                        type="button"
                        onClick={() => {
                          const custom = otherComorbText.trim();
                          if (!custom) return;
                          const base = parsedComorbTokens.filter(
                            (t) => !/^(?:none|nil|no|n\/a|na|no known comorbidities)$/i.test(t),
                          );
                          if (!base.some((t) => t.toLowerCase() === custom.toLowerCase())) {
                            onChangeField("relevant_comorbidities", [...base, custom].join(", "));
                          }
                          setOtherComorbText("");
                          setOtherComorbOpen(false);
                        }}
                        className="rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500"
                      >
                        Add
                      </button>
                    </div>
                  )}
                </div>
                <div className="space-y-3">
                  <input
                    type="text"
                    value={form.prior_treatment || ""}
                    onChange={(e) => onChangeField("prior_treatment", e.target.value)}
                    placeholder="Prior treatment (or None)"
                    className={inputClass}
                  />

                  {/* Patient Priorities & Goals Chip Grid */}
                  <div>
                    <div className="mb-1.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                      Patient Priorities &amp; Goals
                    </div>
                    {(() => {
                      const goalTokens = (form.patient_goals || "")
                        .split(/[\n,;]+/)
                        .map((s) => s.trim())
                        .filter(Boolean);
                      const isNoneGoals =
                        goalTokens.length > 0 &&
                        goalTokens.every((t) => /^(?:none|nil|no|n\/a|na)$/i.test(t));
                      const toggleGoal = (chip: string) => {
                        if (chip === "Nil / None") {
                          setOtherGoalOpen(false);
                          setOtherGoalText("");
                          onChangeField("patient_goals", isNoneGoals ? "" : "None");
                          return;
                        }
                        const existing = goalTokens.filter((t) => !/^(?:none|nil|no|n\/a|na)$/i.test(t));
                        const has = existing.some((t) => t.toLowerCase() === chip.toLowerCase());
                        const next = has
                          ? existing.filter((t) => t.toLowerCase() !== chip.toLowerCase())
                          : [...existing, chip];
                        onChangeField("patient_goals", next.join(", "));
                      };
                      return (
                        <>
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              onClick={() => toggleGoal("Nil / None")}
                              className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                                isNoneGoals
                                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                                  : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                              }`}
                            >
                              Nil / None
                            </button>
                            {CURATED_GOALS.map((chip) => {
                              const active =
                                !isNoneGoals &&
                                goalTokens.some((t) => t.toLowerCase() === chip.toLowerCase());
                              return (
                                <button
                                  key={chip}
                                  type="button"
                                  onClick={() => toggleGoal(chip)}
                                  className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                                    active
                                      ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:bg-sky-500/20 dark:text-sky-200"
                                      : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                                  }`}
                                >
                                  {chip}
                                </button>
                              );
                            })}
                            <button
                              type="button"
                              onClick={() => setOtherGoalOpen((v) => !v)}
                              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                                otherGoalOpen || otherGoalText.trim()
                                  ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:text-sky-200"
                                  : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                              }`}
                            >
                              Other
                            </button>
                          </div>
                          {otherGoalOpen && (
                            <div className="mt-2 flex gap-2">
                              <input
                                type="text"
                                value={otherGoalText}
                                onChange={(e) => setOtherGoalText(e.target.value)}
                                placeholder="Add custom patient priority/goal"
                                className={`${inputClass} flex-1`}
                              />
                              <button
                                type="button"
                                onClick={() => {
                                  const custom = otherGoalText.trim();
                                  if (!custom) return;
                                  const base = goalTokens.filter((t) => !/^(?:none|nil|no|n\/a|na)$/i.test(t));
                                  if (!base.some((t) => t.toLowerCase() === custom.toLowerCase())) {
                                    onChangeField("patient_goals", [...base, custom].join(", "));
                                  }
                                  setOtherGoalText("");
                                  setOtherGoalOpen(false);
                                }}
                                className="rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500"
                              >
                                Add
                              </button>
                            </div>
                          )}
                        </>
                      );
                    })()}
                  </div>

                  {/* Personal & Habit History Chip Grid */}
                  <div>
                    <div className="mb-1.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                      Personal &amp; Habit History
                    </div>
                    {(() => {
                      const habitTokens = (form.social_context || "")
                        .split(/[\n,;]+/)
                        .map((s) => s.trim())
                        .filter(Boolean);
                      const isNoneHabits =
                        habitTokens.length > 0 &&
                        habitTokens.every((t) => /^(?:none|nil|no|n\/a|na|no habits|nil \/ no habits)$/i.test(t));
                      const toggleHabit = (chip: string) => {
                        if (chip === "Nil / No Habits") {
                          setOtherHabitOpen(false);
                          setOtherHabitText("");
                          setHabitDetails("");
                          onChangeField("social_context", isNoneHabits ? "" : "None");
                          return;
                        }
                        const existing = habitTokens.filter(
                          (t) => !/^(?:none|nil|no|n\/a|na|no habits|nil \/ no habits)$/i.test(t),
                        );
                        const has = existing.some((t) => t.toLowerCase() === chip.toLowerCase());
                        const next = has
                          ? existing.filter((t) => t.toLowerCase() !== chip.toLowerCase())
                          : [...existing, chip];
                        onChangeField("social_context", next.join(", "));
                      };
                      return (
                        <>
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              onClick={() => toggleHabit("Nil / No Habits")}
                              className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                                isNoneHabits
                                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                                  : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                              }`}
                            >
                              Nil / No Habits
                            </button>
                            {CURATED_HABITS.map((chip) => {
                              const active =
                                !isNoneHabits &&
                                habitTokens.some((t) => t.toLowerCase() === chip.toLowerCase());
                              return (
                                <button
                                  key={chip}
                                  type="button"
                                  onClick={() => toggleHabit(chip)}
                                  className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                                    active
                                      ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:bg-sky-500/20 dark:text-sky-200"
                                      : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                                  }`}
                                >
                                  {chip}
                                </button>
                              );
                            })}
                            <button
                              type="button"
                              onClick={() => setOtherHabitOpen((v) => !v)}
                              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                                otherHabitOpen || otherHabitText.trim()
                                  ? "border-blue-500 bg-blue-500/15 text-blue-700 dark:border-sky-400 dark:text-sky-200"
                                  : "border-slate-300 bg-white text-slate-700 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                              }`}
                            >
                              Other
                            </button>
                          </div>
                          {otherHabitOpen && (
                            <div className="mt-2 flex gap-2">
                              <input
                                type="text"
                                value={otherHabitText}
                                onChange={(e) => setOtherHabitText(e.target.value)}
                                placeholder="Add custom habit/exposure history"
                                className={`${inputClass} flex-1`}
                              />
                              <button
                                type="button"
                                onClick={() => {
                                  const custom = otherHabitText.trim();
                                  if (!custom) return;
                                  const base = habitTokens.filter(
                                    (t) => !/^(?:none|nil|no|n\/a|na|no habits|nil \/ no habits)$/i.test(t),
                                  );
                                  if (!base.some((t) => t.toLowerCase() === custom.toLowerCase())) {
                                    onChangeField("social_context", [...base, custom].join(", "));
                                  }
                                  setOtherHabitText("");
                                  setOtherHabitOpen(false);
                                }}
                                className="rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500"
                              >
                                Add
                              </button>
                            </div>
                          )}
                          <input
                            type="text"
                            value={habitDetails}
                            onChange={(e) => setHabitDetails(e.target.value)}
                            onBlur={() => {
                              const det = habitDetails.trim();
                              if (!det) return;
                              const base = habitTokens.filter(
                                (t) => !/^(?:none|nil|no|n\/a|na|no habits|nil \/ no habits)$/i.test(t),
                              );
                              if (!base.some((t) => t.toLowerCase() === det.toLowerCase())) {
                                onChangeField("social_context", [...base, det].join(", "));
                              }
                              setHabitDetails("");
                            }}
                            placeholder="Optional habit details (e.g., 20 pack-years, quit 2024)"
                            className={`${inputClass} mt-2`}
                          />
                        </>
                      );
                    })()}
                  </div>
                </div>
              </div>
            </div>

            {/* Future-Ready Upload Slot */}
            <div className="rounded-xl border border-slate-200 bg-slate-50/40 p-4 opacity-75 dark:border-slate-800 dark:bg-slate-950/20">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-600 dark:text-slate-300">
                  Images & Documents Upload
                </span>
                <span className="rounded-full border border-sky-400/30 bg-sky-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-blue-600 dark:text-sky-300">
                  Coming Soon
                </span>
              </div>
              <div
                aria-disabled="true"
                className="flex cursor-not-allowed items-center justify-center gap-3 rounded-xl border border-dashed border-slate-300 py-5 text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400"
              >
                <FileUp className="h-4 w-4" />
                <Paperclip className="h-4 w-4" />
                <span>DICOM imaging & pathology PDF ingestion disabled in current release</span>
              </div>
            </div>
          </div>

          {/* Sticky Bottom Action Bar */}
          <div className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/90 px-6 py-3.5 rounded-b-2xl dark:border-slate-800 dark:bg-slate-900/90">
            <button
              type="button"
              onClick={handleResetForm}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <RotateCcw className="h-4 w-4" />
              Reset Form
            </button>
            <button
              type="button"
              disabled={(phiAlerts.length > 0 || (intakeSession?.screening?.phi_alerts?.length ?? 0) > 0) && !phiConfirmed}
              onClick={handleProceedNormalized}
              className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-emerald-600 px-6 py-2.5 text-sm font-semibold text-white shadow-[0_0_20px_rgba(16,185,129,0.35)] transition-all hover:from-emerald-400 hover:to-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span>Audit Case Details</span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </motion.div>

        {/* Right Column (~42%): Interactive 2.5D AI Intake Host */}
        <motion.div
          initial={{ opacity: 0, x: 16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.25 }}
          className="col-span-12 flex min-h-0 flex-col items-center justify-end pb-2 lg:col-span-5"
        >
          {/* Dynamic Speech Bubble */}
          <div className="relative mb-4 w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-4 shadow-lg dark:border-sky-400/25 dark:bg-slate-900/85 dark:backdrop-blur-md">
            <AnimatePresence mode="wait">
              <motion.p
                key={speechMessage}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16 }}
                className="text-sm font-medium leading-relaxed text-slate-800 dark:text-slate-100"
              >
                {speechMessage}
              </motion.p>
            </AnimatePresence>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={toggleVoiceToText}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-all ${
                  isListening
                    ? "border-emerald-500 bg-emerald-500 text-white shadow-[0_0_16px_rgba(16,185,129,0.55)]"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:border-blue-400 hover:bg-blue-50 dark:border-sky-400/30 dark:bg-slate-800 dark:text-slate-100 dark:hover:border-sky-400"
                }`}
              >
                {isListening ? <MicOff className="h-3.5 w-3.5 animate-pulse" /> : <Mic className="h-3.5 w-3.5" />}
                {isListening ? "Listening..." : "Voice-to-Text"}
              </button>
              <button
                type="button"
                onClick={() => setAutoFillOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-slate-50 px-3.5 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:border-blue-400 hover:bg-blue-50 dark:border-sky-400/30 dark:bg-slate-800 dark:text-slate-100 dark:hover:border-sky-400"
              >
                <Sparkles className="h-3.5 w-3.5 text-blue-600 dark:text-sky-400" />
                AI Auto-Fill
              </button>
            </div>
            {voiceNotice && (
              <div
                role="status"
                className="mt-2.5 flex items-start justify-between gap-2 rounded-xl border border-amber-300/80 bg-amber-50/90 px-3 py-2 text-[11px] leading-snug text-amber-900 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200"
              >
                <span>{voiceNotice}</span>
                <button
                  type="button"
                  aria-label="Dismiss voice notice"
                  onClick={() => setVoiceNotice(null)}
                  className="shrink-0 rounded p-0.5 text-amber-700 hover:bg-amber-200/60 dark:text-amber-300 dark:hover:bg-amber-900/60"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>

          {onStartIntakeSession && onSendIntakeReply && onDeclineIntakeDomain && (
            <div className="mb-3 w-full max-w-sm">
              <ConversationalIntakePanel
                session={intakeSession}
                busy={intakeBusy}
                onStartSession={onStartIntakeSession}
                onSendReply={onSendIntakeReply}
                onDeclineDomain={onDeclineIntakeDomain}
                onFinishAndAudit={handleProceedNormalized}
              />
            </div>
          )}

          <IntakeHostIllustration mode="intake" listening={isListening} className="min-h-0 flex-1 w-full" />
        </motion.div>
      </div>

      {/* Compact AI Auto-Fill Modal */}
      <AnimatePresence>
        {autoFillOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
            <motion.div
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.96 }}
              className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-sky-400/25 dark:bg-slate-900"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-5 w-5 text-blue-600 dark:text-sky-400" />
                  <h2 className="text-base font-bold">AI Auto-Fill from Unstructured Notes</h2>
                </div>
                <button
                  type="button"
                  onClick={() => setAutoFillOpen(false)}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <p className="mt-1.5 text-xs text-slate-500 dark:text-slate-400">
                Paste a synthetic clinical vignette below to extract demographics, primary site, TNM tokens, pathology, and imaging notes into the intake form.
              </p>
              <textarea
                rows={5}
                autoFocus
                value={rawNote}
                onChange={(e) => setRawNote(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setAutoFillOpen(false);
                }}
                placeholder="e.g., 54-year-old male with cT2 N0 M0 squamous cell carcinoma of right lateral tongue. CECT neck shows 1.9 cm ipsilateral level II lymph node; chest CT negative..."
                className={`${inputClass} mt-3 resize-none`}
              />
              <label className="mt-3 flex items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={useLlmHybrid}
                  onChange={(e) => setUseLlmHybrid(e.target.checked)}
                  className="rounded border-slate-300"
                />
                <span>Use Local LLM Hybrid (qwen3.5:4b) for unreported fields</span>
              </label>
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setAutoFillOpen(false)}
                  className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-medium dark:border-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={isParsing}
                  onClick={() => void applyAiAutoFill()}
                  className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  {isParsing ? "Extracting..." : "Extract & Populate"}
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </section>
  );
};

export default Page2Intake;
