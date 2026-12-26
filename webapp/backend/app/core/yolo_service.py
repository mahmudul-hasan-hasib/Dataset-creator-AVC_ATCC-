from __future__ import annotations
import copy
import gc
import hashlib
import importlib.metadata
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from app.core.config import APP_DIR, MODELS_DIR, PROJECT_DEFAULTS
from app.core.class_names import resolve_selected
from app.core.memory import require_mb

# Imported by the first model load. They take about 900 MB and several seconds, so the API
# must be able to start, and to report a problem, without them.
YOLO: Any = None
torch: Any = None

# Measured with RT-DETR-L at 1280 px: libraries, CUDA kernels, weights and one inference take
# 2800 MB. The rest is for the decoders and so that other programs do not run out.
FIRST_LOAD_MB = 3400
NEXT_LOAD_MB = 700    # the libraries and the kernels are already in memory


def _import_libraries() -> None:
    global YOLO, torch
    if YOLO is None:
        import torch as torch_module
        from ultralytics import YOLO as yolo_class
        torch, YOLO = torch_module, yolo_class


def _torch_version() -> Optional[str]:
    try:
        return importlib.metadata.version("torch")
    except importlib.metadata.PackageNotFoundError:
        return None


try:
    import cv2
except Exception:
    cv2 = None  # type: ignore


def discover_model_path(project: str, configured_path: str = "") -> Tuple[Optional[Path], str]:
    project_key = str(project).upper()
    if project_key not in PROJECT_DEFAULTS:
        raise ValueError(f"Unknown project: {project}")

    if configured_path:
        configured = Path(configured_path)
        if not configured.is_absolute():
            configured = APP_DIR / configured
        if configured.is_file():
            return configured.resolve(), "saved config"

    if project_key == "AVC":
        names = [PROJECT_DEFAULTS[project_key]["model"], "avc.pt", "avc_v3.pt", "AVC.pt"]
        patterns = ["avc*.pt"]
    else:
        names = [PROJECT_DEFAULTS[project_key]["model"], "surveyv5.pt", "Survey_v5.pt", "atcc.pt", "ATCC.pt"]
        patterns = ["surveyv5*.pt", "atcc*.pt"]

    search_dirs = [MODELS_DIR, APP_DIR]
    for directory in search_dirs:
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate.resolve(), f"auto-discovered ({directory.name})"
    for directory in search_dirs:
        for pattern in patterns:
            for candidate in sorted(directory.glob(pattern)) if directory.exists() else []:
                if candidate.is_file():
                    return candidate.resolve(), f"pattern match ({candidate.name})"
    return None, "not found"


def memory_problem(error: Exception) -> Optional[str]:
    """A readable message if the GPU or the system memory failed, else None."""
    text = str(error)
    if isinstance(error, MemoryError) or any(s in text for s in ("CUDA", "bad allocation", "not enough memory")):
        return f"The GPU or system memory failed, usually because memory is full. Close other large programs and try again; if it repeats, restart the backend. ({text.splitlines()[0] if text else 'MemoryError'})"
    return None


class PreviewFirstLock:
    """One prediction at a time. A waiting preview goes before the extraction, which would
    otherwise take the lock back at once and leave the boxes behind the video."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._busy = False
        self._previews_waiting = 0

    @contextmanager
    def hold(self, preview: bool):
        with self._changed:
            self._previews_waiting += preview
            try:
                self._changed.wait_for(lambda: not self._busy and (preview or not self._previews_waiting))
                self._busy = True
            finally:
                self._previews_waiting -= preview
        try:
            yield
        finally:
            with self._changed:
                self._busy = False
                self._changed.notify_all()


class YoloService:
    def __init__(self) -> None:
        self._predict_lock = PreviewFirstLock()
        self.model = None
        self.model_path: Optional[Path] = None
        self.model_name: Optional[str] = None
        self.model_hash: Optional[str] = None
        self.device: str = "cpu"
        self.half: bool = False
        self.names: Dict[int, str] = {}
        self.last_error: Optional[str] = None
        self.require_gpu: bool = True
        self.allow_cpu_fallback: bool = False

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def snapshot(self) -> "YoloService":
        """The current model under its own handle: loading another one here does not change it.
        Weights and the prediction lock stay shared."""
        return copy.copy(self)

    def _nvidia_smi_info(self) -> Dict[str, Any]:
        """Cached for 30 s: nvidia-smi is a new process and every status call needs it."""
        cached = getattr(self, "_smi_cache", None)
        if cached is None or time.time() - cached[0] > 30:
            cached = self._smi_cache = (time.time(), self._query_nvidia_smi())
        return cached[1]

    def _query_nvidia_smi(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {"nvidia_smi": False, "gpus": [], "driver_version": None}
        exe = shutil.which("nvidia-smi")
        if not exe:
            return info
        try:
            proc = subprocess.run([exe, "--query-gpu=name,driver_version,memory.total,memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
            if proc.returncode != 0:
                info["error"] = (proc.stdout or proc.stderr).strip()[:500]
                return info
            gpus = []
            for line in (proc.stdout or "").strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 4:
                    gpus.append({"name": parts[0], "driver_version": parts[1], "vram_total_mb": float(parts[2]), "vram_free_mb": float(parts[3])})
            info["nvidia_smi"] = True
            info["gpus"] = gpus
            if gpus:
                info["driver_version"] = gpus[0].get("driver_version")
        except Exception as e:
            info["error"] = str(e)
        return info

    def hardware_info(self) -> Dict[str, Any]:
        smi = self._nvidia_smi_info()
        version = getattr(torch, "__version__", None) or _torch_version()
        if torch:
            cuda = bool(torch.cuda.is_available())
        else:  # not imported yet: judge by the driver and the installed build (plain Windows wheels are CPU-only)
            cuda = bool(smi.get("gpus")) and bool(version) and ("+cu" in version or ("+" not in version and sys.platform != "win32"))
        info: Dict[str, Any] = {
            "torch_available": version is not None,
            "torch_version": version,
            "torch_cuda_version": getattr(getattr(torch, "version", None), "cuda", None) if torch else None,
            "cuda_available": cuda,
            "device_count": int(torch.cuda.device_count()) if torch and cuda else len(smi.get("gpus", [])) if cuda else 0,
            "gpus": [],
            "nvidia_smi_gpus": smi.get("gpus", []),
            "nvidia_driver_version": smi.get("driver_version"),
            "opencv_cuda_devices": 0,
            "diagnostics": [],
        }
        if cv2 is not None:
            try:
                info["opencv_build"] = cv2.getBuildInformation().splitlines()[0]
                if hasattr(cv2, "cuda"):
                    info["opencv_cuda_devices"] = int(cv2.cuda.getCudaEnabledDeviceCount())
            except Exception:
                pass
        if torch and cuda:
            for i in range(torch.cuda.device_count()):
                props = torch.cuda.get_device_properties(i)
                total = int(getattr(props, "total_memory", 0) or 0)
                free = None
                try:
                    free = int(torch.cuda.mem_get_info(i)[0])
                except Exception:
                    free = None
                info["gpus"].append({
                    "index": i,
                    "name": torch.cuda.get_device_name(i),
                    "vram_total_bytes": total,
                    "vram_free_bytes": free,
                    "vram_total_gb": round(total / (1024**3), 2) if total else None,
                    "vram_free_gb": round(free / (1024**3), 2) if free else None,
                })
        elif cuda:
            info["gpus"] = [{"index": i, "name": g["name"], "vram_total_gb": round(g["vram_total_mb"] / 1024, 2), "vram_free_gb": round(g["vram_free_mb"] / 1024, 2)}
                            for i, g in enumerate(smi["gpus"])]
        if not info["torch_available"]:
            info["diagnostics"].append("PyTorch is not installed in backend environment.")
        elif not info["cuda_available"]:
            if smi.get("gpus"):
                names = ", ".join([g.get("name","GPU") for g in smi.get("gpus",[])])
                info["diagnostics"].append(f"NVIDIA GPU detected by nvidia-smi ({names}), but this Python/PyTorch build has no CUDA support (torch.version.cuda={info.get('torch_cuda_version')!r}, torch={info.get('torch_version')}).")
                info["diagnostics"].append("Fix: install a CUDA-enabled PyTorch build in webapp backend env (matching your driver/CUDA), then restart backend/worker.")
            else:
                info["diagnostics"].append("torch.cuda.is_available() is False and nvidia-smi did not report a GPU. Check NVIDIA driver/CUDA install.")
        if info["cuda_available"] and info["device_count"] == 0:
            info["diagnostics"].append("CUDA reported available but no devices found.")
        selected_device = self.device if self.loaded else ("cuda:0" if info["cuda_available"] else "cpu")
        info["selected_device"] = selected_device
        if selected_device.startswith("cuda") and info["gpus"]:
            info["selected_device_label"] = f"GPU ({info['gpus'][0]['name']})"
        else:
            info["selected_device_label"] = self.device_label if self.loaded else "CPU"
        info["require_gpu"] = self.require_gpu
        info["allow_cpu_fallback"] = self.allow_cpu_fallback
        return info

    def _resolve_device(self, require_gpu: bool, allow_cpu_fallback: bool) -> Tuple[str, bool, List[str]]:
        notes: List[str] = []
        hw = self.hardware_info()
        if hw.get("cuda_available"):
            return "cuda:0", True, notes
        if require_gpu and not allow_cpu_fallback:
            # include actionable nvidia-smi hint
            for d in hw.get("diagnostics", []):
                notes.append(d)
            notes.append("CUDA GPU required. Set allow_cpu_fallback=true only for local testing.")
            raise RuntimeError(" | ".join(notes) if notes else "CUDA GPU required but not available.")
        notes.append("CUDA unavailable; using CPU fallback because allow_cpu_fallback=true.")
        return "cpu", False, notes

    @staticmethod
    def _precision(half: bool) -> Dict[str, Any]:
        """The fp16 switch was renamed in newer ultralytics versions."""
        if not half:
            return {}
        from ultralytics.utils import DEFAULT_CFG_DICT
        return {"quantize": 16} if "quantize" in DEFAULT_CFG_DICT else {"half": True}

    def unload(self) -> None:
        self.model = None
        gc.collect()
        if torch and torch.cuda.is_available():
            torch.cuda.empty_cache()

    def load(self, model_path: str, require_gpu: bool = True, allow_cpu_fallback: bool = False) -> Dict[str, Any]:
        p = Path(model_path)
        if not p.exists():
            raise FileNotFoundError(f"Model not found: {p}")
        self.require_gpu = bool(require_gpu)
        self.allow_cpu_fallback = bool(allow_cpu_fallback)
        self.unload()  # never hold two models at once
        require_mb(FIRST_LOAD_MB if YOLO is None else NEXT_LOAD_MB, "Loading the detection model")
        try:
            _import_libraries()
        except ImportError as e:
            raise RuntimeError(f"PyTorch or ultralytics could not be loaded: {e}") from e
        device, half, notes = self._resolve_device(self.require_gpu, self.allow_cpu_fallback)
        half = half and device.startswith("cuda")
        model = YOLO(str(p))
        if half:
            model.model.half()  # ultralytics keeps this copy next to its own fp16 one
        model.to(device)
        # The first prediction loads the CUDA kernels (seconds, over 1 GB). Do it now, so that
        # a lack of memory shows up here and the first Play is not slow.
        model.predict(np.zeros((360, 640, 3), np.uint8), device=device, verbose=False, **self._precision(half))
        names = getattr(model, "names", None) or {}
        # names may be list or dict
        if isinstance(names, list):
            names = {i: n for i, n in enumerate(names)}
        clean = {int(k): str(v) for k, v in names.items()}
        sha = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha.update(chunk)
        self.model = model
        self.model_path = p.resolve()
        self.model_name = p.name
        self.model_hash = sha.hexdigest()
        self.device = device
        self.half = half
        self.names = clean
        self.last_error = None
        return {
            "ok": True,
            "loaded": True,
            "model_name": self.model_name,
            "model_path": str(self.model_path),
            "model_hash_sha256": self.model_hash,
            "device": self.device,
            "device_label": self.device_label,
            "half": self.half,
            "classes": [clean[k] for k in sorted(clean.keys())],
            "names_map": {str(k): v for k, v in clean.items()},
            "notes": notes,
            "hardware": self.hardware_info(),
            "require_gpu": self.require_gpu,
            "allow_cpu_fallback": self.allow_cpu_fallback,
        }

    @property
    def device_label(self) -> str:
        if self.device.startswith("cuda") and torch and torch.cuda.is_available():
            try:
                idx = 0
                if ":" in self.device:
                    idx = int(self.device.split(":", 1)[1])
                return f"GPU ({torch.cuda.get_device_name(idx)})"
            except Exception:
                return "GPU (CUDA)"
        if self.device.startswith("cuda"):
            return "GPU (CUDA)"
        return "CPU"

    def class_names(self) -> List[str]:
        return [self.names[k] for k in sorted(self.names.keys())]

    def status(self) -> Dict[str, Any]:
        hw = self.hardware_info()
        return {
            "loaded": self.loaded,
            "model_name": self.model_name,
            "model_path": str(self.model_path) if self.model_path else None,
            "model_hash_sha256": self.model_hash,
            "device": self.device,
            "device_label": self.device_label,
            "half": self.half,
            "classes": self.class_names(),
            "names": self.class_names(),
            "names_map": {str(k): v for k, v in self.names.items()},
            "last_error": self.last_error,
            "hardware": hw,
            "require_gpu": self.require_gpu,
            "allow_cpu_fallback": self.allow_cpu_fallback,
        }

    def info(self) -> Dict[str, Any]:
        return self.status()

    def detect(self, frame_bgr, conf: float = 0.35, selected_classes: Optional[List[str]] = None, preview: bool = False) -> List[Dict[str, Any]]:
        model = self.model  # another thread may unload it meanwhile
        if model is None:
            raise RuntimeError("Model not loaded")
        names_map = self.names
        selected, _ = resolve_selected(selected_classes, names_map.values())
        if selected is not None and not selected:
            return []  # a filter was given but none of its classes exist in this model
        allowed_ids = None if selected is None else [i for i, n in names_map.items() if n in selected]
        with self._predict_lock.hold(preview):
            results = model.predict(source=frame_bgr, conf=conf, device=self.device, verbose=False, classes=allowed_ids, **self._precision(self.half))
        out: List[Dict[str, Any]] = []
        if not results:
            return out
        r0 = results[0]
        boxes = getattr(r0, "boxes", None)
        if boxes is None:
            return out
        h, w = frame_bgr.shape[:2]
        for b in boxes:
            try:
                cls_id = int(b.cls[0].item())
                conf_v = float(b.conf[0].item())
                x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
            except Exception:
                continue
            name = names_map.get(cls_id, str(cls_id))
            x1c = max(0.0, min(x1, w - 1)); y1c = max(0.0, min(y1, h - 1))
            x2c = max(0.0, min(x2, w - 1)); y2c = max(0.0, min(y2, h - 1))
            if x2c <= x1c or y2c <= y1c:
                continue
            bw = x2c - x1c; bh = y2c - y1c
            out.append({
                "class_id": cls_id,
                "class_name": name,
                "conf": conf_v,
                "xyxy": [x1c, y1c, x2c, y2c],
                "xywh": [x1c, y1c, bw, bh],
                "yolo_norm": [(x1c + bw / 2) / w, (y1c + bh / 2) / h, bw / w, bh / h],
            })
        return out

    def draw(self, frame_bgr, detections: List[Dict[str, Any]]):
        out = frame_bgr.copy()
        for d in detections:
            x1, y1, x2, y2 = [int(round(v)) for v in d["xyxy"]]
            track_id = d.get("track_id") if d.get("track_id") is not None else d.get("tracker_id")
            label = f"#{track_id} {d['class_name']} {d['conf']:.2f}" if track_id is not None else f"{d['class_name']} {d['conf']:.2f}"
            cv2.rectangle(out, (x1, y1), (x2, y2), (56, 189, 248), 2)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            y = max(0, y1 - th - 6)
            cv2.rectangle(out, (x1, y), (x1 + tw + 6, y + th + 6), (56, 189, 248), -1)
            cv2.putText(out, label, (x1 + 3, y + th + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        return out


yolo_service = YoloService()   # the one model the preview and the extraction share
MODEL_LOAD_LOCK = threading.RLock()
