"""Tests for mindyarn.logging – structured JSON logging and request tracing.

Covers:
- JsonFormatter output structure and field presence
- DevFormatter (basic smoke test)
- BoundLogger: all log levels, exception helper, isEnabledFor, name
- RequestContext: async context manager sets/resets context vars
- RequestContext.reset() manual cleanup
- RequestContext.to_dict()
- configure_logging: root logger level, mindyarn logger level, handler count
- get_logger returns BoundLogger wrapping the named logger
- Context accessor functions: get_current_trace_id, get_current_customer_id
- set_context: sets context vars without automatic cleanup
"""

from __future__ import annotations

import json
import logging
import sys
from io import StringIO
from typing import Any
from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _capture_json_record(
    logger_name: str = "test.logger",
    level: int = logging.INFO,
    msg: str = "hello",
    **extra: Any,
) -> dict:
    """Emit one log record through a JsonFormatter and return the parsed dict."""
    from mindyarn.logging import BoundLogger, JsonFormatter

    buf = StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonFormatter())

    raw_logger = logging.getLogger(logger_name)
    raw_logger.setLevel(logging.DEBUG)
    raw_logger.handlers = [handler]
    raw_logger.propagate = False

    bound = BoundLogger(raw_logger)
    if level == logging.DEBUG:
        bound.debug(msg, **extra)
    elif level == logging.INFO:
        bound.info(msg, **extra)
    elif level == logging.WARNING:
        bound.warning(msg, **extra)
    elif level == logging.ERROR:
        bound.error(msg, **extra)
    elif level == logging.CRITICAL:
        bound.critical(msg, **extra)

    raw_logger.handlers = []
    return json.loads(buf.getvalue().strip())


# ---------------------------------------------------------------------------
# JsonFormatter
# ---------------------------------------------------------------------------


class TestJsonFormatter:
    def test_base_fields_present(self):
        rec = _capture_json_record(msg="test message")
        assert "timestamp" in rec
        assert "level" in rec
        assert "logger" in rec
        assert "message" in rec

    def test_message_value(self):
        rec = _capture_json_record(msg="hello world")
        assert rec["message"] == "hello world"

    def test_level_value(self):
        rec = _capture_json_record(level=logging.WARNING, msg="warn")
        assert rec["level"] == "WARNING"

    def test_logger_name(self):
        rec = _capture_json_record(logger_name="mindyarn.test", msg="x")
        assert rec["logger"] == "mindyarn.test"

    def test_timestamp_is_iso8601(self):
        rec = _capture_json_record(msg="ts")
        ts = rec["timestamp"]
        # Should be parseable as ISO-8601
        from datetime import datetime
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        assert dt is not None

    def test_extra_kwargs_appear_in_extra_key(self):
        rec = _capture_json_record(msg="with extra", foo="bar", baz=42)
        assert "extra" in rec
        assert rec["extra"]["foo"] == "bar"
        assert rec["extra"]["baz"] == 42

    def test_no_extra_key_when_no_kwargs(self):
        rec = _capture_json_record(msg="no extra")
        assert "extra" not in rec

    def test_exception_field_on_exc_info(self):
        from mindyarn.logging import BoundLogger, JsonFormatter

        buf = StringIO()
        handler = logging.StreamHandler(buf)
        handler.setFormatter(JsonFormatter())
        raw = logging.getLogger("test.exc")
        raw.setLevel(logging.DEBUG)
        raw.handlers = [handler]
        raw.propagate = False

        bound = BoundLogger(raw)
        try:
            raise ValueError("boom")
        except ValueError:
            bound.exception("caught an error")

        raw.handlers = []
        rec = json.loads(buf.getvalue().strip())
        assert "exception" in rec
        assert rec["exception"]["type"] == "ValueError"
        assert "boom" in rec["exception"]["message"]

    def test_debug_includes_source_location(self):
        rec = _capture_json_record(level=logging.DEBUG, msg="debug msg")
        assert "source" in rec
        assert "file" in rec["source"]
        assert "line" in rec["source"]
        assert "function" in rec["source"]

    def test_info_does_not_include_source_location(self):
        rec = _capture_json_record(level=logging.INFO, msg="info msg")
        assert "source" not in rec

    def test_output_is_valid_json(self):
        from mindyarn.logging import JsonFormatter

        buf = StringIO()
        handler = logging.StreamHandler(buf)
        handler.setFormatter(JsonFormatter())
        raw = logging.getLogger("test.json_valid")
        raw.setLevel(logging.DEBUG)
        raw.handlers = [handler]
        raw.propagate = False
        raw.info("some msg")
        raw.handlers = []
        parsed = json.loads(buf.getvalue().strip())
        assert isinstance(parsed, dict)

    def test_context_vars_appear_when_set(self):
        from mindyarn.logging import JsonFormatter, _trace_id_var, _customer_id_var

        token_trace = _trace_id_var.set("mytrace123")
        token_cust = _customer_id_var.set("cust-42")
        try:
            rec = _capture_json_record(msg="ctx test")
            assert rec.get("trace_id") == "mytrace123"
            assert rec.get("customer_id") == "cust-42"
        finally:
            _trace_id_var.reset(token_trace)
            _customer_id_var.reset(token_cust)

    def test_context_vars_absent_when_not_set(self):
        from mindyarn.logging import _trace_id_var, _customer_id_var
        # Ensure they are not set
        t = _trace_id_var.set(None)
        c = _customer_id_var.set(None)
        try:
            rec = _capture_json_record(msg="no ctx")
            assert "trace_id" not in rec
            assert "customer_id" not in rec
        finally:
            _trace_id_var.reset(t)
            _customer_id_var.reset(c)


# ---------------------------------------------------------------------------
# DevFormatter
# ---------------------------------------------------------------------------


class TestDevFormatter:
    def test_format_returns_string(self):
        from mindyarn.logging import DevFormatter

        formatter = DevFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello dev", args=(), exc_info=None
        )
        result = formatter.format(record)
        assert isinstance(result, str)
        assert "hello dev" in result

    def test_includes_level_name(self):
        from mindyarn.logging import DevFormatter

        formatter = DevFormatter()
        record = logging.LogRecord(
            name="test", level=logging.WARNING, pathname="", lineno=0,
            msg="warn msg", args=(), exc_info=None
        )
        result = formatter.format(record)
        assert "WARNING" in result


# ---------------------------------------------------------------------------
# BoundLogger
# ---------------------------------------------------------------------------


class TestBoundLogger:
    def _make_logger_with_capture(self, name: str = "test.bound") -> tuple:
        from mindyarn.logging import BoundLogger
        buf = StringIO()
        handler = logging.StreamHandler(buf)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        raw = logging.getLogger(name)
        raw.setLevel(logging.DEBUG)
        raw.handlers = [handler]
        raw.propagate = False
        return BoundLogger(raw), buf, raw

    def test_debug_emits_record(self):
        bound, buf, raw = self._make_logger_with_capture("test.bd.debug")
        bound.debug("debug msg")
        raw.handlers = []
        assert "debug msg" in buf.getvalue()

    def test_info_emits_record(self):
        bound, buf, raw = self._make_logger_with_capture("test.bd.info")
        bound.info("info msg")
        raw.handlers = []
        assert "info msg" in buf.getvalue()

    def test_warning_emits_record(self):
        bound, buf, raw = self._make_logger_with_capture("test.bd.warning")
        bound.warning("warn msg")
        raw.handlers = []
        assert "warn msg" in buf.getvalue()

    def test_error_emits_record(self):
        bound, buf, raw = self._make_logger_with_capture("test.bd.error")
        bound.error("err msg")
        raw.handlers = []
        assert "err msg" in buf.getvalue()

    def test_critical_emits_record(self):
        bound, buf, raw = self._make_logger_with_capture("test.bd.critical")
        bound.critical("crit msg")
        raw.handlers = []
        assert "crit msg" in buf.getvalue()

    def test_exception_includes_exc_info(self):
        from mindyarn.logging import BoundLogger, JsonFormatter
        buf = StringIO()
        handler = logging.StreamHandler(buf)
        handler.setFormatter(JsonFormatter())
        raw = logging.getLogger("test.bd.exception")
        raw.setLevel(logging.DEBUG)
        raw.handlers = [handler]
        raw.propagate = False
        bound = BoundLogger(raw)
        try:
            raise RuntimeError("test error")
        except RuntimeError:
            bound.exception("something failed")
        raw.handlers = []
        rec = json.loads(buf.getvalue().strip())
        assert "exception" in rec
        assert rec["exception"]["type"] == "RuntimeError"

    def test_name_property(self):
        from mindyarn.logging import BoundLogger
        raw = logging.getLogger("test.bd.name")
        bound = BoundLogger(raw)
        assert bound.name == "test.bd.name"

    def test_is_enabled_for(self):
        from mindyarn.logging import BoundLogger
        raw = logging.getLogger("test.bd.enabled")
        raw.setLevel(logging.WARNING)
        bound = BoundLogger(raw)
        assert bound.isEnabledFor(logging.WARNING)
        assert not bound.isEnabledFor(logging.DEBUG)

    def test_below_level_not_emitted(self):
        from mindyarn.logging import BoundLogger
        buf = StringIO()
        handler = logging.StreamHandler(buf)
        raw = logging.getLogger("test.bd.filtered")
        raw.setLevel(logging.ERROR)
        raw.handlers = [handler]
        raw.propagate = False
        bound = BoundLogger(raw)
        bound.debug("should not appear")
        bound.info("also not appear")
        raw.handlers = []
        assert buf.getvalue() == ""


# ---------------------------------------------------------------------------
# RequestContext
# ---------------------------------------------------------------------------


class TestRequestContext:
    @pytest.mark.asyncio
    async def test_async_context_sets_trace_id(self):
        from mindyarn.logging import RequestContext, get_current_trace_id

        async with RequestContext(trace_id="fixed-trace-id"):
            assert get_current_trace_id() == "fixed-trace-id"

    @pytest.mark.asyncio
    async def test_async_context_auto_generates_trace_id(self):
        from mindyarn.logging import RequestContext, get_current_trace_id

        async with RequestContext() as ctx:
            tid = get_current_trace_id()
            assert tid is not None
            assert len(tid) > 0
            assert tid == ctx.trace_id

    @pytest.mark.asyncio
    async def test_context_resets_after_exit(self):
        from mindyarn.logging import RequestContext, get_current_trace_id

        assert get_current_trace_id() is None
        async with RequestContext(trace_id="temporary"):
            assert get_current_trace_id() == "temporary"
        assert get_current_trace_id() is None

    @pytest.mark.asyncio
    async def test_customer_id_set_and_cleared(self):
        from mindyarn.logging import RequestContext, get_current_customer_id

        assert get_current_customer_id() is None
        async with RequestContext(customer_id="cust-99"):
            assert get_current_customer_id() == "cust-99"
        assert get_current_customer_id() is None

    @pytest.mark.asyncio
    async def test_optional_fields_not_required(self):
        from mindyarn.logging import RequestContext, get_current_customer_id

        async with RequestContext(trace_id="t1"):
            assert get_current_customer_id() is None

    def test_to_dict_contains_all_keys(self):
        from mindyarn.logging import RequestContext

        ctx = RequestContext(
            trace_id="trace1",
            span_id="span1",
            customer_id="cust-1",
            agent_id="agent-1",
            request_id="req-1",
            user_id="user-1",
        )
        d = ctx.to_dict()
        assert d["trace_id"] == "trace1"
        assert d["span_id"] == "span1"
        assert d["customer_id"] == "cust-1"
        assert d["agent_id"] == "agent-1"
        assert d["request_id"] == "req-1"
        assert d["user_id"] == "user-1"

    def test_to_dict_nones_for_unset_optional(self):
        from mindyarn.logging import RequestContext

        ctx = RequestContext(trace_id="t")
        d = ctx.to_dict()
        assert d["customer_id"] is None
        assert d["agent_id"] is None

    def test_reset_clears_context(self):
        from mindyarn.logging import RequestContext, _trace_id_var

        # Use the sync reset() method outside async
        ctx = RequestContext(trace_id="sync-trace")
        import asyncio
        # We need to set the context synchronously for testing reset()
        token = _trace_id_var.set("sync-trace")
        ctx._tokens = [token]
        assert _trace_id_var.get() == "sync-trace"
        ctx.reset()
        assert _trace_id_var.get() is None

    @pytest.mark.asyncio
    async def test_nested_contexts_restore_outer(self):
        from mindyarn.logging import RequestContext, get_current_trace_id

        async with RequestContext(trace_id="outer"):
            assert get_current_trace_id() == "outer"
            async with RequestContext(trace_id="inner"):
                assert get_current_trace_id() == "inner"
            assert get_current_trace_id() == "outer"


# ---------------------------------------------------------------------------
# configure_logging
# ---------------------------------------------------------------------------


class TestConfigureLogging:
    def setup_method(self):
        # Save root logger state
        root = logging.getLogger()
        self._orig_handlers = root.handlers[:]
        self._orig_level = root.level
        mindyarn_log = logging.getLogger("mindyarn")
        self._orig_my_level = mindyarn_log.level

    def teardown_method(self):
        root = logging.getLogger()
        root.handlers = self._orig_handlers
        root.setLevel(self._orig_level)
        logging.getLogger("mindyarn").setLevel(self._orig_my_level)

    def test_json_mode_attaches_json_formatter(self):
        from mindyarn.logging import configure_logging, JsonFormatter

        configure_logging(level="DEBUG", json_logs=True)
        root = logging.getLogger()
        assert any(isinstance(h.formatter, JsonFormatter) for h in root.handlers)

    def test_dev_mode_attaches_dev_formatter(self):
        from mindyarn.logging import configure_logging, DevFormatter

        configure_logging(level="DEBUG", json_logs=False)
        root = logging.getLogger()
        assert any(isinstance(h.formatter, DevFormatter) for h in root.handlers)

    def test_mindyarn_logger_level_set(self):
        from mindyarn.logging import configure_logging

        configure_logging(level="DEBUG", json_logs=False)
        assert logging.getLogger("mindyarn").level == logging.DEBUG

    def test_root_logger_level_set_to_third_party_level(self):
        from mindyarn.logging import configure_logging

        configure_logging(level="DEBUG", json_logs=False, third_party_level="ERROR")
        assert logging.getLogger().level == logging.ERROR

    def test_stream_handler_added(self):
        from mindyarn.logging import configure_logging

        configure_logging(level="INFO", json_logs=True)
        root = logging.getLogger()
        stream_handlers = [h for h in root.handlers if isinstance(h, logging.StreamHandler)
                           and not isinstance(h, logging.FileHandler)]
        assert len(stream_handlers) >= 1


# ---------------------------------------------------------------------------
# get_logger
# ---------------------------------------------------------------------------


class TestGetLogger:
    def test_returns_bound_logger(self):
        from mindyarn.logging import get_logger, BoundLogger

        logger = get_logger("test.get_logger")
        assert isinstance(logger, BoundLogger)

    def test_name_matches(self):
        from mindyarn.logging import get_logger

        logger = get_logger("mindyarn.test.module")
        assert logger.name == "mindyarn.test.module"

    def test_two_calls_same_name_same_underlying_logger(self):
        from mindyarn.logging import get_logger

        a = get_logger("test.same")
        b = get_logger("test.same")
        assert a._logger is b._logger


# ---------------------------------------------------------------------------
# Context accessors and set_context
# ---------------------------------------------------------------------------


class TestContextAccessors:
    def setup_method(self):
        from mindyarn.logging import (
            _trace_id_var, _customer_id_var, _span_id_var,
            _agent_id_var, _request_id_var, _user_id_var,
        )
        # Reset all context vars
        self._tokens = [
            _trace_id_var.set(None),
            _customer_id_var.set(None),
            _span_id_var.set(None),
            _agent_id_var.set(None),
            _request_id_var.set(None),
            _user_id_var.set(None),
        ]

    def teardown_method(self):
        for tok in reversed(self._tokens):
            tok.var.reset(tok)

    def test_get_current_trace_id_returns_none_by_default(self):
        from mindyarn.logging import get_current_trace_id
        assert get_current_trace_id() is None

    def test_get_current_customer_id_returns_none_by_default(self):
        from mindyarn.logging import get_current_customer_id
        assert get_current_customer_id() is None

    def test_set_context_trace_id(self):
        from mindyarn.logging import set_context, get_current_trace_id
        set_context(trace_id="set-trace")
        assert get_current_trace_id() == "set-trace"

    def test_set_context_customer_id(self):
        from mindyarn.logging import set_context, get_current_customer_id
        set_context(customer_id="set-cust")
        assert get_current_customer_id() == "set-cust"

    def test_set_context_partial_update(self):
        from mindyarn.logging import set_context, get_current_trace_id, get_current_customer_id
        set_context(trace_id="only-trace")
        assert get_current_trace_id() == "only-trace"
        assert get_current_customer_id() is None
