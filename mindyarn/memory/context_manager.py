"""mindyarn.memory.context_manager – Session working-memory and context pruning.

This module implements the Context Manager component of Phase 1.1 (Milestone 1.1).

The Context Manager sits between the agent and the Vector Store.  It
maintains per-session **working memory** – the small, high-relevance window
of recent conversation turns and active task context that an agent needs
*right now*.  Unlike the persistent vector store, working memory is:

* **Ephemeral** – scoped to a session; garbage-collected when the session ends.
* **Token-budgeted** – every entry has an approximate token count; the total
  is kept below a configurable ``max_tokens`` limit.
* **Pruning-aware** – when the budget is exceeded, low-value entries are
  evicted using one of three strategies:

  ``RELEVANCE``
      Score entries by semantic similarity to the current query; drop
      the lowest-scoring entries first.

  ``TEMPORAL``
      Apply an exponential decay to entry scores based on age; older
      entries are evicted first.

  ``COMBINED``
      Weighted sum of relevance score and temporal score (default).

Serialization
-------------
The session context is serializable to / from a compact JSON envelope so that
it can be stored in the Vector Store (working-memory tier) and restored across
process restarts::

    data = session.to_dict()       # < 10 KB for typical sessions
    session2 = SessionContext.from_dict(data)

Example usage::

    from mindyarn.memory.context_manager import ContextManager, PruningConfig

    manager = ContextManager(
        session_id="sess-abc123",
        max_tokens=4096,
        pruning=PruningConfig(strategy=ContextPruningStrategy.COMBINED),
    )

    manager.add_turn("user", "What display settings do I have?")
    manager.add_turn("assistant", "You prefer dark mode.")

    ctx = manager.get_context(query="color theme")
    for entry in ctx:
        print(entry.role, entry.content)
"""

from __future__ import annotations

import json
import logging
import math
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Token estimation constant
# ---------------------------------------------------------------------------

# Approximate characters per token for English text.  The true value depends
# on the tokenizer; 4.0 is a safe underestimate for most LLM tokenizers.
_CHARS_PER_TOKEN: float = 4.0


def _estimate_tokens(text: str) -> int:
    """Estimate the number of LLM tokens in *text*.

    Uses a simple character-count heuristic (4 chars ≈ 1 token) that works
    reasonably well for English prose without requiring a tokenizer dependency.

    Args:
        text: The text to estimate.

    Returns:
        Approximate token count (always ≥ 1).
    """
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class ContextPruningStrategy(str, Enum):
    """Strategy used to select entries for eviction when the token budget is full.

    Attributes:
        RELEVANCE: Keep only entries most semantically relevant to the current
            query.  Requires a query string to be supplied to the pruning call.
        TEMPORAL: Keep the most recent entries; evict oldest first.
        COMBINED: Weighted combination of relevance and recency (default).
    """

    RELEVANCE = "relevance"
    TEMPORAL = "temporal"
    COMBINED = "combined"


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


class PruningConfig:
    """Configuration for the context-pruning algorithm.

    Args:
        strategy: Which pruning strategy to apply.
        temporal_decay_half_life_seconds: Half-life for temporal decay scoring.
            A context entry is worth half its initial importance after this
            many seconds.  Default: 3600 (1 hour).
        relevance_weight: Weight given to semantic relevance vs temporal decay
            in the COMBINED strategy.  Must be in ``[0, 1]``; the temporal
            weight is ``1 - relevance_weight``.
        min_importance_to_keep: Entries with importance below this threshold
            are always candidates for eviction regardless of score.
    """

    def __init__(
        self,
        strategy: ContextPruningStrategy = ContextPruningStrategy.COMBINED,
        temporal_decay_half_life_seconds: float = 3600.0,
        relevance_weight: float = 0.6,
        min_importance_to_keep: float = 0.2,
    ) -> None:
        if not 0.0 <= relevance_weight <= 1.0:
            raise ValueError(f"relevance_weight must be in [0, 1], got {relevance_weight}")
        self.strategy = strategy
        self.temporal_decay_half_life_seconds = temporal_decay_half_life_seconds
        self.relevance_weight = relevance_weight
        self.temporal_weight = 1.0 - relevance_weight
        self.min_importance_to_keep = min_importance_to_keep


class ContextEntry:
    """A single unit of context stored in working memory.

    Args:
        role: Speaker role – typically ``"user"``, ``"assistant"``,
            ``"system"``, or ``"tool"``.
        content: The text content of this turn/entry.
        importance: Normalised importance score in ``[0, 1]``.  Used during
            pruning to prefer keeping high-importance entries.
        entry_id: Unique identifier; auto-generated if not provided.
        timestamp: UTC timestamp when this entry was added.
        metadata: Arbitrary key-value metadata (tags, tool name, etc.).
        token_count: Pre-computed token count; estimated automatically if not
            supplied.
    """

    __slots__ = (
        "entry_id",
        "role",
        "content",
        "importance",
        "timestamp",
        "metadata",
        "token_count",
    )

    def __init__(
        self,
        role: str,
        content: str,
        *,
        importance: float = 0.5,
        entry_id: str | None = None,
        timestamp: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        token_count: int | None = None,
    ) -> None:
        if not 0.0 <= importance <= 1.0:
            raise ValueError(f"importance must be in [0, 1], got {importance}")
        self.entry_id: str = entry_id or str(uuid.uuid4())
        self.role: str = role
        self.content: str = content
        self.importance: float = importance
        self.timestamp: datetime = timestamp or datetime.now(timezone.utc)
        self.metadata: dict[str, Any] = metadata or {}
        self.token_count: int = token_count if token_count is not None else _estimate_tokens(content)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary.

        Returns:
            A flat dictionary safe for ``json.dumps``.
        """
        return {
            "entry_id": self.entry_id,
            "role": self.role,
            "content": self.content,
            "importance": self.importance,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
            "token_count": self.token_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextEntry:
        """Deserialise from a dictionary produced by :meth:`to_dict`.

        Args:
            data: Dictionary representation of a :class:`ContextEntry`.

        Returns:
            Reconstructed :class:`ContextEntry`.
        """
        return cls(
            role=data["role"],
            content=data["content"],
            importance=data.get("importance", 0.5),
            entry_id=data.get("entry_id"),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            metadata=data.get("metadata", {}),
            token_count=data.get("token_count"),
        )

    def __repr__(self) -> str:  # pragma: no cover
        preview = self.content[:50].replace("\n", " ")
        return (
            f"ContextEntry(role={self.role!r}, tokens={self.token_count}, "
            f"importance={self.importance:.2f}, content={preview!r})"
        )


# ---------------------------------------------------------------------------
# SessionContext
# ---------------------------------------------------------------------------


class SessionContext:
    """Ordered working memory for a single agent session.

    Maintains an insertion-ordered list of :class:`ContextEntry` objects and
    tracks cumulative token usage.  When the token budget is exceeded, the
    :meth:`prune` method removes low-value entries.

    Args:
        session_id: Unique identifier for this session.
        namespace: Agent / domain namespace (e.g. ``"personal"``).
        max_tokens: Hard cap on total working-memory tokens.
        pruning_config: Pruning behaviour configuration.
        created_at: Session creation time; defaults to ``now(UTC)``.
    """

    def __init__(
        self,
        session_id: str | None = None,
        *,
        namespace: str = "default",
        max_tokens: int = 4096,
        pruning_config: PruningConfig | None = None,
        created_at: datetime | None = None,
    ) -> None:
        self.session_id: str = session_id or str(uuid.uuid4())
        self.namespace: str = namespace
        self.max_tokens: int = max_tokens
        self.pruning_config: PruningConfig = pruning_config or PruningConfig()
        self.created_at: datetime = created_at or datetime.now(timezone.utc)
        self.updated_at: datetime = self.created_at

        self._entries: list[ContextEntry] = []
        self._total_tokens: int = 0

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def entries(self) -> list[ContextEntry]:
        """Ordered list of context entries (oldest first)."""
        return list(self._entries)

    @property
    def total_tokens(self) -> int:
        """Current token usage across all entries."""
        return self._total_tokens

    @property
    def remaining_tokens(self) -> int:
        """How many tokens are left before the budget is exhausted."""
        return max(0, self.max_tokens - self._total_tokens)

    @property
    def utilisation(self) -> float:
        """Token budget utilisation in ``[0, 1]``."""
        return self._total_tokens / self.max_tokens if self.max_tokens > 0 else 1.0

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    def add(self, entry: ContextEntry) -> None:
        """Append an entry to the context without triggering pruning.

        Use :meth:`ContextManager.add_turn` to automatically prune when the
        budget is exceeded.

        Args:
            entry: The context entry to append.
        """
        self._entries.append(entry)
        self._total_tokens += entry.token_count
        self.updated_at = datetime.now(timezone.utc)

    def remove(self, entry_id: str) -> bool:
        """Remove an entry by its ID.

        Args:
            entry_id: ID of the entry to remove.

        Returns:
            ``True`` if found and removed, ``False`` otherwise.
        """
        for i, entry in enumerate(self._entries):
            if entry.entry_id == entry_id:
                self._total_tokens -= entry.token_count
                self._entries.pop(i)
                self.updated_at = datetime.now(timezone.utc)
                return True
        return False

    def clear(self) -> None:
        """Remove all entries and reset token count."""
        self._entries.clear()
        self._total_tokens = 0
        self.updated_at = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Pruning
    # ------------------------------------------------------------------

    def prune(
        self,
        target_tokens: int | None = None,
        query: str | None = None,
        query_embedding: list[float] | None = None,
    ) -> int:
        """Evict low-value entries until the token budget is within *target_tokens*.

        Args:
            target_tokens: Desired maximum token count after pruning.  Defaults
                to ``self.max_tokens``.
            query: The current query text (used for relevance scoring).
            query_embedding: Pre-computed query embedding vector.  If not
                supplied and the strategy requires embeddings, cosine
                similarity falls back to zero for all entries.

        Returns:
            Number of entries removed.
        """
        target = target_tokens or self.max_tokens
        if self._total_tokens <= target:
            return 0

        scores = self._score_entries(query=query, query_embedding=query_embedding)
        # Sort ascending: lowest score first (evict these first)
        sorted_entries = sorted(
            self._entries, key=lambda e: scores.get(e.entry_id, 0.0)
        )

        removed = 0
        for entry in sorted_entries:
            if self._total_tokens <= target:
                break
            # Never evict the very last entry (keep at least one turn)
            if len(self._entries) <= 1:
                break
            if self.remove(entry.entry_id):
                removed += 1

        logger.debug(
            "Context pruned",
            extra={
                "session_id": self.session_id,
                "removed": removed,
                "remaining_entries": len(self._entries),
                "total_tokens": self._total_tokens,
            },
        )
        return removed

    def _score_entries(
        self,
        query: str | None,
        query_embedding: list[float] | None,
    ) -> dict[str, float]:
        """Compute a retention score for each entry.

        Higher score = more valuable = should be kept.

        Args:
            query: Optional query string for relevance scoring.
            query_embedding: Optional pre-computed embedding for the query.

        Returns:
            Mapping from entry_id to retention score.
        """
        now = datetime.now(timezone.utc)
        strategy = self.pruning_config.strategy
        scores: dict[str, float] = {}

        for entry in self._entries:
            temporal = self._temporal_score(entry, now)
            relevance = self._relevance_score(entry, query_embedding)

            if strategy == ContextPruningStrategy.TEMPORAL:
                score = temporal
            elif strategy == ContextPruningStrategy.RELEVANCE:
                score = relevance
            else:  # COMBINED
                score = (
                    self.pruning_config.relevance_weight * relevance
                    + self.pruning_config.temporal_weight * temporal
                )

            # Boost by importance
            score = score * (0.5 + 0.5 * entry.importance)

            # Entries below the minimum importance floor get a negative boost
            if entry.importance < self.pruning_config.min_importance_to_keep:
                score *= 0.25

            scores[entry.entry_id] = score

        return scores

    def _temporal_score(self, entry: ContextEntry, now: datetime) -> float:
        """Compute an exponential decay score based on entry age.

        Returns a value in ``[0, 1]`` where 1.0 = just added, decaying with
        the configured half-life.
        """
        age_seconds = (now - entry.timestamp).total_seconds()
        half_life = self.pruning_config.temporal_decay_half_life_seconds
        return math.exp(-math.log(2) * age_seconds / half_life)

    @staticmethod
    def _relevance_score(entry: ContextEntry, query_embedding: list[float] | None) -> float:
        """Compute cosine similarity between the entry content and the query.

        Returns ``0.5`` (neutral) if no embedding is available.
        """
        if query_embedding is None:
            return 0.5

        content_embedding = entry.metadata.get("_embedding")
        if content_embedding is None:
            return 0.5

        # Cosine similarity
        dot = sum(a * b for a, b in zip(query_embedding, content_embedding))
        norm_q = math.sqrt(sum(x * x for x in query_embedding)) or 1.0
        norm_c = math.sqrt(sum(x * x for x in content_embedding)) or 1.0
        similarity = dot / (norm_q * norm_c)
        return max(0.0, min(1.0, (similarity + 1.0) / 2.0))  # normalise to [0,1]

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialise the session context to a JSON-compatible dictionary.

        The serialised form is designed to stay under 10 KB for typical
        sessions (≤ 20 conversation turns of moderate length).

        Returns:
            Dictionary safe for ``json.dumps``.
        """
        return {
            "session_id": self.session_id,
            "namespace": self.namespace,
            "max_tokens": self.max_tokens,
            "total_tokens": self._total_tokens,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "pruning": {
                "strategy": self.pruning_config.strategy.value,
                "temporal_decay_half_life_seconds": (
                    self.pruning_config.temporal_decay_half_life_seconds
                ),
                "relevance_weight": self.pruning_config.relevance_weight,
                "min_importance_to_keep": self.pruning_config.min_importance_to_keep,
            },
            "entries": [e.to_dict() for e in self._entries],
        }

    def to_json(self) -> str:
        """Serialise to a compact JSON string.

        Returns:
            JSON string representation.
        """
        return json.dumps(self.to_dict(), separators=(",", ":"))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionContext:
        """Reconstruct a :class:`SessionContext` from a serialised dictionary.

        Args:
            data: Dictionary produced by :meth:`to_dict`.

        Returns:
            Restored :class:`SessionContext`.
        """
        pruning_data = data.get("pruning", {})
        pruning_config = PruningConfig(
            strategy=ContextPruningStrategy(
                pruning_data.get("strategy", ContextPruningStrategy.COMBINED.value)
            ),
            temporal_decay_half_life_seconds=pruning_data.get(
                "temporal_decay_half_life_seconds", 3600.0
            ),
            relevance_weight=pruning_data.get("relevance_weight", 0.6),
            min_importance_to_keep=pruning_data.get("min_importance_to_keep", 0.2),
        )

        session = cls(
            session_id=data["session_id"],
            namespace=data.get("namespace", "default"),
            max_tokens=data.get("max_tokens", 4096),
            pruning_config=pruning_config,
            created_at=datetime.fromisoformat(data["created_at"]),
        )
        session.updated_at = datetime.fromisoformat(data["updated_at"])

        for entry_data in data.get("entries", []):
            entry = ContextEntry.from_dict(entry_data)
            session._entries.append(entry)
            session._total_tokens += entry.token_count

        return session

    @classmethod
    def from_json(cls, json_str: str) -> SessionContext:
        """Reconstruct from a JSON string.

        Args:
            json_str: JSON string produced by :meth:`to_json`.

        Returns:
            Restored :class:`SessionContext`.
        """
        return cls.from_dict(json.loads(json_str))

    def serialized_size_bytes(self) -> int:
        """Return the byte size of the JSON serialisation.

        Returns:
            Number of bytes in the compact JSON form.
        """
        return len(self.to_json().encode("utf-8"))

    def __len__(self) -> int:
        return len(self._entries)

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"SessionContext("
            f"session_id={self.session_id!r}, "
            f"entries={len(self._entries)}, "
            f"tokens={self._total_tokens}/{self.max_tokens})"
        )


# ---------------------------------------------------------------------------
# ContextManager
# ---------------------------------------------------------------------------


class ContextManager:
    """High-level manager for session context across multiple sessions.

    Maintains a registry of active :class:`SessionContext` objects keyed by
    session ID.  Provides methods to:

    * Open / resume sessions.
    * Add turns with automatic pruning.
    * Retrieve the current context window for injection into an LLM prompt.
    * Persist and restore sessions (JSON round-trip).

    Args:
        default_namespace: Default namespace applied to new sessions.
        max_tokens_per_session: Default token budget for new sessions.
        pruning_config: Default pruning configuration for new sessions.
        auto_prune: If ``True`` (default), prune after every ``add_turn``
            call when the token budget is exceeded.
    """

    def __init__(
        self,
        *,
        session_id: str | None = None,
        default_namespace: str = "default",
        max_tokens_per_session: int = 4096,
        pruning_config: PruningConfig | None = None,
        auto_prune: bool = True,
    ) -> None:
        self._sessions: dict[str, SessionContext] = {}
        self._default_namespace = default_namespace
        self._max_tokens = max_tokens_per_session
        self._pruning_config = pruning_config or PruningConfig()
        self._auto_prune = auto_prune

        # Create a default session if a session_id is provided at construction
        if session_id:
            self.get_or_create_session(session_id)

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def get_or_create_session(
        self,
        session_id: str | None = None,
        *,
        namespace: str | None = None,
        max_tokens: int | None = None,
    ) -> SessionContext:
        """Return an existing session or create a new one.

        Args:
            session_id: Session identifier.  A new UUID is generated if
                ``None``.
            namespace: Override the default namespace for this session.
            max_tokens: Override the default token budget.

        Returns:
            The :class:`SessionContext` for *session_id*.
        """
        sid = session_id or str(uuid.uuid4())
        if sid not in self._sessions:
            self._sessions[sid] = SessionContext(
                session_id=sid,
                namespace=namespace or self._default_namespace,
                max_tokens=max_tokens or self._max_tokens,
                pruning_config=self._pruning_config,
            )
            logger.debug("Session created", extra={"session_id": sid})
        return self._sessions[sid]

    def get_session(self, session_id: str) -> SessionContext | None:
        """Return the session for *session_id*, or ``None`` if it doesn't exist.

        Args:
            session_id: Session identifier to look up.

        Returns:
            The :class:`SessionContext`, or ``None``.
        """
        return self._sessions.get(session_id)

    def close_session(self, session_id: str) -> bool:
        """Remove a session from the registry.

        Args:
            session_id: The session to close.

        Returns:
            ``True`` if the session existed and was removed.
        """
        if session_id in self._sessions:
            del self._sessions[session_id]
            logger.debug("Session closed", extra={"session_id": session_id})
            return True
        return False

    @property
    def active_session_count(self) -> int:
        """Number of currently active sessions."""
        return len(self._sessions)

    # ------------------------------------------------------------------
    # Context operations
    # ------------------------------------------------------------------

    def add_turn(
        self,
        role: str,
        content: str,
        *,
        session_id: str | None = None,
        importance: float = 0.5,
        metadata: dict[str, Any] | None = None,
        embedding: list[float] | None = None,
    ) -> ContextEntry:
        """Append a conversation turn to the session context.

        If the session does not exist it is created automatically.

        After adding, if ``auto_prune`` is enabled and the total token count
        exceeds the budget, :meth:`SessionContext.prune` is called.

        Args:
            role: Speaker role (``"user"``, ``"assistant"``, etc.).
            content: The text content of the turn.
            session_id: Target session.  If ``None``, a single-session
                ContextManager is assumed and the first (or only) active
                session is used.  Raises ``KeyError`` if there are multiple
                sessions and no ID is provided.
            importance: Importance score in ``[0, 1]``.
            metadata: Additional metadata to attach to the entry.
            embedding: Pre-computed embedding vector (stored in metadata for
                relevance-based pruning).

        Returns:
            The newly created :class:`ContextEntry`.

        Raises:
            KeyError: If ``session_id`` is ``None`` and there are multiple
                active sessions.
        """
        session = self._resolve_session(session_id)
        meta = metadata or {}
        if embedding is not None:
            meta["_embedding"] = embedding

        entry = ContextEntry(
            role=role,
            content=content,
            importance=importance,
            metadata=meta,
        )
        session.add(entry)

        if self._auto_prune and session.total_tokens > session.max_tokens:
            session.prune()

        return entry

    def get_context(
        self,
        session_id: str | None = None,
        *,
        query: str | None = None,
        query_embedding: list[float] | None = None,
        limit: int | None = None,
        as_messages: bool = False,
    ) -> list[ContextEntry] | list[dict[str, str]]:
        """Return the current context window entries for a session.

        Args:
            session_id: Target session.
            query: Optional query for relevance re-ranking of the returned
                entries.  Entries are still returned in insertion order; this
                parameter currently influences only which entries survive
                pruning when the budget is at capacity.
            query_embedding: Pre-computed embedding for *query*.
            limit: Maximum number of entries to return.  ``None`` returns all.
            as_messages: If ``True``, return a list of ``{"role": ...,
                "content": ...}`` dicts suitable for direct injection into an
                OpenAI-style messages array.

        Returns:
            A list of :class:`ContextEntry` objects (default) or message dicts
            (if ``as_messages=True``).
        """
        session = self._resolve_session(session_id)
        entries = session.entries  # already a fresh copy

        if limit is not None:
            # Return the most recent *limit* entries
            entries = entries[-limit:]

        if as_messages:
            return [{"role": e.role, "content": e.content} for e in entries]
        return entries

    def get_token_usage(self, session_id: str | None = None) -> dict[str, int]:
        """Return token budget statistics for a session.

        Args:
            session_id: Target session.

        Returns:
            Dictionary with keys ``"used"``, ``"max"``, ``"remaining"``.
        """
        session = self._resolve_session(session_id)
        return {
            "used": session.total_tokens,
            "max": session.max_tokens,
            "remaining": session.remaining_tokens,
        }

    def prune(
        self,
        session_id: str | None = None,
        *,
        target_tokens: int | None = None,
        query: str | None = None,
        query_embedding: list[float] | None = None,
    ) -> int:
        """Manually trigger context pruning for a session.

        Args:
            session_id: Target session.
            target_tokens: Desired maximum tokens after pruning.
            query: Query text for relevance scoring.
            query_embedding: Pre-computed embedding for the query.

        Returns:
            Number of entries removed.
        """
        session = self._resolve_session(session_id)
        return session.prune(
            target_tokens=target_tokens,
            query=query,
            query_embedding=query_embedding,
        )

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def serialize_session(self, session_id: str | None = None) -> str:
        """Serialise a session to a compact JSON string.

        Args:
            session_id: Session to serialise.

        Returns:
            JSON string representation (typically < 10 KB).
        """
        session = self._resolve_session(session_id)
        return session.to_json()

    def restore_session(self, json_str: str) -> SessionContext:
        """Restore a previously serialised session.

        The restored session is registered in the session registry, replacing
        any existing session with the same ID.

        Args:
            json_str: JSON string produced by :meth:`serialize_session`.

        Returns:
            The restored :class:`SessionContext`.
        """
        session = SessionContext.from_json(json_str)
        self._sessions[session.session_id] = session
        logger.debug(
            "Session restored",
            extra={
                "session_id": session.session_id,
                "entries": len(session),
                "total_tokens": session.total_tokens,
            },
        )
        return session

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_session(self, session_id: str | None) -> SessionContext:
        """Return the session for *session_id*, creating one if needed.

        Args:
            session_id: Explicit session ID, or ``None`` to use the only
                active session.

        Returns:
            The target :class:`SessionContext`.

        Raises:
            KeyError: If ``session_id`` is ``None`` and multiple sessions are
                active (ambiguous).
        """
        if session_id is not None:
            return self.get_or_create_session(session_id)

        # Single-session shortcut
        if len(self._sessions) == 1:
            return next(iter(self._sessions.values()))

        if len(self._sessions) == 0:
            # Auto-create a default session
            return self.get_or_create_session()

        raise KeyError(
            "Multiple active sessions; provide session_id explicitly."
        )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"ContextManager("
            f"active_sessions={self.active_session_count}, "
            f"max_tokens={self._max_tokens})"
        )
