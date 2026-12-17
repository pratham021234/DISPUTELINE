import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AppRoutes } from '../App';
import { OpsAuthProvider } from '../auth/OpsAuthContext';
import { ConversationWorkspaceShell } from '../components/customer/ConversationWorkspaceShell';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderAt(route: string) {
  return render(
    <OpsAuthProvider>
      <MemoryRouter initialEntries={[route]}>
        <AppRoutes />
      </MemoryRouter>
    </OpsAuthProvider>,
  );
}

describe('Customer Portal Foundation (Milestone 13.1)', () => {
  it('renders customer welcome entry screen at /, explains process and safety boundaries, and navigates to /dispute', async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    renderAt('/');

    // Brand identity, simulation reassurance, and no real-bank affiliation
    expect(screen.getByText('DisputeLine')).toBeInTheDocument();
    expect(screen.getByText('Payment Dispute Intake')).toBeInTheDocument();
    expect(screen.getByText('Simulation Demo')).toBeInTheDocument();
    expect(screen.getByText(/No real bank connection/i)).toBeInTheDocument();

    // Welcome/entry content + Trust & Safety visibility
    expect(
      screen.getByRole('heading', {
        name: /Report and review a payment dispute clearly/i,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('note', { name: /Trust and safety information/i }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Never Share Sensitive Secrets/i)).toBeInTheDocument();
    expect(
      screen.getByText(/OTPs, UPI PINs, ATM PINs, CVVs, account passwords/i),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/synthetic/i).length).toBeGreaterThanOrEqual(2);

    // Secondary How It Works toggle collapses and expands cleanly
    const howToggle = screen.getByRole('button', { name: /Hide How It Works/i });
    expect(howToggle).toHaveAttribute('aria-expanded', 'true');
    expect(
      screen.getByRole('region', { name: /How DisputeLine works/i }),
    ).toBeInTheDocument();

    await user.click(howToggle);
    expect(howToggle).toHaveAttribute('aria-expanded', 'false');
    expect(
      screen.queryByRole('region', { name: /How DisputeLine works/i }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /See How It Works/i }));
    expect(
      screen.getByRole('region', { name: /How DisputeLine works/i }),
    ).toBeInTheDocument();

    // Primary CTA creates a backend conversation and navigates to /dispute workspace
    fetchSpy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      if (url.endsWith('/api/v1/conversations') && method === 'POST') {
        return new Response(
          JSON.stringify({
            id: 1,
            session_reference: 'sess_portal_test_01',
            current_state: 'GREETING',
            status: 'ACTIVE',
            created_at: '2026-12-17T10:00:00Z',
            updated_at: '2026-12-17T10:00:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/conversations/sess_portal_test_01/messages') && method === 'POST') {
        return new Response(
          JSON.stringify({
            id: 10,
            role: 'customer',
            content: 'Duplicate charge at UrbanBite',
            created_at: '2026-12-17T10:01:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/conversations/sess_portal_test_01/process')) {
        return new Response(
          JSON.stringify({
            session_reference: 'sess_portal_test_01',
            message_id: 10,
            current_state: 'ISSUE_COLLECTION',
            response_type: 'CLARIFICATION_REQUIRED',
            assistant_message: {
              id: 11,
              role: 'assistant',
              content: 'Could you share the transaction amount?',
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
      if (url.includes('/messages')) {
        return new Response(
          JSON.stringify({
            session_reference: 'sess_portal_test_01',
            current_state: 'ISSUE_COLLECTION',
            status: 'ACTIVE',
            messages: [
              {
                id: 10,
                role: 'customer',
                content: 'Duplicate charge at UrbanBite',
                created_at: '2026-12-17T10:01:00Z',
              },
              {
                id: 11,
                role: 'assistant',
                content: 'Could you share the transaction amount?',
                created_at: '2026-12-17T10:01:02Z',
              },
            ],
            total: 2,
            limit: 100,
            offset: 0,
            has_more: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          id: 1,
          session_reference: 'sess_portal_test_01',
          current_state: 'GREETING',
          status: 'ACTIVE',
          created_at: '2026-12-17T10:00:00Z',
          updated_at: '2026-12-17T10:00:00Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

    await user.click(
      screen.getByRole('button', { name: /Start Dispute Conversation/i }),
    );
    await screen.findByRole('heading', { name: /Dispute Intake Workspace/i });
    expect(screen.getByText('sess_portal_test_01')).toBeInTheDocument();

    const voiceBtn = screen.getByRole('button', {
      name: /voice/i,
    });
    expect(voiceBtn).toBeInTheDocument();
    const textInput = screen.getByLabelText(/Written Message/i);
    await vi.waitFor(() => {
      expect(textInput).toBeEnabled();
    });
    const sendBtn = screen.getByRole('button', { name: /Send message/i });
    expect(sendBtn).toBeDisabled();

    // Typing & sending submits to persisted backend endpoints and displays assistant reply
    await user.type(textInput, 'Duplicate charge at UrbanBite');
    expect(sendBtn).toBeEnabled();
    await user.click(sendBtn);
    await screen.findByText('Duplicate charge at UrbanBite');
    await screen.findByText('Could you share the transaction amount?');
    expect((textInput as HTMLTextAreaElement).value).toBe('');

    // Back to overview works cleanly
    await user.click(screen.getByRole('link', { name: /Back to Overview/i }));
    expect(
      screen.getByRole('heading', {
        name: /Report and review a payment dispute clearly/i,
      }),
    ).toBeInTheDocument();

    expect(localSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();
  });

  it('toggles accessible mobile navigation menu and preserves Ops Console separation', async () => {
    const user = userEvent.setup();
    renderAt('/dispute');

    const mobileToggle = screen.getByRole('button', {
      name: /Open navigation menu/i,
    });
    expect(mobileToggle).toHaveAttribute('aria-expanded', 'false');

    await user.click(mobileToggle);
    expect(mobileToggle).toHaveAttribute('aria-expanded', 'true');

    const mobileNav = screen.getByRole('navigation', {
      name: /Mobile customer navigation/i,
    });
    expect(
      within(mobileNav).getByRole('link', { name: 'Overview' }),
    ).toHaveAttribute('href', '/');
    expect(
      within(mobileNav).getByRole('link', { name: 'Dispute Workspace' }),
    ).toHaveAttribute('href', '/dispute');
    expect(
      within(mobileNav).getByRole('link', { name: 'Operations Console' }),
    ).toHaveAttribute('href', '/ops/login');

    // Selecting Overview closes mobile menu and navigates to /
    await user.click(within(mobileNav).getByRole('link', { name: 'Overview' }));
    expect(
      screen.queryByRole('navigation', { name: /Mobile customer navigation/i }),
    ).not.toBeInTheDocument();
  });

  it('renders ConversationWorkspaceShell structural loading, processing, message bubbles, and error/retry states safely', async () => {
    const user = userEvent.setup();
    const retryMock = vi.fn();

    // 1. Loading skeleton
    const view = render(
      <ConversationWorkspaceShell isLoading />,
    );
    expect(
      screen.getByRole('status', { name: /Loading conversation workspace/i }),
    ).toBeInTheDocument();

    // 2. Populated structural message slots + processing + error/retry + safe text rendering
    view.rerender(
      <ConversationWorkspaceShell
        sessionReference="sess_preview_only"
        workflowStageLabel="Previewing structure"
        messages={[
          {
            id: 1,
            role: 'customer',
            content: 'Duplicate debit\n<script>alert(1)</script>',
            created_at: '2026-12-17T10:00:00Z',
          },
          {
            id: 2,
            role: 'assistant',
            content: 'Thank you. Let us review the transaction details together.',
            created_at: '2026-12-17T10:00:05Z',
          },
        ]}
        isProcessing
        errorMessage="Temporary connection notice."
        onRetry={retryMock}
      />,
    );

    const logRegion = screen.getByRole('log', {
      name: /Conversation message history/i,
    });
    expect(
      within(logRegion).getByRole('article', { name: 'Customer message' }),
    ).toBeInTheDocument();
    expect(
      within(logRegion).getByRole('article', { name: 'Assistant message' }),
    ).toBeInTheDocument();
    expect(document.querySelector('script')).toBeNull();
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();

    expect(
      screen.getByText(/Organizing your details and preparing the next workflow step/i),
    ).toBeInTheDocument();

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Temporary connection notice.');
    await user.click(screen.getByRole('button', { name: /Retry/i }));
    expect(retryMock).toHaveBeenCalledTimes(1);
  });
});
