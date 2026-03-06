"""mindyarn.agents.router – Domain-based request routing for the Master Agent.

This module implements the Router component described in MindYarn Specification
Section 4.2 (Master Agent responsibilities: routing, delegation, aggregation).

The Router maps parsed requests to the most appropriate registered agent(s)
using domain keywords, declared capabilities, and configurable strategies.

Routing strategies
------------------
``DOMAIN``
    Match by keyword/domain affinity (default).  Fast and deterministic.
``CAPABILITY``
    Match by the capability tags declared in the agent's ``AgentConfig``.
``BROADCAST``
    Fan-out to all registered agents; useful for exploratory queries.
``LOAD_BALANCED``
    Round-robin among agents that match the domain filter.
``FALLBACK``
    Route to a designated fallback agent when no primary match is found.

Example::

    from mindyarn.agents.agent_registry import AgentRegistry
    from mindyarn.agents.router import Router, RoutingStrategy

    registry = AgentRegistry()
    router = Router(registry)

    decision = await router.route("What is my revenue this month?")
    assert decision.agent_id is not None
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mindyarn.agents.agent_registry import AgentRegistry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class RoutingStrategy(str, Enum):
    """How the router selects the target agent(s).

    Attributes:
        DOMAIN: Match agents by domain keyword affinity.
        CAPABILITY: Match by declared capability tags.
        BROADCAST: Route to all registered agents simultaneously.
        LOAD_BALANCED: Round-robin among domain-matching agents.
        FALLBACK: Use the designated fallback agent.
    """

    DOMAIN = "domain"
    CAPABILITY = "capability"
    BROADCAST = "broadcast"
    LOAD_BALANCED = "load_balanced"
    FALLBACK = "fallback"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class RoutingError(Exception):
    """Raised when no suitable agent can be found for a request.

    Args:
        message: Human-readable description of the failure.
        query: The original query that could not be routed.
    """

    def __init__(self, message: str, *, query: str = "") -> None:
        super().__init__(message)
        self.query = query


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class RouteDecision:
    """The outcome of a routing operation.

    Attributes:
        agent_id: Identifier of the primary target agent.
        agent_type: Type label of the target agent.
        strategy: The routing strategy that produced this decision.
        confidence: Score in ``[0.0, 1.0]`` indicating routing certainty.
        secondary_agent_ids: Additional agents for broadcast/fallback routing.
        metadata: Arbitrary key-value pairs for downstream use.
    """

    agent_id: str
    agent_type: str
    strategy: RoutingStrategy
    confidence: float = 1.0
    secondary_agent_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Domain keyword map
# ---------------------------------------------------------------------------

#: Maps a canonical domain label to a set of indicative keywords.
#: Keywords are matched case-insensitively against the query.
_DOMAIN_KEYWORDS: dict[str, list[str]] = {
    "business": [
        "revenue", "sales", "invoice", "customer", "profit", "expense",
        "payment", "contract", "financial", "budget", "forecast",
        "income", "client", "account", "billing", "cash", "money",
    ],
    "personal": [
        "calendar", "schedule", "reminder", "appointment", "habit",
        "goal", "health", "family", "friend", "personal", "todo",
        "task", "fitness", "mood", "note",
    ],
    "research": [
        "research", "study", "paper", "article", "reference", "cite",
        "literature", "analysis", "data", "finding", "experiment",
        "hypothesis", "source", "fact",
    ],
    "creative": [
        "write", "story", "poem", "blog", "content", "creative",
        "draft", "edit", "design", "brainstorm", "idea", "narrative",
    ],
    "technical": [
        "code", "bug", "error", "debug", "deploy", "server", "api",
        "database", "script", "programming", "software", "architecture",
        "performance", "test", "build",
    ],
    "communication": [
        "email", "message", "reply", "send", "contact", "meeting",
        "slack", "notification", "letter", "respond",
    ],
    "project": [
        "project", "milestone", "deadline", "sprint", "ticket",
        "issue", "backlog", "roadmap", "kanban", "progress", "team",
    ],
}


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


class Router:
    """Routes incoming requests to the appropriate registered agent.

    The Router queries the :class:`~mindyarn.agents.agent_registry.AgentRegistry`
    for available agents and selects the best match using the configured
    strategy.

    Args:
        registry: The agent registry to query for available agents.
        default_strategy: Routing strategy to use when none is specified.
        fallback_agent_type: Agent type to use when no primary match is found.

    Example::

        router = Router(registry, default_strategy=RoutingStrategy.DOMAIN)
        decision = await router.route("summarise my emails", strategy=RoutingStrategy.CAPABILITY)
    """

    def __init__(
        self,
        registry: AgentRegistry,
        *,
        default_strategy: RoutingStrategy = RoutingStrategy.DOMAIN,
        fallback_agent_type: str = "personal",
    ) -> None:
        self._registry = registry
        self._default_strategy = default_strategy
        self._fallback_agent_type = fallback_agent_type
        self._rr_index: dict[str, int] = {}  # round-robin state per domain

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def route(
        self,
        query: str,
        *,
        required_capabilities: list[str] | None = None,
        strategy: RoutingStrategy | None = None,
    ) -> RouteDecision:
        """Select the best agent for the given query.

        Args:
            query: Natural-language query or request text.
            required_capabilities: Optional list of capability tags that the
                target agent must declare.  Only used by the ``CAPABILITY``
                strategy.
            strategy: Override the router's default strategy for this call.

        Returns:
            A :class:`RouteDecision` describing the selected agent.

        Raises:
            RoutingError: If no suitable agent is registered and there is no
                fallback available.
        """
        effective_strategy = strategy or self._default_strategy

        if effective_strategy == RoutingStrategy.BROADCAST:
            return await self._route_broadcast(query)

        if effective_strategy == RoutingStrategy.CAPABILITY:
            return await self._route_by_capability(query, required_capabilities or [])

        if effective_strategy == RoutingStrategy.LOAD_BALANCED:
            return await self._route_load_balanced(query)

        if effective_strategy == RoutingStrategy.FALLBACK:
            return await self._route_fallback(query)

        # Default: DOMAIN
        return await self._route_by_domain(query)

    async def route_to_agent(self, agent_id: str, query: str) -> RouteDecision:
        """Route directly to a specific agent by ID.

        Args:
            agent_id: Target agent identifier.
            query: The query being routed (for logging / metadata).

        Returns:
            A :class:`RouteDecision` with ``strategy=FALLBACK`` pointing at
            the named agent.

        Raises:
            RoutingError: If the agent is not registered.
        """
        entry = self._registry.get(agent_id)
        if entry is None:
            raise RoutingError(
                f"Agent {agent_id!r} is not registered.",
                query=query,
            )
        return RouteDecision(
            agent_id=entry.agent_id,
            agent_type=entry.agent_type,
            strategy=RoutingStrategy.FALLBACK,
            confidence=1.0,
            metadata={"direct": True},
        )

    # ------------------------------------------------------------------
    # Strategy implementations
    # ------------------------------------------------------------------

    async def _route_by_domain(self, query: str) -> RouteDecision:
        """Select agent by domain keyword matching."""
        scores = self._score_domains(query)
        if not scores:
            return await self._route_fallback(query)

        # Best matching domain
        best_domain = max(scores, key=lambda d: scores[d])
        best_score = scores[best_domain]

        candidates = self._registry.list_by_type(best_domain)
        if not candidates:
            # No agent registered for this domain; try fallback
            logger.debug(
                "router.domain_miss",
                domain=best_domain,
                score=best_score,
                query_preview=query[:60],
            )
            return await self._route_fallback(query)

        target = candidates[0]
        logger.debug(
            "router.domain_hit",
            agent_id=target.agent_id,
            domain=best_domain,
            score=best_score,
        )
        return RouteDecision(
            agent_id=target.agent_id,
            agent_type=target.agent_type,
            strategy=RoutingStrategy.DOMAIN,
            confidence=min(1.0, best_score / 3.0),  # normalise
            metadata={"domain": best_domain, "keyword_score": best_score},
        )

    async def _route_by_capability(
        self,
        query: str,
        required_capabilities: list[str],
    ) -> RouteDecision:
        """Select agent by declared capability tags."""
        if not required_capabilities:
            # Fall through to domain routing when no caps specified
            return await self._route_by_domain(query)

        matches = self._registry.list_by_capability(required_capabilities)
        if not matches:
            logger.debug(
                "router.capability_miss",
                caps=required_capabilities,
                query_preview=query[:60],
            )
            return await self._route_fallback(query)

        target = matches[0]
        return RouteDecision(
            agent_id=target.agent_id,
            agent_type=target.agent_type,
            strategy=RoutingStrategy.CAPABILITY,
            confidence=1.0,
            metadata={"matched_capabilities": required_capabilities},
        )

    async def _route_broadcast(self, query: str) -> RouteDecision:
        """Fan-out to all registered agents."""
        all_entries = self._registry.list_all()
        if not all_entries:
            raise RoutingError("No agents registered for broadcast.", query=query)

        primary = all_entries[0]
        secondary = [e.agent_id for e in all_entries[1:]]
        return RouteDecision(
            agent_id=primary.agent_id,
            agent_type=primary.agent_type,
            strategy=RoutingStrategy.BROADCAST,
            confidence=1.0,
            secondary_agent_ids=secondary,
            metadata={"broadcast_count": len(all_entries)},
        )

    async def _route_load_balanced(self, query: str) -> RouteDecision:
        """Round-robin among domain-matching agents."""
        scores = self._score_domains(query)
        best_domain = max(scores, key=lambda d: scores[d]) if scores else self._fallback_agent_type
        candidates = self._registry.list_by_type(best_domain)

        if not candidates:
            return await self._route_fallback(query)

        idx = self._rr_index.get(best_domain, 0) % len(candidates)
        self._rr_index[best_domain] = idx + 1
        target = candidates[idx]
        return RouteDecision(
            agent_id=target.agent_id,
            agent_type=target.agent_type,
            strategy=RoutingStrategy.LOAD_BALANCED,
            confidence=1.0,
            metadata={"domain": best_domain, "rr_index": idx},
        )

    async def _route_fallback(self, query: str) -> RouteDecision:
        """Route to the designated fallback agent type."""
        candidates = self._registry.list_by_type(self._fallback_agent_type)
        if candidates:
            target = candidates[0]
            return RouteDecision(
                agent_id=target.agent_id,
                agent_type=target.agent_type,
                strategy=RoutingStrategy.FALLBACK,
                confidence=0.5,
                metadata={"fallback": True},
            )

        # Last resort: any registered agent
        all_entries = self._registry.list_all()
        if all_entries:
            target = all_entries[0]
            return RouteDecision(
                agent_id=target.agent_id,
                agent_type=target.agent_type,
                strategy=RoutingStrategy.FALLBACK,
                confidence=0.3,
                metadata={"fallback": True, "last_resort": True},
            )

        raise RoutingError(
            "No agents are registered; cannot route request.",
            query=query,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _score_domains(self, query: str) -> dict[str, int]:
        """Count keyword hits per domain for the given query.

        Args:
            query: Raw query text.

        Returns:
            Mapping of domain label to hit count (only non-zero entries).
        """
        lower_query = query.lower()
        scores: dict[str, int] = {}
        for domain, keywords in _DOMAIN_KEYWORDS.items():
            count = sum(1 for kw in keywords if kw in lower_query)
            if count > 0:
                scores[domain] = count
        return scores
