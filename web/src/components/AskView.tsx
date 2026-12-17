import { ArrowUp, RotateCcw, ShieldQuestion } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { getJSON, stream, type StreamEvent } from '../api';
import { applyEvent, Turn, type TurnT } from './Turn';

export function AskView() {
  const [turns, setTurns] = useState<TurnT[]>([]);
  const [input, setInput] = useState('');
  const [review, setReview] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const bottom = useRef<HTMLDivElement>(null);
  const busy = turns.some(t => t.streaming);
  const threadId = turns.findLast(t => t.threadId)?.threadId;

  useEffect(() => { void getJSON<string[]>('/api/suggestions').then(setSuggestions).catch(() => {}); }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [turns]);

  const update = (id: string) => (e: StreamEvent) => setTurns(ts => ts.map(t => (t.id === id ? applyEvent(t, e) : t)));
  const fail = (id: string) => (err: Error) => setTurns(ts => ts.map(t => (t.id === id ? { ...t, streaming: false, error: err.message } : t)));

  function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const id = crypto.randomUUID();
    setTurns(ts => [...ts, { id, question: q, steps: [], streaming: true }]);
    setInput('');
    stream('/api/ask', { question: q, thread_id: threadId, require_approval: review }, update(id)).catch(fail(id));
  }

  function resume(t: TurnT, decision: { action: string; sql?: string }) {
    if (!t.threadId) return;
    setTurns(ts => ts.map(x => (x.id === t.id ? { ...x, streaming: true, approval: null, final: undefined } : x)));
    stream(`/api/threads/${t.threadId}/resume`, decision, e => { if (e.type !== 'run') update(t.id)(e); }).catch(fail(t.id));
  }

  return (
    <div className="flex h-full flex-col">
      <div className="scroll-thin flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 px-5 py-8">
          {turns.length === 0 && (
            <div className="pt-10">
              <h1 className="m-0 text-[28px] font-semibold tracking-tight text-ink">Ask your ERP data anything.</h1>
              <p className="mt-2 max-w-xl text-[15px] leading-relaxed text-ink-2">
                Sales, receivables, inventory and procurement for an Indian electronics distributor, 2024–2025.
                LedgerLens writes the SQL, checks it against guardrails, runs it read-only and explains the result.
              </p>
              <div className="mt-6 grid gap-2 sm:grid-cols-2">
                {suggestions.map(s => (
                  <button key={s} onClick={() => ask(s)}
                    className="rounded-lg border border-line bg-surface px-3.5 py-3 text-left text-[13.5px] text-ink-2 transition hover:border-accent hover:text-ink">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {turns.map(t => <Turn key={t.id} t={t} onResume={d => resume(t, d)} onAsk={ask} />)}
          <div ref={bottom} />
        </div>
      </div>

      <div className="border-t border-line bg-paper/90 backdrop-blur">
        <form className="mx-auto max-w-3xl px-5 py-3" onSubmit={e => { e.preventDefault(); ask(input); }}>
          <div className="flex items-end gap-2 rounded-xl border border-line-2 bg-surface p-2 focus-within:border-accent">
            <textarea value={input} onChange={e => setInput(e.target.value)} rows={1} maxLength={1000}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input); } }}
              placeholder={threadId ? 'Ask a follow-up…' : 'e.g. Which customers have the most overdue invoices?'}
              className="max-h-40 flex-1 resize-none bg-transparent px-2 py-1.5 text-[14.5px] outline-none placeholder:text-ink-3" />
            <button type="submit" disabled={busy || !input.trim()} aria-label="Ask"
              className="rounded-lg bg-accent p-2 text-white transition hover:bg-accent-2 disabled:bg-line-2">
              <ArrowUp size={16} />
            </button>
          </div>
          <div className="mt-2 flex items-center gap-4 text-[12px] text-ink-3">
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input type="checkbox" checked={review} onChange={e => setReview(e.target.checked)} className="accent-[#0f5f58]" />
              <ShieldQuestion size={13} /> Review SQL before it runs
            </label>
            {turns.length > 0 && (
              <button type="button" onClick={() => setTurns([])} disabled={busy} className="inline-flex items-center gap-1 hover:text-ink">
                <RotateCcw size={12} /> New conversation
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
