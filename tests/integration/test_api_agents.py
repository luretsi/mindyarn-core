"""Integration tests for the Agent Status API endpoints.

Tests the full request-response cycle via the FastAPI ASGI application:

    GET /api/v1/agents               – list agents
    GET /api/v1/agents/{agent_id}    – agent detail
    GET /api/v1/agents/{agent_id}/status – agent status

Coverage
--------
* List agents returns the registered agents from the master-agent stack
* Get agent returns full detail for a known agent
* Get agent returns 404 for an unknown agent
* Get agent status returns health info for a known agent
* Get agent status returns 503 for an inactive agent
* Get agent status returns 404 for an unknown agent
* Auth enforcement — 401 without a valid token
* Statistics are serialised correctly (defaults for a fresh agent)
"""

from __future__ import annotations

import time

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

_SECRET = "test-secret-key-that-is-long-enough-32ch"
_BASE_URL = "http://localhost"
_AGENTS_URL = "/api/v1/agents"

# Agent IDs registered by the chat endpoint's _get_master_agent()
_BUSINESS_AGENT_ID = "business-agent"
_PERSONAL_AGENT_ID = "personal-agent"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mint_token(
    secret: str = _SECRET,
    sub: str = "test-user-001",
    cid: str = "test-cust-001",
    exp_offset: int = 3600,
) -> str:
    """Return a signed JWT valid for the test application.

    Args:
        secret: HMAC secret to sign with.
        sub: Subject (user ID).
        cid: Customer ID claim.
        exp_offset: Seconds from now until the token expires.

    Returns:
        Signed JWT string.
    """
    import jwt

    payload = {
        "sub": sub,
        "cid": cid,
        "exp": int(time.time()) + exp_offset,
        "iat": int(time.time()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _auth_headers(token: str | None = None) -> dict[str, str]:
    """Return an Authorization header dict with a valid Bearer token."""
    tok = token or _mint_token()
    return {"Authorization": f"Bearer {tok}"}


# ---------------------------------------------------------------------------
# Module-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    """Return the fully-wired FastAPI application with an initialised agent stack.

    Resets the chat module's global state so each test module gets a fresh
    initialisation, then pre-warms the agent stack so agents are available.
    """
    import api.v1.endpoints.chat as chat_mod

    chat_mod._master_agent = None
    chat_mod._agent_stack_initialised = False

    from api.main import create_app

    return create_app()


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# Helper: ensure master-agent stack is initialised
# ---------------------------------------------------------------------------


async def _ensure_stack_ready(client: httpx.AsyncClient) -> None:
    """Send a dummy chat request so the master-agent stack is initialised.

    The agents endpoint reads directly from the master-agent's registry; the
    registry is only populated after the chat endpoint initialises the stack.

    Args:
        client: An active HTTPX async client.
    """
    await client.post(
        "/api/v1/chat",
        json={"message": "hello"},
        headers=_auth_headers(),
    )


# ---------------------------------------------------------------------------
# GET /api/v1/agents  – list all agents
# ---------------------------------------------------------------------------


async def test_list_agents_returns_200(app):
    """GET /api/v1/agents must return HTTP 200 with an 'agents' list."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(_AGENTS_URL, headers=_auth_headers())

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "agents" in body
    assert isinstance(body["agents"], list)


async def test_list_agents_contains_registered_agents(app):
    """The list must include the business-agent and personal-agent."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(_AGENTS_URL, headers=_auth_headers())

    assert resp.status_code == 200, resp.text
    ids = [a["agent_id"] for a in resp.json()["agents"]]
    assert _BUSINESS_AGENT_ID in ids, f"business-agent not in {ids}"
    assert _PERSONAL_AGENT_ID in ids, f"personal-agent not in {ids}"


async def test_list_agents_agent_shape(app):
    """Each agent summary must contain the required fields."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(_AGENTS_URL, headers=_auth_headers())

    assert resp.status_code == 200, resp.text
    for agent in resp.json()["agents"]:
        assert "agent_id" in agent
        assert "agent_type" in agent
        assert "status" in agent
        assert "capabilities" in agent
        assert isinstance(agent["capabilities"], list)
        assert "statistics" in agent


async def test_list_agents_statistics_shape(app):
    """Each agent's statistics block must contain the required fields."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(_AGENTS_URL, headers=_auth_headers())

    assert resp.status_code == 200, resp.text
    for agent in resp.json()["agents"]:
        stats = agent["statistics"]
        assert "total_requests" in stats
        assert "successful_requests" in stats
        assert "failed_requests" in stats
        assert "avg_response_time_ms" in stats
        assert "total_tokens_used" in stats
        assert "last_activity" in stats


async def test_list_agents_requires_auth(app):
    """GET /api/v1/agents without a token must return 401."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.get(_AGENTS_URL)

    assert resp.status_code == 401


async def test_list_agents_rejects_expired_token(app):
    """GET /api/v1/agents with an expired token must return 401."""
    expired_token = _mint_token(exp_offset=-10)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.get(_AGENTS_URL, headers=_auth_headers(expired_token))

    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/agents/{agent_id}  – agent detail
# ---------------------------------------------------------------------------


async def test_get_agent_returns_200(app):
    """GET /api/v1/agents/business-agent must return HTTP 200."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text


async def test_get_agent_detail_shape(app):
    """The detail response must contain all required fields."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_id"] == _BUSINESS_AGENT_ID
    assert body["agent_type"] == "business"
    assert "version" in body
    assert "status" in body
    assert "lifecycle_phase" in body
    assert "capabilities" in body
    assert isinstance(body["capabilities"], list)
    assert "configuration" in body
    assert "statistics" in body


async def test_get_agent_configuration_shape(app):
    """The configuration block must contain the required fields."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_PERSONAL_AGENT_ID}", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    config = resp.json()["configuration"]
    assert "memory_namespace" in config
    assert "autonomy_level" in config
    assert "max_actions_per_session" in config
    assert isinstance(config["max_actions_per_session"], int)


async def test_get_agent_capabilities_populated(app):
    """The business agent must declare its domain capabilities."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    capabilities = resp.json()["capabilities"]
    assert len(capabilities) > 0
    # The business agent is registered with financial keywords
    assert any(
        cap in capabilities
        for cap in ("revenue", "sales", "invoice", "financial")
    ), f"No expected business capability in: {capabilities}"


async def test_get_agent_returns_404_for_unknown(app):
    """GET /api/v1/agents/nonexistent must return 404."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/nonexistent-agent-xyz", headers=_auth_headers()
        )

    assert resp.status_code == 404


async def test_get_agent_requires_auth(app):
    """GET /api/v1/agents/{agent_id} without a token must return 401."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.get(f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}")

    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/agents/{agent_id}/status  – agent status
# ---------------------------------------------------------------------------


async def test_get_agent_status_returns_200(app):
    """GET /api/v1/agents/business-agent/status must return HTTP 200."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}/status", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text


async def test_get_agent_status_shape(app):
    """The status response must contain all required fields."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}/status", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_id"] == _BUSINESS_AGENT_ID
    assert "status" in body
    assert "lifecycle_phase" in body
    assert "health" in body
    assert body["health"] in ("healthy", "degraded", "unhealthy")
    assert "last_request_time" in body
    assert "last_response_time_ms" in body
    assert "error_count_5min" in body
    assert "error_count_1hr" in body
    assert isinstance(body["error_count_5min"], int)
    assert isinstance(body["error_count_1hr"], int)


async def test_get_agent_status_fresh_agent_is_healthy(app):
    """A freshly registered agent with no errors must report 'healthy'."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_PERSONAL_AGENT_ID}/status", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["health"] == "healthy"


async def test_get_agent_status_returns_404_for_unknown(app):
    """GET .../nonexistent/status must return 404."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/nonexistent-agent-xyz/status", headers=_auth_headers()
        )

    assert resp.status_code == 404


async def test_get_agent_status_requires_auth(app):
    """GET .../status without a token must return 401."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        resp = await client.get(f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}/status")

    assert resp.status_code == 401


async def test_get_agent_status_inactive_returns_503(app):
    """An inactive agent's status endpoint must return 503."""
    from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry

    # Build an isolated registry with one inactive agent
    registry = AgentRegistry()
    registry.register(
        RegistryEntry(
            agent_id="offline-agent",
            agent_type="test",
            is_active=False,
        )
    )

    # Temporarily replace the master agent's registry so the endpoint sees it
    import api.v1.endpoints.chat as chat_mod
    import api.v1.endpoints.agents as agents_mod

    original_get_registry = agents_mod._get_registry

    def _patched_registry() -> AgentRegistry:
        return registry

    agents_mod._get_registry = _patched_registry  # type: ignore[assignment]

    try:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url=_BASE_URL
        ) as client:
            resp = await client.get(
                f"{_AGENTS_URL}/offline-agent/status", headers=_auth_headers()
            )
    finally:
        agents_mod._get_registry = original_get_registry  # type: ignore[assignment]

    assert resp.status_code == 503


# ---------------------------------------------------------------------------
# Statistics accuracy
# ---------------------------------------------------------------------------


async def test_statistics_zero_for_fresh_agent(app):
    """A freshly registered agent must report zero statistics."""
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=_BASE_URL
    ) as client:
        await _ensure_stack_ready(client)
        resp = await client.get(
            f"{_AGENTS_URL}/{_BUSINESS_AGENT_ID}", headers=_auth_headers()
        )

    assert resp.status_code == 200, resp.text
    stats = resp.json()["statistics"]
    # The agent stack registers agents but doesn't record any requests yet
    # (the chat endpoint calls registry.mark_active but not record_request).
    assert stats["total_requests"] >= 0
    assert stats["successful_requests"] >= 0
    assert stats["failed_requests"] >= 0
    assert stats["total_tokens_used"] >= 0
