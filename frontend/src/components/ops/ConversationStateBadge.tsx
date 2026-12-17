import { formatEnumLabel } from '../../utils/formatters';

const CONVERSATION_STATE_CLASSES: Record<string, string> = {
  COMPLETED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  CANCELLED: 'border-slate-300 bg-slate-100 text-slate-700',
  ERROR: 'border-rose-200 bg-rose-50 text-rose-800',
  CONFIRMATION: 'border-amber-200 bg-amber-50 text-amber-900',
  DRAFT_REVIEW: 'border-sky-200 bg-sky-50 text-sky-800',
  EXPLANATION_COLLECTION: 'border-indigo-200 bg-indigo-50 text-indigo-800',
  TRANSACTION_SELECTION: 'border-violet-200 bg-violet-50 text-violet-800',
  TRANSACTION_SEARCH: 'border-cyan-200 bg-cyan-50 text-cyan-800',
  ISSUE_COLLECTION: 'border-blue-200 bg-blue-50 text-blue-800',
  GREETING: 'border-slate-200 bg-white text-slate-700',
};

export function ConversationStateBadge({ state }: { state: string }) {
  const normalized = state.toUpperCase();
  const tone =
    CONVERSATION_STATE_CLASSES[normalized] ??
    'border-slate-200 bg-slate-100 text-slate-800';
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${tone}`}
    >
      {formatEnumLabel(normalized)}
    </span>
  );
}
