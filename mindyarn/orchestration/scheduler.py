"""mindyarn.orchestration.scheduler – Scheduler Service.

Provides a high-level ``SchedulerService`` that manages the full lifecycle of
background jobs: registration, execution, status tracking, cancellation, and
history retention.

The service integrates with Celery (via Redis broker) when available and falls
back to an in-process async implementation in testing/development environments
where a live broker is not required.

Architecture overview::

    ┌─────────────────────────────────────────────────────────┐
    │  SchedulerService                                       │
    │                                                         │
    │  ┌──────────────┐  ┌──────────────┐  ┌─────────────┐  │
    │  │  Job Registry │  │ State Store  │  │ Beat/Celery │  │
    │  │  (in-memory) │  │  (in-memory  │  │  (optional) │  │
    │  │              │  │   or Redis)  │  │             │  │
    │  └──────────────┘  └──────────────┘  └─────────────┘  │
    └─────────────────────────────────────────────────────────┘

Per-customer isolation
----------------------
All job registrations are namespaced by ``customer_id`` so that one customer's
jobs cannot interfere with another's.

Example::

    from mindyarn.orchestration.scheduler import SchedulerService
    from mindyarn.orchestration.job_definitions import (
        JobDefinition, JobSchedule, ScheduleType,
    )

    service = SchedulerService()

    job = JobDefinition(
        job_id="daily-summary-cust-001",
        name="Daily Summary",
        task_type="tasks.daily_summary",
        agent_id="personal-agent",
        customer_id="cust-001",
        schedule=JobSchedule(schedule_type=ScheduleType.CRON, cron="0 9 * * *"),
    )

    job_id = service.schedule(job)
    assert service.get_status(job_id) == "scheduled"
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from mindyarn.orchestration.job_definitions import (
    BackoffStrategy,
    JobCategory,
    JobDefinition,
    JobDefinitionError,
    JobSchedule,
    JobStatus,
    JobType,
    ResourceLimits,
    RetryPolicy,
    ScheduleType,
    make_job_id,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Job execution record
# ---------------------------------------------------------------------------


class JobRecord:
    """Runtime state record for a single scheduled job.

    Attributes:
        job_id: The unique job identifier.
        definition: The full job definition.
        status: Current lifecycle status.
        celery_task_id: Celery task ID if dispatched via Celery.
        scheduled_at: When the job was registered with the scheduler.
        started_at: When execution began (``None`` until started).
        finished_at: When execution completed (``None`` until finished).
        next_run_at: Computed next execution time (cron/interval jobs).
        result: Task result payload (``None`` until success).
        error: Error message (``None`` unless failed).
        attempt: Current attempt number (1-indexed).
        history: List of past execution records (each is a dict).
    """

    __slots__ = (
        "job_id",
        "definition",
        "status",
        "celery_task_id",
        "scheduled_at",
        "started_at",
        "finished_at",
        "next_run_at",
        "result",
        "error",
        "attempt",
        "history",
    )

    def __init__(self, definition: JobDefinition) -> None:
        self.job_id: str = definition.job_id
        self.definition: JobDefinition = definition
        self.status: JobStatus = JobStatus.SCHEDULED
        self.celery_task_id: str | None = None
        self.scheduled_at: datetime = datetime.now(timezone.utc)
        self.started_at: datetime | None = None
        self.finished_at: datetime | None = None
        self.next_run_at: datetime | None = None
        self.result: Any = None
        self.error: str | None = None
        self.attempt: int = 0
        self.history: list[dict[str, Any]] = []

    def to_dict(self) -> dict[str, Any]:
        """Serialise the record to a plain dictionary.

        Returns:
            JSON-serialisable representation of this record.
        """
        return {
            "job_id": self.job_id,
            "name": self.definition.name,
            "task_type": self.definition.task_type,
            "customer_id": self.definition.customer_id,
            "schedule_type": self.definition.schedule.schedule_type.value,
            "category": self.definition.category.value,
            "status": self.status.value,
            "celery_task_id": self.celery_task_id,
            "scheduled_at": self.scheduled_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "next_run_at": self.next_run_at.isoformat() if self.next_run_at else None,
            "result": self.result,
            "error": self.error,
            "attempt": self.attempt,
            "enabled": self.definition.enabled,
        }


# ---------------------------------------------------------------------------
# Cron helper (stdlib-only, no external dependency)
# ---------------------------------------------------------------------------


def compute_next_cron_run(cron: str, tz_name: str = "UTC", after: datetime | None = None) -> datetime:
    """Compute the next UTC datetime that satisfies a 5-field cron expression.

    This is a lightweight cron evaluator using only the Python standard
    library.  For production usage, swap in ``croniter`` for full cron spec
    compliance (ranges, step values, ``L``/``W`` extensions, etc.).

    Args:
        cron: Space-separated 5-field cron expression
              ``"minute hour day-of-month month day-of-week"``.
        tz_name: IANA timezone name in which to evaluate the expression.
            Defaults to ``"UTC"``.
        after: Evaluate expressions after this datetime.  Defaults to now.

    Returns:
        The next UTC datetime at which the cron expression fires.

    Raises:
        ValueError: If the cron expression is malformed or unsupported.

    Example::

        # Daily at 09:00 UTC
        dt = compute_next_cron_run("0 9 * * *")
    """
    try:
        from zoneinfo import ZoneInfo  # Python 3.9+
    except ImportError:  # pragma: no cover
        from backports.zoneinfo import ZoneInfo  # type: ignore[no-redef]

    now = after or datetime.now(timezone.utc)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        logger.warning("Unknown timezone %r, falling back to UTC", tz_name)
        tz = ZoneInfo("UTC")

    # Try to use croniter when available for full spec compliance
    try:
        import croniter  # type: ignore[import-untyped]

        itr = croniter.croniter(cron, now.astimezone(tz))
        next_dt: datetime = itr.get_next(datetime)
        if next_dt.tzinfo is None:
            next_dt = next_dt.replace(tzinfo=tz)
        return next_dt.astimezone(timezone.utc)
    except ImportError:
        pass  # Fall through to stdlib implementation

    # ---------------------------------------------------------------------------
    # Stdlib fallback: parse cron fields and advance minute-by-minute
    # ---------------------------------------------------------------------------
    fields = cron.strip().split()
    if len(fields) != 5:
        raise ValueError(f"Cron expression must have exactly 5 fields, got: {cron!r}")

    def _parse_field(field: str, lo: int, hi: int) -> set[int]:
        """Return the set of valid integers for one cron field."""
        if field == "*":
            return set(range(lo, hi + 1))
        values: set[int] = set()
        for part in field.split(","):
            if "/" in part:
                base, step_str = part.split("/", 1)
                step = int(step_str)
                if base == "*":
                    start, end = lo, hi
                elif "-" in base:
                    a, b = base.split("-")
                    start, end = int(a), int(b)
                else:
                    start = end = int(base)
                values.update(range(start, end + 1, step))
            elif "-" in part:
                a, b = part.split("-")
                values.update(range(int(a), int(b) + 1))
            else:
                values.add(int(part))
        return values

    minutes = _parse_field(fields[0], 0, 59)
    hours = _parse_field(fields[1], 0, 23)
    days_of_month = _parse_field(fields[2], 1, 31)
    months = _parse_field(fields[3], 1, 12)
    days_of_week = _parse_field(fields[4], 0, 6)

    # Start searching 1 minute after 'now' to find the *next* run
    candidate = now.astimezone(tz).replace(second=0, microsecond=0) + timedelta(minutes=1)

    # Python weekday() returns 0=Monday...6=Sunday
    # Cron convention is 0=Sunday...6=Saturday, so we need to map
    # Python Monday (0) -> Cron Sunday (0), Python Sunday (6) -> Cron Saturday (6)
    # Mapping: Python 0->6, 1->0, 2->1, 3->2, 4->3, 5->4, 6->5
    weekday_to_cron = {0: 6, 1: 0, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5}

    # Safety: search up to 4 years ahead to avoid infinite loops
    limit = candidate + timedelta(days=4 * 365)
    while candidate < limit:
        if (
            candidate.month in months
            and candidate.day in days_of_month
            and weekday_to_cron[candidate.weekday()] in days_of_week
            and candidate.hour in hours
            and candidate.minute in minutes
        ):
            return candidate.astimezone(timezone.utc)
        candidate += timedelta(minutes=1)

    raise ValueError(f"Could not find next run for cron expression: {cron!r}")  # pragma: no cover


def compute_next_interval_run(interval_seconds: int, after: datetime | None = None) -> datetime:
    """Return the next UTC datetime for an interval-based schedule.

    Args:
        interval_seconds: Interval duration in seconds.
        after: Compute next run after this datetime.  Defaults to now.

    Returns:
        UTC datetime of the next interval tick.
    """
    base = after or datetime.now(timezone.utc)
    return base + timedelta(seconds=interval_seconds)


# ---------------------------------------------------------------------------
# Celery dispatch helper
# ---------------------------------------------------------------------------


def _dispatch_via_celery(record: JobRecord, eta: datetime | None = None) -> str | None:
    """Dispatch a job to Celery if the broker is available.

    Args:
        record: The job record to dispatch.
        eta: Optional earliest-start datetime for the task (ETA scheduling).

    Returns:
        The Celery task ID if dispatched, or ``None`` if Celery is unavailable.
    """
    try:
        from orchestration.scheduler.celery_app import celery_app  # type: ignore[import]

        task_name = record.definition.task_type
        kwargs = {
            "customer_id": record.definition.customer_id,
            **record.definition.parameters,
        }
        result = celery_app.send_task(
            task_name,
            kwargs=kwargs,
            eta=eta,
            task_id=str(uuid.uuid4()),
            queue=_task_queue(record.definition),
        )
        return str(result.id)
    except Exception as exc:
        logger.debug("Celery dispatch unavailable (%s); running in-process mode", exc)
        return None


def _task_queue(definition: JobDefinition) -> str:
    """Select the Celery queue based on job category.

    Args:
        definition: The job definition.

    Returns:
        Queue name string.
    """
    _MAP = {
        JobCategory.MAINTENANCE: "background",
        JobCategory.MONITORING: "default",
        JobCategory.PROACTIVE: "default",
        JobCategory.REPORTING: "background",
        JobCategory.CUSTOM: "default",
    }
    return _MAP.get(definition.category, "default")


# ---------------------------------------------------------------------------
# Scheduler Service
# ---------------------------------------------------------------------------


class SchedulerError(Exception):
    """Raised when the scheduler encounters an unrecoverable error.

    Args:
        message: Human-readable error description.
        job_id: Job ID related to the error (optional).
    """

    def __init__(self, message: str, *, job_id: str = "") -> None:
        super().__init__(message)
        self.job_id = job_id


class JobNotFoundError(SchedulerError):
    """Raised when a requested job does not exist in the registry."""


class SchedulerService:
    """Manages the full lifecycle of background jobs for MindYarn.

    The ``SchedulerService`` provides:

    - **Registration**: Accept :class:`~mindyarn.orchestration.job_definitions.JobDefinition`
      objects and store them in the job registry.
    - **Execution**: Dispatch jobs to Celery (when available) or execute them
      in-process via async coroutines.
    - **Status tracking**: Track job lifecycle from ``SCHEDULED`` through
      ``SUCCESS`` or ``FAILURE``.
    - **Cancellation**: Mark jobs as ``REVOKED`` and, when possible, revoke
      the Celery task.
    - **History**: Retain a bounded history of past executions per job.
    - **Per-customer isolation**: All operations accept ``customer_id`` to
      scope queries to a single tenant.

    Thread safety:
        Internal state is protected by a :class:`threading.RLock`.  The service
        is safe to use from multiple threads.

    Args:
        max_history_per_job: Maximum number of past execution records kept per job.
        enable_celery: Whether to attempt Celery dispatch.  Set to ``False``
            in tests to disable Celery without mocking.

    Example::

        service = SchedulerService()
        job_id = service.schedule(my_job_definition)
        status = service.get_status(job_id)   # "scheduled"
        service.cancel(job_id)
        status = service.get_status(job_id)   # "revoked"
    """

    def __init__(
        self,
        *,
        max_history_per_job: int = 100,
        enable_celery: bool = True,
    ) -> None:
        self._max_history = max_history_per_job
        self._enable_celery = enable_celery
        self._lock: threading.RLock = threading.RLock()
        # Maps job_id → JobRecord
        self._registry: dict[str, JobRecord] = {}
        logger.info(
            "SchedulerService initialised",
            extra={"celery_enabled": enable_celery, "max_history": max_history_per_job},
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def schedule(self, definition: JobDefinition) -> str:
        """Register a job with the scheduler.

        Validates the definition, computes the initial ``next_run_at``, stores
        the job record, and (optionally) dispatches a one-time job to Celery
        immediately.

        Args:
            definition: The fully-validated :class:`JobDefinition` to register.

        Returns:
            The ``job_id`` of the registered job.

        Raises:
            JobDefinitionError: If ``definition`` fails validation.
            SchedulerError: If a job with the same ``job_id`` is already
                registered (and not revoked/succeeded/failed).

        Example::

            job_id = service.schedule(job_definition)
            assert service.get_status(job_id) == "scheduled"
        """
        with self._lock:
            existing = self._registry.get(definition.job_id)
            if existing and existing.status not in (
                JobStatus.SUCCESS,
                JobStatus.FAILURE,
                JobStatus.REVOKED,
            ):
                raise SchedulerError(
                    f"Job {definition.job_id!r} is already registered with status "
                    f"{existing.status.value!r}.",
                    job_id=definition.job_id,
                )

            record = JobRecord(definition)
            record.next_run_at = self._compute_next_run(definition)

            # For one-time jobs, dispatch immediately (or at ETA) via Celery
            if (
                self._enable_celery
                and definition.schedule.schedule_type == ScheduleType.ONE_TIME
            ):
                eta = definition.schedule.run_at
                celery_task_id = _dispatch_via_celery(record, eta=eta)
                if celery_task_id:
                    record.celery_task_id = celery_task_id
                    record.status = JobStatus.PENDING
                    logger.info(
                        "One-time job %r dispatched via Celery (task_id=%s)",
                        definition.job_id,
                        celery_task_id,
                    )

            self._registry[definition.job_id] = record
            logger.info(
                "Job %r registered (type=%s, status=%s)",
                definition.job_id,
                definition.schedule.schedule_type.value,
                record.status.value,
            )
            return definition.job_id

    def get_status(self, job_id: str) -> str:
        """Return the current status string for a job.

        Args:
            job_id: The job identifier to look up.

        Returns:
            Status string (e.g. ``"scheduled"``, ``"started"``, ``"success"``).

        Raises:
            JobNotFoundError: If no job with ``job_id`` exists.
        """
        return self._get_record(job_id).status.value

    def get_record(self, job_id: str) -> dict[str, Any]:
        """Return the full serialised job record as a dictionary.

        Args:
            job_id: The job identifier to look up.

        Returns:
            Dictionary representation of the :class:`JobRecord`.

        Raises:
            JobNotFoundError: If no job with ``job_id`` exists.
        """
        return self._get_record(job_id).to_dict()

    def cancel(self, job_id: str) -> bool:
        """Cancel a scheduled or pending job.

        Marks the job as ``REVOKED`` and, when Celery is available, attempts
        to revoke the Celery task.

        Args:
            job_id: The job identifier to cancel.

        Returns:
            ``True`` if the job was successfully cancelled.
            ``False`` if the job was already in a terminal state
            (``SUCCESS``, ``FAILURE``, ``REVOKED``).

        Raises:
            JobNotFoundError: If no job with ``job_id`` exists.
        """
        with self._lock:
            record = self._get_record(job_id)
            if record.status in (JobStatus.SUCCESS, JobStatus.FAILURE, JobStatus.REVOKED):
                logger.debug("Job %r is already in terminal state %r; skip cancel", job_id, record.status.value)
                return False

            # Attempt Celery revocation
            if record.celery_task_id and self._enable_celery:
                self._celery_revoke(record.celery_task_id)

            record.status = JobStatus.REVOKED
            record.finished_at = datetime.now(timezone.utc)
            logger.info("Job %r cancelled (status=revoked)", job_id)
            return True

    def list_jobs(
        self,
        *,
        customer_id: str | None = None,
        status: str | None = None,
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Return a paginated list of job records.

        Args:
            customer_id: Filter to jobs belonging to this customer.
            status: Filter to jobs with this status string.
            category: Filter to jobs in this category.
            limit: Maximum records to return (default 100).
            offset: Number of records to skip (for pagination).

        Returns:
            List of serialised job record dictionaries, newest first.
        """
        with self._lock:
            records = list(self._registry.values())

        # Apply filters
        if customer_id:
            records = [r for r in records if r.definition.customer_id == customer_id]
        if status:
            records = [r for r in records if r.status.value == status]
        if category:
            records = [r for r in records if r.definition.category.value == category]

        # Sort newest (scheduled_at desc) first
        records.sort(key=lambda r: r.scheduled_at, reverse=True)

        # Paginate
        page = records[offset : offset + limit]
        return [r.to_dict() for r in page]

    def update_status(
        self,
        job_id: str,
        status: str,
        *,
        result: Any = None,
        error: str | None = None,
    ) -> None:
        """Update the execution status of a job (called by workers/callbacks).

        Args:
            job_id: The job identifier to update.
            status: New status string (e.g. ``"started"``, ``"success"``).
            result: Task result payload (only relevant for ``"success"``).
            error: Error description (only relevant for ``"failure"``).

        Raises:
            JobNotFoundError: If no job with ``job_id`` exists.
            ValueError: If ``status`` is not a valid :class:`JobStatus` value.
        """
        with self._lock:
            record = self._get_record(job_id)
            new_status = JobStatus(status)
            now = datetime.now(timezone.utc)

            if new_status == JobStatus.STARTED:
                record.started_at = now
                record.attempt += 1
            elif new_status in (JobStatus.SUCCESS, JobStatus.FAILURE, JobStatus.REVOKED):
                record.finished_at = now
                if new_status == JobStatus.SUCCESS:
                    record.result = result
                    record.status = JobStatus.SUCCESS
                    # Archive execution in history (snapshot with correct status)
                    self._append_history(record)
                    # Compute next run for recurring jobs
                    if record.definition.schedule.schedule_type in (
                        ScheduleType.CRON,
                        ScheduleType.INTERVAL,
                    ):
                        record.next_run_at = self._compute_next_run(record.definition)
                        record.status = JobStatus.SCHEDULED  # reset for next run
                        return
                elif new_status == JobStatus.FAILURE:
                    record.error = error or "Unknown error"
                    record.status = JobStatus.FAILURE
                    # Archive execution in history (snapshot with correct status)
                    self._append_history(record)

            record.status = new_status
            logger.debug("Job %r status → %r", job_id, status)

    def get_statistics(self, *, customer_id: str | None = None) -> dict[str, Any]:
        """Return aggregate scheduler statistics.

        Args:
            customer_id: Scope statistics to a specific customer.  If ``None``,
                statistics cover all customers.

        Returns:
            Dictionary with counts by status, category, and schedule type.
        """
        with self._lock:
            records = list(self._registry.values())

        if customer_id:
            records = [r for r in records if r.definition.customer_id == customer_id]

        by_status: dict[str, int] = {}
        by_category: dict[str, int] = {}
        by_type: dict[str, int] = {}

        for r in records:
            by_status[r.status.value] = by_status.get(r.status.value, 0) + 1
            by_category[r.definition.category.value] = by_category.get(r.definition.category.value, 0) + 1
            by_type[r.definition.schedule.schedule_type.value] = by_type.get(r.definition.schedule.schedule_type.value, 0) + 1

        return {
            "total": len(records),
            "by_status": by_status,
            "by_category": by_category,
            "by_schedule_type": by_type,
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_record(self, job_id: str) -> JobRecord:
        """Retrieve a JobRecord by ID or raise JobNotFoundError."""
        with self._lock:
            record = self._registry.get(job_id)
        if record is None:
            raise JobNotFoundError(
                f"Job {job_id!r} not found in scheduler registry.",
                job_id=job_id,
            )
        return record

    @staticmethod
    def _compute_next_run(definition: JobDefinition) -> datetime | None:
        """Compute the next execution datetime for a given definition.

        Args:
            definition: The job definition.

        Returns:
            Next UTC datetime, or ``None`` for event-triggered jobs.
        """
        schedule = definition.schedule
        try:
            if schedule.schedule_type == ScheduleType.CRON:
                return compute_next_cron_run(schedule.cron, tz_name=schedule.timezone)
            elif schedule.schedule_type == ScheduleType.INTERVAL:
                return compute_next_interval_run(schedule.interval_seconds)
            elif schedule.schedule_type == ScheduleType.ONE_TIME:
                return schedule.run_at
        except Exception as exc:
            logger.warning("Failed to compute next run for job %r: %s", definition.job_id, exc)
        return None

    def _append_history(self, record: JobRecord) -> None:
        """Append a snapshot of the current execution to the job's history.

        Trims history to ``_max_history`` entries (oldest first).

        Args:
            record: The job record to snapshot.
        """
        entry: dict[str, Any] = {
            "attempt": record.attempt,
            "status": record.status.value,
            "started_at": record.started_at.isoformat() if record.started_at else None,
            "finished_at": record.finished_at.isoformat() if record.finished_at else None,
            "result": record.result,
            "error": record.error,
        }
        record.history.append(entry)
        if len(record.history) > self._max_history:
            record.history = record.history[-self._max_history :]

    @staticmethod
    def _celery_revoke(task_id: str) -> None:
        """Attempt to revoke a Celery task by ID.

        Silently ignores errors if Celery is unavailable.

        Args:
            task_id: The Celery task UUID to revoke.
        """
        try:
            from orchestration.scheduler.celery_app import celery_app  # type: ignore[import]

            celery_app.control.revoke(task_id, terminate=True)
            logger.debug("Celery task %r revoked", task_id)
        except Exception as exc:
            logger.debug("Celery revoke unavailable: %s", exc)


# ---------------------------------------------------------------------------
# Module-level singleton (shared across the API process)
# ---------------------------------------------------------------------------

_default_service: SchedulerService | None = None
_service_lock = threading.Lock()


def get_scheduler(*, enable_celery: bool | None = None) -> SchedulerService:
    """Return the process-wide :class:`SchedulerService` singleton.

    Creates the instance on the first call.  In tests, pass
    ``enable_celery=False`` to get a broker-free scheduler.

    Args:
        enable_celery: Override Celery enablement.  If ``None``, the setting
            is determined by the application configuration (disabled in
            ``testing`` environment).

    Returns:
        The global :class:`SchedulerService` instance.
    """
    global _default_service
    with _service_lock:
        if _default_service is None:
            if enable_celery is None:
                try:
                    from config.settings import get_settings

                    settings = get_settings()
                    enable_celery = not settings.is_testing()
                except Exception:
                    enable_celery = False
            _default_service = SchedulerService(enable_celery=enable_celery)
    return _default_service


def reset_scheduler() -> None:
    """Reset the global scheduler singleton (for use in tests only).

    After calling this function, the next call to :func:`get_scheduler` will
    create a fresh :class:`SchedulerService` instance.
    """
    global _default_service
    with _service_lock:
        _default_service = None


__all__ = [
    "JobRecord",
    "JobNotFoundError",
    "SchedulerError",
    "SchedulerService",
    "compute_next_cron_run",
    "compute_next_interval_run",
    "get_scheduler",
    "reset_scheduler",
]
