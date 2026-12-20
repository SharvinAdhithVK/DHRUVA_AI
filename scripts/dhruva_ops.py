"""
DHRUVA AI Unified Operations CLI (used by the 5 root .bat launchers).
- Zero hard-coded paths; resolves project root dynamically.
- Never prints secrets (.env keys/passwords).
- Tracks DHRUVA-owned PIDs in data/dev/run_pids.json so STOP_DHRUVA.bat
  never terminates unrelated Python, Node.js, Ollama, or MiniALM processes.
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
_FRONTEND = _ROOT / "frontend"
_VENV_PY = _BACKEND / ".venv" / "Scripts" / "python.exe"
_PID_FILE = _ROOT / "data" / "dev" / "run_pids.json"

if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _read_env_map() -> dict[str, str]:
    env_path = _ROOT / ".env"
    data: dict[str, str] = {}
    if not env_path.is_file():
        return data
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def _check_artifacts(env_map: dict[str, str]) -> dict:
    hf_home = Path(env_map.get("HF_HOME", str(_ROOT / "data" / "hf_cache")))
    if not hf_home.is_absolute():
        hf_home = (_ROOT / hf_home).resolve()
    bge_m3_ok = (hf_home / "hub" / "models--BAAI--bge-m3").is_dir()
    rerank_pt_ok = (hf_home / "hub" / "models--BAAI--bge-reranker-v2-m3").is_dir()
    onnx_ok = (_ROOT / "data" / "models" / "bge-reranker-v2-m3-onnx-int8" / "model_int8.onnx").is_file()
    return {"bge_m3_cached": bge_m3_ok, "reranker_pt_cached": rerank_pt_ok, "reranker_onnx_int8": onnx_ok}


def _check_db_and_release() -> dict:
    import asyncio
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models import ActiveRelease, DocumentVersion, ReleaseMember

    async def _query():
        async with AsyncSessionLocal() as db:
            ptr = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
            if ptr is None:
                return {"db_ok": True, "release_id": None, "fresh": False, "expires_at": None}
            rel_id = ptr.release_id
            docs = (
                await db.execute(
                    select(DocumentVersion.last_checked_at)
                    .join(ReleaseMember, ReleaseMember.source_id == DocumentVersion.source_id)
                    .where(ReleaseMember.release_id == rel_id)
                )
            ).scalars().all()
            if not docs:
                return {"db_ok": True, "release_id": rel_id, "fresh": False, "expires_at": None}
            oldest = min(
                dt if dt.tzinfo else dt.replace(tzinfo=UTC)
                for dt in docs
            )
            exp = oldest + timedelta(hours=24)
            return {
                "db_ok": True,
                "release_id": rel_id,
                "fresh": datetime.now(tz=UTC) < exp,
                "expires_at": exp.isoformat(),
            }

    try:
        os.environ.setdefault("APP_ENV", "dev")
        return asyncio.run(_query())
    except Exception as exc:
        return {"db_ok": False, "error": type(exc).__name__, "release_id": None, "fresh": False}


def _run_migrations_if_needed() -> None:
    alembic_exe = _BACKEND / ".venv" / "Scripts" / "alembic.exe"
    if alembic_exe.is_file():
        subprocess.run([str(alembic_exe), "upgrade", "head"], cwd=str(_BACKEND), check=True)


def _http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return 200 <= r.status < 400
    except Exception:
        return False


def _save_pids(pids: dict[str, int]) -> None:
    _PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    _PID_FILE.write_text(json.dumps(pids, indent=2), encoding="utf-8")


def _worker_online(env_map: dict[str, str]) -> bool:
    key = env_map.get("WORKER_API_KEY", "")
    if not key:
        return False
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8001/api/v1/worker/status",
            headers={"X-Worker-Key": key},
        )
        with urllib.request.urlopen(req, timeout=2.0) as r:
            data = json.loads(r.read().decode("utf-8"))
            return int(data.get("online_workers", 0)) > 0
    except Exception:
        return False


def cmd_status() -> int:
    import psutil

    env_map = _read_env_map()
    arts = _check_artifacts(env_map)
    db_info = _check_db_and_release()
    vm = psutil.virtual_memory()

    be_up = _http_ok("http://127.0.0.1:8001/openapi.json")
    fe_up = _http_ok("http://127.0.0.1:5174")
    worker_up = _worker_online(env_map) if be_up else False
    prov = env_map.get("MODEL_PROVIDER", "unset")
    az_cfg = bool(env_map.get("AZURE_OPENAI_ENDPOINT") and env_map.get("AZURE_OPENAI_API_KEY") and env_map.get("AZURE_OPENAI_DEPLOYMENT"))
    tracked = json.loads(_PID_FILE.read_text(encoding="utf-8")) if _PID_FILE.is_file() else {}

    print("=== DHRUVA AI STATUS ===")
    print(f"Project Root    : {_ROOT}")
    print(f"Backend (8001)  : {'RUNNING' if be_up else 'STOPPED'}")
    print(f"Frontend (5174) : {'RUNNING' if fe_up else 'STOPPED'}")
    print(f"Worker Online   : {'ONLINE' if worker_up else 'OFFLINE'}")
    print(f"Tracked PIDs    : {tracked if tracked else 'none'}")
    print(f"Database        : {'OK' if db_info.get('db_ok') else 'MISSING/ERROR'}")
    print(f"Active Release  : {db_info.get('release_id')} (fresh={db_info.get('fresh')}, expires={db_info.get('expires_at')})")
    print(f"Provider Config : MODEL_PROVIDER={prov}, RERANK_BACKEND={env_map.get('RERANK_BACKEND', 'pytorch')}")
    print(f"Azure Config    : {'CONFIGURED' if az_cfg else 'NOT CONFIGURED'} (deployment={env_map.get('AZURE_OPENAI_DEPLOYMENT', '')})")
    print(f"Model Artifacts : BGE-M3={arts['bge_m3_cached']}, Rerank-PT={arts['reranker_pt_cached']}, Rerank-ONNX-INT8={arts['reranker_onnx_int8']}")
    print(f"System RAM      : {vm.available/(1024**3):.2f} GB available / {vm.total/(1024**3):.2f} GB total")
    return 0


def cmd_stop() -> int:
    import psutil

    if not _PID_FILE.is_file():
        print("No DHRUVA PID file found (data/dev/run_pids.json). Nothing to stop.")
        return 0
    pids = json.loads(_PID_FILE.read_text(encoding="utf-8"))
    stopped = []
    for name, pid in pids.items():
        try:
            proc = psutil.Process(int(pid))
            cmdline = " ".join(proc.cmdline()).lower()
            try:
                cwd_low = (proc.cwd() or "").lower()
            except Exception:
                cwd_low = ""
            is_dhruva_proc = any(k in cmdline for k in ("dhruva", "uvicorn", "run_local_worker", "vite", "5174")) or (
                name == "frontend" and "dhruva_ai" in cwd_low and "npm" in cmdline
            )
            if not is_dhruva_proc:
                print(f"Skipping PID {pid} ({name}): does not match DHRUVA command signature.")
                continue
            for child in proc.children(recursive=True):
                child.terminate()
            proc.terminate()
            stopped.append(f"{name}:{pid}")
        except psutil.NoSuchProcess:
            pass
        except Exception as exc:
            print(f"Warning stopping {name} ({pid}): {exc}")
    _PID_FILE.unlink(missing_ok=True)
    print(f"Stopped DHRUVA processes: {stopped if stopped else 'none active'}")
    return 0


def _ensure_local_worker_key(env_map: dict[str, str]) -> dict[str, str]:
    """Ensure WORKER_API_KEY exists in .env for local authenticated worker registration."""
    if env_map.get("WORKER_API_KEY"):
        return env_map
    import secrets
    key = secrets.token_urlsafe(32)
    env_path = _ROOT / ".env"
    if env_path.is_file():
        with env_path.open("a", encoding="utf-8") as f:
            f.write(f"\nWORKER_API_KEY={key}\n")
    env_map["WORKER_API_KEY"] = key
    return env_map


def cmd_start_local(no_browser: bool = False) -> int:
    t0 = time.perf_counter()
    env_map = _ensure_local_worker_key(_read_env_map())
    if not env_map:
        print("ERROR: .env file missing. Run SETUP_DHRUVA.bat first.")
        return 1
    if not _VENV_PY.is_file():
        print("ERROR: backend/.venv missing. Run SETUP_DHRUVA.bat first.")
        return 1
    if not shutil.which("npm"):
        print("ERROR: Node.js / npm not found on PATH.")
        return 1

    print("[1/4] Checking DB migrations, release freshness, and model artifacts...")
    _run_migrations_if_needed()
    db_info = _check_db_and_release()
    arts = _check_artifacts(env_map)
    if not db_info.get("db_ok") or not db_info.get("release_id"):
        print("ERROR: No active database release found. Run ingestion/seed before starting.")
        return 1
    print(f"      Release={db_info['release_id']} fresh={db_info['fresh']} ONNX_INT8={arts['reranker_onnx_int8']}")

    pids: dict[str, int] = json.loads(_PID_FILE.read_text(encoding="utf-8")) if _PID_FILE.is_file() else {}
    creation_flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

    if _port_open(8001):
        print("[2/4] Port 8001 already listening (reusing existing backend).")
    else:
        print("[2/4] Starting FastAPI backend on http://127.0.0.1:8001 ...")
        be_env = os.environ.copy()
        be_env["APP_ENV"] = env_map.get("APP_ENV", "dev")
        be_proc = subprocess.Popen(
            [str(_VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
            cwd=str(_BACKEND),
            env=be_env,
            creationflags=creation_flags,
        )
        pids["backend"] = be_proc.pid

    if env_map.get("MODEL_PROVIDER") == "remote_worker":
        worker_already = _worker_online(env_map)
        if worker_already:
            print("[2b/4] Local inference worker already online (reusing existing worker).")
        else:
            print("[2b/4] Starting and pre-warming local inference worker (BGE-M3 + ONNX INT8)...")
            w_env = os.environ.copy()
            if env_map.get("WORKER_API_KEY"):
                w_env["WORKER_API_KEY"] = env_map["WORKER_API_KEY"]
            w_env.setdefault("APP_ENV", env_map.get("APP_ENV", "dev"))
            w_proc = subprocess.Popen(
                [str(_VENV_PY), "scripts/run_local_worker.py", "--url", "http://127.0.0.1:8001"],
                cwd=str(_ROOT),
                env=w_env,
                creationflags=creation_flags,
            )
            pids["worker"] = w_proc.pid
    else:
        print(f"[2b/4] Single-process mode ({env_map.get('MODEL_PROVIDER')}): skipping separate worker to avoid duplicate models.")

    if _port_open(5174):
        print("[3/4] Port 5174 already listening (reusing existing frontend).")
    else:
        print("[3/4] Starting React frontend on http://127.0.0.1:5174 ...")
        npm_cmd = shutil.which("npm.cmd") or shutil.which("npm") or "npm"
        fe_proc = subprocess.Popen(
            [npm_cmd, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5174"],
            cwd=str(_FRONTEND),
            creationflags=creation_flags,
        )
        pids["frontend"] = fe_proc.pid

    _save_pids(pids)
    print("[4/4] Waiting for backend, frontend, and model readiness...")
    deadline = time.monotonic() + 90.0
    need_worker = env_map.get("MODEL_PROVIDER") == "remote_worker"
    worker_ok = not need_worker
    while time.monotonic() < deadline:
        be_ok = _http_ok("http://127.0.0.1:8001/openapi.json")
        fe_ok = _http_ok("http://127.0.0.1:5174")
        if be_ok and need_worker:
            worker_ok = _worker_online(env_map)
        if be_ok and fe_ok and worker_ok:
            break
        time.sleep(0.75)

    import psutil
    be_ok = _http_ok("http://127.0.0.1:8001/openapi.json")
    fe_ok = _http_ok("http://127.0.0.1:5174")
    avail_gb = round(psutil.virtual_memory().available / (1024**3), 2)
    elapsed = round(time.perf_counter() - t0, 2)
    print(
        f"Ready in {elapsed}s -> Backend={be_ok}, Frontend={fe_ok}, Worker={worker_ok}, "
        f"AvailRAM={avail_gb} GB, URL=http://127.0.0.1:5174"
    )
    if be_ok and fe_ok and worker_ok and not no_browser:
        webbrowser.open("http://127.0.0.1:5174")
    return 0 if (be_ok and fe_ok and worker_ok) else 1


def cmd_start_hosted_worker(no_browser: bool = False) -> int:
    import psutil

    env_map = _read_env_map()
    render_url = env_map.get("RENDER_BACKEND_URL") or env_map.get("VITE_API_URL") or ""
    vercel_url = env_map.get("VERCEL_FRONTEND_URL") or ""
    if not render_url:
        print("ERROR: Set RENDER_BACKEND_URL in .env before starting hosted worker.")
        return 1
    if not env_map.get("WORKER_API_KEY"):
        print("ERROR: WORKER_API_KEY missing in .env.")
        return 1

    vm = psutil.virtual_memory()
    print(f"Starting hosted worker -> {render_url} (Available RAM: {vm.available/(1024**3):.2f} GB)")
    w_env = os.environ.copy()
    w_env["WORKER_API_KEY"] = env_map["WORKER_API_KEY"]
    w_proc = subprocess.Popen(
        [str(_VENV_PY), "scripts/run_local_worker.py", "--url", render_url],
        cwd=str(_ROOT),
        env=w_env,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    pids = json.loads(_PID_FILE.read_text(encoding="utf-8")) if _PID_FILE.is_file() else {}
    pids["hosted_worker"] = w_proc.pid
    _save_pids(pids)
    print(f"Hosted worker launched (PID {w_proc.pid}).")
    if vercel_url and not no_browser:
        webbrowser.open(vercel_url)
    return 0


def cmd_setup() -> int:
    print("=== DHRUVA AI First-Time Setup Check ===")
    print(f"Python  : {sys.version.split()[0]}")
    print(f"Venv    : {'OK' if _VENV_PY.is_file() else 'MISSING (run: python -m venv backend/.venv)'}")
    print(f"Node/npm: {'OK' if shutil.which('npm') else 'MISSING (install Node.js 20+)'}")
    print(f"FFmpeg  : {'OK' if shutil.which('ffmpeg') else 'OPTIONAL/MISSING (needed for WebM->WAV)'}")
    print(f".env    : {'OK' if (_ROOT / '.env').is_file() else 'MISSING (copy .env.example to .env)'}")
    env_map = _read_env_map()
    arts = _check_artifacts(env_map)
    db_info = _check_db_and_release()
    print(f"Models  : {arts}")
    print(f"Release : {db_info.get('release_id')} (db_ok={db_info.get('db_ok')})")
    if not (_ROOT / ".env").is_file():
        print("ACTION REQUIRED: Copy .env.example to .env and configure your keys.")
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Operations Helper")
    parser.add_argument("action", choices=["start-local", "start-hosted-worker", "status", "stop", "setup"])
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.action == "status":
        sys.exit(cmd_status())
    elif args.action == "stop":
        sys.exit(cmd_stop())
    elif args.action == "start-local":
        sys.exit(cmd_start_local(no_browser=args.no_browser))
    elif args.action == "start-hosted-worker":
        sys.exit(cmd_start_hosted_worker(no_browser=args.no_browser))
    elif args.action == "setup":
        sys.exit(cmd_setup())


if __name__ == "__main__":
    main()
