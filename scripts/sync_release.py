"""
CLI for exporting a validated release bundle from the local DB or importing/pushing
it to the hosted Render PostgreSQL control plane.

Usage:
    python scripts/sync_release.py export --release-id <id> --out data/dev/release_bundle.json
    python scripts/sync_release.py import --file data/dev/release_bundle.json --activate
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

_DHRUVA_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _DHRUVA_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.releases.sync import export_release_bundle, import_release_bundle


async def _export(release_id: str, out_path: str) -> None:
    async with AsyncSessionLocal() as db:
        bundle = await export_release_bundle(db, release_id)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    print(f"Exported release '{release_id}' -> {out_path}")


async def _import(file_path: str, activate: bool) -> None:
    bundle = json.loads(Path(file_path).read_text(encoding="utf-8"))
    async with AsyncSessionLocal() as db:
        rel_id = await import_release_bundle(db, bundle, activate=activate)
        await db.commit()
    print(f"Imported release '{rel_id}' (activate={activate})")


def main() -> None:
    parser = argparse.ArgumentParser(description="DHRUVA AI Release Bundle Sync")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--release-id", required=True)
    p_exp.add_argument("--out", required=True)

    p_imp = sub.add_parser("import")
    p_imp.add_argument("--file", required=True)
    p_imp.add_argument("--activate", action="store_true")

    args = parser.parse_args()
    if args.cmd == "export":
        asyncio.run(_export(args.release_id, args.out))
    else:
        asyncio.run(_import(args.file, args.activate))


if __name__ == "__main__":
    main()
