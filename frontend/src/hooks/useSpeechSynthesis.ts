import { useCallback, useEffect, useRef, useState } from 'react';

interface SpeechSynthesisUtteranceLike {
  lang: string;
  onend: (() => void) | null;
  onerror: (() => void) | null;
}

interface SpeechSynthesisLike {
  speak: (utterance: SpeechSynthesisUtteranceLike) => void;
  cancel: () => void;
}

export function isSpeechSynthesisSupported(): boolean {
  if (typeof window === 'undefined') {
    return false;
  }
  return (
    'speechSynthesis' in window &&
    Boolean(window.speechSynthesis) &&
    typeof window.SpeechSynthesisUtterance === 'function'
  );
}

export interface UseSpeechSynthesisResult {
  isSupported: boolean;
  speakingMessageId: number | null;
  errorMessage: string | null;
  speakMessage: (messageId: number, text: string) => void;
  stopSpeaking: () => void;
}

export function useSpeechSynthesis(): UseSpeechSynthesisResult {
  const [speakingMessageId, setSpeakingMessageId] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const isMountedRef = useRef(true);
  const activePlaybackTokenRef = useRef(0);

  const isSupported = isSpeechSynthesisSupported();

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      activePlaybackTokenRef.current += 1;
      if (isSpeechSynthesisSupported()) {
        try {
          (window.speechSynthesis as unknown as SpeechSynthesisLike).cancel();
        } catch {
          // Ignore teardown cancellation error.
        }
      }
    };
  }, []);

  const stopSpeaking = useCallback(() => {
    activePlaybackTokenRef.current += 1;
    if (isSpeechSynthesisSupported()) {
      try {
        (window.speechSynthesis as unknown as SpeechSynthesisLike).cancel();
      } catch {
        // Ignore cancellation error cleanly.
      }
    }
    if (isMountedRef.current) {
      setSpeakingMessageId(null);
    }
  }, []);

  const speakMessage = useCallback(
    (messageId: number, text: string) => {
      const cleaned = text.trim();
      if (!cleaned) {
        return;
      }
      if (!isSpeechSynthesisSupported()) {
        setErrorMessage(
          'Spoken playback is not supported in this browser.',
        );
        return;
      }

      const synth = window.speechSynthesis as unknown as SpeechSynthesisLike;
      const playbackToken = activePlaybackTokenRef.current + 1;
      activePlaybackTokenRef.current = playbackToken;

      try {
        synth.cancel();
        const utterance = new window.SpeechSynthesisUtterance(
          cleaned,
        ) as unknown as SpeechSynthesisUtteranceLike;
        utterance.lang = 'en-US';
        utterance.onend = () => {
          if (
            isMountedRef.current &&
            activePlaybackTokenRef.current === playbackToken
          ) {
            setSpeakingMessageId(null);
          }
        };
        utterance.onerror = () => {
          if (
            isMountedRef.current &&
            activePlaybackTokenRef.current === playbackToken
          ) {
            setSpeakingMessageId(null);
            setErrorMessage('Unable to play spoken response in this browser.');
          }
        };

        setErrorMessage(null);
        setSpeakingMessageId(messageId);
        synth.speak(utterance);
      } catch {
        if (isMountedRef.current) {
          setSpeakingMessageId(null);
          setErrorMessage('Unable to play spoken response in this browser.');
        }
      }
    },
    [],
  );

  return {
    isSupported,
    speakingMessageId,
    errorMessage,
    speakMessage,
    stopSpeaking,
  };
}
