import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Database,
  ExternalLink,
  Filter,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  fetchEvidenceApis,
  fetchEvidenceDetail,
  fetchEvidenceGrid,
  fetchEvidenceStats,
  syncEvidenceGrid,
} from "../services/evidenceApi.js";
import type {
  EvidenceApiProviderConfig,
  EvidenceItemOut,
  EvidenceStatsResponse,
  EvidenceSyncResponse,
} from "../types.js";

const DISEASE_SITES: Array<{ id: string; label: string }> = [
  { id: "", label: "All Sites" },
  { id: "head_and_neck", label: "Head & Neck" },
  { id: "breast", label: "Breast" },
  { id: "lung", label: "Lung" },
  { id: "prostate", label: "Prostate" },
  { id: "gynecologic", label: "Gynecologic" },
  { id: "gi_colorectal", label: "GI / Colorectal" },
  { id: "cns", label: "CNS" },
  { id: "bladder", label: "Bladder" },
  { id: "sarcoma", label: "Sarcoma" },
  { id: "lymphoma", label: "Lymphoma" },
  { id: "skin", label: "Skin" },
  { id: "pediatric", label: "Pediatric" },
  { id: "pan_cancer", label: "Pan-Cancer" },
];

const SOURCE_TYPES: Array<{ id: string; label: string }> = [
  { id: "", label: "All Sources" },
  { id: "landmark_trial", label: "Landmark Trial" },
  { id: "guideline", label: "Society Guideline" },
  { id: "pubmed", label: "PubMed" },
  { id: "clinical_trial", label: "ClinicalTrials.gov" },
  { id: "europe_pmc", label: "Europe PMC" },
  { id: "crossref", label: "Crossref" },
  { id: "openfda", label: "openFDA" },
  { id: "dailymed", label: "DailyMed" },
  { id: "civic", label: "CIViC" },
];

function formatSiteLabel(site: string): string {
  const found = DISEASE_SITES.find((s) => s.id === site);
  return found ? found.label : site.replace(/_/g, " ");
}

function formatSourceLabel(src: string): string {
  const found = SOURCE_TYPES.find((s) => s.id === src);
  return found ? found.label : src.replace(/_/g, " ");
}

const PAGE_SIZE = 60;

export function PageEvidenceGrid({
  onBackToHall,
  onConfigureApis,
}: {
  onBackToHall?: () => void;
  onConfigureApis?: () => void;
}) {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const [stats, setStats] = useState<EvidenceStatsResponse | null>(null);
  const [items, setItems] = useState<EvidenceItemOut[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [page, setPage] = useState<number>(1);
  const [facets, setFacets] = useState<Record<string, Record<string, number>>>({});
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [queryInput, setQueryInput] = useState<string>("");
  const [debouncedQuery, setDebouncedQuery] = useState<string>("");
  const [diseaseSite, setDiseaseSite] = useState<string>("");
  const [sourceType, setSourceType] = useState<string>("");
  const [yearMin, setYearMin] = useState<string>("");
  const [curatedOnly, setCuratedOnly] = useState<boolean>(false);

  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncBanner, setSyncBanner] = useState<EvidenceSyncResponse | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [enabledApis, setEnabledApis] = useState<EvidenceApiProviderConfig[] | null>(null);

  const [selectedItem, setSelectedItem] = useState<EvidenceItemOut | null>(null);
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(queryInput.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  useEffect(() => {
    setPage(1);
  }, [debouncedQuery, diseaseSite, sourceType, yearMin, curatedOnly]);

  const loadStats = useCallback(async () => {
    try {
      const s = await fetchEvidenceStats();
      setStats(s);
    } catch {
      // Non-fatal stats error
    }
  }, []);

  const loadGrid = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const parsedYear = yearMin.trim() ? Number.parseInt(yearMin.trim(), 10) : undefined;
      const res = await fetchEvidenceGrid({
        query: debouncedQuery || undefined,
        disease_site: diseaseSite || undefined,
        source_type: sourceType || undefined,
        year_min: Number.isFinite(parsedYear) ? parsedYear : undefined,
        curated_only: curatedOnly,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      });
      setItems(res.items);
      setTotal(res.total);
      setFacets(res.facets || {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load evidence grid");
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, diseaseSite, sourceType, yearMin, curatedOnly, page]);

  useEffect(() => {
    void loadStats();
    void (async () => {
      try {
        const res = await fetchEvidenceApis();
        setEnabledApis((res.providers || []).filter((p) => p.enabled));
      } catch {
        // Non-fatal API config fetch error
      }
    })();
  }, [loadStats]);

  useEffect(() => {
    void loadGrid();
  }, [loadGrid]);

  const handleSync = async () => {
    setSyncing(true);
    setSyncError(null);
    try {
      const res = await syncEvidenceGrid({
        disease_site: diseaseSite || null,
        query: debouncedQuery || null,
        max_per_provider: 10,
      });
      setSyncBanner(res);
      await Promise.all([loadStats(), loadGrid()]);
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : "Live sync failed");
    } finally {
      setSyncing(false);
    }
  };

  const handleSelectItem = async (item: EvidenceItemOut) => {
    setSelectedItem(item);
    setLoadingDetail(true);
    try {
      const fresh = await fetchEvidenceDetail(item.evidence_id);
      setSelectedItem(fresh);
    } catch {
      // Keep list item if detail fetch fails
    } finally {
      setLoadingDetail(false);
    }
  };

  const siteCounts = stats?.by_disease_site ?? facets.disease_site ?? {};
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const startIdx = total === 0 || items.length === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const endIdx = total === 0 || items.length === 0 ? 0 : Math.min(total, (page - 1) * PAGE_SIZE + items.length);

  const goToPage = (nextPage: number) => {
    const clamped = Math.max(1, Math.min(totalPages, nextPage));
    if (clamped === page) return;
    setPage(clamped);
    scrollContainerRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <div ref={scrollContainerRef} className="flex-1 min-h-0 overflow-y-auto">
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Database className="h-6 w-6 text-blue-600 dark:text-sky-400" />
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
              Clinical Evidence Grid
            </h1>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
              {enabledApis === null
                ? "Verified Registry + Live Sync"
                : enabledApis.length === 0
                  ? "Offline Curated Registry"
                  : `Verified Registry + ${enabledApis.length}-API Live Sync`}
            </span>
          </div>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {enabledApis === null
              ? "Curated landmark trials, ASTRO/ESTRO/NCCN/QUANTEC/HyTEC/PENTEC guidelines, and live biomedical API indexing."
              : enabledApis.length === 0
                ? "Curated landmark trials and ASTRO/ESTRO/NCCN/QUANTEC/HyTEC/PENTEC guidelines (no live external APIs enabled)."
                : `Curated landmark trials, ASTRO/ESTRO/NCCN/QUANTEC/HyTEC/PENTEC guidelines, and live ${enabledApis.map((p) => p.display_name).join(", ")} indexing.`}
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          {onBackToHall && (
            <button
              type="button"
              onClick={onBackToHall}
              className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              Back to Hall
            </button>
          )}
          {onConfigureApis && (
            <button
              type="button"
              onClick={onConfigureApis}
              className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              Configure APIs
            </button>
          )}
          <button
            type="button"
            onClick={handleSync}
            disabled={syncing}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-60 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
          >
            {syncing ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            {syncing
              ? enabledApis && enabledApis.length > 0
                ? `Syncing ${enabledApis.length} API${enabledApis.length === 1 ? "" : "s"}...`
                : "Syncing APIs..."
              : "Sync Latest Trials"}
          </button>
        </div>
      </div>

      {/* Top Stats Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Total Indexed
          </div>
          <div className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-50">
            {stats?.total_items ?? total}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Landmark Trials
          </div>
          <div className="mt-1 text-2xl font-bold text-blue-600 dark:text-sky-400">
            {stats?.by_source_type?.landmark_trial ?? 0}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Society Guidelines
          </div>
          <div className="mt-1 text-2xl font-bold text-indigo-600 dark:text-indigo-400">
            {stats?.by_source_type?.guideline ?? 0}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Live-Synced
          </div>
          <div className="mt-1 text-2xl font-bold text-emerald-600 dark:text-emerald-400">
            {stats?.live_synced_count ?? 0}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Disease Sites
          </div>
          <div className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-50">
            {Object.keys(stats?.by_disease_site ?? {}).length}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white/90 p-3.5 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Last Sync
          </div>
          <div className="mt-1 truncate text-xs font-medium text-slate-700 dark:text-slate-300">
            {stats?.last_sync_at ? new Date(stats.last_sync_at).toLocaleString() : "Seeded Offline"}
          </div>
        </div>
      </div>

      {/* Sync Banner */}
      {syncBanner && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-500/30 bg-emerald-50/90 px-4 py-3 text-sm text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          <div className="flex flex-wrap items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <span className="font-semibold">Sync {syncBanner.status}:</span>
            <span>
              {syncBanner.items_fetched} fetched, {syncBanner.items_upserted} upserted.
            </span>
            <span className="text-xs opacity-80">
              ({syncBanner.provider_results.map((p) => `${p.provider}: ${p.status}`).join(" · ")})
            </span>
          </div>
          <button
            type="button"
            onClick={() => setSyncBanner(null)}
            className="text-xs font-medium underline hover:no-underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {syncError && (
        <div className="rounded-2xl border border-amber-500/30 bg-amber-50/90 px-4 py-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          Live sync warning: {syncError} (local curated grid remains fully available).
        </div>
      )}

      {/* Search & Multi-Facet Filter Bar */}
      <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white/90 p-4 shadow-sm dark:border-slate-700/60 dark:bg-slate-900/75">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder="Search trials, guidelines, PMID, NCT ID, DOI, biomarker, RT regimen..."
              className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder-slate-400 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            />
          </div>

          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-slate-400" />
            <select
              aria-label="Filter by source type"
              value={sourceType}
              onChange={(e) => setSourceType(e.target.value)}
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            >
              {SOURCE_TYPES.map((st) => (
                <option key={st.id} value={st.id}>
                  {st.label}
                </option>
              ))}
            </select>
          </div>

          <input
            type="number"
            min={1990}
            max={2030}
            value={yearMin}
            onChange={(e) => setYearMin(e.target.value)}
            placeholder="Year >="
            aria-label="Minimum publication year"
            className="w-24 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-blue-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
          />

          <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
            <input
              type="checkbox"
              checked={curatedOnly}
              onChange={(e) => setCuratedOnly(e.target.checked)}
              className="rounded border-slate-400 text-blue-600 focus:ring-blue-500"
            />
            Curated Only
          </label>
        </div>

        {/* Disease Site Pills */}
        <div className="flex flex-wrap gap-1.5">
          {DISEASE_SITES.map((site) => {
            const active = diseaseSite === site.id;
            const count = site.id ? siteCounts[site.id] : stats?.total_items;
            return (
              <button
                key={site.id || "all"}
                type="button"
                onClick={() => setDiseaseSite(site.id)}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  active
                    ? "bg-blue-600 text-white shadow-sm dark:bg-sky-500 dark:text-slate-950"
                    : "border border-slate-200 bg-slate-100/80 text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-300 dark:hover:bg-slate-700"
                }`}
              >
                {site.label}
                {typeof count === "number" ? ` (${count})` : ""}
              </button>
            );
          })}
        </div>
      </div>

      {/* Results Count */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
        <span>
          Showing <strong>{startIdx === 0 ? 0 : `${startIdx}–${endIdx}`}</strong> of{" "}
          <strong>{total}</strong> matching evidence records
        </span>
        {totalPages > 1 && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => goToPage(page - 1)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              Previous
            </button>
            <span>
              Page <strong>{page}</strong> of <strong>{totalPages}</strong>
            </span>
            <button
              type="button"
              disabled={page >= totalPages || loading}
              onClick={() => goToPage(page + 1)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              Next
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/30 bg-rose-50 p-4 text-sm text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Evidence Grid Cards */}
      {loading ? (
        <div className="flex items-center justify-center py-16 text-slate-500 dark:text-slate-400">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading Clinical Evidence Grid...
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white/60 p-12 text-center text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-900/50 dark:text-slate-400">
          No evidence items match the current filters. Try clearing filters or clicking{" "}
          <strong>Sync Latest Trials</strong>.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((item) => {
            const pubmedUrl = item.pmid
              ? `https://pubmed.ncbi.nlm.nih.gov/${item.pmid}/`
              : null;
            const nctUrl = item.nct_id
              ? `https://clinicaltrials.gov/study/${item.nct_id}`
              : null;
            const doiUrl = item.doi ? `https://doi.org/${item.doi}` : null;
            return (
              <article
                key={item.evidence_id}
                onClick={() => void handleSelectItem(item)}
                className="group flex cursor-pointer flex-col justify-between rounded-2xl border border-slate-200 bg-white/90 p-4 shadow-sm transition hover:border-blue-400/60 hover:shadow-md dark:border-slate-700/60 dark:bg-slate-900/80 dark:hover:border-sky-400/50"
              >
                <div>
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5">
                    <span className="rounded-md bg-blue-500/10 px-2 py-0.5 text-[11px] font-semibold text-blue-700 dark:bg-sky-500/15 dark:text-sky-300">
                      {formatSiteLabel(item.disease_site)}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                          item.is_curated_seed
                            ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                            : "bg-amber-500/10 text-amber-700 dark:text-amber-300"
                        }`}
                      >
                        {item.is_curated_seed ? "Curated" : "Live Synced"} ·{" "}
                        {formatSourceLabel(item.source_type)}
                      </span>
                    </div>
                  </div>

                  <h3 className="text-sm font-bold leading-snug text-slate-900 group-hover:text-blue-600 dark:text-slate-50 dark:group-hover:text-sky-400">
                    {item.short_name ? `${item.short_name} — ` : ""}
                    {item.title}
                  </h3>

                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                    {item.journal_or_org && <span>{item.journal_or_org}</span>}
                    {item.publication_year && <span>({item.publication_year})</span>}
                    {(item.level_of_evidence || item.guideline_tier) && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {item.level_of_evidence || item.guideline_tier}
                      </span>
                    )}
                  </div>

                  {item.rt_regimen && (
                    <div className="mt-2 rounded-lg bg-slate-100/80 px-2.5 py-1.5 text-xs text-slate-700 dark:bg-slate-800/80 dark:text-slate-300">
                      <strong>RT:</strong> {item.rt_regimen}
                    </div>
                  )}

                  {item.biomarkers.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {item.biomarkers.slice(0, 4).map((bm) => (
                        <span
                          key={bm}
                          className="rounded-full border border-purple-500/25 bg-purple-500/10 px-2 py-0.5 text-[10px] font-medium text-purple-700 dark:text-purple-300"
                        >
                          {bm}
                        </span>
                      ))}
                    </div>
                  )}

                  {(item.clinical_recommendation || item.abstract_snippet) && (
                    <p className="mt-2 line-clamp-3 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                      {item.clinical_recommendation || item.abstract_snippet}
                    </p>
                  )}
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 pt-2.5 text-[11px] dark:border-slate-700/60">
                  <div className="flex flex-wrap items-center gap-2">
                    {pubmedUrl && (
                      <a
                        href={pubmedUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 font-medium text-blue-600 hover:underline dark:text-sky-400"
                      >
                        PMID:{item.pmid}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                    {nctUrl && (
                      <a
                        href={nctUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 font-medium text-emerald-600 hover:underline dark:text-emerald-400"
                      >
                        {item.nct_id}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                    {!pubmedUrl && doiUrl && (
                      <a
                        href={doiUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 font-medium text-blue-600 hover:underline dark:text-sky-400"
                      >
                        DOI
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                    {!pubmedUrl && !nctUrl && !doiUrl && item.url && (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 font-medium text-blue-600 hover:underline dark:text-sky-400"
                      >
                        Source
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                  <span className="inline-flex items-center gap-1 font-semibold text-slate-600 group-hover:text-blue-600 dark:text-slate-400 dark:group-hover:text-sky-400">
                    <BookOpen className="h-3 w-3" />
                    Inspect
                  </span>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {!loading && totalPages > 1 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-white/80 px-4 py-3 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-300">
          <span>
            Showing <strong>{startIdx}–{endIdx}</strong> of <strong>{total}</strong> matching evidence records
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => goToPage(page - 1)}
              className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-45 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              ← Previous
            </button>
            <span className="px-2">
              Page <strong>{page}</strong> of <strong>{totalPages}</strong>
            </span>
            <button
              type="button"
              disabled={page >= totalPages || loading}
              onClick={() => goToPage(page + 1)}
              className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-45 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              Next →
            </button>
          </div>
        </div>
      )}

      {/* Slide-Over Detail Drawer */}
      {selectedItem && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-950/60 backdrop-blur-xs"
          onClick={() => setSelectedItem(null)}
        >
          <aside
            className="flex h-full w-full max-w-xl flex-col overflow-y-auto border-l border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-700">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md bg-blue-500/10 px-2 py-0.5 text-xs font-semibold text-blue-700 dark:bg-sky-500/15 dark:text-sky-300">
                    {formatSiteLabel(selectedItem.disease_site)}
                  </span>
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {selectedItem.evidence_id}
                  </span>
                </div>
                <h2 className="mt-2 text-lg font-bold text-slate-900 dark:text-slate-50">
                  {selectedItem.title}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {selectedItem.journal_or_org || "Clinical Registry"}
                  {selectedItem.publication_year ? ` · ${selectedItem.publication_year}` : ""}
                  {selectedItem.level_of_evidence ? ` · ${selectedItem.level_of_evidence}` : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedItem(null)}
                aria-label="Close evidence detail drawer"
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {loadingDetail && (
              <div className="mt-3 flex items-center gap-2 text-xs text-slate-500">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Refreshing full record...
              </div>
            )}

            <div className="mt-4 flex flex-col gap-4 text-sm">
              {/* Identifiers */}
              <div className="flex flex-wrap gap-2">
                {selectedItem.pmid && (
                  <a
                    href={`https://pubmed.ncbi.nlm.nih.gov/${selectedItem.pmid}/`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-xs font-semibold text-blue-700 dark:text-sky-300"
                  >
                    PubMed PMID: {selectedItem.pmid}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                {selectedItem.nct_id && (
                  <a
                    href={`https://clinicaltrials.gov/study/${selectedItem.nct_id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-700 dark:text-emerald-300"
                  >
                    {selectedItem.nct_id}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                {selectedItem.doi && (
                  <a
                    href={`https://doi.org/${selectedItem.doi}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                  >
                    DOI: {selectedItem.doi}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>

              {selectedItem.clinical_recommendation && (
                <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/10 p-3.5">
                  <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
                    <Sparkles className="h-3.5 w-3.5" />
                    Clinical Recommendation / Takeaway
                  </div>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-800 dark:text-slate-100">
                    {selectedItem.clinical_recommendation}
                  </p>
                </div>
              )}

              {selectedItem.rt_regimen && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    RT Regimen
                  </div>
                  <p className="mt-1 text-slate-800 dark:text-slate-200">{selectedItem.rt_regimen}</p>
                </div>
              )}

              {selectedItem.systemic_regimen && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Systemic Regimen
                  </div>
                  <p className="mt-1 text-slate-800 dark:text-slate-200">
                    {selectedItem.systemic_regimen}
                  </p>
                </div>
              )}

              {selectedItem.trial_arms.length > 0 && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Trial Arms
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-5 text-xs text-slate-700 dark:text-slate-300">
                    {selectedItem.trial_arms.map((arm, idx) => (
                      <li key={idx}>
                        {typeof arm === "string" ? arm : JSON.stringify(arm)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {selectedItem.primary_endpoint && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Primary Endpoint
                  </div>
                  <p className="mt-1 text-slate-800 dark:text-slate-200">
                    {selectedItem.primary_endpoint}
                  </p>
                </div>
              )}

              {selectedItem.key_results && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Key Results
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {selectedItem.key_results}
                  </p>
                </div>
              )}

              {selectedItem.key_toxicity && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Key Toxicity
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {selectedItem.key_toxicity}
                  </p>
                </div>
              )}

              {selectedItem.abstract_snippet && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Abstract / Evidence Snippet
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {selectedItem.abstract_snippet}
                  </p>
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
    </div>
  );
}

export default PageEvidenceGrid;
