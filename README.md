# DHRUVA AI

**Team Code Catalyst** — Grounded Conversational Banking Discovery Prototype for AU Small Finance Bank (UC1).

- **Active Genuine Release:** `rel_au_20261219_181553_57db4f` (`11` genuine AU Bank PDFs, `194` chunks, `194` `BAAI/bge-m3` embeddings; `5,840` unique candidate URLs discovered).
- **Stack:** FastAPI + SQLAlchemy (SQLite dev / PostgreSQL hosted) + ChromaDB + BM25 + `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` + Ollama `qwen2.5:3b` + Whisper ASR + React/Vite/Tailwind.
- **Documentation:** [architecture.md](docs/architecture.md), [deployment_morning_checklist.md](docs/deployment_morning_checklist.md), [submission_materials.md](docs/submission_materials.md), [progress.md](docs/progress.md), [requirements_traceability.md](docs/requirements_traceability.md).

---

## Quick Start (Local Development & Reviewer Run)

1. **Prerequisites:** Python 3.11–3.13 (`backend/.venv`), Node.js 22+, Ollama (`qwen2.5:3b` pulled), `.env` copied from `.env.example`.
2. **Database & Models:**
   ```powershell
   Set-Location E:\DHRUVA_AI\backend
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```
   *(Public HuggingFace models `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3` download automatically on first run to `HF_HOME=./data/hf_cache`.)*
3. **Start Backend (Port 8001), Frontend (Port 5174), and Alternative B Worker:**
   See the 3 terminal commands in the run instructions or `docs/deployment_morning_checklist.md`.
4. **Tests:**
   ```powershell
   Set-Location E:\DHRUVA_AI\backend
   .\.venv\Scripts\python.exe -m pytest -q
   Set-Location E:\DHRUVA_AI\frontend
   npm run build
   ```


---

## Reviewer Runbook (P13-V-FINAL06 Release Freeze)
- **Active Genuine Release:** `rel_au_20261219_181553_57db4f` (11 AU Bank PDFs, 194 chunks; bundle SHA256 prefix `8a105921eb7830c1`; verified at `2026-12-19T18:15:53Z`, expires `2026-12-20T18:15:53Z`).
- **Start Local Inference Worker (Alternative B):**
  ```powershell
  Set-Location E:\DHRUVA_AI
  $env:APP_ENV="dev"; $env:CPU_NUM_THREADS="8"
  .\backend\.venv\Scripts\python.exe scripts\run_local_worker.py --url http://127.0.0.1:8001
  ```
- **Start Backend & Frontend Locally:**
  - Backend: `cd E:\DHRUVA_AI\backend; $env:APP_ENV="dev"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001`
  - Frontend: `cd E:\DHRUVA_AI\frontend; npm run dev -- --host 127.0.0.1 --port 5174`
- **Test Assistant & Embeddable Widget:**
  - Standalone Landing + Floating Chatbot: `http://127.0.0.1:5174/`
  - Sandboxed Embeddable Widget: `http://127.0.0.1:5174/host-demo.html`
  - Admin Dashboard: `http://127.0.0.1:5174/admin`
- **Submission Archive:** `dhruva_ai_submission_src.zip` (`0.37 MB`, `243` clean source/doc files; excludes `.env`, model weights, DBs, audio, `.venv`, `node_modules`).


---

## P13-V-DEPLOY-GATE Final Configuration & Worker Startup
- **Primary LLM:** `MODEL_PROVIDER=approved_azure_openai` (`AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini`, `AZURE_OPENAI_API_VERSION=2025-01-01-preview`); offline fallback: `local_openai_compat` (`llama3.2:latest`).
- **Reranker:** `RERANK_BACKEND=onnx_int8` (`BAAI/bge-reranker-v2-m3` INT8, `543.4 MB`, `2.27x` faster than PyTorch FP32; PyTorch fallback preserved).
- **Local Worker Startup (for Render + Vercel):**
  ```powershell
  Set-Location E:\DHRUVA_AI
  $env:APP_ENV="demo"; $env:CPU_NUM_THREADS="8"; $env:RERANK_BACKEND="onnx_int8"
  $env:MODEL_PROVIDER="approved_azure_openai"
  .\backend\.venv\Scripts\python.exe scripts\run_local_worker.py --url <YOUR_RENDER_URL>
  ```


---

## One-Click Windows Launchers (`QUICK_START.md`)
- `SETUP_DHRUVA.bat` — Prerequisite, `.env`, model cache, and release check.
- `START_DHRUVA_LOCAL.bat` — Starts FastAPI (`8001`), optional worker, and React (`5174`), then opens the browser.
- `START_DHRUVA_HOSTED_WORKER.bat` — Starts the authenticated outbound worker pointing to `RENDER_BACKEND_URL`.
- `CHECK_DHRUVA_STATUS.bat` — Shows live service, DB, release freshness, Azure, and RAM status.
- `STOP_DHRUVA.bat` — Safely terminates only DHRUVA-owned PIDs in `data/dev/run_pids.json`.
