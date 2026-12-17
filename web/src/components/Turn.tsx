import { AlertTriangle, BarChart3, Check, CircleSlash, Database, Pencil, Search, ShieldCheck, Sparkles, Table2, ThumbsDown, ThumbsUp, X } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { fmt, postJSON, type AnswerT, type Final, type Plan, type Result, type StreamEvent } from '../api';
import { ResultChart } from './ResultChart';
import { MiniMarkdown, Pill, ResultTable, SqlBlock } from './ui';

export type Step = { node: string; data: Record<string, unknown> };
export type TurnT = {
  id: string; question: string; threadId?: string; runId?: string; steps: Step[]; streaming: boolean;
  approval?: { sql: string; tables: string[]; reasoning: string | null } | null;
  final?: Final; error?: string;
};

/** Fold one stream event into a turn. */
export function applyEvent(t: TurnT, e: StreamEvent): TurnT {
  switch (e.type) {
    case 'run': return { ...t, runId: e.data.run_id, threadId: e.data.thread_id };
    case 'step': return { ...t, steps: [...t.steps, { node: e.node, data: e.data }] };
    case 'approval_required': return { ...t, approval: e.data };
    case 'final': return { ...t, final: e.data, streaming: false };
    case 'error': return { ...t, error: e.data.message, streaming: false };
  }
}

const latest = <T,>(steps: Step[], node: string, key: string): T | undefined => {
  for (let i = steps.length - 1; i >= 0; i--) if (steps[i].node === node && steps[i].data[key] != null) return steps[i].data[key] as T;
  return undefined;
};

function StepLine({ icon, tone = 'ok', children }: { icon: ReactNode; tone?: 'ok' | 'bad' | 'warn' | 'live'; children: ReactNode }) {
  const color = { ok: 'text-ink-3', bad: 'text-bad', warn: 'text-warn-ink', live: 'text-accent' }[tone];
  return (
    <li className="flex items-start gap-2 py-0.5 text-[13px] text-ink-2">
      <span className={`mt-0.5 shrink-0 ${color}`}>{icon}</span>
      <span className="min-w-0">{children}</span>
    </li>
  );
}

function Timeline({ steps, streaming }: { steps: Step[]; streaming: boolean }) {
  let attempt = 0;
  const items: ReactNode[] = [];
  steps.forEach((s, i) => {
    const d = s.data;
    if (s.node === 'guard_input') {
      items.push(d.status === 'blocked'
        ? <StepLine key={i} icon={<CircleSlash size={14} />} tone="bad">Input guardrail stopped this question</StepLine>
        : <StepLine key={i} icon={<ShieldCheck size={14} />}>Question passed the input guardrail</StepLine>);
    } else if (s.node === 'retrieve') {
      const r = d.retrieved as { tables: string[]; metrics: string[] } | undefined;
      items.push(
        <StepLine key={i} icon={<Search size={14} />}>
          Retrieved {r?.tables.length ?? 0} tables{r?.metrics.length ? ` and ${r.metrics.length} metric definitions` : ''}{' '}
          <span className="inline-flex flex-wrap gap-1 align-middle">{r?.tables.map(t => <Pill key={t}>{t}</Pill>)}</span>
        </StepLine>);
    } else if (s.node === 'generate_sql' && d.sql !== undefined) {
      attempt += 1;
      items.push(<StepLine key={i} icon={<Sparkles size={14} />}>{attempt === 1 ? 'Wrote the SQL' : `Rewrote the SQL (attempt ${attempt})`}</StepLine>);
    } else if (s.node === 'check_sql') {
      items.push(d.error
        ? <StepLine key={i} icon={<AlertTriangle size={14} />} tone="warn">{String(d.error)}</StepLine>
        : <StepLine key={i} icon={<ShieldCheck size={14} />}>SQL guardrail passed: read-only, allowed tables, no PII</StepLine>);
    } else if (s.node === 'execute') {
      const r = d.result as Result | undefined;
      items.push(d.error
        ? <StepLine key={i} icon={<AlertTriangle size={14} />} tone="warn">{String(d.error)}</StepLine>
        : <StepLine key={i} icon={<Database size={14} />}>Ran the query: {fmt.int(r?.row_count)} rows in {fmt.ms(r?.elapsed_ms)}{r?.truncated ? ' (truncated)' : ''}</StepLine>);
    }
  });
  if (streaming) items.push(<StepLine key="live" icon={<span className="dot-pulse inline-block size-2 rounded-full bg-accent" />} tone="live">Working…</StepLine>);
  return <ul className="m-0 list-none p-0">{items}</ul>;
}

function Approval({ t, onResume }: { t: TurnT; onResume: (decision: { action: string; sql?: string }) => void }) {
  const [editing, setEditing] = useState(false);
  const [sql, setSql] = useState(t.approval?.sql ?? '');
  if (!t.approval) return null;
  return (
    <div className="rounded-lg border border-warn/60 bg-[#fffaf0] p-3">
      <div className="mb-2 flex items-center gap-2 text-[13px] font-medium text-warn-ink"><AlertTriangle size={14} /> Review this query before it runs</div>
      {t.approval.reasoning && <p className="m-0 mb-2 text-[13px] text-ink-2">{t.approval.reasoning}</p>}
      {editing
        ? <textarea value={sql} onChange={e => setSql(e.target.value)} rows={8}
            className="w-full rounded-md border border-line-2 bg-surface p-2 font-mono text-[12.5px] outline-none focus:border-accent" />
        : <SqlBlock sql={t.approval.sql} />}
      <div className="mt-2 flex gap-2">
        <button onClick={() => onResume(editing ? { action: 'edit', sql } : { action: 'approve' })}
          className="inline-flex items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-2">
          <Check size={14} /> {editing ? 'Run edited SQL' : 'Approve and run'}
        </button>
        {!editing && <button onClick={() => setEditing(true)} className="inline-flex items-center gap-1 rounded-md border border-line-2 bg-surface px-3 py-1.5 text-[13px] hover:border-ink-3"><Pencil size={14} /> Edit</button>}
        <button onClick={() => onResume({ action: 'reject' })} className="inline-flex items-center gap-1 rounded-md border border-line-2 bg-surface px-3 py-1.5 text-[13px] hover:border-ink-3"><X size={14} /> Reject</button>
      </div>
    </div>
  );
}

function Feedback({ runId }: { runId: string }) {
  const [rating, setRating] = useState<number | null>(null);
  const send = (r: 1 | -1) => { setRating(r); void postJSON(`/api/runs/${runId}/feedback`, { rating: r }).catch(() => setRating(null)); };
  return (
    <span className="inline-flex gap-1">
      <button aria-label="Good answer" onClick={() => send(1)} className={`rounded p-1 hover:bg-paper ${rating === 1 ? 'text-good-ink' : 'text-ink-3'}`}><ThumbsUp size={14} /></button>
      <button aria-label="Bad answer" onClick={() => send(-1)} className={`rounded p-1 hover:bg-paper ${rating === -1 ? 'text-bad' : 'text-ink-3'}`}><ThumbsDown size={14} /></button>
    </span>
  );
}

export function Turn({ t, onResume, onAsk }: { t: TurnT; onResume: (d: { action: string; sql?: string }) => void; onAsk: (q: string) => void }) {
  const [view, setView] = useState<'chart' | 'table'>('chart');
  const result = latest<Result>(t.steps, 'execute', 'result');
  const plan = (latest<Plan>(t.steps, 'generate_sql', 'plan'));
  const sql = t.final?.sql ?? latest<string>(t.steps, 'check_sql', 'sql');
  const answer: AnswerT | null | undefined = t.final?.answer ?? latest<AnswerT>(t.steps, 'answer', 'answer');
  const status = t.final?.status;
  const hasChart = !!(answer && answer.chart.type !== 'none' && result && result.rows.length > 1);

  return (
    <article className="space-y-3">
      <div className="flex justify-end">
        <div className="max-w-[80%] rounded-2xl rounded-br-md bg-ink px-4 py-2.5 text-[14.5px] text-white">{t.question}</div>
      </div>

      <div className="space-y-3 rounded-xl border border-line bg-surface p-4 shadow-[0_1px_0_rgba(0,0,0,0.02)]">
        <Timeline steps={t.steps} streaming={t.streaming} />
        {t.approval && status === 'awaiting_approval' && <Approval t={t} onResume={onResume} />}

        {answer && (
          <div className={`text-[14.5px] ${status === 'blocked' || status === 'failed' ? 'text-bad' : 'text-ink'}`}>
            <MiniMarkdown text={answer.answer} />
          </div>
        )}
        {plan?.assumptions?.length ? (
          <div className="text-[12.5px] text-ink-3">Assumed: {plan.assumptions.join('; ')}</div>
        ) : null}

        {result && result.rows.length > 0 && status !== 'awaiting_approval' && (
          <div className="space-y-2">
            {hasChart && (
              <div className="flex gap-1">
                {(['chart', 'table'] as const).map(v => (
                  <button key={v} onClick={() => setView(v)}
                    className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12px] ${view === v ? 'bg-accent-soft text-accent' : 'text-ink-3 hover:text-ink'}`}>
                    {v === 'chart' ? <BarChart3 size={13} /> : <Table2 size={13} />} {v === 'chart' ? 'Chart' : 'Table'}
                  </button>
                ))}
              </div>
            )}
            {hasChart && view === 'chart' ? <ResultChart chart={answer!.chart} result={result} /> : <ResultTable result={result} />}
          </div>
        )}

        {sql && status !== 'awaiting_approval' && (
          <details className="group">
            <summary className="cursor-pointer select-none text-[12.5px] text-ink-3 hover:text-ink">SQL{plan?.reasoning ? ' and reasoning' : ''}</summary>
            <div className="mt-2 space-y-2">
              {plan?.reasoning && <p className="m-0 text-[13px] text-ink-2">{plan.reasoning}</p>}
              <SqlBlock sql={sql} />
            </div>
          </details>
        )}

        {t.error && <div className="text-[13px] text-bad">{t.error}</div>}

        {answer?.follow_ups?.length ? (
          <div className="flex flex-wrap gap-1.5">
            {answer.follow_ups.map(q => (
              <button key={q} onClick={() => onAsk(q)} className="rounded-full border border-line-2 bg-surface px-3 py-1 text-[12.5px] text-ink-2 hover:border-accent hover:text-accent">{q}</button>
            ))}
          </div>
        ) : null}

        {t.final && t.final.status !== 'awaiting_approval' && (
          <footer className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-2 font-mono text-[11px] text-ink-3">
            <span>{fmt.ms(t.final.total_ms)}</span>
            <span>{t.final.llm_calls} LLM calls</span>
            <span>{fmt.int(t.final.input_tokens + t.final.output_tokens)} tokens</span>
            <span>{fmt.usd(t.final.cost_usd)}</span>
            {t.final.attempts > 1 && <span className="text-warn-ink">self-repaired ×{t.final.attempts - 1}</span>}
            <span className="truncate">{t.final.model}</span>
            <span className="ml-auto"><Feedback runId={t.final.run_id} /></span>
          </footer>
        )}
      </div>
    </article>
  );
}
