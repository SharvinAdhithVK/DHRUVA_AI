# DHRUVA AI — Morning Deployment Checklist (Alternative B: Vercel + Render + Local Worker)

> **Important:** Live PostgreSQL validation on Render remains `NOT RUN` until deployed. Use placeholders only; never commit secrets.

---

## 1. GitHub Repository (From `E:\DHRUVA_AI`)
```powershell
Set-Location E:\DHRUVA_AI
git status --short
git add .
git commit -m "DHRUVA AI P13-V freeze: Alternative B worker, 11-PDF AU Bank release, async polling"
git remote add origin https://github.com/<your-org-or-user>/<your-repo>.git
git branch -M main
git push -u origin main
```

## 2. Render PostgreSQL (`dhruva-ai-db`)
- Create **Render Free PostgreSQL** (`dhruva-ai-db`, 1 GB SSD).
- Copy the **Internal Database URL** and replace scheme `postgres://` or `postgresql://` with **`postgresql+asyncpg://`**.

## 3. Render FastAPI Docker Deployment (`dhruva-ai-api`)
- Connect GitHub repo → **Web Service (Free, Docker)**.
- **Root Directory:** `backend`
- **Dockerfile Path:** `./Dockerfile.render`
- **Start Command:** `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`
- **Health Check Path:** `/health/live`
- **Environment Variables (Placeholders Only):**
  - `APP_ENV=demo`
  - `HACKATHON_PHASE=virtual`
  - `SECRET_KEY=<generate-strong-64-char-random-secret>`
  - `DATABASE_URL=postgresql+asyncpg://<user>:<password>@<host>/<db>`
  - `MODEL_PROVIDER=remote_worker`
  - `MODEL_ID=qwen2.5:3b`
  - `WORKER_API_KEY=<generate-strong-64-char-worker-key>`
  - `BOOTSTRAP_ADMIN_USERNAME=<chosen-admin-username>`
  - `BOOTSTRAP_ADMIN_PASSWORD=<strong-password-min-12-chars>`
  - `BOOTSTRAP_ADMIN_ROLE=release-admin`
  - `ALLOWED_HOST_ORIGINS=["https://<your-vercel-app>.vercel.app"]`
  - `CORS_ORIGINS=["https://<your-vercel-app>.vercel.app"]`
  - `REDIS_ENABLED=false`
  - `DAILY_MODEL_BUDGET_USD=5.00`

## 4. One-Time Administrator Bootstrap & Cleanup (No Render Shell Required)
- On first Render boot, `alembic upgrade head` runs `0001`–`0003`, and `app.main` creates the single `release-admin` user when `admin_user` is empty.
- Immediately after verifying `POST https://<your-render-url>/api/v1/admin/login` succeeds, **remove `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD`** from Render Environment Variables and redeploy/save.

## 5. Real Release Synchronization & Activation
- Log in as `release-admin` to get `<ADMIN_JWT>`, then push `E:\DHRUVA_AI\data\dev\release_bundle.json` (`rel_au_20261219_181553_57db4f`) to Render PostgreSQL:
  - `POST https://<your-render-url>/api/v1/admin/releases/sync` with `{"bundle": <release_bundle.json>, "activate": true}` and header `Authorization: Bearer <ADMIN_JWT>`.
- *(Freshness note: `rel_au_20261219_181553_57db4f` expires at `2026-12-20T18:15:53Z` — run an authorized refresh via `download_au_bank_documents.py` + `ingest_offline_corpus.py` before then.)*

## 6. Vercel Frontend Deployment
- Import GitHub repo in Vercel:
  - **Root Directory:** `frontend`
  - **Build Command:** `npm run build`
  - **Output Directory:** `dist`
  - **Environment Variable (Public Only):** `VITE_API_URL=https://<your-render-url>`

## 7. CORS & Widget Origin Verification
- Confirm `ALLOWED_HOST_ORIGINS` and `CORS_ORIGINS` on Render match the exact `https://<your-vercel-app>.vercel.app` origin (no trailing slash).

## 8. Local Worker Credentials & Startup (Laptop)
- In local `E:\DHRUVA_AI\.env` (never in CLI flags):
  - `DHRUVA_CONTROL_PLANE_URL=https://<your-render-url>`
  - `WORKER_API_KEY=<same-worker-key-as-render>`
- Start worker from `E:\DHRUVA_AI`:
  - `.\backend\.venv\Scripts\python.exe scripts\run_local_worker.py`

## 9–11. Hosted Verification & Reviewer Availability
- `GET https://<your-render-url>/health/live` → `200`
- `GET https://<your-render-url>/health/ready` → `200` (`active_release: rel_au_20261219_181553_57db4f`)
- Test real query on `https://<your-vercel-app>.vercel.app` and `/host-demo.html` while local worker is online; verify safe `unavailable` fail-closed response when worker is stopped.


---

## P13-V-FINAL06 Release Checkpoint & Recovery Plan
- **Frozen Release ID:** `rel_au_20261219_181553_57db4f` (11 PDFs, 194 chunks; `data/dev/release_bundle.json` SHA256 prefix `8a105921eb7830c1`).
- **Freshness Deadline:** Re-verify or re-sync authorized sources before `2026-12-20T18:15:53Z` (24-hour freshness window). Never backdate/forge `last_checked_at`.
- **Recovery / Rollback:** If a new release fails validation, restore from `backups/` via `scripts/backup_restore.py` or reactivate `rel_au_20261219_181553_57db4f` via `/api/v1/admin/releases/{release_id}/activate` and call `cache_service.invalidate_release`.


---

## P13-V-DEPLOY-GATE Ready-to-Deploy Summary (2026-12-20)
- Verified `heavy_loaded: []` on `app.main` (`remote_worker`), `44` passing `pytest` tests, `vite build` (`3.54 s`), `release_bundle.json` SHA256 `8a105921eb7830c113a443b98b97afe0e9c9bdf4dd0f9f044fe22a0bc6e527ff`.
