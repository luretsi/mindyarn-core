"""Unit tests for mindyarn.memory.context_manager.

Tests cover:
- ContextEntry construction, token estimation, serialisation
- SessionContext add/remove/clear/prune/serialise/deserialise
- PruningConfig validation
- ContextManager session management (create, get, close)
- add_turn() with auto-prune
- get_context() ordering and as_messages format
- serialize_session() / restore_session() round-trip
- Pruning strategies: TEMPORAL, RELEVANCE, COMBINED
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import pytest

from mindyarn.memory.context_manager import (
    ContextEntry,
    ContextManager,
    ContextPruningStrategy,
    PruningConfig,
    SessionContext,
    _estimate_tokens,
)


# ---------------------------------------------------------------------------
# _estimate_tokens
# ---------------------------------------------------------------------------


class TestEstimateTokens:
    def test_empty_string_returns_one(self) -> None:
        assert _estimate_tokens("") == 1

    def test_short_text(self) -> None:
        # "hello" = 5 chars → 5/4 = 1.25 → int(1.25) = 1 → max(1, 1) = 1
        assert _estimate_tokens("hello") == 1

    def test_longer_text(self) -> None:
        text = "a" * 400  # 400 chars / 4 = 100 tokens
        assert _estimate_tokens(text) == 100

    def test_result_is_always_at_least_one(self) -> None:
        for text in ["", "x", "ab"]:
            assert _estimate_tokens(text) >= 1


# ---------------------------------------------------------------------------
# PruningConfig
# ---------------------------------------------------------------------------


class TestPruningConfig:
    def test_default_values(self) -> None:
        cfg = PruningConfig()
        assert cfg.strategy == ContextPruningStrategy.COMBINED
        assert cfg.temporal_decay_half_life_seconds == 3600.0
        assert abs(cfg.relevance_weight - 0.6) < 1e-9
        assert abs(cfg.temporal_weight - 0.4) < 1e-9

    def test_invalid_relevance_weight_raises(self) -> None:
        with pytest.raises(ValueError, match="relevance_weight"):
            PruningConfig(relevance_weight=1.5)

    def test_zero_relevance_weight_allowed(self) -> None:
        cfg = PruningConfig(relevance_weight=0.0)
        assert cfg.relevance_weight == 0.0
        assert cfg.temporal_weight == 1.0


# ---------------------------------------------------------------------------
# ContextEntry
# ---------------------------------------------------------------------------


class TestContextEntry:
    def test_construction(self) -> None:
        entry = ContextEntry(role="user", content="Hello")
        assert entry.role == "user"
        assert entry.content == "Hello"
        assert 0.0 <= entry.importance <= 1.0
        assert entry.token_count >= 1

    def test_custom_importance(self) -> None:
        entry = ContextEntry(role="user", content="Hi", importance=0.8)
        assert abs(entry.importance - 0.8) < 1e-9

    def test_invalid_importance_raises(self) -> None:
        with pytest.raises(ValueError, match="importance"):
            ContextEntry(role="user", content="Hi", importance=2.0)

    def test_custom_token_count(self) -> None:
        entry = ContextEntry(role="user", content="Hi", token_count=42)
        assert entry.token_count == 42

    def test_auto_token_count(self) -> None:
        text = "a" * 100
        entry = ContextEntry(role="user", content=text)
        assert entry.token_count == 25  # 100 / 4

    def test_to_dict_round_trip(self) -> None:
        entry = ContextEntry(
            role="assistant",
            content="Test response",
            importance=0.75,
            metadata={"tool": "search"},
        )
        data = entry.to_dict()
        restored = ContextEntry.from_dict(data)
        assert restored.role == entry.role
        assert restored.content == entry.content
        assert abs(restored.importance - entry.importance) < 1e-9
        assert restored.metadata == entry.metadata
        assert restored.entry_id == entry.entry_id

    def test_to_dict_contains_required_keys(self) -> None:
        entry = ContextEntry(role="user", content="test")
        d = entry.to_dict()
        for key in ("entry_id", "role", "content", "importance", "timestamp", "metadata", "token_count"):
            assert key in d

    def test_from_dict_with_optional_fields_missing(self) -> None:
        data = {
            "role": "user",
            "content": "minimal",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        entry = ContextEntry.from_dict(data)
        assert entry.role == "user"
        assert entry.content == "minimal"


# ---------------------------------------------------------------------------
# SessionContext
# ---------------------------------------------------------------------------


class TestSessionContext:
    def test_initial_state(self) -> None:
        session = SessionContext("s1")
        assert session.session_id == "s1"
        assert len(session) == 0
        assert session.total_tokens == 0
        assert session.remaining_tokens == session.max_tokens

    def test_add_entry(self) -> None:
        session = SessionContext("s1")
        entry = ContextEntry(role="user", content="hello")
        session.add(entry)
        assert len(session) == 1
        assert session.total_tokens == entry.token_count

    def test_remove_entry(self) -> None:
        session = SessionContext("s1")
        entry = ContextEntry(role="user", content="hello")
        session.add(entry)
        assert session.remove(entry.entry_id) is True
        assert len(session) == 0
        assert session.total_tokens == 0

    def test_remove_missing_returns_false(self) -> None:
        session = SessionContext("s1")
        assert session.remove("no-such-id") is False

    def test_clear(self) -> None:
        session = SessionContext("s1")
        session.add(ContextEntry(role="user", content="a"))
        session.add(ContextEntry(role="assistant", content="b"))
        session.clear()
        assert len(session) == 0
        assert session.total_tokens == 0

    def test_utilisation(self) -> None:
        session = SessionContext("s1", max_tokens=100)
        entry = ContextEntry(role="user", content="a" * 200, token_count=50)
        session.add(entry)
        assert abs(session.utilisation - 0.5) < 1e-9

    def test_entries_property_returns_copy(self) -> None:
        session = SessionContext("s1")
        session.add(ContextEntry(role="user", content="x"))
        entries = session.entries
        entries.clear()  # mutate the copy
        assert len(session) == 1  # original unaffected

    def test_prune_by_temporal(self) -> None:
        cfg = PruningConfig(
            strategy=ContextPruningStrategy.TEMPORAL,
            temporal_decay_half_life_seconds=1.0,
        )
        session = SessionContext("s1", max_tokens=10, pruning_config=cfg)
        old_ts = datetime(2000, 1, 1, tzinfo=timezone.utc)
        session.add(ContextEntry(role="user", content="old entry", timestamp=old_ts, token_count=5))
        session.add(ContextEntry(role="user", content="new entry", token_count=5))
        # budget is 10, total is 10, so no prune needed yet
        assert session.total_tokens == 10
        session.add(ContextEntry(role="user", content="one more", token_count=3))
        removed = session.prune(target_tokens=10)
        assert removed > 0
        assert session.total_tokens <= 10

    def test_prune_keeps_at_least_one_entry(self) -> None:
        session = SessionContext("s1", max_tokens=1)  # very tight budget
        session.add(ContextEntry(role="user", content="a" * 400, token_count=100))
        removed = session.prune(target_tokens=1)
        # Should not remove the last entry
        assert len(session) >= 1

    def test_serialise_round_trip(self) -> None:
        session = SessionContext("round-trip-test", namespace="ns1", max_tokens=2048)
        session.add(ContextEntry(role="user", content="hello"))
        session.add(ContextEntry(role="assistant", content="world"))
        data = session.to_dict()
        restored = SessionContext.from_dict(data)
        assert restored.session_id == session.session_id
        assert restored.namespace == session.namespace
        assert len(restored) == len(session)
        assert restored.total_tokens == session.total_tokens

    def test_to_json_is_valid_json(self) -> None:
        session = SessionContext("s-json")
        session.add(ContextEntry(role="user", content="test"))
        raw = session.to_json()
        parsed = json.loads(raw)
        assert parsed["session_id"] == "s-json"

    def test_from_json_round_trip(self) -> None:
        session = SessionContext("json-test")
        session.add(ContextEntry(role="user", content="hello world"))
        json_str = session.to_json()
        restored = SessionContext.from_json(json_str)
        assert restored.session_id == "json-test"
        assert len(restored) == 1
        assert restored.entries[0].content == "hello world"

    def test_serialized_size_bytes(self) -> None:
        session = SessionContext("s1")
        size = session.serialized_size_bytes()
        assert size > 0

    def test_relevance_score_without_embedding_returns_neutral(self) -> None:
        entry = ContextEntry(role="user", content="test")
        score = SessionContext._relevance_score(entry, None)
        assert score == 0.5


# ---------------------------------------------------------------------------
# ContextManager
# ---------------------------------------------------------------------------


class TestContextManagerSessions:
    def test_create_session_on_first_add(self) -> None:
        manager = ContextManager()
        manager.add_turn("user", "hello", session_id="new-session")
        assert manager.get_session("new-session") is not None

    def test_get_or_create_session(self) -> None:
        manager = ContextManager()
        session = manager.get_or_create_session("sess-1")
        assert session.session_id == "sess-1"
        # Second call returns the same object
        assert manager.get_or_create_session("sess-1") is session

    def test_get_session_missing_returns_none(self) -> None:
        manager = ContextManager()
        assert manager.get_session("ghost") is None

    def test_close_session(self) -> None:
        manager = ContextManager()
        manager.get_or_create_session("sess-x")
        assert manager.close_session("sess-x") is True
        assert manager.get_session("sess-x") is None

    def test_close_missing_session_returns_false(self) -> None:
        manager = ContextManager()
        assert manager.close_session("no-such") is False

    def test_active_session_count(self) -> None:
        manager = ContextManager()
        manager.get_or_create_session("a")
        manager.get_or_create_session("b")
        assert manager.active_session_count == 2

    def test_session_id_in_constructor(self) -> None:
        manager = ContextManager(session_id="pre-created")
        assert manager.get_session("pre-created") is not None

    def test_resolve_session_ambiguous_raises(self) -> None:
        manager = ContextManager()
        manager.get_or_create_session("s1")
        manager.get_or_create_session("s2")
        with pytest.raises(KeyError, match="Multiple"):
            manager.add_turn("user", "hello")

    def test_resolve_session_auto_creates_default(self) -> None:
        manager = ContextManager()
        entry = manager.add_turn("user", "hello")
        assert entry is not None
        assert manager.active_session_count == 1


class TestContextManagerTurns:
    def test_add_turn_returns_entry(self) -> None:
        manager = ContextManager(session_id="s1")
        entry = manager.add_turn("user", "hello", session_id="s1")
        assert isinstance(entry, ContextEntry)
        assert entry.role == "user"
        assert entry.content == "hello"

    def test_add_turn_with_metadata(self) -> None:
        manager = ContextManager(session_id="s1")
        entry = manager.add_turn("user", "hi", session_id="s1", metadata={"src": "api"})
        assert entry.metadata["src"] == "api"

    def test_add_turn_with_embedding_stored_in_metadata(self) -> None:
        manager = ContextManager(session_id="s1")
        emb = [0.1, 0.2, 0.3]
        entry = manager.add_turn("user", "hi", session_id="s1", embedding=emb)
        assert entry.metadata.get("_embedding") == emb

    def test_auto_prune_triggers_when_budget_exceeded(self) -> None:
        manager = ContextManager(
            session_id="s1",
            max_tokens_per_session=10,
            auto_prune=True,
        )
        # Add entries until budget is exceeded
        for i in range(20):
            manager.add_turn("user", "a" * 40, session_id="s1")  # ~10 tokens each

        session = manager.get_session("s1")
        assert session is not None
        # After auto-prune the total should be at or near the budget
        assert session.total_tokens <= session.max_tokens * 2  # some tolerance

    def test_auto_prune_disabled(self) -> None:
        manager = ContextManager(
            session_id="s1",
            max_tokens_per_session=5,
            auto_prune=False,
        )
        for i in range(3):
            manager.add_turn("user", "a" * 100, session_id="s1")
        session = manager.get_session("s1")
        assert session is not None
        # No pruning happened → token count exceeds budget
        assert session.total_tokens > session.max_tokens


class TestContextManagerGetContext:
    def test_get_context_returns_entries(self) -> None:
        manager = ContextManager(session_id="s1")
        manager.add_turn("user", "hello", session_id="s1")
        manager.add_turn("assistant", "world", session_id="s1")
        entries = manager.get_context(session_id="s1")
        assert isinstance(entries, list)
        assert len(entries) == 2

    def test_get_context_limit(self) -> None:
        manager = ContextManager(session_id="s1")
        for i in range(5):
            manager.add_turn("user", f"message {i}", session_id="s1")
        entries = manager.get_context(session_id="s1", limit=3)
        assert len(entries) == 3

    def test_get_context_as_messages(self) -> None:
        manager = ContextManager(session_id="s1")
        manager.add_turn("user", "hello", session_id="s1")
        messages = manager.get_context(session_id="s1", as_messages=True)
        assert isinstance(messages, list)
        assert isinstance(messages[0], dict)
        assert "role" in messages[0]
        assert "content" in messages[0]

    def test_get_token_usage(self) -> None:
        manager = ContextManager(session_id="s1", max_tokens_per_session=100)
        manager.add_turn("user", "test", session_id="s1")
        usage = manager.get_token_usage(session_id="s1")
        assert "used" in usage
        assert "max" in usage
        assert "remaining" in usage
        assert usage["used"] + usage["remaining"] == usage["max"]

    def test_prune_manually(self) -> None:
        manager = ContextManager(session_id="s1", max_tokens_per_session=1000, auto_prune=False)
        for i in range(5):
            manager.add_turn("user", "a" * 40, session_id="s1")
        removed = manager.prune(session_id="s1", target_tokens=10)
        assert isinstance(removed, int)


class TestContextManagerPersistence:
    def test_serialize_and_restore_session(self) -> None:
        manager = ContextManager(session_id="orig")
        manager.add_turn("user", "first turn", session_id="orig")
        manager.add_turn("assistant", "second turn", session_id="orig")

        json_str = manager.serialize_session(session_id="orig")

        manager2 = ContextManager()
        restored = manager2.restore_session(json_str)
        assert restored.session_id == "orig"
        assert len(restored) == 2
        assert restored.entries[0].content == "first turn"

    def test_restore_registers_in_session_registry(self) -> None:
        manager = ContextManager(session_id="s-persist")
        manager.add_turn("user", "hi", session_id="s-persist")
        json_str = manager.serialize_session(session_id="s-persist")

        manager2 = ContextManager()
        manager2.restore_session(json_str)
        assert manager2.get_session("s-persist") is not None
