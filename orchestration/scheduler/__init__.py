"""Scheduler package — Celery task queue and job management."""

from orchestration.scheduler.celery_app import celery_app

__all__ = ["celery_app"]
