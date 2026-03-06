"""mindyarn.orchestration – Orchestration layer: Scheduler Service and Job Definitions.

This package implements Phase 1.3 of the MindYarn AI Agent Framework:

* **Scheduler Service** (``scheduler``) — Celery-backed cron, interval, one-time,
  and event-triggered job scheduling (Spec Section 7.1).
* **Job Definitions** (``job_definitions``) — validated job schema dataclasses.
* **Tasks** (``tasks``) — business-logic task implementations and registry.

Example usage::

    from mindyarn.orchestration.scheduler import SchedulerService

    scheduler = SchedulerService()
    job_id = scheduler.schedule("daily_summary", cron="0 9 * * *", customer_id="cust-1")
    assert scheduler.get_status(job_id) == "scheduled"
"""

from __future__ import annotations

from mindyarn.orchestration.job_definitions import (
    JobCategory,
    JobDefinition,
    JobSchedule,
    JobStatus,
    JobType,
    RetryPolicy,
    ScheduleType,
)
from mindyarn.orchestration.scheduler import (
    JobNotFoundError,
    JobRecord,
    SchedulerError,
    SchedulerService,
    get_scheduler,
    reset_scheduler,
)
from mindyarn.orchestration.tasks import (
    TASK_REGISTRY,
    dispatch_task,
)

__all__ = [
    # job_definitions
    "JobCategory",
    "JobDefinition",
    "JobSchedule",
    "JobStatus",
    "JobType",
    "RetryPolicy",
    "ScheduleType",
    # scheduler
    "JobNotFoundError",
    "JobRecord",
    "SchedulerError",
    "SchedulerService",
    "get_scheduler",
    "reset_scheduler",
    # tasks
    "TASK_REGISTRY",
    "dispatch_task",
]
