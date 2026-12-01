import React, { useState } from "react";
import { MessageSquare, Send, ShieldCheck, SkipForward } from "lucide-react";
import type { IntakeSessionState } from "../types.js";

interface ConversationalIntakePanelProps {
  session: IntakeSessionState | null;
  busy: boolean;
  onStartSession: () => void;
  onSendReply: (replyText: string) => void;
  onDeclineDomain: (domain: string) => void;
}

export const ConversationalIntakePanel: React.FC<ConversationalIntakePanelProps> = ({
  session,
  busy,
  onStartSession,
  onSendReply,
  onDeclineDomain,
}) => {
  const [replyText, setReplyText] = useState("");
  const nextQ = session?.screening?.next_question ?? null;
  const readiness = session?.screening?.intake_readiness_score;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = replyText.trim();
    if (!trimmed || busy) return;
    onSendReply(trimmed);
    setReplyText("");
  };

  return (
    <div
      aria-label="INT-00 Conversational Intake Panel"
      className="w-full rounded-2xl border border-slate-200 bg-white p-3.5 shadow-md dark:border-sky-400/25 dark:bg-slate-900/85"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <MessageSquare className="h-4 w-4 text-blue-600 dark:text-sky-400" />
          <span className="text-xs font-bold text-slate-800 dark:text-slate-100">
            INT-00 Guided Q&A
          </span>
        </div>
        {session ? (
          <div className="flex items-center gap-2 text-[11px] font-semibold">
            {typeof readiness === "number" && (
              <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-700 dark:text-emerald-300">
                Readiness {readiness.toFixed(0)}%
              </span>
            )}
            <span
              title={`SHA-256 chain: ${session.case_snapshot_sha256.slice(0, 12)}...`}
              className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
            >
              <ShieldCheck className="h-3 w-3 text-blue-500" />
              {session.event_count} events
            </span>
          </div>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={onStartSession}
            className="rounded-full bg-blue-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
          >
            {busy ? "Starting..." : "Start INT-00 Q&A Session"}
          </button>
        )}
      </div>

      {session && (
        <div className="mt-2.5 space-y-2">
          {nextQ ? (
            <>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950/60 dark:text-slate-200">
                <div className="mb-1 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <span>{nextQ.domain.replace(/_/g, " ")}</span>
                  {nextQ.priority && (
                    <span className={nextQ.priority === "high" ? "text-amber-600 dark:text-amber-400" : ""}>
                      {nextQ.priority} priority
                    </span>
                  )}
                </div>
                <p className="leading-relaxed">{nextQ.question}</p>
              </div>
              <form onSubmit={handleSubmit} className="flex gap-1.5">
                <input
                  type="text"
                  value={replyText}
                  onChange={(e) => setReplyText(e.target.value)}
                  disabled={busy}
                  placeholder="e.g., ECOG 1, T2DM on metformin, NKDA, no prior RT"
                  className="flex-1 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                />
                <button
                  type="submit"
                  disabled={busy || !replyText.trim()}
                  className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  <Send className="h-3 w-3" />
                  Reply
                </button>
              </form>
              {nextQ.domain !== "clinical_conflicts" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onDeclineDomain(nextQ.domain)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                >
                  <SkipForward className="h-3 w-3" />
                  Not Reported / Proceed with Gap
                </button>
              )}
            </>
          ) : (
            <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
              All prioritized intake questions addressed. Ready for STG-00 Audit.
            </p>
          )}
        </div>
      )}
    </div>
  );
};

export default ConversationalIntakePanel;
