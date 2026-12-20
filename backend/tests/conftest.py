"""Pytest fixtures for isolated DHRUVA AI P01/P02 tests."""

import asyncio
import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_TEST_DIR = Path(tempfile.mkdtemp(prefix="dhruva_p02_test_"))
_DHRUVA_ROOT = Path(__file__).resolve().parents[2]

os.environ["APP_ENV"] = "test"
os.environ["MODEL_PROVIDER"] = "mock"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TEST_DIR / 'test.db').as_posix()}"
os.environ["CHROMA_PERSIST_DIR"] = (_TEST_DIR / "chroma").as_posix()
os.environ["AUDIO_TMP_DIR"] = (_TEST_DIR / "audio").as_posix()
os.environ["ROUTE_REGISTRY_FILE"] = (_DHRUVA_ROOT / "configs" / "route_registry.json").as_posix()
os.environ["APPROVED_SCOPE_FILE"] = (_DHRUVA_ROOT / "configs" / "approved_scope.json").as_posix()
os.environ["REDIS_ENABLED"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key-for-dhruva-ci"

import app.db.models  # noqa: E402, F401
from app.core.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _init_db():
    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    yield


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as c:
        yield c
