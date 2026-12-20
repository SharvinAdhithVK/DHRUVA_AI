import { Loader2, Mic, Square, Volume2, X } from 'lucide-react';
import AudioWaveform from '../../voice/AudioWaveform';
import type { VoiceState } from '../../voice/speechController';

interface VoiceVisualizerProps {
  voiceState: VoiceState;
  stream: MediaStream | null;
  elapsedSec: number;
  maxSec?: number;
  autoSubmit: boolean;
  onAutoSubmitChange: (val: boolean) => void;
  statusText: string;
  onToggleMic: () => void;
  onCancel: () => void;
  onStopSpeech: () => void;
}

export default function VoiceVisualizer({
  voiceState,
  stream,
  elapsedSec,
  maxSec = 25,
  autoSubmit,
  onAutoSubmitChange,
  statusText,
  onToggleMic,
  onCancel,
  onStopSpeech,
}: VoiceVisualizerProps) {
  const isListening = voiceState === 'LISTENING';
  const isBusy = voiceState === 'TRANSCRIBING' || voiceState === 'PROCESSING';
  const isSpeaking = voiceState === 'SPEAKING';

  const fmtTime = (s: number) => `00:${String(Math.min(99, Math.max(0, s))).padStart(2, '0')}`;

  return (
    <div className="flex flex-col items-center justify-center gap-4 py-6 px-4 text-center">
      <span
        data-testid="voice-state-badge"
        className="font-mono-label text-[11px] uppercase tracking-wider px-3 py-1 rounded-full bg-[#F9F6FC] border border-[#E2D9EC] text-[#42265E]"
      >
        State: {voiceState}
      </span>

      <button
        type="button"
        onClick={onToggleMic}
        disabled={isBusy}
        aria-label={isListening ? 'Stop recording' : 'Start voice recording'}
        className={`w-24 h-24 rounded-full text-white grid place-items-center transition focus:outline-none focus-visible:ring-4 focus-visible:ring-[#42265E]/40 disabled:opacity-60 ${
          isListening
            ? 'dhruva-mic-live bg-[#dc2626] hover:bg-[#b91c1c]'
            : 'bg-[#C84418] hover:bg-[#a63612] shadow-[0_0_0_12px_#EBE2F3]'
        }`}
      >
        {isBusy ? (
          <Loader2 className="w-8 h-8 animate-spin" />
        ) : isListening ? (
          <Square className="w-8 h-8" />
        ) : (
          <Mic className="w-9 h-9" />
        )}
      </button>

      {isListening && (
        <div className="font-mono-label text-xs text-[#dc2626] font-semibold">
          {fmtTime(elapsedSec)} / {fmtTime(maxSec)}
        </div>
      )}

      <p className="text-sm text-[#534A60] max-w-md" aria-live="polite">
        {statusText}
      </p>

      {isSpeaking && (
        <button
          type="button"
          onClick={onStopSpeech}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#42265E] bg-[#F9F6FC] hover:bg-[#e7e4dc] border border-[#E2D9EC] px-3 py-1.5 rounded-full"
        >
          <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
          <span>Stop speaking</span>
        </button>
      )}

      {isListening && (
        <div className="w-full max-w-sm space-y-2">
          {stream && <AudioWaveform stream={stream} isActive={isListening} />}
          <button
            type="button"
            onClick={onCancel}
            className="inline-flex items-center gap-1 text-xs font-medium text-[#534A60] hover:text-[#1F122B] px-3 py-1.5 rounded-full border border-[#E2D9EC] bg-white"
          >
            <X className="w-3.5 h-3.5" aria-hidden="true" /> Cancel recording
          </button>
        </div>
      )}

      <div className="bg-[#F9F6FC] border border-[#E2D9EC] rounded-xl px-4 py-2.5 text-xs text-[#534A60] max-w-md space-y-2">
        <p>
          {autoSubmit
            ? 'Stopping recording automatically transcribes and submits your banking question.'
            : 'Review mode enabled: stopping recording places the transcript in the input box for editing.'}
        </p>
        <label className="inline-flex items-center gap-2 cursor-pointer text-[#1F122B] font-medium">
          <input
            type="checkbox"
            checked={autoSubmit}
            onChange={(e) => onAutoSubmitChange(e.target.checked)}
            className="accent-[#42265E]"
          />
          <span>Auto-submit after recording</span>
        </label>
      </div>
    </div>
  );
}
