"""Phase 0.3 smoke tests — end-to-end verification of the wired-up FastAPI app.

Tests import ``api.main.app`` (the full application created by ``create_app()``)
and exercises the public surface:

- ``GET /health``         → 200, correct JSON shape
- ``GET /``               → 200, redirect/info JSON
- ``GET /api/v1/health``  → 200 (unprotected, as registered by the v1 router)
- ``GET /api/v1/ready``   → 200 (readiness probe)
- ``GET /docs``           → 200 in non-production (OpenAPI UI)
- ``GET /openapi.json``   → 200, valid JSON with ``openapi`` key
- ``GET /api/v1/chat``    → 401 without a token (auth middleware active)
"""

from __future__ import annotations

import pytest

try:
    import httpx
    from httpx import ASGITransport
    _HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover
    _HTTPX_AVAILABLE = False

pytestmark = pytest.mark.skipif(
    not _HTTPX_AVAILABLE, reason="httpx not installed"
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    """Import and return the fully-wired FastAPI application."""
    from api.main import create_app  # noqa: PLC0415
    return create_app()


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get(app, path: str, **kwargs) -> httpx.Response:
    """Perform a GET request against the ASGI app.

    Uses ``http://localhost`` as the base URL so that Starlette's
    ``TrustedHostMiddleware`` (which allows ``localhost``) does not reject
    requests during tests (``testserver`` is not in the allowed-hosts list).
    """
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        return await client.get(path, **kwargs)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_app_imports_cleanly(app):
    """create_app() returns a FastAPI instance without raising."""
    from fastapi import FastAPI  # noqa: PLC0415
    assert isinstance(app, FastAPI)


async def test_health_returns_200(app):
    """/health is always accessible and returns the expected shape."""
    response = await _get(app, "/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert "version" in body
    assert "environment" in body


async def test_root_returns_200(app):
    """/ returns 200 with a welcome message."""
    response = await _get(app, "/")
    assert response.status_code == 200
    body = response.json()
    assert "MindYarn" in body.get("message", "")


async def test_v1_health_returns_200(app):
    """/api/v1/health is in the unprotected-paths list and returns 200."""
    response = await _get(app, "/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body.get("status") == "healthy"


async def test_v1_ready_returns_200(app):
    """/api/v1/ready readiness probe returns 200."""
    response = await _get(app, "/api/v1/ready")
    assert response.status_code == 200
    body = response.json()
    assert body.get("status") == "ready"


async def test_docs_available_in_non_production(app):
    """/docs returns 200 when not in production mode."""
    from config.settings import get_settings  # noqa: PLC0415
    settings = get_settings()
    if settings.is_production():
        pytest.skip("docs disabled in production")
    response = await _get(app, "/docs")
    assert response.status_code == 200


async def test_openapi_json_available_in_non_production(app):
    """/openapi.json returns valid OpenAPI JSON when not in production."""
    from config.settings import get_settings  # noqa: PLC0415
    settings = get_settings()
    if settings.is_production():
        pytest.skip("openapi.json disabled in production")
    response = await _get(app, "/openapi.json")
    assert response.status_code == 200
    body = response.json()
    assert "openapi" in body
    assert "paths" in body
    assert "info" in body


async def test_protected_route_requires_auth(app):
    """A protected route (/api/v1/chat) returns 401 without a token."""
    response = await _get(app, "/api/v1/chat")
    assert response.status_code == 401


async def test_protected_route_rejects_invalid_token(app):
    """A protected route returns 401 with a clearly-invalid token."""
    response = await _get(
        app,
        "/api/v1/chat",
        headers={"Authorization": "Bearer not.a.real.token"},
    )
    assert response.status_code == 401
