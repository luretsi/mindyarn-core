"""mindyarn.orchestration.tasks – High-level task definitions for MindYarn.

This module defines the *business logic* layer of MindYarn background tasks.
Each function here is a pure Python callable that can be:

* Invoked directly (in-process, without Celery) for testing or low-latency
  execution.
* Wrapped by a Celery task decorator in ``orchestration.scheduler.tasks`` for
  distributed, broker-backed execution.

Design principles:

* Each task accepts a ``customer_id`` as its first keyword argument for
  per-tenant isolation.
* Tasks return a structured dictionary with at least ``{"status": ...,
  "customer_id": ...}`` so results can be serialised to JSON by Celery's
  result backend.
* All tasks log at ``INFO`` level on entry and ``DEBUG`` level for internal
  steps.

Task categories (Spec F-004)
-----------------------------
| Category    | Tasks                                            |
|-------------|--------------------------------------------------|
| Maintenance | ``run_memory_cleanup``, ``run_index_optimise``   |
| Monitoring  | ``run_check_emails``, ``run_check_calendar``     |
| Proactive   | ``run_generate_insights``                        |
| Reporting   | ``run_daily_summary``, ``run_weekly_summary``    |

Example (direct call)::

    from mindyarn.orchestration.tasks import run_daily_summary

    result = run_daily_summary(customer_id="cust-001")
    assert result["status"] == "ok"
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Reporting tasks
# ---------------------------------------------------------------------------


def run_daily_summary(
    *,
    customer_id: str,
    include: list[str] | None = None,
    timezone_name: str = "UTC",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a daily activity summary for a customer.

    Queries the agent's memory for the day's events, asks the LLM to
    synthesise a concise summary, and stores it in the result backend.

    Spec reference: F-004 (Reporting category).

    Args:
        customer_id: The tenant identifier.
        include: Optional list of data sources to include (e.g.
            ``["calendar_events", "emails", "tasks"]``).
            Defaults to all available sources.
        timezone_name: IANA timezone for evaluating "today".  Defaults to
            ``"UTC"``.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with keys:
            * ``status``: ``"ok"`` or ``"error"``.
            * ``customer_id``: Echo of the input.
            * ``summary``: Generated summary text (stub placeholder).
            * ``generated_at``: ISO-8601 timestamp.
            * ``include``: Data sources consulted.
    """
    logger.info("run_daily_summary: start (customer_id=%r)", customer_id)
    _include = include or ["calendar_events", "emails", "tasks", "notes"]

    # TODO Phase 1: query ChromaDB for day's events scoped to customer_id
    # TODO Phase 1: call LiteLLM to generate natural-language summary
    # TODO Phase 1: store result via notification channel from JobOutput config

    result: dict[str, Any] = {
        "status": "ok",
        "customer_id": customer_id,
        "summary": f"Daily summary for {customer_id} (stub — full LLM generation in Phase 1)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "include": _include,
    }
    logger.info("run_daily_summary: done (customer_id=%r)", customer_id)
    return result


def run_weekly_summary(
    *,
    customer_id: str,
    week_offset: int = 0,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a weekly activity summary for a customer.

    Args:
        customer_id: The tenant identifier.
        week_offset: 0 = current week, -1 = last week, etc.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, summary text, and timestamps.
    """
    logger.info("run_weekly_summary: start (customer_id=%r, week_offset=%d)", customer_id, week_offset)

    # TODO Phase 1: Implement weekly aggregation across agent memory
    return {
        "status": "ok",
        "customer_id": customer_id,
        "summary": f"Weekly summary for {customer_id}, week_offset={week_offset} (stub)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "week_offset": week_offset,
    }


# ---------------------------------------------------------------------------
# Maintenance tasks
# ---------------------------------------------------------------------------


def run_memory_cleanup(
    *,
    customer_id: str,
    retention_days: int = 90,
    min_importance: float = 0.3,
    **kwargs: Any,
) -> dict[str, Any]:
    """Remove expired or low-importance memory entries for a customer.

    Spec reference: F-004 (Maintenance category).

    Args:
        customer_id: The tenant identifier.
        retention_days: Memory entries older than this are eligible for pruning.
        min_importance: Entries with importance score below this threshold are
            removed if they have exceeded ``retention_days``.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, and the number of entries removed.
    """
    logger.info(
        "run_memory_cleanup: start (customer_id=%r, retention_days=%d, min_importance=%.2f)",
        customer_id,
        retention_days,
        min_importance,
    )

    # TODO Phase 1: Query ChromaDB for entries matching prune criteria
    # TODO Phase 1: Delete qualifying entries and update collection metadata

    result: dict[str, Any] = {
        "status": "ok",
        "customer_id": customer_id,
        "entries_removed": 0,  # stub — no ChromaDB connected yet
        "retention_days": retention_days,
        "min_importance": min_importance,
        "cleaned_at": datetime.now(timezone.utc).isoformat(),
    }
    logger.info("run_memory_cleanup: done (customer_id=%r, removed=0)", customer_id)
    return result


def run_index_optimise(
    *,
    customer_id: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """Optimise the vector store index for a customer.

    Triggers ChromaDB compaction and updates HNSW index parameters for
    improved query performance.

    Args:
        customer_id: The tenant identifier.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status and timing information.
    """
    logger.info("run_index_optimise: start (customer_id=%r)", customer_id)

    # TODO Phase 1: Trigger ChromaDB compaction for customer namespace

    return {
        "status": "ok",
        "customer_id": customer_id,
        "optimised_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Monitoring tasks
# ---------------------------------------------------------------------------


def run_check_emails(
    *,
    customer_id: str,
    max_fetch: int = 50,
    **kwargs: Any,
) -> dict[str, Any]:
    """Poll the connected email integration for new messages.

    Spec reference: F-004 (Monitoring category).

    Args:
        customer_id: The tenant identifier.
        max_fetch: Maximum number of new messages to retrieve per run.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, and count of new messages found.
    """
    logger.info("run_check_emails: start (customer_id=%r, max_fetch=%d)", customer_id, max_fetch)

    # TODO Phase 1: Connect to email integration for customer
    # TODO Phase 1: Fetch unread messages, parse, and store in memory

    return {
        "status": "ok",
        "customer_id": customer_id,
        "new_messages": 0,  # stub
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def run_check_calendar(
    *,
    customer_id: str,
    lookahead_hours: int = 24,
    **kwargs: Any,
) -> dict[str, Any]:
    """Sync upcoming calendar events for a customer.

    Args:
        customer_id: The tenant identifier.
        lookahead_hours: How far ahead (in hours) to fetch events.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, and count of synced events.
    """
    logger.info(
        "run_check_calendar: start (customer_id=%r, lookahead_hours=%d)",
        customer_id,
        lookahead_hours,
    )

    # TODO Phase 1: Connect to calendar integration (Google/Outlook) for customer
    # TODO Phase 1: Upsert events into agent memory

    return {
        "status": "ok",
        "customer_id": customer_id,
        "events_synced": 0,  # stub
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def run_check_rss(
    *,
    customer_id: str,
    feed_urls: list[str] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Fetch new items from configured RSS/Atom feeds for a customer.

    Args:
        customer_id: The tenant identifier.
        feed_urls: Optional list of feed URLs to check.  If ``None``, uses the
            feeds stored in the customer's configuration.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, and count of new items.
    """
    logger.info("run_check_rss: start (customer_id=%r)", customer_id)

    # TODO Phase 1: Fetch RSS feeds and store new items in memory

    return {
        "status": "ok",
        "customer_id": customer_id,
        "new_items": 0,  # stub
        "feed_urls": feed_urls or [],
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Proactive tasks
# ---------------------------------------------------------------------------


def run_generate_insights(
    *,
    customer_id: str,
    lookback_days: int = 7,
    **kwargs: Any,
) -> dict[str, Any]:
    """Analyse recent memory entries and generate proactive insights.

    Spec reference: F-004 (Proactive category).

    Args:
        customer_id: The tenant identifier.
        lookback_days: How many days of memory to analyse.
        **kwargs: Reserved for forward-compatibility.

    Returns:
        Dictionary with status, customer_id, and list of insight strings.
    """
    logger.info(
        "run_generate_insights: start (customer_id=%r, lookback_days=%d)",
        customer_id,
        lookback_days,
    )

    # TODO Phase 1: Retrieve recent memories, cluster, and generate insights via LLM

    return {
        "status": "ok",
        "customer_id": customer_id,
        "insights": [],  # stub — no LLM connected yet
        "lookback_days": lookback_days,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Task dispatcher
# ---------------------------------------------------------------------------

#: Maps task_type string → callable for direct (non-Celery) invocation.
TASK_REGISTRY: dict[str, Any] = {
    "tasks.daily_summary": run_daily_summary,
    "tasks.weekly_summary": run_weekly_summary,
    "tasks.memory_cleanup": run_memory_cleanup,
    "tasks.index_optimise": run_index_optimise,
    "tasks.check_emails": run_check_emails,
    "tasks.check_calendar": run_check_calendar,
    "tasks.check_rss": run_check_rss,
    "tasks.generate_insights": run_generate_insights,
}


def dispatch_task(
    task_type: str,
    *,
    customer_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch a task by name using the in-process task registry.

    This is the synchronous fallback used when Celery is not available.  It
    executes the task in the calling thread (no queuing or retry).

    Args:
        task_type: The registered task name (e.g. ``"tasks.daily_summary"``).
        customer_id: The tenant identifier forwarded to the task.
        parameters: Additional keyword arguments forwarded to the task.

    Returns:
        The task's return value.

    Raises:
        ValueError: If ``task_type`` is not in the task registry.
    """
    fn = TASK_REGISTRY.get(task_type)
    if fn is None:
        raise ValueError(
            f"Unknown task type {task_type!r}. "
            f"Registered tasks: {list(TASK_REGISTRY.keys())}"
        )
    kwargs: dict[str, Any] = {"customer_id": customer_id, **(parameters or {})}
    return fn(**kwargs)  # type: ignore[no-any-return]


__all__ = [
    "TASK_REGISTRY",
    "dispatch_task",
    "run_check_calendar",
    "run_check_emails",
    "run_check_rss",
    "run_daily_summary",
    "run_generate_insights",
    "run_index_optimise",
    "run_memory_cleanup",
    "run_weekly_summary",
]
