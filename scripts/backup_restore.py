"""
CLI for exporting and verifying/restoring DHRUVA AI backups in an isolated namespace.
Usage:
    python scripts/backup_restore.py export --out data/backups/snap1
    python scripts/backup_restore.py restore --src data/backups/snap1 --dest data/restore_test
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.releases.backup import export_consistent_backup, verify_and_restore_backup


async def _export(out_dir: str) -> None:
    async with AsyncSessionLocal() as db:
        path = await export_consistent_backup(db, out_dir)
        print(json.dumps({"status": "exported", "backup_dir": str(path)}))


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Backup & Restore")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_exp = sub.add_parser("export")
    p_exp.add_argument("--out", required=True)
    p_res = sub.add_parser("restore")
    p_res.add_argument("--src", required=True)
    p_res.add_argument("--dest", required=True)
    args = parser.parse_args()

    if args.cmd == "export":
        asyncio.run(_export(args.out))
    else:
        res = verify_and_restore_backup(args.src, args.dest)
        print(json.dumps({"status": "restored", **res}, indent=2))


if __name__ == "__main__":
    main()
