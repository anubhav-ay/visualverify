from celery import Celery
from config import get_settings

settings = get_settings()

celery_app = Celery(
    "visualverify",
    broker=settings.BROKER_URL,
    backend=settings.RESULT_BACKEND,
    include=["workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_routes={
        "workers.tasks.run_verification_pipeline": {"queue": "default"},
    },
    task_time_limit=300,
    task_soft_time_limit=270,
    result_expires=86400,  # 24h
    worker_max_tasks_per_child=50,  # restart workers periodically to free memory
)
