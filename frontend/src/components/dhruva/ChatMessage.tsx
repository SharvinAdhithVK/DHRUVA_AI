import { ExternalLink } from 'lucide-react';
import type { DiscoveryResponse, SupportedLanguage } from '../../api/dhruvaClient';
import AssistantStatus from './AssistantStatus';
import ComparisonTable from './ComparisonTable';
import { cleanHumanAnswer, deduplicateSources } from './formatters';
import SourceLinks from './SourceLinks';
import VoiceControls from './VoiceControls';

interface ChatMessageProps {
  role: 'user' | 'assistant';
  text?: string;
  response?: DiscoveryResponse;
  muted: boolean;
  onFollowUp?: (q: string) => void;
  onSpeechStart?: () => void;
  onSpeechEnd?: () => void;
}

export default function ChatMessage({
  role,
  text,
  response,
  muted,
  onFollowUp,
  onSpeechStart,
  onSpeechEnd,
}: ChatMessageProps) {
  if (role === 'user') {
    return (
      <div className="self-end max-w-[85%] sm:max-w-[512px] bg-[#42265E] text-white text-sm sm:text-[15px] leading-6 px-4 py-3 rounded-2xl">
        {text}
      </div>
    );
  }

  if (!response) return null;

  const isWarning =
    response.status === 'unable_to_verify' ||
    response.status === 'unavailable' ||
    response.status === 'blocked';
  const humanAnswer = cleanHumanAnswer(response.answer);
  const sources = deduplicateSources(response.citations || []);

  const displayStatus =
    response.status === 'verified' && (!response.claims || response.claims.length === 0)
      ? 'clarify'
      : response.status;

  return (
    <article className="self-start w-full max-w-[768px] bg-[#FFFFFF] border border-[#E2D9EC] rounded-2xl p-4 sm:p-6 flex flex-col gap-3.5 text-sm sm:text-[15px] leading-6 text-[#1F122B]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <AssistantStatus status={displayStatus} />
      </div>

      <p
        className={
          isWarning
            ? 'bg-[#fff7e6] border border-[#f0d9a8] rounded-xl px-4 py-3 text-sm text-[#6b4b00]'
            : 'text-[#1F122B]'
        }
      >
        {humanAnswer}
      </p>

      {response.official_route && (
        <div className="bg-white border border-[#E2D9EC] rounded-xl p-3 text-xs space-y-1">
          <div className="font-semibold text-[#42265E]">{response.official_route.title}</div>
          <a
            href={response.official_route.approved_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[#C84418] font-medium underline inline-flex items-center gap-1"
          >
            <span>Open Official AU Bank Channel</span>
            <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
          </a>
        </div>
      )}

      {response.comparison_table && response.comparison_table.length > 0 && (
        <ComparisonTable cells={response.comparison_table} citations={response.citations || []} />
      )}

      {response.status === 'verified' && (
        <div className="border-t border-[#E2D9EC] pt-3 flex flex-wrap items-center justify-between gap-2">
          <VoiceControls
            answerText={humanAnswer}
            language={(response.language as SupportedLanguage) || 'en'}
            muted={muted}
            onSpeechStart={onSpeechStart}
            onSpeechEnd={onSpeechEnd}
          />
          {sources.length > 0 && <SourceLinks sources={sources} />}
        </div>
      )}

      {response.status !== 'verified' && sources.length > 0 && (
        <div className="border-t border-[#E2D9EC] pt-3">
          <SourceLinks sources={sources} />
        </div>
      )}

      {response.status === 'unable_to_verify' && onFollowUp && (
        <div className="flex flex-wrap gap-1.5 pt-1">
          <button
            type="button"
            onClick={() => onFollowUp('What are the AU Bank UPI terms and conditions?')}
            className="bg-white hover:bg-[#F9F6FC] border border-[#E2D9EC] rounded-full text-xs px-3 py-1 text-[#1F122B]"
          >
            Explore UPI Terms &amp; Conditions
          </button>
          <button
            type="button"
            onClick={() => onFollowUp('What are the personal loan schedule of charges?')}
            className="bg-white hover:bg-[#F9F6FC] border border-[#E2D9EC] rounded-full text-xs px-3 py-1 text-[#1F122B]"
          >
            Check Personal Loan Charges
          </button>
        </div>
      )}
    </article>
  );
}
