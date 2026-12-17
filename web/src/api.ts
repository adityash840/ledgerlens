// Typed client for the LedgerLens API. Answers stream as Server-Sent Events over a POST, so we parse the stream ourselves.

export type Chart = { type: 'bar' | 'line' | 'pie' | 'none'; x: string | null; y: string[]; title: string | null };
export type AnswerT = { answer: string; chart: Chart; follow_ups: string[] };
export type Result = { columns: string[]; rows: unknown[][]; row_count: number; truncated: boolean; elapsed_ms: number };
export type Plan = { reasoning: string; sql: string; assumptions: string[]; needs_clarification: boolean };

export type Final = {
  run_id: string; thread_id: string; status: string; sql: string | null; error: string | null; model: string;
  prompt_version: string; attempts: number; row_count: number | null; total_ms: number; input_tokens: number;
  output_tokens: number; cost_usd: number; llm_calls: number; tables: string[]; answer: AnswerT | null; plan: Plan | null;
};

export type StreamEvent =
  | { type: 'run'; data: { run_id: string; thread_id: string } }
  | { type: 'step'; node: string; data: Record<string, unknown> }
  | { type: 'approval_required'; data: { sql: string; tables: string[]; reasoning: string | null } }
  | { type: 'final'; data: Final }
  | { type: 'error'; data: { message: string } };

const headers = (): HeadersInit => {
  const key = localStorage.getItem('ledgerlens.apiKey');
  return { 'Content-Type': 'application/json', ...(key ? { 'X-API-Key': key } : {}) };
};

export async function getJSON<T>(path: string): Promise<T> {
  const r = await fetch(path, { headers: headers() });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `${r.status} ${r.statusText}`);
  return r.json() as Promise<T>;
}

export async function postJSON<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: 'POST', headers: headers(), body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `${r.status} ${r.statusText}`);
  return r.json() as Promise<T>;
}

/** POST and read the SSE response, calling onEvent for each event. */
export async function stream(path: string, body: unknown, onEvent: (e: StreamEvent) => void, signal?: AbortSignal) {
  const r = await fetch(path, { method: 'POST', headers: headers(), body: JSON.stringify(body), signal });
  if (!r.ok || !r.body) {
    const detail = (await r.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === 'string' ? detail : `${r.status} ${r.statusText}`);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let i: number;
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const data = block.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trimStart()).join('\n');
      if (data) onEvent(JSON.parse(data) as StreamEvent);
    }
  }
}

// ---------- observability ----------
export type RunRow = {
  run_id: string; created_at: string; question: string; status: string; sql: string | null; error: string | null;
  model: string; attempts: number; row_count: number | null; total_ms: number; input_tokens: number; output_tokens: number;
  cost_usd: number; tables: string[]; rating: number | null;
};
export type Span = {
  seq: number; name: string; kind: string; started_ms: number; duration_ms: number; status: string; model: string | null;
  input_tokens: number | null; output_tokens: number | null; cost_usd: number | null; detail: Record<string, unknown>;
};
export type Stats = {
  runs: number; avg_ms: number | null; p95_ms: number | null; cost_usd: number | null; input_tokens: number | null;
  output_tokens: number | null; success_rate: number | null; repair_rate: number | null; thumbs_up: number; thumbs_down: number;
};
export type Config = { provider: string; model: string; dialect: string; prompt_version: string; embeddings: string; require_approval: boolean };

export const fmt = {
  ms: (v: number | null | undefined) => (v == null ? '–' : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`),
  pct: (v: number | null | undefined) => (v == null ? '–' : `${(v * 100).toFixed(1)}%`),
  usd: (v: number | null | undefined) => (v == null ? '–' : v === 0 ? '$0' : v < 0.01 ? `$${v.toFixed(5)}` : `$${v.toFixed(3)}`),
  int: (v: number | null | undefined) => (v == null ? '–' : Math.round(v).toLocaleString('en-IN')),
};

/** Indian number formatting for result cells: 12,34,567.89 */
export function cell(v: unknown): string {
  if (v === null || v === undefined) return '∅';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString('en-IN') : v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
  return String(v);
}

/** ₹ in lakh / crore for chart axes. */
export function compactINR(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e7) return `${(v / 1e7).toFixed(a >= 1e9 ? 0 : 1)} Cr`;
  if (a >= 1e5) return `${(v / 1e5).toFixed(1)} L`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
}
