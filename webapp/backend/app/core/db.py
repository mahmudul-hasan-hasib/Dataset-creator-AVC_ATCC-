from __future__ import annotations
import json, sqlite3, threading, time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Sequence

from app.core.config import DATA_DIR

DB_PATH = DATA_DIR / "app_state.db"
_lock = threading.Lock()

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  status TEXT NOT NULL,
  project TEXT,
  model_path TEXT,
  model_name TEXT,
  device TEXT,
  config_json TEXT,
  created_at REAL,
  updated_at REAL,
  started_at REAL,
  finished_at REAL,
  total_videos INTEGER DEFAULT 0,
  completed_videos INTEGER DEFAULT 0,
  total_frames INTEGER DEFAULT 0,
  scanned_frames INTEGER DEFAULT 0,
  saved_frames INTEGER DEFAULT 0,
  vehicles_extracted INTEGER DEFAULT 0,
  duplicates_skipped INTEGER DEFAULT 0,
  low_conf_saved INTEGER DEFAULT 0,
  rare_class_saved INTEGER DEFAULT 0,
  error TEXT,
  last_message TEXT
);
CREATE TABLE IF NOT EXISTS video_queue (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL,
  video_path TEXT NOT NULL,
  video_name TEXT NOT NULL,
  location_group TEXT,
  status TEXT NOT NULL,
  frame_count INTEGER DEFAULT 0,
  fps REAL DEFAULT 0,
  last_processed_frame_idx INTEGER DEFAULT -1,
  saved_count INTEGER DEFAULT 0,
  class_counts_json TEXT,
  error TEXT,
  created_at REAL,
  updated_at REAL,
  started_at REAL,
  finished_at REAL,
  FOREIGN KEY(job_id) REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS frames (
  id TEXT PRIMARY KEY,
  job_id TEXT,
  queue_item_id TEXT,
  project TEXT,
  source_video TEXT,
  source_video_path TEXT,
  location_group TEXT,
  frame_number INTEGER,
  video_timestamp_sec REAL,
  image_path TEXT,
  label_path TEXT,
  capture_trigger TEXT,
  model_file TEXT,
  model_hash_sha256 TEXT,
  device TEXT,
  settings_snapshot_json TEXT,
  review_status TEXT DEFAULT 'pending_review',
  width INTEGER,
  height INTEGER,
  blur_score REAL,
  dedup_hash TEXT,
  extracted_at_utc TEXT,
  created_at REAL,
  updated_at REAL
);
CREATE TABLE IF NOT EXISTS detections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  frame_id TEXT NOT NULL,
  class_id INTEGER,
  class_name TEXT,
  conf REAL,
  x1 REAL, y1 REAL, x2 REAL, y2 REAL,
  x_center REAL, y_center REAL, w REAL, h REAL,
  matched INTEGER DEFAULT 1,
  FOREIGN KEY(frame_id) REFERENCES frames(id)
);
CREATE TABLE IF NOT EXISTS job_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL,
  ts REAL,
  level TEXT,
  message TEXT
);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  role TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  must_change_password INTEGER NOT NULL DEFAULT 0,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  media_hash TEXT NOT NULL UNIQUE,
  user_id TEXT NOT NULL,
  expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS review_tasks (
  id TEXT PRIMARY KEY,
  project TEXT NOT NULL,
  title TEXT NOT NULL,
  note TEXT,
  created_by TEXT,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS project_classes (
  project TEXT PRIMARY KEY,
  names_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_logs_job ON job_logs(job_id, id);
CREATE INDEX IF NOT EXISTS idx_frames_queue ON frames(queue_item_id, frame_number);
CREATE INDEX IF NOT EXISTS idx_detections_frame ON detections(frame_id);
CREATE INDEX IF NOT EXISTS idx_frames_status ON frames(review_status);
CREATE INDEX IF NOT EXISTS idx_frames_project ON frames(project);
CREATE INDEX IF NOT EXISTS idx_frames_video ON frames(source_video);
CREATE INDEX IF NOT EXISTS idx_queue_job ON video_queue(job_id);
"""


# Added after the first release; applied to existing databases by init_db().
EXTRA_COLUMNS = {
    "jobs": {"requested_action": "TEXT", "stats_json": "TEXT", "current_frame": "INTEGER DEFAULT 0", "video_name": "TEXT", "video_path": "TEXT"},
    "video_queue": {"stats_json": "TEXT", "start_frame": "INTEGER DEFAULT 0", "output_dir": "TEXT"},
    "frames": {"task_id": "TEXT", "assignee_id": "TEXT", "reviewed_by": "TEXT", "reviewed_at": "REAL"},
}
# Indexes on columns that EXTRA_COLUMNS adds.
EXTRA_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_frames_task ON frames(task_id, assignee_id);
CREATE INDEX IF NOT EXISTS idx_frames_assignee ON frames(assignee_id, review_status);
"""


_conn: Optional[sqlite3.Connection] = None


def get_conn() -> sqlite3.Connection:
    """One connection for the whole process; every use holds ``_lock``."""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA synchronous=NORMAL")  # safe with WAL, far fewer disk flushes
    return _conn


def init_db() -> None:
    with _lock:
        conn = get_conn()
        try:
            conn.executescript(SCHEMA)
            for table, columns in EXTRA_COLUMNS.items():
                present = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in present:
                        try:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                        except sqlite3.OperationalError as e:
                            if "duplicate column" not in str(e):  # API and worker may start together
                                raise
            conn.executescript(EXTRA_INDEXES)
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return dict(row)


@contextmanager
def transaction():
    """Several statements that all happen or none do. An exception rolls them back."""
    with _lock:
        conn = get_conn()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def execute(query: str, params: Sequence[Any] = ()) -> int:
    """Run one statement and return the number of affected rows."""
    with _lock:
        conn = get_conn()
        try:
            count = conn.execute(query, params).rowcount
            conn.commit()
            return count
        except Exception:
            conn.rollback()
            raise


def fetchone(query: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute(query, params).fetchone()
            return _row_to_dict(row)
        except Exception:
            conn.rollback()
            raise


def fetchall(query: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    with _lock:
        conn = get_conn()
        try:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            conn.rollback()
            raise


def _merge_existing(table: str, key: str, data: Dict[str, Any]) -> Dict[str, Any]:
    existing = fetchone(f"SELECT * FROM {table} WHERE {key}=?", (data.get(key),)) if data.get(key) else None
    if existing:
        merged = dict(existing)
        merged.update({k: v for k, v in data.items() if v is not None or k in ("error","finished_at","started_at","last_message","model_name","device","model_path")})
        # allow explicit None for some fields
        for k in ("error","finished_at","started_at","last_message","model_name","device","model_path"):
            if k in data:
                merged[k] = data[k]
        return merged
    return data


def upsert_job(job: Dict[str, Any]) -> None:
    job = _merge_existing("jobs", "id", job)
    cols = ["id","type","status","project","model_path","model_name","device","config_json","created_at","updated_at","started_at","finished_at","total_videos","completed_videos","total_frames","scanned_frames","saved_frames","vehicles_extracted","duplicates_skipped","low_conf_saved","rare_class_saved","error","last_message","video_name","video_path"]
    vals = [job.get(c) for c in cols]
    placeholders = ",".join(["?"]*len(cols))
    updates = ",".join([f"{c}=excluded.{c}" for c in cols if c != "id"])
    execute(f"INSERT INTO jobs ({','.join(cols)}) VALUES ({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}", vals)


def get_job_db(job_id: str) -> Optional[Dict[str, Any]]:
    row = fetchone("SELECT * FROM jobs WHERE id=?", (job_id,))
    if row and row.get("config_json"):
        try: row["config"] = json.loads(row["config_json"])
        except Exception: row["config"] = {}
    return row


def upsert_queue_item(item: Dict[str, Any]) -> None:
    item = _merge_existing("video_queue", "id", item)
    cols = ["id","job_id","video_path","video_name","location_group","status","frame_count","fps","last_processed_frame_idx","saved_count","class_counts_json","error","created_at","updated_at","started_at","finished_at","start_frame"]
    vals = [item.get(c) for c in cols]
    placeholders = ",".join(["?"]*len(cols))
    updates = ",".join([f"{c}=excluded.{c}" for c in cols if c != "id"])
    execute(f"INSERT INTO video_queue ({','.join(cols)}) VALUES ({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}", vals)


def update_row(table: str, row_id: str, only_if_status: Optional[Sequence[str]] = None, **fields: Any) -> bool:
    """Update columns of one job/queue row. With ``only_if_status`` the change is an atomic
    state transition: it returns False and changes nothing if the row is in another state."""
    fields.setdefault("updated_at", time.time())
    query = f"UPDATE {table} SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?"
    params = [*fields.values(), row_id]
    if only_if_status:
        query += f" AND status IN ({','.join('?' * len(only_if_status))})"
        params += list(only_if_status)
    return execute(query, params) > 0


def list_queue_items(job_id: str) -> List[Dict[str, Any]]:
    rows = fetchall("SELECT * FROM video_queue WHERE job_id=? ORDER BY created_at ASC", (job_id,))
    for r in rows:
        if r.get("class_counts_json"):
            try: r["class_counts"] = json.loads(r["class_counts_json"])
            except Exception: r["class_counts"] = {}
    return rows


def insert_frame(frame: Dict[str, Any], detections: List[Dict[str, Any]]) -> None:
    cols = ["id","job_id","queue_item_id","project","source_video","source_video_path","location_group","frame_number","video_timestamp_sec","image_path","label_path","capture_trigger","model_file","model_hash_sha256","device","settings_snapshot_json","review_status","width","height","blur_score","dedup_hash","extracted_at_utc","created_at","updated_at"]
    vals = [frame.get(c) for c in cols]
    placeholders = ",".join(["?"]*len(cols))
    with _lock:
        conn = get_conn()
        try:
            conn.execute(f"INSERT OR REPLACE INTO frames ({','.join(cols)}) VALUES ({placeholders})", vals)
            conn.execute("DELETE FROM detections WHERE frame_id=?", (frame["id"],))
            for d in detections:
                xyxy = d.get("xyxy") or [0,0,0,0]
                yolo = d.get("yolo_norm") or [0,0,0,0]
                conn.execute(
                    """INSERT INTO detections(frame_id,class_id,class_name,conf,x1,y1,x2,y2,x_center,y_center,w,h,matched)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (frame["id"], d.get("class_id"), d.get("class_name"), d.get("conf"), *xyxy, *yolo, 1 if d.get("matched", True) else 0)
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def list_frames(status: Optional[str]=None, project: Optional[str]=None, source_video: Optional[str]=None,
                capture_trigger: Optional[str]=None, cls: Optional[str]=None, limit: int=200, offset: int=0,
                task_id: Optional[str]=None, assignee: Optional[str]=None) -> List[Dict[str, Any]]:
    """``assignee``: a user id, or "none" for unassigned frames."""
    q = """SELECT frames.*, a.name AS assignee_name, r.name AS reviewer_name FROM frames
           LEFT JOIN users a ON a.id=assignee_id LEFT JOIN users r ON r.id=reviewed_by WHERE 1=1"""
    params: List[Any] = []
    if status: q += " AND review_status=?"; params.append(status)
    if project: q += " AND project=?"; params.append(project)
    if source_video: q += " AND source_video=?"; params.append(source_video)
    if capture_trigger: q += " AND capture_trigger=?"; params.append(capture_trigger)
    if cls:
        q += " AND frames.id IN (SELECT frame_id FROM detections WHERE class_name=?)"; params.append(cls)
    if task_id: q += " AND task_id=?"; params.append(task_id)
    if assignee == "none": q += " AND assignee_id IS NULL"
    elif assignee: q += " AND assignee_id=?"; params.append(assignee)
    # within a task, in the order of the video
    q += " ORDER BY source_video, frame_number" if task_id else " ORDER BY frames.created_at DESC"
    q += " LIMIT ? OFFSET ?"
    params += [limit, offset]
    return fetchall(q, params)


def get_frame(frame_id: str) -> Optional[Dict[str, Any]]:
    row = fetchone("SELECT * FROM frames WHERE id=?", (frame_id,))
    if not row: return None
    dets = fetchall("SELECT class_id,class_name,conf,x1,y1,x2,y2,x_center,y_center,w,h,matched FROM detections WHERE frame_id=? ORDER BY id ASC", (frame_id,))
    out = []
    for d in dets:
        out.append({
            "class_id": d["class_id"], "class_name": d["class_name"], "conf": d["conf"],
            "xyxy": [d["x1"], d["y1"], d["x2"], d["y2"]],
            "yolo_norm": [d["x_center"], d["y_center"], d["w"], d["h"]],
            "matched": bool(d["matched"]),
        })
    row["detections"] = out
    if row.get("settings_snapshot_json"):
        try: row["settings_snapshot"] = json.loads(row["settings_snapshot_json"])
        except Exception: row["settings_snapshot"] = {}
    return row


def update_frame_review(frame_id: str, status: str, user_id: str) -> None:
    now, done = time.time(), status != "pending_review"
    execute("UPDATE frames SET review_status=?, updated_at=?, reviewed_by=?, reviewed_at=? WHERE id=?",
            (status, now, user_id if done else None, now if done else None, frame_id))


def save_classes(project: str, names: Dict[int, str]) -> None:
    """Remembered so that people can review while the model is not loaded."""
    execute("INSERT INTO project_classes(project, names_json) VALUES(?,?) ON CONFLICT(project) DO UPDATE SET names_json=excluded.names_json", (project, json.dumps(names)))


def get_classes(project: str) -> List[Dict[str, Any]]:
    row = fetchone("SELECT names_json FROM project_classes WHERE project=?", (project,))
    if row:
        return sorted(({"id": int(k), "name": v} for k, v in json.loads(row["names_json"]).items()), key=lambda c: c["id"])
    return fetchall("SELECT DISTINCT d.class_id AS id, d.class_name AS name FROM detections d JOIN frames f ON f.id=d.frame_id WHERE f.project=? AND d.class_id>=0 ORDER BY d.class_id", (project,))


def update_frame_detections(frame_id: str, detections: List[Dict[str, Any]], label_path: str, width: int, height: int) -> None:
    with _lock:
        conn = get_conn()
        try:
            conn.execute("DELETE FROM detections WHERE frame_id=?", (frame_id,))
            for d in detections:
                xyxy = d.get("xyxy") or [0,0,0,0]
                yolo = d.get("yolo_norm")
                if not yolo:
                    x1,y1,x2,y2 = xyxy
                    bw=max(0.0,x2-x1); bh=max(0.0,y2-y1)
                    yolo = [(x1+bw/2)/max(1,width),(y1+bh/2)/max(1,height),bw/max(1,width),bh/max(1,height)]
                conn.execute(
                    """INSERT INTO detections(frame_id,class_id,class_name,conf,x1,y1,x2,y2,x_center,y_center,w,h,matched)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (frame_id, d.get("class_id"), d.get("class_name"), d.get("conf",1.0), *xyxy, *yolo, 1 if d.get("matched", True) else 0)
                )
            conn.execute("UPDATE frames SET label_path=?, updated_at=? WHERE id=?", (label_path, time.time(), frame_id))
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def frame_stats(project: Optional[str]=None) -> Dict[str, Any]:
    where = "WHERE project=?" if project else ""
    params = [project] if project else []
    rows = fetchall(f"SELECT review_status, COUNT(*) c FROM frames {where} GROUP BY review_status", params)
    by_status = {r["review_status"]: r["c"] for r in rows}
    rows2 = fetchall(f"SELECT capture_trigger, COUNT(*) c FROM frames {where} GROUP BY capture_trigger", params)
    by_trigger = {r["capture_trigger"]: r["c"] for r in rows2}
    return {"by_status": by_status, "by_trigger": by_trigger}


init_db()
