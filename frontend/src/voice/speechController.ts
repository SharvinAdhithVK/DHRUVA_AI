import type { SupportedLanguage } from '../api/dhruvaClient';

export type VoiceState =
  | 'IDLE'
  | 'WELCOME'
  | 'LISTENING'
  | 'TRANSCRIBING'
  | 'PROCESSING'
  | 'SPEAKING'
  | 'ERROR'
  | 'UNAVAILABLE';

export const WELCOME_MESSAGES: Record<SupportedLanguage, string> = {
  en: "Hello! I'm DHRUVA AI, your intelligent banking information assistant. How can I help you today?",
  hi: 'नमस्ते! मैं ध्रुवा एआई हूँ, आपका बैंकिंग जानकारी सहायक। आज मैं आपकी कैसे सहायता कर सकता हूँ?',
  hinglish:
    'Hello! Main DHRUVA AI hoon, aapka banking information assistant. Aaj main aapki kaise help kar sakta hoon?',
};

/**
 * Strip internal IDs, raw URLs, debug markers, and long digit sequences
 * so TTS never speaks technical metadata or sensitive numbers.
 */
export function sanitizeForSpeech(raw: string): string {
  if (!raw) return '';
  return raw
    .replace(/\[(?:ev|chk|rel)_[A-Za-z0-9_,\s-]+\]/g, '')
    .replace(/https?:\/\/\S+/gi, '')
    .replace(/\b\d{9,18}\b/g, '')
    .replace(/\{[\s\S]*?\}/g, '')
    .replace(/\s+\./g, '.')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

export interface SpeakOptions {
  volume?: number;
  onStart?: () => void;
  onEnd?: () => void;
  onError?: () => void;
}

class BrowserSpeechController {
  private volume = 1.0;
  private speakEpoch = 0;

  isSupported(): boolean {
    return typeof window !== 'undefined' && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  }

  setVolume(vol: number): void {
    this.volume = Math.max(0, Math.min(1, vol));
  }

  getVolume(): number {
    return this.volume;
  }

  private pickVoice(language: SupportedLanguage): SpeechSynthesisVoice | null {
    if (!this.isSupported()) return null;
    const voices = window.speechSynthesis.getVoices();
    if (!voices || voices.length === 0) return null;

    const preferredPrefixes =
      language === 'hi' ? ['hi-IN', 'hi'] : ['en-IN', 'en-GB', 'en-US', 'en'];

    // Prefer confirmed local voices first
    for (const pref of preferredPrefixes) {
      const localMatch = voices.find(
        (v) => v.localService && v.lang.toLowerCase().startsWith(pref.toLowerCase())
      );
      if (localMatch) return localMatch;
    }
    for (const pref of preferredPrefixes) {
      const anyMatch = voices.find((v) =>
        v.lang.toLowerCase().startsWith(pref.toLowerCase())
      );
      if (anyMatch) return anyMatch;
    }
    return voices.find((v) => v.localService) || voices[0] || null;
  }

  speak(rawText: string, language: SupportedLanguage, opts: SpeakOptions = {}): boolean {
    if (!this.isSupported()) {
      opts.onError?.();
      return false;
    }
    const clean = sanitizeForSpeech(rawText);
    if (!clean) {
      opts.onEnd?.();
      return false;
    }

    try {
      this.speakEpoch += 1;
      const myEpoch = this.speakEpoch;
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(clean);
      utter.lang = language === 'hi' ? 'hi-IN' : 'en-IN';
      utter.volume = opts.volume !== undefined ? Math.max(0, Math.min(1, opts.volume)) : this.volume;

      const chosen = this.pickVoice(language);
      if (chosen) utter.voice = chosen;

      utter.onstart = () => {
        if (this.speakEpoch === myEpoch) opts.onStart?.();
      };
      utter.onend = () => {
        if (this.speakEpoch === myEpoch) opts.onEnd?.();
      };
      utter.onerror = () => {
        if (this.speakEpoch === myEpoch) opts.onError?.();
      };

      window.speechSynthesis.speak(utter);
      return true;
    } catch {
      opts.onError?.();
      return false;
    }
  }

  stop(): void {
    this.speakEpoch += 1;
    if (this.isSupported()) {
      window.speechSynthesis.cancel();
    }
  }
}

export const speechController = new BrowserSpeechController();
