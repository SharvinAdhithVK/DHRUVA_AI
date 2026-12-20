import { useState } from 'react';
import type { SupportedLanguage } from '../api/dhruvaClient';
import ChatAssistantPanel from '../components/dhruva/ChatAssistantPanel';
import FeatureSection from '../components/dhruva/FeatureSection';
import FloatingChatLauncher from '../components/dhruva/FloatingChatLauncher';
import Footer from '../components/dhruva/Footer';
import HeroSection from '../components/dhruva/HeroSection';
import HowItWorks from '../components/dhruva/HowItWorks';
import Navbar from '../components/dhruva/Navbar';
import SuggestedQuestions from '../components/dhruva/SuggestedQuestions';

export default function LandingPage() {
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [initialMode, setInitialMode] = useState<'chat' | 'voice'>('chat');
  const [queuedQuery, setQueuedQuery] = useState<string | null>(null);
  const [language, setLanguage] = useState<SupportedLanguage>('en');

  const openAssistant = (mode: 'chat' | 'voice' = 'chat', query: string | null = null) => {
    setInitialMode(mode);
    setQueuedQuery(query);
    setAssistantOpen(true);
  };

  return (
    <div className="min-h-screen bg-white text-[#1F122B] flex flex-col">
      <Navbar onOpenAssistant={() => openAssistant('chat')} />

      <main className="flex-1">
        <HeroSection
          language={language}
          onLanguageChange={setLanguage}
          onOpenAssistant={(m = 'chat') => openAssistant(m)}
        />
        <FeatureSection />
        <HowItWorks />
        <SuggestedQuestions
          onSelectQuestion={(q) => openAssistant('chat', q)}
        />
      </main>

      <Footer />

      <FloatingChatLauncher
        isOpen={assistantOpen}
        onToggle={() => setAssistantOpen((o) => !o)}
      />

      {/* Keep mounted so closing or minimizing preserves conversation and active session */}
      <ChatAssistantPanel
        variant="overlay"
        open={assistantOpen}
        initialMode={initialMode}
        initialQuery={queuedQuery}
        language={language}
        onLanguageChange={setLanguage}
        onClose={() => setAssistantOpen(false)}
        onConsumedInitialQuery={() => setQueuedQuery(null)}
      />
    </div>
  );
}
