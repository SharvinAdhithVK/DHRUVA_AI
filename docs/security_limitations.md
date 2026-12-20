# DHRUVA AI — Security & Voice Privacy Limitations (`HB` §11–12)

1. **Pre-Transcript Audio Exposure:** When a user records voice input, raw audio bytes reach the configured ASR engine (local CPU Whisper `base` or organizer-approved ASR) *before* text-based PII/credential filtering can inspect the transcript. Users are explicitly warned in the UI and API response not to speak account numbers, PINs, OTPs, CVVs, or passwords.
2. **Ephemeral Audio Lifecycle:** Uploaded audio is written to a UUID-scoped temp file (`AUDIO_TMP_DIR`), bounded by `MAX_AUDIO_BYTES` (2 MB) and `MAX_AUDIO_DURATION_SEC` (30 s), and deleted in a `finally` block. No customer audio is logged, backed up, or committed to Git.
3. **No Paralinguistic / Non-Speech Models:** PANNs audio event classification, Wav2Vec2 emotion detection, and server-side TTS are excluded.
4. **No Jailbreak-Proof Claim:** Layered guards mitigate prompt injection and PII leakage, but no LLM/ASR system is assumed to be 100% jailbreak-proof.


---

## P13-V-FINAL06 Freeze Limitations & Security Verification
- **Secret Scan:** `0` hits across `243` tracked/source files; `.env`, `data/`, `backups/`, `.venv/`, `node_modules/` excluded from Git and `dhruva_ai_submission_src.zip`.
- **Freshness Window:** `rel_au_20261219_181553_57db4f` documents were last verified at `2026-12-19T18:15:53Z` and will require authorized revalidation before `2026-12-20T18:15:53Z` to avoid the fail-closed 24-hour freshness gate.
- **CPU Latency & Concurrency:** Real-model warm p50 is `24.25 s` on the 16 GB Intel i5 laptop; `MAX_PENDING_WORKER_JOBS=2` bounds single-worker queue depth.
- **Corpus & Eval Scope:** 11 genuine AU Bank PDFs indexed (5,840 candidate URLs discovered, Cloudflare/authorization pending); 300-case benchmark and physical-mic WER remain `NOT RUN`.


---

## P13-V-DEPLOY-GATE Final Security & Limitations
- **Physical Microphone:** Automated Playwright tests used Chromium synthetic audio (`physical_microphone_tested: false`); live human mic verification remains pending local human test.
- **Corpus Freshness:** `rel_au_20261219_181553_57db4f` expires `2026-12-20T18:15:53Z`; live `HEAD` revalidation returned `HTTP 403 (cloudflare)`.
- **Corpus Coverage:** `11` genuine primary PDFs (`194` chunks); `706` Category B AU URLs and `724` high-risk research statements remain quarantined outside the live index.
- **Hinglish Edge Case:** `hinglish_charges` returned `unavailable` in the 9-case Azure E2E run (`final_azure_e2e.json`), while frozen-evidence Hinglish (`azure_vs_llama_comparison.json`) passed `3/3` claims.
