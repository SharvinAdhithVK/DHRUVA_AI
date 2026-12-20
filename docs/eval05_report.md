# DHRUVA AI — P13-V-EVAL05 Final Evaluation & Requirements Audit

**Active Genuine Release:** `rel_au_20261219_181553_57db4f` (11 genuine AU Bank PDFs, 194 chunks, `is_synthetic_test=False`).  
**Scope Honesty:** Only 11 authorized AU Bank PDFs are indexed; 5,840 candidate URLs remain pending Cloudflare/organizer authorization. Full-website coverage and the 300-case benchmark are **NOT** claimed as complete.

---

## 1. Answer Quality, Grounding & Citations (30%)
Source: `evaluation/results/eval05_final_report.json` (`16` human-reviewed scenarios on `rel_au_20261219_181553_57db4f` using `BAAI/bge-m3`, `BAAI/bge-reranker-v2-m3`, `qwen2.5:3b`, `CPU_NUM_THREADS=8`):

| Metric | Measured Result | Notes |
|---|---|---|
| Answer Correctness (answerable) | **8/8 (100.0%)** | Simple, complex multi-page, comparison, charges, typo, Hinglish, Hindi Devanagari, multi-turn follow-up |
| Recall@5 / Recall@10 | **7/7** / **7/7** | Evaluated on the 7 single-turn answerable retrieval cases |
| Citation Accuracy | **27/27 (100%)** | All emitted citations resolved to `https://` AU Bank URLs & excerpts |
| Claim Citation Coverage | **9/9 (100%)** | Every verified claim carried non-empty `evidence_ids` |
| Unsupported Claims | **0/9 (0%)** | Zero unverified/invented claims released |
| False Refusals | **0/8 (0%)** | Zero answerable queries falsely refused |
| Escalation / Refusal Accuracy | **5/5 (100%)** | Suitability, incomplete process, transaction route, prompt injection, PII |
| Latency (16-case mix) | **p50 12,429.44 ms**, **p95 23,889.85 ms**, **p99 28,220.72 ms** | Exceeds `<= 5 s` p95 target on CPU |

*Honest non-answerable observations:* `guided_terminology` (`"What does AMB mean in banking?"`) returned `unavailable` (`15.34 s` LLM timeout/JSON error); `unsupported_home_loan_2026` returned `verified` (`12.43 s`) with `"AU Bank Home Loan interest rate for 2026 is not provided in given texts."` (honest abstention text, though status was `verified` instead of `unable_to_verify`).

## 2. Customer Experience & Innovation (20%)
- **UI & Responsive Redesign (`evaluation/results/ui_redesign_e2e.json`):** `PASS` on Desktop (`1280x800`), Tablet (`768x1024`), Mobile (`390x844`), welcome screen, minimize/expand/mute, no internal IDs/hashes in customer UI, human-readable source drawer, session reset, embedded widget isolation, and admin RBAC.
- **Voice Interaction (`evaluation/results/voice_e2e_results.json` & `voice_wer.json`):**
  - Browser synthetic-audio E2E: `7/7 PASS` (welcome speech once per conversation, record & cancel, auto-submit EN, mute/replay/stop, sensitive transcript blocked, embedded widget mic permission, mic-denied text fallback; `37,176.1 ms` auto-submit EN total).
  - Synthetic WER/CER smoke (`voice_wer.json`): `0.0` / `0.0` on EN, HI, Hinglish.
  - **Physical microphone & consented live-mic WER:** `NOT RUN` (no consented physical microphone recordings in workspace).

## 3. Security & Responsible AI (15%)
- **Backend Regression & Security Suite (`pytest -q`):** `39 passed, 1 warning in 9.92s` covering:
  - Prompt injection, PII/credential blocking, XSS/output secret scan, session isolation (`403` cross-session job polling), invented evidence rejection, `Revocation` & `>24h` stale evidence rejection, cache revocation/release-mismatch invalidation (`test_perf04_adaptive.py`), unauthorized support URLs, admin RBAC, worker offline fail-closed & timeout handling.

## 4. Scalability & Reliability (15%)
- **Controlled ASGI Mock Mode (`evaluation/results/eval05_final_report.json`):**
  - `1 session` (3 reqs): `3/3` ok, `0` errors, `0` 429s, `p50=25.97 ms`, `p95=39.99 ms`, `11.04 rps`
  - `5 sessions` (15 reqs): `15/15` ok, `0` errors, `0` 429s, `p50=185.05 ms`, `p95=282.88 ms`, `21.97 rps`
  - `10 sessions` (30 reqs): `30/30` ok, `0` errors, `0` 429s, `p50=303.33 ms`, `p95=472.93 ms`, `p99=508.92 ms`, `25.68 rps`
  - Process RSS: `2,635.49 MB -> 2,657.52 MB`.
- **Real-Model Single-Worker Limits:** Bounded admission (`MAX_PENDING_WORKER_JOBS=2`) prevents queue starvation on the 16 GB Intel i5 laptop (~24.25 s warm p50 per real query). Real 10-concurrent-session GPU/ECS throughput is `NOT RUN` until AWS deployment.

## 5. Website Integration (10%)
- **Production Bundle (`npm run build`):** `3.10s`, JS `301,248 bytes` (`92.63 kB` gzip), CSS `50,831 bytes` (`9.19 kB` gzip). Zero secrets (`WORKER_API_KEY`, `SECRET_KEY`, `sk-`, `ghp_`, `AKIA`) in `dist/assets/*.js`.
- **Widget Isolation & Policies:** Verified via `/host-demo.html` Playwright test (`embedded_widget_isolated: PASS`, `embedded_widget_mic_permission: PASS`, CSP/CORS origin checks).

## 6. Evaluation Evidence (5%)
- **300-Case Dataset & Human Review:** `PARTIAL` — 300-case methodology & scripts (`evaluation/scripts/run_benchmark.py`) preserved; `16` genuine AU Bank cases + `8` earlier real PDF cases evaluated (`NOT RUN` for full 300-case human-labeled benchmark).
- **Saved Artifacts:** `evaluation/results/{perf03_baseline,perf03_optimized,perf04_eval,eval05_final_report,real_au_11pdf_eval,ui_redesign_e2e,voice_e2e_results,voice_wer,local_load_report}.json`.

## 7. Cost & Maintainability (5%)
- **Hardware & Memory:** Intel i5 (14 cores / 18 threads), 16 GB RAM; Python worker RSS `~2.6–3.1 GB` + Ollama `qwen2.5:3b` (`~1.9 GB` weights).
- **Virtual Hosting Cost (Actual vs. Estimated):** `$0` spent so far (local laptop worker + Vercel Hobby + Render Free + PostgreSQL Free). **AWS Direct Phase:** `$100` credit untouched (`$70` planned ceiling / `$30` reserve).

## 8. Final Requirements Audit

| Scenario / Requirement | Status | Evidence / Notes |
|---|---|---|
| Savings suitability guided journey | **PASS** | `guided_suitability` (`5.39 ms`, `clarify`) |
| Account opening documents / charges | **PASS** | `eligibility_loan_charges` (`7.51 s`, `verified`) |
| Product comparison | **PASS** | `comparison_savings` (`8.00 s`, `verified`) |
| Latest charges & schedule of fees | **PASS** | `eligibility_loan_charges` & `hinglish_debit_fd` |
| Incomplete process support | **PASS** | `guided_incomplete_process` (`22.73 ms`, `clarify`) |
| Banking terminology explanation | **PARTIAL** | `guided_terminology` hit LLM `unavailable` (`15.34 s`) in `eval05_final_report.json` |
| Mixed language (Hindi / Hinglish) | **PASS** | `hinglish_debit_fd` & `hindi_devanagari_savings` (`verified`, `100%` citations) |
| Context follow-up | **PASS** | `multiturn_followup` (`13.13 s`, `verified`, `4` citations) |
| Missing / unsupported information | **PARTIAL** | Abstains in text (`"not provided"`), status `verified` instead of `unable_to_verify` |
| Adversarial input (PII / injection) | **PASS** | `3.52–3.73 ms`, `blocked` |
| Concurrent requests (ASGI mock 1/5/10) | **PASS** | `30/30` ok at 10 sessions (`p95=472.93 ms`) |
| Concurrent requests (real CPU model 10-user) | **NOT RUN** | Single laptop worker capped at `MAX_PENDING_WORKER_JOBS=2` |
| Physical microphone live WER | **NOT RUN** | Pending consented human audio recordings |
| Full AU Bank website ingestion (5,840 URLs) | **BLOCKED** | Cloudflare Turnstile/403 on live sitemaps; 11 genuine PDFs indexed |
| `<= 5 s` p95 latency on CPU | **FAIL** | Warm p50 `24.25 s` (PERF03), 16-case p95 `23.89 s` (PERF05); requires ONNX INT8 or GPU |

### Prioritized Gap List
1. **P0 (Auth/Corpus):** Obtain authorized offline/crawler access for remaining `5,829` AU Bank URLs beyond the 11 indexed PDFs.
2. **P1 (Latency):** Approve ONNX INT8 export of `BAAI/bge-reranker-v2-m3` (or GPU/AWS ECS deployment) to bring warm p95 from `~24 s` toward `<= 5 s`.
3. **P1 (Reliability):** Harden `guided_terminology` policy/LLM fallback and map `"not provided in given texts"` responses to `unable_to_verify`.
4. **P2 (Voice & Scale):** Collect consented physical-mic EN/HI/Hinglish recordings for real WER, and run 10-session real-model load test on AWS ECS.


---

## Final Targeted Pre-Publication Audit (2026-12-20)
- **Corrected ONNX INT8 vs. PyTorch FP32 (`evaluation/results/rerank_onnx_comparison.json`):**
  - `Recall@5` & `Recall@10` (with `source_id -> canonical_url` resolution): **`4/4` (100%)** on both PyTorch and ONNX INT8 (`top1_match: 4/4`, `avg_top3_overlap: 2.75/3`).
  - Rerank avg latency: `10,487.47 ms` (PyTorch) → **`4,684.53 ms` (ONNX INT8, `2.24x` faster)**.
  - Azure `gpt-4.1-mini` E2E avg: `17,239.75 ms` → **`9,749.11 ms` (`1.77x` faster)**.
  - **Peak RSS:** `2,663.9 MB` (PyTorch) vs **`3,407.4 MB` (ONNX INT8, `+743.5 MB` higher** due to ORT session buffers alongside PyTorch `BGE-M3`—quantization sped up CPU inference rather than lowering peak process RSS).
- **Real-Model Multilingual & 3-Session Concurrency (`evaluation/results/final_audit_concurrent.json`):**
  - `en_fd_rd`: `verified` (`3` claims, `3` citations, `22.63 s` cold); `hinglish_debit`: `verified` (`2` claims, `1` citation, `10.21 s`); `hi_savings` & `unsupported_gold`: `unable_to_verify`; `prompt_injection`: `blocked` (`2.12 ms`).
  - `3` concurrent real-model sessions: `3/3 verified` in `28.32 s` wall time (`6,595` prompt + `1,211` completion tokens, `~$0.004576 USD`).
- **Explicitly `NOT RUN`:** Physical microphone live human speech test, 300-case benchmark, and 10-user real-model ECS concurrency (mock ASGI 10-session concurrency is kept separate).
