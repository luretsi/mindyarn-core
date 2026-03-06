"""Memory API endpoints — store, search, retrieve, and delete agent memory.

Implements TODO-1: Wire Memory System to API Endpoints (Phase 1.1).

All endpoints require a valid JWT bearer token.  The authenticated user's
customer ID (``token.cid``) is used as the VectorStore namespace, providing
strict per-customer data isolation.

Endpoints
---------
``POST   /api/v1/memory``          – Store a new memory entry (201 Created)
``POST   /api/v1/memory/search``   – Semantic similarity search (200 OK)
``GET    /api/v1/memory/{id}``     – Retrieve a single entry by ID (200 OK)
``DELETE /api/v1/memory/{id}``     – Delete a memory entry (204 No Content)
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.middleware.auth import TokenPayload
from api.v1.dependencies import get_current_user, get_vector_store
from mindyarn.base import MemoryError
from mindyarn.memory.vector_store import VectorStore

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class MemoryStoreRequest(BaseModel):
    """Request body for storing a new memory entry."""

    content: str = Field(..., min_length=1, max_length=65_536, description="Text content to store")
    domain: str = Field("general", description="Memory domain / tag (stored as metadata)")
    metadata: dict[str, str] = Field(
        default_factory=dict,
        description="Arbitrary key-value metadata attached to the entry",
    )
    importance: float = Field(
        0.5,
        ge=0.0,
        le=1.0,
        description="Normalised importance score in [0, 1]",
    )


class MemoryStoreResponse(BaseModel):
    """Response returned after successfully storing a memory entry."""

    id: str = Field(..., description="Unique identifier of the stored entry")
    namespace: str = Field(..., description="Namespace (customer ID) the entry was stored under")


class MemorySearchRequest(BaseModel):
    """Request body for a semantic memory search."""

    query: str = Field(..., min_length=1, description="Natural-language search query")
    domain: str | None = Field(None, description="Restrict results to this domain (optional)")
    limit: int = Field(10, ge=1, le=100, description="Maximum number of results to return")
    min_importance: float = Field(
        0.0,
        ge=0.0,
        le=1.0,
        description="Exclude entries with importance below this threshold",
    )


class MemoryEntryResponse(BaseModel):
    """A single memory entry returned by the API."""

    id: str
    content: str
    domain: str
    namespace: str
    importance: float
    relevance_score: float = Field(0.0, description="Semantic similarity score (search results only)")
    created_at: str
    updated_at: str
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _entry_to_response(
    entry: Any,  # mindyarn.base.MemoryEntry
    score: float = 0.0,
) -> MemoryEntryResponse:
    """Convert a :class:`~mindyarn.base.MemoryEntry` to the API response model."""
    return MemoryEntryResponse(
        id=entry.entry_id,
        content=entry.content,
        domain=entry.metadata.get("domain", "general"),
        namespace=entry.namespace,
        importance=entry.importance,
        relevance_score=score,
        created_at=entry.created_at.isoformat(),
        updated_at=entry.updated_at.isoformat(),
        metadata=entry.metadata,
    )


# ---------------------------------------------------------------------------
# Endpoint: POST /api/v1/memory
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=MemoryStoreResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Store a new memory entry",
    description=(
        "Persist content in the caller's memory namespace.  "
        "An embedding is generated automatically and the entry is stored in the "
        "LONG_TERM tier by default."
    ),
)
async def store_memory(
    request: MemoryStoreRequest,
    user: Annotated[TokenPayload, Depends(get_current_user)],
    store: Annotated[VectorStore, Depends(get_vector_store)],
) -> MemoryStoreResponse:
    """Store information in the agent's memory system."""
    # Merge the domain into metadata so it survives a round-trip via ChromaDB
    metadata: dict[str, Any] = {**request.metadata, "domain": request.domain}

    try:
        entry_id = await store.store(
            request.content,
            metadata=metadata,
            importance=request.importance,
        )
    except ValueError as exc:
        logger.warning(
            "Invalid importance value: %s", exc, extra={"user": user.sub, "importance": request.importance}
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except MemoryError as exc:
        logger.error("Failed to store memory entry: %s", exc, extra={"user": user.sub})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store memory entry: {exc}",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error storing memory entry", extra={"user": user.sub})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while storing the memory entry.",
        ) from exc

    logger.info(
        "Memory entry stored",
        extra={"entry_id": entry_id, "user": user.sub, "namespace": user.cid},
    )
    return MemoryStoreResponse(id=entry_id, namespace=user.cid)


# ---------------------------------------------------------------------------
# Endpoint: POST /api/v1/memory/search
# ---------------------------------------------------------------------------


@router.post(
    "/search",
    response_model=list[MemoryEntryResponse],
    status_code=status.HTTP_200_OK,
    summary="Semantic memory search",
    description=(
        "Search the caller's memory namespace using semantic similarity.  "
        "Results are ordered by descending relevance score."
    ),
)
async def search_memory(
    request: MemorySearchRequest,
    user: Annotated[TokenPayload, Depends(get_current_user)],
    store: Annotated[VectorStore, Depends(get_vector_store)],
) -> list[MemoryEntryResponse]:
    """Search memory using semantic similarity."""
    filters: dict[str, Any] = {}
    if request.domain is not None:
        filters["domain"] = request.domain

    try:
        results = await store.recall(
            request.query,
            limit=request.limit,
            filters=filters if filters else None,
            min_importance=request.min_importance,
        )
    except MemoryError as exc:
        logger.error("Memory search failed: %s", exc, extra={"user": user.sub})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Memory search failed: {exc}",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error during memory search", extra={"user": user.sub})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during memory search.",
        ) from exc

    return [_entry_to_response(r.entry, score=r.score) for r in results]


# ---------------------------------------------------------------------------
# Endpoint: GET /api/v1/memory/{entry_id}
# ---------------------------------------------------------------------------


@router.get(
    "/{entry_id}",
    response_model=MemoryEntryResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a memory entry by ID",
    description="Return the full memory entry for the given identifier.",
)
async def get_memory(
    entry_id: str,
    user: Annotated[TokenPayload, Depends(get_current_user)],
    store: Annotated[VectorStore, Depends(get_vector_store)],
) -> MemoryEntryResponse:
    """Retrieve a specific memory entry by its ID."""
    try:
        entry = await store.get(entry_id)
    except MemoryError as exc:
        logger.error(
            "Failed to retrieve memory entry: %s",
            exc,
            extra={"entry_id": entry_id, "user": user.sub},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve memory entry: {exc}",
        ) from exc
    except Exception as exc:
        logger.exception(
            "Unexpected error retrieving memory entry",
            extra={"entry_id": entry_id, "user": user.sub},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while retrieving the memory entry.",
        ) from exc

    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory entry '{entry_id}' not found.",
        )

    return _entry_to_response(entry)


# ---------------------------------------------------------------------------
# Endpoint: DELETE /api/v1/memory/{entry_id}
# ---------------------------------------------------------------------------


@router.delete(
    "/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a memory entry",
    description="Permanently remove a memory entry from the caller's namespace.",
)
async def delete_memory(
    entry_id: str,
    user: Annotated[TokenPayload, Depends(get_current_user)],
    store: Annotated[VectorStore, Depends(get_vector_store)],
) -> None:
    """Delete a memory entry by its ID."""
    try:
        deleted = await store.forget(entry_id)
    except MemoryError as exc:
        logger.error(
            "Failed to delete memory entry: %s",
            exc,
            extra={"entry_id": entry_id, "user": user.sub},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete memory entry: {exc}",
        ) from exc
    except Exception as exc:
        logger.exception(
            "Unexpected error deleting memory entry",
            extra={"entry_id": entry_id, "user": user.sub},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while deleting the memory entry.",
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory entry '{entry_id}' not found.",
        )
