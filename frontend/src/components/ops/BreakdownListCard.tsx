export interface BreakdownListCardProps {
  title: string;
  subtitle?: string;
  counts: Record<string, number>;
  emptyMessage?: string;
  accentClassName?: string;
}

const KNOWN_STATUS_TONES: Record<string, string> = {
  COMPLETED: 'bg-emerald-600',
  SUBMITTED: 'bg-emerald-600',
  CONFIRMED: 'bg-emerald-600',
  PENDING: 'bg-amber-500',
  PROCESSING: 'bg-sky-600',
  FAILED: 'bg-rose-600',
  CANCELLED: 'bg-slate-400',
  INVALIDATED: 'bg-orange-500',
  EXPIRED: 'bg-slate-500',
};

function formatStatusLabel(rawKey: string): string {
  return rawKey
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
    .join(' ');
}

export function BreakdownListCard({
  title,
  subtitle,
  counts,
  emptyMessage = 'No records recorded yet.',
  accentClassName = 'bg-slate-700',
}: BreakdownListCardProps) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const total = entries.reduce((sum, [, count]) => sum + count, 0);

  return (
    <section
      aria-label={title}
      className="flex flex-col rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <div className="mb-3 flex items-baseline justify-between gap-2 border-b border-slate-100 pb-2.5">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          {subtitle ? <p className="text-xs text-slate-500">{subtitle}</p> : null}
        </div>
        <span className="font-mono text-xs font-medium text-slate-500 tabular-nums">
          Total: {total.toLocaleString()}
        </span>
      </div>

      {entries.length === 0 ? (
        <p className="py-6 text-center text-xs text-slate-500">{emptyMessage}</p>
      ) : (
        <ul className="space-y-2.5">
          {entries.map(([key, count]) => {
            const pct = total > 0 ? Math.round((count / total) * 100) : 0;
            const barColor = KNOWN_STATUS_TONES[key] ?? accentClassName;
            return (
              <li key={key} className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-700" title={key}>
                    {formatStatusLabel(key)}
                  </span>
                  <span className="font-mono text-slate-700 tabular-nums">
                    {count.toLocaleString()}
                    {total > 0 ? (
                      <span className="ml-1.5 text-slate-400">({pct}%)</span>
                    ) : null}
                  </span>
                </div>
                <div
                  className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100"
                  role="progressbar"
                  aria-label={`${formatStatusLabel(key)} proportion`}
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className={`h-full rounded-full ${barColor}`}
                    style={{ width: `${count > 0 ? Math.max(pct, 3) : 0}%` }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
