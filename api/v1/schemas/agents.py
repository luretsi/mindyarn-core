"""Pydantic schemas for the Agent Status API.

These models are the canonical request/response contracts for
``GET /api/v1/agents``, ``GET /api/v1/agents/{agent_id}``, and
``GET /api/v1/agents/{agent_id}/status``.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Nested schemas
# ---------------------------------------------------------------------------


class AgentStatisticsSchema(BaseModel):
    """Serialisable representation of an agent's runtime statistics.

    Attributes:
        total_requests: Total number of requests processed.
        successful_requests: Number of requests that completed without error.
        failed_requests: Number of requests that raised an error.
        avg_response_time_ms: Rolling average response time in milliseconds,
            or ``None`` if no requests have been processed yet.
        total_tokens_used: Total LLM tokens consumed across all requests.
        last_activity: ISO-8601 UTC timestamp of the most recent request, or
            ``None`` if the agent has never handled a request.
    """

    total_requests: int = Field(0, ge=0)
    successful_requests: int = Field(0, ge=0)
    failed_requests: int = Field(0, ge=0)
    avg_response_time_ms: float | None = Field(None, description="Average response time in ms")
    total_tokens_used: int = Field(0, ge=0)
    last_activity: str | None = Field(None, description="ISO-8601 UTC timestamp of last activity")


class AgentConfigurationSchema(BaseModel):
    """Key configuration details exposed in the detailed agent response.

    Attributes:
        memory_namespace: Memory namespace scoped to this agent.
        autonomy_level: Agent autonomy level (e.g. ``"supervised"``).
        max_actions_per_session: Hard cap on actions per active session.
    """

    memory_namespace: str
    autonomy_level: str
    max_actions_per_session: int


# ---------------------------------------------------------------------------
# Primary response schemas
# ---------------------------------------------------------------------------


class AgentSummary(BaseModel):
    """Compact agent representation returned in list responses.

    Attributes:
        agent_id: Globally unique agent identifier.
        agent_type: Domain label (e.g. ``"business"``, ``"personal"``).
        status: Human-readable status string (``"active"`` or ``"inactive"``).
        capabilities: List of capability tags declared by this agent.
        statistics: Runtime statistics snapshot.
    """

    agent_id: str
    agent_type: str
    status: str = Field(description='Either "active" or "inactive"')
    capabilities: list[str] = Field(default_factory=list)
    statistics: AgentStatisticsSchema


class AgentListResponse(BaseModel):
    """Response body for ``GET /api/v1/agents``.

    Attributes:
        agents: List of agent summaries.
    """

    agents: list[AgentSummary]


class AgentDetailResponse(BaseModel):
    """Full agent detail returned by ``GET /api/v1/agents/{agent_id}``.

    Attributes:
        agent_id: Globally unique agent identifier.
        agent_type: Domain label.
        version: SemVer string for the agent implementation.
        status: Human-readable status string.
        lifecycle_phase: Current lifecycle state of the agent.
        capabilities: Capability tags declared by this agent.
        configuration: Key configuration parameters.
        statistics: Runtime statistics snapshot.
    """

    agent_id: str
    agent_type: str
    version: str = Field("1.0.0")
    status: str
    lifecycle_phase: str
    capabilities: list[str] = Field(default_factory=list)
    configuration: AgentConfigurationSchema
    statistics: AgentStatisticsSchema


class AgentStatusResponse(BaseModel):
    """Lightweight health/status response for ``GET /api/v1/agents/{agent_id}/status``.

    Attributes:
        agent_id: Globally unique agent identifier.
        status: Human-readable status string.
        lifecycle_phase: Current lifecycle state of the agent.
        health: Health label — ``"healthy"``, ``"degraded"``, or ``"unhealthy"``.
        last_request_time: ISO-8601 UTC timestamp of the most recent request.
        last_response_time_ms: Response time of the most recent request in ms.
        error_count_5min: Number of errors in the last 5 minutes.
        error_count_1hr: Number of errors in the last hour.
    """

    agent_id: str
    status: str
    lifecycle_phase: str
    health: str = Field(description='"healthy", "degraded", or "unhealthy"')
    last_request_time: str | None = Field(None, description="ISO-8601 UTC timestamp")
    last_response_time_ms: float | None = Field(None, description="Most recent response time in ms")
    error_count_5min: int = Field(0, ge=0)
    error_count_1hr: int = Field(0, ge=0)
