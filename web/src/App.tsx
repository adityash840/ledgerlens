import { Activity, FlaskConical, MessageSquareText, TableProperties } from 'lucide-react';
import { useEffect, useState } from 'react';
import { getJSON, type Config } from './api';
import { AskView } from './components/AskView';
import { EvalsView } from './components/EvalsView';
import { SchemaView } from './components/SchemaView';
import { TracesView } from './components/TracesView';

const TABS = [
  { id: 'ask', label: 'Ask', icon: MessageSquareText },
  { id: 'traces', label: 'Traces', icon: Activity },
  { id: 'evals', label: 'Evals', icon: FlaskConical },
  { id: 'schema', label: 'Schema', icon: TableProperties },
] as const;
type Tab = (typeof TABS)[number]['id'];

export default function App() {
  const [tab, setTab] = useState<Tab>(() => (TABS.find(t => `#${t.id}` === location.hash)?.id ?? 'ask'));
  const [cfg, setCfg] = useState<Config | null>(null);
  useEffect(() => { void getJSON<Config>('/api/config').then(setCfg).catch(() => {}); }, []);
  useEffect(() => { history.replaceState(null, '', `#${tab}`); }, [tab]);

  return (
    <div className="grid h-full grid-cols-[220px_1fr] max-md:grid-cols-1 max-md:grid-rows-[auto_1fr]">
      <nav className="flex flex-col border-r border-line bg-surface px-3 py-4 max-md:flex-row max-md:items-center max-md:border-b max-md:border-r-0 max-md:py-2">
        <div className="mb-6 flex items-center gap-2 px-2 max-md:mb-0">
          <svg width="24" height="24" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="7" fill="#0f5f58" /><circle cx="14" cy="14" r="7" fill="none" stroke="white" strokeWidth="3" /><path d="M19 19l6 6" stroke="white" strokeWidth="3" strokeLinecap="round" /></svg>
          <span className="text-[15px] font-semibold tracking-tight">LedgerLens</span>
        </div>
        <div className="flex gap-0.5 md:flex-col">
          {TABS.map(t => {
            const Icon = t.icon;
            return (
              <button key={t.id} onClick={() => setTab(t.id)}
                className={`flex items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[13.5px] ${tab === t.id ? 'bg-accent-soft font-medium text-accent' : 'text-ink-2 hover:bg-paper hover:text-ink'}`}>
                <Icon size={15} /> <span className="max-md:hidden">{t.label}</span>
              </button>
            );
          })}
        </div>
        {cfg && (
          <div className="mt-auto space-y-1 px-2 font-mono text-[11px] leading-relaxed text-ink-3 max-md:hidden">
            <div>model · {cfg.model}</div>
            <div>warehouse · {cfg.dialect}</div>
            <div>embeddings · {cfg.embeddings.replace('BAAI/', '')}</div>
            <div>prompts · {cfg.prompt_version}</div>
          </div>
        )}
      </nav>
      <main className="min-h-0 overflow-hidden">
        {tab === 'ask' && <AskView />}
        {tab === 'traces' && <TracesView />}
        {tab === 'evals' && <EvalsView />}
        {tab === 'schema' && <SchemaView />}
      </main>
    </div>
  );
}
