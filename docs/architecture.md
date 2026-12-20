# DHRUVA AI — System Architecture (`P00` Design Baseline)

**Sources:** `docs/reference/DHRUVA_AI(1).pdf` (pp. 6–18, 29–53) and `docs/reference/DHRUVA_AI_Implementation_and_AWS_Deployment_Plan.pdf` (§§04–15).

---

## 1. Two Independent Planes

Online query serving and asynchronous knowledge maintenance are strictly decoupled (`PDF` pp. 6, 29; `HB` §04):

```text
[PLANE 1: ONLINE QUERY & TRUST GATE] (Never crawls live website)
Browser / Host Page -> Sandboxed React Widget (Search / Chat / Voice)
  -> HTTPS /api/v1 -> Policy & Privacy Filter + Scoped Anonymous Session
  -> Query Planner (EN / HI / Hinglish, product x field decomposition)
  -> Pin Active Release ID (read lease in PostgreSQL)
  -> Hybrid Retrieval (BGE-M3 dense + BM25 sparse -> RRF k=60 -> Cross-Encoder Rerank)
  -> Evidence Sufficiency Check -> Tool-less LLM Structured Claims (opaque evidence IDs only)
  -> Banking Trust Gate (deterministic numeric/unit/date/variant + entailment verifier)
  -> Pre-Reply Freshness, Revocation & Output Privacy Recheck
  -> Verified JSON Response (verified | partial | clarify | unable_to_verify | official_route | blocked | unavailable)

[PLANE 2: ASYNCHRONOUS INGESTION, REFRESH & RELEASE]
Approved Sitemap / Authorized Corpus -> SSRF-Safe Crawl Worker (HTML / PDF)
  -> Normalize, Dedup & Chunk (~500 tokens, 75 overlap) -> Extract Metadata & Facts
  -> Build Candidate Release Index (isolated from Active Release)
  -> Automated Validation (checksums, coverage, dims, conflicts, retrieval smoke)
  -> Reviewer Inspection & Conflict Resolution -> Release-Admin Atomic Pointer Swap
  ^ 12h Scheduler / Admin Manual Refresh / Global Revocation / Audit Log
```

---

## 2. Persistent Release State & Authority (`HB` §07)
- **PostgreSQL** is the system of record for:
  - `source_scope` & `url_inventory` (canonical URL, approval status, ETag, `last_successful_check`, failure reason)
  - `document_version` & `chunk` (content hash, raw artifact pointer, section/PDF page, effective dates, parser version)
  - `banking_fact` & `conflict` (product/variant, normalized value/unit/periodicity, effective interval, review verdict)
  - `release`, `release_members`, `active_release` (atomic pointer + generation), and `revocation` (global revocation independent of rollback)
  - `refresh_job`, `audit_event`, `admin_user` / `role`, `gap_aggregate`, `eval_run`
- **ChromaDB & BM25** are derived, replaceable release indexes. Multiple processes never write directly to one SQLite-backed Chroma directory; candidate indexes are built apart and swapped atomically via `active_release`.
- **Freshness Fail-Closed:** Failed fetches never update `last_successful_check`. Evidence >24h stale, expired by effective date, or globally revoked is withheld before and after retrieval.

---

## 3. Environment Separation (`dev` / `test` / `demo`)
| Aspect | `dev` | `test` | `demo` |
| :--- | :--- | :--- | :--- |
| Purpose | Local feature work | Automated `pytest` / CI | Live judging / AWS prototype |
| DB / Redis / Chroma | Dedicated `dhruva_dev` DB, Redis DB 0, `./data/dev` | Ephemeral temp SQLite/Chroma (`REDIS_ENABLED=false`) | Dedicated `dhruva_demo` DB, Redis namespace, S3/EBS |
| Corpus | Small approved slice or `TEST`-labeled fixtures | Synthetic `TEST` fixtures only | **Authorized public AU Bank release only** (`TEST` blocked) |
| Model Provider | Mock or budgeted dev key | Mocked provider only | Approved Bedrock / ChatGPT API only (mock blocked) |

---

## 4. Scope, Role Checks & Budget Gates
- **Public Customer Session:** Opaque random server-derived token in browser memory (no bank login, no `localStorage` JWT, no personal PII).
- **Admin RBAC (`HB` §12):** Separate `admin_user` accounts with server-side per-action enforcement:
  - `viewer`: read-only coverage & gap metrics
  - `operator`: trigger scoped refresh jobs, inspect crawl status
  - `reviewer`: inspect passages, resolve/flag conflicts
  - `release-admin`: approve, activate, and rollback releases/configs
- **Budget Gates (`HB` §09, §14–15):**
  - Application-level `DAILY_MODEL_BUDGET_USD` ledger with atomic reservations, per-IP/session quotas, and `MAX_CONCURRENT_LLM` semaphore.
  - AWS credit plan: `$70` planned ceiling + `$30` protected reserve (`$100` total); budget/quota exhaustion fails closed with `unavailable`.

---

## 5. Module Dependency Graph (Target Architecture)

```text
frontend/src/{widget,search,chat,voice,admin,api}
        │  (HTTPS JSON /api/v1/* + postMessage)
        ▼
backend/app/api/ (public routers, admin routers, health)
        │
        ├──▶ policy/ (input sanitizer, PII/credential block, intent/scope router)
        ├──▶ core/ (config, db, security/RBAC, session, budget_ledger)
        │
        ├──▶ retrieval/ (planner -> release_lease -> dense_bge_m3 + bm25 -> rrf -> rerank)
        │       └──▶ providers/ (embeddings, reranker, asr_whisper, llm_structured)
        │       └──▶ trust/ (claim_ledger, numeric_verifier, entailment, route_registry, output_gate)
        │
        └──▶ ingestion/ + releases/ + admin/ (independent worker & scheduler)
                ├──▶ crawl (sitemap, ssrf_guard, html_pdf_extract, chunker)
                └──▶ db/ (PostgreSQL models, Alembic migrations, audit_event)
```

- **Strict Acyclic Rule:** `trust/` never imports `ingestion/` or `api/`; `providers/` never imports `policy/` or `db/`; `retrieval/` reads pinned release state without mutating `active_release`.
- **Zero MiniALM Coupling:** No imports, `sys.path`, symlinks, or runtime file reads outside `DHRUVA_AI/`.


---

## P13-V-PERF04 Adaptive Query Routing & Caching
- **Adaptive Router (`backend/app/retrieval/router.py`):** Classifies queries into `fast_deterministic`, `standard_hybrid`, or `deep_retrieval`, preserving full `BGE-M3 + BM25 + RRF + bge-reranker-v2-m3` as default/fallback.
- **Safe Release-Versioned Cache (`CacheService` + `revalidate_cached_response`):** Keys include `release_id`, `POLICY_VERSION`, `language`, `MODEL_ID`, `PROMPT_VERSION`, config flags, and normalized standalone query; every cache hit is revalidated against active release, 24h freshness, and `Revocation` before release.
- **Queue Admission & Truthful Progress:** `MAX_PENDING_WORKER_JOBS=2` on single-CPU worker, stale pending/leased expiry cleanup, session-owned `/cancel`, and backend-reported stages (`Understanding your question` -> `Finding relevant information` -> `Checking the answer`).


---

## P13-V-DEPLOY-GATE Architecture Notes
- **Lazy Render Startup:** `chromadb` and `rank_bm25` imports in `ReleaseHybridIndex` are lazy-loaded inside `build_incremental` / `_ensure_loaded`, ensuring `app.main` (`MODEL_PROVIDER=remote_worker`) imports zero heavy ML/vector packages (`heavy_loaded: []`) on Render Free (512 MB).
- **Unified Retrieval (`evidence_selector.py`) + ONNX INT8 (`model_registry.py`):** Local backend and Alternative B worker share `ReleaseHybridIndex` (`BGE-M3 + BM25 + RRF + ONNX INT8 bge-reranker-v2-m3`) and `approved_azure_openai` (`gpt-4.1-mini`), backed by Trust Gate verification.
