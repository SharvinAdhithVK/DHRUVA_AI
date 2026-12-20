# DHRUVA AI — Engineering Progress Tracker

**Team:** Code Catalyst (Sharvin Adhith V K, Vijay Syam B K)
**Current Gate:** `P13-V` Curated 11-PDF Genuine AU Bank Release Active (`rel_au_20261219_181553_57db4f`, 194 chunks), Stage-Wise Profiled (`31.6 s` warm / `38.16 s` E2E p50), Async Job Polling (`POST/GET /api/v1/discovery/jobs`), `8/8` Real-Content Playwright E2E Passed, `36 passed` (`pytest`) — **Ready for Deployment Approval**

---

## 1. Phase Roadmap & Order

| Phase | Scope | Status | Owner | Evidence / Notes |
| :--- | :--- | :--- | :--- | :--- |
| **P00** | Reference ingestion (`DHRUVA_AI(1).pdf`, UC1, Handbook, `project_report.md`), `AGENTS.md`, traceability matrix, architecture, decisions, progress baseline | `PASS` | Lead Engineer | `AGENTS.md`, `docs/requirements_traceability.md`, `docs/architecture.md`, `docs/decisions.md`, `docs/progress.md` |
| **P01** | Read-only audit of `E:/MiniALM/{backend,frontend,JARVIS}`, reuse manifest, `dev`/`test`/`demo` config isolation, ports `8001`/`5174`, `/health/live` & `/health/ready` | `PASS` | Lead Architect | `docs/reuse_manifest.md`, `.env.example`, `docker-compose.yml`, `backend/app/core/{config,security,budget_ledger}.py`, `backend/app/main.py` |
| **P02** | PostgreSQL-authoritative release/trust/audit schema + Alembic `0001_initial_dhruva`, policy guard, trust gate, public opaque sessions, synthetic `TEST` thin slice | `PASS` | Lead Architect | `backend/app/db/models.py`, `backend/alembic/versions/0001_initial_dhruva_schema.py`, `backend/tests/{test_trust_gate,test_injection_pii,test_thin_slice}.py` |
| **P03** | Plane 2 Ingestion: `approved_scope.yaml`, SSRF/DNS-rebinding guard, recursive/gzip/loop sitemap parser, HTML/PyMuPDF extractors, ~500-tok/75-overlap chunker, dedup, CSV summary | `PASS` *(synthetic fixtures; live crawl awaiting organizer scope)* | Vijay / Sharvin | `configs/approved_scope.yaml`, `docs/ingestion_scope_guide.md`, `backend/app/ingestion/*`, `scripts/ingest_corpus.py`, `backend/tests/test_ingestion_p03.py` (`7 passed`, `ruff` clean) |
| **P04** | Plane 1 Hybrid RAG: BGE-M3 dense + BM25 (EN/HI/Hinglish) + RRF (`k=60`) + BGE reranker + lazy singletons, bounded batches, CPU thread limits, incremental embedding cache, query planner & pilot benchmark | `PASS` *(mock-mode verified; real BGE-M3 CPU pilot ready via `--real-models`)* | Sharvin | `backend/app/providers/model_registry.py`, `backend/app/retrieval/{hybrid_rag,planner}.py`, `scripts/pilot_benchmark.py`, `backend/tests/test_hybrid_rag_p04.py` (`11 passed`, `ruff` clean) |
| **P05** | Banking Trust Gate & Security: tool-less structured LLM adapter, claim-level evidence ledger, deterministic + entailment verifier, official route registry, 5-layer security, budget ledger | `PASS` | Sharvin | `backend/app/providers/llm_structured.py`, `backend/app/trust/verifier.py`, `backend/app/api/discovery.py` (`12 passed`, `ruff` clean) |
| **P06** | Voice, Multilingual & Widget UI: search/chat/voice UI, editable transcript (`POST /api/v1/voice/transcribe`), `/host-demo.html` sandboxed iframe widget, admin RBAC API (`/api/v1/admin/*`) | `PASS` *(core API + widget build verified; Playwright E2E pending)* | Vijay / Sharvin | `backend/app/api/{voice,admin}.py`, `frontend/src/pages/WidgetDiscovery.jsx`, `frontend/public/host-demo.html`, `vite build` clean |
| **P07** | Evaluation & Benchmark: 300-case core EN/HI/Hinglish dataset, 5-variant ablation, human review, security/SSRF/RBAC/freshness tests, 10-user Locust load test | `PARTIAL` *(artifact runner verified on synthetic 3-case smoke; 300-case human-labeled dataset & Locust load test `NOT RUN`)* | Vijay / Sharvin | `evaluation/scripts/run_benchmark.py` -> `evaluation/results/run_20261217_052306/` |
| **P08** | AWS Deployment (Requires Explicit Approval): IaC plan, `$70` ceiling / `$30` reserve budget gates, organizer template or approved EC2 fallback, HTTPS smoke & 10-session AWS test | `NOT RUN` | Vijay / Sharvin | — |

---

## 2. Existing Pre-P00 Scaffold Status (Inspected in `DHRUVA_AI/`)
- **Present:** Initial FastAPI scaffold (`backend/app/`), React/Vite scaffold (`frontend/`), `docker-compose.yml`, `pipelines/ingest_knowledge.py`, `eval/run_rag_eval.py`, `infra/aws/`.
- **Gaps vs Handbook/Proposal (to be resolved in P01–P06):**
  - Current `backend/` uses basic `User`/`ChatSession`/`ChatMessage` models rather than the full release/version/revocation/conflict PostgreSQL schema (`HB` §07).
  - Current `hybrid_retriever.py` uses Azure/hash embeddings without BGE-M3 + cross-encoder reranker (`HB` §08).
  - Current `llm_service.py` lacks the structured claim schema, evidence ledger, deterministic/entailment trust gate, and official route registry (`HB` §09).
  - Current `auth.py` uses public user registration/login rather than opaque anonymous scoped public sessions + separate admin RBAC (`HB` §10).
  - Current `frontend/` lacks search-bar mode, `/host-demo.html` iframe widget, editable voice transcript flow, and admin coverage/conflict/rollback dashboard (`HB` §10–12).


---

## P13-V-PERF03 & P13-V-PERF04 Update (2026-12-20)
- **PERF03 (CPU Optimization):** Reduced warm p50 from `42.63 s` to `24.25 s` (`-43.1%`) via `CrossEncoder(max_length=512)`, `torch.inference_mode()`, candidate deduplication, query cache bypass, `ASRService` lock, `CPU_NUM_THREADS=8`, and tightened Ollama options.
- **PERF04 (Adaptive Low-Latency RAG):** Implemented `backend/app/retrieval/router.py`, release-versioned cache revalidation (`revalidate_cached_response`), `MAX_PENDING_WORKER_JOBS=2` admission control, `/discovery/jobs/{job_id}/cancel`, and truthful backend progress stages in `dhruvaClient.ts` / `ChatAssistantPanel.tsx`.
- **Verification:** `pytest -q` (`39 passed, 1 warning in 12.16s`), `npm run build` (`vite build` in `3.11s`), and controlled evaluation (`evaluation/results/perf04_eval.json`).
- **P13-V-EVAL05 (Final Evaluation & Requirements Audit):** Completed 16-case genuine AU Bank evaluation (`8/8` answerable, `7/7` Recall@5/10, `27/27` citations, `0/9` unsupported claims), 1/5/10-session ASGI mock scalability (`30/30` ok, `p95=472.93 ms`), `39` passing `pytest` tests, `vite build` (`301.24 kB` JS, zero secrets), and full scenario audit in `docs/eval05_report.md`.
