import { Link2, Mic, Shield, Sparkles, Volume2 } from 'lucide-react';
import type { SupportedLanguage } from '../../api/dhruvaClient';

interface HeroSectionProps {
  language: SupportedLanguage;
  onLanguageChange: (lang: SupportedLanguage) => void;
  onOpenAssistant: (initialMode?: 'chat' | 'voice') => void;
}

const PREVIEW_COPY: Record<SupportedLanguage, { q: string; a: string; src: string }> = {
  en: {
    q: 'What is the difference between a Savings Account and a Fixed Deposit?',
    a: 'A Savings Account offers everyday liquidity for deposits and withdrawals, while a Fixed Deposit holds funds for a chosen tenure under term-deposit conditions.',
    src: 'AU Bank — General Terms and Conditions',
  },
  hi: {
    q: 'सेविंग्स अकाउंट और फिक्स्ड डिपॉजिट में क्या अंतर है?',
    a: 'सेविंग्स अकाउंट रोज़मर्रा के लेन-देन और निकासी के लिए सुविधा देता है, जबकि फिक्स्ड डिपॉजिट में राशि एक निश्चित अवधि के लिए जमा की जाती है।',
    src: 'AU Bank — आधिकारिक बैंकिंग नियम व शर्तें',
  },
  hinglish: {
    q: 'Savings Account aur Fixed Deposit mein kya difference hai?',
    a: 'Savings Account daily deposits aur withdrawals ke liye liquidity deta hai, jabki Fixed Deposit ek chosen tenure ke liye funds hold karta hai.',
    src: 'AU Bank — General Terms and Conditions',
  },
};

export default function HeroSection({
  language,
  onLanguageChange,
  onOpenAssistant,
}: HeroSectionProps) {
  const pv = PREVIEW_COPY[language];

  return (
    <section
      id="home"
      className="max-w-[1280px] mx-auto px-4 sm:px-6 py-8 sm:py-16 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center"
    >
      <div className="lg:col-span-6 flex flex-col gap-5 sm:gap-6 items-start">
        <span className="inline-flex items-center gap-2 bg-white border border-[#E2D9EC] rounded-full px-3.5 py-1.5 text-xs font-medium tracking-[0.25px] text-[#534A60]">
          <Shield className="w-4 h-4 text-[#C84418]" aria-hidden="true" />
          Evidence-grounded banking discovery • EN / हिं / Hinglish
        </span>

        <h1 className="font-head font-bold text-[34px] leading-[40px] sm:text-[52px] sm:leading-[60px] tracking-[-1px] text-[#1F122B]">
          Banking information,
          <br />
          <span className="text-[#C84418]">simplified.</span>
        </h1>

        <p className="text-base sm:text-lg leading-7 text-[#534A60] max-w-[600px]">
          Discover banking information through natural conversation. Ask questions, explore
          products and access relevant official sources in English, Hindi or Hinglish.
        </p>

        <div className="flex flex-col sm:flex-row gap-3 sm:gap-4 w-full sm:w-auto pt-1">
          <button
            type="button"
            onClick={() => onOpenAssistant('chat')}
            className="inline-flex items-center justify-center gap-2 bg-[#42265E] hover:bg-[#1F122B] text-white font-semibold text-sm px-6 py-3.5 w-full sm:w-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-[#42265E] transition-colors"
          >
            <Mic className="w-5 h-5" aria-hidden="true" />
            <span>Ask DHRUVA AI</span>
          </button>
          <a
            href="#how"
            className="inline-flex items-center justify-center gap-2 bg-white hover:bg-[#F9F6FC] text-[#42265E] border border-[#E2D9EC] font-semibold text-sm px-6 py-3.5 w-full sm:w-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] transition-colors"
          >
            Explore How It Works
          </a>
        </div>
      </div>

      <div className="lg:col-span-6 bg-white border border-[#E2D9EC] rounded-3xl p-5 sm:p-6 flex flex-col gap-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-[#E2D9EC]">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-full bg-[#EBE2F3] text-[#C84418] grid place-items-center" aria-hidden="true">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <strong className="block font-head font-semibold text-base text-[#1F122B]">
                Voice &amp; Text Assistant
              </strong>
              <span className="text-[13px] text-[#534A60]">
                Grounded in approved banking documents
              </span>
            </div>
          </div>

          <div
            role="group"
            aria-label="Preview language"
            className="flex gap-1 bg-[#F9F6FC] border border-[#E2D9EC] rounded-full p-1"
          >
            {(
              [
                ['en', 'EN'],
                ['hi', 'हिं'],
                ['hinglish', 'Hinglish'],
              ] as [SupportedLanguage, string][]
            ).map(([code, label]) => (
              <button
                key={code}
                type="button"
                onClick={() => onLanguageChange(code)}
                aria-pressed={language === code}
                className={`text-xs font-medium px-2.5 py-1 rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] ${
                  language === code ? 'bg-[#42265E] text-white' : 'text-[#534A60] hover:text-[#1F122B]'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-col gap-3 py-1">
          <div className="self-end max-w-[384px] bg-[#42265E] text-white text-[13px] leading-5 px-4 py-3 rounded-xl">
            {pv.q}
          </div>
          <div className="self-start max-w-[448px] bg-[#F9F6FC] border border-[#E2D9EC] rounded-xl p-4 text-[13px] leading-5 text-[#1F122B]">
            <p>{pv.a}</p>
            <div className="mt-2 pt-1.5 border-t border-[#E2D9EC] flex items-center justify-between gap-2 text-[#C84418] text-xs font-medium">
              <span className="flex items-center gap-1.5">
                <Link2 className="w-4 h-4 shrink-0" aria-hidden="true" />
                {pv.src}
              </span>
              <Volume2 className="w-4 h-4 shrink-0" aria-hidden="true" />
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 bg-[#F9F6FC] border border-[#E2D9EC] rounded-2xl px-4 py-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => onOpenAssistant('voice')}
              aria-label="Open voice assistant"
              className="w-10 h-10 rounded-full bg-[#C84418] hover:bg-[#a63612] text-white grid place-items-center shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
            >
              <Mic className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-1 h-6" aria-hidden="true">
              <span className="w-1 h-3 rounded-full bg-[#C84418] dhruva-bar" />
              <span className="w-1 h-5 rounded-full bg-[#C84418] dhruva-bar" style={{ animationDelay: '0.15s' }} />
              <span className="w-1 h-6 rounded-full bg-[#42265E] dhruva-bar" style={{ animationDelay: '0.3s' }} />
              <span className="w-1 h-4 rounded-full bg-[#C84418] dhruva-bar" style={{ animationDelay: '0.45s' }} />
              <span className="w-1 h-5 rounded-full bg-[#C84418] dhruva-bar" style={{ animationDelay: '0.6s' }} />
            </div>
            <p className="text-[13px] text-[#534A60] truncate">Speak or type your banking question</p>
          </div>
          <span className="hidden sm:inline font-mono-label text-xs text-[#534A60]">READY</span>
        </div>
      </div>
    </section>
  );
}
