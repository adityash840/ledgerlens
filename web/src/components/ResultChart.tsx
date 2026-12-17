import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { cell, compactINR, type Chart, type Result } from '../api';

// Validated categorical order (slot 1..3). Color follows the series, never its rank.
const SERIES = ['var(--color-series-1)', 'var(--color-series-2)', 'var(--color-series-3)'];
const GRID = '#ecece7';
const TICK = { fill: '#7b818b', fontSize: 11, fontFamily: 'IBM Plex Mono' };

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-sm">
      <div className="mb-1 font-medium text-ink">{label}</div>
      {payload.map(p => (
        <div key={p.name} className="flex items-center gap-2 text-ink-2">
          <span className="inline-block size-2 rounded-sm" style={{ background: p.color }} />
          <span>{p.name}</span>
          <span className="ml-auto pl-3 font-mono text-ink">{cell(p.value)}</span>
        </div>
      ))}
    </div>
  );
}

export function ResultChart({ chart, result }: { chart: Chart; result: Result }) {
  if (chart.type === 'none' || !chart.x || !chart.y.length || result.rows.length < 2) return null;
  const xi = result.columns.indexOf(chart.x);
  const ys = chart.y.slice(0, 3).filter(y => result.columns.includes(y));
  if (xi < 0 || !ys.length) return null;
  const data = result.rows.slice(0, 60).map(r => {
    const o: Record<string, string | number> = { [chart.x!]: String(r[xi]) };
    for (const y of ys) o[y] = Number(r[result.columns.indexOf(y)]) || 0;
    return o;
  });
  const multi = ys.length > 1;
  // Pie charts read poorly; categories go to bars. Many categories read better as horizontal bars.
  const kind = chart.type === 'line' ? 'line' : 'bar';
  const horizontal = kind === 'bar' && data.length > 8;
  const height = horizontal ? Math.min(560, 28 * data.length + 40) : 260;

  return (
    <figure className="m-0">
      {chart.title && <figcaption className="mb-2 text-xs font-medium text-ink-2">{chart.title}</figcaption>}
      <div style={{ height }} role="img" aria-label={`${kind} chart of ${ys.join(', ')} by ${chart.x}`}>
        <ResponsiveContainer width="100%" height="100%">
          {kind === 'line' ? (
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
              <CartesianGrid vertical={false} stroke={GRID} />
              <XAxis dataKey={chart.x} tick={TICK} tickLine={false} axisLine={{ stroke: GRID }} minTickGap={16} />
              <YAxis tick={TICK} tickLine={false} axisLine={false} tickFormatter={compactINR} width={56} />
              <Tooltip content={<ChartTooltip />} cursor={{ stroke: '#b9bcc2', strokeDasharray: '3 3' }} />
              {multi && <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />}
              {ys.map((y, i) => (
                <Line key={y} type="monotone" dataKey={y} stroke={SERIES[i]} strokeWidth={2} dot={false}
                  activeDot={{ r: 4.5, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
              ))}
            </LineChart>
          ) : (
            <BarChart data={data} layout={horizontal ? 'vertical' : 'horizontal'} barGap={2} barCategoryGap="22%"
              margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
              <CartesianGrid vertical={horizontal} horizontal={!horizontal} stroke={GRID} />
              {horizontal ? (
                <>
                  <XAxis type="number" tick={TICK} tickLine={false} axisLine={false} tickFormatter={compactINR} />
                  <YAxis type="category" dataKey={chart.x} tick={TICK} tickLine={false} axisLine={{ stroke: GRID }} width={150} />
                </>
              ) : (
                <>
                  <XAxis dataKey={chart.x} tick={TICK} tickLine={false} axisLine={{ stroke: GRID }} interval={0} minTickGap={4} />
                  <YAxis tick={TICK} tickLine={false} axisLine={false} tickFormatter={compactINR} width={56} />
                </>
              )}
              <Tooltip content={<ChartTooltip />} cursor={{ fill: 'rgba(21,23,27,0.04)' }} />
              {multi && <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />}
              {ys.map((y, i) => (
                <Bar key={y} dataKey={y} fill={SERIES[i]} maxBarSize={28} isAnimationActive={false}
                  radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
