import { Fragment, useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Cpu,
  FilterX,
  Inbox,
  ShieldCheck,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type {
  OpsDashboardResponse,
  OpsProcessingListParams,
  OpsProcessingListResponse,
  OpsProcessingRecordItem,
} from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { ConversationStateBadge } from '../components/ops/ConversationStateBadge';
import { MetricCard } from '../components/ops/MetricCard';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatEnumLabel,
  formatTimestamp,
  truncateReference,
} from '../utils/formatters';

const PROCESSING_STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'PROCESSING', label: 'Processing' },
  { value: 'COMPLETED', label: 'Completed' },
  { value: 'FAILED', label: 'Failed' },
] as const;

const ERROR_STATE_OPTIONS = [
  { value: '', label: 'All records' },
  { value: 'with_errors', label: 'With errors' },
  { value: 'without_errors', label: 'Without errors' },
] as const;

const PAGE_SIZE_OPTIONS = [20, 50, 100] as const;

const PROCESSING_STATUS_STYLES: Record<string, string> = {
  COMPLETED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  FAILED: 'border-rose-200 bg-rose-50 text-rose-800',
  PROCESSING: 'border-sky-200 bg-sky-50 text-sky-800',
};

export interface OpsProcessingPageProps {
  fetchProcessingRecords?: (
    apiKey: string,
    params?: OpsProcessingListParams,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsProcessingListResponse>;
  fetchDashboard?: (
    apiKey: string,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsDashboardResponse>;
  onUnauthorized?: (message: string) => void;
}

function ProcessingStatusBadge({ status }: { status: string }) {
  const tone =
    PROCESSING_STATUS_STYLES[status] ??
    'border-slate-200 bg-slate-100 text-slate-700';
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${tone}`}
    >
      {formatEnumLabel(status)}
    </span>
  );
}

function ProcessingTableSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading processing records"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <span className="sr-only">
        Loading persisted message processing records and failure metrics...
      </span>
      {Array.from({ length: 6 }).map((_, idx) => (
        <div key={idx} className="grid grid-cols-6 gap-4 py-2">
          <div className="h-4 animate-pulse rounded bg-slate-200" />
          <div className="h-4 animate-pulse rounded bg-slate-200" />
          <div className="h-4 animate-pulse rounded bg-slate-200" />
          <div className="h-4 animate-pulse rounded bg-slate-200" />
          <div className="h-4 animate-pulse rounded bg-slate-200" />
          <div className="h-4 animate-pulse rounded bg-slate-200" />
        </div>
      ))}
    </div>
  );
}

export function OpsProcessingPage({
  fetchProcessingRecords = opsApiClient.listProcessingRecords,
  fetchDashboard = opsApiClient.getDashboard,
  onUnauthorized,
}: OpsProcessingPageProps) {
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();

  const [data, setData] = useState<OpsProcessingListResponse | null>(null);
  const [dashboard, setDashboard] = useState<OpsDashboardResponse | null>(null);
  const [dashboardUnavailable, setDashboardUnavailable] = useState(false);

  const [loading, setLoading] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  const [limit, setLimit] = useState<number>(50);
  const [offset, setOffset] = useState<number>(0);

  const [statusFilter, setStatusFilter] = useState<string>('');
  const [errorStateFilter, setErrorStateFilter] = useState<string>('');
  const [conversationIdInput, setConversationIdInput] = useState<string>('');
  const [appliedConversationId, setAppliedConversationId] = useState<
    number | undefined
  >(undefined);
  const [conversationIdError, setConversationIdError] = useState<string | null>(
    null,
  );
  const [expandedProcessId, setExpandedProcessId] = useState<number | null>(null);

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

  const loadDashboardMetrics = useCallback(
    async (signal?: AbortSignal) => {
      if (!apiKey) {
        return;
      }
      try {
        const dashResult = await fetchDashboard(apiKey, { signal });
        if (signal?.aborted) {
          return;
        }
        setDashboard(dashResult);
        setDashboardUnavailable(false);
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
                'Unable to load processing dashboard metrics.',
              );
        if (normalized.kind === 'unauthorized') {
          handleAuthFailure(normalized);
          return;
        }
        setDashboard(null);
        setDashboardUnavailable(true);
      }
    },
    [apiKey, fetchDashboard, handleAuthFailure],
  );

  const loadRecords = useCallback(
    async (mode: 'initial' | 'update', signal?: AbortSignal) => {
      if (!apiKey) {
        const authErr = new OpsApiError(
          'unauthorized',
          401,
          'OPS_UNAUTHORIZED',
          'Operations authorization required.',
        );
        setError(authErr);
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

      const hasErrorParam =
        errorStateFilter === 'with_errors'
          ? true
          : errorStateFilter === 'without_errors'
            ? false
            : undefined;

      try {
        const result = await fetchProcessingRecords(
          apiKey,
          {
            limit,
            offset,
            status: statusFilter || undefined,
            conversation_id: appliedConversationId,
            has_error: hasErrorParam,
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
                'Unexpected error loading processing records.',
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
      data,
      errorStateFilter,
      fetchProcessingRecords,
      handleAuthFailure,
      limit,
      offset,
      statusFilter,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadDashboardMetrics(controller.signal);
    return () => controller.abort();
  }, [loadDashboardMetrics]);

  useEffect(() => {
    const controller = new AbortController();
    void loadRecords(data === null ? 'initial' : 'update', controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiKey, limit, offset, statusFilter, errorStateFilter, appliedConversationId]);

  const handleRefresh = useCallback(() => {
    void loadDashboardMetrics();
    void loadRecords('update');
  }, [loadDashboardMetrics, loadRecords]);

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
      setExpandedProcessId(null);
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
    setExpandedProcessId(null);
    setOffset(0);
    setAppliedConversationId(parsed);
  };

  const handleClearFilters = () => {
    setStatusFilter('');
    setErrorStateFilter('');
    setConversationIdInput('');
    setAppliedConversationId(undefined);
    setConversationIdError(null);
    setExpandedProcessId(null);
    setOffset(0);
  };

  const hasActiveFilters = Boolean(
    statusFilter ||
      errorStateFilter ||
      appliedConversationId !== undefined ||
      conversationIdInput.trim(),
  );

  const rangeStart = data && data.total > 0 ? data.offset + 1 : 0;
  const rangeEnd = data ? data.offset + data.items.length : 0;

  const statusBreakdownEntries = dashboard
    ? Object.entries(dashboard.processing_records_by_status)
    : [];

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-semibold text-slate-900">
              Processing &amp; Failures
            </h2>
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
              <ShieldCheck className="h-3 w-3 text-slate-500" aria-hidden="true" />
              Read-only view
            </span>
            {data ? (
              <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 font-mono text-xs font-medium text-slate-800 tabular-nums">
                {data.total} record(s)
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Visibility into persisted AI message processing attempts, execution
            outcomes, retry counts, and sanitized failure codes across conversations.
          </p>
        </div>

        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading || fetching}
          className="inline-flex shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
        >
          {fetching ? 'Refreshing...' : 'Refresh processing'}
        </button>
      </div>

      {dashboard?.simulation_notice ? (
        <SimulationNoticeBanner notice={dashboard.simulation_notice} />
      ) : (
        <SimulationNoticeBanner compact />
      )}

      {/* Summary Metrics from GET /api/v1/ops/dashboard */}
      <section aria-label="Processing summary metrics" className="space-y-3">
        {dashboard ? (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <MetricCard
                label="Total Processing Attempts"
                value={dashboard.total_processing_attempts}
                icon={Cpu}
                tone="neutral"
                definition={dashboard.metric_definitions?.total_processing_attempts}
                sublabel="Initial + retries + recoveries"
              />
              <MetricCard
                label="Active Processing Records"
                value={dashboard.active_processing_records}
                icon={Activity}
                tone={dashboard.active_processing_records > 0 ? 'info' : 'neutral'}
                definition={dashboard.metric_definitions?.active_processing_records}
                sublabel="Currently holding PROCESSING lease"
              />
              <MetricCard
                label="Unresolved Failed Records"
                value={dashboard.unresolved_failed_processing_records}
                icon={AlertOctagon}
                tone={
                  dashboard.unresolved_failed_processing_records > 0
                    ? 'danger'
                    : 'success'
                }
                definition={
                  dashboard.metric_definitions?.unresolved_failed_processing_records
                }
                sublabel="Latest record remains FAILED"
              />
              <MetricCard
                label="Failed Processing Attempts"
                value={dashboard.failed_processing_attempts}
                icon={AlertTriangle}
                tone={
                  dashboard.failed_processing_attempts > 0 ? 'warning' : 'neutral'
                }
                definition={dashboard.metric_definitions?.failed_processing_attempts}
                sublabel="Orchestration & lease-expiry failures"
              />
            </div>

            <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  Processing Records By Status
                </span>
                <div className="flex flex-wrap gap-2">
                  {statusBreakdownEntries.length === 0 ? (
                    <span className="text-xs text-slate-400">
                      No processing status breakdown recorded
                    </span>
                  ) : (
                    statusBreakdownEntries.map(([st, count]) => (
                      <span
                        key={st}
                        className="inline-flex items-center gap-1.5 rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700"
                      >
                        <span className="font-medium">{formatEnumLabel(st)}:</span>
                        <span className="font-mono font-semibold tabular-nums text-slate-900">
                          {count.toLocaleString()}
                        </span>
                      </span>
                    ))
                  )}
                </div>
              </div>
            </div>
          </>
        ) : dashboardUnavailable ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs text-amber-900">
            Dashboard summary metrics are currently unavailable. Persisted processing
            records below reflect direct queries to{' '}
            <span className="font-mono">/api/v1/ops/processing</span>.
          </div>
        ) : null}
      </section>

      {/* Server-Backed Filter Bar */}
      <section
        aria-label="Filter processing records"
        className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      >
        <form onSubmit={handleApplyConversationFilter} className="space-y-3" noValidate>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label
                htmlFor="proc-status-filter"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Processing Status
              </label>
              <select
                id="proc-status-filter"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setExpandedProcessId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {PROCESSING_STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="proc-error-filter"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Error State
              </label>
              <select
                id="proc-error-filter"
                value={errorStateFilter}
                onChange={(e) => {
                  setErrorStateFilter(e.target.value);
                  setExpandedProcessId(null);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {ERROR_STATE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="proc-conversation-id"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Conversation ID
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  id="proc-conversation-id"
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
                    conversationIdError ? 'proc-conversation-id-error' : undefined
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
                  id="proc-conversation-id-error"
                  role="alert"
                  className="mt-1 text-[11px] font-medium text-rose-700"
                >
                  {conversationIdError}
                </p>
              ) : null}
            </div>

            <div className="flex items-end">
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

      {loading && data === null && !error ? <ProcessingTableSkeleton /> : null}

      {data && !error ? (
        data.items.length === 0 ? (
          <section
            aria-label="No processing records"
            className="rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm"
          >
            <Inbox className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <h3 className="mt-3 text-sm font-semibold text-slate-900">
              {hasActiveFilters
                ? 'No processing records match these filters'
                : 'No AI processing records persisted yet'}
            </h3>
            <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-slate-500">
              {hasActiveFilters
                ? 'Adjust or clear your processing status, error state, or conversation ID filters.'
                : 'Processing execution records will appear here once customer messages are orchestrated by the backend.'}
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
            aria-label="Processing records table"
            aria-busy={fetching}
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            {fetching ? (
              <div
                role="status"
                aria-live="polite"
                className="border-b border-sky-100 bg-sky-50/70 px-4 py-1.5 text-[11px] font-medium text-sky-900"
              >
                Updating processing records...
              </div>
            ) : null}

            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3">
                      Process ID
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Conversation
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Attempts
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Response Type
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Result State
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Error Code
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Created (UTC)
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Completed (UTC)
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Details
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {data.items.map((rec: OpsProcessingRecordItem) => {
                    const isExpanded = expandedProcessId === rec.process_id;
                    const convHref = `/ops/conversations/${rec.conversation_id}`;
                    return (
                      <Fragment key={rec.process_id}>
                        <tr
                          className={
                            rec.status === 'FAILED' || rec.error_code
                              ? 'bg-rose-50/35 hover:bg-rose-50/60'
                              : 'hover:bg-slate-50/80'
                          }
                        >
                          <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold text-slate-900">
                            #{rec.process_id}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            <Link
                              to={convHref}
                              className="inline-flex items-center gap-1 font-mono font-medium text-sky-700 hover:text-sky-900 hover:underline"
                            >
                              #{rec.conversation_id}
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                            <div
                              className="mt-0.5 font-mono text-[11px] text-slate-500"
                              title={rec.session_reference}
                            >
                              {truncateReference(rec.session_reference, 16)}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            <ProcessingStatusBadge status={rec.status} />
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 font-mono tabular-nums text-slate-800">
                            {rec.attempt_count}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                            {rec.response_type ? (
                              formatEnumLabel(rec.response_type)
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            {rec.result_state ? (
                              <ConversationStateBadge state={rec.result_state} />
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            {rec.error_code ? (
                              <span
                                className="inline-flex items-center rounded border border-rose-200 bg-rose-50 px-2 py-0.5 font-mono text-[11px] font-medium text-rose-800"
                                title={rec.error_code}
                              >
                                {truncateReference(rec.error_code, 22)}
                              </span>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-600">
                            {formatTimestamp(rec.created_at)}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-600">
                            {rec.completed_at ? (
                              formatTimestamp(rec.completed_at)
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-right">
                            <button
                              type="button"
                              aria-expanded={isExpanded}
                              aria-label={
                                isExpanded
                                  ? `Hide details for process ${rec.process_id}`
                                  : `Inspect details for process ${rec.process_id}`
                              }
                              onClick={() =>
                                setExpandedProcessId(
                                  isExpanded ? null : rec.process_id,
                                )
                              }
                              className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-900/20"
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
                          </td>
                        </tr>

                        {isExpanded ? (
                          <tr className="bg-slate-50/90">
                            <td colSpan={10} className="px-4 py-3.5">
                              <div className="rounded-md border border-slate-200 bg-white p-3.5 text-xs shadow-sm">
                                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
                                  <span className="font-semibold text-slate-900">
                                    Safe Processing Metadata — Process #{rec.process_id}
                                  </span>
                                  <Link
                                    to={convHref}
                                    className="inline-flex items-center gap-1 text-xs font-medium text-sky-700 hover:text-sky-900 hover:underline"
                                  >
                                    Open Conversation #{rec.conversation_id}
                                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                                  </Link>
                                </div>
                                <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                                  <div>
                                    <dt className="text-slate-500">Message Reference</dt>
                                    <dd className="mt-0.5 font-mono text-slate-900">
                                      #{rec.message_id} ({rec.message_reference})
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-slate-500">
                                      Assistant Message ID
                                    </dt>
                                    <dd className="mt-0.5 font-mono text-slate-900">
                                      {rec.assistant_message_id !== null
                                        ? `#${rec.assistant_message_id}`
                                        : '—'}
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-slate-500">Context Version</dt>
                                    <dd className="mt-0.5 font-mono text-slate-900">
                                      {rec.context_version !== null
                                        ? `v${rec.context_version}`
                                        : '—'}
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-slate-500">Search Reference</dt>
                                    <dd className="mt-0.5 font-mono text-slate-900">
                                      {rec.search_reference ?? '—'}
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-slate-500">
                                      Processing Started (UTC)
                                    </dt>
                                    <dd className="mt-0.5 text-slate-800">
                                      {formatTimestamp(rec.processing_started_at)}
                                    </dd>
                                  </div>
                                  <div>
                                    <dt className="text-slate-500">
                                      Lease Window Ends (UTC)
                                    </dt>
                                    <dd className="mt-0.5 text-slate-800">
                                      {formatTimestamp(rec.lease_expires_at)}
                                    </dd>
                                  </div>
                                  <div className="sm:col-span-2">
                                    <dt className="text-slate-500">
                                      Full Session Reference
                                    </dt>
                                    <dd className="mt-0.5 break-all font-mono text-[11px] text-slate-800">
                                      {rec.session_reference}
                                    </dd>
                                  </div>
                                  {rec.error_code ? (
                                    <div className="sm:col-span-4">
                                      <dt className="text-slate-500">
                                        Sanitized Error Code
                                      </dt>
                                      <dd className="mt-0.5 break-all font-mono text-rose-800">
                                        {rec.error_code}
                                      </dd>
                                    </div>
                                  ) : null}
                                </dl>
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Pagination Footer */}
            <div className="flex flex-col gap-3 border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Showing <span className="font-mono font-semibold">{rangeStart}</span>–
                  <span className="font-mono font-semibold">{rangeEnd}</span> of{' '}
                  <span className="font-mono font-semibold">{data.total}</span>
                </span>
                <div className="flex items-center gap-1.5">
                  <label htmlFor="proc-page-size" className="text-slate-500">
                    Rows per page:
                  </label>
                  <select
                    id="proc-page-size"
                    value={limit}
                    onChange={(e) => {
                      setLimit(Number(e.target.value));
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
