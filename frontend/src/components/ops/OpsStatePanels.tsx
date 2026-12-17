import { AlertTriangle, LockKeyhole, RefreshCw, ServerOff, WifiOff } from 'lucide-react';
import { OpsApiError } from '../../api/opsClient';

export function OpsDashboardSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading operations dashboard" className="space-y-6">
      <span className="sr-only">Loading operations metrics from backend...</span>
      <div className="h-10 w-full animate-pulse rounded-lg bg-slate-200/70" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: 9 }).map((_, idx) => (
          <div
            key={idx}
            className="h-28 animate-pulse rounded-lg border border-slate-200 bg-white p-4"
          >
            <div className="h-3 w-1/2 rounded bg-slate-200" />
            <div className="mt-5 h-7 w-1/3 rounded bg-slate-200" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className="h-52 animate-pulse rounded-lg border border-slate-200 bg-white p-4"
          >
            <div className="h-4 w-1/3 rounded bg-slate-200" />
            <div className="mt-4 space-y-3">
              <div className="h-3 w-full rounded bg-slate-100" />
              <div className="h-3 w-5/6 rounded bg-slate-100" />
              <div className="h-3 w-2/3 rounded bg-slate-100" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export interface OpsErrorPanelProps {
  error: OpsApiError;
  onRetry?: () => void;
  onReauthenticate?: () => void;
}

export function OpsErrorPanel({
  error,
  onRetry,
  onReauthenticate,
}: OpsErrorPanelProps) {
  let title = 'Unable to load operations metrics';
  let Icon = AlertTriangle;
  let accent = 'border-rose-200 bg-rose-50 text-rose-950';
  let iconClass = 'text-rose-700';

  if (error.kind === 'unauthorized') {
    title = 'Operations authentication required';
    Icon = LockKeyhole;
  } else if (error.kind === 'not_configured') {
    title = 'Backend operations access not configured';
    Icon = ServerOff;
    accent = 'border-amber-200 bg-amber-50 text-amber-950';
    iconClass = 'text-amber-700';
  } else if (error.kind === 'unavailable') {
    title = 'Operations backend unavailable';
    Icon = ServerOff;
  } else if (error.kind === 'network') {
    title = 'Backend connection failed';
    Icon = WifiOff;
  }

  return (
    <div
      role="alert"
      className={`rounded-lg border p-5 shadow-sm ${accent}`}
    >
      <div className="flex items-start gap-3">
        <Icon className={`mt-0.5 h-5 w-5 shrink-0 ${iconClass}`} aria-hidden="true" />
        <div className="flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold">{title}</h2>
            <span className="rounded bg-white/80 px-2 py-0.5 font-mono text-xs text-slate-700">
              {error.code}
            </span>
          </div>
          <p className="text-sm leading-relaxed">{error.message}</p>
          <div className="flex flex-wrap gap-2 pt-1">
            {error.kind === 'unauthorized' && onReauthenticate ? (
              <button
                type="button"
                onClick={onReauthenticate}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
              >
                <LockKeyhole className="h-3.5 w-3.5" aria-hidden="true" />
                Sign in again
              </button>
            ) : null}
            {error.kind !== 'unauthorized' && onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry request
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
