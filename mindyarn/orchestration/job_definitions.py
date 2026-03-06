"""mindyarn.orchestration.job_definitions – Job schema and lifecycle types.

Defines the validated dataclasses and enumerations used by the Scheduler
Service to represent scheduled jobs, their execution parameters, retry
policies, and lifecycle status.

Job Definition Schema (Spec Section 7.1)::

    job:
      id: "daily-summary"
      type: scheduled
      schedule:
        cron: "0 9 * * *"
        timezone: "user_local"
      agent: "personal-agent"
      task:
        type: "generate_summary"
        parameters:
          include: [calendar_events, emails, ...]
      retry:
        max_attempts: 3
        backoff: exponential
      limits:
        timeout_seconds: 300
        max_tokens: 10000

Example::

    from mindyarn.orchestration.job_definitions import (
        JobDefinition, JobSchedule, RetryPolicy, ScheduleType, JobCategory,
    )

    schedule = JobSchedule(schedule_type=ScheduleType.CRON, cron="0 9 * * *")
    retry = RetryPolicy(max_attempts=3)
    job = JobDefinition(
        job_id="daily-summary",
        name="Daily Activity Summary",
        task_type="generate_summary",
        agent_id="personal-agent",
        customer_id="cust-001",
        schedule=schedule,
        retry=retry,
        category=JobCategory.REPORTING,
    )
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class ScheduleType(str, Enum):
    """How a job recurrence is expressed.

    Attributes:
        CRON: Standard cron expression (e.g. ``"0 9 * * *"``).
        INTERVAL: Fixed time interval (e.g. every 30 minutes).
        ONE_TIME: Single execution at a specific datetime.
        EVENT_TRIGGERED: Fired in response to a system event.
    """

    CRON = "cron"
    INTERVAL = "interval"
    ONE_TIME = "one_time"
    EVENT_TRIGGERED = "event_triggered"


class JobStatus(str, Enum):
    """Runtime lifecycle status of a job execution.

    Attributes:
        SCHEDULED: Job is registered and waiting to run.
        PENDING: Job has been submitted to Celery but not yet started.
        STARTED: Job is currently executing.
        SUCCESS: Job completed without errors.
        FAILURE: Job raised an unhandled exception.
        REVOKED: Job was explicitly cancelled before execution.
        RETRY: Job failed but will be retried.
    """

    SCHEDULED = "scheduled"
    PENDING = "pending"
    STARTED = "started"
    SUCCESS = "success"
    FAILURE = "failure"
    REVOKED = "revoked"
    RETRY = "retry"


class JobCategory(str, Enum):
    """Broad category describing the job's purpose (Spec F-004).

    Attributes:
        MAINTENANCE: Memory cleanup, index optimisation, housekeeping.
        MONITORING: Polling emails, RSS feeds, calendar events.
        PROACTIVE: Insight generation, action suggestions.
        REPORTING: Daily / weekly activity summaries.
        CUSTOM: User-defined or uncategorised jobs.
    """

    MAINTENANCE = "maintenance"
    MONITORING = "monitoring"
    PROACTIVE = "proactive"
    REPORTING = "reporting"
    CUSTOM = "custom"


class JobType(str, Enum):
    """Execution type discriminator.

    Attributes:
        SCHEDULED: Driven by a schedule (cron / interval / one-time).
        REACTIVE: Triggered by an external event.
        MANUAL: Triggered programmatically (ad-hoc).
    """

    SCHEDULED = "scheduled"
    REACTIVE = "reactive"
    MANUAL = "manual"


class BackoffStrategy(str, Enum):
    """Retry delay growth strategy.

    Attributes:
        FIXED: Constant delay between retries.
        LINEAR: Delay grows linearly (``attempt * base_delay``).
        EXPONENTIAL: Delay doubles each retry (``base_delay * 2^attempt``).
    """

    FIXED = "fixed"
    LINEAR = "linear"
    EXPONENTIAL = "exponential"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class JobDefinitionError(Exception):
    """Raised when a job definition fails validation.

    Args:
        message: Human-readable description of the validation failure.
        job_id: Optional job identifier related to the error.
    """

    def __init__(self, message: str, *, job_id: str = "") -> None:
        super().__init__(message)
        self.job_id = job_id


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class RetryPolicy:
    """Retry configuration for a scheduled job.

    Attributes:
        max_attempts: Maximum total execution attempts (including the first).
            ``1`` means no retries; ``0`` means unlimited (not recommended).
        backoff: Delay growth strategy between retries.
        base_delay_seconds: Delay (in seconds) before the first retry.
        max_delay_seconds: Upper cap on retry delay regardless of backoff
            multiplier. Defaults to 1 hour.
        retry_on: Exception class names that should trigger a retry.
            An empty list means *all* exceptions trigger a retry.

    Example::

        RetryPolicy(max_attempts=3, backoff=BackoffStrategy.EXPONENTIAL)
        # → attempt 1 immediately, retry after 60s, retry after 120s
    """

    max_attempts: int = 3
    backoff: BackoffStrategy = BackoffStrategy.EXPONENTIAL
    base_delay_seconds: int = 60
    max_delay_seconds: int = 3600
    retry_on: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.max_attempts < 0:
            raise JobDefinitionError(
                f"max_attempts must be >= 0, got {self.max_attempts}"
            )
        if self.base_delay_seconds < 1:
            raise JobDefinitionError(
                f"base_delay_seconds must be >= 1, got {self.base_delay_seconds}"
            )

    def compute_delay(self, attempt: int) -> int:
        """Return the delay in seconds before *attempt* (1-indexed).

        Args:
            attempt: Which retry attempt this is (1 = first retry).

        Returns:
            Seconds to wait before executing the attempt.
        """
        if attempt <= 1:
            return 0  # First attempt runs immediately
        retry_num = attempt - 1  # number of retries so far
        if self.backoff == BackoffStrategy.FIXED:
            delay = self.base_delay_seconds
        elif self.backoff == BackoffStrategy.LINEAR:
            delay = self.base_delay_seconds * retry_num
        else:  # EXPONENTIAL
            delay = self.base_delay_seconds * (2 ** (retry_num - 1))
        return min(delay, self.max_delay_seconds)


@dataclass
class ResourceLimits:
    """Resource constraints applied during job execution.

    Attributes:
        timeout_seconds: Hard wall-clock time limit. ``0`` means no limit.
        max_tokens: Maximum LLM tokens the job may consume. ``0`` = no limit.
        max_memory_mb: Memory cap in megabytes. ``0`` = no limit.
        max_cpu_percent: CPU usage cap (0–100). ``0`` = no limit.
    """

    timeout_seconds: int = 300
    max_tokens: int = 10_000
    max_memory_mb: int = 0
    max_cpu_percent: int = 0


@dataclass
class JobSchedule:
    """Execution timing specification for a job.

    Attributes:
        schedule_type: How the schedule is expressed.
        cron: Cron expression (required when ``schedule_type == CRON``).
        interval_seconds: Interval length in seconds (required for INTERVAL).
        run_at: Exact datetime for one-time execution (required for ONE_TIME).
        timezone: IANA timezone string for cron evaluation. Defaults to UTC.
        event_name: Name of the triggering system event (EVENT_TRIGGERED).
        start_at: Earliest datetime from which the schedule is active.
        end_at: Datetime after which the schedule is no longer active.

    Example::

        JobSchedule(schedule_type=ScheduleType.CRON, cron="0 9 * * *")
        JobSchedule(schedule_type=ScheduleType.INTERVAL, interval_seconds=1800)
        JobSchedule(
            schedule_type=ScheduleType.ONE_TIME,
            run_at=datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc),
        )
    """

    schedule_type: ScheduleType = ScheduleType.CRON
    cron: str = ""
    interval_seconds: int = 0
    run_at: datetime | None = None
    timezone: str = "UTC"
    event_name: str = ""
    start_at: datetime | None = None
    end_at: datetime | None = None

    # Regex for basic cron expression validation: 5 whitespace-separated fields
    _CRON_RE: re.Pattern[str] = re.compile(
        r"^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)$"
    )

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Validate fields according to the chosen schedule type.

        Raises:
            JobDefinitionError: If required fields are missing or invalid.
        """
        if self.schedule_type == ScheduleType.CRON:
            if not self.cron:
                raise JobDefinitionError(
                    "cron expression is required for CRON schedule type"
                )
            if not self._CRON_RE.match(self.cron.strip()):
                raise JobDefinitionError(
                    f"Invalid cron expression: {self.cron!r}. "
                    "Expected 5 space-separated fields."
                )

        elif self.schedule_type == ScheduleType.INTERVAL:
            if self.interval_seconds <= 0:
                raise JobDefinitionError(
                    f"interval_seconds must be > 0 for INTERVAL schedule, "
                    f"got {self.interval_seconds}"
                )

        elif self.schedule_type == ScheduleType.ONE_TIME:
            if self.run_at is None:
                raise JobDefinitionError(
                    "run_at datetime is required for ONE_TIME schedule type"
                )

        elif self.schedule_type == ScheduleType.EVENT_TRIGGERED:
            if not self.event_name:
                raise JobDefinitionError(
                    "event_name is required for EVENT_TRIGGERED schedule type"
                )


@dataclass
class JobOutput:
    """Specification for how job results should be delivered.

    Attributes:
        output_type: Delivery mechanism (e.g. ``"notification"``, ``"store"``).
        channels: Notification channels (``["in_app", "email"]``).
        store_result: Whether to persist the result in the job history.
        result_ttl_seconds: How long to keep the stored result.
    """

    output_type: str = "store"
    channels: list[str] = field(default_factory=list)
    store_result: bool = True
    result_ttl_seconds: int = 86_400  # 24 hours


@dataclass
class JobDefinition:
    """Complete, validated definition of a scheduled job.

    This is the canonical representation used by the Scheduler Service to
    register, persist, and execute jobs.

    Attributes:
        job_id: Globally unique job identifier (snake_case slug).
        name: Human-readable display name.
        task_type: Celery task name or callable identifier.
        agent_id: Target agent that will execute the task.
        customer_id: Customer this job belongs to (multi-tenant isolation).
        schedule: Execution timing specification.
        category: Broad job category for grouping and monitoring.
        job_type: Execution type discriminator.
        parameters: Keyword arguments forwarded to the task.
        retry: Retry policy for failed executions.
        limits: Resource caps for this job.
        output: Result delivery specification.
        enabled: Whether the job should be scheduled on registration.
        metadata: Arbitrary key-value pairs for downstream use.
        created_at: UTC creation timestamp (auto-set).
        updated_at: UTC last-modified timestamp (auto-set).

    Example::

        job = JobDefinition(
            job_id="daily-summary-cust-001",
            name="Daily Activity Summary",
            task_type="tasks.daily_summary",
            agent_id="personal-agent-001",
            customer_id="cust-001",
            schedule=JobSchedule(schedule_type=ScheduleType.CRON, cron="0 9 * * *"),
            category=JobCategory.REPORTING,
        )
    """

    job_id: str
    name: str
    task_type: str
    agent_id: str
    customer_id: str
    schedule: JobSchedule
    category: JobCategory = JobCategory.CUSTOM
    job_type: JobType = JobType.SCHEDULED
    parameters: dict[str, Any] = field(default_factory=dict)
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    limits: ResourceLimits = field(default_factory=ResourceLimits)
    output: JobOutput = field(default_factory=JobOutput)
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        self._validate()

    def _validate(self) -> None:
        """Validate all required fields.

        Raises:
            JobDefinitionError: If any required field is missing or invalid.
        """
        if not self.job_id:
            raise JobDefinitionError("job_id must not be empty")
        if not self.name:
            raise JobDefinitionError("name must not be empty", job_id=self.job_id)
        if not self.task_type:
            raise JobDefinitionError("task_type must not be empty", job_id=self.job_id)
        if not self.customer_id:
            raise JobDefinitionError("customer_id must not be empty", job_id=self.job_id)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the definition to a plain dictionary.

        Returns:
            JSON-serialisable dictionary representation of this job.
        """
        return {
            "job_id": self.job_id,
            "name": self.name,
            "task_type": self.task_type,
            "agent_id": self.agent_id,
            "customer_id": self.customer_id,
            "schedule_type": self.schedule.schedule_type.value,
            "cron": self.schedule.cron,
            "interval_seconds": self.schedule.interval_seconds,
            "timezone": self.schedule.timezone,
            "category": self.category.value,
            "job_type": self.job_type.value,
            "parameters": self.parameters,
            "max_attempts": self.retry.max_attempts,
            "timeout_seconds": self.limits.timeout_seconds,
            "enabled": self.enabled,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobDefinition":
        """Reconstruct a :class:`JobDefinition` from a plain dictionary.

        Args:
            data: Dictionary as produced by :meth:`to_dict` or similar.

        Returns:
            A fully-constructed :class:`JobDefinition`.

        Raises:
            JobDefinitionError: If required keys are missing.
        """
        try:
            schedule_type = ScheduleType(data["schedule_type"])
            schedule = JobSchedule(
                schedule_type=schedule_type,
                cron=data.get("cron", ""),
                interval_seconds=int(data.get("interval_seconds", 0)),
                timezone=data.get("timezone", "UTC"),
                run_at=datetime.fromisoformat(data["run_at"])
                if data.get("run_at")
                else None,
                event_name=data.get("event_name", ""),
            )
            retry = RetryPolicy(
                max_attempts=int(data.get("max_attempts", 3)),
            )
            limits = ResourceLimits(
                timeout_seconds=int(data.get("timeout_seconds", 300)),
                max_tokens=int(data.get("max_tokens", 10_000)),
            )
            return cls(
                job_id=data["job_id"],
                name=data["name"],
                task_type=data["task_type"],
                agent_id=data.get("agent_id", ""),
                customer_id=data["customer_id"],
                schedule=schedule,
                category=JobCategory(data.get("category", JobCategory.CUSTOM.value)),
                job_type=JobType(data.get("job_type", JobType.SCHEDULED.value)),
                parameters=data.get("parameters", {}),
                retry=retry,
                limits=limits,
                enabled=bool(data.get("enabled", True)),
                metadata=data.get("metadata", {}),
            )
        except KeyError as exc:
            raise JobDefinitionError(
                f"Missing required field in job definition: {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def make_job_id(base: str = "") -> str:
    """Generate a unique job identifier.

    Args:
        base: Optional prefix for the ID (e.g. ``"daily-summary"``).

    Returns:
        A unique string suitable for use as a job ID.
    """
    suffix = str(uuid.uuid4())[:8]
    if base:
        slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
        return f"{slug}-{suffix}"
    return f"job-{suffix}"
