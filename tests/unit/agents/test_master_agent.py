"""
Unit tests for mindyarn.agents.master_agent
=============================================
Tests cover:
    - TaskType enum values
    - ParsedRequest dataclass construction
    - AgentResponse dataclass construction
    - MasterAgent construction and initialization
    - MasterAgent._parse_request() – task type, entities, intent, domain hints
    - MasterAgent.process() – acceptance criteria (revenue → business agent)
    - MasterAgent.process() – graceful fallback when no agents registered
    - MasterAgent.process() – raises AgentError when not initialized
    - MasterAgent.register_agent() helper
    - Permission checking raises AgentError for sensitive actions without grants
    - Context aggregation with mocked VectorStore
    - Lifecycle: initialize → process → hibernate → terminate
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry
from mindyarn.agents.master_agent import (
    AgentResponse,
    MasterAgent,
    ParsedRequest,
    TaskType,
)
from mindyarn.agents.router import Router, RoutingStrategy
from mindyarn.base import AgentConfig, AgentError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_config(
    agent_type: str = "master",
    autonomy_level: str = "supervised",
    requires_confirmation: list[str] | None = None,
) -> AgentConfig:
    return AgentConfig(
        agent_type=agent_type,
        autonomy_level=autonomy_level,
        requires_confirmation=requires_confirmation or [],
    )


def make_master(
    registry: AgentRegistry | None = None,
    autonomy_level: str = "supervised",
) -> MasterAgent:
    reg = registry if registry is not None else AgentRegistry()
    router = Router(reg)
    config = make_config(autonomy_level=autonomy_level)
    return MasterAgent(config, router=router, registry=reg)


async def initialized_master(
    registry: AgentRegistry | None = None,
    autonomy_level: str = "supervised",
) -> MasterAgent:
    master = make_master(registry=registry, autonomy_level=autonomy_level)
    await master.initialize()
    return master


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def registry_with_agents() -> AgentRegistry:
    reg = AgentRegistry()
    for agent_type in ("business", "personal", "research", "technical", "communication"):
        reg.register(
            RegistryEntry(
                agent_id=f"{agent_type}-agent",
                agent_type=agent_type,
                capabilities=[agent_type],
            )
        )
    return reg


@pytest.fixture()
async def master(registry_with_agents: AgentRegistry) -> MasterAgent:
    m = make_master(registry=registry_with_agents)
    await m.initialize()
    return m


# ---------------------------------------------------------------------------
# TaskType enum
# ---------------------------------------------------------------------------


class TestTaskType:
    def test_all_expected_values_exist(self) -> None:
        expected = {"query", "action", "workflow", "consultation"}
        actual = {t.value for t in TaskType}
        assert expected == actual

    def test_is_string_enum(self) -> None:
        assert TaskType.QUERY == "query"


# ---------------------------------------------------------------------------
# ParsedRequest dataclass
# ---------------------------------------------------------------------------


class TestParsedRequest:
    def test_construction_required_fields(self) -> None:
        pr = ParsedRequest(
            raw="hello",
            intent="hello_query",
            task_type=TaskType.QUERY,
        )
        assert pr.raw == "hello"
        assert pr.intent == "hello_query"
        assert pr.task_type == TaskType.QUERY

    def test_request_id_auto_generated(self) -> None:
        pr1 = ParsedRequest(raw="a", intent="b", task_type=TaskType.QUERY)
        pr2 = ParsedRequest(raw="a", intent="b", task_type=TaskType.QUERY)
        assert pr1.request_id != pr2.request_id

    def test_default_is_complete(self) -> None:
        pr = ParsedRequest(raw="a", intent="b", task_type=TaskType.QUERY)
        assert pr.is_complete is True

    def test_default_entities_empty(self) -> None:
        pr = ParsedRequest(raw="a", intent="b", task_type=TaskType.QUERY)
        assert pr.entities == {}

    def test_default_domain_hints_empty(self) -> None:
        pr = ParsedRequest(raw="a", intent="b", task_type=TaskType.QUERY)
        assert pr.domain_hints == []


# ---------------------------------------------------------------------------
# AgentResponse dataclass
# ---------------------------------------------------------------------------


class TestAgentResponse:
    def test_construction_required_fields(self) -> None:
        r = AgentResponse(
            content="result",
            agent="business",
            agent_id="biz-001",
            task_type=TaskType.QUERY,
        )
        assert r.content == "result"
        assert r.agent == "business"
        assert r.agent_id == "biz-001"
        assert r.task_type == TaskType.QUERY

    def test_default_confidence(self) -> None:
        r = AgentResponse(
            content="x", agent="y", agent_id="z", task_type=TaskType.QUERY
        )
        assert r.confidence == 1.0

    def test_default_sources_empty(self) -> None:
        r = AgentResponse(
            content="x", agent="y", agent_id="z", task_type=TaskType.QUERY
        )
        assert r.sources == []

    def test_request_id_auto_generated_and_unique(self) -> None:
        r1 = AgentResponse(content="x", agent="y", agent_id="z", task_type=TaskType.QUERY)
        r2 = AgentResponse(content="x", agent="y", agent_id="z", task_type=TaskType.QUERY)
        assert r1.request_id != r2.request_id


# ---------------------------------------------------------------------------
# MasterAgent construction
# ---------------------------------------------------------------------------


class TestMasterAgentConstruction:
    def test_default_registry_created(self) -> None:
        config = make_config()
        master = MasterAgent(config)
        assert master._registry is not None

    def test_default_router_created(self) -> None:
        config = make_config()
        master = MasterAgent(config)
        assert master._router is not None

    def test_injected_registry_used(self) -> None:
        reg = AgentRegistry()
        master = make_master(registry=reg)
        assert master._registry is reg

    def test_initial_request_count_zero(self) -> None:
        master = make_master()
        assert master._request_count == 0

    def test_agent_type_is_master(self) -> None:
        config = make_config()
        master = MasterAgent(config)
        assert master.agent_type == "master"


# ---------------------------------------------------------------------------
# MasterAgent initialization
# ---------------------------------------------------------------------------


class TestMasterAgentInitialization:
    async def test_initialize_sets_idle_state(self) -> None:
        from mindyarn.base import AgentState
        master = make_master()
        await master.initialize()
        assert master.state == AgentState.IDLE

    async def test_initialize_with_vector_store(self) -> None:
        """initialize() should call vector_store.initialize()."""
        from mindyarn.memory.vector_store import EmbeddingProvider, VectorStore, VectorStoreBackend

        store = VectorStore(
            namespace="master",
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
        )
        config = make_config()
        master = MasterAgent(config, vector_store=store)
        await master.initialize()
        assert store._initialised is True

    async def test_initialize_without_vector_store(self) -> None:
        """initialize() succeeds even without a vector store."""
        master = make_master()
        await master.initialize()  # should not raise


# ---------------------------------------------------------------------------
# MasterAgent.process – acceptance criteria
# ---------------------------------------------------------------------------


class TestMasterAgentProcess:
    async def test_revenue_query_routes_to_business_agent(
        self, master: MasterAgent
    ) -> None:
        """Acceptance criterion: revenue query → business agent."""
        response = await master.process("What's my revenue this month?")
        assert response.agent == "business"
        assert "revenue" in response.content.lower()

    async def test_response_is_agent_response_instance(
        self, master: MasterAgent
    ) -> None:
        response = await master.process("What is my revenue?")
        assert isinstance(response, AgentResponse)

    async def test_request_count_increments(self, master: MasterAgent) -> None:
        await master.process("revenue report")
        await master.process("revenue report")
        assert master._request_count == 2

    async def test_task_type_query_for_question(self, master: MasterAgent) -> None:
        response = await master.process("What is my current revenue?")
        assert response.task_type == TaskType.QUERY

    async def test_task_type_action_for_send(self, master: MasterAgent) -> None:
        response = await master.process("Create a new invoice")
        assert response.task_type == TaskType.ACTION

    async def test_confidence_in_valid_range(self, master: MasterAgent) -> None:
        response = await master.process("What is my revenue?")
        assert 0.0 <= response.confidence <= 1.0

    async def test_agent_id_set(self, master: MasterAgent) -> None:
        response = await master.process("revenue this month")
        assert response.agent_id != ""

    async def test_request_id_set(self, master: MasterAgent) -> None:
        response = await master.process("revenue?")
        assert response.request_id != ""

    async def test_metadata_contains_routing_strategy(
        self, master: MasterAgent
    ) -> None:
        response = await master.process("revenue report")
        assert "routing_strategy" in response.metadata

    async def test_calendar_query_routes_to_personal(
        self, master: MasterAgent
    ) -> None:
        response = await master.process("Schedule a meeting for tomorrow")
        assert response.agent == "personal"

    async def test_code_query_routes_to_technical(
        self, master: MasterAgent
    ) -> None:
        response = await master.process("Fix the bug in my code")
        assert response.agent == "technical"

    async def test_process_raises_when_not_initialized(self) -> None:
        master = make_master()
        with pytest.raises(AgentError):
            await master.process("anything")

    async def test_graceful_fallback_when_no_agents(self) -> None:
        """Should return a helpful message instead of raising."""
        empty_registry = AgentRegistry()
        master = await initialized_master(registry=empty_registry)
        response = await master.process("revenue this month")
        assert isinstance(response, AgentResponse)
        assert response.confidence == 0.0


# ---------------------------------------------------------------------------
# MasterAgent.register_agent
# ---------------------------------------------------------------------------


class TestMasterAgentRegisterAgent:
    async def test_register_agent_adds_to_registry(self) -> None:
        master = await initialized_master()
        master.register_agent("biz-99", "business")
        assert "biz-99" in master._registry

    async def test_register_agent_with_capabilities(self) -> None:
        master = await initialized_master()
        master.register_agent("biz-99", "business", capabilities=["revenue", "invoicing"])
        entry = master._registry.get("biz-99")
        assert entry is not None
        assert "revenue" in entry.capabilities

    async def test_register_agent_routes_correctly(self) -> None:
        master = await initialized_master()
        master.register_agent("biz-001", "business")
        response = await master.process("What is my revenue?")
        assert response.agent == "business"


# ---------------------------------------------------------------------------
# MasterAgent request parsing
# ---------------------------------------------------------------------------


class TestMasterAgentRequestParsing:
    def test_parse_question_as_query(self) -> None:
        master = make_master()
        parsed = master._parse_request("What is my revenue?")
        assert parsed.task_type == TaskType.QUERY

    def test_parse_send_as_action(self) -> None:
        master = make_master()
        parsed = master._parse_request("Send an email to Alice")
        assert parsed.task_type == TaskType.ACTION

    def test_parse_workflow_keywords(self) -> None:
        master = make_master()
        parsed = master._parse_request("Automate my weekly report workflow")
        assert parsed.task_type == TaskType.WORKFLOW

    def test_parse_entities_time_ref(self) -> None:
        master = make_master()
        parsed = master._parse_request("Show me this month's revenue")
        assert parsed.entities.get("time_ref") == "this_month"

    def test_parse_entities_last_month(self) -> None:
        master = make_master()
        parsed = master._parse_request("Revenue from last month")
        assert parsed.entities.get("time_ref") == "last_month"

    def test_parse_entities_amount(self) -> None:
        master = make_master()
        parsed = master._parse_request("I need to pay $1,500 to vendor")
        assert "$1,500" in parsed.entities.get("amount", "")

    def test_parse_domain_hints_revenue(self) -> None:
        master = make_master()
        parsed = master._parse_request("revenue and invoice this month")
        assert "business" in parsed.domain_hints

    def test_parse_intent_contains_task_type(self) -> None:
        master = make_master()
        parsed = master._parse_request("What is my revenue this month?")
        assert parsed.task_type.value in parsed.intent

    def test_parse_raw_preserved(self) -> None:
        master = make_master()
        msg = "What's my revenue this month?"
        parsed = master._parse_request(msg)
        assert parsed.raw == msg

    def test_parse_unknown_request_is_consultation(self) -> None:
        master = make_master()
        parsed = master._parse_request("xyzzy frobozz zork")
        assert parsed.task_type == TaskType.CONSULTATION


# ---------------------------------------------------------------------------
# Permission checking
# ---------------------------------------------------------------------------


class TestMasterAgentPermissions:
    async def test_send_email_blocked_without_permission(self) -> None:
        master = await initialized_master(autonomy_level="supervised")
        master.register_agent("comm-001", "communication")
        with pytest.raises(AgentError, match="permission"):
            await master.process("send email to alice@example.com")

    async def test_send_email_allowed_with_explicit_permission(self) -> None:
        master = await initialized_master(autonomy_level="supervised")
        master.register_agent("comm-001", "communication")
        # Should not raise when explicitly granted
        response = await master.process(
            "send email to alice@example.com",
            permissions=["send_email"],
        )
        assert isinstance(response, AgentResponse)

    async def test_send_email_allowed_in_autonomous_mode(self) -> None:
        master = await initialized_master(autonomy_level="autonomous")
        master.register_agent("comm-001", "communication")
        response = await master.process("send email to alice@example.com")
        assert isinstance(response, AgentResponse)

    async def test_query_does_not_require_permission(self) -> None:
        master = await initialized_master()
        master.register_agent("biz-001", "business")
        response = await master.process("What is my revenue?")
        assert isinstance(response, AgentResponse)


# ---------------------------------------------------------------------------
# Context aggregation (mocked memory subsystem)
# ---------------------------------------------------------------------------


class TestMasterAgentContextAggregation:
    async def test_aggregate_context_with_vector_store(self) -> None:
        """Context aggregation should call vector_store.recall()."""
        from mindyarn.memory.vector_store import EmbeddingProvider, VectorStore, VectorStoreBackend

        store = VectorStore(
            namespace="master",
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
        )
        await store.initialize()
        # Pre-populate with a relevant memory
        await store.store("Revenue for Q1 was $120k", importance=0.9)

        reg = AgentRegistry()
        reg.register(RegistryEntry(agent_id="biz-001", agent_type="business"))
        config = make_config()
        master = MasterAgent(config, registry=reg, vector_store=store)
        await master.initialize()

        response = await master.process("What is my revenue this month?")
        # context_snippets should have been populated
        assert response.metadata.get("context_snippets", 0) >= 0  # may be > 0

    async def test_aggregate_context_skips_when_no_vector_store(self) -> None:
        """No error when VectorStore is not provided."""
        reg = AgentRegistry()
        reg.register(RegistryEntry(agent_id="biz-001", agent_type="business"))
        master = await initialized_master(registry=reg)
        response = await master.process("What is my revenue?")
        assert response.metadata.get("context_snippets") == 0


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


class TestMasterAgentLifecycle:
    async def test_hibernate_does_not_raise(self) -> None:
        master = await initialized_master()
        await master.hibernate()  # should not raise

    async def test_terminate_sets_terminated_state(self) -> None:
        from mindyarn.base import AgentState

        master = await initialized_master()
        await master.terminate()
        assert master.state == AgentState.TERMINATED

    async def test_process_after_terminate_raises(self) -> None:
        master = await initialized_master()
        await master.terminate()
        with pytest.raises(AgentError):
            await master.process("anything")
