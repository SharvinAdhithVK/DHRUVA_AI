"""
Centralized settings for DHRUVA AI loaded from .env via pydantic-settings.
Supports strict separation of dev, test, and demo environments.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ROOT_ENV = _PROJECT_ROOT / ".env"
_BACKEND_ENV = Path(__file__).resolve().parents[2] / ".env"


def _resolve_project_path(raw_path: str) -> str:
    """Resolve relative ./ paths against the DHRUVA_AI project root."""
    if raw_path.startswith("./") or raw_path.startswith(".\\"):
        return (_PROJECT_ROOT / raw_path[2:]).as_posix()
    return raw_path


def _resolve_sqlite_url(url: str) -> str:
    """Ensure relative SQLite URLs resolve to E:/DHRUVA_AI/... regardless of CWD."""
    for prefix in ("sqlite+aiosqlite:///./", "sqlite:///./"):
        if url.startswith(prefix):
            rel = url.removeprefix(prefix)
            abs_path = (_PROJECT_ROOT / rel).as_posix()
            scheme = prefix.removesuffix("./")
            return f"{scheme}{abs_path}"
    return url


def normalize_database_url(url: str) -> str:
    """
    Normalize Render/hosted PostgreSQL URLs to use asyncpg while preserving
    credentials, encoded characters, host, port, database name, and parameters.
    """
    cleaned = (url or "").strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+asyncpg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+asyncpg://" + cleaned[len("postgresql://") :]
    if cleaned.startswith("postgresql+asyncpg://"):
        return cleaned
    return _resolve_sqlite_url(cleaned)


class Settings(BaseSettings):
    # ── App & Environment ─────────────────────────────────────────────────────
    APP_NAME: str = "DHRUVA AI"
    APP_ENV: Literal["dev", "test", "demo"] = "dev"
    HACKATHON_PHASE: Literal["virtual", "direct"] = "virtual"
    APP_VERSION: str = "0.2.0"
    DEBUG: bool = False

    # ── Security & Sessions ───────────────────────────────────────────────────
    SECRET_KEY: str = "dev-insecure-secret-change-in-production"
    ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "dhruva-ai"
    JWT_AUDIENCE: str = "dhruva-admin"
    ADMIN_TOKEN_EXPIRE_MINUTES: int = 60
    BOOTSTRAP_ADMIN_USERNAME: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: str = ""
    BOOTSTRAP_ADMIN_ROLE: str = "release-admin"
    SESSION_TTL_SECONDS: int = 1800
    ALLOWED_HOST_ORIGINS: list[str] = [
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]
    CORS_ORIGINS: list[str] = [
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/dev/dhruva_dev.db"

    # ── Redis Cache ───────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_ENABLED: bool = False
    CACHE_TTL_SECONDS: int = 3600

    # ── Corpus, Scope & Registry ──────────────────────────────────────────────
    APPROVED_SCOPE_FILE: str = "./configs/approved_scope.json"
    ROUTE_REGISTRY_FILE: str = "./configs/route_registry.json"
    CHROMA_PERSIST_DIR: str = "./data/dev/chroma_store"
    CHROMA_COLLECTION: str = "dhruva_knowledge"
    AUDIO_TMP_DIR: str = "./data/dev/audio_tmp"

    # ── Models & Providers (Provider-Independent) ─────────────────────────────
    MODEL_PROVIDER: Literal[
        "mock",
        "local_openai_compat",
        "approved_chatgpt",
        "approved_azure_openai",
        "approved_bedrock",
        "remote_worker",
    ] = "mock"
    MODEL_ID: str = "mock-dhruva-v1"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    AZURE_OPENAI_ENDPOINT: str = ""
    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_API_VERSION: str = "2024-10-21"
    AZURE_OPENAI_DEPLOYMENT: str = ""
    AZURE_OPENAI_TIMEOUT_SECONDS: float = 20.0
    AZURE_OPENAI_MAX_REQUESTS: int = 250
    BEDROCK_MODEL_ID: str = ""
    EMBEDDING_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_REVISION: str = "main"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    RERANK_BACKEND: Literal["pytorch", "onnx_int8"] = "pytorch"
    RERANK_ONNX_DIR: str = "./data/models/bge-reranker-v2-m3-onnx-int8"
    WHISPER_MODEL: str = "base"
    WHISPER_DEVICE: str = "cpu"
    FFMPEG_PATH: str = ""

    # ── Guardrails & Budget Gates ─────────────────────────────────────────────
    MAX_INPUT_CHARS: int = 1000
    MAX_AUDIO_BYTES: int = 2 * 1024 * 1024
    MAX_CONCURRENT_LLM: int = 4
    DAILY_MODEL_BUDGET_USD: float = 5.0
    CPU_NUM_THREADS: int = 8
    EMBED_BATCH_SIZE: int = 16
    EMBED_CACHE_DIR: str = "./data/dev/embed_cache"
    HF_HOME: str = "./data/hf_cache"
    RAG_TOP_K: int = 5
    RAG_DENSE_WEIGHT: float = 0.65
    RAG_SPARSE_WEIGHT: float = 0.35
    RAG_MIN_SIMILARITY: float = 0.20
    ENABLE_CONDITIONAL_RERANK: bool = False
    PROMPT_VERSION: str = "p13-v-xling03"

    # ── Alternative B Remote Inference Worker ─────────────────────────────────
    WORKER_API_KEY: str = ""
    WORKER_HEARTBEAT_TTL_SECONDS: int = 45
    WORKER_JOB_LEASE_SECONDS: int = 100
    WORKER_JOB_TIMEOUT_SECONDS: int = 90
    WORKER_MAX_RETRIES: int = 2
    MAX_PENDING_WORKER_JOBS: int = 2

    # ── AWS (Direct Phase Only) ───────────────────────────────────────────────
    AWS_REGION: str = ""
    S3_BUCKET: str = ""

    model_config = SettingsConfigDict(
        env_file=[str(_ROOT_ENV), str(_BACKEND_ENV)],
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @model_validator(mode="after")
    def _enforce_demo_safety(self) -> "Settings":
        self.DATABASE_URL = normalize_database_url(self.DATABASE_URL)
        self.CORS_ORIGINS = [u.strip().rstrip("/") for u in self.CORS_ORIGINS if u and u.strip()]
        self.ALLOWED_HOST_ORIGINS = [
            u.strip().rstrip("/") for u in self.ALLOWED_HOST_ORIGINS if u and u.strip()
        ]
        self.CHROMA_PERSIST_DIR = _resolve_project_path(self.CHROMA_PERSIST_DIR)
        self.EMBED_CACHE_DIR = _resolve_project_path(self.EMBED_CACHE_DIR)
        self.HF_HOME = _resolve_project_path(self.HF_HOME)
        if self.HF_HOME and not Path(os.environ.get("HF_HOME", "")).is_absolute():
            os.environ["HF_HOME"] = self.HF_HOME
        self.AUDIO_TMP_DIR = _resolve_project_path(self.AUDIO_TMP_DIR)
        self.RERANK_ONNX_DIR = _resolve_project_path(self.RERANK_ONNX_DIR)
        self.APPROVED_SCOPE_FILE = _resolve_project_path(self.APPROVED_SCOPE_FILE)
        self.ROUTE_REGISTRY_FILE = _resolve_project_path(self.ROUTE_REGISTRY_FILE)
        if (self.APP_ENV == "demo" or self.HACKATHON_PHASE == "direct") and self.MODEL_PROVIDER == "mock":
            raise ValueError("MODEL_PROVIDER='mock' is forbidden in demo/direct phase.")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton Settings instance."""
    return Settings()


settings: Settings = get_settings()
