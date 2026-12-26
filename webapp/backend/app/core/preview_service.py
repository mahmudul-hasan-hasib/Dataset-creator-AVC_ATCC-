"""Browser-playable copies of videos, for the preview only.

H.264 in another container (MKV, TS, ...) is only repackaged as MP4, which takes seconds.
Other codecs are encoded. Extraction and frame saving always read the original file.
Copies keep the original timestamps, so the player's clock maps to the same frame numbers
as VideoService uses.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.core.config import PREVIEW_DIR
from app.core.video_service import _CREATE_NO_WINDOW, ffmpeg_bin, open_video_capture, video_meta

MAX_WIDTH = 1280
KEEP_COPIES = 5  # older preview copies are deleted
FREE_DISK = 5 * 1024**3  # left free when a video is repackaged
# The GPU encoder is tried first; it needs an NVIDIA card with a free encoder session.
ENCODERS = (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "26", "-b:v", "0"], ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"])
_lock = threading.Lock()
_encode_slot = threading.Semaphore(1)  # one ffmpeg at a time
_jobs: Dict[str, Dict[str, Any]] = {}
_codecs: Dict[str, Dict[str, bool]] = {}
_processes: Set[subprocess.Popen] = set()
_LOW_PRIORITY = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)  # playback goes first


def _cache_key(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:16]


def _codec(path: Path, key: str) -> Dict[str, bool]:
    """h264: the picture is H.264 every browser plays. direct: the file as it is plays."""
    if key not in _codecs:
        proc = subprocess.run([ffmpeg_bin(), "-hide_banner", "-i", str(path)], capture_output=True, timeout=30, creationflags=_CREATE_NO_WINDOW)
        info = proc.stderr.decode("utf-8", "ignore")
        audio = re.findall(r"Audio: (\w+)", info)
        h264 = bool(re.search(r"Video: h264.*yuvj?420p\b", info))
        _codecs[key] = {"h264": h264, "direct": h264 and path.suffix.lower() in {".mp4", ".m4v"} and all(a == "aac" for a in audio)}
    return _codecs[key]


def _repackage_command(source: Path, tmp: Path) -> List[str]:
    return [ffmpeg_bin(), "-y", "-v", "error", "-fflags", "+genpts", "-i", str(source), "-map", "0:v:0", "-an", "-c", "copy",
            "-video_track_timescale", "90000", str(tmp)]


def _encode_command(source: Path, tmp: Path, fps: float, encoder: List[str]) -> List[str]:
    return [
        ffmpeg_bin(), "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-threads", "4", "-i", str(source), "-map", "0:v:0", "-an",
        # keep every frame at its original time
        "-vf", f"setpts=PTS-STARTPTS,scale='min({MAX_WIDTH},iw)':-2", "-fps_mode", "passthrough",
        *encoder, "-pix_fmt", "yuv420p",
        "-g", str(max(1, round(fps))),  # a keyframe every second keeps seeking fast
        "-video_track_timescale", "90000", "-movflags", "+faststart", str(tmp),
    ]


def _run_ffmpeg(cmd: List[str], total: int, job: Dict[str, Any]) -> Optional[str]:
    """Return None on success, else ffmpeg's message."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=_CREATE_NO_WINDOW | _LOW_PRIORITY)
    _processes.add(proc)
    tail: deque = deque(maxlen=5)
    for raw in proc.stdout:
        line = raw.decode("utf-8", "ignore").strip()
        if line.startswith("frame=") and total:
            job["progress"] = min(99.0, round(100 * int(line[6:].strip() or 0) / total, 1))
        elif "=" not in line and line:
            tail.append(line)
    proc.wait()
    _processes.discard(proc)
    return None if proc.returncode == 0 else " ".join(tail) or f"ffmpeg exited with code {proc.returncode}"


def _prune() -> None:
    for folder in (PREVIEW_DIR, PREVIEW_DIR / "decode"):
        copies = sorted((p for p in folder.glob("*.mp4") if not p.name.endswith(".tmp.mp4")), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in copies[KEEP_COPIES:]:
            _delete(old)


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass  # being played or written


def clean_up() -> None:
    """At startup: remove unfinished copies left behind by a server that was killed."""
    for tmp in PREVIEW_DIR.rglob("*.tmp.mp4"):
        _delete(tmp)


def stop() -> None:
    for proc in list(_processes):
        proc.kill()


def _build(source: Path, target: Path, repackage: bool, job: Dict[str, Any]) -> None:
    tmp = target.with_suffix(".tmp.mp4")
    try:
        # A copy is as large as the video. Without room for it, the small encoded one is made.
        repackage = repackage and shutil.disk_usage(PREVIEW_DIR).free > source.stat().st_size + FREE_DISK
        job["status"] = "building"
        if not repackage or _run_ffmpeg(_repackage_command(source, tmp), 0, job) is not None:
            _encode(source, tmp, job)
        tmp.replace(target)
        _prune()
        job.update(status="ready", progress=100.0)
    except Exception as e:
        _delete(tmp)
        job.update(status="failed", error=str(e))


def _encode(source: Path, tmp: Path, job: Dict[str, Any]) -> None:
    job["status"] = "queued"
    with _encode_slot:
        cap = open_video_capture(source)
        try:
            meta = video_meta(cap)
        finally:
            cap.release()
        job["status"] = "building"
        for encoder in ENCODERS:
            error = _run_ffmpeg(_encode_command(source, tmp, float(meta["fps"]), encoder), int(meta["frame_count"]), job)
            if error is None:
                return
        raise RuntimeError(error)


def preview_status(path: Path, start: bool = False, retry: bool = False, encode: bool = False) -> Dict[str, Any]:
    """status: ready | queued | building | failed | missing | unavailable (no ffmpeg).
    ``encode`` asks for a small encoded copy because the browser could not play the usual one."""
    if not ffmpeg_bin():
        return {"status": "unavailable", "progress": 0.0, "error": "ffmpeg not found. Run: pip install imageio-ffmpeg"}
    key = _cache_key(path)
    codec = _codec(path, key)
    if codec["direct"] and not encode:
        return {"status": "ready", "progress": 100.0, "stream_path": str(path), "direct": True}
    repackage = codec["h264"] and not encode
    name = f"{key}_{'copy' if repackage else 'small'}"
    target = PREVIEW_DIR / f"{path.stem[:80]}_{name}.mp4"
    with _lock:
        if target.is_file():
            return {"status": "ready", "progress": 100.0, "stream_path": str(target), "direct": False}
        job: Optional[Dict[str, Any]] = _jobs.get(name)
        if start and (job is None or job["status"] == "ready" or (retry and job["status"] == "failed")):
            PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
            job = _jobs[name] = {"status": "queued", "progress": 0.0}
            threading.Thread(target=_build, args=(path, target, repackage, job), daemon=True).start()
        return dict(job) if job else {"status": "missing", "progress": 0.0}
