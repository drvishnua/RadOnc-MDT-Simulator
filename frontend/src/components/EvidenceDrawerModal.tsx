import { useEffect, useState } from "react";
import { LANDMARK_TRIALS } from "../clinicalEvidence.js";
import type { LandmarkTrial } from "../clinicalEvidence.js";
import { verifyCitationsApi } from "../services/evidenceApi.js";
import type { CitationVerifyResponse } from "../types.js";

export function EvidenceDrawerModal({
  inspectingTrial,
  onSelectTrial,
  onClose,
  reportText = "",
  precomputedGate = null,
  onExploreEvidenceGrid,
}: {
  inspectingTrial: LandmarkTrial | null;
  onSelectTrial: (trial: LandmarkTrial | null) => void;
  onClose: () => void;
  reportText?: string;
  precomputedGate?: CitationVerifyResponse | null;
  onExploreEvidenceGrid?: () => void;
}) {
  const [gateResult, setGateResult] = useState<CitationVerifyResponse | null>(precomputedGate);
  const [loadingGate, setLoadingGate] = useState<boolean>(false);

  useEffect(() => {
    if (precomputedGate) {
      setGateResult(precomputedGate);
      return;
    }
    if (!reportText.trim()) {
      setGateResult(null);
      return;
    }
    let cancelled = false;
    setLoadingGate(true);
    verifyCitationsApi({ text: reportText })
      .then((res) => {
        if (!cancelled) setGateResult(res);
      })
      .catch(() => {
        if (!cancelled) setGateResult(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingGate(false);
      });
    return () => {
      cancelled = true;
    };
  }, [precomputedGate, reportText]);

  return (
    <div className="evidence-drawer-overlay" onClick={onClose}>
      <div className="evidence-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="evidence-drawer-header">
          <div className="evidence-drawer-title">
            <span>📚</span>
            <strong>Landmark Trials &amp; Evidence Library</strong>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            {onExploreEvidenceGrid && (
              <button
                type="button"
                className="button button-primary"
                style={{ padding: "4px 10px", fontSize: "11px" }}
                onClick={() => {
                  onClose();
                  onExploreEvidenceGrid();
                }}
              >
                Explore in Evidence Grid →
              </button>
            )}
            <button
              type="button"
              className="button"
              style={{ padding: "4px 10px" }}
              onClick={onClose}
            >
              ✕ Close
            </button>
          </div>
        </div>
        <div className="evidence-drawer-body">
          {(loadingGate || gateResult) && (
            <div
              className="rounded-xl border border-slate-700/70 bg-slate-900/70 p-3"
              style={{ marginBottom: "14px" }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <strong style={{ fontSize: "12px", color: "#e2e8f0" }}>
                  Anti-Hallucination Citation Gate
                </strong>
                {loadingGate ? (
                  <span style={{ fontSize: "11px", color: "#94a3b8" }}>Verifying citations...</span>
                ) : gateResult ? (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      gateResult.hallucination_flags.length === 0
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-amber-500/20 text-amber-300"
                    }`}
                  >
                    Verified {gateResult.verified_citations.length}/{gateResult.total_detected} (
                    {Math.round(gateResult.verification_rate * 100)}%)
                  </span>
                ) : null}
              </div>

              {gateResult && gateResult.verified_citations.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginTop: "8px" }}>
                  {gateResult.verified_citations.map((tok, idx) => (
                    <span
                      key={`${tok.token_type}-${tok.value}-${idx}`}
                      className="rounded-md border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300"
                    >
                      ✓ {tok.token_type}: {tok.value}
                    </span>
                  ))}
                </div>
              )}

              {gateResult && gateResult.unverified_citations.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "6px", marginTop: "8px" }}>
                  {gateResult.unverified_citations.map((tok, idx) => (
                    <span
                      key={`${tok.token_type}-${tok.value}-${idx}`}
                      className="rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300"
                    >
                      ⚠ Unverified {tok.token_type}: {tok.value}
                    </span>
                  ))}
                </div>
              )}

              {gateResult && gateResult.hallucination_flags.length > 0 && (
                <div style={{ marginTop: "6px", fontSize: "11px", color: "#fca5a5" }}>
                  Flagged: {gateResult.hallucination_flags.join(", ")}
                </div>
              )}
            </div>
          )}
          {inspectingTrial ? (
            <div>
              <button
                type="button"
                className="button"
                style={{ marginBottom: "14px", fontSize: "11px" }}
                onClick={() => onSelectTrial(null)}
              >
                ← Back to All Trials
              </button>
              <div className="trial-card-full">
                <div className="trial-card-title">{inspectingTrial.name}</div>
                <div className="trial-citation-text">{inspectingTrial.citation}</div>
                <div className="trial-field-group">
                  <div className="trial-field-label">Target Population</div>
                  <div className="trial-field-value">{inspectingTrial.population}</div>
                </div>
                <div className="trial-field-group">
                  <div className="trial-field-label">Primary Endpoint</div>
                  <div className="trial-field-value">{inspectingTrial.primaryEndpoint}</div>
                </div>
                <div className="trial-field-group">
                  <div className="trial-field-label">Clinical Outcomes</div>
                  <div className="trial-field-value">{inspectingTrial.outcome}</div>
                </div>
                <div className="trial-takeaway-box">
                  <strong>Radiation Oncology Key Takeaway:</strong>
                  <p style={{ marginTop: "4px", lineHeight: "1.5" }}>{inspectingTrial.radOncTakeaway}</p>
                </div>
                <div style={{ marginTop: "14px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="step-badge ready">{inspectingTrial.guidelineLevel}</span>
                  <span style={{ fontSize: "11px", color: "#94a3b8" }}>PMID: {inspectingTrial.pmid}</span>
                </div>
              </div>
            </div>
          ) : (
            <div>
              <p style={{ fontSize: "12px", color: "#94a3b8", marginBottom: "16px", lineHeight: "1.5" }}>
                Key landmark trials referenced across the 4 discussion rounds. Click any trial to inspect endpoints, hazard ratios, and radiation oncology takeaways:
              </p>
              {LANDMARK_TRIALS.map((trial) => (
                <div
                  key={trial.id}
                  className="trial-card-full"
                  style={{ cursor: "pointer" }}
                  onClick={() => onSelectTrial(trial)}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: "4px" }}>
                    <div className="trial-card-title">{trial.name}</div>
                    <span className="count-chip" style={{ fontSize: "10px" }}>{trial.primarySite}</span>
                  </div>
                  <div className="trial-citation-text">{trial.citation}</div>
                  <p style={{ fontSize: "12px", color: "#cbd5e1", lineHeight: "1.4" }}>{trial.radOncTakeaway}</p>
                  <div style={{ marginTop: "8px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="step-badge ready" style={{ fontSize: "10px" }}>{trial.guidelineLevel}</span>
                    <span style={{ fontSize: "11px", color: "#38bdf8" }}>Inspect trial details →</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
