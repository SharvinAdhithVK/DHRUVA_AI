import type { VerifiedCitation, VerifiedClaim } from '../../api/dhruvaClient';

export interface DeduplicatedSource {
  canonical_url: string;
  display_title: string;
  section_detail: string | null;
  excerpts: string[];
  last_checked_at: string;
}

/**
 * Strip internal backend evidence/chunk bracketed IDs (e.g. [ev_chk_..., ev_dev_syn_1])
 * from customer-facing prose while keeping the sentence clean and readable.
 */
export function cleanHumanAnswer(raw: string): string {
  if (!raw) return '';
  return raw
    .replace(/\[(?:ev|chk)_[A-Za-z0-9_,\s-]+\]/g, '')
    .replace(/\s+\./g, '.')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

/**
 * Convert raw backend document filenames/titles (e.g. "de27f0a43091dd9e_general_tc_latest-general-terms-conditions")
 * into clean human-readable document titles.
 */
export function formatDocumentTitle(rawTitle: string, canonicalUrl?: string): string {
  let cleaned = (rawTitle || '').trim();
  // Strip leading 16-char hex hash prefix added by downloader
  cleaned = cleaned.replace(/^[0-9a-f]{12,32}_/i, '');
  // Strip duplicate prefix slugs like "general_tc_latest-general-terms-conditions"
  cleaned = cleaned.replace(/[_-]+/g, ' ').replace(/\s{2,}/g, ' ').trim();

  if (!cleaned && canonicalUrl) {
    try {
      const seg = new URL(canonicalUrl).pathname.split('/').filter(Boolean).pop() || 'Official Document';
      cleaned = seg.replace(/\.pdf$/i, '').replace(/[_-]+/g, ' ').trim();
    } catch {
      cleaned = 'Official Banking Document';
    }
  }

  if (!cleaned) return 'AU Bank — Official Document';

  // Title-case words while preserving common banking acronyms
  const acronyms = new Set(['AU', 'UPI', 'QR', 'MITC', 'FD', 'RD', 'KYC', 'NEFT', 'RTGS', 'IMPS', 'SOC', 'NRI', 'MSME', 'CASA', 'ATM', 'PIN', 'OTP', 'EMI']);
  const words = cleaned.split(' ').map((w) => {
    const up = w.toUpperCase();
    if (acronyms.has(up)) return up;
    if (w.length <= 2 && up === w) return up;
    return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
  });

  const titled = words.join(' ');
  return titled.toLowerCase().startsWith('au ') ? titled : `AU Bank — ${titled}`;
}

/**
 * Extract human-readable section or page context from an excerpt without exposing hashes.
 */
export function extractSectionDetail(excerpt: string): string | null {
  if (!excerpt) return null;
  const pageMatch = excerpt.match(/\(Page\s+(\d+)\)/i);
  if (pageMatch) return `Page ${pageMatch[1]}`;
  const bracketMatch = excerpt.match(/^\[[^\]]*?\(([^)]+)\)\]/);
  if (bracketMatch && !/^[0-9a-f]{8,}/i.test(bracketMatch[1])) {
    return bracketMatch[1];
  }
  return null;
}

/**
 * Clean excerpt text by stripping internal hashed filename prefixes inside brackets.
 */
export function cleanExcerptText(excerpt: string): string {
  return (excerpt || '')
    .replace(/^\[[0-9a-f]{12,32}_[^\]]+\]\s*/i, '')
    .trim();
}

/**
 * Deduplicate citations by canonical_url while preserving claim-level attribution
 * and merging page/section details.
 */
export function deduplicateSources(citations: VerifiedCitation[]): DeduplicatedSource[] {
  const map = new Map<string, DeduplicatedSource>();
  for (const c of citations) {
    const key = c.canonical_url;
    const section = extractSectionDetail(c.exact_excerpt);
    const cleanedExcerpt = cleanExcerptText(c.exact_excerpt);
    const existing = map.get(key);
    if (existing) {
      if (cleanedExcerpt && !existing.excerpts.includes(cleanedExcerpt)) {
        existing.excerpts.push(cleanedExcerpt);
      }
      if (section && existing.section_detail && !existing.section_detail.includes(section)) {
        existing.section_detail = `${existing.section_detail}, ${section}`;
      } else if (section && !existing.section_detail) {
        existing.section_detail = section;
      }
    } else {
      map.set(key, {
        canonical_url: c.canonical_url,
        display_title: formatDocumentTitle(c.title, c.canonical_url),
        section_detail: section,
        excerpts: cleanedExcerpt ? [cleanedExcerpt] : [],
        last_checked_at: c.last_checked_at,
      });
    }
  }
  return Array.from(map.values());
}

/**
 * Resolve citations for a specific claim without exposing raw evidence_ids.
 */
export function getSourcesForClaim(
  claim: VerifiedClaim,
  allCitations: VerifiedCitation[]
): DeduplicatedSource[] {
  const ids = new Set(claim.evidence_ids);
  const matching = allCitations.filter((c) => ids.has(c.evidence_id));
  return deduplicateSources(matching);
}
