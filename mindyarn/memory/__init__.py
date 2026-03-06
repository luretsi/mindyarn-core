"""mindyarn.memory – Memory & Knowledge Layer (Phase 1.1).

This package implements the multi-tiered memory architecture described in
MindYarn Specification Section 5 (F-001).  It provides three tightly
integrated subsystems:

**Vector Store** (``mindyarn.memory.vector_store``)
    ChromaDB-backed semantic storage with LiteLLM embedding generation.
    Supports all five memory operations: store, recall, consolidate, forget,
    and transfer.  FAISS can be swapped in as a fallback backend.

**Context Manager** (``mindyarn.memory.context_manager``)
    Working-memory layer that tracks per-session conversation context, manages
    the context window (token budget), and applies relevance-based pruning /
    temporal decay to keep context tight and relevant.

**Knowledge Graph** (``mindyarn.memory.knowledge_graph``)
    SQLite-persisted entity–relationship graph backed by NetworkX for
    in-memory traversal.  Supports entity extraction, relationship inference,
    and natural-language-style graph queries.

Memory tiers (from most volatile to most persistent)::

    Working Memory  ──►  Short-term Memory  ──►  Long-term Memory
    (session)            (hours / days)           (permanent)
                              │
                              ▼
                       Knowledge Graph
                       (entity relations)

Typical import pattern::

    from mindyarn.memory import VectorStore, ContextManager, KnowledgeGraph
    from mindyarn.memory import MemoryEntry, MemoryQuery, MemoryQueryResult
    from mindyarn.memory import GraphEntity, GraphRelationship

Public re-exports
-----------------
All primary symbols are re-exported here so callers only need one import path.
"""

from __future__ import annotations

from mindyarn.memory.context_manager import (
    ContextEntry,
    ContextManager,
    ContextPruningStrategy,
    PruningConfig,
    SessionContext,
)
from mindyarn.memory.knowledge_graph import (
    EntityType,
    GraphEntity,
    GraphQueryResult,
    GraphRelationship,
    KnowledgeGraph,
    RelationshipType,
)
from mindyarn.memory.vector_store import (
    EmbeddingProvider,
    VectorStore,
    VectorStoreBackend,
)

__all__ = [
    # Vector Store
    "VectorStore",
    "VectorStoreBackend",
    "EmbeddingProvider",
    # Context Manager
    "ContextManager",
    "SessionContext",
    "ContextEntry",
    "ContextPruningStrategy",
    "PruningConfig",
    # Knowledge Graph
    "KnowledgeGraph",
    "GraphEntity",
    "GraphRelationship",
    "GraphQueryResult",
    "EntityType",
    "RelationshipType",
]
