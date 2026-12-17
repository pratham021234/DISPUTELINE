import { useCallback, useState, type ReactNode } from 'react';
import {
  AlertCircle,
  Bot,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  User,
} from 'lucide-react';
import { useSpeechRecognition } from '../../hooks/useSpeechRecognition';
import { useSpeechSynthesis } from '../../hooks/useSpeechSynthesis';
import { formatTimestamp } from '../../utils/formatters';
import { CustomerMessageInput } from './CustomerMessageInput';
import { MessageSpeechControl } from './MessageSpeechControl';
import { VoiceInputControl } from './VoiceInputControl';

export interface WorkspaceMessageSlot {
  id: number;
  role: 'customer' | 'assistant' | string;
  content: string;
  created_at?: string;
}

export interface ConversationWorkspaceShellProps {
  sessionReference?: string | null;
  workflowStageLabel?: string;
  messages?: WorkspaceMessageSlot[];
  isLoading?: boolean;
  isSending?: boolean;
  isProcessing?: boolean;
  processingLabel?: string;
  inputDisabled?: boolean;
  errorMessage?: string | null;
  errorActions?: ReactNode;
  onRetry?: () => void;
  onRefreshSession?: () => void;
  onSendMessage?: (content: string) => void | boolean | Promise<void | boolean>;
  inputHelperText?: string;
}

const WORKFLOW_STAGES = [
  { id: 'issue', label: '1. Explain issue' },
  { id: 'transaction', label: '2. Match transaction' },
  { id: 'draft', label: '3. Review draft' },
  { id: 'confirm', label: '4. Explicit confirm' },
] as const;

export function ConversationWorkspaceShell({
  sessionReference = null,
  workflowStageLabel = 'Ready to begin',
  messages = [],
  isLoading = false,
  isSending = false,
  isProcessing = false,
  processingLabel = 'Organizing your details and preparing the assistant response...',
  inputDisabled = false,
  errorMessage = null,
  errorActions,
  onRetry,
  onRefreshSession,
  onSendMessage,
  inputHelperText,
}: ConversationWorkspaceShellProps) {
  const [draftInput, setDraftInput] = useState('');

  const handleFinalTranscript = useCallback((transcript: string) => {
    const cleaned = transcript.trim();
    if (!cleaned) {
      return;
    }
    setDraftInput((prev) => {
      if (!prev) {
        return cleaned;
      }
      return /\s$/.test(prev) ? `${prev}${cleaned}` : `${prev} ${cleaned}`;
    });
  }, []);

  const {
    isSupported: isRecognitionSupported,
    isListening,
    interimTranscript,
    errorMessage: recognitionError,
    startListening,
    stopListening,
    clearError: clearRecognitionError,
  } = useSpeechRecognition({
    onFinalTranscript: handleFinalTranscript,
  });

  const {
    isSupported: isSynthesisSupported,
    speakingMessageId,
    errorMessage: synthesisError,
    speakMessage,
    stopSpeaking,
  } = useSpeechSynthesis();

  const busySubmitting = isSending || isProcessing;

  const handleMessageSubmit = async (trimmedContent: string) => {
    if (busySubmitting || inputDisabled || !trimmedContent) {
      return;
    }
    if (isListening) {
      stopListening();
    }
    const accepted = await onSendMessage?.(trimmedContent);
    if (accepted !== false) {
      setDraftInput('');
    }
  };

  return (
    <section
      aria-label="Dispute conversation workspace"
      className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
    >
      {/* Conversation Header & Status Area */}
      <div className="border-b border-slate-200 bg-slate-50/70 px-5 py-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-semibold text-slate-900">
                Dispute Intake Conversation
              </h2>
              <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-[11px] font-medium text-sky-900">
                <ShieldCheck className="h-3 w-3 text-sky-700" aria-hidden="true" />
                {workflowStageLabel}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-600">
              {sessionReference ? (
                <span>
                  Session Reference:{' '}
                  <code className="rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[11px] text-slate-900">
                    {sessionReference}
                  </code>
                </span>
              ) : (
                <span>
                  Start a new conversation or reopen an existing session by reference.
                </span>
              )}
              {sessionReference && onRefreshSession ? (
                <button
                  type="button"
                  onClick={onRefreshSession}
                  disabled={isLoading || busySubmitting}
                  className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden="true" />
                  Refresh
                </button>
              ) : null}
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5" aria-label="Dispute intake stages">
            {WORKFLOW_STAGES.map((stage) => (
              <span
                key={stage.id}
                className="rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600"
              >
                {stage.label}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Error & Retry Presentation */}
      {errorMessage ? (
        <div
          role="alert"
          className="flex flex-col gap-3 border-b border-rose-200 bg-rose-50 px-5 py-3.5 text-xs text-rose-900 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2">
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0 text-rose-700"
              aria-hidden="true"
            />
            <span>{errorMessage}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {errorActions}
            {onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-800 hover:bg-rose-100 focus:outline-none focus:ring-2 focus:ring-rose-700"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Retry
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Message History Container */}
      <div
        role="log"
        aria-label="Conversation message history"
        aria-live="polite"
        className="min-h-[300px] space-y-4 bg-white px-5 py-6"
      >
        {isLoading ? (
          <div
            role="status"
            aria-busy="true"
            aria-label="Loading conversation workspace"
            className="space-y-3 py-4"
          >
            <span className="sr-only">Loading conversation workspace...</span>
            <div className="h-14 w-3/4 animate-pulse rounded-lg bg-slate-100" />
            <div className="ml-auto h-12 w-2/3 animate-pulse rounded-lg bg-slate-200/70" />
            <div className="h-16 w-4/5 animate-pulse rounded-lg bg-slate-100" />
          </div>
        ) : messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50/60 px-6 py-10 text-center">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-slate-100 text-slate-600">
              <MessageSquare className="h-5 w-5" aria-hidden="true" />
            </div>
            <h3 className="mt-3 text-sm font-semibold text-slate-900">
              Your dispute conversation will appear here
            </h3>
            <p className="mt-1.5 max-w-lg text-xs leading-relaxed text-slate-600">
              {sessionReference
                ? 'Your conversation session is ready. Describe the payment problem using push-to-talk voice or written text below.'
                : 'Start a conversation or reopen an existing session reference above, then describe your payment issue.'}
            </p>
            <div className="mt-4 flex flex-wrap justify-center gap-2 text-[11px] text-slate-600">
              <span className="rounded-full border border-slate-200 bg-white px-3 py-1">
                Failed debit
              </span>
              <span className="rounded-full border border-slate-200 bg-white px-3 py-1">
                Duplicate charge
              </span>
              <span className="rounded-full border border-slate-200 bg-white px-3 py-1">
                Refund not received
              </span>
              <span className="rounded-full border border-slate-200 bg-white px-3 py-1">
                Incorrect amount
              </span>
            </div>
          </div>
        ) : (
          <div className="space-y-3.5">
            {messages.map((msg) => {
              const isCustomer = msg.role.toLowerCase() === 'customer';
              const isSpeakingThis = speakingMessageId === msg.id;
              return (
                <div
                  key={msg.id}
                  className={`flex ${isCustomer ? 'justify-end' : 'justify-start'}`}
                >
                  <article
                    aria-label={isCustomer ? 'Customer message' : 'Assistant message'}
                    className={`max-w-[85%] rounded-lg border px-4 py-3 text-sm shadow-sm sm:max-w-[75%] ${
                      isCustomer
                        ? 'border-slate-800 bg-slate-900 text-white'
                        : 'border-slate-200 bg-slate-50 text-slate-900'
                    }`}
                  >
                    <div
                      className={`mb-1 flex flex-wrap items-center justify-between gap-3 text-[11px] ${
                        isCustomer ? 'text-slate-300' : 'text-slate-500'
                      }`}
                    >
                      <span className="inline-flex items-center gap-1 font-semibold">
                        {isCustomer ? (
                          <User className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Bot className="h-3 w-3" aria-hidden="true" />
                        )}
                        {isCustomer ? 'You' : 'DisputeLine Assistant'}
                      </span>
                      <div className="flex items-center gap-2">
                        {!isCustomer ? (
                          <MessageSpeechControl
                            isSupported={isSynthesisSupported}
                            isSpeaking={isSpeakingThis}
                            onPlay={() => speakMessage(msg.id, msg.content)}
                            onStop={stopSpeaking}
                          />
                        ) : null}
                        {msg.created_at ? (
                          <span className="font-mono">{formatTimestamp(msg.created_at)}</span>
                        ) : null}
                      </div>
                    </div>
                    <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                  </article>
                </div>
              );
            })}
          </div>
        )}

        {/* Loading / Processing Presentation */}
        {isSending ? (
          <div
            role="status"
            aria-live="polite"
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-medium text-slate-800"
          >
            <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-600" aria-hidden="true" />
            Sending your message to the conversation...
          </div>
        ) : null}

        {isProcessing ? (
          <div
            role="status"
            aria-live="polite"
            className="inline-flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3.5 py-2 text-xs font-medium text-sky-900"
          >
            <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-700" aria-hidden="true" />
            {processingLabel}
          </div>
        ) : null}

        {synthesisError ? (
          <p role="alert" className="text-xs font-medium text-amber-800">
            {synthesisError}
          </p>
        ) : null}
      </div>

      {/* Interactive Voice + Text Controls */}
      <div className="border-t border-slate-200 bg-slate-50 px-5 py-4">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <VoiceInputControl
              isSupported={isRecognitionSupported}
              isListening={isListening}
              interimTranscript={interimTranscript}
              errorMessage={recognitionError}
              disabled={busySubmitting || inputDisabled}
              onStart={startListening}
              onStop={stopListening}
              onClearError={clearRecognitionError}
            />
          </div>
          <div className="lg:col-span-7">
            <CustomerMessageInput
              value={draftInput}
              onChange={setDraftInput}
              onSubmit={handleMessageSubmit}
              isProcessing={busySubmitting}
              isDisabled={inputDisabled}
              submitLabel={isSending ? 'Sending...' : isProcessing ? 'Processing...' : 'Send'}
              helperText={inputHelperText}
            />
          </div>
        </div>
      </div>
    </section>
  );
}
