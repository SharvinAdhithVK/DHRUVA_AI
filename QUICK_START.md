# DHRUVA AI — Quick Start Guide

One-click Windows launchers in the project root (no hard-coded paths):

1. **First-Time Setup:** Double-click `SETUP_DHRUVA.bat` to verify Python `backend/.venv`, Node.js, `.env`, models (`BGE-M3`, `bge-reranker-v2-m3` ONNX INT8), and the active database release.
2. **Daily Local Startup:** Double-click `START_DHRUVA_LOCAL.bat` — runs Alembic migrations safely, checks release & ONNX artifacts, starts FastAPI (`127.0.0.1:8001`) + React (`127.0.0.1:5174`), waits for readiness, and opens the browser automatically.
3. **Hosted Worker Startup (Render + Vercel):** Set `RENDER_BACKEND_URL`, `VERCEL_FRONTEND_URL`, and `WORKER_API_KEY` in `.env`, then double-click `START_DHRUVA_HOSTED_WORKER.bat`.
4. **Check System Status:** Double-click `CHECK_DHRUVA_STATUS.bat` to view frontend, backend, database, active release, freshness, Azure config, and RAM status.
5. **Safe Shutdown:** Double-click `STOP_DHRUVA.bat` to stop only DHRUVA-owned PIDs recorded in `data/dev/run_pids.json` (never touches unrelated Python, Node.js, Ollama, or MiniALM processes).
