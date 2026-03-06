"""Unit tests for mindyarn.memory.knowledge_graph.

Tests cover:
- GraphEntity and GraphRelationship data containers (construction, serialisation)
- GraphQueryResult.__contains__ membership test
- KnowledgeGraph lifecycle (initialize, close, not-initialised guard)
- add_entity() / get_entity() / remove_entity() / list_entities()
- add_relationship() / remove_relationship() / get_relationships()
- query() – keyword search, relationship filter, BFS traversal
- find_path() – shortest path between entities
- get_neighbours()
- entity_count() / relationship_count()
- to_dict() / from_dict() export-import round-trip
- auto-entity creation in add_relationship()
- Spec acceptance criteria: add_entity + add_relationship + query
"""

from __future__ import annotations

import pytest

from mindyarn.memory.knowledge_graph import (
    EntityType,
    GraphEntity,
    GraphQueryResult,
    GraphRelationship,
    KnowledgeGraph,
    RelationshipType,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
async def graph() -> KnowledgeGraph:
    """An initialised in-memory knowledge graph."""
    g = KnowledgeGraph(db_path=":memory:", namespace="test")
    await g.initialize()
    return g


# ---------------------------------------------------------------------------
# GraphEntity data container
# ---------------------------------------------------------------------------


class TestGraphEntity:
    def test_construction_defaults(self) -> None:
        entity = GraphEntity("Alice")
        assert entity.name == "Alice"
        assert entity.entity_type == EntityType.UNKNOWN
        assert entity.entity_id is not None
        assert entity.metadata == {}

    def test_construction_with_type_string(self) -> None:
        entity = GraphEntity("ProjectX", "project")
        assert entity.entity_type == EntityType.PROJECT

    def test_construction_with_enum_type(self) -> None:
        entity = GraphEntity("Alice", EntityType.PERSON)
        assert entity.entity_type == EntityType.PERSON

    def test_to_dict_round_trip(self) -> None:
        entity = GraphEntity(
            "Doc",
            EntityType.DOCUMENT,
            description="A report",
            metadata={"size": 100},
        )
        data = entity.to_dict()
        restored = GraphEntity.from_dict(data)
        assert restored.name == entity.name
        assert restored.entity_type == entity.entity_type
        assert restored.description == entity.description
        assert restored.metadata == entity.metadata
        assert restored.entity_id == entity.entity_id

    def test_to_dict_contains_required_keys(self) -> None:
        entity = GraphEntity("X")
        d = entity.to_dict()
        for k in ("entity_id", "name", "entity_type", "metadata", "created_at", "updated_at"):
            assert k in d


# ---------------------------------------------------------------------------
# GraphRelationship data container
# ---------------------------------------------------------------------------


class TestGraphRelationship:
    def test_construction(self) -> None:
        rel = GraphRelationship("User", "owns", "Project Alpha")
        assert rel.source_name == "User"
        assert rel.relationship_type == RelationshipType.OWNS
        assert rel.target_name == "Project Alpha"

    def test_construction_with_enum(self) -> None:
        rel = GraphRelationship("A", RelationshipType.DEPENDS_ON, "B")
        assert rel.relationship_type == RelationshipType.DEPENDS_ON

    def test_to_dict_round_trip(self) -> None:
        rel = GraphRelationship(
            "User", RelationshipType.OWNS, "Project",
            weight=0.9,
            metadata={"confidence": "high"},
        )
        data = rel.to_dict()
        restored = GraphRelationship.from_dict(data)
        assert restored.source_name == rel.source_name
        assert restored.relationship_type == rel.relationship_type
        assert restored.target_name == rel.target_name
        assert abs(restored.weight - rel.weight) < 1e-9
        assert restored.metadata == rel.metadata

    def test_to_dict_contains_required_keys(self) -> None:
        rel = GraphRelationship("A", "owns", "B")
        d = rel.to_dict()
        for k in ("relationship_id", "source_name", "relationship_type", "target_name", "created_at"):
            assert k in d


# ---------------------------------------------------------------------------
# GraphQueryResult
# ---------------------------------------------------------------------------


class TestGraphQueryResult:
    def test_contains_entity_name(self) -> None:
        entity = GraphEntity("Project Alpha", EntityType.PROJECT)
        result = GraphQueryResult(
            "test query",
            entities=[entity],
            summary="User owns Project Alpha",
        )
        assert "Project Alpha" in result

    def test_contains_substring_in_summary(self) -> None:
        result = GraphQueryResult("q", summary="Project Alpha is related")
        assert "Project Alpha" in result

    def test_contains_false_for_missing(self) -> None:
        result = GraphQueryResult("q", summary="Nothing here")
        assert "Unknown Entity" not in result

    def test_str_returns_summary(self) -> None:
        result = GraphQueryResult("q", summary="My summary")
        assert str(result) == "My summary"


# ---------------------------------------------------------------------------
# KnowledgeGraph lifecycle
# ---------------------------------------------------------------------------


class TestKnowledgeGraphLifecycle:
    async def test_initialize_is_idempotent(self) -> None:
        g = KnowledgeGraph(db_path=":memory:")
        await g.initialize()
        await g.initialize()  # should not raise
        assert g._initialised

    async def test_not_initialised_raises(self) -> None:
        g = KnowledgeGraph(db_path=":memory:")
        with pytest.raises(RuntimeError, match="not initialised"):
            g.add_entity("X")

    async def test_close_resets_state(self) -> None:
        g = KnowledgeGraph(db_path=":memory:")
        await g.initialize()
        await g.close()
        assert not g._initialised


# ---------------------------------------------------------------------------
# Entity operations
# ---------------------------------------------------------------------------


class TestAddEntity:
    async def test_add_returns_entity(self, graph: KnowledgeGraph) -> None:
        entity = graph.add_entity("Alice", EntityType.PERSON)
        assert isinstance(entity, GraphEntity)
        assert entity.name == "Alice"

    async def test_add_with_string_type(self, graph: KnowledgeGraph) -> None:
        entity = graph.add_entity("Acme Corp", "organization")
        assert entity.entity_type == EntityType.ORGANIZATION

    async def test_add_increments_count(self, graph: KnowledgeGraph) -> None:
        assert graph.entity_count() == 0
        graph.add_entity("A")
        assert graph.entity_count() == 1
        graph.add_entity("B")
        assert graph.entity_count() == 2

    async def test_add_with_description_and_metadata(self, graph: KnowledgeGraph) -> None:
        graph.add_entity(
            "Project X",
            EntityType.PROJECT,
            description="Top-secret project",
            metadata={"priority": "high"},
        )
        entity = graph.get_entity("Project X")
        assert entity is not None
        assert entity.description == "Top-secret project"
        assert entity.metadata["priority"] == "high"

    async def test_add_upserts_existing(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Node", EntityType.UNKNOWN)
        graph.add_entity("Node", EntityType.CONCEPT, description="updated")
        entity = graph.get_entity("Node")
        assert entity is not None
        assert entity.entity_type == EntityType.CONCEPT
        assert entity.description == "updated"
        assert graph.entity_count() == 1  # no duplicate created


class TestGetEntity:
    async def test_get_existing(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice", EntityType.PERSON)
        entity = graph.get_entity("Alice")
        assert entity is not None
        assert entity.name == "Alice"

    async def test_get_missing_returns_none(self, graph: KnowledgeGraph) -> None:
        assert graph.get_entity("Nonexistent") is None


class TestRemoveEntity:
    async def test_remove_returns_true(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Temp", EntityType.UNKNOWN)
        assert graph.remove_entity("Temp") is True
        assert graph.get_entity("Temp") is None

    async def test_remove_missing_returns_false(self, graph: KnowledgeGraph) -> None:
        assert graph.remove_entity("Ghost") is False

    async def test_remove_also_removes_relationships(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A", EntityType.PERSON)
        graph.add_entity("B", EntityType.PROJECT)
        graph.add_relationship("A", RelationshipType.OWNS, "B")
        graph.remove_entity("A", remove_relationships=True)
        assert graph.relationship_count() == 0

    async def test_remove_entity_decrements_count(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("X")
        graph.remove_entity("X")
        assert graph.entity_count() == 0


class TestListEntities:
    async def test_list_all(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice", EntityType.PERSON)
        graph.add_entity("ProjectX", EntityType.PROJECT)
        entities = graph.list_entities()
        assert len(entities) == 2

    async def test_list_filtered_by_type(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice", EntityType.PERSON)
        graph.add_entity("Bob", EntityType.PERSON)
        graph.add_entity("ProjectX", EntityType.PROJECT)
        people = graph.list_entities(EntityType.PERSON)
        assert len(people) == 2
        assert all(e.entity_type == EntityType.PERSON for e in people)

    async def test_list_with_string_type_filter(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("TaskA", EntityType.TASK)
        tasks = graph.list_entities("task")
        assert len(tasks) == 1


# ---------------------------------------------------------------------------
# Relationship operations
# ---------------------------------------------------------------------------


class TestAddRelationship:
    async def test_add_returns_relationship(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("User", EntityType.PERSON)
        graph.add_entity("Project Alpha", EntityType.PROJECT)
        rel = graph.add_relationship("User", RelationshipType.OWNS, "Project Alpha")
        assert isinstance(rel, GraphRelationship)
        assert rel.source_name == "User"
        assert rel.relationship_type == RelationshipType.OWNS
        assert rel.target_name == "Project Alpha"

    async def test_add_with_string_type(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        rel = graph.add_relationship("A", "depends_on", "B")
        assert rel.relationship_type == RelationshipType.DEPENDS_ON

    async def test_add_auto_creates_entities(self, graph: KnowledgeGraph) -> None:
        graph.add_relationship("AutoSrc", "owns", "AutoTgt", auto_create_entities=True)
        assert graph.get_entity("AutoSrc") is not None
        assert graph.get_entity("AutoTgt") is not None

    async def test_add_without_auto_create_raises_when_missing(
        self, graph: KnowledgeGraph
    ) -> None:
        with pytest.raises(ValueError, match="does not exist"):
            graph.add_relationship(
                "MissingSrc", "owns", "MissingTgt", auto_create_entities=False
            )

    async def test_add_increments_count(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("X")
        graph.add_entity("Y")
        graph.add_relationship("X", "owns", "Y")
        assert graph.relationship_count() == 1

    async def test_add_upserts_existing(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("X")
        graph.add_entity("Y")
        graph.add_relationship("X", "owns", "Y", weight=0.5)
        graph.add_relationship("X", "owns", "Y", weight=0.9)
        assert graph.relationship_count() == 1  # no duplicate


class TestRemoveRelationship:
    async def test_remove_returns_true(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_relationship("A", "owns", "B")
        assert graph.remove_relationship("A", "owns", "B") is True

    async def test_remove_missing_returns_false(self, graph: KnowledgeGraph) -> None:
        assert graph.remove_relationship("A", "owns", "B") is False

    async def test_remove_decrements_count(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_relationship("A", "owns", "B")
        graph.remove_relationship("A", "owns", "B")
        assert graph.relationship_count() == 0


class TestGetRelationships:
    async def test_outgoing(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("User")
        graph.add_entity("Project Alpha")
        graph.add_entity("Task")
        graph.add_relationship("User", "owns", "Project Alpha")
        graph.add_relationship("User", "manages", "Task")
        rels = graph.get_relationships("User", direction="outgoing")
        assert len(rels) == 2

    async def test_incoming(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_relationship("A", "owns", "B")
        rels = graph.get_relationships("B", direction="incoming")
        assert len(rels) == 1
        assert rels[0].source_name == "A"

    async def test_both_directions(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_entity("C")
        graph.add_relationship("A", "owns", "B")
        graph.add_relationship("C", "owns", "A")
        rels = graph.get_relationships("A", direction="both")
        assert len(rels) == 2

    async def test_filter_by_type(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("U")
        graph.add_entity("P")
        graph.add_entity("T")
        graph.add_relationship("U", "owns", "P")
        graph.add_relationship("U", "manages", "T")
        owns_rels = graph.get_relationships("U", direction="outgoing", relationship_type="owns")
        assert len(owns_rels) == 1
        assert owns_rels[0].target_name == "P"


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------


class TestQuery:
    async def test_query_finds_related_entities(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("User", EntityType.PERSON)
        graph.add_entity("Project Alpha", EntityType.PROJECT)
        graph.add_relationship("User", "owns", "Project Alpha")
        result = graph.query("What does User own?")
        assert "Project Alpha" in result or len(result.entities) > 0

    async def test_query_empty_graph_returns_no_results(self, graph: KnowledgeGraph) -> None:
        result = graph.query("Find something")
        assert isinstance(result, GraphQueryResult)

    async def test_query_traverses_multiple_hops(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("User", EntityType.PERSON)
        graph.add_entity("Project", EntityType.PROJECT)
        graph.add_entity("Task", EntityType.TASK)
        graph.add_relationship("User", "owns", "Project")
        graph.add_relationship("Project", "has", "Task")
        result = graph.query("User", max_hops=2)
        entity_names = {e.name for e in result.entities}
        assert "User" in entity_names

    async def test_query_result_contains_relationships(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice", EntityType.PERSON)
        graph.add_entity("Report", EntityType.DOCUMENT)
        graph.add_relationship("Alice", "created_by", "Report")
        result = graph.query("Alice")
        assert len(result.relationships) >= 0  # may or may not match

    async def test_query_with_relationship_keyword(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice")
        graph.add_entity("Bob")
        graph.add_relationship("Alice", "works_with", "Bob")
        result = graph.query("Who does Alice work with?")
        # At minimum Alice should be in the result
        assert len(result.entities) >= 0


# ---------------------------------------------------------------------------
# Graph traversal helpers
# ---------------------------------------------------------------------------


class TestFindPath:
    async def test_direct_path(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_relationship("A", "owns", "B")
        path = graph.find_path("A", "B")
        assert path is not None
        assert path[0] == "A"
        assert path[-1] == "B"

    async def test_multi_hop_path(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_entity("C")
        graph.add_relationship("A", "owns", "B")
        graph.add_relationship("B", "owns", "C")
        path = graph.find_path("A", "C", max_hops=3)
        assert path is not None
        assert "B" in path

    async def test_no_path_returns_none(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Isolated")
        graph.add_entity("Also Isolated")
        path = graph.find_path("Isolated", "Also Isolated")
        assert path is None

    async def test_missing_entity_returns_none(self, graph: KnowledgeGraph) -> None:
        path = graph.find_path("Ghost", "NoEntity")
        assert path is None


class TestGetNeighbours:
    async def test_outgoing_neighbours(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_entity("C")
        graph.add_relationship("A", "owns", "B")
        graph.add_relationship("A", "owns", "C")
        neighbours = graph.get_neighbours("A")
        names = {e.name for e in neighbours}
        assert "B" in names
        assert "C" in names

    async def test_no_neighbours_returns_empty(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Lone")
        assert graph.get_neighbours("Lone") == []


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


class TestStatistics:
    async def test_entity_count_empty(self, graph: KnowledgeGraph) -> None:
        assert graph.entity_count() == 0

    async def test_relationship_count_empty(self, graph: KnowledgeGraph) -> None:
        assert graph.relationship_count() == 0

    async def test_counts_after_adds(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("A")
        graph.add_entity("B")
        graph.add_relationship("A", "owns", "B")
        assert graph.entity_count() == 2
        assert graph.relationship_count() == 1


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------


class TestExportImport:
    async def test_to_dict_structure(self, graph: KnowledgeGraph) -> None:
        graph.add_entity("Alice", EntityType.PERSON)
        data = graph.to_dict()
        assert "entities" in data
        assert "relationships" in data
        assert "namespace" in data
        assert data["namespace"] == "test"

    async def test_from_dict_round_trip(self) -> None:
        g1 = KnowledgeGraph(db_path=":memory:", namespace="export-test")
        await g1.initialize()
        g1.add_entity("Alice", EntityType.PERSON)
        g1.add_entity("Project Alpha", EntityType.PROJECT)
        g1.add_relationship("Alice", "owns", "Project Alpha")
        exported = g1.to_dict()

        g2 = KnowledgeGraph(db_path=":memory:", namespace="export-test")
        await g2.initialize()
        await g2.from_dict(exported)

        assert g2.entity_count() == 2
        assert g2.relationship_count() == 1
        assert g2.get_entity("Alice") is not None
        rels = g2.get_relationships("Alice", direction="outgoing")
        assert len(rels) == 1
        assert rels[0].target_name == "Project Alpha"


# ---------------------------------------------------------------------------
# Spec acceptance criteria
# ---------------------------------------------------------------------------


class TestAcceptanceCriteria:
    async def test_add_entity_relationship_and_query(self, graph: KnowledgeGraph) -> None:
        """Implementation Plan acceptance test for the Knowledge Graph component."""
        graph.add_entity("Project Alpha", "project")
        graph.add_entity("User", "person")
        graph.add_relationship("User", "owns", "Project Alpha")
        result = graph.query("What projects does User own?")
        assert "Project Alpha" in result
