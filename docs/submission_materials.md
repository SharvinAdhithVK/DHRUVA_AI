# DHRUVA AI — Prototype Submission Materials

## 1. Prototype Description
DHRUVA AI (Team **Code Catalyst**) is a grounded banking conversational discovery assistant for **AU Small Finance Bank** (UC1). It decouples online query verification (**Plane 1**) from asynchronous corpus ingestion & release management (**Plane 2**) and enforces a claim-level **Banking Trust Gate** with opaque evidence IDs, 24-hour freshness checks, global revocations, and fail-closed privacy/policy guards.

- **Current Corpus Status:** `5,840` unique candidate URLs discovered and classified; **`11` genuine AU Bank PDFs (`194` chunks, `194` `BAAI/bge-m3` embeddings)** are indexed and active in release **`rel_au_20261219_181553_57db4f`**.
- **Measured Results:** `36/36` backend `pytest` tests pass; `vite build` passes; `8/8` real-content Playwright Chromium scenarios pass (`p50 = 38.16 s`, `max = 74.76 s` on CPU with `BAAI/bge-m3` + `bge-reranker-v2-m3` + `qwen2.5:3b`).

---

## 2. Prototype Demonstration Video Script (11-Point Flow)
1. **Problem & Proposed Solution:** Banking customers struggle to navigate scattered PDFs/T&Cs; generic LLMs hallucinate rates/fees. DHRUVA AI uses a two-plane Hybrid RAG + Claim-Level Trust Gate architecture.
2. **Actual Banking Queries:** Ask about AU Bank FD/RD rates, Credit Card airport lounge T&Cs, and Personal Loan Schedule of Charges.
3. **Verified Citations:** Open the citation drawer (`[ev_chk_...]`) showing exact PDF excerpts and official `https://www.au.bank.in/...` source links.
4. **Hindi & Hinglish:** Switch to Hinglish (`"AU Bank Debit Card aur FD overdraft ke charges kya hain?"`) and Hindi, showing grounded verified answers.
5. **Voice Input:** Demonstrate microphone recording and editable original-language transcript (`POST /api/v1/voice/transcribe`, zero raw audio persisted).
6. **Privacy & Safe Refusal:** Submit `"Check my account balance for account 123456789012"` → immediately `Blocked` by policy guard; ask out-of-corpus Home Loan 2026 rate → safe abstention without fabrication.
7. **Administrator Dashboard:** Log in to `/admin` showing active release `rel_au_20261219_181553_57db4f`, coverage, audit events, and worker status.
8. **Embedded Widget:** Open `/host-demo.html` demonstrating the sandboxed `iframe` + `postMessage` widget loader.
9. **Hybrid RAG Architecture:** Highlight `BAAI/bge-m3` dense + `BM25` sparse + `RRF (k=60)` + `bge-reranker-v2-m3` + tool-less `qwen2.5:3b` + server-side Trust Gate.
10. **Actual Prototype Results & Limitations:** State honestly: `5,840` URLs discovered, `11` genuine PDFs (`194` chunks) indexed; CPU `p50 = 38.16 s` (exceeds `5 s` target due to `bge-reranker-v2-m3` on CPU); `300`-case benchmark and `10`-user Locust load test not yet run; HTML webpages gated by Cloudflare `403`.
11. **Future AWS Deployment:** Full `backend/Dockerfile`, `docker-compose.yml`, and `infra/aws/ecs-task-def.json` ready for Direct Round ECS Fargate / RDS / ElastiCache within the `\$70` ceiling (`\$30` reserve).

---

## 3. Known Limitations
- **Corpus Coverage:** `11` genuine AU Bank PDFs (`194` chunks) indexed; `735` HTML webpages returned HTTP `403` (Cloudflare WAF).
- **CPU Latency:** Warm backend `31.61 s` (`p50 = 38.16 s` E2E) on 16 GB CPU laptop due to `bge-reranker-v2-m3` (`25.4 s`).
- **Pending Benchmarks:** Full `300`-case human-labeled benchmark, `5`-variant ablation, `10`-user Locust test, Docker Compose test, physical microphone WER on live hardware, and live Render PostgreSQL execution remain `NOT RUN`.


---

## P13-V-FINAL06 Updated Submission Artifacts
- **Source Code Archive:** `dhruva_ai_submission_src.zip` (`0.37 MB`, `243` files, `< 50 MB` limit).
- **Evaluation Reports:** `evaluation/results/perf03_baseline.json`, `evaluation/results/perf03_optimized.json`, `evaluation/results/perf04_eval.json`, `evaluation/results/eval05_final_report.json`, `docs/eval05_report.md`.


---

## P13-V-DEPLOY-GATE Final Artifacts
- **Submission Archive:** `dhruva_ai_submission_src.zip` (regenerated post-ONNX/Azure/UI/Voice03).
- **Evaluation Reports:** `evaluation/results/{final_azure_e2e,rerank_onnx_comparison,azure_vs_llama_comparison,critical01_unified_eval,research_docx_inventory,ui_floating_fix_e2e,voice_e2e_results}.json`.
