"""Tests for P04 CPU-optimized Hybrid RAG, incremental embedding cache, and query planner."""

from pathlib import Path

from app.providers.model_registry import PersistentEmbeddingCache
from app.retrieval.hybrid_rag import ReleaseHybridIndex
from app.retrieval.planner import build_query_plan


def test_multilingual_query_planner():
    p_en = build_query_plan("Compare savngs account vs current account")
    assert p_en.detected_language == "en"
    assert p_en.intent == "comparison"
    assert "savings" in p_en.normalized_query.lower()
    assert 2 <= len(p_en.subqueries) <= 6

    p_hi = build_query_plan("बचत खाता न्यूनतम शेष राशि क्या है?")
    assert p_hi.detected_language == "hi"

    p_hinglish = build_query_plan("savings khata me minimum balance kitna hai")
    assert p_hinglish.detected_language == "hinglish"


def test_incremental_indexing_and_hybrid_rrf_rerank(tmp_path: Path):
    cache = PersistentEmbeddingCache(tmp_path / "embed_cache")
    chunks = ["c1", "c2", "c3"]
    texts = [
        "TEST Digital Savings Account has INR 0 minimum balance.",
        "TEST Platinum Credit Card has INR 500 annual fee.",
        "TEST Fixed Deposit offers 7.25 percent interest per annum.",
    ]
    metas = [{"source_id": "s1"}, {"source_id": "s2"}, {"source_id": "s3"}]

    idx1 = ReleaseHybridIndex("r1", tmp_path / "rel_r1")
    st1 = idx1.build_incremental(chunks, texts, metas, cache=cache, use_real_model=False)
    assert st1["newly_embedded"] == 3
    assert st1["embedding_cache_hits"] == 0

    # Incremental re-index with same texts -> 100% cache hit, 0 re-embeddings
    idx2 = ReleaseHybridIndex("r2", tmp_path / "rel_r2")
    st2 = idx2.build_incremental(chunks, texts, metas, cache=cache, use_real_model=False)
    assert st2["embedding_cache_hits"] == 3
    assert st2["newly_embedded"] == 0

    res = idx2.retrieve("annual fee credit card", top_k=2, use_real_model=False, cache=cache)
    assert len(res) == 2
    assert res[0]["chunk_id"] == "c2"
