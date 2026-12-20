# DHRUVA AI — Architecture & Scope Decisions Log

All deviations from the submitted 56-page proposal (`DHRUVA_AI(1).pdf`) or handbook must be explicitly approved and recorded here.

---

### DEC-001: Strict Workspace Isolation Inside `DHRUVA_AI`
- **Decision:** All DHRUVA AI code, configs, tests, and docs live exclusively inside `DHRUVA_AI/`. Original MiniALM files, `.git`, `.env`, SQLite DBs, `memory.json`, ChromaDB stores, recordings, and model checkpoints are never accessed or modified.
- **Rationale:** Prevents credential leakage, accidental MiniALM breakage, and JARVIS persona/tool contamination (`HB` §02–03).

### DEC-002: Exclusion of MiniALM Agentic & Emotion/Scene Modules
- **Decision:** Exclude `JARVIS/tools/` (desktop automation), `PANNs` audio event classifier, `Wav2Vec2` emotion detector, `face_emotion.py`, `memory_engine.py`, `ws_chat.py` (unverified token streaming), and `pygame` TTS.
- **Rationale:** UC1 banking discovery prohibits arbitrary LLM tools, personal memory cross-talk, and unverified streaming (`PDF` pp. 12–15, `HB` §03).

### DEC-003: AWS Cost-First Equivalent (Pending Explicit Approval)
- **Status:** `PROPOSED — REQUIRES USER & SANDBOX APPROVAL BEFORE P08`
- **Decision:** Prefer organizer-supplied AWS templates if they fit within the `$70` planned ceiling (`$30` protected reserve). If ECS Fargate + managed RDS/ElastiCache exceeds budget or is restricted by sandbox permissions, request explicit approval for the single-EC2 Linux (`t3.xlarge` 16 GiB / `t3.large` 8 GiB) + EBS + S3 + CloudFront/HTTP API/internal ALB prototype equivalent (`HB` §13–14).
- **Deviation Note:** Documented explicitly as a prototype cost-first equivalent to ECS Fargate (`PDF` pp. 19, 50–51), not horizontal multi-AZ HA.

### DEC-004: CPU Embedding & Reranking Model Selection (Pending P01/P04 Parity Check)
- **Status:** `PROPOSED — VERIFY IN P01/P04`
- **Decision:** Target `BGE-M3` dense embeddings and `BGE` multilingual reranker as specified (`PDF` p. 11, `HB` §04, §08). If CPU RAM/latency on the 16 GB local host or EC2 demo host requires quantization or an approved lighter substitute, benchmark retrieval Recall@5/10 and EN/HI/Hinglish parity first and record the exact model ID and deviation here before adoption.

### DEC-005: Python Runtime Version Alignment
- **Observation:** The local environment currently has Python 3.13.6 (`backend/.venv`), whereas `HB` §04–05 recommends Python 3.11.
- **Decision:** Keep `backend/.venv` isolated; in `P01`, verify all pinned dependencies (`BGE-M3`, `FlagEmbedding`/`sentence-transformers`, `torch`, `chromadb`, `openai-whisper`, `PyMuPDF`) on the target runtime and pin the exact Python version in `Dockerfile` and `README.md`.

### DEC-006: P01 Source Audit — Selective Reuse vs Full Rebuilds
- **Observation:** Read-only inspection of `E:/MiniALM/{backend,frontend,JARVIS}` confirmed that `rag_retriever.py`, `indent_nlp.py`, `nlp_engine.py`, `ws_chat.py`, `memory_engine.py`, `tools/`, and `AuthContext.jsx` token storage conflict with DHRUVA AI's trust gate, anonymous scoped sessions, and no-streaming rules.
- **Decision:** Exclude all JARVIS persona/memory/tool/emotion/SSE-streaming modules; rebuild Hybrid RAG (`BGE-M3` + `BM25` + `RRF` + rerank), banking intent policy, claim-level trust gate, freshness/release management, and scoped session/admin RBAC from scratch; adapt only stateless infrastructure, Whisper ASR wrapper, Chroma client wrapper, `AudioWaveform.jsx`, and `MediaRecorder` UI patterns after user approval of `docs/reuse_manifest.md`.

### DEC-007: AU Bank Domain Migration & Cloudflare WAF Block on Sitemaps
- **Observation:** `https://www.au.bank.in/robots.txt` returned HTTP 200 listing `sitemap-index.xml`, `sitemap.xml`, and `blog-sitemap.xml`. However, `https://www.au.bank.in/sitemap.xml` returned HTTP 403 with a Cloudflare Turnstile/JS challenge (`challenges.cloudflare.com`).
- **Decision:** Set `www.au.bank.in` as the primary domain in `configs/approved_scope.yaml` and `configs/route_registry.json` (`aubank.in` treated as legacy). Per `AGENTS.md` anti-bot rules, **do not bypass Cloudflare**. Escalate to user/organizers for an offline corpus export or allowlisted crawler access before running the 30-page live pilot.

### DEC-008: Local LLM Selection (`qwen2.5:3b` via Ollama)
- **Observation:** `ollama list` confirmed `qwen2.5:3b` (1.9 GB), `llama3.2:latest` (2.0 GB), and `llama3:latest` (4.7 GB) are already present locally. Real benchmark via `scripts/benchmark_local_llm.py` achieved `3/3` (100%) valid `ProposedAnswer` JSON accuracy across EN, HI, and Hinglish at `8954.26 ms` p95 (cold load + inference).
- **Decision:** Adopt `qwen2.5:3b` as the virtual-phase local LLM in `.env` (`MODEL_PROVIDER=local_openai_compat`).

### DEC-009: Virtual Round Hosting Deviation (Vercel + Render Free vs AWS)
- **Status:** `APPROVED (ALTERNATIVE B)`
- **Observation:** AWS credits are reserved for the Direct Round (`\$100` untouched). Render Free Web Service provides `512 MB` RAM and ephemeral disk, whereas `BAAI/bge-m3` + `bge-reranker-v2-m3` measured `4,417.8 MB` peak RSS locally.
- **Decision:** Separate `backend/Dockerfile.render` + `backend/requirements.render.txt` (lightweight API/trust plane <512 MB, zero ML imports at startup) from full `backend/Dockerfile` (local Docker & AWS). Implemented **Alternative B** (`scripts/run_local_worker.py` + `backend/app/api/worker.py` + `backend/app/services/worker_queue.py` + Alembic `0003_worker_queue_tables`), where the 16 GB local host polls Render over HTTPS with `X-Worker-Key`, runs `BAAI/bge-m3` + `BM25` + `RRF (k=60)` + `bge-reranker-v2-m3` + `qwen2.5:3b` + Whisper locally, and Render performs final release/freshness/revocation/privacy verification. Fails closed (`unavailable`) when offline.


### DEC-010: CPU Inference Optimization & Adaptive Query Router (P13-V-PERF03 / PERF04)
- **Observation:** Baseline profiling on the 16 GB Intel i5 laptop measured `42,630.13 ms` warm p50 (`52,526.12 ms` warm max) with `BAAI/bge-reranker-v2-m3` taking `25.70–29.79 s` warm (~68–80% of total latency).
- **Decision (PERF03):** Bounded `CrossEncoder` to `max_length=512`, wrapped `encode`/`predict` in `torch.inference_mode()`, deduplicated rerank candidates, bypassed disk cache for 1-time query embeddings, added `ASRService` thread lock, and tuned Ollama `num_ctx=1536` / `max_tokens=280` with `CPU_NUM_THREADS=8`. Warm p50 dropped **43.1%** (`42.63 s -> 24.25 s`; reranker `~2.5x–2.7x` faster).
- **Decision (PERF04):** Added `backend/app/retrieval/router.py` (`fast_deterministic` for standalone greetings, policy/clarify/official routes, and unambiguous single-fact verified lookups; `standard_hybrid`; `deep_retrieval` for comparisons/follow-ups/multi-variant), release-versioned cache with DB freshness/revocation revalidation (`revalidate_cached_response`), bounded queue admission (`MAX_PENDING_WORKER_JOBS=2`), job cancellation (`POST /api/v1/discovery/jobs/{job_id}/cancel`), and truthful backend-driven progress stages. `ENABLE_CONDITIONAL_RERANK` remains `False` by default pending explicit approval.


### DEC-011: Local LLM Switch to `llama3.2:latest` & `CPU_NUM_THREADS=8`
- **Observation:** Controlled sequential comparison on identical frozen evidence from `rel_au_20261219_181553_57db4f` (`evaluation/results/ollama_model_comparison.json`) showed `llama3.2:latest` (`2.0 GB`) outperformed `qwen2.5:3b` (`1.9 GB`) on strict JSON validity (`10/10` vs `9/10`), answerable verified (`6/7` vs `5/7`), natural Hinglish, honest abstention on `savings_open`, and wall p50 latency (`24.13 s` vs `30.51 s`). `llama3:latest` (`4.7 GB`) was skipped due to `3.83 GB` available RAM.
- **Decision:** Approved by user; updated `.env` to `MODEL_ID=llama3.2:latest` and `CPU_NUM_THREADS=8` (`42` passing `pytest` tests).


### DEC-012: Final Corpus Validation, Cloudflare Revalidation Block & Frozen Evaluation Option
- **Observation:** The single Category A URL from `KNOWLEDGE03` (`Schedule-of-Charges-personal-loan.pdf`) is already indexed in `rel_au_20261219_181553_57db4f` (`11` PDFs, `194` chunks; `706` Category B URLs & `724` high-risk statements remain excluded). A polite `HEAD` revalidation check returned `HTTP 403 (cloudflare)`.
- **Decision:** Preserve fail-closed 24-hour freshness (`expires 2026-12-20T18:15:53Z`) without modifying `last_checked_at` timestamps. If live revalidation remains blocked by Cloudflare after expiry, only an **organizer-approved frozen evaluation corpus** (with explicit written organizer sign-off and clearly labeled evaluation mode) may be used—never silently disabling freshness checks in production.
