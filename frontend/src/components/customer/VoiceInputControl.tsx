import { AlertCircle, Mic, MicOff, Square, X } from 'lucide-react';

export interface VoiceInputControlProps {
  isSupported: boolean;
  isListening: boolean;
  interimTranscript: string;
  errorMessage: string | null;
  disabled?: boolean;
  onStart: () => void;
  onStop: () => void;
  onClearError: () => void;
}

export function VoiceInputControl({
  isSupported,
  isListening,
  interimTranscript,
  errorMessage,
  disabled = false,
  onStart,
  onStop,
  onClearError,
}: VoiceInputControlProps) {
  const handleToggle = () => {
    if (isListening) {
      onStop();
    } else {
      onStart();
    }
  };

  return (
    <div
      aria-label="Push-to-talk voice controls"
      className="flex flex-col justify-between gap-2.5 rounded-lg border border-slate-200 bg-white p-3.5"
    >
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={handleToggle}
          disabled={!isSupported || disabled}
          aria-pressed={isListening}
          aria-label={
            !isSupported
              ? 'Push-to-talk voice unsupported in this browser'
              : isListening
                ? 'Stop voice recording'
                : 'Start push-to-talk voice recording'
          }
          className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full border transition focus:outline-none focus:ring-2 focus:ring-slate-900 focus:ring-offset-2 ${
            !isSupported || disabled
              ? 'cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400'
              : isListening
                ? 'border-rose-600 bg-rose-600 text-white hover:bg-rose-700'
                : 'border-slate-900 bg-slate-900 text-white hover:bg-slate-800'
          }`}
        >
          {!isSupported ? (
            <MicOff className="h-4 w-4" aria-hidden="true" />
          ) : isListening ? (
            <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
          ) : (
            <Mic className="h-4 w-4" aria-hidden="true" />
          )}
        </button>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-900">
              Push-to-Talk Voice
            </span>
            {isListening ? (
              <span
                role="status"
                aria-live="polite"
                className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-800"
              >
                <span
                  className="h-1.5 w-1.5 rounded-full bg-rose-600"
                  aria-hidden="true"
                />
                Listening
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[11px] leading-snug text-slate-500">
            {!isSupported
              ? 'Push-to-talk speech recognition is unavailable in this browser. Use written text input.'
              : isListening
                ? 'Speak clearly, then press Stop to review text before sending.'
                : 'Optional browser speech input. Recognized words go to the text box first.'}
          </p>
        </div>
      </div>

      {interimTranscript ? (
        <p
          role="status"
          aria-live="polite"
          className="rounded border border-sky-200 bg-sky-50/70 px-2.5 py-1.5 text-[11px] text-sky-900"
        >
          <span className="font-semibold">Hearing:</span> {interimTranscript}
        </p>
      ) : null}

      {errorMessage ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-2 rounded border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-950"
        >
          <span className="inline-flex items-start gap-1.5">
            <AlertCircle
              className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700"
              aria-hidden="true"
            />
            <span>{errorMessage}</span>
          </span>
          <button
            type="button"
            onClick={onClearError}
            aria-label="Dismiss voice notice"
            className="rounded p-0.5 text-amber-800 hover:bg-amber-100"
          >
            <X className="h-3 w-3" aria-hidden="true" />
          </button>
        </div>
      ) : null}
    </div>
  );
}
