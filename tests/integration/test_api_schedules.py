"""Integration tests for /api/v1/schedules endpoints.

Tests exercise the full HTTP → FastAPI → SchedulerService path with an
in-process TestClient (no live Redis / Celery required).

The scheduler singleton is reset before each test so state does not leak
across test functions.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

try:
    import httpx
    from httpx import ASGITransport

    _HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover
    _HTTPX_AVAILABLE = False

pytestmark = pytest.mark.skipif(not _HTTPX_AVAILABLE, reason="httpx not installed")

_SECRET = "test-secret-key-that-is-long-enough-32ch"
_BASE_URL = "http://localhost"
_SCHEDULES_URL = "/api/v1/schedules"
_CUSTOMER_ID = "cust-sched-test-001"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mint_token(
    *,
    sub: str = "test-user-001",
    cid: str = _CUSTOMER_ID,
    exp_offset: int = 3600,
) -> str:
    """Return a signed JWT for the test customer."""
    import jwt  # PyJWT

    payload = {
        "sub": sub,
        "cid": cid,
        "exp": int(time.time()) + exp_offset,
        "iat": int(time.time()),
    }
    return jwt.encode(payload, _SECRET, algorithm="HS256")


def _auth_headers(token: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token or _mint_token()}"}


def _cron_body(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "task": "tasks.daily_summary",
        "schedule_type": "cron",
        "cron": "0 9 * * *",
        "timezone": "UTC",
    }
    base.update(overrides)
    return base


def _interval_body(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "task": "tasks.memory_cleanup",
        "schedule_type": "interval",
        "interval_seconds": 3600,
    }
    base.update(overrides)
    return base


def _one_time_body(**overrides: Any) -> dict[str, Any]:
    run_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    base: dict[str, Any] = {
        "task": "tasks.check_emails",
        "schedule_type": "one_time",
        "run_at": run_at,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="module")
def app():
    """Return the FastAPI app with a fresh scheduler singleton."""
    from mindyarn.orchestration.scheduler import reset_scheduler

    reset_scheduler()

    from api.main import create_app

    return create_app()


@pytest.fixture(autouse=True)
def reset_sched() -> None:
    """Reset the scheduler before each test to prevent state leakage."""
    from mindyarn.orchestration.scheduler import reset_scheduler

    reset_scheduler()


# ---------------------------------------------------------------------------
# POST /api/v1/schedules – create schedule
# ---------------------------------------------------------------------------


class TestCreateSchedule:
    """POST /api/v1/schedules"""

    async def test_create_cron_schedule_returns_201(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(),
            )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == "scheduled"
        assert body["schedule_type"] == "cron"
        assert body["customer_id"] == _CUSTOMER_ID

    async def test_create_interval_schedule_returns_201(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_interval_body(),
                headers=_auth_headers(),
            )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == "scheduled"
        assert body["schedule_type"] == "interval"

    async def test_create_one_time_schedule_returns_201(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_one_time_body(),
                headers=_auth_headers(),
            )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["schedule_type"] == "one_time"

    async def test_response_has_job_id(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(),
            )
        assert "job_id" in resp.json()
        assert resp.json()["job_id"]

    async def test_response_has_next_run_at_for_cron(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(),
            )
        assert resp.json()["next_run_at"] is not None

    async def test_missing_auth_returns_401(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(_SCHEDULES_URL, json=_cron_body())
        assert resp.status_code == 401

    async def test_invalid_token_returns_401(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers={"Authorization": "Bearer not.valid.token"},
            )
        assert resp.status_code == 401

    async def test_cron_without_expression_returns_422(self, app: Any) -> None:
        body = {"task": "tasks.daily_summary", "schedule_type": "cron"}
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(),
            )
        assert resp.status_code == 422

    async def test_interval_without_seconds_returns_422(self, app: Any) -> None:
        body = {"task": "tasks.memory_cleanup", "schedule_type": "interval"}
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(),
            )
        assert resp.status_code == 422

    async def test_one_time_without_run_at_returns_422(self, app: Any) -> None:
        body = {"task": "tasks.check_emails", "schedule_type": "one_time"}
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(),
            )
        assert resp.status_code == 422

    async def test_invalid_schedule_type_returns_422(self, app: Any) -> None:
        body = {"task": "tasks.daily_summary", "schedule_type": "quantum"}
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(),
            )
        assert resp.status_code == 422

    async def test_extra_fields_rejected_returns_422(self, app: Any) -> None:
        """Extra fields should be rejected (model_config = {'extra': 'forbid'})."""
        body = {**_cron_body(), "unknown_field": "should_fail"}
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(),
            )
        assert resp.status_code == 422

    async def test_customer_id_from_token_not_body(self, app: Any) -> None:
        """The customer_id must come from the JWT, not from the request body."""
        body = _cron_body()
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(_mint_token(cid="cust-from-token")),
            )
        assert resp.status_code == 201
        assert resp.json()["customer_id"] == "cust-from-token"


# ---------------------------------------------------------------------------
# GET /api/v1/schedules – list schedules
# ---------------------------------------------------------------------------


class TestListSchedules:
    """GET /api/v1/schedules"""

    async def _create_job(self, app: Any, body: dict[str, Any], cid: str = _CUSTOMER_ID) -> str:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=body,
                headers=_auth_headers(_mint_token(cid=cid)),
            )
        assert resp.status_code == 201
        return resp.json()["job_id"]

    async def test_list_returns_200(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(_SCHEDULES_URL, headers=_auth_headers())
        assert resp.status_code == 200

    async def test_list_empty_initially(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(_SCHEDULES_URL, headers=_auth_headers())
        body = resp.json()
        assert body["total"] == 0
        assert body["jobs"] == []

    async def test_list_shows_created_jobs(self, app: Any) -> None:
        await self._create_job(app, _cron_body())
        await self._create_job(app, _interval_body())
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(_SCHEDULES_URL, headers=_auth_headers())
        body = resp.json()
        assert body["total"] == 2
        assert len(body["jobs"]) == 2

    async def test_list_scoped_to_customer(self, app: Any) -> None:
        """Each customer should only see their own jobs."""
        await self._create_job(app, _cron_body(), cid="cust-list-a")
        await self._create_job(app, _cron_body(), cid="cust-list-b")

        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp_a = await client.get(
                _SCHEDULES_URL,
                headers=_auth_headers(_mint_token(cid="cust-list-a")),
            )
            resp_b = await client.get(
                _SCHEDULES_URL,
                headers=_auth_headers(_mint_token(cid="cust-list-b")),
            )
        assert resp_a.json()["total"] == 1
        assert resp_b.json()["total"] == 1

    async def test_list_filter_by_status(self, app: Any) -> None:
        await self._create_job(app, _cron_body())
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                _SCHEDULES_URL,
                params={"status": "scheduled"},
                headers=_auth_headers(),
            )
        assert resp.json()["total"] >= 1

    async def test_list_pagination(self, app: Any) -> None:
        for _ in range(5):
            await self._create_job(app, _cron_body())
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            page1 = await client.get(
                _SCHEDULES_URL,
                params={"limit": 3, "offset": 0},
                headers=_auth_headers(),
            )
            page2 = await client.get(
                _SCHEDULES_URL,
                params={"limit": 3, "offset": 3},
                headers=_auth_headers(),
            )
        assert len(page1.json()["jobs"]) == 3
        assert len(page2.json()["jobs"]) <= 3

    async def test_list_response_has_pagination_fields(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(_SCHEDULES_URL, headers=_auth_headers())
        body = resp.json()
        assert "total" in body
        assert "limit" in body
        assert "offset" in body
        assert "jobs" in body

    async def test_list_without_auth_returns_401(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(_SCHEDULES_URL)
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/schedules/{job_id} – get schedule
# ---------------------------------------------------------------------------


class TestGetSchedule:
    """GET /api/v1/schedules/{job_id}"""

    async def _create(self, app: Any, cid: str = _CUSTOMER_ID) -> str:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(_mint_token(cid=cid)),
            )
        return resp.json()["job_id"]

    async def test_get_existing_job_returns_200(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
        assert resp.status_code == 200
        assert resp.json()["job_id"] == job_id

    async def test_get_nonexistent_job_returns_404(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/does-not-exist",
                headers=_auth_headers(),
            )
        assert resp.status_code == 404

    async def test_get_other_customers_job_returns_403(self, app: Any) -> None:
        """Customer A cannot read Customer B's job."""
        job_id = await self._create(app, cid="cust-owner")
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(_mint_token(cid="cust-intruder")),
            )
        assert resp.status_code == 403

    async def test_get_response_shape(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
        body = resp.json()
        required = {
            "job_id", "status", "schedule_type", "task_type",
            "customer_id", "scheduled_at", "attempt",
        }
        assert required.issubset(body.keys())

    async def test_get_without_auth_returns_401(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(f"{_SCHEDULES_URL}/{job_id}")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# DELETE /api/v1/schedules/{job_id} – cancel schedule
# ---------------------------------------------------------------------------


class TestDeleteSchedule:
    """DELETE /api/v1/schedules/{job_id}"""

    async def _create(self, app: Any, cid: str = _CUSTOMER_ID) -> str:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(_mint_token(cid=cid)),
            )
        return resp.json()["job_id"]

    async def test_cancel_job_returns_200(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.delete(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["job_id"] == job_id
        assert body["cancelled"] is True

    async def test_cancel_already_cancelled_returns_false(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            # First cancel
            await client.delete(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
            # Second cancel
            resp = await client.delete(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
        assert resp.status_code == 200
        assert resp.json()["cancelled"] is False

    async def test_cancel_nonexistent_job_returns_404(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.delete(
                f"{_SCHEDULES_URL}/no-such-job",
                headers=_auth_headers(),
            )
        assert resp.status_code == 404

    async def test_cancel_other_customers_job_returns_403(self, app: Any) -> None:
        job_id = await self._create(app, cid="cust-owner-del")
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.delete(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(_mint_token(cid="cust-thief")),
            )
        assert resp.status_code == 403

    async def test_job_status_is_revoked_after_cancel(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            await client.delete(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
            status_resp = await client.get(
                f"{_SCHEDULES_URL}/{job_id}",
                headers=_auth_headers(),
            )
        assert status_resp.json()["status"] == "revoked"

    async def test_cancel_without_auth_returns_401(self, app: Any) -> None:
        job_id = await self._create(app)
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.delete(f"{_SCHEDULES_URL}/{job_id}")
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/schedules/stats
# ---------------------------------------------------------------------------


class TestSchedulerStats:
    """GET /api/v1/schedules/stats"""

    async def test_stats_returns_200(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/stats",
                headers=_auth_headers(),
            )
        assert resp.status_code == 200

    async def test_stats_has_required_fields(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(
                f"{_SCHEDULES_URL}/stats",
                headers=_auth_headers(),
            )
        body = resp.json()
        assert "total" in body
        assert "by_status" in body
        assert "by_category" in body
        assert "by_schedule_type" in body

    async def test_stats_reflect_created_jobs(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            await client.post(
                _SCHEDULES_URL,
                json=_cron_body(),
                headers=_auth_headers(),
            )
            await client.post(
                _SCHEDULES_URL,
                json=_interval_body(),
                headers=_auth_headers(),
            )
            resp = await client.get(
                f"{_SCHEDULES_URL}/stats",
                headers=_auth_headers(),
            )
        body = resp.json()
        assert body["total"] == 2
        assert body["by_schedule_type"].get("cron", 0) == 1
        assert body["by_schedule_type"].get("interval", 0) == 1

    async def test_stats_without_auth_returns_401(self, app: Any) -> None:
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
            resp = await client.get(f"{_SCHEDULES_URL}/stats")
        assert resp.status_code == 401
