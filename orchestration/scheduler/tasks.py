"""
Celery Task Definitions — Phase 0 stubs
=========================================
Background task definitions for the MindYarn scheduler.
Full implementation: Phase 1/2.
"""

from __future__ import annotations

from orchestration.scheduler.celery_app import celery_app


@celery_app.task(
    bind=True,
    name="tasks.daily_summary",
    queue="background",
    max_retries=3,
    default_retry_delay=60,
)
def daily_summary(self, customer_id: str) -> dict[str, str]:  # type: ignore[type-arg]
    """
    Generate a daily activity summary for a customer.
    Spec Reference: F-004, Job Category: Reporting.
    Phase 0 stub — full implementation in Phase 1.
    """
    # TODO Phase 1: Query agent memory for day's events
    # TODO Phase 1: Call LiteLLM to generate summary
    # TODO Phase 1: Send notification to user
    return {"status": "stub", "customer_id": customer_id}


@celery_app.task(
    bind=True,
    name="tasks.memory_cleanup",
    queue="background",
    max_retries=2,
)
def memory_cleanup(self, customer_id: str) -> dict[str, str]:  # type: ignore[type-arg]
    """
    Clean up expired memory entries for a customer.
    Spec Reference: F-004, Job Category: Maintenance.
    Phase 0 stub.
    """
    # TODO Phase 1: Query ChromaDB for expired entries
    # TODO Phase 1: Delete low-importance memories past retention
    return {"status": "stub", "customer_id": customer_id}
