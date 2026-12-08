import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { LANDMARK_TRIALS } from "../clinicalEvidence.js";
import type { LandmarkTrial } from "../clinicalEvidence.js";
import { fetchEvidenceGrid, resolveEvidenceBatch, verifyCitationsApi } from "../services/evidenceApi.js";
import type { CitationVerifyResponse, EvidenceItemOut } from "../types.js";

function matchesCaseSite(trialSite: string, caseSite: string): boolean {
  const t = trialSite.toLowerCase();
  const c = caseSite.toLowerCase();
  if (!c) return true;
  const hnTerms = ["larynx", "glott", "supraglott", "subglott", "oropharynx", "tonsil", "tongue", "oral", "hypopharynx", "nasopharynx", "head", "neck"];
  if (hnTerms.some((k) => c.includes(k))) {
    return t.includes("head") || t.includes("neck") || hnTerms.some((k) => t.includes(k));
  }
  const tokens = c.split(/[^a-z0-9]+/).filter((w) => w.length >= 4);
  return tokens.some((w) => t.includes(w));
}

function mapPrimarySiteToGridKey(primarySite: string): string {
  const s = primarySite.toLowerCase();
  if (!s) return "";
  if (/(larynx|glott|supraglott|subglott|oropharynx|tonsil|tongue|oral|hypopharynx|nasopharynx|head|neck)/.test(s)) return "head_and_neck";
  if (/breast/.test(s)) return "breast";
  if (/(lung|nsclc|sclc|thorac)/.test(s)) return "lung";
  if (/prostate/.test(s)) return "prostate";
  if (/(cervix|cervical|endometri|uter|ovary|gyn|vulva)/.test(s)) return "gynecologic";
  if (/(rect|colon|colorectal|esophag|gastric|pancrea|anal|liver|hcc)/.test(s)) return "gi_colorectal";
  if (/(glioma|gbm|glioblastoma|brain|cns|meningioma)/.test(s)) return "cns";
  if (/bladder/.test(s)) return "bladder";
  return "";
}

function evidenceItemToLandmarkTrial(item: EvidenceItemOut): LandmarkTrial {
  const citationParts = [
    item.journal_or_org,
    item.publication_year ? String(item.publication_year) : "",
    item.pmid ? `PMID: ${item.pmid}` : "",
    item.doi ? `DOI: ${item.doi}` : "",
  ].filter(Boolean);
  return {
    id: item.evidence_id,
    name: item.short_name ? `${item.short_name} — ${item.title}` : item.title,
    primarySite: item.disease_site || "Oncology",
    citation: citationParts.join(" • ") || item.evidence_id,
    population: [
      ...(item.subsites || []),
      ...(item.stage_setting || []),
      ...(item.biomarkers || []),
    ].join(", ") || item.disease_site || "Site-specific oncology cohort",
    primaryEndpoint: item.primary_endpoint || "Clinical outcome / local control / survival",
    outcome: item.key_results || item.abstract_snippet || "Verified registry evidence entry.",
    radOncTakeaway:
      item.clinical_recommendation ||
      item.rt_regimen ||
      item.key_results ||
      item.abstract_snippet ||
      "Click external reference or inspect Evidence Grid for full details.",
    guidelineLevel: item.level_of_evidence || item.guideline_tier || item.source_type || "Verified Evidence",
    pmid: item.pmid || item.doi || item.nct_id || item.evidence_id,
    phase: item.level_of_evidence || item.source_type || "Evidence",
    year: item.publication_year ?? new Date().getFullYear(),
  };
}

export function EvidenceDrawerModal({
  inspectingTrial,
  onSelectTrial,
  onClose,
  reportText = "",
  precomputedGate = null,
  primarySite = "",
  verifiedIds = [],
  onExploreEvidenceGrid,
}: {
  inspectingTrial: LandmarkTrial | null;
  onSelectTrial: (trial: LandmarkTrial | null) => void;
  onClose: () => void;
  reportText?: string;
  precomputedGate?: CitationVerifyResponse | null;
  primarySite?: string;
  verifiedIds?: string[];
  onExploreEvidenceGrid?: () => void;
}) {
  const [gateResult, setGateResult] = useState<CitationVerifyResponse | null>(precomputedGate);
  const [loadingGate, setLoadingGate] = useState<boolean>(false);
  const [hydratedById, setHydratedById] = useState<Record<string, EvidenceItemOut>>({});
  const [siteGridItems, setSiteGridItems] = useState<EvidenceItemOut[]>([]);
  const [loadingEvidence, setLoadingEvidence] = useState<boolean>(false);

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

  const allCitedIds = useMemo(() => {
    const ids: string[] = [];
    const seen = new Set<string>();
    const addId = (raw?: string | null) => {
      const clean = (raw || "").trim();
      if (!clean) return;
      const key = clean.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        ids.push(clean);
      }
    };
    for (const id of verifiedIds) addId(id);
    for (const tok of gateResult?.verified_citations || []) {
      addId(tok.value);
    }
    return ids;
  }, [verifiedIds, gateResult]);

  useEffect(() => {
    let cancelled = false;
    const siteKey = mapPrimarySiteToGridKey(primarySite);
    if (allCitedIds.length === 0 && !siteKey) return;
    setLoadingEvidence(true);

    const resolvePromise =
      allCitedIds.length > 0
        ? resolveEvidenceBatch(allCitedIds).catch(() => null)
        : Promise.resolve(null);
    const gridPromise = siteKey
      ? fetchEvidenceGrid({ disease_site: siteKey, limit: 40 }).catch(() => null)
      : Promise.resolve(null);

    Promise.all([resolvePromise, gridPromise])
      .then(([resolvedRes, gridRes]) => {
        if (cancelled) return;
        const map: Record<string, EvidenceItemOut> = {};
        if (resolvedRes?.items) {
          for (const [k, item] of Object.entries(resolvedRes.items)) {
            map[k.toLowerCase()] = item;
            map[item.evidence_id.toLowerCase()] = item;
          }
        }
        if (gridRes?.items) {
          for (const it of gridRes.items) {
            map[it.evidence_id.toLowerCase()] = it;
            if (it.short_name) map[it.short_name.toLowerCase()] = it;
          }
          setSiteGridItems(gridRes.items);
        }
        setHydratedById(map);
      })
      .finally(() => {
        if (!cancelled) setLoadingEvidence(false);
      });

    return () => {
      cancelled = true;
    };
  }, [allCitedIds, primarySite]);

  const visibleTrials = useMemo(() => {
    const out: LandmarkTrial[] = [];
    const seenIds = new Set<string>();
    const localByKey = new Map<string, LandmarkTrial>();
    for (const lt of LANDMARK_TRIALS) {
      localByKey.set(lt.id.toLowerCase(), lt);
      localByKey.set(lt.name.toLowerCase(), lt);
    }

    // 1. All cited source_ids hydrated from backend Evidence Grid or local fallback
    for (const cid of allCitedIds) {
      const key = cid.toLowerCase();
      const backendItem = hydratedById[key];
      if (backendItem) {
        const converted = evidenceItemToLandmarkTrial(backendItem);
        if (!seenIds.has(converted.id.toLowerCase())) {
          seenIds.add(converted.id.toLowerCase());
          out.push(converted);
        }
        continue;
      }
      const localMatch = localByKey.get(key);
      if (localMatch && !seenIds.has(localMatch.id.toLowerCase())) {
        seenIds.add(localMatch.id.toLowerCase());
        out.push(localMatch);
        continue;
      }
      if (!seenIds.has(key)) {
        seenIds.add(key);
        out.push({
          id: cid,
          name: cid,
          primarySite: primarySite || "Cited Reference",
          citation: "Verified in Case Citation Audit Scorecard",
          population: primarySite || "Case-specific population",
          primaryEndpoint: "Guideline / Trial Evidence",
          outcome: "Cited by MDT specialists in Round 1–4 reasoning.",
          radOncTakeaway: "Click Explore in Evidence Grid to view full registry metadata.",
          guidelineLevel: "Verified Citation",
          pmid: cid,
          phase: "Verified",
          year: new Date().getFullYear(),
        });
      }
    }

    // 2. Append site-relevant trials from backend Evidence Grid & local site list (never All Sites)
    for (const item of siteGridItems) {
      if (!seenIds.has(item.evidence_id.toLowerCase())) {
        seenIds.add(item.evidence_id.toLowerCase());
        out.push(evidenceItemToLandmarkTrial(item));
      }
    }
    if (primarySite.trim()) {
      for (const lt of LANDMARK_TRIALS) {
        if (matchesCaseSite(lt.primarySite, primarySite) && !seenIds.has(lt.id.toLowerCase())) {
          seenIds.add(lt.id.toLowerCase());
          out.push(lt);
        }
      }
    }

    return out;
  }, [allCitedIds, hydratedById, primarySite, siteGridItems]);

  const handlePillClick = (tokenId: string) => {
    const target =
      visibleTrials.find(
        (t) =>
          t.id.toLowerCase() === tokenId.toLowerCase() ||
          t.name.toLowerCase().includes(tokenId.toLowerCase()),
      ) || null;
    if (target) {
      onSelectTrial(target);
      return;
    }
    const el = document.getElementById(`cited-card-${tokenId.toLowerCase()}`);
    el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const modalContent = (
    <div
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-slate-900 text-slate-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-5 py-3.5">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-100">
            <span>📚</span>
            <strong>
              Case Citations &amp; Site Evidence
              {primarySite ? ` — ${primarySite}` : ""}
            </strong>
          </div>
          <div className="flex items-center gap-2">
            {onExploreEvidenceGrid && (
              <button
                type="button"
                className="rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-blue-500"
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
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700"
              onClick={onClose}
            >
              ✕ Close
            </button>
          </div>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto p-5">
          {(loadingGate || gateResult) && (
            <div className="mb-4 rounded-xl border border-slate-700/70 bg-slate-950/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="text-xs text-slate-200">
                  Anti-Hallucination Citation Gate
                </strong>
                {loadingGate ? (
                  <span className="text-[11px] text-slate-400">Verifying citations...</span>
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
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {gateResult.verified_citations.map((tok, idx) => {
                    const targetId = tok.value;
                    return (
                      <button
                        type="button"
                        key={`${tok.token_type}-${tok.value}-${idx}`}
                        onClick={() => handlePillClick(targetId)}
                        className="rounded-md border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300 transition hover:bg-emerald-500/25"
                        title="Click to inspect cited source details"
                      >
                        ✓ {tok.token_type}: {tok.value}
                      </button>
                    );
                  })}
                </div>
              )}

              {gateResult && gateResult.unverified_citations.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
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
                <div className="mt-1.5 text-[11px] text-rose-300">
                  Flagged: {gateResult.hallucination_flags.join(", ")}
                </div>
              )}
            </div>
          )}

          {inspectingTrial ? (
            <div>
              <button
                type="button"
                className="mb-3 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700"
                onClick={() => onSelectTrial(null)}
              >
                ← Back to Cited Evidence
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
                  <p className="mt-1 leading-relaxed">{inspectingTrial.radOncTakeaway}</p>
                </div>
                <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2">
                  <span className="step-badge ready">{inspectingTrial.guidelineLevel}</span>
                  <div className="flex items-center gap-3 text-[11px] text-slate-400">
                    <span>Ref: {inspectingTrial.pmid}</span>
                    {(hydratedById[inspectingTrial.id.toLowerCase()]?.url ||
                      (/^\d{6,9}$/.test(inspectingTrial.pmid)
                        ? `https://pubmed.ncbi.nlm.nih.gov/${inspectingTrial.pmid}/`
                        : "")) && (
                      <a
                        href={
                          hydratedById[inspectingTrial.id.toLowerCase()]?.url ||
                          `https://pubmed.ncbi.nlm.nih.gov/${inspectingTrial.pmid}/`
                        }
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-semibold text-sky-400 hover:underline"
                      >
                        Open Reference ↗
                      </a>
                    )}
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div>
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs leading-relaxed text-slate-400">
                  Cited sources and site-relevant landmark evidence ({visibleTrials.length} items). Click any source card or green badge above to inspect full details:
                </p>
                {loadingEvidence && (
                  <span className="text-[11px] text-sky-400">Loading cited metadata...</span>
                )}
              </div>
              {visibleTrials.map((trial) => (
                <div
                  key={trial.id}
                  id={`cited-card-${trial.id.toLowerCase()}`}
                  className="trial-card-full cursor-pointer"
                  onClick={() => onSelectTrial(trial)}
                >
                  <div className="mb-1 flex items-start justify-between gap-2">
                    <div className="trial-card-title">{trial.name}</div>
                    <span className="count-chip shrink-0 text-[10px]">{trial.primarySite}</span>
                  </div>
                  <div className="trial-citation-text">{trial.citation}</div>
                  <p className="text-xs leading-snug text-slate-300">{trial.radOncTakeaway}</p>
                  <div className="mt-2 flex items-center justify-between">
                    <span className="step-badge ready text-[10px]">{trial.guidelineLevel}</span>
                    <span className="text-[11px] text-sky-400">Inspect trial details →</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
  return typeof document !== "undefined" ? createPortal(modalContent, document.body) : modalContent;
}
