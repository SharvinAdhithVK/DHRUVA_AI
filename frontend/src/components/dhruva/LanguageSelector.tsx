import type { SupportedLanguage } from '../../api/dhruvaClient';

interface LanguageSelectorProps {
  value: SupportedLanguage;
  onChange: (lang: SupportedLanguage) => void;
  compact?: boolean;
  label?: string;
}

const LANG_OPTIONS: ReadonlyArray<{ id: SupportedLanguage; label: string }> = [
  { id: 'en', label: 'English' },
  { id: 'hi', label: 'हिन्दी' },
  { id: 'hinglish', label: 'Hinglish' },
];

export default function LanguageSelector({
  value,
  onChange,
  compact = false,
  label = 'Language',
}: LanguageSelectorProps) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="inline-flex items-center bg-[#F9F6FC] border border-[#E2D9EC] rounded-full p-0.5 gap-0.5"
    >
      {LANG_OPTIONS.map((opt) => {
        const selected = value === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(opt.id)}
            className={`${
              compact ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs'
            } font-medium rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] ${
              selected
                ? 'bg-[#C84418] text-white shadow-sm'
                : 'text-[#1F122B] hover:bg-[#EBE2F3]'
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
