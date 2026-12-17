import { useCallback, useEffect, useRef, useState } from 'react';

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternativeLike | undefined;
}

interface SpeechRecognitionResultListLike {
  length: number;
  [index: number]: SpeechRecognitionResultLike | undefined;
}

export interface SpeechRecognitionResultEventLike {
  resultIndex: number;
  results: SpeechRecognitionResultListLike;
}

export interface SpeechRecognitionErrorEventLike {
  error: string;
  message?: string;
}

export interface SpeechRecognitionInstanceLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onstart: (() => void) | null;
  onresult: ((event: SpeechRecognitionResultEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

export type SpeechRecognitionConstructorLike = new () => SpeechRecognitionInstanceLike;

interface WindowWithSpeechRecognition {
  SpeechRecognition?: SpeechRecognitionConstructorLike;
  webkitSpeechRecognition?: SpeechRecognitionConstructorLike;
}

export function getSpeechRecognitionConstructor(): SpeechRecognitionConstructorLike | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const win = window as unknown as WindowWithSpeechRecognition;
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

function mapRecognitionErrorMessage(errorCode: string): string {
  switch (errorCode) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone permission was denied. Allow microphone access in your browser settings or type your message below.';
    case 'audio-capture':
      return 'No working microphone was detected. Connect a microphone or type your message below.';
    case 'no-speech':
      return 'No speech was captured before stopping. Try push-to-talk again or type your message below.';
    case 'network':
      return 'Browser speech recognition hit a network issue. Please use written text input or try again.';
    case 'aborted':
      return 'Voice recording stopped before completion. You can try again or type your message below.';
    default:
      return 'Voice recognition could not complete. Written text input remains available below.';
  }
}

export interface UseSpeechRecognitionOptions {
  onFinalTranscript: (transcript: string) => void;
  lang?: string;
}

export interface UseSpeechRecognitionResult {
  isSupported: boolean;
  isListening: boolean;
  interimTranscript: string;
  errorMessage: string | null;
  startListening: () => void;
  stopListening: () => void;
  clearError: () => void;
}

export function useSpeechRecognition({
  onFinalTranscript,
  lang = 'en-US',
}: UseSpeechRecognitionOptions): UseSpeechRecognitionResult {
  const [isListening, setIsListening] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionInstanceLike | null>(null);
  const onFinalRef = useRef(onFinalTranscript);
  const isMountedRef = useRef(true);

  useEffect(() => {
    onFinalRef.current = onFinalTranscript;
  }, [onFinalTranscript]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      const active = recognitionRef.current;
      if (active) {
        active.onstart = null;
        active.onresult = null;
        active.onerror = null;
        active.onend = null;
        try {
          active.abort();
        } catch {
          // Ignore teardown errors when browser recognition already ended.
        }
        recognitionRef.current = null;
      }
    };
  }, []);

  const isSupported = getSpeechRecognitionConstructor() !== null;

  const stopListening = useCallback(() => {
    const active = recognitionRef.current;
    if (!active) {
      setIsListening(false);
      setInterimTranscript('');
      return;
    }
    try {
      active.stop();
    } catch {
      recognitionRef.current = null;
      if (isMountedRef.current) {
        setIsListening(false);
        setInterimTranscript('');
      }
    }
  }, []);

  const startListening = useCallback(() => {
    if (recognitionRef.current !== null || isListening) {
      return;
    }

    const RecognitionCtor = getSpeechRecognitionConstructor();
    if (!RecognitionCtor) {
      setErrorMessage(
        'Push-to-talk speech recognition is not supported in this browser. Written text input remains available.',
      );
      return;
    }

    setErrorMessage(null);
    setInterimTranscript('');

    let instance: SpeechRecognitionInstanceLike;
    try {
      instance = new RecognitionCtor();
    } catch {
      setErrorMessage(
        'Unable to initialize browser voice recognition. Please type your message below.',
      );
      return;
    }

    instance.continuous = false;
    instance.interimResults = true;
    instance.lang = lang;

    instance.onstart = () => {
      if (!isMountedRef.current) {
        return;
      }
      setIsListening(true);
    };

    instance.onresult = (event: SpeechRecognitionResultEventLike) => {
      if (!isMountedRef.current) {
        return;
      }
      const finalChunks: string[] = [];
      const interimChunks: string[] = [];

      for (let idx = event.resultIndex; idx < event.results.length; idx += 1) {
        const result = event.results[idx];
        const alt = result?.[0];
        const text = alt?.transcript?.trim() ?? '';
        if (!result || !text) {
          continue;
        }
        if (result.isFinal) {
          finalChunks.push(text);
        } else {
          interimChunks.push(text);
        }
      }

      setInterimTranscript(interimChunks.join(' '));
      if (finalChunks.length > 0) {
        onFinalRef.current(finalChunks.join(' '));
      }
    };

    instance.onerror = (event: SpeechRecognitionErrorEventLike) => {
      recognitionRef.current = null;
      if (!isMountedRef.current) {
        return;
      }
      setIsListening(false);
      setInterimTranscript('');
      setErrorMessage(mapRecognitionErrorMessage(event.error));
    };

    instance.onend = () => {
      recognitionRef.current = null;
      if (!isMountedRef.current) {
        return;
      }
      setIsListening(false);
      setInterimTranscript('');
    };

    recognitionRef.current = instance;
    try {
      instance.start();
      if (isMountedRef.current) {
        setIsListening(true);
      }
    } catch {
      recognitionRef.current = null;
      if (isMountedRef.current) {
        setIsListening(false);
        setInterimTranscript('');
        setErrorMessage(
          'Unable to access the microphone. Check browser permissions or type your message below.',
        );
      }
    }
  }, [isListening, lang]);

  const clearError = useCallback(() => {
    setErrorMessage(null);
  }, []);

  return {
    isSupported,
    isListening,
    interimTranscript,
    errorMessage,
    startListening,
    stopListening,
    clearError,
  };
}
