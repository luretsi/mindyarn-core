"""Tests for api.schemas response envelope models.

Covers:
- SuccessResponse[T] — single-item envelope
- PaginatedResponse[T] / PaginationMeta — list envelope with cursor metadata
- ErrorResponse / ErrorDetail — structured error envelope
- HealthResponse / DependencyStatus — health-probe schema
- ResourceBase — common ID + timestamp mixin
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest


# ---------------------------------------------------------------------------
# Import guard — all tests in this file require pydantic
# ---------------------------------------------------------------------------


def _require_pydantic():
    try:
        import pydantic  # noqa: F401
    except ImportError:
        pytest.skip("pydantic not installed")


# ---------------------------------------------------------------------------
# SuccessResponse
# ---------------------------------------------------------------------------


class TestSuccessResponse:
    def test_import(self):
        from api.schemas import SuccessResponse  # noqa: F401

    def test_wraps_primitive(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data=42)
        assert resp.data == 42

    def test_wraps_dict(self):
        from api.schemas import SuccessResponse

        payload = {"id": "abc", "name": "test"}
        resp = SuccessResponse(data=payload)
        assert resp.data == payload

    def test_wraps_string(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data="hello")
        assert resp.data == "hello"

    def test_meta_defaults_to_empty_dict(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data="x")
        assert resp.meta == {}

    def test_meta_accepts_arbitrary_values(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data=1, meta={"server_time_ms": 12.3, "region": "us-east-1"})
        assert resp.meta["region"] == "us-east-1"

    def test_serialises_to_dict(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data={"key": "value"})
        d = resp.model_dump()
        assert "data" in d
        assert "meta" in d

    def test_json_roundtrip(self):
        from api.schemas import SuccessResponse

        resp = SuccessResponse(data={"x": 1})
        json_str = resp.model_dump_json()
        restored = SuccessResponse.model_validate_json(json_str)
        assert restored.data == {"x": 1}


# ---------------------------------------------------------------------------
# PaginationMeta
# ---------------------------------------------------------------------------


class TestPaginationMeta:
    def test_import(self):
        from api.schemas import PaginationMeta  # noqa: F401

    def test_minimal_construction(self):
        from api.schemas import PaginationMeta

        meta = PaginationMeta(limit=10)
        assert meta.limit == 10
        assert meta.total is None
        assert meta.next_cursor is None
        assert meta.prev_cursor is None

    def test_full_construction(self):
        from api.schemas import PaginationMeta

        meta = PaginationMeta(
            total=100,
            limit=20,
            next_cursor="cursor_next",
            prev_cursor="cursor_prev",
        )
        assert meta.total == 100
        assert meta.next_cursor == "cursor_next"

    def test_last_page_has_no_next_cursor(self):
        from api.schemas import PaginationMeta

        meta = PaginationMeta(total=5, limit=10, next_cursor=None)
        assert meta.next_cursor is None


# ---------------------------------------------------------------------------
# PaginatedResponse
# ---------------------------------------------------------------------------


class TestPaginatedResponse:
    def test_import(self):
        from api.schemas import PaginatedResponse  # noqa: F401

    def test_construction(self):
        from api.schemas import PaginatedResponse, PaginationMeta

        items = [{"id": "1"}, {"id": "2"}]
        pagination = PaginationMeta(total=2, limit=10)
        resp = PaginatedResponse(data=items, pagination=pagination)
        assert len(resp.data) == 2
        assert resp.pagination.total == 2

    def test_meta_defaults_empty(self):
        from api.schemas import PaginatedResponse, PaginationMeta

        resp = PaginatedResponse(data=[], pagination=PaginationMeta(limit=10))
        assert resp.meta == {}

    def test_empty_data_list(self):
        from api.schemas import PaginatedResponse, PaginationMeta

        resp = PaginatedResponse(data=[], pagination=PaginationMeta(limit=5, total=0))
        assert resp.data == []
        assert resp.pagination.total == 0

    def test_serialises_to_dict(self):
        from api.schemas import PaginatedResponse, PaginationMeta

        resp = PaginatedResponse(
            data=[{"a": 1}],
            pagination=PaginationMeta(limit=10),
        )
        d = resp.model_dump()
        assert "data" in d
        assert "pagination" in d

    def test_json_roundtrip(self):
        from api.schemas import PaginatedResponse, PaginationMeta

        resp = PaginatedResponse(
            data=[{"id": "abc"}],
            pagination=PaginationMeta(total=1, limit=10),
        )
        json_str = resp.model_dump_json()
        restored = PaginatedResponse.model_validate_json(json_str)
        assert restored.data[0] == {"id": "abc"}


# ---------------------------------------------------------------------------
# ErrorDetail
# ---------------------------------------------------------------------------


class TestErrorDetail:
    def test_import(self):
        from api.schemas import ErrorDetail  # noqa: F401

    def test_with_field(self):
        from api.schemas import ErrorDetail

        detail = ErrorDetail(field="body.email", code="invalid_email", message="Not a valid email")
        assert detail.field == "body.email"
        assert detail.code == "invalid_email"

    def test_without_field(self):
        from api.schemas import ErrorDetail

        detail = ErrorDetail(code="not_found", message="Resource not found")
        assert detail.field is None

    def test_required_fields_enforced(self):
        from pydantic import ValidationError

        from api.schemas import ErrorDetail

        with pytest.raises(ValidationError):
            ErrorDetail(message="oops")  # missing code


# ---------------------------------------------------------------------------
# ErrorResponse
# ---------------------------------------------------------------------------


class TestErrorResponse:
    def test_import(self):
        from api.schemas import ErrorResponse  # noqa: F401

    def test_minimal_construction(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="not_found", detail="The resource was not found")
        assert resp.error == "not_found"
        assert resp.detail == "The resource was not found"

    def test_errors_defaults_to_empty_list(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="bad_request", detail="Invalid input")
        assert resp.errors == []

    def test_request_id_defaults_to_none(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="bad_request", detail="oops")
        assert resp.request_id is None

    def test_timestamp_is_iso8601(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="server_error", detail="Something blew up")
        # Should parse as a valid ISO-8601 datetime
        dt = datetime.fromisoformat(resp.timestamp)
        assert dt.tzinfo is not None

    def test_with_errors_list(self):
        from api.schemas import ErrorDetail, ErrorResponse

        details = [ErrorDetail(field="name", code="required", message="Name is required")]
        resp = ErrorResponse(error="validation_error", detail="Invalid data", errors=details)
        assert len(resp.errors) == 1
        assert resp.errors[0].code == "required"

    def test_with_request_id(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(
            error="unauthorized",
            detail="No token",
            request_id="req-abc-123",
        )
        assert resp.request_id == "req-abc-123"

    def test_serialises_to_dict(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="gone", detail="Deleted")
        d = resp.model_dump()
        assert d["error"] == "gone"
        assert "timestamp" in d

    def test_json_roundtrip(self):
        from api.schemas import ErrorResponse

        resp = ErrorResponse(error="conflict", detail="Already exists")
        json_str = resp.model_dump_json()
        restored = ErrorResponse.model_validate_json(json_str)
        assert restored.error == "conflict"


# ---------------------------------------------------------------------------
# DependencyStatus
# ---------------------------------------------------------------------------


class TestDependencyStatus:
    def test_import(self):
        from api.schemas import DependencyStatus  # noqa: F401

    def test_minimal(self):
        from api.schemas import DependencyStatus

        dep = DependencyStatus(name="postgres", status="healthy")
        assert dep.name == "postgres"
        assert dep.latency_ms is None
        assert dep.detail is None

    def test_full(self):
        from api.schemas import DependencyStatus

        dep = DependencyStatus(
            name="redis",
            status="degraded",
            latency_ms=55.2,
            detail="High latency",
        )
        assert dep.latency_ms == 55.2
        assert dep.status == "degraded"


# ---------------------------------------------------------------------------
# HealthResponse
# ---------------------------------------------------------------------------


class TestHealthResponse:
    def test_import(self):
        from api.schemas import HealthResponse  # noqa: F401

    def test_minimal_construction(self):
        from api.schemas import HealthResponse

        resp = HealthResponse(status="healthy", version="0.1.0", environment="testing")
        assert resp.status == "healthy"
        assert resp.service == "mindyarn-api"
        assert resp.version == "0.1.0"

    def test_dependencies_default_empty(self):
        from api.schemas import HealthResponse

        resp = HealthResponse(status="healthy", version="1.0.0", environment="production")
        assert resp.dependencies == []

    def test_uptime_defaults_to_none(self):
        from api.schemas import HealthResponse

        resp = HealthResponse(status="healthy", version="1.0.0", environment="testing")
        assert resp.uptime_seconds is None

    def test_with_dependencies(self):
        from api.schemas import DependencyStatus, HealthResponse

        deps = [
            DependencyStatus(name="postgres", status="healthy", latency_ms=2.1),
            DependencyStatus(name="redis", status="unhealthy"),
        ]
        resp = HealthResponse(
            status="degraded",
            version="0.2.0",
            environment="staging",
            dependencies=deps,
            uptime_seconds=3600.5,
        )
        assert len(resp.dependencies) == 2
        assert resp.uptime_seconds == 3600.5

    def test_serialises_to_dict(self):
        from api.schemas import HealthResponse

        resp = HealthResponse(status="healthy", version="0.1.0", environment="testing")
        d = resp.model_dump()
        assert d["status"] == "healthy"
        assert "dependencies" in d

    def test_json_roundtrip(self):
        from api.schemas import HealthResponse

        resp = HealthResponse(status="healthy", version="0.1.0", environment="ci")
        json_str = resp.model_dump_json()
        restored = HealthResponse.model_validate_json(json_str)
        assert restored.environment == "ci"


# ---------------------------------------------------------------------------
# ResourceBase
# ---------------------------------------------------------------------------


class TestResourceBase:
    def test_import(self):
        from api.schemas import ResourceBase  # noqa: F401

    def test_construction(self):
        from api.schemas import ResourceBase

        now = datetime.now(tz=timezone.utc)
        rb = ResourceBase(id="abc-123", created_at=now, updated_at=now)
        assert rb.id == "abc-123"
        assert rb.created_at == now

    def test_requires_all_fields(self):
        from pydantic import ValidationError

        from api.schemas import ResourceBase

        with pytest.raises(ValidationError):
            ResourceBase(id="x")  # missing created_at, updated_at
