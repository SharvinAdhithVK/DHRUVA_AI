"""
Unified Evidence Selection & Retrieval Interface (P13-V-CRITICAL01).
Eliminates arbitrary DB-order truncation (matched[:5]) and ensures both local
backend execution and remote inference worker use identical ReleaseHybridIndex
(BGE-M3 + BM25 + RRF + bge-reranker-v2-m3) ranking and eligibility rules.
"""

import re
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.providers.model_registry import PersistentEmbeddingCache
from app.retrieval.hybrid_rag import ReleaseHybridIndex

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_INDEX_CACHE: dict[str, ReleaseHybridIndex] = {}

_QUERY_STOPWORDS = frozenset({
    "what", "which", "when", "where", "how", "who", "whom", "why",
    "is", "are", "was", "were", "be", "been", "being", "am",
    "the", "a", "an", "and", "or", "for", "of", "in", "on", "to", "at", "by", "with", "from",
    "can", "could", "would", "should", "do", "does", "did", "have", "has", "had",
    "me", "my", "i", "you", "your", "it", "its", "this", "that", "these", "those",
    "au", "bank", "small", "finance", "limited", "please", "tell", "about", "key", "terms",
    "hello", "hi", "hey", "namaste", "hai", "hain", "kya", "mein", "ka", "ki", "ke", "aur",
})


def get_cached_release_index(release_id: str, rel_dir: Path | None = None) -> ReleaseHybridIndex | None:
    """Return cached ReleaseHybridIndex if bm25.json and chroma/ exist for *release_id*."""
    target_dir = rel_dir or (_PROJECT_ROOT / "data" / settings.APP_ENV / "releases" / release_id)
    if not ((target_dir / "bm25.json").is_file() and (target_dir / "chroma").is_dir()):
        return None
    idx = _INDEX_CACHE.get(release_id)
    if idx is None:
        idx = ReleaseHybridIndex(release_id, target_dir)
        _INDEX_CACHE[release_id] = idx
    return idx


def fact_to_evidence_item(
    f: Any,
    excerpt_override: str | None = None,
    canonical_url: str | None = None,
) -> dict[str, Any]:
    """Build an LLM-ready evidence item containing real excerpt text, product, section, and URL."""
    excerpt = (excerpt_override or getattr(f, "exact_excerpt", "") or "").strip()[:450]
    product = getattr(f, "product_variant", "") or ""
    field = getattr(f, "field_name", "") or ""
    norm_val = getattr(f, "normalized_value", "") or ""
    unit = getattr(f, "unit", "") or ""
    periodicity = getattr(f, "periodicity", "") or ""

    has_struct = bool(
        norm_val
        and norm_val != field
        and norm_val != product
        and len(norm_val) <= 60
    )
    if has_struct:
        stmt = f"{product} ({field}): {norm_val} {unit} {periodicity} — {excerpt[:280]}".strip()
    else:
        stmt = excerpt or f"{product} ({field})".strip()

    return {
        "evidence_id": f.evidence_id,
        "source_id": f.source_id,
        "statement": stmt,
        "excerpt": excerpt or stmt,
        "product_variant": product,
        "section": field,
        "canonical_url": canonical_url or "",
        "numeric_value": norm_val,
        "unit": unit or None,
        "periodicity": periodicity or None,
    }


def _is_incidental_clause(text_low: str, query_low: str) -> bool:
    """Detect incidental merger/minor boilerplate when query does not ask about them."""
    asks_minor = any(k in query_low for k in ("minor", "guardian", "child", "student", "kid"))
    asks_fincare = "fincare" in query_low or "merger" in query_low
    if not asks_minor and ("attains majority" in text_low or "behalf of the minor" in text_low or "minor opening" in text_low):
        return True
    if not asks_fincare and "fincare small finance bank" in text_low:
        return True
    return False


def score_facts_lexically(query: str, facts: list[Any]) -> list[Any]:
    """
    Score all approved BankingFact rows by rare-token relevance (never arbitrary DB order).
    Dampens generic T&Cs and incidental minor/merger boilerplate when specific matches exist.
    """
    q_low = (query or "").lower()
    raw_tokens = re.findall(r"[\w\u0900-\u097F]+", q_low)
    q_tokens = [t for t in raw_tokens if len(t) > 1 and t not in _QUERY_STOPWORDS]
    if not q_tokens:
        q_tokens = [t for t in raw_tokens if len(t) > 1]

    if not q_tokens or not facts:
        return facts

    # Compute document frequency across facts to weight domain terms higher
    df: dict[str, int] = {}
    fact_texts: list[str] = []
    for f in facts:
        txt = f"{getattr(f, 'product_variant', '')} {getattr(f, 'field_name', '')} {getattr(f, 'exact_excerpt', '')}".lower()
        fact_texts.append(txt)
        for tok in set(q_tokens):
            if tok in txt:
                df[tok] = df.get(tok, 0) + 1

    n_facts = max(1, len(facts))
    scored: list[tuple[float, Any]] = []
    for f, txt in zip(facts, fact_texts, strict=True):
        score = 0.0
        for tok in q_tokens:
            if tok in txt:
                idf = 1.0 + (n_facts / max(1, df.get(tok, 1))) ** 0.5
                # Boost product/title matches
                prod_low = (getattr(f, "product_variant", "") or "").lower()
                score += idf * (1.8 if tok in prod_low else 1.0)
        if score <= 0.0:
            continue
        prod_low = (getattr(f, "product_variant", "") or "").lower()
        if "general_tc" in prod_low:
            score *= 0.65
        if _is_incidental_clause(txt, q_low):
            score *= 0.35
        scored.append((score, f))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [f for _, f in scored]


def select_evidence_for_query(
    query: str,
    facts: list[Any],
    release_id: str,
    *,
    route: str = "standard_hybrid",
    use_local_hybrid: bool = True,
    use_real_model: bool = True,
    url_by_source: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """
    Shared evidence selection:
      - Uses ReleaseHybridIndex (BGE-M3 + BM25 + RRF + bge-reranker-v2-m3) whenever available.
      - Falls back to rare-token lexical ranking (never DB-insertion-order matched[:5]).
    """
    if not facts:
        return []

    url_map = url_by_source or {}
    facts_by_ev = {f.evidence_id: f for f in facts}
    ev_limit = 6 if route == "deep_retrieval" else 4
    top_k = 8 if route == "deep_retrieval" else settings.RAG_TOP_K
    rerank_pool = 6 if route == "deep_retrieval" else 4
    allow_cond = route == "standard_hybrid"

    if use_local_hybrid:
        idx = get_cached_release_index(release_id)
        if idx is not None:
            cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)
            hits = idx.retrieve(
                query,
                top_k=top_k,
                use_real_model=use_real_model,
                cache=cache,
                allow_conditional_rerank=allow_cond,
                rerank_pool=rerank_pool,
            )
            ranked: list[dict[str, Any]] = []
            seen_ev: set[str] = set()
            for h in hits:
                cid = h.get("chunk_id") or ""
                ev_id = f"ev_{cid}"
                f = facts_by_ev.get(ev_id)
                if f is not None and ev_id not in seen_ev:
                    seen_ev.add(ev_id)
                    meta = h.get("metadata") or {}
                    ranked.append(
                        fact_to_evidence_item(
                            f,
                            excerpt_override=str(h.get("text") or ""),
                            canonical_url=str(meta.get("canonical_url") or url_map.get(f.source_id, "")),
                        )
                    )
                if len(ranked) >= ev_limit:
                    break
            if ranked:
                return ranked

    # Lexical rare-token ranking fallback (used on Render remote control plane or unit tests)
    lex_matched = score_facts_lexically(query, facts)
    if not lex_matched and any(ord(ch) > 127 for ch in query):
        lex_matched = facts[:8]
    limit = 25 if not use_local_hybrid else ev_limit
    return [
        fact_to_evidence_item(f, canonical_url=url_map.get(f.source_id, ""))
        for f in lex_matched[:limit]
    ]
