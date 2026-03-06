"""mindyarn.base – Core abstract base classes and shared protocols.

Every concrete subsystem (agents, memory, workflows, integrations) must
implement the interfaces defined here.  The contracts are intentionally
minimal: they mandate a lifecycle and a small set of operations while leaving
all implementation details to subclasses.

Design principles
-----------------
* **Async-first** – all I/O-bound lifecycle hooks are *coroutines* so that
  the framework can run agents concurrently with ``asyncio`` without blocking
  the event loop.
* **Lifecycle safety** – state transitions are validated by
  :class:`AgentLifecycle`, preventing illegal state changes at runtime.
* **Type-safe** – generic type parameters are used wherever the return type of
  an operation depends on the concrete implementation.
* **Extensible** – adding a new subsystem only requires subclassing the
  appropriate base class; the rest of the framework discovers it through the
  registry helpers in :mod:`mindyarn.base.registry`.

Public API
----------
Base classes:
    BaseAgent, BaseMemory, BaseWorkflow, BaseIntegration

Enumerations:
    AgentState, MemoryTier, WorkflowStatus, IntegrationStatus

Exceptions:
    MindYarnError, AgentError, MemoryError, WorkflowError, IntegrationError

Data containers:
    AgentConfig, MemoryEntry, MemoryQuery, MemoryQueryResult,
    WorkflowDefinition, WorkflowContext, IntegrationConfig

Example usage::

    from mindyarn.base import BaseAgent, AgentState, AgentConfig

    class MyAgent(BaseAgent):
        async def _on_initialize(self) -> None:
            ...  # load tools, memory namespace, prompts

        async def _on_activate(self) -> None:
            ...  # warm up connections

        async def _on_idle(self) -> None:
            ...  # release expensive resources

        async def _on_hibernate(self) -> None:
            ...  # persist state to disk

        async def _on_terminate(self) -> None:
            ...  # final clean-up
"""

from __future__ import annotations

import abc
import asyncio
import uuid
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Any, Dict, Generic, List, Optional, Sequence, TypeVar

# ---------------------------------------------------------------------------
# Module-level type variables
# ---------------------------------------------------------------------------

T = TypeVar("T")
MemoryT = TypeVar("MemoryT", bound="BaseMemory")
AgentT = TypeVar("AgentT", bound="BaseAgent")


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class AgentState(str, Enum):
    """Valid states in an agent's lifecycle.

    Transitions
    -----------
    CREATED → INITIALISING → IDLE → ACTIVE ↔ IDLE → HIBERNATING → TERMINATED
                                               ↑
                                               └── (wake from hibernate)

    Any state may transition to ``TERMINATED`` via an error or explicit stop.
    """

    CREATED = "created"
    """Agent object constructed but ``initialize()`` not yet called."""

    INITIALISING = "initialising"
    """``initialize()`` in progress."""

    IDLE = "idle"
    """Ready to handle requests; minimal resource usage."""

    ACTIVE = "active"
    """Currently processing a request or background task."""

    HIBERNATING = "hibernating"
    """``hibernate()`` in progress; persisting state."""

    HIBERNATED = "hibernated"
    """State saved; all non-essential resources released."""

    TERMINATING = "terminating"
    """``terminate()`` in progress."""

    TERMINATED = "terminated"
    """Agent fully stopped; instance should not be reused."""

    ERROR = "error"
    """An unrecoverable error occurred; agent must be restarted."""


# Allowed state transitions: maps current state → set of reachable states.
_AGENT_TRANSITIONS: Dict[AgentState, frozenset[AgentState]] = {
    AgentState.CREATED: frozenset({AgentState.INITIALISING, AgentState.TERMINATED}),
    AgentState.INITIALISING: frozenset({AgentState.IDLE, AgentState.ERROR, AgentState.TERMINATED}),
    AgentState.IDLE: frozenset({AgentState.ACTIVE, AgentState.HIBERNATING, AgentState.TERMINATING, AgentState.ERROR}),
    AgentState.ACTIVE: frozenset({AgentState.IDLE, AgentState.HIBERNATING, AgentState.TERMINATING, AgentState.ERROR}),
    AgentState.HIBERNATING: frozenset({AgentState.HIBERNATED, AgentState.ERROR, AgentState.TERMINATED}),
    AgentState.HIBERNATED: frozenset({AgentState.INITIALISING, AgentState.TERMINATING, AgentState.ERROR}),
    AgentState.TERMINATING: frozenset({AgentState.TERMINATED, AgentState.ERROR}),
    AgentState.TERMINATED: frozenset(),
    AgentState.ERROR: frozenset({AgentState.TERMINATED}),
}


class MemoryTier(str, Enum):
    """The tier within the memory hierarchy.

    Tiers are ordered from most volatile to most persistent.
    """

    WORKING = "working"
    """Current conversation context; lives for the duration of a session."""

    SHORT_TERM = "short_term"
    """Recent interactions; retained for hours to a few days."""

    LONG_TERM = "long_term"
    """Permanent facts, preferences, and important events."""

    ARCHIVED = "archived"
    """Low-importance entries awaiting eventual deletion."""


class WorkflowStatus(str, Enum):
    """Runtime status of a workflow instance."""

    PENDING = "pending"
    """Workflow queued but not yet started."""

    RUNNING = "running"
    """Currently executing a step."""

    PAUSED = "paused"
    """Waiting for user input or an external event."""

    COMPLETED = "completed"
    """All steps finished successfully."""

    FAILED = "failed"
    """Execution failed; see the ``error`` field for details."""

    CANCELLED = "cancelled"
    """Explicitly cancelled before completion."""


class IntegrationStatus(str, Enum):
    """Connection health of an external integration."""

    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    DEGRADED = "degraded"
    """Connected but experiencing errors."""
    ERROR = "error"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class MindYarnError(Exception):
    """Base exception for all MindYarn framework errors.

    Args:
        message: Human-readable description of the error.
        code: Optional machine-readable error code for API clients.
        context: Optional dictionary with additional diagnostic information.
    """

    def __init__(
        self,
        message: str,
        *,
        code: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.context: Dict[str, Any] = context or {}

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"message={str(self)!r}, code={self.code!r})"
        )


class AgentError(MindYarnError):
    """Raised for agent lifecycle or processing errors."""


class InvalidStateTransitionError(AgentError):
    """Raised when an illegal agent state transition is attempted.

    Args:
        current: The agent's current state.
        target: The state that was requested.
    """

    def __init__(self, current: AgentState, target: AgentState) -> None:
        super().__init__(
            f"Cannot transition agent from {current.value!r} to {target.value!r}.",
            code="INVALID_STATE_TRANSITION",
            context={"current": current.value, "target": target.value},
        )
        self.current = current
        self.target = target


class MemoryError(MindYarnError):
    """Raised for memory storage or retrieval errors."""


class WorkflowError(MindYarnError):
    """Raised for workflow definition or execution errors."""


class IntegrationError(MindYarnError):
    """Raised for external integration connectivity or operation errors."""


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


class AgentConfig:
    """Immutable configuration record for a single agent instance.

    All fields are keyword-only to prevent positional argument mistakes.

    Args:
        agent_id: Globally unique identifier for this agent instance.
            Defaults to a new UUID4.
        agent_type: Discriminator string (e.g. ``"master"``, ``"business"``).
        version: SemVer string for the agent implementation.
        memory_namespace: The memory namespace scoped to this agent.
        autonomy_level: One of ``"autonomous"``, ``"supervised"``,
            ``"manual"``.
        max_actions_per_session: Hard cap on actions the agent may take in a
            single active session before requiring confirmation.
        capabilities: List of capability identifiers this agent exposes.
        requires_confirmation: Set of action names that always need explicit
            user confirmation regardless of ``autonomy_level``.
        metadata: Arbitrary key-value pairs for downstream use.
    """

    __slots__ = (
        "agent_id",
        "agent_type",
        "version",
        "memory_namespace",
        "autonomy_level",
        "max_actions_per_session",
        "capabilities",
        "requires_confirmation",
        "metadata",
    )

    def __init__(
        self,
        *,
        agent_id: Optional[str] = None,
        agent_type: str,
        version: str = "1.0.0",
        memory_namespace: Optional[str] = None,
        autonomy_level: str = "supervised",
        max_actions_per_session: int = 10,
        capabilities: Optional[List[str]] = None,
        requires_confirmation: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.agent_id: str = agent_id or str(uuid.uuid4())
        self.agent_type: str = agent_type
        self.version: str = version
        self.memory_namespace: str = memory_namespace or agent_type
        self.autonomy_level: str = autonomy_level
        self.max_actions_per_session: int = max_actions_per_session
        self.capabilities: List[str] = capabilities or []
        self.requires_confirmation: List[str] = requires_confirmation or []
        self.metadata: Dict[str, Any] = metadata or {}

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"AgentConfig(agent_id={self.agent_id!r}, "
            f"agent_type={self.agent_type!r}, version={self.version!r})"
        )


class MemoryEntry:
    """A single unit of stored memory.

    Args:
        content: The raw textual content of the memory.
        tier: Which memory tier this entry belongs to.
        namespace: Agent or domain namespace (e.g. ``"business"``).
        entry_id: Unique identifier; auto-generated if not provided.
        importance: Normalised importance score in ``[0.0, 1.0]``.
        embedding: Pre-computed embedding vector, if available.
        metadata: Arbitrary key-value pairs (tags, source, entity refs…).
        created_at: UTC timestamp when the entry was first stored.
        updated_at: UTC timestamp of the last update.
        expires_at: Optional UTC timestamp after which the entry may decay.
    """

    __slots__ = (
        "entry_id",
        "content",
        "tier",
        "namespace",
        "importance",
        "embedding",
        "metadata",
        "created_at",
        "updated_at",
        "expires_at",
    )

    def __init__(
        self,
        *,
        content: str,
        tier: MemoryTier = MemoryTier.LONG_TERM,
        namespace: str = "default",
        entry_id: Optional[str] = None,
        importance: float = 0.5,
        embedding: Optional[List[float]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        created_at: Optional[datetime] = None,
        updated_at: Optional[datetime] = None,
        expires_at: Optional[datetime] = None,
    ) -> None:
        if not 0.0 <= importance <= 1.0:
            raise ValueError(f"importance must be in [0, 1], got {importance}")
        self.entry_id: str = entry_id or str(uuid.uuid4())
        self.content: str = content
        self.tier: MemoryTier = tier
        self.namespace: str = namespace
        self.importance: float = importance
        self.embedding: Optional[List[float]] = embedding
        self.metadata: Dict[str, Any] = metadata or {}
        _now = datetime.now(timezone.utc)
        self.created_at: datetime = created_at or _now
        self.updated_at: datetime = updated_at or _now
        self.expires_at: Optional[datetime] = expires_at

    def __repr__(self) -> str:  # pragma: no cover
        preview = self.content[:60].replace("\n", " ")
        return (
            f"MemoryEntry(id={self.entry_id!r}, tier={self.tier.value!r}, "
            f"importance={self.importance:.2f}, content={preview!r}...)"
        )


class MemoryQuery:
    """Parameters for a semantic memory retrieval operation.

    Args:
        query: Natural-language query string.
        namespace: Restrict results to this namespace.  ``None`` searches all.
        tier: Restrict results to entries in this tier.  ``None`` searches all.
        limit: Maximum number of results to return.
        min_importance: Exclude entries with importance below this threshold.
        include_metadata: Whether to populate the ``metadata`` field in results.
        time_range_start: Only include entries created on or after this time.
        time_range_end: Only include entries created on or before this time.
        filters: Arbitrary additional key-value filters (implementation-defined).
    """

    __slots__ = (
        "query",
        "namespace",
        "tier",
        "limit",
        "min_importance",
        "include_metadata",
        "time_range_start",
        "time_range_end",
        "filters",
    )

    def __init__(
        self,
        query: str,
        *,
        namespace: Optional[str] = None,
        tier: Optional[MemoryTier] = None,
        limit: int = 10,
        min_importance: float = 0.0,
        include_metadata: bool = True,
        time_range_start: Optional[datetime] = None,
        time_range_end: Optional[datetime] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.query: str = query
        self.namespace: Optional[str] = namespace
        self.tier: Optional[MemoryTier] = tier
        self.limit: int = limit
        self.min_importance: float = min_importance
        self.include_metadata: bool = include_metadata
        self.time_range_start: Optional[datetime] = time_range_start
        self.time_range_end: Optional[datetime] = time_range_end
        self.filters: Dict[str, Any] = filters or {}


class MemoryQueryResult:
    """A single result returned from a memory query.

    Args:
        entry: The matching :class:`MemoryEntry`.
        score: Semantic similarity score in ``[0.0, 1.0]`` (higher = more
            relevant).
        context: Optional surrounding context extracted at retrieval time.
    """

    __slots__ = ("entry", "score", "context")

    def __init__(
        self,
        entry: MemoryEntry,
        score: float,
        context: Optional[str] = None,
    ) -> None:
        self.entry: MemoryEntry = entry
        self.score: float = score
        self.context: Optional[str] = context

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"MemoryQueryResult(entry_id={self.entry.entry_id!r}, "
            f"score={self.score:.4f})"
        )


class WorkflowContext:
    """Accumulated context passed between workflow steps.

    The context is a typed dictionary keyed by step identifier.  Each step
    stores its extracted output here, and the next step receives only the
    fields explicitly listed in the workflow definition's ``handoff_to_next``.

    Args:
        instance_id: The workflow instance that owns this context.
        data: Mapping from step_id (or arbitrary key) to extracted payload.
    """

    __slots__ = ("instance_id", "data")

    def __init__(
        self,
        instance_id: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.instance_id: str = instance_id
        self.data: Dict[str, Any] = data or {}

    def set(self, key: str, value: Any) -> None:
        """Store a value under *key* in the context."""
        self.data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """Return the value for *key*, or *default* if not present."""
        return self.data.get(key, default)

    def extract(self, keys: Sequence[str]) -> Dict[str, Any]:
        """Return a sub-dictionary containing only *keys* (handoff projection).

        Missing keys are silently omitted.
        """
        return {k: self.data[k] for k in keys if k in self.data}


class WorkflowDefinition:
    """Parsed, validated workflow definition.

    A definition is created once from a YAML/JSON schema and shared across all
    instances of that workflow.  It is intentionally immutable after construction.

    Args:
        workflow_id: Unique slug for this workflow type.
        name: Human-readable display name.
        version: SemVer string.
        steps: Ordered list of step definitions.  Each step is a dictionary
            conforming to the step schema (see spec Section 6.2).
        metadata: Arbitrary key-value pairs.
    """

    __slots__ = ("workflow_id", "name", "version", "steps", "metadata")

    def __init__(
        self,
        *,
        workflow_id: str,
        name: str,
        version: str = "1.0.0",
        steps: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.workflow_id: str = workflow_id
        self.name: str = name
        self.version: str = version
        self.steps: List[Dict[str, Any]] = steps or []
        self.metadata: Dict[str, Any] = metadata or {}

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"WorkflowDefinition(id={self.workflow_id!r}, "
            f"name={self.name!r}, steps={len(self.steps)})"
        )


class IntegrationConfig:
    """Configuration for a single external integration.

    Args:
        integration_id: Unique identifier (e.g. ``"google_calendar"``).
        integration_type: Category label (e.g. ``"calendar"``, ``"email"``).
        endpoint: Base URL of the external service.
        credentials: Mapping of credential keys (API keys, tokens, etc.).
            Values are *never* logged.
        options: Additional integration-specific options.
        enabled: Whether the integration should be active on startup.
    """

    __slots__ = (
        "integration_id",
        "integration_type",
        "endpoint",
        "credentials",
        "options",
        "enabled",
    )

    def __init__(
        self,
        *,
        integration_id: str,
        integration_type: str,
        endpoint: Optional[str] = None,
        credentials: Optional[Dict[str, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        enabled: bool = True,
    ) -> None:
        self.integration_id: str = integration_id
        self.integration_type: str = integration_type
        self.endpoint: Optional[str] = endpoint
        self.credentials: Dict[str, str] = credentials or {}
        self.options: Dict[str, Any] = options or {}
        self.enabled: bool = enabled


# ---------------------------------------------------------------------------
# Abstract base class: BaseAgent
# ---------------------------------------------------------------------------


class BaseAgent(abc.ABC):
    """Abstract base class for every MindYarn agent.

    Subclasses must implement the five protected lifecycle hooks:
    ``_on_initialize``, ``_on_activate``, ``_on_idle``, ``_on_hibernate``,
    and ``_on_terminate``.

    The public lifecycle API (``initialize``, ``activate``, ``idle``,
    ``hibernate``, ``terminate``) handles state-machine validation,
    timestamps, and error recovery before delegating to the hooks.

    Args:
        config: Agent configuration record.

    Attributes:
        config: The :class:`AgentConfig` passed at construction.
        state: Current :class:`AgentState` (read-only from callers).
        created_at: UTC timestamp when this instance was constructed.
        activated_at: UTC timestamp of the last transition to ``ACTIVE``.
        error: Last unhandled exception, if ``state == AgentState.ERROR``.
    """

    def __init__(self, config: AgentConfig) -> None:
        self.config: AgentConfig = config
        self._state: AgentState = AgentState.CREATED
        self.created_at: datetime = datetime.now(timezone.utc)
        self.activated_at: Optional[datetime] = None
        self.error: Optional[Exception] = None
        self._lock: asyncio.Lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public read-only property
    # ------------------------------------------------------------------

    @property
    def state(self) -> AgentState:
        """Current agent state (read-only)."""
        return self._state

    @property
    def agent_id(self) -> str:
        """Convenience accessor for ``config.agent_id``."""
        return self.config.agent_id

    @property
    def agent_type(self) -> str:
        """Convenience accessor for ``config.agent_type``."""
        return self.config.agent_type

    # ------------------------------------------------------------------
    # State-machine helpers
    # ------------------------------------------------------------------

    def _assert_can_transition(self, target: AgentState) -> None:
        """Raise :class:`InvalidStateTransitionError` if transition is invalid."""
        allowed = _AGENT_TRANSITIONS.get(self._state, frozenset())
        if target not in allowed:
            raise InvalidStateTransitionError(self._state, target)

    async def _transition(self, target: AgentState) -> None:
        """Validate and perform a state transition (must hold ``_lock``)."""
        self._assert_can_transition(target)
        self._state = target

    # ------------------------------------------------------------------
    # Public lifecycle API
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Initialise the agent: load prompts, memory namespace, and tools.

        Transitions: ``CREATED`` → ``INITIALISING`` → ``IDLE``

        Raises:
            InvalidStateTransitionError: If the agent is not in ``CREATED``
                or ``HIBERNATED`` state.
            AgentError: If ``_on_initialize`` raises an unhandled exception.
        """
        async with self._lock:
            await self._transition(AgentState.INITIALISING)
            try:
                await self._on_initialize()
                self._state = AgentState.IDLE
            except Exception as exc:
                self._state = AgentState.ERROR
                self.error = exc
                raise AgentError(
                    f"Agent {self.agent_id!r} failed during initialisation: {exc}"
                ) from exc

    async def activate(self) -> None:
        """Transition the agent to ACTIVE to handle a request.

        Transitions: ``IDLE`` → ``ACTIVE``

        Raises:
            InvalidStateTransitionError: If the agent is not in ``IDLE`` state.
        """
        async with self._lock:
            await self._transition(AgentState.ACTIVE)
            self.activated_at = datetime.now(timezone.utc)
            try:
                await self._on_activate()
            except Exception as exc:
                self._state = AgentState.ERROR
                self.error = exc
                raise AgentError(
                    f"Agent {self.agent_id!r} failed during activation: {exc}"
                ) from exc

    async def idle(self) -> None:
        """Return the agent to IDLE after completing a request.

        Transitions: ``ACTIVE`` → ``IDLE``

        Raises:
            InvalidStateTransitionError: If the agent is not in ``ACTIVE`` state.
        """
        async with self._lock:
            await self._transition(AgentState.IDLE)
            try:
                await self._on_idle()
            except Exception as exc:
                self._state = AgentState.ERROR
                self.error = exc
                raise AgentError(
                    f"Agent {self.agent_id!r} failed during idle transition: {exc}"
                ) from exc

    async def hibernate(self) -> None:
        """Persist state and release expensive resources.

        Transitions: ``IDLE`` | ``ACTIVE`` → ``HIBERNATING`` → ``HIBERNATED``

        Raises:
            InvalidStateTransitionError: If the agent cannot hibernate from its
                current state.
        """
        async with self._lock:
            await self._transition(AgentState.HIBERNATING)
            try:
                await self._on_hibernate()
                self._state = AgentState.HIBERNATED
            except Exception as exc:
                self._state = AgentState.ERROR
                self.error = exc
                raise AgentError(
                    f"Agent {self.agent_id!r} failed during hibernation: {exc}"
                ) from exc

    async def terminate(self) -> None:
        """Perform a clean shutdown.

        Transitions: any valid state → ``TERMINATING`` → ``TERMINATED``
        """
        async with self._lock:
            # Allow termination from any non-terminal state.
            if self._state == AgentState.TERMINATED:
                return
            self._state = AgentState.TERMINATING
            try:
                await self._on_terminate()
            except Exception:
                pass  # Best-effort clean-up; do not surface termination errors.
            finally:
                self._state = AgentState.TERMINATED

    # ------------------------------------------------------------------
    # Abstract lifecycle hooks (subclass responsibility)
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def _on_initialize(self) -> None:
        """Load agent-specific resources (prompts, tools, memory namespace).

        Called once during ``initialize()``.  Subclasses must not call
        ``initialize()`` again from within this method.
        """

    @abc.abstractmethod
    async def _on_activate(self) -> None:
        """Prepare for active processing (e.g. warm up LLM client, open DB cursor).

        Called once per ``activate()`` invocation.
        """

    @abc.abstractmethod
    async def _on_idle(self) -> None:
        """Release resources that are only needed during active processing.

        Called once per ``idle()`` invocation.
        """

    @abc.abstractmethod
    async def _on_hibernate(self) -> None:
        """Persist agent state to durable storage.

        Called once during ``hibernate()``.  After this returns the agent
        transitions to ``HIBERNATED`` and may be revived by calling
        ``initialize()`` again.
        """

    @abc.abstractmethod
    async def _on_terminate(self) -> None:
        """Perform final clean-up before the agent is destroyed.

        This method is called even if the agent is in an error state.
        Implementations should be defensive and avoid raising exceptions.
        """

    # ------------------------------------------------------------------
    # Representation
    # ------------------------------------------------------------------

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"id={self.agent_id!r}, type={self.agent_type!r}, "
            f"state={self._state.value!r})"
        )


# ---------------------------------------------------------------------------
# Abstract base class: BaseMemory
# ---------------------------------------------------------------------------


class BaseMemory(abc.ABC, Generic[T]):
    """Abstract interface for all memory backends.

    Type parameter ``T`` is the concrete backend-specific document/record
    type returned by low-level operations.  Callers always interact with
    the higher-level :class:`MemoryEntry` / :class:`MemoryQueryResult` types.

    Args:
        namespace: The namespace this memory instance operates within.
            Typically corresponds to an agent type (e.g. ``"business"``).

    Note:
        All methods are coroutines to allow I/O-bound implementations (vector
        databases, remote stores, etc.) without blocking the event loop.
    """

    def __init__(self, namespace: str) -> None:
        self.namespace: str = namespace

    # ------------------------------------------------------------------
    # CRUD operations
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def store(self, entry: MemoryEntry) -> str:
        """Persist *entry* and return its ``entry_id``.

        If ``entry.embedding`` is ``None``, the implementation is responsible
        for generating and storing it.

        Args:
            entry: The memory entry to store.

        Returns:
            The ``entry_id`` of the stored entry (may differ from
            ``entry.entry_id`` if the backend assigns its own IDs).

        Raises:
            MemoryError: If the entry cannot be stored.
        """

    @abc.abstractmethod
    async def recall(self, query: MemoryQuery) -> List[MemoryQueryResult]:
        """Perform a semantic search and return ranked results.

        Args:
            query: Search parameters; see :class:`MemoryQuery`.

        Returns:
            A list of :class:`MemoryQueryResult` ordered by descending score,
            with at most ``query.limit`` elements.

        Raises:
            MemoryError: If the search fails.
        """

    @abc.abstractmethod
    async def get(self, entry_id: str) -> Optional[MemoryEntry]:
        """Retrieve a single entry by its identifier.

        Args:
            entry_id: The ``entry_id`` of the desired entry.

        Returns:
            The :class:`MemoryEntry`, or ``None`` if not found.

        Raises:
            MemoryError: If the retrieval fails for a reason other than
                the entry not existing.
        """

    @abc.abstractmethod
    async def update(self, entry: MemoryEntry) -> None:
        """Update an existing entry in-place.

        The ``entry_id`` is used to locate the record.  If the entry does not
        exist, the behaviour is implementation-defined (typically raises
        :class:`MemoryError`).

        Args:
            entry: Updated entry.  ``entry.updated_at`` should be refreshed
                before calling.

        Raises:
            MemoryError: If the update fails.
        """

    @abc.abstractmethod
    async def forget(self, entry_id: str) -> bool:
        """Delete a single memory entry.

        Args:
            entry_id: Identifier of the entry to remove.

        Returns:
            ``True`` if an entry was deleted, ``False`` if not found.

        Raises:
            MemoryError: If deletion fails for a reason other than the entry
                not existing.
        """

    # ------------------------------------------------------------------
    # Higher-level operations
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def consolidate(
        self,
        *,
        namespace: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, int]:
        """Merge near-duplicate entries and recompute importance scores.

        This is an expensive operation intended to be run as a background job,
        not on the hot path.

        Args:
            namespace: Restrict consolidation to this namespace.  Defaults to
                ``self.namespace``.
            dry_run: If ``True``, report what *would* be done without making
                changes.

        Returns:
            A statistics dictionary with keys ``"merged"``, ``"updated"``,
            and ``"skipped"``.

        Raises:
            MemoryError: If consolidation fails.
        """

    @abc.abstractmethod
    async def transfer(
        self,
        entry_id: str,
        target_tier: MemoryTier,
    ) -> None:
        """Move an entry to a different memory tier.

        Args:
            entry_id: Identifier of the entry to move.
            target_tier: Destination :class:`MemoryTier`.

        Raises:
            MemoryError: If the entry does not exist or the transfer fails.
        """

    @abc.abstractmethod
    async def count(self, *, namespace: Optional[str] = None) -> int:
        """Return the total number of entries in the given namespace.

        Args:
            namespace: Restrict count to this namespace.  Defaults to
                ``self.namespace``.

        Returns:
            Entry count.
        """

    def __repr__(self) -> str:  # pragma: no cover
        return f"{self.__class__.__name__}(namespace={self.namespace!r})"


# ---------------------------------------------------------------------------
# Abstract base class: BaseWorkflow
# ---------------------------------------------------------------------------


class BaseWorkflow(abc.ABC):
    """Abstract interface for workflow engines.

    A workflow engine is responsible for loading :class:`WorkflowDefinition`
    objects, spawning instances, and driving their step-by-step execution.

    Subclasses implement the three abstract methods:
    ``_execute_step``, ``_extract_context``, and ``_validate_definition``.

    Args:
        definition: The parsed workflow definition.
    """

    def __init__(self, definition: WorkflowDefinition) -> None:
        self.definition: WorkflowDefinition = definition
        self._instance_id: str = str(uuid.uuid4())
        self._current_step: int = 0
        self._status: WorkflowStatus = WorkflowStatus.PENDING
        self._context: WorkflowContext = WorkflowContext(self._instance_id)
        self._created_at: datetime = datetime.now(timezone.utc)
        self._updated_at: datetime = self._created_at
        self._error: Optional[str] = None

    # ------------------------------------------------------------------
    # Read-only properties
    # ------------------------------------------------------------------

    @property
    def instance_id(self) -> str:
        """Unique identifier for this workflow run."""
        return self._instance_id

    @property
    def status(self) -> WorkflowStatus:
        """Current execution status."""
        return self._status

    @property
    def current_step(self) -> int:
        """Zero-based index of the step currently being executed."""
        return self._current_step

    @property
    def context(self) -> WorkflowContext:
        """Accumulated workflow context."""
        return self._context

    @property
    def progress(self) -> float:
        """Completion percentage in ``[0.0, 1.0]``."""
        total = len(self.definition.steps)
        return self._current_step / total if total else 1.0

    # ------------------------------------------------------------------
    # Public execution API
    # ------------------------------------------------------------------

    async def start(self, initial_input: Optional[Dict[str, Any]] = None) -> None:
        """Begin workflow execution from step 0.

        Args:
            initial_input: Optional seed data injected into the context before
                the first step runs.

        Raises:
            WorkflowError: If the workflow is not in ``PENDING`` state or if
                the definition fails validation.
        """
        if self._status != WorkflowStatus.PENDING:
            raise WorkflowError(
                f"Cannot start workflow {self._instance_id!r} "
                f"in state {self._status.value!r}.",
                code="INVALID_WORKFLOW_STATE",
            )
        await self._validate_definition(self.definition)
        if initial_input:
            for k, v in initial_input.items():
                self._context.set(k, v)
        self._status = WorkflowStatus.RUNNING
        self._updated_at = datetime.now(timezone.utc)
        await self._run()

    async def pause(self) -> None:
        """Pause execution after the current step completes.

        Raises:
            WorkflowError: If the workflow cannot be paused from its current
                state.
        """
        if self._status != WorkflowStatus.RUNNING:
            raise WorkflowError(
                f"Cannot pause workflow {self._instance_id!r} "
                f"in state {self._status.value!r}.",
                code="INVALID_WORKFLOW_STATE",
            )
        self._status = WorkflowStatus.PAUSED
        self._updated_at = datetime.now(timezone.utc)

    async def resume(self) -> None:
        """Resume a paused workflow from where it left off.

        Raises:
            WorkflowError: If the workflow is not in ``PAUSED`` state.
        """
        if self._status != WorkflowStatus.PAUSED:
            raise WorkflowError(
                f"Cannot resume workflow {self._instance_id!r} "
                f"in state {self._status.value!r}.",
                code="INVALID_WORKFLOW_STATE",
            )
        self._status = WorkflowStatus.RUNNING
        self._updated_at = datetime.now(timezone.utc)
        await self._run()

    async def cancel(self) -> None:
        """Cancel the workflow unconditionally."""
        self._status = WorkflowStatus.CANCELLED
        self._updated_at = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Internal execution loop
    # ------------------------------------------------------------------

    async def _run(self) -> None:
        """Drive the step loop until completion, pause, or failure."""
        steps = self.definition.steps
        while self._current_step < len(steps):
            if self._status != WorkflowStatus.RUNNING:
                return
            step = steps[self._current_step]
            try:
                output = await self._execute_step(step, self._context)
                extracted = await self._extract_context(step, output)
                for k, v in extracted.items():
                    self._context.set(f"step_{self._current_step}_{k}", v)
                self._current_step += 1
                self._updated_at = datetime.now(timezone.utc)
            except Exception as exc:
                self._status = WorkflowStatus.FAILED
                self._error = str(exc)
                self._updated_at = datetime.now(timezone.utc)
                raise WorkflowError(
                    f"Workflow {self._instance_id!r} failed at step "
                    f"{self._current_step}: {exc}",
                    code="STEP_EXECUTION_FAILED",
                ) from exc
        if self._status == WorkflowStatus.RUNNING:
            self._status = WorkflowStatus.COMPLETED
            self._updated_at = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Abstract hooks
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def _execute_step(
        self,
        step: Dict[str, Any],
        context: WorkflowContext,
    ) -> Any:
        """Execute a single workflow step.

        Args:
            step: The step definition dictionary from
                :attr:`WorkflowDefinition.steps`.
            context: Accumulated workflow context; may be mutated.

        Returns:
            Step output (type is implementation-defined; typically a dict or
            string).

        Raises:
            WorkflowError: On step-level failures.
        """

    @abc.abstractmethod
    async def _extract_context(
        self,
        step: Dict[str, Any],
        step_output: Any,
    ) -> Dict[str, Any]:
        """Extract the fields to be handed off to subsequent steps.

        Args:
            step: The step definition (may contain a ``handoff_to_next`` key).
            step_output: The raw output from ``_execute_step``.

        Returns:
            A flat dictionary of extracted key-value pairs.
        """

    @abc.abstractmethod
    async def _validate_definition(self, definition: WorkflowDefinition) -> None:
        """Validate the workflow definition before execution begins.

        Args:
            definition: The definition to validate.

        Raises:
            WorkflowError: If the definition is invalid.
        """

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"instance_id={self._instance_id!r}, "
            f"workflow={self.definition.workflow_id!r}, "
            f"status={self._status.value!r}, "
            f"step={self._current_step}/{len(self.definition.steps)})"
        )


# ---------------------------------------------------------------------------
# Abstract base class: BaseIntegration
# ---------------------------------------------------------------------------


class BaseIntegration(abc.ABC):
    """Abstract interface for external service integrations.

    Each integration manages its own connection lifecycle independently from
    the agent lifecycle.  It is the responsibility of the integration to
    implement retry/backoff logic and rate-limit handling.

    Args:
        config: Integration configuration including credentials.

    Attributes:
        config: The :class:`IntegrationConfig` passed at construction.
        status: Current connection status.
        last_error: Most recent connection error, if any.
    """

    def __init__(self, config: IntegrationConfig) -> None:
        self.config: IntegrationConfig = config
        self._status: IntegrationStatus = IntegrationStatus.DISCONNECTED
        self.last_error: Optional[Exception] = None
        self._connected_at: Optional[datetime] = None

    @property
    def status(self) -> IntegrationStatus:
        """Current :class:`IntegrationStatus` (read-only)."""
        return self._status

    @property
    def integration_id(self) -> str:
        """Convenience accessor for ``config.integration_id``."""
        return self.config.integration_id

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def connect(self) -> None:
        """Establish a connection to the external service.

        Must set ``self._status`` to ``CONNECTED`` on success, or
        ``ERROR`` on failure.

        Raises:
            IntegrationError: If the connection attempt fails.
        """

    @abc.abstractmethod
    async def disconnect(self) -> None:
        """Gracefully close the connection.

        Should set ``self._status`` to ``DISCONNECTED``.
        """

    @abc.abstractmethod
    async def health_check(self) -> bool:
        """Perform a lightweight probe to verify the connection is healthy.

        Returns:
            ``True`` if the service is reachable and responding correctly.
        """

    # ------------------------------------------------------------------
    # Optional hooks
    # ------------------------------------------------------------------

    async def reconnect(self) -> None:
        """Disconnect and reconnect.  Provided as a convenience; override if
        needed."""
        await self.disconnect()
        await self.connect()

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"id={self.integration_id!r}, "
            f"type={self.config.integration_type!r}, "
            f"status={self._status.value!r})"
        )


# ---------------------------------------------------------------------------
# Public re-exports
# ---------------------------------------------------------------------------

__all__ = [
    # Enumerations
    "AgentState",
    "MemoryTier",
    "WorkflowStatus",
    "IntegrationStatus",
    # Exceptions
    "MindYarnError",
    "AgentError",
    "InvalidStateTransitionError",
    "MemoryError",
    "WorkflowError",
    "IntegrationError",
    # Data containers
    "AgentConfig",
    "MemoryEntry",
    "MemoryQuery",
    "MemoryQueryResult",
    "WorkflowContext",
    "WorkflowDefinition",
    "IntegrationConfig",
    # Abstract base classes
    "BaseAgent",
    "BaseMemory",
    "BaseWorkflow",
    "BaseIntegration",
    # Type variables
    "T",
    "MemoryT",
    "AgentT",
]
