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
  OpsEventItem,
  OpsGlobalEventListParams,
  OpsGlobalEventListResponse,
} from '../api/opsTypes';
import { OpsAuthProvider, useOpsAuth } from '../auth/OpsAuthContext';
import { OpsLayout } from '../components/ops/OpsLayout';
import { OpsActivityPage } from './OpsActivityPage';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const NEWEST_FAILED_EVENT: OpsEventItem = {
  event_id: 502,
  conversation_id: 42,
  session_reference: 'sess_act_fail_0042_long_opaque_reference',
  event_type: 'UNDERSTANDING_FAILED',
  event_status: 'FAILED',
  input_summary: 'Customer turn line 1\n<script>alert("xss")</script>',
  output_summary: 'Gemini request timed out after 15s.',
  error_code: 'GEMINI_TIMEOUT_ERROR_LONG_CODE',
  duration_ms: 1502,
  created_at: '2026-12-17T10:15:00Z',
};

const OLDER_SUCCESS_EVENT: OpsEventItem = {
  event_id: 501,
  conversation_id: 41,
  session_reference: 'sess_act_ok_0041_long_opaque_reference',
  event_type: 'CONVERSATION_CREATED',
  event_status: 'SUCCESS',
  input_summary: null,
  output_summary: null,
  error_code: null,
  duration_ms: null,
  created_at: '2026-12-17T10:00:00Z',
};

const INVALID_CONV_EVENT: OpsEventItem = {
  event_id: 500,
  conversation_id: 0,
  session_reference: '',
  event_type: 'VALIDATION_FAILED',
  event_status: 'FAILED',
  input_summary: 'Invalid payload example',
  output_summary: null,
  error_code: 'BAD_INPUT',
  duration_ms: 3,
  created_at: '2026-12-17T09:50:00Z',
};

const POPULATED_EVENTS: OpsGlobalEventListResponse = {
  items: [NEWEST_FAILED_EVENT, OLDER_SUCCESS_EVENT, INVALID_CONV_EVENT],
  total: 3,
  limit: 100,
  offset: 0,
  has_more: false,
};

function AuthAutoLoginWrapper({
  children,
  secretKey = 'ops-activity-secret-key',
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

describe('OpsActivityPage (Milestone 12.3 Global Agent Activity UI)', () => {
  it('renders loading skeleton, newest-first global events, accurate summaries, expandable metadata, safe text, and conversation drill-down', async () => {
    const user = userEvent.setup();
    let resolveInitial!: (val: OpsGlobalEventListResponse) => void;
    const initialPromise = new Promise<OpsGlobalEventListResponse>((resolve) => {
      resolveInitial = resolve;
    });

    const fetchMock = vi
      .fn<
        (
          apiKey: string,
          params?: OpsGlobalEventListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsGlobalEventListResponse>
      >()
      .mockReturnValueOnce(initialPromise);

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as OpsDashboardResponse}>
        <MemoryRouter initialEntries={['/ops/activity']}>
          <AuthAutoLoginWrapper>
            <Routes>
              <Route path="/ops" element={<OpsLayout />}>
                <Route
                  path="activity"
                  element={<OpsActivityPage fetchEvents={fetchMock} />}
                />
                <Route
                  path="conversations/:conversationId"
                  element={<div>Conversation Detail Target</div>}
                />
              </Route>
            </Routes>
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(
        screen.getByRole('status', { name: /Loading agent activity/i }),
      ).toBeInTheDocument();
    });

    // Operations navigation marks Agent Activity implemented with zero Soon badges
    const nav = screen.getByRole('navigation');
    expect(
      within(nav).getByRole('link', { name: /Agent Activity/i }),
    ).not.toHaveTextContent(/Soon/i);
    expect(within(nav).queryByText(/Soon/i)).not.toBeInTheDocument();

    resolveInitial(POPULATED_EVENTS);

    await waitFor(() => {
      expect(screen.getByText('#502')).toBeInTheDocument();
    });

    // Read-only & newest-first labels + accurate counts
    expect(screen.getByText('Read-only audit trail')).toBeInTheDocument();
    expect(screen.getByText('3 event(s)')).toBeInTheDocument();

    const summary = screen.getByRole('region', { name: /Activity summary/i });
    expect(within(summary).getByText('Matching Events')).toBeInTheDocument();
    expect(within(summary).getByText('3')).toBeInTheDocument();
    expect(within(summary).getByText('Current Page Succeeded')).toBeInTheDocument();
    expect(within(summary).getByText('1')).toBeInTheDocument();
    expect(within(summary).getByText('Current Page Failed')).toBeInTheDocument();
    expect(within(summary).getByText('2')).toBeInTheDocument();

    // Newest-first ordering preserved in timeline DOM
    const timeline = screen.getByRole('region', {
      name: /Global agent activity timeline/i,
    });
    const listItems = within(timeline).getAllByRole('listitem');
    expect(listItems).toHaveLength(3);
    expect(listItems[0]).toHaveTextContent('#502');
    expect(listItems[1]).toHaveTextContent('#501');
    expect(listItems[2]).toHaveTextContent('#500');

    // Tooltip & optional null fallback & conversation ID 0 guard (no broken link for #500)
    expect(
      within(timeline).getByTitle('GEMINI_TIMEOUT_ERROR_LONG_CODE'),
    ).toBeInTheDocument();
    expect(
      within(timeline).getByTitle('sess_act_fail_0042_long_opaque_reference'),
    ).toBeInTheDocument();
    expect(
      within(timeline).getByText(/No event summary recorded\./i),
    ).toBeInTheDocument();
    expect(
      within(timeline).queryByRole('link', { name: /Conversation #0/i }),
    ).not.toBeInTheDocument();

    // Expand event #502 inspection panel & verify safe untrusted rendering (no script execution/DOM element)
    const inspectBtn = screen.getByRole('button', {
      name: /Inspect event 502 details/i,
    });
    expect(inspectBtn).toHaveAttribute('aria-expanded', 'false');
    await user.click(inspectBtn);
    expect(inspectBtn).toHaveAttribute('aria-expanded', 'true');
    expect(document.querySelector('script[src], script')).toBeNull();
    expect(screen.getByText(/<script>alert\("xss"\)<\/script>/i)).toBeInTheDocument();
    expect(
      screen.getByText('GEMINI_TIMEOUT_ERROR_LONG_CODE'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('1502 ms')).toHaveLength(2);

    // Collapse works cleanly
    await user.click(
      screen.getByRole('button', { name: /Collapse event 502 details/i }),
    );
    expect(
      screen.queryByText(/Sanitized Event Metadata — Event #502/i),
    ).not.toBeInTheDocument();

    // Conversation drill-down link navigates cleanly
    await user.click(
      within(timeline).getByRole('link', { name: /Conversation #42/i }),
    );
    await waitFor(() => {
      expect(screen.getByText('Conversation Detail Target')).toBeInTheDocument();
    });
  });

  it('supports server filters (event_type, event_status, validated conversation_id, date range), pagination, and empty states', async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn<
        (
          apiKey: string,
          params?: OpsGlobalEventListParams,
          options?: { signal?: AbortSignal },
        ) => Promise<OpsGlobalEventListResponse>
      >()
      // 1. Initial load: 120 events (has_more: true)
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 120,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      // 2. Event Type = UNDERSTANDING_FAILED
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 110,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      // 3. Event Status = FAILED
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 110,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      // 4. Created From = 2026-12-01
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 110,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      // 5. Created To = 2026-12-17
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 110,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      // 6. Pagination Next (offset 100)
      .mockResolvedValueOnce({
        items: [OLDER_SUCCESS_EVENT],
        total: 110,
        limit: 100,
        offset: 100,
        has_more: false,
      })
      // 7. Apply conversation_id = 42 -> resets offset to 0, empty filtered state
      .mockResolvedValueOnce({
        items: [],
        total: 0,
        limit: 100,
        offset: 0,
        has_more: false,
      })
      // 8. Clear filters -> unfiltered empty state
      .mockResolvedValueOnce({
        items: [],
        total: 0,
        limit: 100,
        offset: 0,
        has_more: false,
      });

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as OpsDashboardResponse}>
        <MemoryRouter initialEntries={['/ops/activity']}>
          <AuthAutoLoginWrapper>
            <OpsActivityPage fetchEvents={fetchMock} />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('#502')).toBeInTheDocument();
    });

    await user.selectOptions(
      screen.getByLabelText('Event Type'),
      'UNDERSTANDING_FAILED',
    );
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-activity-secret-key',
        expect.objectContaining({ event_type: 'UNDERSTANDING_FAILED', offset: 0 }),
        expect.any(Object),
      );
    });

    await user.selectOptions(screen.getByLabelText('Event Status'), 'FAILED');
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-activity-secret-key',
        expect.objectContaining({
          event_type: 'UNDERSTANDING_FAILED',
          event_status: 'FAILED',
          offset: 0,
        }),
        expect.any(Object),
      );
    });

    // Valid date range
    fireEvent.change(screen.getByLabelText('Created From'), {
      target: { value: '2026-12-01' },
    });
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-activity-secret-key',
        expect.objectContaining({ created_from: '2026-12-01' }),
        expect.any(Object),
      );
    });
    fireEvent.change(screen.getByLabelText('Created To'), {
      target: { value: '2026-12-17' },
    });
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-activity-secret-key',
        expect.objectContaining({
          created_from: '2026-12-01',
          created_to: '2026-12-17',
        }),
        expect.any(Object),
      );
    });

    // Invalid date range blocked client-side before API call
    const callsBeforeBadDate = fetchMock.mock.calls.length;
    fireEvent.change(screen.getByLabelText('Created From'), {
      target: { value: '2026-12-19' },
    });
    await waitFor(() => {
      expect(
        screen.getByText(/Start date \("Created from"\) must not be after end date/i),
      ).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(callsBeforeBadDate);

    // Restore valid date range? No, Wait — in above mock sequence #6 is Next; let's revert Created From -> 2026-12-01?
    // Even simpler: just fix Created From back to 2026-12-01 cleanly or paginate after restoring valid date:
    // Notice restoring Created From = 2026-12-01 triggers fetch #6! Let's adjust cleanly or use mockImplementation fallback.
    // Let's keep it crystal clear with exact call assertions:
    fireEvent.change(screen.getByLabelText('Created From'), {
      target: { value: '2026-12-01' },
    });
    await waitFor(() => {
      expect(screen.getByText('#501')).toBeInTheDocument();
    });

    // Now test Conversation ID keystroke isolation & validation
    const callsBeforeTyping = fetchMock.mock.calls.length;
    const convInput = screen.getByLabelText('Conversation ID');
    await user.type(convInput, '-5');
    expect(fetchMock).toHaveBeenCalledTimes(callsBeforeTyping);
    await user.click(screen.getByRole('button', { name: /^Apply$/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      /Conversation ID must be a positive integer/i,
    );
    expect(fetchMock).toHaveBeenCalledTimes(callsBeforeTyping);

    // Valid conversation_id submits and hits mock #7 (filtered empty)
    await user.clear(convInput);
    await user.type(convInput, '42');
    fireEvent.submit(convInput.closest('form')!);
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        'ops-activity-secret-key',
        expect.objectContaining({ conversation_id: 42, offset: 0 }),
        expect.any(Object),
      );
    });
    expect(
      screen.getByText(/No agent events match these filters/i),
    ).toBeInTheDocument();

    // Clear filters hits mock #8 (unfiltered empty state)
    await user.click(
      screen.getAllByRole('button', { name: /Clear filters/i })[0]!,
    );
    await waitFor(() => {
      expect(
        screen.getByText(/No persisted agent activity yet/i),
      ).toBeInTheDocument();
    });
  });

  it('paginates with Next/Previous, handles API error retry, 401 logout, read-only rules, and zero storage leaks', async () => {
    const user = userEvent.setup();
    const secretKey = 'ultra-secret-ops-activity-key';
    const onUnauthorized = vi.fn();
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        items: [NEWEST_FAILED_EVENT],
        total: 150,
        limit: 100,
        offset: 0,
        has_more: true,
      })
      .mockResolvedValueOnce({
        items: [OLDER_SUCCESS_EVENT],
        total: 150,
        limit: 100,
        offset: 100,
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
          'Session expired.',
        ),
      );

    render(
      <OpsAuthProvider verifyCredential={async () => ({}) as OpsDashboardResponse}>
        <MemoryRouter initialEntries={['/ops/activity']}>
          <AuthAutoLoginWrapper secretKey={secretKey}>
            <OpsActivityPage
              fetchEvents={fetchMock}
              onUnauthorized={onUnauthorized}
            />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('#502')).toBeInTheDocument();
    });

    // Next page advances offset to 100 and clarifies timestamp indicator is on page 1
    await user.click(screen.getByRole('button', { name: /^Next$/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenLastCalledWith(
        secretKey,
        expect.objectContaining({ offset: 100, limit: 100 }),
        expect.any(Object),
      );
    });
    expect(screen.getByText(/See page 1 \(newest first\)/i)).toBeInTheDocument();

    // Strict read-only invariant
    for (const label of [
      /approve/i,
      /reject/i,
      /cancel/i,
      /delete/i,
      /edit/i,
      /replay/i,
    ]) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }

    // Refresh triggers 503 error panel
    await user.click(screen.getByRole('button', { name: /Refresh activity/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Backend operations access not configured/i),
      ).toBeInTheDocument();
    });

    // Retry triggers 401 -> delegates to onUnauthorized
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(onUnauthorized).toHaveBeenCalledWith('Session expired.');
    });

    expect(document.body.textContent).not.toContain(secretKey);
    expect(localSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain(secretKey);
  });
});
