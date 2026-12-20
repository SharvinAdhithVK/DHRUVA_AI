# DHRUVA AI — Persistent Project Constraints (P00 / P01)

## 1. Identity & Scope
- **Project Name:** DHRUVA AI (Team **Code Catalyst** — UC1 Banking Conversational Discovery Prototype for AU Small Finance Bank).
- **Consistent Naming:** Always use **DHRUVA AI** across code, docs, APIs, UI, and tests. Never use `AU Discover AI`, `AIRA`, or `JARVIS`.
- **Target Use Case:** Informational conversational discovery (search bar, chat, voice) grounded strictly in **authorized public AU Bank website content** (`docs/reference/UC1_AI_Discovery_Conversational_Search_Assistant3b2aaca (1).pdf` §1, `DHRUVA_AI(1).pdf` pp. 2, 5, 26).
- **Non-Transactional Boundary:** Never perform or claim to perform financial transactions, access private accounts, give personalized financial advice, or collect real credentials (account numbers, PINs, passwords, OTPs, CVVs).

## 2. Workspace & Isolation Boundaries
- **Write Boundary:** Write ONLY inside the `DHRUVA_AI` workspace (`E:/DHRUVA_AI`). Never modify, rename, move, delete, or overwrite any original MiniALM files, and never install dependencies or execute initialization scripts inside the original project. No symlinks or junctions to the original MiniALM folder.
- **Authorized Read-Only Source Inspection:** Read-only inspection of source code and dependency manifests is explicitly authorized within `E:/MiniALM/backend`, `E:/MiniALM/frontend`, and `E:/MiniALM/JARVIS` for reuse evaluation only.
- **Prohibited MiniALM Assets:** Never access, copy, or reuse MiniALM's `.git`, `.env`, credentials, SQLite databases, `memory.json`, ChromaDB data, audio recordings, logs, `venv`, `node_modules`, caches, model weights, or generated build files.
- **Independent Runtime Identities:** Use dedicated `.env`, secrets, PostgreSQL DB/user, Redis namespace/DB, Chroma collection/disk paths, Docker Compose project (`dhruva-dev`), and ports (API `8001`, UI `5174` for local dev).

## 3. Security, Privacy & Fail-Closed Rules
- **Two Independent Planes:** Online query execution and asynchronous knowledge ingestion/refresh MUST run as independent planes. Customer queries MUST NEVER crawl the live website on demand (`DHRUVA_AI(1).pdf` pp. 6, 29).
- **No Arbitrary Tools or Live Browsing:** The LLM never receives arbitrary shell, file, URL-opening, or web-browsing tools. It receives only sanitized query, bounded session context, approved retrieved chunks, and opaque evidence IDs (`Handbook §09`, `DHRUVA_AI(1).pdf` pp. 13, 15).
- **Trust Gate & No Raw Streaming:** Unverified model tokens MUST NEVER be streamed or released as final financial facts. Final answers release ONLY verified claims with approved evidence IDs resolved server-side to exact source URLs/excerpts/versions (`DHRUVA_AI(1).pdf` pp. 12–13, `Handbook §09`).
- **Fail-Closed Behavior:** Security gates (prompt injection, PII/credential detection, SSRF/allowlist), freshness gates (>24h stale or revoked/expired facts), and verifier/provider errors MUST fail closed (`unable_to_verify`, `blocked`, `unavailable`, or `official_route`), never falling back to unrestricted LLM answers.
- **Local Dev / Test / Demo Separation:** Maintain separate DBs, Redis namespaces, indexes, and configs for `dev`, `test`, and `demo`. Synthetic `TEST` fixtures must never be served in `demo` mode; mock providers are blocked in `demo` mode.

## 4. Cloud, Budget & Operational Rules
- **No Unapproved Cloud Provisioning:** Do not use existing cloud credentials or provision paid AWS resources without explicit human approval (`Handbook §01, §15`).
- **Budget Gate:** Planned AWS ceiling is `$70` with `$30` protected reserve out of the `$100` credit (`Handbook §14–15`). Any deviation from ECS Fargate (e.g., single EC2 host fallback) requires explicit approval and documentation in `docs/decisions.md`.
- **No Fabricated Results:** Proposed targets (e.g., >=90% correctness, >=95% citation accuracy, <2% unsupported claims, p95 <=5 s) are **goals, not measured results**. Report actual measured numerators, denominators, and `NOT RUN` states honestly.
- **No Unrestricted Operations:** Ask before external network calls, crawling, or sensitive operations. Never run destructive git/filesystem commands or pushes.
