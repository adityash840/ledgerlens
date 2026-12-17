import { Lock } from 'lucide-react';
import { useEffect, useState } from 'react';
import { getJSON } from '../api';

type Schema = {
  tables: { name: string; description: string; columns: { name: string; description: string; pii: boolean }[] }[];
  metrics: { name: string; definition: string; synonyms: string[] }[];
};

export function SchemaView() {
  const [s, setS] = useState<Schema | null>(null);
  useEffect(() => { void getJSON<Schema>('/api/schema').then(setS); }, []);
  return (
    <div className="scroll-thin h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-6 px-6 py-8">
        <header>
          <h1 className="m-0 text-xl font-semibold">Semantic layer</h1>
          <p className="m-0 mt-1 text-[13px] text-ink-2">What the agent retrieves from: table meanings, join keys and the business definitions of metrics. PII columns are locked by the SQL guardrail.</p>
        </header>
        <section>
          <h2 className="m-0 mb-2 text-[14px] font-medium">Metrics</h2>
          <div className="grid gap-2 md:grid-cols-2">
            {s?.metrics.map(m => (
              <div key={m.name} className="rounded-lg border border-line bg-surface p-3">
                <div className="font-mono text-[13px] text-accent">{m.name}</div>
                <div className="mt-1 text-[12.5px] leading-relaxed text-ink-2">{m.definition}</div>
                <div className="mt-1 text-[11.5px] text-ink-3">aka {m.synonyms.join(', ')}</div>
              </div>
            ))}
          </div>
        </section>
        <section>
          <h2 className="m-0 mb-2 text-[14px] font-medium">Tables</h2>
          <div className="grid gap-3 md:grid-cols-2">
            {s?.tables.map(t => (
              <details key={t.name} className="rounded-lg border border-line bg-surface p-3">
                <summary className="cursor-pointer">
                  <span className="font-mono text-[13px] font-medium">{t.name}</span>
                  <div className="mt-1 text-[12.5px] text-ink-2">{t.description}</div>
                </summary>
                <ul className="m-0 mt-2 list-none space-y-1 p-0">
                  {t.columns.map(c => (
                    <li key={c.name} className="text-[12.5px]">
                      <span className="font-mono text-ink">{c.name}</span>{' '}
                      {c.pii && <span className="inline-flex items-center gap-0.5 rounded bg-bad-soft px-1 text-[10.5px] text-bad"><Lock size={10} /> PII</span>}{' '}
                      <span className="text-ink-3">{c.description}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
