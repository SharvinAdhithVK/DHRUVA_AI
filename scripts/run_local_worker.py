"""
DHRUVA AI — Alternative B Authenticated Outbound Local Inference Worker.

Connects outbound over HTTPS/HTTP to the Render (or local) control plane using
X-Worker-Key, claims durable discovery & voice jobs, executes local BGE-M3 + BM25
+ RRF + bge-reranker-v2-m3 + Ollama qwen2.5:3b + Whisper ASR, and submits
structured results back for final server-side Trust Gate verification.

Usage:
    python scripts/run_local_worker.py --url http://127.0.0.1:8001 --key <WORKER_API_KEY>
"""

import argparse
import logging
import os
import socket
import sys
import time
import uuid
from pathlib import Path

import httpx

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import settings
from app.providers.llm_structured import propose_structured_claims
from app.providers.model_registry import PersistentEmbeddingCache, model_registry
from app.retrieval.evidence_selector import get_cached_release_index
from app.services.asr_service import asr_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | dhruva-worker | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("dhruva.worker")


def process_discovery_job(
    job: dict,
    use_real_models: bool = True,
    llm_provider_override: str | None = None,
) -> dict:
    """Execute Hybrid RAG reranking + structured claim proposal locally."""
    payload = job["payload"]
    query = payload["query"]
    language = payload.get("language", "en")
    intent = payload.get("question_type") or payload.get("intent") or "info"
    evidence_items = payload.get("evidence_items", [])
    release_id = job["release_id"]
    route = payload.get("route", "standard_hybrid")
    top_k = 8 if route == "deep_retrieval" else settings.RAG_TOP_K
    allow_cond_rerank = route == "standard_hybrid"
    rerank_pool = 4 if route == "standard_hybrid" else 6
    evidence_limit = 6 if route == "deep_retrieval" else 4

    # If a local ReleaseHybridIndex exists for this release, rank the FULL release with BGE-M3 + BM25 + RRF + reranker
    idx = get_cached_release_index(release_id)
    if idx is not None:
        try:
            cache = PersistentEmbeddingCache(settings.EMBED_CACHE_DIR)
            hits = idx.retrieve(
                query,
                top_k=top_k,
                use_real_model=use_real_models,
                cache=cache,
                allow_conditional_rerank=allow_cond_rerank,
                rerank_pool=rerank_pool,
            )
            if hits:
                by_ev = {ev.get("evidence_id"): ev for ev in evidence_items if ev.get("evidence_id")}
                ranked_items: list[dict] = []
                seen_ev: set[str] = set()
                for h in hits:
                    if not isinstance(h, dict):
                        continue
                    cid = h.get("chunk_id") or ""
                    ev_id = f"ev_{cid}"
                    if ev_id in seen_ev:
                        continue
                    seen_ev.add(ev_id)
                    meta = h.get("metadata") or {}
                    excerpt = str(h.get("text") or "")[:450]
                    base = by_ev.get(ev_id)
                    if base:
                        ranked_items.append({**base, "excerpt": excerpt or base.get("excerpt", "")})
                    elif cid:
                        ranked_items.append({
                            "evidence_id": ev_id,
                            "source_id": meta.get("source_id", ""),
                            "statement": excerpt,
                            "excerpt": excerpt,
                            "product_variant": meta.get("title", ""),
                            "section": meta.get("section", ""),
                            "canonical_url": meta.get("canonical_url", ""),
                        })
                if ranked_items:
                    evidence_items = ranked_items
        except Exception as exc:
            logger.warning("Hybrid index lookup skipped for %s: %s", release_id, exc)

    # Temporarily ensure local LLM provider is used for structured claim generation
    prev_provider = settings.MODEL_PROVIDER
    if llm_provider_override:
        settings.MODEL_PROVIDER = llm_provider_override  # type: ignore[assignment]
    elif settings.MODEL_PROVIDER == "remote_worker":
        settings.MODEL_PROVIDER = "local_openai_compat"  # type: ignore[assignment]

    try:
        proposed = propose_structured_claims(
            query, evidence_items[:evidence_limit], language=language, intent=intent
        )
        return proposed.model_dump(mode="json")
    finally:
        settings.MODEL_PROVIDER = prev_provider  # type: ignore[assignment]


def process_voice_job(
    client: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    job: dict,
    use_mock_asr: bool = False,
) -> dict:
    """Fetch ephemeral audio bytes, transcribe via Whisper, and delete temp file immediately."""
    job_id = job["job_id"]
    payload = job["payload"]
    language = payload.get("language")

    resp = client.get(f"{base_url}/api/v1/worker/jobs/{job_id}/audio", headers=headers, timeout=15.0)
    resp.raise_for_status()
    raw = resp.content

    if use_mock_asr:
        return {"text": "TEST synthetic voice transcript", "language": language or "en"}

    tmp_dir = Path(settings.AUDIO_TMP_DIR)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{uuid.uuid4().hex}.webm"
    tmp_path.write_bytes(raw)
    try:
        return asr_service.transcribe_file(str(tmp_path), language=language)
    finally:
        if tmp_path.exists():
            os.remove(tmp_path)


def run_worker_loop(
    base_url: str,
    api_key: str,
    worker_id: str | None = None,
    poll_interval: float = 0.5,
    heartbeat_interval: float = 15.0,
    use_real_models: bool = True,
    once: bool = False,
) -> None:
    base_url = base_url.rstrip("/")
    wid = worker_id or f"worker-{socket.gethostname()}-{os.getpid()}"
    headers = {"X-Worker-Key": api_key}
    capabilities = [
        settings.EMBEDDING_MODEL,
        settings.RERANK_MODEL,
        settings.MODEL_ID,
        f"whisper-{settings.WHISPER_MODEL}",
    ]

    if use_real_models and not once:
        try:
            import psutil

            avail_gb = psutil.virtual_memory().available / (1024**3)
            if avail_gb >= 2.0:
                logger.info("Pre-warming BGE-M3, reranker, and Ollama (avail RAM: %.2f GB)...", avail_gb)
                model_registry.embed_texts(["warmup"], use_real_model=True, use_cache=False)
                model_registry.rerank("warmup", ["warmup"], use_real_model=True)
                if settings.MODEL_PROVIDER == "local_openai_compat" and settings.LLM_BASE_URL and "11434" in settings.LLM_BASE_URL:
                    base_ollama = settings.LLM_BASE_URL.split("/v1")[0].rstrip("/")
                    httpx.post(
                        f"{base_ollama}/api/generate",
                        json={"model": settings.MODEL_ID, "prompt": "", "keep_alive": "15m"},
                        timeout=10.0,
                    )
            else:
                logger.warning("Skipping pre-warm due to low available RAM (%.2f GB).", avail_gb)
        except Exception as exc:
            logger.warning("Model pre-warm skipped: %s", exc)

    with httpx.Client(timeout=30.0) as client:
        reg = client.post(
            f"{base_url}/api/v1/worker/register",
            headers=headers,
            json={"worker_id": wid, "hostname": socket.gethostname(), "capabilities": capabilities},
        )
        reg.raise_for_status()
        logger.info("Registered worker %s -> %s (%s)", wid, base_url, reg.json())
        last_hb = time.monotonic()

        while True:
            now_mono = time.monotonic()
            if now_mono - last_hb >= heartbeat_interval:
                try:
                    hb = client.post(
                        f"{base_url}/api/v1/worker/heartbeat",
                        headers=headers,
                        json={"worker_id": wid},
                    )
                    hb.raise_for_status()
                    last_hb = now_mono
                except httpx.HTTPError as exc:
                    logger.warning("Transient heartbeat error: %s", exc)
                    time.sleep(max(2.0, poll_interval * 4))
                    continue

            try:
                claim = client.post(
                    f"{base_url}/api/v1/worker/jobs/claim",
                    headers=headers,
                    json={"worker_id": wid},
                )
                if claim.status_code == 429:
                    time.sleep(max(2.0, poll_interval * 4))
                    continue
                claim.raise_for_status()
            except httpx.HTTPError as exc:
                logger.warning("Transient worker poll error: %s", exc)
                time.sleep(max(2.0, poll_interval * 4))
                continue
            job = claim.json().get("job")

            if job is None:
                if once:
                    return
                time.sleep(poll_interval)
                continue

            job_id = job["job_id"]
            job_type = job["job_type"]
            logger.info("Claimed job %s (%s, attempt=%s)", job_id, job_type, job.get("attempt"))
            try:
                if job_type == "discovery":
                    result = process_discovery_job(job, use_real_models=use_real_models)
                elif job_type == "voice_transcribe":
                    result = process_voice_job(client, base_url, headers, job)
                else:
                    raise ValueError(f"Unsupported job_type: {job_type}")

                sub = client.post(
                    f"{base_url}/api/v1/worker/jobs/{job_id}/submit",
                    headers=headers,
                    json={"worker_id": wid, "result": result},
                )
                sub.raise_for_status()
                logger.info("Submitted job %s", job_id)
            except Exception as exc:
                logger.exception("Job %s failed: %s", job_id, exc)
                try:
                    client.post(
                        f"{base_url}/api/v1/worker/jobs/{job_id}/fail",
                        headers=headers,
                        json={"worker_id": wid, "error_detail": str(exc)[:500]},
                    )
                except httpx.HTTPError:
                    pass

            if once:
                return


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Alternative B Local Inference Worker")
    parser.add_argument(
        "--url",
        default=os.environ.get("DHRUVA_CONTROL_PLANE_URL", "http://127.0.0.1:8001"),
        help="Control plane base URL (Render HTTPS or local FastAPI)",
    )
    parser.add_argument(
        "--key",
        default=os.environ.get("WORKER_API_KEY", settings.WORKER_API_KEY),
        help="Shared WORKER_API_KEY",
    )
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--no-real-models", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    if not args.key:
        raise SystemExit("WORKER_API_KEY is required (--key or WORKER_API_KEY env).")

    run_worker_loop(
        base_url=args.url,
        api_key=args.key,
        worker_id=args.worker_id,
        poll_interval=args.poll_interval,
        use_real_models=not args.no_real_models,
        once=args.once,
    )


if __name__ == "__main__":
    main()
