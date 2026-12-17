import { Check, Copy } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { cell, type Result } from '../api';

export function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'accent' | 'bad' | 'good' | 'warn' }) {
  const tones = {
    neutral: 'bg-paper text-ink-2 border-line',
    accent: 'bg-accent-soft text-accent border-transparent',
    bad: 'bg-bad-soft text-bad border-transparent',
    good: 'bg-[#e8f7ea] text-good-ink border-transparent',
    warn: 'bg-[#fff6df] text-warn-ink border-transparent',
  };
  return <span className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11px] ${tones[tone]}`}>{children}</span>;
}

export function SqlBlock({ sql }: { sql: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative">
      <pre className="scroll-thin m-0 max-h-72 overflow-auto rounded-md border border-line bg-[#fbfbf9] p-3 font-mono text-[12.5px] leading-relaxed text-ink">
        <code>{sql}</code>
      </pre>
      <button
        onClick={() => { void navigator.clipboard.writeText(sql); setCopied(true); setTimeout(() => setCopied(false), 1200); }}
        className="absolute right-2 top-2 rounded border border-line bg-surface p-1 text-ink-3 opacity-0 transition group-hover:opacity-100 hover:text-ink"
        aria-label="Copy SQL">
        {copied ? <Check size={14} /> : <Copy size={14} />}
      </button>
    </div>
  );
}

export function ResultTable({ result }: { result: Result }) {
  const numeric = result.columns.map((_, j) => result.rows.slice(0, 20).every(r => r[j] === null || typeof r[j] === 'number'));
  return (
    <div className="scroll-thin max-h-80 overflow-auto rounded-md border border-line">
      <table className="w-full border-collapse text-[13px]">
        <thead className="sticky top-0 bg-[#fbfbf9]">
          <tr>
            {result.columns.map((c, j) => (
              <th key={c + j} className={`border-b border-line px-3 py-2 font-medium text-ink-2 ${numeric[j] ? 'text-right' : 'text-left'}`}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {result.rows.map((r, i) => (
            <tr key={i} className="odd:bg-surface even:bg-[#fafaf8]">
              {r.map((v, j) => (
                <td key={j} className={`whitespace-nowrap border-b border-line/60 px-3 py-1.5 ${numeric[j] ? 'text-right font-mono' : ''}`}>{cell(v)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="text-xs text-ink-3">{label}</div>
      <div className="mt-1 font-mono text-xl text-ink">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-ink-3">{hint}</div>}
    </div>
  );
}

/** Very small markdown: **bold**, `code`, line breaks. Model text is rendered as text, never as HTML. */
export function MiniMarkdown({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return (
    <p className="m-0 whitespace-pre-wrap leading-relaxed">
      {parts.map((p, i) =>
        p.startsWith('**') ? <strong key={i} className="font-semibold">{p.slice(2, -2)}</strong>
          : p.startsWith('`') ? <code key={i} className="rounded bg-paper px-1 font-mono text-[0.9em]">{p.slice(1, -1)}</code>
            : p)}
    </p>
  );
}
