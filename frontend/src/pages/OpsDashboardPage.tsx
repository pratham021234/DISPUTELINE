import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  Briefcase,
  Clock,
  Cpu,
  FileSearch,
  Inbox,
  MessageSquare,
  RotateCw,
  ShieldAlert,
} from 'lucide-react';
import { opsApiClient, OpsApiError } from '../api/opsClient';
import type { OpsDashboardResponse } from '../api/opsTypes';
import { useOpsAuth } from '../auth/OpsAuthContext';
import { BreakdownListCard } from '../components/ops/BreakdownListCard';
import { MetricCard } from '../components/ops/MetricCard';
import { useOpsHeaderRefresh } from '../components/ops/OpsLayout';
import { OpsDashboardSkeleton, OpsErrorPanel } from '../components/ops/OpsStatePanels';
import { SimulationNoticeBanner } from '../components/ops/SimulationNoticeBanner';

export interface OpsDashboardPageProps {
  fetchDashboard?: (
    apiKey: string,
    options?: { signal?: AbortSignal },
  ) => Promise<OpsDashboardResponse>;
  onUnauthorized?: (message: string) => void;
}

export function OpsDashboardPage({
  fetchDashboard = opsApiClient.getDashboard,
  onUnauthorized,
}: OpsDashboardPageProps) {
  const { apiKey, logout } = useOpsAuth();
  const headerRefresh = useOpsHeaderRefresh();

  const [data, setData] = useState<OpsDashboardResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<OpsApiError | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const loadMetrics = useCallback(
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

      if (mode === 'initial') {
        setLoading(true);
      } else {
        setRefreshing(true);
      }
      setError(null);

      try {
        const result = await fetchDashboard(apiKey, { signal });
        if (signal?.aborted) {
          return;
        }
        setData(result);
        setLastUpdated(new Date());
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
                'Unexpected error loading operations dashboard.',
              );
        setData(null);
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
    [apiKey, fetchDashboard, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadMetrics('initial', controller.signal);
    return () => controller.abort();
  }, [loadMetrics]);

  const handleManualRefresh = useCallback(() => {
    void loadMetrics('refresh');
  }, [loadMetrics]);

  const registerRefresh = headerRefresh?.registerRefresh;
  useEffect(() => {
    if (!registerRefresh) {
      return;
    }
    registerRefresh(handleManualRefresh, loading || refreshing);
    return () => registerRefresh(null, false);
  }, [registerRefresh, handleManualRefresh, loading, refreshing]);

  if (loading && data === null) {
    return <OpsDashboardSkeleton />;
  }

  if (error) {
    return (
      <OpsErrorPanel
        error={error}
        onRetry={handleManualRefresh}
        onReauthenticate={() =>
          logout('Your Operations API key was rejected or expired. Please sign in again.')
        }
      />
    );
  }

  if (!data) {
    return null;
  }

  const isEmptyDatabase =
    data.total_conversations === 0 &&
    data.total_cases === 0 &&
    data.total_agent_events === 0;

  const defs = data.metric_definitions;
  const definitionEntries = Object.entries(defs);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <SimulationNoticeBanner notice={data.simulation_notice} />
        {lastUpdated ? (
          <p className="shrink-0 font-mono text-xs text-slate-500">
            Synced {lastUpdated.toLocaleTimeString()}
          </p>
        ) : null}
      </div>

      {isEmptyDatabase ? (
        <section
          aria-label="Empty operations dataset"
          className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
        >
          <div className="flex items-start gap-3">
            <Inbox className="mt-0.5 h-5 w-5 shrink-0 text-slate-500" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                No simulated dispute activity persisted yet
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                All counters below reflect live zero values returned by the SQLite
                database. Metrics update automatically on refresh as customer dispute
                sessions run.
              </p>
            </div>
          </div>
        </section>
      ) : null}

      {/* Primary KPI Grid (9 core metrics) */}
      <section aria-label="Core operational metrics" className="space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Workload & Intake Overview
        </h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <MetricCard
            label="Total Conversations"
            value={data.total_conversations}
            icon={MessageSquare}
            definition={defs.total_conversations}
            tone="neutral"
          />
          <MetricCard
            label="Nonterminal Conversations"
            value={data.nonterminal_conversations}
            icon={Activity}
            definition={defs.nonterminal_conversations}
            tone={data.nonterminal_conversations > 0 ? 'info' : 'neutral'}
            sublabel="Active intake sessions"
          />
          <MetricCard
            label="Total Simulated Cases"
            value={data.total_cases}
            icon={Briefcase}
            definition={defs.total_cases}
            tone={data.total_cases > 0 ? 'success' : 'neutral'}
            sublabel="Created after explicit confirmation"
          />
          <MetricCard
            label="Total Transaction Searches"
            value={data.total_transaction_searches}
            icon={FileSearch}
            definition={defs.total_transaction_searches}
            tone="info"
            sublabel="Excludes cached replays"
          />
          <MetricCard
            label="Pending Confirmations"
            value={data.pending_confirmations}
            icon={Clock}
            definition={defs.pending_confirmations}
            tone={data.pending_confirmations > 0 ? 'warning' : 'neutral'}
            sublabel="Awaiting customer decision"
          />
          <MetricCard
            label="Total Processing Attempts"
            value={data.total_processing_attempts}
            icon={RotateCw}
            definition={defs.total_processing_attempts}
            tone="neutral"
            sublabel="Includes retries & lease recoveries"
          />
          <MetricCard
            label="Active Processing Records"
            value={data.active_processing_records}
            icon={Cpu}
            definition={defs.active_processing_records}
            tone={data.active_processing_records > 0 ? 'info' : 'neutral'}
            sublabel="Currently holding leases"
          />
          <MetricCard
            label="Unresolved Failed Processing"
            value={data.unresolved_failed_processing_records}
            icon={AlertOctagon}
            definition={defs.unresolved_failed_processing_records}
            tone={data.unresolved_failed_processing_records > 0 ? 'danger' : 'neutral'}
            sublabel="Messages still in FAILED state"
          />
          <MetricCard
            label="Conversations With Failures"
            value={data.unique_conversations_with_failures}
            icon={ShieldAlert}
            definition={defs.unique_conversations_with_failures}
            tone={data.unique_conversations_with_failures > 0 ? 'warning' : 'neutral'}
            sublabel="Unique affected sessions"
          />
        </div>
      </section>

      {/* Historical Event & AI Failure Strip */}
      <section aria-label="Historical failure and event totals" className="space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Historical Failures & Event Totals
        </h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <MetricCard
            label="Failed Processing Attempts"
            value={data.failed_processing_attempts}
            icon={AlertOctagon}
            definition={defs.failed_processing_attempts}
            tone={data.failed_processing_attempts > 0 ? 'danger' : 'neutral'}
            sublabel="Historical orchestration/lease failures"
          />
          <MetricCard
            label="Failed Understanding Attempts"
            value={data.failed_understanding_attempts}
            icon={AlertTriangle}
            definition={defs.failed_understanding_attempts}
            tone={data.failed_understanding_attempts > 0 ? 'warning' : 'neutral'}
            sublabel="Gemini errors & invalid model output"
          />
          <MetricCard
            label="Validation Failures"
            value={data.validation_failures}
            icon={ShieldAlert}
            definition={defs.validation_failures}
            tone={data.validation_failures > 0 ? 'warning' : 'neutral'}
            sublabel="Input, search, state & draft guards"
          />
          <MetricCard
            label="Total Agent Events"
            value={data.total_agent_events}
            icon={Activity}
            definition={defs.total_agent_events}
            tone="neutral"
            sublabel="Persisted audit trail rows"
          />
        </div>
      </section>

      {/* Status Breakdown Distributions (Strict SQL-derived values) */}
      <section aria-label="Status distributions" className="space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Persisted Status Breakdowns
        </h2>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <BreakdownListCard
            title="Conversations by State"
            subtitle="Distribution across backend workflow states"
            counts={data.conversations_by_state}
          />
          <BreakdownListCard
            title="Cases by Status"
            subtitle="Simulated DisputeCase statuses"
            counts={data.cases_by_status}
          />
          <BreakdownListCard
            title="Confirmation Status Breakdown"
            subtitle="Explicit customer confirmation token states"
            counts={data.confirmations_by_status}
          />
          <BreakdownListCard
            title="Processing Records by Status"
            subtitle="Current status per orchestrated customer message"
            counts={data.processing_records_by_status}
          />
        </div>
      </section>

      {/* Accessible Metric Definitions Reference */}
      {definitionEntries.length > 0 ? (
        <section
          aria-label="Metric definitions"
          className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
        >
          <details>
            <summary className="cursor-pointer select-none text-xs font-semibold uppercase tracking-wider text-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-900">
              Backend Metric Definitions ({definitionEntries.length})
            </summary>
            <dl className="mt-3 grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 text-xs md:grid-cols-2">
              {definitionEntries.map(([metricKey, description]) => (
                <div key={metricKey} className="rounded-md bg-slate-50 p-2.5">
                  <dt className="font-mono font-semibold text-slate-800">{metricKey}</dt>
                  <dd className="mt-1 leading-relaxed text-slate-600">{description}</dd>
                </div>
              ))}
            </dl>
          </details>
        </section>
      ) : null}
    </div>
  );
}
