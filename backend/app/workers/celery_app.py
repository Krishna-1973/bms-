"""Celery application. With CELERY_EAGER=true (development and tests) tasks run in the calling process; in Docker the
worker service consumes them from Redis."""
from __future__ import annotations

from celery import Celery

from ..core.config import get_settings

_s = get_settings()

celery_app = Celery("bvd", broker=_s.celery_broker_url, backend=_s.celery_result_backend, include=["app.workers.tasks"])
celery_app.conf.update(
    task_always_eager=_s.celery_eager,
    task_eager_propagates=False,
    task_store_eager_result=False,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_time_limit=900,
    task_soft_time_limit=840,
    result_expires=86400,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
)
