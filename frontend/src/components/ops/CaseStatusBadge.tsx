import { ShieldCheck } from 'lucide-react';
import { formatEnumLabel } from '../../utils/formatters';

const CASE_STATUS_CLASSES: Record<string, string> = {
  SUBMITTED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  OPEN: 'border-sky-200 bg-sky-50 text-sky-800',
};

export function CaseStatusBadge({ status }: { status: string }) {
  const normalized = status.toUpperCase();
  const tone =
    CASE_STATUS_CLASSES[normalized] ?? 'border-slate-200 bg-slate-100 text-slate-800';
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${tone}`}
    >
      {formatEnumLabel(normalized)}
    </span>
  );
}

export function SimulatedCaseBadge({ isSimulated }: { isSimulated: boolean }) {
  if (!isSimulated) {
    return null;
  }
  return (
    <span
      className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-900"
      title="Simulated intake record persisted in local SQLite only"
    >
      <ShieldCheck className="h-3 w-3 shrink-0 text-amber-700" aria-hidden="true" />
      Simulated
    </span>
  );
}
