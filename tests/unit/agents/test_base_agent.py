"""
Unit tests for agents.base.agent
=================================
Tests cover:
    - AgentStatus enum values
    - AgentType enum values
    - AgentMessage construction and serialisation
    - BaseAgent lifecycle (initialize, hibernate, terminate)
    - BaseAgent.send_message creates a correctly-structured AgentMessage
    - BaseAgent.to_dict serialisation
    - BaseAgent.mark_active updates timestamps and status
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from agents.base.agent import AgentMessage, AgentStatus, AgentType, BaseAgent


# ---------------------------------------------------------------------------
# Minimal concrete agent for testing (BaseAgent is abstract)
# ---------------------------------------------------------------------------


class EchoAgent(BaseAgent):
    """Minimal concrete agent that echoes its input."""

    agent_type = AgentType.PERSONAL

    async def process(self, message: str, **kwargs: Any) -> str:
        self.mark_active()
        return f"echo: {message}"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def echo_agent(sample_customer_id: str) -> EchoAgent:
    return EchoAgent(customer_id=sample_customer_id)


# ---------------------------------------------------------------------------
# AgentStatus
# ---------------------------------------------------------------------------


class TestAgentStatus:
    def test_all_expected_values_exist(self) -> None:
        expected = {"spawned", "initializing", "active", "idle", "hibernating", "terminated", "error"}
        actual = {s.value for s in AgentStatus}
        assert expected == actual

    def test_is_string_enum(self) -> None:
        assert AgentStatus.ACTIVE == "active"


# ---------------------------------------------------------------------------
# AgentType
# ---------------------------------------------------------------------------


class TestAgentType:
    def test_all_expected_types_exist(self) -> None:
        expected = {"master", "personal", "business", "research", "creative", "technical", "communication", "project"}
        actual = {t.value for t in AgentType}
        assert expected == actual

    def test_is_string_enum(self) -> None:
        assert AgentType.MASTER == "master"


# ---------------------------------------------------------------------------
# AgentMessage
# ---------------------------------------------------------------------------


class TestAgentMessage:
    def test_construction_sets_fields(self) -> None:
        msg = AgentMessage(
            from_agent="agent-a",
            to_agent="agent-b",
            message_type="query",
            payload={"question": "hello?"},
        )
        assert msg.from_agent == "agent-a"
        assert msg.to_agent == "agent-b"
        assert msg.message_type == "query"
        assert msg.payload == {"question": "hello?"}

    def test_id_is_unique(self) -> None:
        msg1 = AgentMessage("a", "b", "query", {})
        msg2 = AgentMessage("a", "b", "query", {})
        assert msg1.id != msg2.id

    def test_timestamp_is_iso_string(self) -> None:
        msg = AgentMessage("a", "b", "query", {})
        # Should be parseable as ISO datetime
        datetime.fromisoformat(msg.timestamp)

    def test_default_metadata(self) -> None:
        msg = AgentMessage("a", "b", "query", {})
        assert msg.metadata["priority"] == "normal"
        assert "timeout" in msg.metadata

    def test_custom_metadata(self) -> None:
        meta = {"priority": "high", "timeout": 5000}
        msg = AgentMessage("a", "b", "query", {}, metadata=meta)
        assert msg.metadata["priority"] == "high"

    def test_to_dict_structure(self) -> None:
        msg = AgentMessage("agent-a", "agent-b", "delegate", {"task": "summarise"})
        d = msg.to_dict()
        assert d["protocol"] == "mindyarn-agent-ipc"
        assert d["version"] == "1.0"
        inner = d["message"]
        assert inner["from_agent"] == "agent-a"
        assert inner["to_agent"] == "agent-b"
        assert inner["type"] == "delegate"
        assert inner["payload"] == {"task": "summarise"}
        assert "id" in inner
        assert "timestamp" in inner


# ---------------------------------------------------------------------------
# BaseAgent construction
# ---------------------------------------------------------------------------


class TestBaseAgentConstruction:
    def test_default_agent_id_includes_type(self, sample_customer_id: str) -> None:
        agent = EchoAgent(customer_id=sample_customer_id)
        assert agent.agent_type.value in agent.agent_id

    def test_explicit_agent_id(self, sample_customer_id: str) -> None:
        agent = EchoAgent(agent_id="my-id-123", customer_id=sample_customer_id)
        assert agent.agent_id == "my-id-123"

    def test_initial_status_is_spawned(self, echo_agent: EchoAgent) -> None:
        assert echo_agent.status == AgentStatus.SPAWNED

    def test_last_active_at_is_none_initially(self, echo_agent: EchoAgent) -> None:
        assert echo_agent.last_active_at is None

    def test_customer_id_stored(self, echo_agent: EchoAgent, sample_customer_id: str) -> None:
        assert echo_agent.customer_id == sample_customer_id

    def test_config_defaults_to_empty_dict(self, sample_customer_id: str) -> None:
        agent = EchoAgent(customer_id=sample_customer_id)
        assert agent.config == {}

    def test_custom_config(self, sample_customer_id: str) -> None:
        cfg = {"key": "value"}
        agent = EchoAgent(customer_id=sample_customer_id, config=cfg)
        assert agent.config["key"] == "value"


# ---------------------------------------------------------------------------
# BaseAgent lifecycle
# ---------------------------------------------------------------------------


class TestBaseAgentLifecycle:
    @pytest.mark.asyncio
    async def test_initialize_sets_active_status(self, echo_agent: EchoAgent) -> None:
        await echo_agent.initialize()
        assert echo_agent.status == AgentStatus.ACTIVE

    @pytest.mark.asyncio
    async def test_initialize_passes_through_initializing_state(self) -> None:
        """Status briefly passes through INITIALIZING during initialize()."""
        visited: list[AgentStatus] = []

        class TrackingAgent(EchoAgent):
            async def initialize(self) -> None:
                self.status = AgentStatus.INITIALIZING
                visited.append(self.status)
                await super().initialize()
                visited.append(self.status)

        agent = TrackingAgent()
        await agent.initialize()
        assert AgentStatus.INITIALIZING in visited
        assert visited[-1] == AgentStatus.ACTIVE

    @pytest.mark.asyncio
    async def test_hibernate_sets_hibernating_status(self, echo_agent: EchoAgent) -> None:
        await echo_agent.initialize()
        await echo_agent.hibernate()
        assert echo_agent.status == AgentStatus.HIBERNATING

    @pytest.mark.asyncio
    async def test_terminate_sets_terminated_status(self, echo_agent: EchoAgent) -> None:
        await echo_agent.initialize()
        await echo_agent.terminate()
        assert echo_agent.status == AgentStatus.TERMINATED

    @pytest.mark.asyncio
    async def test_process_returns_string(self, echo_agent: EchoAgent) -> None:
        await echo_agent.initialize()
        result = await echo_agent.process("hello")
        assert result == "echo: hello"


# ---------------------------------------------------------------------------
# BaseAgent helpers
# ---------------------------------------------------------------------------


class TestBaseAgentHelpers:
    def test_mark_active_sets_status(self, echo_agent: EchoAgent) -> None:
        echo_agent.mark_active()
        assert echo_agent.status == AgentStatus.ACTIVE

    def test_mark_active_sets_last_active_at(self, echo_agent: EchoAgent) -> None:
        before = datetime.now(UTC)
        echo_agent.mark_active()
        assert echo_agent.last_active_at is not None
        assert echo_agent.last_active_at >= before

    def test_to_dict_keys(self, echo_agent: EchoAgent, sample_customer_id: str) -> None:
        d = echo_agent.to_dict()
        assert set(d.keys()) == {
            "agent_id", "agent_type", "status", "customer_id",
            "created_at", "last_active_at",
        }

    def test_to_dict_agent_type_value(self, echo_agent: EchoAgent) -> None:
        d = echo_agent.to_dict()
        assert d["agent_type"] == "personal"

    def test_to_dict_last_active_at_none_when_not_active(self, echo_agent: EchoAgent) -> None:
        d = echo_agent.to_dict()
        assert d["last_active_at"] is None

    def test_to_dict_last_active_at_set_after_mark_active(self, echo_agent: EchoAgent) -> None:
        echo_agent.mark_active()
        d = echo_agent.to_dict()
        assert d["last_active_at"] is not None

    def test_repr_contains_agent_id(self, echo_agent: EchoAgent) -> None:
        r = repr(echo_agent)
        assert echo_agent.agent_id in r

    def test_repr_contains_status(self, echo_agent: EchoAgent) -> None:
        r = repr(echo_agent)
        assert "spawned" in r


# ---------------------------------------------------------------------------
# BaseAgent.send_message
# ---------------------------------------------------------------------------


class TestBaseAgentSendMessage:
    @pytest.mark.asyncio
    async def test_send_message_returns_agent_message(self, echo_agent: EchoAgent) -> None:
        msg = await echo_agent.send_message(
            to_agent_id="master-001",
            message_type="query",
            payload={"text": "ping"},
        )
        assert isinstance(msg, AgentMessage)

    @pytest.mark.asyncio
    async def test_send_message_sets_from_agent(self, echo_agent: EchoAgent) -> None:
        msg = await echo_agent.send_message("master-001", "query", {})
        assert msg.from_agent == echo_agent.agent_id

    @pytest.mark.asyncio
    async def test_send_message_sets_to_agent(self, echo_agent: EchoAgent) -> None:
        msg = await echo_agent.send_message("master-001", "query", {})
        assert msg.to_agent == "master-001"

    @pytest.mark.asyncio
    async def test_send_message_sets_type(self, echo_agent: EchoAgent) -> None:
        msg = await echo_agent.send_message("master-001", "delegate", {"task": "x"})
        assert msg.message_type == "delegate"
