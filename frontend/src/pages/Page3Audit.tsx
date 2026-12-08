import React, { useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { IntakeHostIllustration } from "../components/vmdt/DoctorAvatar.js";
import type { AuditFinding, PreMDTStagingAssessment } from "../virtualMdtTypes.js";

interface Page3AuditProps {
  findings: AuditFinding[];
  preMdtStaging?: PreMDTStagingAssessment | null;
  isScanning: boolean;
  isConvening?: boolean;
  conveneError?: string | null;
  onBackToIntake: () => void;
  onReAudit: () => void;
  onResolveFinding: (id: string, fieldKey: string, value: string, markNA?: boolean) => void;
  onAcceptDerivedStage?: () => void;
  onKeepProvidedOverride?: (reason: string) => void;
  onConveneBoard: () => void;
}

export const Page3Audit: React.FC<Page3AuditProps> = ({
  findings,
  preMdtStaging,
  isScanning,
  isConvening = false,
  conveneError = null,
  onBackToIntake,
  onReAudit,
  onResolveFinding,
  onAcceptDerivedStage,
  onKeepProvidedOverride,
  onConveneBoard,
}) => {
  const [expandedId, setExpandedId] = useState<string | null>(findings[0]?.id ?? null);
  const [draftInputs, setDraftInputs] = useState<Record<string, string>>({});
  const [showOverrideInput, setShowOverrideInput] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");

  const unresolvedFindings = useMemo(
    () => findings.filter((f) => !f.resolvedValue && !f.markedNA),
    [findings],
  );
  const unresolvedCount = unresolvedFindings.length;
  const criticalRemaining = unresolvedFindings.some((f) => f.severity === "critical");

  const speechBubbleText = isScanning
    ? "Let me audit your case first..."
    : unresolvedCount === 0
      ? "Everything looks complete! Ready to convene the board."
      : `I found ${unresolvedCount} item${unresolvedCount > 1 ? "s" : ""} that will sharpen the board's review.`;

  return (
    <section
      aria-label="Case Audit and Readiness Check"
      className="flex flex-1 flex-col overflow-hidden"
    >
      {/* Sub-header Breadcrumb */}
      <div className="flex shrink-0 items-center justify-between px-6 py-3">
        <button
          type="button"
          onClick={onBackToIntake}
          className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Case Details
        </button>
      </div>

      {/* Two-Column Main Workspace */}
      <div className="grid min-h-0 flex-1 grid-cols-12 gap-6 px-6 pb-5">
        {/* Left Column (~42%): Intake Host in Audit Mode */}
        <motion.div
          initial={{ opacity: 0, x: -16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.25 }}
          className="col-span-12 flex min-h-0 flex-col items-center justify-end lg:col-span-5"
        >
          <div className="relative mb-4 w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-4 shadow-lg dark:border-sky-400/25 dark:bg-slate-900/85 dark:backdrop-blur-md">
            <AnimatePresence mode="wait">
              <motion.p
                key={speechBubbleText}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16 }}
                className="text-sm font-medium leading-relaxed text-slate-800 dark:text-slate-100"
              >
                {speechBubbleText}
              </motion.p>
            </AnimatePresence>
          </div>
          <IntakeHostIllustration mode="audit" className="min-h-0 flex-1 w-full" />
        </motion.div>

        {/* Right Column (~58%): Interactive Audit Card */}
        <motion.div
          initial={{ opacity: 0, x: 16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.25 }}
          className="col-span-12 flex min-h-0 flex-col rounded-2xl border border-slate-200 bg-white shadow-xl dark:border-sky-400/20 dark:bg-slate-900/78 dark:backdrop-blur-md lg:col-span-7"
        >
          <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
            <div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-slate-50">
                Here are the things missing
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Pre-MDT completeness audit across active oncology disciplines & STG-00 staging checks
              </p>
            </div>
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ${
                unresolvedCount === 0
                  ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                  : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
              }`}
            >
              {unresolvedCount === 0 ? "All Resolved" : `${unresolvedCount} Pending`}
            </span>
          </div>

          <div className="mdt-scroll flex-1 space-y-3 overflow-y-auto px-6 py-4">
            {!isScanning && preMdtStaging && (
              <div className="space-y-2.5 rounded-xl border border-sky-500/30 bg-sky-500/5 p-3.5 dark:border-sky-400/25 dark:bg-sky-950/25">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-md bg-sky-600 px-2 py-0.5 text-[11px] font-bold text-white">
                      STG-00
                    </span>
                    <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                      {preMdtStaging.applicable_system}
                    </span>
                    <span className="rounded-md bg-sky-500/15 px-2 py-0.5 text-xs font-bold text-sky-800 dark:text-sky-200">
                      {preMdtStaging.anatomic_stage?.label || preMdtStaging.provisional_stage_label}
                    </span>
                  </div>
                  <span className="rounded-full border border-slate-300 bg-white px-2.5 py-0.5 text-[10px] font-semibold text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                    {preMdtStaging.extraction_method === "hybrid_llm_verified"
                      ? "Hybrid AI + Rules"
                      : "Deterministic"}
                  </span>
                </div>

                {/* 3-Layer Staging Summary */}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <div className="rounded-lg border border-slate-200 bg-white/80 p-2.5 dark:border-slate-800 dark:bg-slate-900/70">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                      Anatomic Stage
                    </div>
                    <div className="mt-0.5 text-xs font-bold text-slate-900 dark:text-slate-100">
                      {preMdtStaging.anatomic_stage?.label || preMdtStaging.provisional_stage_label}
                    </div>
                    {preMdtStaging.anatomic_stage?.rule_citation && (
                      <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                        {preMdtStaging.anatomic_stage.rule_citation}
                      </div>
                    )}
                  </div>

                  {preMdtStaging.prognostic_stage && (
                    <div className="rounded-lg border border-slate-200 bg-white/80 p-2.5 dark:border-slate-800 dark:bg-slate-900/70">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                        Prognostic / Molecular
                      </div>
                      <div className="mt-0.5 text-xs font-bold text-indigo-700 dark:text-indigo-300">
                        {preMdtStaging.prognostic_stage.label}
                      </div>
                      <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                        {preMdtStaging.prognostic_stage.rule_citation}
                      </div>
                    </div>
                  )}

                  {preMdtStaging.clinical_risk_group && (
                    <div className="rounded-lg border border-slate-200 bg-white/80 p-2.5 dark:border-slate-800 dark:bg-slate-900/70">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                        Clinical Risk Group
                      </div>
                      <div className="mt-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                        {preMdtStaging.clinical_risk_group.risk_group}
                      </div>
                      <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                        {preMdtStaging.clinical_risk_group.rule_citation}
                      </div>
                    </div>
                  )}
                </div>

                {/* Prefix & Mandatory Workup Audit Badges */}
                {(preMdtStaging.prefix_validation?.status ||
                  (preMdtStaging.mandatory_workup_audit &&
                    preMdtStaging.mandatory_workup_audit.length > 0)) && (
                  <div className="flex flex-wrap gap-1.5">
                    {preMdtStaging.prefix_validation?.status && (
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          preMdtStaging.prefix_validation.status === "valid"
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                        }`}
                      >
                        Prefix ({preMdtStaging.prefix_validation.expected_prefix || "c"}):{" "}
                        {preMdtStaging.prefix_validation.status}
                      </span>
                    )}
                    {(preMdtStaging.mandatory_workup_audit || []).map((w) => (
                      <span
                        key={w.item}
                        title={w.rationale}
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          w.status === "present"
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : w.status === "missing_mandatory"
                              ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                              : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                        }`}
                      >
                        {w.status === "present" ? "✓ " : "! "}
                        {w.item}
                      </span>
                    ))}
                  </div>
                )}

                {/* Side-by-Side Discrepancy Resolver */}
                {preMdtStaging.structured_discrepancies &&
                  preMdtStaging.structured_discrepancies.length > 0 &&
                  !preMdtStaging.user_resolution?.action && (
                    <div className="space-y-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3">
                      <div className="text-xs font-bold text-rose-700 dark:text-rose-300">
                        Provided vs. Gold-Standard Derived Staging Discrepancy
                      </div>
                      <div className="space-y-1.5">
                        {preMdtStaging.structured_discrepancies.map((d, i) => (
                          <div
                            key={`${d.field}-${i}`}
                            className="grid grid-cols-12 items-center gap-2 rounded-md bg-white/80 px-2.5 py-1.5 text-[11px] dark:bg-slate-900/80"
                          >
                            <span className="col-span-2 font-bold text-slate-800 dark:text-slate-200">
                              {d.field}
                            </span>
                            <span className="col-span-3 text-rose-700 dark:text-rose-300">
                              Provided: <strong>{d.provided_value}</strong>
                            </span>
                            <span className="col-span-3 text-emerald-700 dark:text-emerald-300">
                              Derived: <strong>{d.derived_value}</strong>
                            </span>
                            <span className="col-span-4 text-slate-600 dark:text-slate-400">
                              {d.explanation}
                            </span>
                          </div>
                        ))}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {onAcceptDerivedStage && (
                          <button
                            type="button"
                            onClick={onAcceptDerivedStage}
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                          >
                            Accept Derived Stage
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={onBackToIntake}
                          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                        >
                          Edit Case Facts
                        </button>
                        {onKeepProvidedOverride && (
                          <button
                            type="button"
                            onClick={() => setShowOverrideInput((v) => !v)}
                            className="rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-500/25 dark:text-amber-300"
                          >
                            Keep Provided (Override)
                          </button>
                        )}
                      </div>
                      {showOverrideInput && onKeepProvidedOverride && (
                        <div className="flex items-center gap-2 pt-1">
                          <input
                            type="text"
                            value={overrideReason}
                            onChange={(e) => setOverrideReason(e.target.value)}
                            placeholder="Enter clinical reason for keeping provided stage..."
                            className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              onKeepProvidedOverride(
                                overrideReason.trim() || "Clinician override retained provided staging",
                              );
                              setShowOverrideInput(false);
                            }}
                            className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500"
                          >
                            Confirm Override
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                {preMdtStaging.user_resolution?.action && (
                  <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-300">
                    Staging Resolution Recorded:{" "}
                    <strong>{preMdtStaging.user_resolution.action}</strong>
                    {preMdtStaging.user_resolution.override_reason
                      ? ` (${preMdtStaging.user_resolution.override_reason})`
                      : ""}
                  </div>
                )}
              </div>
            )}
            {isScanning ? (
              <div className="space-y-3">
                {[0, 1, 2].map((idx) => (
                  <div
                    key={idx}
                    className="h-20 animate-pulse rounded-xl border border-slate-200 bg-slate-100/80 dark:border-sky-400/15 dark:bg-slate-800/60"
                  />
                ))}
              </div>
            ) : findings.length === 0 || unresolvedCount === 0 ? (
              <motion.div
                initial={{ opacity: 0, scale: 0.98 }}
                animate={{ opacity: 1, scale: 1 }}
                className="flex flex-col items-center justify-center rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-8 text-center"
              >
                <ShieldCheck className="h-12 w-12 text-emerald-500" />
                <h2 className="mt-3 text-lg font-bold text-emerald-700 dark:text-emerald-300">
                  Case Ready for Tumor Board
                </h2>
                <p className="mt-1 max-w-md text-xs text-slate-600 dark:text-slate-300">
                  All critical and recommended clinical fields have been verified or marked N/A. Click Convene Tumor Board below to open the live simulation hall.
                </p>
              </motion.div>
            ) : (
              findings.map((finding, idx) => {
                const isResolved = Boolean(finding.resolvedValue || finding.markedNA);
                const isExpanded = expandedId === finding.id;
                const draftVal = draftInputs[finding.id] ?? finding.resolvedValue ?? "";

                return (
                  <motion.div
                    key={finding.id}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: idx * 0.05 }}
                    className={`overflow-hidden rounded-xl border transition-colors ${
                      isResolved
                        ? "border-emerald-500/40 bg-emerald-500/5"
                        : isExpanded
                          ? "border-blue-500/60 bg-slate-50/90 shadow-sm dark:border-sky-400/60 dark:bg-slate-800/60"
                          : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900/60 dark:hover:border-slate-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setExpandedId((prev) => (prev === finding.id ? null : finding.id))}
                      className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                              finding.severity === "critical"
                                ? "bg-rose-500/15 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300"
                                : "bg-blue-500/15 text-blue-700 dark:bg-sky-500/20 dark:text-sky-300"
                            }`}
                          >
                            {finding.severity === "critical" ? "Critical" : "Recommended"}
                          </span>
                          <span className="rounded-full border border-slate-300 bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {finding.specialty}
                          </span>
                          {isResolved && (
                            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-600 dark:text-emerald-400">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {finding.markedNA ? "Marked N/A" : "Provided"}
                            </span>
                          )}
                        </div>
                        <div className="text-sm font-medium text-slate-900 dark:text-slate-100">
                          {finding.title}
                        </div>
                        {!isExpanded && (
                          <p className="text-xs text-slate-500 dark:text-slate-400">
                            {finding.resolvedValue ? `Supplied: ${finding.resolvedValue}` : finding.description}
                          </p>
                        )}
                      </div>
                      {isResolved ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDraftInputs((prev) => ({
                              ...prev,
                              [finding.id]: finding.resolvedValue || "",
                            }));
                            setExpandedId(finding.id);
                          }}
                          className="shrink-0 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                        >
                          Edit
                        </button>
                      ) : (
                        <span className="text-slate-400">
                          {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                        </span>
                      )}
                    </button>

                    <AnimatePresence>
                      {isExpanded && (
                        <motion.div
                          initial={{ height: 0, opacity: 0 }}
                          animate={{ height: "auto", opacity: 1 }}
                          exit={{ height: 0, opacity: 0 }}
                          transition={{ duration: 0.18 }}
                          className="border-t border-slate-200 px-4 py-3 dark:border-slate-700/80"
                        >
                          <p className="mb-2.5 text-xs text-slate-600 dark:text-slate-300">
                            {finding.description}
                          </p>
                          <div className="flex items-center gap-2">
                            <input
                              type="text"
                              value={draftVal}
                              onChange={(e) =>
                                setDraftInputs((prev) => ({ ...prev, [finding.id]: e.target.value }))
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  onResolveFinding(finding.id, finding.fieldKey, draftVal.trim() || "Provided", false);
                                  setExpandedId(null);
                                }
                              }}
                              placeholder={finding.placeholder}
                              className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:focus:border-sky-400"
                            />
                            <button
                              type="button"
                              onClick={() => {
                                onResolveFinding(finding.id, finding.fieldKey, draftVal.trim() || "Provided", false);
                                setExpandedId(null);
                              }}
                              className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
                            >
                              Save
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                onResolveFinding(finding.id, finding.fieldKey, "", true);
                                setExpandedId(null);
                              }}
                              className="rounded-xl border border-slate-300 bg-slate-100 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                            >
                              Mark N/A
                            </button>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </motion.div>
                );
              })
            )}
          </div>

          {/* Sticky Bottom Action Bar */}
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50/90 px-6 py-3.5 rounded-b-2xl dark:border-slate-800 dark:bg-slate-900/90">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onBackToIntake}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                Edit Case
              </button>
              <button
                type="button"
                onClick={onReAudit}
                title="Optional: scan for deeper site-specific clinical nuances to sharpen the MDT discussion"
                aria-label="Optional: scan for deeper site-specific clinical nuances to sharpen the MDT discussion"
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${isScanning ? "animate-spin" : ""}`} />
                Strengthen Case
              </button>
            </div>
            {conveneError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs font-medium text-rose-700 dark:text-rose-300">
                {conveneError}
              </div>
            )}
            <button
              type="button"
              disabled={isConvening}
              onClick={onConveneBoard}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-emerald-600 px-6 py-2.5 text-sm font-semibold text-white shadow-[0_0_20px_rgba(16,185,129,0.4)] transition-all hover:from-emerald-400 hover:to-emerald-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <span>
                {isConvening
                  ? "Saving & Convening..."
                  : criticalRemaining
                    ? "Proceed Anyway"
                    : "Convene Tumor Board"}
              </span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </motion.div>
      </div>
    </section>
  );
};

export default Page3Audit;
