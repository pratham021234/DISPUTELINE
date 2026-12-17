import { Clock } from 'lucide-react';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';

export interface OpsComingSoonPageProps {
  sectionTitle: string;
  endpointPath: string;
  description: string;
}

export function OpsComingSoonPage({
  sectionTitle,
  endpointPath,
  description,
}: OpsComingSoonPageProps) {
  return (
    <div className="space-y-4">
      <SimulationNoticeBanner />
      <section
        aria-label={`${sectionTitle} coming soon`}
        className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-700">
            <Clock className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">
                {sectionTitle}
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                Planned in Subsequent Milestone
              </span>
            </div>
            <p className="max-w-2xl text-sm leading-relaxed text-slate-600">
              {description}
            </p>
            <p className="text-xs text-slate-500">
              Backend read-only endpoint ready:{' '}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-800">
                GET {endpointPath}
              </code>
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
