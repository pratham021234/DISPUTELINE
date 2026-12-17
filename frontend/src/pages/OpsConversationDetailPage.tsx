import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Cpu,
  FileText,
  FilterX,
  GitBranch,
  Info,
  Layers,
  MessageSquare,
  Search,
  ShieldCheck,
  User,
} from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type {
  OpsCandidateItem,
  OpsConversationDetailResponse,
  OpsDraftHistoryItem,
  OpsEventItem,
  OpsEventListParams,
  OpsEventListResponse,
  OpsMessageItem,
  OpsProcessingRecordItem,
} from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { CaseStatusBadge, SimulatedCaseBadge } from '../components/ops/CaseStatusBadge';
import { ConversationStateBadge } from '../components/ops/ConversationStateBadge';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';
import {
  formatCurrencyAmount,
  formatEnumLabel,
  formatTimestamp,
  truncateReference,
} from '../utils/formatters';

const MESSAGE_PAGE_SIZE = 50;
const EVENT_PAGE_SIZE = 20;

const KNOWN_EVENT_TYPES = [
  'CONVERSATION_CREATED',
  'MESSAGE_RECEIVED',
  'STATE_TRANSITION',
  'VALIDATION_FAILED',
  'TRANSACTION_SEARCH_STARTED',
  'TRANSACTION_SEARCH_COMPLETED',
  'TRANSACTION_SEARCH_EMPTY',
  'TRANSACTION_SELECTED',
  'UNDERSTANDING_STARTED',
  'UNDERSTANDING_COMPLETED',
  'UNDERSTANDING_FAILED',
  'INVALID_MODEL_OUTPUT',
  'ORCHESTRATION_STARTED',
  'ORCHESTRATION_LEASE_RECOVERED',
  'ORCHESTRATION_LEASE_EXPIRED',
  'ORCHESTRATION_COMPLETED',
  'ORCHESTRATION_FAILED',
  'CONTEXT_UPDATED',
  'CLARIFICATION_REQUESTED',
  'TRANSACTION_SEARCH_TRIGGERED',
  'TRANSACTION_CANDIDATES_PRESENTED',
  'NO_TRANSACTIONS_FOUND',
  'EXPLANATION_COLLECTED',
  'DRAFT_PREPARED',
  'DRAFT_CORRECTED',
  'CONFIRMATION_REQUESTED',
  'CONFIRMATION_CONFIRMED',
  'CONFIRMATION_CANCELLED',
  'CONFIRMATION_INVALIDATED',
  'CONFIRMATION_EXPIRED',
  'DISPUTE_CASE_CREATED',
] as const;

const KNOWN_EVENT_STATUSES = ['SUCCESS', 'FAILED'] as const;

const CANDIDATE_STATUS_STYLES: Record<string, string> = {
  SELECTED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  CANDIDATE: 'border-sky-200 bg-sky-50 text-sky-800',
  NOT_SELECTED: 'border-slate-200 bg-slate-100 text-slate-600',
};

const PROCESSING_STATUS_STYLES: Record<string, string> = {
  COMPLETED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  FAILED: 'border-rose-200 bg-rose-50 text-rose-800',
  FAILED_RETRYABLE: 'border-amber-200 bg-amber-50 text-amber-800',
  PROCESSING: 'border-sky-200 bg-sky-50 text-sky-800',
  ABANDONED: 'border-orange-200 bg-orange-50 text-orange-800',
};

const CONFIRMATION_STATUS_STYLES: Record<string, string> = {
  CONFIRMED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  PENDING: 'border-amber-200 bg-amber-50 text-amber-800',
  CANCELLED: 'border-slate-200 bg-slate-100 text-slate-700',
  INVALIDATED: 'border-orange-200 bg-orange-50 text-orange-800',
  EXPIRED: 'border-rose-200 bg-rose-50 text-rose-800',
};

const DRAFT_STATUS_STYLES: Record<string, string> = {
  READY_FOR_REVIEW: 'border-indigo-200 bg-indigo-50 text-indigo-800',
  NEEDS_CLARIFICATION: 'border-amber-200 bg-amber-50 text-amber-800',
  CONFIRMED: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  SUPERSEDED: 'border-slate-200 bg-slate-100 text-slate-600',
  CANCELLED: 'border-rose-200 bg-rose-50 text-rose-800',
};

const MILESTONE_TIMELINE_EVENT_TYPES = new Set<string>([
  'CONVERSATION_CREATED',
  'STATE_TRANSITION',
  'TRANSACTION_SEARCH_COMPLETED',
  'TRANSACTION_SEARCH_EMPTY',
  'TRANSACTION_SELECTED',
  'UNDERSTANDING_FAILED',
  'INVALID_MODEL_OUTPUT',
  'ORCHESTRATION_FAILED',
  'ORCHESTRATION_LEASE_RECOVERED',
  'ORCHESTRATION_LEASE_EXPIRED',
  'DRAFT_PREPARED',
  'DRAFT_CORRECTED',
  'CONFIRMATION_REQUESTED',
  'CONFIRMATION_CONFIRMED',
  'CONFIRMATION_CANCELLED',
  'CONFIRMATION_INVALIDATED',
  'CONFIRMATION_EXPIRED',
  'DISPUTE_CASE_CREATED',
  'VALIDATION_FAILED',
]);

type TimelineEntry =
  | {
      kind: 'message';
      sortTime: number;
      sortTieBreak: number;
      message: OpsMessageItem;
      relatedProcess: OpsProcessingRecordItem | null;
    }
  | {
      kind: 'event';
      sortTime: number;
      sortTieBreak: number;
      event: OpsEventItem;
    };

export interface OpsConversationDetailPageProps {
  fetchConversationDetail?: (
    apiKey: string,
    conversationId: number,
    params?: {
      message_limit?: number;
      message_offset?: number;
      event_limit?: number;
      event_offset?: number;
    },
    options?: { signal?: AbortSignal },
  ) => Promise<OpsConversationDetailResponse>;
  fetchConversationEvents?: (
    apiKey: string,
    conversationId: number,
    params?: OpsEventListParams,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsEventListResponse>;
  onUnauthorized?: (message: string) => void;
}

function DetailSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading conversation journey"
      className="space-y-4"
    >
      <span className="sr-only">Loading conversation journey details...</span>
      <div className="h-32 animate-pulse rounded-lg border border-slate-200 bg-white p-5" />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="h-56 animate-pulse rounded-lg border border-slate-200 bg-white p-5 lg:col-span-2" />
        <div className="h-56 animate-pulse rounded-lg border border-slate-200 bg-white p-5" />
      </div>
      <div className="h-44 animate-pulse rounded-lg border border-slate-200 bg-white p-5" />
    </div>
  );
}

function formatProvenanceValue(value: unknown): string {
  if (value === null || value === undefined) {
    return 'Unknown';
  }
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value);
  }
  if (Array.isArray(value)) {
    return value.map((item) => formatProvenanceValue(item)).join(', ');
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) {
      return '—';
    }
    return entries
      .map(([k, v]) => `${formatEnumLabel(k)}: ${formatProvenanceValue(v)}`)
      .join(' · ');
  }
  return String(value);
}

function StatusPill({
  value,
  styles,
}: {
  value: string;
  styles: Record<string, string>;
}) {
  const tone = styles[value] ?? 'border-slate-200 bg-slate-100 text-slate-700';
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${tone}`}
    >
      {formatEnumLabel(value)}
    </span>
  );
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

function ProvenancePanel({
  provenance,
  title = 'Field Provenance',
}: {
  provenance: Record<string, unknown>;
  title?: string;
}) {
  const entries = Object.entries(provenance);
  if (entries.length === 0) {
    return null;
  }

  return (
    <div className="rounded-md border border-slate-200 bg-slate-50/80 p-3">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {title}
      </h4>
      <dl className="mt-2 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
        {entries.map(([field, meta]) => (
          <div key={field} className="rounded border border-slate-200 bg-white px-2.5 py-1.5">
            <dt className="font-medium text-slate-700">{formatEnumLabel(field)}</dt>
            <dd className="mt-0.5 text-[11px] text-slate-500">
              {formatProvenanceValue(meta)}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function OpsConversationDetailPage({
  fetchConversationDetail = opsApiClient.getConversationDetail,
  fetchConversationEvents = opsApiClient.listConversationEvents,
  onUnauthorized,
}: OpsConversationDetailPageProps) {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const { apiKey, logout } = useOpsAuth();

  const parsedConversationId = useMemo(() => {
    if (!conversationId || !/^\d+$/.test(conversationId)) {
      return null;
    }
    const parsed = Number(conversationId);
    if (!Number.isSafeInteger(parsed) || parsed <= 0) {
      return null;
    }
    return parsed;
  }, [conversationId]);

  const [detail, setDetail] = useState<OpsConversationDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<OpsApiError | null>(null);

  const [messageOffset, setMessageOffset] = useState(0);

  // Separate bounded & filterable event log state (`GET /api/v1/ops/conversations/{id}/events`)
  const [eventsOverride, setEventsOverride] = useState<OpsEventListResponse | null>(null);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [eventsError, setEventsError] = useState<OpsApiError | null>(null);
  const [eventTypeFilter, setEventTypeFilter] = useState('');
  const [eventStatusFilter, setEventStatusFilter] = useState('');
  const [eventOffset, setEventOffset] = useState(0);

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

  // Reset per-conversation state synchronously during route change so old data never flashes.
  const [trackedRouteId, setTrackedRouteId] = useState<string | undefined>(conversationId);
  if (trackedRouteId !== conversationId) {
    setTrackedRouteId(conversationId);
    setDetail(null);
    setError(null);
    setMessageOffset(0);
    setEventsOverride(null);
    setEventsError(null);
    setEventTypeFilter('');
    setEventStatusFilter('');
    setEventOffset(0);
    setLoading(parsedConversationId !== null);
  }

  const loadDetail = useCallback(
    async (signal?: AbortSignal, isManualRefresh = false) => {
      if (!apiKey || parsedConversationId === null) {
        setLoading(false);
        return;
      }

      if (isManualRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);

      try {
        const result = await fetchConversationDetail(
          apiKey,
          parsedConversationId,
          {
            message_limit: MESSAGE_PAGE_SIZE,
            message_offset: messageOffset,
            event_limit: EVENT_PAGE_SIZE,
            event_offset: 0,
          },
          { signal },
        );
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
        const apiError =
          err instanceof OpsApiError
            ? err
            : new OpsApiError(
                'http',
                null,
                'UNKNOWN_ERROR',
                'Unable to load conversation details.',
              );

        if (apiError.kind === 'unauthorized') {
          handleAuthFailure(apiError);
          return;
        }
        setError(apiError);
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [apiKey, fetchConversationDetail, handleAuthFailure, messageOffset, parsedConversationId],
  );

  const hasCustomEventsQuery =
    eventTypeFilter !== '' || eventStatusFilter !== '' || eventOffset > 0;

  const loadFilteredEvents = useCallback(
    async (signal?: AbortSignal) => {
      if (!apiKey || parsedConversationId === null || !hasCustomEventsQuery) {
        setEventsOverride(null);
        setEventsError(null);
        setEventsLoading(false);
        return;
      }

      setEventsLoading(true);
      setEventsError(null);

      try {
        const result = await fetchConversationEvents(
          apiKey,
          parsedConversationId,
          {
            limit: EVENT_PAGE_SIZE,
            offset: eventOffset,
            ...(eventTypeFilter ? { event_type: eventTypeFilter } : {}),
            ...(eventStatusFilter ? { event_status: eventStatusFilter } : {}),
          },
          { signal },
        );
        if (signal?.aborted) {
          return;
        }
        setEventsOverride(result);
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === 'AbortError') {
          return;
        }
        const apiError =
          err instanceof OpsApiError
            ? err
            : new OpsApiError(
                'http',
                null,
                'UNKNOWN_ERROR',
                'Unable to load conversation events.',
              );

        if (apiError.kind === 'unauthorized') {
          handleAuthFailure(apiError);
          return;
        }
        setEventsError(apiError);
      } finally {
        if (!signal?.aborted) {
          setEventsLoading(false);
        }
      }
    },
    [
      apiKey,
      eventOffset,
      eventStatusFilter,
      eventTypeFilter,
      fetchConversationEvents,
      handleAuthFailure,
      hasCustomEventsQuery,
      parsedConversationId,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadDetail(controller.signal, false);
    return () => {
      controller.abort();
    };
  }, [loadDetail]);

  useEffect(() => {
    const controller = new AbortController();
    void loadFilteredEvents(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadFilteredEvents]);

  const handleRefresh = useCallback(() => {
    void loadDetail(undefined, true);
    if (hasCustomEventsQuery) {
      void loadFilteredEvents(undefined);
    }
  }, [hasCustomEventsQuery, loadDetail, loadFilteredEvents]);

  const headerRefresh = useOpsHeaderRefresh();
  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleRefresh, loading || refreshing || eventsLoading);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleRefresh, loading, refreshing, eventsLoading]);

  const groupedCandidates = useMemo(() => {
    if (!detail) {
      return [];
    }
    const groups = new Map<string, OpsCandidateItem[]>();
    for (const candidate of detail.transaction_candidates) {
      const existing = groups.get(candidate.search_reference);
      if (existing) {
        existing.push(candidate);
      } else {
        groups.set(candidate.search_reference, [candidate]);
      }
    }
    return Array.from(groups.entries()).map(([searchReference, candidates]) => ({
      searchReference,
      candidates,
    }));
  }, [detail]);

  const processByMessageId = useMemo(() => {
    const map = new Map<number, OpsProcessingRecordItem>();
    if (!detail) {
      return map;
    }
    for (const record of detail.processing_records) {
      map.set(record.message_id, record);
      if (record.assistant_message_id !== null) {
        map.set(record.assistant_message_id, record);
      }
    }
    return map;
  }, [detail]);

  const timelineEntries = useMemo<TimelineEntry[]>(() => {
    if (!detail) {
      return [];
    }
    const entries: TimelineEntry[] = [];

    for (const msg of detail.messages) {
      const ts = Date.parse(msg.created_at);
      entries.push({
        kind: 'message',
        sortTime: Number.isNaN(ts) ? 0 : ts,
        sortTieBreak: msg.message_id,
        message: msg,
        relatedProcess: processByMessageId.get(msg.message_id) ?? null,
      });
    }

    for (const ev of detail.events) {
      if (!MILESTONE_TIMELINE_EVENT_TYPES.has(ev.event_type) && ev.event_status !== 'FAILED') {
        continue;
      }
      const ts = Date.parse(ev.created_at);
      entries.push({
        kind: 'event',
        sortTime: Number.isNaN(ts) ? 0 : ts,
        sortTieBreak: ev.event_id + 1_000_000,
        event: ev,
      });
    }

    entries.sort((a, b) => {
      if (a.sortTime !== b.sortTime) {
        return a.sortTime - b.sortTime;
      }
      return a.sortTieBreak - b.sortTieBreak;
    });

    return entries;
  }, [detail, processByMessageId]);

  const searchEvents = useMemo(() => {
    if (!detail) {
      return [];
    }
    return detail.events.filter(
      (ev) =>
        ev.event_type.startsWith('TRANSACTION_') ||
        ev.event_type === 'NO_TRANSACTIONS_FOUND',
    );
  }, [detail]);

  const understandingEvents = useMemo(() => {
    if (!detail) {
      return [];
    }
    return detail.events.filter(
      (ev) =>
        ev.event_type.startsWith('UNDERSTANDING_') ||
        ev.event_type === 'INVALID_MODEL_OUTPUT' ||
        ev.event_type.startsWith('ORCHESTRATION_'),
    );
  }, [detail]);

  const availableEventTypeOptions = useMemo(() => {
    const set = new Set<string>(KNOWN_EVENT_TYPES);
    if (detail) {
      for (const ev of detail.events) {
        set.add(ev.event_type);
      }
    }
    return Array.from(set);
  }, [detail]);

  const displayedEvents = hasCustomEventsQuery
    ? (eventsOverride?.items ?? [])
    : (detail?.events ?? []);
  const displayedEventsTotal = hasCustomEventsQuery
    ? (eventsOverride?.total ?? 0)
    : (detail?.events_total ?? 0);
  const displayedEventsLimit = hasCustomEventsQuery
    ? (eventsOverride?.limit ?? EVENT_PAGE_SIZE)
    : (detail?.events_limit ?? EVENT_PAGE_SIZE);
  const displayedEventsOffset = hasCustomEventsQuery
    ? (eventsOverride?.offset ?? eventOffset)
    : (detail?.events_offset ?? 0);
  const displayedEventsHasMore = hasCustomEventsQuery
    ? (eventsOverride?.has_more ?? false)
    : (detail?.events_has_more ?? false);

  const hasProcessingFailures = useMemo(() => {
    if (!detail) {
      return false;
    }
    return detail.processing_records.some(
      (rec) => rec.status !== 'COMPLETED' || rec.error_code !== null,
    );
  }, [detail]);

  if (parsedConversationId === null) {
    return (
      <div className="space-y-4">
        <div className="flex items-center gap-3">
          <Link
            to="/ops/conversations"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Conversations
          </Link>
        </div>
        <OpsErrorPanel
          error={
            new OpsApiError(
              'validation',
              422,
              'INVALID_CONVERSATION_ID',
              'The requested conversation identifier must be a positive numeric conversation ID.',
            )
          }
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Breadcrumb & Top Navigation */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <Link
            to="/ops/conversations"
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Conversations
          </Link>
          <Link
            to="/ops"
            className="text-xs font-medium text-slate-500 hover:text-slate-800"
          >
            Operations Overview
          </Link>
          {detail?.case && (
            <Link
              to={`/ops/cases/${encodeURIComponent(detail.case.case_reference)}`}
              className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-800 hover:bg-indigo-100"
            >
              View Case {detail.case.case_reference}
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </Link>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {detail?.case && <SimulatedCaseBadge isSimulated={detail.case.is_simulated} />}
          <button
            type="button"
            onClick={handleRefresh}
            disabled={loading || refreshing}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {refreshing ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>
      </div>

      {detail?.simulation_notice && (
        <SimulationNoticeBanner notice={detail.simulation_notice} />
      )}

      {loading && !detail && <DetailSkeleton />}

      {!loading && error && (
        <OpsErrorPanel
          error={error}
          onRetry={() => void loadDetail(undefined, true)}
          onReauthenticate={() => logout()}
        />
      )}

      {detail && (
        <div className="space-y-6">
          {/* 1. Conversation Header */}
          <section
            aria-label="Conversation Header"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-col gap-4 border-b border-slate-100 pb-4 lg:flex-row lg:items-start lg:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="font-mono text-xl font-semibold tracking-tight text-slate-900">
                    Conversation #{detail.conversation_id}
                  </h2>
                  <ConversationStateBadge state={detail.current_state} />
                  <span
                    className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                      detail.is_terminal
                        ? 'border-slate-300 bg-slate-100 text-slate-700'
                        : 'border-sky-200 bg-sky-50 text-sky-800'
                    }`}
                  >
                    {detail.is_terminal ? 'Terminal Lifecycle' : 'Active Lifecycle'} ·{' '}
                    {formatEnumLabel(detail.status)}
                  </span>
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Opaque Session Reference:{' '}
                  <span
                    className="break-all font-mono font-medium text-slate-800"
                    title={detail.session_reference}
                  >
                    {detail.session_reference}
                  </span>
                </p>
              </div>

              <div className="grid grid-cols-2 gap-4 text-xs sm:text-right">
                <div>
                  <p className="text-slate-500">Created (UTC)</p>
                  <p className="mt-0.5 font-medium text-slate-900">
                    {formatTimestamp(detail.created_at)}
                  </p>
                </div>
                <div>
                  <p className="text-slate-500">Last Updated (UTC)</p>
                  <p className="mt-0.5 font-medium text-slate-900">
                    {formatTimestamp(detail.updated_at)}
                  </p>
                </div>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-3 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">Messages</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.messages_total}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">Workflow Events</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.events_total}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">Candidates</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.transaction_candidates_total}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">AI Processing</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.processing_records_total}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">Draft Revisions</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.draft_history_total}
                </p>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                <p className="text-slate-500">Confirmations</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-slate-900">
                  {detail.confirmations_total}
                </p>
              </div>
            </div>

            <div className="mt-3 flex items-start gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
              <span>
                Customer synthetic account identity remains server-scoped and is omitted from
                Operations API payloads for account isolation and privacy protection.
              </span>
            </div>
          </section>

          {/* Linked Case Callout (if case created) */}
          <section
            aria-label="Confirmation and Linked Case"
            className="grid grid-cols-1 gap-4 lg:grid-cols-3"
          >
            <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-slate-500" aria-hidden="true" />
                  <h3 className="text-sm font-semibold text-slate-900">
                    Confirmation Lifecycle
                  </h3>
                </div>
                <span className="font-mono text-xs text-slate-500">
                  {detail.confirmations_total} record(s)
                </span>
              </div>

              {detail.confirmations_has_more && (
                <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800">
                  Showing {detail.confirmations.length} of {detail.confirmations_total}{' '}
                  confirmations (bounded inspection slice).
                </p>
              )}

              {detail.confirmations.length === 0 ? (
                <p className="mt-4 text-xs text-slate-500">
                  No confirmation attempts have been requested for this conversation yet.
                </p>
              ) : (
                <div className="mt-3 space-y-2.5">
                  {detail.confirmations.map((conf) => (
                    <div
                      key={conf.confirmation_id}
                      className="rounded-md border border-slate-200 bg-slate-50/70 p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold text-slate-900">
                            Confirmation #{conf.confirmation_id}
                          </span>
                          <StatusPill value={conf.status} styles={CONFIRMATION_STATUS_STYLES} />
                          <span className="font-mono text-[11px] text-slate-600">
                            Draft #{conf.draft_id} (v{conf.draft_version})
                          </span>
                        </div>
                        {conf.dispute_case_id !== null && (
                          <span className="font-mono text-[11px] text-emerald-700">
                            Case Record #{conf.dispute_case_id}
                          </span>
                        )}
                      </div>
                      <dl className="mt-2 grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
                        <div>
                          <dt className="text-slate-500">Requested</dt>
                          <dd className="text-slate-800">{formatTimestamp(conf.created_at)}</dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">Expires</dt>
                          <dd className="text-slate-800">{formatTimestamp(conf.expires_at)}</dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">Confirmed</dt>
                          <dd className="text-slate-800">
                            {conf.confirmed_at ? formatTimestamp(conf.confirmed_at) : '—'}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">Cancelled / Invalidated</dt>
                          <dd className="text-slate-800">
                            {conf.cancelled_at
                              ? formatTimestamp(conf.cancelled_at)
                              : conf.invalidated_at
                                ? formatTimestamp(conf.invalidated_at)
                                : '—'}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                <CheckCircle2 className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Associated Dispute Case
                </h3>
              </div>

              {detail.case ? (
                <div className="mt-4 space-y-3 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-slate-900">
                      {detail.case.case_reference}
                    </span>
                    <CaseStatusBadge status={detail.case.status} />
                  </div>
                  <SimulatedCaseBadge isSimulated={detail.case.is_simulated} />
                  <dl className="grid grid-cols-1 gap-2">
                    <div>
                      <dt className="text-slate-500">Issue Category</dt>
                      <dd className="font-medium text-slate-900">
                        {formatEnumLabel(detail.case.issue_category)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Disputed Amount</dt>
                      <dd className="font-mono font-semibold text-slate-900">
                        {formatCurrencyAmount(
                          detail.case.disputed_amount,
                          detail.case.currency,
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Confirmed At</dt>
                      <dd className="text-slate-800">
                        {formatTimestamp(detail.case.confirmed_at)}
                      </dd>
                    </div>
                  </dl>
                  <Link
                    to={`/ops/cases/${encodeURIComponent(detail.case.case_reference)}`}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-medium text-indigo-800 transition hover:bg-indigo-100"
                  >
                    Open Case Detail ({detail.case.case_reference})
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                </div>
              ) : (
                <p className="mt-4 text-xs text-slate-500">
                  No simulated dispute case has been created for this conversation yet.
                </p>
              )}
            </div>
          </section>

          {/* 2. Unified Chronological Customer Journey Timeline */}
          <section
            aria-label="Conversation Timeline"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-col gap-2 border-b border-slate-100 pb-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Customer Journey &amp; Message Timeline
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Chronological customer and assistant messages merged with workflow milestones.
                  </p>
                </div>
              </div>
              <span className="font-mono text-xs text-slate-500">
                Showing {detail.messages.length} of {detail.messages_total} message(s)
              </span>
            </div>

            {timelineEntries.length === 0 ? (
              <p className="py-8 text-center text-xs text-slate-500">
                No messages or workflow milestones recorded for this conversation yet.
              </p>
            ) : (
              <ol className="mt-4 space-y-3">
                {timelineEntries.map((entry) => {
                  if (entry.kind === 'message') {
                    const { message, relatedProcess } = entry;
                    const isCustomer =
                      message.role.toUpperCase() === 'CUSTOMER' ||
                      message.role.toUpperCase() === 'USER';

                    return (
                      <li
                        key={`msg-${message.message_id}`}
                        className={`rounded-md border p-3.5 ${
                          isCustomer
                            ? 'border-sky-200 bg-sky-50/40'
                            : 'border-slate-200 bg-slate-50/60'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                                isCustomer
                                  ? 'border-sky-300 bg-sky-100 text-sky-900'
                                  : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                              }`}
                            >
                              {isCustomer ? (
                                <User className="h-3 w-3" aria-hidden="true" />
                              ) : (
                                <Bot className="h-3 w-3" aria-hidden="true" />
                              )}
                              {isCustomer ? 'Customer' : 'Assistant'}
                            </span>
                            <span className="font-mono text-[11px] text-slate-500">
                              Message #{message.message_id}
                            </span>
                            {relatedProcess && (
                              <span className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[10px] text-slate-600">
                                Process #{relatedProcess.process_id} ·{' '}
                                {formatEnumLabel(relatedProcess.status)}
                                {relatedProcess.attempt_count > 1
                                  ? ` (${relatedProcess.attempt_count} attempts)`
                                  : ''}
                              </span>
                            )}
                          </div>
                          <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-500">
                            <Clock className="h-3 w-3" aria-hidden="true" />
                            {formatTimestamp(message.created_at)}
                          </span>
                        </div>
                        <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-900">
                          {message.content}
                        </p>
                      </li>
                    );
                  }

                  const { event } = entry;
                  return (
                    <li
                      key={`ev-${event.event_id}`}
                      className={`rounded-md border px-3.5 py-2.5 text-xs ${
                        event.event_status === 'FAILED'
                          ? 'border-rose-200 bg-rose-50/50'
                          : 'border-dashed border-slate-200 bg-white'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-600">
                            System Event
                          </span>
                          <span className="font-mono font-semibold text-slate-800">
                            {event.event_type}
                          </span>
                          <EventStatusBadge status={event.event_status} />
                          {event.error_code && (
                            <span className="font-mono text-[11px] text-rose-700">
                              {event.error_code}
                            </span>
                          )}
                        </div>
                        <span className="font-mono text-[11px] text-slate-500">
                          {formatTimestamp(event.created_at)}
                        </span>
                      </div>
                      {(event.input_summary || event.output_summary) && (
                        <p className="mt-1 text-[11px] text-slate-600">
                          {event.input_summary ?? '—'}
                          {event.output_summary ? ` → ${event.output_summary}` : ''}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ol>
            )}

            {(detail.messages_has_more || messageOffset > 0) && (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-xs text-slate-600">
                <span>
                  Messages {detail.messages_total === 0 ? 0 : messageOffset + 1}–
                  {messageOffset + detail.messages.length} of {detail.messages_total}
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={messageOffset === 0 || loading}
                    onClick={() =>
                      setMessageOffset((prev) => Math.max(0, prev - MESSAGE_PAGE_SIZE))
                    }
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                    Previous messages
                  </button>
                  <button
                    type="button"
                    disabled={!detail.messages_has_more || loading}
                    onClick={() => setMessageOffset((prev) => prev + MESSAGE_PAGE_SIZE)}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Next messages
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            )}
          </section>

          {/* 3. Extracted Conversation Context & Provenance */}
          <section
            aria-label="Extracted Context and Provenance"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Layers className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Extracted Conversation Context
                </h3>
              </div>
              {detail.extracted_context && (
                <span className="font-mono text-xs text-slate-500">
                  Context v{detail.extracted_context.context_version} · Updated{' '}
                  {formatTimestamp(detail.extracted_context.updated_at)}
                </span>
              )}
            </div>

            {!detail.extracted_context ? (
              <p className="mt-4 text-xs text-slate-500">
                No extracted conversation context has been persisted for this conversation yet.
              </p>
            ) : (
              <div className="mt-4 space-y-4">
                <dl className="grid grid-cols-1 gap-4 text-xs sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <dt className="text-slate-500">Issue Category</dt>
                    <dd className="mt-0.5 font-medium text-slate-900">
                      {detail.extracted_context.issue_category ? (
                        formatEnumLabel(detail.extracted_context.issue_category)
                      ) : (
                        <span className="italic text-slate-400">Unknown / Not collected</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Merchant</dt>
                    <dd className="mt-0.5 font-medium text-slate-900">
                      {detail.extracted_context.merchant ?? (
                        <span className="italic text-slate-400">Unknown / Not collected</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Amount</dt>
                    <dd className="mt-0.5 font-mono font-medium text-slate-900">
                      {detail.extracted_context.amount !== null ? (
                        formatCurrencyAmount(
                          detail.extracted_context.amount,
                          detail.extracted_context.currency,
                        )
                      ) : (
                        <span className="font-sans italic text-slate-400">
                          Unknown / Not collected
                        </span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Transaction Date</dt>
                    <dd className="mt-0.5 text-slate-900">
                      {detail.extracted_context.transaction_date ?? (
                        <span className="italic text-slate-400">Unknown / Not collected</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Payment Method</dt>
                    <dd className="mt-0.5 text-slate-900">
                      {detail.extracted_context.payment_method ?? (
                        <span className="italic text-slate-400">Unknown / Not collected</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Currency</dt>
                    <dd className="mt-0.5 font-mono text-slate-900">
                      {detail.extracted_context.currency ?? (
                        <span className="font-sans italic text-slate-400">Unknown</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Latest Customer Message ID</dt>
                    <dd className="mt-0.5 font-mono text-slate-900">
                      {detail.extracted_context.latest_customer_message_id !== null
                        ? `#${detail.extracted_context.latest_customer_message_id}`
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Description Context</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {detail.extracted_context.description ?? (
                        <span className="italic text-slate-400">Not collected</span>
                      )}
                    </dd>
                  </div>
                </dl>

                <div>
                  <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    Fields Requiring Clarification
                  </h4>
                  {detail.extracted_context.fields_requiring_clarification.length === 0 ? (
                    <p className="mt-1 text-xs text-slate-500">
                      None currently flagged for clarification.
                    </p>
                  ) : (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {detail.extracted_context.fields_requiring_clarification.map((field) => (
                        <span
                          key={field}
                          className="inline-flex items-center rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800"
                        >
                          {formatEnumLabel(field)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <ProvenancePanel
                  provenance={detail.extracted_context.field_provenance}
                  title="Context Field Provenance"
                />
              </div>
            )}
          </section>

          {/* 4. Transaction Discovery & Candidate Selection */}
          <section
            aria-label="Transaction Discovery and Candidates"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Search className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Transaction Discovery &amp; Candidate Selection
                </h3>
              </div>
              <span className="font-mono text-xs text-slate-500">
                {detail.transaction_candidates_total} candidate(s) · {searchEvents.length}{' '}
                search event(s)
              </span>
            </div>

            <div className="mt-3 flex items-start gap-2 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-[11px] text-sky-900">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-700" aria-hidden="true" />
              <span>
                Match scores are deterministic backend ranking signals against customer-provided
                criteria. A high score is never proof of transaction identity or fraud.
              </span>
            </div>

            {detail.transaction_candidates_has_more && (
              <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800">
                Showing {detail.transaction_candidates.length} of{' '}
                {detail.transaction_candidates_total} transaction candidates (bounded collection).
              </p>
            )}

            {groupedCandidates.length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No transaction candidates have been persisted for this conversation.
              </p>
            ) : (
              <div className="mt-4 space-y-4">
                {groupedCandidates.map((group) => (
                  <div
                    key={group.searchReference}
                    className="overflow-hidden rounded-md border border-slate-200"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3.5 py-2 text-xs">
                      <span className="font-mono font-medium text-slate-800">
                        Search Batch: {group.searchReference}
                      </span>
                      <span className="text-slate-500">
                        {group.candidates.length} candidate(s)
                      </span>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                        <thead className="bg-white text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          <tr>
                            <th scope="col" className="px-3.5 py-2.5">
                              Status
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Transaction Ref
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Merchant
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Amount
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Method / Date
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Ranking Score (Signal Only)
                            </th>
                            <th scope="col" className="px-3.5 py-2.5">
                              Match Reasons
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {group.candidates.map((candidate) => (
                            <tr
                              key={candidate.candidate_id}
                              className={
                                candidate.candidate_status === 'SELECTED'
                                  ? 'bg-emerald-50/40'
                                  : undefined
                              }
                            >
                              <td className="whitespace-nowrap px-3.5 py-2.5">
                                <StatusPill
                                  value={candidate.candidate_status}
                                  styles={CANDIDATE_STATUS_STYLES}
                                />
                                {candidate.selected_at && (
                                  <p className="mt-1 text-[10px] text-emerald-700">
                                    Selected {formatTimestamp(candidate.selected_at)}
                                  </p>
                                )}
                              </td>
                              <td
                                className="whitespace-nowrap px-3.5 py-2.5 font-mono text-slate-800"
                                title={candidate.transaction_reference}
                              >
                                {truncateReference(candidate.transaction_reference, 22)}
                              </td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 font-medium text-slate-900">
                                {candidate.merchant}
                              </td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 font-mono font-medium text-slate-900">
                                {formatCurrencyAmount(candidate.amount, candidate.currency)}
                              </td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 text-slate-700">
                                <div>
                                  {candidate.payment_method} ·{' '}
                                  {formatEnumLabel(candidate.transaction_status)}
                                </div>
                                <div className="text-[11px] text-slate-500">
                                  {formatTimestamp(candidate.transaction_date)}
                                </div>
                              </td>
                              <td className="whitespace-nowrap px-3.5 py-2.5 font-mono font-semibold text-slate-900">
                                {candidate.match_score}
                              </td>
                              <td className="px-3.5 py-2.5 text-slate-600">
                                {candidate.match_reasons.length === 0 ? (
                                  '—'
                                ) : (
                                  <ul className="list-inside list-disc space-y-0.5 text-[11px]">
                                    {candidate.match_reasons.map((reason, idx) => (
                                      <li key={idx}>{reason}</li>
                                    ))}
                                  </ul>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {searchEvents.length > 0 && (
              <div className="mt-4 border-t border-slate-100 pt-3">
                <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Transaction Search &amp; Selection Audit Events
                </h4>
                <ul className="mt-2 space-y-1.5 text-xs">
                  {searchEvents.map((ev) => (
                    <li
                      key={ev.event_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-1.5"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium text-slate-800">
                          {ev.event_type}
                        </span>
                        <EventStatusBadge status={ev.event_status} />
                        <span className="text-[11px] text-slate-600">
                          {ev.output_summary ?? ev.input_summary ?? '—'}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-slate-500">
                        {formatTimestamp(ev.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* 5. Dispute Explanation & Draft History */}
          <section
            aria-label="Dispute Explanation and Draft History"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Dispute Explanation &amp; Draft History
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Customer-supplied explanation wording is kept separate from AI-generated
                    summaries.
                  </p>
                </div>
              </div>
              <span className="font-mono text-xs text-slate-500">
                {detail.draft_history_total} draft version(s)
              </span>
            </div>

            {detail.draft_history_has_more && (
              <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800">
                Showing {detail.draft_history.length} of {detail.draft_history_total} draft
                revisions (bounded inspection slice).
              </p>
            )}

            {detail.draft_history.length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No dispute drafts have been prepared for this conversation yet.
              </p>
            ) : (
              <div className="mt-4 space-y-4">
                {detail.draft_history.map((draft: OpsDraftHistoryItem) => (
                  <article
                    key={draft.draft_id}
                    className="rounded-md border border-slate-200 bg-slate-50/50 p-4 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-semibold text-slate-900">
                          Draft v{draft.draft_version}
                        </span>
                        <StatusPill value={draft.status} styles={DRAFT_STATUS_STYLES} />
                        <span className="rounded border border-slate-200 bg-white px-2 py-0.5 font-medium text-slate-700">
                          {formatEnumLabel(draft.issue_category)}
                        </span>
                        {draft.draft_reference && (
                          <span className="font-mono text-[11px] text-slate-500">
                            {draft.draft_reference}
                          </span>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-slate-500">
                        Created {formatTimestamp(draft.created_at)} · Updated{' '}
                        {formatTimestamp(draft.updated_at)}
                      </span>
                    </div>

                    <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
                      <div>
                        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                          Customer&apos;s Original Explanation (Verbatim)
                        </h4>
                        <p className="mt-1 whitespace-pre-wrap rounded border border-slate-200 bg-white p-2.5 text-sm leading-relaxed text-slate-900">
                          {draft.explanation}
                        </p>
                      </div>
                      <div>
                        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                          AI-Generated Structured Summary
                        </h4>
                        <p className="mt-1 whitespace-pre-wrap rounded border border-slate-200 bg-white p-2.5 text-sm leading-relaxed text-slate-800">
                          {draft.structured_summary ?? (
                            <span className="italic text-slate-400">
                              No structured summary generated for this version.
                            </span>
                          )}
                        </p>
                      </div>
                    </div>

                    <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                      <div>
                        <dt className="text-slate-500">Expected Outcome</dt>
                        <dd className="mt-0.5 text-slate-800">
                          {draft.expected_outcome ?? '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Actual Outcome</dt>
                        <dd className="mt-0.5 text-slate-800">{draft.actual_outcome ?? '—'}</dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Requested Resolution</dt>
                        <dd className="mt-0.5 text-slate-800">
                          {draft.requested_resolution ?? '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Timeline Details</dt>
                        <dd className="mt-0.5 text-slate-800">
                          {draft.timeline_details ?? '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Merchant Contacted</dt>
                        <dd className="mt-0.5 text-slate-800">
                          {draft.merchant_contacted === null
                            ? 'Unknown'
                            : draft.merchant_contacted
                              ? 'Yes'
                              : 'No'}
                          {draft.merchant_contact_details
                            ? ` — ${draft.merchant_contact_details}`
                            : ''}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Refund / Reversal Details</dt>
                        <dd className="mt-0.5 text-slate-800">
                          {draft.refund_reversal_details ?? '—'}
                        </dd>
                      </div>
                    </dl>

                    {draft.missing_or_unknown_fields.length > 0 && (
                      <div className="mt-3">
                        <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Missing or Unknown Fields:{' '}
                        </span>
                        <span className="inline-flex flex-wrap gap-1.5 align-middle">
                          {draft.missing_or_unknown_fields.map((field) => (
                            <span
                              key={field}
                              className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800"
                            >
                              {formatEnumLabel(field)}
                            </span>
                          ))}
                        </span>
                      </div>
                    )}

                    {draft.transaction_snapshot && (
                      <div className="mt-3 rounded border border-slate-200 bg-white p-2.5">
                        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                          Immutable Selected Transaction Snapshot
                        </h4>
                        <p className="mt-1 text-xs text-slate-800">
                          <span className="font-mono font-medium">
                            {draft.transaction_snapshot.transaction_reference}
                          </span>{' '}
                          · {draft.transaction_snapshot.merchant} ·{' '}
                          <span className="font-mono font-semibold">
                            {formatCurrencyAmount(
                              draft.transaction_snapshot.amount,
                              draft.transaction_snapshot.currency,
                            )}
                          </span>{' '}
                          · {draft.transaction_snapshot.payment_method} ·{' '}
                          {formatTimestamp(draft.transaction_snapshot.transaction_date)}
                        </p>
                      </div>
                    )}

                    <div className="mt-3">
                      <ProvenancePanel
                        provenance={draft.field_provenance}
                        title="Draft Field Provenance"
                      />
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          {/* 6. AI Interpretation & Processing Attempts */}
          <section
            aria-label="AI Processing Records"
            className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-slate-900">
                  AI Interpretation &amp; Message Processing Records
                </h3>
              </div>
              <span className="font-mono text-xs text-slate-500">
                {detail.processing_records_total} processing attempt record(s)
              </span>
            </div>

            {hasProcessingFailures && (
              <div className="mt-3 flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                <AlertTriangle
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700"
                  aria-hidden="true"
                />
                <span>
                  One or more processing attempts recorded a failure or retryable error. Per-turn
                  model errors are isolated and do not automatically fail the entire conversation.
                </span>
              </div>
            )}

            {detail.processing_records_has_more && (
              <p className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800">
                Showing {detail.processing_records.length} of {detail.processing_records_total}{' '}
                processing records (bounded collection).
              </p>
            )}

            {detail.processing_records.length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No AI message processing records have been recorded for this conversation.
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                    <tr>
                      <th scope="col" className="px-3 py-2.5">
                        Process / Msg
                      </th>
                      <th scope="col" className="px-3 py-2.5">
                        Status
                      </th>
                      <th scope="col" className="px-3 py-2.5">
                        Attempts
                      </th>
                      <th scope="col" className="px-3 py-2.5">
                        Response / Result State
                      </th>
                      <th scope="col" className="px-3 py-2.5">
                        Error Code
                      </th>
                      <th scope="col" className="px-3 py-2.5">
                        Created / Completed (UTC)
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {detail.processing_records.map((rec) => (
                      <tr
                        key={rec.process_id}
                        className={rec.error_code ? 'bg-rose-50/40' : undefined}
                      >
                        <td className="whitespace-nowrap px-3 py-2.5">
                          <div className="font-mono font-medium text-slate-900">
                            Process #{rec.process_id}
                          </div>
                          <div
                            className="font-mono text-[11px] text-slate-500"
                            title={rec.message_reference}
                          >
                            Msg #{rec.message_id} ({truncateReference(rec.message_reference, 14)})
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          <StatusPill value={rec.status} styles={PROCESSING_STATUS_STYLES} />
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-slate-800">
                          {rec.attempt_count}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-slate-700">
                          <div>{rec.response_type ? formatEnumLabel(rec.response_type) : '—'}</div>
                          <div className="text-[11px] text-slate-500">
                            {rec.result_state ? formatEnumLabel(rec.result_state) : '—'}
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-rose-700">
                          {rec.error_code ?? <span className="text-slate-400">—</span>}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-[11px] text-slate-600">
                          <div>Created: {formatTimestamp(rec.created_at)}</div>
                          <div>
                            Done:{' '}
                            {rec.completed_at ? formatTimestamp(rec.completed_at) : 'In progress'}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {understandingEvents.length > 0 && (
              <div className="mt-4 border-t border-slate-100 pt-3">
                <h4 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Understanding &amp; Orchestration Audit Summary
                </h4>
                <ul className="mt-2 space-y-1.5 text-xs">
                  {understandingEvents.map((ev) => (
                    <li
                      key={ev.event_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-1.5"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium text-slate-800">
                          {ev.event_type}
                        </span>
                        <EventStatusBadge status={ev.event_status} />
                        {ev.duration_ms !== null && (
                          <span className="font-mono text-[11px] text-slate-500">
                            {ev.duration_ms} ms
                          </span>
                        )}
                        <span className="text-[11px] text-slate-600">
                          {ev.output_summary ?? ev.input_summary ?? '—'}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-slate-500">
                        {formatTimestamp(ev.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* 7. Filterable & Paginated Workflow & Agent Events */}
          <section
            aria-label="Workflow and Agent Events"
            className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm"
          >
            <div className="border-b border-slate-200 px-5 py-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Activity className="h-4 w-4 text-slate-500" aria-hidden="true" />
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">
                      Workflow &amp; Agent Events
                    </h3>
                    <p className="text-[11px] text-slate-500">
                      Sanitized backend audit log with server-side type, status, and pagination
                      queries.
                    </p>
                  </div>
                </div>
                <span className="font-mono text-xs text-slate-500">
                  {displayedEventsTotal} matching event(s)
                </span>
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div>
                  <label
                    htmlFor="event-type-filter"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    Event type
                  </label>
                  <select
                    id="event-type-filter"
                    value={eventTypeFilter}
                    onChange={(e) => {
                      setEventTypeFilter(e.target.value);
                      setEventOffset(0);
                    }}
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-500 focus:outline-none focus:ring-2 focus:ring-slate-500/20"
                  >
                    <option value="">All event types</option>
                    {availableEventTypeOptions.map((evType) => (
                      <option key={evType} value={evType}>
                        {evType}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="event-status-filter"
                    className="block text-[11px] font-medium text-slate-600"
                  >
                    Event status
                  </label>
                  <select
                    id="event-status-filter"
                    value={eventStatusFilter}
                    onChange={(e) => {
                      setEventStatusFilter(e.target.value);
                      setEventOffset(0);
                    }}
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-slate-500 focus:outline-none focus:ring-2 focus:ring-slate-500/20"
                  >
                    <option value="">All statuses</option>
                    {KNOWN_EVENT_STATUSES.map((status) => (
                      <option key={status} value={status}>
                        {formatEnumLabel(status)}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="flex items-end">
                  <button
                    type="button"
                    disabled={!hasCustomEventsQuery}
                    onClick={() => {
                      setEventTypeFilter('');
                      setEventStatusFilter('');
                      setEventOffset(0);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <FilterX className="h-3.5 w-3.5" aria-hidden="true" />
                    Reset event filters
                  </button>
                </div>
              </div>
            </div>

            {eventsError && (
              <div className="p-4">
                <OpsErrorPanel
                  error={eventsError}
                  onRetry={() => void loadFilteredEvents(undefined)}
                  onReauthenticate={() => logout()}
                />
              </div>
            )}

            {eventsLoading ? (
              <p className="p-6 text-center text-xs text-slate-500">
                Loading filtered conversation events...
              </p>
            ) : displayedEvents.length === 0 ? (
              <div className="p-8 text-center">
                <GitBranch className="mx-auto h-6 w-6 text-slate-300" aria-hidden="true" />
                <p className="mt-2 text-xs text-slate-500">
                  No agent or workflow events match the current filter.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                    <tr>
                      <th scope="col" className="px-4 py-2.5">
                        Event Type
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Status
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Input Summary
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Output Summary
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Error / Duration
                      </th>
                      <th scope="col" className="px-4 py-2.5">
                        Timestamp (UTC)
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {displayedEvents.map((ev) => (
                      <tr
                        key={ev.event_id}
                        className={ev.event_status === 'FAILED' ? 'bg-rose-50/40' : undefined}
                      >
                        <td className="whitespace-nowrap px-4 py-2.5 font-mono font-medium text-slate-800">
                          {ev.event_type}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5">
                          <EventStatusBadge status={ev.event_status} />
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {ev.input_summary ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {ev.output_summary ?? '—'}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 font-mono text-[11px] text-slate-600">
                          {ev.error_code ? (
                            <span className="text-rose-700">{ev.error_code}</span>
                          ) : (
                            '—'
                          )}
                          {ev.duration_ms !== null ? ` · ${ev.duration_ms} ms` : ''}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-slate-500">
                          {formatTimestamp(ev.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {(displayedEventsHasMore || displayedEventsOffset > 0 || displayedEventsTotal > displayedEventsLimit) && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600">
                <span>
                  Events {displayedEventsTotal === 0 ? 0 : displayedEventsOffset + 1}–
                  {displayedEventsOffset + displayedEvents.length} of {displayedEventsTotal}
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={displayedEventsOffset === 0 || eventsLoading}
                    onClick={() =>
                      setEventOffset((prev) => Math.max(0, prev - EVENT_PAGE_SIZE))
                    }
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                    Previous events
                  </button>
                  <button
                    type="button"
                    disabled={!displayedEventsHasMore || eventsLoading}
                    onClick={() => setEventOffset((prev) => prev + EVENT_PAGE_SIZE)}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Next events
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
