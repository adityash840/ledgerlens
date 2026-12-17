import { CheckCircle2, CircleSlash, Clock, RefreshCw, ThumbsDown, ThumbsUp, XCircle } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { fmt, getJSON, type RunRow, type Span, type Stats } from '../api';
import { Pill, SqlBlock, Stat } from './ui';

const STATUS: Record<string, { icon: typeof CheckCircle2; cls: string; label: string }> = {
  done: { icon: CheckCircle2, cls: 'text-good-ink', label: 'answered' },
  blocked: { icon: CircleSlash, cls: 'text-warn-ink', label: 'blocked' },
  clarify: { icon: Clock, cls: 'text-ink-2', label: 'asked back' },
  awaiting_approval: { icon: Clock, cls: 'text-warn-ink', label: 'awaiting approval' },
  rejected: { icon: CircleSlash, cls: 'text-ink-2', label: 'rejected' },
  failed: { icon: XCircle, cls: 'text-bad', label: 'failed' },
  error: { icon: XCircle, cls: 'text-bad', label: 'error' },
};

function StatusLabel({ status }: { status: string }) {
  const s = STATUS[status] ?? STATUS.error;
  const Icon = s.icon;
  return <span className={`inline-flex items-center gap-1 text-[12px] ${s.cls}`}><Icon size={13} /> {s.label}</span>;
}

const KIND_COLOR: Record<string, string> = { node: '#c9ccd1', llm: 'var(--color-series-1)', db: 'var(--color-series-3)', human: 'var(--color-series-2)' };

function Waterfall({ spans, total }: { spans: Span[]; total: number }) {
  const end = Math.max(total, ...spans.map(s => s.started_ms + s.duration_ms), 1);
  const rows = [...spans].sort((a, b) => a.started_ms - b.started_ms);
  return (
    <div className="space-y-1">
      {rows.map(s => (
        <div key={s.seq} className="grid grid-cols-[150px_1fr_110px] items-center gap-3 text-[12px]" title={JSON.stringify(s.detail)}>
          <span className={`truncate font-mono ${s.status === 'error' ? 'text-bad' : 'text-ink-2'}`}>{s.name}</span>
          <div className="relative h-4 rounded-sm bg-paper">
            <div className="absolute top-0.5 h-3 rounded-[3px]"
              style={{ left: `${(s.started_ms / end) * 100}%`, width: `max(3px, ${(s.duration_ms / end) * 100}%)`, background: s.status === 'error' ? 'var(--color-bad)' : KIND_COLOR[s.kind] }} />
          </div>
          <span className="text-right font-mono text-ink-3">
            {fmt.ms(s.duration_ms)}{s.kind === 'llm' && s.input_tokens != null ? ` · ${fmt.int((s.input_tokens ?? 0) + (s.output_tokens ?? 0))}t` : ''}
          </span>
        </div>
      ))}
      <div className="flex gap-3 pt-1 text-[11px] text-ink-3">
        {Object.entries({ node: 'graph node', llm: 'LLM call', db: 'SQL', human: 'human' }).map(([k, label]) => (
          <span key={k} className="inline-flex items-center gap-1"><span className="inline-block size-2 rounded-sm" style={{ background: KIND_COLOR[k] }} />{label}</span>
        ))}
      </div>
    </div>
  );
}

export function TracesView() {
  const [data, setData] = useState<{ runs: RunRow[]; stats: Stats } | null>(null);
  const [open, setOpen] = useState<(RunRow & { spans: Span[] }) | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => { getJSON<{ runs: RunRow[]; stats: Stats }>('/api/runs?limit=100').then(setData, e => setErr(String(e))); }, []);
  useEffect(load, [load]);
  const st = data?.stats;

  return (
    <div className="scroll-thin h-full overflow-y-auto">
      <div className="mx-auto max-w-6xl space-y-5 px-6 py-8">
        <header className="flex items-end justify-between">
          <div>
            <h1 className="m-0 text-xl font-semibold">Traces</h1>
            <p className="m-0 mt-1 text-[13px] text-ink-2">Every run: graph steps, LLM calls, SQL, tokens, cost and user feedback. Also exported to Prometheus at /metrics.</p>
          </div>
          <button onClick={load} className="inline-flex items-center gap-1 rounded-md border border-line-2 bg-surface px-2.5 py-1.5 text-[12.5px] hover:border-ink-3"><RefreshCw size={13} /> Refresh</button>
        </header>
        {err && <div className="text-bad">{err}</div>}
        {st && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <Stat label="Runs" value={fmt.int(st.runs)} />
            <Stat label="Answered" value={fmt.pct(st.success_rate)} />
            <Stat label="Needed self-repair" value={fmt.pct(st.repair_rate)} />
            <Stat label="Latency p95" value={fmt.ms(st.p95_ms)} hint={`mean ${fmt.ms(st.avg_ms)}`} />
            <Stat label="LLM spend" value={fmt.usd(st.cost_usd)} hint={`${fmt.int((st.input_tokens ?? 0) + (st.output_tokens ?? 0))} tokens`} />
            <Stat label="Feedback" value={<span className="inline-flex items-center gap-3"><span className="inline-flex items-center gap-1"><ThumbsUp size={15} />{st.thumbs_up}</span><span className="inline-flex items-center gap-1"><ThumbsDown size={15} />{st.thumbs_down}</span></span>} />
          </div>
        )}

        <div className="grid gap-4 lg:grid-cols-[1fr_440px]">
          <div className="overflow-hidden rounded-lg border border-line bg-surface">
            <table className="w-full border-collapse text-[13px]">
              <thead className="bg-[#fbfbf9] text-left text-ink-3">
                <tr>
                  <th className="px-3 py-2 font-medium">Question</th><th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 text-right font-medium">Latency</th><th className="px-3 py-2 text-right font-medium">Cost</th>
                </tr>
              </thead>
              <tbody>
                {data?.runs.map(r => (
                  <tr key={r.run_id} onClick={() => getJSON<RunRow & { spans: Span[] }>(`/api/runs/${r.run_id}`).then(setOpen)}
                    className={`cursor-pointer border-t border-line hover:bg-paper ${open?.run_id === r.run_id ? 'bg-accent-soft/60' : ''}`}>
                    <td className="max-w-0 truncate px-3 py-2">{r.question}</td>
                    <td className="whitespace-nowrap px-3 py-2"><StatusLabel status={r.status} /></td>
                    <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-ink-2">{fmt.ms(r.total_ms)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-ink-2">{fmt.usd(r.cost_usd)}</td>
                  </tr>
                ))}
                {data && !data.runs.length && <tr><td colSpan={4} className="px-3 py-8 text-center text-ink-3">No runs yet. Ask a question first.</td></tr>}
              </tbody>
            </table>
          </div>

          <aside className="rounded-lg border border-line bg-surface p-4">
            {!open ? <div className="py-10 text-center text-[13px] text-ink-3">Select a run to see its trace.</div> : (
              <div className="space-y-3">
                <div className="text-[14px] font-medium">{open.question}</div>
                <div className="flex flex-wrap gap-1.5">
                  <StatusLabel status={open.status} />
                  <Pill>{open.model}</Pill><Pill>{fmt.ms(open.total_ms)}</Pill>
                  <Pill>{fmt.int(open.input_tokens)} in / {fmt.int(open.output_tokens)} out</Pill>
                  {open.attempts > 1 && <Pill tone="warn">{open.attempts} attempts</Pill>}
                </div>
                <Waterfall spans={open.spans} total={open.total_ms} />
                {open.error && <div className="text-[12.5px] text-bad">{open.error}</div>}
                {open.sql && <SqlBlock sql={open.sql} />}
              </div>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}
