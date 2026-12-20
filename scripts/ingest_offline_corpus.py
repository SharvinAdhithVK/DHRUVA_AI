"""
CLI for controlled offline AU Bank corpus ingestion and URL-manifest pilot validation.
Usage:
    python scripts/ingest_offline_corpus.py --pilot 25
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.ingestion.offline_importer import import_offline_corpus
from app.ingestion.scope import ScopeConfig
from app.releases.manager import build_and_validate_candidate_release


async def _run(scope_path: str, offline_dir: str, pilot: int | None, build_index: bool) -> None:
    scope = ScopeConfig.from_yaml(scope_path)
    t0 = time.perf_counter()
    async with AsyncSessionLocal() as db:
        summary = await import_offline_corpus(
            db=db,
            scope=scope,
            offline_dir=offline_dir,
            pilot_limit=pilot,
        )
        index_meta = None
        if build_index and (summary.indexed > 0 or summary.unchanged > 0):
            releases_root = _DHRUVA_ROOT / "data" / "dev" / "releases"
            index_meta = await build_and_validate_candidate_release(
                db, summary.release_id, releases_root
            )
        await db.commit()

    elapsed = round(time.perf_counter() - t0, 3)
    print(json.dumps({"summary": asdict(summary), "index_meta": index_meta, "elapsed_sec": elapsed}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Offline Corpus Importer")
    parser.add_argument("--scope", default=str(_DHRUVA_ROOT / "configs" / "approved_scope.yaml"))
    parser.add_argument("--offline-dir", default=str(_DHRUVA_ROOT / "data" / "sources" / "offline"))
    parser.add_argument("--pilot", type=int, default=25)
    parser.add_argument("--no-index", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.scope, args.offline_dir, args.pilot, not args.no_index))


if __name__ == "__main__":
    main()
