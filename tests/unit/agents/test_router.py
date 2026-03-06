"""
Unit tests for mindyarn.agents.router
======================================
Tests cover:
    - RoutingStrategy enum values
    - RouteDecision dataclass
    - RoutingError exception
    - Router.route() with DOMAIN strategy (hits and misses)
    - Router.route() with CAPABILITY strategy
    - Router.route() with BROADCAST strategy
    - Router.route() with LOAD_BALANCED strategy
    - Router.route() with FALLBACK strategy
    - Router.route_to_agent() direct routing
    - Fallback chain when no primary match is found
    - RoutingError raised when no agents registered
    - Domain keyword scoring helpers
"""

from __future__ import annotations

import pytest

from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry
from mindyarn.agents.router import RouteDecision, Router, RoutingError, RoutingStrategy


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def registry() -> AgentRegistry:
    """Empty registry for each test."""
    return AgentRegistry()


@pytest.fixture()
def populated_registry() -> AgentRegistry:
    """Registry with one agent per major domain."""
    reg = AgentRegistry()
    for agent_type in ("business", "personal", "research", "technical", "communication"):
        reg.register(
            RegistryEntry(
                agent_id=f"{agent_type}-001",
                agent_type=agent_type,
                capabilities=[agent_type, f"{agent_type}_query"],
            )
        )
    return reg


@pytest.fixture()
def router(populated_registry: AgentRegistry) -> Router:
    return Router(populated_registry, default_strategy=RoutingStrategy.DOMAIN)


# ---------------------------------------------------------------------------
# RoutingStrategy enum
# ---------------------------------------------------------------------------


class TestRoutingStrategy:
    def test_all_expected_values_exist(self) -> None:
        expected = {"domain", "capability", "broadcast", "load_balanced", "fallback"}
        actual = {s.value for s in RoutingStrategy}
        assert expected == actual

    def test_is_string_enum(self) -> None:
        assert RoutingStrategy.DOMAIN == "domain"


# ---------------------------------------------------------------------------
# RouteDecision dataclass
# ---------------------------------------------------------------------------


class TestRouteDecision:
    def test_construction_required_fields(self) -> None:
        d = RouteDecision(
            agent_id="biz-001",
            agent_type="business",
            strategy=RoutingStrategy.DOMAIN,
        )
        assert d.agent_id == "biz-001"
        assert d.agent_type == "business"
        assert d.strategy == RoutingStrategy.DOMAIN

    def test_default_confidence(self) -> None:
        d = RouteDecision(agent_id="x", agent_type="y", strategy=RoutingStrategy.FALLBACK)
        assert d.confidence == 1.0

    def test_default_secondary_agent_ids_is_empty(self) -> None:
        d = RouteDecision(agent_id="x", agent_type="y", strategy=RoutingStrategy.DOMAIN)
        assert d.secondary_agent_ids == []

    def test_secondary_agent_ids_populated(self) -> None:
        d = RouteDecision(
            agent_id="x",
            agent_type="y",
            strategy=RoutingStrategy.BROADCAST,
            secondary_agent_ids=["a", "b"],
        )
        assert "a" in d.secondary_agent_ids


# ---------------------------------------------------------------------------
# RoutingError exception
# ---------------------------------------------------------------------------


class TestRoutingError:
    def test_message_is_str(self) -> None:
        err = RoutingError("no agents")
        assert str(err) == "no agents"

    def test_query_attribute(self) -> None:
        err = RoutingError("no match", query="my query")
        assert err.query == "my query"

    def test_default_query_is_empty_string(self) -> None:
        err = RoutingError("oops")
        assert err.query == ""


# ---------------------------------------------------------------------------
# Router – domain strategy
# ---------------------------------------------------------------------------


class TestRouterDomainStrategy:
    @pytest.mark.asyncio
    async def test_revenue_query_routes_to_business(self, router: Router) -> None:
        decision = await router.route("What's my revenue this month?")
        assert decision.agent_type == "business"
        assert decision.strategy == RoutingStrategy.DOMAIN

    @pytest.mark.asyncio
    async def test_calendar_query_routes_to_personal(self, router: Router) -> None:
        decision = await router.route("Schedule a meeting for tomorrow")
        assert decision.agent_type == "personal"

    @pytest.mark.asyncio
    async def test_code_query_routes_to_technical(self, router: Router) -> None:
        decision = await router.route("Fix the bug in my code")
        assert decision.agent_type == "technical"

    @pytest.mark.asyncio
    async def test_email_query_routes_to_communication(self, router: Router) -> None:
        decision = await router.route("Send an email to my client")
        assert decision.agent_type == "communication"

    @pytest.mark.asyncio
    async def test_confidence_in_valid_range(self, router: Router) -> None:
        decision = await router.route("What is my revenue?")
        assert 0.0 <= decision.confidence <= 1.0

    @pytest.mark.asyncio
    async def test_agent_id_is_set(self, router: Router) -> None:
        decision = await router.route("revenue report for this month")
        assert decision.agent_id != ""

    @pytest.mark.asyncio
    async def test_metadata_contains_domain(self, router: Router) -> None:
        decision = await router.route("invoice payment processing")
        assert "domain" in decision.metadata


# ---------------------------------------------------------------------------
# Router – capability strategy
# ---------------------------------------------------------------------------


class TestRouterCapabilityStrategy:
    @pytest.mark.asyncio
    async def test_routes_by_capability_match(self, router: Router) -> None:
        decision = await router.route(
            "business query",
            required_capabilities=["business"],
            strategy=RoutingStrategy.CAPABILITY,
        )
        assert decision.agent_type == "business"
        assert decision.strategy == RoutingStrategy.CAPABILITY

    @pytest.mark.asyncio
    async def test_falls_through_to_domain_when_no_caps_specified(
        self, router: Router
    ) -> None:
        decision = await router.route(
            "revenue report",
            required_capabilities=[],
            strategy=RoutingStrategy.CAPABILITY,
        )
        # Falls through to domain routing
        assert decision.agent_type == "business"

    @pytest.mark.asyncio
    async def test_fallback_when_capability_not_found(
        self, router: Router
    ) -> None:
        # "unicorn" capability doesn't exist → fallback to personal
        decision = await router.route(
            "do something",
            required_capabilities=["unicorn_capability_xyz"],
            strategy=RoutingStrategy.CAPABILITY,
        )
        # Should use fallback (personal or any registered)
        assert decision.agent_id != ""


# ---------------------------------------------------------------------------
# Router – broadcast strategy
# ---------------------------------------------------------------------------


class TestRouterBroadcastStrategy:
    @pytest.mark.asyncio
    async def test_primary_agent_id_set(self, router: Router) -> None:
        decision = await router.route("hello", strategy=RoutingStrategy.BROADCAST)
        assert decision.agent_id != ""
        assert decision.strategy == RoutingStrategy.BROADCAST

    @pytest.mark.asyncio
    async def test_secondary_agent_ids_populated(self, router: Router) -> None:
        decision = await router.route("broadcast this", strategy=RoutingStrategy.BROADCAST)
        # Should have more than just the primary
        assert len(decision.secondary_agent_ids) > 0

    @pytest.mark.asyncio
    async def test_broadcast_count_in_metadata(self, router: Router) -> None:
        decision = await router.route("broadcast", strategy=RoutingStrategy.BROADCAST)
        assert "broadcast_count" in decision.metadata

    @pytest.mark.asyncio
    async def test_broadcast_raises_when_no_agents(self, registry: AgentRegistry) -> None:
        empty_router = Router(registry)
        with pytest.raises(RoutingError):
            await empty_router.route("anything", strategy=RoutingStrategy.BROADCAST)


# ---------------------------------------------------------------------------
# Router – load balanced strategy
# ---------------------------------------------------------------------------


class TestRouterLoadBalancedStrategy:
    @pytest.mark.asyncio
    async def test_routes_successfully(self, router: Router) -> None:
        decision = await router.route(
            "invoice payment", strategy=RoutingStrategy.LOAD_BALANCED
        )
        assert decision.agent_id != ""
        assert decision.strategy == RoutingStrategy.LOAD_BALANCED

    @pytest.mark.asyncio
    async def test_round_robin_cycles(self, registry: AgentRegistry) -> None:
        """With two business agents, the router should alternate between them."""
        registry.register(RegistryEntry(agent_id="biz-1", agent_type="business"))
        registry.register(RegistryEntry(agent_id="biz-2", agent_type="business"))
        lb_router = Router(registry)

        d1 = await lb_router.route("revenue", strategy=RoutingStrategy.LOAD_BALANCED)
        d2 = await lb_router.route("revenue", strategy=RoutingStrategy.LOAD_BALANCED)
        # The two decisions should target different agents
        assert d1.agent_id != d2.agent_id


# ---------------------------------------------------------------------------
# Router – fallback strategy
# ---------------------------------------------------------------------------


class TestRouterFallbackStrategy:
    @pytest.mark.asyncio
    async def test_routes_to_fallback_agent(self, router: Router) -> None:
        decision = await router.route("xyzzy", strategy=RoutingStrategy.FALLBACK)
        assert decision.agent_id != ""
        assert decision.strategy == RoutingStrategy.FALLBACK
        assert decision.metadata.get("fallback") is True

    @pytest.mark.asyncio
    async def test_raises_when_no_agents(self, registry: AgentRegistry) -> None:
        empty_router = Router(registry)
        with pytest.raises(RoutingError):
            await empty_router.route("anything", strategy=RoutingStrategy.FALLBACK)

    @pytest.mark.asyncio
    async def test_uses_last_resort_when_no_fallback_type(
        self, registry: AgentRegistry
    ) -> None:
        # Register only a "technical" agent; fallback type is "personal" (not present)
        registry.register(RegistryEntry(agent_id="tech-001", agent_type="technical"))
        fallback_router = Router(registry, fallback_agent_type="personal")
        decision = await fallback_router.route(
            "some obscure query", strategy=RoutingStrategy.FALLBACK
        )
        # Should use last-resort (technical agent)
        assert decision.agent_id == "tech-001"
        assert decision.metadata.get("last_resort") is True


# ---------------------------------------------------------------------------
# Router – direct routing
# ---------------------------------------------------------------------------


class TestRouterDirectRouting:
    @pytest.mark.asyncio
    async def test_route_to_agent_returns_correct_entry(
        self, router: Router
    ) -> None:
        decision = await router.route_to_agent("business-001", "revenue query")
        assert decision.agent_id == "business-001"
        assert decision.agent_type == "business"

    @pytest.mark.asyncio
    async def test_route_to_agent_raises_for_unknown_id(
        self, router: Router
    ) -> None:
        with pytest.raises(RoutingError, match="not registered"):
            await router.route_to_agent("nonexistent-999", "query")

    @pytest.mark.asyncio
    async def test_route_to_agent_uses_fallback_strategy_label(
        self, router: Router
    ) -> None:
        decision = await router.route_to_agent("personal-001", "schedule")
        assert decision.strategy == RoutingStrategy.FALLBACK


# ---------------------------------------------------------------------------
# Router – no agents raises RoutingError for domain strategy
# ---------------------------------------------------------------------------


class TestRouterEmptyRegistry:
    @pytest.mark.asyncio
    async def test_domain_with_no_agents_raises(self, registry: AgentRegistry) -> None:
        empty_router = Router(registry)
        with pytest.raises(RoutingError):
            await empty_router.route("what is my revenue?")
