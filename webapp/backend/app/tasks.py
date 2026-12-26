"""Automatic extraction. The save rules and their order live in core/decision.py.

Jobs run one at a time on a thread of the API process, so the preview and the extraction
share one loaded model.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.class_names import resolve_caps, resolve_selected
from app.core.config import DEFAULT_CONFIG, output_dir
from app.core.db import fetchall, fetchone, get_job_db, insert_frame, list_queue_items, update_row
from app.core.decision import BELOW_CONFIDENCE, BLUR, CLASS_CAP, LOW_CONFIDENCE, NO_VEHICLES, RARE, TOO_FEW, Decision, SaveState, decide, detection_floor
from app.core.exporter import ordered_names, save_raw_image, save_yolo_labels, write_coco, write_data_yaml
from app.core.job_store import append_log, publish_job
from app.core.run_output import SPLITS, RunOutput, create_run_dir
from app.core.sampling import combined_hash, laplacian_blur_score
from app.core.tracking import IouTracker
from app.core.video_service import VideoService
from app.core.yolo_service import MODEL_LOAD_LOCK, YoloService, memory_problem, yolo_service

logger = logging.getLogger("app.extraction")

CONTROL_INTERVAL = 0.25     # how often pause/stop/config changes are read
CHECKPOINT_INTERVAL = 0.5   # progress is also stored after every saved frame
SUMMARY_INTERVAL = 15.0     # skip-reason summary in the job log

# What to change when a video ends with nothing saved, by its most common skip reason.
ZERO_SAVED_HINTS = {
    NO_VEHICLES: "The model found no vehicles of the selected classes. Check the class selection and that the model fits this footage.",
    BELOW_CONFIDENCE: "Every vehicle was below the confidence threshold. Lower Confidence.",
    TOO_FEW: "Frames had fewer vehicles than Min vehicles. Lower it.",
    BLUR: "Every frame scored below the blur threshold. Lower Blur threshold.",
    CLASS_CAP: "The per-class caps block every detected class. Raise or remove them.",
}


def get_model(path: str, cfg: Dict[str, Any]) -> YoloService:
    """The preview's model when it is the same file, else a separate one for this job."""
    with MODEL_LOAD_LOCK:  # also waits for a load that is already under way
        if yolo_service.loaded and yolo_service.model_path == Path(path).resolve():
            return yolo_service.snapshot()
        model = YoloService()
        model.load(path, require_gpu=bool(cfg["require_gpu"]), allow_cpu_fallback=bool(cfg["allow_cpu_fallback"]))
        return model


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _new_stats() -> Dict[str, Any]:
    return {"scanned": 0, "detected": 0, "saved": 0, "vehicles": 0, "low_conf": 0, "rare": 0,
            "skip_counts": {}, "class_counts": {}, "class_frames": {}}


def _load_stats(item: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return {**_new_stats(), **json.loads(item.get("stats_json") or "{}")}
    except ValueError:
        return _new_stats()


class JobRunner:
    def __init__(self, job_id: str, stopping: threading.Event):
        self.id = job_id
        self.stopping = stopping  # the server is shutting down
        self.model: Optional[YoloService] = None
        self.job = get_job_db(job_id) or {}
        self.project = str(self.job.get("project") or "AVC").upper()
        self.items = list_queue_items(job_id)
        self.stats = {i["id"]: _load_stats(i) for i in self.items}
        self.rate: deque = deque()   # (time, scanned, video frame) samples
        self.last_control = self.last_checkpoint = 0.0
        self.last_summary = time.time()
        self.config_json: Optional[str] = None
        self.cfg: Dict[str, Any] = {}

    # ---- settings -------------------------------------------------------
    def load_config(self, config_json: str) -> None:
        """Use the snapshot stored with the job, never the live global settings."""
        self.config_json = config_json
        self.cfg = {**DEFAULT_CONFIG, **json.loads(config_json or "{}")}
        if self.model:
            self.resolve_classes()

    def resolve_classes(self) -> None:
        names = self.model.names.values()
        self.selected, unknown = resolve_selected(self.cfg.get("selected_classes"), names)
        self.caps = resolve_caps(self.cfg.get("per_class_caps"), names)
        if unknown:
            self.log("WARNING", f"Classes not in this model were ignored: {', '.join(unknown)}")
        if self.selected is not None and not self.selected:
            raise RuntimeError("None of the selected classes exist in the loaded model")

    def write_run_details(self, out: RunOutput, item: Dict[str, Any]) -> None:
        out.write_header({
            "source_video": item["video_name"], "source_video_path": item["video_path"], "fps": item["fps"], "frame_count": item["frame_count"],
            "project": self.project, "job_id": self.id, "location_group": item.get("location_group"),
            "model_name": self.model.model_name, "model_hash_sha256": self.model.model_hash, "device": self.model.device,
            "classes": {str(k): v for k, v in self.model.names.items()},
            "selected_classes": sorted(self.selected) if self.selected else list(self.model.names.values()),
            "settings": self.cfg, "updated_at_utc": _iso_now(),
        })

    def log(self, level: str, message: str) -> None:
        append_log(self.id, level, message)

    # ---- control and progress ------------------------------------------
    def control(self, out: RunOutput, item: Dict[str, Any]) -> Optional[str]:
        """Return "pause"/"stop"/"lost" when the loop must end; pick up config changes."""
        if self.stopping.is_set():
            return "pause"
        now = time.time()
        if now - self.last_control < CONTROL_INTERVAL:
            return None
        self.last_control = now
        row = get_job_db(self.id)
        if not row or row["status"] != "running":
            return "lost"
        if row["config_json"] != self.config_json:
            self.load_config(row["config_json"])
            self.write_run_details(out, item)
            self.log("INFO", "Updated settings applied")
        return row.get("requested_action")

    def checkpoint(self, item: Dict[str, Any], message: Optional[str] = None, publish: bool = True) -> None:
        """Store progress of the current video and the totals of the whole job."""
        stats = self.stats[item["id"]]
        update_row("video_queue", item["id"], status=item["status"], error=item.get("error"),
                   last_processed_frame_idx=item["last_processed_frame_idx"], frame_count=item["frame_count"], fps=item["fps"],
                   saved_count=stats["saved"], class_counts_json=json.dumps(stats["class_counts"]), stats_json=json.dumps(stats),
                   output_dir=item.get("output_dir"), started_at=item.get("started_at"), finished_at=item.get("finished_at"))
        totals = {k: sum(s[k] for s in self.stats.values()) for k in ("scanned", "detected", "saved", "vehicles", "low_conf", "rare")}
        merged = {k: dict(sum((Counter(s[k]) for s in self.stats.values()), Counter())) for k in ("skip_counts", "class_counts", "class_frames")}
        done = total = 0
        for i in self.items:
            start = int(i.get("start_frame") or 0)
            length = max(0, int(i.get("frame_count") or 0) - start)
            position = max(0, int(i["last_processed_frame_idx"]) + 1 - start)
            total += length
            done += length if i["status"] == "completed" else min(length, position)
        speed = eta = None
        if len(self.rate) > 1:
            (t0, s0, f0), (t1, s1, f1) = self.rate[0], self.rate[-1]
            if t1 > t0 and f1 > f0:
                speed = round((s1 - s0) / (t1 - t0), 1)
                eta = round((total - done) * (t1 - t0) / (f1 - f0))
        extra = {**merged, "progress": round(100 * done / total, 2) if total else 0.0, "processing_fps": speed, "eta_sec": eta,
                 "detections_found": totals["detected"], "output_dir": item.get("output_dir")}
        fields = {"last_message": message} if message else {}
        update_row("jobs", self.id, scanned_frames=totals["scanned"], saved_frames=totals["saved"], vehicles_extracted=totals["vehicles"],
                   low_conf_saved=totals["low_conf"], rare_class_saved=totals["rare"], duplicates_skipped=merged["skip_counts"].get("duplicate", 0),
                   total_frames=sum(int(i.get("frame_count") or 0) for i in self.items), total_videos=len(self.items),
                   completed_videos=sum(i["status"] == "completed" for i in self.items),
                   current_frame=max(0, int(item["last_processed_frame_idx"])), video_name=item["video_name"], video_path=item["video_path"],
                   stats_json=json.dumps(extra), **fields)
        self.last_checkpoint = time.time()
        if publish:
            publish_job(self.id)

    def log_summary(self, item: Dict[str, Any]) -> None:
        s = self.stats[item["id"]]
        skips = ", ".join(f"{k}={v}" for k, v in sorted(s["skip_counts"].items(), key=lambda kv: -kv[1])) or "none"
        self.log("INFO", f"{item['video_name']} frame {item['last_processed_frame_idx']}: scanned={s['scanned']} vehicles_detected={s['detected']} saved={s['saved']} skipped: {skips}")
        self.last_summary = time.time()

    def log_finished(self, item: Dict[str, Any]) -> None:
        self.log_summary(item)
        s = self.stats[item["id"]]
        if s["saved"]:
            self.log("INFO", f"Saved {s['saved']} frames to {item['output_dir']}")
            return
        reason = max(s["skip_counts"], key=s["skip_counts"].get, default="")
        hint = ZERO_SAVED_HINTS.get(reason, "No frames could be read." if not s["scanned"] else "")
        self.log("WARNING", f"No frames were saved from {item['video_name']}. {hint}")

    # ---- saving ---------------------------------------------------------
    def save(self, item: Dict[str, Any], out: RunOutput, video_path: Path, frame, index: int, decision: Decision) -> None:
        """Write the untouched frame, its YOLO label and annotations.json, then the database row."""
        height, width = frame.shape[:2]
        base = f"frame_{index:06d}"
        timestamp = round(index / max(1.0, float(item["fps"] or 0)), 4)
        split = out.split_for(index, timestamp, {s: float(self.cfg[f"split_{s}"]) for s in SPLITS})
        image_path = save_raw_image(out.root / split / "images", base, frame)
        label_path = save_yolo_labels(out.root / split / "labels", base, decision.detections, self.model.names)
        out.add_frame({
            "frame_index": index, "timestamp": timestamp, "source_video": video_path.name, "model_name": self.model.model_name,
            "split": split, "image": f"{split}/images/{image_path.name}", "label": f"{split}/labels/{label_path.name}", "width": width, "height": height,
            "capture_trigger": decision.trigger, "blur_score": round(decision.blur or 0.0, 1),
            "detections": [{
                "tracker_id": d.get("tracker_id"), "class_id": d["class_id"], "class_name": d["class_name"],
                "confidence": round(d["conf"], 4), "xyxy": [round(v, 2) for v in d["xyxy"]],
            } for d in decision.detections],
        })
        now = time.time()
        frame_id = f"{self.project}_{video_path.stem}_frame_{index:06d}_{uuid.uuid4().hex[:6]}"
        insert_frame({
            "id": frame_id, "job_id": self.id, "queue_item_id": item["id"], "project": self.project,
            "source_video": video_path.name, "source_video_path": str(video_path), "location_group": item.get("location_group"),
            "frame_number": index, "video_timestamp_sec": timestamp, "image_path": str(image_path), "label_path": str(label_path),
            "capture_trigger": decision.trigger, "model_file": self.model.model_name, "model_hash_sha256": self.model.model_hash, "device": self.model.device,
            "settings_snapshot_json": json.dumps(self.cfg), "review_status": "pending_review", "width": width, "height": height,
            "blur_score": decision.blur, "dedup_hash": json.dumps(decision.frame_hash or {}), "extracted_at_utc": _iso_now(),
            "created_at": now, "updated_at": now,
        }, decision.detections)

    def restore_state(self, item: Dict[str, Any]) -> SaveState:
        """Rebuild cooldown, dedup and cap state from what was already saved."""
        rows = fetchall("SELECT frame_number, dedup_hash FROM frames WHERE queue_item_id=? ORDER BY frame_number DESC LIMIT ?",
                        (item["id"], int(self.cfg["dedup_window"])))
        state = SaveState(class_frames=dict(self.stats[item["id"]]["class_frames"]))
        if rows:
            state.last_saved_frame = int(rows[0]["frame_number"])
        for row in reversed(rows):
            saved_hash = json.loads(row["dedup_hash"] or "{}")
            if saved_hash:
                state.recent_hashes.append(saved_hash)
        return state

    # ---- main loops -----------------------------------------------------
    def write_coco(self, item: Dict[str, Any]) -> None:
        if self.cfg.get("export_coco") and item.get("output_dir"):
            write_coco(Path(item["output_dir"]), RunOutput(Path(item["output_dir"])).read_frames(), self.model.names)

    def process_video(self, item: Dict[str, Any], videos: VideoService) -> Optional[str]:
        """Process one video from its checkpoint. Returns the action that interrupted it."""
        video_path = Path(item["video_path"])
        meta = videos.open(video_path)
        item.update(frame_count=meta.frame_count, fps=meta.fps, status="running", error=None, started_at=item.get("started_at") or time.time())
        if not item.get("output_dir"):  # a resumed job keeps its folder
            item["output_dir"] = str(create_run_dir(output_dir(self.cfg), video_path))
        out = RunOutput(Path(item["output_dir"]))
        self.write_run_details(out, item)
        write_data_yaml(out.root, ordered_names(self.model.names))
        tracker = IouTracker(meta.fps, next_id=out.max_tracker_id + 1)
        state = self.restore_state(item)
        stats = self.stats[item["id"]]
        done = int(item["last_processed_frame_idx"])
        if state.last_saved_frame is not None:
            done = max(done, state.last_saved_frame)  # crashed between saving and checkpointing
        index = done + max(1, int(self.cfg["frame_step"])) if done >= 0 else int(item.get("start_frame") or 0)
        self.rate.clear()
        self.log("INFO", f"Processing {video_path.name} from frame {index} of {meta.frame_count}. Output: {out.root}")
        self.checkpoint(item, "Processing")

        while index < meta.frame_count:
            action = self.control(out, item)
            if action:
                return action
            ok, frame, actual = videos.seek(index)
            if not ok or frame is None:
                self.log("WARNING", f"{video_path.name}: no readable frame at {index} of {meta.frame_count}; treating it as the end")
                break
            index = actual
            detections = self.model.detect(frame, conf=detection_floor(self.cfg))
            tracker.update(index, detections, frame_size=(frame.shape[1], frame.shape[0]))
            decision = decide(index, detections, self.cfg, state, blur_fn=lambda: laplacian_blur_score(frame),
                              hash_fn=lambda: combined_hash(frame), selected=self.selected, caps=self.caps)
            stats["scanned"] += 1
            stats["detected"] += len(detections)
            if decision.save:
                self.save(item, out, video_path, frame, index, decision)
                counts = Counter(d["class_name"] for d in decision.detections)
                state.record(index, decision.frame_hash, set(counts), int(self.cfg["dedup_window"]))
                stats["class_frames"] = dict(state.class_frames)
                stats["class_counts"] = dict(Counter(stats["class_counts"]) + counts)
                stats["saved"] += 1
                stats["vehicles"] += len(decision.detections)
                stats["low_conf"] += decision.trigger == LOW_CONFIDENCE
                stats["rare"] += decision.trigger == RARE
                self.log("SAVED", f"{video_path.name} frame {index} ({decision.trigger}, {decision.detail})")
            else:
                stats["skip_counts"][decision.reason] = stats["skip_counts"].get(decision.reason, 0) + 1
            item["last_processed_frame_idx"] = index

            now = time.time()
            self.rate.append((now, stats["scanned"], index))
            while now - self.rate[0][0] > 10:
                self.rate.popleft()
            if decision.save or now - self.last_checkpoint >= CHECKPOINT_INTERVAL:
                outcome = "Saved" if decision.save else "Skipped"
                self.checkpoint(item, f"{outcome} frame {index}: {decision.reason}" + (f" ({decision.detail})" if decision.detail else ""))
            if now - self.last_summary >= SUMMARY_INTERVAL:
                self.log_summary(item)
            index += max(1, int(self.cfg["frame_step"]))
        return None

    def run(self) -> str:
        self.load_config(self.job["config_json"])
        model_path = self.cfg.get("model_path") or self.job.get("model_path")
        if not model_path:
            raise RuntimeError("No model path was stored with this job")
        update_row("jobs", self.id, last_message="Loading model")
        publish_job(self.id)
        self.model = get_model(model_path, self.cfg)
        self.log("INFO", f"Model ready: {self.model.model_name} on {self.model.device_label}")
        self.resolve_classes()
        update_row("jobs", self.id, model_path=str(self.model.model_path), model_name=self.model.model_name, device=self.model.device)

        videos = VideoService()
        try:
            for item in self.items:
                if item["status"] == "completed":
                    continue
                action = None
                try:
                    action = self.process_video(item, videos)
                except (OSError, RuntimeError) as e:
                    if type(e).__module__.startswith("torch") or memory_problem(e):
                        raise  # the machine failed, not this video
                    item.update(status="failed", error=str(e), finished_at=time.time())
                    self.log("ERROR", f"{item['video_name']}: {e}")
                    self.checkpoint(item, str(e))
                    continue
                if action == "lost":
                    return "lost"  # its state was changed elsewhere
                if action:
                    item["status"] = {"pause": "paused", "stop": "cancelled"}[action]
                    self.write_coco(item)
                    self.checkpoint(item, publish=False)
                    self.log_summary(item)
                    return item["status"]
                self.write_coco(item)
                item.update(status="completed", finished_at=time.time())
                self.checkpoint(item)
                self.log_finished(item)
        finally:
            videos.close()
        return "failed" if self.items and all(i["status"] == "failed" for i in self.items) else "completed"


def run_job(job_id: str, stopping: threading.Event) -> str:
    if not update_row("jobs", job_id, ["queued"], status="running", error=None, finished_at=None, requested_action=None, last_message="Starting"):
        return "not queued"
    if not (get_job_db(job_id) or {}).get("started_at"):
        update_row("jobs", job_id, started_at=time.time())
    append_log(job_id, "INFO", "Job started")
    runner, error = None, None
    try:
        runner = JobRunner(job_id, stopping)
        status = runner.run()
    except Exception as e:
        problem = memory_problem(e)
        status, error = "failed", problem or str(e) or type(e).__name__
        if problem:
            yolo_service.unload()  # may be unusable now; load it again next time
        logger.exception("Job %s failed", job_id)
    if status == "lost":
        return status
    failed = [i for i in runner.items if i["status"] == "failed"] if runner else []
    if status == "failed" and not error:
        error = failed[0].get("error") if failed else "Failed"
    message = error or status.capitalize()
    if status == "completed" and failed:
        message = f"Completed, but {len(failed)} of {len(runner.items)} videos failed"
    update_row("jobs", job_id, ["running"], status=status, error=error, requested_action=None, finished_at=None if status == "paused" else time.time(), last_message=message)
    job = publish_job(job_id) or {}
    append_log(job_id, "ERROR" if status == "failed" else "INFO",
               f"Job {status}: {message}. scanned={job.get('scanned_frames')} vehicles_detected={job.get('detections_found')} saved={job.get('saved_frames')} skipped={job.get('skip_counts')}")
    return status


class JobQueue:
    """Runs queued jobs, oldest first. The queue is the jobs table, so it survives restarts."""

    def __init__(self) -> None:
        self._wake, self._stopping = threading.Event(), threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._stopping.clear()
        self._thread = threading.Thread(target=self._loop, name="extraction", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        """Checkpoint and pause the running job, then end the thread."""
        self._stopping.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stopping.is_set():
            self._wake.clear()
            try:
                row = fetchone("SELECT id FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1")
                if row:
                    run_job(row["id"], self._stopping)
                    continue
            except Exception:
                logger.exception("Extraction thread error")
                self._stopping.wait(5)
                continue
            self._wake.wait()


job_queue = JobQueue()
