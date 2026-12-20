# DHRUVA AI — Reviewer & Operator Runbook

## 1. Local Startup (Virtual Phase)
1. Ensure Ollama is running (`ollama list` shows `qwen2.5:3b`) and `DHRUVA_AI/.env` is configured from `.env.example`.
2. Run migrations & bootstrap an admin account:
   ```powershell
   cd backend
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\python.exe ..\scripts\bootstrap_admin.py --username reviewer_1 --role release-admin
   ```
3. Start API (`http://127.0.0.1:8001`, OpenAPI at `/docs`) and UI (`http://127.0.0.1:5174`, Admin at `/admin`, Host Embed Demo at `/host-demo.html`).

## 2. Admin RBAC Roles
- `viewer`: Read-only access to `/api/v1/admin/{coverage,metrics,audit,conflicts,refresh/{id}}`.
- `operator`: Trigger idempotent scoped refresh (`POST /api/v1/admin/refresh` -> `202` + `job_id`).
- `reviewer`: Inspect side-by-side conflict evidence (`fact_a` vs `fact_b`) and resolve (`POST /api/v1/admin/conflicts/{id}/resolve`).
- `release-admin`: Activate/rollback releases (`POST /api/v1/admin/releases/{id}/{activate,rollback}`) and update allowlisted config (`POST /api/v1/admin/config/releases`).

## 3. Backup & Isolated Restore Verification
```powershell
.\backend\.venv\Scripts\python.exe scripts\backup_restore.py export --out data\backups\snap_test
.\backend\.venv\Scripts\python.exe scripts\backup_restore.py restore --src data\backups\snap_test --dest data\restore_test
```
