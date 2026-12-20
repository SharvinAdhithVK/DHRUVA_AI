import { useState } from 'react';
import { Sparkles, X } from 'lucide-react';

interface FloatingChatLauncherProps {
  isOpen?: boolean;
  onToggle: () => void;
}

export default function FloatingChatLauncher({ isOpen = false, onToggle }: FloatingChatLauncherProps) {
  const [showTip, setShowTip] = useState(true);

  return (
    <div className="fixed right-4 bottom-4 sm:right-6 sm:bottom-6 z-40 flex flex-col items-end gap-2">
      {!isOpen && showTip && (
        <div className="flex items-center gap-2 max-w-[300px] bg-[#1F122B] text-white text-[13px] leading-5 px-4 py-2.5 rounded-xl shadow-lg">
          <span>Need help finding banking information? Ask DHRUVA AI.</span>
          <button
            type="button"
            onClick={() => setShowTip(false)}
            aria-label="Dismiss assistant tip"
            className="p-1 opacity-80 hover:opacity-100 text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white rounded"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      <button
        type="button"
        onClick={onToggle}
        aria-label={isOpen ? 'Close DHRUVA AI Assistant' : 'Open DHRUVA AI Assistant'}
        aria-expanded={isOpen}
        className="inline-flex items-center justify-center gap-2 bg-[#42265E] hover:bg-[#1F122B] text-white font-semibold text-sm w-14 h-14 sm:w-auto sm:h-auto sm:px-5 sm:py-3 rounded-full shadow-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-[#42265E] transition-colors motion-reduce:transition-none"
      >
        {isOpen ? (
          <X className="w-5 h-5" aria-hidden="true" />
        ) : (
          <Sparkles className="w-5 h-5 text-[#FBE3DA]" aria-hidden="true" />
        )}
        <span className="hidden sm:inline">{isOpen ? 'Close' : 'Ask DHRUVA AI'}</span>
      </button>
    </div>
  );
}
