from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread
from typing import Any, Dict, List, Optional

import cv2
from fastapi import Body, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse

from app.api.team import authorize, router as team_router
from app.core.accounts import ADMIN
from app.core.config import (
    APP_DIR, DEFAULT_CLASSES, DEFAULT_CONFIG, MODELS_DIR, PROJECT_DEFAULTS, VIDEO_SUFFIXES,
    ensure_dirs, input_dir, load_config, output_dir, save_config,
)
from app.core.db import (
    execute, fetchall, fetchone, frame_stats, get_classes, get_frame, init_db, insert_frame, list_frames, list_queue_items, save_classes,
    transaction, update_frame_detections, update_frame_review, update_row, upsert_job, upsert_queue_item,
)
from app.core.exporter import export_dataset, next_frame_basename, plan_split, save_raw_image, save_yolo_labels
from app.core.job_store import (
    ACTIVE, RESUMABLE, append_log, current_job, get_job, get_logs, list_jobs as list_jobs_public, publish_job, recover_jobs, request_action, version,
)
from app.core import preview_service
from app.core.preview_service import preview_status
from app.core.settings_schema import SettingsError, validate_settings
from app.core.video_service import close_readers, count_frames_fast, open_video_capture, probe_video, read_frame_at, video_meta
from app.core.yolo_service import MODEL_LOAD_LOCK, discover_model_path, memory_problem, yolo_service as _yolo
from app.tasks import job_queue

ensure_dirs()
init_db()


@asynccontextmanager
async def _lifespan(_: FastAPI):
    recover_jobs()
    preview_service.clean_up()
    job_queue.start()
    yield
    preview_service.stop()
    await run_in_threadpool(job_queue.stop)
    close_readers()


app = FastAPI(title="AVC/ATCC Frame Extractor API", version="2.0.0", lifespan=_lifespan, dependencies=[Depends(authorize)])
app.include_router(team_router)

_cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001")
_cors_origins = [o.strip() for o in _cors_origins_env.split(",") if o.strip()] or ["http://localhost:3000", "http://127.0.0.1:3000"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Accept-Ranges", "Content-Length", "Content-Type"],
)

_model_meta: Dict[str, Any] = {"project": None, "model_path": None, "source": None}
_start_lock = Lock()  # two quick presses of Play must not start two jobs
_model_loading: Dict[str, Any] = {"project": None, "errors": {}}  # background load started by /api/model/status


def _hardware_info() -> Dict[str, Any]:
    return _yolo.hardware_info()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _project_key(project: str) -> str:
    p = str(project or "AVC").upper()
    if p not in PROJECT_DEFAULTS:
        raise HTTPException(status_code=400, detail=f"Unknown project: {project}")
    return p


def _config_model_path(project: str, config: Dict[str, Any]) -> str:
    p = _project_key(project)
    return str(config.get("avc_model_path" if p == "AVC" else "atcc_model_path") or "")


def _set_config_model_path(project: str, path: str, config: Dict[str, Any]) -> Dict[str, Any]:
    p = _project_key(project)
    key = "avc_model_path" if p == "AVC" else "atcc_model_path"
    config[key] = path
    config["last_project"] = p
    save_config(config)
    return config


def _safe_video_path(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = (input_dir(load_config()) / p).resolve()
    else:
        p = p.resolve()
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"Video not found: {p}")
    return p


def _check_folder(value: Any, label: str, write: bool = True) -> str:
    """Empty means the default folder. Otherwise the folder must already exist."""
    text = str(value or "").strip()
    if not text:
        return ""
    folder = Path(text)
    if not folder.is_absolute() or not folder.is_dir():
        raise HTTPException(status_code=422, detail=f"{label} folder does not exist: {text}")
    if write and not os.access(folder, os.W_OK):
        raise HTTPException(status_code=422, detail=f"{label} folder is not writable: {text}")
    return str(folder)


def _model_status_payload(project: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    config = config or load_config()
    project = _project_key(project)
    configured = _config_model_path(project, config)
    discovered, source = discover_model_path(project, configured)
    hw = _hardware_info()
    payload: Dict[str, Any] = {
        "ok": True,
        "project": project,
        "loaded": _yolo.loaded and _model_meta.get("project") == project,
        "model_path": str(_yolo.model_path) if _yolo.loaded and _model_meta.get("project") == project else (str(discovered) if discovered else None),
        "model_name": _yolo.model_path.name if _yolo.loaded and _model_meta.get("project") == project and _yolo.model_path else (discovered.name if discovered else None),
        "configured_path": configured or None,
        "resolved_path": str(discovered) if discovered else None,
        "resolve_source": source,
        "device": _yolo.device if _yolo.loaded else ("cuda:0" if hw["cuda_available"] else "cpu"),
        "device_label": _yolo.device_label if _yolo.loaded else ("GPU" if hw["cuda_available"] else "CPU"),
        "half": _yolo.half if _yolo.loaded else bool(hw["cuda_available"]),
        "model_hash_sha256": _yolo.model_hash if _yolo.loaded else None,
        "classes": _yolo.class_names() if _yolo.loaded and _model_meta.get("project") == project else [],
        "names_map": {str(k): v for k, v in _yolo.names.items()} if _yolo.loaded and _model_meta.get("project") == project else {},
        "error": None,
        "hardware": hw,
        "require_gpu": bool(config.get("require_gpu", True)),
        "allow_cpu_fallback": bool(config.get("allow_cpu_fallback", False)),
    }
    if not discovered and not payload["loaded"]:
        payload["error"] = f"Model not found. Configure path or place {PROJECT_DEFAULTS[project]['model']} in backend/models."
    if _yolo.loaded and _model_meta.get("project") == project and _yolo.last_error:
        payload["error"] = _yolo.last_error
    return payload


def _load_model_for_project(project: str, model_path: Optional[str] = None) -> Dict[str, Any]:
    with MODEL_LOAD_LOCK:
        config = load_config()
        project = _project_key(project)
        configured = model_path or _config_model_path(project, config)
        resolved, source = discover_model_path(project, configured)
        if not resolved:
            _model_meta.update({"project": project, "model_path": configured or None, "source": source})
            return {"ok": False, "project": project, "loaded": False, "model_path": configured or None, "resolved_path": None, "resolve_source": source, "error": f"Model not found for {project}.", "classes": [], "hardware": _hardware_info()}
        require_gpu = bool(config.get("require_gpu", True))
        allow_cpu_fallback = bool(config.get("allow_cpu_fallback", False))
        info = _yolo.load(resolved, require_gpu=require_gpu, allow_cpu_fallback=allow_cpu_fallback)
        _model_meta.update({"project": project, "model_path": str(resolved), "source": source})
        _set_config_model_path(project, str(resolved), config)
        save_classes(project, _yolo.names)
        return {"ok": True, "project": project, "resolve_source": source, "configured_path": configured or str(resolved), "resolved_path": str(resolved), "hardware": _hardware_info(), **info}


def _frame_meta_payload(video_path: Path) -> Dict[str, Any]:
    cap = open_video_capture(video_path)
    try:
        meta = video_meta(cap)
    finally:
        cap.release()
    probed = probe_video(video_path) or {}
    if probed:
        if probed.get("fps") and 0 < float(probed["fps"]) <= 240:
            meta["fps"] = float(probed["fps"])
        if probed.get("frame_count"):
            meta["frame_count"] = int(probed["frame_count"])
        if probed.get("width"):
            meta["width"] = int(probed["width"])
        if probed.get("height"):
            meta["height"] = int(probed["height"])
    return {"path": str(video_path), **meta, "frame_count_estimated": count_frames_fast(video_path)}


@app.get("/api/health")
async def health() -> Dict[str, Any]:
    """Instant: runs on the event loop and only reads values that are already in memory."""
    return {"ok": True, "time": time.time(), "pid": os.getpid()}


@app.get("/api/system/hardware")
def system_hardware() -> Dict[str, Any]:
    hw = _hardware_info()
    config = load_config()
    return {"ok": True, **hw, "require_gpu": bool(config.get("require_gpu", True)), "allow_cpu_fallback": bool(config.get("allow_cpu_fallback", False)), "warning": (None if hw["cuda_available"] else "CUDA unavailable. Check NVIDIA driver, CUDA-compatible PyTorch build, and container GPU passthrough.")}


def _folders() -> Dict[str, str]:
    """The folders in use, with the defaults filled in."""
    config = load_config()
    return {"input": str(input_dir(config)), "output": str(output_dir(config))}


@app.get("/api/config")
def get_config_endpoint() -> Dict[str, Any]:
    return {"ok": True, "config": load_config(), "defaults": DEFAULT_CONFIG, "folders": _folders()}


@app.post("/api/config")
def update_config_endpoint(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        payload = validate_settings(payload)
    except SettingsError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if payload.get("output_root"):
        payload["output_root"] = _check_folder(payload["output_root"], "Output")
    if payload.get("input_root"):
        payload["input_root"] = _check_folder(payload["input_root"], "Input", write=False)
    config = load_config()
    chosen = payload.get("selected_classes_by_project")
    if isinstance(chosen, dict):  # one project is sent at a time; keep the others
        payload["selected_classes_by_project"] = {**(config.get("selected_classes_by_project") or {}), **chosen}
    for k in DEFAULT_CONFIG.keys():
        if k in payload and payload[k] is not None:
            config[k] = payload[k]
    config["last_project"] = str(config.get("last_project") or "AVC").upper()
    config["split_group_by"] = str(config.get("split_group_by") or "source_video")
    save_config(config)
    return {"ok": True, "config": load_config(), "folders": _folders()}


@app.get("/api/projects")
def projects() -> Dict[str, Any]:
    cfg = load_config()
    out = []
    for p, meta in PROJECT_DEFAULTS.items():
        configured = _config_model_path(p, cfg)
        resolved, source = discover_model_path(p, configured)
        out.append({"key": p, "default_model": meta["model"], "configured_path": configured or None, "resolved_path": str(resolved) if resolved else None, "resolve_source": source, "exists": bool(resolved)})
    return {"ok": True, "projects": out}


@app.get("/api/models")
def list_models(project: Optional[str] = None) -> Dict[str, Any]:
    ensure_dirs()
    items = []
    roots = [MODELS_DIR, APP_DIR]
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for p in sorted(root.glob("*.pt")):
            rp = str(p.resolve())
            if rp in seen:
                continue
            seen.add(rp)
            items.append({"name": p.name, "path": str(p), "size": p.stat().st_size, "project_hint": "AVC" if "avc" in p.name.lower() else ("ATCC" if "surveyv5" in p.name.lower() or "atcc" in p.name.lower() else None)})
    if project:
        p = _project_key(project)
        items = [i for i in items if i["project_hint"] in (None, p)]
    return {"ok": True, "models": items}


@app.post("/api/model/load")
def load_model(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project = _project_key(str(payload.get("project") or load_config().get("last_project") or "AVC"))
    model_path = payload.get("model_path")
    try:
        _model_loading["errors"].pop(project, None)
        return _load_model_for_project(project, model_path)
    except Exception as e:
        cfg = load_config()
        configured = model_path or _config_model_path(project, cfg)
        resolved, source = discover_model_path(project, configured)
        return {"ok": False, "project": project, "loaded": False, "model_path": configured or None, "resolved_path": str(resolved) if resolved else None, "resolve_source": source, "error": memory_problem(e) or str(e), "classes": [], "hardware": _hardware_info()}


MEMORY_RETRY_SEC = 20


def _load_model_in_background(project: str, path: str) -> None:
    """Loading takes many seconds, so status requests start it and return at once."""
    def work() -> None:
        try:
            _load_model_for_project(project, path)
            _model_loading["errors"].pop(project, None)
        except Exception as e:
            problem = memory_problem(e)
            # A lack of memory often passes, so it is tried again. Anything else waits for the user.
            _model_loading["errors"][project] = {"message": problem or str(e), "retry_at": time.time() + MEMORY_RETRY_SEC if problem else float("inf")}
        finally:
            _model_loading["project"] = None

    _model_loading["project"] = project
    Thread(target=work, name="model-loader", daemon=True).start()


@app.get("/api/model/status")
def model_status(project: Optional[str] = None) -> Dict[str, Any]:
    config = load_config()
    p = _project_key(project or str(config.get("last_project") or "AVC"))
    loaded = _yolo.loaded and _model_meta.get("project") == p
    failed = _model_loading["errors"].get(p) or {}
    if not loaded and time.time() >= failed.get("retry_at", 0) and not _model_loading["project"]:
        resolved, _ = discover_model_path(p, _config_model_path(p, config))
        if resolved:
            _load_model_in_background(p, str(resolved))
    payload = _model_status_payload(p, config)
    payload["loading"] = bool(_model_loading["project"]) and not payload["loaded"]
    payload["error"] = payload["error"] or failed.get("message")
    return payload


@app.post("/api/model/upload")
def upload_model(project: str = Query("AVC"), file: UploadFile = File(...)) -> Dict[str, Any]:
    p = _project_key(project)
    if not (file.filename or "").lower().endswith(".pt"):
        raise HTTPException(status_code=400, detail="Only .pt model files are supported")
    ensure_dirs()
    dest = MODELS_DIR / Path(file.filename).name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out, 4 * 1024 * 1024)
    return {"ok": True, "project": p, "path": str(dest), "name": dest.name}


def _videos_in(folder: Path) -> List[Path]:
    return [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in VIDEO_SUFFIXES and p.is_file()]


@app.get("/api/videos")
def list_videos() -> Dict[str, Any]:
    folder = input_dir(load_config())
    return {"ok": True, "folder": str(folder), "videos": [{"name": str(p.relative_to(folder)), "path": str(p), "size": p.stat().st_size} for p in _videos_in(folder)]}


@app.delete("/api/videos/{name:path}")
def delete_video(name: str) -> Dict[str, Any]:
    folder = input_dir(load_config()).resolve()
    target = (folder / name).resolve()
    if folder not in target.parents or target.suffix.lower() not in VIDEO_SUFFIXES or not target.is_file():
        raise HTTPException(status_code=404, detail="Video not found in the input folder")
    busy = fetchone(
        "SELECT j.id, j.status FROM jobs j LEFT JOIN video_queue q ON q.job_id=j.id "
        "WHERE j.status IN ('queued','running','paused') AND (j.video_path=? OR q.video_path=?)",
        (str(target), str(target)),
    )
    if busy:
        raise HTTPException(status_code=409, detail=f"Cannot remove a video used by active job {busy['id']} ({busy['status']}). Stop it first.")
    close_readers()
    target.unlink()
    return {"ok": True, "deleted": str(target.relative_to(folder))}


@app.post("/api/video/upload")
def upload_video(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Copy a video into the input folder under its own name."""
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail="Unsupported video format")
    folder = input_dir(load_config())
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{name}.{uuid.uuid4().hex[:8]}.part"  # not listed until it is complete
    try:
        with part.open("wb") as out:
            shutil.copyfileobj(file.file, out, 4 * 1024 * 1024)
        dest, n = folder / name, 2
        while dest.exists():
            dest, n = folder / f"{Path(name).stem}_{n}{Path(name).suffix}", n + 1
        part.rename(dest)
    finally:
        part.unlink(missing_ok=True)
    try:
        meta = _frame_meta_payload(dest)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Could not load video: {e}")
    return {"ok": True, "video_path": str(dest), "video_name": dest.name, "meta": meta}


@app.post("/api/video/open")
def open_video(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    path = _safe_video_path(str(payload.get("path") or ""))
    try:
        meta = _frame_meta_payload(path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not load video: {e}")
    return {"ok": True, "video_path": str(path), "video_name": path.name, "meta": meta}


@app.get("/api/video/meta")
def get_video_meta(path: str = Query(...)) -> Dict[str, Any]:
    p = _safe_video_path(path)
    try:
        meta = _frame_meta_payload(p)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not load video: {e}")
    return {"ok": True, "meta": meta}


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    # supports single byte range: bytes=start-end
    if not range_header or not range_header.startswith("bytes="):
        return None
    spec = range_header.replace("bytes=", "", 1).strip()
    if "," in spec:
        spec = spec.split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    if start_s == "":
        # suffix bytes
        try:
            length = int(end_s)
        except Exception:
            return None
        if length <= 0:
            return None
        start = max(0, file_size - length)
        end = file_size - 1
    else:
        try:
            start = int(start_s)
        except Exception:
            return None
        if start < 0:
            return None
        if end_s.strip() == "":
            end = file_size - 1
        else:
            try:
                end = int(end_s)
            except Exception:
                return None
        if start >= file_size:
            return None
        end = min(end, file_size - 1)
    if end < start:
        return None
    return start, end


@app.get("/api/video/stream")
def stream_video(request: Request, path: str = Query(...)):
    p = _safe_video_path(path)
    file_size = p.stat().st_size
    range_header = request.headers.get("range")
    content_type = "video/mp4" if p.suffix.lower() in {".mp4", ".m4v"} else "application/octet-stream"
    rng = _parse_range_header(range_header or "", file_size)
    headers = {"Accept-Ranges": "bytes", "Content-Disposition": "inline"}
    if rng is None and range_header:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"})
    if rng is None:
        def iter_full():
            with p.open("rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    yield chunk
        headers["Content-Length"] = str(file_size)
        return StreamingResponse(iter_full(), status_code=200, media_type=content_type, headers=headers)

    start, end = rng
    length = end - start + 1
    def iter_range():
        with p.open("rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    headers["Content-Length"] = str(length)
    return StreamingResponse(iter_range(), status_code=206, media_type=content_type, headers=headers)


@app.post("/api/video/preview")
def video_preview(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Start (or poll) the browser-playable copy of a video."""
    path = _safe_video_path(str(payload.get("path") or ""))
    return {"ok": True, **preview_status(path, start=True, retry=bool(payload.get("retry")), encode=bool(payload.get("encode")))}


def _read_frame(path: Path, frame_index: int, reader: str = "") -> tuple[Any, int]:
    try:
        frame, index = read_frame_at(path, frame_index, reader=reader)
    except (MemoryError, cv2.error) as e:
        raise HTTPException(status_code=503, detail=memory_problem(e) or str(e))
    if frame is None:
        raise HTTPException(status_code=422, detail=f"Could not decode frame {frame_index}. Unsupported codec or unreadable frame.")
    return frame, index


@app.get("/api/video/frame.jpg")
def get_video_frame(path: str = Query(...), frame_index: int = Query(0, ge=0), overlay: bool = Query(False), conf: float = Query(0.35), selected_classes: Optional[str] = Query(None), max_width: int = Query(0, ge=0, le=7680)):
    p = _safe_video_path(path)
    frame, _ = _read_frame(p, frame_index)
    if overlay and _yolo.loaded:
        try:
            classes = [c.strip() for c in (selected_classes or "").split(",") if c.strip()]
            detections = _yolo.detect(frame, conf=conf, selected_classes=classes or None)
            frame = _yolo.draw(frame, detections)
        except Exception:
            # Never block preview because overlay inference failed
            pass
    if max_width and frame.shape[1] > max_width:
        frame = cv2.resize(frame, (max_width, round(frame.shape[0] * max_width / frame.shape[1])), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to encode frame as JPEG")
    return StreamingResponse(iter([buf.tobytes()]), media_type='image/jpeg', headers={"Cache-Control": "no-store"})


@app.post("/api/video/detect")
def detect_frame(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    path = _safe_video_path(str(payload.get("path") or ""))
    frame_index = int(payload.get("frame_index") or 0)
    conf = float(payload.get("confidence") or 0.35)
    selected = payload.get("selected_classes") or []
    if not _yolo.loaded:
        raise HTTPException(status_code=409, detail="No model loaded")
    frame, frame_index = _read_frame(path, frame_index, reader="detect")
    try:
        detections = _yolo.detect(frame, conf=conf, selected_classes=selected or None, preview=True)
    except Exception as e:
        problem = memory_problem(e)
        if not problem:
            raise
        _yolo.unload()  # loaded again by a later status request
        raise HTTPException(status_code=503, detail=problem)
    return {"ok": True, "frame_index": frame_index, "width": int(frame.shape[1]), "height": int(frame.shape[0]), "detections": detections, "count": len(detections), "selected_count": len([d for d in detections if d.get('matched', True)])}


@app.post("/api/capture")
def capture_frame(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project = _project_key(str(payload.get("project") or "AVC"))
    path = _safe_video_path(str(payload.get("path") or payload.get("video_path") or ""))
    frame_index = int(payload.get("frame_index") or 0)
    conf = float(payload.get("confidence") or load_config().get("confidence", 0.35))
    selected = payload.get("selected_classes") or []
    include_detections = bool(payload.get("include_detections", False))
    location_group = str(payload.get("location_group") or path.parent.name or "default")
    frame, frame_index = _read_frame(path, frame_index)
    cap = open_video_capture(path)
    try:
        root = output_dir(load_config()) / "manual" / project / path.stem
        images_dir = root / "images"; labels_dir = root / "labels"; meta_dir = root / "meta"
        images_dir.mkdir(parents=True, exist_ok=True); labels_dir.mkdir(parents=True, exist_ok=True); meta_dir.mkdir(parents=True, exist_ok=True)
        basename = next_frame_basename(images_dir, frame_index)
        image_path = save_raw_image(images_dir, basename, frame)
        detections: List[Dict[str, Any]] = []
        model_name = _yolo.model_path.name if _yolo.loaded else None
        model_hash = _yolo.model_hash if _yolo.loaded else None
        device = _yolo.device if _yolo.loaded else ("cuda:0" if _hardware_info().get("cuda_available") else "cpu")
        names_map = dict(_yolo.names) if _yolo.loaded else {i: n for i, n in enumerate(DEFAULT_CLASSES)}
        if include_detections and _yolo.loaded:
            detections = _yolo.detect(frame, conf=conf, selected_classes=selected or None)
        label_path = save_yolo_labels(labels_dir, basename, detections if detections else [], names_map)
        frame_id = f"{project}_{path.stem}_frame_{frame_index:06d}_{uuid.uuid4().hex[:6]}"
        record = {"frame_id": frame_id, "source_video": path.name, "source_video_path": str(path), "location_group": location_group, "frame_number": frame_index, "video_timestamp_sec": round(frame_index / max(1.0, float(video_meta(cap)['fps'])), 4), "capture_trigger": "manual_override", "project": project, "model_file": model_name, "model_hash_sha256": model_hash, "device": device, "settings_snapshot": {"conf": conf, "selected_classes": selected}, "review_status": "pending_review", "image_path": str(image_path), "label_path": str(label_path), "extracted_at_utc": _now_iso()}
        (meta_dir / "manifest.jsonl").open("a", encoding="utf-8").write(json.dumps(record) + "\n")
        insert_frame({"id": frame_id, "job_id": None, "queue_item_id": None, "project": project, "source_video": path.name, "source_video_path": str(path), "location_group": location_group, "frame_number": frame_index, "video_timestamp_sec": record["video_timestamp_sec"], "image_path": str(image_path), "label_path": str(label_path), "capture_trigger": "manual_override", "model_file": model_name, "model_hash_sha256": model_hash, "device": device, "settings_snapshot_json": json.dumps(record["settings_snapshot"]), "review_status": "pending_review", "width": int(frame.shape[1]), "height": int(frame.shape[0]), "blur_score": None, "dedup_hash": None, "extracted_at_utc": record["extracted_at_utc"], "created_at": time.time(), "updated_at": time.time()}, detections)
        return {"ok": True, "project": project, "frame_id": frame_id, "image_path": str(image_path), "label_path": str(label_path), "dataset_root": str(root), "detections_count": len([d for d in detections if d.get('matched', True)]), "review_status": "pending_review"}
    finally:
        cap.release()


def _new_job_record(project: str, job_type: str, config: Dict[str, Any], total_videos: int = 0, total_frames: int = 0) -> Dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    now = time.time()
    return {"id": job_id, "type": job_type, "status": "queued", "project": project, "model_path": config.get("model_path"), "model_name": None, "device": None, "config_json": json.dumps(config), "created_at": now, "updated_at": now, "started_at": None, "finished_at": None, "total_videos": total_videos, "completed_videos": 0, "total_frames": total_frames, "scanned_frames": 0, "saved_frames": 0, "vehicles_extracted": 0, "duplicates_skipped": 0, "low_conf_saved": 0, "rare_class_saved": 0, "error": None, "last_message": "Queued"}


def _job_config(project: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Settings snapshot for a new job: saved settings overlaid with the request's own."""
    config = load_config()
    snapshot = {k: config.get(k) for k in DEFAULT_CONFIG if k != "selected_classes_by_project"}
    snapshot["selected_classes"] = (config.get("selected_classes_by_project") or {}).get(project) or []
    snapshot.update({k: v for k, v in (payload.get("config") or {}).items() if v is not None})
    snapshot.pop("speed_mode", None)  # playback speed only affects the preview
    try:
        snapshot = validate_settings(snapshot)
    except SettingsError as e:
        raise HTTPException(status_code=422, detail=f"Invalid settings: {e}")
    snapshot["output_root"] = _check_folder(snapshot.get("output_root"), "Output")

    model, _ = discover_model_path(project, str(payload.get("model_path") or _config_model_path(project, config) or ""))
    missing = []
    if not model:
        missing.append("Model weights (.pt)")
    if snapshot.get("require_gpu", True) and not snapshot.get("allow_cpu_fallback") and not _hardware_info().get("cuda_available"):
        missing.append("CUDA GPU (required)")
    if missing:
        raise HTTPException(status_code=400, detail="Cannot start: " + ", ".join(missing))
    snapshot["model_path"] = str(model)
    return snapshot


def _queue_item(job_id: str, video: Path, meta: Dict[str, Any], location: str, start_frame: int = 0) -> Dict[str, Any]:
    now = time.time()
    return {"id": uuid.uuid4().hex[:12], "job_id": job_id, "video_path": str(video), "video_name": video.name, "location_group": location, "status": "queued", "frame_count": int(meta.get("frame_count") or 0), "fps": float(meta.get("fps") or 0), "last_processed_frame_idx": -1, "saved_count": 0, "class_counts_json": "{}", "error": None, "created_at": now, "updated_at": now, "started_at": None, "finished_at": None, "start_frame": start_frame}


def _previous_job(video: Path, project: str) -> Optional[Dict[str, Any]]:
    """What pressing Play should continue with instead of starting a new job."""
    last = fetchone("SELECT id, status, saved_frames FROM jobs WHERE type='single_video' AND video_path=? AND project=? ORDER BY created_at DESC LIMIT 1", (str(video), project))
    if not last or (last["status"] == "failed" and not last["saved_frames"]):
        return None
    return resume_job(last["id"])["job"] if last["status"] in ("paused", "failed") else get_job(last["id"])


@app.post("/api/jobs/start")
def start_job(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """``auto`` (sent by Play) continues the video's last job; it never repeats a finished or stopped one."""
    with _start_lock:
        return _start_job(payload)


def _start_job(payload: Dict[str, Any]) -> Dict[str, Any]:
    project = _project_key(str(payload.get("project") or "AVC"))
    video = str(payload.get("video_path") or "")
    if not video:
        raise HTTPException(status_code=400, detail="video_path is required")
    vp = _safe_video_path(video)
    if payload.get("auto"):
        previous = _previous_job(vp, project)
        if previous:
            return {"ok": True, "job_id": previous["id"], "created": False, "job": previous}
    job_config = _job_config(project, payload)
    busy = fetchone("SELECT id, status FROM jobs WHERE type='single_video' AND video_path=? AND status IN ('queued','running','paused')", (str(vp),))
    if busy:
        raise HTTPException(status_code=409, detail=f"Job {busy['id']} for this video is already {busy['status']}. Resume or stop it first.")
    meta = _frame_meta_payload(vp)
    frame_count = int(meta.get("frame_count") or 0)
    start_frame = int(job_config.get("start_frame") or 0)
    if frame_count and start_frame >= frame_count:
        raise HTTPException(status_code=422, detail=f"Start frame {start_frame} is past the end of the video ({frame_count} frames)")
    job = {**_new_job_record(project, "single_video", job_config, total_videos=1, total_frames=frame_count), "video_path": str(vp), "video_name": vp.name}
    upsert_job(job)
    upsert_queue_item(_queue_item(job["id"], vp, meta, str(payload.get("location_group") or vp.parent.name or vp.stem), start_frame))
    append_log(job["id"], "INFO", f"Job queued for {vp.name} ({project})")
    job_queue.wake()
    return {"ok": True, "job_id": job["id"], "created": True, "job": get_job(job["id"])}


@app.post("/api/jobs/batch/start")
def start_batch_job(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project = _project_key(str(payload.get("project") or "AVC"))
    folder_path = Path(str(payload.get("folder_path") or "").strip() or input_dir(load_config()))
    if not folder_path.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {folder_path}")
    job_config = _job_config(project, payload)
    job_config["start_frame"] = 0
    videos = _videos_in(folder_path)
    if not videos:
        raise HTTPException(status_code=400, detail="No supported videos found in folder")
    job = {**_new_job_record(project, "batch_folder", job_config, total_videos=len(videos)), "video_path": str(folder_path), "video_name": folder_path.name}
    items = []
    for vp in videos:
        try:
            meta = _frame_meta_payload(vp)
        except Exception:
            meta = {"frame_count": 0, "fps": 0}
        items.append(_queue_item(job["id"], vp, meta, str(payload.get("location_group") or vp.parent.name or vp.stem)))
    job["total_frames"] = sum(i["frame_count"] for i in items)
    upsert_job(job)
    for item in items:
        upsert_queue_item(item)
    append_log(job["id"], "INFO", f"Batch job queued: {len(videos)} videos from {folder_path}")
    job_queue.wake()
    return {"ok": True, "job_id": job["id"], "videos": len(videos), "job": get_job(job["id"])}


def _job_or_404(job_id: str) -> Dict[str, Any]:
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/jobs")
def list_jobs() -> Dict[str, Any]:
    return {"ok": True, "jobs": list_jobs_public()}


@app.get("/api/jobs/current")
def get_current_job() -> Dict[str, Any]:
    """The active job, else the most recent one, else null. Used to restore the UI."""
    return {"ok": True, "job": current_job()}


@app.get("/api/jobs/{job_id}")
def get_job_endpoint(job_id: str) -> Dict[str, Any]:
    return {"ok": True, "job": _job_or_404(job_id)}


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str, delete_output: bool = Query(False)) -> Dict[str, Any]:
    job = _job_or_404(job_id)
    if job["status"] in ACTIVE:
        raise HTTPException(status_code=409, detail=f"Cannot delete a job that is {job['status']}. Stop it first.")
    removed_outputs: List[str] = []
    if delete_output:
        root = output_dir(load_config()).resolve()
        for item in list_queue_items(job_id):
            out = str(item.get("output_dir") or "")
            if not out:
                continue
            path = Path(out).resolve()
            if root in path.parents and path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
                removed_outputs.append(str(path))
    with transaction():
        execute("DELETE FROM detections WHERE frame_id IN (SELECT id FROM frames WHERE job_id=?)", (job_id,))
        execute("DELETE FROM frames WHERE job_id=?", (job_id,))
        execute("DELETE FROM job_logs WHERE job_id=?", (job_id,))
        execute("DELETE FROM video_queue WHERE job_id=?", (job_id,))
        execute("DELETE FROM jobs WHERE id=?", (job_id,))
    publish_job(job_id)
    return {"ok": True, "deleted": job_id, "deleted_output_folders": removed_outputs}


@app.get("/api/jobs/{job_id}/logs")
def get_job_logs(job_id: str) -> Dict[str, Any]:
    return {"ok": True, "logs": get_logs(job_id)}


def _request(job_id: str, action: str) -> Dict[str, Any]:
    try:
        return {"ok": True, "job": request_action(job_id, action)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Job not found")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.post("/api/jobs/{job_id}/pause")
def pause_job(job_id: str) -> Dict[str, Any]:
    return _request(job_id, "pause")


@app.post("/api/jobs/{job_id}/stop")
def stop_job(job_id: str) -> Dict[str, Any]:
    return _request(job_id, "stop")


@app.post("/api/jobs/{job_id}/resume")
def resume_job(job_id: str) -> Dict[str, Any]:
    job = _job_or_404(job_id)
    if not update_row("jobs", job_id, RESUMABLE, status="queued", error=None, finished_at=None, requested_action=None, last_message="Resuming"):
        raise HTTPException(status_code=409, detail=f"Cannot resume a job that is {job['status']}")
    append_log(job_id, "INFO", "Resume requested")
    job_queue.wake()
    return {"ok": True, "job": publish_job(job_id)}


LIVE_CONFIG_KEYS = {
    "confidence", "blur_threshold", "frame_step", "min_vehicle_count", "cooldown_gap", "export_coco", "selected_classes", "dedup_enabled",
    "dedup_threshold", "dedup_window", "active_learning_enabled", "low_conf_min", "low_conf_max", "rare_class_boost", "rare_class_cooldown_gap", "per_class_caps",
}


@app.post("/api/jobs/{job_id}/config")
def update_job_config(job_id: str, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Explicitly change the settings snapshot of an active job; the running job picks it up."""
    job = _job_or_404(job_id)
    if job["status"] not in ("queued", "running", "paused"):
        raise HTTPException(status_code=409, detail=f"Cannot change settings of a job that is {job['status']}")
    changes = {k: v for k, v in payload.items() if k in LIVE_CONFIG_KEYS and v is not None}
    try:
        config = validate_settings({**job["config"], **changes})
    except SettingsError as e:
        raise HTTPException(status_code=422, detail=str(e))
    update_row("jobs", job_id, config_json=json.dumps(config), updated_at=job["updated_at"])
    append_log(job_id, "INFO", f"Job settings updated: {', '.join(changes)}")
    return {"ok": True, "job": publish_job(job_id)}


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str):
    def event(kind: str, data: Any) -> str:
        return f"data: {json.dumps({'type': kind, 'data': data})}\n\n"

    async def event_gen():
        seen = version(job_id)
        logs = await run_in_threadpool(get_logs, job_id)
        last_log = logs[-1]["id"] if logs else 0
        yield event("snapshot", {"job": await run_in_threadpool(get_job, job_id), "logs": logs})
        last_sent = time.time()
        while True:
            await asyncio.sleep(0.3)
            if version(job_id) != seen:
                seen = version(job_id)
                yield event("job", await run_in_threadpool(get_job, job_id))
                for entry in await run_in_threadpool(get_logs, job_id, 200, last_log):
                    last_log = entry["id"]
                    yield event("log", entry)
            elif time.time() - last_sent > 15:
                yield ": keep-alive\n\n"
            else:
                continue
            last_sent = time.time()

    # no-transform keeps the Next.js proxy from compressing, and so buffering, the stream
    return StreamingResponse(event_gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@app.get("/api/batch/jobs/{job_id}/queue")
def batch_queue(job_id: str) -> Dict[str, Any]:
    return {"ok": True, "job": _job_or_404(job_id), "items": list_queue_items(job_id)}


@app.get("/api/classes")
def api_classes(project: str) -> Dict[str, Any]:
    """Class ids and names for editing boxes, also while no model is loaded."""
    return {"ok": True, "classes": get_classes(_project_key(project))}


_ADMIN_FRAME_FIELDS = ("source_video_path", "image_path", "label_path", "settings_snapshot_json", "settings_snapshot")


def _frame_for(user: Dict[str, Any], frame: Dict[str, Any]) -> Dict[str, Any]:
    """Reviewers do not get folder names and settings of this computer."""
    return frame if user["role"] == ADMIN else {k: v for k, v in frame.items() if k not in _ADMIN_FRAME_FIELDS}


def _open_frame(request: Request, frame_id: str) -> Dict[str, Any]:
    """The frame, if this person may see it. Reviewers see only their own frames."""
    frame, user = get_frame(frame_id), request.state.user
    if not frame or (user["role"] != ADMIN and frame["assignee_id"] != user["id"]):
        raise HTTPException(status_code=404, detail="Frame not found, or it is no longer assigned to you")
    return frame


@app.get("/api/frames")
def api_list_frames(request: Request, status: Optional[str] = None, project: Optional[str] = None, source_video: Optional[str] = None, capture_trigger: Optional[str] = None,
                    cls: Optional[str] = None, task_id: Optional[str] = None, assignee: Optional[str] = None, limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    user = request.state.user
    frames = list_frames(status=status, project=_project_key(project) if project else None, source_video=source_video, capture_trigger=capture_trigger, cls=cls,
                         limit=limit, offset=offset, task_id=task_id, assignee=assignee if user["role"] == ADMIN else user["id"])
    return {"ok": True, "frames": [_frame_for(user, f) for f in frames]}


@app.get("/api/frames/stats")
def api_frame_stats(project: Optional[str] = None):
    return {"ok": True, "stats": frame_stats(project=_project_key(project) if project else None)}


@app.get("/api/frames/{frame_id}")
def api_get_frame(request: Request, frame_id: str):
    return {"ok": True, "frame": _frame_for(request.state.user, _open_frame(request, frame_id))}


@app.get("/api/frames/{frame_id}/image")
def api_frame_image(request: Request, frame_id: str):
    p = Path(_open_frame(request, frame_id)["image_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="Image file missing")
    return FileResponse(str(p), headers={"Cache-Control": "private, max-age=3600"})


@app.post("/api/frames/{frame_id}/review")
def api_review_frame(request: Request, frame_id: str, payload: Dict[str, Any] = Body(...)):
    _open_frame(request, frame_id)
    status = str(payload.get("status") or "pending_review")
    if status not in {"pending_review", "accepted", "rejected"}:
        raise HTTPException(status_code=400, detail="Invalid status")
    update_frame_review(frame_id, status, request.state.user["id"])
    return {"ok": True, "frame": _frame_for(request.state.user, get_frame(frame_id))}


@app.post("/api/frames/{frame_id}/annotations")
def api_update_annotations(request: Request, frame_id: str, payload: Dict[str, Any] = Body(...)):
    fr = _open_frame(request, frame_id)
    w, h = int(fr.get("width") or 1), int(fr.get("height") or 1)
    cleaned = []
    try:
        for d in payload.get("detections") or []:
            x1, y1, x2, y2 = (float(v) for v in d["xyxy"])
            x1, x2, y1, y2 = max(0.0, x1), min(float(w), x2), max(0.0, y1), min(float(h), y2)
            if not (x2 > x1 and y2 > y1):  # also drops NaN
                continue
            class_id = int(d["class_id"])
            if class_id < 0:
                raise HTTPException(status_code=422, detail=f"Choose a class for the box {d.get('class_name') or ''}".strip())
            cleaned.append({"class_id": class_id, "class_name": str(d["class_name"]), "conf": float(d.get("conf") or 1.0), "xyxy": [x1, y1, x2, y2], "matched": True,
                            # always from the box itself: a moved box must not keep its old label
                            "yolo_norm": [(x1 + x2) / 2 / w, (y1 + y2) / 2 / h, (x2 - x1) / w, (y2 - y1) / h]})
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(status_code=422, detail="A box is incomplete")
    label_path = Path(fr["label_path"]) if fr.get("label_path") else Path(fr["image_path"]).with_suffix(".txt")
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("\n".join(" ".join([str(d["class_id"]), *(f"{v:.6f}" for v in d["yolo_norm"])]) for d in cleaned), encoding="utf-8")
    update_frame_detections(frame_id, cleaned, str(label_path), w, h)
    return {"ok": True, "frame": _frame_for(request.state.user, get_frame(frame_id))}


# ---- Roboflow-style export of reviewed frames ----

def _export_plan(payload: Dict[str, Any]) -> tuple[str, List[Dict[str, Any]], Dict[str, Any], str]:
    project = _project_key(str(payload.get("project") or "AVC"))
    config = load_config()
    values = payload.get("split_ratio") or [config["split_train"], config["split_valid"], config["split_test"]]
    try:
        ratios = dict(zip(("train", "valid", "test"), (float(v) for v in values), strict=True))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="split_ratio must be three numbers: train, valid, test")
    if min(ratios.values()) < 0 or sum(ratios.values()) <= 0:
        raise HTTPException(status_code=422, detail="Split ratios must be 0 or more, and at least one above 0")
    statuses = payload.get("include_statuses") or ["accepted"]
    group_by = "location_group" if config.get("split_group_by") == "location_group" else "source_video"
    frames = fetchall(f"SELECT * FROM frames WHERE project=? AND review_status IN ({','.join('?' * len(statuses))}) ORDER BY source_video, frame_number", (project, *statuses))
    return project, frames, plan_split(frames, ratios, group_by), group_by


def _exports_dir(project: str) -> Path:
    return output_dir(load_config()) / "exports" / project


@app.post("/api/export/preview")
def export_preview(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    return {"ok": True, **_export_plan(payload)[2]}


@app.post("/api/export/roboflow")
def export_roboflow(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project, frames, plan, group_by = _export_plan(payload)
    if not frames:
        raise HTTPException(status_code=400, detail="There are no frames with the chosen review status to export")
    detections: Dict[str, List[Dict[str, Any]]] = {}
    for d in fetchall("SELECT d.* FROM detections d JOIN frames f ON f.id=d.frame_id WHERE f.project=? AND d.matched=1 ORDER BY d.id", (project,)):
        detections.setdefault(d["frame_id"], []).append(d)
    for f in frames:
        f["detections"] = detections.get(f["id"], [])
    label = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(payload.get("dataset_version") or "v1"))[:40]
    name = f"{datetime.now():%Y%m%d_%H%M%S}_roboflow_{label}"
    model_names = _yolo.class_names() if _yolo.loaded and _model_meta.get("project") == project else []
    zip_path = export_dataset(_exports_dir(project) / name, frames, plan, group_by, model_names)
    return {"ok": True, "preview": plan, "path": str(zip_path.with_suffix("")), "download_url": f"/api/export/download?project={project}&name={zip_path.name}"}


@app.get("/api/export/download")
def export_download(project: str = Query(...), name: str = Query(...)):
    path = _exports_dir(_project_key(project)) / Path(name).name
    if path.suffix != ".zip" or not path.is_file():
        raise HTTPException(status_code=404, detail="Export not found")
    return FileResponse(str(path), filename=path.name)


@app.get("/api/datasets")
def list_datasets(project: str = Query("AVC")) -> Dict[str, Any]:
    """Exports of the project, newest first."""
    p = _project_key(project)
    items = []
    for z in sorted(_exports_dir(p).glob("*.zip"), reverse=True):
        root = z.with_name(z.name[:-4])
        items.append({"name": root.name, "kind": "roboflow", "path": str(root), "images_count": sum(1 for _ in root.glob("*/images/*.jpg")),
                      "has_yaml": (root / "data.yaml").exists(), "has_manifest": (root / "manifest.jsonl").exists(),
                      "download_path": f"/api/export/download?project={p}&name={z.name}"})
    return {"ok": True, "datasets": items}
