import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  FilterX,
  Inbox,
  MessageSquare,
  Search,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type {
  OpsConversationListParams,
  OpsConversationListResponse,
} from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { ConversationStateBadge } from '../components/ops/ConversationStateBadge';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatEnumLabel,
  formatTimestamp,
  truncateReference,
} from '../utils/formatters';

const CONVERSATION_STATE_OPTIONS = [
  { value: '', label: 'All states' },
  { value: 'GREETING', label: 'Greeting' },
  { value: 'ISSUE_COLLECTION', label: 'Issue Collection' },
  { value: 'TRANSACTION_SEARCH', label: 'Transaction Search' },
  { value: 'TRANSACTION_SELECTION', label: 'Transaction Selection' },
  { value: 'EXPLANATION_COLLECTION', label: 'Explanation Collection' },
  { value: 'DRAFT_REVIEW', label: 'Draft Review' },
  { value: 'CONFIRMATION', label: 'Confirmation' },
  { value: 'COMPLETED', label: 'Completed' },
  { value: 'CANCELLED', label: 'Cancelled' },
  { value: 'ERROR', label: 'Error' },
] as const;

const PAGE_SIZE_OPTIONS = [10, 20, 50] as const;

export interface OpsConversationsPageProps {
  fetchConversations?: (
    apiKey: string,
    params?: OpsConversationListParams,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsConversationListResponse>;
  onUnauthorized?: (message: string) => void;
}

function ConversationsTableSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading conversations"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <span className="sr-only">Loading customer dispute conversations...</span>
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

export function OpsConversationsPage({
  fetchConversations = opsApiClient.listConversations,
  onUnauthorized,
}: OpsConversationsPageProps) {
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();
  const navigate = useNavigate();

  const [sessionInput, setSessionInput] = useState('');
  const [debouncedSession, setDebouncedSession] = useState('');
  const [stateFilter, setStateFilter] = useState('');
  const [createdFrom, setCreatedFrom] = useState('');
  const [createdTo, setCreatedTo] = useState('');
  const [sortBy, setSortBy] =
    useState<NonNullable<OpsConversationListParams['sort_by']>>('updated_at');
  const [sortOrder, setSortOrder] =
    useState<NonNullable<OpsConversationListParams['sort_order']>>('desc');
  const [limit, setLimit] = useState<number>(20);
  const [offset, setOffset] = useState<number>(0);

  const [data, setData] = useState<OpsConversationListResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [fetching, setFetching] = useState<boolean>(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSession((prev) => {
        if (prev !== sessionInput) {
          setOffset(0);
        }
        return sessionInput;
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [sessionInput]);

  const dateRangeInvalid =
    Boolean(createdFrom && createdTo && createdFrom > createdTo);

  const loadConversations = useCallback(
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
        const result = await fetchConversations(
          apiKey,
          {
            limit,
            offset,
            state: stateFilter || undefined,
            session_reference: debouncedSession.trim() || undefined,
            created_from: createdFrom || undefined,
            created_to: createdTo || undefined,
            sort_by: sortBy,
            sort_order: sortOrder,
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
                'Unexpected error loading conversations.',
              );
        setError(normalized);
        if (normalized.kind === 'unauthorized' && onUnauthorized) {
          onUnauthorized(normalized.message);
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setFetching(false);
        }
      }
    },
    [
      apiKey,
      createdFrom,
      createdTo,
      data,
      dateRangeInvalid,
      debouncedSession,
      fetchConversations,
      limit,
      offset,
      onUnauthorized,
      sortBy,
      sortOrder,
      stateFilter,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadConversations(data === null ? 'initial' : 'update', controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    apiKey,
    limit,
    offset,
    debouncedSession,
    stateFilter,
    createdFrom,
    createdTo,
    sortBy,
    sortOrder,
    dateRangeInvalid,
  ]);

  const handleRefresh = useCallback(() => {
    void loadConversations('update');
  }, [loadConversations]);

  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleRefresh, loading || fetching);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleRefresh, loading, fetching]);

  const hasActiveFilters = Boolean(
    sessionInput.trim() ||
      stateFilter ||
      createdFrom ||
      createdTo ||
      sortBy !== 'updated_at' ||
      sortOrder !== 'desc',
  );

  const handleClearFilters = () => {
    setSessionInput('');
    setDebouncedSession('');
    setStateFilter('');
    setCreatedFrom('');
    setCreatedTo('');
    setSortBy('updated_at');
    setSortOrder('desc');
    setOffset(0);
  };

  const handleSearchSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setDebouncedSession(sessionInput);
    setOffset(0);
  };

  const totalCount = data?.total ?? 0;
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(totalCount / limit));
  const rangeStart = totalCount === 0 ? 0 : offset + 1;
  const rangeEnd = data ? offset + data.items.length : 0;

  const pageStateCounts = (data?.items ?? []).reduce<Record<string, number>>(
    (acc, item) => {
      acc[item.current_state] = (acc[item.current_state] ?? 0) + 1;
      return acc;
    },
    {},
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-semibold text-slate-900">Conversations</h2>
            {data ? (
              <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 font-mono text-xs font-medium text-slate-800 tabular-nums">
                {data.total.toLocaleString()} matching
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Read-only operational ledger of customer dispute intake sessions, workflow
            states, message counts, and linked simulated cases.
          </p>
        </div>

        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading || fetching}
          className="inline-flex shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
        >
          {fetching ? 'Refreshing...' : 'Refresh conversations'}
        </button>
      </div>

      <SimulationNoticeBanner />

      {/* Page Summary Strip (strictly derived from OpsConversationListResponse) */}
      {data && !error ? (
        <section
          aria-label="Conversations summary"
          className="grid grid-cols-1 gap-3 sm:grid-cols-3"
        >
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span>Matching Conversations</span>
              <MessageSquare className="h-4 w-4 text-slate-400" aria-hidden="true" />
            </div>
            <p className="mt-1.5 font-mono text-xl font-semibold text-slate-900 tabular-nums">
              {data.total.toLocaleString()}
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm">
            <span className="text-xs text-slate-500">Current Page Window</span>
            <p className="mt-1.5 font-mono text-xl font-semibold text-slate-900 tabular-nums">
              {totalCount === 0 ? '0' : `${rangeStart}–${rangeEnd}`}
              <span className="ml-1.5 text-xs font-normal text-slate-500">
                of {totalCount.toLocaleString()}
              </span>
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm">
            <span className="text-xs text-slate-500">States On Current Page</span>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Object.keys(pageStateCounts).length === 0 ? (
                <span className="text-xs text-slate-400">None</span>
              ) : (
                Object.entries(pageStateCounts).map(([st, cnt]) => (
                  <span
                    key={st}
                    className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700"
                  >
                    {formatEnumLabel(st)}: <span className="font-mono">{cnt}</span>
                  </span>
                ))
              )}
            </div>
          </div>
        </section>
      ) : null}

      {/* Filter Bar (only server-supported filters) */}
      <section
        aria-label="Filter conversations"
        className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      >
        <form onSubmit={handleSearchSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label
                htmlFor="conv-session-search"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Session Reference
              </label>
              <div className="relative mt-1">
                <Search
                  className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400"
                  aria-hidden="true"
                />
                <input
                  id="conv-session-search"
                  type="search"
                  value={sessionInput}
                  onChange={(e) => setSessionInput(e.target.value)}
                  placeholder="Search sess_..."
                  className="block w-full rounded-md border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="conv-state-filter"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Workflow State
              </label>
              <select
                id="conv-state-filter"
                value={stateFilter}
                onChange={(e) => {
                  setStateFilter(e.target.value);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {CONVERSATION_STATE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="conv-created-from"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Created From
              </label>
              <input
                id="conv-created-from"
                type="date"
                value={createdFrom}
                onChange={(e) => {
                  setCreatedFrom(e.target.value);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              />
            </div>

            <div>
              <label
                htmlFor="conv-created-to"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Created To
              </label>
              <input
                id="conv-created-to"
                type="date"
                value={createdTo}
                onChange={(e) => {
                  setCreatedTo(e.target.value);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="conv-sort-by" className="text-xs text-slate-600">
                Sort:
              </label>
              <select
                id="conv-sort-by"
                value={sortBy}
                onChange={(e) => {
                  setSortBy(
                    e.target.value as NonNullable<
                      OpsConversationListParams['sort_by']
                    >,
                  );
                  setOffset(0);
                }}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-slate-900 focus:outline-none"
              >
                <option value="updated_at">Last updated</option>
                <option value="created_at">Created time</option>
                <option value="id">Conversation ID</option>
              </select>
              <select
                aria-label="Sort direction"
                value={sortOrder}
                onChange={(e) => {
                  setSortOrder(
                    e.target.value as NonNullable<
                      OpsConversationListParams['sort_order']
                    >,
                  );
                  setOffset(0);
                }}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-slate-900 focus:outline-none"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <button
              type="button"
              onClick={handleClearFilters}
              disabled={!hasActiveFilters}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-slate-900"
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

      {loading && data === null && !error ? <ConversationsTableSkeleton /> : null}

      {data && !error ? (
        data.items.length === 0 ? (
          <section
            aria-label="No conversations"
            className="rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm"
          >
            <Inbox className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <h3 className="mt-3 text-sm font-semibold text-slate-900">
              {hasActiveFilters
                ? 'No conversations match these filters'
                : 'No customer dispute conversations persisted yet'}
            </h3>
            <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-slate-500">
              {hasActiveFilters
                ? 'Adjust or clear your session reference, workflow state, or date range criteria.'
                : 'Conversations will appear here once customer intake sessions are created via the backend.'}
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
            aria-label="Customer conversations table"
            aria-busy={fetching}
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3">
                      Conversation
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Session Reference
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Workflow State
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Activity
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Dispute Case
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Created (UTC)
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Updated (UTC)
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Details
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {data.items.map((item) => {
                    const detailHref = `/ops/conversations/${item.conversation_id}`;
                    return (
                      <tr
                        key={item.conversation_id}
                        onClick={(event) => {
                          if ((event.target as HTMLElement).closest('a,button')) {
                            return;
                          }
                          navigate(detailHref);
                        }}
                        className="cursor-pointer transition-colors hover:bg-slate-50/90"
                      >
                        <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold text-slate-900">
                          #{item.conversation_id}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          <span
                            className="font-mono text-[11px] text-slate-700"
                            title={item.session_reference}
                          >
                            {truncateReference(item.session_reference, 18)}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <ConversationStateBadge state={item.current_state} />
                            <span className="text-[11px] text-slate-500">
                              {item.is_terminal ? 'Terminal' : 'Active'}
                            </span>
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 font-mono text-[11px] text-slate-700 tabular-nums">
                          {item.message_count} msg • {item.event_count} evt
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          {item.has_case && item.case_reference ? (
                            <Link
                              to={`/ops/cases/${encodeURIComponent(item.case_reference)}`}
                              className="font-mono text-[11px] font-medium text-sky-700 hover:underline focus:outline-none focus:ring-2 focus:ring-sky-500"
                            >
                              {item.case_reference}
                            </Link>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                          {formatTimestamp(item.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                          {formatTimestamp(item.updated_at)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-right">
                          <Link
                            to={detailHref}
                            aria-label={`View conversation #${item.conversation_id}`}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:border-slate-300 hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-slate-900"
                          >
                            <span>Inspect</span>
                            <ArrowRight className="h-3 w-3" aria-hidden="true" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-4 py-3 text-xs text-slate-600">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Showing <strong className="font-mono text-slate-900">{rangeStart}</strong>–
                  <strong className="font-mono text-slate-900">{rangeEnd}</strong> of{' '}
                  <strong className="font-mono text-slate-900">
                    {totalCount.toLocaleString()}
                  </strong>
                </span>
                <label className="inline-flex items-center gap-1.5">
                  <span>Rows:</span>
                  <select
                    aria-label="Rows per page"
                    value={limit}
                    onChange={(e) => {
                      setLimit(Number(e.target.value));
                      setOffset(0);
                    }}
                    className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs text-slate-800 focus:border-slate-900 focus:outline-none"
                  >
                    {PAGE_SIZE_OPTIONS.map((size) => (
                      <option key={size} value={size}>
                        {size}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="flex items-center gap-2">
                <span className="font-mono text-slate-700">
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  type="button"
                  onClick={() => setOffset(Math.max(0, offset - limit))}
                  disabled={offset === 0 || fetching}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-slate-900"
                >
                  <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Previous
                </button>
                <button
                  type="button"
                  onClick={() => setOffset(offset + limit)}
                  disabled={!data.has_more || fetching}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-slate-900"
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
