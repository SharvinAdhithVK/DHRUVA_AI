"""
Securely authenticate as hosted admin (via interactive getpass prompt; never prints
or logs password/JWT) and synchronize data/dev/release_bundle.json to Render.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

import httpx

_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync release bundle to hosted Render backend.")
    parser.add_argument("--url", default="https://dhruva-ai-api.onrender.com")
    parser.add_argument("--username", default="dhruva_release_admin")
    parser.add_argument("--bundle", default=str(_ROOT / "data" / "dev" / "release_bundle.json"))
    parser.add_argument("--activate", action="store_true", default=True)
    args = parser.parse_args()

    base = args.url.rstrip("/")
    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        print(f"ERROR: Bundle file not found: {bundle_path}")
        return 1

    pw = getpass.getpass(f"Enter password for {args.username} @ {base}: ")
    if not pw:
        print("ERROR: Empty password.")
        return 1

    with httpx.Client(timeout=60.0) as client:
        login_res = client.post(
            f"{base}/api/v1/admin/login",
            json={"username": args.username, "password": pw},
        )
        if login_res.status_code != 200:
            print(f"ERROR: Admin login failed ({login_res.status_code}).")
            return 1
        token = login_res.json()["token"]
        role = login_res.json().get("role", "")
        print(f"Authenticated as {args.username} (role={role}).")

        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
        sync_res = client.post(
            f"{base}/api/v1/admin/releases/sync",
            headers={"Authorization": f"Bearer {token}"},
            json={"bundle": bundle, "activate": bool(args.activate)},
        )
        if sync_res.status_code != 200:
            print(f"ERROR: Release sync failed ({sync_res.status_code}): {sync_res.text}")
            return 1
        print("Release sync result:", sync_res.json())

        ready_res = client.get(f"{base}/health/ready")
        print(f"/health/ready -> {ready_res.status_code} {ready_res.text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
