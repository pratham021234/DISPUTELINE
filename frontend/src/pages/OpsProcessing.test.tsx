import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useEffect } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { OpsApiError } from '../api/opsClient';
import type {
  OpsDashboardResponse,
  OpsProcessingListParams,
  OpsProcessingListResponse,
  OpsProcessingRecordItem,
} from '../api/opsTypes';
import { OpsAuthProvider, useOpsAuth } from '../auth/OpsAuthContext';
import { OpsLayout } from '../components/ops/OpsLayout';
import { OpsProcessingPage } from './OpsProcessingPage';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const SAMPLE_DASHBOARD: OpsDashboardResponse = {
  simulation_notice: 'Simulated banking dispute records only.',
  total_conversations: 14,
  nonterminal_conversations: 4,
  conversations_by_state: { COMPLETED: 10, ISSUE_COLLECTION: 4 },
  total_cases: 10,
  cases_by_status: { SUBMITTED: 10 },
  total_transaction_searches: 18,
  confirmations_by_status: { CONFIRMED: 10 },
  pending_confirmations: 0,
  total_agent_events: 92,
  total_processing_attempts: 27,
  failed_processing_attempts: 3,
  active_processing_records: 1,
  unresolved_failed_processing_records: 2,
  failed_understanding_attempts: 4,
  validation_failures: 1,
  unique_conversations_with_failures: 2,
  processing_records_by_status: {
    COMPLETED: 21,
    FAILED: 2,
    PROCESSING: 1,
  },
  metric_definitions: {
    total_processing_attempts: 'Sum of attempt_count across processing records.',
    active_processing_records: 'Records currently holding PROCESSING status.',
    unresolved_failed_processing_records: 'Records remaining FAILED.',
    failed_processing_attempts: 'Attempt failure event count.',
  },
};

const FAILED_RECORD: OpsProcessingRecordItem = {
  process_id: 901,
  conversation_id: 42,
  session_reference: 'sess_proc_fail_0042_long_opaque_reference',
  message_id: 112,
  message_reference: 'msg_112',
  status: 'FAILED',
  attempt_count: 2,
  context_version: 1,
  response_type: null,
  result_state: null,
  assistant_message_id: null,
  search_reference: 'srch_failed_01',
  error_code: 'GEMINI_SERVICE_UNAVAILABLE_LONG_CODE_DETAIL',
  processing_started_at: '2026-12-17T08:00:00Z',
  lease_expires_at: '2026-12-17T08:00:30Z',
  created_at: '2026-12-17T08:00:00Z',
  completed_at: null,
};

const COMPLETED_RECORD: OpsProcessingRecordItem = {
  process_id: 902,
  conversation_id: 43,
  session_reference: 'sess_proc_ok_0043_long_opaque_reference',
  message_id: 115,
  message_reference: 'msg_115',
  status: 'COMPLETED',
  attempt_count: 1,
  context_version: 2,
  response_type: 'TRANSACTION_CANDIDATES_FOUND',
  result_state: 'TRANSACTION_SELECTION',
  assistant_message_id: 116,
  search_reference: 'srch_ok_02',
  error_code: null,
  processing_started_at: '2026-12-17T09:00:00Z',
  lease_expires_at: '2026-12-17T09:00:30Z',
  created_at: '2026-12-17T09:00:00Z',
  completed_at: '2026-12-17T09:00:02Z',
};

const POPULATED_LIST: OpsProcessingListResponse = {
  items: [FAILED_RECORD, COMPLETED_RECORD],
  total: 2,
  limit: 50,
  offset: 0,
  has_more: false,
};

function AuthAutoLoginWrapper({
  children,
  secretKey = 'ops-proc-test-secret-key',
}: {
  children: React.ReactNode;
  secretKey?: string;
}) {
  const { isAuthenticated, login } = useOpsAuth();
  useEffect(() => {
    if (!isAuthenticated) {
      void login(secretKey);
    }
  }, [isAuthenticated, login, secretKey]);

  if (!isAuthenticated) {
    return <div>Authenticating test session...</div>;
  }
  return <>{children}</>;
}

describe('OpsProcessingPage (Milestone 12.2 Processing & Failures UI)', () => {
  it('renders loading skeleton, real dashboard metrics, processing table with null placeholders, expandable details, and conversation links', async () => {
    const user = userEvent.setup();
    let resolveInitial!: (v: OpsProcessingListResponse) => void;
    const initialPromise = new Promise<OpsProcessingListResponse>((resolve) => {
      resolveInitial = resolve;
    });

    const fetchRecordsMock = vi
      .fn<
        (
          apiKey: string,
          params?: OpsProcessingListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsProcessingListResponse>
      >()
      .mockReturnValueOnce(initialPromise);
    const fetchDashMock = vi.fn().mockResolvedValue(SAMPLE_DASHBOARD);

    render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter initialEntries={['/ops/processing']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route path="/ops" element={<OpsLayout />}>
                <Route
                  path="processing"
                  element={
                    <OpsProcessingPage
                      fetchProcessingRecords={fetchRecordsMock}
                      fetchDashboard={fetchDashMock}
                    />
                  }
                />
                <Route
                  path="conversations/:conversationId"
                  element={<div>Conversation Target Route</div>}
                />
              </Route>
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    // Loading skeleton displayed initially
    await waitFor(() => {
      expect(
        screen.getByRole('status', { name: /Loading processing records/i }),
      ).toBeInTheDocument();
    });

    // Sidebar marks Processing & Failures and Agent Activity implemented without Soon badge
    const nav = screen.getByRole('navigation');
    const procNav = within(nav).getByRole('link', { name: /Processing & Failures/i });
    expect(procNav).not.toHaveTextContent(/Soon/i);
    const activityNav = within(nav).getByRole('link', { name: /Agent Activity/i });
    expect(activityNav).not.toHaveTextContent(/Soon/i);

    resolveInitial(POPULATED_LIST);

    await waitFor(() => {
      expect(screen.getByText('#901')).toBeInTheDocument();
    });

    // Header & read-only indicator
    expect(screen.getByText('Read-only view')).toBeInTheDocument();
    expect(screen.getByText('2 record(s)')).toBeInTheDocument();

    // Actual dashboard metrics rendered
    const metricsSection = screen.getByRole('region', {
      name: /Processing summary metrics/i,
    });
    expect(within(metricsSection).getByText('27')).toBeInTheDocument();
    expect(within(metricsSection).getAllByText('1')).toHaveLength(2);
    expect(within(metricsSection).getAllByText('2')).toHaveLength(2);
    expect(within(metricsSection).getByText('3')).toBeInTheDocument();
    expect(within(metricsSection).getByText('21')).toBeInTheDocument();

    // Table renders truncated safe values with full tooltips and missing optional placeholders
    const table = screen.getByRole('table');
    expect(
      within(table).getByTitle('GEMINI_SERVICE_UNAVAILABLE_LONG_CODE_DETAIL'),
    ).toBeInTheDocument();
    expect(
      within(table).getByTitle('sess_proc_fail_0042_long_opaque_reference'),
    ).toBeInTheDocument();
    expect(within(table).getByText('Transaction Candidates Found')).toBeInTheDocument();
    expect(within(table).getByText('Transaction Selection')).toBeInTheDocument();
    expect(within(table).getAllByText('—').length).toBeGreaterThanOrEqual(4);

    // Row expansion displays safe metadata drawer without exposing lease_token or payload
    const inspectBtn = screen.getByRole('button', {
      name: /Inspect details for process 901/i,
    });
    expect(inspectBtn).toHaveAttribute('aria-expanded', 'false');
    await user.click(inspectBtn);
    expect(inspectBtn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('#112 (msg_112)')).toBeInTheDocument();
    expect(screen.getByText('srch_failed_01')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('lease_token');
    expect(document.body.textContent).not.toContain('response_payload');

    // Drill-down link navigates to /ops/conversations/42
    await user.click(within(table).getByRole('link', { name: /^#42$/i }));
    await waitFor(() => {
      expect(screen.getByText('Conversation Target Route')).toBeInTheDocument();
    });
  });

  it('supports status, error state, validated conversation ID apply/reset, pagination, and empty states', async () => {
    const user = userEvent.setup();
    const fetchRecordsMock = vi
      .fn<
        (
          apiKey: string,
          params?: OpsProcessingListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsProcessingListResponse>
      >()
      // 1. Initial load: 20 of 65 (has_more: true)
      .mockResolvedValueOnce({
        items: [FAILED_RECORD],
        total: 65,
        limit: 50,
        offset: 0,
        has_more: true,
      })
      // 2. Status = FAILED
      .mockResolvedValueOnce({
        items: [FAILED_RECORD],
        total: 55,
        limit: 50,
        offset: 0,
        has_more: true,
      })
      // 3. Error state = with_errors (has_error: true)
      .mockResolvedValueOnce({
        items: [FAILED_RECORD],
        total: 55,
        limit: 50,
        offset: 0,
        has_more: true,
      })
      // 4. Next page (offset 50)
      .mockResolvedValueOnce({
        items: [COMPLETED_RECORD],
        total: 55,
        limit: 50,
        offset: 50,
        has_more: false,
      })
      // 5. Apply conversation_id = 42 -> resets offset to 0, empty filtered state
      .mockResolvedValueOnce({
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
        has_more: false,
      })
      // 6. Clear filters -> empty database unfiltered state
      .mockResolvedValueOnce({
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
        has_more: false,
      });

    const fetchDashMock = vi.fn().mockResolvedValue(SAMPLE_DASHBOARD);

    render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter initialEntries={['/ops/processing']}>
          <AuthAutoLoginWrapper>
            <OpsProcessingPage
              fetchProcessingRecords={fetchRecordsMock}
              fetchDashboard={fetchDashMock}
            />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('#901')).toBeInTheDocument();
    });

    // Select status FAILED
    await user.selectOptions(screen.getByLabelText('Processing Status'), 'FAILED');
    await waitFor(() => {
      expect(fetchRecordsMock).toHaveBeenLastCalledWith(
        'ops-proc-test-secret-key',
        expect.objectContaining({ status: 'FAILED', offset: 0, limit: 50 }),
        expect.any(Object),
      );
    });

    // Select error state with_errors
    await user.selectOptions(screen.getByLabelText('Error State'), 'with_errors');
    await waitFor(() => {
      expect(fetchRecordsMock).toHaveBeenLastCalledWith(
        'ops-proc-test-secret-key',
        expect.objectContaining({
          status: 'FAILED',
          has_error: true,
          offset: 0,
        }),
        expect.any(Object),
      );
    });

    // Paginate forward
    await user.click(screen.getByRole('button', { name: /^Next$/i }));
    await waitFor(() => {
      expect(fetchRecordsMock).toHaveBeenLastCalledWith(
        'ops-proc-test-secret-key',
        expect.objectContaining({ offset: 50, limit: 50 }),
        expect.any(Object),
      );
    });

    // Typing invalid conversation ID does NOT call API; clicking Apply surfaces validation error
    const callCountBeforeTyping = fetchRecordsMock.mock.calls.length;
    const convInput = screen.getByLabelText('Conversation ID');
    await user.type(convInput, '0');
    expect(fetchRecordsMock).toHaveBeenCalledTimes(callCountBeforeTyping);
    await user.click(screen.getByRole('button', { name: /^Apply$/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      /Conversation ID must be a positive integer/i,
    );
    expect(fetchRecordsMock).toHaveBeenCalledTimes(callCountBeforeTyping);

    // Valid conversation ID applies cleanly and resets offset to 0 -> filtered empty state
    await user.clear(convInput);
    await user.type(convInput, '42');
    expect(fetchRecordsMock).toHaveBeenCalledTimes(callCountBeforeTyping);
    fireEvent.submit(convInput.closest('form')!);

    await waitFor(() => {
      expect(fetchRecordsMock).toHaveBeenLastCalledWith(
        'ops-proc-test-secret-key',
        expect.objectContaining({
          conversation_id: 42,
          offset: 0,
        }),
        expect.any(Object),
      );
    });
    expect(
      screen.getByText(/No processing records match these filters/i),
    ).toBeInTheDocument();

    // Clear filters -> resets all filters -> unfiltered empty state
    await user.click(
      screen.getAllByRole('button', { name: /Clear filters/i })[0]!,
    );
    await waitFor(() => {
      expect(
        screen.getByText(/No AI processing records persisted yet/i),
      ).toBeInTheDocument();
    });
  });

  it('handles degraded dashboard unavailable state, API error retry, 401 logout, and preserves zero browser storage or mutation controls', async () => {
    const user = userEvent.setup();
    const secretKey = 'ultra-secret-ops-bearer-key-122';
    const onUnauthorized = vi.fn();
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    const fetchDashMock = vi
      .fn()
      .mockRejectedValueOnce(
        new OpsApiError('unavailable', 503, 'TEMP_DOWN', 'Dashboard unavailable'),
      )
      .mockResolvedValue(SAMPLE_DASHBOARD);

    const fetchRecordsMock = vi
      .fn()
      .mockResolvedValueOnce({
        items: [COMPLETED_RECORD],
        total: 1,
        limit: 50,
        offset: 0,
        has_more: false,
      })
      .mockRejectedValueOnce(
        new OpsApiError(
          'not_configured',
          503,
          'OPS_NOT_CONFIGURED',
          'Backend operations access is not configured.',
        ),
      )
      .mockRejectedValueOnce(
        new OpsApiError(
          'unauthorized',
          401,
          'OPS_UNAUTHORIZED',
          'Session expired or key rejected.',
        ),
      );

    render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter initialEntries={['/ops/processing']}>
          <AuthAutoLoginWrapper secretKey={secretKey}>
            <OpsProcessingPage
              fetchProcessingRecords={fetchRecordsMock}
              fetchDashboard={fetchDashMock}
              onUnauthorized={onUnauthorized}
            />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    // Records still load when dashboard metrics gracefully indicate unavailable
    await waitFor(() => {
      expect(screen.getByText('#902')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Dashboard summary metrics are currently unavailable/i),
    ).toBeInTheDocument();

    // Verify strict read-only (zero mutation buttons)
    for (const label of [
      /retry processing/i,
      /cancel/i,
      /delete/i,
      /approve/i,
      /reset lease/i,
    ]) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }

    // Refresh triggers 503 error panel
    await user.click(screen.getByRole('button', { name: /Refresh processing/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Backend operations access not configured/i),
      ).toBeInTheDocument();
    });

    // Retry hits 401 unauthorized -> triggers onUnauthorized
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(onUnauthorized).toHaveBeenCalledWith('Session expired or key rejected.');
    });

    expect(document.body.textContent).not.toContain(secretKey);
    expect(localSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain(secretKey);
  });
});
