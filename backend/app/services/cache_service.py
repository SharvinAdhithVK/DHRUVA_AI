"""
Redis cache service with graceful fallback when REDIS_ENABLED=false or Redis is unreachable.
"""

import hashlib
import json
import logging
import threading
import time
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)


class CacheService:
    """Async Redis wrapper with bounded in-process TTL fallback for release-versioned caching."""

    def __init__(self, max_local_items: int = 512) -> None:
        self._client = None
        self._local_lock = threading.Lock()
        self._local_cache: dict[str, tuple[str, float]] = {}
        self._max_local_items = max_local_items

    async def connect(self) -> None:
        if not settings.REDIS_ENABLED:
            logger.info("Redis cache disabled (REDIS_ENABLED=false).")
            return
        try:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
            )
            await self._client.ping()
            logger.info("Connected to Redis cache at %s", settings.REDIS_URL)
        except Exception as exc:
            logger.warning("Redis unavailable (%s); continuing without cache.", exc)
            self._client = None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def ping(self) -> bool:
        if self._client is None:
            return False
        try:
            return bool(await self._client.ping())
        except Exception:
            return False

    @staticmethod
    def make_key(prefix: str, *parts: str) -> str:
        raw = "|".join(parts)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        return f"dhruva:{prefix}:{digest}"

    @staticmethod
    def make_versioned_key(
        release_id: str,
        policy_version: str,
        language: str,
        model_id: str,
        normalized_query: str,
        prompt_version: str = "",
        config_version: str = "",
    ) -> str:
        """
        Release-, policy-, model-, prompt-, config-, and language-aware key.
        Never stores personal or multi-turn contextual answers.
        """
        raw = "|".join(
            [
                release_id,
                policy_version,
                language,
                model_id,
                prompt_version or settings.PROMPT_VERSION,
                config_version or f"k{settings.RAG_TOP_K}:cr{int(settings.ENABLE_CONDITIONAL_RERANK)}",
                normalized_query.strip().lower(),
            ]
        )
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        return f"dhruva:rel:{release_id}:{digest}"

    async def get_json(self, key: str) -> Any | None:
        if self._client is None:
            now = time.monotonic()
            with self._local_lock:
                item = self._local_cache.get(key)
                if item is None:
                    return None
                raw, exp = item
                if exp < now:
                    self._local_cache.pop(key, None)
                    return None
                return json.loads(raw)
        try:
            raw = await self._client.get(key)
            return json.loads(raw) if raw else None
        except Exception as exc:
            logger.debug("Cache get error: %s", exc)
            return None

    async def set_json(self, key: str, value: Any, ttl: int | None = None) -> None:
        ttl_sec = ttl or settings.CACHE_TTL_SECONDS
        payload = json.dumps(value)
        if self._client is None:
            exp = time.monotonic() + ttl_sec
            with self._local_lock:
                if len(self._local_cache) >= self._max_local_items:
                    # Evict oldest inserted key
                    oldest = next(iter(self._local_cache))
                    self._local_cache.pop(oldest, None)
                self._local_cache[key] = (payload, exp)
            return
        try:
            await self._client.set(key, payload, ex=ttl_sec)
        except Exception as exc:
            logger.debug("Cache set error: %s", exc)

    async def delete(self, key: str) -> None:
        with self._local_lock:
            self._local_cache.pop(key, None)
        if self._client is not None:
            try:
                await self._client.delete(key)
            except Exception:
                pass

    async def invalidate_release(self, release_id: str) -> None:
        """Immediately invalidate all cached entries belonging to a release."""
        prefix = f"dhruva:rel:{release_id}:"
        with self._local_lock:
            stale_keys = [k for k in self._local_cache if k.startswith(prefix)]
            for k in stale_keys:
                self._local_cache.pop(k, None)
        if self._client is not None:
            try:
                keys = [k async for k in self._client.scan_iter(match=f"{prefix}*")]
                if keys:
                    await self._client.delete(*keys)
            except Exception as exc:
                logger.debug("Cache release invalidation error: %s", exc)


cache_service = CacheService()
