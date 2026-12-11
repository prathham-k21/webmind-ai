"""Celery application configuration, worker lifecycle hooks, and broker health checks."""

import logging

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown
import redis

from app.core.config import get_settings
from app.db.session import dispose_engine

logger = logging.getLogger("webmind.workers.celery")


def create_celery_app() -> Celery:
    """Build the configured Celery instance backed by Redis."""
    settings = get_settings()
    app = Celery(
        "webmind",
        broker=settings.resolved_celery_broker_url,
        backend=settings.resolved_celery_result_backend,
        include=[
            "app.workers.crawl_tasks",
            "app.workers.ingestion_tasks",
            "app.workers.vector_tasks",
            "app.workers.cleanup_tasks",
        ],
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        worker_concurrency=settings.CELERY_WORKER_CONCURRENCY,
        task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT,
        task_time_limit=settings.CELERY_TASK_TIME_LIMIT,
        broker_connection_retry_on_startup=True,
    )
    return app


celery_app = create_celery_app()


@worker_process_init.connect
def _on_worker_process_init(**_kwargs) -> None:
    """Ensure forked Celery worker processes never reuse parent SQLAlchemy sockets."""
    dispose_engine()
    logger.info("Disposed inherited SQLAlchemy engine in Celery worker process")


@worker_process_shutdown.connect
def _on_worker_process_shutdown(**_kwargs) -> None:
    """Cleanly close SQLAlchemy pools when a Celery worker exits."""
    dispose_engine()


def check_redis_health(redis_url: str) -> dict[str, object]:
    """Ping Redis broker to verify availability."""
    try:
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        pong = bool(client.ping())
        client.close()
        return {"status": "ok" if pong else "unavailable", "url": redis_url}
    except Exception as exc:
        logger.warning("Redis health check failed", extra={"error": str(exc)})
        return {"status": "unavailable", "url": redis_url, "detail": str(exc)}


def check_celery_worker_health(app: Celery | None = None) -> dict[str, object]:
    """Inspect active Celery worker responsiveness via control ping."""
    target = app or celery_app
    try:
        replies = target.control.ping(timeout=1.5)
        workers = [list(item.keys())[0] for item in replies if isinstance(item, dict) and item]
        return {
            "status": "ok" if workers else "unavailable",
            "workers": workers,
            "worker_count": len(workers),
        }
    except Exception as exc:
        logger.warning("Celery worker inspection failed", extra={"error": str(exc)})
        return {
            "status": "unavailable",
            "workers": [],
            "worker_count": 0,
            "detail": str(exc),
        }
