"""Vehicle ids across scanned frames: greedy box overlap with constant-velocity prediction.

Ids are metadata only. They never decide whether a frame is saved.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

MIN_IOU = 0.2
MIN_IOU_OTHER_CLASS = 0.5  # the detector may change its mind about a class
MAX_AGE_SEC = 2.0


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / area if area > 0 else 0.0


class IouTracker:
    def __init__(self, fps: float, next_id: int = 1) -> None:
        self.max_age = MAX_AGE_SEC * max(1.0, fps)
        self.next_id = next_id
        self.tracks: List[Dict[str, Any]] = []

    def update(self, frame_index: int, detections: List[Dict[str, Any]]) -> None:
        """Set ``tracker_id`` on every detection."""
        self.tracks = [t for t in self.tracks if frame_index - t["frame"] <= self.max_age]
        pairs = []
        for ti, t in enumerate(self.tracks):
            gap = frame_index - t["frame"]
            predicted = [p + v * gap for p, v in zip(t["box"], t["velocity"])]
            for di, d in enumerate(detections):
                overlap = max(_iou(predicted, d["xyxy"]), _iou(t["box"], d["xyxy"]))
                if overlap >= (MIN_IOU if t["class_id"] == d["class_id"] else MIN_IOU_OTHER_CLASS):
                    pairs.append((overlap, ti, di))
        used_tracks, used_detections = set(), set()
        for _, ti, di in sorted(pairs, reverse=True):
            if ti in used_tracks or di in used_detections:
                continue
            used_tracks.add(ti)
            used_detections.add(di)
            t, d = self.tracks[ti], detections[di]
            gap = max(1, frame_index - t["frame"])
            t.update(velocity=[(new - old) / gap for new, old in zip(d["xyxy"], t["box"])],
                     box=list(d["xyxy"]), frame=frame_index, class_id=d["class_id"])
            d["tracker_id"] = t["id"]
        for di, d in enumerate(detections):
            if di not in used_detections:
                d["tracker_id"] = self.next_id
                self.tracks.append({"id": self.next_id, "box": list(d["xyxy"]), "velocity": [0.0] * 4, "frame": frame_index, "class_id": d["class_id"]})
                self.next_id += 1
