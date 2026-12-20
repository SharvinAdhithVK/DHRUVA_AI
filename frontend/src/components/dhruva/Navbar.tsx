import { useState } from 'react';
import { Menu, Sparkles, X } from 'lucide-react';

interface NavbarProps {
  onOpenAssistant: () => void;
}

export default function Navbar({ onOpenAssistant }: NavbarProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header className="sticky top-0 z-20 bg-white border-b border-[#E2D9EC]">
      <div className="max-w-[1280px] mx-auto px-4 sm:px-6 h-14 sm:h-16 flex items-center justify-between gap-4">
        <a href="#home" className="flex items-center gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] rounded">
          <span className="w-8 h-8 rounded-lg bg-[#42265E] text-white grid place-items-center shrink-0" aria-hidden="true">
            <Sparkles className="w-4 h-4" />
          </span>
          <span className="font-head font-semibold text-base text-[#42265E] tracking-tight">DHRUVA AI</span>
          <span className="text-[12px] leading-4 font-medium tracking-[0.25px] bg-[#EBE2F3] text-[#C84418] px-2 py-0.5 rounded-full">
            Prototype
          </span>
        </a>

        <nav className="hidden md:flex items-center gap-8" aria-label="Primary navigation">
          <a href="#home" className="text-sm font-semibold text-[#1F122B] hover:text-[#42265E]">Home</a>
          <a href="#features" className="text-sm font-semibold text-[#534A60] hover:text-[#1F122B]">Features</a>
          <a href="#how" className="text-sm font-semibold text-[#534A60] hover:text-[#1F122B]">How It Works</a>
          <a href="#journeys" className="text-sm font-semibold text-[#534A60] hover:text-[#1F122B]">Customer Journeys</a>
        </nav>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenAssistant}
            className="inline-flex items-center justify-center gap-2 bg-[#42265E] hover:bg-[#1F122B] text-white text-xs sm:text-sm font-semibold px-3 py-1.5 sm:px-4 sm:py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-[#42265E] transition-colors"
          >
            <Sparkles className="w-4 h-4" aria-hidden="true" />
            <span>Try DHRUVA AI</span>
          </button>

          <button
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={menuOpen}
            className="md:hidden w-9 h-9 grid place-items-center text-[#1F122B] hover:bg-[#F9F6FC] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
          >
            {menuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>
      </div>

      {menuOpen && (
        <nav
          aria-label="Mobile navigation"
          className="md:hidden bg-white border-b border-[#E2D9EC] px-4 py-2 flex flex-col divide-y divide-[#F9F6FC]"
        >
          <a href="#home" onClick={() => setMenuOpen(false)} className="py-3 text-sm font-semibold text-[#1F122B]">Home</a>
          <a href="#features" onClick={() => setMenuOpen(false)} className="py-3 text-sm font-semibold text-[#534A60]">Features</a>
          <a href="#how" onClick={() => setMenuOpen(false)} className="py-3 text-sm font-semibold text-[#534A60]">How It Works</a>
          <a href="#journeys" onClick={() => setMenuOpen(false)} className="py-3 text-sm font-semibold text-[#534A60]">Customer Journeys</a>
        </nav>
      )}
    </header>
  );
}
