"""Agent Status API endpoints.

Implements TODO-7: Add Agent Status API Endpoint.

Exposes the agent registry and per-agent statistics through three read-only
endpoints:

    GET /api/v1/agents               – List all registered agents
    GET /api/v1/agents/{agent_id}    – Get full agent details
    GET /api/v1/agents/{agent_id}/status – Get agent health/status

All endpoints require a valid JWT bearer token.  The master-agent stack is
initialised lazily on first request (same pattern as the chat endpoint).
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import TokenPayload
from api.v1.dependencies import get_current_user
from api.v1.schemas.agents import (
    AgentConfigurationSchema,
    AgentDetailResponse,
    AgentListResponse,
    AgentStatisticsSchema,
    AgentStatusResponse,
    AgentSummary,
)
from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Constants used for health classification
# ---------------------------------------------------------------------------

_ERROR_RATE_DEGRADED_THRESHOLD = 0.10  # 10 % of requests in last hour
_ERROR_RATE_UNHEALTHY_THRESHOLD = 0.50  # 50 % of requests in last hour
_MIN_REQUESTS_FOR_HEALTH_EVAL = 5       # ignore error rate when sample is tiny


# ---------------------------------------------------------------------------
# Registry access helpers
# ---------------------------------------------------------------------------


def _get_registry() -> AgentRegistry:
    """Return the shared :class:`~mindyarn.agents.agent_registry.AgentRegistry`.

    Accesses the module-level registry that is created when the master-agent
    stack is initialised by the chat endpoint's ``_get_master_agent()`` helper.
    If the stack has not been initialised yet this function returns an empty
    registry so that the agents endpoint can respond with an empty list rather
    than a 503.

    Returns:
        The active :class:`~mindyarn.agents.agent_registry.AgentRegistry`
        instance, or a fresh empty registry when the stack is uninitialised.
    """
    try:
        from api.v1.endpoints.chat import _master_agent  # noqa: PLC0415

        if _master_agent is not None:
            # MasterAgent stores its registry in _registry
            registry: AgentRegistry = _master_agent._registry  # type: ignore[attr-defined]
            return registry
    except Exception as exc:  # noqa: BLE001
        logger.debug("agents._get_registry.fallback error=%s", exc)

    return AgentRegistry()


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------


def _stats_schema(entry: RegistryEntry) -> AgentStatisticsSchema:
    """Convert a :class:`~mindyarn.agents.agent_registry.RegistryEntry` statistics
    object into the Pydantic schema used by the API.

    Args:
        entry: The registry entry whose statistics should be serialised.

    Returns:
        A populated :class:`~api.v1.schemas.agents.AgentStatisticsSchema`.
    """
    stats = entry.statistics
    return AgentStatisticsSchema(
        total_requests=stats.total_requests,
        successful_requests=stats.successful_requests,
        failed_requests=stats.failed_requests,
        avg_response_time_ms=stats.avg_response_time_ms,
        total_tokens_used=stats.total_tokens_used,
        last_activity=(
            stats.last_activity.isoformat() if stats.last_activity is not None else None
        ),
    )


def _entry_status_label(entry: RegistryEntry) -> str:
    """Return a human-readable status label for a registry entry.

    Args:
        entry: The registry entry to inspect.

    Returns:
        ``"active"`` when ``entry.is_active`` is ``True``, otherwise
        ``"inactive"``.
    """
    return "active" if entry.is_active else "inactive"


def _lifecycle_phase(entry: RegistryEntry) -> str:
    """Derive a lifecycle phase label from a registry entry.

    Because :class:`~mindyarn.agents.agent_registry.RegistryEntry` does not
    store the full :class:`~mindyarn.base.AgentState` (it lives in the agent
    process, not the registry), we approximate from ``is_active`` and
    ``last_active_at``.

    Args:
        entry: The registry entry to inspect.

    Returns:
        A lifecycle phase string: ``"active"``, ``"idle"``, or
        ``"stopped"``.
    """
    if not entry.is_active:
        return "stopped"
    if entry.last_active_at is not None:
        return "active"
    return "idle"


def _health_label(entry: RegistryEntry) -> str:
    """Derive a health label from an entry's recent error rate.

    Uses a 1-hour error window compared against total requests over the same
    period.  When fewer than :data:`_MIN_REQUESTS_FOR_HEALTH_EVAL` requests
    have been processed the agent is considered healthy by default.

    Args:
        entry: The registry entry to inspect.

    Returns:
        ``"healthy"``, ``"degraded"``, or ``"unhealthy"``.
    """
    stats = entry.statistics
    total = stats.total_requests
    if total < _MIN_REQUESTS_FOR_HEALTH_EVAL:
        return "healthy"

    errors_1hr = stats.error_count_in_window(3600)
    # Use recent error count as a proxy for recent error rate.
    # We don't track the request count in the window, so compare against
    # total (conservative – will over-report health for long-running agents).
    rate = errors_1hr / max(total, 1)

    if rate >= _ERROR_RATE_UNHEALTHY_THRESHOLD:
        return "unhealthy"
    if rate >= _ERROR_RATE_DEGRADED_THRESHOLD:
        return "degraded"
    return "healthy"


# ---------------------------------------------------------------------------
# GET /api/v1/agents
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=AgentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List all registered agents",
    description=(
        "Return a summary of every agent currently registered in the agent "
        "registry, including their status, capabilities, and runtime statistics."
    ),
)
async def list_agents(
    _user: Annotated[TokenPayload, Depends(get_current_user)],
) -> AgentListResponse:
    """List all agents known to the runtime registry.

    Args:
        _user: Authenticated token payload (injected by ``get_current_user``).

    Returns:
        An :class:`~api.v1.schemas.agents.AgentListResponse` containing a
        summary for each registered agent.
    """
    registry = _get_registry()
    entries = registry.list_all(include_inactive=True)

    summaries = [
        AgentSummary(
            agent_id=entry.agent_id,
            agent_type=entry.agent_type,
            status=_entry_status_label(entry),
            capabilities=list(entry.capabilities),
            statistics=_stats_schema(entry),
        )
        for entry in entries
    ]

    logger.debug(
        "agents.list_agents count=%d user=%s",
        len(summaries),
        _user.sub,
    )
    return AgentListResponse(agents=summaries)


# ---------------------------------------------------------------------------
# GET /api/v1/agents/{agent_id}
# ---------------------------------------------------------------------------


@router.get(
    "/{agent_id}",
    response_model=AgentDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get full agent details",
    description=(
        "Return the complete details of a single registered agent, including "
        "its configuration, capabilities, lifecycle phase, and statistics."
    ),
)
async def get_agent(
    agent_id: str,
    _user: Annotated[TokenPayload, Depends(get_current_user)],
) -> AgentDetailResponse:
    """Get the full details of a specific agent by ID.

    Args:
        agent_id: The unique identifier of the agent to look up.
        _user: Authenticated token payload.

    Returns:
        An :class:`~api.v1.schemas.agents.AgentDetailResponse` with full
        agent details.

    Raises:
        HTTPException: 404 if the agent is not registered.
    """
    registry = _get_registry()
    entry = registry.get(agent_id)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent '{agent_id}' not found.",
        )

    # Extract configuration from metadata (populated by chat.py when the
    # master-agent stack is built) with safe fallbacks.
    meta = entry.metadata
    configuration = AgentConfigurationSchema(
        memory_namespace=entry.memory_namespace,
        autonomy_level=meta.get("autonomy_level", "supervised"),
        max_actions_per_session=int(meta.get("max_actions_per_session", 10)),
    )

    logger.debug(
        "agents.get_agent agent_id=%s user=%s",
        agent_id,
        _user.sub,
    )
    return AgentDetailResponse(
        agent_id=entry.agent_id,
        agent_type=entry.agent_type,
        version=meta.get("version", "1.0.0"),
        status=_entry_status_label(entry),
        lifecycle_phase=_lifecycle_phase(entry),
        capabilities=list(entry.capabilities),
        configuration=configuration,
        statistics=_stats_schema(entry),
    )


# ---------------------------------------------------------------------------
# GET /api/v1/agents/{agent_id}/status
# ---------------------------------------------------------------------------


@router.get(
    "/{agent_id}/status",
    response_model=AgentStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get agent health and status",
    description=(
        "Return a lightweight health and status snapshot for a single agent, "
        "including recent error counts and the last response time."
    ),
)
async def get_agent_status(
    agent_id: str,
    _user: Annotated[TokenPayload, Depends(get_current_user)],
) -> AgentStatusResponse:
    """Get the health status of a specific agent.

    Args:
        agent_id: The unique identifier of the agent to inspect.
        _user: Authenticated token payload.

    Returns:
        An :class:`~api.v1.schemas.agents.AgentStatusResponse` with the
        agent's current health and error counts.

    Raises:
        HTTPException: 404 if the agent is not registered.
        HTTPException: 503 if the agent is registered but marked inactive.
    """
    registry = _get_registry()
    entry = registry.get(agent_id)

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent '{agent_id}' not found.",
        )

    if not entry.is_active:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Agent '{agent_id}' is currently unavailable.",
        )

    stats = entry.statistics
    logger.debug(
        "agents.get_agent_status agent_id=%s user=%s",
        agent_id,
        _user.sub,
    )
    return AgentStatusResponse(
        agent_id=entry.agent_id,
        status=_entry_status_label(entry),
        lifecycle_phase=_lifecycle_phase(entry),
        health=_health_label(entry),
        last_request_time=(
            stats.last_activity.isoformat() if stats.last_activity is not None else None
        ),
        last_response_time_ms=stats.last_response_time_ms,
        error_count_5min=stats.error_count_in_window(300),
        error_count_1hr=stats.error_count_in_window(3600),
    )
