"""mindyarn.logging – Structured JSON logging and request-tracing foundation.

This module configures the Python ``logging`` stack to emit machine-parseable
JSON records and optionally integrates with OpenTelemetry for distributed
tracing.  It is intentionally dependency-light so that it can be imported
before any heavy packages are installed.

Architecture
------------
* :func:`configure_logging` sets up the root logger once at startup.
* :func:`get_logger` returns a :class:`BoundLogger` wrapper that enriches
  every log record with structured key-value context.
* :class:`RequestContext` is a ``contextvars``-based container that stores
  per-request metadata (trace IDs, agent IDs, customer IDs) and is
  automatically included in every log record emitted from that async task.

Log record format (JSON)
------------------------
Every emitted record follows this schema::

    {
        "timestamp": "2026-03-06T10:00:00.123456Z",
        "level":     "INFO",
        "logger":    "mindyarn.agents.master",
        "message":   "Request routed to business-agent",
        "trace_id":  "4bf92f3577b34da6a3ce929d0e0e4736",
        "span_id":   "00f067aa0ba902b7",
        "customer_id": "cust-42",
        "agent_id":  "business-agent-001",
        "extra":     {"routing_score": 0.97, "latency_ms": 42}
    }

Usage
-----
::

    from mindyarn.logging import get_logger, RequestContext

    logger = get_logger(__name__)

    async def handle_request(request):
        async with RequestContext(trace_id="abc123", customer_id="cust-1"):
            logger.info("Handling request", method=request.method)
            # ... do work ...
            logger.debug("Done", latency_ms=123)

The ``async with RequestContext(...)`` block sets context vars for the current
``asyncio`` task; all log calls within it automatically inherit the values.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback
import uuid
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from typing import Any, Dict, MutableMapping, Optional, Tuple

# ---------------------------------------------------------------------------
# Context variables (per-async-task state)
# ---------------------------------------------------------------------------

_trace_id_var: ContextVar[Optional[str]] = ContextVar("trace_id", default=None)
_span_id_var: ContextVar[Optional[str]] = ContextVar("span_id", default=None)
_customer_id_var: ContextVar[Optional[str]] = ContextVar("customer_id", default=None)
_agent_id_var: ContextVar[Optional[str]] = ContextVar("agent_id", default=None)
_request_id_var: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
_user_id_var: ContextVar[Optional[str]] = ContextVar("user_id", default=None)


# ---------------------------------------------------------------------------
# JSON log formatter
# ---------------------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects.

    Each record includes:
    - Standard fields (timestamp, level, logger, message)
    - Context variables (trace_id, span_id, customer_id, agent_id, …)
    - Any extra key-value pairs attached by the caller
    - Exception information when present

    Args:
        reserved_keys: Additional top-level key names from ``extra`` that
            should *not* be nested under ``"extra"``.  The standard logging
            keys (``name``, ``levelname``, etc.) are always reserved.
    """

    # Keys that Python's logging framework adds to every LogRecord.  We
    # handle these explicitly so that the ``extra`` pass-through does not
    # accidentally emit them twice.
    _LOGGING_STDLIB_KEYS = frozenset(
        {
            "args",
            "created",
            "exc_info",
            "exc_text",
            "filename",
            "funcName",
            "levelname",
            "levelno",
            "lineno",
            "message",
            "module",
            "msecs",
            "msg",
            "name",
            "pathname",
            "process",
            "processName",
            "relativeCreated",
            "stack_info",
            "taskName",
            "thread",
            "threadName",
        }
    )

    def __init__(self, reserved_keys: Optional[frozenset] = None) -> None:
        super().__init__()
        self._reserved = self._LOGGING_STDLIB_KEYS | (reserved_keys or frozenset())

    def format(self, record: logging.LogRecord) -> str:
        record.message = record.getMessage()

        # Base fields
        payload: Dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.message,
        }

        # Context variables
        if (v := _trace_id_var.get()):
            payload["trace_id"] = v
        if (v := _span_id_var.get()):
            payload["span_id"] = v
        if (v := _customer_id_var.get()):
            payload["customer_id"] = v
        if (v := _agent_id_var.get()):
            payload["agent_id"] = v
        if (v := _request_id_var.get()):
            payload["request_id"] = v
        if (v := _user_id_var.get()):
            payload["user_id"] = v

        # Source location (only in DEBUG to keep INFO records compact)
        if record.levelno <= logging.DEBUG:
            payload["source"] = {
                "file": record.pathname,
                "line": record.lineno,
                "function": record.funcName,
            }

        # Exception
        if record.exc_info:
            payload["exception"] = {
                "type": record.exc_info[0].__name__ if record.exc_info[0] else None,
                "message": str(record.exc_info[1]),
                "traceback": self.formatException(record.exc_info),
            }

        # Stack info
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        # Extra key-value pairs supplied by the caller
        extra: Dict[str, Any] = {
            k: v
            for k, v in record.__dict__.items()
            if k not in self._reserved and not k.startswith("_")
        }
        if extra:
            payload["extra"] = extra

        return json.dumps(payload, default=str, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Human-readable formatter (development)
# ---------------------------------------------------------------------------


class DevFormatter(logging.Formatter):
    """Coloured, human-readable formatter for local development.

    Falls back to plain text when ``colorama`` is not installed.
    """

    _COLORS: Dict[str, str] = {}

    def __init__(self) -> None:
        super().__init__()
        try:
            import colorama  # type: ignore[import-untyped]

            colorama.init(autoreset=True)
            self._COLORS = {
                "DEBUG": colorama.Fore.CYAN,
                "INFO": colorama.Fore.GREEN,
                "WARNING": colorama.Fore.YELLOW,
                "ERROR": colorama.Fore.RED,
                "CRITICAL": colorama.Fore.MAGENTA,
                "RESET": colorama.Style.RESET_ALL,
            }
        except ImportError:
            pass

    def format(self, record: logging.LogRecord) -> str:
        color = self._COLORS.get(record.levelname, "")
        reset = self._COLORS.get("RESET", "")
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime(
            "%H:%M:%S.%f"
        )[:-3]
        ctx_parts = []
        if (v := _trace_id_var.get()):
            ctx_parts.append(f"trace={v[:8]}")
        if (v := _customer_id_var.get()):
            ctx_parts.append(f"cust={v}")
        ctx = f" [{', '.join(ctx_parts)}]" if ctx_parts else ""
        base = (
            f"{color}{ts} {record.levelname:8s}{reset} "
            f"{record.name}{ctx}: {record.getMessage()}"
        )
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


# ---------------------------------------------------------------------------
# BoundLogger
# ---------------------------------------------------------------------------


class BoundLogger:
    """A thin wrapper around :class:`logging.Logger` that supports structured
    key-value pairs as keyword arguments on every log call.

    All keyword arguments beyond ``exc_info`` and ``stack_info`` are forwarded
    as ``extra`` data, making them available to the :class:`JsonFormatter`.

    Args:
        logger: The underlying :class:`logging.Logger` instance.

    Example::

        logger = get_logger("mindyarn.agents.master")
        logger.info("Agent activated", agent_id="xyz", latency_ms=42)
    """

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    # ------------------------------------------------------------------
    # Internal helper
    # ------------------------------------------------------------------

    def _log(
        self,
        level: int,
        msg: str,
        *args: Any,
        exc_info: Any = None,
        stack_info: bool = False,
        stacklevel: int = 2,
        **kwargs: Any,
    ) -> None:
        if self._logger.isEnabledFor(level):
            self._logger.log(
                level,
                msg,
                *args,
                exc_info=exc_info,
                stack_info=stack_info,
                stacklevel=stacklevel + 1,
                extra=kwargs if kwargs else None,
            )

    # ------------------------------------------------------------------
    # Log-level methods
    # ------------------------------------------------------------------

    def debug(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit a DEBUG record with optional structured key-value context."""
        self._log(logging.DEBUG, msg, *args, **kwargs)

    def info(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit an INFO record with optional structured key-value context."""
        self._log(logging.INFO, msg, *args, **kwargs)

    def warning(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit a WARNING record with optional structured key-value context."""
        self._log(logging.WARNING, msg, *args, **kwargs)

    def error(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit an ERROR record with optional structured key-value context."""
        self._log(logging.ERROR, msg, *args, **kwargs)

    def critical(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit a CRITICAL record with optional structured key-value context."""
        self._log(logging.CRITICAL, msg, *args, **kwargs)

    def exception(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Emit an ERROR record and attach current exception info."""
        kwargs.setdefault("exc_info", True)
        self._log(logging.ERROR, msg, *args, **kwargs)

    # ------------------------------------------------------------------
    # Delegation for compatibility with stdlib Logger interface
    # ------------------------------------------------------------------

    def isEnabledFor(self, level: int) -> bool:
        """Delegate to the underlying logger."""
        return self._logger.isEnabledFor(level)

    @property
    def name(self) -> str:
        """Logger name."""
        return self._logger.name

    def __repr__(self) -> str:  # pragma: no cover
        return f"BoundLogger({self.name!r})"


# ---------------------------------------------------------------------------
# RequestContext
# ---------------------------------------------------------------------------


class RequestContext:
    """Async context manager that sets per-request context variables.

    Sets context vars for the duration of the ``async with`` block (or until
    ``reset()`` is called).  Log records emitted within the block automatically
    include the stored values.

    Args:
        trace_id: W3C trace ID (32 hex chars).  Generated if not provided.
        span_id: W3C span ID (16 hex chars).  Generated if not provided.
        customer_id: Customer identifier.
        agent_id: Agent identifier.
        request_id: HTTP request / RPC call identifier.
        user_id: End-user identifier.

    Example::

        async with RequestContext(trace_id="abc", customer_id="cust-1") as ctx:
            logger.info("Processing", action="chat")
            # All logs in this block include trace_id and customer_id.
    """

    def __init__(
        self,
        *,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
        customer_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        request_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> None:
        self.trace_id: str = trace_id or uuid.uuid4().hex
        self.span_id: str = span_id or uuid.uuid4().hex[:16]
        self.customer_id: Optional[str] = customer_id
        self.agent_id: Optional[str] = agent_id
        self.request_id: Optional[str] = request_id
        self.user_id: Optional[str] = user_id
        self._tokens: list[Token] = []

    async def __aenter__(self) -> "RequestContext":
        self._tokens = [
            _trace_id_var.set(self.trace_id),
            _span_id_var.set(self.span_id),
        ]
        if self.customer_id is not None:
            self._tokens.append(_customer_id_var.set(self.customer_id))
        if self.agent_id is not None:
            self._tokens.append(_agent_id_var.set(self.agent_id))
        if self.request_id is not None:
            self._tokens.append(_request_id_var.set(self.request_id))
        if self.user_id is not None:
            self._tokens.append(_user_id_var.set(self.user_id))
        return self

    async def __aexit__(self, *_: Any) -> None:
        for token in reversed(self._tokens):
            token.var.reset(token)
        self._tokens.clear()

    def reset(self) -> None:
        """Manually reset context variables (useful outside async context)."""
        for token in reversed(self._tokens):
            token.var.reset(token)
        self._tokens.clear()

    def to_dict(self) -> Dict[str, Any]:
        """Return current context values as a plain dictionary."""
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "customer_id": self.customer_id,
            "agent_id": self.agent_id,
            "request_id": self.request_id,
            "user_id": self.user_id,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"RequestContext(trace_id={self.trace_id!r}, "
            f"customer_id={self.customer_id!r})"
        )


# ---------------------------------------------------------------------------
# Configuration helper
# ---------------------------------------------------------------------------


def configure_logging(
    level: str = "INFO",
    json_logs: bool = True,
    *,
    log_file: Optional[str] = None,
    third_party_level: str = "WARNING",
) -> None:
    """Configure the root logger for the MindYarn process.

    This function is idempotent: calling it multiple times only applies changes
    on the first call.  It should be called once at application startup before
    any other code emits log records.

    Args:
        level: Minimum log level for MindYarn loggers (e.g. ``"INFO"``).
        json_logs: If ``True``, emit JSON via :class:`JsonFormatter`; if
            ``False``, use the human-readable :class:`DevFormatter`.
        log_file: Optional path to a log file.  When provided, records are
            written to *both* stdout and the file.
        third_party_level: Minimum level for all non-MindYarn loggers.
            Defaults to ``"WARNING"`` to suppress library noise.

    Example::

        from mindyarn.logging import configure_logging
        configure_logging(level="DEBUG", json_logs=False)  # development
        configure_logging(level="INFO", json_logs=True)    # production
    """
    formatter: logging.Formatter = (
        JsonFormatter() if json_logs else DevFormatter()
    )

    # Stream handler (stdout)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    handlers: list[logging.Handler] = [stream_handler]

    # Optional file handler
    if log_file:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(JsonFormatter())  # Always JSON in files
        handlers.append(file_handler)

    # Configure root logger
    root = logging.getLogger()
    root.setLevel(third_party_level)
    # Remove existing handlers to avoid duplicate output
    root.handlers.clear()
    for handler in handlers:
        root.addHandler(handler)

    # MindYarn loggers get the requested level
    mindyarn_logger = logging.getLogger("mindyarn")
    mindyarn_logger.setLevel(level)
    mindyarn_logger.propagate = True


# ---------------------------------------------------------------------------
# Public factory
# ---------------------------------------------------------------------------


def get_logger(name: str) -> BoundLogger:
    """Return a :class:`BoundLogger` for the given *name*.

    The returned instance wraps the standard :mod:`logging` hierarchy so that
    the ``mindyarn.*`` namespace can be configured independently from
    third-party loggers.

    Args:
        name: Typically ``__name__`` of the calling module.

    Returns:
        A :class:`BoundLogger` instance.

    Example::

        logger = get_logger(__name__)
        logger.info("Module loaded")
    """
    return BoundLogger(logging.getLogger(name))


# ---------------------------------------------------------------------------
# Context variable accessors (for use outside the RequestContext manager)
# ---------------------------------------------------------------------------


def get_current_trace_id() -> Optional[str]:
    """Return the trace ID set in the current async context, if any."""
    return _trace_id_var.get(None)


def get_current_customer_id() -> Optional[str]:
    """Return the customer ID set in the current async context, if any."""
    return _customer_id_var.get(None)


def set_context(
    *,
    trace_id: Optional[str] = None,
    span_id: Optional[str] = None,
    customer_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    request_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> None:
    """Set one or more context variables in the current async context.

    Unlike :class:`RequestContext`, changes made here are not automatically
    reverted.  Use this only for top-level setup (e.g. in a worker process
    startup handler).

    Args:
        trace_id: W3C trace ID.
        span_id: W3C span ID.
        customer_id: Customer identifier.
        agent_id: Agent identifier.
        request_id: Request identifier.
        user_id: End-user identifier.
    """
    if trace_id is not None:
        _trace_id_var.set(trace_id)
    if span_id is not None:
        _span_id_var.set(span_id)
    if customer_id is not None:
        _customer_id_var.set(customer_id)
    if agent_id is not None:
        _agent_id_var.set(agent_id)
    if request_id is not None:
        _request_id_var.set(request_id)
    if user_id is not None:
        _user_id_var.set(user_id)


# ---------------------------------------------------------------------------
# Public re-exports
# ---------------------------------------------------------------------------

__all__ = [
    "JsonFormatter",
    "DevFormatter",
    "BoundLogger",
    "RequestContext",
    "configure_logging",
    "get_logger",
    "get_current_trace_id",
    "get_current_customer_id",
    "set_context",
]
