"""
DHRUVA AI core orchestration pipeline:
  - Lazy singleton holding HybridRetriever and ThreadPoolExecutor
  - Coordinates Redis cache lookup, Hybrid RAG retrieval, Whisper ASR, and LLM synthesis
"""

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.services.asr_service import asr_service
from app.services.cache_service import cache_service
from app.services.llm_service import llm_service
from app.services.rag.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dhruva-worker")


class DhruvaPipeline:
    """Singleton orchestrator for DHRUVA AI text and audio RAG queries."""

    def __init__(self) -> None:
        self._retriever: HybridRetriever | None = None

    @property
    def retriever(self) -> HybridRetriever:
        if self._retriever is None:
            self._retriever = HybridRetriever()
        return self._retriever

    def initialize(self) -> None:
        _ = self.retriever
        logger.info(
            "DHRUVA pipeline initialized (chunks=%d).",
            self.retriever.collection.count(),
        )

    async def answer_text(
        self,
        query: str,
        history: list[dict[str, str]] | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        start = time.perf_counter()
        lang = language or "en"
        cache_key = cache_service.make_key("rag", lang, query.strip().lower())

        # Use cache only when no prior multi-turn history alters context
        if not history:
            cached = await cache_service.get_json(cache_key)
            if cached is not None:
                cached["cache_hit"] = True
                cached["latency_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
                return cached

        loop = asyncio.get_running_loop()

        def _run_sync() -> dict[str, Any]:
            citations = self.retriever.retrieve(query)
            answer = llm_service.generate_grounded_response(
                query=query,
                citations=citations,
                history=history,
                language=lang,
            )
            return {
                "response": answer,
                "language": lang,
                "citations": citations,
                "cache_hit": False,
            }

        result = await loop.run_in_executor(_executor, _run_sync)
        result["latency_ms"] = round((time.perf_counter() - start) * 1000.0, 2)

        if not history:
            await cache_service.set_json(cache_key, result)

        return result

    async def transcribe_and_answer(
        self,
        audio_path: str,
        history: list[dict[str, str]] | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        start = time.perf_counter()
        loop = asyncio.get_running_loop()

        asr_out = await loop.run_in_executor(
            _executor,
            lambda: asr_service.transcribe_file(audio_path, language=language),
        )
        transcription = asr_out["text"]
        detected_lang = asr_out["language"]

        if not transcription:
            return {
                "transcription": "",
                "response": "I could not detect clear speech in that audio. Please try again.",
                "language": detected_lang,
                "citations": [],
                "cache_hit": False,
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 2),
            }

        rag_out = await self.answer_text(
            query=transcription,
            history=history,
            language=detected_lang,
        )
        rag_out["transcription"] = transcription
        rag_out["latency_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
        return rag_out


dhruva_pipeline = DhruvaPipeline()
