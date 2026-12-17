import { afterEach, describe, expect, it, vi } from 'vitest';
import { OpsApiError, opsApiClient } from './opsClient';
import type { OpsDashboardResponse } from './opsTypes';

const VALID_DASHBOARD: OpsDashboardResponse = {
  simulation_notice: 'Simulated operations view.',
  total_conversations: 4,
  nonterminal_conversations: 2,
  conversations_by_state: { GREETING: 0, ISSUE_COLLECTION: 1, CONFIRMATION: 1, COMPLETED: 2 },
  total_cases: 2,
  cases_by_status: { SUBMITTED: 2 },
  total_transaction_searches: 3,
  confirmations_by_status: { PENDING: 1, CONFIRMED: 2, CANCELLED: 0, INVALIDATED: 0, EXPIRED: 0 },
  pending_confirmations: 1,
  total_agent_events: 28,
  total_processing_attempts: 6,
  failed_processing_attempts: 1,
  active_processing_records: 0,
  unresolved_failed_processing_records: 0,
  failed_understanding_attempts: 1,
  validation_failures: 1,
  unique_conversations_with_failures: 1,
  processing_records_by_status: { PROCESSING: 0, COMPLETED: 4, FAILED: 0 },
  metric_definitions: { total_conversations: 'Count of persisted conversations.' },
};

describe('opsApiClient', () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('sends Authorization Bearer header without putting key in URL or sending cookies', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(VALID_DASHBOARD), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    globalThis.fetch = fetchMock;

    const secretKey = 'ops_secret_unit_test_key';
    const res = await opsApiClient.getDashboard(secretKey, {
      baseUrl: 'http://127.0.0.1:8000/',
    });

    expect(res).toEqual(VALID_DASHBOARD);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [calledUrl, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(calledUrl).toBe('http://127.0.0.1:8000/api/v1/ops/dashboard');
    expect(calledUrl).not.toContain(secretKey);
    expect(init.method).toBe('GET');
    expect(init.credentials).toBe('omit');
    expect(init.cache).toBe('no-store');
    expect(init.headers).toEqual({
      Accept: 'application/json',
      Authorization: `Bearer ${secretKey}`,
    });
  });

  it('builds encoded URLs for all Milestone 8 endpoints cleanly', async () => {
    const paginatedPayload = { items: [], total: 0, limit: 20, offset: 0, has_more: false };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/ops/cases/CASE-')) {
        return new Response(
          JSON.stringify({
            case_reference: 'CASE-1234',
            status: 'SUBMITTED',
            is_simulated: true,
            simulation_notice: 'Simulated',
            created_at: '2026-12-17T00:00:00Z',
            confirmed_at: '2026-12-17T00:01:00Z',
            conversation_id: 7,
            session_reference: 'sess_abc',
            draft_id: 3,
            draft_reference: 'dft_abc',
            confirmed_draft_version: 1,
            issue_category: 'DUPLICATE_CHARGE',
            disputed_amount: '640.00',
            currency: 'INR',
            requested_resolution: 'Refund',
            explanation: 'Charged twice',
            structured_summary: 'Summary',
            transaction_snapshot: null,
            lifecycle_events: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/api/v1/ops/cases')) {
        return new Response(
          JSON.stringify({ ...paginatedPayload, simulation_notice: 'Simulated' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/events')) {
        return new Response(
          JSON.stringify({ ...paginatedPayload, conversation_id: 7, session_reference: 'sess_abc' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/api/v1/ops/conversations/7')) {
        return new Response(
          JSON.stringify({
            simulation_notice: 'Simulated',
            conversation_id: 7,
            session_reference: 'sess_abc',
            current_state: 'COMPLETED',
            status: 'ACTIVE',
            is_terminal: true,
            created_at: '2026-12-17T00:00:00Z',
            updated_at: '2026-12-17T00:01:00Z',
            extracted_context: null,
            case: null,
            messages: [],
            messages_total: 0,
            messages_limit: 100,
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
            events_limit: 100,
            events_offset: 0,
            events_has_more: false,
            processing_records: [],
            processing_records_total: 0,
            processing_records_has_more: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify(paginatedPayload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const opts = { baseUrl: 'http://127.0.0.1:8000' };
    await opsApiClient.listCases(
      'k1',
      {
        limit: 10,
        offset: 20,
        case_reference: 'CASE-12',
        status: 'SUBMITTED',
        issue_category: 'DUPLICATE_CHARGE',
        created_from: '2026-12-01',
        created_to: '2026-12-17',
        sort_by: 'disputed_amount',
        sort_order: 'asc',
      },
      opts,
    );
    await opsApiClient.getCaseDetail('k1', 'CASE-1234', opts);
    await opsApiClient.listConversations('k1', { state: 'COMPLETED' }, opts);
    await opsApiClient.getConversationDetail('k1', 7, { message_limit: 25 }, opts);
    await opsApiClient.listConversationEvents('k1', 7, { event_status: 'FAILED' }, opts);
    await opsApiClient.listProcessingRecords('k1', { has_error: true }, opts);

    const urls = fetchMock.mock.calls.map(([u]) => String(u));
    expect(urls).toEqual([
      'http://127.0.0.1:8000/api/v1/ops/cases?limit=10&offset=20&case_reference=CASE-12&status=SUBMITTED&issue_category=DUPLICATE_CHARGE&created_from=2026-12-01&created_to=2026-12-17&sort_by=disputed_amount&sort_order=asc',
      'http://127.0.0.1:8000/api/v1/ops/cases/CASE-1234',
      'http://127.0.0.1:8000/api/v1/ops/conversations?state=COMPLETED',
      'http://127.0.0.1:8000/api/v1/ops/conversations/7?message_limit=25',
      'http://127.0.0.1:8000/api/v1/ops/conversations/7/events?event_status=FAILED',
      'http://127.0.0.1:8000/api/v1/ops/processing?has_error=true',
    ]);

    // 404 case detail rejection + malformed item validation + blank reference guard.
    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({ error: { code: 'CASE_NOT_FOUND', message: 'Not found.' } }),
        { status: 404, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.getCaseDetail('k1', 'CASE-MISSING', opts)).rejects.toMatchObject({
      kind: 'not_found',
      status: 404,
      code: 'CASE_NOT_FOUND',
    });

    await expect(opsApiClient.getCaseDetail('k1', '   ', opts)).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_CASE_REFERENCE',
    });

    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          simulation_notice: 'Sim',
          items: [{ unexpected_case: true }],
          total: 1,
          limit: 20,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.listCases('k1', undefined, opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });
  });

  it('normalizes 401, 503 not_configured, network, and malformed errors without retrying auth failures', async () => {
    const fetch401 = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: { code: 'OPS_UNAUTHORIZED', message: 'Operations authorization required.' },
        }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    globalThis.fetch = fetch401;

    await expect(
      opsApiClient.getDashboard('bad_key', { baseUrl: 'http://127.0.0.1:8000' }),
    ).rejects.toMatchObject({
      name: 'OpsApiError',
      kind: 'unauthorized',
      status: 401,
      code: 'OPS_UNAUTHORIZED',
    });
    expect(fetch401).toHaveBeenCalledTimes(1);

    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: { code: 'OPS_NOT_CONFIGURED', message: 'Not configured.' },
        }),
        { status: 503, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(
      opsApiClient.getDashboard('k', { baseUrl: 'http://127.0.0.1:8000' }),
    ).rejects.toMatchObject({
      kind: 'not_configured',
      status: 503,
      code: 'OPS_NOT_CONFIGURED',
    });

    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(
      opsApiClient.getDashboard('k', { baseUrl: 'http://127.0.0.1:8000' }),
    ).rejects.toBeInstanceOf(OpsApiError);
    await expect(
      opsApiClient.getDashboard('k', { baseUrl: 'http://127.0.0.1:8000' }),
    ).rejects.toMatchObject({ kind: 'network', code: 'NETWORK_ERROR' });

    // 200 OK with invalid payload structure triggers malformed error cleanly.
    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ unexpected: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    await expect(
      opsApiClient.getDashboard('k', { baseUrl: 'http://127.0.0.1:8000' }),
    ).rejects.toMatchObject({ kind: 'malformed', code: 'MALFORMED_RESPONSE' });
  });

  it('builds full conversation, detail, and event queries and rejects invalid IDs or malformed payloads', async () => {
    const validDetailPayload = {
      simulation_notice: 'Synthetic banking data only',
      conversation_id: 7,
      session_reference: 'sess_ok_07',
      current_state: 'COMPLETED',
      status: 'CLOSED',
      is_terminal: true,
      created_at: '2026-12-17T08:00:00Z',
      updated_at: '2026-12-17T08:10:00Z',
      extracted_context: null,
      case: null,
      messages: [
        {
          message_id: 101,
          role: 'CUSTOMER',
          content: 'Duplicate charge at UrbanBite.',
          created_at: '2026-12-17T08:01:00Z',
        },
      ],
      messages_total: 1,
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
      events: [
        {
          event_id: 501,
          conversation_id: 7,
          session_reference: 'sess_ok_07',
          event_type: 'CONVERSATION_CREATED',
          event_status: 'SUCCESS',
          input_summary: null,
          output_summary: 'Created',
          error_code: null,
          duration_ms: 2,
          created_at: '2026-12-17T08:00:00Z',
        },
      ],
      events_total: 1,
      events_limit: 20,
      events_offset: 0,
      events_has_more: false,
      processing_records: [],
      processing_records_total: 0,
      processing_records_has_more: false,
    };

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/events')) {
        return new Response(
          JSON.stringify({
            conversation_id: 7,
            session_reference: 'sess_ok_07',
            items: validDetailPayload.events,
            total: 1,
            limit: 15,
            offset: 15,
            has_more: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/conversations/7')) {
        return new Response(JSON.stringify(validDetailPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(
        JSON.stringify({
          items: [
            {
              conversation_id: 7,
              session_reference: 'sess_ok_07',
              current_state: 'COMPLETED',
              status: 'CLOSED',
              is_terminal: true,
              created_at: '2026-12-17T08:00:00Z',
              updated_at: '2026-12-17T08:10:00Z',
              message_count: 1,
              event_count: 1,
              has_case: false,
              case_reference: null,
            },
          ],
          total: 1,
          limit: 25,
          offset: 50,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });
    globalThis.fetch = fetchMock;

    const opts = { baseUrl: 'http://127.0.0.1:8000' };
    await opsApiClient.listConversations(
      'k1',
      {
        limit: 25,
        offset: 50,
        state: 'COMPLETED',
        session_reference: 'sess_ok',
        created_from: '2026-12-01',
        created_to: '2026-12-17',
        sort_by: 'created_at',
        sort_order: 'asc',
      },
      opts,
    );
    const detail = await opsApiClient.getConversationDetail(
      'k1',
      7,
      {
        message_limit: 50,
        message_offset: 100,
        event_limit: 20,
        event_offset: 40,
      },
      opts,
    );
    expect(detail.messages).toHaveLength(1);

    const events = await opsApiClient.listConversationEvents(
      'k1',
      7,
      {
        limit: 15,
        offset: 15,
        event_type: 'CONVERSATION_CREATED',
        event_status: 'SUCCESS',
      },
      opts,
    );
    expect(events.items).toHaveLength(1);

    const urls = fetchMock.mock.calls.map(([u]) => String(u));
    expect(urls).toEqual([
      'http://127.0.0.1:8000/api/v1/ops/conversations?limit=25&offset=50&state=COMPLETED&session_reference=sess_ok&created_from=2026-12-01&created_to=2026-12-17&sort_by=created_at&sort_order=asc',
      'http://127.0.0.1:8000/api/v1/ops/conversations/7?message_limit=50&message_offset=100&event_limit=20&event_offset=40',
      'http://127.0.0.1:8000/api/v1/ops/conversations/7/events?limit=15&offset=15&event_type=CONVERSATION_CREATED&event_status=SUCCESS',
    ]);

    // Invalid conversation ID guards fail client-side cleanly before fetch.
    await expect(opsApiClient.getConversationDetail('k1', 0, undefined, opts)).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_CONVERSATION_ID',
    });
    await expect(opsApiClient.getConversationDetail('k1', -4, undefined, opts)).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_CONVERSATION_ID',
    });
    await expect(opsApiClient.listConversationEvents('k1', 1.5, undefined, opts)).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_CONVERSATION_ID',
    });

    // Malformed conversation list item rejected.
    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          items: [{ conversation_id: 'bad' }],
          total: 1,
          limit: 20,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.listConversations('k1', undefined, opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });

    // Malformed conversation detail rejected.
    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({ ...validDetailPayload, messages: [{ invalid: true }] }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.getConversationDetail('k1', 7, undefined, opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });

    // 404 CONVERSATION_NOT_FOUND properly normalized.
    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({ error: { code: 'CONVERSATION_NOT_FOUND', message: 'Not found.' } }),
        { status: 404, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.getConversationDetail('k1', 999, undefined, opts)).rejects.toMatchObject({
      kind: 'not_found',
      status: 404,
      code: 'CONVERSATION_NOT_FOUND',
    });

    // Processing records query serialization and malformed item rejection.
    const procFetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          items: [
            {
              process_id: 1,
              conversation_id: 7,
              session_reference: 'sess_ok_07',
              message_id: 12,
              message_reference: 'msg_12',
              status: 'FAILED',
              attempt_count: 2,
              context_version: 1,
              response_type: null,
              result_state: null,
              assistant_message_id: null,
              search_reference: null,
              error_code: 'GEMINI_TIMEOUT',
              processing_started_at: '2026-12-17T08:00:00Z',
              lease_expires_at: '2026-12-17T08:00:30Z',
              created_at: '2026-12-17T08:00:00Z',
              completed_at: null,
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    globalThis.fetch = procFetch;
    const procList = await opsApiClient.listProcessingRecords(
      'k1',
      { limit: 50, offset: 100, status: 'FAILED', conversation_id: 7, has_error: true },
      opts,
    );
    expect(procList.items[0]?.error_code).toBe('GEMINI_TIMEOUT');
    expect(String(procFetch.mock.calls[0]?.[0])).toBe(
      'http://127.0.0.1:8000/api/v1/ops/processing?limit=50&offset=100&status=FAILED&conversation_id=7&has_error=true',
    );

    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          items: [{ process_id: 'bad' }],
          total: 1,
          limit: 50,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.listProcessingRecords('k1', undefined, opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });

    // Global events endpoint serialization, optional param omission, validation, and malformed guard.
    const eventsFetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          items: [
            {
              event_id: 101,
              conversation_id: 7,
              session_reference: 'sess_ok_07',
              event_type: 'STATE_TRANSITION',
              event_status: 'SUCCESS',
              input_summary: 'from=GREETING',
              output_summary: 'to=ISSUE_COLLECTION',
              error_code: null,
              duration_ms: 14,
              created_at: '2026-12-17T08:00:00Z',
            },
          ],
          total: 1,
          limit: 100,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    globalThis.fetch = eventsFetch;

    const bareEvents = await opsApiClient.listEvents('k1', undefined, opts);
    expect(bareEvents.items).toHaveLength(1);
    expect(String(eventsFetch.mock.calls[0]?.[0])).toBe(
      'http://127.0.0.1:8000/api/v1/ops/events',
    );

    await opsApiClient.listEvents(
      'k1',
      {
        limit: 50,
        offset: 50,
        event_type: 'UNDERSTANDING_FAILED',
        event_status: 'FAILED',
        conversation_id: 7,
        created_from: '2026-12-01',
        created_to: '2026-12-17',
      },
      opts,
    );
    expect(String(eventsFetch.mock.calls[1]?.[0])).toBe(
      'http://127.0.0.1:8000/api/v1/ops/events?limit=50&offset=50&event_type=UNDERSTANDING_FAILED&event_status=FAILED&conversation_id=7&created_from=2026-12-01&created_to=2026-12-17',
    );

    await expect(
      opsApiClient.listEvents('k1', { conversation_id: 0 }, opts),
    ).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_CONVERSATION_ID',
    });

    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          items: [{ event_id: 'bad' }],
          total: 1,
          limit: 100,
          offset: 0,
          has_more: false,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(opsApiClient.listEvents('k1', undefined, opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });
  });
});
