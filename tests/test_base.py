"""Tests for mindyarn.base – abstract base classes.

These tests verify:
- AgentState state-machine transitions (valid and invalid)
- BaseAgent lifecycle (concrete stub implementation)
- MemoryEntry and MemoryQuery data containers
- WorkflowContext projection
- WorkflowDefinition
- BaseWorkflow step execution loop

No external dependencies are required; everything uses stdlib asyncio.
"""

from __future__ import annotations

import asyncio
import pytest
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from mindyarn.base import (
    AgentConfig,
    AgentState,
    BaseAgent,
    BaseIntegration,
    BaseMemory,
    BaseWorkflow,
    IntegrationConfig,
    IntegrationStatus,
    InvalidStateTransitionError,
    MemoryEntry,
    MemoryQuery,
    MemoryQueryResult,
    MemoryTier,
    MindYarnError,
    WorkflowContext,
    WorkflowDefinition,
    WorkflowStatus,
    AgentError,
    WorkflowError,
)


# ---------------------------------------------------------------------------
# Concrete stubs for abstract classes
# ---------------------------------------------------------------------------


class _StubAgent(BaseAgent):
    """Minimal concrete agent for testing lifecycle transitions."""

    def __init__(self, config: AgentConfig, *, fail_on: Optional[str] = None) -> None:
        super().__init__(config)
        self.calls: List[str] = []
        self.fail_on = fail_on  # lifecycle method name to raise on

    async def _on_initialize(self) -> None:
        self.calls.append("initialize")
        if self.fail_on == "initialize":
            raise RuntimeError("Injected initialization failure")

    async def _on_activate(self) -> None:
        self.calls.append("activate")
        if self.fail_on == "activate":
            raise RuntimeError("Injected activation failure")

    async def _on_idle(self) -> None:
        self.calls.append("idle")

    async def _on_hibernate(self) -> None:
        self.calls.append("hibernate")

    async def _on_terminate(self) -> None:
        self.calls.append("terminate")


class _StubMemory(BaseMemory):
    """In-memory implementation for testing."""

    def __init__(self, namespace: str = "test") -> None:
        super().__init__(namespace)
        self._store: Dict[str, MemoryEntry] = {}

    async def store(self, entry: MemoryEntry) -> str:
        self._store[entry.entry_id] = entry
        return entry.entry_id

    async def recall(self, query: MemoryQuery) -> List[MemoryQueryResult]:
        results = []
        for entry in self._store.values():
            if query.namespace and entry.namespace != query.namespace:
                continue
            results.append(MemoryQueryResult(entry=entry, score=0.9))
        return results[: query.limit]

    async def get(self, entry_id: str) -> Optional[MemoryEntry]:
        return self._store.get(entry_id)

    async def update(self, entry: MemoryEntry) -> None:
        self._store[entry.entry_id] = entry

    async def forget(self, entry_id: str) -> bool:
        if entry_id in self._store:
            del self._store[entry_id]
            return True
        return False

    async def consolidate(self, *, namespace=None, dry_run=False) -> Dict[str, int]:
        return {"merged": 0, "updated": 0, "skipped": len(self._store)}

    async def transfer(self, entry_id: str, target_tier: MemoryTier) -> None:
        entry = self._store.get(entry_id)
        if entry is None:
            raise Exception(f"Entry {entry_id} not found")
        entry.tier = target_tier

    async def count(self, *, namespace=None) -> int:
        if namespace:
            return sum(1 for e in self._store.values() if e.namespace == namespace)
        return len(self._store)


class _StubWorkflow(BaseWorkflow):
    """Simple workflow that records step executions."""

    def __init__(self, definition: WorkflowDefinition) -> None:
        super().__init__(definition)
        self.step_outputs: List[Any] = []

    async def _execute_step(self, step: Dict[str, Any], context: WorkflowContext) -> Any:
        output = {"step_name": step.get("name", "unknown"), "done": True}
        self.step_outputs.append(output)
        return output

    async def _extract_context(self, step: Dict[str, Any], step_output: Any) -> Dict[str, Any]:
        handoff = step.get("handoff_to_next", [])
        if isinstance(step_output, dict):
            return {k: step_output[k] for k in handoff if k in step_output}
        return {}

    async def _validate_definition(self, definition: WorkflowDefinition) -> None:
        if not definition.workflow_id:
            raise WorkflowError("workflow_id is required", code="INVALID_DEFINITION")


class _StubIntegration(BaseIntegration):
    async def connect(self) -> None:
        self._status = IntegrationStatus.CONNECTED

    async def disconnect(self) -> None:
        self._status = IntegrationStatus.DISCONNECTED

    async def health_check(self) -> bool:
        return self._status == IntegrationStatus.CONNECTED


# ---------------------------------------------------------------------------
# AgentConfig
# ---------------------------------------------------------------------------


class TestAgentConfig:
    def test_defaults(self):
        cfg = AgentConfig(agent_type="test")
        assert cfg.agent_type == "test"
        assert cfg.version == "1.0.0"
        assert cfg.autonomy_level == "supervised"
        assert cfg.max_actions_per_session == 10
        assert cfg.capabilities == []
        assert cfg.requires_confirmation == []
        assert len(cfg.agent_id) == 36  # UUID4

    def test_custom_id(self):
        cfg = AgentConfig(agent_type="master", agent_id="my-id")
        assert cfg.agent_id == "my-id"

    def test_memory_namespace_defaults_to_type(self):
        cfg = AgentConfig(agent_type="business")
        assert cfg.memory_namespace == "business"

    def test_memory_namespace_override(self):
        cfg = AgentConfig(agent_type="business", memory_namespace="biz-ns")
        assert cfg.memory_namespace == "biz-ns"


# ---------------------------------------------------------------------------
# AgentState transitions
# ---------------------------------------------------------------------------


class TestAgentStateTransitions:
    def _make_agent(self, **kwargs) -> _StubAgent:
        cfg = AgentConfig(agent_type="test", **kwargs)
        return _StubAgent(cfg)

    @pytest.mark.asyncio
    async def test_full_happy_path(self):
        agent = self._make_agent()
        assert agent.state == AgentState.CREATED

        await agent.initialize()
        assert agent.state == AgentState.IDLE

        await agent.activate()
        assert agent.state == AgentState.ACTIVE
        assert agent.activated_at is not None

        await agent.idle()
        assert agent.state == AgentState.IDLE

        await agent.hibernate()
        assert agent.state == AgentState.HIBERNATED

        # Can re-initialize after hibernate
        await agent.initialize()
        assert agent.state == AgentState.IDLE

        await agent.terminate()
        assert agent.state == AgentState.TERMINATED

    @pytest.mark.asyncio
    async def test_terminate_is_idempotent(self):
        agent = self._make_agent()
        await agent.terminate()
        assert agent.state == AgentState.TERMINATED
        # Second call should not raise
        await agent.terminate()
        assert agent.state == AgentState.TERMINATED

    @pytest.mark.asyncio
    async def test_invalid_transition_raises(self):
        agent = self._make_agent()
        with pytest.raises(InvalidStateTransitionError) as exc_info:
            await agent.activate()  # Can't activate from CREATED
        assert exc_info.value.current == AgentState.CREATED
        assert exc_info.value.target == AgentState.ACTIVE

    @pytest.mark.asyncio
    async def test_initialization_failure_sets_error_state(self):
        agent = _StubAgent(AgentConfig(agent_type="test"), fail_on="initialize")
        with pytest.raises(AgentError):
            await agent.initialize()
        assert agent.state == AgentState.ERROR
        assert agent.error is not None

    @pytest.mark.asyncio
    async def test_activation_failure_sets_error_state(self):
        agent = _StubAgent(AgentConfig(agent_type="test"), fail_on="activate")
        await agent.initialize()
        with pytest.raises(AgentError):
            await agent.activate()
        assert agent.state == AgentState.ERROR

    def test_agent_properties(self):
        cfg = AgentConfig(agent_type="business", agent_id="biz-001")
        agent = _StubAgent(cfg)
        assert agent.agent_id == "biz-001"
        assert agent.agent_type == "business"


# ---------------------------------------------------------------------------
# MemoryEntry
# ---------------------------------------------------------------------------


class TestMemoryEntry:
    def test_defaults(self):
        entry = MemoryEntry(content="Hello world")
        assert entry.content == "Hello world"
        assert entry.tier == MemoryTier.LONG_TERM
        assert entry.namespace == "default"
        assert entry.importance == 0.5
        assert entry.embedding is None
        assert isinstance(entry.created_at, datetime)
        assert entry.created_at.tzinfo is not None  # UTC-aware

    def test_importance_validation(self):
        with pytest.raises(ValueError):
            MemoryEntry(content="x", importance=1.5)
        with pytest.raises(ValueError):
            MemoryEntry(content="x", importance=-0.1)

    def test_custom_entry_id(self):
        entry = MemoryEntry(content="x", entry_id="custom-id")
        assert entry.entry_id == "custom-id"

    def test_auto_entry_id(self):
        e1 = MemoryEntry(content="a")
        e2 = MemoryEntry(content="b")
        assert e1.entry_id != e2.entry_id


# ---------------------------------------------------------------------------
# MemoryQuery
# ---------------------------------------------------------------------------


class TestMemoryQuery:
    def test_defaults(self):
        q = MemoryQuery("what is my budget?")
        assert q.query == "what is my budget?"
        assert q.limit == 10
        assert q.min_importance == 0.0
        assert q.namespace is None
        assert q.tier is None

    def test_with_filters(self):
        q = MemoryQuery(
            "project status",
            namespace="business",
            tier=MemoryTier.LONG_TERM,
            limit=5,
            min_importance=0.6,
        )
        assert q.namespace == "business"
        assert q.tier == MemoryTier.LONG_TERM
        assert q.limit == 5
        assert q.min_importance == 0.6


# ---------------------------------------------------------------------------
# BaseMemory stub
# ---------------------------------------------------------------------------


class TestStubMemory:
    @pytest.mark.asyncio
    async def test_store_and_get(self):
        mem = _StubMemory()
        entry = MemoryEntry(content="Test memory", namespace="test")
        entry_id = await mem.store(entry)
        assert entry_id == entry.entry_id

        retrieved = await mem.get(entry_id)
        assert retrieved is not None
        assert retrieved.content == "Test memory"

    @pytest.mark.asyncio
    async def test_get_missing(self):
        mem = _StubMemory()
        result = await mem.get("nonexistent-id")
        assert result is None

    @pytest.mark.asyncio
    async def test_forget(self):
        mem = _StubMemory()
        entry = MemoryEntry(content="deletable")
        await mem.store(entry)
        assert await mem.forget(entry.entry_id) is True
        assert await mem.forget(entry.entry_id) is False

    @pytest.mark.asyncio
    async def test_recall_namespace_filter(self):
        mem = _StubMemory()
        await mem.store(MemoryEntry(content="biz", namespace="business"))
        await mem.store(MemoryEntry(content="personal", namespace="personal"))

        results = await mem.recall(MemoryQuery("x", namespace="business"))
        assert len(results) == 1
        assert results[0].entry.namespace == "business"

    @pytest.mark.asyncio
    async def test_count(self):
        mem = _StubMemory()
        assert await mem.count() == 0
        await mem.store(MemoryEntry(content="a", namespace="ns1"))
        await mem.store(MemoryEntry(content="b", namespace="ns2"))
        assert await mem.count() == 2
        assert await mem.count(namespace="ns1") == 1

    @pytest.mark.asyncio
    async def test_transfer_tier(self):
        mem = _StubMemory()
        entry = MemoryEntry(content="x", tier=MemoryTier.WORKING)
        await mem.store(entry)
        await mem.transfer(entry.entry_id, MemoryTier.LONG_TERM)
        retrieved = await mem.get(entry.entry_id)
        assert retrieved.tier == MemoryTier.LONG_TERM


# ---------------------------------------------------------------------------
# WorkflowContext
# ---------------------------------------------------------------------------


class TestWorkflowContext:
    def test_set_and_get(self):
        ctx = WorkflowContext("inst-1")
        ctx.set("key", "value")
        assert ctx.get("key") == "value"
        assert ctx.get("missing", "default") == "default"

    def test_extract(self):
        ctx = WorkflowContext("inst-1")
        ctx.set("a", 1)
        ctx.set("b", 2)
        ctx.set("c", 3)
        extracted = ctx.extract(["a", "c", "d"])  # d doesn't exist
        assert extracted == {"a": 1, "c": 3}


# ---------------------------------------------------------------------------
# BaseWorkflow
# ---------------------------------------------------------------------------


class TestWorkflow:
    def _make_definition(self, n_steps: int = 3) -> WorkflowDefinition:
        return WorkflowDefinition(
            workflow_id="test-workflow",
            name="Test Workflow",
            steps=[
                {"step_id": i, "name": f"Step {i}"}
                for i in range(n_steps)
            ],
        )

    @pytest.mark.asyncio
    async def test_full_run(self):
        wf = _StubWorkflow(self._make_definition(3))
        assert wf.status == WorkflowStatus.PENDING
        await wf.start()
        assert wf.status == WorkflowStatus.COMPLETED
        assert len(wf.step_outputs) == 3
        assert wf.current_step == 3

    @pytest.mark.asyncio
    async def test_progress(self):
        wf = _StubWorkflow(self._make_definition(4))
        assert wf.progress == 0.0
        await wf.start()
        assert wf.progress == 1.0

    @pytest.mark.asyncio
    async def test_pause_and_resume(self):
        """Pause during execution should prevent further steps."""
        steps = [{"step_id": i, "name": f"Step {i}"} for i in range(5)]
        defn = WorkflowDefinition(workflow_id="pause-test", name="Pause Test", steps=steps)

        class _PausingWorkflow(_StubWorkflow):
            async def _execute_step(self, step, context):
                if step["step_id"] == 2:
                    await self.pause()
                return await super()._execute_step(step, context)

        wf = _PausingWorkflow(defn)
        await wf.start()
        assert wf.status == WorkflowStatus.PAUSED
        assert wf.current_step == 3  # step 2 ran (and triggered pause), loop stops before step 3

        await wf.resume()
        assert wf.status == WorkflowStatus.COMPLETED

    @pytest.mark.asyncio
    async def test_cannot_start_twice(self):
        wf = _StubWorkflow(self._make_definition(1))
        await wf.start()
        with pytest.raises(WorkflowError):
            await wf.start()

    @pytest.mark.asyncio
    async def test_cancel(self):
        wf = _StubWorkflow(self._make_definition(2))
        await wf.cancel()
        assert wf.status == WorkflowStatus.CANCELLED

    @pytest.mark.asyncio
    async def test_empty_workflow(self):
        wf = _StubWorkflow(WorkflowDefinition(workflow_id="empty", name="Empty", steps=[]))
        await wf.start()
        assert wf.status == WorkflowStatus.COMPLETED

    def test_instance_id_unique(self):
        d = self._make_definition()
        w1 = _StubWorkflow(d)
        w2 = _StubWorkflow(d)
        assert w1.instance_id != w2.instance_id


# ---------------------------------------------------------------------------
# BaseIntegration
# ---------------------------------------------------------------------------


class TestIntegration:
    @pytest.mark.asyncio
    async def test_connect_disconnect(self):
        cfg = IntegrationConfig(
            integration_id="test-int",
            integration_type="test",
        )
        integration = _StubIntegration(cfg)
        assert integration.status == IntegrationStatus.DISCONNECTED

        await integration.connect()
        assert integration.status == IntegrationStatus.CONNECTED
        assert await integration.health_check() is True

        await integration.disconnect()
        assert integration.status == IntegrationStatus.DISCONNECTED
        assert await integration.health_check() is False

    @pytest.mark.asyncio
    async def test_reconnect(self):
        cfg = IntegrationConfig(integration_id="ri", integration_type="test")
        integration = _StubIntegration(cfg)
        await integration.connect()
        await integration.reconnect()
        assert integration.status == IntegrationStatus.CONNECTED


# ---------------------------------------------------------------------------
# MindYarnError
# ---------------------------------------------------------------------------


class TestMindYarnError:
    def test_basic(self):
        err = MindYarnError("something failed", code="E001")
        assert str(err) == "something failed"
        assert err.code == "E001"
        assert err.context == {}

    def test_with_context(self):
        err = MindYarnError("fail", context={"key": "val"})
        assert err.context == {"key": "val"}

    def test_subclasses(self):
        assert issubclass(AgentError, MindYarnError)
        assert issubclass(WorkflowError, MindYarnError)
        assert issubclass(InvalidStateTransitionError, AgentError)
