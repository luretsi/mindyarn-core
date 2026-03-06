"""api.v1.schemas.schedules – Pydantic request/response schemas for the schedules API.

These schemas are used by the ``/api/v1/schedules`` endpoints to validate
incoming requests and serialise outgoing responses.

Design notes:

* **Request schemas** (suffixed ``Request``) are strict: all required fields must
  be present; extra fields are rejected.
* **Response schemas** (suffixed ``Response``) mirror the internal
  :class:`~mindyarn.orchestration.scheduler.JobRecord` but are deliberately
  denormalised for API consumers – they include flattened schedule details and
  human-readable labels.
* Enum fields are validated from their string values (``use_enum_values=True``)
  so API clients pass plain strings.

Example::

    from api.v1.schemas.schedules import CreateScheduleRequest, JobStatusResponse

    req = CreateScheduleRequest(
        task="tasks.daily_summary",
        schedule_type="cron",
        cron="0 9 * * *",
        timezone="America/New_York",
    )
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

try:
    from pydantic import BaseModel, Field, field_validator, model_validator

    _PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover
    _PYDANTIC_AVAILABLE = False


if _PYDANTIC_AVAILABLE:

    # -------------------------------------------------------------------------
    # Request schemas
    # -------------------------------------------------------------------------

    class CreateScheduleRequest(BaseModel):
        """Request body for ``POST /api/v1/schedules``.

        Attributes:
            task: Celery task name or task-type identifier.
                Must be one of the registered task types (e.g.
                ``"tasks.daily_summary"``).
            name: Optional human-readable display name for the job.
            schedule_type: How the schedule is expressed — ``"cron"``,
                ``"interval"``, or ``"one_time"``.
            cron: 5-field cron expression (required when
                ``schedule_type == "cron"``).
            interval_seconds: Positive integer interval in seconds (required
                when ``schedule_type == "interval"``).
            run_at: ISO-8601 datetime for single execution (required when
                ``schedule_type == "one_time"``).
            timezone: IANA timezone string for cron evaluation.
                Defaults to ``"UTC"``.
            agent_id: Target agent that should execute the task.
            category: Job category label (maintenance / monitoring /
                proactive / reporting / custom).
            parameters: Arbitrary keyword arguments forwarded to the task.
            max_attempts: Retry cap.  Defaults to 3.
            timeout_seconds: Execution time limit.  Defaults to 300.
            enabled: Whether to activate the schedule immediately.

        Example::

            {
                "task": "tasks.daily_summary",
                "schedule_type": "cron",
                "cron": "0 9 * * *",
                "timezone": "America/New_York"
            }
        """

        task: str = Field(
            ...,
            description="Celery task type identifier (e.g. 'tasks.daily_summary').",
            min_length=1,
        )
        name: str = Field(
            default="",
            description="Optional human-readable job name.",
        )
        schedule_type: Literal["cron", "interval", "one_time"] = Field(
            ...,
            description="Schedule expression type.",
        )
        cron: str | None = Field(
            default=None,
            description="5-field cron expression (required for cron schedule type).",
        )
        interval_seconds: int | None = Field(
            default=None,
            ge=1,
            description="Interval in seconds (required for interval schedule type).",
        )
        run_at: datetime | None = Field(
            default=None,
            description="Single execution datetime in ISO-8601 (required for one_time).",
        )
        timezone: str = Field(
            default="UTC",
            description="IANA timezone for cron evaluation.",
        )
        agent_id: str = Field(
            default="",
            description="Target agent identifier.",
        )
        category: Literal["maintenance", "monitoring", "proactive", "reporting", "custom"] = Field(
            default="custom",
            description="Job category label.",
        )
        parameters: dict[str, Any] = Field(
            default_factory=dict,
            description="Additional task keyword arguments.",
        )
        max_attempts: int = Field(
            default=3,
            ge=1,
            le=10,
            description="Maximum execution attempts (including retries).",
        )
        timeout_seconds: int = Field(
            default=300,
            ge=1,
            le=86_400,
            description="Hard execution time limit in seconds.",
        )
        enabled: bool = Field(
            default=True,
            description="Whether to activate this schedule immediately.",
        )

        model_config = {"extra": "forbid"}

        @field_validator("cron")
        @classmethod
        def _validate_cron_expression(cls, v: str | None) -> str | None:
            """Ensure the cron string has exactly 5 space-separated fields."""
            if v is None:
                return v
            import re

            if not re.match(r"^\S+\s+\S+\s+\S+\s+\S+\s+\S+$", v.strip()):
                raise ValueError(
                    "cron must be a 5-field space-separated expression "
                    "(e.g. '0 9 * * *')."
                )
            return v.strip()

        @model_validator(mode="after")
        def _check_schedule_fields(self) -> "CreateScheduleRequest":
            """Validate that the correct fields are set for the chosen schedule type."""
            if self.schedule_type == "cron" and not self.cron:
                raise ValueError("'cron' field is required when schedule_type is 'cron'.")
            if self.schedule_type == "interval" and self.interval_seconds is None:
                raise ValueError(
                    "'interval_seconds' is required when schedule_type is 'interval'."
                )
            if self.schedule_type == "one_time" and self.run_at is None:
                raise ValueError(
                    "'run_at' is required when schedule_type is 'one_time'."
                )
            return self

    # -------------------------------------------------------------------------
    # Response schemas
    # -------------------------------------------------------------------------

    class JobStatusResponse(BaseModel):
        """Serialised job record returned by GET and POST schedule endpoints.

        Attributes:
            job_id: Unique job identifier.
            name: Human-readable job name.
            task_type: Registered task type string.
            customer_id: Owning customer (tenant).
            schedule_type: How the schedule is expressed.
            category: Job category.
            status: Current lifecycle status.
            celery_task_id: Celery task UUID (populated when dispatched).
            scheduled_at: When the job was registered (ISO-8601 UTC).
            started_at: When execution last began (ISO-8601 UTC or null).
            finished_at: When execution last completed (ISO-8601 UTC or null).
            next_run_at: Projected next execution time (ISO-8601 UTC or null).
            result: Last execution result payload (or null).
            error: Last error description (or null).
            attempt: Total execution attempts made.
            enabled: Whether the schedule is active.
        """

        job_id: str
        name: str
        task_type: str
        customer_id: str
        schedule_type: str
        category: str
        status: str
        celery_task_id: str | None = None
        scheduled_at: str
        started_at: str | None = None
        finished_at: str | None = None
        next_run_at: str | None = None
        result: Any = None
        error: str | None = None
        attempt: int
        enabled: bool

        model_config = {"from_attributes": True}

    class JobListResponse(BaseModel):
        """Response body for ``GET /api/v1/schedules``.

        Attributes:
            jobs: List of job status records.
            total: Total number of jobs matching the query.
            limit: Page size applied.
            offset: Records skipped.
        """

        jobs: list[JobStatusResponse]
        total: int
        limit: int
        offset: int

    class CancelJobResponse(BaseModel):
        """Response body for ``DELETE /api/v1/schedules/{job_id}``.

        Attributes:
            job_id: The job that was cancelled.
            cancelled: ``True`` if the job was newly cancelled, ``False`` if it
                was already in a terminal state.
        """

        job_id: str
        cancelled: bool

    class SchedulerStatsResponse(BaseModel):
        """Response body for ``GET /api/v1/schedules/stats``.

        Attributes:
            total: Total number of registered jobs.
            by_status: Count of jobs per status value.
            by_category: Count of jobs per category.
            by_schedule_type: Count of jobs per schedule type.
        """

        total: int
        by_status: dict[str, int]
        by_category: dict[str, int]
        by_schedule_type: dict[str, int]

    __all__ = [
        "CancelJobResponse",
        "CreateScheduleRequest",
        "JobListResponse",
        "JobStatusResponse",
        "SchedulerStatsResponse",
    ]

else:  # pragma: no cover

    class CreateScheduleRequest:  # type: ignore[no-redef]
        pass

    class JobStatusResponse:  # type: ignore[no-redef]
        pass

    class JobListResponse:  # type: ignore[no-redef]
        pass

    class CancelJobResponse:  # type: ignore[no-redef]
        pass

    class SchedulerStatsResponse:  # type: ignore[no-redef]
        pass
