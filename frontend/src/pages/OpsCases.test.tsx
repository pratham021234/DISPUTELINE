import { useEffect, type ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../App';
import { OpsApiError } from '../api/opsClient';
import type {
  OpsCaseDetailResponse,
  OpsCaseListResponse,
  OpsDashboardResponse,
} from '../api/opsTypes';
import { OpsAuthProvider, useOpsAuth } from '../auth/OpsAuthContext';
import { OpsCaseDetailPage } from './OpsCaseDetailPage';
import { OpsCasesPage } from './OpsCasesPage';

const SAMPLE_DASHBOARD: OpsDashboardResponse = {
  simulation_notice: 'Simulated operations view.',
  total_conversations: 2,
  nonterminal_conversations: 0,
  conversations_by_state: { COMPLETED: 2 },
  total_cases: 2,
  cases_by_status: { SUBMITTED: 2 },
  total_transaction_searches: 2,
  confirmations_by_status: { PENDING: 0, CONFIRMED: 2 },
  pending_confirmations: 0,
  total_agent_events: 20,
  total_processing_attempts: 4,
  failed_processing_attempts: 0,
  active_processing_records: 0,
  unresolved_failed_processing_records: 0,
  failed_understanding_attempts: 0,
  validation_failures: 0,
  unique_conversations_with_failures: 0,
  processing_records_by_status: { PROCESSING: 0, COMPLETED: 4, FAILED: 0 },
  metric_definitions: { total_cases: 'Simulated cases.' },
};

const CASE_1: OpsCaseListResponse['items'][number] = {
  case_reference: 'CASE-ALPHA111222',
  status: 'SUBMITTED',
  is_simulated: true,
  simulation_notice: 'SIMULATION ONLY: Synthetic DisputeLine intake record.',
  issue_category: 'DUPLICATE_CHARGE',
  disputed_amount: '640.00',
  currency: 'INR',
  confirmed_draft_version: 2,
  draft_reference: 'dft_alpha_002',
  conversation_id: 11,
  session_reference: 'sess_alpha_long_opaque_reference_token_01',
  merchant: 'UrbanBite Kitchen',
  transaction_reference: 'SYN-TXN-1017',
  created_at: '2026-12-17T03:40:00Z',
  confirmed_at: '2026-12-17T03:41:00Z',
};

const CASE_2: OpsCaseListResponse['items'][number] = {
  case_reference: 'CASE-BETA333444',
  status: 'OPEN',
  is_simulated: true,
  simulation_notice: 'SIMULATION ONLY: Synthetic DisputeLine intake record.',
  issue_category: 'UNAUTHORIZED_TRANSACTION',
  disputed_amount: '2450.50',
  currency: 'INR',
  confirmed_draft_version: 1,
  draft_reference: 'dft_beta_001',
  conversation_id: 12,
  session_reference: 'sess_beta_long_opaque_reference_token_02',
  merchant: 'CityFuel Station',
  transaction_reference: 'SYN-TXN-1020',
  created_at: '2026-12-16T10:15:00Z',
  confirmed_at: null,
};

const POPULATED_CASES: OpsCaseListResponse = {
  simulation_notice: 'SIMULATION ONLY: Synthetic DisputeLine intake record.',
  items: [CASE_1, CASE_2],
  total: 2,
  limit: 20,
  offset: 0,
  has_more: false,
};

const EMPTY_CASES: OpsCaseListResponse = {
  simulation_notice: 'SIMULATION ONLY: Synthetic DisputeLine intake record.',
  items: [],
  total: 0,
  limit: 20,
  offset: 0,
  has_more: false,
};

const CASE_1_DETAIL: OpsCaseDetailResponse = {
  case_reference: 'CASE-ALPHA111222',
  status: 'SUBMITTED',
  is_simulated: true,
  simulation_notice: 'SIMULATION ONLY: Synthetic DisputeLine intake record.',
  created_at: '2026-12-17T03:40:00Z',
  confirmed_at: '2026-12-17T03:41:00Z',
  conversation_id: 11,
  session_reference: 'sess_alpha_long_opaque_reference_token_01',
  draft_id: 5,
  draft_reference: 'dft_alpha_002',
  confirmed_draft_version: 2,
  issue_category: 'DUPLICATE_CHARGE',
  disputed_amount: '640.00',
  currency: 'INR',
  requested_resolution: 'Reverse the duplicate INR 640 charge.',
  explanation: 'I placed one food order and my UPI account was debited twice.',
  structured_summary: 'Customer reports duplicate UPI debit at UrbanBite Kitchen.',
  transaction_snapshot: {
    transaction_reference: 'SYN-TXN-1017',
    merchant: 'UrbanBite Kitchen',
    amount: '640.00',
    currency: 'INR',
    payment_method: 'UPI',
    transaction_date: '2026-12-12T13:13:00Z',
    status: 'COMPLETED',
    description: 'Synthetic lunch order UPI payment',
  },
  lifecycle_events: [
    {
      event_id: 101,
      conversation_id: 11,
      session_reference: 'sess_alpha_long_opaque_reference_token_01',
      event_type: 'CONFIRMATION_CONFIRMED',
      event_status: 'SUCCESS',
      input_summary: 'draft_ref=dft_alpha_002, version=2',
      output_summary: 'confirmation_id=3, status=CONFIRMED',
      error_code: null,
      duration_ms: 14,
      created_at: '2026-12-17T03:41:00Z',
    },
    {
      event_id: 102,
      conversation_id: 11,
      session_reference: 'sess_alpha_long_opaque_reference_token_01',
      event_type: 'DISPUTE_CASE_CREATED',
      event_status: 'SUCCESS',
      input_summary: 'case_ref=CASE-ALPHA111222',
      output_summary: 'status=SUBMITTED, tx_ref=SYN-TXN-1017, is_simulated=true',
      error_code: null,
      duration_ms: 19,
      created_at: '2026-12-17T03:41:01Z',
    },
  ],
};

function AutoAuthWrapper({ children }: { children: ReactNode }) {
  const { isAuthenticated, login } = useOpsAuth();
  useEffect(() => {
    if (!isAuthenticated) {
      void login('ops_test_key_valid');
    }
  }, [isAuthenticated, login]);

  if (!isAuthenticated) {
    return null;
  }
  return <>{children}</>;
}

describe('OpsCasesPage and OpsCaseDetailPage', () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('lists cases with formatted amounts/timestamps, filters, clears filters, paginates, and refreshes', async () => {
    const user = userEvent.setup();

    let resolveInitial!: (v: OpsCaseListResponse) => void;
    const deferredInitial = new Promise<OpsCaseListResponse>((resolve) => {
      resolveInitial = resolve;
    });

    const page1Data: OpsCaseListResponse = {
      ...POPULATED_CASES,
      total: 25,
      limit: 20,
      offset: 0,
      has_more: true,
    };
    const page2Data: OpsCaseListResponse = {
      simulation_notice: POPULATED_CASES.simulation_notice,
      items: [
        {
          ...CASE_2,
          case_reference: 'CASE-GAMMA555666',
          merchant: 'MetroLink Transit',
          disputed_amount: '250.00',
        },
      ],
      total: 25,
      limit: 20,
      offset: 20,
      has_more: false,
    };

    const fetchCasesMock = vi
      .fn()
      .mockReturnValueOnce(deferredInitial) // initial load
      .mockResolvedValueOnce(page2Data) // Next page click
      .mockResolvedValueOnce({ ...EMPTY_CASES }) // Status filter = OPEN (triggers offset reset)
      .mockResolvedValueOnce(page1Data) // Clear filters
      .mockResolvedValueOnce({
        ...POPULATED_CASES,
        items: [CASE_1],
        total: 1,
      }) // Search submit CASE-ALPHA
      .mockResolvedValueOnce(POPULATED_CASES); // Refresh cases

    render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter>
          <AutoAuthWrapper>
            <OpsCasesPage fetchCases={fetchCasesMock} />
          </AutoAuthWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole('status', { name: /Loading dispute cases/i })).toBeInTheDocument();
    });

    resolveInitial(page1Data);
    await waitFor(() => {
      expect(screen.getByText('CASE-ALPHA111222')).toBeInTheDocument();
    });
    expect(screen.getByText('UrbanBite Kitchen')).toBeInTheDocument();
    expect(screen.getByText('₹640.00')).toBeInTheDocument();
    expect(screen.getByText('₹2,450.50')).toBeInTheDocument();
    expect(
      within(screen.getByRole('table')).getByText('Duplicate Charge'),
    ).toBeInTheDocument();
    expect(screen.getByText('Draft v2')).toBeInTheDocument();
    // Truncated session reference preserves full token in title without dumping raw key
    expect(screen.getByTitle('sess_alpha_long_opaque_reference_token_01')).toBeInTheDocument();
    expect(screen.getByText(/Page 1 of 2/i)).toBeInTheDocument();

    // Paginate forward
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => {
      expect(screen.getByText('CASE-GAMMA555666')).toBeInTheDocument();
    });
    expect(fetchCasesMock.mock.calls[1][1]).toMatchObject({ offset: 20 });
    expect(screen.getByRole('button', { name: /Next/i })).toBeDisabled();

    // Filter by status resets offset=0 and handles empty result cleanly
    await user.selectOptions(screen.getByLabelText(/Status/i), 'OPEN');
    await waitFor(() => {
      expect(
        screen.getByText(/No simulated dispute cases match these filters/i),
      ).toBeInTheDocument();
    });
    expect(fetchCasesMock.mock.calls[2][1]).toMatchObject({
      status: 'OPEN',
      offset: 0,
    });

    // Clear filters restores unfiltered list
    await user.click(screen.getAllByRole('button', { name: /Clear filters/i })[0]);
    await waitFor(() => {
      expect(screen.getByText('CASE-ALPHA111222')).toBeInTheDocument();
    });

    // Search via Enter submits case_reference immediately
    const searchInput = screen.getByLabelText(/Case Reference/i);
    await user.type(searchInput, 'CASE-ALPHA{enter}');
    await waitFor(() => {
      expect(fetchCasesMock.mock.calls.length).toBeGreaterThanOrEqual(5);
    });
    expect(
      fetchCasesMock.mock.calls.some(
        ([, params]) => params?.case_reference === 'CASE-ALPHA' && params?.offset === 0,
      ),
    ).toBe(true);

    // Manual Refresh button triggers fresh fetch
    await user.click(screen.getByRole('button', { name: /Refresh cases/i }));
    await waitFor(() => {
      expect(screen.getByText('CASE-BETA333444')).toBeInTheDocument();
    });
  });

  it('handles empty database, backend 503 retry, and 401 session revocation on Cases list', async () => {
    const user = userEvent.setup();

    const emptyOrErrMock = vi
      .fn()
      .mockRejectedValueOnce(
        new OpsApiError('unavailable', 503, 'SERVICE_UNAVAILABLE', 'Backend down.'),
      )
      .mockResolvedValueOnce(EMPTY_CASES);

    const standalone = render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter>
          <AutoAuthWrapper>
            <OpsCasesPage fetchCases={emptyOrErrMock} />
          </AutoAuthWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/SERVICE_UNAVAILABLE/i);
    });

    await user.click(screen.getByRole('button', { name: /Retry request/i }));
    await waitFor(() => {
      expect(screen.getByText(/No simulated dispute cases created yet/i)).toBeInTheDocument();
    });
    standalone.unmount();

    // Full AppRoutes test: 401 on /ops/cases revokes auth back to /ops/login
    const fetchMock = vi
      .fn()
      // login
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_DASHBOARD), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      // dashboard on /ops/overview
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_DASHBOARD), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      // 401 when opening Dispute Cases
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'OPS_UNAUTHORIZED', message: 'Unauthorized.' },
          }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    globalThis.fetch = fetchMock as typeof fetch;

    render(
      <OpsAuthProvider>
        <MemoryRouter initialEntries={['/ops/login']}>
          <AppRoutes />
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await user.type(screen.getByLabelText(/Operations API Key/i), 'valid_key_123{enter}');
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Dispute Cases/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('link', { name: /Dispute Cases/i }));
    await waitFor(() => {
      expect(screen.getByLabelText(/Operations API Key/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/invalid or unauthorized/i);
  });

  it('navigates from Cases list to Case Detail, displays structured sections read-only, and handles optional nulls & 404/503', async () => {
    const user = userEvent.setup();

    // 1. Full AppRoutes navigation from /ops/cases -> /ops/cases/:caseReference
    const fetchMock = vi
      .fn()
      .mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/api/v1/ops/dashboard')) {
          return new Response(JSON.stringify(SAMPLE_DASHBOARD), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        if (url.includes('/api/v1/ops/cases/CASE-ALPHA111222')) {
          return new Response(JSON.stringify(CASE_1_DETAIL), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        if (url.includes('/api/v1/ops/cases')) {
          return new Response(JSON.stringify(POPULATED_CASES), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        return new Response(JSON.stringify({}), { status: 404 });
      });
    globalThis.fetch = fetchMock as typeof fetch;

    const appRender = render(
      <OpsAuthProvider>
        <MemoryRouter initialEntries={['/ops/login']}>
          <AppRoutes />
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    const secretKey = 'ops_readonly_check_key_99';
    await user.type(screen.getByLabelText(/Operations API Key/i), `${secretKey}{enter}`);
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Dispute Cases/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('link', { name: /Dispute Cases/i }));
    await waitFor(() => {
      expect(screen.getByText('CASE-ALPHA111222')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('link', { name: /View details for CASE-ALPHA111222/i }));
    await waitFor(() => {
      expect(
        screen.getByText('I placed one food order and my UPI account was debited twice.'),
      ).toBeInTheDocument();
    });

    expect(
      screen.getByText('Customer reports duplicate UPI debit at UrbanBite Kitchen.'),
    ).toBeInTheDocument();
    expect(screen.getByText('Reverse the duplicate INR 640 charge.')).toBeInTheDocument();
    expect(screen.getByText('SYN-TXN-1017')).toBeInTheDocument();
    expect(screen.getByText('CONFIRMATION_CONFIRMED')).toBeInTheDocument();
    expect(screen.getByText('DISPUTE_CASE_CREATED')).toBeInTheDocument();
    expect(screen.getByText('#11')).toBeInTheDocument();
    expect(screen.getByText('sess_alpha_long_opaque_reference_token_01')).toBeInTheDocument();
    // Read-only invariant: no mutation action buttons or nonfunctional conversation links
    expect(screen.queryByRole('button', { name: /Approve|Refund|Cancel|Edit|Assign/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /sess_alpha/i })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain(secretKey);

    appRender.unmount();

    // 2. Standalone Detail checks: loading -> nullable fields -> 404 -> 503 -> 401
    let resolveDetail!: (v: OpsCaseDetailResponse) => void;
    const deferredDetail = new Promise<OpsCaseDetailResponse>((resolve) => {
      resolveDetail = resolve;
    });
    const detailNullable: OpsCaseDetailResponse = {
      ...CASE_1_DETAIL,
      confirmed_at: null,
      draft_id: null,
      draft_reference: null,
      confirmed_draft_version: null,
      structured_summary: null,
      requested_resolution: null,
      transaction_snapshot: null,
      lifecycle_events: [],
    };
    const detailFetchMock = vi
      .fn()
      .mockReturnValueOnce(deferredDetail)
      .mockRejectedValueOnce(
        new OpsApiError('not_found', 404, 'CASE_NOT_FOUND', 'Case not found.'),
      )
      .mockRejectedValueOnce(
        new OpsApiError('unavailable', 503, 'SERVICE_UNAVAILABLE', 'Down.'),
      );

    const detailRender = render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter initialEntries={['/ops/cases/CASE-ALPHA111222']}>
          <AutoAuthWrapper>
            <Routes>
              <Route
                path="/ops/cases/:caseReference"
                element={<OpsCaseDetailPage fetchCaseDetail={detailFetchMock} />}
              />
            </Routes>
          </AutoAuthWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole('status', { name: /Loading case detail/i })).toBeInTheDocument();
    });
    resolveDetail(detailNullable);
    await waitFor(() => {
      expect(
        screen.getByText(/No transaction snapshot is attached to this case record/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/Not provided on this case record/i)).toBeInTheDocument();
    expect(screen.getByText(/Not specified/i)).toBeInTheDocument();
    expect(screen.getByText(/No lifecycle events recorded/i)).toBeInTheDocument();

    // Refresh triggers 404 -> no Retry button on 404, shows CASE_NOT_FOUND
    await user.click(screen.getByRole('button', { name: /Refresh case/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/CASE_NOT_FOUND/i);
    });
    expect(screen.queryByRole('button', { name: /Retry request/i })).not.toBeInTheDocument();
    detailRender.unmount();

    // 401 unauthorized state on standalone detail
    const unauthDetail = vi
      .fn()
      .mockRejectedValue(
        new OpsApiError('unauthorized', 401, 'OPS_UNAUTHORIZED', 'Unauthorized.'),
      );
    render(
      <OpsAuthProvider verifyCredential={async () => SAMPLE_DASHBOARD}>
        <MemoryRouter>
          <AutoAuthWrapper>
            <OpsCaseDetailPage
              caseReferenceOverride="CASE-ALPHA111222"
              fetchCaseDetail={unauthDetail}
            />
          </AutoAuthWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/OPS_UNAUTHORIZED/i);
    });
  });
});
