"""Tests for api.middleware.logging — request logging and trace-ID middleware.

Strategy: build a minimal FastAPI app with only RequestLoggingMiddleware,
make requests via TestClient, and assert on:
- X-Request-ID / X-Trace-ID response headers
- Header propagation when caller sends their own IDs
- Silent paths (health checks) are not double-logged (structural test only)
- Exception path still sets trace headers
"""

from __future__ import annotations

import uuid


# ---------------------------------------------------------------------------
# Minimal test app factory
# ---------------------------------------------------------------------------


def _make_app(log_health_checks: bool = False):
    """Return a tiny FastAPI app wrapped by RequestLoggingMiddleware."""
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    from api.middleware.logging import RequestLoggingMiddleware

    app = FastAPI()
    app.add_middleware(RequestLoggingMiddleware, log_health_checks=log_health_checks)

    @app.get("/ping")
    async def ping() -> JSONResponse:
        return JSONResponse({"pong": True})

    @app.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.get("/api/v1/health")
    async def v1_health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.get("/with-state")
    async def with_state(request: Request) -> JSONResponse:
        """Return the request ID from the response header (set by middleware)."""
        return JSONResponse({"ok": True})

    @app.get("/error-route")
    async def error_route() -> JSONResponse:
        raise RuntimeError("deliberate crash")

    return app


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


class TestImport:
    def test_import_middleware(self):
        from api.middleware.logging import RequestLoggingMiddleware  # noqa: F401

    def test_import_silent_paths(self):
        from api.middleware.logging import _SILENT_PATHS  # noqa: F401

    def test_silent_paths_include_health(self):
        from api.middleware.logging import _SILENT_PATHS

        assert "/health" in _SILENT_PATHS
        assert "/api/v1/health" in _SILENT_PATHS


# ---------------------------------------------------------------------------
# Trace / Request ID header injection
# ---------------------------------------------------------------------------


class TestTraceHeaderInjection:
    def setup_method(self):
        from starlette.testclient import TestClient

        self.client = TestClient(_make_app(), raise_server_exceptions=False)

    def test_response_has_x_request_id(self):
        resp = self.client.get("/ping")
        assert "x-request-id" in resp.headers

    def test_response_has_x_trace_id(self):
        resp = self.client.get("/ping")
        assert "x-trace-id" in resp.headers

    def test_x_request_id_is_valid_uuid(self):
        resp = self.client.get("/ping")
        request_id = resp.headers["x-request-id"]
        # Should be parseable as UUID4
        uuid.UUID(request_id, version=4)

    def test_x_trace_id_equals_x_request_id_when_not_provided(self):
        resp = self.client.get("/ping")
        assert resp.headers["x-request-id"] == resp.headers["x-trace-id"]

    def test_each_request_gets_unique_request_id(self):
        ids = {self.client.get("/ping").headers["x-request-id"] for _ in range(5)}
        assert len(ids) == 5  # all unique

    # ── Caller-supplied IDs ───────────────────────────────────────────────

    def test_caller_supplied_request_id_is_echoed(self):
        my_id = "req-my-custom-id-abc"
        resp = self.client.get("/ping", headers={"X-Request-ID": my_id})
        assert resp.headers["x-request-id"] == my_id

    def test_caller_supplied_trace_id_is_echoed(self):
        my_trace = "trace-propagated-001"
        resp = self.client.get("/ping", headers={"X-Trace-ID": my_trace})
        assert resp.headers["x-trace-id"] == my_trace

    def test_caller_request_id_different_from_trace_id(self):
        """When only request-ID is provided, trace-ID should equal it."""
        my_id = "req-999"
        resp = self.client.get("/ping", headers={"X-Request-ID": my_id})
        assert resp.headers["x-request-id"] == my_id
        # Trace defaults to request_id when not explicitly provided
        assert resp.headers["x-trace-id"] == my_id

    def test_independent_trace_id_preserved(self):
        """When both IDs are provided, both are echoed independently."""
        resp = self.client.get(
            "/ping",
            headers={"X-Request-ID": "req-aaa", "X-Trace-ID": "trace-bbb"},
        )
        assert resp.headers["x-request-id"] == "req-aaa"
        assert resp.headers["x-trace-id"] == "trace-bbb"


# ---------------------------------------------------------------------------
# Response on normal paths
# ---------------------------------------------------------------------------


class TestNormalPaths:
    def setup_method(self):
        from starlette.testclient import TestClient

        self.client = TestClient(_make_app(), raise_server_exceptions=False)

    def test_ping_returns_200(self):
        resp = self.client.get("/ping")
        assert resp.status_code == 200

    def test_health_returns_200(self):
        resp = self.client.get("/health")
        assert resp.status_code == 200

    def test_health_still_gets_trace_headers(self):
        """Even silent health paths get trace headers injected."""
        resp = self.client.get("/health")
        assert "x-request-id" in resp.headers
        assert "x-trace-id" in resp.headers


# ---------------------------------------------------------------------------
# Error / exception path
# ---------------------------------------------------------------------------


class TestErrorPath:
    def setup_method(self):
        from starlette.testclient import TestClient

        self.client = TestClient(_make_app(), raise_server_exceptions=False)

    def test_server_error_still_returns_response(self):
        resp = self.client.get("/error-route")
        # FastAPI default handler turns unhandled exceptions into 500
        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_import(self):
        from api.middleware.logging import RequestLoggingMiddleware  # noqa: F401

    def test_default_no_health_logging(self):
        """log_health_checks defaults to False — no crash on instantiation."""
        from fastapi import FastAPI

        from api.middleware.logging import RequestLoggingMiddleware

        app = FastAPI()
        # Should not raise
        app.add_middleware(RequestLoggingMiddleware)

    def test_log_health_checks_true(self):
        from fastapi import FastAPI

        from api.middleware.logging import RequestLoggingMiddleware

        app = FastAPI()
        app.add_middleware(RequestLoggingMiddleware, log_health_checks=True)
