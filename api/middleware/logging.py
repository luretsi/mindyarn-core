"""Request logging and trace-ID injection middleware.

Every HTTP request flowing through the application receives:

* A unique ``X-Request-ID`` header (generated if not supplied by the caller).
* A ``X-Trace-ID`` header echoed in the response.
* A structured log entry at the start and end of each request that includes:
  - HTTP method, path, status code, duration (ms)
  - ``request_id``, ``customer_id`` (from JWT if available), ``user_id``

The middleware also binds these values into ``contextvars`` so that all log
statements emitted *during* the request automatically carry them — no manual
passing required.

Usage::

    app.add_middleware(RequestLoggingMiddleware)
"""

from __future__ import annotations

import time
import uuid

try:
    from fastapi import Request
    from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
    from starlette.responses import Response

    _FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover
    _FASTAPI_AVAILABLE = False

try:
    from mindyarn.logging import get_logger, set_context

    _LOGGER_AVAILABLE = True
except ImportError:  # pragma: no cover
    _LOGGER_AVAILABLE = False

# Paths that produce very high log volume and are not useful to log individually.
_SILENT_PATHS: frozenset[str] = frozenset({"/health", "/ready", "/api/v1/health", "/api/v1/ready"})


if _FASTAPI_AVAILABLE:

    class RequestLoggingMiddleware(BaseHTTPMiddleware):
        """Middleware that logs every HTTP request/response and injects trace IDs.

        Log entries are structured (JSON in production, coloured in dev) and
        include the fields needed for request tracing and SLO measurement.

        Args:
            app: The ASGI application to wrap.
            log_health_checks: Whether to emit log entries for health-check
                paths.  Defaults to ``False`` to avoid log spam.

        Example::

            app.add_middleware(RequestLoggingMiddleware, log_health_checks=False)
        """

        def __init__(
            self,
            app,  # type: ignore[type-arg]
            *,
            log_health_checks: bool = False,
        ) -> None:
            super().__init__(app)
            self._log_health = log_health_checks
            self._logger = get_logger(__name__) if _LOGGER_AVAILABLE else None

        async def dispatch(
            self,
            request: Request,
            call_next: RequestResponseEndpoint,
        ) -> Response:
            """Wrap the request with logging and context injection.

            Args:
                request: Incoming HTTP request.
                call_next: Next handler in the middleware chain.

            Returns:
                The downstream response, augmented with trace headers.
            """
            # ── Generate / propagate request ID ──────────────────────────
            request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
            trace_id = request.headers.get("X-Trace-ID") or request_id

            # ── Resolve identity (may not be present before auth middleware) ──
            customer_id: str | None = None
            user_id: str | None = None
            token_payload = getattr(request.state, "token_payload", None)
            if token_payload is not None:
                customer_id = getattr(token_payload, "cid", None)
                user_id = getattr(token_payload, "sub", None)

            # ── Bind context vars for downstream loggers ──────────────────
            if _LOGGER_AVAILABLE:
                set_context(
                    request_id=request_id,
                    trace_id=trace_id,
                    customer_id=customer_id,
                    user_id=user_id,
                )

            path = request.url.path
            should_log = self._log_health or path not in _SILENT_PATHS

            if should_log and self._logger:
                self._logger.info(
                    "http.request",
                    method=request.method,
                    path=path,
                    request_id=request_id,
                )

            start_ns = time.perf_counter_ns()
            try:
                response: Response = await call_next(request)
            except Exception:
                duration_ms = (time.perf_counter_ns() - start_ns) / 1_000_000
                if self._logger:
                    self._logger.exception(
                        "http.error",
                        method=request.method,
                        path=path,
                        duration_ms=round(duration_ms, 2),
                        request_id=request_id,
                    )
                raise
            else:
                duration_ms = (time.perf_counter_ns() - start_ns) / 1_000_000
                if should_log and self._logger:
                    log_fn = (
                        self._logger.warning
                        if response.status_code >= 400
                        else self._logger.info
                    )
                    log_fn(
                        "http.response",
                        method=request.method,
                        path=path,
                        status=response.status_code,
                        duration_ms=round(duration_ms, 2),
                        request_id=request_id,
                    )

            # ── Add trace headers to response ─────────────────────────────
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Trace-ID"] = trace_id
            return response

else:  # pragma: no cover

    class RequestLoggingMiddleware:  # type: ignore[no-redef]
        """Stub when FastAPI is not installed."""

        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
            raise ImportError("fastapi is required to use RequestLoggingMiddleware")
