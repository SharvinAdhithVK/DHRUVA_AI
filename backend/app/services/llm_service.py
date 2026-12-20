"""
Azure OpenAI LLM and Embedding client for DHRUVA AI.
Adapted from MiniALM's _azure_client.py and embedding_client.py without JARVIS persona.
"""

import hashlib
import logging
from functools import lru_cache

from openai import OpenAI

from app.core.config import settings

logger = logging.getLogger(__name__)


def _sanitize_endpoint(url: str) -> str:
    if not url:
        return url
    marker = "/openai/"
    idx = url.find(marker)
    return url[:idx] if idx != -1 else url.rstrip("/")


@lru_cache(maxsize=4)
def _cached_openai_client(api_key: str, base_url: str) -> OpenAI:
    return OpenAI(api_key=api_key, base_url=base_url)


class LLMService:
    """Grounded RAG response synthesizer + Azure OpenAI embedding wrapper."""

    @property
    def is_configured(self) -> bool:
        return bool(
            settings.AZURE_OPENAI_KEY
            and settings.AZURE_OPENAI_ENDPOINT
            and settings.AZURE_OPENAI_DEPLOYMENT
        )

    @property
    def is_embed_configured(self) -> bool:
        return bool(
            settings.AZURE_OPENAI_KEY
            and (settings.AZURE_OPENAI_EMBED_ENDPOINT or settings.AZURE_OPENAI_ENDPOINT)
            and settings.AZURE_OPENAI_EMBED_DEPLOYMENT
        )

    def _chat_client(self) -> OpenAI:
        if not self.is_configured:
            raise ValueError("Azure OpenAI chat configuration incomplete.")
        endpoint = settings.AZURE_OPENAI_ENDPOINT.rstrip("/") + "/"
        return _cached_openai_client(settings.AZURE_OPENAI_KEY, endpoint)

    def _embed_client(self) -> OpenAI:
        if not self.is_embed_configured:
            raise ValueError("Azure OpenAI embedding configuration incomplete.")
        raw = settings.AZURE_OPENAI_EMBED_ENDPOINT or settings.AZURE_OPENAI_ENDPOINT
        base = f"{_sanitize_endpoint(raw)}/openai/v1/"
        return _cached_openai_client(settings.AZURE_OPENAI_KEY, base)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """
        Generate embeddings via Azure OpenAI if configured.
        Falls back to deterministic local hash-projection (1536-dim) in offline/test mode
        when Azure credentials are not provided.
        """
        if not texts:
            return []
        if self.is_embed_configured:
            client = self._embed_client()
            resp = client.embeddings.create(
                model=settings.AZURE_OPENAI_EMBED_DEPLOYMENT,
                input=texts,
            )
            return [[float(x) for x in d.embedding] for d in resp.data]

        logger.warning("Azure embedding credentials not set; using deterministic local fallback vectors.")
        return [self._local_hash_embedding(t) for t in texts]

    @staticmethod
    def _local_hash_embedding(text: str, dim: int = 384) -> list[float]:
        """Lightweight deterministic normalized vector for offline unit tests."""
        vec = [0.0] * dim
        for token in text.lower().split():
            h = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16)
            vec[h % dim] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def generate_grounded_response(
        self,
        query: str,
        citations: list[dict],
        history: list[dict[str, str]] | None = None,
        language: str = "en",
    ) -> str:
        """Synthesize a citation-grounded answer from retrieved context."""
        context_blocks = []
        for idx, c in enumerate(citations, start=1):
            context_blocks.append(
                f"[{idx}] {c.get('title', 'Document')} ({c.get('source', 'unknown')}):\n{c.get('snippet', '')}"
            )
        context_text = "\n\n".join(context_blocks) if context_blocks else "No matching knowledge base passages found."

        if not self.is_configured:
            if citations:
                summary = " ".join(c["snippet"] for c in citations[:2])
                return f"[Offline Grounded Mode] Based on retrieved sources [1]: {summary}"
            return (
                "[Offline Mode] Azure OpenAI is not configured, and no matching documents "
                "were found in the local knowledge base for your query."
            )

        system_prompt = (
            "You are DHRUVA AI, a multilingual, citation-grounded knowledge assistant.\n"
            "Rules:\n"
            "1. Answer strictly using the provided knowledge context whenever relevant.\n"
            "2. Cite supporting sources inline using [1], [2], etc.\n"
            "3. If the context does not contain the answer, state clearly what is missing without fabricating facts.\n"
            f"4. Respond in the user's language (detected/requested: {language})."
        )

        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if history:
            messages.extend(history[-8:])
        messages.append(
            {
                "role": "user",
                "content": f"Knowledge Context:\n{context_text}\n\nUser Question: {query}",
            }
        )

        client = self._chat_client()
        resp = client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=messages,
            temperature=0.2,
            max_tokens=800,
        )
        return (resp.choices[0].message.content or "").strip()


llm_service = LLMService()
