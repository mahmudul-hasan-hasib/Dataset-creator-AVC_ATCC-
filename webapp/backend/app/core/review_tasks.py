"""Review work shared between people. A frame belongs to at most one task and one person."""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional, Sequence

from app.core.db import fetchall, transaction

_FREE = "project=? AND review_status='pending_review' AND assignee_id IS NULL"


def split_evenly(items: Sequence[Any], parts: int) -> List[Sequence[Any]]:
    """Consecutive blocks whose sizes differ by at most one, so each person sees whole scenes."""
    size, extra = divmod(len(items), parts)
    out, start = [], 0
    for i in range(parts):
        end = start + size + (i < extra)
        out.append(items[start:end])
        start = end
    return out


def unassigned(project: str) -> List[Dict[str, Any]]:
    return fetchall(f"SELECT source_video, COUNT(*) AS frames FROM frames WHERE {_FREE} GROUP BY source_video ORDER BY source_video", (project,))


def _active_user(conn, user_id: Any) -> str:
    if not conn.execute("SELECT 1 FROM users WHERE id=? AND active=1", (user_id,)).fetchone():
        raise ValueError("Choose people with an active account")
    return str(user_id)


def create(project: str, title: str, note: str, videos: List[str], limit: int, assignees: List[str], created_by: str) -> str:
    people = list(dict.fromkeys(assignees))
    if not people:
        raise ValueError("Choose at least one person")
    if limit < 0:
        raise ValueError("The number of frames must not be negative")
    task_id = uuid.uuid4().hex[:12]
    with transaction() as conn:
        for person in people:
            _active_user(conn, person)
        query, params = f"SELECT id FROM frames WHERE {_FREE}", [project]
        if videos:
            query += f" AND source_video IN ({','.join('?' * len(videos))})"
            params += videos
        query += " ORDER BY source_video, frame_number, id" + (" LIMIT ?" if limit else "")
        ids = [r["id"] for r in conn.execute(query, params + ([limit] if limit else []))]
        if not ids:
            raise ValueError("There are no unassigned pending frames to share")
        conn.execute("INSERT INTO review_tasks(id, project, title, note, created_by, created_at) VALUES(?,?,?,?,?,?)",
                     (task_id, project, title.strip()[:120] or f"{project} review", note.strip()[:1000], created_by, time.time()))
        for person, block in zip(people, split_evenly(ids, len(people))):
            conn.executemany("UPDATE frames SET task_id=?, assignee_id=? WHERE id=?", [(task_id, person, i) for i in block])
    return task_id


def list_tasks(person: Optional[str] = None) -> List[Dict[str, Any]]:
    """All tasks, or those of one person with only their own share. Newest first."""
    rows = fetchall(f"""
        SELECT t.*, f.assignee_id, u.name AS person_name, u.active AS person_active, COUNT(*) AS total,
               SUM(f.review_status='accepted') AS accepted, SUM(f.review_status='rejected') AS rejected
        FROM review_tasks t JOIN frames f ON f.task_id=t.id JOIN users u ON u.id=f.assignee_id
        {'WHERE f.assignee_id=?' if person else ''}
        GROUP BY t.id, f.assignee_id ORDER BY t.created_at DESC, u.name COLLATE NOCASE""", (person,) if person else ())
    tasks: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        task = tasks.setdefault(r["id"], {**{k: r[k] for k in ("id", "project", "title", "note", "created_at")}, "people": []})
        task["people"].append({"id": r["assignee_id"], "name": r["person_name"], "active": bool(r["person_active"]), "total": r["total"],
                               "accepted": r["accepted"], "rejected": r["rejected"], "pending": r["total"] - r["accepted"] - r["rejected"]})
    return list(tasks.values())


def move_pending(task_id: str, from_person: Optional[str], to_person: Optional[str]) -> int:
    """Give unfinished frames to someone else, or back to the unassigned ones. Reviewed frames stay."""
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM review_tasks WHERE id=?", (task_id,)).fetchone():
            raise KeyError(task_id)
        target = _active_user(conn, to_person) if to_person else None
        query = "UPDATE frames SET assignee_id=?, task_id=? WHERE task_id=? AND review_status='pending_review'"
        params = [target, task_id if target else None, task_id]
        if from_person:
            query += " AND assignee_id=?"
            params.append(from_person)
        return conn.execute(query, params).rowcount
