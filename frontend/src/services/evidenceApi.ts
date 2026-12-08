// evidenceApi.ts

import { API_BASE } from '../caseFormHelpers.js';
import type { EvidenceSearchParams, EvidenceSearchResponse, EvidenceStatsResponse, EvidenceItemOut, EvidenceSyncRequest, EvidenceSyncResponse, CitationVerifyRequest, CitationVerifyResponse, EvidenceApiProviderConfig, EvidenceApiTestResult } from '../types.js';

export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw new Error(`HTTP error! status: ${res.status}, statusText: ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchEvidenceGrid(params: EvidenceSearchParams = {}): Promise<EvidenceSearchResponse> {
  const qs = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== null && val !== "") {
      qs.set(key, String(val));
    }
  }
  const suffix = qs.toString();
  return requestJson<EvidenceSearchResponse>(`${API_BASE}/api/evidence${suffix ? `?${suffix}` : ""}`);
}

export async function fetchEvidenceStats(): Promise<EvidenceStatsResponse> {
  return requestJson<EvidenceStatsResponse>(`${API_BASE}/api/evidence/stats`);
}

export async function fetchEvidenceDetail(evidenceId: string): Promise<EvidenceItemOut> {
  return requestJson<EvidenceItemOut>(`${API_BASE}/api/evidence/${encodeURIComponent(evidenceId)}`);
}

export async function syncEvidenceGrid(payload: EvidenceSyncRequest = {}): Promise<EvidenceSyncResponse> {
  return requestJson<EvidenceSyncResponse>(`${API_BASE}/api/evidence/sync`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify(payload)
  });
}

export async function verifyCitationsApi(payload: CitationVerifyRequest): Promise<CitationVerifyResponse> {
  return requestJson<CitationVerifyResponse>(`${API_BASE}/api/evidence/verify-citations`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify(payload)
  });
}

export async function resolveEvidenceBatch(
  sourceIds: string[],
): Promise<{ items: Record<string, EvidenceItemOut>; unresolved_ids: string[] }> {
  return requestJson<{ items: Record<string, EvidenceItemOut>; unresolved_ids: string[] }>(
    `${API_BASE}/api/evidence/resolve`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ source_ids: sourceIds }),
    },
  );
}

export async function fetchEvidenceApis(): Promise<{ providers: EvidenceApiProviderConfig[] }> {
  return requestJson<{ providers: EvidenceApiProviderConfig[] }>(`${API_BASE}/api/evidence/apis`);
}

export async function updateEvidenceApis(payload: {
  providers: Array<Record<string, unknown>>;
  delete_ids?: string[];
}): Promise<{ providers: EvidenceApiProviderConfig[] }> {
  return requestJson<{ providers: EvidenceApiProviderConfig[] }>(`${API_BASE}/api/evidence/apis`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function testEvidenceApis(payload: {
  provider_id?: string;
}): Promise<{ results: EvidenceApiTestResult[] }> {
  return requestJson<{ results: EvidenceApiTestResult[] }>(`${API_BASE}/api/evidence/apis/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
