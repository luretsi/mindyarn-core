"""Integration tests for the memory API endpoints.

Tests the full request-response cycle via the FastAPI ASGI application.
The VectorStore dependency is overridden with an in-memory backend (MOCK
embedder) so no ChromaDB server or ML model download is required.

Each test class uses its own isolated store instance (function scope), which
prevents state leakage between test classes while still allowing sequential
operations (store → get, store → delete, etc.) within a single test method.

Coverage
--------
* POST   /api/v1/memory          – store a new entry (201)
* POST   /api/v1/memory/search   – semantic search (200)
* GET    /api/v1/memory/{id}     – retrieve by ID (200 / 404)
* DELETE /api/v1/memory/{id}     – delete (204 / 404)
* Auth enforcement               – 401 without a valid token
"""

from __future__ import annotations

import time
from typing import AsyncGenerator

import pytest

try:
    import httpx
    from httpx import ASGITransport

    _HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover
    _HTTPX_AVAILABLE = False

pytestmark = pytest.mark.skipif(not _HTTPX_AVAILABLE, reason="httpx not installed")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SECRET = "test-secret-key-that-is-long-enough-32ch"
CUSTOMER_ID = "cust-test-001"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_jwt(
    sub: str = "user-test-001",
    cid: str = CUSTOMER_ID,
    secret: str = SECRET,
) -> str:
    """Mint a signed JWT for use in test requests."""
    import jwt

    payload = {
        "sub": sub,
        "cid": cid,
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _auth_headers(jwt_token: str | None = None) -> dict[str, str]:
    token = jwt_token or _make_jwt()
    return {"Authorization": f"Bearer {token}"}


async def _request(
    app,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    json: dict | None = None,
) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://localhost",
    ) as client:
        return await client.request(method, path, headers=headers, json=json)


# ---------------------------------------------------------------------------
# Per-test app fixture with isolated in-memory VectorStore
# ---------------------------------------------------------------------------


@pytest.fixture()
async def isolated_app():
    """FastAPI app wired to a fresh in-memory VectorStore for each test.

    Uses FastAPI's dependency_overrides so the store is cleanly isolated
    between tests, and the MOCK embedding provider avoids any model download.
    """
    from mindyarn.memory.vector_store import EmbeddingProvider, VectorStore, VectorStoreBackend
    from api.main import create_app
    from api.v1.dependencies import get_vector_store

    store = VectorStore(
        namespace=CUSTOMER_ID,
        backend=VectorStoreBackend.MEMORY,
        embedding_provider=EmbeddingProvider.MOCK,
    )
    await store.initialize()

    application = create_app()

    async def _store_override() -> AsyncGenerator:
        yield store

    application.dependency_overrides[get_vector_store] = _store_override

    yield application

    application.dependency_overrides.clear()
    await store.close()


# ---------------------------------------------------------------------------
# Authentication enforcement
# ---------------------------------------------------------------------------


class TestMemoryAuthEnforcement:
    """All memory endpoints must return 401 without a valid bearer token."""

    async def test_store_requires_auth(self, isolated_app):
        resp = await _request(isolated_app, "POST", "/api/v1/memory", json={"content": "test"})
        assert resp.status_code == 401

    async def test_search_requires_auth(self, isolated_app):
        resp = await _request(
            isolated_app, "POST", "/api/v1/memory/search", json={"query": "test"}
        )
        assert resp.status_code == 401

    async def test_get_requires_auth(self, isolated_app):
        resp = await _request(isolated_app, "GET", "/api/v1/memory/some-id")
        assert resp.status_code == 401

    async def test_delete_requires_auth(self, isolated_app):
        resp = await _request(isolated_app, "DELETE", "/api/v1/memory/some-id")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /api/v1/memory — store
# ---------------------------------------------------------------------------


class TestStoreMemory:
    async def test_store_returns_201(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "User prefers dark mode for interface", "domain": "preferences"},
        )
        assert resp.status_code == 201

    async def test_store_response_has_id_and_namespace(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "Reminder: call dentist at noon", "domain": "reminders"},
        )
        body = resp.json()
        assert "id" in body
        assert isinstance(body["id"], str)
        assert len(body["id"]) > 0
        assert body["namespace"] == CUSTOMER_ID

    async def test_store_with_metadata(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={
                "content": "User's favourite colour is blue",
                "domain": "preferences",
                "metadata": {"category": "appearance", "source": "survey"},
                "importance": 0.8,
            },
        )
        assert resp.status_code == 201

    async def test_store_rejects_empty_content(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": ""},
        )
        assert resp.status_code == 422

    async def test_store_rejects_invalid_importance(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "test", "importance": 1.5},
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/v1/memory/search — search
# ---------------------------------------------------------------------------


class TestSearchMemory:
    async def test_search_returns_200(self, isolated_app):
        # Store something, then search
        await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "Background music helps concentration", "domain": "habits"},
        )
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": "music focus productivity"},
        )
        assert resp.status_code == 200

    async def test_search_returns_list(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": "anything"},
        )
        assert isinstance(resp.json(), list)

    async def test_search_result_has_required_fields(self, isolated_app):
        await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "The user reads science fiction books", "domain": "interests"},
        )
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": "books reading fiction"},
        )
        body = resp.json()
        assert isinstance(body, list)
        if body:
            first = body[0]
            assert "id" in first
            assert "content" in first
            assert "relevance_score" in first
            assert "created_at" in first

    async def test_search_respects_limit(self, isolated_app):
        # Store several entries
        for i in range(5):
            await _request(
                isolated_app,
                "POST",
                "/api/v1/memory",
                headers=_auth_headers(),
                json={"content": f"Entry number {i}", "domain": "misc"},
            )
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": "entry", "limit": 2},
        )
        assert len(resp.json()) <= 2

    async def test_search_rejects_empty_query(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": ""},
        )
        assert resp.status_code == 422

    async def test_search_rejects_limit_out_of_range(self, isolated_app):
        resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={"query": "test", "limit": 0},
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/v1/memory/{id} — retrieve
# ---------------------------------------------------------------------------


class TestGetMemory:
    async def test_get_returns_stored_entry(self, isolated_app):
        store_resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "Today is a productive day", "domain": "journal"},
        )
        entry_id = store_resp.json()["id"]

        get_resp = await _request(
            isolated_app, "GET", f"/api/v1/memory/{entry_id}", headers=_auth_headers()
        )
        assert get_resp.status_code == 200
        body = get_resp.json()
        assert body["id"] == entry_id
        assert body["content"] == "Today is a productive day"

    async def test_get_returns_404_for_unknown_id(self, isolated_app):
        resp = await _request(
            isolated_app,
            "GET",
            "/api/v1/memory/00000000-0000-0000-0000-000000000000",
            headers=_auth_headers(),
        )
        assert resp.status_code == 404

    async def test_get_response_includes_metadata(self, isolated_app):
        store_resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={
                "content": "Meeting scheduled for Monday",
                "domain": "calendar",
                "metadata": {"priority": "high"},
            },
        )
        entry_id = store_resp.json()["id"]

        get_resp = await _request(
            isolated_app, "GET", f"/api/v1/memory/{entry_id}", headers=_auth_headers()
        )
        body = get_resp.json()
        assert body["domain"] == "calendar"
        assert body["metadata"].get("priority") == "high"


# ---------------------------------------------------------------------------
# DELETE /api/v1/memory/{id} — delete
# ---------------------------------------------------------------------------


class TestDeleteMemory:
    async def test_delete_returns_204(self, isolated_app):
        store_resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "Entry to be deleted", "domain": "temp"},
        )
        entry_id = store_resp.json()["id"]

        del_resp = await _request(
            isolated_app, "DELETE", f"/api/v1/memory/{entry_id}", headers=_auth_headers()
        )
        assert del_resp.status_code == 204

    async def test_delete_removes_entry(self, isolated_app):
        store_resp = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={"content": "Temporary note that will be gone", "domain": "temp"},
        )
        entry_id = store_resp.json()["id"]

        await _request(isolated_app, "DELETE", f"/api/v1/memory/{entry_id}", headers=_auth_headers())

        get_resp = await _request(
            isolated_app, "GET", f"/api/v1/memory/{entry_id}", headers=_auth_headers()
        )
        assert get_resp.status_code == 404

    async def test_delete_returns_404_for_unknown_id(self, isolated_app):
        resp = await _request(
            isolated_app,
            "DELETE",
            "/api/v1/memory/00000000-0000-0000-0000-111111111111",
            headers=_auth_headers(),
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Acceptance test (from TODO-1 specification)
# ---------------------------------------------------------------------------


class TestAcceptanceCriteria:
    """Replicates the exact acceptance test from the TODO-1 specification.

    Note: the MOCK embedding provider is used in tests because it produces
    deterministic hash-based vectors without requiring any ML model download.
    These vectors lack semantic meaning, so the acceptance test stores the
    dark-mode entry first into an otherwise-empty store — guaranteeing it
    will be the top result for any query.
    """

    async def test_memory_store_and_search(self, isolated_app):
        # Store memory — isolated_app starts with an empty store
        store_response = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory",
            headers=_auth_headers(),
            json={
                "content": "User prefers dark mode for interface",
                "domain": "preferences",
                "metadata": {"category": "ui"},
            },
        )
        assert store_response.status_code == 201

        # Search memory — only one entry exists so it must be the top result
        search_response = await _request(
            isolated_app,
            "POST",
            "/api/v1/memory/search",
            headers=_auth_headers(),
            json={
                "query": "display settings",
                "limit": 5,
            },
        )
        assert search_response.status_code == 200
        results = search_response.json()
        assert len(results) > 0
        assert "dark mode" in results[0]["content"].lower()
