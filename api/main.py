"""
MindYarn FastAPI Application Entry Point
=========================================
Constructs and configures the FastAPI application instance.

Run in development:
    uvicorn api.main:app --reload --port 8000

Run in production (via Dockerfile CMD):
    python -m uvicorn api.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator, cast

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from api.middleware import AuthMiddleware, RequestLoggingMiddleware
from api.v1.router import api_router
from config.logging import configure_logging, get_logger
from config.settings import get_settings
from mindyarn.db import close_db, init_db

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan handler.

    Runs startup logic before the application starts accepting requests
    and shutdown logic when the application is stopping.
    """
    settings: Any = get_settings()
    configure_logging()

    logger.info(
        "mindyarn.startup",
        version=settings.version,
        environment=settings.env.value,
        log_level=settings.log_level.value,
    )

    # Phase 1: Pre-warm the agent stack so the first request isn't slow
    await init_db()

    try:
        from api.v1.endpoints.chat import _get_master_agent  # noqa: PLC0415
        await _get_master_agent()
        logger.info("mindyarn.agent_stack_ready")
    except Exception as exc:
        # Non-fatal: stack will be initialised lazily on first request
        logger.warning("mindyarn.agent_stack_prewarm_failed error=%s", exc)

    # TODO Phase 1: Initialise database connections
    # TODO Phase 1: Initialise ChromaDB client
    # TODO Phase 1: Initialise Redis connection pool
    # TODO Phase 1: Start Celery worker health monitoring

    yield  # Application is running

    logger.info("mindyarn.shutdown", reason="lifespan_exit")

    await close_db()
    # TODO Phase 1: Flush observability buffers


def create_app() -> FastAPI:
    """
    Application factory — creates and configures the FastAPI instance.

    Returns:
        Configured FastAPI application.
    """
    settings: Any = get_settings()

    app = FastAPI(
        title="MindYarn AI Agent Framework",
        description=(
            "Container-per-customer AI agent framework powering the MindYarn "
            "second-brain platform. Multi-agent orchestration, persistent memory, "
            "and intelligent workflow automation."
        ),
        version=settings.version,
        docs_url="/docs" if not settings.is_production() else None,
        redoc_url="/redoc" if not settings.is_production() else None,
        openapi_url="/openapi.json" if not settings.is_production() else None,
        lifespan=lifespan,
    )

    # ── Security middleware ────────────────────────────────────────────────────
    if not settings.is_development():
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=["*.mindyarn.ai", "localhost"],
        )

    # ── CORS ─────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Request logging (inject trace IDs, log every request) ────────────────
    app.add_middleware(cast(Any, RequestLoggingMiddleware))

    # ── Auth (validate JWT bearer tokens on protected routes) ────────────────
    app.add_middleware(cast(Any, AuthMiddleware), secret_key=settings.secret_key)

    # ── API Routes ────────────────────────────────────────────────────────────
    app.include_router(api_router, prefix="/api")

    # ── Health check (always accessible, no auth) ─────────────────────────────
    @app.get("/health", include_in_schema=False)
    async def health_check() -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content={
                "status": "healthy",
                "version": settings.version,
                "environment": settings.env.value,
            },
        )

    # ── Root redirect ─────────────────────────────────────────────────────────
    @app.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        return JSONResponse(
            content={"message": "MindYarn AI Agent Framework", "docs": "/docs"}
        )

    return app


# Module-level app instance used by uvicorn
app = create_app()
