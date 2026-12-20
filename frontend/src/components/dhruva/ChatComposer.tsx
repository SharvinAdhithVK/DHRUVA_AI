import type { FormEvent, RefObject } from 'react';
import { Loader2, Mic, Send, Square } from 'lucide-react';

interface ChatComposerProps {
  value: string;
  onChange: (val: string) => void;
  onSubmit: (e: FormEvent) => void;
  onToggleVoice: () => void;
  isRecording: boolean;
  loading: boolean;
  placeholder: string;
  inputRef?: RefObject<HTMLInputElement | null>;
}

export default function ChatComposer({
  value,
  onChange,
  onSubmit,
  onToggleVoice,
  isRecording,
  loading,
  placeholder,
  inputRef,
}: ChatComposerProps) {
  return (
    <form
      onSubmit={onSubmit}
      className="bg-white border-t border-[#E2D9EC] px-4 py-3 flex items-center gap-2"
    >
      <input
        ref={inputRef}
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        maxLength={1000}
        className="flex-1 min-w-0 h-10 border border-[#E2D9EC] bg-[#F9F6FC] focus:bg-white px-3.5 text-sm text-[#1F122B] placeholder:text-[#534A60]/70 outline-none focus:border-[#42265E]"
      />

      <button
        type="button"
        onClick={onToggleVoice}
        aria-label={isRecording ? 'Stop voice recording' : 'Voice input'}
        className={`w-10 h-10 rounded-full grid place-items-center shrink-0 border transition focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] ${
          isRecording
            ? 'bg-[#dc2626] border-[#dc2626] text-white'
            : 'bg-[#F9F6FC] hover:bg-[#e7e4dc] border-[#E2D9EC] text-[#C84418]'
        }`}
      >
        {isRecording ? <Square className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
      </button>

      <button
        type="submit"
        disabled={loading || !value.trim()}
        aria-label="Send message"
        className="w-10 h-10 rounded-full bg-[#42265E] hover:bg-[#1F122B] disabled:opacity-45 text-white grid place-items-center shrink-0 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
      >
        {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
      </button>
    </form>
  );
}
