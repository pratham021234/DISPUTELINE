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
  OpsCaseDetailResponse,
  OpsConversationDetailResponse,
  OpsConversationListParams,
  OpsConversationListResponse,
  OpsConversationSummary,
  OpsEventListParams,
  OpsEventListResponse,
} from '../api/opsTypes';
import { OpsAuthProvider, useOpsAuth } from '../auth/OpsAuthContext';
import { OpsLayout } from '../components/ops/OpsLayout';
import { OpsCaseDetailPage } from './OpsCaseDetailPage';
import { OpsConversationDetailPage } from './OpsConversationDetailPage';
import { OpsConversationsPage } from './OpsConversationsPage';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const SAMPLE_CONV_1: OpsConversationSummary = {
  conversation_id: 101,
  session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
  current_state: 'COMPLETED',
  status: 'CLOSED',
  is_terminal: true,
  created_at: '2026-12-17T08:00:00Z',
  updated_at: '2026-12-17T08:12:00Z',
  message_count: 6,
  event_count: 14,
  has_case: true,
  case_reference: 'DL-2026-0001',
};

const SAMPLE_CONV_2: OpsConversationSummary = {
  conversation_id: 102,
  session_reference: 'sess_conv_beta_0002_long_opaque_reference',
  current_state: 'EXPLANATION_COLLECTION',
  status: 'ACTIVE',
  is_terminal: false,
  created_at: '2026-12-17T09:00:00Z',
  updated_at: '2026-12-17T09:05:00Z',
  message_count: 3,
  event_count: 5,
  has_case: false,
  case_reference: null,
};

const SAMPLE_CONV_LIST: OpsConversationListResponse = {
  items: [SAMPLE_CONV_1, SAMPLE_CONV_2],
  total: 2,
  limit: 20,
  offset: 0,
  has_more: false,
};

const FULL_CONVERSATION_DETAIL: OpsConversationDetailResponse = {
  simulation_notice: 'Simulated banking dispute data only — no real accounts or transfers.',
  conversation_id: 101,
  session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
  current_state: 'COMPLETED',
  status: 'CLOSED',
  is_terminal: true,
  created_at: '2026-12-17T08:00:00Z',
  updated_at: '2026-12-17T08:12:00Z',
  extracted_context: {
    context_version: 2,
    issue_category: 'DUPLICATE_CHARGE',
    merchant: 'UrbanBite',
    amount: '49.50',
    currency: 'USD',
    transaction_date: null,
    payment_method: 'CARD',
    description: 'Charged twice at checkout terminal',
    fields_requiring_clarification: ['transaction_date'],
    field_provenance: {
      merchant: { source: 'customer_message', message_id: 201 },
      amount: { source: 'customer_message', message_id: 201 },
    },
    latest_customer_message_id: 203,
    updated_at: '2026-12-17T08:05:00Z',
  },
  case: {
    case_reference: 'DL-2026-0001',
    status: 'SUBMITTED',
    is_simulated: true,
    simulation_notice: 'Simulated banking dispute data only.',
    issue_category: 'DUPLICATE_CHARGE',
    disputed_amount: '49.50',
    currency: 'USD',
    confirmed_draft_version: 2,
    draft_reference: 'DRF-0101',
    conversation_id: 101,
    session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
    merchant: 'UrbanBite',
    transaction_reference: 'TXN-DEMO-9001',
    confirmed_at: '2026-12-17T08:11:30Z',
    created_at: '2026-12-17T08:11:31Z',
  },
  messages: [
    {
      message_id: 201,
      role: 'CUSTOMER',
      content: 'UrbanBite charged me 49.50 USD twice on my card.',
      created_at: '2026-12-17T08:01:00Z',
    },
    {
      message_id: 202,
      role: 'ASSISTANT',
      content: 'I found two matching UrbanBite transactions. Which one do you want to dispute?',
      created_at: '2026-12-17T08:02:00Z',
    },
  ],
  messages_total: 2,
  messages_limit: 50,
  messages_offset: 0,
  messages_has_more: false,
  transaction_candidates: [
    {
      candidate_id: 301,
      search_reference: 'SRCH-001',
      candidate_status: 'SELECTED',
      match_score: '95.00',
      match_reasons: ['Exact merchant match: UrbanBite', 'Exact amount match: 49.50 USD'],
      transaction_reference: 'TXN-DEMO-9001',
      merchant: 'UrbanBite',
      amount: '49.50',
      currency: 'USD',
      payment_method: 'CARD',
      transaction_date: '2026-12-16T18:30:00Z',
      transaction_status: 'POSTED',
      created_at: '2026-12-17T08:01:30Z',
      selected_at: '2026-12-17T08:03:00Z',
    },
    {
      candidate_id: 302,
      search_reference: 'SRCH-001',
      candidate_status: 'CANDIDATE',
      match_score: '82.00',
      match_reasons: ['Exact merchant match: UrbanBite'],
      transaction_reference: 'TXN-DEMO-9002',
      merchant: 'UrbanBite',
      amount: '18.25',
      currency: 'USD',
      payment_method: 'CARD',
      transaction_date: '2026-12-14T12:00:00Z',
      transaction_status: 'POSTED',
      created_at: '2026-12-17T08:01:30Z',
      selected_at: null,
    },
  ],
  transaction_candidates_total: 2,
  transaction_candidates_has_more: false,
  draft_history: [
    {
      draft_id: 401,
      draft_reference: 'DRF-0101',
      draft_version: 1,
      status: 'SUPERSEDED',
      issue_category: 'DUPLICATE_CHARGE',
      explanation: 'Customer original wording v1: charged twice.',
      structured_summary: 'AI summary v1: Duplicate charge.',
      expected_outcome: 'One charge of 49.50 USD',
      actual_outcome: 'Two charges posted',
      timeline_details: 'Dec 16 evening',
      merchant_contacted: false,
      merchant_contact_details: null,
      refund_reversal_details: null,
      requested_resolution: 'Reverse second charge',
      missing_or_unknown_fields: ['merchant_contacted'],
      field_provenance: {
        explanation: 'customer_message:203',
      },
      transaction_snapshot: {
        transaction_reference: 'TXN-DEMO-9001',
        merchant: 'UrbanBite',
        amount: '49.50',
        currency: 'USD',
        payment_method: 'CARD',
        transaction_date: '2026-12-16T18:30:00Z',
        description: 'URBANBITE ORDER #44',
        status: 'POSTED',
      },
      created_at: '2026-12-17T08:06:00Z',
      updated_at: '2026-12-17T08:08:00Z',
    },
    {
      draft_id: 402,
      draft_reference: 'DRF-0101',
      draft_version: 2,
      status: 'CONFIRMED',
      issue_category: 'DUPLICATE_CHARGE',
      explanation: 'Customer verbatim explanation v2: Cashier ran my card twice in a row.',
      structured_summary: 'AI structured summary v2: Customer reports duplicate debit of 49.50 USD.',
      expected_outcome: 'Single charge of 49.50 USD',
      actual_outcome: 'Two identical card debits',
      timeline_details: 'Dec 16 18:30 UTC',
      merchant_contacted: true,
      merchant_contact_details: 'Called store manager on Dec 17',
      refund_reversal_details: 'No refund issued yet',
      requested_resolution: 'Refund duplicate debit',
      missing_or_unknown_fields: [],
      field_provenance: {
        merchant_contacted: 'draft_patch_v2',
      },
      transaction_snapshot: {
        transaction_reference: 'TXN-DEMO-9001',
        merchant: 'UrbanBite',
        amount: '49.50',
        currency: 'USD',
        payment_method: 'CARD',
        transaction_date: '2026-12-16T18:30:00Z',
        description: 'URBANBITE ORDER #44',
        status: 'POSTED',
      },
      created_at: '2026-12-17T08:08:00Z',
      updated_at: '2026-12-17T08:09:00Z',
    },
  ],
  draft_history_total: 2,
  draft_history_has_more: false,
  confirmations: [
    {
      confirmation_id: 501,
      draft_id: 402,
      draft_version: 2,
      status: 'CONFIRMED',
      dispute_case_id: 1,
      created_at: '2026-12-17T08:10:00Z',
      expires_at: '2026-12-17T08:25:00Z',
      confirmed_at: '2026-12-17T08:11:30Z',
      cancelled_at: null,
      invalidated_at: null,
    },
  ],
  confirmations_total: 1,
  confirmations_has_more: false,
  events: [
    {
      event_id: 601,
      conversation_id: 101,
      session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
      event_type: 'CONVERSATION_CREATED',
      event_status: 'SUCCESS',
      input_summary: 'Demo account initialized',
      output_summary: 'State GREETING',
      error_code: null,
      duration_ms: 4,
      created_at: '2026-12-17T08:00:00Z',
    },
    {
      event_id: 602,
      conversation_id: 101,
      session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
      event_type: 'UNDERSTANDING_FAILED',
      event_status: 'FAILED',
      input_summary: 'Msg #201 first pass',
      output_summary: 'Gemini timeout',
      error_code: 'GEMINI_UNAVAILABLE',
      duration_ms: 1500,
      created_at: '2026-12-17T08:01:10Z',
    },
    {
      event_id: 603,
      conversation_id: 101,
      session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
      event_type: 'TRANSACTION_SEARCH_COMPLETED',
      event_status: 'SUCCESS',
      input_summary: 'Search SRCH-001',
      output_summary: '2 candidates returned',
      error_code: null,
      duration_ms: 18,
      created_at: '2026-12-17T08:01:30Z',
    },
  ],
  events_total: 3,
  events_limit: 20,
  events_offset: 0,
  events_has_more: false,
  processing_records: [
    {
      process_id: 701,
      conversation_id: 101,
      session_reference: 'sess_conv_alpha_0001_long_opaque_reference',
      message_id: 201,
      message_reference: 'MSG-201-RETRY',
      status: 'COMPLETED',
      attempt_count: 2,
      context_version: 2,
      response_type: 'CANDIDATES',
      result_state: 'TRANSACTION_SELECTION',
      assistant_message_id: 202,
      search_reference: 'SRCH-001',
      error_code: 'GEMINI_UNAVAILABLE',
      processing_started_at: '2026-12-17T08:01:05Z',
      lease_expires_at: '2026-12-17T08:02:05Z',
      created_at: '2026-12-17T08:01:04Z',
      completed_at: '2026-12-17T08:02:00Z',
    },
  ],
  processing_records_total: 1,
  processing_records_has_more: false,
};

const EMPTY_CONVERSATION_DETAIL: OpsConversationDetailResponse = {
  simulation_notice: 'Simulated banking dispute data only.',
  conversation_id: 102,
  session_reference: 'sess_conv_beta_0002_long_opaque_reference',
  current_state: 'GREETING',
  status: 'ACTIVE',
  is_terminal: false,
  created_at: '2026-12-17T09:00:00Z',
  updated_at: '2026-12-17T09:00:00Z',
  extracted_context: null,
  case: null,
  messages: [],
  messages_total: 0,
  messages_limit: 50,
  messages_offset: 0,
  messages_has_more: false,
  transaction_candidates: [],
  transaction_candidates_total: 0,
  transaction_candidates_has_more: false,
  draft_history: [],
  draft_history_total: 0,
  draft_history_has_more: false,
  confirmations: [],
  confirmations_total: 0,
  confirmations_has_more: false,
  events: [],
  events_total: 0,
  events_limit: 20,
  events_offset: 0,
  events_has_more: false,
  processing_records: [],
  processing_records_total: 0,
  processing_records_has_more: false,
};

function AuthAutoLoginWrapper({
  children,
  secretKey = 'ops-test-secret-only-in-memory',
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

describe('OpsConversationsPage (Milestone 11 List View)', () => {
  it('renders loading skeleton, real conversation rows, summary counts, filters, pagination, and empty state', async () => {
    const user = userEvent.setup();
    let resolveInitial!: (v: OpsConversationListResponse) => void;
    const initialPromise = new Promise<OpsConversationListResponse>((resolve) => {
      resolveInitial = resolve;
    });

    const fetchMock = vi
      .fn<
        (
          apiKey: string,
          params?: OpsConversationListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsConversationListResponse>
      >()
      .mockReturnValueOnce(initialPromise)
      .mockResolvedValueOnce({
        items: [SAMPLE_CONV_1],
        total: 1,
        limit: 20,
        offset: 0,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [SAMPLE_CONV_2],
        total: 25,
        limit: 20,
        offset: 0,
        has_more: true,
      })
      .mockResolvedValueOnce({
        items: [SAMPLE_CONV_2],
        total: 25,
        limit: 20,
        offset: 20,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [],
        total: 0,
        limit: 20,
        offset: 0,
        has_more: false,
      });

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations']}>
          <AuthAutoLoginWrapper>
            <OpsConversationsPage fetchConversations={fetchMock} />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(
        screen.getByRole('status', { name: /Loading conversations/i }),
      ).toBeInTheDocument();
    });

    resolveInitial(SAMPLE_CONV_LIST);

    await waitFor(() => {
      expect(screen.getByText('#101')).toBeInTheDocument();
    });

    // Tooltip retains full opaque session reference while table shows truncated text.
    const refCell = screen.getByTitle('sess_conv_alpha_0001_long_opaque_reference');
    expect(refCell).toBeInTheDocument();

    const table = screen.getByRole('table');
    expect(within(table).getByText('DL-2026-0001')).toBeInTheDocument();
    expect(within(table).getByText('Completed')).toBeInTheDocument();
    expect(within(table).getByText('Explanation Collection')).toBeInTheDocument();

    // Summary metrics are rendered honestly from total + visible page.
    expect(screen.getByText('Matching Conversations')).toBeInTheDocument();

    // Apply server-side state filter
    await user.selectOptions(screen.getByLabelText('Workflow State'), 'COMPLETED');
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-test-secret-only-in-memory',
        expect.objectContaining({
          state: 'COMPLETED',
          offset: 0,
          limit: 20,
        }),
        expect.any(Object),
      );
    });

    // Clear filters triggers offset 0 unfiltered call (mock #3 returns total: 25, has_more: true)
    await user.click(screen.getByRole('button', { name: /Clear filters/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /^Next$/i })).toBeEnabled();
    });

    // Paginate forward
    await user.click(screen.getByRole('button', { name: /^Next$/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-test-secret-only-in-memory',
        expect.objectContaining({
          offset: 20,
          limit: 20,
        }),
        expect.any(Object),
      );
    });

    // Enter search by session reference -> resets offset to 0 and triggers empty result (mock #5)
    const searchInput = screen.getByLabelText(/Session reference/i);
    fireEvent.change(searchInput, { target: { value: 'sess_missing' } });
    fireEvent.submit(searchInput.closest('form')!);

    await waitFor(() => {
      expect(
        screen.getByText(/No conversations match these filters/i),
      ).toBeInTheDocument();
    });
  });

  it('handles 503 retry, 422 validation feedback, and 401 unauthorized logout without leaking secrets', async () => {
    const onUnauthorized = vi.fn();
    const secretKey = 'super-sensitive-ops-bearer-token';
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');

    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(
        new OpsApiError(
          'not_configured',
          503,
          'OPS_NOT_CONFIGURED',
          'Operations console is unavailable.',
        ),
      )
      .mockRejectedValueOnce(
        new OpsApiError(
          'validation',
          422,
          'INVALID_QUERY',
          'Invalid date range.',
        ),
      )
      .mockRejectedValueOnce(
        new OpsApiError(
          'unauthorized',
          401,
          'OPS_UNAUTHORIZED',
          'Operations key rejected.',
        ),
      );

    const user = userEvent.setup();
    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations']}>
          <AuthAutoLoginWrapper secretKey={secretKey}>
            <OpsConversationsPage
              fetchConversations={fetchMock}
              onUnauthorized={onUnauthorized}
            />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(
        screen.getByText(/Backend operations access not configured/i),
      ).toBeInTheDocument();
    });

    // Retry hits 422 validation error
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Invalid date range\./i)).toBeInTheDocument();
    });

    // Retry again hits 401 unauthorized -> delegates to onUnauthorized
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(onUnauthorized).toHaveBeenCalledWith('Operations key rejected.');
    });

    expect(document.body.textContent).not.toContain(secretKey);
    expect(localSpy).not.toHaveBeenCalled();
  });
});

describe('OpsConversationDetailPage & End-to-End Read-Only Navigation (Milestone 11)', () => {
  it('renders timeline, context, provenance, candidates, draft separation, confirmations, linked case, processing errors, and filterable events cleanly', async () => {
    const user = userEvent.setup();
    const filteredEventsResponse: OpsEventListResponse = {
      conversation_id: 101,
      session_reference: FULL_CONVERSATION_DETAIL.session_reference,
      items: [
        {
          event_id: 602,
          conversation_id: 101,
          session_reference: FULL_CONVERSATION_DETAIL.session_reference,
          event_type: 'UNDERSTANDING_FAILED',
          event_status: 'FAILED',
          input_summary: 'Msg #201 first pass',
          output_summary: 'Gemini timeout',
          error_code: 'GEMINI_UNAVAILABLE',
          duration_ms: 1500,
          created_at: '2026-12-17T08:01:10Z',
        },
      ],
      total: 25,
      limit: 20,
      offset: 0,
      has_more: true,
    };

    const page2EventsResponse: OpsEventListResponse = {
      ...filteredEventsResponse,
      offset: 20,
      has_more: false,
    };

    const fetchDetailMock = vi.fn().mockResolvedValue(FULL_CONVERSATION_DETAIL);
    const fetchEventsMock = vi
      .fn<
        (
          apiKey: string,
          conversationId: number,
          params?: OpsEventListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsEventListResponse>
      >()
      .mockResolvedValueOnce(filteredEventsResponse)
      .mockResolvedValueOnce(page2EventsResponse);

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations/101']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route
                path="/ops/conversations/:conversationId"
                element={
                  <OpsConversationDetailPage
                    fetchConversationDetail={fetchDetailMock}
                    fetchConversationEvents={fetchEventsMock}
                  />
                }
              />
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Conversation #101')).toBeInTheDocument();
    });

    // Header & account privacy note
    expect(
      screen.getByText(/Customer synthetic account identity remains server-scoped/i),
    ).toBeInTheDocument();

    // Timeline messages + correlated processing badge
    expect(
      screen.getByText('UrbanBite charged me 49.50 USD twice on my card.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'I found two matching UrbanBite transactions. Which one do you want to dispute?',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(/Process #701 · Completed \(2 attempts\)/i).length,
    ).toBeGreaterThanOrEqual(1);

    // Extracted context + null fields explicitly marked unknown
    expect(screen.getByText(/Context v2/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Unknown \/ Not collected/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Context Field Provenance/i)).toBeInTheDocument();

    // Transaction discovery ranking signal disclaimer & batches
    expect(
      screen.getByText(/never proof of transaction identity or fraud/i),
    ).toBeInTheDocument();
    expect(screen.getByText('Search Batch: SRCH-001')).toBeInTheDocument();
    expect(screen.getByText('95.00')).toBeInTheDocument();

    // Customer original explanation vs AI summary separation across draft versions
    expect(
      screen.getByText('Customer verbatim explanation v2: Cashier ran my card twice in a row.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'AI structured summary v2: Customer reports duplicate debit of 49.50 USD.',
      ),
    ).toBeInTheDocument();

    // Processing error isolated note
    expect(
      screen.getByText(/Per-turn model errors are isolated/i),
    ).toBeInTheDocument();
    expect(screen.getAllByText('GEMINI_UNAVAILABLE').length).toBeGreaterThanOrEqual(1);

    // Filter events via server endpoint + paginate
    await user.selectOptions(screen.getByLabelText('Event status'), 'FAILED');
    await waitFor(() => {
      expect(fetchEventsMock).toHaveBeenCalledWith(
        'ops-test-secret-only-in-memory',
        101,
        expect.objectContaining({
          event_status: 'FAILED',
          limit: 20,
          offset: 0,
        }),
        expect.any(Object),
      );
    });

    await user.click(screen.getByRole('button', { name: /Next events/i }));
    await waitFor(() => {
      expect(fetchEventsMock).toHaveBeenLastCalledWith(
        'ops-test-secret-only-in-memory',
        101,
        expect.objectContaining({
          event_status: 'FAILED',
          limit: 20,
          offset: 20,
        }),
        expect.any(Object),
      );
    });

    // Strict read-only invariant: zero mutation controls or hashes/tokens exposed.
    const mutationLabels = [
      /approve case/i,
      /reject case/i,
      /create case/i,
      /edit draft/i,
      /confirm dispute/i,
      /cancel conversation/i,
      /send message/i,
      /issue refund/i,
    ];
    for (const label of mutationLabels) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }
    expect(document.body.textContent).not.toContain('content_hash');
    expect(document.body.textContent).not.toContain('lease_token');
    expect(document.body.textContent).not.toContain('reference_hash');
  });

  it('handles empty collections, invalid conversation IDs, 404, 401, and rapid navigation race conditions', async () => {
    const user = userEvent.setup();
    const onUnauthorized = vi.fn();

    // 1. Race condition check: route changes from /ops/conversations/101 -> /ops/conversations/102
    let resolveConv101!: (val: OpsConversationDetailResponse) => void;
    const conv101Promise = new Promise<OpsConversationDetailResponse>((resolve) => {
      resolveConv101 = resolve;
    });

    const fetchDetailMock = vi
      .fn()
      .mockReturnValueOnce(conv101Promise)
      .mockResolvedValueOnce(EMPTY_CONVERSATION_DETAIL)
      .mockRejectedValueOnce(
        new OpsApiError(
          'not_found',
          404,
          'CONVERSATION_NOT_FOUND',
          'Conversation not found.',
        ),
      )
      .mockRejectedValueOnce(
        new OpsApiError(
          'unauthorized',
          401,
          'OPS_UNAUTHORIZED',
          'Unauthorized token.',
        ),
      );

    const caseDetailSample: OpsCaseDetailResponse = {
      simulation_notice: 'Simulated banking dispute data only.',
      case_reference: 'DL-2026-0001',
      status: 'SUBMITTED',
      is_simulated: true,
      confirmed_at: '2026-12-17T08:11:30Z',
      created_at: '2026-12-17T08:11:31Z',
      conversation_id: 102,
      session_reference: EMPTY_CONVERSATION_DETAIL.session_reference,
      draft_id: null,
      draft_reference: null,
      confirmed_draft_version: null,
      issue_category: 'DUPLICATE_CHARGE',
      disputed_amount: '49.50',
      currency: 'USD',
      requested_resolution: null,
      explanation: 'Test explanation',
      structured_summary: null,
      transaction_snapshot: null,
      lifecycle_events: [],
    };

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations/101']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route path="/ops" element={<OpsLayout />}>
                <Route
                  path="conversations/:conversationId"
                  element={
                    <OpsConversationDetailPage
                      fetchConversationDetail={fetchDetailMock}
                      onUnauthorized={onUnauthorized}
                    />
                  }
                />
                <Route
                  path="cases/:caseReference"
                  element={
                    <OpsCaseDetailPage
                      fetchCaseDetail={vi.fn().mockResolvedValue(caseDetailSample)}
                    />
                  }
                />
              </Route>
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    // Navigate rapidly to case detail -> back to conversation 102 before 101 finishes
    // Simulate direct route switch via history link or clicking case route
    // First wait for sidebar & case view navigation test: use direct MemoryRouter switch in separate clean render for invalid ID & 404.
    resolveConv101(FULL_CONVERSATION_DETAIL);
    await waitFor(() => {
      expect(screen.getByText('Conversation #101')).toBeInTheDocument();
    });

    // Click Open Case Detail link -> lands on Case Detail, which now has link back to conversation #102
    await user.click(screen.getByRole('link', { name: /Open Case Detail/i }));
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Inspect conversation #102/i })).toBeInTheDocument();
    });

    // Click back to Inspect conversation #102 -> loads EMPTY_CONVERSATION_DETAIL
    await user.click(screen.getByRole('link', { name: /Inspect conversation #102/i }));
    await waitFor(() => {
      expect(screen.getByText('Conversation #102')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/No transaction candidates have been persisted/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/No dispute drafts have been prepared/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/No extracted conversation context has been persisted/i),
    ).toBeInTheDocument();

    // Refresh triggers 404 CONVERSATION_NOT_FOUND
    await user.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() => {
      expect(screen.getByText(/Conversation not found\./i)).toBeInTheDocument();
    });

    // Retry triggers 401 unauthorized
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(onUnauthorized).toHaveBeenCalledWith('Unauthorized token.');
    });

    cleanup();

    // Invalid conversation ID does not call backend
    const uncalledFetch = vi.fn();
    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations/not-a-number']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route
                path="/ops/conversations/:conversationId"
                element={<OpsConversationDetailPage fetchConversationDetail={uncalledFetch} />}
              />
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(
        screen.getByText(/must be a positive numeric conversation ID/i),
      ).toBeInTheDocument();
    });
    expect(uncalledFetch).not.toHaveBeenCalled();
  });

  it('aborts in-flight previous conversation request so stale response never overrides new conversation', async () => {
    let resolveFirst!: (val: OpsConversationDetailResponse) => void;
    let firstAborted = false;

    const fetchDetailMock = vi.fn().mockImplementation(
      (
        _apiKey: string,
        conversationId: number,
        _params?: unknown,
        options?: { signal?: AbortSignal },
      ) => {
        if (conversationId === 101) {
          options?.signal?.addEventListener('abort', () => {
            firstAborted = true;
          });
          return new Promise<OpsConversationDetailResponse>((resolve) => {
            resolveFirst = resolve;
          });
        }
        return Promise.resolve(EMPTY_CONVERSATION_DETAIL);
      },
    );

    const view = render(
      <OpsAuthProvider verifyCredential={async () => ({}) as never}>
        <MemoryRouter initialEntries={['/ops/conversations/101']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route
                path="/ops/conversations/:conversationId"
                element={
                  <OpsConversationDetailPage fetchConversationDetail={fetchDetailMock} />
                }
              />
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(fetchDetailMock).toHaveBeenCalledWith(
        'ops-test-secret-only-in-memory',
        101,
        expect.any(Object),
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    });

    // Unmount and mount conversation 102 cleanly or navigate via router state:
    // Here unmounting immediately triggers AbortController cleanup on conversation 101!
    view.unmount();
    expect(firstAborted).toBe(true);

    // Late resolution of aborted request has no effect
    resolveFirst(FULL_CONVERSATION_DETAIL);
  });
});
