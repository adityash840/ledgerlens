import { CheckCircle2, XCircle } from 'lucide-react';
import { Fragment, useEffect, useState } from 'react';
import { fmt, getJSON } from '../api';
import { SqlBlock, Stat } from './ui';

type Mode = Record<string, number> & { misses: unknown[] };
type Case = { id: string; difficulty: string; category: string; question: string; passed: boolean; reason: string; sql: string | null; latency_ms: number; attempts: number };
type Report = {
  created_at: string; model: string; prompt_version: string; dialect: string;
  retrieval?: { embeddings: string; n: number; total_tables: number; modes: Record<string, Mode> };
  agent?: {
    execution_accuracy: number; guardrail_pass_rate: number; valid_sql_rate: number; first_try_rate: number; repaired_and_passed: number;
    by_difficulty: Record<string, { accuracy: number; n: number }>; latency_ms: { p50: number; p95: number };
    tokens: { input: number; output: number }; cost_usd: { total: number; per_question: number }; cases: Case[];
  };
};

function Bar({ value }: { value: number }) {
  return (
    <div className="h-2 w-full rounded-full bg-paper">
      <div className="h-2 rounded-full" style={{ width: `${value * 100}%`, background: 'var(--color-series-1)' }} />
    </div>
  );
}

export function EvalsView() {
  const [r, setR] = useState<Report | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { getJSON<Report>('/api/evals/latest').then(setR, e => setErr(String(e.message ?? e))); }, []);

  return (
    <div className="scroll-thin h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-6 px-6 py-8">
        <header>
          <h1 className="m-0 text-xl font-semibold">Evals</h1>
          <p className="m-0 mt-1 text-[13px] text-ink-2">
            Scored by <b>execution</b>: the agent's result set must match the gold query's result. Run with <code className="font-mono">python -m app.evals.run</code>.
          </p>
        </header>
        {err && <div className="rounded-lg border border-line bg-surface p-4 text-[13px] text-ink-2">{err}</div>}
        {r && (
          <>
            <div className="font-mono text-[12px] text-ink-3">{r.created_at} · {r.model} · prompts {r.prompt_version} · {r.dialect}</div>
            {r.agent && (
              <>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  <Stat label="Execution accuracy" value={fmt.pct(r.agent.execution_accuracy)} hint={`valid SQL ${fmt.pct(r.agent.valid_sql_rate)}`} />
                  <Stat label="Guardrail cases passed" value={fmt.pct(r.agent.guardrail_pass_rate)} />
                  <Stat label="Latency p50 / p95" value={`${fmt.ms(r.agent.latency_ms.p50)} / ${fmt.ms(r.agent.latency_ms.p95)}`} />
                  <Stat label="Cost per question" value={fmt.usd(r.agent.cost_usd.per_question)} hint={`first try ${fmt.pct(r.agent.first_try_rate)}, fixed by repair ${r.agent.repaired_and_passed}`} />
                </div>
                <section className="rounded-lg border border-line bg-surface p-4">
                  <h2 className="m-0 mb-3 text-[14px] font-medium">Accuracy by difficulty</h2>
                  <div className="space-y-2">
                    {Object.entries(r.agent.by_difficulty).map(([k, v]) => (
                      <div key={k} className="grid grid-cols-[90px_1fr_90px] items-center gap-3 text-[13px]">
                        <span className="text-ink-2">{k}</span><Bar value={v.accuracy} />
                        <span className="text-right font-mono">{fmt.pct(v.accuracy)} <span className="text-ink-3">n={v.n}</span></span>
                      </div>
                    ))}
                  </div>
                </section>
              </>
            )}
            {r.retrieval && (
              <section className="rounded-lg border border-line bg-surface p-4">
                <h2 className="m-0 text-[14px] font-medium">Schema retrieval</h2>
                <p className="m-0 mb-3 mt-1 text-[12.5px] text-ink-3">Share of the tables each gold query needs that the retriever ranks in its top k ({r.retrieval.n} questions, {r.retrieval.total_tables} tables, embeddings {r.retrieval.embeddings}).</p>
                <table className="w-full text-[13px]">
                  <thead className="text-left text-ink-3"><tr>{['Retriever', 'Recall@3', 'Recall@4', 'Recall@6', 'MRR', 'Context complete', 'Schema saved'].map(h => <th key={h} className="pb-2 font-medium">{h}</th>)}</tr></thead>
                  <tbody className="font-mono">
                    {Object.entries(r.retrieval.modes).map(([m, v]) => (
                      <tr key={m} className="border-t border-line">
                        <td className="py-1.5 font-sans">{m}</td><td>{fmt.pct(v['recall@3'])}</td><td>{fmt.pct(v['recall@4'])}</td><td>{fmt.pct(v['recall@6'])}</td>
                        <td>{v.mrr.toFixed(3)}</td><td>{fmt.pct(v.context_full_coverage)}</td><td>{fmt.pct(v.schema_reduction)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
            {r.agent && (
              <section className="overflow-hidden rounded-lg border border-line bg-surface">
                <table className="w-full border-collapse text-[13px]">
                  <tbody>
                    {r.agent.cases.map(c => (
                      <Fragment key={c.id}>
                        <tr onClick={() => setOpen(open === c.id ? null : c.id)} className="cursor-pointer border-b border-line hover:bg-paper">
                          <td className="w-8 py-2 pl-3">{c.passed ? <CheckCircle2 size={15} className="text-good-ink" aria-label="passed" /> : <XCircle size={15} className="text-bad" aria-label="failed" />}</td>
                          <td className="w-12 font-mono text-ink-3">{c.id}</td>
                          <td className="py-2">{c.question}</td>
                          <td className="w-24 text-ink-3">{c.difficulty}</td>
                          <td className="w-20 pr-3 text-right font-mono text-ink-3">{fmt.ms(c.latency_ms)}</td>
                        </tr>
                        {open === c.id && (
                          <tr className="border-b border-line bg-[#fbfbf9]"><td colSpan={5} className="space-y-2 px-4 py-3">
                            <div className="text-[12.5px] text-ink-2">{c.reason}</div>
                            {c.sql && <SqlBlock sql={c.sql} />}
                          </td></tr>
                        )}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
