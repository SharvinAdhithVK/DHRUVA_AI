import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Keyboard,
  Loader2,
  Maximize2,
  Mic,
  Minimize2,
  RotateCcw,
  Shield,
  Sparkles,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import {
  clearSession,
  queryDiscovery,
  transcribeVoiceBlob,
  type DiscoveryMode,
  type DiscoveryResponse,
  type SupportedLanguage,
} from '../../api/dhruvaClient';
import {
  speechController,
  WELCOME_MESSAGES,
  type VoiceState,
} from '../../voice/speechController';
import ChatComposer from './ChatComposer';
import ChatMessage from './ChatMessage';
import LanguageSelector from './LanguageSelector';
import VoiceVisualizer from './VoiceVisualizer';

export interface ChatTurn {
  id: string;
  role: 'user' | 'assistant';
  text?: string;
  response?: DiscoveryResponse;
}

interface ChatAssistantPanelProps {
  variant?: 'overlay' | 'embedded';
  open?: boolean;
  initialQuery?: string | null;
  initialMode?: 'chat' | 'voice';
  language: SupportedLanguage;
  onLanguageChange: (lang: SupportedLanguage) => void;
  onClose?: () => void;
  onConsumedInitialQuery?: () => void;
}

export default function ChatAssistantPanel({
  variant = 'overlay',
  open = true,
  initialQuery = null,
  initialMode = 'chat',
  language,
  onLanguageChange,
  onClose,
  onConsumedInitialQuery,
}: ChatAssistantPanelProps) {
  const [mode, setMode] = useState<'chat' | 'search' | 'voice'>(initialMode);
  const [speechLanguage, setSpeechLanguage] = useState<SupportedLanguage>(language);
  const [voiceState, setVoiceState] = useState<VoiceState>('IDLE');
  const [minimized, setMinimized] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [muted, setMuted] = useState(false);
  const [volume, setVolume] = useState(1);
  const [autoSubmit, setAutoSubmit] = useState(true);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [input, setInput] = useState('');
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [loading, setLoading] = useState(false);
  const [progressLabel, setProgressLabel] = useState('Understanding your question');
  const [serviceOnline, setServiceOnline] = useState<boolean | null>(null);
  const [error, setError] = useState('');
  const [voiceNotice, setVoiceNotice] = useState('');
  const [stream, setStream] = useState<MediaStream | null>(null);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);
  const maxTimerRef = useRef<number | null>(null);
  const elapsedTimerRef = useRef<number | null>(null);
  const silenceRafRef = useRef<number | null>(null);
  const silenceCtxRef = useRef<AudioContext | null>(null);
  const hasPlayedWelcomeRef = useRef(false);
  const sessionEpochRef = useRef(0);
  const isSubmittingRef = useRef(false);

  const speakIfUnmuted = useCallback(
    (text: string, lang: SupportedLanguage) => {
      if (muted || !text) return;
      if (!speechController.isSupported()) {
        setVoiceNotice('Browser speech synthesis unavailable; text response displayed.');
        return;
      }
      speechController.speak(text, lang, {
        volume,
        onStart: () => setVoiceState('SPEAKING'),
        onEnd: () => setVoiceState((s) => (s === 'SPEAKING' ? 'IDLE' : s)),
        onError: () => setVoiceState((s) => (s === 'SPEAKING' ? 'IDLE' : s)),
      });
    },
    [muted, volume]
  );

  const isVisible = variant === 'embedded' || open;

  useEffect(() => {
    if (!isVisible) return;
    let cancelled = false;
    const base = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');
    fetch(`${base}/health/ready`)
      .then((r) => {
        if (!cancelled) setServiceOnline(r.ok);
      })
      .catch(() => {
        if (!cancelled) setServiceOnline(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isVisible]);

  // Spoken welcome once per conversation (never repeated on minimize/expand or close/reopen)
  useEffect(() => {
    if (!isVisible || hasPlayedWelcomeRef.current || turns.length > 0 || initialQuery) return;
    hasPlayedWelcomeRef.current = true;
    setVoiceState('WELCOME');
    if (!muted && speechController.isSupported()) {
      speechController.speak(WELCOME_MESSAGES[language], language, {
        volume,
        onStart: () => setVoiceState('SPEAKING'),
        onEnd: () => setVoiceState((s) => (s === 'SPEAKING' || s === 'WELCOME' ? 'IDLE' : s)),
        onError: () => setVoiceState('IDLE'),
      });
    }
  }, [initialQuery, isVisible, language, muted, turns.length, volume]);

  const sendQuery = useCallback(
    async (rawQuery: string) => {
      const q = rawQuery.trim();
      if (!q || isSubmittingRef.current) return;

      const epoch = sessionEpochRef.current;
      isSubmittingRef.current = true;
      const apiMode: DiscoveryMode = mode === 'search' ? 'search' : 'chat';
      if (mode === 'voice') setMode('chat');

      setError('');
      setVoiceNotice('');
      setInput('');
      setLoading(true);
      setProgressLabel('Understanding your question');
      setVoiceState('PROCESSING');
      setTurns((prev) => [...prev, { id: `u_${Date.now()}`, role: 'user', text: q }]);

      try {
        const res = await queryDiscovery(apiMode, q, language, {
          onProgress: (lbl) => setProgressLabel(lbl),
        });
        if (epoch !== sessionEpochRef.current) return;

        setTurns((prev) => [
          ...prev,
          { id: `a_${Date.now()}`, role: 'assistant', response: res },
        ]);

        if (res.status === 'unavailable') {
          setVoiceState('UNAVAILABLE');
        } else if (
          apiMode === 'chat' &&
          (res.status === 'verified' ||
            res.status === 'unable_to_verify' ||
            res.status === 'clarify' ||
            res.status === 'blocked' ||
            res.status === 'official_route')
        ) {
          speakIfUnmuted(res.answer, (res.language as SupportedLanguage) || language);
          if (muted || !speechController.isSupported()) setVoiceState('IDLE');
        } else {
          setVoiceState('IDLE');
        }
      } catch (err) {
        if (epoch !== sessionEpochRef.current) return;
        setError(err instanceof Error ? err.message : 'Unable to reach assistant.');
        setVoiceState('ERROR');
      } finally {
        isSubmittingRef.current = false;
        setLoading(false);
      }
    },
    [language, mode, muted, speakIfUnmuted]
  );

  useEffect(() => {
    if (initialQuery && initialQuery.trim()) {
      void sendQuery(initialQuery);
      onConsumedInitialQuery?.();
    }
  }, [initialQuery, onConsumedInitialQuery, sendQuery]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns, loading]);

  useEffect(() => {
    setSpeechLanguage(language);
  }, [language]);

  useEffect(() => {
    if (variant !== 'overlay' || !onClose) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        cancelledRef.current = true;
        clearRecTimers();
        if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
        speechController.stop();
        onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, variant]);

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      clearRecTimers();
      if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
    };
  }, []);

  const clearRecTimers = () => {
    if (maxTimerRef.current !== null) {
      window.clearTimeout(maxTimerRef.current);
      maxTimerRef.current = null;
    }
    if (elapsedTimerRef.current !== null) {
      window.clearInterval(elapsedTimerRef.current);
      elapsedTimerRef.current = null;
    }
    if (silenceRafRef.current !== null) {
      window.cancelAnimationFrame(silenceRafRef.current);
      silenceRafRef.current = null;
    }
    if (silenceCtxRef.current !== null) {
      void silenceCtxRef.current.close().catch(() => {});
      silenceCtxRef.current = null;
    }
  };

  const startRecording = useCallback(async () => {
    if (isSubmittingRef.current || voiceState === 'LISTENING' || voiceState === 'TRANSCRIBING') {
      return;
    }
    // Stop assistant speech before opening mic so its own voice is never transcribed
    speechController.stop();
    setError('');
    setVoiceNotice('');

    const epoch = sessionEpochRef.current;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setError('Microphone capture requires HTTPS or localhost in a supported browser.');
      setVoiceState('UNAVAILABLE');
      return;
    }

    try {
      const mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (epoch !== sessionEpochRef.current) {
        mediaStream.getTracks().forEach((t) => t.stop());
        return;
      }
      setStream(mediaStream);

      const mimeCandidates = [
        'audio/webm;codecs=opus',
        'audio/webm',
        'audio/ogg;codecs=opus',
        'audio/mp4',
        'audio/wav',
      ];
      const supportedMime =
        typeof MediaRecorder !== 'undefined' && typeof MediaRecorder.isTypeSupported === 'function'
          ? mimeCandidates.find((m) => MediaRecorder.isTypeSupported(m))
          : undefined;
      const recorder = supportedMime
        ? new MediaRecorder(mediaStream, { mimeType: supportedMime })
        : new MediaRecorder(mediaStream);
      const actualMime = recorder.mimeType || supportedMime || 'audio/webm';

      chunksRef.current = [];
      cancelledRef.current = false;
      setElapsedSec(0);

      recorder.ondataavailable = (ev: BlobEvent) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onerror = () => {
        clearRecTimers();
        mediaStream.getTracks().forEach((t) => t.stop());
        setStream(null);
        setError('Microphone recording encountered a browser audio error. Please try again.');
        setVoiceState('ERROR');
      };

      recorder.onstop = async () => {
        clearRecTimers();
        mediaStream.getTracks().forEach((t) => t.stop());
        setStream(null);

        if (cancelledRef.current || epoch !== sessionEpochRef.current) {
          setVoiceState('IDLE');
          return;
        }

        const blob = new Blob(chunksRef.current, { type: actualMime });
        if (blob.size === 0) {
          setError('No audio captured. Please speak clearly and try again.');
          setVoiceState('ERROR');
          return;
        }

        setLoading(true);
        setVoiceState('TRANSCRIBING');
        try {
          const asr = await transcribeVoiceBlob(blob, speechLanguage);
          if (epoch !== sessionEpochRef.current || cancelledRef.current) {
            setVoiceState('IDLE');
            return;
          }
          const transcript = (asr.transcript || '').trim();
          if (!transcript) {
            setError('Empty transcript received. Please try speaking again or type your question.');
            setVoiceState('ERROR');
            return;
          }

          if (autoSubmit) {
            setLoading(false);
            await sendQuery(transcript);
          } else {
            setInput(transcript);
            setVoiceNotice(asr.warning || 'Review transcript before sending.');
            setMode('chat');
            setVoiceState('IDLE');
            inputRef.current?.focus();
          }
        } catch (err) {
          if (epoch !== sessionEpochRef.current) return;
          setError(err instanceof Error ? err.message : 'Voice transcription failed.');
          setVoiceState('ERROR');
        } finally {
          setLoading(false);
        }
      };

      recorderRef.current = recorder;
      recorder.start(250);
      setVoiceState('LISTENING');

      elapsedTimerRef.current = window.setInterval(() => {
        setElapsedSec((prev) => prev + 1);
      }, 1000);
      maxTimerRef.current = window.setTimeout(() => {
        if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
      }, 25000);

      // Bounded silence detection (auto-stop ~3s after speech ends, or ~6s initial silence)
      try {
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        if (AudioCtx) {
          const ctx = new AudioCtx();
          silenceCtxRef.current = ctx;
          const src = ctx.createMediaStreamSource(mediaStream);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 512;
          src.connect(analyser);
          const buf = new Uint8Array(analyser.fftSize);
          let heardSpeech = false;
          let silentSince = performance.now();
          const checkSilence = () => {
            if (recorderRef.current?.state !== 'recording') return;
            analyser.getByteTimeDomainData(buf);
            let sum = 0;
            for (let i = 0; i < buf.length; i++) {
              const v = (buf[i] - 128) / 128;
              sum += v * v;
            }
            const rms = Math.sqrt(sum / buf.length);
            const now = performance.now();
            if (rms > 0.02) {
              heardSpeech = true;
              silentSince = now;
            } else if ((heardSpeech && now - silentSince > 3200) || (!heardSpeech && now - silentSince > 6500)) {
              if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
              return;
            }
            silenceRafRef.current = window.requestAnimationFrame(checkSilence);
          };
          silenceRafRef.current = window.requestAnimationFrame(checkSilence);
        }
      } catch {
        // Silence detection is optional; manual stop & 25s max timer remain active
      }
    } catch (err) {
      const errName = err instanceof Error ? err.name : '';
      if (errName === 'NotAllowedError' || errName === 'PermissionDeniedError') {
        setError('Microphone permission denied. Allow mic access in browser settings or type below.');
        setVoiceState('UNAVAILABLE');
      } else if (errName === 'NotFoundError' || errName === 'DevicesNotFoundError') {
        setError('No microphone hardware detected on this device. Please type your question below.');
        setVoiceState('UNAVAILABLE');
      } else if (errName === 'NotReadableError') {
        setError('Microphone is busy in another application. Close other mic apps and retry.');
        setVoiceState('ERROR');
      } else {
        setError('Microphone unavailable in this browser context. Please type your question below.');
        setVoiceState('UNAVAILABLE');
      }
    }
  }, [autoSubmit, sendQuery, speechLanguage, voiceState]);

  const stopRecording = useCallback(() => {
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
  }, []);

  const cancelRecording = useCallback(() => {
    cancelledRef.current = true;
    clearRecTimers();
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
    setVoiceState('IDLE');
  }, []);

  const handleToggleVoice = () => {
    if (voiceState === 'LISTENING') {
      stopRecording();
    } else {
      setMode('voice');
      void startRecording();
    }
  };

  const handleReset = async () => {
    sessionEpochRef.current += 1;
    cancelledRef.current = true;
    isSubmittingRef.current = false;
    clearRecTimers();
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
    speechController.stop();
    await clearSession();
    hasPlayedWelcomeRef.current = false;
    setTurns([]);
    setInput('');
    setError('');
    setVoiceNotice('');
    setLoading(false);
    setMode('chat');
    setVoiceState('WELCOME');
  };

  const handleMuteToggle = () => {
    setMuted((prev) => {
      const next = !prev;
      if (next) {
        speechController.stop();
        setVoiceState((s) => (s === 'SPEAKING' ? 'IDLE' : s));
      }
      return next;
    });
  };

  const handleVolumeChange = (val: number) => {
    setVolume(val);
    speechController.setVolume(val);
    if (val === 0 && !muted) setMuted(true);
    if (val > 0 && muted) setMuted(false);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    speechController.stop();
    void sendQuery(input);
  };

  const latestAssistantTurn = [...turns]
    .reverse()
    .find((t) => t.role === 'assistant' && t.response);

  const LOCALIZED_VOICE_STATUS: Record<SupportedLanguage, Record<VoiceState, string>> = {
    en: {
      IDLE: 'Tap the microphone and speak your banking question.',
      WELCOME: 'Tap the microphone and speak your banking question.',
      LISTENING: 'Listening… tap stop when finished speaking.',
      TRANSCRIBING: 'Transcribing your audio securely…',
      PROCESSING: `${progressLabel}…`,
      SPEAKING: 'Speaking verified response… tap microphone to interrupt and ask another question.',
      ERROR: error || 'Voice request could not be completed. Please try again or type below.',
      UNAVAILABLE: 'Voice or assistant service is temporarily unavailable. You can still type below.',
    },
    hi: {
      IDLE: 'माइक्रोफ़ोन दबाएँ और अपना बैंकिंग प्रश्न बोलें।',
      WELCOME: 'माइक्रोफ़ोन दबाएँ और अपना बैंकिंग प्रश्न बोलें।',
      LISTENING: 'सुन रहे हैं… बोलने के बाद स्टॉप दबाएँ।',
      TRANSCRIBING: 'आपकी आवाज़ सुरक्षित रूप से टेक्स्ट में बदली जा रही है…',
      PROCESSING: `${progressLabel}…`,
      SPEAKING: 'सत्यापित उत्तर बोला जा रहा है… नया प्रश्न पूछने के लिए माइक्रोफ़ोन दबाएँ।',
      ERROR: error || 'वॉइस अनुरोध पूरा नहीं हो सका। कृपया पुनः प्रयास करें या नीचे टाइप करें।',
      UNAVAILABLE: 'वॉइस सेवा अस्थायी रूप से उपलब्ध नहीं है। आप नीचे टाइप कर सकते हैं।',
    },
    hinglish: {
      IDLE: 'Microphone tap karein aur apna banking sawaal bolein.',
      WELCOME: 'Microphone tap karein aur apna banking sawaal bolein.',
      LISTENING: 'Sun rahe hain… bolne ke baad stop dabayein.',
      TRANSCRIBING: 'Aapki aawaaz securely transcribe ho rahi hai…',
      PROCESSING: `${progressLabel}…`,
      SPEAKING: 'Verified jawaab bola ja raha hai… naya sawaal poochne ke liye mic tap karein.',
      ERROR: error || 'Voice request complete nahi ho paayi. Dobara try karein ya neeche type karein.',
      UNAVAILABLE: 'Voice service abhi unavailable hai. Aap neeche type kar sakte hain.',
    },
  };
  const voiceStatusCopy = LOCALIZED_VOICE_STATUS[language] || LOCALIZED_VOICE_STATUS.en;

  const containerClass =
    variant === 'embedded'
      ? 'h-screen w-full bg-white text-[#1F122B] flex flex-col'
      : !open
      ? 'hidden'
      : maximized
      ? 'fixed inset-0 sm:inset-4 z-50 bg-white sm:rounded-[18px] border border-[#E2D9EC] shadow-2xl flex flex-col overflow-hidden transition-all duration-200 motion-reduce:transition-none'
      : minimized
      ? 'fixed right-4 bottom-[88px] sm:right-6 sm:bottom-[88px] z-50 w-[calc(100vw-2rem)] sm:w-[420px] bg-white border border-[#E2D9EC] rounded-[18px] shadow-[0_20px_50px_rgba(31,18,43,0.18)] flex flex-col overflow-hidden transition-all duration-200 motion-reduce:transition-none'
      : 'fixed inset-0 sm:inset-auto sm:right-6 sm:bottom-[88px] z-50 sm:w-[min(420px,calc(100vw-2rem))] sm:h-[min(650px,calc(100vh-112px))] bg-white sm:border sm:border-[#E2D9EC] sm:rounded-[18px] sm:shadow-[0_20px_50px_rgba(31,18,43,0.18)] flex flex-col overflow-hidden pb-[env(safe-area-inset-bottom)] sm:pb-0 transition-all duration-200 motion-reduce:transition-none';

  return (
    <div
      className={containerClass}
      role={variant === 'overlay' ? 'dialog' : 'region'}
      aria-modal={variant === 'overlay' && maximized ? 'true' : undefined}
      aria-hidden={variant === 'overlay' && !open ? 'true' : undefined}
      aria-label="DHRUVA AI Assistant"
    >
      {/* Header */}
      <header className="bg-[#42265E] text-white px-4 py-3 shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-8 h-8 rounded-full bg-[#EBE2F3] text-[#42265E] grid place-items-center shrink-0" aria-hidden="true">
              <Sparkles className="w-4 h-4" />
            </span>
            <div className="min-w-0">
              <strong className="block font-head font-semibold text-sm text-white truncate">
                DHRUVA AI
              </strong>
              <span className="flex items-center gap-1.5 text-[11px] text-[#EBE2F3] truncate">
                <span
                  className={`inline-block w-2 h-2 rounded-full ${
                    serviceOnline === false ? 'bg-[#f87171]' : 'bg-[#4ade80]'
                  }`}
                  aria-hidden="true"
                />
                <span>
                  {serviceOnline === false ? 'Service unavailable' : 'Online • Official banking sources'}
                </span>
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <LanguageSelector value={language} onChange={onLanguageChange} compact />

            {speechController.isSupported() && (
              <label className="hidden lg:inline-flex items-center gap-1 text-[11px] text-white bg-[#1F122B]/40 border border-white/20 rounded-full px-2 py-1">
                <span className="sr-only">Speech volume</span>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.1}
                  value={muted ? 0 : volume}
                  onChange={(e) => handleVolumeChange(parseFloat(e.target.value))}
                  aria-label="Speech volume"
                  className="w-12 accent-[#C84418]"
                />
              </label>
            )}

            <button
              type="button"
              onClick={handleMuteToggle}
              aria-label={muted ? 'Unmute voice responses' : 'Mute voice responses'}
              aria-pressed={muted}
              className={`w-7 h-7 rounded-full border border-white/25 grid place-items-center bg-[#1F122B]/40 hover:bg-[#1F122B] text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white ${
                muted ? 'opacity-60' : ''
              }`}
            >
              {muted ? <VolumeX className="w-3.5 h-3.5" /> : <Volume2 className="w-3.5 h-3.5" />}
            </button>

            <button
              type="button"
              onClick={() => void handleReset()}
              aria-label="New conversation"
              title="Start new conversation"
              className="w-7 h-7 rounded-full border border-white/25 grid place-items-center bg-[#1F122B]/40 hover:bg-[#1F122B] text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>

            {variant === 'overlay' && (
              <button
                type="button"
                onClick={() => {
                  setMinimized((m) => !m);
                  if (maximized) setMaximized(false);
                }}
                aria-label={minimized ? 'Expand assistant' : 'Minimize assistant'}
                title={minimized ? 'Restore assistant' : 'Minimize assistant'}
                className="hidden sm:grid w-7 h-7 rounded-full border border-white/25 place-items-center bg-[#1F122B]/40 hover:bg-[#1F122B] text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white"
              >
                <span className="text-sm font-bold leading-none">{minimized ? '+' : '−'}</span>
              </button>
            )}

            {variant === 'overlay' && (
              <button
                type="button"
                onClick={() => {
                  setMaximized((mx) => !mx);
                  if (minimized) setMinimized(false);
                }}
                aria-label={maximized ? 'Restore floating size' : 'Maximize assistant'}
                title={maximized ? 'Restore floating size' : 'Maximize assistant'}
                className="hidden sm:grid w-7 h-7 rounded-full border border-white/25 place-items-center bg-[#1F122B]/40 hover:bg-[#1F122B] text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white"
              >
                {maximized ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
              </button>
            )}

            {variant === 'overlay' && onClose && (
              <button
                type="button"
                onClick={() => {
                  cancelRecording();
                  speechController.stop();
                  onClose();
                }}
                aria-label="Close assistant"
                className="w-7 h-7 rounded-full border border-white/25 grid place-items-center bg-[#1F122B]/40 hover:bg-[#1F122B] text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>

        {/* Mode Switcher */}
        {!minimized && (
          <div
            role="tablist"
            aria-label="Assistant mode"
            className="flex gap-1 mt-2.5 pt-2 border-t border-white/15"
          >
            {(
              [
                ['chat', 'Chat'],
                ['search', 'Search'],
                ['voice', 'Voice'],
              ] as const
            ).map(([m, label]) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={mode === m}
                onClick={() => setMode(m)}
                className={`px-3 py-1 rounded-full text-xs font-medium tracking-[0.25px] transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-white ${
                  mode === m
                    ? 'bg-[#C84418] text-white'
                    : 'text-[#EBE2F3] hover:bg-[#1F122B]/50'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </header>

      {/* Body */}
      {!minimized && (
        <div className="flex-1 overflow-y-auto p-3 sm:p-4 bg-white">
          <div
            className="max-w-[976px] mx-auto flex flex-col gap-4 min-h-full"
            aria-live="polite"
          >
            {mode === 'voice' ? (
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2 px-1">
                  <span className="text-[11px] font-medium text-[#534A60]">Speech language:</span>
                  <LanguageSelector
                    value={speechLanguage}
                    onChange={setSpeechLanguage}
                    compact
                    label="Speech recognition language"
                  />
                </div>
                <VoiceVisualizer
                  voiceState={voiceState}
                  stream={stream}
                  elapsedSec={elapsedSec}
                  autoSubmit={autoSubmit}
                  onAutoSubmitChange={setAutoSubmit}
                  statusText={voiceStatusCopy[voiceState]}
                  onToggleMic={handleToggleVoice}
                  onCancel={cancelRecording}
                  onStopSpeech={() => {
                    speechController.stop();
                    setVoiceState('IDLE');
                  }}
                />
              </div>
            ) : (
              <>
                {turns.length === 0 && (
                  <div className="bg-[#EBE2F3]/60 border border-[#E2D9EC] rounded-2xl p-4">
                    <p className="text-[14px] leading-6 text-[#1F122B] mb-3 font-medium">
                      {WELCOME_MESSAGES[language]}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setMode('voice');
                          void startRecording();
                        }}
                        className="inline-flex items-center gap-2 bg-[#C84418] hover:bg-[#a63612] text-white rounded-full text-xs font-medium px-4 py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
                      >
                        <Mic className="w-4 h-4" aria-hidden="true" />
                        <span>Speak</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => inputRef.current?.focus()}
                        className="inline-flex items-center gap-2 bg-white hover:bg-[#EBE2F3] border border-[#E2D9EC] text-[#42265E] rounded-full text-xs font-medium px-4 py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
                      >
                        <Keyboard className="w-4 h-4 text-[#C84418]" aria-hidden="true" />
                        <span>Type</span>
                      </button>
                    </div>
                  </div>
                )}

                {mode === 'search' && latestAssistantTurn?.response ? (
                  <ChatMessage
                    role="assistant"
                    response={latestAssistantTurn.response}
                    muted={muted}
                    onFollowUp={(q) => void sendQuery(q)}
                    onSpeechStart={() => setVoiceState('SPEAKING')}
                    onSpeechEnd={() => setVoiceState('IDLE')}
                  />
                ) : (
                  <div className="flex flex-col gap-3">
                    {turns.map((t) => (
                      <ChatMessage
                        key={t.id}
                        role={t.role}
                        text={t.text}
                        response={t.response}
                        muted={muted}
                        onFollowUp={(q) => void sendQuery(q)}
                        onSpeechStart={() => setVoiceState('SPEAKING')}
                        onSpeechEnd={() => setVoiceState('IDLE')}
                      />
                    ))}
                  </div>
                )}

                {loading && (
                  <div className="self-start inline-flex items-center gap-2 bg-[#EBE2F3]/60 border border-[#E2D9EC] rounded-xl px-3.5 py-2 text-xs text-[#1F122B]">
                    <Loader2 className="w-4 h-4 animate-spin text-[#42265E]" aria-hidden="true" />
                    <span>
                      {voiceState === 'TRANSCRIBING'
                        ? 'Transcribing your voice securely…'
                        : `${progressLabel}…`}
                    </span>
                  </div>
                )}
              </>
            )}

            {voiceNotice && (
              <div className="text-xs bg-[#FBE3DA] text-[#1F122B] border border-[#C84418]/30 rounded-xl px-3.5 py-2">
                {voiceNotice}
              </div>
            )}

            {error && (
              <div
                role="alert"
                className="text-xs bg-[#fef2f2] text-[#991b1b] border border-[#fecaca] rounded-xl px-3.5 py-2"
              >
                {error}
              </div>
            )}

            <div className="mt-auto flex items-start gap-2 bg-[#F9F6FC] border border-[#E2D9EC] rounded-xl px-3 py-2 text-[11px] text-[#534A60]">
              <Shield className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#42265E]" aria-hidden="true" />
              <span>
                Information only • Never share account numbers, PINs, OTPs, or CVVs.
              </span>
            </div>
            <div ref={endRef} />
          </div>
        </div>
      )}

      {/* Composer */}
      {!minimized && (
        <ChatComposer
          value={input}
          onChange={setInput}
          onSubmit={handleSubmit}
          onToggleVoice={handleToggleVoice}
          isRecording={voiceState === 'LISTENING'}
          loading={loading}
          placeholder={mode === 'search' ? 'Search banking topics...' : 'Ask your question...'}
          inputRef={inputRef}
        />
      )}
    </div>
  );
}
