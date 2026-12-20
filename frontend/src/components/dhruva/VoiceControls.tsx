import { useState } from 'react';
import { Check, Copy, Play, Square } from 'lucide-react';
import type { SupportedLanguage } from '../../api/dhruvaClient';
import { speechController } from '../../voice/speechController';

interface VoiceControlsProps {
  answerText: string;
  language: SupportedLanguage;
  muted: boolean;
  onSpeechStart?: () => void;
  onSpeechEnd?: () => void;
}

export default function VoiceControls({
  answerText,
  language,
  muted,
  onSpeechStart,
  onSpeechEnd,
}: VoiceControlsProps) {
  const [copied, setCopied] = useState(false);

  const handleReplay = () => {
    if (!answerText) return;
    speechController.speak(answerText, language, {
      onStart: onSpeechStart,
      onEnd: onSpeechEnd,
      onError: onSpeechEnd,
    });
  };

  const handleStop = () => {
    speechController.stop();
    onSpeechEnd?.();
  };

  const handleCopy = async () => {
    if (!answerText || !navigator.clipboard) return;
    await navigator.clipboard.writeText(answerText).catch(() => {});
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {speechController.isSupported() && (
        <>
          <button
            type="button"
            onClick={handleReplay}
            disabled={muted && !answerText}
            className="inline-flex items-center gap-1 bg-white hover:bg-[#F9F6FC] border border-[#E2D9EC] text-xs font-medium px-2.5 py-1 text-[#1F122B] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
          >
            <Play className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Replay audio</span>
          </button>
          <button
            type="button"
            onClick={handleStop}
            className="inline-flex items-center gap-1 bg-white hover:bg-[#F9F6FC] border border-[#E2D9EC] text-xs font-medium px-2.5 py-1 text-[#1F122B] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
          >
            <Square className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Stop</span>
          </button>
        </>
      )}
      <button
        type="button"
        onClick={() => void handleCopy()}
        className="inline-flex items-center gap-1 bg-white hover:bg-[#F9F6FC] border border-[#E2D9EC] text-xs font-medium px-2.5 py-1 text-[#1F122B] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
      >
        {copied ? (
          <>
            <Check className="w-3.5 h-3.5 text-[#C84418]" aria-hidden="true" />
            <span>Copied</span>
          </>
        ) : (
          <>
            <Copy className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Copy answer</span>
          </>
        )}
      </button>
    </div>
  );
}
