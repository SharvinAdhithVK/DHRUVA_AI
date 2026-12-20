/**
 * DHRUVA AI Public Discovery Client (TypeScript, in-memory opaque session token only).
 * Never stores JWTs or personal credentials in localStorage or URL query strings.
 */

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8001';

export type DiscoveryMode = 'search' | 'chat';
export type SupportedLanguage = 'en' | 'hi' | 'hinglish';
export type DiscoveryStatus =
  | 'verified'
  | 'partial'
  | 'clarify'
  | 'unable_to_verify'
  | 'official_route'
  | 'blocked'
  | 'unavailable';

export interface VerifiedCitation {
  evidence_id: string;
  source_id: string;
  title: string;
  canonical_url: string;
  exact_excerpt: string;
  last_checked_at: string;
}

export interface VerifiedClaim {
  claim_id: string;
  statement: string;
  evidence_ids: string[];
  status: 'verified';
}

export interface ComparisonCell {
  product_variant: string;
  field: string;
  value: string;
  evidence_id: string;
}

export interface OfficialRoute {
  route_id: string;
  intent_category: string;
  title: string;
  approved_url: string;
  source_version: string;
  last_verified: string;
}

export interface DiscoveryResponse {
  status: DiscoveryStatus;
  answer: string;
  language: string;
  release_id?: string | null;
  provider_mode?: string;
  is_mock_fixture?: boolean;
  claims: VerifiedClaim[];
  citations: VerifiedCitation[];
  comparison_table?: ComparisonCell[];
  missing_fields?: string[];
  official_route?: OfficialRoute | null;
}

let inMemorySessionToken: string | null = null;

export async function ensureSession(): Promise<string> {
  if (inMemorySessionToken) return inMemorySessionToken;
  const res = await fetch(`${API_BASE}/api/v1/session`, { method: 'POST' });
  if (!res.ok) throw new Error('Unable to initialize DHRUVA AI session.');
  const data = (await res.json()) as { session_token: string };
  inMemorySessionToken = data.session_token;
  return inMemorySessionToken;
}

export async function clearSession(): Promise<void> {
  if (!inMemorySessionToken) return;
  const token = inMemorySessionToken;
  inMemorySessionToken = null;
  await fetch(`${API_BASE}/api/v1/session`, {
    method: 'DELETE',
    headers: { 'X-Dhruva-Session': token },
  }).catch(() => {});
}

export async function queryDiscovery(
  _mode: DiscoveryMode,
  query: string,
  language: SupportedLanguage = 'en',
  options?: { onProgress?: (label: string) => void; signal?: AbortSignal }
): Promise<DiscoveryResponse> {
  const token = await ensureSession();
  options?.onProgress?.('Understanding your question');
  const submitRes = await fetch(`${API_BASE}/api/v1/discovery/jobs`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Dhruva-Session': token,
    },
    body: JSON.stringify({ query, language }),
    signal: options?.signal,
  });
  if (submitRes.status === 401) {
    inMemorySessionToken = null;
    const retryToken = await ensureSession();
    const retryRes = await fetch(`${API_BASE}/api/v1/discovery/jobs`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Dhruva-Session': retryToken,
      },
      body: JSON.stringify({ query, language }),
      signal: options?.signal,
    });
    if (!retryRes.ok) throw new Error(`Discovery request failed (${retryRes.status})`);
    const retryData = await retryRes.json();
    if (retryData.progress_label) options?.onProgress?.(retryData.progress_label);
    if (retryData.result) return retryData.result as DiscoveryResponse;
    return pollDiscoveryJob(retryData.job_id, retryToken, options);
  }
  if (!submitRes.ok) {
    throw new Error(`Discovery request failed (${submitRes.status})`);
  }
  const data = await submitRes.json();
  if (data.progress_label) options?.onProgress?.(data.progress_label);
  if (data.result) return data.result as DiscoveryResponse;
  return pollDiscoveryJob(data.job_id, token, options);
}

async function pollDiscoveryJob(
  jobId: string,
  token: string,
  options?: { onProgress?: (label: string) => void; signal?: AbortSignal }
): Promise<DiscoveryResponse> {
  const deadline = Date.now() + 110_000;
  while (Date.now() < deadline) {
    if (options?.signal?.aborted) {
      await fetch(`${API_BASE}/api/v1/discovery/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: 'POST',
        headers: { 'X-Dhruva-Session': token },
      }).catch(() => {});
      throw new DOMException('Aborted', 'AbortError');
    }
    await new Promise((r) => setTimeout(r, 1500));
    const res = await fetch(`${API_BASE}/api/v1/discovery/jobs/${encodeURIComponent(jobId)}`, {
      headers: { 'X-Dhruva-Session': token },
      signal: options?.signal,
    });
    if (!res.ok) throw new Error(`Discovery poll failed (${res.status})`);
    const data = await res.json();
    if (data.progress_label) options?.onProgress?.(data.progress_label);
    if (data.result) return data.result as DiscoveryResponse;
  }
  return {
    status: 'unavailable',
    answer: 'Inference worker did not complete the request in time.',
    language: 'en',
    claims: [],
    citations: [],
    comparison_table: [],
    missing_fields: [],
  };
}

export async function transcribeVoiceBlob(
  blob: Blob,
  language: SupportedLanguage | null = null
): Promise<{ transcript: string; language: string; editable: boolean; warning?: string }> {
  const token = await ensureSession();
  const baseMime = (blob.type || 'audio/webm').split(';')[0].trim().toLowerCase();
  const extMap: Record<string, string> = {
    'audio/ogg': 'ogg',
    'audio/mp4': 'mp4',
    'audio/wav': 'wav',
    'audio/x-wav': 'wav',
    'audio/mpeg': 'mp3',
    'audio/mp3': 'mp3',
    'audio/webm': 'webm',
  };
  const ext = extMap[baseMime] || 'webm';
  const form = new FormData();
  form.append('file', blob, `voice.${ext}`);
  if (language) form.append('language', language);

  const res = await fetch(`${API_BASE}/api/v1/voice/transcribe`, {
    method: 'POST',
    headers: { 'X-Dhruva-Session': token },
    body: form,
  });
  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail || `Voice transcription failed (${res.status})`);
  }
  return res.json();
}
