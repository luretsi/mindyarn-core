"""Shared API response schemas.

All API responses use one of the envelopes defined here so that clients have a
consistent structure to parse regardless of which endpoint they call.

Envelope shapes
---------------
``SuccessResponse[T]``
    Wraps a single data payload.  Used for ``GET /resource/{id}``, ``POST``,
    ``PATCH``, and ``PUT`` responses.

``PaginatedResponse[T]``
    Wraps a list payload with cursor-based pagination metadata.

``ErrorResponse``
    Returned for all ``4xx`` and ``5xx`` responses (FastAPI exception handlers
    are configured in :mod:`api.main`).

``HealthResponse``
    Specific schema for ``/health`` and ``/ready`` probes.

Usage::

    from api.schemas import SuccessResponse, ErrorResponse

    @router.get("/{item_id}", response_model=SuccessResponse[ItemOut])
    async def get_item(item_id: str) -> SuccessResponse[ItemOut]:
        item = await _fetch(item_id)
        return SuccessResponse(data=item)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Generic, TypeVar

try:
    from pydantic import BaseModel, Field

    _PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover
    _PYDANTIC_AVAILABLE = False

T = TypeVar("T")


if _PYDANTIC_AVAILABLE:

    # -------------------------------------------------------------------------
    # Generic success envelope
    # -------------------------------------------------------------------------

    class SuccessResponse(BaseModel, Generic[T]):
        """Standard success response envelope.

        Attributes:
            data: The primary response payload.
            meta: Optional free-form metadata (e.g. server timings).
        """

        data: T
        meta: dict[str, object] = Field(default_factory=dict)

    # -------------------------------------------------------------------------
    # Paginated list envelope
    # -------------------------------------------------------------------------

    class PaginationMeta(BaseModel):
        """Pagination cursor metadata.

        Attributes:
            total: Total number of records matching the query (if known).
            limit: Maximum number of items returned per page.
            next_cursor: Opaque cursor to fetch the next page.  ``None`` when
                the caller is on the last page.
            prev_cursor: Opaque cursor to fetch the previous page.  ``None`` on
                the first page.
        """

        total: int | None = None
        limit: int
        next_cursor: str | None = None
        prev_cursor: str | None = None

    class PaginatedResponse(BaseModel, Generic[T]):
        """Paginated list response envelope.

        Attributes:
            data: The current page of items.
            pagination: Cursor-based pagination metadata.
            meta: Optional free-form metadata.
        """

        data: list[T]
        pagination: PaginationMeta
        meta: dict[str, object] = Field(default_factory=dict)

    # -------------------------------------------------------------------------
    # Error envelope
    # -------------------------------------------------------------------------

    class ErrorDetail(BaseModel):
        """Single validation or domain error detail.

        Attributes:
            field: JSON path to the offending field (e.g. ``"body.message"``).
                ``None`` for non-field errors.
            code: Machine-readable error code (e.g. ``"required"``,
                ``"invalid_uuid"``).
            message: Human-readable error description.
        """

        field: str | None = None
        code: str
        message: str

    class ErrorResponse(BaseModel):
        """Standard error response envelope.

        Attributes:
            error: Top-level error category (e.g. ``"validation_error"``,
                ``"not_found"``, ``"unauthorized"``).
            detail: Human-readable explanation for humans/logs.
            errors: Structured list of individual errors (useful for form
                validation feedback in clients).
            request_id: Echoed ``X-Request-ID`` for support correlation.
            timestamp: ISO-8601 UTC timestamp of when the error occurred.
        """

        error: str
        detail: str
        errors: list[ErrorDetail] = Field(default_factory=list)
        request_id: str | None = None
        timestamp: str = Field(
            default_factory=lambda: datetime.now(tz=timezone.utc).isoformat()
        )

    # -------------------------------------------------------------------------
    # Health / readiness probe response
    # -------------------------------------------------------------------------

    class DependencyStatus(BaseModel):
        """Health status of a single external dependency.

        Attributes:
            name: Dependency name (e.g. ``"postgres"``, ``"redis"``).
            status: ``"healthy"`` | ``"degraded"`` | ``"unhealthy"``.
            latency_ms: Last measured round-trip latency in milliseconds.
            detail: Optional extra context (e.g. version string, error message).
        """

        name: str
        status: str  # healthy | degraded | unhealthy
        latency_ms: float | None = None
        detail: str | None = None

    class HealthResponse(BaseModel):
        """Response schema for ``/health`` and ``/ready`` endpoints.

        Attributes:
            status: Overall status: ``"healthy"`` | ``"degraded"`` | ``"unhealthy"``.
            service: Service name.
            version: Application version string.
            environment: Deployment environment (``"development"`` etc.).
            dependencies: Per-dependency health checks (populated by ``/ready``).
            uptime_seconds: Seconds since process start (if tracked).
        """

        status: str
        service: str = "mindyarn-api"
        version: str
        environment: str
        dependencies: list[DependencyStatus] = Field(default_factory=list)
        uptime_seconds: float | None = None

    # -------------------------------------------------------------------------
    # Common ID / timestamp schema mixin
    # -------------------------------------------------------------------------

    class ResourceBase(BaseModel):
        """Mixin for resource schemas that carry an ID and timestamps.

        Attributes:
            id: UUID-formatted resource identifier.
            created_at: ISO-8601 UTC creation timestamp.
            updated_at: ISO-8601 UTC last-update timestamp.
        """

        id: str
        created_at: datetime
        updated_at: datetime

    __all__ = [
        "SuccessResponse",
        "PaginationMeta",
        "PaginatedResponse",
        "ErrorDetail",
        "ErrorResponse",
        "DependencyStatus",
        "HealthResponse",
        "ResourceBase",
    ]

else:  # pragma: no cover
    # Graceful degradation when pydantic is not installed
    class SuccessResponse:  # type: ignore[no-redef]
        pass

    class PaginatedResponse:  # type: ignore[no-redef]
        pass

    class ErrorResponse:  # type: ignore[no-redef]
        pass

    class HealthResponse:  # type: ignore[no-redef]
        pass

    class ResourceBase:  # type: ignore[no-redef]
        pass
