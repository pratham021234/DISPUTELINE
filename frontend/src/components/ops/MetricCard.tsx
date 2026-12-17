import type { LucideIcon } from 'lucide-react';

export type MetricTone = 'neutral' | 'info' | 'warning' | 'danger' | 'success';

export interface MetricCardProps {
  label: string;
  value: number;
  icon: LucideIcon;
  definition?: string;
  tone?: MetricTone;
  sublabel?: string;
}

const TONE_STYLES: Record<MetricTone, { badge: string; value: string }> = {
  neutral: {
    badge: 'bg-slate-100 text-slate-700',
    value: 'text-slate-900',
  },
  info: {
    badge: 'bg-sky-50 text-sky-700',
    value: 'text-slate-900',
  },
  success: {
    badge: 'bg-emerald-50 text-emerald-700',
    value: 'text-emerald-950',
  },
  warning: {
    badge: 'bg-amber-50 text-amber-700',
    value: 'text-amber-950',
  },
  danger: {
    badge: 'bg-rose-50 text-rose-700',
    value: 'text-rose-900',
  },
};

export function MetricCard({
  label,
  value,
  icon: Icon,
  definition,
  tone = 'neutral',
  sublabel,
}: MetricCardProps) {
  const styles = TONE_STYLES[tone];

  return (
    <article
      className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      title={definition}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-xs font-medium uppercase tracking-wide text-slate-500">
          {label}
        </h3>
        <span
          className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md ${styles.badge}`}
          aria-hidden="true"
        >
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <div className="mt-3">
        <p className={`font-mono text-2xl font-semibold tabular-nums ${styles.value}`}>
          {value.toLocaleString()}
        </p>
        {sublabel ? (
          <p className="mt-1 text-xs text-slate-500">{sublabel}</p>
        ) : null}
      </div>
    </article>
  );
}
