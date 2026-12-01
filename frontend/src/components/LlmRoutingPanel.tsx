import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  KeyRound,
  Loader2,
  Save,
  ShieldAlert,
  Sparkles,
  Wifi,
  XCircle,
} from "lucide-react";
import {
  fetchLlmProviders,
  fetchLlmSettings,
  testLlmProvider,
  updateLlmSettings,
} from "../services/llmApi.js";
import type {
  LlmProviderCatalogItem,
  LlmProviderTestResponse,
  LlmSettingsUpdateRequest,
  LlmTierId,
  ProviderConfigPublic,
  TierRouteConfig,
} from "../types.js";

interface LlmRoutingPanelProps {
  availableOllamaModels: string[];
}

const TIER_ROWS: Array<{ id: LlmTierId; label: string; hint: string }> = [
  {
    id: "intake_parser",
    label: "Pre-MDT Intake (INT-00)",
    hint: "Extracts structured clinical fields from raw intake notes",
  },
  {
    id: "staging_extractor",
    label: "Pan-Cancer Staging (STG-00)",
    hint: "Optional hybrid staging feature extraction",
  },
  {
    id: "evidence_manager",
    label: "Evidence Grid Manager (EVD-00)",
    hint: "Evidence synthesis and guideline lookup",
  },
  {
    id: "mdt_panelists",
    label: "37 MDT Panelists (Rounds 1–3)",
    hint: "Independent assessment, debate, and adversarial review",
  },
  {
    id: "mdt_chair",
    label: "MDT Chair Synthesis (SG-07 · Round 4)",
    hint: "Final consensus, minority view, and executive synthesis",
  },
];

export const LlmRoutingPanel: React.FC<LlmRoutingPanelProps> = ({
  availableOllamaModels,
}) => {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<LlmProviderCatalogItem[]>([]);
  const [providerStatus, setProviderStatus] = useState<
    Record<string, ProviderConfigPublic>
  >({});
  const [tiers, setTiers] = useState<Record<string, TierRouteConfig>>({});
  const [enforcePhiGate, setEnforcePhiGate] = useState(true);
  const [fallbackLocal, setFallbackLocal] = useState(true);

  const [draftKeys, setDraftKeys] = useState<Record<string, string>>({});
  const [draftBaseUrls, setDraftBaseUrls] = useState<Record<string, string>>({});
  const [clearKeyFlags, setClearKeyFlags] = useState<Record<string, boolean>>({});

  const [testingProvider, setTestingProvider] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<
    Record<string, LlmProviderTestResponse>
  >({});
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.all([fetchLlmProviders(), fetchLlmSettings()])
      .then(([provRes, settingsRes]) => {
        if (!active) return;
        setCatalog(provRes.providers);
        setProviderStatus(settingsRes.providers);
        setTiers(settingsRes.tiers);
        setEnforcePhiGate(settingsRes.enforce_cloud_phi_gate);
        setFallbackLocal(settingsRes.fallback_to_local_ollama);
        const initialUrls: Record<string, string> = {};
        for (const [pid, cfg] of Object.entries(settingsRes.providers)) {
          initialUrls[pid] = cfg.base_url || "";
        }
        setDraftBaseUrls(initialUrls);
        setLoadError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setLoadError(
          err instanceof Error
            ? err.message
            : "Unable to load multi-provider LLM settings from backend.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const modelsForProvider = (providerId: string): string[] => {
    const item = catalog.find((p) => p.id === providerId);
    const defaults = item?.default_models ?? [];
    if (providerId === "ollama") {
      return Array.from(new Set([...availableOllamaModels, ...defaults]));
    }
    return defaults;
  };

  const handleTestProvider = async (provider: LlmProviderCatalogItem) => {
    setTestingProvider(provider.id);
    try {
      const models = modelsForProvider(provider.id);
      const res = await testLlmProvider({
        provider: provider.id,
        model: models[0] || undefined,
        api_key: draftKeys[provider.id]?.trim() || undefined,
        base_url: draftBaseUrls[provider.id]?.trim() || undefined,
      });
      setTestResults((prev) => ({ ...prev, [provider.id]: res }));
    } catch (err: unknown) {
      setTestResults((prev) => ({
        ...prev,
        [provider.id]: {
          ok: false,
          provider: provider.id,
          model: "",
          latency_ms: 0,
          error: err instanceof Error ? err.message : "Connection test failed",
        },
      }));
    } finally {
      setTestingProvider(null);
    }
  };

  const applyPreset = (preset: "local" | "groq_gemini" | "gemini_all") => {
    const defaultOllama = availableOllamaModels[0] || "qwen3.5:4b";
    if (preset === "local") {
      setTiers({
        intake_parser: { provider: "ollama", model: defaultOllama },
        staging_extractor: { provider: "ollama", model: defaultOllama },
        evidence_manager: { provider: "ollama", model: defaultOllama },
        mdt_panelists: { provider: "ollama", model: defaultOllama },
        mdt_chair: { provider: "ollama", model: defaultOllama },
      });
    } else if (preset === "groq_gemini") {
      setTiers({
        intake_parser: { provider: "ollama", model: defaultOllama },
        staging_extractor: { provider: "ollama", model: defaultOllama },
        evidence_manager: { provider: "groq", model: "llama-3.3-70b-versatile" },
        mdt_panelists: { provider: "groq", model: "llama-3.3-70b-versatile" },
        mdt_chair: { provider: "gemini", model: "gemini-2.5-pro" },
      });
    } else {
      setTiers({
        intake_parser: { provider: "gemini", model: "gemini-2.5-flash" },
        staging_extractor: { provider: "gemini", model: "gemini-2.5-flash" },
        evidence_manager: { provider: "gemini", model: "gemini-2.5-flash" },
        mdt_panelists: { provider: "gemini", model: "gemini-2.5-flash" },
        mdt_chair: { provider: "gemini", model: "gemini-2.5-pro" },
      });
    }
    setSaveMessage(null);
  };

  const handleTierChange = (
    tierId: LlmTierId,
    patch: Partial<TierRouteConfig>,
  ) => {
    setTiers((prev) => {
      const current = prev[tierId] || {
        provider: "ollama",
        model: availableOllamaModels[0] || "qwen3.5:4b",
      };
      const nextProvider = patch.provider ?? current.provider;
      let nextModel = patch.model ?? current.model;
      if (patch.provider && patch.provider !== current.provider && !patch.model) {
        const choices = modelsForProvider(patch.provider);
        nextModel = choices[0] || current.model;
      }
      return {
        ...prev,
        [tierId]: { provider: nextProvider, model: nextModel },
      };
    });
    setSaveMessage(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);
    setSaveMessage(null);
    try {
      const providersPatch: LlmSettingsUpdateRequest["providers"] = {};
      for (const item of catalog) {
        const pid = item.id;
        const pPatch: { base_url?: string; api_key?: string; clear_api_key?: boolean } = {};
        if (draftBaseUrls[pid] !== undefined) {
          pPatch.base_url = draftBaseUrls[pid];
        }
        if (clearKeyFlags[pid]) {
          pPatch.clear_api_key = true;
        } else if (draftKeys[pid]?.trim()) {
          pPatch.api_key = draftKeys[pid].trim();
        }
        providersPatch[pid] = pPatch;
      }

      const updated = await updateLlmSettings({
        providers: providersPatch,
        tiers,
        enforce_cloud_phi_gate: enforcePhiGate,
        fallback_to_local_ollama: fallbackLocal,
      });

      setProviderStatus(updated.providers);
      setTiers(updated.tiers);
      setEnforcePhiGate(updated.enforce_cloud_phi_gate);
      setFallbackLocal(updated.fallback_to_local_ollama);
      setDraftKeys({});
      setClearKeyFlags({});
      setSaveMessage("Multi-provider routing & encrypted-backend keys saved to SQLite.");
    } catch (err: unknown) {
      setSaveError(
        err instanceof Error ? err.message : "Failed to save LLM routing settings.",
      );
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="mt-5 flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs text-slate-600 dark:border-slate-700/70 dark:bg-slate-800/50 dark:text-slate-300">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading multi-provider LLM router configuration...
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="mt-5 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-700 dark:text-amber-300">
        Backend LLM router settings unavailable: {loadError}
      </div>
    );
  }

  return (
    <div className="mt-6 space-y-5 border-t border-slate-200/80 pt-5 dark:border-slate-800">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="flex items-center gap-1.5 text-sm font-bold text-slate-900 dark:text-white">
            <KeyRound className="h-4 w-4 text-sky-500" />
            Multi-Provider Credentials &amp; Role-Scoped Routing
          </h3>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Keys are stored exclusively in backend SQLite (never browser localStorage) and masked on read.
          </p>
        </div>
      </div>

      {/* 1. Provider Credentials & Live Ping Cards */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {catalog.map((provider) => {
          const status = providerStatus[provider.id];
          const testRes = testResults[provider.id];
          const isTesting = testingProvider === provider.id;
          const showBaseUrl =
            provider.id === "ollama" || provider.id === "openai_compatible";

          return (
            <div
              key={provider.id}
              className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-slate-700/70 dark:bg-slate-800/50"
            >
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-slate-800 dark:text-slate-100">
                  {provider.label}
                </span>
                {provider.id === "ollama" ? (
                  <span className="rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                    Local Runtime
                  </span>
                ) : status?.using_env_key ? (
                  <span className="rounded-full border border-sky-500/35 bg-sky-500/12 px-2 py-0.5 text-[10px] font-semibold text-sky-700 dark:text-sky-300">
                    Using Env Key ({status.masked_key || "••••"})
                  </span>
                ) : status?.has_api_key && !clearKeyFlags[provider.id] ? (
                  <span className="rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                    Configured {status.masked_key || "••••"}
                  </span>
                ) : (
                  <span className="rounded-full border border-slate-300 bg-slate-200/70 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-300">
                    Not Configured
                  </span>
                )}
              </div>

              {provider.id !== "ollama" && (
                <div className="mb-2 space-y-1.5">
                  <input
                    type="password"
                    autoComplete="off"
                    placeholder={
                      status?.has_api_key
                        ? "Enter new API key (blank = keep saved)"
                        : `Enter ${provider.label} API key`
                    }
                    value={draftKeys[provider.id] ?? ""}
                    onChange={(e) => {
                      const val = e.target.value;
                      setDraftKeys((prev) => ({ ...prev, [provider.id]: val }));
                      if (val.trim()) {
                        setClearKeyFlags((prev) => ({ ...prev, [provider.id]: false }));
                      }
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-900"
                  />
                  {status?.has_api_key && !status.using_env_key && (
                    <label className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                      <input
                        type="checkbox"
                        checked={Boolean(clearKeyFlags[provider.id])}
                        onChange={(e) =>
                          setClearKeyFlags((prev) => ({
                            ...prev,
                            [provider.id]: e.target.checked,
                          }))
                        }
                      />
                      Clear saved key on save
                    </label>
                  )}
                </div>
              )}

              {showBaseUrl && (
                <div className="mb-2">
                  <input
                    type="text"
                    placeholder={
                      provider.id === "ollama"
                        ? "http://127.0.0.1:11434"
                        : "https://your-endpoint.example/v1"
                    }
                    value={draftBaseUrls[provider.id] ?? ""}
                    onChange={(e) =>
                      setDraftBaseUrls((prev) => ({
                        ...prev,
                        [provider.id]: e.target.value,
                      }))
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-900"
                  />
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  disabled={isTesting}
                  onClick={() => void handleTestProvider(provider)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  {isTesting ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Wifi className="h-3 w-3" />
                  )}
                  Test Connection
                </button>

                {testRes && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      testRes.ok
                        ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                        : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                    }`}
                    title={testRes.error || undefined}
                  >
                    {testRes.ok ? (
                      <>
                        <CheckCircle2 className="h-3 w-3" />
                        OK · {testRes.latency_ms}ms
                      </>
                    ) : (
                      <>
                        <XCircle className="h-3 w-3" />
                        {testRes.error ? testRes.error.slice(0, 48) : "Failed"}
                      </>
                    )}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* 2. Role-Scoped Tiered Routing Table */}
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-700/70 dark:bg-slate-800/50">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-100">
            <Sparkles className="h-4 w-4 text-sky-500" />
            Role-Scoped Tiered Routing (5 Tiers)
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => applyPreset("local")}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              100% Local Ollama
            </button>
            <button
              type="button"
              onClick={() => applyPreset("groq_gemini")}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              Groq R1–3 + Gemini Chair
            </button>
            <button
              type="button"
              onClick={() => applyPreset("gemini_all")}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              Gemini Flash + Pro Chair
            </button>
          </div>
        </div>

        <div className="space-y-2.5">
          {TIER_ROWS.map((row) => {
            const current = tiers[row.id] || {
              provider: "ollama",
              model: availableOllamaModels[0] || "qwen3.5:4b",
            };
            const modelChoices = modelsForProvider(current.provider);
            const hasPresetChoice = modelChoices.includes(current.model);

            return (
              <div
                key={row.id}
                className="grid grid-cols-1 items-center gap-2 rounded-lg border border-slate-200/80 bg-white p-2.5 dark:border-slate-700 dark:bg-slate-900/70 sm:grid-cols-12"
              >
                <div className="sm:col-span-4">
                  <div className="font-semibold text-slate-800 dark:text-slate-100">
                    {row.label}
                  </div>
                  <div className="text-[10px] text-slate-500 dark:text-slate-400">
                    {row.hint}
                  </div>
                </div>

                <div className="sm:col-span-3">
                  <select
                    aria-label={`${row.label} Provider`}
                    value={current.provider}
                    onChange={(e) =>
                      handleTierChange(row.id, { provider: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-slate-50 px-2 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-800"
                  >
                    {catalog.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="sm:col-span-3">
                  <select
                    aria-label={`${row.label} Model`}
                    value={hasPresetChoice ? current.model : "__custom__"}
                    onChange={(e) => {
                      if (e.target.value !== "__custom__") {
                        handleTierChange(row.id, { model: e.target.value });
                      }
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-slate-50 px-2 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-800"
                  >
                    {modelChoices.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                    <option value="__custom__">Custom model ID...</option>
                  </select>
                </div>

                <div className="sm:col-span-2">
                  <input
                    type="text"
                    aria-label={`${row.label} Custom Model`}
                    placeholder="Model ID"
                    value={current.model}
                    onChange={(e) =>
                      handleTierChange(row.id, { model: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-slate-50 px-2 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-800"
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 3. Safety & Reliability Controls */}
      <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-700/70 dark:bg-slate-800/50">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-100">
              <ShieldAlert className="h-4 w-4 text-amber-500" />
              Hard Cloud PHI Gate
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Any case with detected PHI/PII is blocked from cloud APIs and rerouted to local Ollama.
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={enforcePhiGate}
            onClick={() => {
              setEnforcePhiGate((prev) => !prev);
              setSaveMessage(null);
            }}
            className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${
              enforcePhiGate ? "bg-blue-600 dark:bg-sky-500" : "bg-slate-300 dark:bg-slate-700"
            }`}
          >
            <span
              className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white transition-transform ${
                enforcePhiGate ? "translate-x-5" : "translate-x-0"
              }`}
            />
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 border-t border-slate-200/70 pt-3 dark:border-slate-700/70">
          <div>
            <div className="font-semibold text-slate-800 dark:text-slate-100">
              Auto-Fallback to Local Ollama
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Automatically retries against local Ollama on cloud rate-limits (429), timeouts, or offline errors.
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={fallbackLocal}
            onClick={() => {
              setFallbackLocal((prev) => !prev);
              setSaveMessage(null);
            }}
            className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${
              fallbackLocal ? "bg-blue-600 dark:bg-sky-500" : "bg-slate-300 dark:bg-slate-700"
            }`}
          >
            <span
              className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white transition-transform ${
                fallbackLocal ? "translate-x-5" : "translate-x-0"
              }`}
            />
          </button>
        </div>
      </div>

      {/* 4. Save Button & Status */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          disabled={saving}
          onClick={() => void handleSave()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow hover:bg-blue-700 disabled:opacity-50 dark:bg-sky-500 dark:hover:bg-sky-400"
        >
          {saving ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Save className="h-3.5 w-3.5" />
          )}
          Save Multi-Provider Routing
        </button>

        {saveMessage && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/12 px-3 py-1 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5" />
            {saveMessage}
          </span>
        )}
        {saveError && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/35 bg-rose-500/12 px-3 py-1 text-xs font-semibold text-rose-700 dark:text-rose-300">
            <XCircle className="h-3.5 w-3.5" />
            {saveError}
          </span>
        )}
      </div>
    </div>
  );
};

export default LlmRoutingPanel;
