"""FastAPI dependency providers for API v1.

Centralised dependency injection for shared resources such as the VectorStore.
Each provider is an async generator so that FastAPI manages the lifecycle
(initialise on first use, close on request teardown).

Usage in an endpoint::

    from fastapi import Depends
    from api.v1.dependencies import get_vector_store, get_current_user
    from api.middleware.auth import TokenPayload
    from mindyarn.memory.vector_store import VectorStore

    @router.get("/example")
    async def example(
        user: TokenPayload = Depends(get_current_user),
        store: VectorStore = Depends(get_vector_store),
    ) -> dict:
        ...
"""

from __future__ import annotations

from typing import Any, AsyncGenerator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import TokenPayload
from mindyarn.db import get_db as _get_db
from mindyarn.db import init_db
from mindyarn.memory.vector_store import EmbeddingProvider, VectorStore, VectorStoreBackend

# ---------------------------------------------------------------------------
# Authentication dependency
# ---------------------------------------------------------------------------


def get_current_user(request: Request) -> TokenPayload:
    """Extract and return the authenticated user's token payload.

    The :class:`~api.middleware.auth.AuthMiddleware` attaches the decoded JWT
    to ``request.state.token_payload`` before any endpoint is called.  This
    dependency surfaces that payload as a typed object.

    Args:
        request: The incoming HTTP request (injected by FastAPI).

    Returns:
        The decoded :class:`~api.middleware.auth.TokenPayload`.

    Raises:
        HTTPException: 401 if the token payload is absent (should not occur
            when ``AuthMiddleware`` is active, but guards against mis-wiring).
    """
    payload: TokenPayload | None = getattr(request.state, "token_payload", None)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a database session, initialising the DB lazily if needed."""
    try:
        async with _get_db() as session:
            yield session
            return
    except RuntimeError as exc:
        if "initialised" not in str(exc):
            raise

    await init_db()
    async with _get_db() as session:
        yield session


# ---------------------------------------------------------------------------
# VectorStore dependency
# ---------------------------------------------------------------------------


async def get_vector_store(
    user: TokenPayload = Depends(get_current_user),
) -> AsyncGenerator[VectorStore, None]:
    """Provide an initialised :class:`~mindyarn.memory.vector_store.VectorStore`.

    The store is scoped to the authenticated user's customer namespace
    (``user.cid``), ensuring per-customer data isolation.  The store is
    initialised before the endpoint runs and closed after the response is sent.

    Args:
        user: Authenticated token payload (injected by ``get_current_user``).

    Yields:
        An initialised :class:`~mindyarn.memory.vector_store.VectorStore`
        namespaced to the user's customer ID.

    Raises:
        HTTPException: 503 if the VectorStore backend cannot be initialised.
    """
    from config.settings import get_settings

    settings: Any = get_settings()
    vs_cfg = settings.vector_store

    # Select backend: use in-memory backend in testing to avoid ChromaDB I/O.
    if settings.env.value == "testing":
        backend = VectorStoreBackend.MEMORY
        embedding_provider = EmbeddingProvider.MOCK
    else:
        backend = VectorStoreBackend(vs_cfg.backend)
        embedding_provider = EmbeddingProvider.SENTENCE_TRANSFORMERS

    store = VectorStore(
        namespace=user.cid,
        backend=backend,
        embedding_provider=embedding_provider,
        persist_directory=vs_cfg.persist_directory,
        collection_prefix=vs_cfg.collection_prefix,
        embedding_model=vs_cfg.embedding_model,
        embedding_dimensions=vs_cfg.embedding_dimensions,
    )

    try:
        await store.initialize()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Memory backend unavailable: {exc}",
        ) from exc

    try:
        yield store
    finally:
        await store.close()
