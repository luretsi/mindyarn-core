"""
Celery Application Configuration
==================================
Defines the Celery application instance used by the scheduler service.
The app is shared by the worker, beat scheduler, and API.

Usage:
    From worker: celery -A orchestration.scheduler.celery_app worker
    From beat:   celery -A orchestration.scheduler.celery_app beat
"""

from __future__ import annotations

from celery import Celery

from config.settings import get_settings


def create_celery_app() -> Celery:
    """Create and configure the Celery application."""
    settings = get_settings()

    app = Celery(
        "mindyarn",
        broker=settings.redis_url,
        backend=settings.redis_url,
        include=[
            "orchestration.scheduler.tasks",
        ],
    )

    app.conf.update(
        # Task serialization
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        # Timezone
        timezone="UTC",
        enable_utc=True,
        # Task routing
        task_default_queue="default",
        task_queues={
            "default": {"exchange": "default", "routing_key": "default"},
            "high_priority": {"exchange": "high_priority", "routing_key": "high"},
            "background": {"exchange": "background", "routing_key": "background"},
        },
        # Retry settings
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_max_retries=3,
        # Worker settings
        worker_prefetch_multiplier=1,   # Fair distribution
        worker_max_tasks_per_child=100, # Prevent memory leaks
        # Result expiry
        result_expires=3600,            # 1 hour
        # Beat schedule (populated in Phase 1)
        beat_schedule={},
    )

    return app


# Module-level Celery app instance
celery_app = create_celery_app()
