from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

from app.core.settings_schema import migrate_dedup_threshold

APP_DIR = Path(__file__).resolve().parents[2]  # /app
# Config, database and preview cache. Override to run against a throwaway folder.
_data_override = os.environ.get("FRAME_APP_DATA_DIR")
DATA_DIR = Path(_data_override or APP_DIR)
_FILES_DIR = DATA_DIR if _data_override else APP_DIR.parents[1]  # the project folder
CONFIG_PATH = DATA_DIR / "config.json"
MODELS_DIR = APP_DIR / "models"
INPUT_DIR = _FILES_DIR / "input"            # default folder the videos are read from
OUTPUT_DIR = _FILES_DIR / "output"          # default folder for every result
PREVIEW_DIR = DATA_DIR / "preview_cache"   # browser-playable copies, safe to delete
VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm", ".ts", ".m2ts"}

PROJECT_DEFAULTS = {
    "AVC": {"model": "avc.pt", "subfolder": "AVC"},
    "ATCC": {"model": "surveyv5.pt", "subfolder": "ATCC"},
}

DEFAULT_CLASSES = [
    "Heavy Truck","Medium Truck","Small Truck","Large Bus","Mini Bus","Micro Bus","Utility","Car","Auto Rickshaw","Motor Cycle","Bicycle","Cycle Rickshaw","Cart",
]

DEFAULT_CONFIG: Dict[str, Any] = {
    "last_project": "AVC",
    "avc_model_path": "",
    "atcc_model_path": "",
    "confidence": 0.35,
    "blur_threshold": 100.0,
    "frame_step": 5,
    "min_vehicle_count": 1,
    "cooldown_gap": 30,
    "export_coco": False,
    "require_gpu": True,
    "allow_cpu_fallback": False,
    "dedup_enabled": True,
    "dedup_threshold": 5,  # max differing bits of 64
    "dedup_window": 30,
    "active_learning_enabled": True,
    "low_conf_min": 0.25,
    "low_conf_max": 0.50,
    "rare_class_boost": True,
    "rare_class_cooldown_gap": 5,
    "per_class_caps": {},  # e.g. {"Car": 500}: saved frames per video, 0 = unlimited
    "selected_classes_by_project": {},  # {"AVC": [...]}; missing project = all model classes
    "input_root": "",   # empty = INPUT_DIR
    "output_root": "",  # empty = OUTPUT_DIR
    "split_train": 0.7,
    "split_valid": 0.2,
    "split_test": 0.1,
    "split_group_by": "source_video", # or location_group
}


def ensure_dirs() -> None:
    for p in [MODELS_DIR, INPUT_DIR, OUTPUT_DIR, PREVIEW_DIR]:
        p.mkdir(parents=True, exist_ok=True)


def input_dir(config: Dict[str, Any]) -> Path:
    return Path(config.get("input_root") or INPUT_DIR)


def output_dir(config: Dict[str, Any]) -> Path:
    return Path(config.get("output_root") or OUTPUT_DIR)


def load_config() -> Dict[str, Any]:
    data = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
        except Exception:
            pass
    data["dedup_threshold"] = migrate_dedup_threshold(data["dedup_threshold"])
    return data


def save_config(data: Dict[str, Any]) -> None:
    merged = load_config()
    merged.update(data or {})
    CONFIG_PATH.write_text(json.dumps(merged, indent=2), encoding="utf-8")

