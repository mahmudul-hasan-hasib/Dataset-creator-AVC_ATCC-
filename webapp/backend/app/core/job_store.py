"""Job state. SQLite is the single source of truth; the API process runs the jobs itself.

    queued -> running -> completed | failed
    queued/running -> paused -> queued (resume)
    queued/running/paused -> cancelled

"idle" is what clients show when there is no job. Pause/stop of a running job is a
*request* (``requested_action``): the state changes once the runner has checkpointed.
"""
from __future__ import annotations

import json
import logging
import time
from collections import Counter
from typing import Any, Dict, List, Optional

from app.core.db import execute, fetchall, get_job_db, update_row

logger = logging.getLogger("app.extraction")

ACTIVE = ("queued", "running", "paused")
RESUMABLE = ("paused", "failed", "cancelled")

EMPTY_STATS: Dict[str, Any] = {"skip_counts": {}, "class_counts": {}, "class_frames": {}}

_versions: Counter = Counter()  # bumped on every change; event streams compare it


def version(job_id: str) -> int:
    return _versions[job_id]


def _loads(value: Any) -> Dict[str, Any]:
    try:
        out = json.loads(value or "{}")
        return out if isinstance(out, dict) else {}
    except ValueError:
        return {}


def public_job(row: Dict[str, Any]) -> Dict[str, Any]:
    """API shape of a job row: config and stats expanded to top-level fields."""
    job = {k: v for k, v in row.items() if k not in ("config_json", "stats_json")}
    job.setdefault("config", {})
    job.update({**EMPTY_STATS, "progress": 0.0, **_loads(row.get("stats_json"))})
    job["last_reason"] = row.get("last_message")
    return job


def recover_jobs() -> None:
    """At startup nothing runs yet, so a job marked running was cut off at its last checkpoint."""
    for row in fetchall("SELECT id, requested_action FROM jobs WHERE status='running'"):
        status = "cancelled" if row["requested_action"] == "stop" else "paused"
        message = "The server stopped during this job." + (" Resume continues from the last processed frame." if status == "paused" else "")
        update_row("jobs", row["id"], ["running"], status=status, requested_action=None, last_message=message)
        append_log(row["id"], "WARNING", message)


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    row = get_job_db(job_id)
    return public_job(row) if row else None


def list_jobs(limit: int = 100) -> List[Dict[str, Any]]:
    rows = fetchall("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))
    return [public_job({**row, "config": _loads(row.get("config_json"))}) for row in rows]


def current_job() -> Optional[Dict[str, Any]]:
    """The job the UI should show after a page load: an active one, else the latest."""
    rows = fetchall(
        "SELECT id FROM jobs ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'paused' THEN 1 WHEN 'queued' THEN 1 ELSE 2 END, created_at DESC LIMIT 1"
    )
    return get_job(rows[0]["id"]) if rows else None


def publish_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Tell open event streams that the job changed."""
    _versions[job_id] += 1
    return get_job(job_id)


def append_log(job_id: str, level: str, message: str) -> None:
    logger.log({"WARNING": logging.WARNING, "ERROR": logging.ERROR}.get(level.upper(), logging.INFO), "[%s] %s", job_id, message)
    execute("INSERT INTO job_logs(job_id, ts, level, message) VALUES(?,?,?,?)", (job_id, time.time(), level.upper(), message))
    _versions[job_id] += 1


def get_logs(job_id: str, limit: int = 200, after: int = 0) -> List[Dict[str, Any]]:
    rows = fetchall("SELECT * FROM job_logs WHERE job_id=? AND id>? ORDER BY id DESC LIMIT ?", (job_id, after, limit))
    return rows[::-1]


def request_action(job_id: str, action: str) -> Dict[str, Any]:
    """Pause or stop a job. Raises ValueError when its state does not allow it."""
    target = {"pause": "paused", "stop": "cancelled"}[action]
    job = get_job(job_id)
    if not job:
        raise KeyError(job_id)
    waiting = ["queued"] if action == "pause" else ["queued", "paused"]
    done = {"finished_at": time.time()} if action == "stop" else {}
    if update_row("jobs", job_id, waiting, status=target, requested_action=None, last_message=target.capitalize(), **done):
        append_log(job_id, "INFO", f"Job {target}")
    elif update_row("jobs", job_id, ["running"], requested_action=action):
        append_log(job_id, "INFO", f"{action.capitalize()} requested")
    else:
        raise ValueError(f"Cannot {action} a job that is {job['status']}")
    return publish_job(job_id) or job
