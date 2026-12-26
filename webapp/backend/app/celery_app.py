from __future__ import annotations
import os
from celery import Celery

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "frame_extractor",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_track_started=True,
    # CUDA safety: default to solo/single-process workers. If using prefork, force spawn.
    worker_pool=os.environ.get("CELERY_POOL", "solo"),
    worker_concurrency=int(os.environ.get("CELERY_CONCURRENCY", "1")),
)

# Ensure spawn start method for any future multiprocessing usage (CUDA-safe)
try:
    import multiprocessing as _mp
    if os.name != "nt":
        _mp.set_start_method("spawn", force=False)
    else:
        # On Windows spawn is default; keep explicit for clarity.
        try:
            _mp.set_start_method("spawn", force=True)
        except RuntimeError:
            pass
except Exception:
    pass
