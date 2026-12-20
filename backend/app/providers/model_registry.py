"""
Process-wide lazy singleton model loaders for BGE-M3 embeddings and BGE multilingual reranker.
Optimized for 16 GB RAM CPU-only machines:
  - Configurable torch thread limits (CPU_NUM_THREADS)
  - Thread-safe single-copy lazy loading (never loads duplicate copies)
  - Bounded sequential embedding batches (EMBED_BATCH_SIZE)
  - Persistent chunk-hash embedding cache to avoid re-embedding unchanged documents
"""

import hashlib
import json
import logging
import os
import threading
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)


def configure_cpu_threads() -> None:
    """Apply configured CPU thread limits to PyTorch and BLAS/OMP."""
    n = str(max(1, settings.CPU_NUM_THREADS))
    os.environ.setdefault("OMP_NUM_THREADS", n)
    os.environ.setdefault("MKL_NUM_THREADS", n)
    try:
        import torch

        torch.set_num_threads(max(1, settings.CPU_NUM_THREADS))
    except Exception:
        pass


class PersistentEmbeddingCache:
    """Disk-backed embedding cache keyed by (model_id, revision, chunk_id, text_sha256)."""

    def __init__(self, cache_dir: str | Path | None = None) -> None:
        self.cache_dir = Path(cache_dir or settings.EMBED_CACHE_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _key_path(self, text: str) -> Path:
        digest = hashlib.sha256(
            f"{settings.EMBEDDING_MODEL}|{settings.EMBEDDING_REVISION}|{text}".encode()
        ).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def get(self, text: str) -> list[float] | None:
        p = self._key_path(text)
        if not p.is_file():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def put(self, text: str, vec: list[float]) -> None:
        p = self._key_path(text)
        with self._lock:
            p.write_text(json.dumps(vec), encoding="utf-8")


class _OnnxInt8Reranker:
    """CPU-optimized ONNX Runtime INT8 wrapper matching CrossEncoder.predict()."""

    def __init__(self, model_dir: Path, num_threads: int) -> None:
        import onnxruntime as ort
        from transformers import AutoTokenizer

        onnx_path = model_dir / "model_int8.onnx"
        if not onnx_path.is_file():
            raise FileNotFoundError(f"ONNX INT8 reranker not found: {onnx_path}")

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, num_threads)
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._tokenizer = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
        self._session = ort.InferenceSession(
            str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"]
        )

    def predict(self, pairs: list[tuple[str, str]], batch_size: int = 16) -> list[float]:
        import numpy as np

        scores: list[float] = []
        bs = max(1, batch_size)
        for start in range(0, len(pairs), bs):
            batch = pairs[start : start + bs]
            enc = self._tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="np",
            )
            logits = self._session.run(
                ["logits"],
                {
                    "input_ids": enc["input_ids"].astype(np.int64),
                    "attention_mask": enc["attention_mask"].astype(np.int64),
                },
            )[0]
            scores.extend(float(x) for x in np.asarray(logits).reshape(-1))
        return scores


class ModelRegistry:
    """Thread-safe singleton registry preventing duplicate model weights in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._embedder = None
        self._reranker = None

    def _get_embedder(self):
        if self._embedder is None:
            with self._lock:
                if self._embedder is None:
                    configure_cpu_threads()
                    from sentence_transformers import SentenceTransformer

                    logger.info(
                        "Loading dense embedding model %s (%s) on CPU...",
                        settings.EMBEDDING_MODEL,
                        settings.EMBEDDING_REVISION,
                    )
                    try:
                        self._embedder = SentenceTransformer(
                            settings.EMBEDDING_MODEL,
                            revision=settings.EMBEDDING_REVISION,
                            device="cpu",
                            local_files_only=True,
                        )
                    except Exception:
                        self._embedder = SentenceTransformer(
                            settings.EMBEDDING_MODEL,
                            revision=settings.EMBEDDING_REVISION,
                            device="cpu",
                        )
        return self._embedder

    def _get_reranker(self):
        target_backend = settings.RERANK_BACKEND
        if self._reranker is None or getattr(self, "_reranker_backend", None) != target_backend:
            with self._lock:
                if self._reranker is None or getattr(self, "_reranker_backend", None) != target_backend:
                    configure_cpu_threads()
                    if target_backend == "onnx_int8":
                        try:
                            onnx_dir = Path(settings.RERANK_ONNX_DIR)
                            logger.info("Loading ONNX INT8 reranker from %s...", onnx_dir)
                            self._reranker = _OnnxInt8Reranker(onnx_dir, settings.CPU_NUM_THREADS)
                            self._reranker_backend = "onnx_int8"
                            return self._reranker
                        except Exception as exc:
                            logger.warning("ONNX INT8 reranker load failed (%s); falling back to PyTorch.", exc)

                    from sentence_transformers import CrossEncoder

                    logger.info(
                        "Loading reranker model %s on CPU...",
                        settings.RERANK_MODEL,
                    )
                    try:
                        self._reranker = CrossEncoder(
                            settings.RERANK_MODEL,
                            device="cpu",
                            max_length=512,
                            local_files_only=True,
                        )
                    except Exception:
                        self._reranker = CrossEncoder(
                            settings.RERANK_MODEL,
                            device="cpu",
                            max_length=512,
                        )
                    self._reranker_backend = "pytorch"
        return self._reranker

    @staticmethod
    def _mock_embed(text: str, dim: int = 384) -> list[float]:
        vec = [0.0] * dim
        for tok in text.lower().split():
            h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest(), 16)
            vec[h % dim] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def embed_texts(
        self,
        texts: list[str],
        cache: PersistentEmbeddingCache | None = None,
        use_real_model: bool | None = None,
        use_cache: bool = True,
    ) -> tuple[list[list[float]], int]:
        """
        Embed *texts* using optional persistent cache + bounded sequential batches.
        Returns (vectors, cache_hits).
        """
        if not texts:
            return [], 0

        real = (
            use_real_model
            if use_real_model is not None
            else (settings.MODEL_PROVIDER != "mock")
        )
        emb_cache = (cache or PersistentEmbeddingCache()) if use_cache else None

        results: list[list[float] | None] = [None] * len(texts)
        missing_indices: list[int] = []
        cache_hits = 0

        for idx, txt in enumerate(texts):
            cached = emb_cache.get(txt) if emb_cache is not None else None
            if cached is not None:
                results[idx] = cached
                cache_hits += 1
            else:
                missing_indices.append(idx)

        if missing_indices:
            batch_size = max(1, settings.EMBED_BATCH_SIZE)
            if not real:
                for i in missing_indices:
                    vec = self._mock_embed(texts[i])
                    if emb_cache is not None:
                        emb_cache.put(texts[i], vec)
                    results[i] = vec
            else:
                import torch

                model = self._get_embedder()
                with self._lock, torch.inference_mode():  # Sequential inference on CPU to bound peak RAM
                    for start in range(0, len(missing_indices), batch_size):
                        batch_idxs = missing_indices[start : start + batch_size]
                        batch_texts = [texts[i] for i in batch_idxs]
                        encoded = model.encode(
                            batch_texts,
                            batch_size=batch_size,
                            normalize_embeddings=True,
                            show_progress_bar=False,
                        )
                        for idx, raw_vec in zip(batch_idxs, encoded, strict=True):
                            vec = [float(x) for x in raw_vec.tolist()]
                            if emb_cache is not None:
                                emb_cache.put(texts[idx], vec)
                            results[idx] = vec

        return [v for v in results if v is not None], cache_hits

    def rerank(
        self,
        query: str,
        candidates: list[str],
        use_real_model: bool | None = None,
    ) -> list[float]:
        """Score (query, candidate) pairs sequentially using BGE reranker (or lexical overlap in mock)."""
        if not candidates:
            return []
        real = (
            use_real_model
            if use_real_model is not None
            else (settings.MODEL_PROVIDER != "mock")
        )
        if not real:
            q_toks = set(query.lower().split())
            scores: list[float] = []
            for cand in candidates:
                c_toks = set(cand.lower().split())
                overlap = len(q_toks & c_toks) / max(1, len(q_toks))
                scores.append(float(overlap))
            return scores

        import torch

        model = self._get_reranker()
        # Deduplicate identical candidate texts before cross-encoder inference
        unique_texts: list[str] = []
        text_to_uid: dict[str, int] = {}
        cand_uids: list[int] = []
        for c in candidates:
            uid = text_to_uid.get(c)
            if uid is None:
                uid = len(unique_texts)
                text_to_uid[c] = uid
                unique_texts.append(c)
            cand_uids.append(uid)

        pairs = [(query, c) for c in unique_texts]
        with self._lock, torch.inference_mode():
            raw_scores = model.predict(pairs, batch_size=max(1, settings.EMBED_BATCH_SIZE))
        unique_scores = [float(s) for s in raw_scores]
        return [unique_scores[uid] for uid in cand_uids]


model_registry = ModelRegistry()
