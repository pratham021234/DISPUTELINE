import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  Activity,
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Clock,
  FilterX,
  Inbox,
  ShieldCheck,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import {
  PERSISTED_EVENT_TYPES,
  type OpsEventItem,
  type OpsGlobalEventListParams,
  type OpsGlobalEventListResponse,
} from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { MetricCard } from '../components/ops/MetricCard';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatEnumLabel,
  formatTimestamp,
  truncateReference,
} from '../utils/formatters';

const EVENT_STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'SUCCESS', label: 'Success' },
  { value: 'FAILED', label: 'Failed' },
] as const;

const PAGE_SIZE_OPTIONS = [25, 50, 100, 200] as const;

export interface OpsActivityPageProps {
  fetchEvents?: (
    apiKey: string,
    params?: OpsGlobalEventListParams,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsGlobalEventListResponse>;
  onUnauthorized?: (message: string) => void;
}

function EventStatusBadge({ status }: { status: string }) {
  const isFailed = status === 'FAILED';
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${
        isFailed
          ? 'border-rose-200 bg-rose-50 text-rose-800'
          : 'border-emerald-200 bg-emerald-50 text-emerald-800'
      }`}
    >
      {formatEnumLabel(status)}
    </span>
  );
}

function ActivityTimelineSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading agent activity"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <span className="sr-only">
        Loading persisted agent and workflow events across conversations...
      </span>
      {Array.from({ length: 6 }).map((_, idx) => (
        <div
          key={idx}
          className="space-y-2 rounded-md border border-slate-100 p-3"
        >
          <div className="flex items-center justify-between gap-4">
            <div className="h-4 w-48 animate-pulse rounded bg-slate-200" />
            <div className="h-3.5 w-32 animate-pulse rounded bg-slate-200" />
          </div>
          <div className="h-3.5 w-3/4 animate-pulse rounded bg-slate-100" />
        </div>
      ))}
    </div>
  );
}

export function OpsActivityPage({
  fetchEvents = opsApiClient.listEvents,
  onUnauthorized,
}: OpsActivityPageProps) {
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();

  const [data, setData] = useState<OpsGlobalEventListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  const [limit, setLimit] = useState<number>(100);
  const [offset, setOffset] = useState<number>(0);

  const [eventTypeFilter, setEventTypeFilter] = useState<string>('');
  const [eventStatusFilter, setEventStatusFilter] = useState<string>('');
  const [createdFrom, setCreatedFrom] = useState<string>('');
  const [createdTo, setCreatedTo] = useState<string>('');
  const [conversationIdInput, setConversationIdInput] = useState<string>('');
  const [appliedConversationId, setAppliedConversationId] = useState<
    number | undefined
  >(undefined);
  const [conversationIdError, setConversationIdError] = useState<string | null>(
    null,
  );
  const [expandedEventId, setExpandedEventId] = useState<number | null>(null);

  const dateRangeInvalid = Boolean(
    createdFrom && createdTo && createdFrom > createdTo,
  );

  const handleAuthFailure = useCallback(
    (err: OpsApiError) => {
      if (onUnauthorized) {
        onUnauthorized(err.message);
      } else {
        logout(err.message);
      }
    },
    [logout, onUnauthorized],
  );

  const loadEvents = useCallback(
    async (mode: 'initial' | 'update', signal?: AbortSignal) => {
      if (!apiKey) {
        setError(
          new OpsApiError(
            'unauthorized',
            401,
            'OPS_UNAUTHORIZED',
            'Operations authorization required.',
          ),
        );
        setLoading(false);
        setFetching(false);
        return;
      }

      if (dateRangeInvalid) {
        setError(
          new OpsApiError(
            'validation',
            422,
            'INVALID_OPS_QUERY',
            'Start date ("Created from") must not be after end date ("Created to").',
          ),
        );
        setLoading(false);
        setFetching(false);
        return;
      }

      if (mode === 'initial' && data === null) {
        setLoading(true);
      } else {
        setFetching(true);
      }
      setError(null);

      try {
        const result = await fetchEvents(
          apiKey,
          {
            limit,
            offset,
            event_type: eventTypeFilter || undefined,
            event_status: eventStatusFilter || undefined,
            conversation_id: appliedConversationId,
            created_from: createdFrom || undefined,
            created_to: createdTo || undefined,
          },
          { signal },
        );
        if (signal?.aborted) {
          return;
        }
        setData(result);
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === 'AbortError') {
          return;
        }
        const normalized =
          err instanceof OpsApiError
            ? err
            : new OpsApiError(
                'http',
                null,
                'UNKNOWN_ERROR',
                'Unexpected error loading agent activity.',
              );
        if (normalized.kind === 'unauthorized') {
          handleAuthFailure(normalized);
          return;
        }
        setError(normalized);
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setFetching(false);
        }
      }
    },
    [
      apiKey,
      appliedConversationId,
      createdFrom,
      createdTo,
      data,
      dateRangeInvalid,
      eventStatusFilter,
      eventTypeFilter,
      fetchEvents,
      handleAuthFailure,
      limit,
      offset,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadEvents(data === null ? 'initial' : 'update', controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    apiKey,
    limit,
    offset,
    eventTypeFilter,
    eventStatusFilter,
    appliedConversationId,
    createdFrom,
    createdTo,
    dateRangeInvalid,
  ]);

  const handleRefresh = useCallback(() => {
    void loadEvents('update');
  }, [loadEvents]);

  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleRefresh, loading || fetching);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleRefresh, loading, fetching]);

  const handleApplyConversationFilter = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = conversationIdInput.trim();
    if (!trimmed) {
      setConversationIdError(null);
      setExpandedEventId(null);
      setOffset(0);
      setAppliedConversationId(undefined);
      return;
    }
    if (!/^[1-9]\d*$/.test(trimmed)) {
      setConversationIdError('Conversation ID must be a positive integer.');
      return;
    }
    const parsed = Number(trimmed);
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      setConversationIdError('Conversation ID must be a positive integer.');
      return;
    }
    setConversationIdError(null);
    setExpandedEventId(null);
    setOffset(0);
    setAppliedConversationId(parsed);
  };

  const handleClearFilters = () => {
    setEventTypeFilter('');
    setEventStatusFilter('');
    setCreatedFrom('');
    setCreatedTo('');
    setConversationIdInput('');
    setAppliedConversationId(undefined);
    setConversationIdError(null);
    setExpandedEventId(null);
    setOffset(0);
  };

  const hasActiveFilters = Boolean(
    eventTypeFilter ||
      eventStatusFilter ||
      createdFrom ||
      createdTo ||
      appliedConversationId !== undefined ||
      conversationIdInput.trim(),
  );

  const items = data?.items ?? [];
  const pageSuccessCount = items.filter(
    (ev) => ev.event_status === 'SUCCESS',
  ).length;
  const pageFailedCount = items.filter(
    (ev) => ev.event_status === 'FAILED',
  ).length;

  const rangeStart = data && data.total > 0 ? data.offset + 1 : 0;
  const rangeEnd = data ? data.offset + data.items.length : 0;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-semibold text-slate-900">Agent Activity</h2>
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
              <ShieldCheck className="h-3 w-3 text-slate-500" aria-hidden="true" />
              Read-only audit trail
            </span>
            <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600">
              Newest first
            </span>
            {data ? (
              <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 font-mono text-xs font-medium text-slate-800 tabular-nums">
                {data.total} event(s)
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Chronological view of persisted AI-agent and workflow events across
            synthetic DisputeLine conversations (observable summaries only).
          </p>
        </div>

        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading || fetching}
          className="inline-flex shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
        >
          {fetching ? 'Refreshing...' : 'Refresh activity'}
        </button>
      </div>

      <SimulationNoticeBanner compact />

      {/* Activity Summary */}
      {data && !error ? (
        <section
          aria-label="Activity summary"
          className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4"
        >
          <MetricCard
            label="Matching Events"
            value={data.total}
            icon={Activity}
            tone="neutral"
            sublabel="Total persisted events matching filters"
          />
          <MetricCard
            label="Current Page Succeeded"
            value={pageSuccessCount}
            icon={CheckCircle2}
            tone="success"
            sublabel={`Page window (${items.length} shown)`}
          />
          <MetricCard
            label="Current Page Failed"
            value={pageFailedCount}
            icon={AlertCircle}
            tone={pageFailedCount > 0 ? 'danger' : 'neutral'}
            sublabel={`Page window (${items.length} shown)`}
          />
          <article className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-start justify-between gap-2">
              <h3 className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Most Recent In Filter
              </h3>
              <span
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-700"
                aria-hidden="true"
              >
                <Clock className="h-4 w-4" />
              </span>
            </div>
            <div className="mt-3">
              <p className="font-mono text-xs font-semibold text-slate-900">
                {items.length === 0
                  ? '—'
                  : offset === 0
                    ? formatTimestamp(items[0]!.created_at)
                    : 'See page 1 (newest first)'}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Ordered newest first (created_at DESC)
              </p>
            </div>
          </article>
        </section>
      ) : null}

      {/* Server-Backed Filter Bar */}
      <section
        aria-label="Filter agent activity"
        className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      >
        <form onSubmit={handleApplyConversationFilter} className="space-y-3" noValidate>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div>
              <label
                htmlFor="activity-event-type"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Event Type
              </label>
              <select
                id="activity-event-type"
                value={eventTypeFilter}
                onChange={(e) => {
                  setEventTypeFilter(e.target.value);
                  setExpandedEventId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                <option value="">All event types</option>
                {PERSISTED_EVENT_TYPES.map((evType) => (
                  <option key={evType} value={evType}>
                    {evType}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="activity-event-status"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Event Status
              </label>
              <select
                id="activity-event-status"
                value={eventStatusFilter}
                onChange={(e) => {
                  setEventStatusFilter(e.target.value);
                  setExpandedEventId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {EVENT_STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="activity-created-from"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Created From
              </label>
              <input
                id="activity-created-from"
                type="date"
                value={createdFrom}
                onChange={(e) => {
                  setCreatedFrom(e.target.value);
                  setExpandedEventId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              />
            </div>

            <div>
              <label
                htmlFor="activity-created-to"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Created To
              </label>
              <input
                id="activity-created-to"
                type="date"
                value={createdTo}
                onChange={(e) => {
                  setCreatedTo(e.target.value);
                  setExpandedEventId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              />
            </div>

            <div>
              <label
                htmlFor="activity-conversation-id"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Conversation ID
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  id="activity-conversation-id"
                  type="text"
                  inputMode="numeric"
                  value={conversationIdInput}
                  onChange={(e) => {
                    setConversationIdInput(e.target.value);
                    if (conversationIdError) {
                      setConversationIdError(null);
                    }
                  }}
                  placeholder="e.g. 12"
                  aria-invalid={conversationIdError ? 'true' : 'false'}
                  aria-describedby={
                    conversationIdError ? 'activity-conv-id-error' : undefined
                  }
                  className="block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 placeholder:font-sans placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
                />
                <button
                  type="submit"
                  className="shrink-0 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
                >
                  Apply
                </button>
              </div>
              {conversationIdError ? (
                <p
                  id="activity-conv-id-error"
                  role="alert"
                  className="mt-1 text-[11px] font-medium text-rose-700"
                >
                  {conversationIdError}
                </p>
              ) : null}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="text-[11px] text-slate-500">
              Global event feed ordered newest first (
              <span className="font-mono">created_at DESC, id DESC</span>).
            </span>
            <button
              type="button"
              disabled={!hasActiveFilters}
              onClick={handleClearFilters}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
            >
              <FilterX className="h-3.5 w-3.5" aria-hidden="true" />
              Clear filters
            </button>
          </div>
        </form>
      </section>

      {error ? (
        <OpsErrorPanel
          error={error}
          onRetry={handleRefresh}
          onReauthenticate={() =>
            logout('Your Operations API key was rejected or expired. Please sign in again.')
          }
        />
      ) : null}

      {loading && data === null && !error ? <ActivityTimelineSkeleton /> : null}

      {data && !error ? (
        data.items.length === 0 ? (
          <section
            aria-label="No agent activity"
            className="rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm"
          >
            <Inbox className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <h3 className="mt-3 text-sm font-semibold text-slate-900">
              {hasActiveFilters
                ? 'No agent events match these filters'
                : 'No persisted agent activity yet'}
            </h3>
            <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-slate-500">
              {hasActiveFilters
                ? 'Adjust or clear your event type, status, conversation ID, or date range filters.'
                : 'Observable workflow, search, draft, and failure events will appear here once conversations execute.'}
            </p>
            {hasActiveFilters ? (
              <button
                type="button"
                onClick={handleClearFilters}
                className="mt-4 inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                Clear filters
              </button>
            ) : null}
          </section>
        ) : (
          <section
            aria-label="Global agent activity timeline"
            aria-busy={fetching}
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            {fetching ? (
              <div
                role="status"
                aria-live="polite"
                className="border-b border-sky-100 bg-sky-50/70 px-4 py-1.5 text-[11px] font-medium text-sky-900"
              >
                Updating global agent activity...
              </div>
            ) : null}

            <ol className="divide-y divide-slate-200">
              {data.items.map((ev: OpsEventItem) => {
                const isExpanded = expandedEventId === ev.event_id;
                const isFailed = ev.event_status === 'FAILED';
                const hasValidConversationId =
                  Number.isInteger(ev.conversation_id) && ev.conversation_id > 0;
                const convHref = `/ops/conversations/${ev.conversation_id}`;
                const summaryPreview =
                  ev.output_summary ?? ev.input_summary ?? null;

                return (
                  <li
                    key={ev.event_id}
                    className={`p-4 transition-colors ${
                      isFailed
                        ? 'border-l-4 border-l-rose-400 bg-rose-50/30 hover:bg-rose-50/50'
                        : 'hover:bg-slate-50/70'
                    }`}
                  >
                    <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="font-mono text-[11px] text-slate-500">
                            #{ev.event_id}
                          </span>
                          <span className="rounded border border-slate-200 bg-slate-100 px-2 py-0.5 font-mono font-semibold text-slate-800">
                            {ev.event_type}
                          </span>
                          <EventStatusBadge status={ev.event_status} />
                          {hasValidConversationId ? (
                            <Link
                              to={convHref}
                              className="inline-flex items-center gap-1 font-mono font-medium text-sky-700 hover:text-sky-900 hover:underline"
                            >
                              Conversation #{ev.conversation_id}
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          ) : null}
                          {ev.session_reference ? (
                            <span
                              className="font-mono text-[11px] text-slate-500"
                              title={ev.session_reference}
                            >
                              {truncateReference(ev.session_reference, 18)}
                            </span>
                          ) : null}
                          {ev.duration_ms !== null ? (
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
                              {ev.duration_ms} ms
                            </span>
                          ) : null}
                          {ev.error_code ? (
                            <span
                              className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 font-mono text-[11px] font-medium text-rose-800"
                              title={ev.error_code}
                            >
                              {truncateReference(ev.error_code, 24)}
                            </span>
                          ) : null}
                        </div>

                        <p className="text-xs leading-relaxed text-slate-700">
                          {summaryPreview ? (
                            summaryPreview
                          ) : (
                            <span className="italic text-slate-400">
                              No event summary recorded.
                            </span>
                          )}
                        </p>
                      </div>

                      <div className="flex shrink-0 flex-wrap items-center gap-3 lg:justify-end">
                        <span className="font-mono text-[11px] text-slate-500">
                          {formatTimestamp(ev.created_at)}
                        </span>
                        <button
                          type="button"
                          aria-expanded={isExpanded}
                          aria-label={
                            isExpanded
                              ? `Collapse event ${ev.event_id} details`
                              : `Inspect event ${ev.event_id} details`
                          }
                          onClick={() =>
                            setExpandedEventId(isExpanded ? null : ev.event_id)
                          }
                          className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-900/20"
                        >
                          {isExpanded ? (
                            <>
                              Hide
                              <ChevronUp className="h-3 w-3" aria-hidden="true" />
                            </>
                          ) : (
                            <>
                              Inspect
                              <ChevronDown className="h-3 w-3" aria-hidden="true" />
                            </>
                          )}
                        </button>
                      </div>
                    </div>

                    {isExpanded ? (
                      <div className="mt-3 rounded-md border border-slate-200 bg-white p-3.5 text-xs shadow-sm">
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                          <span className="font-semibold text-slate-900">
                            Sanitized Event Metadata — Event #{ev.event_id}
                          </span>
                          {hasValidConversationId ? (
                            <Link
                              to={convHref}
                              className="inline-flex items-center gap-1 text-xs font-medium text-sky-700 hover:text-sky-900 hover:underline"
                            >
                              Open Conversation #{ev.conversation_id}
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          ) : null}
                        </div>

                        <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                          <div>
                            <dt className="text-slate-500">Event Type</dt>
                            <dd className="mt-0.5 font-mono font-medium text-slate-900">
                              {ev.event_type}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-slate-500">Status</dt>
                            <dd className="mt-0.5 text-slate-900">
                              {formatEnumLabel(ev.event_status)}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-slate-500">Duration</dt>
                            <dd className="mt-0.5 font-mono text-slate-900">
                              {ev.duration_ms !== null
                                ? `${ev.duration_ms} ms`
                                : 'Not recorded'}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-slate-500">Error Code</dt>
                            <dd className="mt-0.5 break-all font-mono text-slate-900">
                              {ev.error_code ?? 'None'}
                            </dd>
                          </div>
                          <div className="sm:col-span-2">
                            <dt className="text-slate-500">Input Summary</dt>
                            <dd className="mt-1 whitespace-pre-wrap break-words rounded border border-slate-100 bg-slate-50 p-2 text-xs text-slate-800">
                              {ev.input_summary ?? '—'}
                            </dd>
                          </div>
                          <div className="sm:col-span-2">
                            <dt className="text-slate-500">Output Summary</dt>
                            <dd className="mt-1 whitespace-pre-wrap break-words rounded border border-slate-100 bg-slate-50 p-2 text-xs text-slate-800">
                              {ev.output_summary ?? '—'}
                            </dd>
                          </div>
                          <div className="sm:col-span-4">
                            <dt className="text-slate-500">
                              Conversation Session Reference
                            </dt>
                            <dd className="mt-0.5 break-all font-mono text-[11px] text-slate-700">
                              {ev.session_reference || '—'}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ol>

            {/* Pagination Footer */}
            <div className="flex flex-col gap-3 border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Showing <span className="font-mono font-semibold">{rangeStart}</span>–
                  <span className="font-mono font-semibold">{rangeEnd}</span> of{' '}
                  <span className="font-mono font-semibold">{data.total}</span>
                </span>
                <div className="flex items-center gap-1.5">
                  <label htmlFor="activity-page-size" className="text-slate-500">
                    Rows per page:
                  </label>
                  <select
                    id="activity-page-size"
                    value={limit}
                    onChange={(e) => {
                      setLimit(Number(e.target.value));
                      setExpandedEventId(null);
                      setOffset(0);
                    }}
                    className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
                  >
                    {PAGE_SIZE_OPTIONS.map((sz) => (
                      <option key={sz} value={sz}>
                        {sz}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={offset === 0 || fetching}
                  onClick={() => setOffset((prev) => Math.max(0, prev - limit))}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!data.has_more || fetching}
                  onClick={() => setOffset((prev) => prev + limit)}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          </section>
        )
      ) : null}
    </div>
  );
}
