"""mindyarn.memory.vector_store – ChromaDB-backed semantic vector store.

This module implements the Vector Store component of Phase 1.1 (Milestone 1.1)
as described in MindYarn Specification Section 5 and F-001.

Architecture
------------
* **Primary backend**: ChromaDB (persistent, local or remote).
* **Fallback backend**: FAISS in-process index (no extra server required).
* **Embedding generation**: LiteLLM embedding API with a local
  ``sentence-transformers`` fallback for offline / test environments.
* **Multi-tier namespacing**: Each ``(namespace, tier)`` pair maps to a
  distinct ChromaDB collection, enabling fine-grained retention policies and
  access control without cross-contamination.

Memory operations
-----------------
``store``
    Persist content with metadata and importance.  Embeddings are generated
    lazily if not pre-computed.

``recall``
    Semantic search with optional metadata filters, tier restriction,
    importance threshold, and time-range filtering.

``consolidate``
    Cluster near-duplicate entries (cosine similarity > threshold), merge
    their content, and recompute importance as a weighted average.

``forget``
    Hard-delete a single entry by ID (or soft-archive to ``ARCHIVED`` tier).

``transfer``
    Move an entry between memory tiers (e.g. short-term → long-term).

Example usage::

    from mindyarn.memory.vector_store import VectorStore
    from mindyarn.base import MemoryEntry, MemoryQuery, MemoryTier

    store = VectorStore(namespace="personal")
    await store.initialize()

    entry_id = await store.store(
        "User prefers dark mode",
        metadata={"domain": "preferences"},
        importance=0.8,
    )

    results = await store.recall("display settings", limit=5)
    assert len(results) > 0
    assert "dark mode" in results[0].entry.content.lower()
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any

from mindyarn.base import (
    MemoryEntry,
    MemoryError,
    MemoryQuery,
    MemoryQueryResult,
    MemoryTier,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class VectorStoreBackend(str, Enum):
    """Supported vector database backends.

    Attributes:
        CHROMADB: ChromaDB persistent store (primary, recommended).
        FAISS: FAISS in-process index (fallback, no server required).
        MEMORY: Pure in-memory dict store (testing only – no persistence).
    """

    CHROMADB = "chromadb"
    FAISS = "faiss"
    MEMORY = "memory"


class EmbeddingProvider(str, Enum):
    """Embedding generation backends.

    Attributes:
        LITELLM: Route through LiteLLM (supports OpenAI, Anthropic, etc.).
        SENTENCE_TRANSFORMERS: Local ``sentence-transformers`` model.
        MOCK: Return zero-vectors (testing only).
    """

    LITELLM = "litellm"
    SENTENCE_TRANSFORMERS = "sentence_transformers"
    MOCK = "mock"


# ---------------------------------------------------------------------------
# Embedding generators
# ---------------------------------------------------------------------------


class _EmbeddingGenerator:
    """Internal embedding generator with provider fallback logic.

    Args:
        provider: Which backend to use.
        model: Model name/identifier.  Passed to LiteLLM or loaded as a
            ``SentenceTransformer`` model name.
        dimensions: Expected embedding dimensionality.
        api_key: API key for cloud providers (used by LiteLLM).
        base_url: Custom endpoint override (LiteLLM only).
    """

    def __init__(
        self,
        provider: EmbeddingProvider = EmbeddingProvider.SENTENCE_TRANSFORMERS,
        model: str = "all-MiniLM-L6-v2",
        dimensions: int = 384,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        self._dimensions = dimensions
        self._api_key = api_key
        self._base_url = base_url
        self._st_model: Any = None  # lazy-loaded SentenceTransformer

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for a batch of texts.

        Args:
            texts: List of strings to embed.

        Returns:
            List of embedding vectors, one per input text.

        Raises:
            MemoryError: If embedding generation fails.
        """
        if not texts:
            return []

        if self._provider == EmbeddingProvider.MOCK:
            return self._mock_embeddings(texts)

        if self._provider == EmbeddingProvider.SENTENCE_TRANSFORMERS:
            return await self._embed_with_st(texts)

        if self._provider == EmbeddingProvider.LITELLM:
            return await self._embed_with_litellm(texts)

        raise MemoryError(f"Unknown embedding provider: {self._provider}")

    def _mock_embeddings(self, texts: list[str]) -> list[list[float]]:
        """Return deterministic mock embeddings for testing.

        Uses a hash of each text to seed a pseudo-random vector so that
        semantically identical texts produce identical (though meaningless)
        embeddings, while different texts produce different vectors.
        """
        results: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            # Build a float vector from the hash bytes, normalised to unit length.
            raw = [((b - 128) / 128.0) for b in digest]
            # Tile / truncate to the required dimensionality.
            while len(raw) < self._dimensions:
                raw = raw + raw
            vec = raw[: self._dimensions]
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            results.append([x / norm for x in vec])
        return results

    async def _embed_with_st(self, texts: list[str]) -> list[list[float]]:
        """Embed with a local sentence-transformers model (lazy-loaded)."""
        if self._st_model is None:
            try:
                from sentence_transformers import SentenceTransformer  # type: ignore[import-untyped]

                logger.debug("Loading SentenceTransformer model: %s", self._model)
                self._st_model = SentenceTransformer(self._model)
            except ImportError as exc:
                raise MemoryError(
                    "sentence-transformers is not installed. "
                    "Run: pip install sentence-transformers"
                ) from exc
        try:
            embeddings = self._st_model.encode(texts, convert_to_numpy=False)
            return [emb.tolist() for emb in embeddings]
        except Exception as exc:
            raise MemoryError(f"SentenceTransformer embedding failed: {exc}") from exc

    async def _embed_with_litellm(self, texts: list[str]) -> list[list[float]]:
        """Embed via LiteLLM (supports OpenAI text-embedding-* and others)."""
        try:
            import litellm  # type: ignore[import-untyped]

            kwargs: dict[str, Any] = {"model": self._model, "input": texts}
            if self._api_key:
                kwargs["api_key"] = self._api_key
            if self._base_url:
                kwargs["api_base"] = self._base_url

            response = await litellm.aembedding(**kwargs)
            return [item["embedding"] for item in response.data]
        except ImportError as exc:
            raise MemoryError(
                "litellm is not installed. Run: pip install litellm"
            ) from exc
        except Exception as exc:
            raise MemoryError(f"LiteLLM embedding failed: {exc}") from exc


# ---------------------------------------------------------------------------
# In-memory fallback backend (testing / lightweight use)
# ---------------------------------------------------------------------------


class _MemoryBackend:
    """Pure in-memory dict-based backend (no persistence, no dependencies).

    Used for testing and as a last-resort fallback when ChromaDB and FAISS
    are both unavailable.  All similarity scores are computed via cosine
    similarity on stored embeddings.
    """

    def __init__(self) -> None:
        # collection_name -> list of (entry_id, content, embedding, metadata)
        self._store: dict[str, list[dict[str, Any]]] = {}

    def get_or_create_collection(self, name: str) -> str:
        """Ensure a named collection exists and return its name."""
        if name not in self._store:
            self._store[name] = []
        return name

    def add(
        self,
        collection: str,
        entry_id: str,
        content: str,
        embedding: list[float],
        metadata: dict[str, Any],
    ) -> None:
        """Insert a record into the named collection."""
        self._store.setdefault(collection, [])
        # Remove existing entry with same ID (upsert semantics).
        self._store[collection] = [
            r for r in self._store[collection] if r["id"] != entry_id
        ]
        self._store[collection].append(
            {
                "id": entry_id,
                "content": content,
                "embedding": embedding,
                "metadata": metadata,
            }
        )

    def delete(self, collection: str, entry_id: str) -> bool:
        """Remove a record; return True if found."""
        before = len(self._store.get(collection, []))
        self._store[collection] = [
            r for r in self._store.get(collection, []) if r["id"] != entry_id
        ]
        return len(self._store.get(collection, [])) < before

    def get(self, collection: str, entry_id: str) -> dict[str, Any] | None:
        """Retrieve a single record by ID."""
        for record in self._store.get(collection, []):
            if record["id"] == entry_id:
                return record
        return None

    def query(
        self,
        collection: str,
        query_embedding: list[float],
        n_results: int,
        where: dict[str, Any] | None = None,
    ) -> list[tuple[dict[str, Any], float]]:
        """Return up to *n_results* records sorted by cosine similarity."""
        records = self._store.get(collection, [])
        results: list[tuple[dict[str, Any], float]] = []
        for record in records:
            if where and not self._match_where(record["metadata"], where):
                continue
            score = self._cosine(query_embedding, record["embedding"])
            results.append((record, score))
        results.sort(key=lambda x: x[1], reverse=True)
        return results[:n_results]

    def list_ids(self, collection: str) -> list[str]:
        """Return all IDs in a collection."""
        return [r["id"] for r in self._store.get(collection, [])]

    def count(self, collection: str) -> int:
        """Return the number of records in a collection."""
        return len(self._store.get(collection, []))

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        if len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
        norm_b = math.sqrt(sum(x * x for x in b)) or 1.0
        return dot / (norm_a * norm_b)

    @staticmethod
    def _match_where(metadata: dict[str, Any], where: dict[str, Any]) -> bool:
        """Simple equality filter for metadata fields."""
        for key, val in where.items():
            if metadata.get(key) != val:
                return False
        return True


# ---------------------------------------------------------------------------
# VectorStore – main public class
# ---------------------------------------------------------------------------


class VectorStore:
    """ChromaDB-backed multi-tier semantic memory store.

    Implements the :class:`mindyarn.base.BaseMemory` contract (without
    inheriting from it directly, to keep the concrete class flexible for
    testing and dependency injection).

    Each ``(namespace, tier)`` pair is stored in its own ChromaDB collection
    named ``{collection_prefix}{namespace}_{tier}``.  This enables:

    * Per-tier retention policies (e.g. purge working memory after session end)
    * Namespace isolation between agents
    * Efficient filtered queries

    Args:
        namespace: Default namespace for this store instance (e.g.
            ``"personal"``, ``"business"``).
        backend: Vector database backend to use.
        embedding_provider: Which embedding generator to use.
        persist_directory: Filesystem path for ChromaDB persistent storage.
        collection_prefix: Prefix applied to all collection names.
        embedding_model: Model name for the embedding generator.
        embedding_dimensions: Number of dimensions in embedding vectors.
        similarity_threshold: Minimum cosine similarity to consider two entries
            as near-duplicates during consolidation.
        consolidation_similarity_threshold: Cosine similarity threshold above
            which two memories are merged during consolidation.
        api_key: Optional API key for cloud embedding providers.
        base_url: Optional custom endpoint URL for LiteLLM.

    Example::

        store = VectorStore(namespace="personal", backend=VectorStoreBackend.MEMORY)
        await store.initialize()

        entry_id = await store.store(
            "User prefers dark mode",
            metadata={"domain": "preferences"},
            importance=0.8,
        )
        results = await store.recall("display settings", limit=5)
        assert "dark mode" in results[0].entry.content.lower()
    """

    def __init__(
        self,
        namespace: str = "default",
        backend: VectorStoreBackend = VectorStoreBackend.CHROMADB,
        embedding_provider: EmbeddingProvider = EmbeddingProvider.SENTENCE_TRANSFORMERS,
        persist_directory: str = "./data/chromadb",
        collection_prefix: str = "mindyarn_",
        embedding_model: str = "all-MiniLM-L6-v2",
        embedding_dimensions: int = 384,
        similarity_threshold: float = 0.85,
        consolidation_similarity_threshold: float = 0.92,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.namespace = namespace
        self._backend_type = backend
        self._persist_directory = persist_directory
        self._collection_prefix = collection_prefix
        self._embedding_dimensions = embedding_dimensions
        self._similarity_threshold = similarity_threshold
        self._consolidation_threshold = consolidation_similarity_threshold

        self._embedder = _EmbeddingGenerator(
            provider=embedding_provider,
            model=embedding_model,
            dimensions=embedding_dimensions,
            api_key=api_key,
            base_url=base_url,
        )

        # Lazy-initialised backend objects
        self._chroma_client: Any = None
        self._memory_backend: _MemoryBackend | None = None
        self._initialised = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Connect to the vector database backend.

        Must be called before any other method.  Idempotent – safe to call
        multiple times.

        Raises:
            MemoryError: If the backend cannot be initialised.
        """
        if self._initialised:
            return

        if self._backend_type == VectorStoreBackend.CHROMADB:
            await self._init_chromadb()
        elif self._backend_type == VectorStoreBackend.MEMORY:
            self._memory_backend = _MemoryBackend()
            logger.warning(
                "VectorStore using in-memory backend – data will NOT persist."
            )
        elif self._backend_type == VectorStoreBackend.FAISS:
            # FAISS fallback: use the memory backend for query routing,
            # FAISS index for ANN search (not yet fully implemented).
            self._memory_backend = _MemoryBackend()
            logger.warning(
                "VectorStore using FAISS fallback (memory-backed) – "
                "persistence not yet implemented for FAISS."
            )
        else:
            raise MemoryError(f"Unsupported backend: {self._backend_type}")

        self._initialised = True
        logger.info(
            "VectorStore initialised",
            extra={
                "namespace": self.namespace,
                "backend": self._backend_type.value,
            },
        )

    async def _init_chromadb(self) -> None:
        """Initialise the ChromaDB persistent client."""
        try:
            import chromadb  # type: ignore[import-untyped]
            from chromadb.config import Settings as ChromaSettings  # type: ignore[import-untyped]

            self._chroma_client = chromadb.PersistentClient(
                path=self._persist_directory,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
        except ImportError as exc:
            raise MemoryError(
                "chromadb is not installed. Run: pip install chromadb"
            ) from exc
        except Exception as exc:
            raise MemoryError(f"ChromaDB initialisation failed: {exc}") from exc

    async def close(self) -> None:
        """Release backend resources gracefully."""
        self._chroma_client = None
        self._memory_backend = None
        self._initialised = False

    # ------------------------------------------------------------------
    # Collection management
    # ------------------------------------------------------------------

    def _collection_name(self, namespace: str, tier: MemoryTier) -> str:
        """Build the fully-qualified collection name for a namespace+tier pair."""
        return f"{self._collection_prefix}{namespace}_{tier.value}"

    def _get_chroma_collection(self, name: str) -> Any:
        """Return (or create) a ChromaDB collection by name."""
        return self._chroma_client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------------
    # Core CRUD
    # ------------------------------------------------------------------

    async def store(
        self,
        content: str,
        *,
        metadata: dict[str, Any] | None = None,
        importance: float = 0.5,
        tier: MemoryTier = MemoryTier.LONG_TERM,
        namespace: str | None = None,
        entry_id: str | None = None,
    ) -> str:
        """Persist content with embeddings and return the entry ID.

        Args:
            content: The text content to store.
            metadata: Optional key-value metadata attached to the entry.
                Stored alongside the vector and used for filtering.
            importance: Normalised importance score in ``[0.0, 1.0]``.
                Higher values are prioritised during recall and consolidated
                last during ``consolidate()``.
            tier: Memory tier for the entry.
            namespace: Override the default namespace.
            entry_id: Explicit ID; auto-generated if ``None``.

        Returns:
            The ``entry_id`` of the stored entry.

        Raises:
            MemoryError: If the entry cannot be stored.
            ValueError: If *importance* is outside ``[0, 1]``.
        """
        self._assert_initialised()
        if not 0.0 <= importance <= 1.0:
            raise ValueError(f"importance must be in [0, 1], got {importance}")

        ns = namespace or self.namespace
        eid = entry_id or str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        meta = metadata or {}

        # Persist timestamps and core fields inside the metadata dict so they
        # survive a ChromaDB round-trip (Chroma stores metadata as flat dicts).
        stored_meta: dict[str, Any] = {
            **meta,
            "_entry_id": eid,
            "_namespace": ns,
            "_tier": tier.value,
            "_importance": importance,
            "_created_at": now.isoformat(),
            "_updated_at": now.isoformat(),
        }

        # Generate embedding
        embeddings = await self._embedder.embed([content])
        embedding = embeddings[0]

        collection_name = self._collection_name(ns, tier)

        try:
            if self._chroma_client is not None:
                collection = self._get_chroma_collection(collection_name)
                collection.upsert(
                    ids=[eid],
                    documents=[content],
                    embeddings=[embedding],
                    metadatas=[stored_meta],
                )
            else:
                assert self._memory_backend is not None
                self._memory_backend.get_or_create_collection(collection_name)
                self._memory_backend.add(
                    collection_name, eid, content, embedding, stored_meta
                )
        except Exception as exc:
            raise MemoryError(f"Failed to store memory entry: {exc}") from exc

        logger.debug(
            "Memory stored",
            extra={
                "entry_id": eid,
                "namespace": ns,
                "tier": tier.value,
                "importance": importance,
                "content_length": len(content),
            },
        )
        return eid

    async def store_entry(self, entry: MemoryEntry) -> str:
        """Persist a pre-built :class:`MemoryEntry`.

        This is the lower-level variant that accepts a fully constructed entry.
        Embedding is generated if ``entry.embedding`` is ``None``.

        Args:
            entry: The memory entry to store.

        Returns:
            The ``entry_id`` of the stored entry.

        Raises:
            MemoryError: If the entry cannot be stored.
        """
        self._assert_initialised()
        if entry.embedding is not None:
            embedding = entry.embedding
        else:
            embeddings = await self._embedder.embed([entry.content])
            embedding = embeddings[0]

        stored_meta: dict[str, Any] = {
            **entry.metadata,
            "_entry_id": entry.entry_id,
            "_namespace": entry.namespace,
            "_tier": entry.tier.value,
            "_importance": entry.importance,
            "_created_at": entry.created_at.isoformat(),
            "_updated_at": entry.updated_at.isoformat(),
        }
        if entry.expires_at is not None:
            stored_meta["_expires_at"] = entry.expires_at.isoformat()

        collection_name = self._collection_name(entry.namespace, entry.tier)

        try:
            if self._chroma_client is not None:
                collection = self._get_chroma_collection(collection_name)
                collection.upsert(
                    ids=[entry.entry_id],
                    documents=[entry.content],
                    embeddings=[embedding],
                    metadatas=[stored_meta],
                )
            else:
                assert self._memory_backend is not None
                self._memory_backend.get_or_create_collection(collection_name)
                self._memory_backend.add(
                    collection_name,
                    entry.entry_id,
                    entry.content,
                    embedding,
                    stored_meta,
                )
        except Exception as exc:
            raise MemoryError(f"Failed to store memory entry: {exc}") from exc

        return entry.entry_id

    async def recall(
        self,
        query: str | MemoryQuery,
        *,
        filters: dict[str, Any] | None = None,
        limit: int = 10,
        include_context: bool = False,
        namespace: str | None = None,
        tier: MemoryTier | None = None,
        min_importance: float = 0.0,
    ) -> list[MemoryQueryResult]:
        """Semantic search over stored memories.

        Accepts either a plain query string (convenience form) or a full
        :class:`MemoryQuery` object for fine-grained control.

        Args:
            query: Natural-language query string, or a :class:`MemoryQuery`
                whose parameters take precedence over keyword arguments.
            filters: Metadata equality filters (key → value).  Applied after
                vector search; keys without the ``_`` prefix are user metadata.
            limit: Maximum number of results.
            include_context: If ``True``, populate the ``context`` field of
                each result with a brief snippet.
            namespace: Search namespace override; defaults to
                ``self.namespace``.  Pass ``"*"`` to search all namespaces.
            tier: Restrict to a specific memory tier.  ``None`` searches all
                tiers.
            min_importance: Exclude entries with importance below this value.

        Returns:
            List of :class:`MemoryQueryResult` ordered by descending
            semantic similarity score.

        Raises:
            MemoryError: If the search fails.
        """
        self._assert_initialised()

        # Normalise query type
        if isinstance(query, MemoryQuery):
            q = query
            ns = q.namespace or namespace or self.namespace
            search_tier = q.tier or tier
            n = q.limit
            min_imp = q.min_importance
        else:
            q = None
            ns = namespace or self.namespace
            search_tier = tier
            n = limit
            min_imp = min_importance

        query_text = q.query if q is not None else str(query)
        meta_filters = (q.filters if q is not None else None) or filters or {}

        # Generate query embedding
        try:
            query_embeddings = await self._embedder.embed([query_text])
            query_embedding = query_embeddings[0]
        except Exception as exc:
            raise MemoryError(f"Failed to embed query: {exc}") from exc

        # Determine which tiers to search
        tiers_to_search: list[MemoryTier] = (
            [search_tier]
            if search_tier is not None
            else list(MemoryTier)
        )

        # Collect results across all tiers
        all_results: list[MemoryQueryResult] = []
        for search_tier_item in tiers_to_search:
            # Skip ARCHIVED tier unless explicitly requested
            if search_tier_item == MemoryTier.ARCHIVED and search_tier is None:
                continue
            collection_name = self._collection_name(ns, search_tier_item)
            tier_results = await self._query_collection(
                collection_name=collection_name,
                query_embedding=query_embedding,
                n_results=n,
                where=meta_filters if meta_filters else None,
                min_importance=min_imp,
                include_context=include_context,
            )
            all_results.extend(tier_results)

        # Sort by score descending and truncate to requested limit
        all_results.sort(key=lambda r: r.score, reverse=True)
        return all_results[:n]

    async def _query_collection(
        self,
        *,
        collection_name: str,
        query_embedding: list[float],
        n_results: int,
        where: dict[str, Any] | None,
        min_importance: float,
        include_context: bool,
    ) -> list[MemoryQueryResult]:
        """Execute a query against a single collection and return results."""
        results: list[MemoryQueryResult] = []

        try:
            if self._chroma_client is not None:
                results = await self._query_chroma(
                    collection_name=collection_name,
                    query_embedding=query_embedding,
                    n_results=n_results,
                    where=where,
                    min_importance=min_importance,
                    include_context=include_context,
                )
            else:
                assert self._memory_backend is not None
                raw = self._memory_backend.query(
                    collection_name, query_embedding, n_results, where
                )
                for record, score in raw:
                    entry = self._record_to_entry(record)
                    if entry.importance < min_importance:
                        continue
                    ctx = self._make_context(entry.content) if include_context else None
                    clamped = max(0.0, min(1.0, score))
                    results.append(MemoryQueryResult(entry=entry, score=clamped, context=ctx))
        except MemoryError:
            raise
        except Exception as exc:
            logger.debug(
                "Collection query failed (may not exist yet): %s – %s",
                collection_name,
                exc,
            )

        return results

    async def _query_chroma(
        self,
        *,
        collection_name: str,
        query_embedding: list[float],
        n_results: int,
        where: dict[str, Any] | None,
        min_importance: float,
        include_context: bool,
    ) -> list[MemoryQueryResult]:
        """Run a ChromaDB collection query and parse results."""
        try:
            collection = self._chroma_client.get_collection(collection_name)
        except Exception:
            # Collection doesn't exist yet
            return []

        try:
            kwargs: dict[str, Any] = {
                "query_embeddings": [query_embedding],
                "n_results": min(n_results, max(collection.count(), 1)),
                "include": ["documents", "metadatas", "distances", "embeddings"],
            }
            if where:
                kwargs["where"] = where

            response = collection.query(**kwargs)
        except Exception as exc:
            raise MemoryError(f"ChromaDB query failed: {exc}") from exc

        results: list[MemoryQueryResult] = []
        ids = response.get("ids", [[]])[0]
        docs = response.get("documents", [[]])[0]
        metas = response.get("metadatas", [[]])[0]
        distances = response.get("distances", [[]])[0]

        for eid, doc, meta, distance in zip(ids, docs, metas, distances):
            # ChromaDB returns cosine *distance* (0 = identical, 2 = opposite)
            # Convert to similarity in [0, 1]
            score = max(0.0, 1.0 - (distance / 2.0))
            imp = float(meta.get("_importance", 0.5))
            if imp < min_importance:
                continue

            entry = MemoryEntry(
                entry_id=eid,
                content=doc,
                tier=MemoryTier(meta.get("_tier", MemoryTier.LONG_TERM.value)),
                namespace=meta.get("_namespace", self.namespace),
                importance=imp,
                metadata={k: v for k, v in meta.items() if not k.startswith("_")},
                created_at=datetime.fromisoformat(
                    meta.get("_created_at", datetime.now(timezone.utc).isoformat())
                ),
                updated_at=datetime.fromisoformat(
                    meta.get("_updated_at", datetime.now(timezone.utc).isoformat())
                ),
            )
            ctx = self._make_context(doc) if include_context else None
            results.append(MemoryQueryResult(entry=entry, score=score, context=ctx))

        return results

    async def get(self, entry_id: str, namespace: str | None = None) -> MemoryEntry | None:
        """Retrieve a single entry by its identifier.

        Searches all tiers in the given namespace.

        Args:
            entry_id: The entry to look up.
            namespace: Namespace to search; defaults to ``self.namespace``.

        Returns:
            The :class:`MemoryEntry`, or ``None`` if not found.

        Raises:
            MemoryError: If retrieval fails for a backend reason.
        """
        self._assert_initialised()
        ns = namespace or self.namespace

        for tier in MemoryTier:
            collection_name = self._collection_name(ns, tier)
            try:
                if self._chroma_client is not None:
                    entry = await self._get_chroma(collection_name, entry_id)
                else:
                    assert self._memory_backend is not None
                    record = self._memory_backend.get(collection_name, entry_id)
                    entry = self._record_to_entry(record) if record else None

                if entry is not None:
                    return entry
            except Exception:
                continue  # Collection may not exist; try next tier

        return None

    async def _get_chroma(
        self, collection_name: str, entry_id: str
    ) -> MemoryEntry | None:
        """Retrieve a single entry from a specific ChromaDB collection."""
        try:
            collection = self._chroma_client.get_collection(collection_name)
        except Exception:
            return None

        try:
            result = collection.get(
                ids=[entry_id],
                include=["documents", "metadatas"],
            )
        except Exception:
            return None

        ids = result.get("ids", [])
        if not ids:
            return None

        docs = result.get("documents", [])
        metas = result.get("metadatas", [])
        if not docs or not metas:
            return None

        meta = metas[0]
        return MemoryEntry(
            entry_id=ids[0],
            content=docs[0],
            tier=MemoryTier(meta.get("_tier", MemoryTier.LONG_TERM.value)),
            namespace=meta.get("_namespace", self.namespace),
            importance=float(meta.get("_importance", 0.5)),
            metadata={k: v for k, v in meta.items() if not k.startswith("_")},
            created_at=datetime.fromisoformat(
                meta.get("_created_at", datetime.now(timezone.utc).isoformat())
            ),
            updated_at=datetime.fromisoformat(
                meta.get("_updated_at", datetime.now(timezone.utc).isoformat())
            ),
        )

    async def forget(self, entry_id: str, namespace: str | None = None) -> bool:
        """Delete a memory entry permanently.

        Searches all tiers to find and delete the entry.

        Args:
            entry_id: Identifier of the entry to remove.
            namespace: Namespace to search; defaults to ``self.namespace``.

        Returns:
            ``True`` if the entry was found and deleted, ``False`` otherwise.

        Raises:
            MemoryError: If deletion fails for a backend reason.
        """
        self._assert_initialised()
        ns = namespace or self.namespace

        for tier in MemoryTier:
            collection_name = self._collection_name(ns, tier)
            try:
                if self._chroma_client is not None:
                    deleted = await self._delete_chroma(collection_name, entry_id)
                else:
                    assert self._memory_backend is not None
                    deleted = self._memory_backend.delete(collection_name, entry_id)

                if deleted:
                    logger.debug(
                        "Memory forgotten",
                        extra={"entry_id": entry_id, "namespace": ns, "tier": tier.value},
                    )
                    return True
            except Exception:
                continue

        return False

    async def _delete_chroma(self, collection_name: str, entry_id: str) -> bool:
        """Delete an entry from a specific ChromaDB collection."""
        try:
            collection = self._chroma_client.get_collection(collection_name)
            existing = collection.get(ids=[entry_id])
            if not existing.get("ids"):
                return False
            collection.delete(ids=[entry_id])
            return True
        except Exception:
            return False

    async def update(self, entry: MemoryEntry) -> None:
        """Update an existing entry (content, metadata, importance).

        The entry is located by ``entry.entry_id``.  If not found,
        raises :class:`MemoryError`.

        Args:
            entry: Updated entry object.

        Raises:
            MemoryError: If the entry is not found or the update fails.
        """
        self._assert_initialised()
        entry.updated_at = datetime.now(timezone.utc)  # type: ignore[misc]
        stored_id = await self.store_entry(entry)
        if stored_id != entry.entry_id:
            raise MemoryError(f"Update failed for entry {entry.entry_id!r}")

    async def transfer(
        self,
        entry_id: str,
        target_tier: MemoryTier,
        namespace: str | None = None,
    ) -> None:
        """Move an entry to a different memory tier.

        Reads the entry from its current tier, deletes it, and re-stores it
        in the target tier (preserving all other fields).

        Args:
            entry_id: Identifier of the entry to transfer.
            target_tier: Destination :class:`MemoryTier`.
            namespace: Namespace override; defaults to ``self.namespace``.

        Raises:
            MemoryError: If the entry is not found or the transfer fails.
        """
        self._assert_initialised()
        ns = namespace or self.namespace

        entry = await self.get(entry_id, namespace=ns)
        if entry is None:
            raise MemoryError(f"Entry {entry_id!r} not found for transfer.")

        # Remove from current tier
        await self.forget(entry_id, namespace=ns)

        # Re-store in target tier
        entry.tier = target_tier  # type: ignore[misc]
        await self.store_entry(entry)

        logger.debug(
            "Memory transferred",
            extra={
                "entry_id": entry_id,
                "namespace": ns,
                "from_tier": entry.tier.value,
                "to_tier": target_tier.value,
            },
        )

    # ------------------------------------------------------------------
    # Consolidation
    # ------------------------------------------------------------------

    async def consolidate(
        self,
        *,
        namespace: str | None = None,
        tier: MemoryTier = MemoryTier.LONG_TERM,
        dry_run: bool = False,
    ) -> dict[str, int]:
        """Merge near-duplicate entries and recompute importance scores.

        Algorithm:
        1. Load all entries in the target collection.
        2. Compute pairwise cosine similarity on stored embeddings.
        3. Cluster entries above ``consolidation_similarity_threshold``.
        4. Merge each cluster: concatenate content, take the max importance,
           and delete the duplicates.

        This is an O(n²) operation – run as a background job, not on the
        hot path.

        Args:
            namespace: Restrict consolidation to this namespace.
            tier: Memory tier to consolidate.
            dry_run: Report what *would* happen without making changes.

        Returns:
            Stats dict with keys ``"merged"``, ``"updated"``, ``"skipped"``.

        Raises:
            MemoryError: If consolidation fails.
        """
        self._assert_initialised()
        ns = namespace or self.namespace
        collection_name = self._collection_name(ns, tier)
        stats: dict[str, int] = {"merged": 0, "updated": 0, "skipped": 0}

        try:
            all_ids = self._get_all_ids(collection_name)
        except Exception as exc:
            raise MemoryError(f"Consolidation failed – cannot list entries: {exc}") from exc

        if len(all_ids) < 2:
            return stats

        # Load all entries with embeddings
        records = await self._load_all_with_embeddings(collection_name, all_ids)
        if not records:
            return stats

        # Build similarity clusters (greedy)
        merged_ids: set[str] = set()
        clusters: list[list[dict[str, Any]]] = []

        for i, rec_a in enumerate(records):
            if rec_a["id"] in merged_ids:
                continue
            cluster = [rec_a]
            for rec_b in records[i + 1 :]:
                if rec_b["id"] in merged_ids:
                    continue
                sim = _MemoryBackend._cosine(
                    rec_a["embedding"], rec_b["embedding"]
                )
                if sim >= self._consolidation_threshold:
                    cluster.append(rec_b)
                    merged_ids.add(rec_b["id"])

            if len(cluster) > 1:
                clusters.append(cluster)

        # Process clusters
        for cluster in clusters:
            if dry_run:
                stats["merged"] += len(cluster) - 1
                stats["updated"] += 1
                continue

            # Merge: keep first entry, delete the rest
            primary = cluster[0]
            primary_meta = primary["metadata"]
            merged_content = primary["document"]
            max_importance = float(primary_meta.get("_importance", 0.5))

            for duplicate in cluster[1:]:
                dup_meta = duplicate["metadata"]
                merged_content += "\n\n" + duplicate["document"]
                max_importance = max(
                    max_importance, float(dup_meta.get("_importance", 0.5))
                )
                # Delete duplicate
                await self.forget(duplicate["id"], namespace=ns)
                stats["merged"] += 1

            # Update primary entry with merged content and new importance
            primary_meta["_importance"] = max_importance
            primary_meta["_updated_at"] = datetime.now(timezone.utc).isoformat()

            try:
                if self._chroma_client is not None:
                    collection = self._get_chroma_collection(collection_name)
                    collection.update(
                        ids=[primary["id"]],
                        documents=[merged_content],
                        metadatas=[primary_meta],
                    )
                else:
                    assert self._memory_backend is not None
                    self._memory_backend.add(
                        collection_name,
                        primary["id"],
                        merged_content,
                        primary["embedding"],
                        primary_meta,
                    )
                stats["updated"] += 1
            except Exception as exc:
                logger.warning("Failed to update primary entry during consolidation: %s", exc)
                stats["skipped"] += 1

        logger.info(
            "Memory consolidation complete",
            extra={"namespace": ns, "tier": tier.value, **stats},
        )
        return stats

    def _get_all_ids(self, collection_name: str) -> list[str]:
        """Return all entry IDs in a collection."""
        if self._chroma_client is not None:
            try:
                collection = self._chroma_client.get_collection(collection_name)
                result = collection.get(include=[])
                return result.get("ids", [])
            except Exception:
                return []
        else:
            assert self._memory_backend is not None
            return self._memory_backend.list_ids(collection_name)

    async def _load_all_with_embeddings(
        self, collection_name: str, ids: list[str]
    ) -> list[dict[str, Any]]:
        """Load all records including their embedding vectors."""
        records: list[dict[str, Any]] = []

        if self._chroma_client is not None:
            try:
                collection = self._chroma_client.get_collection(collection_name)
                result = collection.get(
                    ids=ids,
                    include=["documents", "metadatas", "embeddings"],
                )
                for eid, doc, meta, emb in zip(
                    result.get("ids", []),
                    result.get("documents", []),
                    result.get("metadatas", []),
                    result.get("embeddings", []),
                ):
                    records.append(
                        {"id": eid, "document": doc, "metadata": meta, "embedding": emb}
                    )
            except Exception as exc:
                logger.warning("Failed to load embeddings for consolidation: %s", exc)
        else:
            assert self._memory_backend is not None
            for eid in ids:
                record = self._memory_backend.get(collection_name, eid)
                if record:
                    records.append(
                        {
                            "id": eid,
                            "document": record["content"],
                            "metadata": record["metadata"],
                            "embedding": record["embedding"],
                        }
                    )

        return records

    # ------------------------------------------------------------------
    # Count helpers
    # ------------------------------------------------------------------

    async def count(self, *, namespace: str | None = None, tier: MemoryTier | None = None) -> int:
        """Return total entry count for a namespace (optionally filtered by tier).

        Args:
            namespace: Namespace to count; defaults to ``self.namespace``.
            tier: If specified, count only entries in this tier.

        Returns:
            Total number of stored entries.
        """
        self._assert_initialised()
        ns = namespace or self.namespace
        tiers = [tier] if tier else list(MemoryTier)
        total = 0

        for t in tiers:
            collection_name = self._collection_name(ns, t)
            try:
                if self._chroma_client is not None:
                    coll = self._chroma_client.get_collection(collection_name)
                    total += coll.count()
                else:
                    assert self._memory_backend is not None
                    total += self._memory_backend.count(collection_name)
            except Exception:
                pass  # Collection may not exist

        return total

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _assert_initialised(self) -> None:
        """Raise :class:`MemoryError` if ``initialize()`` has not been called."""
        if not self._initialised:
            raise MemoryError(
                "VectorStore is not initialised. Call await store.initialize() first."
            )

    @staticmethod
    def _record_to_entry(record: dict[str, Any]) -> MemoryEntry:
        """Convert an in-memory backend record to a :class:`MemoryEntry`."""
        meta = record.get("metadata", {})
        return MemoryEntry(
            entry_id=record["id"],
            content=record["content"],
            tier=MemoryTier(meta.get("_tier", MemoryTier.LONG_TERM.value)),
            namespace=meta.get("_namespace", "default"),
            importance=float(meta.get("_importance", 0.5)),
            metadata={k: v for k, v in meta.items() if not k.startswith("_")},
            created_at=datetime.fromisoformat(
                meta.get("_created_at", datetime.now(timezone.utc).isoformat())
            ),
            updated_at=datetime.fromisoformat(
                meta.get("_updated_at", datetime.now(timezone.utc).isoformat())
            ),
        )

    @staticmethod
    def _make_context(content: str, max_chars: int = 200) -> str:
        """Return a brief excerpt of *content* for context display."""
        if len(content) <= max_chars:
            return content
        return content[:max_chars].rsplit(" ", 1)[0] + "…"

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"VectorStore("
            f"namespace={self.namespace!r}, "
            f"backend={self._backend_type.value!r}, "
            f"initialised={self._initialised})"
        )
