"""
DHRUVA AI FastAPI application entrypoint.
Run from DHRUVA_AI/backend/:
    uvicorn app.main:app --reload --port 8001
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.api import admin, discovery, session, voice, widget, worker
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.rate_limit import SlidingWindowRateLimiter, rate_limiter
from app.core.security import ADMIN_ROLES, hash_password
from app.db.models import ActiveRelease, AdminUser, Release
from app.services.cache_service import cache_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("dhruva")


async def _bootstrap_admin_from_env() -> None:
    """One-time Render Free compatible admin bootstrap when admin_user table is empty."""
    uname = settings.BOOTSTRAP_ADMIN_USERNAME.strip()
    pw = settings.BOOTSTRAP_ADMIN_PASSWORD
    role = settings.BOOTSTRAP_ADMIN_ROLE.strip() or "release-admin"
    if not uname or not pw:
        return
    if len(pw) < 12 or role not in ADMIN_ROLES:
        logger.warning("BOOTSTRAP_ADMIN_* ignored: password < 12 chars or invalid role.")
        return
    async with AsyncSessionLocal() as db:
        count = int((await db.execute(select(func.count(AdminUser.id)))).scalar() or 0)
        if count == 0:
            db.add(
                AdminUser(
                    username=uname,
                    hashed_password=hash_password(pw),
                    role=role,
                    is_active=True,
                )
            )
            await db.commit()
            logger.info("One-time admin bootstrap completed for '%s' (%s).", uname, role)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("=== DHRUVA AI Backend starting (env=%s) ===", settings.APP_ENV)
    if settings.APP_ENV == "demo" and "dev-insecure-secret" in settings.SECRET_KEY:
        logger.warning("Default SECRET_KEY detected in demo mode! Set a strong SECRET_KEY.")
    await _bootstrap_admin_from_env()
    await cache_service.connect()
    yield
    logger.info("=== DHRUVA AI Backend shutting down ===")
    await cache_service.close()
    await engine.dispose()


app = FastAPI(
    title="DHRUVA AI Backend",
    description="UC1 Banking Conversational Discovery Prototype (Code Catalyst)",
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_HOST_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Dhruva-Session"],
)


_POLL_RATE_LIMITER = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)


@app.middleware("http")
async def add_no_store_headers(request: Request, call_next) -> Response:
    if (
        request.url.path.startswith("/api/v1/")
        and not request.url.path.startswith("/api/v1/worker/")
        and settings.APP_ENV != "test"
    ):
        client_ip = request.client.host if request.client else "unknown"
        if request.method == "GET" and request.url.path.startswith("/api/v1/discovery/jobs/"):
            sess_key = request.headers.get("X-Dhruva-Session") or client_ip
            if not _POLL_RATE_LIMITER.allow(f"poll:{sess_key}"):
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={"detail": "Polling rate limit exceeded. Please retry shortly."},
                )
        elif not rate_limiter.allow(f"{client_ip}:{request.url.path}"):
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Please retry shortly."},
            )
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s: %s", request.method, request.url, exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal server error occurred."},
    )


app.include_router(session.router)
app.include_router(discovery.router)
app.include_router(voice.router)
app.include_router(widget.router)
app.include_router(admin.router)
app.include_router(worker.router)


@app.get("/health/live", tags=["system"], summary="Liveness probe")
async def health_live() -> dict:
    return {"status": "alive", "service": settings.APP_NAME, "env": settings.APP_ENV}


@app.get("/health/ready", tags=["system"], summary="Readiness probe (DB + active release)")
async def health_ready() -> JSONResponse:
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
            active = (await db.execute(select(ActiveRelease).limit(1))).scalar_one_or_none()
            if active is None:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={"status": "not_ready", "reason": "no_active_release"},
                )
            rel = (
                await db.execute(select(Release).where(Release.release_id == active.release_id))
            ).scalar_one_or_none()
            if rel is None or (settings.APP_ENV == "demo" and rel.is_synthetic_test):
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={"status": "not_ready", "reason": "invalid_active_release"},
                )
    except Exception as exc:
        logger.warning("Readiness check failed: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "reason": "db_unavailable"},
        )

    redis_ok = await cache_service.ping()
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ready",
            "active_release": active.release_id,
            "redis": "connected" if redis_ok else "disabled_or_unavailable",
        },
    )
