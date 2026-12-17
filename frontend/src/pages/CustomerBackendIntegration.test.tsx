import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { CustomerApiError } from '../api/customerClient';
import type {
  CustomerConversationResponse,
  CustomerMessageListResponse,
  CustomerMessageResponse,
  CustomerProcessMessageResponse,
} from '../api/customerTypes';
import { OpsAuthProvider } from '../auth/OpsAuthContext';
import {
  CustomerDisputeWorkspacePage,
  type CustomerApiAdapter,
} from './CustomerDisputeWorkspacePage';
import { CustomerPortalHomePage } from './CustomerPortalHomePage';

const winObj = window as unknown as {
  SpeechRecognition?: unknown;
  webkitSpeechRecognition?: unknown;
  speechSynthesis?: unknown;
  SpeechSynthesisUtterance?: unknown;
};
const ORIG_SR = winObj.SpeechRecognition;
const ORIG_WSR = winObj.webkitSpeechRecognition;
const ORIG_SS = winObj.speechSynthesis;
const ORIG_UTT = winObj.SpeechSynthesisUtterance;

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  winObj.SpeechRecognition = ORIG_SR;
  winObj.webkitSpeechRecognition = ORIG_WSR;
  winObj.speechSynthesis = ORIG_SS;
  winObj.SpeechSynthesisUtterance = ORIG_UTT;
});

function makeConversation(
  overrides: Partial<CustomerConversationResponse> = {},
): CustomerConversationResponse {
  return {
    id: 999,
    session_reference: 'sess_customer_alpha_001',
    current_state: 'GREETING',
    status: 'ACTIVE',
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
    ...overrides,
  };
}

function makeMessageList(
  messages: CustomerMessageResponse[],
  overrides: Partial<CustomerMessageListResponse> = {},
): CustomerMessageListResponse {
  return {
    session_reference: 'sess_customer_alpha_001',
    current_state: 'ISSUE_COLLECTION',
    status: 'ACTIVE',
    messages,
    total: messages.length,
    limit: 100,
    offset: 0,
    has_more: false,
    ...overrides,
  };
}

describe('Customer Backend Conversation Integration (Milestone 13.3)', () => {
  it('prevents duplicate conversation creation on /, handles creation failure cleanly, and navigates on success without exposing numeric conversation id', async () => {
    const user = userEvent.setup();
    let resolveCreate!: (val: CustomerConversationResponse) => void;
    const createMock = vi
      .fn()
      .mockRejectedValueOnce(
        new CustomerApiError(
          'unavailable',
          503,
          'DEMO_ACCOUNT_NOT_FOUND',
          'Synthetic demo account is unavailable.',
        ),
      )
      .mockImplementationOnce(
        () =>
          new Promise<CustomerConversationResponse>((resolve) => {
            resolveCreate = resolve;
          }),
      );

    const apiStub: CustomerApiAdapter = {
      createConversation: vi.fn(),
      getConversation: vi.fn().mockResolvedValue(makeConversation()),
      listMessages: vi
        .fn()
        .mockResolvedValue(makeMessageList([], { current_state: 'GREETING' })),
      sendMessage: vi.fn(),
      processMessage: vi.fn(),
    };

    render(
      <OpsAuthProvider>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route
              path="/"
              element={<CustomerPortalHomePage createConversation={createMock} />}
            />
            <Route
              path="/dispute"
              element={<CustomerDisputeWorkspacePage api={apiStub} />}
            />
          </Routes>
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    const startBtn = screen.getByRole('button', {
      name: /Start Dispute Conversation/i,
    });

    // 1. Backend creation failure stays on / and does not invent a session
    await user.click(startBtn);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Synthetic demo account is unavailable.',
      );
    });
    expect(
      screen.queryByRole('heading', { name: /Dispute Intake Workspace/i }),
    ).not.toBeInTheDocument();

    // 2. Rapid double-click while pending triggers createConversation only once
    await user.click(startBtn);
    await user.click(startBtn);
    expect(createMock).toHaveBeenCalledTimes(2);
    expect(
      screen.getByRole('button', { name: /Starting Conversation/i }),
    ).toBeDisabled();

    resolveCreate(makeConversation());

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: /Dispute Intake Workspace/i }),
      ).toBeInTheDocument();
    });
    expect(screen.getByText('sess_customer_alpha_001')).toBeInTheDocument();
    // Internal numeric conversation ID (999) is never surfaced to customer UI
    expect(document.body.textContent).not.toContain('999');
  });

  it('persists messages, shows processing state, displays backend assistant response, prevents empty/ambiguous duplicate sends, and safely retries failed /process', async () => {
    const user = userEvent.setup();
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');
    const sessionSpy = vi.spyOn(window.sessionStorage, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    let resolveProcess!: (val: CustomerProcessMessageResponse) => void;
    const customerMsg1: CustomerMessageResponse = {
      id: 101,
      role: 'customer',
      content: 'My UPI payment of 640 at UrbanBite failed.',
      created_at: '2026-12-17T10:01:00Z',
    };
    const assistantMsg1: CustomerMessageResponse = {
      id: 102,
      role: 'assistant',
      content: 'I found your UrbanBite charge. Did money leave your account?',
      created_at: '2026-12-17T10:01:03Z',
    };
    const customerMsg2: CustomerMessageResponse = {
      id: 103,
      role: 'customer',
      content: 'Yes it was debited.',
      created_at: '2026-12-17T10:02:00Z',
    };

    const apiStub: CustomerApiAdapter = {
      createConversation: vi.fn(),
      getConversation: vi.fn().mockResolvedValue(makeConversation()),
      listMessages: vi
        .fn()
        .mockResolvedValueOnce(makeMessageList([], { current_state: 'GREETING' }))
        .mockResolvedValueOnce(makeMessageList([customerMsg1, assistantMsg1]))
        .mockResolvedValueOnce(
          makeMessageList([customerMsg1, assistantMsg1]),
        )
        .mockResolvedValueOnce(
          makeMessageList([customerMsg1, assistantMsg1, customerMsg2]),
        ),
      sendMessage: vi
        .fn()
        .mockResolvedValueOnce(customerMsg1)
        .mockRejectedValueOnce(
          new CustomerApiError(
            'network',
            null,
            'NETWORK_ERROR',
            'Unable to reach backend.',
          ),
        )
        .mockResolvedValueOnce(customerMsg2),
      processMessage: vi
        .fn()
        .mockImplementationOnce(
          () =>
            new Promise<CustomerProcessMessageResponse>((resolve) => {
              resolveProcess = resolve;
            }),
        )
        .mockRejectedValueOnce(
          new CustomerApiError(
            'unavailable',
            503,
            'GEMINI_SERVICE_UNAVAILABLE',
            'Assistant model temporarily unavailable.',
          ),
        )
        .mockResolvedValueOnce({
          session_reference: 'sess_customer_alpha_001',
          message_id: 103,
          current_state: 'ISSUE_COLLECTION',
          response_type: 'CLARIFICATION_REQUIRED',
          assistant_message: {
            id: 104,
            role: 'assistant',
            content: 'Thank you, looking up matching transactions now.',
            created_at: '2026-12-17T10:02:10Z',
          },
          interpretation_summary: null,
          missing_fields: [],
          search_reference: null,
          transaction_candidates: [],
          dispute_draft: null,
          requires_customer_action: true,
        }),
    };

    render(
      <OpsAuthProvider>
        <MemoryRouter>
          <CustomerDisputeWorkspacePage
            api={apiStub}
            initialSessionReference="sess_customer_alpha_001"
          />
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    const textarea = screen.getByLabelText(/Written Message/i) as HTMLTextAreaElement;
    await waitFor(() => {
      expect(textarea).toBeEnabled();
    });

    // Empty message rejected cleanly
    await user.type(textarea, '   ');
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(apiStub.sendMessage).not.toHaveBeenCalled();

    // Send first customer message -> clears input, enters processing state
    await user.clear(textarea);
    await user.type(textarea, 'My UPI payment of 640 at UrbanBite failed.{enter}');
    await waitFor(() => {
      expect(apiStub.processMessage).toHaveBeenCalledWith(
        'sess_customer_alpha_001',
        101,
      );
    });
    expect(
      screen.getByText(/Organizing your details and preparing the assistant response/i),
    ).toBeInTheDocument();

    resolveProcess({
      session_reference: 'sess_customer_alpha_001',
      message_id: 101,
      current_state: 'ISSUE_COLLECTION',
      response_type: 'CLARIFICATION_REQUIRED',
      assistant_message: assistantMsg1,
      interpretation_summary: null,
      missing_fields: ['transaction_date'],
      search_reference: null,
      transaction_candidates: [],
      dispute_draft: null,
      requires_customer_action: true,
    });

    await waitFor(() => {
      expect(
        screen.getByText('I found your UrbanBite charge. Did money leave your account?'),
      ).toBeInTheDocument();
    });

    // Ambiguous network error on sendMessage #2 -> must NOT auto-resubmit sendMessage!
    await user.type(textarea, 'Yes it was debited.{enter}');
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        /Connection was interrupted while sending your message/i,
      );
    });
    expect(apiStub.sendMessage).toHaveBeenCalledTimes(2);
    // Input preserved on failed send so customer does not lose text
    expect(textarea.value).toBe('Yes it was debited.');

    // Customer checks history manually instead of duplicate send
    await user.click(
      screen.getByRole('button', { name: /Check Conversation History/i }),
    );
    await waitFor(() => {
      expect(apiStub.getConversation).toHaveBeenCalledTimes(2);
    });

    // Resend succeeds on sendMessage #3 -> /process fails 503 -> Retry Assistant Response calls ONLY processMessage(103)!
    await user.click(screen.getByRole('button', { name: /Send message/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Assistant model temporarily unavailable.',
      );
    });
    expect(apiStub.sendMessage).toHaveBeenCalledTimes(3);

    await user.click(
      screen.getByRole('button', { name: /Retry Assistant Response/i }),
    );
    await waitFor(() => {
      expect(
        screen.getByText('Thank you, looking up matching transactions now.'),
      ).toBeInTheDocument();
    });
    // Proof that retrying /process NEVER duplicated POST /messages
    expect(apiStub.sendMessage).toHaveBeenCalledTimes(3);
    expect(apiStub.processMessage).toHaveBeenCalledTimes(3);

    expect(localSpy).not.toHaveBeenCalled();
    expect(sessionSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();
  });

  it('reopens sessions safely, rejects invalid/unknown references cleanly, disables terminal sessions, and integrates voice staging + explicit playback', async () => {
    const user = userEvent.setup();

    // Mock speech recognition + speech synthesis cleanly
    let activeRec: {
      onstart: (() => void) | null;
      onresult: ((ev: unknown) => void) | null;
      onend: (() => void) | null;
    } | null = null;
    class MockSR {
      continuous = false;
      interimResults = false;
      lang = '';
      onstart: (() => void) | null = null;
      onresult: ((ev: unknown) => void) | null = null;
      onerror: ((ev: unknown) => void) | null = null;
      onend: (() => void) | null = null;
      start = vi.fn(() => {
        // eslint-disable-next-line @typescript-eslint/no-this-alias
        activeRec = this;
        this.onstart?.();
      });
      stop = vi.fn(() => this.onend?.());
      abort = vi.fn();
    }
    const speakMock = vi.fn();
    const cancelMock = vi.fn();
    class MockUtt {
      lang = '';
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
    }
    winObj.SpeechRecognition = MockSR;
    winObj.speechSynthesis = { speak: speakMock, cancel: cancelMock };
    winObj.SpeechSynthesisUtterance = MockUtt;

    const reopenedAssistant: CustomerMessageResponse = {
      id: 202,
      role: 'assistant',
      content: 'Reopened session: please review your last answer.',
      created_at: '2026-12-17T11:00:05Z',
    };

    const apiStub: CustomerApiAdapter = {
      createConversation: vi.fn(),
      getConversation: vi
        .fn()
        .mockRejectedValueOnce(
          new CustomerApiError(
            'not_found',
            404,
            'CONVERSATION_NOT_FOUND',
            'Session reference not found.',
          ),
        )
        .mockResolvedValueOnce(
          makeConversation({
            session_reference: 'sess_reopened_02',
            current_state: 'ISSUE_COLLECTION',
          }),
        )
        .mockResolvedValueOnce(
          makeConversation({
            session_reference: 'sess_closed_03',
            current_state: 'COMPLETED',
            status: 'CLOSED',
          }),
        ),
      listMessages: vi
        .fn()
        .mockRejectedValueOnce(
          new CustomerApiError(
            'not_found',
            404,
            'CONVERSATION_NOT_FOUND',
            'Session reference not found.',
          ),
        )
        .mockResolvedValueOnce(
          makeMessageList([reopenedAssistant], {
            session_reference: 'sess_reopened_02',
            current_state: 'ISSUE_COLLECTION',
          }),
        )
        .mockResolvedValueOnce(
          makeMessageList([reopenedAssistant], {
            session_reference: 'sess_closed_03',
            current_state: 'COMPLETED',
            status: 'CLOSED',
          }),
        )
        .mockResolvedValueOnce(
          makeMessageList([reopenedAssistant], {
            session_reference: 'sess_reopened_02',
            current_state: 'ISSUE_COLLECTION',
          }),
        ),
      sendMessage: vi.fn().mockResolvedValue({
        id: 203,
        role: 'customer',
        content: 'Voice staged message',
        created_at: '2026-12-17T11:01:00Z',
      }),
      processMessage: vi.fn().mockResolvedValue({
        session_reference: 'sess_reopened_02',
        message_id: 203,
        current_state: 'ISSUE_COLLECTION',
        response_type: 'CLARIFICATION_REQUIRED',
        assistant_message: null,
        interpretation_summary: null,
        missing_fields: [],
        search_reference: null,
        transaction_candidates: [],
        dispute_draft: null,
        requires_customer_action: true,
      }),
    };

    render(
      <OpsAuthProvider>
        <MemoryRouter initialEntries={['/dispute']}>
          <CustomerDisputeWorkspacePage api={apiStub} />
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    const reopenInput = screen.getByLabelText(/Reopen Existing Session by Reference/i);

    // 1. Invalid client-side format rejected before calling API
    await user.type(reopenInput, 'bad session with spaces');
    await user.click(screen.getByRole('button', { name: /Reopen Session/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      /Enter a valid conversation session reference without spaces/i,
    );
    expect(apiStub.getConversation).not.toHaveBeenCalled();

    // 2. Unknown 404 reference handled safely
    await user.clear(reopenInput);
    await user.type(reopenInput, 'sess_missing_404');
    await user.click(screen.getByRole('button', { name: /Reopen Session/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Session reference not found.',
      );
    });

    // 3. Valid reopen loads history + enables user-initiated SpeechSynthesis playback
    await user.type(reopenInput, 'sess_reopened_02');
    await user.click(screen.getByRole('button', { name: /Reopen Session/i }));
    await waitFor(() => {
      expect(
        screen.getByText('Reopened session: please review your last answer.'),
      ).toBeInTheDocument();
    });
    expect(speakMock).not.toHaveBeenCalled();

    const assistantMsg = screen.getByRole('article', { name: 'Assistant message' });
    await user.click(
      within(assistantMsg).getByRole('button', { name: /Play spoken response/i }),
    );
    expect(speakMock).toHaveBeenCalledTimes(1);

    // 4. Voice transcript stages in input without auto-submit, then explicit submit sends to backend
    await user.click(
      screen.getByRole('button', { name: /Start push-to-talk voice recording/i }),
    );
    act(() => {
      activeRec?.onresult?.({
        resultIndex: 0,
        results: {
          length: 1,
          0: { isFinal: true, length: 1, 0: { transcript: 'Voice staged message' } },
        },
      });
    });
    expect(apiStub.sendMessage).not.toHaveBeenCalled();
    expect(
      (screen.getByLabelText(/Written Message/i) as HTMLTextAreaElement).value,
    ).toBe('Voice staged message');

    await user.click(screen.getByRole('button', { name: /Send message/i }));
    await waitFor(() => {
      expect(apiStub.sendMessage).toHaveBeenCalledWith(
        'sess_reopened_02',
        'Voice staged message',
      );
    });

    // 5. Terminal session disables input cleanly
    await user.type(reopenInput, 'sess_closed_03');
    await user.click(screen.getByRole('button', { name: /Reopen Session/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/no longer accepts new messages/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByLabelText(/Written Message/i)).toBeDisabled();
  });
});
