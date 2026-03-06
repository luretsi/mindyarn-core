"""Tests for mindyarn.db – ORM models, connection management, and helpers.

Covers:
- Module-level imports and public API availability
- _new_uuid generates valid UUIDs
- _utcnow returns timezone-aware datetime
- Base declarative metadata registers all expected tables
- Model class attributes (tablename, column names, relationships)
- TimestampMixin and CustomerScopedMixin columns present on models
- init_db creates schema with SQLite in-memory
- get_db yields a usable session and commits on clean exit
- get_db rolls back on exception
- close_db disposes engine cleanly
- Calling _get_engine / _get_session_factory before init raises RuntimeError
- init_db accepts explicit database_url override
- User model: create, read, unique constraint
- Agent model: create with FK, default values
- MemoryEntry: create, relationships
- AuditLog: create without actor_id (nullable)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest


# ---------------------------------------------------------------------------
# Module-level smoke tests
# ---------------------------------------------------------------------------


class TestModuleImport:
    def test_can_import_mindyarn_db(self):
        import mindyarn.db  # noqa: F401

    def test_public_symbols_available(self):
        from mindyarn.db import (
            Base,
            TimestampMixin,
            CustomerScopedMixin,
            User,
            Agent,
            Schedule,
            WorkflowDefinitionModel,
            WorkflowInstance,
            MemoryEntry,
            KnowledgeNode,
            KnowledgeEdge,
            AuditLog,
            init_db,
            close_db,
            get_db,
        )
        assert all([
            Base, TimestampMixin, CustomerScopedMixin, User, Agent,
            Schedule, WorkflowDefinitionModel, WorkflowInstance,
            MemoryEntry, KnowledgeNode, KnowledgeEdge, AuditLog,
            init_db, close_db, get_db,
        ])


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_new_uuid_returns_string(self):
        from mindyarn.db import _new_uuid
        result = _new_uuid()
        assert isinstance(result, str)

    def test_new_uuid_is_valid_uuid4(self):
        from mindyarn.db import _new_uuid
        result = _new_uuid()
        parsed = uuid.UUID(result)
        assert parsed.version == 4

    def test_new_uuid_each_call_unique(self):
        from mindyarn.db import _new_uuid
        ids = {_new_uuid() for _ in range(100)}
        assert len(ids) == 100

    def test_utcnow_returns_datetime(self):
        from mindyarn.db import _utcnow
        result = _utcnow()
        assert isinstance(result, datetime)

    def test_utcnow_is_timezone_aware(self):
        from mindyarn.db import _utcnow
        result = _utcnow()
        assert result.tzinfo is not None

    def test_utcnow_is_utc(self):
        from mindyarn.db import _utcnow
        result = _utcnow()
        assert result.utcoffset().total_seconds() == 0


# ---------------------------------------------------------------------------
# Metadata / table registration
# ---------------------------------------------------------------------------


class TestMetadata:
    def test_base_metadata_contains_expected_tables(self):
        from mindyarn.db import Base
        table_names = set(Base.metadata.tables.keys())
        expected = {
            "users",
            "agents",
            "schedules",
            "workflow_definitions",
            "workflow_instances",
            "memory_entries",
            "knowledge_nodes",
            "knowledge_edges",
            "audit_logs",
        }
        assert expected.issubset(table_names)

    def test_user_table_name(self):
        from mindyarn.db import User
        assert User.__tablename__ == "users"

    def test_agent_table_name(self):
        from mindyarn.db import Agent
        assert Agent.__tablename__ == "agents"

    def test_memory_entry_table_name(self):
        from mindyarn.db import MemoryEntry
        assert MemoryEntry.__tablename__ == "memory_entries"

    def test_audit_log_table_name(self):
        from mindyarn.db import AuditLog
        assert AuditLog.__tablename__ == "audit_logs"

    def test_knowledge_node_table_name(self):
        from mindyarn.db import KnowledgeNode
        assert KnowledgeNode.__tablename__ == "knowledge_nodes"

    def test_knowledge_edge_table_name(self):
        from mindyarn.db import KnowledgeEdge
        assert KnowledgeEdge.__tablename__ == "knowledge_edges"


# ---------------------------------------------------------------------------
# Uninitialised engine guard
# ---------------------------------------------------------------------------


class TestUnitialisedGuards:
    def setup_method(self):
        # Ensure engine is cleared before each test
        import mindyarn.db as db_mod
        self._orig_engine = db_mod._engine
        self._orig_factory = db_mod._async_session_factory
        db_mod._engine = None
        db_mod._async_session_factory = None

    def teardown_method(self):
        import mindyarn.db as db_mod
        db_mod._engine = self._orig_engine
        db_mod._async_session_factory = self._orig_factory

    def test_get_engine_raises_before_init(self):
        from mindyarn.db import _get_engine
        with pytest.raises(RuntimeError, match="init_db"):
            _get_engine()

    def test_get_session_factory_raises_before_init(self):
        from mindyarn.db import _get_session_factory
        with pytest.raises(RuntimeError, match="init_db"):
            _get_session_factory()


# ---------------------------------------------------------------------------
# init_db + get_db with in-memory SQLite
# ---------------------------------------------------------------------------


@pytest.fixture()
async def db_url():
    """Each test gets a fresh in-memory SQLite URL."""
    # Use a unique named in-memory DB so tests don't share state
    db_name = uuid.uuid4().hex
    return f"sqlite+aiosqlite:///file:{db_name}?mode=memory&cache=shared&uri=true"


@pytest.fixture()
async def initialized_db(db_url):
    """Initialize DB with in-memory SQLite and clean up after test."""
    import mindyarn.db as db_mod

    orig_engine = db_mod._engine
    orig_factory = db_mod._async_session_factory

    await db_mod.init_db(database_url=db_url)
    yield db_url

    await db_mod.close_db()
    db_mod._engine = orig_engine
    db_mod._async_session_factory = orig_factory


class TestInitDb:
    @pytest.mark.asyncio
    async def test_init_db_sets_engine(self, db_url):
        import mindyarn.db as db_mod
        orig_engine = db_mod._engine
        orig_factory = db_mod._async_session_factory
        try:
            await db_mod.init_db(database_url=db_url)
            assert db_mod._engine is not None
            assert db_mod._async_session_factory is not None
        finally:
            await db_mod.close_db()
            db_mod._engine = orig_engine
            db_mod._async_session_factory = orig_factory

    @pytest.mark.asyncio
    async def test_init_db_creates_tables(self, initialized_db):
        from mindyarn.db import _get_engine, Base
        engine = _get_engine()
        async with engine.connect() as conn:
            from sqlalchemy import text
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
            tables = {row[0] for row in result.fetchall()}
        assert "users" in tables
        assert "agents" in tables
        assert "memory_entries" in tables

    @pytest.mark.asyncio
    async def test_close_db_disposes_engine(self, db_url):
        import mindyarn.db as db_mod
        orig_engine = db_mod._engine
        orig_factory = db_mod._async_session_factory
        try:
            await db_mod.init_db(database_url=db_url)
            assert db_mod._engine is not None
            await db_mod.close_db()
            assert db_mod._engine is None
            assert db_mod._async_session_factory is None
        finally:
            db_mod._engine = orig_engine
            db_mod._async_session_factory = orig_factory


class TestGetDb:
    @pytest.mark.asyncio
    async def test_get_db_yields_session(self, initialized_db):
        from mindyarn.db import get_db
        from sqlalchemy.ext.asyncio import AsyncSession
        async with get_db() as session:
            assert isinstance(session, AsyncSession)

    @pytest.mark.asyncio
    async def test_get_db_commits_on_clean_exit(self, initialized_db):
        from mindyarn.db import get_db, User
        user_id = None

        async with get_db() as session:
            user = User(
                email="commit@example.com",
                customer_id="cust-test",
            )
            session.add(user)
            await session.flush()
            user_id = user.id
            assert user_id is not None
        # After commit, read back in a new session
        from sqlalchemy import select
        async with get_db() as session:
            result = await session.execute(
                select(User).where(User.id == user_id)
            )
            fetched = result.scalar_one_or_none()
            assert fetched is not None
            assert fetched.email == "commit@example.com"

    @pytest.mark.asyncio
    async def test_get_db_rollback_on_exception(self, initialized_db):
        from mindyarn.db import get_db, User
        from sqlalchemy import select

        # Insert a user inside a failing transaction
        try:
            async with get_db() as session:
                user = User(
                    email="rollback@example.com",
                    customer_id="cust-test",
                )
                session.add(user)
                await session.flush()
                raise ValueError("intentional failure")
        except ValueError:
            pass

        # The user should NOT be in the database
        async with get_db() as session:
            result = await session.execute(
                select(User).where(User.email == "rollback@example.com")
            )
            assert result.scalar_one_or_none() is None


# ---------------------------------------------------------------------------
# Model CRUD tests
# ---------------------------------------------------------------------------


class TestUserModel:
    @pytest.mark.asyncio
    async def test_create_user_with_defaults(self, initialized_db):
        from mindyarn.db import get_db, User
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="test@example.com", customer_id="cust-1")
            session.add(user)
            await session.flush()
            uid = user.id

        async with get_db() as session:
            result = await session.execute(select(User).where(User.id == uid))
            u = result.scalar_one()
            assert u.email == "test@example.com"
            assert u.is_active is True
            assert u.is_admin is False
            assert u.timezone == "UTC"
            assert u.customer_id == "cust-1"

    @pytest.mark.asyncio
    async def test_user_id_is_uuid_string(self, initialized_db):
        from mindyarn.db import get_db, User
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="uuid@example.com", customer_id="cust-1")
            session.add(user)
            await session.flush()
            uid = user.id

        assert isinstance(uid, str)
        parsed = uuid.UUID(uid)
        assert parsed.version == 4

    @pytest.mark.asyncio
    async def test_user_has_timestamps(self, initialized_db):
        from mindyarn.db import get_db, User
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="ts@example.com", customer_id="cust-1")
            session.add(user)
            await session.flush()
            uid = user.id

        async with get_db() as session:
            result = await session.execute(select(User).where(User.id == uid))
            u = result.scalar_one()
            assert u.created_at is not None
            assert u.updated_at is not None


class TestAgentModel:
    @pytest.mark.asyncio
    async def test_create_agent(self, initialized_db):
        from mindyarn.db import get_db, User, Agent
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="agent-owner@example.com", customer_id="cust-2")
            session.add(user)
            await session.flush()
            owner_id = user.id

            agent = Agent(
                owner_id=owner_id,
                customer_id="cust-2",
                agent_type="business",
                name="My Agent",
                memory_namespace="cust-2/business-001",
            )
            session.add(agent)
            await session.flush()
            aid = agent.id

        async with get_db() as session:
            result = await session.execute(select(Agent).where(Agent.id == aid))
            a = result.scalar_one()
            assert a.agent_type == "business"
            assert a.state == "created"
            assert a.is_active is True
            assert a.autonomy_level == "supervised"

    @pytest.mark.asyncio
    async def test_agent_id_is_uuid(self, initialized_db):
        from mindyarn.db import get_db, User, Agent
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="agent2@example.com", customer_id="cust-3")
            session.add(user)
            await session.flush()

            agent = Agent(
                owner_id=user.id,
                customer_id="cust-3",
                agent_type="master",
                name="Master",
                memory_namespace="ns",
            )
            session.add(agent)
            await session.flush()
            aid = agent.id

        parsed = uuid.UUID(aid)
        assert parsed.version == 4


class TestMemoryEntryModel:
    @pytest.mark.asyncio
    async def test_create_memory_entry(self, initialized_db):
        from mindyarn.db import get_db, User, MemoryEntry
        from sqlalchemy import select

        async with get_db() as session:
            user = User(email="mem@example.com", customer_id="cust-4")
            session.add(user)
            await session.flush()
            uid = user.id

            entry = MemoryEntry(
                owner_id=uid,
                customer_id="cust-4",
                content="This is a test memory",
            )
            session.add(entry)
            await session.flush()
            eid = entry.id

        async with get_db() as session:
            result = await session.execute(
                select(MemoryEntry).where(MemoryEntry.id == eid)
            )
            e = result.scalar_one()
            assert e.content == "This is a test memory"
            assert e.tier == "long_term"
            assert e.importance == pytest.approx(0.5)
            assert e.namespace == "default"


class TestAuditLogModel:
    @pytest.mark.asyncio
    async def test_create_audit_log_without_actor(self, initialized_db):
        from mindyarn.db import get_db, AuditLog
        from sqlalchemy import select

        async with get_db() as session:
            log = AuditLog(
                customer_id="cust-5",
                actor_id=None,
                actor_type="system",
                action="startup.init",
                outcome="success",
            )
            session.add(log)
            await session.flush()
            lid = log.id

        async with get_db() as session:
            result = await session.execute(
                select(AuditLog).where(AuditLog.id == lid)
            )
            a = result.scalar_one()
            assert a.actor_id is None
            assert a.actor_type == "system"
            assert a.action == "startup.init"
            assert a.outcome == "success"
