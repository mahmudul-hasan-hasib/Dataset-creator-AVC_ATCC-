"""Save decision for automatic extraction. Pure logic: no I/O, no model, no clock.

STANDARD PATH, in this exact order (the first failing check is the skip reason):

    frame step            done by the caller, which only submits every Nth frame
    -> detect             done by the caller, down to ``detection_floor(cfg)``
    -> class/confidence   no_vehicles | below_confidence
    -> min vehicles       too_few_vehicles
    -> blur               blur
    -> cooldown           cooldown      (frames since the last SAVED frame)
    -> dedup              duplicate     (Hamming distance to recently SAVED frames)
    -> per-class caps     class_cap     (all detected classes reached their cap)
    -> save               trigger "ai_standard" or "ai_rare_class"

ACTIVE-LEARNING PATH: only for frames the standard path rejected at the
class/confidence or min-vehicles check, and only if a detection's confidence lies in
[low_conf_min, low_conf_max]. It then runs the same blur -> cooldown -> dedup -> caps
checks and saves with trigger "ai_low_confidence" so reviewers can tell them apart.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Set

from app.core.sampling import is_near_duplicate

NO_VEHICLES = "no_vehicles"
BELOW_CONFIDENCE = "below_confidence"
TOO_FEW = "too_few_vehicles"
BLUR = "blur"
COOLDOWN = "cooldown"
DUPLICATE = "duplicate"
CLASS_CAP = "class_cap"
SKIP_REASONS = [NO_VEHICLES, BELOW_CONFIDENCE, TOO_FEW, BLUR, COOLDOWN, DUPLICATE, CLASS_CAP]

STANDARD = "ai_standard"
RARE = "ai_rare_class"
LOW_CONFIDENCE = "ai_low_confidence"


@dataclass
class SaveState:
    """What has been saved so far from the current video."""
    last_saved_frame: Optional[int] = None
    recent_hashes: Deque[Dict[str, int]] = field(default_factory=deque)
    class_frames: Dict[str, int] = field(default_factory=dict)  # saved frames containing each class

    def record(self, frame_index: int, frame_hash: Optional[Dict[str, int]], classes: Set[str], window: int) -> None:
        self.last_saved_frame = frame_index
        if frame_hash:
            self.recent_hashes.append(frame_hash)
        while len(self.recent_hashes) > window:
            self.recent_hashes.popleft()
        for name in classes:
            self.class_frames[name] = self.class_frames.get(name, 0) + 1


@dataclass
class Decision:
    save: bool
    reason: str                      # a SKIP_REASONS value, or the trigger when saved
    detections: List[Dict[str, Any]] = field(default_factory=list)
    detail: str = ""
    blur: Optional[float] = None
    frame_hash: Optional[Dict[str, int]] = None

    @property
    def trigger(self) -> Optional[str]:
        return self.reason if self.save else None


def detection_floor(cfg: Dict[str, Any]) -> float:
    """Lowest confidence to request from the detector, so uncertain hits stay visible."""
    return min(float(cfg["confidence"]), float(cfg["low_conf_min"]))


def _is_rare(classes: Set[str], class_frames: Dict[str, int]) -> bool:
    """A class is rare when it has under half the average saved frames per class."""
    if not class_frames:
        return False
    average = sum(class_frames.values()) / len(class_frames)
    return any(class_frames.get(name, 0) < average / 2 for name in classes)


def decide(
    frame_index: int,
    detections: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    state: SaveState,
    *,
    blur_fn: Callable[[], float],
    hash_fn: Callable[[], Dict[str, int]],
    selected: Optional[Set[str]] = None,
    caps: Optional[Dict[str, int]] = None,
) -> Decision:
    """``selected`` and ``caps`` use model class names (see class_names.resolve_*)."""
    confidence = float(cfg["confidence"])
    minimum = int(cfg["min_vehicle_count"])

    # class/confidence filter
    candidates = [d for d in detections if selected is None or d["class_name"] in selected]
    chosen = [d for d in candidates if d["conf"] >= confidence]
    trigger = STANDARD
    rejected: Optional[Decision] = None
    if not candidates:
        rejected = Decision(False, NO_VEHICLES)
    elif not chosen:
        best = max(d["conf"] for d in candidates)
        rejected = Decision(False, BELOW_CONFIDENCE, detail=f"best {best:.2f} < {confidence:.2f}")
    elif len(chosen) < minimum:
        rejected = Decision(False, TOO_FEW, detail=f"{len(chosen)} < {minimum}")

    # separate active-learning path
    if rejected:
        low, high = float(cfg["low_conf_min"]), float(cfg["low_conf_max"])
        uncertain = [d for d in candidates if low <= d["conf"] <= high]
        if not (cfg.get("active_learning_enabled") and uncertain):
            return rejected
        trigger = LOW_CONFIDENCE
        chosen = [d for d in candidates if d["conf"] >= low]

    classes = {d["class_name"] for d in chosen}

    # blur
    blur = blur_fn()
    if blur < float(cfg["blur_threshold"]):
        return Decision(False, BLUR, detail=f"{blur:.0f} < {float(cfg['blur_threshold']):.0f}", blur=blur)

    # cooldown (shorter for rare classes)
    cooldown = int(cfg["cooldown_gap"])
    if trigger == STANDARD and cfg.get("rare_class_boost") and _is_rare(classes, state.class_frames):
        trigger = RARE
        cooldown = min(cooldown, int(cfg["rare_class_cooldown_gap"]))
    if state.last_saved_frame is not None:
        gap = frame_index - state.last_saved_frame
        if gap < cooldown:
            return Decision(False, COOLDOWN, detail=f"{gap} < {cooldown} frames", blur=blur)

    # dedup
    frame_hash = hash_fn() if cfg.get("dedup_enabled") else None
    if frame_hash and is_near_duplicate(frame_hash, state.recent_hashes, int(cfg["dedup_threshold"])):
        return Decision(False, DUPLICATE, blur=blur, frame_hash=frame_hash)

    # per-class caps: blocked only when every class in the frame is full. All boxes are
    # kept on save, because dropping some would leave unlabeled vehicles in the dataset.
    caps = caps or {}
    if all(name in caps and state.class_frames.get(name, 0) >= caps[name] for name in classes):
        return Decision(False, CLASS_CAP, detail=", ".join(sorted(classes)), blur=blur, frame_hash=frame_hash)

    return Decision(True, trigger, chosen, f"{len(chosen)} vehicle(s)", blur, frame_hash)
