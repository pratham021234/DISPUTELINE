import type { FormEvent, KeyboardEvent } from 'react';
import { Send } from 'lucide-react';

export interface CustomerMessageInputProps {
  value: string;
  onChange: (nextValue: string) => void;
  onSubmit: (trimmedContent: string) => void | boolean | Promise<void | boolean>;
  isProcessing?: boolean;
  isDisabled?: boolean;
  submitLabel?: string;
  helperText?: string;
}

export function CustomerMessageInput({
  value,
  onChange,
  onSubmit,
  isProcessing = false,
  isDisabled = false,
  submitLabel = 'Send',
  helperText = 'Enter sends your message · Shift+Enter adds a new line · Review voice transcripts before sending.',
}: CustomerMessageInputProps) {
  const trimmed = value.trim();
  const inputLocked = isProcessing || isDisabled;
  const canSubmit = !inputLocked && trimmed.length > 0;

  const trySubmit = () => {
    if (!canSubmit) {
      return;
    }
    void onSubmit(trimmed);
  };

  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    trySubmit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      trySubmit();
    }
  };

  return (
    <form
      onSubmit={handleFormSubmit}
      aria-label="Customer message form"
      className="rounded-lg border border-slate-200 bg-white p-3.5"
    >
      <label
        htmlFor="customer-dispute-input"
        className="block text-xs font-semibold text-slate-900"
      >
        Written Message (Always Available)
      </label>

      <div className="mt-1.5 flex flex-col gap-2 sm:flex-row sm:items-end">
        <textarea
          id="customer-dispute-input"
          rows={2}
          value={value}
          disabled={inputLocked}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            isDisabled
              ? 'Start or reopen a conversation to send messages...'
              : 'Describe what happened with a payment (e.g., merchant name, amount, and issue)...'
          }
          className="block w-full resize-y rounded-md border border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/15 disabled:cursor-not-allowed disabled:bg-slate-50"
        />

        <button
          type="submit"
          disabled={!canSubmit}
          aria-label="Send message"
          className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500 focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-1"
        >
          <Send className="h-3.5 w-3.5" aria-hidden="true" />
          {submitLabel}
        </button>
      </div>

      <p className="mt-1.5 text-[11px] text-slate-500">{helperText}</p>
    </form>
  );
}
