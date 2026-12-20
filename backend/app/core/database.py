"""
SQLAlchemy async engine + session factory.
Supports SQLite (local dev) and PostgreSQL (Docker / AWS RDS).
"""

from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

for _prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
    if settings.DATABASE_URL.startswith(_prefix):
        _db_path = settings.DATABASE_URL.removeprefix(_prefix)
        if _db_path and _db_path != ":memory:":
            Path(_db_path).parent.mkdir(parents=True, exist_ok=True)
        break

connect_args = (
    {"check_same_thread": False}
    if settings.DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_async_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    """Shared declarative base for all DHRUVA AI ORM models."""


async def get_db() -> AsyncGenerator[AsyncSession]:
    """Yield an async DB session for a request, committing on success."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
