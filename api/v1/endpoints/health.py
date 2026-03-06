"""Health check endpoint — always accessible without authentication."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from config.settings import get_settings

router = APIRouter()


@router.get("/health", summary="Health check")
async def health() -> JSONResponse:
    """Return service health status."""
    settings = get_settings()
    return JSONResponse(
        content={
            "status": "healthy",
            "service": "mindyarn-api",
            "version": settings.version,
            "environment": settings.env.value,
        }
    )


@router.get("/ready", summary="Readiness probe")
async def ready() -> JSONResponse:
    """
    Kubernetes-style readiness probe.
    Returns 503 if dependencies (Redis, ChromaDB) are not available.
    """
    # TODO Phase 1: Check Redis + ChromaDB connectivity
    return JSONResponse(content={"status": "ready"})
