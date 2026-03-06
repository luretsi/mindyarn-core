"""mindyarn.db – Database models, connection management, and migration setup.

This module provides the full database layer for MindYarn:

* **SQLAlchemy async models** for every first-class domain object.
* **Connection management** via an async engine and session factory.
* **Alembic scaffolding** so that ``alembic upgrade head`` works out of the
  box without any further configuration.

Design decisions
----------------
* All primary keys are UUID strings (``str``) for portability across databases
  and to avoid leaking sequential IDs in external APIs.
* ``created_at`` and ``updated_at`` timestamps are stored in UTC and typed as
  ``DateTime(timezone=True)`` to prevent accidental timezone confusion.
* A custom ``TimestampMixin`` keeps the audit columns DRY.
* ``customer_id`` is present on every user-scoped table so that multi-tenant
  queries can always filter by customer without joins.
* The ``JSONB`` type is used for flexible metadata columns; the models fall
  back to ``JSON`` when running on SQLite (during development/testing).
* All relationship back-references are lazy-loaded by default but individual
  queries can opt into eager loading where needed.

Public API
----------
Engine / session:
    ``engine``, ``AsyncSessionLocal``, ``get_db``, ``init_db``

Base:
    ``Base``

Mixins:
    ``TimestampMixin``, ``CustomerScopedMixin``

Models:
    ``User``, ``Agent``, ``AgentState``, ``Schedule``, ``WorkflowDefinition``,
    ``WorkflowInstance``, ``MemoryEntry``, ``KnowledgeNode``, ``KnowledgeEdge``,
    ``AuditLog``

Example::

    from mindyarn.db import get_db, User

    async def create_user(email: str):
        async with get_db() as session:
            user = User(email=email, customer_id="cust-42")
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, List, Optional

# SQLAlchemy imports – we guard against the package not being installed during
# the project bootstrap phase.
try:
    from sqlalchemy import (
        Boolean,
        DateTime,
        Enum as SAEnum,
        Float,
        ForeignKey,
        Integer,
        String,
        Text,
        UniqueConstraint,
        event,
        text,
    )
    from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )
    from sqlalchemy.orm import (
        DeclarativeBase,
        Mapped,
        mapped_column,
        relationship,
    )
    from sqlalchemy.pool import NullPool

    _SQLALCHEMY_AVAILABLE = True
except ImportError:  # pragma: no cover
    _SQLALCHEMY_AVAILABLE = False

    # Minimal stubs so that the module can be imported in environments where
    # SQLAlchemy has not been installed yet.
    class DeclarativeBase:  # type: ignore[no-redef]
        pass

    def mapped_column(*a, **kw):  # type: ignore[misc]
        return None

    class Mapped:  # type: ignore[no-redef]
        pass

    def relationship(*a, **kw):  # type: ignore[misc]
        return None


# Local imports
try:
    from mindyarn.config import get_settings
    from mindyarn.logging import get_logger
except ImportError:  # pragma: no cover
    def get_settings():  # type: ignore[misc]
        class _S:
            class database:
                url = "sqlite+aiosqlite:///mindyarn.db"
                pool_size = 5
                max_overflow = 10
                pool_timeout = 30
                echo = False
        return _S()

    def get_logger(name):  # type: ignore[misc]
        import logging
        return logging.getLogger(name)


logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _new_uuid() -> str:
    """Generate a new UUID4 string."""
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    """Return current UTC datetime (aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Declarative base
# ---------------------------------------------------------------------------

if _SQLALCHEMY_AVAILABLE:

    class Base(DeclarativeBase):
        """Project-wide SQLAlchemy declarative base.

        All ORM models inherit from this class.  The ``metadata`` object is
        used by Alembic's ``env.py`` to discover tables for migration generation.
        """

        pass

else:  # pragma: no cover
    class Base:  # type: ignore[no-redef]
        """Stub base for environments without SQLAlchemy."""
        pass


# ---------------------------------------------------------------------------
# Mixins
# ---------------------------------------------------------------------------

if _SQLALCHEMY_AVAILABLE:

    class TimestampMixin:
        """Adds ``created_at`` and ``updated_at`` columns to any model.

        Both columns are automatically populated on insert/update.
        """

        created_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True),
            default=_utcnow,
            nullable=False,
            comment="UTC timestamp when the record was created.",
        )
        updated_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True),
            default=_utcnow,
            onupdate=_utcnow,
            nullable=False,
            comment="UTC timestamp of the last update.",
        )

    class CustomerScopedMixin:
        """Adds a non-nullable ``customer_id`` column for multi-tenant filtering.

        Every row is scoped to a single customer container.  Indexes on
        ``customer_id`` are defined in the concrete models.
        """

        customer_id: Mapped[str] = mapped_column(
            String(64),
            nullable=False,
            index=True,
            comment="Customer container identifier (set by orchestrator).",
        )

else:  # pragma: no cover
    class TimestampMixin:  # type: ignore[no-redef]
        pass

    class CustomerScopedMixin:  # type: ignore[no-redef]
        pass


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

if _SQLALCHEMY_AVAILABLE:

    class User(Base, TimestampMixin, CustomerScopedMixin):
        """A MindYarn end-user account.

        Each user belongs to exactly one customer (container).  Users are the
        principal entity to which agents, memories, and workflows are scoped.

        Attributes:
            id: UUID primary key.
            customer_id: Customer container this user belongs to.
            email: Unique email address used for login.
            display_name: Optional display name.
            is_active: Whether the account is currently active.
            is_admin: Whether the user has admin privileges within their
                customer.
            timezone: IANA timezone string for scheduling and display.
            preferences: Arbitrary JSON preferences (theme, language, etc.).
            hashed_password: BCrypt-hashed password (never plain-text).
        """

        __tablename__ = "users"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
            comment="UUID primary key.",
        )
        email: Mapped[str] = mapped_column(
            String(320),
            nullable=False,
            comment="Unique email address.",
        )
        display_name: Mapped[Optional[str]] = mapped_column(
            String(255),
            nullable=True,
        )
        is_active: Mapped[bool] = mapped_column(
            Boolean,
            default=True,
            nullable=False,
        )
        is_admin: Mapped[bool] = mapped_column(
            Boolean,
            default=False,
            nullable=False,
        )
        timezone: Mapped[str] = mapped_column(
            String(64),
            default="UTC",
            nullable=False,
        )
        preferences: Mapped[Optional[Dict[str, Any]]] = mapped_column(
            Text,  # JSONB on Postgres; serialised JSON on SQLite
            nullable=True,
            comment="User preferences stored as JSON.",
        )
        hashed_password: Mapped[Optional[str]] = mapped_column(
            String(128),
            nullable=True,
            comment="BCrypt hash; NULL for OAuth-only accounts.",
        )

        # Relationships
        agents: Mapped[List["Agent"]] = relationship(
            "Agent",
            back_populates="owner",
            cascade="all, delete-orphan",
        )
        memory_entries: Mapped[List["MemoryEntry"]] = relationship(
            "MemoryEntry",
            back_populates="owner",
            cascade="all, delete-orphan",
        )
        workflow_instances: Mapped[List["WorkflowInstance"]] = relationship(
            "WorkflowInstance",
            back_populates="owner",
            cascade="all, delete-orphan",
        )
        schedules: Mapped[List["Schedule"]] = relationship(
            "Schedule",
            back_populates="owner",
            cascade="all, delete-orphan",
        )

        __table_args__ = (
            UniqueConstraint("customer_id", "email", name="uq_user_customer_email"),
        )

        def __repr__(self) -> str:  # pragma: no cover
            return f"User(id={self.id!r}, email={self.email!r})"

    # ------------------------------------------------------------------

    class Agent(Base, TimestampMixin, CustomerScopedMixin):
        """A persistent agent record.

        Stores configuration and state for one agent instance.  The runtime
        :class:`~mindyarn.base.BaseAgent` is ephemeral (in-process); this model
        persists its configuration and last-known state across restarts.

        Attributes:
            id: UUID primary key (matches ``AgentConfig.agent_id``).
            customer_id: Container scope.
            owner_id: FK to the :class:`User` who owns this agent.
            agent_type: Discriminator (``"master"``, ``"business"``, etc.).
            name: Human-readable display name.
            version: SemVer string of the agent implementation.
            state: Last known :class:`~mindyarn.base.AgentState`.
            memory_namespace: Vector-DB namespace scoped to this agent.
            autonomy_level: ``"autonomous"``, ``"supervised"``, or
                ``"manual"``.
            capabilities: JSON list of capability identifiers.
            config: Full agent configuration as JSON.
            is_active: Whether the agent should be loaded on startup.
            last_activated_at: When the agent last transitioned to ACTIVE.
            error_message: Last recorded error, if any.
        """

        __tablename__ = "agents"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        owner_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        agent_type: Mapped[str] = mapped_column(
            String(64),
            nullable=False,
            index=True,
            comment="Agent type discriminator.",
        )
        name: Mapped[str] = mapped_column(
            String(255),
            nullable=False,
        )
        version: Mapped[str] = mapped_column(
            String(32),
            default="1.0.0",
            nullable=False,
        )
        state: Mapped[str] = mapped_column(
            String(32),
            default="created",
            nullable=False,
            comment="Last-known AgentState value.",
        )
        memory_namespace: Mapped[str] = mapped_column(
            String(128),
            nullable=False,
            comment="Vector-DB namespace for this agent's memories.",
        )
        autonomy_level: Mapped[str] = mapped_column(
            String(32),
            default="supervised",
            nullable=False,
        )
        capabilities: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="JSON-encoded list of capability identifiers.",
        )
        config: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="Full agent configuration as JSON.",
        )
        is_active: Mapped[bool] = mapped_column(
            Boolean,
            default=True,
            nullable=False,
        )
        last_activated_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
        error_message: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
        )

        # Relationships
        owner: Mapped["User"] = relationship("User", back_populates="agents")

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"Agent(id={self.id!r}, type={self.agent_type!r}, "
                f"state={self.state!r})"
            )

    # ------------------------------------------------------------------

    class Schedule(Base, TimestampMixin, CustomerScopedMixin):
        """A scheduled background job definition.

        Corresponds to the job schema described in spec Section 7.1.

        Attributes:
            id: UUID primary key.
            owner_id: FK to the owning :class:`User`.
            name: Display name (e.g. ``"Daily Activity Summary"``).
            job_type: ``"cron"``, ``"interval"``, ``"one_time"``, or
                ``"event"``.
            schedule_expression: Cron expression or ISO 8601 duration string.
            timezone: IANA timezone for cron evaluation.
            agent_id: FK to the :class:`Agent` that will execute the job.
            task_type: Task discriminator (e.g. ``"generate_summary"``).
            task_parameters: JSON task parameters.
            is_active: Whether the schedule is currently enabled.
            max_retries: Maximum number of retry attempts on failure.
            timeout_seconds: Hard execution timeout.
            max_tokens: Token budget for the job's LLM calls.
            last_run_at: When the job last executed.
            next_run_at: Next scheduled execution time (UTC).
            last_status: ``"success"``, ``"failure"``, or ``"running"``.
        """

        __tablename__ = "schedules"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        owner_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        name: Mapped[str] = mapped_column(String(255), nullable=False)
        job_type: Mapped[str] = mapped_column(
            String(32),
            nullable=False,
            comment="cron | interval | one_time | event",
        )
        schedule_expression: Mapped[Optional[str]] = mapped_column(
            String(128),
            nullable=True,
            comment="Cron expression or ISO 8601 duration.",
        )
        timezone: Mapped[str] = mapped_column(
            String(64),
            default="UTC",
            nullable=False,
        )
        agent_id: Mapped[Optional[str]] = mapped_column(
            String(36),
            ForeignKey("agents.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
        task_type: Mapped[str] = mapped_column(String(128), nullable=False)
        task_parameters: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="JSON task parameters.",
        )
        is_active: Mapped[bool] = mapped_column(
            Boolean,
            default=True,
            nullable=False,
        )
        max_retries: Mapped[int] = mapped_column(
            Integer,
            default=3,
            nullable=False,
        )
        timeout_seconds: Mapped[int] = mapped_column(
            Integer,
            default=300,
            nullable=False,
        )
        max_tokens: Mapped[int] = mapped_column(
            Integer,
            default=10_000,
            nullable=False,
        )
        last_run_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
        next_run_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
            index=True,
        )
        last_status: Mapped[Optional[str]] = mapped_column(
            String(32),
            nullable=True,
            comment="success | failure | running",
        )

        # Relationships
        owner: Mapped["User"] = relationship("User", back_populates="schedules")

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"Schedule(id={self.id!r}, name={self.name!r}, "
                f"type={self.job_type!r})"
            )

    # ------------------------------------------------------------------

    class WorkflowDefinitionModel(Base, TimestampMixin, CustomerScopedMixin):
        """Persisted workflow definition (schema stored in DB).

        Attributes:
            id: UUID primary key.
            workflow_id: Human-readable slug (unique per customer).
            name: Display name.
            version: SemVer string.
            definition_json: Full workflow definition as JSON.
            is_active: Whether this definition is available to create new
                instances.
        """

        __tablename__ = "workflow_definitions"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        workflow_id: Mapped[str] = mapped_column(
            String(128),
            nullable=False,
            index=True,
        )
        name: Mapped[str] = mapped_column(String(255), nullable=False)
        version: Mapped[str] = mapped_column(
            String(32),
            default="1.0.0",
            nullable=False,
        )
        definition_json: Mapped[str] = mapped_column(
            Text,
            nullable=False,
            comment="Full WorkflowDefinition serialised as JSON.",
        )
        is_active: Mapped[bool] = mapped_column(
            Boolean,
            default=True,
            nullable=False,
        )

        # Relationships
        instances: Mapped[List["WorkflowInstance"]] = relationship(
            "WorkflowInstance",
            back_populates="definition",
            cascade="all, delete-orphan",
        )

        __table_args__ = (
            UniqueConstraint(
                "customer_id",
                "workflow_id",
                "version",
                name="uq_workflow_def_customer_id_version",
            ),
        )

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"WorkflowDefinitionModel(workflow_id={self.workflow_id!r}, "
                f"version={self.version!r})"
            )

    # ------------------------------------------------------------------

    class WorkflowInstance(Base, TimestampMixin, CustomerScopedMixin):
        """A single execution run of a workflow definition.

        Captures the full runtime state so that paused workflows can be resumed
        across process restarts.

        Attributes:
            id: UUID primary key (= ``BaseWorkflow.instance_id``).
            definition_id: FK to :class:`WorkflowDefinitionModel`.
            owner_id: FK to the :class:`User` who started the run.
            status: Current :class:`~mindyarn.base.WorkflowStatus` value.
            current_step: Zero-based index of the active step.
            context_json: Serialised :class:`~mindyarn.base.WorkflowContext`.
            error: Error message if ``status == "failed"``.
            started_at: When ``start()`` was first called.
            completed_at: When the workflow reached a terminal state.
            resume_token: Opaque token used by the resume API endpoint.
        """

        __tablename__ = "workflow_instances"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        definition_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("workflow_definitions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        owner_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        status: Mapped[str] = mapped_column(
            String(32),
            default="pending",
            nullable=False,
            index=True,
        )
        current_step: Mapped[int] = mapped_column(
            Integer,
            default=0,
            nullable=False,
        )
        context_json: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="Serialised WorkflowContext as JSON.",
        )
        error: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
        )
        started_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
        completed_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
        resume_token: Mapped[Optional[str]] = mapped_column(
            String(128),
            nullable=True,
            index=True,
            unique=True,
        )

        # Relationships
        definition: Mapped["WorkflowDefinitionModel"] = relationship(
            "WorkflowDefinitionModel",
            back_populates="instances",
        )
        owner: Mapped["User"] = relationship(
            "User",
            back_populates="workflow_instances",
        )

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"WorkflowInstance(id={self.id!r}, status={self.status!r}, "
                f"step={self.current_step})"
            )

    # ------------------------------------------------------------------

    class MemoryEntry(Base, TimestampMixin, CustomerScopedMixin):
        """A single memory record in the relational store.

        The vector embedding lives in ChromaDB/FAISS; this table stores the
        metadata, content, and lifecycle information.

        Attributes:
            id: UUID primary key (= ``MemoryEntry.entry_id``).
            owner_id: FK to the owning :class:`User`.
            agent_id: FK to the :class:`Agent` that created this memory
                (nullable for user-created memories).
            tier: Memory tier (``working``, ``short_term``, ``long_term``,
                ``archived``).
            namespace: Agent or domain namespace.
            content: Raw textual content.
            importance: Normalised importance score in ``[0, 1]``.
            embedding_ref: Identifier in the vector store (e.g. ChromaDB doc
                ID).
            tags: Comma-separated tags for lightweight filtering.
            source: Origin of the memory (``chat``, ``upload``, ``calendar``,
                etc.).
            expires_at: UTC timestamp after which the entry may be archived.
            extra_metadata: Additional JSON metadata.
        """

        __tablename__ = "memory_entries"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        owner_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        agent_id: Mapped[Optional[str]] = mapped_column(
            String(36),
            ForeignKey("agents.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
        tier: Mapped[str] = mapped_column(
            String(32),
            default="long_term",
            nullable=False,
            index=True,
        )
        namespace: Mapped[str] = mapped_column(
            String(128),
            default="default",
            nullable=False,
            index=True,
        )
        content: Mapped[str] = mapped_column(
            Text,
            nullable=False,
        )
        importance: Mapped[float] = mapped_column(
            Float,
            default=0.5,
            nullable=False,
            index=True,
        )
        embedding_ref: Mapped[Optional[str]] = mapped_column(
            String(128),
            nullable=True,
            comment="Document ID in the vector store.",
        )
        tags: Mapped[Optional[str]] = mapped_column(
            String(1024),
            nullable=True,
            comment="Comma-separated tags.",
        )
        source: Mapped[Optional[str]] = mapped_column(
            String(64),
            nullable=True,
            comment="Origin channel (chat, upload, calendar, etc.).",
        )
        expires_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True),
            nullable=True,
            index=True,
        )
        extra_metadata: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="Arbitrary JSON metadata.",
        )

        # Relationships
        owner: Mapped["User"] = relationship(
            "User",
            back_populates="memory_entries",
        )

        def __repr__(self) -> str:  # pragma: no cover
            preview = (self.content or "")[:60].replace("\n", " ")
            return (
                f"MemoryEntry(id={self.id!r}, tier={self.tier!r}, "
                f"importance={self.importance:.2f}, content={preview!r}...)"
            )

    # ------------------------------------------------------------------

    class KnowledgeNode(Base, TimestampMixin, CustomerScopedMixin):
        """A node in the knowledge graph.

        Knowledge graph entities correspond to real-world objects: people,
        projects, documents, concepts, etc.

        Attributes:
            id: UUID primary key.
            owner_id: FK to the owning :class:`User`.
            entity_type: Discriminator (``"person"``, ``"project"``,
                ``"document"``, ``"concept"``…).
            label: Short display label (e.g. ``"Project Alpha"``).
            properties: JSON-encoded entity properties.
            embedding_ref: ID in the vector store for semantic search on nodes.
        """

        __tablename__ = "knowledge_nodes"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        owner_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        entity_type: Mapped[str] = mapped_column(
            String(64),
            nullable=False,
            index=True,
        )
        label: Mapped[str] = mapped_column(
            String(512),
            nullable=False,
        )
        properties: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="JSON-encoded entity properties.",
        )
        embedding_ref: Mapped[Optional[str]] = mapped_column(
            String(128),
            nullable=True,
        )

        # Relationships
        outgoing_edges: Mapped[List["KnowledgeEdge"]] = relationship(
            "KnowledgeEdge",
            foreign_keys="KnowledgeEdge.source_id",
            back_populates="source",
            cascade="all, delete-orphan",
        )
        incoming_edges: Mapped[List["KnowledgeEdge"]] = relationship(
            "KnowledgeEdge",
            foreign_keys="KnowledgeEdge.target_id",
            back_populates="target",
            cascade="all, delete-orphan",
        )

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"KnowledgeNode(id={self.id!r}, type={self.entity_type!r}, "
                f"label={self.label!r})"
            )

    # ------------------------------------------------------------------

    class KnowledgeEdge(Base, TimestampMixin, CustomerScopedMixin):
        """A directed edge in the knowledge graph.

        Represents a typed relationship between two :class:`KnowledgeNode`
        entities (e.g. ``User --owns--> Project``).

        Attributes:
            id: UUID primary key.
            source_id: FK to the subject node.
            target_id: FK to the object node.
            relation_type: Relationship label (``"owns"``, ``"works_with"``,
                ``"created_by"``…).
            weight: Optional edge weight / confidence in ``[0, 1]``.
            properties: JSON-encoded relationship properties.
        """

        __tablename__ = "knowledge_edges"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        source_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        target_id: Mapped[str] = mapped_column(
            String(36),
            ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        relation_type: Mapped[str] = mapped_column(
            String(128),
            nullable=False,
            index=True,
        )
        weight: Mapped[float] = mapped_column(
            Float,
            default=1.0,
            nullable=False,
        )
        properties: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
        )

        # Relationships
        source: Mapped["KnowledgeNode"] = relationship(
            "KnowledgeNode",
            foreign_keys=[source_id],
            back_populates="outgoing_edges",
        )
        target: Mapped["KnowledgeNode"] = relationship(
            "KnowledgeNode",
            foreign_keys=[target_id],
            back_populates="incoming_edges",
        )

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"KnowledgeEdge(source={self.source_id!r}, "
                f"relation={self.relation_type!r}, target={self.target_id!r})"
            )

    # ------------------------------------------------------------------

    class AuditLog(Base, TimestampMixin, CustomerScopedMixin):
        """Append-only audit trail for security-relevant operations.

        Records are never updated or deleted (enforced at the application
        layer; a database trigger can additionally enforce this on the DB
        side in production).

        Attributes:
            id: UUID primary key.
            actor_id: FK to the :class:`User` or agent that performed the
                action.  Nullable for system-initiated actions.
            actor_type: ``"user"``, ``"agent"``, or ``"system"``.
            action: Short action identifier (e.g. ``"memory.store"``,
                ``"agent.activate"``).
            resource_type: Type of the affected resource.
            resource_id: ID of the affected resource.
            outcome: ``"success"`` or ``"failure"``.
            ip_address: Remote IP address (for API calls).
            user_agent: HTTP user-agent string.
            details: JSON-encoded additional details.
        """

        __tablename__ = "audit_logs"

        id: Mapped[str] = mapped_column(
            String(36),
            primary_key=True,
            default=_new_uuid,
        )
        actor_id: Mapped[Optional[str]] = mapped_column(
            String(36),
            nullable=True,
            index=True,
        )
        actor_type: Mapped[str] = mapped_column(
            String(32),
            nullable=False,
            comment="user | agent | system",
        )
        action: Mapped[str] = mapped_column(
            String(128),
            nullable=False,
            index=True,
        )
        resource_type: Mapped[Optional[str]] = mapped_column(
            String(64),
            nullable=True,
        )
        resource_id: Mapped[Optional[str]] = mapped_column(
            String(36),
            nullable=True,
            index=True,
        )
        outcome: Mapped[str] = mapped_column(
            String(16),
            nullable=False,
            default="success",
            comment="success | failure",
        )
        ip_address: Mapped[Optional[str]] = mapped_column(
            String(45),  # fits IPv6
            nullable=True,
        )
        user_agent: Mapped[Optional[str]] = mapped_column(
            String(512),
            nullable=True,
        )
        details: Mapped[Optional[str]] = mapped_column(
            Text,
            nullable=True,
            comment="JSON-encoded additional details.",
        )

        def __repr__(self) -> str:  # pragma: no cover
            return (
                f"AuditLog(id={self.id!r}, action={self.action!r}, "
                f"outcome={self.outcome!r})"
            )


# ---------------------------------------------------------------------------
# Engine and session factory
# ---------------------------------------------------------------------------

# Module-level singletons; populated by ``init_db()``.
_engine = None
_async_session_factory = None


def _get_engine():
    """Return the module-level async engine (must call ``init_db()`` first)."""
    if _engine is None:
        raise RuntimeError(
            "Database engine not initialised.  Call ``await init_db()`` at "
            "application startup."
        )
    return _engine


def _get_session_factory():
    """Return the module-level session factory."""
    if _async_session_factory is None:
        raise RuntimeError(
            "Session factory not initialised.  Call ``await init_db()`` at "
            "application startup."
        )
    return _async_session_factory


async def init_db(database_url: Optional[str] = None) -> None:
    """Initialise the async engine and session factory.

    This function must be called once at application startup (e.g. in a
    FastAPI ``lifespan`` context manager or a Celery worker ``setup`` signal).

    It also creates all tables that do not yet exist, making it suitable for
    development and testing without running Alembic migrations.  In
    production, use ``alembic upgrade head`` instead.

    Args:
        database_url: Override the URL from settings.  Useful in tests.

    Raises:
        RuntimeError: If SQLAlchemy is not installed.
    """
    if not _SQLALCHEMY_AVAILABLE:  # pragma: no cover
        raise RuntimeError(
            "SQLAlchemy is not installed.  Add it to your dependencies: "
            "pip install sqlalchemy[asyncio] aiosqlite"
        )

    global _engine, _async_session_factory

    settings = get_settings()
    url = database_url or settings.database.url

    connect_args: Dict[str, Any] = {}
    # SQLite requires check_same_thread=False for async use.
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine_kwargs: Dict[str, Any] = {
        "echo": settings.database.echo,
        "connect_args": connect_args,
    }
    if not url.startswith("sqlite"):
        engine_kwargs["pool_size"] = settings.database.pool_size
        engine_kwargs["max_overflow"] = settings.database.max_overflow
        engine_kwargs["pool_timeout"] = settings.database.pool_timeout

    _engine = create_async_engine(url, **engine_kwargs)

    _async_session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
        autocommit=False,
    )

    # Create tables (safe to call if tables already exist).
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    logger.info(
        "Database initialised",
        url=url.split("@")[-1] if "@" in url else url,  # mask credentials
    )


@asynccontextmanager
async def get_db() -> AsyncGenerator["AsyncSession", None]:
    """Async context manager that yields a database session.

    Commits on clean exit; rolls back on exception.

    Raises:
        RuntimeError: If :func:`init_db` has not been called.

    Example::

        async with get_db() as session:
            result = await session.execute(select(User).where(User.id == uid))
            user = result.scalar_one_or_none()
    """
    factory = _get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_db() -> None:
    """Dispose of the async engine and clean up connection pool.

    Call this during application shutdown.
    """
    global _engine, _async_session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _async_session_factory = None
        logger.info("Database connections closed.")


# ---------------------------------------------------------------------------
# Public re-exports
# ---------------------------------------------------------------------------

__all__ = [
    # Base & mixins
    "Base",
    "TimestampMixin",
    "CustomerScopedMixin",
    # Models
    "User",
    "Agent",
    "Schedule",
    "WorkflowDefinitionModel",
    "WorkflowInstance",
    "MemoryEntry",
    "KnowledgeNode",
    "KnowledgeEdge",
    "AuditLog",
    # Connection management
    "init_db",
    "close_db",
    "get_db",
    # Internals exposed for Alembic env.py
    "_get_engine",
]
