import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  CreditCard,
  FileText,
  MessageSquare,
} from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type { OpsCaseDetailResponse } from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { CaseStatusBadge, SimulatedCaseBadge } from '../components/ops/CaseStatusBadge';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatCurrencyAmount,
  formatEnumLabel,
  formatTimestamp,
} from '../utils/formatters';

export interface OpsCaseDetailPageProps {
  caseReferenceOverride?: string;
  fetchCaseDetail?: (
    apiKey: string,
    caseReference: string,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsCaseDetailResponse>;
  onUnauthorized?: (message: string) => void;
}

function CaseDetailSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading case detail"
      className="space-y-4"
    >
      <span className="sr-only">Loading dispute case details...</span>
      <div className="h-12 w-full animate-pulse rounded-lg bg-slate-200/70" />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="h-44 animate-pulse rounded-lg border border-slate-200 bg-white p-4" />
        <div className="h-44 animate-pulse rounded-lg border border-slate-200 bg-white p-4" />
      </div>
      <div className="h-56 animate-pulse rounded-lg border border-slate-200 bg-white p-4" />
    </div>
  );
}

export function OpsCaseDetailPage({
  caseReferenceOverride,
  fetchCaseDetail = opsApiClient.getCaseDetail,
  onUnauthorized,
}: OpsCaseDetailPageProps) {
  const { caseReference: paramRef } = useParams<{ caseReference: string }>();
  const resolvedRef = caseReferenceOverride ?? (paramRef ? decodeURIComponent(paramRef) : '');
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();

  const [detail, setDetail] = useState<OpsCaseDetailResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  const loadDetail = useCallback(
    async (mode: 'initial' | 'refresh', signal?: AbortSignal) => {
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
        setRefreshing(false);
        return;
      }

      if (mode === 'initial' && detail === null) {
        setLoading(true);
      } else {
        setRefreshing(true);
      }
      setError(null);

      try {
        const result = await fetchCaseDetail(apiKey, resolvedRef, { signal });
        if (signal?.aborted) {
          return;
        }
        setDetail(result);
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
                'Unexpected error loading case detail.',
              );
        setDetail(null);
        setError(normalized);
        if (normalized.kind === 'unauthorized' && onUnauthorized) {
          onUnauthorized(normalized.message);
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiKey, detail, fetchCaseDetail, onUnauthorized, resolvedRef],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadDetail('initial', controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiKey, resolvedRef]);

  const handleRefresh = useCallback(() => {
    void loadDetail('refresh');
  }, [loadDetail]);

  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleRefresh, loading || refreshing);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleRefresh, loading, refreshing]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/ops/cases"
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Dispute Cases
        </Link>

        <button
          type="button"
          onClick={handleRefresh}
          disabled={loading || refreshing}
          className="inline-flex items-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900"
        >
          {refreshing ? 'Refreshing...' : 'Refresh case'}
        </button>
      </div>

      {loading && detail === null && !error ? <CaseDetailSkeleton /> : null}

      {error ? (
        <OpsErrorPanel
          error={error}
          onRetry={error.kind === 'not_found' ? undefined : handleRefresh}
          onReauthenticate={() =>
            logout('Your Operations API key was rejected or expired. Please sign in again.')
          }
        />
      ) : null}

      {detail && !error ? (
        <>
          <SimulationNoticeBanner notice={detail.simulation_notice} />

          {/* Section A & B: Case Overview & Disputed Transaction */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section
              aria-label="Case Overview"
              className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3">
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Case Overview
                  </p>
                  <h2 className="mt-0.5 font-mono text-lg font-semibold text-slate-900">
                    {detail.case_reference}
                  </h2>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <SimulatedCaseBadge isSimulated={detail.is_simulated} />
                  <CaseStatusBadge status={detail.status} />
                </div>
              </div>

              <dl className="mt-4 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
                <div>
                  <dt className="text-slate-500">Disputed Amount</dt>
                  <dd className="mt-0.5 font-mono text-sm font-semibold text-slate-900 tabular-nums">
                    {formatCurrencyAmount(detail.disputed_amount, detail.currency)}
                    {detail.currency ? ` (${detail.currency})` : ''}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Issue Category</dt>
                  <dd className="mt-0.5 font-medium text-slate-900">
                    {formatEnumLabel(detail.issue_category)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Created Timestamp</dt>
                  <dd className="mt-0.5 text-slate-800">
                    {formatTimestamp(detail.created_at)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Confirmed Timestamp</dt>
                  <dd className="mt-0.5 text-slate-800">
                    {formatTimestamp(detail.confirmed_at)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Confirmed Draft Version</dt>
                  <dd className="mt-0.5 font-mono text-slate-800">
                    {detail.confirmed_draft_version !== null
                      ? `v${detail.confirmed_draft_version}`
                      : '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Draft Reference</dt>
                  <dd
                    className="mt-0.5 truncate font-mono text-slate-800"
                    title={detail.draft_reference ?? undefined}
                  >
                    {detail.draft_reference ?? '—'}
                  </dd>
                </div>
              </dl>
            </section>

            {/* Disputed Transaction Snapshot */}
            <section
              aria-label="Disputed Transaction"
              className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                <CreditCard className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Disputed Transaction
                  </p>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Verified Synthetic Transaction Snapshot
                  </h3>
                </div>
              </div>

              {detail.transaction_snapshot ? (
                <dl className="mt-4 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
                  <div>
                    <dt className="text-slate-500">Transaction Reference</dt>
                    <dd className="mt-0.5 font-mono font-medium text-slate-900">
                      {detail.transaction_snapshot.transaction_reference}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Merchant</dt>
                    <dd className="mt-0.5 font-medium text-slate-900">
                      {detail.transaction_snapshot.merchant}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Amount &amp; Currency</dt>
                    <dd className="mt-0.5 font-mono font-semibold text-slate-900 tabular-nums">
                      {formatCurrencyAmount(
                        detail.transaction_snapshot.amount,
                        detail.transaction_snapshot.currency,
                      )}{' '}
                      ({detail.transaction_snapshot.currency})
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Payment Method</dt>
                    <dd className="mt-0.5 font-medium text-slate-900">
                      {detail.transaction_snapshot.payment_method}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Transaction Date</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {formatTimestamp(detail.transaction_snapshot.transaction_date)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Transaction Status</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatEnumLabel(detail.transaction_snapshot.status)}
                    </dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="text-slate-500">Ledger Description</dt>
                    <dd className="mt-0.5 text-slate-700">
                      {detail.transaction_snapshot.description}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="mt-4 text-xs text-slate-500">
                  No transaction snapshot is attached to this case record.
                </p>
              )}
            </section>
          </div>

          {/* Section C & D: Dispute Information & Conversation Reference */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <section
              aria-label="Dispute Information"
              className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2"
            >
              <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                <FileText className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Dispute Information
                </h3>
              </div>

              <div className="mt-4 space-y-4 text-xs">
                <div>
                  <h4 className="font-semibold uppercase tracking-wide text-slate-500">
                    Customer&apos;s Original Explanation
                  </h4>
                  <p className="mt-1.5 rounded-md border border-slate-200 bg-slate-50 p-3 text-sm leading-relaxed text-slate-900">
                    {detail.explanation}
                  </p>
                </div>

                <div>
                  <h4 className="font-semibold uppercase tracking-wide text-slate-500">
                    Structured Dispute Summary
                  </h4>
                  <p className="mt-1.5 rounded-md border border-slate-100 bg-white p-3 text-sm leading-relaxed text-slate-800">
                    {detail.structured_summary ?? (
                      <span className="italic text-slate-400">
                        Not provided on this case record.
                      </span>
                    )}
                  </p>
                </div>

                <div>
                  <h4 className="font-semibold uppercase tracking-wide text-slate-500">
                    Requested Resolution
                  </h4>
                  <p className="mt-1 text-sm text-slate-800">
                    {detail.requested_resolution ?? (
                      <span className="italic text-slate-400">Not specified</span>
                    )}
                  </p>
                </div>
              </div>
            </section>

            <section
              aria-label="Conversation Reference & Metadata"
              className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                <MessageSquare className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Conversation Reference
                </h3>
              </div>

              <dl className="mt-4 space-y-3 text-xs">
                <div>
                  <dt className="text-slate-500">Conversation ID</dt>
                  <dd className="mt-0.5 font-mono font-semibold text-slate-900">
                    #{detail.conversation_id}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Opaque Session Reference</dt>
                  <dd
                    className="mt-0.5 break-all font-mono text-[11px] text-slate-800"
                    title={detail.session_reference}
                  >
                    {detail.session_reference}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Draft Record ID</dt>
                  <dd className="mt-0.5 font-mono text-slate-800">
                    {detail.draft_id !== null ? `#${detail.draft_id}` : '—'}
                  </dd>
                </div>
              </dl>

              <div className="mt-4">
                <Link
                  to={`/ops/conversations/${detail.conversation_id}`}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-medium text-indigo-800 transition hover:bg-indigo-100"
                >
                  Inspect conversation #{detail.conversation_id}
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
            </section>
          </div>

          {/* Section E: Lifecycle Events */}
          <section
            aria-label="Case Lifecycle Events"
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Lifecycle Events
                </h3>
              </div>
              <span className="font-mono text-xs text-slate-500">
                {detail.lifecycle_events.length} event(s)
              </span>
            </div>

            {detail.lifecycle_events.length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">
                No lifecycle events recorded for this conversation.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                    <tr>
                      <th scope="col" className="px-4 py-2.5">
                        Timestamp (UTC)
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Event Type
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Status
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Summary
                      </th>
                      <th scope="col" className="px-4 py-2.5 text-right">
                        Duration
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {detail.lifecycle_events.map((ev) => (
                      <tr key={ev.event_id} className="hover:bg-slate-50/70">
                        <td className="whitespace-nowrap px-4 py-2.5 text-slate-600">
                          {formatTimestamp(ev.created_at)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[11px] font-medium text-slate-900">
                          {ev.event_type}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              ev.event_status === 'FAILED'
                                ? 'bg-rose-50 text-rose-800'
                                : 'bg-emerald-50 text-emerald-800'
                            }`}
                          >
                            {ev.event_status}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-slate-700">
                          <div>{ev.output_summary ?? ev.input_summary ?? '—'}</div>
                          {ev.error_code ? (
                            <div className="mt-0.5 font-mono text-[11px] text-rose-700">
                              {ev.error_code}
                            </div>
                          ) : null}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-right font-mono text-slate-500">
                          {ev.duration_ms !== null ? `${ev.duration_ms} ms` : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
