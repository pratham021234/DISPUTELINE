import { afterEach, describe, expect, it, vi } from 'vitest';
import { CustomerApiError, customerApiClient } from './customerClient';

const ORIGINAL_FETCH = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = ORIGINAL_FETCH;
  vi.restoreAllMocks();
});

describe('customerApiClient', () => {
  it('calls customer endpoints with omit credentials, no-store cache, and zero ops auth headers', async () => {
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      expect(init?.credentials).toBe('omit');
      expect(init?.cache).toBe('no-store');
      const headers = init?.headers as Record<string, string> | undefined;
      expect(headers?.Authorization).toBeUndefined();

      if (url.endsWith('/api/v1/conversations') && init?.method === 'POST') {
        return new Response(
          JSON.stringify({
            id: 1,
            session_reference: 'sess_abc_123',
            current_state: 'GREETING',
            status: 'ACTIVE',
            created_at: '2026-12-17T10:00:00Z',
            updated_at: '2026-12-17T10:00:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/conversations/sess_abc_123/messages') && init?.method === 'POST') {
        expect(JSON.parse(String(init.body))).toEqual({
          role: 'customer',
          content: 'Double charge at UrbanBite',
        });
        return new Response(
          JSON.stringify({
            id: 10,
            role: 'customer',
            content: 'Double charge at UrbanBite',
            created_at: '2026-12-17T10:01:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/conversations/sess_abc_123/process')) {
        expect(JSON.parse(String(init?.body))).toEqual({ message_id: 10 });
        return new Response(
          JSON.stringify({
            session_reference: 'sess_abc_123',
            message_id: 10,
            current_state: 'ISSUE_COLLECTION',
            response_type: 'CLARIFICATION_REQUIRED',
            assistant_message: {
              id: 11,
              role: 'assistant',
              content: 'What amount was charged?',
              created_at: '2026-12-17T10:01:02Z',
            },
            interpretation_summary: null,
            missing_fields: ['amount'],
            search_reference: null,
            transaction_candidates: [],
            dispute_draft: null,
            requires_customer_action: true,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/messages?limit=50&offset=0')) {
        return new Response(
          JSON.stringify({
            session_reference: 'sess_abc_123',
            current_state: 'ISSUE_COLLECTION',
            status: 'ACTIVE',
            messages: [
              {
                id: 10,
                role: 'customer',
                content: 'Double charge at UrbanBite',
                created_at: '2026-12-17T10:01:00Z',
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
            has_more: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          id: 1,
          session_reference: 'sess_abc_123',
          current_state: 'GREETING',
          status: 'ACTIVE',
          created_at: '2026-12-17T10:00:00Z',
          updated_at: '2026-12-17T10:00:00Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });
    globalThis.fetch = fetchMock;

    const opts = { baseUrl: 'http://127.0.0.1:8000' };
    const created = await customerApiClient.createConversation(opts);
    expect(created.session_reference).toBe('sess_abc_123');

    const fetched = await customerApiClient.getConversation('sess_abc_123', opts);
    expect(fetched.current_state).toBe('GREETING');

    const sent = await customerApiClient.sendMessage(
      'sess_abc_123',
      '  Double charge at UrbanBite  ',
      opts,
    );
    expect(sent.id).toBe(10);

    const listed = await customerApiClient.listMessages(
      'sess_abc_123',
      { limit: 50, offset: 0 },
      opts,
    );
    expect(listed.messages).toHaveLength(1);

    const processed = await customerApiClient.processMessage('sess_abc_123', 10, opts);
    expect(processed.assistant_message?.content).toBe('What amount was charged?');
  });

  it('validates session references, rejects malformed responses, and normalizes HTTP and network errors', async () => {
    const opts = { baseUrl: 'http://127.0.0.1:8000' };

    await expect(
      customerApiClient.getConversation('  bad session ref  ', opts),
    ).rejects.toMatchObject({
      kind: 'validation',
      code: 'INVALID_SESSION_REFERENCE',
    });

    await expect(
      customerApiClient.sendMessage('sess_ok', '   ', opts),
    ).rejects.toMatchObject({
      kind: 'validation',
      code: 'EMPTY_MESSAGE',
    });

    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          error: {
            code: 'SENSITIVE_DATA_REJECTED',
            message: 'Please remove OTP or PIN secrets.',
          },
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(
      customerApiClient.sendMessage('sess_ok', 'OTP 123456', opts),
    ).rejects.toMatchObject({
      kind: 'validation',
      status: 422,
      code: 'SENSITIVE_DATA_REJECTED',
    });

    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          error: { code: 'CONVERSATION_NOT_FOUND', message: 'Not found.' },
        }),
        { status: 404, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await expect(
      customerApiClient.getConversation('sess_missing', opts),
    ).rejects.toMatchObject({
      kind: 'not_found',
      status: 404,
      code: 'CONVERSATION_NOT_FOUND',
    });

    globalThis.fetch = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify({ unexpected: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    await expect(customerApiClient.createConversation(opts)).rejects.toMatchObject({
      kind: 'malformed',
      code: 'MALFORMED_RESPONSE',
    });

    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(customerApiClient.createConversation(opts)).rejects.toBeInstanceOf(
      CustomerApiError,
    );
    await expect(customerApiClient.createConversation(opts)).rejects.toMatchObject({
      kind: 'network',
      code: 'NETWORK_ERROR',
    });
  });
});
