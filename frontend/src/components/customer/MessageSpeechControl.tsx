import { Square, Volume2, VolumeX } from 'lucide-react';

export interface MessageSpeechControlProps {
  isSupported: boolean;
  isSpeaking: boolean;
  onPlay: () => void;
  onStop: () => void;
}

export function MessageSpeechControl({
  isSupported,
  isSpeaking,
  onPlay,
  onStop,
}: MessageSpeechControlProps) {
  if (!isSupported) {
    return (
      <span
        className="inline-flex items-center gap-1 text-[11px] text-slate-400"
        title="Browser speech synthesis is unavailable"
      >
        <VolumeX className="h-3 w-3" aria-hidden="true" />
        Audio unavailable
      </span>
    );
  }

  return (
    <button
      type="button"
      onClick={isSpeaking ? onStop : onPlay}
      aria-pressed={isSpeaking}
      aria-label={isSpeaking ? 'Stop spoken response' : 'Play spoken response'}
      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-medium transition focus:outline-none focus:ring-2 focus:ring-slate-900/20 ${
        isSpeaking
          ? 'border-sky-300 bg-sky-50 text-sky-900 hover:bg-sky-100'
          : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
      }`}
    >
      {isSpeaking ? (
        <>
          <Square className="h-2.5 w-2.5 fill-current" aria-hidden="true" />
          Stop
        </>
      ) : (
        <>
          <Volume2 className="h-3 w-3" aria-hidden="true" />
          Listen
        </>
      )}
    </button>
  );
}
