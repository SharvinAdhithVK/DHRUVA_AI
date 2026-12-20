# DHRUVA AI — Implementation Status Audit (`P00`–`P16` Roadmap)

**Audit Date:** 2026-12-19
**Authoritative Baseline:** `docs/reference/DHRUVA_AI_Implementation_and_AWS_Deployment_Plan.pdf` (`P00`–`P08` condensed / `P00`–`P16` expanded roadmap).
*(Note: `DHRUVA_AI_Antigravity_Prompts.md` was not present in `docs/reference/`; the 21-page handbook and 3-page UC1 statement are used as the authoritative baseline.)*

## Classification Legend
- **REAL:** Implemented and tested with real components
- **MOCK:** Implemented and tested using mock fixtures
- **UNTESTED:** Implemented but not tested
- **PARTIAL:** Partially implemented
- **MISSING:** Not implemented
- **BLOCKED:** Blocked by an external prerequisite

---

## 1. Phase-by-Phase Audit (`P00`–`P16`)

| Phase | Scope | Classification | Evidence / Notes |
| :--- | :--- | :--- | :--- |
| **P00** | Reference ingestion, `AGENTS.md`, traceability, architecture, decisions | `REAL` | `AGENTS.md`, `docs/{requirements_traceability,architecture,decisions,progress}.md` |
| **P01** | MiniALM read-only audit, reuse manifest, `dev`/`test`/`demo` config, `/health/live`, `/health/ready` | `REAL` | `docs/reuse_manifest.md`, `backend/app/core/{config,security,budget_ledger}.py`, `backend/app/main.py` |
| **P02** | PostgreSQL-authoritative release/version/fact/conflict/revocation/audit schema + Alembic `0001`–`0002` | `REAL` *(SQLite dev/test; Postgres Docker-ready)* | `backend/app/db/models.py`, `backend/alembic/versions/{0001,0002}_*.py`, `test_thin_slice.py` |
| **P03** | Plane 2 ingestion: `approved_scope.yaml`, SSRF/DNS guard, recursive/gzip/loop sitemap, HTML/PyMuPDF extractors, ~500-tok chunker, CSV summary | `MOCK` *(synthetic fixtures pass; live AU Bank crawl `BLOCKED` by Cloudflare 403)* | `backend/app/ingestion/*`, `configs/approved_scope.yaml`, `test_ingestion_p03.py` |
| **P04** | 12h scheduler, candidate index builder, conflict quarantine, atomic pointer, rollback + global revocation, backup/restore | `REAL` *(SQLite/Chroma/BM25 local; S3 stubbed)* | `backend/app/releases/{manager,scheduler,backup}.py`, `test_releases_p03b.py` |
| **P05** | CPU-optimized Hybrid RAG (`BGE-M3` + `BM25` + `RRF k=60` + `bge-reranker-v2-m3`), lazy singletons, persistent embedding cache, query planner | `REAL` *(30-page synthetic fixture benchmarked with real `BAAI/bge-m3` + `bge-reranker-v2-m3`; `HF_HOME` cached in `data/hf_cache`)* | `backend/app/providers/model_registry.py`, `backend/app/retrieval/{hybrid_rag,planner}.py`, `evaluation/results/pilot_cpu_metrics.json` |
| **P06** | Provider-independent LLM (`qwen2.5:3b` via Ollama), tool-less structured claim adapter, Banking Trust Gate, output privacy scan | `REAL` *(Ollama `qwen2.5:3b` 3/3 structured JSON verified; trust gate tested)* | `backend/app/providers/llm_structured.py`, `backend/app/trust/verifier.py`, `scripts/benchmark_local_llm.py`, `test_trust_gate.py`, `test_provider_abstraction.py` |
| **P07** | Policy guard (PII/credential/injection block), official route registry, opaque anonymous sessions, rate limiter | `REAL` | `backend/app/policy/guard.py`, `backend/app/api/session.py`, `backend/app/core/rate_limit.py`, `test_injection_pii.py` |
| **P08** | Multilingual voice transcription (`POST /api/v1/voice/transcribe`), editable transcript | `MOCK` *(endpoint + MIME/size validation tested with mock ASR; live Whisper mic E2E pending)* | `backend/app/api/voice.py`, `backend/app/services/asr_service.py`, `test_voice_admin_p06.py` |
| **P09** | Customer Search/Chat/Voice Widget + `/host-demo.html` sandboxed iframe | `UNTESTED` *(Vite build passes; Playwright browser E2E `NOT RUN`)* | `frontend/src/pages/WidgetDiscovery.jsx`, `frontend/public/host-demo.html`, `frontend/src/api/dhruvaClient.js` |
| **P10** | Admin RBAC API + Admin Dashboard UI (coverage, conflicts, refresh, rollback) | `PARTIAL` *(API RBAC tested; `AdminDashboardPage.jsx` built, browser E2E `NOT RUN`)* | `backend/app/api/admin.py`, `frontend/src/pages/AdminDashboardPage.jsx`, `test_voice_admin_p06.py` |
| **P11** | Authorized AU Bank 30-page pilot & full corpus ingestion | `PARTIAL` *(30-doc retail PDF scope curated; 13 PDFs acquired -> 11 genuine PDFs / 194 chunks indexed in `rel_au_20261219_181553_57db4f`; 2 failed extraction; HTML pages `403` Cloudflare)* | `docs/retail_pdf_selection_report.md`, `data/dev/release_bundle.json`, `evaluation/results/real_au_11pdf_eval.json` |
| **P12** | 300-case EN/HI/Hinglish benchmark, 5-variant ablation, human review | `PARTIAL` *(8/8 real-content 11-PDF Playwright E2E passed + stage-wise CPU profile recorded; 300-case benchmark & 5-variant ablation `NOT RUN`)* | `evaluation/results/real_au_11pdf_eval.json`, `evaluation/results/stage_latency_profile.json` |
| **P13–P14** | 10-user Locust concurrency test, Alternative B worker & Docker Compose verification | `PARTIAL` *(Alternative B worker + async job polling implemented & tested; 36 backend `pytest` pass; `vite build` clean; Docker Compose & 10-user Locust `NOT RUN`)* | `backend/app/api/{worker,discovery}.py`, `scripts/run_local_worker.py`, `backend/tests/test_worker_alt_b.py` |
| **P15–P16** | AWS Deployment (`$70` ceiling / `$30` reserve) & Final Submission Package | `BLOCKED` | Direct phase only; awaiting organizer AWS sandbox & explicit provisioning approval |


---

## P13-V-FINAL06 Release Freeze Status (2026-12-20)
- **Backend Regressions:** `39 passed, 1 warning in 9.92s` (`pytest -q`).
- **Frontend Production Build:** `vite build` in `3.10s` (`index-De9A8JB1.js` `301,248 bytes`, `index-B_hBf9-_.css` `50,831 bytes`, zero secrets).
- **Render Lightweight Startup:** Verified `app.main` with `MODEL_PROVIDER=remote_worker` imports zero heavy ML modules (`heavy_loaded: []`).
- **Adaptive RAG & PERF03/PERF04/EVAL05:** Warm p50 reduced `42.63 s -> 24.25 s` (`-43.1%`); 16-case genuine AU Bank eval `8/8` answerable (`100%`), `7/7` Recall@5/10, `27/27` citations, `0/9` unsupported claims.


---

## Final Targeted Audit Status (2026-12-20)
- **Active Config:** `MODEL_PROVIDER=approved_azure_openai` (`gpt-4.1-mini`), `RERANK_BACKEND=onnx_int8`, `CPU_NUM_THREADS=8`.
- **Corpus:** `rel_au_20261219_181553_57db4f` (`11` genuine primary PDFs, `194` chunks, expires `2026-12-20T18:15:53Z`; `706` Category B URLs & `724` high-risk research statements excluded).
- **FAQ Candidates:** `11` primary-grounded candidates in `docs/faq_human_review.md` awaiting human approval (`review_verdict: pending`).
