"""
Unit tests for mindyarn.agents.agent_registry
===============================================
Tests cover:
    - RegistryEntry construction and __post_init__ defaults
    - AgentRegistry.register() – add and replace
    - AgentRegistry.deregister() – remove and return bool
    - AgentRegistry.get() – by agent_id
    - AgentRegistry.list_all() – with and without inactive entries
    - AgentRegistry.list_by_type() – domain filtering
    - AgentRegistry.list_by_capability() – require_all vs any
    - AgentRegistry.mark_active() – updates timestamp
    - AgentRegistry.set_active() – enable/disable
    - AgentRegistry.count() – with and without inactive
    - AgentRegistry.__len__ – includes inactive
    - AgentRegistry.__contains__ – membership test
    - RegistryError raised on invalid operations
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry, RegistryError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def registry() -> AgentRegistry:
    return AgentRegistry()


@pytest.fixture()
def sample_entry() -> RegistryEntry:
    return RegistryEntry(
        agent_id="biz-001",
        agent_type="business",
        capabilities=["revenue", "invoicing"],
        metadata={"version": "1.0"},
    )


# ---------------------------------------------------------------------------
# RegistryEntry
# ---------------------------------------------------------------------------


class TestRegistryEntry:
    def test_explicit_fields_stored(self) -> None:
        entry = RegistryEntry(
            agent_id="x-001",
            agent_type="personal",
            memory_namespace="personal",
            capabilities=["calendar"],
        )
        assert entry.agent_id == "x-001"
        assert entry.agent_type == "personal"
        assert entry.memory_namespace == "personal"
        assert "calendar" in entry.capabilities

    def test_memory_namespace_defaults_to_agent_type(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="research")
        assert entry.memory_namespace == "research"

    def test_is_active_default_true(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="y")
        assert entry.is_active is True

    def test_last_active_at_default_none(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="y")
        assert entry.last_active_at is None

    def test_registered_at_is_utc_datetime(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="y")
        assert isinstance(entry.registered_at, datetime)
        assert entry.registered_at.tzinfo is not None

    def test_capabilities_default_empty(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="y")
        assert entry.capabilities == []

    def test_metadata_default_empty(self) -> None:
        entry = RegistryEntry(agent_id="x", agent_type="y")
        assert entry.metadata == {}


# ---------------------------------------------------------------------------
# AgentRegistry.register
# ---------------------------------------------------------------------------


class TestAgentRegistryRegister:
    def test_register_adds_entry(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        assert registry.get("biz-001") is sample_entry

    def test_register_replaces_existing(self, registry: AgentRegistry) -> None:
        e1 = RegistryEntry(agent_id="x", agent_type="a")
        e2 = RegistryEntry(agent_id="x", agent_type="b")
        registry.register(e1)
        registry.register(e2)
        assert registry.get("x") is e2

    def test_register_empty_id_raises(self, registry: AgentRegistry) -> None:
        with pytest.raises(RegistryError):
            registry.register(RegistryEntry(agent_id="", agent_type="a"))

    def test_len_increases_after_register(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        assert len(registry) == 0
        registry.register(sample_entry)
        assert len(registry) == 1


# ---------------------------------------------------------------------------
# AgentRegistry.deregister
# ---------------------------------------------------------------------------


class TestAgentRegistryDeregister:
    def test_deregister_removes_entry(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        result = registry.deregister("biz-001")
        assert result is True
        assert registry.get("biz-001") is None

    def test_deregister_returns_false_for_unknown_id(
        self, registry: AgentRegistry
    ) -> None:
        result = registry.deregister("nonexistent")
        assert result is False

    def test_len_decreases_after_deregister(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        registry.deregister("biz-001")
        assert len(registry) == 0


# ---------------------------------------------------------------------------
# AgentRegistry.get
# ---------------------------------------------------------------------------


class TestAgentRegistryGet:
    def test_get_returns_correct_entry(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        found = registry.get("biz-001")
        assert found is sample_entry

    def test_get_returns_none_for_unknown_id(self, registry: AgentRegistry) -> None:
        assert registry.get("ghost") is None


# ---------------------------------------------------------------------------
# AgentRegistry.list_all
# ---------------------------------------------------------------------------


class TestAgentRegistryListAll:
    def test_list_all_returns_all_active(self, registry: AgentRegistry) -> None:
        for i in range(3):
            registry.register(RegistryEntry(agent_id=f"a-{i}", agent_type="x"))
        assert len(registry.list_all()) == 3

    def test_list_all_excludes_inactive_by_default(
        self, registry: AgentRegistry
    ) -> None:
        registry.register(RegistryEntry(agent_id="active", agent_type="x"))
        registry.register(RegistryEntry(agent_id="inactive", agent_type="x", is_active=False))
        result = registry.list_all()
        ids = [e.agent_id for e in result]
        assert "active" in ids
        assert "inactive" not in ids

    def test_list_all_include_inactive(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x", is_active=False))
        assert len(registry.list_all(include_inactive=True)) == 1

    def test_list_all_empty_when_no_entries(self, registry: AgentRegistry) -> None:
        assert registry.list_all() == []


# ---------------------------------------------------------------------------
# AgentRegistry.list_by_type
# ---------------------------------------------------------------------------


class TestAgentRegistryListByType:
    def test_returns_matching_type_only(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="biz-1", agent_type="business"))
        registry.register(RegistryEntry(agent_id="per-1", agent_type="personal"))
        results = registry.list_by_type("business")
        assert len(results) == 1
        assert results[0].agent_id == "biz-1"

    def test_returns_multiple_of_same_type(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="biz-1", agent_type="business"))
        registry.register(RegistryEntry(agent_id="biz-2", agent_type="business"))
        assert len(registry.list_by_type("business")) == 2

    def test_returns_empty_for_unknown_type(self, registry: AgentRegistry) -> None:
        assert registry.list_by_type("unicorn") == []

    def test_excludes_inactive_by_default(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="x", agent_type="business", is_active=False))
        assert registry.list_by_type("business") == []

    def test_include_inactive_flag(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="x", agent_type="business", is_active=False))
        assert len(registry.list_by_type("business", include_inactive=True)) == 1


# ---------------------------------------------------------------------------
# AgentRegistry.list_by_capability
# ---------------------------------------------------------------------------


class TestAgentRegistryListByCapability:
    def test_returns_agents_with_matching_capability(
        self, registry: AgentRegistry
    ) -> None:
        registry.register(
            RegistryEntry(agent_id="a", agent_type="business", capabilities=["revenue"])
        )
        registry.register(
            RegistryEntry(agent_id="b", agent_type="personal", capabilities=["calendar"])
        )
        results = registry.list_by_capability(["revenue"])
        assert len(results) == 1
        assert results[0].agent_id == "a"

    def test_returns_empty_when_no_match(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x", capabilities=["foo"]))
        assert registry.list_by_capability(["bar"]) == []

    def test_returns_empty_for_empty_caps_list(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x", capabilities=["foo"]))
        assert registry.list_by_capability([]) == []

    def test_ordered_by_match_count(self, registry: AgentRegistry) -> None:
        registry.register(
            RegistryEntry(agent_id="one-cap", agent_type="x", capabilities=["a"])
        )
        registry.register(
            RegistryEntry(agent_id="two-caps", agent_type="x", capabilities=["a", "b"])
        )
        results = registry.list_by_capability(["a", "b"])
        assert results[0].agent_id == "two-caps"

    def test_require_all_filters_partial_matches(self, registry: AgentRegistry) -> None:
        registry.register(
            RegistryEntry(agent_id="partial", agent_type="x", capabilities=["a"])
        )
        registry.register(
            RegistryEntry(agent_id="full", agent_type="x", capabilities=["a", "b"])
        )
        results = registry.list_by_capability(["a", "b"], require_all=True)
        ids = [e.agent_id for e in results]
        assert "full" in ids
        assert "partial" not in ids


# ---------------------------------------------------------------------------
# AgentRegistry lifecycle updates
# ---------------------------------------------------------------------------


class TestAgentRegistryLifecycle:
    def test_mark_active_updates_timestamp(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        before = datetime.now(timezone.utc)
        registry.mark_active("biz-001")
        assert sample_entry.last_active_at is not None
        assert sample_entry.last_active_at >= before

    def test_mark_active_raises_for_unknown_id(
        self, registry: AgentRegistry
    ) -> None:
        with pytest.raises(RegistryError):
            registry.mark_active("ghost")

    def test_set_active_false_disables_entry(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        registry.set_active("biz-001", active=False)
        assert registry.get("biz-001") is not None  # still in registry
        assert sample_entry.is_active is False
        assert registry.list_all() == []  # excluded from routing

    def test_set_active_true_re_enables(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        registry.set_active("biz-001", active=False)
        registry.set_active("biz-001", active=True)
        assert len(registry.list_all()) == 1

    def test_set_active_raises_for_unknown_id(
        self, registry: AgentRegistry
    ) -> None:
        with pytest.raises(RegistryError):
            registry.set_active("ghost", active=False)


# ---------------------------------------------------------------------------
# AgentRegistry count / contains / len
# ---------------------------------------------------------------------------


class TestAgentRegistryIntrospection:
    def test_count_active_only(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x"))
        registry.register(RegistryEntry(agent_id="b", agent_type="x", is_active=False))
        assert registry.count() == 1

    def test_count_include_inactive(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x"))
        registry.register(RegistryEntry(agent_id="b", agent_type="x", is_active=False))
        assert registry.count(include_inactive=True) == 2

    def test_contains_true_for_registered_id(
        self, registry: AgentRegistry, sample_entry: RegistryEntry
    ) -> None:
        registry.register(sample_entry)
        assert "biz-001" in registry

    def test_contains_false_for_unknown_id(self, registry: AgentRegistry) -> None:
        assert "ghost" not in registry

    def test_len_includes_inactive(self, registry: AgentRegistry) -> None:
        registry.register(RegistryEntry(agent_id="a", agent_type="x", is_active=False))
        assert len(registry) == 1
