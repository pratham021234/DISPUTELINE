import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  ArrowRight,
  Briefcase,
  ChevronLeft,
  ChevronRight,
  FilterX,
  Inbox,
  Search,
} from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type { OpsCaseListParams, OpsCaseListResponse } from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { CaseStatusBadge, SimulatedCaseBadge } from '../components/ops/CaseStatusBadge';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatCurrencyAmount,
  formatEnumLabel,
  formatTimestamp,
  truncateReference,
} from '../utils/formatters';

const CASE_STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'SUBMITTED', label: 'Submitted' },
  { value: 'OPEN', label: 'Open' },
] as const;

const ISSUE_CATEGORY_OPTIONS = [
  { value: '', label: 'All categories' },
  { value: 'FAILED_DEBIT', label: 'Failed Debit' },
  { value: 'DUPLICATE_CHARGE', label: 'Duplicate Charge' },
  { value: 'UNAUTHORIZED_TRANSACTION', label: 'Unauthorized Transaction' },
  { value: 'REFUND_NOT_RECEIVED', label: 'Refund Not Received' },
  { value: 'INCORRECT_AMOUNT', label: 'Incorrect Amount' },
  { value: 'SERVICE_OR_GOODS_NOT_RECEIVED', label: 'Service or Goods Not Received' },
  { value: 'UNKNOWN', label: 'Unknown' },
] as const;

const PAGE_SIZE_OPTIONS = [10, 20, 50] as const;

export interface OpsCasesPageProps {
  fetchCases?: (
    apiKey: string,
    params?: OpsCaseListParams,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsCaseListResponse>;
  onUnauthorized?: (message: string) => void;
}

function CasesTableSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading dispute cases"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
    >
      <span className="sr-only">Loading simulated dispute cases...</span>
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

export function OpsCasesPage({
  fetchCases = opsApiClient.listCases,
  onUnauthorized,
}: OpsCasesPageProps) {
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();
  const navigate = useNavigate();

  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [createdFrom, setCreatedFrom] = useState('');
  const [createdTo, setCreatedTo] = useState('');
  const [sortBy, setSortBy] =
    useState<NonNullable<OpsCaseListParams['sort_by']>>('created_at');
  const [sortOrder, setSortOrder] =
    useState<NonNullable<OpsCaseListParams['sort_order']>>('desc');
  const [limit, setLimit] = useState<number>(20);
  const [offset, setOffset] = useState<number>(0);

  const [data, setData] = useState<OpsCaseListResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [fetching, setFetching] = useState<boolean>(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch((prev) => {
        if (prev !== searchInput) {
          setOffset(0);
        }
        return searchInput;
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const dateRangeInvalid =
    Boolean(createdFrom && createdTo && createdFrom > createdTo);

  const loadCases = useCallback(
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
        const result = await fetchCases(
          apiKey,
          {
            limit,
            offset,
            case_reference: debouncedSearch.trim() || undefined,
            status: statusFilter || undefined,
            issue_category: categoryFilter || undefined,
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
                'Unexpected error loading dispute cases.',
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
      categoryFilter,
      createdFrom,
      createdTo,
      data,
      dateRangeInvalid,
      debouncedSearch,
      fetchCases,
      limit,
      offset,
      onUnauthorized,
      sortBy,
      sortOrder,
      statusFilter,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadCases(data === null ? 'initial' : 'update', controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    apiKey,
    limit,
    offset,
    debouncedSearch,
    statusFilter,
    categoryFilter,
    createdFrom,
    createdTo,
    sortBy,
    sortOrder,
    dateRangeInvalid,
  ]);

  const handleRefresh = useCallback(() => {
    void loadCases('update');
  }, [loadCases]);

  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleRefresh, loading || fetching);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleRefresh, loading, fetching]);

  const hasActiveFilters = Boolean(
    searchInput.trim() ||
      statusFilter ||
      categoryFilter ||
      createdFrom ||
      createdTo ||
      sortBy !== 'created_at' ||
      sortOrder !== 'desc',
  );

  const handleClearFilters = () => {
    setSearchInput('');
    setDebouncedSearch('');
    setStatusFilter('');
    setCategoryFilter('');
    setCreatedFrom('');
    setCreatedTo('');
    setSortBy('created_at');
    setSortOrder('desc');
    setOffset(0);
  };

  const handleSearchSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setDebouncedSearch(searchInput);
    setOffset(0);
  };

  const totalCount = data?.total ?? 0;
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(totalCount / limit));
  const rangeStart = totalCount === 0 ? 0 : offset + 1;
  const rangeEnd = data ? offset + data.items.length : 0;

  const pageStatusCounts = (data?.items ?? []).reduce<Record<string, number>>(
    (acc, item) => {
      acc[item.status] = (acc[item.status] ?? 0) + 1;
      return acc;
    },
    {},
  );

  return (
    <div className="space-y-5">
      {/* Page Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-lg font-semibold text-slate-900">Dispute Cases</h2>
            {data ? (
              <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 font-mono text-xs font-medium text-slate-800 tabular-nums">
                {data.total.toLocaleString()} total
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Read-only ledger of simulated dispute cases created exclusively after
            explicit customer draft confirmation.
          </p>
        </div>

        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading || fetching}
          className="inline-flex shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
        >
          {fetching ? 'Refreshing...' : 'Refresh cases'}
        </button>
      </div>

      <SimulationNoticeBanner notice={data?.simulation_notice} />

      {/* Cases Summary Strip (strictly API-derived values) */}
      {data && !error ? (
        <section
          aria-label="Cases summary"
          className="grid grid-cols-1 gap-3 sm:grid-cols-3"
        >
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span>Matching Cases</span>
              <Briefcase className="h-4 w-4 text-slate-400" aria-hidden="true" />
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
            <span className="text-xs text-slate-500">Statuses On Current Page</span>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Object.keys(pageStatusCounts).length === 0 ? (
                <span className="text-xs text-slate-400">None</span>
              ) : (
                Object.entries(pageStatusCounts).map(([st, cnt]) => (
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

      {/* Filter & Search Bar (backend-supported filters only) */}
      <section
        aria-label="Filter dispute cases"
        className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
      >
        <form onSubmit={handleSearchSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label
                htmlFor="case-ref-search"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Case Reference
              </label>
              <div className="relative mt-1">
                <Search
                  className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400"
                  aria-hidden="true"
                />
                <input
                  id="case-ref-search"
                  type="search"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search CASE-..."
                  className="block w-full rounded-md border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="case-status-filter"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Status
              </label>
              <select
                id="case-status-filter"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {CASE_STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="case-category-filter"
                className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
              >
                Dispute Category
              </label>
              <select
                id="case-category-filter"
                value={categoryFilter}
                onChange={(e) => {
                  setCategoryFilter(e.target.value);
                  setOffset(0);
                }}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              >
                {ISSUE_CATEGORY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label
                  htmlFor="case-created-from"
                  className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
                >
                  Created From
                </label>
                <input
                  id="case-created-from"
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
                  htmlFor="case-created-to"
                  className="block text-[11px] font-semibold uppercase tracking-wide text-slate-600"
                >
                  Created To
                </label>
                <input
                  id="case-created-to"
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
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="case-sort-by" className="text-xs text-slate-600">
                Sort:
              </label>
              <select
                id="case-sort-by"
                value={sortBy}
                onChange={(e) => {
                  setSortBy(
                    e.target.value as NonNullable<OpsCaseListParams['sort_by']>,
                  );
                  setOffset(0);
                }}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-slate-900 focus:outline-none"
              >
                <option value="created_at">Created time</option>
                <option value="confirmed_at">Confirmed time</option>
                <option value="disputed_amount">Disputed amount</option>
                <option value="case_reference">Case reference</option>
              </select>
              <select
                aria-label="Sort direction"
                value={sortOrder}
                onChange={(e) => {
                  setSortOrder(
                    e.target.value as NonNullable<OpsCaseListParams['sort_order']>,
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

      {/* Error State */}
      {error ? (
        <OpsErrorPanel
          error={error}
          onRetry={handleRefresh}
          onReauthenticate={() =>
            logout('Your Operations API key was rejected or expired. Please sign in again.')
          }
        />
      ) : null}

      {/* Initial Loading Skeleton */}
      {loading && data === null && !error ? <CasesTableSkeleton /> : null}

      {/* Table or Empty State */}
      {data && !error ? (
        data.items.length === 0 ? (
          <section
            aria-label="No dispute cases"
            className="rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm"
          >
            <Inbox className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
            <h3 className="mt-3 text-sm font-semibold text-slate-900">
              {hasActiveFilters
                ? 'No simulated dispute cases match these filters'
                : 'No simulated dispute cases created yet'}
            </h3>
            <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-slate-500">
              {hasActiveFilters
                ? 'Adjust or clear your case reference, status, category, or date range criteria.'
                : 'Cases appear here only after a customer reviews a dispute draft and completes explicit confirmation.'}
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
            aria-label="Simulated dispute cases table"
            aria-busy={fetching}
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3">
                      Case Reference
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Merchant &amp; Transaction
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Amount
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Category
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Session / Draft
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Created (UTC)
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Details
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {data.items.map((item) => {
                    const detailHref = `/ops/cases/${encodeURIComponent(item.case_reference)}`;
                    return (
                      <tr
                        key={item.case_reference}
                        onClick={(event) => {
                          if ((event.target as HTMLElement).closest('a,button')) {
                            return;
                          }
                          navigate(detailHref);
                        }}
                        className="cursor-pointer transition-colors hover:bg-slate-50/90"
                      >
                        <td className="whitespace-nowrap px-4 py-3">
                          <div className="flex flex-col gap-1">
                            <span
                              className="font-mono font-semibold text-slate-900"
                              title={item.case_reference}
                            >
                              {item.case_reference}
                            </span>
                            <div>
                              <SimulatedCaseBadge isSimulated={item.is_simulated} />
                            </div>
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          <CaseStatusBadge status={item.status} />
                        </td>
                        <td className="px-4 py-3">
                          <div className="font-medium text-slate-900">
                            {item.merchant ?? '—'}
                          </div>
                          <div
                            className="font-mono text-[11px] text-slate-500"
                            title={item.transaction_reference ?? undefined}
                          >
                            {item.transaction_reference ?? '—'}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 font-mono font-medium text-slate-900 tabular-nums">
                          <div>
                            {formatCurrencyAmount(item.disputed_amount, item.currency)}
                          </div>
                          <div className="text-[10px] font-normal uppercase text-slate-500">
                            {item.currency ?? '—'}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-700">
                          {formatEnumLabel(item.issue_category)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3">
                          <div
                            className="font-mono text-[11px] text-slate-700"
                            title={item.session_reference}
                          >
                            {truncateReference(item.session_reference, 14)}
                          </div>
                          <div
                            className="font-mono text-[11px] text-slate-500"
                            title={item.draft_reference ?? undefined}
                          >
                            {item.confirmed_draft_version !== null
                              ? `Draft v${item.confirmed_draft_version}`
                              : '—'}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                          {formatTimestamp(item.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-right">
                          <Link
                            to={detailHref}
                            aria-label={`View details for ${item.case_reference}`}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:border-slate-300 hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-slate-900"
                          >
                            <span>View</span>
                            <ArrowRight className="h-3 w-3" aria-hidden="true" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Pagination Bar */}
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
