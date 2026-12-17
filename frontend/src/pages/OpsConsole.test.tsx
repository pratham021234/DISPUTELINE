import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../App';
import { OpsApiError } from '../api/opsClient';
import type { OpsDashboardResponse } from '../api/opsTypes';
import { OpsAuthProvider } from '../auth/OpsAuthContext';
import { OpsDashboardPage } from './OpsDashboardPage';

const POPULATED_DASHBOARD: OpsDashboardResponse = {
  simulation_notice:
    'Simulated dispute intake only. No real banking systems connected.',
  total_conversations: 14,
  nonterminal_conversations: 5,
  conversations_by_state: {
    GREETING: 1,
    ISSUE_COLLECTION: 2,
    TRANSACTION_SELECTION: 1,
    DRAFT_REVIEW: 1,
    COMPLETED: 8,
    CANCELLED: 1,
  },
  total_cases: 8,
  cases_by_status: { SUBMITTED: 8 },
  total_transaction_searches: 19,
  confirmations_by_status: {
    PENDING: 1,
    CONFIRMED: 8,
    CANCELLED: 1,
    INVALIDATED: 2,
    EXPIRED: 0,
  },
  pending_confirmations: 1,
  total_agent_events: 142,
  total_processing_attempts: 31,
  failed_processing_attempts: 2,
  active_processing_records: 1,
  unresolved_failed_processing_records: 1,
  failed_understanding_attempts: 2,
  validation_failures: 3,
  unique_conversations_with_failures: 2,
  processing_records_by_status: {
    PROCESSING: 1,
    COMPLETED: 27,
    FAILED: 1,
  },
  metric_definitions: {
    total_conversations: 'Count of persisted conversations across all workflow states.',
    failed_processing_attempts:
      'Historical orchestration/lease failure events (at most one per attempt).',
  },
};

const EMPTY_DASHBOARD: OpsDashboardResponse = {
  simulation_notice:
    'Simulated dispute intake only. No real banking systems connected.',
  total_conversations: 0,
  nonterminal_conversations: 0,
  conversations_by_state: { GREETING: 0, COMPLETED: 0, CANCELLED: 0 },
  total_cases: 0,
  cases_by_status: { SUBMITTED: 0 },
  total_transaction_searches: 0,
  confirmations_by_status: { PENDING: 0, CONFIRMED: 0, CANCELLED: 0, INVALIDATED: 0, EXPIRED: 0 },
  pending_confirmations: 0,
  total_agent_events: 0,
  total_processing_attempts: 0,
  failed_processing_attempts: 0,
  active_processing_records: 0,
  unresolved_failed_processing_records: 0,
  failed_understanding_attempts: 0,
  validation_failures: 0,
  unique_conversations_with_failures: 0,
  processing_records_by_status: { PROCESSING: 0, COMPLETED: 0, FAILED: 0 },
  metric_definitions: { total_conversations: 'Count of persisted conversations.' },
};

function renderFullApp(initialEntries: string[]) {
  return render(
    <OpsAuthProvider>
      <MemoryRouter initialEntries={initialEntries}>
        <AppRoutes />
      </MemoryRouter>
    </OpsAuthProvider>,
  );
}

describe('Operations Console authentication, routing, security, and dashboard states', () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('renders customer portal home route at / cleanly separated from /ops/login', () => {
    renderFullApp(['/']);
    expect(
      screen.getByRole('heading', { name: /Report and review a payment dispute clearly/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Operations Console/i })).toHaveAttribute(
      'href',
      '/ops/login',
    );
  });

  it('blocks direct unauthenticated navigation to protected operations pages', () => {
    renderFullApp(['/ops/overview']);
    expect(
      screen.getByRole('heading', { name: /DisputeLine Operations/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/Operations API Key/i)).toBeInTheDocument();
    expect(screen.queryByText(/Workload & Intake Overview/i)).not.toBeInTheDocument();
  });

  it('validates login input, shows 401/503 feedback, clears entered key, and persists zero browser secrets', async () => {
    const user = userEvent.setup();
    const localSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    const secretKey = 'super_secret_ops_key_value';
    const fetchMock = vi
      .fn()
      // First submit: 401 Unauthorized
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'OPS_UNAUTHORIZED', message: 'Operations authorization required.' },
          }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      // Second submit: 503 OPS_NOT_CONFIGURED
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'OPS_NOT_CONFIGURED', message: 'Not configured.' },
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      // Third submit (verify), Dashboard mount, and Agent Activity mount fetch: return fresh Response per URL.
      .mockImplementation(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/ops/events')) {
          return new Response(
            JSON.stringify({
              items: [],
              total: 0,
              limit: 100,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          );
        }
        return new Response(JSON.stringify(POPULATED_DASHBOARD), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      });
    globalThis.fetch = fetchMock;

    renderFullApp(['/ops/login']);

    // Empty submission rejected client-side without calling backend.
    await user.click(screen.getByRole('button', { name: /Sign in to Operations/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/Enter an Operations API key/i);
    expect(fetchMock).not.toHaveBeenCalled();

    // 401 Unauthorized via Enter key clears input and keeps user on login.
    const input = screen.getByLabelText(/Operations API Key/i) as HTMLInputElement;
    expect(input.type).toBe('password');
    await user.type(input, `${secretKey}{enter}`);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/401/i);
    });
    expect(input.value).toBe('');
    expect(document.body.textContent).not.toContain(secretKey);

    // 503 OPS_NOT_CONFIGURED feedback
    await user.type(input, `${secretKey}{enter}`);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        /not configured on the backend/i,
      );
    });
    expect(input.value).toBe('');

    // Valid login routes to /ops/overview and renders real backend metrics.
    await user.type(input, `${secretKey}{enter}`);
    await waitFor(() => {
      expect(screen.getByText('14')).toBeInTheDocument();
    });
    expect(screen.getByText('142')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(secretKey);

    // Navigation to live Agent Activity route works using persisted global events endpoint.
    await user.click(screen.getByRole('link', { name: /Agent Activity/i }));
    await waitFor(() => {
      expect(screen.getByText(/No persisted agent activity yet/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Read-only audit trail/i)).toBeInTheDocument();

    // Logout clears in-memory session and returns to /ops/login.
    await user.click(screen.getByRole('button', { name: /Log out/i }));
    expect(screen.getByLabelText(/Operations API Key/i)).toBeInTheDocument();

    // Zero browser storage or console leakage of credentials.
    expect(localSetSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain(secretKey);
  });

  it('renders loading skeleton without zero placeholders, populated metrics, manual refresh, empty state, and error/unauthorized states', async () => {
    const user = userEvent.setup();

    // 1. Deferred loading -> populated -> manual refresh -> empty state
    let resolveFirst!: (val: OpsDashboardResponse) => void;
    const firstPromise = new Promise<OpsDashboardResponse>((resolve) => {
      resolveFirst = resolve;
    });

    const fetchDashboardMock = vi
      .fn()
      .mockReturnValueOnce(firstPromise)
      .mockResolvedValueOnce(EMPTY_DASHBOARD);

    const firstRender = render(
      <OpsAuthProvider verifyCredential={async () => POPULATED_DASHBOARD}>
        <MemoryRouter>
          <AuthAutoLoginWrapper>
            <OpsDashboardPage fetchDashboard={fetchDashboardMock} />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    // Login automatically inside wrapper to populate in-memory apiKey cleanly.
    await waitFor(() => {
      expect(screen.getByRole('status', { name: /Loading operations dashboard/i })).toBeInTheDocument();
    });
    expect(screen.queryByText(/Total Conversations/i)).not.toBeInTheDocument();

    resolveFirst(POPULATED_DASHBOARD);
    await waitFor(() => {
      expect(screen.getByText('Total Conversations')).toBeInTheDocument();
    });
    expect(screen.getByText('14')).toBeInTheDocument();
    expect(screen.getByText('19')).toBeInTheDocument();
    expect(screen.getByText('31')).toBeInTheDocument();
    expect(screen.getByText(/Backend Metric Definitions/i)).toBeInTheDocument();
    firstRender.unmount();

    // Simulate backend error state on standalone OpsDashboardPage
    const errorFetch = vi
      .fn()
      .mockRejectedValueOnce(
        new OpsApiError(
          'unavailable',
          503,
          'SERVICE_UNAVAILABLE',
          'Backend unavailable.',
        ),
      )
      .mockResolvedValueOnce(EMPTY_DASHBOARD);

    const { unmount } = render(
      <OpsAuthProvider verifyCredential={async () => POPULATED_DASHBOARD}>
        <MemoryRouter>
          <AuthAutoLoginWrapper>
            <OpsDashboardPage fetchDashboard={errorFetch} />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/SERVICE_UNAVAILABLE/i);
    });
    expect(screen.queryByText(/Total Transaction Searches/i)).not.toBeInTheDocument();

    // Retry loads genuine empty state from backend.
    await user.click(screen.getByRole('button', { name: /Retry request/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/No simulated dispute activity persisted yet/i),
      ).toBeInTheDocument();
    });
    unmount();

    // Unauthorized error renders distinct re-auth alert cleanly when handled standalone.
    const unauthFetch = vi
      .fn()
      .mockRejectedValue(
        new OpsApiError(
          'unauthorized',
          401,
          'OPS_UNAUTHORIZED',
          'Operations authorization required.',
        ),
      );
    render(
      <OpsAuthProvider verifyCredential={async () => POPULATED_DASHBOARD}>
        <MemoryRouter>
          <AuthAutoLoginWrapper>
            <OpsDashboardPage fetchDashboard={unauthFetch} />
          </AuthAutoLoginWrapper>
        </MemoryRouter>
      </OpsAuthProvider>,
    );
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/OPS_UNAUTHORIZED/i);
    });
    expect(screen.getByRole('button', { name: /Sign in again/i })).toBeInTheDocument();
  });

  it('triggers manual header refresh and revokes in-memory auth when refresh returns 401 inside protected layout', async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn()
      // Login validation
      .mockResolvedValueOnce(
        new Response(JSON.stringify(POPULATED_DASHBOARD), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      // Overview initial mount
      .mockResolvedValueOnce(
        new Response(JSON.stringify(POPULATED_DASHBOARD), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      // Manual refresh succeeds with updated count
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ...POPULATED_DASHBOARD, total_conversations: 21 }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      // Second manual refresh returns 401 -> clears auth and returns to /ops/login
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'OPS_UNAUTHORIZED', message: 'Unauthorized.' },
          }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    globalThis.fetch = fetchMock;

    renderFullApp(['/ops/login']);
    const input = screen.getByLabelText(/Operations API Key/i);
    await user.type(input, 'ops_live_test_key_01{enter}');

    await waitFor(() => {
      expect(screen.getByText('14')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /Refresh metrics/i }));
    await waitFor(() => {
      expect(screen.getByText('21')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /Refresh metrics/i }));
    await waitFor(() => {
      expect(screen.getByLabelText(/Operations API Key/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/invalid or unauthorized/i);
  });
});

import { useEffect, type ReactNode } from 'react';
import { useOpsAuth } from '../auth/OpsAuthContext';

function AuthAutoLoginWrapper({ children }: { children: ReactNode }) {
  const { isAuthenticated, login } = useOpsAuth();

  useEffect(() => {
    if (!isAuthenticated) {
      void login('in_memory_test_key');
    }
  }, [isAuthenticated, login]);

  if (!isAuthenticated) {
    return null;
  }
  return <>{children}</>;
}
