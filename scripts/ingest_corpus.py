"""
CLI for DHRUVA AI Plane 2 ingestion.
Refuses to crawl unless configs/approved_scope.yaml has explicit authorized sitemaps & hosts.
Usage:
    python scripts/ingest_corpus.py --scope configs/approved_scope.yaml --pilot 30 --csv data/inventory.csv
"""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import httpx

from app.core.database import AsyncSessionLocal
from app.ingestion.pipeline import run_ingestion_job
from app.ingestion.scope import ScopeConfig


async def _main_async(scope_path: str, pilot: int | None, csv_out: str | None) -> None:
    scope = ScopeConfig.from_yaml(scope_path)
    if not scope.approved_sitemaps or not scope.allowed_hosts:
        raise SystemExit(
            "ABORTED: approved_sitemaps and allowed_hosts in approved_scope.yaml are empty. "
            "Do not crawl until organizer authorization is configured."
        )

    async with httpx.AsyncClient() as client, AsyncSessionLocal() as db:
        summary = await run_ingestion_job(
            db=db,
            scope=scope,
            client=client,
            pilot_limit=pilot,
            csv_out=csv_out,
        )
        await db.commit()
        print(json.dumps(asdict(summary), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Authorized Corpus Ingestion CLI")
    parser.add_argument("--scope", default="configs/approved_scope.yaml")
    parser.add_argument("--pilot", type=int, default=None, help="Limit crawl to N pages for pilot")
    parser.add_argument("--csv", default="data/inventory_summary.csv", help="Output CSV path")
    args = parser.parse_args()
    asyncio.run(_main_async(args.scope, args.pilot, args.csv))


if __name__ == "__main__":
    main()
