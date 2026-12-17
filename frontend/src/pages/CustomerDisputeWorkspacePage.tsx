import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowLeft, Info, Loader2, MessageSquarePlus, RotateCcw } from 'lucide-react';
import { Link, useLocation, useParams } from 'react-router-dom';
import {
  CustomerApiError,
  customerApiClient,
  validateSessionReference,
} from '../api/customerClient';
import type {
  CustomerConversationResponse,
  CustomerMessageResponse,
} from '../api/customerTypes';
import {
  ConversationWorkspaceShell,
  type WorkspaceMessageSlot,
} from '../components/customer/ConversationWorkspaceShell';
import { CustomerPortalLayout } from '../components/customer/CustomerPortalLayout';
import { CustomerTrustSafetyBanner } from '../components/customer/CustomerTrustSafetyBanner';
import { formatEnumLabel } from '../utils/formatters';

const TERMINAL_STATES = new Set(['COMPLETED', 'CANCELLED']);

export interface CustomerApiAdapter {
  createConversation: typeof customerApiClient.createConversation;
  getConversation: typeof customerApiClient.getConversation;
  listMessages: typeof customerApiClient.listMessages;
  sendMessage: typeof customerApiClient.sendMessage;
  processMessage: typeof customerApiClient.processMessage;
}

export interface CustomerDisputeWorkspacePageProps {
  api?: CustomerApiAdapter;
  initialSessionReference?: string;
}

interface WorkspaceLocationState {
  sessionReference?: string;
  initialConversation?: CustomerConversationResponse;
}

function mergeMessagesChronologically(
  existing: WorkspaceMessageSlot[],
  incoming: CustomerMessageResponse[],
): WorkspaceMessageSlot[] {
  const byId = new Map<number, WorkspaceMessageSlot>();
  for (const item of existing) {
    byId.set(item.id, item);
  }
  for (const msg of incoming) {
    byId.set(msg.id, {
      id: msg.id,
      role: msg.role,
      content: msg.content,
      created_at: msg.created_at,
    });
  }
  return Array.from(byId.values()).sort((a, b) => a.id - b.id);
}

export function CustomerDisputeWorkspacePage({
  api = customerApiClient,
  initialSessionReference,
}: CustomerDisputeWorkspacePageProps) {
  const { sessionReference: routeSessionParam } = useParams<{
    sessionReference?: string;
  }>();
  const location = useLocation();
  const locationState = (location.state as WorkspaceLocationState | null) ?? null;

  const [conversation, setConversation] =
    useState<CustomerConversationResponse | null>(
      () => locationState?.initialConversation ?? null,
    );
  const [messages, setMessages] = useState<WorkspaceMessageSlot[]>([]);

  const [isStarting, setIsStarting] = useState(false);
  const [isLoadingSession, setIsLoadingSession] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);

  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  const [ambiguousSend, setAmbiguousSend] = useState(false);
  const [pendingRetryProcessId, setPendingRetryProcessId] = useState<
    number | null
  >(null);

  const [reopenInput, setReopenInput] = useState('');
  const [reopenValidationError, setReopenValidationError] = useState<
    string | null
  >(null);

  const activeSessionRef = conversation?.session_reference ?? null;
  const sessionLoadEpochRef = useRef(0);

  const loadExistingSession = useCallback(
    async (rawSessionRef: string, signal?: AbortSignal) => {
      let validRef: string;
      try {
        validRef = validateSessionReference(rawSessionRef);
      } catch (err) {
        setConversation(null);
        setMessages([]);
        setWorkspaceError(
          err instanceof CustomerApiError
            ? err.message
            : 'Invalid session reference.',
        );
        return;
      }

      const loadEpoch = sessionLoadEpochRef.current + 1;
      sessionLoadEpochRef.current = loadEpoch;

      setIsLoadingSession(true);
      setWorkspaceError(null);
      setAmbiguousSend(false);
      setPendingRetryProcessId(null);

      try {
        const [convRes, msgListRes] = await Promise.all([
          api.getConversation(validRef, { signal }),
          api.listMessages(validRef, { limit: 100, offset: 0 }, { signal }),
        ]);
        if (signal?.aborted || sessionLoadEpochRef.current !== loadEpoch) {
          return;
        }
        setConversation(convRes);
        setMessages(mergeMessagesChronologically([], msgListRes.messages));
      } catch (err) {
        if (signal?.aborted || sessionLoadEpochRef.current !== loadEpoch) {
          return;
        }
        if (
          (err instanceof DOMException && err.name === 'AbortError') ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        setConversation(null);
        setMessages([]);
        setWorkspaceError(
          err instanceof CustomerApiError
            ? err.message
            : 'Unable to load the requested conversation session.',
        );
      } finally {
        if (!signal?.aborted && sessionLoadEpochRef.current === loadEpoch) {
          setIsLoadingSession(false);
        }
      }
    },
    [api],
  );

  // Hydrate initial session when navigated from Start Conversation or opened via session route/prop.
  const initialTargetRef =
    locationState?.initialConversation?.session_reference ??
    locationState?.sessionReference ??
    routeSessionParam ??
    initialSessionReference ??
    null;

  useEffect(() => {
    if (!initialTargetRef) {
      return;
    }
    const controller = new AbortController();
    void loadExistingSession(initialTargetRef, controller.signal);
    return () => controller.abort();
  }, [initialTargetRef, loadExistingSession]);

  const handleStartNewConversation = async () => {
    if (isStarting || isLoadingSession || isSending || isProcessing) {
      return;
    }
    const epoch = sessionLoadEpochRef.current + 1;
    sessionLoadEpochRef.current = epoch;

    setIsStarting(true);
    setWorkspaceError(null);
    setAmbiguousSend(false);
    setPendingRetryProcessId(null);

    try {
      const created = await api.createConversation();
      if (sessionLoadEpochRef.current !== epoch) {
        return;
      }
      setConversation(created);
      const history = await api.listMessages(created.session_reference, {
        limit: 100,
        offset: 0,
      });
      if (sessionLoadEpochRef.current !== epoch) {
        return;
      }
      setMessages(mergeMessagesChronologically([], history.messages));
    } catch (err) {
      if (sessionLoadEpochRef.current !== epoch) {
        return;
      }
      setWorkspaceError(
        err instanceof CustomerApiError
          ? err.message
          : 'Unable to start a new dispute conversation right now.',
      );
    } finally {
      if (sessionLoadEpochRef.current === epoch) {
        setIsStarting(false);
      }
    }
  };

  const handleReopenSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isLoadingSession || isStarting || isSending || isProcessing) {
      return;
    }
    try {
      const validRef = validateSessionReference(reopenInput);
      setReopenValidationError(null);
      setReopenInput('');
      void loadExistingSession(validRef);
    } catch (err) {
      setReopenValidationError(
        err instanceof CustomerApiError
          ? err.message
          : 'Enter a valid conversation session reference.',
      );
    }
  };

  const reconcileSessionHistory = async (sessionRef: string) => {
    setIsLoadingSession(true);
    setWorkspaceError(null);
    try {
      const [convRes, msgListRes] = await Promise.all([
        api.getConversation(sessionRef),
        api.listMessages(sessionRef, { limit: 100, offset: 0 }),
      ]);
      setConversation(convRes);
      setMessages(mergeMessagesChronologically([], msgListRes.messages));
      setAmbiguousSend(false);
    } catch (err) {
      setWorkspaceError(
        err instanceof CustomerApiError
          ? err.message
          : 'Unable to refresh conversation history.',
      );
    } finally {
      setIsLoadingSession(false);
    }
  };

  const runProcessForMessage = async (
    sessionRef: string,
    messageId: number,
  ): Promise<void> => {
    setIsProcessing(true);
    setWorkspaceError(null);
    setPendingRetryProcessId(null);

    try {
      const procResult = await api.processMessage(sessionRef, messageId);
      setConversation((prev) =>
        prev
          ? { ...prev, current_state: procResult.current_state }
          : prev,
      );

      if (procResult.assistant_message) {
        setMessages((prev) =>
          mergeMessagesChronologically(prev, [procResult.assistant_message!]),
        );
      }

      // Sync persisted history from backend after processing completes.
      try {
        const refreshed = await api.listMessages(sessionRef, {
          limit: 100,
          offset: 0,
        });
        setConversation((prev) =>
          prev
            ? {
                ...prev,
                current_state: refreshed.current_state,
                status: refreshed.status,
              }
            : prev,
        );
        setMessages(mergeMessagesChronologically([], refreshed.messages));
      } catch {
        // Keep the already-received assistant message visible if history refresh fails transiently.
      }
    } catch (err) {
      const apiErr = err instanceof CustomerApiError ? err : null;
      setPendingRetryProcessId(messageId);
      setWorkspaceError(
        apiErr
          ? apiErr.message
          : 'Your message was saved, but the assistant could not process it yet. Retry processing without re-sending your message.',
      );
    } finally {
      setIsProcessing(false);
    }
  };

  const handleSendMessage = async (trimmedContent: string): Promise<boolean> => {
    if (!activeSessionRef || isSending || isProcessing || isLoadingSession) {
      return false;
    }

    setIsSending(true);
    setWorkspaceError(null);
    setAmbiguousSend(false);
    setPendingRetryProcessId(null);

    let persistedMsg: CustomerMessageResponse;
    try {
      persistedMsg = await api.sendMessage(activeSessionRef, trimmedContent);
      setMessages((prev) => mergeMessagesChronologically(prev, [persistedMsg]));
    } catch (err) {
      const apiErr = err instanceof CustomerApiError ? err : null;
      if (apiErr && (apiErr.kind === 'network' || apiErr.kind === 'timeout')) {
        // Do NOT auto-resubmit on ambiguous send failure; let customer check history first.
        setAmbiguousSend(true);
        setWorkspaceError(
          'Connection was interrupted while sending your message. Check conversation history before sending again so you do not create duplicate entries.',
        );
      } else {
        setWorkspaceError(
          apiErr
            ? apiErr.message
            : 'Unable to send your message. Please review and try again.',
        );
      }
      setIsSending(false);
      return false;
    }

    setIsSending(false);
    await runProcessForMessage(activeSessionRef, persistedMsg.id);
    return true;
  };

  const isTerminal = Boolean(
    conversation && TERMINAL_STATES.has(conversation.current_state),
  );

  const stageLabel = isStarting
    ? 'Starting conversation...'
    : isLoadingSession
      ? 'Loading session...'
      : conversation
        ? `${formatEnumLabel(conversation.current_state)}${isTerminal ? ' (Closed)' : ''}`
        : 'No active session';

  const errorActionButtons = (
    <>
      {ambiguousSend && activeSessionRef ? (
        <button
          type="button"
          onClick={() => void reconcileSessionHistory(activeSessionRef)}
          className="inline-flex items-center gap-1.5 rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 hover:bg-rose-100"
        >
          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
          Check Conversation History
        </button>
      ) : null}
      {pendingRetryProcessId !== null && activeSessionRef ? (
        <button
          type="button"
          disabled={isProcessing}
          onClick={() =>
            void runProcessForMessage(activeSessionRef, pendingRetryProcessId)
          }
          className="inline-flex items-center gap-1.5 rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 hover:bg-rose-100 disabled:opacity-50"
        >
          <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
          Retry Assistant Response
        </button>
      ) : null}
    </>
  );

  return (
    <CustomerPortalLayout>
      <div className="space-y-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <Link
              to="/"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Back to Overview
            </Link>
            <h1 className="mt-2 text-xl font-semibold tracking-tight text-slate-900">
              Dispute Intake Workspace
            </h1>
            <p className="mt-1 text-xs text-slate-600">
              Persisted backend conversation with push-to-talk speech and written text input.
            </p>
          </div>

          <button
            type="button"
            disabled={isStarting || isLoadingSession || isSending || isProcessing}
            onClick={() => void handleStartNewConversation()}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white shadow-sm hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
          >
            {isStarting ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                Starting...
              </>
            ) : (
              <>
                <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
                Start New Conversation
              </>
            )}
          </button>
        </div>

        <CustomerTrustSafetyBanner compact />

        {/* Reopen Session By Opaque Reference (Volatile memory — zero browser storage) */}
        <section
          aria-label="Reopen existing session"
          className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
        >
          <form
            onSubmit={handleReopenSubmit}
            className="flex flex-col gap-2.5 sm:flex-row sm:items-end"
            noValidate
          >
            <div className="min-w-0 flex-1">
              <label
                htmlFor="reopen-session-reference"
                className="block text-xs font-semibold text-slate-800"
              >
                Reopen Existing Session by Reference
              </label>
              <input
                id="reopen-session-reference"
                type="text"
                value={reopenInput}
                onChange={(e) => {
                  setReopenInput(e.target.value);
                  if (reopenValidationError) {
                    setReopenValidationError(null);
                  }
                }}
                placeholder="Paste your session reference (e.g. sess_...)"
                aria-invalid={reopenValidationError ? 'true' : 'false'}
                className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:font-sans placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
              />
            </div>
            <button
              type="submit"
              disabled={isLoadingSession || isStarting || isSending || isProcessing}
              className="shrink-0 rounded-md border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-slate-900/20"
            >
              Reopen Session
            </button>
          </form>
          {reopenValidationError ? (
            <p role="alert" className="mt-1.5 text-[11px] font-medium text-rose-700">
              {reopenValidationError}
            </p>
          ) : (
            <p className="mt-1.5 text-[11px] text-slate-500">
              Session references stay in volatile memory only and are never saved to browser
              storage.
            </p>
          )}
        </section>

        {isTerminal ? (
          <div
            role="note"
            className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-100 px-4 py-3 text-xs text-slate-800"
          >
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-600" aria-hidden="true" />
            <p className="leading-relaxed">
              This conversation is in state{' '}
              <strong>{formatEnumLabel(conversation?.current_state)}</strong> and no longer
              accepts new messages. Start a new conversation above if you need to report
              another issue.
            </p>
          </div>
        ) : null}

        <ConversationWorkspaceShell
          sessionReference={activeSessionRef}
          workflowStageLabel={stageLabel}
          messages={messages}
          isLoading={isLoadingSession || isStarting}
          isSending={isSending}
          isProcessing={isProcessing}
          inputDisabled={!activeSessionRef || isTerminal || isLoadingSession || isStarting}
          errorMessage={workspaceError}
          errorActions={errorActionButtons}
          onRefreshSession={
            activeSessionRef
              ? () => void reconcileSessionHistory(activeSessionRef)
              : undefined
          }
          onSendMessage={handleSendMessage}
          inputHelperText={
            isTerminal
              ? 'This conversation is closed and read-only.'
              : !activeSessionRef
                ? 'Start a new conversation or reopen an existing session reference above to enable messaging.'
                : undefined
          }
        />
      </div>
    </CustomerPortalLayout>
  );
}
