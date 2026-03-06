"""api.v1.endpoints.schedules – Background job scheduler API endpoints.

Implements the full ``/api/v1/schedules`` REST surface, replacing the Phase 0
stubs with a working scheduler backed by
:class:`~mindyarn.orchestration.scheduler.SchedulerService`.

Endpoints
---------
.. list-table::
   :header-rows: 1

   * - Method
     - Path
     - Description
   * - ``POST``
     - ``/api/v1/schedules``
     - Create a new scheduled job.
   * - ``GET``
     - ``/api/v1/schedules``
     - List all jobs (filterable, paginated).
   * - ``GET``
     - ``/api/v1/schedules/stats``
     - Aggregate scheduler statistics.
   * - ``GET``
     - ``/api/v1/schedules/{job_id}``
     - Get status for a specific job.
   * - ``DELETE``
     - ``/api/v1/schedules/{job_id}``
     - Cancel a scheduled or pending job.

Authentication
--------------
All endpoints require a valid JWT bearer token.  The ``customer_id`` in the
token payload (``cid`` claim) is used to scope job creation and queries to the
authenticated tenant.

Per-customer isolation
----------------------
A customer can only read and cancel *their own* jobs.  The ``customer_id``
filter is applied automatically from the authenticated token.

Example::

    POST /api/v1/schedules
    Authorization: Bearer <token>
    {
        "task": "tasks.daily_summary",
        "schedule_type": "cron",
        "cron": "0 9 * * *",
        "timezone": "America/New_York"
    }

    → 201 Created
    {
        "job_id": "daily-summary-abc12345",
        "status": "scheduled",
        ...
    }
"""

from __future__ import annotations

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.middleware.auth import TokenPayload
from api.v1.dependencies import get_current_user
from api.v1.schemas import (
    CancelJobResponse,
    CreateScheduleRequest,
    JobListResponse,
    JobStatusResponse,
    SchedulerStatsResponse,
)
from mindyarn.orchestration.job_definitions import (
    JobCategory,
    JobDefinition,
    JobDefinitionError,
    JobSchedule,
    JobType,
    ResourceLimits,
    RetryPolicy,
    ScheduleType,
    make_job_id,
)
from mindyarn.orchestration.scheduler import (
    JobNotFoundError,
    SchedulerError,
    SchedulerService,
    get_scheduler,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Dependency: scheduler instance
# ---------------------------------------------------------------------------


def get_scheduler_service() -> SchedulerService:
    """FastAPI dependency that returns the process-wide scheduler service.

    Returns:
        The singleton :class:`~mindyarn.orchestration.scheduler.SchedulerService`.
    """
    return get_scheduler()


SchedulerDep = Annotated[SchedulerService, Depends(get_scheduler_service)]
UserDep = Annotated[TokenPayload, Depends(get_current_user)]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_job_definition(
    body: CreateScheduleRequest,
    customer_id: str,
) -> JobDefinition:
    """Convert a :class:`CreateScheduleRequest` to a :class:`JobDefinition`.

    Args:
        body: Validated API request body.
        customer_id: The authenticated customer's ID (from JWT).

    Returns:
        A fully-validated :class:`~mindyarn.orchestration.job_definitions.JobDefinition`.

    Raises:
        HTTPException: 422 if the request parameters produce an invalid job definition.
    """
    # Map API schedule_type string → ScheduleType enum
    schedule_type_map = {
        "cron": ScheduleType.CRON,
        "interval": ScheduleType.INTERVAL,
        "one_time": ScheduleType.ONE_TIME,
    }
    schedule_type = schedule_type_map[body.schedule_type]

    try:
        schedule = JobSchedule(
            schedule_type=schedule_type,
            cron=body.cron or "",
            interval_seconds=body.interval_seconds or 0,
            run_at=body.run_at,
            timezone=body.timezone,
        )
    except JobDefinitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    # Generate a job ID from the task name
    job_id = make_job_id(body.task)

    # Map category string → enum
    try:
        category = JobCategory(body.category)
    except ValueError:
        category = JobCategory.CUSTOM

    name = body.name or f"{body.task} ({body.schedule_type})"

    try:
        definition = JobDefinition(
            job_id=job_id,
            name=name,
            task_type=body.task,
            agent_id=body.agent_id,
            customer_id=customer_id,
            schedule=schedule,
            category=category,
            job_type=JobType.SCHEDULED,
            parameters=body.parameters,
            retry=RetryPolicy(max_attempts=body.max_attempts),
            limits=ResourceLimits(timeout_seconds=body.timeout_seconds),
            enabled=body.enabled,
        )
    except JobDefinitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return definition


def _record_to_response(record: dict[str, Any]) -> JobStatusResponse:
    """Convert a raw record dict from the scheduler to a response schema.

    Args:
        record: Dictionary as returned by
            :meth:`~mindyarn.orchestration.scheduler.SchedulerService.get_record`.

    Returns:
        A :class:`JobStatusResponse` instance.
    """
    return JobStatusResponse(
        job_id=record["job_id"],
        name=record["name"],
        task_type=record["task_type"],
        customer_id=record["customer_id"],
        schedule_type=record["schedule_type"],
        category=record["category"],
        status=record["status"],
        celery_task_id=record.get("celery_task_id"),
        scheduled_at=record["scheduled_at"],
        started_at=record.get("started_at"),
        finished_at=record.get("finished_at"),
        next_run_at=record.get("next_run_at"),
        result=record.get("result"),
        error=record.get("error"),
        attempt=record.get("attempt", 0),
        enabled=record.get("enabled", True),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=JobStatusResponse,
    summary="Create a scheduled job",
    description=(
        "Register a new background job with the scheduler. "
        "Supports cron expressions, fixed intervals, and one-time execution. "
        "The job is scoped to the authenticated customer."
    ),
    responses={
        201: {"description": "Job created and scheduled."},
        422: {"description": "Invalid schedule parameters."},
    },
)
async def create_schedule(
    body: CreateScheduleRequest,
    user: UserDep,
    scheduler: SchedulerDep,
) -> JobStatusResponse:
    """Create a new scheduled background job.

    Args:
        body: Validated request body with schedule configuration.
        user: Authenticated token payload (injected by dependency).
        scheduler: The scheduler service singleton (injected by dependency).

    Returns:
        The job status record for the newly created job.

    Raises:
        HTTPException: 422 if the request parameters are invalid.
        HTTPException: 409 if a job with the same ID already exists.
    """
    definition = _build_job_definition(body, customer_id=user.cid)

    try:
        job_id = scheduler.schedule(definition)
    except SchedulerError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except JobDefinitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    record = scheduler.get_record(job_id)
    logger.info(
        "Schedule created: job_id=%r customer_id=%r task=%r",
        job_id,
        user.cid,
        body.task,
    )
    return _record_to_response(record)


@router.get(
    "",
    response_model=JobListResponse,
    summary="List scheduled jobs",
    description=(
        "Return a paginated list of background jobs for the authenticated customer. "
        "Results can be filtered by status and category."
    ),
)
async def list_schedules(
    user: UserDep,
    scheduler: SchedulerDep,
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Filter by job status (e.g. 'scheduled', 'started', 'success').",
    ),
    category: str | None = Query(
        default=None,
        description="Filter by job category (e.g. 'reporting', 'maintenance').",
    ),
    limit: int = Query(default=50, ge=1, le=200, description="Page size."),
    offset: int = Query(default=0, ge=0, description="Records to skip."),
) -> JobListResponse:
    """List all scheduled jobs for the authenticated customer.

    Args:
        user: Authenticated token payload.
        scheduler: Scheduler service instance.
        status_filter: Optional status filter.
        category: Optional category filter.
        limit: Maximum records per page.
        offset: Pagination offset.

    Returns:
        Paginated list of job status records.
    """
    jobs = scheduler.list_jobs(
        customer_id=user.cid,
        status=status_filter,
        category=category,
        limit=limit,
        offset=offset,
    )

    # Compute total (without pagination) for response metadata
    total_jobs = scheduler.list_jobs(
        customer_id=user.cid, status=status_filter, category=category, limit=None
    )

    return JobListResponse(
        jobs=[_record_to_response(j) for j in jobs],
        total=len(total_jobs),
        limit=limit,
        offset=offset,
    )


@router.get(
    "/stats",
    response_model=SchedulerStatsResponse,
    summary="Get scheduler statistics",
    description="Return aggregate statistics for the authenticated customer's jobs.",
)
async def get_stats(
    user: UserDep,
    scheduler: SchedulerDep,
) -> SchedulerStatsResponse:
    """Return aggregate scheduler statistics for the authenticated customer.

    Args:
        user: Authenticated token payload.
        scheduler: Scheduler service instance.

    Returns:
        Statistics dictionary with job counts by status, category, and type.
    """
    stats = scheduler.get_statistics(customer_id=user.cid)
    return SchedulerStatsResponse(
        total=stats["total"],
        by_status=stats["by_status"],
        by_category=stats["by_category"],
        by_schedule_type=stats["by_schedule_type"],
    )


@router.get(
    "/{job_id}",
    response_model=JobStatusResponse,
    summary="Get job status",
    description="Return the current status and metadata for a specific scheduled job.",
    responses={
        200: {"description": "Job found."},
        404: {"description": "Job not found."},
        403: {"description": "Job belongs to another customer."},
    },
)
async def get_schedule(
    job_id: str,
    user: UserDep,
    scheduler: SchedulerDep,
) -> JobStatusResponse:
    """Get the status of a specific scheduled job.

    Args:
        job_id: The job identifier (path parameter).
        user: Authenticated token payload.
        scheduler: Scheduler service instance.

    Returns:
        The job status record.

    Raises:
        HTTPException: 404 if the job does not exist.
        HTTPException: 403 if the job belongs to a different customer.
    """
    try:
        record = scheduler.get_record(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id!r} not found.",
        ) from exc

    # Per-customer isolation: ensure the job belongs to the requesting customer
    if record["customer_id"] != user.cid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access to this job is not permitted.",
        )

    return _record_to_response(record)


@router.delete(
    "/{job_id}",
    response_model=CancelJobResponse,
    summary="Cancel a scheduled job",
    description=(
        "Cancel a scheduled or pending job. "
        "Returns 200 even if the job is already in a terminal state; "
        "check the `cancelled` field in the response."
    ),
    responses={
        200: {"description": "Cancellation result."},
        404: {"description": "Job not found."},
        403: {"description": "Job belongs to another customer."},
    },
)
async def delete_schedule(
    job_id: str,
    user: UserDep,
    scheduler: SchedulerDep,
) -> CancelJobResponse:
    """Cancel a scheduled or pending job.

    Args:
        job_id: The job identifier (path parameter).
        user: Authenticated token payload.
        scheduler: Scheduler service instance.

    Returns:
        Cancellation result with a ``cancelled`` flag.

    Raises:
        HTTPException: 404 if the job does not exist.
        HTTPException: 403 if the job belongs to a different customer.
    """
    try:
        record = scheduler.get_record(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id!r} not found.",
        ) from exc

    # Per-customer isolation
    if record["customer_id"] != user.cid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access to this job is not permitted.",
        )

    cancelled = scheduler.cancel(job_id)
    logger.info(
        "Schedule cancel: job_id=%r customer_id=%r cancelled=%s",
        job_id,
        user.cid,
        cancelled,
    )
    return CancelJobResponse(job_id=job_id, cancelled=cancelled)
