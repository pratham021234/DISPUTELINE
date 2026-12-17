import { Info } from 'lucide-react';

export interface SimulationNoticeBannerProps {
  notice?: string;
  compact?: boolean;
}

const DEFAULT_SIMULATION_NOTICE =
  'Simulation Mode: Data reflects synthetic banking dispute records in local SQLite. No real banks or payment rails are connected.';

export function SimulationNoticeBanner({
  notice,
  compact = false,
}: SimulationNoticeBannerProps) {
  if (compact) {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900"
        title={notice ?? DEFAULT_SIMULATION_NOTICE}
      >
        <span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />
        Simulation Environment
      </span>
    );
  }

  return (
    <div
      role="note"
      aria-label="Simulation environment notice"
      className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-xs text-amber-950"
    >
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
      <p className="leading-relaxed">{notice ?? DEFAULT_SIMULATION_NOTICE}</p>
    </div>
  );
}
