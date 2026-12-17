import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import {
  ConversationWorkspaceShell,
  type WorkspaceMessageSlot,
} from '../components/customer/ConversationWorkspaceShell';
import { CustomerDisputeWorkspacePage } from './CustomerDisputeWorkspacePage';
import { OpsAuthProvider } from '../auth/OpsAuthContext';

type WinSpeechFields = {
  SpeechRecognition?: unknown;
  webkitSpeechRecognition?: unknown;
  speechSynthesis?: unknown;
  SpeechSynthesisUtterance?: unknown;
};

const winObj = window as unknown as WinSpeechFields;
const ORIGINAL_SPEECH_RECOGNITION = winObj.SpeechRecognition;
const ORIGINAL_WEBKIT_SPEECH = winObj.webkitSpeechRecognition;
const ORIGINAL_SPEECH_SYNTHESIS = winObj.speechSynthesis;
const ORIGINAL_UTTERANCE = winObj.SpeechSynthesisUtterance;

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  winObj.SpeechRecognition = ORIGINAL_SPEECH_RECOGNITION;
  winObj.webkitSpeechRecognition = ORIGINAL_WEBKIT_SPEECH;
  winObj.speechSynthesis = ORIGINAL_SPEECH_SYNTHESIS;
  winObj.SpeechSynthesisUtterance = ORIGINAL_UTTERANCE;
});

function installMockSpeechRecognition() {
  const instances: Array<{
    continuous: boolean;
    interimResults: boolean;
    lang: string;
    onstart: (() => void) | null;
    onresult: ((ev: unknown) => void) | null;
    onerror: ((ev: { error: string }) => void) | null;
    onend: (() => void) | null;
    start: ReturnType<typeof vi.fn>;
    stop: ReturnType<typeof vi.fn>;
    abort: ReturnType<typeof vi.fn>;
  }> = [];

  class MockSpeechRecognition {
    continuous = false;
    interimResults = false;
    lang = '';
    onstart: (() => void) | null = null;
    onresult: ((ev: unknown) => void) | null = null;
    onerror: ((ev: { error: string }) => void) | null = null;
    onend: (() => void) | null = null;
    start = vi.fn(() => {
      this.onstart?.();
    });
    stop = vi.fn(() => {
      this.onend?.();
    });
    abort = vi.fn();

    constructor() {
      instances.push(this);
    }
  }

  return { MockSpeechRecognition, instances };
}

function installMockSpeechSynthesis() {
  const utterances: Array<{
    text: string;
    lang: string;
    onend: (() => void) | null;
    onerror: (() => void) | null;
  }> = [];

  const speakMock = vi.fn((u: (typeof utterances)[number]) => {
    utterances.push(u);
  });
  const cancelMock = vi.fn();

  class MockUtterance {
    text: string;
    lang = '';
    onend: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(text: string) {
      this.text = text;
    }
  }

  winObj.speechSynthesis = {
    speak: speakMock,
    cancel: cancelMock,
  };
  winObj.SpeechSynthesisUtterance = MockUtterance;

  return { speakMock, cancelMock, utterances };
}

describe('Customer Text Interaction (Milestone 13.2)', () => {
  it('supports typing, blocks empty/whitespace submit, supports Enter vs Shift+Enter, prevents duplicates while processing, and stores zero browser secrets', async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const localSpy = vi.spyOn(Storage.prototype, 'setItem');
    const sessionSpy = vi.spyOn(window.sessionStorage, 'setItem');
    const consoleSpy = vi.spyOn(console, 'log');

    let nextMsgId = 1;
    const mockApi = {
      createConversation: vi.fn(),
      getConversation: vi.fn().mockResolvedValue({
        id: 1,
        session_reference: 'sess_local_voice_text',
        current_state: 'GREETING',
        status: 'ACTIVE',
        created_at: '2026-12-17T10:00:00Z',
        updated_at: '2026-12-17T10:00:00Z',
      }),
      listMessages: vi.fn().mockResolvedValue({
        session_reference: 'sess_local_voice_text',
        current_state: 'GREETING',
        status: 'ACTIVE',
        messages: [],
        total: 0,
        limit: 100,
        offset: 0,
        has_more: false,
      }),
      sendMessage: vi.fn().mockImplementation(async (_ref: string, content: string) => {
        const msgId = nextMsgId;
        nextMsgId += 1;
        return {
          id: msgId,
          role: 'customer',
          content,
          created_at: '2026-12-17T10:00:05Z',
        };
      }),
      processMessage: vi.fn().mockResolvedValue({
        session_reference: 'sess_local_voice_text',
        message_id: 1,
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
        <MemoryRouter>
          <CustomerDisputeWorkspacePage
            api={mockApi}
            initialSessionReference="sess_local_voice_text"
          />
        </MemoryRouter>
      </OpsAuthProvider>,
    );

    const textarea = screen.getByLabelText(/Written Message/i) as HTMLTextAreaElement;
    await vi.waitFor(() => {
      expect(textarea).toBeEnabled();
    });
    const sendBtn = screen.getByRole('button', { name: /Send message/i });

    // Empty / whitespace blocked
    expect(sendBtn).toBeDisabled();
    await user.type(textarea, '   ');
    expect(sendBtn).toBeDisabled();
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(
      screen.queryByRole('article', { name: 'Customer message' }),
    ).not.toBeInTheDocument();

    // Shift+Enter inserts newline without submitting
    await user.clear(textarea);
    await user.type(textarea, 'Line one');
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });
    fireEvent.change(textarea, { target: { value: 'Line one\nLine two' } });
    expect(
      screen.queryByRole('article', { name: 'Customer message' }),
    ).not.toBeInTheDocument();

    // Enter submits, clears input, adds only customer message
    fireEvent.keyDown(textarea, { key: 'Enter' });
    await vi.waitFor(() => {
      expect(
        screen.getAllByRole('article', { name: 'Customer message' }),
      ).toHaveLength(1);
    });
    expect(textarea.value).toBe('');
    const customerBubbles = screen.getAllByRole('article', {
      name: 'Customer message',
    });
    expect(customerBubbles[0]).toHaveTextContent(/Line one/i);
    expect(
      screen.queryByRole('article', { name: 'Assistant message' }),
    ).not.toBeInTheDocument();

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(localSpy).not.toHaveBeenCalled();
    expect(sessionSpy).not.toHaveBeenCalled();
    expect(consoleSpy).not.toHaveBeenCalled();

    // Duplicate submission prevented while isProcessing=true
    cleanup();
    const onSendMock = vi.fn();
    render(
      <ConversationWorkspaceShell isProcessing onSendMessage={onSendMock} />,
    );
    const processingInput = screen.getByLabelText(
      /Written Message/i,
    ) as HTMLTextAreaElement;
    expect(processingInput).toBeDisabled();
    const sendButton = screen.getByRole('button', { name: /Send message/i });
    expect(sendButton).toBeDisabled();
    fireEvent.keyDown(processingInput, { key: 'Enter' });
    fireEvent.submit(processingInput.closest('form')!);
    expect(onSendMock).not.toHaveBeenCalled();
  });
});

describe('Push-to-Talk Speech Recognition (Milestone 13.2)', () => {
  it('handles unsupported browsers gracefully without breaking text input', async () => {
    const user = userEvent.setup();
    winObj.SpeechRecognition = undefined;
    winObj.webkitSpeechRecognition = undefined;

    const onSendMock = vi.fn();
    render(<ConversationWorkspaceShell onSendMessage={onSendMock} />);

    const micBtn = screen.getByRole('button', {
      name: /Push-to-talk voice unsupported/i,
    });
    expect(micBtn).toBeDisabled();
    expect(
      screen.getByText(/speech recognition is unavailable in this browser/i),
    ).toBeInTheDocument();

    // Text input still submits cleanly
    const input = screen.getByLabelText(/Written Message/i);
    await user.type(input, 'Charged twice yesterday{enter}');
    expect(onSendMock).toHaveBeenCalledWith('Charged twice yesterday');
  });

  it('supports start, stop, interim and final transcripts placed into editable input without auto-submit, prevents duplicate sessions, and cleans up on unmount', async () => {
    const user = userEvent.setup();
    const { MockSpeechRecognition, instances } = installMockSpeechRecognition();
    winObj.SpeechRecognition = undefined;
    winObj.webkitSpeechRecognition = MockSpeechRecognition;

    const onSendMock = vi.fn();
    const view = render(<ConversationWorkspaceShell onSendMessage={onSendMock} />);

    const startBtn = screen.getByRole('button', {
      name: /Start push-to-talk voice recording/i,
    });
    expect(startBtn).toBeEnabled();

    // Start recognition
    await user.click(startBtn);
    expect(instances).toHaveLength(1);
    const rec = instances[0]!;
    expect(rec.continuous).toBe(false);
    expect(rec.interimResults).toBe(true);
    expect(rec.start).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Listening')).toBeInTheDocument();

    // Interim transcript updates live without auto-submitting or filling final input prematurely
    act(() => {
      rec.onresult?.({
        resultIndex: 0,
        results: {
          length: 1,
          0: { isFinal: false, length: 1, 0: { transcript: 'I paid' } },
        },
      });
    });
    expect(screen.getByText(/Hearing:/i)).toBeInTheDocument();
    expect(screen.getByText(/I paid/i)).toBeInTheDocument();
    expect(onSendMock).not.toHaveBeenCalled();

    // Final transcript placed into editable text box (still NOT auto-submitted)
    act(() => {
      rec.onresult?.({
        resultIndex: 0,
        results: {
          length: 1,
          0: {
            isFinal: true,
            length: 1,
            0: { transcript: 'I paid 640 at UrbanBite' },
          },
        },
      });
    });
    const textarea = screen.getByLabelText(/Written Message/i) as HTMLTextAreaElement;
    expect(textarea.value).toBe('I paid 640 at UrbanBite');
    expect(onSendMock).not.toHaveBeenCalled();

    // Customer can review/edit transcript and explicitly send
    await user.type(textarea, ' yesterday');
    expect(textarea.value).toBe('I paid 640 at UrbanBite yesterday');

    // Clicking Stop ends the session cleanly
    const stopBtn = screen.getByRole('button', {
      name: /Stop voice recording/i,
    });
    await user.click(stopBtn);
    expect(rec.stop).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Listening')).not.toBeInTheDocument();

    // Start a second session then unmount -> must abort active recognition cleanly
    await user.click(
      screen.getByRole('button', {
        name: /Start push-to-talk voice recording/i,
      }),
    );
    expect(instances).toHaveLength(2);
    view.unmount();
    expect(instances[1]!.abort).toHaveBeenCalledTimes(1);
  });

  it('handles permission denial and recognition errors gracefully while preserving text input', async () => {
    const user = userEvent.setup();
    const { MockSpeechRecognition, instances } = installMockSpeechRecognition();
    winObj.SpeechRecognition = MockSpeechRecognition;

    render(<ConversationWorkspaceShell />);

    await user.click(
      screen.getByRole('button', {
        name: /Start push-to-talk voice recording/i,
      }),
    );
    act(() => {
      instances[0]!.onerror?.({ error: 'not-allowed' });
    });
    expect(screen.getByRole('alert')).toHaveTextContent(
      /Microphone permission was denied/i,
    );
    expect(screen.queryByText('Listening')).not.toBeInTheDocument();

    // Dismiss alert and retry encountering audio-capture error
    await user.click(
      screen.getByRole('button', { name: /Dismiss voice notice/i }),
    );
    await user.click(
      screen.getByRole('button', {
        name: /Start push-to-talk voice recording/i,
      }),
    );
    act(() => {
      instances[1]!.onerror?.({ error: 'audio-capture' });
    });
    expect(screen.getByRole('alert')).toHaveTextContent(
      /No working microphone was detected/i,
    );
  });
});

describe('Browser Speech Synthesis (Milestone 13.2)', () => {
  const ASSISTANT_MESSAGES: WorkspaceMessageSlot[] = [
    {
      id: 10,
      role: 'assistant',
      content: 'Could you confirm the merchant name?',
      created_at: '2026-12-17T10:00:00Z',
    },
    {
      id: 11,
      role: 'assistant',
      content: 'Please also share the approximate transaction amount.',
      created_at: '2026-12-17T10:01:00Z',
    },
  ];

  it('handles missing SpeechSynthesis cleanly without breaking message rendering', () => {
    winObj.speechSynthesis = undefined;
    winObj.SpeechSynthesisUtterance = undefined;

    render(<ConversationWorkspaceShell messages={ASSISTANT_MESSAGES} />);

    expect(
      screen.getByText('Could you confirm the merchant name?'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Audio unavailable')).toHaveLength(2);
  });

  it('plays and stops assistant speech on explicit user click only, cancels prior speech when switching messages, and cancels on unmount', async () => {
    const user = userEvent.setup();
    const { speakMock, cancelMock, utterances } = installMockSpeechSynthesis();

    const view = render(
      <ConversationWorkspaceShell messages={ASSISTANT_MESSAGES} />,
    );

    // Must never auto-speak without explicit user action
    expect(speakMock).not.toHaveBeenCalled();

    const assistantArticles = screen.getAllByRole('article', {
      name: 'Assistant message',
    });

    // Click Listen on first assistant message
    await user.click(
      within(assistantArticles[0]!).getByRole('button', {
        name: /Play spoken response/i,
      }),
    );
    expect(cancelMock).toHaveBeenCalledTimes(1);
    expect(speakMock).toHaveBeenCalledTimes(1);
    expect(utterances[0]!.text).toBe('Could you confirm the merchant name?');
    expect(
      within(assistantArticles[0]!).getByRole('button', {
        name: /Stop spoken response/i,
      }),
    ).toHaveAttribute('aria-pressed', 'true');

    // Clicking Listen on second assistant message cancels previous playback first
    await user.click(
      within(assistantArticles[1]!).getByRole('button', {
        name: /Play spoken response/i,
      }),
    );
    expect(cancelMock).toHaveBeenCalledTimes(2);
    expect(speakMock).toHaveBeenCalledTimes(2);
    expect(utterances[1]!.text).toBe(
      'Please also share the approximate transaction amount.',
    );
    expect(
      within(assistantArticles[0]!).getByRole('button', {
        name: /Play spoken response/i,
      }),
    ).toBeInTheDocument();
    expect(
      within(assistantArticles[1]!).getByRole('button', {
        name: /Stop spoken response/i,
      }),
    ).toBeInTheDocument();

    // Clicking Stop stops active speech cleanly
    await user.click(
      within(assistantArticles[1]!).getByRole('button', {
        name: /Stop spoken response/i,
      }),
    );
    expect(cancelMock).toHaveBeenCalledTimes(3);
    expect(
      within(assistantArticles[1]!).getByRole('button', {
        name: /Play spoken response/i,
      }),
    ).toBeInTheDocument();

    // Start playback then unmount -> cancel() called on cleanup
    await user.click(
      within(assistantArticles[0]!).getByRole('button', {
        name: /Play spoken response/i,
      }),
    );
    const cancelsBeforeUnmount = cancelMock.mock.calls.length;
    view.unmount();
    expect(cancelMock.mock.calls.length).toBeGreaterThan(cancelsBeforeUnmount);
  });
});
