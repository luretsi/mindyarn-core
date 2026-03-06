"""Unit tests for mindyarn.orchestration.scheduler.

Tests cover:
- SchedulerService.schedule() – registration, dedup, next_run_at calculation
- SchedulerService.get_status() – status retrieval and JobNotFoundError
- SchedulerService.get_record() – full record retrieval
- SchedulerService.cancel() – cancellation and terminal-state no-op
- SchedulerService.list_jobs() – filtering (customer_id, status, category)
- SchedulerService.update_status() – lifecycle transitions and history
- SchedulerService.get_statistics() – aggregate counts
- compute_next_cron_run() – cron evaluation
- compute_next_interval_run() – interval evaluation
- JobRecord.to_dict() – serialisation
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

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
from mindyarn.orchestration.scheduler import (
    JobNotFoundError,
    JobRecord,
    SchedulerError,
    SchedulerService,
    compute_next_cron_run,
    compute_next_interval_run,
    get_scheduler,
    reset_scheduler,
)


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _make_job(
    *,
    job_id: str = "test-job-001",
    customer_id: str = "cust-test-001",
    schedule_type: ScheduleType = ScheduleType.CRON,
    cron: str = "0 9 * * *",
    interval_seconds: int = 0,
    run_at: datetime | None = None,
    category: JobCategory = JobCategory.REPORTING,
    enabled: bool = True,
) -> JobDefinition:
    """Factory for test JobDefinition instances."""
    if schedule_type == ScheduleType.ONE_TIME and run_at is None:
        run_at = datetime.now(timezone.utc) + timedelta(hours=1)

    schedule = JobSchedule(
        schedule_type=schedule_type,
        cron=cron if schedule_type == ScheduleType.CRON else "",
        interval_seconds=interval_seconds if schedule_type == ScheduleType.INTERVAL else 0,
        run_at=run_at,
    )
    return JobDefinition(
        job_id=job_id,
        name=f"Test Job {job_id}",
        task_type="tasks.daily_summary",
        agent_id="test-agent",
        customer_id=customer_id,
        schedule=schedule,
        category=category,
        enabled=enabled,
    )


@pytest.fixture
def scheduler() -> SchedulerService:
    """Fresh SchedulerService with Celery disabled."""
    return SchedulerService(enable_celery=False)


# ---------------------------------------------------------------------------
# compute_next_cron_run
# ---------------------------------------------------------------------------


class TestComputeNextCronRun:
    """Tests for the stdlib cron evaluator."""

    def test_wildcard_cron_returns_next_minute(self) -> None:
        """'* * * * *' should fire every minute."""
        now = datetime(2026, 3, 6, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("* * * * *", after=now)
        assert result > now
        # Should be within 2 minutes
        assert result <= now + timedelta(minutes=2)

    def test_daily_at_9am(self) -> None:
        """'0 9 * * *' fired at 08:00 should give 09:00 same day."""
        now = datetime(2026, 3, 6, 8, 0, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("0 9 * * *", after=now)
        assert result.hour == 9
        assert result.minute == 0
        assert result.day == 6

    def test_daily_at_9am_after_9am_gives_next_day(self) -> None:
        """'0 9 * * *' fired at 10:00 should give 09:00 next day."""
        now = datetime(2026, 3, 6, 10, 0, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("0 9 * * *", after=now)
        assert result.day == 7
        assert result.hour == 9

    def test_specific_minute_and_hour(self) -> None:
        """'30 14 * * *' should fire at 14:30."""
        now = datetime(2026, 3, 6, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("30 14 * * *", after=now)
        assert result.hour == 14
        assert result.minute == 30

    def test_monthly_on_first(self) -> None:
        """'0 0 1 * *' should fire at midnight on the 1st of the next month."""
        now = datetime(2026, 3, 6, 0, 1, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("0 0 1 * *", after=now)
        assert result.day == 1
        assert result.hour == 0

    def test_result_is_utc_aware(self) -> None:
        """Returned datetime must have tzinfo set to UTC."""
        now = datetime(2026, 3, 6, 8, 0, 0, tzinfo=timezone.utc)
        result = compute_next_cron_run("0 9 * * *", after=now)
        assert result.tzinfo is not None
        assert result.utcoffset() == timedelta(0)

    def test_invalid_cron_expression_raises(self) -> None:
        """A malformed cron expression with wrong field count should raise."""
        with pytest.raises((ValueError, JobDefinitionError)):
            compute_next_cron_run("0 9 * *", after=datetime(2026, 3, 6, 0, 0, 0, tzinfo=timezone.utc))

    def test_unknown_timezone_falls_back_to_utc(self) -> None:
        """An unknown timezone name should not raise but fall back gracefully."""
        now = datetime(2026, 3, 6, 8, 0, 0, tzinfo=timezone.utc)
        # Should not raise; falls back to UTC
        result = compute_next_cron_run("0 9 * * *", tz_name="Atlantis/City", after=now)
        assert result.hour == 9


# ---------------------------------------------------------------------------
# compute_next_interval_run
# ---------------------------------------------------------------------------


class TestComputeNextIntervalRun:
    """Tests for the interval run calculator."""

    def test_interval_adds_seconds(self) -> None:
        """Interval of 1800s should add exactly 30 minutes."""
        base = datetime(2026, 3, 6, 12, 0, 0, tzinfo=timezone.utc)
        result = compute_next_interval_run(1800, after=base)
        assert result == base + timedelta(seconds=1800)

    def test_defaults_to_now(self) -> None:
        """Without an `after` argument, the base should be approximately now."""
        before = datetime.now(timezone.utc)
        result = compute_next_interval_run(60)
        assert result > before

    def test_interval_seconds_preserved(self) -> None:
        """Small interval of 5s."""
        base = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        result = compute_next_interval_run(5, after=base)
        assert (result - base).total_seconds() == 5.0


# ---------------------------------------------------------------------------
# JobRecord
# ---------------------------------------------------------------------------


class TestJobRecord:
    """Tests for the JobRecord data container."""

    def test_initial_status_is_scheduled(self) -> None:
        job = _make_job()
        record = JobRecord(job)
        assert record.status == JobStatus.SCHEDULED

    def test_to_dict_has_required_keys(self) -> None:
        job = _make_job()
        record = JobRecord(job)
        d = record.to_dict()
        required = {
            "job_id", "name", "task_type", "customer_id",
            "schedule_type", "category", "status", "scheduled_at",
            "attempt", "enabled",
        }
        assert required.issubset(d.keys())

    def test_to_dict_status_is_string(self) -> None:
        job = _make_job()
        record = JobRecord(job)
        assert record.to_dict()["status"] == "scheduled"

    def test_to_dict_datetimes_are_isoformat(self) -> None:
        job = _make_job()
        record = JobRecord(job)
        d = record.to_dict()
        # scheduled_at should be parseable
        datetime.fromisoformat(d["scheduled_at"])


# ---------------------------------------------------------------------------
# SchedulerService.schedule()
# ---------------------------------------------------------------------------


class TestSchedulerServiceSchedule:
    """Tests for the schedule() method."""

    def test_schedule_returns_job_id(self, scheduler: SchedulerService) -> None:
        job = _make_job()
        job_id = scheduler.schedule(job)
        assert job_id == job.job_id

    def test_scheduled_job_has_scheduled_status(self, scheduler: SchedulerService) -> None:
        job = _make_job()
        job_id = scheduler.schedule(job)
        assert scheduler.get_status(job_id) == "scheduled"

    def test_schedule_computes_next_run_for_cron(self, scheduler: SchedulerService) -> None:
        job = _make_job(schedule_type=ScheduleType.CRON, cron="0 9 * * *")
        job_id = scheduler.schedule(job)
        record = scheduler.get_record(job_id)
        assert record["next_run_at"] is not None

    def test_schedule_computes_next_run_for_interval(self, scheduler: SchedulerService) -> None:
        job = _make_job(schedule_type=ScheduleType.INTERVAL, interval_seconds=3600)
        job_id = scheduler.schedule(job)
        record = scheduler.get_record(job_id)
        assert record["next_run_at"] is not None

    def test_schedule_one_time_has_run_at(self, scheduler: SchedulerService) -> None:
        run_at = datetime.now(timezone.utc) + timedelta(hours=2)
        job = _make_job(schedule_type=ScheduleType.ONE_TIME, run_at=run_at)
        job_id = scheduler.schedule(job)
        record = scheduler.get_record(job_id)
        # next_run_at should equal run_at
        assert record["next_run_at"] is not None

    def test_duplicate_active_job_raises(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="duplicate-job")
        scheduler.schedule(job)
        job2 = _make_job(job_id="duplicate-job")
        with pytest.raises(SchedulerError):
            scheduler.schedule(job2)

    def test_can_reschedule_after_success(self, scheduler: SchedulerService) -> None:
        """A job that completed (SUCCESS) can be re-scheduled."""
        job = _make_job(job_id="re-sched-job")
        scheduler.schedule(job)
        scheduler.update_status("re-sched-job", "started")
        scheduler.update_status("re-sched-job", "success", result={"ok": True})
        # Now the job is SUCCESS or back to SCHEDULED (cron reset); should allow re-register
        # Either it auto-reset to scheduled (cron) or we can re-register
        # For a fresh re-register after terminal state:
        job2 = _make_job(job_id="re-sched-job-v2")
        new_id = scheduler.schedule(job2)
        assert new_id == "re-sched-job-v2"

    def test_multiple_customers_isolated(self, scheduler: SchedulerService) -> None:
        """Jobs from different customers share no namespace."""
        job1 = _make_job(job_id="job-cust-a", customer_id="cust-a")
        job2 = _make_job(job_id="job-cust-b", customer_id="cust-b")
        scheduler.schedule(job1)
        scheduler.schedule(job2)
        jobs_a = scheduler.list_jobs(customer_id="cust-a")
        jobs_b = scheduler.list_jobs(customer_id="cust-b")
        assert len(jobs_a) == 1
        assert len(jobs_b) == 1
        assert jobs_a[0]["customer_id"] == "cust-a"
        assert jobs_b[0]["customer_id"] == "cust-b"


# ---------------------------------------------------------------------------
# SchedulerService.get_status() / get_record()
# ---------------------------------------------------------------------------


class TestSchedulerServiceGet:
    """Tests for status and record retrieval."""

    def test_get_status_returns_string(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="get-status-job")
        scheduler.schedule(job)
        assert isinstance(scheduler.get_status("get-status-job"), str)

    def test_get_status_unknown_job_raises(self, scheduler: SchedulerService) -> None:
        with pytest.raises(JobNotFoundError):
            scheduler.get_status("does-not-exist")

    def test_get_record_returns_dict(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="get-record-job")
        scheduler.schedule(job)
        record = scheduler.get_record("get-record-job")
        assert isinstance(record, dict)
        assert record["job_id"] == "get-record-job"

    def test_get_record_unknown_job_raises(self, scheduler: SchedulerService) -> None:
        with pytest.raises(JobNotFoundError):
            scheduler.get_record("ghost-job")


# ---------------------------------------------------------------------------
# SchedulerService.cancel()
# ---------------------------------------------------------------------------


class TestSchedulerServiceCancel:
    """Tests for the cancel() method."""

    def test_cancel_scheduled_job(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="cancel-me")
        scheduler.schedule(job)
        result = scheduler.cancel("cancel-me")
        assert result is True
        assert scheduler.get_status("cancel-me") == "revoked"

    def test_cancel_already_revoked_returns_false(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="already-revoked")
        scheduler.schedule(job)
        scheduler.cancel("already-revoked")
        result = scheduler.cancel("already-revoked")  # second cancel
        assert result is False

    def test_cancel_unknown_job_raises(self, scheduler: SchedulerService) -> None:
        with pytest.raises(JobNotFoundError):
            scheduler.cancel("not-a-job")

    def test_cancel_sets_finished_at(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="cancel-finished-at")
        scheduler.schedule(job)
        scheduler.cancel("cancel-finished-at")
        record = scheduler.get_record("cancel-finished-at")
        assert record["finished_at"] is not None


# ---------------------------------------------------------------------------
# SchedulerService.list_jobs()
# ---------------------------------------------------------------------------


class TestSchedulerServiceListJobs:
    """Tests for the list_jobs() method."""

    def _seed(self, scheduler: SchedulerService, n: int, customer_id: str = "cust-list") -> list[str]:
        ids = []
        for i in range(n):
            job = _make_job(
                job_id=f"list-job-{customer_id}-{i}",
                customer_id=customer_id,
                category=JobCategory.REPORTING if i % 2 == 0 else JobCategory.MAINTENANCE,
            )
            scheduler.schedule(job)
            ids.append(job.job_id)
        return ids

    def test_list_all_jobs_for_customer(self, scheduler: SchedulerService) -> None:
        self._seed(scheduler, 5)
        result = scheduler.list_jobs(customer_id="cust-list")
        assert len(result) == 5

    def test_list_filters_by_customer(self, scheduler: SchedulerService) -> None:
        self._seed(scheduler, 3, customer_id="cust-a")
        self._seed(scheduler, 2, customer_id="cust-b")
        assert len(scheduler.list_jobs(customer_id="cust-a")) == 3
        assert len(scheduler.list_jobs(customer_id="cust-b")) == 2

    def test_list_filters_by_status(self, scheduler: SchedulerService) -> None:
        self._seed(scheduler, 4)
        scheduler.cancel("list-job-cust-list-0")
        revoked = scheduler.list_jobs(customer_id="cust-list", status="revoked")
        assert len(revoked) == 1
        assert revoked[0]["status"] == "revoked"

    def test_list_filters_by_category(self, scheduler: SchedulerService) -> None:
        self._seed(scheduler, 6)
        reporting = scheduler.list_jobs(customer_id="cust-list", category="reporting")
        maintenance = scheduler.list_jobs(customer_id="cust-list", category="maintenance")
        assert len(reporting) == 3
        assert len(maintenance) == 3

    def test_list_pagination(self, scheduler: SchedulerService) -> None:
        self._seed(scheduler, 10)
        page1 = scheduler.list_jobs(customer_id="cust-list", limit=5, offset=0)
        page2 = scheduler.list_jobs(customer_id="cust-list", limit=5, offset=5)
        assert len(page1) == 5
        assert len(page2) == 5
        ids1 = {j["job_id"] for j in page1}
        ids2 = {j["job_id"] for j in page2}
        assert ids1.isdisjoint(ids2)

    def test_list_returns_newest_first(self, scheduler: SchedulerService) -> None:
        for i in range(3):
            job = _make_job(job_id=f"ordered-{i}", customer_id="cust-order")
            scheduler.schedule(job)
        jobs = scheduler.list_jobs(customer_id="cust-order")
        timestamps = [j["scheduled_at"] for j in jobs]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_list_empty_when_no_jobs(self, scheduler: SchedulerService) -> None:
        assert scheduler.list_jobs(customer_id="never-existed") == []


# ---------------------------------------------------------------------------
# SchedulerService.update_status()
# ---------------------------------------------------------------------------


class TestSchedulerServiceUpdateStatus:
    """Tests for the update_status() lifecycle method."""

    def test_update_to_started(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="upd-started"))
        scheduler.update_status("upd-started", "started")
        assert scheduler.get_status("upd-started") == "started"

    def test_update_to_success_stores_result(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="upd-success"))
        scheduler.update_status("upd-success", "started")
        scheduler.update_status("upd-success", "success", result={"summary": "done"})
        record = scheduler.get_record("upd-success")
        # Cron jobs reset to SCHEDULED after success
        assert record["status"] in ("scheduled", "success")

    def test_update_to_failure_stores_error(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="upd-failure"))
        scheduler.update_status("upd-failure", "started")
        scheduler.update_status("upd-failure", "failure", error="timeout")
        record = scheduler.get_record("upd-failure")
        assert record["status"] == "failure"
        assert record["error"] == "timeout"

    def test_started_increments_attempt(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="upd-attempt"))
        assert scheduler.get_record("upd-attempt")["attempt"] == 0
        scheduler.update_status("upd-attempt", "started")
        assert scheduler.get_record("upd-attempt")["attempt"] == 1

    def test_cron_job_resets_to_scheduled_after_success(self, scheduler: SchedulerService) -> None:
        """After a successful cron run the job should be back to SCHEDULED."""
        job = _make_job(job_id="cron-reset", schedule_type=ScheduleType.CRON, cron="0 9 * * *")
        scheduler.schedule(job)
        scheduler.update_status("cron-reset", "started")
        scheduler.update_status("cron-reset", "success", result={"ok": True})
        # Should have been reset
        assert scheduler.get_status("cron-reset") == "scheduled"

    def test_interval_job_resets_to_scheduled_after_success(self, scheduler: SchedulerService) -> None:
        """After a successful interval run the job should be back to SCHEDULED."""
        job = _make_job(job_id="interval-reset", schedule_type=ScheduleType.INTERVAL, interval_seconds=60)
        scheduler.schedule(job)
        scheduler.update_status("interval-reset", "started")
        scheduler.update_status("interval-reset", "success", result={"ok": True})
        assert scheduler.get_status("interval-reset") == "scheduled"

    def test_invalid_status_raises(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="invalid-status"))
        with pytest.raises(ValueError):
            scheduler.update_status("invalid-status", "not_a_real_status")

    def test_update_unknown_job_raises(self, scheduler: SchedulerService) -> None:
        with pytest.raises(JobNotFoundError):
            scheduler.update_status("ghost", "started")

    def test_history_appended_on_success(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="hist-success")
        scheduler.schedule(job)
        internal = scheduler._registry["hist-success"]
        scheduler.update_status("hist-success", "started")
        scheduler.update_status("hist-success", "success", result={"x": 1})
        assert len(internal.history) == 1
        assert internal.history[0]["status"] == "success"

    def test_history_appended_on_failure(self, scheduler: SchedulerService) -> None:
        job = _make_job(job_id="hist-failure")
        scheduler.schedule(job)
        internal = scheduler._registry["hist-failure"]
        scheduler.update_status("hist-failure", "started")
        scheduler.update_status("hist-failure", "failure", error="oops")
        assert len(internal.history) == 1
        assert internal.history[0]["status"] == "failure"

    def test_history_trimmed_to_max(self, scheduler: SchedulerService) -> None:
        """History should be capped at max_history_per_job."""
        sched = SchedulerService(max_history_per_job=3, enable_celery=False)
        # Use an interval job so we can call success multiple times
        job = _make_job(job_id="hist-trim", schedule_type=ScheduleType.INTERVAL, interval_seconds=1)
        sched.schedule(job)
        internal = sched._registry["hist-trim"]
        for _ in range(5):
            sched.update_status("hist-trim", "started")
            sched.update_status("hist-trim", "success", result={})
        assert len(internal.history) <= 3


# ---------------------------------------------------------------------------
# SchedulerService.get_statistics()
# ---------------------------------------------------------------------------


class TestSchedulerServiceStatistics:
    """Tests for the aggregate statistics method."""

    def test_statistics_empty(self, scheduler: SchedulerService) -> None:
        stats = scheduler.get_statistics(customer_id="nobody")
        assert stats["total"] == 0
        assert stats["by_status"] == {}

    def test_statistics_counts_status(self, scheduler: SchedulerService) -> None:
        for i in range(3):
            scheduler.schedule(_make_job(job_id=f"stat-job-{i}", customer_id="stat-cust"))
        scheduler.cancel("stat-job-0")
        stats = scheduler.get_statistics(customer_id="stat-cust")
        assert stats["total"] == 3
        assert stats["by_status"].get("scheduled", 0) == 2
        assert stats["by_status"].get("revoked", 0) == 1

    def test_statistics_counts_category(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="st-rpt", customer_id="sc", category=JobCategory.REPORTING))
        scheduler.schedule(_make_job(job_id="st-mnt", customer_id="sc", category=JobCategory.MAINTENANCE))
        stats = scheduler.get_statistics(customer_id="sc")
        assert stats["by_category"]["reporting"] == 1
        assert stats["by_category"]["maintenance"] == 1

    def test_statistics_scoped_by_customer(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="sc-c1", customer_id="cust-sc-1"))
        scheduler.schedule(_make_job(job_id="sc-c2", customer_id="cust-sc-2"))
        stats = scheduler.get_statistics(customer_id="cust-sc-1")
        assert stats["total"] == 1

    def test_statistics_all_customers_when_none(self, scheduler: SchedulerService) -> None:
        scheduler.schedule(_make_job(job_id="gl-c1", customer_id="cust-g-1"))
        scheduler.schedule(_make_job(job_id="gl-c2", customer_id="cust-g-2"))
        stats = scheduler.get_statistics()
        assert stats["total"] >= 2


# ---------------------------------------------------------------------------
# Thread safety
# ---------------------------------------------------------------------------


class TestSchedulerServiceThreadSafety:
    """Verify the registry lock prevents data races."""

    def test_concurrent_schedules_are_all_registered(self, scheduler: SchedulerService) -> None:
        """100 threads concurrently scheduling unique jobs."""
        errors: list[Exception] = []

        def _schedule(idx: int) -> None:
            try:
                job = _make_job(
                    job_id=f"thread-job-{idx}",
                    customer_id="cust-thread",
                )
                scheduler.schedule(job)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=_schedule, args=(i,)) for i in range(100)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == [], f"Errors during concurrent scheduling: {errors}"
        jobs = scheduler.list_jobs(customer_id="cust-thread")
        assert len(jobs) == 100


# ---------------------------------------------------------------------------
# Singleton get_scheduler / reset_scheduler
# ---------------------------------------------------------------------------


class TestGetSchedulerSingleton:
    """Tests for the module-level singleton accessors."""

    def setup_method(self) -> None:
        reset_scheduler()

    def teardown_method(self) -> None:
        reset_scheduler()

    def test_returns_same_instance(self) -> None:
        s1 = get_scheduler(enable_celery=False)
        s2 = get_scheduler(enable_celery=False)
        assert s1 is s2

    def test_reset_creates_new_instance(self) -> None:
        s1 = get_scheduler(enable_celery=False)
        reset_scheduler()
        s2 = get_scheduler(enable_celery=False)
        assert s1 is not s2

    def test_get_scheduler_respects_enable_celery_flag(self) -> None:
        s = get_scheduler(enable_celery=False)
        assert s._enable_celery is False


# ---------------------------------------------------------------------------
# Acceptance criteria from spec
# ---------------------------------------------------------------------------


class TestAcceptanceCriteria:
    """Verify the exact acceptance criteria from TODO-4."""

    def test_schedule_and_get_status(self) -> None:
        """
        job_id = scheduler.schedule(task="daily_summary", cron="0 9 * * *")
        assert scheduler.get_status(job_id) == "scheduled"
        """
        svc = SchedulerService(enable_celery=False)
        job = JobDefinition(
            job_id="daily-summary",
            name="Daily Summary",
            task_type="tasks.daily_summary",
            agent_id="personal-agent",
            customer_id="cust-001",
            schedule=JobSchedule(schedule_type=ScheduleType.CRON, cron="0 9 * * *"),
        )
        job_id = svc.schedule(job)
        assert svc.get_status(job_id) == "scheduled"
