"""Integration tests for POST /api/v1/chat.

These tests exercise the full request path:
  HTTP → AuthMiddleware → chat endpoint → MasterAgent → AgentResponse → ChatResponse

A real JWT is minted using the test secret defined in conftest.py so that
AuthMiddleware accepts the request.
"""

from __future__ import annotations

import time
import uuid

import pytest

try:
    import httpx
    from httpx import ASGITransport

    _HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover
    _HTTPX_AVAILABLE = False

pytestmark = pytest.mark.skipif(not _HTTPX_AVAILABLE, reason="httpx not installed")

# Secret must match conftest.py MINDYARN_SECRET_KEY env override
_SECRET = "test-secret-key-that-is-long-enough-32ch"
_BASE_URL = "http://localhost"
_CHAT_URL = "/api/v1/chat"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mint_token(
    secret: str = _SECRET,
    sub: str = "test-user-001",
    cid: str = "test-cust-001",
    exp_offset: int = 3600,
) -> str:
    """Return a signed JWT valid for use against the test app."""
    import jwt  # PyJWT

    payload = {
        "sub": sub,
        "cid": cid,
        "exp": int(time.time()) + exp_offset,
        "iat": int(time.time()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _auth_headers(token: str | None = None) -> dict[str, str]:
    tok = token or _mint_token()
    return {"Authorization": f"Bearer {tok}"}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    """Return the fully-wired FastAPI application.

    We reset the chat module's global agent-stack flag so each test module
    gets a fresh initialisation (avoids cross-module state leaks).
    """
    import api.v1.endpoints.chat as chat_mod

    chat_mod._master_agent = None
    chat_mod._agent_stack_initialised = False

    from api.main import create_app  # noqa: PLC0415

    return create_app()


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# Acceptance tests (required by TODO-2 spec)
# ---------------------------------------------------------------------------


async def test_business_query_routes_to_business_agent(app):
    """POST /api/v1/chat with a business/revenue query must:
    - Return HTTP 200
    - Set agent_id == 'business-agent'
    - Include 'revenue' in the response text
    """
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "What is my revenue this month?"},
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_id"] == "business-agent", f"Expected 'business-agent', got {body['agent_id']!r}"
    assert "revenue" in body["response"].lower(), f"'revenue' not found in: {body['response']!r}"


async def test_personal_query_routes_to_personal_agent(app):
    """POST /api/v1/chat with a personal/calendar query must:
    - Return HTTP 200
    - Set agent_id == 'personal-agent'
    """
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "What is on my calendar today?"},
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_id"] == "personal-agent", f"Expected 'personal-agent', got {body['agent_id']!r}"


# ---------------------------------------------------------------------------
# Auth tests
# ---------------------------------------------------------------------------


async def test_missing_auth_returns_401(app):
    """Requests without Authorization header must be rejected with 401."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(_CHAT_URL, json={"message": "hello"})

    assert resp.status_code == 401


async def test_invalid_token_returns_401(app):
    """Requests with a malformed token must be rejected with 401."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "hello"},
            headers={"Authorization": "Bearer not.a.real.token"},
        )

    assert resp.status_code == 401


async def test_expired_token_returns_401(app):
    """Requests with an expired token must be rejected with 401."""
    token = _mint_token(exp_offset=-10)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "hello"},
            headers=_auth_headers(token),
        )

    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Validation tests
# ---------------------------------------------------------------------------


async def test_empty_message_returns_422(app):
    """An empty message string must fail pydantic validation (422)."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": ""},
            headers=_auth_headers(),
        )

    assert resp.status_code == 422


async def test_missing_message_field_returns_422(app):
    """A request body without 'message' must fail pydantic validation (422)."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={},
            headers=_auth_headers(),
        )

    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Session continuity tests
# ---------------------------------------------------------------------------


async def test_session_id_is_echoed_back(app):
    """If the client provides a session_id, it must be present in the response."""
    session = str(uuid.uuid4())
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "Show me my revenue", "session_id": session},
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["session_id"] == session


async def test_session_id_generated_when_absent(app):
    """If the client omits session_id, the response must still include one."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "Show me my expenses"},
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "session_id" in body
    assert body["session_id"]  # non-empty


# ---------------------------------------------------------------------------
# Response shape tests
# ---------------------------------------------------------------------------


async def test_response_has_required_fields(app):
    """The response must contain the four required fields from ChatResponse."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.post(
            _CHAT_URL,
            json={"message": "How are my sales looking?"},
            headers=_auth_headers(),
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "response" in body
    assert "agent_id" in body
    assert "session_id" in body
    assert "usage" in body
    assert isinstance(body["usage"], dict)
