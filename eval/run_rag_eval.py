"""
Reproducible Hybrid RAG evaluation script for DHRUVA AI.
Writes benchmark metrics to eval/results/rag_eval.json.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.services.rag.chunker import chunk_text
from app.services.rag.hybrid_retriever import HybridRetriever


def run_eval() -> dict:
    sample_docs = [
        (
            "doc_arch",
            "DHRUVA AI Architecture",
            "DHRUVA AI combines multilingual Whisper speech recognition with an Advanced Hybrid RAG pipeline using ChromaDB dense vectors and BM25 sparse retrieval fused via Reciprocal Rank Fusion.",
        ),
        (
            "doc_deploy",
            "DHRUVA AI Deployment",
            "DHRUVA AI runs locally on CPU with SQLite or PostgreSQL and Redis caching, and deploys to AWS ECS Fargate with RDS PostgreSQL and ElastiCache Redis.",
        ),
    ]
    queries = [
        ("How does DHRUVA AI combine dense and sparse retrieval?", "doc_arch"),
        ("What database and cache does DHRUVA AI use on AWS?", "doc_deploy"),
    ]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        retriever = HybridRetriever(persist_dir=tmpdir, collection_name="eval_test")
        for doc_id, title, text in sample_docs:
            chunks = chunk_text(text)
            retriever.add_chunks(
                ids=[f"{doc_id}_c{i}" for i in range(len(chunks))],
                texts=chunks,
                metadatas=[
                    {"doc_id": doc_id, "title": title, "source_path": "eval", "chunk_index": i}
                    for i in range(len(chunks))
                ],
            )

        hits = 0
        latencies = []
        for q, expected_doc in queries:
            t0 = time.perf_counter()
            res = retriever.retrieve(q, top_k=2)
            latencies.append((time.perf_counter() - t0) * 1000.0)
            if any(r["doc_id"] == expected_doc for r in res):
                hits += 1

    report = {
        "total_queries": len(queries),
        "recall_at_2": round(hits / len(queries), 4),
        "avg_retrieval_ms": round(sum(latencies) / len(latencies), 2),
    }

    out_dir = _DHRUVA_ROOT / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "rag_eval.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_eval(), indent=2))
