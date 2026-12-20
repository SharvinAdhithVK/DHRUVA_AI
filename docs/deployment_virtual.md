# DHRUVA AI — Virtual Round Deployment Plan (Vercel + Render)

**Status:** `ALTERNATIVE B IMPLEMENTED — READY FOR MANUAL VERCEL & RENDER DEPLOYMENT (AWAITING APPROVAL)`
*(No live URLs exist yet; no AWS credits used.)*

---

## 1. Selected Deployment Architecture
- **Frontend:** **Vercel Hobby (Static React/Vite)** serving `frontend/dist`, `dhruva-loader.v1.js`, and `host-demo.html` over automatic HTTPS (required for browser microphone `MediaRecorder`).
- **Backend Control & Trust Plane:** **Render Free Web Service** (`backend/Dockerfile.render`, 512 MB RAM, 1 Uvicorn worker) + **Render Free PostgreSQL** (1 GB SSD, 30-day retention) for release pointers, revocations, admin RBAC, audit logs, and durable job state.
- **Inference Plane (Pending User Selection):**
  - **Alternative B (Recommended at \$0 cost):** An authenticated outbound local inference worker on the 16 GB laptop polls Render over HTTPS with a signed `WORKER_API_KEY`, executes `BAAI/bge-m3` + `BM25` + `RRF (k=60)` + `bge-reranker-v2-m3` + `qwen2.5:3b` + Whisper locally, and returns structured claims; Render performs final release/freshness/revocation/privacy verification. Fails closed (`unavailable`) when offline.
  - **Alternative A:** Render calls an organizer-approved hosted LLM/embedding/reranking API directly (if credentials are supplied).

## 2. Actual Infrastructure & Provider Configuration
- **Render Blueprint:** `render.yaml` (`dhruva-ai-api` using `backend/Dockerfile.render` + `backend/requirements.render.txt`, `dhruva-ai-db` PostgreSQL).
- **Vercel Config:** `frontend/vercel.json` (`npm run build` -> `dist/`, SPA rewrites, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: frame-ancestors 'self'`).
- **Why `Dockerfile.render` excludes PyTorch/Transformers:** Measured local peak RSS of `BAAI/bge-m3` + `bge-reranker-v2-m3` is **4,417.8 MB**, which exceeds Render Free's **512 MB** RAM limit.

## 3. Estimated Hosting Costs (Virtual Round)
- **Vercel Hobby:** `\$0 / month` (100 GB bandwidth, 1M CDN requests, non-commercial).
- **Render Free Web Service + Free PostgreSQL:** `\$0 / month` (750 compute hrs/mo, 512 MB RAM, 15-min idle spin-down, ~1-min cold start, 30-day Postgres expiration).
- **AWS Credits Consumed:** `\$0.00` (`\$100` reserve preserved for Direct Round).

## 4. Actual Vercel URL
- `NOT DEPLOYED`

## 5. Actual Render URL
- `NOT DEPLOYED`

## 6. Repository URL
- `NOT PUBLISHED` (local independent Git repo at `DHRUVA_AI/` only; pending user approval).

## 7. Deployment Commands & Settings
- **Frontend (Vercel Root = `frontend`):**
  - Build Command: `npm run build`
  - Output Directory: `dist`
- **Backend (Render Root = `backend`):**
  - Dockerfile: `./Dockerfile.render`
  - Start Command: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`
  - Health Check Path: `/health/live`

## 8. Required Environment Variable Names (No Secret Values)
- **Render Backend:** `APP_ENV`, `HACKATHON_PHASE`, `SECRET_KEY`, `DATABASE_URL` (`postgresql+asyncpg://...`), `ALLOWED_HOST_ORIGINS`, `CORS_ORIGINS`, `MODEL_PROVIDER`, `MODEL_ID`, `WORKER_API_KEY`, `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_PASSWORD` (min 12 chars, one-time), `BOOTSTRAP_ADMIN_ROLE` (`release-admin`), `REDIS_ENABLED`, `REDIS_URL` (optional), `DAILY_MODEL_BUDGET_USD`.
- **Vercel Frontend (Public Only):** `VITE_API_URL` (the Render HTTPS URL). Never place DB, admin, worker, or LLM keys in `VITE_*`.

## 9. Real Hosted Test Results
- `NOT RUN` (pending deployment approval). Local ASGI/model benchmarks are recorded separately in `evaluation/results/`.

## 10. Remaining Limitations
- Render Free spins down after 15 minutes of inactivity (~1-min cold start).
- Render Free PostgreSQL expires after 30 days (must export backups via `scripts/backup_restore.py` before expiry).
- Live AU Bank corpus (`www.au.bank.in/sitemap.xml`) is currently blocked by Cloudflare `403`.
- Alternative B depends on the local laptop worker being online; when offline, queries fail closed (`unavailable`).

## 11. Reviewer Access & Render Free One-Time Bootstrap
- Public discovery requires no login (`/` and `/host-demo.html`).
- Render Free has no interactive dashboard shell. Set `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` (min 12 chars) in Render Environment Variables for the first boot; `app.main` creates the single `release-admin` user only when `admin_user` is empty, then remove those two env vars after first boot.
- Sync an approved local release bundle to Render PostgreSQL via `POST /api/v1/admin/releases/sync` (using the `release-admin` JWT) or `scripts/sync_release.py` (never rely on Render's ephemeral disk).

## 12. Local-Worker Startup Instructions (Alternative B Approved)
- Configure `DHRUVA_CONTROL_PLANE_URL=https://<your-render-service>.onrender.com` and `WORKER_API_KEY=<same-secret-as-render>` in your local environment or `.env` (never pass secrets as CLI arguments).
- Start the local worker from `E:/DHRUVA_AI`:
  `.\backend\.venv\Scripts\python.exe scripts\run_local_worker.py`
- On startup, the worker pre-warms `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3` from `data/hf_cache`, registers with Render (`POST /api/v1/worker/register`), sends periodic heartbeats, and polls `POST /api/v1/worker/jobs/claim`. If offline, Render fails closed (`unavailable`).

## 13. Future AWS Migration Approach (Direct Round)
- Full `backend/Dockerfile`, `docker-compose.yml`, and `infra/aws/ecs-task-def.json` remain intact.
- Switch `HACKATHON_PHASE=direct`, `MODEL_PROVIDER=approved_bedrock` (or `approved_chatgpt`), point `DATABASE_URL` to RDS PostgreSQL and `REDIS_URL` to ElastiCache, and deploy the full container on ECS Fargate or approved EC2 within the `\$70` ceiling.


---

## P13-V-FINAL06 Verification Summary
- Verified `app.main` (`MODEL_PROVIDER=remote_worker`) loads zero heavy ML libraries (`torch`, `sentence_transformers`, `whisper`, `chromadb`).
- Verified `VITE_API_URL`, CORS, CSP, `/host-demo.html` widget isolation, and `MAX_PENDING_WORKER_JOBS=2` bounded admission.
- `dhruva_ai_submission_src.zip` regenerated (`383,009 bytes` / `0.37 MB`, `243` files).


---

## P13-V-DEPLOY-GATE Render & Vercel Checklist
- **Render Web Service (`backend/Dockerfile.render`):** `heavy_loaded: []` verified. Required env vars: `APP_ENV=demo`, `MODEL_PROVIDER=remote_worker`, `DATABASE_URL`, `SECRET_KEY`, `WORKER_API_KEY`, `ALLOWED_HOST_ORIGINS`, `BOOTSTRAP_ADMIN_USERNAME`, `BOOTSTRAP_ADMIN_PASSWORD` (remove bootstrap vars after first startup).
- **Vercel Frontend (`frontend/`):** Build `npm run build` (`306.19 kB` JS, `52.59 kB` CSS). Required env var: `VITE_API_URL=<YOUR_RENDER_URL>`. Zero Azure/worker secrets in frontend.
- **Rollback Plan:** Set `MODEL_PROVIDER=local_openai_compat` (`llama3.2:latest`) or `RERANK_BACKEND=pytorch` in `.env` without code changes; restore DB/release from `backups/` via `scripts/backup_restore.py`.
