import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Database,
  Loader2,
  Plus,
  RotateCcw,
  Save,
  Trash2,
  Wifi,
  XCircle,
} from "lucide-react";
import {
  fetchEvidenceApis,
  testEvidenceApis,
  updateEvidenceApis,
} from "../services/evidenceApi.js";
import type {
  EvidenceApiAdapterType,
  EvidenceApiProviderConfig,
  EvidenceApiTestResult,
} from "../types.js";

const ADAPTER_LABELS: Record<EvidenceApiAdapterType, string> = {
  pubmed: "PubMed / NCBI",
  clinicaltrials: "ClinicalTrials.gov",
  europepmc: "Europe PMC",
  crossref: "Crossref",
  openalex: "OpenAlex",
  semantic_scholar: "Semantic Scholar",
  openfda: "openFDA Drug Labels & Safety",
  dailymed: "DailyMed (NIH Drug SPLs)",
  civic: "CIViC Oncology Biomarkers",
  custom_json: "Custom JSON",
};

const ADAPTER_DEFAULT_URLS: Record<EvidenceApiAdapterType, string> = {
  pubmed: "https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
  clinicaltrials: "https://clinicaltrials.gov/api/v2",
  europepmc: "https://www.ebi.ac.uk/europepmc/webservices/rest",
  crossref: "https://api.crossref.org",
  openalex: "https://api.openalex.org",
  semantic_scholar: "https://api.semanticscholar.org/graph/v1",
  openfda: "https://api.fda.gov",
  dailymed: "https://dailymed.nlm.nih.gov/dailymed/services/v2",
  civic: "https://civicdb.org/api/graphql",
  custom_json: "",
};

export const EvidenceApiSettingsPanel: React.FC = () => {
  const [providers, setProviders] = useState<EvidenceApiProviderConfig[]>([]);
  const [keyEdits, setKeyEdits] = useState<Record<string, string>>({});
  const [clearKeys, setClearKeys] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testingAll, setTestingAll] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, EvidenceApiTestResult>>({});
  const [error, setError] = useState<string | null>(null);
  const [saveToast, setSaveToast] = useState(false);

  const [addOpen, setAddOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newAdapter, setNewAdapter] = useState<EvidenceApiAdapterType>("openalex");
  const [newUrl, setNewUrl] = useState(ADAPTER_DEFAULT_URLS.openalex);
  const [newKey, setNewKey] = useState("");
  const [newEmail, setNewEmail] = useState("");

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchEvidenceApis();
      setProviders(res.providers || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Evidence API settings");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const updateLocalProvider = (
    providerId: string,
    patch: Partial<EvidenceApiProviderConfig>,
  ) => {
    setProviders((prev) =>
      prev.map((p) => (p.provider_id === providerId ? { ...p, ...patch } : p)),
    );
  };

  const handleSaveAll = async () => {
    setSaving(true);
    setError(null);
    try {
      const payload = providers.map((p) => ({
        provider_id: p.provider_id,
        display_name: p.display_name,
        adapter_type: p.adapter_type,
        base_url: p.base_url,
        enabled: p.enabled,
        contact_email: p.contact_email || "",
        ...(clearKeys[p.provider_id]
          ? { clear_api_key: true }
          : keyEdits[p.provider_id]?.trim()
            ? { api_key: keyEdits[p.provider_id].trim() }
            : {}),
      }));
      const res = await updateEvidenceApis({ providers: payload });
      setProviders(res.providers || []);
      setKeyEdits({});
      setClearKeys({});
      setSaveToast(true);
      window.setTimeout(() => setSaveToast(false), 1800);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save Evidence APIs");
    } finally {
      setSaving(false);
    }
  };

  const handleTestSingle = async (p: EvidenceApiProviderConfig) => {
    setTestingId(p.provider_id);
    setError(null);
    try {
      await updateEvidenceApis({
        providers: [
          {
            provider_id: p.provider_id,
            display_name: p.display_name,
            adapter_type: p.adapter_type,
            base_url: p.base_url,
            enabled: p.enabled,
            contact_email: p.contact_email || "",
            ...(clearKeys[p.provider_id]
              ? { clear_api_key: true }
              : keyEdits[p.provider_id]?.trim()
                ? { api_key: keyEdits[p.provider_id].trim() }
                : {}),
          },
        ],
      });
      const res = await testEvidenceApis({ provider_id: p.provider_id });
      const first = res.results?.[0];
      if (first) {
        setTestResults((prev) => ({ ...prev, [p.provider_id]: first }));
      }
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [p.provider_id]: {
          provider_id: p.provider_id,
          display_name: p.display_name,
          adapter_type: p.adapter_type,
          ok: false,
          latency_ms: 0,
          message: err instanceof Error ? err.message : "Test failed",
          sample_count: 0,
        },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const handleTestAllEnabled = async () => {
    setTestingAll(true);
    setError(null);
    try {
      const res = await testEvidenceApis({});
      const map: Record<string, EvidenceApiTestResult> = {};
      for (const r of res.results || []) {
        map[r.provider_id] = r;
      }
      setTestResults((prev) => ({ ...prev, ...map }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to test enabled Evidence APIs");
    } finally {
      setTestingAll(false);
    }
  };

  const handleAddCustom = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = newName.trim() || ADAPTER_LABELS[newAdapter];
    const cleanUrl = newUrl.trim();
    if (!cleanUrl) {
      setError("Custom Evidence API requires a valid http:// or https:// Base URL.");
      return;
    }
    const slug =
      cleanName
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_+|_+$/g, "") || `custom_${Date.now()}`;
    const pid = providers.some((p) => p.provider_id === slug) ? `${slug}_${Date.now()}` : slug;

    setSaving(true);
    setError(null);
    try {
      const res = await updateEvidenceApis({
        providers: [
          {
            provider_id: pid,
            display_name: cleanName,
            adapter_type: newAdapter,
            base_url: cleanUrl,
            enabled: true,
            ...(newKey.trim() ? { api_key: newKey.trim() } : {}),
            ...(newEmail.trim() ? { contact_email: newEmail.trim() } : {}),
          },
        ],
      });
      setProviders(res.providers || []);
      setNewName("");
      setNewKey("");
      setNewEmail("");
      setAddOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add custom Evidence API");
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteCustom = async (providerId: string) => {
    setSaving(true);
    setError(null);
    try {
      const res = await updateEvidenceApis({ providers: [], delete_ids: [providerId] });
      setProviders(res.providers || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete provider");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Database className="h-4 w-4 text-blue-600 dark:text-sky-400" />
            <span>Evidence Grid APIs &amp; Live Sync Sources</span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Configure endpoints, optional API keys, and active toggles used by &ldquo;Sync Latest Trials&rdquo;.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleTestAllEnabled()}
            disabled={testingAll || loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            {testingAll ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wifi className="h-3.5 w-3.5" />}
            Test All Enabled
          </button>
          <button
            type="button"
            onClick={() => setAddOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-blue-500/40 bg-blue-500/10 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-500/20 dark:text-sky-300"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Custom Evidence API
          </button>
          <button
            type="button"
            onClick={() => void handleSaveAll()}
            disabled={saving || loading}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50 dark:bg-sky-500 dark:text-slate-950"
          >
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
            {saveToast ? "Saved!" : "Save APIs"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300">
          {error}
        </div>
      )}

      {addOpen && (
        <form
          onSubmit={(e) => void handleAddCustom(e)}
          className="space-y-3 rounded-xl border border-blue-400/35 bg-blue-50/50 p-4 text-xs dark:border-sky-400/25 dark:bg-slate-950/60"
        >
          <div className="font-semibold text-slate-800 dark:text-slate-100">
            Add Custom Biomedical Evidence API
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-300">
                Display Name
              </label>
              <input
                type="text"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g., OpenAlex Oncology"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-300">
                Adapter Type
              </label>
              <select
                value={newAdapter}
                onChange={(e) => {
                  const next = e.target.value as EvidenceApiAdapterType;
                  setNewAdapter(next);
                  setNewUrl(ADAPTER_DEFAULT_URLS[next] || "");
                }}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
              >
                {(Object.keys(ADAPTER_LABELS) as EvidenceApiAdapterType[]).map((k) => (
                  <option key={k} value={k}>
                    {ADAPTER_LABELS[k]}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="block font-medium text-slate-600 dark:text-slate-300">
                Base URL
              </label>
              <input
                type="url"
                required
                value={newUrl}
                onChange={(e) => setNewUrl(e.target.value)}
                placeholder="https://api.openalex.org"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-300">
                API Key (optional)
              </label>
              <input
                type="password"
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="Optional bearer or provider key"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-600 dark:text-slate-300">
                Contact Email (optional polite pool)
              </label>
              <input
                type="email"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="research@hospital.org"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAddOpen(false)}
              className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-medium dark:border-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              Add Provider
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="flex items-center gap-2 py-4 text-xs text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading Evidence API providers...
        </div>
      ) : (
        <div className="space-y-3">
          {providers.map((p) => {
            const tr = testResults[p.provider_id];
            return (
              <div
                key={p.provider_id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-slate-800 dark:bg-slate-950/45"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={p.enabled}
                      onClick={() => updateLocalProvider(p.provider_id, { enabled: !p.enabled })}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold transition ${
                        p.enabled
                          ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300"
                          : "bg-slate-200 text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                      }`}
                    >
                      {p.enabled ? "ON" : "OFF"}
                    </button>
                    <span className="font-bold text-slate-900 dark:text-slate-100">
                      {p.display_name}
                    </span>
                    <span className="rounded-md bg-slate-200/80 px-2 py-0.5 text-[10px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {ADAPTER_LABELS[p.adapter_type] || p.adapter_type}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    {tr && (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          tr.ok
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                        }`}
                      >
                        {tr.ok ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
                        {tr.message}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleTestSingle(p)}
                      disabled={testingId === p.provider_id}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                    >
                      {testingId === p.provider_id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Wifi className="h-3 w-3" />
                      )}
                      Test Connection
                    </button>
                    {!p.is_builtin && (
                      <button
                        type="button"
                        aria-label={`Delete ${p.display_name}`}
                        onClick={() => void handleDeleteCustom(p.provider_id)}
                        className="rounded-lg p-1 text-rose-500 hover:bg-rose-500/10"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-12">
                  <div className="sm:col-span-7">
                    <label className="block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                      Base URL
                    </label>
                    <div className="mt-1 flex items-center gap-1.5">
                      <input
                        type="text"
                        value={p.base_url}
                        onChange={(e) =>
                          updateLocalProvider(p.provider_id, { base_url: e.target.value })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                      />
                      {p.default_base_url && p.base_url !== p.default_base_url && (
                        <button
                          type="button"
                          title="Reset to Default URL"
                          onClick={() =>
                            updateLocalProvider(p.provider_id, { base_url: p.default_base_url })
                          }
                          className="shrink-0 rounded-lg border border-slate-300 p-1.5 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>

                  {p.supports_api_key && (
                    <div className="sm:col-span-5">
                      <label className="block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                        API Key {p.has_api_key ? `(${p.api_key_masked || "Configured"})` : "(optional)"}
                      </label>
                      <div className="mt-1 flex items-center gap-1.5">
                        <input
                          type="password"
                          value={keyEdits[p.provider_id] ?? ""}
                          onChange={(e) =>
                            setKeyEdits((prev) => ({ ...prev, [p.provider_id]: e.target.value }))
                          }
                          placeholder={p.has_api_key ? "Stored (enter new key to replace)" : "Paste optional API key"}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                        />
                        {p.has_api_key && (
                          <button
                            type="button"
                            onClick={() =>
                              setClearKeys((prev) => ({
                                ...prev,
                                [p.provider_id]: !prev[p.provider_id],
                              }))
                            }
                            className={`shrink-0 rounded-lg border px-2 py-1 text-[10px] font-semibold ${
                              clearKeys[p.provider_id]
                                ? "border-rose-500 bg-rose-500/15 text-rose-600"
                                : "border-slate-300 text-slate-600 dark:border-slate-700 dark:text-slate-300"
                            }`}
                          >
                            {clearKeys[p.provider_id] ? "Clearing" : "Clear"}
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  {p.supports_contact_email && (
                    <div className="sm:col-span-5">
                      <label className="block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                        Contact Email (Polite Pool)
                      </label>
                      <input
                        type="email"
                        value={p.contact_email || ""}
                        onChange={(e) =>
                          updateLocalProvider(p.provider_id, { contact_email: e.target.value })
                        }
                        placeholder="research@hospital.org"
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                      />
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default EvidenceApiSettingsPanel;
