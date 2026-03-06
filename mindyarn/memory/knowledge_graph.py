"""mindyarn.memory.knowledge_graph – SQLite + NetworkX entity-relationship graph.

This module implements the Knowledge Graph component of Phase 1.1 (Milestone 1.1)
as described in MindYarn Specification Section 5 (F-008).

Architecture
------------
* **Persistence layer**: SQLite via the standard-library ``sqlite3`` module.
  All entities and relationships are durably stored across process restarts.
* **In-memory graph**: NetworkX ``DiGraph`` provides fast traversal, path
  queries, and neighbour look-ups without round-tripping to SQLite on every
  operation.  The in-memory graph is rebuilt from SQLite on ``initialize()``.
* **Query interface**: Natural-language queries are matched against entity
  names and relationship labels using a simple keyword-matching strategy.
  More sophisticated NLP-based extraction can be plugged in via the
  ``extract_entities`` hook.

Graph structure (from spec F-008)::

    [User] --owns--> [Project] --has--> [Task]
       |                                    |
       +---works_with--> [Partner]          +---depends_on--> [Resource]
             |                                    |
             +---emailed--> [Document]            +---created_by--> [User]

Example usage::

    from mindyarn.memory.knowledge_graph import KnowledgeGraph

    graph = KnowledgeGraph()
    await graph.initialize()

    graph.add_entity("Project Alpha", "project")
    graph.add_entity("User", "person")
    graph.add_relationship("User", "owns", "Project Alpha")

    result = graph.query("What projects does User own?")
    assert "Project Alpha" in result
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class EntityType(str, Enum):
    """Supported entity types in the knowledge graph.

    Attributes:
        PERSON: A human individual (user, partner, contact).
        PROJECT: A named project or initiative.
        TASK: A discrete unit of work.
        DOCUMENT: A file, note, report, or other document.
        CONCEPT: An abstract idea or topic.
        EVENT: A meeting, deadline, or occurrence.
        ORGANIZATION: A company, team, or institution.
        RESOURCE: An asset, tool, or resource.
        UNKNOWN: Unclassified or generic entity.
    """

    PERSON = "person"
    PROJECT = "project"
    TASK = "task"
    DOCUMENT = "document"
    CONCEPT = "concept"
    EVENT = "event"
    ORGANIZATION = "organization"
    RESOURCE = "resource"
    UNKNOWN = "unknown"


class RelationshipType(str, Enum):
    """Supported relationship types between entities.

    Attributes:
        OWNS: Subject owns or is responsible for the object.
        HAS: Subject has or contains the object.
        DEPENDS_ON: Subject depends on the object.
        CREATED_BY: Subject was created by the object.
        WORKS_WITH: Subject collaborates with the object.
        EMAILED: Subject sent an email to / about the object.
        RELATED_TO: Generic relationship.
        IS_PART_OF: Subject is a component of the object.
        ASSIGNED_TO: Subject is assigned to the object.
        MENTIONS: Subject mentions or references the object.
        MANAGES: Subject manages or oversees the object.
        BELONGS_TO: Subject belongs to or is scoped under the object.
    """

    OWNS = "owns"
    HAS = "has"
    DEPENDS_ON = "depends_on"
    CREATED_BY = "created_by"
    WORKS_WITH = "works_with"
    EMAILED = "emailed"
    RELATED_TO = "related_to"
    IS_PART_OF = "is_part_of"
    ASSIGNED_TO = "assigned_to"
    MENTIONS = "mentions"
    MANAGES = "manages"
    BELONGS_TO = "belongs_to"


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


class GraphEntity:
    """A node in the knowledge graph.

    Args:
        name: Human-readable entity name (must be unique within the graph).
        entity_type: Category of the entity.
        entity_id: Unique identifier; auto-generated if not provided.
        description: Optional free-text description.
        metadata: Arbitrary key-value properties.
        created_at: UTC timestamp when the entity was created.
        updated_at: UTC timestamp of the last modification.
    """

    __slots__ = (
        "entity_id",
        "name",
        "entity_type",
        "description",
        "metadata",
        "created_at",
        "updated_at",
    )

    def __init__(
        self,
        name: str,
        entity_type: EntityType | str = EntityType.UNKNOWN,
        *,
        entity_id: str | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> None:
        self.entity_id: str = entity_id or str(uuid.uuid4())
        self.name: str = name
        self.entity_type: EntityType = (
            EntityType(entity_type) if isinstance(entity_type, str) else entity_type
        )
        self.description: str | None = description
        self.metadata: dict[str, Any] = metadata or {}
        _now = datetime.now(timezone.utc)
        self.created_at: datetime = created_at or _now
        self.updated_at: datetime = updated_at or _now

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary.

        Returns:
            Dictionary representation safe for ``json.dumps``.
        """
        return {
            "entity_id": self.entity_id,
            "name": self.name,
            "entity_type": self.entity_type.value,
            "description": self.description,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GraphEntity:
        """Reconstruct a :class:`GraphEntity` from a serialised dictionary.

        Args:
            data: Dictionary produced by :meth:`to_dict`.

        Returns:
            Restored :class:`GraphEntity`.
        """
        return cls(
            name=data["name"],
            entity_type=EntityType(data.get("entity_type", EntityType.UNKNOWN.value)),
            entity_id=data.get("entity_id"),
            description=data.get("description"),
            metadata=data.get("metadata", {}),
            created_at=datetime.fromisoformat(data["created_at"]) if "created_at" in data else None,
            updated_at=datetime.fromisoformat(data["updated_at"]) if "updated_at" in data else None,
        )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"GraphEntity(name={self.name!r}, type={self.entity_type.value!r}, "
            f"id={self.entity_id!r})"
        )


class GraphRelationship:
    """A directed edge between two entities in the knowledge graph.

    Args:
        source_name: Name of the source entity (tail of the arc).
        relationship_type: Label describing the relationship.
        target_name: Name of the target entity (head of the arc).
        relationship_id: Unique identifier; auto-generated if not provided.
        weight: Edge weight in ``[0, 1]`` (higher = stronger relationship).
        metadata: Arbitrary key-value properties.
        created_at: UTC timestamp when the relationship was created.
    """

    __slots__ = (
        "relationship_id",
        "source_name",
        "relationship_type",
        "target_name",
        "weight",
        "metadata",
        "created_at",
    )

    def __init__(
        self,
        source_name: str,
        relationship_type: RelationshipType | str,
        target_name: str,
        *,
        relationship_id: str | None = None,
        weight: float = 1.0,
        metadata: dict[str, Any] | None = None,
        created_at: datetime | None = None,
    ) -> None:
        self.relationship_id: str = relationship_id or str(uuid.uuid4())
        self.source_name: str = source_name
        self.relationship_type: RelationshipType = (
            RelationshipType(relationship_type)
            if isinstance(relationship_type, str)
            else relationship_type
        )
        self.target_name: str = target_name
        self.weight: float = weight
        self.metadata: dict[str, Any] = metadata or {}
        self.created_at: datetime = created_at or datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-compatible dictionary.

        Returns:
            Dictionary representation safe for ``json.dumps``.
        """
        return {
            "relationship_id": self.relationship_id,
            "source_name": self.source_name,
            "relationship_type": self.relationship_type.value,
            "target_name": self.target_name,
            "weight": self.weight,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GraphRelationship:
        """Reconstruct from a serialised dictionary.

        Args:
            data: Dictionary produced by :meth:`to_dict`.

        Returns:
            Restored :class:`GraphRelationship`.
        """
        return cls(
            source_name=data["source_name"],
            relationship_type=RelationshipType(data["relationship_type"]),
            target_name=data["target_name"],
            relationship_id=data.get("relationship_id"),
            weight=data.get("weight", 1.0),
            metadata=data.get("metadata", {}),
            created_at=datetime.fromisoformat(data["created_at"]) if "created_at" in data else None,
        )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"GraphRelationship({self.source_name!r} "
            f"--{self.relationship_type.value}--> {self.target_name!r})"
        )


class GraphQueryResult:
    """Result of a knowledge graph query.

    Args:
        query: The original query string.
        entities: List of matching or related :class:`GraphEntity` objects.
        relationships: List of matching :class:`GraphRelationship` objects.
        paths: List of entity-name paths found during traversal.
        summary: Human-readable summary of the query result.
    """

    __slots__ = ("query", "entities", "relationships", "paths", "summary")

    def __init__(
        self,
        query: str,
        *,
        entities: list[GraphEntity] | None = None,
        relationships: list[GraphRelationship] | None = None,
        paths: list[list[str]] | None = None,
        summary: str = "",
    ) -> None:
        self.query: str = query
        self.entities: list[GraphEntity] = entities or []
        self.relationships: list[GraphRelationship] = relationships or []
        self.paths: list[list[str]] = paths or []
        self.summary: str = summary

    def __contains__(self, item: str) -> bool:
        """Support ``"Entity Name" in result`` membership test.

        Checks whether *item* appears in the summary string or as the name of
        any entity in the result set.

        Args:
            item: String to search for.

        Returns:
            ``True`` if *item* is found.
        """
        if item in self.summary:
            return True
        return any(item in e.name for e in self.entities)

    def __str__(self) -> str:
        return self.summary

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"GraphQueryResult(entities={len(self.entities)}, "
            f"relationships={len(self.relationships)}, "
            f"summary={self.summary[:60]!r})"
        )


# ---------------------------------------------------------------------------
# KnowledgeGraph – main public class
# ---------------------------------------------------------------------------


class KnowledgeGraph:
    """SQLite + NetworkX entity-relationship knowledge graph.

    Provides a persistent, queryable graph of entities and their
    relationships.  All writes are committed to a SQLite database for
    durability; reads use an in-memory NetworkX ``DiGraph`` for speed.

    Args:
        db_path: Path to the SQLite database file.  Use ``":memory:"`` for
            an ephemeral in-process store (unit tests).
        namespace: Logical namespace to scope entities and relationships.
            Multiple :class:`KnowledgeGraph` instances can share a database
            if they use distinct namespaces.

    Example::

        graph = KnowledgeGraph(db_path=":memory:")
        await graph.initialize()

        graph.add_entity("Project Alpha", "project")
        graph.add_entity("User", "person")
        graph.add_relationship("User", "owns", "Project Alpha")

        result = graph.query("What projects does User own?")
        assert "Project Alpha" in result
    """

    def __init__(
        self,
        db_path: str = ":memory:",
        namespace: str = "default",
    ) -> None:
        self._db_path = db_path
        self.namespace = namespace
        self._conn: sqlite3.Connection | None = None
        self._graph: Any = None  # networkx.DiGraph
        self._initialised = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Connect to SQLite, create schema, and load the in-memory graph.

        Idempotent – safe to call multiple times.

        Raises:
            RuntimeError: If networkx is not installed.
            sqlite3.Error: If the database cannot be opened.
        """
        if self._initialised:
            return

        try:
            import networkx as nx  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "networkx is not installed. Run: pip install networkx"
            ) from exc

        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_schema()

        self._graph = nx.DiGraph()
        self._load_graph_from_db()

        self._initialised = True
        logger.info(
            "KnowledgeGraph initialised",
            extra={
                "namespace": self.namespace,
                "db_path": self._db_path,
                "entities": self._graph.number_of_nodes(),
                "relationships": self._graph.number_of_edges(),
            },
        )

    async def close(self) -> None:
        """Close the SQLite connection and clear the in-memory graph."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self._graph = None
        self._initialised = False

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _create_schema(self) -> None:
        """Create the SQLite schema if it does not already exist."""
        assert self._conn is not None
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS entities (
                entity_id   TEXT PRIMARY KEY,
                namespace   TEXT NOT NULL,
                name        TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                description TEXT,
                metadata    TEXT NOT NULL DEFAULT '{}',
                created_at  TEXT NOT NULL,
                updated_at  TEXT NOT NULL,
                UNIQUE(namespace, name)
            );

            CREATE INDEX IF NOT EXISTS idx_entities_namespace
                ON entities(namespace);
            CREATE INDEX IF NOT EXISTS idx_entities_name
                ON entities(namespace, name);

            CREATE TABLE IF NOT EXISTS relationships (
                relationship_id   TEXT PRIMARY KEY,
                namespace         TEXT NOT NULL,
                source_name       TEXT NOT NULL,
                relationship_type TEXT NOT NULL,
                target_name       TEXT NOT NULL,
                weight            REAL NOT NULL DEFAULT 1.0,
                metadata          TEXT NOT NULL DEFAULT '{}',
                created_at        TEXT NOT NULL,
                UNIQUE(namespace, source_name, relationship_type, target_name)
            );

            CREATE INDEX IF NOT EXISTS idx_rels_namespace
                ON relationships(namespace);
            CREATE INDEX IF NOT EXISTS idx_rels_source
                ON relationships(namespace, source_name);
            CREATE INDEX IF NOT EXISTS idx_rels_target
                ON relationships(namespace, target_name);
            """
        )
        self._conn.commit()

    def _load_graph_from_db(self) -> None:
        """Rebuild the in-memory NetworkX graph from SQLite on startup."""
        assert self._conn is not None
        assert self._graph is not None

        # Load entities as graph nodes
        cursor = self._conn.execute(
            "SELECT name, entity_type, entity_id, description, metadata "
            "FROM entities WHERE namespace = ?",
            (self.namespace,),
        )
        for row in cursor.fetchall():
            self._graph.add_node(
                row["name"],
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                description=row["description"],
                metadata=json.loads(row["metadata"]),
            )

        # Load relationships as graph edges
        cursor = self._conn.execute(
            "SELECT source_name, relationship_type, target_name, "
            "relationship_id, weight, metadata "
            "FROM relationships WHERE namespace = ?",
            (self.namespace,),
        )
        for row in cursor.fetchall():
            self._graph.add_edge(
                row["source_name"],
                row["target_name"],
                relationship_type=row["relationship_type"],
                relationship_id=row["relationship_id"],
                weight=row["weight"],
                metadata=json.loads(row["metadata"]),
            )

    # ------------------------------------------------------------------
    # Entity operations
    # ------------------------------------------------------------------

    def add_entity(
        self,
        name: str,
        entity_type: EntityType | str = EntityType.UNKNOWN,
        *,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        entity_id: str | None = None,
    ) -> GraphEntity:
        """Add or update an entity in the graph.

        If an entity with the same *name* already exists in this namespace,
        it is updated with the new type, description, and metadata.

        Args:
            name: Human-readable entity name (unique within the namespace).
            entity_type: Category of the entity.
            description: Optional description.
            metadata: Arbitrary key-value metadata.
            entity_id: Explicit ID; auto-generated if not supplied.

        Returns:
            The created or updated :class:`GraphEntity`.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        etype = EntityType(entity_type) if isinstance(entity_type, str) else entity_type
        now = datetime.now(timezone.utc).isoformat()
        eid = entity_id or str(uuid.uuid4())
        meta_json = json.dumps(metadata or {})

        assert self._conn is not None
        # Upsert: insert or replace on (namespace, name) conflict
        self._conn.execute(
            """
            INSERT INTO entities
                (entity_id, namespace, name, entity_type, description, metadata,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(namespace, name) DO UPDATE SET
                entity_type  = excluded.entity_type,
                description  = excluded.description,
                metadata     = excluded.metadata,
                updated_at   = excluded.updated_at
            """,
            (eid, self.namespace, name, etype.value, description, meta_json, now, now),
        )
        self._conn.commit()

        # Update in-memory graph
        assert self._graph is not None
        self._graph.add_node(
            name,
            entity_type=etype.value,
            entity_id=eid,
            description=description,
            metadata=metadata or {},
        )

        entity = GraphEntity(
            name=name,
            entity_type=etype,
            entity_id=eid,
            description=description,
            metadata=metadata or {},
        )
        logger.debug(
            "Entity added",
            extra={"name": name, "type": etype.value, "namespace": self.namespace},
        )
        return entity

    def get_entity(self, name: str) -> GraphEntity | None:
        """Retrieve an entity by name.

        Args:
            name: The entity name to look up.

        Returns:
            The :class:`GraphEntity`, or ``None`` if not found.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._conn is not None

        row = self._conn.execute(
            "SELECT entity_id, name, entity_type, description, metadata, "
            "created_at, updated_at "
            "FROM entities WHERE namespace = ? AND name = ?",
            (self.namespace, name),
        ).fetchone()

        if row is None:
            return None

        return GraphEntity(
            name=row["name"],
            entity_type=EntityType(row["entity_type"]),
            entity_id=row["entity_id"],
            description=row["description"],
            metadata=json.loads(row["metadata"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def remove_entity(self, name: str, *, remove_relationships: bool = True) -> bool:
        """Delete an entity from the graph.

        Args:
            name: Name of the entity to remove.
            remove_relationships: If ``True`` (default), also delete all
                relationships involving this entity.

        Returns:
            ``True`` if the entity existed and was removed, ``False`` otherwise.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._conn is not None
        assert self._graph is not None

        row = self._conn.execute(
            "SELECT entity_id FROM entities WHERE namespace = ? AND name = ?",
            (self.namespace, name),
        ).fetchone()

        if row is None:
            return False

        if remove_relationships:
            self._conn.execute(
                "DELETE FROM relationships "
                "WHERE namespace = ? AND (source_name = ? OR target_name = ?)",
                (self.namespace, name, name),
            )

        self._conn.execute(
            "DELETE FROM entities WHERE namespace = ? AND name = ?",
            (self.namespace, name),
        )
        self._conn.commit()

        # Remove from in-memory graph
        if self._graph.has_node(name):
            self._graph.remove_node(name)  # also removes connected edges

        logger.debug(
            "Entity removed",
            extra={"name": name, "namespace": self.namespace},
        )
        return True

    def list_entities(
        self,
        entity_type: EntityType | str | None = None,
    ) -> list[GraphEntity]:
        """Return all entities in the namespace, optionally filtered by type.

        Args:
            entity_type: If provided, only return entities of this type.

        Returns:
            List of :class:`GraphEntity` objects.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._conn is not None

        if entity_type is not None:
            etype_val = (
                EntityType(entity_type).value
                if isinstance(entity_type, str)
                else entity_type.value
            )
            rows = self._conn.execute(
                "SELECT entity_id, name, entity_type, description, metadata, "
                "created_at, updated_at "
                "FROM entities WHERE namespace = ? AND entity_type = ?",
                (self.namespace, etype_val),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT entity_id, name, entity_type, description, metadata, "
                "created_at, updated_at "
                "FROM entities WHERE namespace = ?",
                (self.namespace,),
            ).fetchall()

        return [
            GraphEntity(
                name=row["name"],
                entity_type=EntityType(row["entity_type"]),
                entity_id=row["entity_id"],
                description=row["description"],
                metadata=json.loads(row["metadata"]),
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Relationship operations
    # ------------------------------------------------------------------

    def add_relationship(
        self,
        source_name: str,
        relationship_type: RelationshipType | str,
        target_name: str,
        *,
        weight: float = 1.0,
        metadata: dict[str, Any] | None = None,
        relationship_id: str | None = None,
        auto_create_entities: bool = True,
    ) -> GraphRelationship:
        """Add a directed relationship between two entities.

        If a relationship with the same ``(source, type, target)`` triple
        already exists in this namespace, it is updated with the new weight
        and metadata.

        Args:
            source_name: Name of the source entity.
            relationship_type: Relationship label.
            target_name: Name of the target entity.
            weight: Edge weight in ``[0, 1]``.
            metadata: Arbitrary key-value metadata.
            relationship_id: Explicit ID; auto-generated if not supplied.
            auto_create_entities: If ``True`` (default), automatically create
                entities that do not yet exist (as ``UNKNOWN`` type).

        Returns:
            The created or updated :class:`GraphRelationship`.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
            ValueError: If either entity does not exist and
                *auto_create_entities* is ``False``.
        """
        self._assert_initialised()
        rtype = (
            RelationshipType(relationship_type)
            if isinstance(relationship_type, str)
            else relationship_type
        )

        if auto_create_entities:
            if self.get_entity(source_name) is None:
                self.add_entity(source_name, EntityType.UNKNOWN)
            if self.get_entity(target_name) is None:
                self.add_entity(target_name, EntityType.UNKNOWN)
        else:
            if self.get_entity(source_name) is None:
                raise ValueError(f"Source entity {source_name!r} does not exist.")
            if self.get_entity(target_name) is None:
                raise ValueError(f"Target entity {target_name!r} does not exist.")

        assert self._conn is not None
        now = datetime.now(timezone.utc).isoformat()
        rid = relationship_id or str(uuid.uuid4())
        meta_json = json.dumps(metadata or {})

        self._conn.execute(
            """
            INSERT INTO relationships
                (relationship_id, namespace, source_name, relationship_type,
                 target_name, weight, metadata, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(namespace, source_name, relationship_type, target_name)
            DO UPDATE SET
                weight     = excluded.weight,
                metadata   = excluded.metadata
            """,
            (
                rid,
                self.namespace,
                source_name,
                rtype.value,
                target_name,
                weight,
                meta_json,
                now,
            ),
        )
        self._conn.commit()

        # Update in-memory graph
        assert self._graph is not None
        self._graph.add_edge(
            source_name,
            target_name,
            relationship_type=rtype.value,
            relationship_id=rid,
            weight=weight,
            metadata=metadata or {},
        )

        relationship = GraphRelationship(
            source_name=source_name,
            relationship_type=rtype,
            target_name=target_name,
            relationship_id=rid,
            weight=weight,
            metadata=metadata or {},
        )
        logger.debug(
            "Relationship added",
            extra={
                "source": source_name,
                "type": rtype.value,
                "target": target_name,
                "namespace": self.namespace,
            },
        )
        return relationship

    def remove_relationship(
        self,
        source_name: str,
        relationship_type: RelationshipType | str,
        target_name: str,
    ) -> bool:
        """Delete a specific relationship.

        Args:
            source_name: Name of the source entity.
            relationship_type: The relationship label to match.
            target_name: Name of the target entity.

        Returns:
            ``True`` if the relationship was found and removed.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._conn is not None
        assert self._graph is not None

        rtype_val = (
            RelationshipType(relationship_type).value
            if isinstance(relationship_type, str)
            else relationship_type.value
        )

        cursor = self._conn.execute(
            "DELETE FROM relationships "
            "WHERE namespace = ? AND source_name = ? "
            "AND relationship_type = ? AND target_name = ?",
            (self.namespace, source_name, rtype_val, target_name),
        )
        self._conn.commit()

        if cursor.rowcount > 0:
            # If there are no more edges between the two nodes, remove the
            # networkx edge.  (There can be multiple relationship types.)
            remaining = self._conn.execute(
                "SELECT COUNT(*) FROM relationships "
                "WHERE namespace = ? AND source_name = ? AND target_name = ?",
                (self.namespace, source_name, target_name),
            ).fetchone()[0]
            if remaining == 0 and self._graph.has_edge(source_name, target_name):
                self._graph.remove_edge(source_name, target_name)
            return True

        return False

    def get_relationships(
        self,
        entity_name: str,
        *,
        direction: str = "outgoing",
        relationship_type: RelationshipType | str | None = None,
    ) -> list[GraphRelationship]:
        """Return relationships for an entity.

        Args:
            entity_name: The entity to query.
            direction: ``"outgoing"`` (default) returns relationships where
                *entity_name* is the source.  ``"incoming"`` returns
                relationships where it is the target.  ``"both"`` returns all.
            relationship_type: Optional filter by relationship type.

        Returns:
            List of :class:`GraphRelationship` objects.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._conn is not None

        conditions: list[str] = ["namespace = ?"]
        params: list[Any] = [self.namespace]

        if direction == "outgoing":
            conditions.append("source_name = ?")
            params.append(entity_name)
        elif direction == "incoming":
            conditions.append("target_name = ?")
            params.append(entity_name)
        else:  # both
            conditions.append("(source_name = ? OR target_name = ?)")
            params.extend([entity_name, entity_name])

        if relationship_type is not None:
            rtype_val = (
                RelationshipType(relationship_type).value
                if isinstance(relationship_type, str)
                else relationship_type.value
            )
            conditions.append("relationship_type = ?")
            params.append(rtype_val)

        sql = (
            "SELECT relationship_id, source_name, relationship_type, "
            "target_name, weight, metadata, created_at "
            "FROM relationships WHERE " + " AND ".join(conditions)
        )
        rows = self._conn.execute(sql, params).fetchall()

        return [
            GraphRelationship(
                source_name=row["source_name"],
                relationship_type=RelationshipType(row["relationship_type"]),
                target_name=row["target_name"],
                relationship_id=row["relationship_id"],
                weight=row["weight"],
                metadata=json.loads(row["metadata"]),
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Query interface
    # ------------------------------------------------------------------

    def query(
        self,
        query_text: str,
        *,
        max_hops: int = 2,
        limit: int = 20,
    ) -> GraphQueryResult:
        """Query the knowledge graph with a natural-language question.

        The query is processed by:

        1. **Keyword extraction** – entity names appearing in the query text
           are detected by case-insensitive substring matching.
        2. **Relationship keyword matching** – verbs in the query are matched
           against relationship type names.
        3. **Graph traversal** – BFS up to *max_hops* from each matched
           entity collects reachable nodes and edges.
        4. **Summary generation** – a simple textual summary is produced.

        Args:
            query_text: Natural-language query (e.g.
                ``"What projects does User own?"``).
            max_hops: Maximum number of relationship hops from seed entities.
            limit: Maximum total entities to include in the result.

        Returns:
            :class:`GraphQueryResult` containing matching entities,
            relationships, traversal paths, and a human-readable summary.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._graph is not None

        # 1. Find seed entities mentioned in the query
        seed_entities = self._find_mentioned_entities(query_text)

        # 2. Find relationship type filter from the query
        rel_filter = self._extract_relationship_type(query_text)

        # 3. BFS traversal from seed entities
        visited_nodes: set[str] = set()
        visited_edges: list[tuple[str, str, str]] = []  # (src, rel, tgt)
        paths: list[list[str]] = []

        for seed in seed_entities:
            if seed not in self._graph:
                continue
            bfs_path: list[str] = [seed]
            self._bfs(
                seed,
                max_hops=max_hops,
                rel_filter=rel_filter,
                visited_nodes=visited_nodes,
                visited_edges=visited_edges,
                path=bfs_path,
                paths=paths,
            )

        # If no seed entities matched, return empty result
        if not visited_nodes and not seed_entities:
            return GraphQueryResult(
                query=query_text,
                summary=f"No entities found matching query: {query_text!r}",
            )

        # 4. Collect matching entities and relationships
        entities: list[GraphEntity] = []
        for name in list(visited_nodes)[:limit]:
            entity = self.get_entity(name)
            if entity:
                entities.append(entity)

        relationships: list[GraphRelationship] = []
        seen_rel_ids: set[str] = set()
        for src, rel_type, tgt in visited_edges:
            rels = self.get_relationships(
                src,
                direction="outgoing",
                relationship_type=rel_type,
            )
            for r in rels:
                if r.target_name == tgt and r.relationship_id not in seen_rel_ids:
                    relationships.append(r)
                    seen_rel_ids.add(r.relationship_id)

        # 5. Build summary
        summary = self._build_summary(query_text, entities, relationships, seed_entities)

        return GraphQueryResult(
            query=query_text,
            entities=entities,
            relationships=relationships,
            paths=paths,
            summary=summary,
        )

    def _find_mentioned_entities(self, text: str) -> list[str]:
        """Find entity names mentioned in *text* (case-insensitive match).

        Args:
            text: Input text to scan.

        Returns:
            List of entity names found, ordered by length descending to
            prefer longer (more specific) matches.
        """
        assert self._graph is not None
        text_lower = text.lower()
        matches = [
            name for name in self._graph.nodes
            if name.lower() in text_lower
        ]
        # Prefer longer matches (more specific entities first)
        matches.sort(key=len, reverse=True)
        return matches

    def _extract_relationship_type(self, text: str) -> str | None:
        """Detect a relationship type keyword in *text*.

        Args:
            text: Input text to scan.

        Returns:
            The matching :class:`RelationshipType` value string, or ``None``.
        """
        text_lower = text.lower()
        for rel in RelationshipType:
            keyword = rel.value.replace("_", " ")
            if keyword in text_lower or rel.value in text_lower:
                return rel.value
        return None

    def _bfs(
        self,
        node: str,
        *,
        max_hops: int,
        rel_filter: str | None,
        visited_nodes: set[str],
        visited_edges: list[tuple[str, str, str]],
        path: list[str],
        paths: list[list[str]],
        current_hop: int = 0,
    ) -> None:
        """Breadth-first traversal of the graph from *node*.

        Args:
            node: Starting node name.
            max_hops: Maximum traversal depth.
            rel_filter: If set, only traverse edges with this relationship type.
            visited_nodes: Accumulator for visited node names.
            visited_edges: Accumulator for visited ``(src, rel, tgt)`` tuples.
            path: Current traversal path (entity names).
            paths: Accumulator for completed paths.
            current_hop: Current depth (starts at 0).
        """
        assert self._graph is not None
        visited_nodes.add(node)
        paths.append(list(path))

        if current_hop >= max_hops:
            return

        for _, neighbour, edge_data in self._graph.out_edges(node, data=True):
            rel_type = edge_data.get("relationship_type", "")
            if rel_filter is not None and rel_type != rel_filter:
                continue
            visited_edges.append((node, rel_type, neighbour))
            if neighbour not in visited_nodes:
                path.append(neighbour)
                self._bfs(
                    neighbour,
                    max_hops=max_hops,
                    rel_filter=rel_filter,
                    visited_nodes=visited_nodes,
                    visited_edges=visited_edges,
                    path=path,
                    paths=paths,
                    current_hop=current_hop + 1,
                )
                path.pop()

    @staticmethod
    def _build_summary(
        query: str,
        entities: list[GraphEntity],
        relationships: list[GraphRelationship],
        seed_entities: list[str],
    ) -> str:
        """Build a concise human-readable summary of the query result.

        Args:
            query: Original query text.
            entities: Matched entities.
            relationships: Matched relationships.
            seed_entities: Entity names that seeded the traversal.

        Returns:
            Summary string.
        """
        if not entities and not relationships:
            return f"No results found for: {query!r}"

        parts: list[str] = []
        if relationships:
            for rel in relationships:
                parts.append(
                    f"{rel.source_name} {rel.relationship_type.value} {rel.target_name}"
                )

        if entities:
            entity_names = [e.name for e in entities if e.name not in seed_entities]
            if entity_names:
                parts.append("Related: " + ", ".join(entity_names))

        return "; ".join(parts) if parts else f"Found {len(entities)} entities."

    # ------------------------------------------------------------------
    # Graph statistics
    # ------------------------------------------------------------------

    def entity_count(self) -> int:
        """Return the number of entities in the namespace.

        Returns:
            Entity count.
        """
        self._assert_initialised()
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT COUNT(*) FROM entities WHERE namespace = ?",
            (self.namespace,),
        ).fetchone()
        return row[0]

    def relationship_count(self) -> int:
        """Return the number of relationships in the namespace.

        Returns:
            Relationship count.
        """
        self._assert_initialised()
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT COUNT(*) FROM relationships WHERE namespace = ?",
            (self.namespace,),
        ).fetchone()
        return row[0]

    def get_neighbours(
        self,
        entity_name: str,
        *,
        direction: str = "outgoing",
        relationship_type: RelationshipType | str | None = None,
    ) -> list[GraphEntity]:
        """Return direct neighbour entities.

        Args:
            entity_name: Starting entity.
            direction: ``"outgoing"`` (default), ``"incoming"``, or ``"both"``.
            relationship_type: Optional relationship type filter.

        Returns:
            List of neighbouring :class:`GraphEntity` objects.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        rels = self.get_relationships(
            entity_name,
            direction=direction,
            relationship_type=relationship_type,
        )
        names: list[str] = []
        for rel in rels:
            neighbour = (
                rel.target_name if direction in ("outgoing", "both") and rel.source_name == entity_name
                else rel.source_name
            )
            if neighbour not in names:
                names.append(neighbour)

        result: list[GraphEntity] = []
        for name in names:
            entity = self.get_entity(name)
            if entity:
                result.append(entity)
        return result

    def find_path(
        self,
        source_name: str,
        target_name: str,
        *,
        max_hops: int = 5,
    ) -> list[str] | None:
        """Find the shortest directed path between two entities.

        Args:
            source_name: Starting entity name.
            target_name: Destination entity name.
            max_hops: Maximum path length in hops.

        Returns:
            List of entity names forming the path (inclusive of source and
            target), or ``None`` if no path exists within *max_hops*.

        Raises:
            RuntimeError: If ``initialize()`` has not been called.
        """
        self._assert_initialised()
        assert self._graph is not None

        try:
            import networkx as nx  # type: ignore[import-untyped]

            path = nx.shortest_path(self._graph, source_name, target_name)
            if len(path) - 1 <= max_hops:
                return path
            return None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Export / import
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Export the entire namespace graph to a JSON-compatible dictionary.

        Returns:
            Dictionary with ``"entities"`` and ``"relationships"`` lists.
        """
        self._assert_initialised()
        entities = self.list_entities()
        rels: list[GraphRelationship] = []
        for entity in entities:
            rels.extend(self.get_relationships(entity.name, direction="outgoing"))

        return {
            "namespace": self.namespace,
            "entities": [e.to_dict() for e in entities],
            "relationships": [r.to_dict() for r in rels],
        }

    async def from_dict(self, data: dict[str, Any]) -> None:
        """Import entities and relationships from a dictionary.

        Existing entities and relationships are not removed; new ones are
        upserted.

        Args:
            data: Dictionary in the format produced by :meth:`to_dict`.
        """
        self._assert_initialised()
        for entity_data in data.get("entities", []):
            self.add_entity(
                entity_data["name"],
                entity_data.get("entity_type", EntityType.UNKNOWN.value),
                description=entity_data.get("description"),
                metadata=entity_data.get("metadata"),
                entity_id=entity_data.get("entity_id"),
            )
        for rel_data in data.get("relationships", []):
            self.add_relationship(
                rel_data["source_name"],
                rel_data["relationship_type"],
                rel_data["target_name"],
                weight=rel_data.get("weight", 1.0),
                metadata=rel_data.get("metadata"),
                relationship_id=rel_data.get("relationship_id"),
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _assert_initialised(self) -> None:
        """Raise :class:`RuntimeError` if ``initialize()`` has not been called."""
        if not self._initialised:
            raise RuntimeError(
                "KnowledgeGraph is not initialised. "
                "Call await graph.initialize() first."
            )

    def __repr__(self) -> str:  # pragma: no cover
        nodes = self._graph.number_of_nodes() if self._graph else 0
        edges = self._graph.number_of_edges() if self._graph else 0
        return (
            f"KnowledgeGraph("
            f"namespace={self.namespace!r}, "
            f"entities={nodes}, relationships={edges})"
        )
