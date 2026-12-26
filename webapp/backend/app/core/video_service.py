from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from app.core.config import PREVIEW_DIR
from app.core.memory import require_mb

_MAX_SCAN_FRAMES = 100_000
# OpenCV uses one decoder thread per CPU by default, each with its own frame buffers: 250 MB for
# a 2688x1520 video on 20 threads. Two threads need 80 MB and are about as fast.
_CAPTURE_OPTIONS = [cv2.CAP_PROP_N_THREADS, 2]
_MAX_WALK = 60       # up to this many frames ahead, decoding on is cheaper than seeking
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ffmpeg_lock = threading.RLock()
_service_cache: dict[str, "VideoService"] = {}
_service_cache_lock = threading.RLock()
_MAX_READERS = 2
_FFMPEG_BIN: Optional[str] = None
_FFPROBE_BIN: Optional[str] = None


@dataclass
class VideoMeta:
    path: str
    fps: float
    frame_count: int
    width: int
    height: int


def _find_binary(name: str, extra: list[str]) -> Optional[str]:
    env = os.environ.get(f"{name.upper()}_BIN")
    if env and Path(env).is_file():
        return env
    found = shutil.which(name)
    if found:
        return found
    for candidate in extra:
        if Path(candidate).is_file():
            return candidate
    return None


def ffmpeg_bin() -> Optional[str]:
    global _FFMPEG_BIN
    if _FFMPEG_BIN is None:
        _FFMPEG_BIN = _find_binary("ffmpeg", [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"])
        if _FFMPEG_BIN is None:
            try:
                import imageio_ffmpeg
                _FFMPEG_BIN = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                pass
    return _FFMPEG_BIN


def ffprobe_bin() -> Optional[str]:
    global _FFPROBE_BIN
    if _FFPROBE_BIN is None:
        _FFPROBE_BIN = _find_binary("ffprobe", [r"C:\ffmpeg\bin\ffprobe.exe", r"C:\Program Files\ffmpeg\bin\ffprobe.exe"])
    return _FFPROBE_BIN


def _parse_rate(value: str) -> float:
    try:
        num, den = str(value).split("/")
        fps = float(num) / float(den)
        return fps if 0 < fps <= 240 else 0.0
    except Exception:
        return 0.0


def probe_video(path: str | Path) -> Optional[dict]:
    exe = ffprobe_bin()
    if not exe:
        return None
    try:
        out = subprocess.check_output(
            [exe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,duration", "-of", "json", str(path)],
            timeout=45,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        streams = json.loads(out.decode("utf-8", "ignore")).get("streams") or []
        if not streams:
            return None
        st = streams[0]
        fps = _parse_rate(st.get("avg_frame_rate") or "") or _parse_rate(st.get("r_frame_rate") or "") or 30.0
        nb_raw = st.get("nb_frames")
        frame_count = int(nb_raw) if str(nb_raw or "").isdigit() else 0
        duration = float(st.get("duration") or 0.0)
        if frame_count <= 0 and duration > 0:
            frame_count = int(round(duration * fps))
        return {
            "fps": fps,
            "frame_count": frame_count,
            "width": int(st.get("width") or 0),
            "height": int(st.get("height") or 0),
        }
    except Exception:
        return None


def _try_open_cv(path: Path) -> Optional[cv2.VideoCapture]:
    for api in (cv2.CAP_FFMPEG, cv2.CAP_ANY):
        cap = None
        try:
            cap = cv2.VideoCapture(str(path), api, _CAPTURE_OPTIONS if api == cv2.CAP_FFMPEG else [])
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0.0)
                    return cap
        except Exception:
            pass
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
    return None


def _proxy_path(path: Path) -> Path:
    st = path.stat()
    key = hashlib.sha1(f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()[:16]
    return PREVIEW_DIR / "decode" / f"{path.stem[:80]}_{key}.mp4"


def _ensure_ffmpeg_proxy(path: Path) -> Optional[Path]:
    exe = ffmpeg_bin()
    if not exe:
        return None
    require_mb(500, "Decoding the video")  # with less, opening failed for lack of memory; a copy will not help
    with _ffmpeg_lock:
        proxy = _proxy_path(path)
        if proxy.exists() and proxy.stat().st_size > 0:
            cap = _try_open_cv(proxy)
            if cap is not None:
                cap.release()
                return proxy
        proxy.parent.mkdir(parents=True, exist_ok=True)
        tmp = proxy.with_suffix(".tmp.mp4")
        attempts = [
            ["-fflags", "+genpts", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-an", "-movflags", "+faststart"],
            ["-fflags", "+genpts", "-i", str(path), "-map", "0:v:0", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"],
        ]
        for args in attempts:
            try:
                if tmp.exists():
                    tmp.unlink()
                subprocess.run(
                    [exe, "-y", "-v", "error", *args, str(tmp)],
                    check=True,
                    timeout=1800,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    creationflags=_CREATE_NO_WINDOW,
                )
                cap = _try_open_cv(tmp)
                if cap is not None:
                    cap.release()
                    tmp.replace(proxy)
                    return proxy
            except Exception:
                pass
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except Exception:
                        pass
    return None


def _open_playable(path: Path) -> Tuple[Optional[cv2.VideoCapture], Path]:
    cap = _try_open_cv(path)
    if cap is not None:
        return cap, path
    proxy = _ensure_ffmpeg_proxy(path)
    if proxy is not None:
        cap = _try_open_cv(proxy)
        if cap is not None:
            return cap, proxy
    return None, path


class VideoService:
    """Reads frames by index. Index N is the frame shown at N / fps seconds.

    The index comes from each frame's timestamp, not from counting: recordings of live streams
    have gaps, and OpenCV's own counter ignores them while its seeking does not. The browser
    player computes the index the same way, so boxes and saved frames match what is on screen.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cap: Optional[cv2.VideoCapture] = None
        self._meta: Optional[VideoMeta] = None
        self._current_index = -1
        self._time_ms = -1.0    # timestamp of the current frame
        self._origin_ms = 0.0   # timestamp of the first frame

    def close(self) -> None:
        with self._lock:
            if self._cap is not None:
                self._cap.release()
            self._cap = None
            self._meta = None
            self._current_index = -1

    def open(self, path: str | Path) -> VideoMeta:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Video not found: {p}")
        with self._lock:
            self.close()
            cap, playable = _open_playable(p)
            if cap is None:
                raise RuntimeError(f"Could not open video: {p}")
            probed = probe_video(p) or probe_video(playable) or {}
            fps = float(probed.get("fps") or cap.get(cv2.CAP_PROP_FPS) or 0.0)
            if fps <= 0 or fps > 240:
                fps = 30.0
            frame_count = int(probed.get("frame_count") or cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            width = int(probed.get("width") or cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(probed.get("height") or cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            if frame_count <= 0:
                frame_count = self._count_frames(cap)
            self._cap = cap
            self._meta = VideoMeta(str(playable), fps, frame_count, width, height)
            if not cap.grab():
                self.close()
                raise RuntimeError(f"Could not read frames from: {p}")
            self._origin_ms = self._time_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
            self._current_index = 0
            return self._meta

    def _count_frames(self, cap: cv2.VideoCapture) -> int:
        n = 0
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        while n < _MAX_SCAN_FRAMES and cap.grab():
            n += 1
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        return n

    def _grab(self) -> bool:
        """Advance one frame. Its picture is only converted when it is retrieved."""
        if self._cap is None or not self._cap.grab():
            return False
        ms = float(self._cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
        if ms > self._time_ms:
            self._current_index = round((ms - self._origin_ms) * self._meta.fps / 1000)
        else:
            self._current_index += 1  # no usable timestamps: count
        self._time_ms = ms
        return True

    def _jump(self, target: int) -> bool:
        """Let OpenCV seek, then read one frame. It may land before or after the target."""
        if self._cap is None or not self._cap.set(cv2.CAP_PROP_POS_FRAMES, float(target)):
            return False
        self._time_ms = self._origin_ms
        self._current_index = target - 1  # counted on from here if the video has no timestamps
        return self._grab()

    def _seek_before(self, target: int) -> bool:
        """Land on the target or before it."""
        back = 0
        while True:
            start = max(0, target - back)
            if self._jump(start) and self._current_index <= target:
                return True
            if start == 0:
                return self._reopen()
            back = max(int(self._meta.fps), back * 4, 2 * (self._current_index - target))

    def _reopen(self) -> bool:
        """For files that cannot seek: start again at the first frame."""
        if self._cap is not None:
            self._cap.release()
        self._cap = _try_open_cv(Path(self._meta.path))
        self._current_index, self._time_ms = -1, self._origin_ms
        return self._grab()

    def seek(self, frame_index: int) -> Tuple[bool, Optional[np.ndarray], int]:
        """The frame at the index. Inside a gap of the recording it is the next frame there is,
        so the returned index can be larger than the requested one."""
        with self._lock:
            if self._cap is None or self._meta is None:
                return False, None, -1
            target = max(0, min(int(frame_index), max(1, self._meta.frame_count) - 1))
            if not 0 <= target - self._current_index <= _MAX_WALK and not self._seek_before(target):
                return False, None, self._current_index
            while self._current_index < target:
                if not self._grab():
                    return False, None, self._current_index
            ok, frame = self._cap.retrieve()
            return bool(ok), frame if ok else None, self._current_index


def open_video_capture(path: str | Path) -> cv2.VideoCapture:
    p = Path(path)
    if not p.is_file():
        raise RuntimeError(f"Could not open video: {p}")
    cap, _ = _open_playable(p)
    if cap is None:
        raise RuntimeError(f"Could not open video: {p}")
    return cap


def video_meta(cap: cv2.VideoCapture) -> dict[str, float | int]:
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if fps <= 0 or fps > 240:
        fps = 30.0
    return {
        "fps": fps,
        "frame_count": int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
    }


def count_frames_fast(path: str | Path) -> int:
    p = Path(path)
    probed = probe_video(p)
    if probed and probed.get("frame_count", 0) > 0:
        return int(probed["frame_count"])
    cap = open_video_capture(p)
    try:
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if frame_count > 0:
            return frame_count
        frame_count = 0
        while frame_count < _MAX_SCAN_FRAMES and cap.grab():
            frame_count += 1
        return frame_count
    finally:
        cap.release()


def _extract_frame_ffmpeg(path: str | Path, frame_index: int, fps: float = 30.0) -> Optional[np.ndarray]:
    exe = ffmpeg_bin()
    if not exe:
        return None
    ts = max(0.0, float(frame_index) / max(0.1, float(fps or 30.0)))
    cmd = [
        exe, "-v", "error", "-y",
        "-ss", f"{ts:.3f}",
        "-i", str(path),
        "-frames:v", "1",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_CREATE_NO_WINDOW)
        if proc.returncode != 0 or not proc.stdout:
            return None
        arr = np.frombuffer(proc.stdout, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame
    except Exception:
        return None


def read_frame_at(path: str | Path, frame_index: int, reader: str = "") -> Tuple[Optional[np.ndarray], int]:
    """The frame and its actual index (see VideoService.seek).

    ``reader`` names a consumer with its own decoder. Two consumers at different positions
    in one video would otherwise make a shared decoder seek back and forth on every call."""
    slot = f"{reader}|{Path(path).resolve()}"
    with _service_cache_lock:
        svc = _service_cache.pop(slot, None)
        if svc is None:
            while len(_service_cache) >= _MAX_READERS:  # the least recently used one is first
                _service_cache.pop(next(iter(_service_cache))).close()
            svc = VideoService()
            try:
                svc.open(path)
            except RuntimeError:
                svc = None
        if svc is not None:
            _service_cache[slot] = svc
    if svc is not None:
        ok, frame, index = svc.seek(frame_index)
        if ok:
            return frame, index
        with _service_cache_lock:
            if _service_cache.get(slot) is svc:
                del _service_cache[slot]
        svc.close()
    # last-resort ffmpeg decode (handles tricky mkv/codecs)
    fps = float((probe_video(path) or {}).get("fps") or 30.0)
    return _extract_frame_ffmpeg(path, frame_index, fps=fps), frame_index


def close_readers() -> None:
    with _service_cache_lock:
        for svc in _service_cache.values():
            svc.close()
        _service_cache.clear()
