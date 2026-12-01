// llmApi.ts

import { API_BASE } from "../caseFormHelpers.js";
import type {
  LlmProviderCatalogResponse,
  LlmProviderTestRequest,
  LlmProviderTestResponse,
  LlmSettingsResponse,
  LlmSettingsUpdateRequest,
} from "../types.js";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body?.detail) {
        detail = body.detail;
      }
    } catch {
      // ignore JSON parse failure on error body
    }
    throw new Error(`HTTP ${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchLlmSettings(): Promise<LlmSettingsResponse> {
  return requestJson<LlmSettingsResponse>(`${API_BASE}/api/llm/settings`);
}

export async function updateLlmSettings(
  payload: LlmSettingsUpdateRequest,
): Promise<LlmSettingsResponse> {
  return requestJson<LlmSettingsResponse>(`${API_BASE}/api/llm/settings`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export async function fetchLlmProviders(): Promise<LlmProviderCatalogResponse> {
  return requestJson<LlmProviderCatalogResponse>(`${API_BASE}/api/llm/providers`);
}

export async function testLlmProvider(
  payload: LlmProviderTestRequest,
): Promise<LlmProviderTestResponse> {
  return requestJson<LlmProviderTestResponse>(`${API_BASE}/api/llm/test-provider`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}
