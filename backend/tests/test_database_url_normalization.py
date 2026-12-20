"""Regression tests for Render PostgreSQL asyncpg and local SQLite URL normalization."""

from app.core.config import Settings, normalize_database_url


def test_normalizes_render_postgres_schemes_to_asyncpg():
    raw_pg = "postgres://dhruva:p%40ss%2Fword@dpg-123-a.oregon-postgres.render.com:5432/dhruva_db?ssl=true"
    assert (
        normalize_database_url(raw_pg)
        == "postgresql+asyncpg://dhruva:p%40ss%2Fword@dpg-123-a.oregon-postgres.render.com:5432/dhruva_db?ssl=true"
    )

    raw_postgresql = "postgresql://dhruva:secret123@dpg-123-a/dhruva_db"
    assert (
        normalize_database_url(raw_postgresql)
        == "postgresql+asyncpg://dhruva:secret123@dpg-123-a/dhruva_db"
    )


def test_preserves_explicit_asyncpg_and_sqlite_urls():
    explicit = "postgresql+asyncpg://dhruva:secret123@localhost:5432/dhruva_db"
    assert normalize_database_url(explicit) == explicit

    sqlite_rel = "sqlite+aiosqlite:///./data/dev/dhruva_dev.db"
    norm_sqlite = normalize_database_url(sqlite_rel)
    assert norm_sqlite.startswith("sqlite+aiosqlite:///")
    assert norm_sqlite.endswith("/data/dev/dhruva_dev.db")


def test_settings_validator_normalizes_database_url():
    s = Settings(DATABASE_URL="postgresql://user:abc%21@db-host:5432/dhruva_db")
    assert s.DATABASE_URL == "postgresql+asyncpg://user:abc%21@db-host:5432/dhruva_db"
