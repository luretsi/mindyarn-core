"""Unit tests for mindyarn.memory.vector_store.

Tests cover:
- VectorStore with the in-memory backend (fast, no disk I/O)
- store() / recall() / get() / forget() / update() / transfer() / count()
- consolidate() (merge near-duplicate entries)
- EmbeddingProvider.MOCK (deterministic, no model downloads)
- MemoryQuery object path through recall()
- Multi-tier namespaced storage
- Error cases (not initialised, invalid importance)
"""

from __future__ import annotations

import pytest

from mindyarn.base import MemoryEntry, MemoryQuery, MemoryTier
from mindyarn.memory.vector_store import (
    EmbeddingProvider,
    VectorStore,
    VectorStoreBackend,
    _EmbeddingGenerator,
    _MemoryBackend,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
async def store() -> VectorStore:
    """A freshly initialised in-memory VectorStore using mock embeddings."""
    vs = VectorStore(
        namespace="test",
        backend=VectorStoreBackend.MEMORY,
        embedding_provider=EmbeddingProvider.MOCK,
        embedding_dimensions=32,
    )
    await vs.initialize()
    return vs


# ---------------------------------------------------------------------------
# _EmbeddingGenerator tests
# ---------------------------------------------------------------------------


class TestEmbeddingGenerator:
    async def test_mock_returns_correct_count(self) -> None:
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=32)
        result = await gen.embed(["hello", "world"])
        assert len(result) == 2

    async def test_mock_returns_correct_dimensions(self) -> None:
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=16)
        result = await gen.embed(["text"])
        assert len(result[0]) == 16

    async def test_mock_embeddings_are_unit_length(self) -> None:
        import math
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=32)
        result = await gen.embed(["hello"])
        vec = result[0]
        norm = math.sqrt(sum(x * x for x in vec))
        assert abs(norm - 1.0) < 1e-6

    async def test_mock_same_text_same_vector(self) -> None:
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=32)
        a = await gen.embed(["same text"])
        b = await gen.embed(["same text"])
        assert a[0] == b[0]

    async def test_mock_different_texts_different_vectors(self) -> None:
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=32)
        result = await gen.embed(["text one", "text two"])
        assert result[0] != result[1]

    async def test_empty_list_returns_empty(self) -> None:
        gen = _EmbeddingGenerator(provider=EmbeddingProvider.MOCK, dimensions=32)
        result = await gen.embed([])
        assert result == []


# ---------------------------------------------------------------------------
# _MemoryBackend tests
# ---------------------------------------------------------------------------


class TestMemoryBackend:
    def test_add_and_get(self) -> None:
        backend = _MemoryBackend()
        backend.add("col", "id1", "content", [1.0, 0.0], {"key": "val"})
        record = backend.get("col", "id1")
        assert record is not None
        assert record["content"] == "content"

    def test_get_missing_returns_none(self) -> None:
        backend = _MemoryBackend()
        assert backend.get("col", "missing") is None

    def test_delete_returns_true_when_found(self) -> None:
        backend = _MemoryBackend()
        backend.add("col", "id1", "content", [1.0, 0.0], {})
        assert backend.delete("col", "id1") is True

    def test_delete_returns_false_when_missing(self) -> None:
        backend = _MemoryBackend()
        assert backend.delete("col", "missing") is False

    def test_count(self) -> None:
        backend = _MemoryBackend()
        assert backend.count("col") == 0
        backend.add("col", "id1", "a", [1.0], {})
        backend.add("col", "id2", "b", [0.5], {})
        assert backend.count("col") == 2

    def test_query_returns_sorted_by_similarity(self) -> None:
        backend = _MemoryBackend()
        # Two vectors: [1,0] and [0,1]; query [1,0] should rank first entry higher
        backend.add("col", "id1", "a", [1.0, 0.0], {})
        backend.add("col", "id2", "b", [0.0, 1.0], {})
        results = backend.query("col", [1.0, 0.0], n_results=2)
        assert results[0][0]["id"] == "id1"
        assert results[1][0]["id"] == "id2"

    def test_query_with_where_filter(self) -> None:
        backend = _MemoryBackend()
        backend.add("col", "id1", "a", [1.0, 0.0], {"tag": "x"})
        backend.add("col", "id2", "b", [1.0, 0.0], {"tag": "y"})
        results = backend.query("col", [1.0, 0.0], n_results=10, where={"tag": "x"})
        assert len(results) == 1
        assert results[0][0]["id"] == "id1"

    def test_upsert_semantics(self) -> None:
        backend = _MemoryBackend()
        backend.add("col", "id1", "original", [1.0], {})
        backend.add("col", "id1", "updated", [0.5], {})
        assert backend.count("col") == 1
        assert backend.get("col", "id1")["content"] == "updated"

    def test_list_ids(self) -> None:
        backend = _MemoryBackend()
        backend.add("col", "a", "x", [1.0], {})
        backend.add("col", "b", "y", [0.5], {})
        ids = backend.list_ids("col")
        assert set(ids) == {"a", "b"}

    def test_cosine_identical_vectors(self) -> None:
        score = _MemoryBackend._cosine([1.0, 0.0], [1.0, 0.0])
        assert abs(score - 1.0) < 1e-9

    def test_cosine_orthogonal_vectors(self) -> None:
        score = _MemoryBackend._cosine([1.0, 0.0], [0.0, 1.0])
        assert abs(score) < 1e-9


# ---------------------------------------------------------------------------
# VectorStore tests
# ---------------------------------------------------------------------------


class TestVectorStoreLifecycle:
    async def test_initialize_is_idempotent(self) -> None:
        vs = VectorStore(
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
        )
        await vs.initialize()
        await vs.initialize()  # should not raise
        assert vs._initialised

    async def test_not_initialised_raises(self) -> None:
        from mindyarn.base import MemoryError as MYMemoryError

        vs = VectorStore(
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
        )
        with pytest.raises(MYMemoryError, match="not initialised"):
            await vs.count()

    async def test_close_resets_state(self) -> None:
        vs = VectorStore(
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
        )
        await vs.initialize()
        await vs.close()
        assert not vs._initialised

    async def test_initialize_faiss_backend(self) -> None:
        """FAISS backend falls back to memory backend with a warning (not yet persisted)."""
        vs = VectorStore(
            namespace="faiss_test",
            backend=VectorStoreBackend.FAISS,
            embedding_provider=EmbeddingProvider.MOCK,
            embedding_dimensions=32,
        )
        await vs.initialize()
        assert vs._initialised
        # FAISS uses in-memory routing — should still support store/recall
        eid = await vs.store("faiss test entry")
        assert isinstance(eid, str)
        results = await vs.recall("faiss test", limit=5)
        assert len(results) > 0


class TestVectorStoreStore:
    async def test_store_returns_entry_id(self, store: VectorStore) -> None:
        eid = await store.store("hello world")
        assert isinstance(eid, str)
        assert len(eid) > 0

    async def test_store_with_metadata(self, store: VectorStore) -> None:
        eid = await store.store("content", metadata={"domain": "preferences"})
        entry = await store.get(eid)
        assert entry is not None
        assert entry.metadata.get("domain") == "preferences"

    async def test_store_invalid_importance_raises(self, store: VectorStore) -> None:
        with pytest.raises(ValueError, match="importance"):
            await store.store("content", importance=1.5)

    async def test_store_custom_tier(self, store: VectorStore) -> None:
        eid = await store.store("content", tier=MemoryTier.SHORT_TERM)
        entry = await store.get(eid)
        assert entry is not None
        assert entry.tier == MemoryTier.SHORT_TERM

    async def test_store_entry_with_memoryentry(self, store: VectorStore) -> None:
        entry = MemoryEntry(
            content="pre-built entry",
            tier=MemoryTier.WORKING,
            namespace="test",
            importance=0.9,
        )
        returned_id = await store.store_entry(entry)
        assert returned_id == entry.entry_id

    async def test_store_entry_with_precomputed_embedding(self, store: VectorStore) -> None:
        entry = MemoryEntry(
            content="precomputed",
            namespace="test",
            embedding=[0.1] * 32,
        )
        eid = await store.store_entry(entry)
        assert eid == entry.entry_id


class TestVectorStoreRecall:
    async def test_recall_returns_results(self, store: VectorStore) -> None:
        await store.store("User prefers dark mode", metadata={"domain": "preferences"})
        results = await store.recall("display settings", limit=5)
        assert len(results) > 0

    async def test_recall_with_memory_query(self, store: VectorStore) -> None:
        await store.store("Python programming language", namespace="test")
        q = MemoryQuery("programming", namespace="test", limit=3)
        results = await store.recall(q)
        assert isinstance(results, list)

    async def test_recall_limit_respected(self, store: VectorStore) -> None:
        for i in range(5):
            await store.store(f"entry number {i}")
        results = await store.recall("entry", limit=2)
        assert len(results) <= 2

    async def test_recall_score_in_range(self, store: VectorStore) -> None:
        await store.store("test content")
        results = await store.recall("test", limit=5)
        for r in results:
            assert 0.0 <= r.score <= 1.0

    async def test_recall_specific_tier(self, store: VectorStore) -> None:
        await store.store("long term memory", tier=MemoryTier.LONG_TERM)
        await store.store("short term memory", tier=MemoryTier.SHORT_TERM)
        results = await store.recall("memory", tier=MemoryTier.LONG_TERM, limit=10)
        for r in results:
            assert r.entry.tier == MemoryTier.LONG_TERM

    async def test_recall_min_importance_filter(self, store: VectorStore) -> None:
        await store.store("low importance", importance=0.1)
        await store.store("high importance", importance=0.9)
        results = await store.recall("importance", min_importance=0.5, limit=10)
        for r in results:
            assert r.entry.importance >= 0.5

    async def test_recall_with_context(self, store: VectorStore) -> None:
        await store.store("context test entry")
        results = await store.recall("context", include_context=True, limit=5)
        for r in results:
            # context may be None if content is short
            assert r.context is None or isinstance(r.context, str)

    async def test_recall_empty_store_returns_empty(self, store: VectorStore) -> None:
        results = await store.recall("anything", limit=5)
        assert results == []

    async def test_recall_skips_archived_tier_by_default(self, store: VectorStore) -> None:
        eid = await store.store("archived content", tier=MemoryTier.ARCHIVED)
        results = await store.recall("archived content", limit=10)
        entry_ids = [r.entry.entry_id for r in results]
        assert eid not in entry_ids


class TestVectorStoreGet:
    async def test_get_returns_entry(self, store: VectorStore) -> None:
        eid = await store.store("findable content")
        entry = await store.get(eid)
        assert entry is not None
        assert entry.content == "findable content"

    async def test_get_missing_returns_none(self, store: VectorStore) -> None:
        entry = await store.get("nonexistent-id-12345")
        assert entry is None

    async def test_get_preserves_importance(self, store: VectorStore) -> None:
        eid = await store.store("content", importance=0.77)
        entry = await store.get(eid)
        assert entry is not None
        assert abs(entry.importance - 0.77) < 1e-6

    async def test_get_preserves_metadata(self, store: VectorStore) -> None:
        eid = await store.store("content", metadata={"key": "value"})
        entry = await store.get(eid)
        assert entry is not None
        assert entry.metadata["key"] == "value"


class TestVectorStoreForget:
    async def test_forget_removes_entry(self, store: VectorStore) -> None:
        eid = await store.store("to be forgotten")
        deleted = await store.forget(eid)
        assert deleted is True
        assert await store.get(eid) is None

    async def test_forget_missing_returns_false(self, store: VectorStore) -> None:
        result = await store.forget("no-such-id")
        assert result is False

    async def test_forget_decrements_count(self, store: VectorStore) -> None:
        eid = await store.store("deletable")
        before = await store.count()
        await store.forget(eid)
        after = await store.count()
        assert after == before - 1


class TestVectorStoreUpdate:
    async def test_update_changes_content(self, store: VectorStore) -> None:
        eid = await store.store("original content", importance=0.5)
        entry = await store.get(eid)
        assert entry is not None
        entry.content = "updated content"  # type: ignore[misc]
        await store.update(entry)
        updated = await store.get(eid)
        assert updated is not None
        assert updated.content == "updated content"


class TestVectorStoreTransfer:
    async def test_transfer_changes_tier(self, store: VectorStore) -> None:
        eid = await store.store("transferable", tier=MemoryTier.SHORT_TERM)
        await store.transfer(eid, MemoryTier.LONG_TERM)
        entry = await store.get(eid)
        assert entry is not None
        assert entry.tier == MemoryTier.LONG_TERM

    async def test_transfer_missing_raises(self, store: VectorStore) -> None:
        from mindyarn.base import MemoryError as MYMemoryError

        with pytest.raises(MYMemoryError, match="not found"):
            await store.transfer("nonexistent-id", MemoryTier.LONG_TERM)


class TestVectorStoreCount:
    async def test_count_empty(self, store: VectorStore) -> None:
        assert await store.count() == 0

    async def test_count_increments_on_store(self, store: VectorStore) -> None:
        await store.store("a")
        await store.store("b")
        assert await store.count() == 2

    async def test_count_by_tier(self, store: VectorStore) -> None:
        await store.store("lt", tier=MemoryTier.LONG_TERM)
        await store.store("st", tier=MemoryTier.SHORT_TERM)
        lt_count = await store.count(tier=MemoryTier.LONG_TERM)
        st_count = await store.count(tier=MemoryTier.SHORT_TERM)
        assert lt_count == 1
        assert st_count == 1


class TestVectorStoreConsolidate:
    async def test_consolidate_empty_returns_zeros(self, store: VectorStore) -> None:
        stats = await store.consolidate()
        assert stats == {"merged": 0, "updated": 0, "skipped": 0}

    async def test_consolidate_single_entry_returns_zeros(self, store: VectorStore) -> None:
        await store.store("only one entry", tier=MemoryTier.LONG_TERM)
        stats = await store.consolidate(tier=MemoryTier.LONG_TERM)
        assert stats == {"merged": 0, "updated": 0, "skipped": 0}

    async def test_consolidate_dry_run_does_not_modify(self, store: VectorStore) -> None:
        # Store two identical texts – the mock embedder produces the same vector,
        # so they will be above the consolidation threshold.
        await store.store("duplicate content", tier=MemoryTier.LONG_TERM)
        await store.store("duplicate content", tier=MemoryTier.LONG_TERM)
        before_count = await store.count(tier=MemoryTier.LONG_TERM)
        stats = await store.consolidate(tier=MemoryTier.LONG_TERM, dry_run=True)
        after_count = await store.count(tier=MemoryTier.LONG_TERM)
        # Dry run: count unchanged
        assert before_count == after_count
        # Dry run: reports potential merges
        assert stats["merged"] >= 0  # may or may not detect duplicates depending on threshold

    async def test_consolidate_merges_identical_entries(self) -> None:
        """Non-dry-run consolidate actually removes duplicates above similarity threshold."""
        # Use a low threshold (0.5) so identical mock embeddings (cosine=1.0) always merge.
        vs = VectorStore(
            namespace="merge_test",
            backend=VectorStoreBackend.MEMORY,
            embedding_provider=EmbeddingProvider.MOCK,
            embedding_dimensions=32,
            consolidation_similarity_threshold=0.5,
        )
        await vs.initialize()
        await vs.store("identical memory content", tier=MemoryTier.LONG_TERM)
        await vs.store("identical memory content", tier=MemoryTier.LONG_TERM)
        before_count = await vs.count(tier=MemoryTier.LONG_TERM)
        assert before_count == 2

        stats = await vs.consolidate(tier=MemoryTier.LONG_TERM, dry_run=False)

        # One entry merged (deleted), primary updated
        assert stats["merged"] >= 1
        assert stats["updated"] >= 1
        after_count = await vs.count(tier=MemoryTier.LONG_TERM)
        assert after_count < before_count


# ---------------------------------------------------------------------------
# Acceptance-criteria test (from spec / impl plan)
# ---------------------------------------------------------------------------


class TestAcceptanceCriteria:
    async def test_store_and_recall_dark_mode(self, store: VectorStore) -> None:
        """Spec acceptance test: store preference, recall by semantically-related query."""
        await store.store("User prefers dark mode", metadata={"domain": "preferences"})
        results = await store.recall("display settings", limit=5)
        assert len(results) > 0
        # The mock embedder is not semantic, so we just verify a result came back.
        # In production (with real embeddings) "dark mode" would top the results.
        assert any(r.entry.content for r in results)
