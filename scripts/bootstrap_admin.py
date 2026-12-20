"""
Bootstrap an app-only DHRUVA AI admin account (no hardcoded default passwords in code).
Usage:
    python scripts/bootstrap_admin.py --username admin_lead --role release-admin
"""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.security import ADMIN_ROLES, hash_password
from app.db.models import AdminUser


async def _create_admin(username: str, role: str, password: str) -> None:
    if role not in ADMIN_ROLES:
        raise SystemExit(f"Invalid role '{role}'. Choose from: {sorted(ADMIN_ROLES)}")
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(AdminUser).where(AdminUser.username == username))
        ).scalar_one_or_none()
        if existing is not None:
            raise SystemExit(f"Admin user '{username}' already exists.")
        db.add(
            AdminUser(
                username=username,
                hashed_password=hash_password(password),
                role=role,
                is_active=True,
            )
        )
        await db.commit()
        print(f"Created admin user '{username}' with role '{role}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap DHRUVA AI Admin User")
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", required=True, choices=sorted(ADMIN_ROLES))
    args = parser.parse_args()
    pw = getpass.getpass("Enter strong admin password (min 12 chars): ")
    if len(pw) < 12:
        raise SystemExit("Password must be at least 12 characters.")
    asyncio.run(_create_admin(args.username, args.role, pw))


if __name__ == "__main__":
    main()
