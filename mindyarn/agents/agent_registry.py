"""mindyarn.agents.agent_registry – Agent lifecycle management registry.

The Agent Registry is the single source of truth for all agents currently
known to the MindYarn runtime.  It provides:

* **Registration / deregistration** – add or remove agents at runtime.
* **Lookup** – retrieve an agent entry by ID, type, or capability.
* **Lifecycle tracking** – record last-active timestamps and current state.
* **Permission namespace isolation** – each entry carries its memory namespace
  so the Master Agent can enforce access controls before routing.

Design notes
------------
The registry is intentionally *not* a singleton.  Callers (primarily the
Master Agent) own the registry instance, which makes testing straightforward.

Example::

    from mindyarn.agents.agent_registry import AgentRegistry, RegistryEntry

    registry = AgentRegistry()
    entry = RegistryEntry(
        agent_id="business-001",
        agent_type="business",
        memory_namespace="business",
        capabilities=["revenue", "invoicing"],
    )
    registry.register(entry)

    result = registry.get("business-001")
    assert result is not None
    assert result.agent_type == "business"
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent statistics container
# ---------------------------------------------------------------------------


@dataclass
class AgentStatistics:
    """Runtime statistics tracked per agent.

    Attributes:
        total_requests: Total number of requests processed.
        successful_requests: Number of requests that completed without error.
        failed_requests: Number of requests that raised an error.
        total_response_time_ms: Cumulative response time in milliseconds.
        total_tokens_used: Total LLM tokens consumed across all requests.
        last_activity: UTC timestamp of the most recent request.
        last_response_time_ms: Response time of the most recent request in ms.
        error_timestamps: List of UTC timestamps for recent errors (kept for
            rolling window calculations; capped at 1 000 entries).
    """

    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    total_response_time_ms: float = 0.0
    total_tokens_used: int = 0
    last_activity: datetime | None = None
    last_response_time_ms: float | None = None
    error_timestamps: list[datetime] = field(default_factory=list)

    # Maximum number of error timestamps retained in memory.
    _MAX_ERROR_HISTORY: ClassVar[int] = 1_000

    @property
    def avg_response_time_ms(self) -> float | None:
        """Average response time in ms, or ``None`` if no requests recorded.

        Returns:
            Average response time in milliseconds, or ``None``.
        """
        if self.total_requests == 0:
            return None
        return self.total_response_time_ms / self.total_requests

    def error_count_in_window(self, window_seconds: int) -> int:
        """Return the number of errors that occurred in the last *window_seconds*.

        Args:
            window_seconds: Time window in seconds to look back.

        Returns:
            Error count within the requested window.
        """
        cutoff = datetime.now(timezone.utc)
        from datetime import timedelta
        cutoff = cutoff - timedelta(seconds=window_seconds)
        return sum(1 for ts in self.error_timestamps if ts >= cutoff)

    def record_request(
        self,
        *,
        success: bool,
        response_time_ms: float,
        tokens_used: int = 0,
    ) -> None:
        """Update statistics after a request completes.

        Args:
            success: Whether the request succeeded.
            response_time_ms: Wall-clock time for the request in milliseconds.
            tokens_used: LLM tokens consumed by this request.
        """
        self.total_requests += 1
        self.total_response_time_ms += response_time_ms
        self.total_tokens_used += tokens_used
        self.last_activity = datetime.now(timezone.utc)
        self.last_response_time_ms = response_time_ms

        if success:
            self.successful_requests += 1
        else:
            self.failed_requests += 1
            self.error_timestamps.append(datetime.now(timezone.utc))
            # Trim the history list to avoid unbounded growth.
            if len(self.error_timestamps) > self._MAX_ERROR_HISTORY:
                self.error_timestamps = self.error_timestamps[-self._MAX_ERROR_HISTORY:]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class RegistryError(Exception):
    """Raised for agent registry operation failures.

    Args:
        message: Human-readable description of the error.
        agent_id: Optional agent identifier related to the error.
    """

    def __init__(self, message: str, *, agent_id: str = "") -> None:
        super().__init__(message)
        self.agent_id = agent_id


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class RegistryEntry:
    """A single agent record in the registry.

    Attributes:
        agent_id: Globally unique agent identifier.
        agent_type: Domain label (e.g. ``"business"``, ``"personal"``).
        memory_namespace: Memory namespace scoped to this agent.
        capabilities: List of capability tags this agent declares.
        metadata: Arbitrary key-value pairs (version, autonomy_level, etc.).
        registered_at: UTC timestamp when the entry was added.
        last_active_at: UTC timestamp of the most recent activity update.
        is_active: Whether the agent is currently available for routing.
        statistics: Runtime statistics accumulated across all processed requests.
    """

    agent_id: str
    agent_type: str
    memory_namespace: str = ""
    capabilities: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    registered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_active_at: datetime | None = None
    is_active: bool = True
    statistics: AgentStatistics = field(default_factory=AgentStatistics)

    def __post_init__(self) -> None:
        if not self.memory_namespace:
            self.memory_namespace = self.agent_type


# ---------------------------------------------------------------------------
# AgentRegistry
# ---------------------------------------------------------------------------


class AgentRegistry:
    """In-memory registry for agent lifecycle management.

    Agents are keyed by their ``agent_id``.  Multiple agents of the same type
    may coexist (e.g. two ``"business"`` agents for different customers).

    All public methods are synchronous because the registry operates entirely
    in-process with no I/O.  Async variants are not needed here.

    Example::

        registry = AgentRegistry()
        registry.register(RegistryEntry(agent_id="biz-1", agent_type="business"))
        entry = registry.get("biz-1")
    """

    def __init__(self) -> None:
        self._entries: dict[str, RegistryEntry] = {}

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, entry: RegistryEntry) -> None:
        """Add or update an agent entry in the registry.

        If an entry with the same ``agent_id`` already exists it is replaced.

        Args:
            entry: The :class:`RegistryEntry` to register.

        Raises:
            RegistryError: If ``entry.agent_id`` is empty.
        """
        if not entry.agent_id:
            raise RegistryError("agent_id must not be empty.", agent_id="")
        if entry.agent_id in self._entries:
            logger.debug("registry.update", agent_id=entry.agent_id, agent_type=entry.agent_type)
        else:
            logger.debug("registry.register", agent_id=entry.agent_id, agent_type=entry.agent_type)
        self._entries[entry.agent_id] = entry

    def deregister(self, agent_id: str) -> bool:
        """Remove an agent from the registry.

        Args:
            agent_id: Identifier of the agent to remove.

        Returns:
            ``True`` if the entry was found and removed, ``False`` otherwise.
        """
        if agent_id in self._entries:
            del self._entries[agent_id]
            logger.debug("registry.deregister", agent_id=agent_id)
            return True
        return False

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def get(self, agent_id: str) -> RegistryEntry | None:
        """Retrieve an entry by agent ID.

        Args:
            agent_id: The agent's unique identifier.

        Returns:
            The :class:`RegistryEntry`, or ``None`` if not found.
        """
        return self._entries.get(agent_id)

    def list_all(self, *, include_inactive: bool = False) -> list[RegistryEntry]:
        """Return all registered entries.

        Args:
            include_inactive: When ``True``, include entries where
                ``is_active=False``.  Defaults to ``False``.

        Returns:
            List of :class:`RegistryEntry` objects.
        """
        entries = list(self._entries.values())
        if not include_inactive:
            entries = [e for e in entries if e.is_active]
        return entries

    def list_by_type(
        self,
        agent_type: str,
        *,
        include_inactive: bool = False,
    ) -> list[RegistryEntry]:
        """Return all entries matching a given agent type.

        Args:
            agent_type: Domain label to filter by (case-sensitive).
            include_inactive: When ``True``, include inactive entries.

        Returns:
            Filtered list of :class:`RegistryEntry` objects.
        """
        return [
            e
            for e in self._entries.values()
            if e.agent_type == agent_type
            and (include_inactive or e.is_active)
        ]

    def list_by_capability(
        self,
        capabilities: list[str],
        *,
        require_all: bool = False,
    ) -> list[RegistryEntry]:
        """Return entries that declare at least one of the given capabilities.

        Args:
            capabilities: List of capability tags to match.
            require_all: When ``True``, the entry must declare *all* of the
                requested capabilities.  When ``False`` (default), at least
                one match is enough.

        Returns:
            Filtered list of active :class:`RegistryEntry` objects, ordered
            by the number of matching capabilities (descending).
        """
        if not capabilities:
            return []

        cap_set = set(capabilities)
        results: list[tuple[int, RegistryEntry]] = []
        for entry in self._entries.values():
            if not entry.is_active:
                continue
            entry_caps = set(entry.capabilities)
            matches = cap_set & entry_caps
            if require_all and matches != cap_set:
                continue
            if matches:
                results.append((len(matches), entry))

        results.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in results]

    # ------------------------------------------------------------------
    # Lifecycle updates
    # ------------------------------------------------------------------

    def mark_active(self, agent_id: str) -> None:
        """Update the ``last_active_at`` timestamp for an agent.

        Args:
            agent_id: The agent to mark as recently active.

        Raises:
            RegistryError: If the agent is not registered.
        """
        entry = self._entries.get(agent_id)
        if entry is None:
            raise RegistryError(
                f"Agent {agent_id!r} is not registered.",
                agent_id=agent_id,
            )
        entry.last_active_at = datetime.now(timezone.utc)

    def record_request(
        self,
        agent_id: str,
        *,
        success: bool,
        response_time_ms: float,
        tokens_used: int = 0,
    ) -> None:
        """Record the outcome of a processed request against an agent's statistics.

        Updates :attr:`RegistryEntry.statistics` for the given agent.  A
        ``RegistryError`` is logged (not raised) when the agent is not found so
        that callers on the hot path are not disrupted.

        Args:
            agent_id: Identifier of the agent that handled the request.
            success: Whether the request completed without error.
            response_time_ms: Wall-clock time for the request in milliseconds.
            tokens_used: LLM tokens consumed by this request.
        """
        entry = self._entries.get(agent_id)
        if entry is None:
            logger.warning(
                "registry.record_request.unknown_agent agent_id=%s", agent_id
            )
            return
        entry.statistics.record_request(
            success=success,
            response_time_ms=response_time_ms,
            tokens_used=tokens_used,
        )
        entry.last_active_at = datetime.now(timezone.utc)

    def set_active(self, agent_id: str, *, active: bool) -> None:
        """Enable or disable an agent for routing.

        Args:
            agent_id: The agent to update.
            active: New active status.

        Raises:
            RegistryError: If the agent is not registered.
        """
        entry = self._entries.get(agent_id)
        if entry is None:
            raise RegistryError(
                f"Agent {agent_id!r} is not registered.",
                agent_id=agent_id,
            )
        entry.is_active = active
        logger.debug("registry.set_active", agent_id=agent_id, active=active)

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def count(self, *, include_inactive: bool = False) -> int:
        """Return the total number of registered agents.

        Args:
            include_inactive: When ``True``, count inactive entries too.

        Returns:
            Entry count.
        """
        if include_inactive:
            return len(self._entries)
        return sum(1 for e in self._entries.values() if e.is_active)

    def __len__(self) -> int:
        """Return total entry count (including inactive)."""
        return len(self._entries)

    def __contains__(self, agent_id: str) -> bool:
        """Support ``agent_id in registry`` membership test."""
        return agent_id in self._entries

    def __repr__(self) -> str:  # pragma: no cover
        return f"AgentRegistry(count={len(self._entries)})"
