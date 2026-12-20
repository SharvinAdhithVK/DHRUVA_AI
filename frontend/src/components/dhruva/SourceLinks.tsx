import { useState } from 'react';
import { ChevronDown, ChevronUp, ExternalLink, X } from 'lucide-react';
import type { DeduplicatedSource } from './formatters';

interface SourceLinksProps {
  sources: DeduplicatedSource[];
}

export default function SourceLinks({ sources }: SourceLinksProps) {
  const [expanded, setExpanded] = useState(false);
  const [activeDetail, setActiveDetail] = useState<DeduplicatedSource | null>(null);

  if (sources.length === 0) return null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          className="inline-flex items-center gap-1 text-xs font-medium text-[#C84418] hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E] rounded"
        >
          {expanded ? (
            <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" />
          ) : (
            <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />
          )}
          <span>Sources ({sources.length})</span>
        </button>
      </div>

      {expanded && (
        <ul className="space-y-1.5 text-xs bg-white border border-[#E2D9EC] rounded-xl p-3">
          {sources.map((src) => (
            <li key={src.canonical_url} className="flex flex-wrap items-center justify-between gap-2 py-1 border-b last:border-b-0 border-[#F9F6FC]">
              <div className="min-w-0">
                <a
                  href={src.canonical_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-[#C84418] font-medium underline inline-flex items-center gap-1 break-words hover:text-[#42265E]"
                >
                  <span>{src.display_title}</span>
                  <ExternalLink className="w-3 h-3 shrink-0" aria-hidden="true" />
                </a>
                {src.section_detail && (
                  <span className="ml-2 text-[#534A60]">({src.section_detail})</span>
                )}
              </div>
              {src.excerpts.length > 0 && (
                <button
                  type="button"
                  onClick={() => setActiveDetail(src)}
                  className="text-[11px] font-medium text-[#42265E] bg-[#F9F6FC] hover:bg-[#e7e4dc] px-2 py-0.5 rounded border border-[#E2D9EC] shrink-0"
                >
                  View excerpt
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {activeDetail && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Official source details"
          className="fixed inset-0 z-[70] bg-black/40 flex items-center justify-center p-4"
          onClick={() => setActiveDetail(null)}
        >
          <div
            className="bg-white border border-[#E2D9EC] rounded-2xl max-w-lg w-full p-5 space-y-3 shadow-xl text-[#1F122B]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h4 className="font-head font-semibold text-base text-[#42265E]">
                  {activeDetail.display_title}
                </h4>
                {activeDetail.section_detail && (
                  <p className="text-xs text-[#534A60] mt-0.5">{activeDetail.section_detail}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setActiveDetail(null)}
                aria-label="Close source details"
                className="w-8 h-8 rounded-full hover:bg-[#F9F6FC] grid place-items-center text-[#534A60]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2 max-h-60 overflow-y-auto">
              {activeDetail.excerpts.map((ex, idx) => (
                <blockquote
                  key={idx}
                  className="text-xs leading-5 bg-[#FFFFFF] border-l-2 border-[#C84418] p-3 text-[#1F122B]"
                >
                  “{ex}”
                </blockquote>
              ))}
            </div>

            <div className="pt-2 border-t border-[#E2D9EC] flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-[#534A60]">
                Verified: {new Date(activeDetail.last_checked_at).toLocaleDateString()}
              </span>
              <a
                href={activeDetail.canonical_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[#C84418] font-semibold underline"
              >
                Open Official Source
                <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
              </a>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
