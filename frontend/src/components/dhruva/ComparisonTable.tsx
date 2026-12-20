import { ExternalLink } from 'lucide-react';
import type { ComparisonCell, VerifiedCitation } from '../../api/dhruvaClient';
import { formatDocumentTitle } from './formatters';

interface ComparisonTableProps {
  cells: ComparisonCell[];
  citations: VerifiedCitation[];
}

export default function ComparisonTable({ cells, citations }: ComparisonTableProps) {
  if (!cells || cells.length === 0) return null;

  const citeMap = new Map(citations.map((c) => [c.evidence_id, c]));

  return (
    <div className="bg-white border border-[#E2D9EC] rounded-xl overflow-x-auto">
      <table className="w-full min-w-[480px] border-collapse text-left">
        <thead>
          <tr className="bg-[#F9F6FC] border-b border-[#E2D9EC] text-xs font-medium tracking-[0.25px] text-[#1F122B]">
            <th className="px-4 py-3">Product / Variant</th>
            <th className="px-4 py-3">Attribute</th>
            <th className="px-4 py-3">Details</th>
            <th className="px-4 py-3">Official Source</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#E2D9EC] text-[13px] leading-5 text-[#534A60]">
          {cells.map((cell, idx) => {
            const cit = citeMap.get(cell.evidence_id);
            return (
              <tr key={`${cell.product_variant}-${cell.field}-${idx}`}>
                <td className="px-4 py-3 font-medium text-[#1F122B]">{cell.product_variant}</td>
                <td className="px-4 py-3">{cell.field.replace(/_/g, ' ')}</td>
                <td className="px-4 py-3 text-[#1F122B]">{cell.value}</td>
                <td className="px-4 py-3">
                  {cit ? (
                    <a
                      href={cit.canonical_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[#C84418] font-medium underline inline-flex items-center gap-1"
                    >
                      <span>{formatDocumentTitle(cit.title, cit.canonical_url)}</span>
                      <ExternalLink className="w-3 h-3 shrink-0" aria-hidden="true" />
                    </a>
                  ) : (
                    <span className="text-[#534A60]">Official record</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
