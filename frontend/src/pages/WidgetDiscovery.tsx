/**
 * DHRUVA AI hackathon prototype — Embedded & standalone assistant view (/widget, /chat).
 */
import { useEffect, useState } from 'react';
import type { SupportedLanguage } from '../api/dhruvaClient';
import ChatAssistantPanel from '../components/dhruva/ChatAssistantPanel';

export default function WidgetDiscovery() {
  const [language, setLanguage] = useState<SupportedLanguage>(() => {
    const param = new URLSearchParams(window.location.search).get('lang');
    if (param === 'hi' || param === 'hinglish' || param === 'en') return param;
    return 'en';
  });

  useEffect(() => {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage({ type: 'DHRUVA_READY', version: '1.0' }, window.location.origin);
    }
  }, []);

  return (
    <ChatAssistantPanel
      variant="embedded"
      language={language}
      onLanguageChange={setLanguage}
    />
  );
}
