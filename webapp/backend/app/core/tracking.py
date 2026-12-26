"""Vehicle ids across scanned frames: OC-SORT with class-agnostic NMS.

Ids are metadata only. They never decide whether a frame is saved.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

NMS_IOU = 0.55
HIGH_IOU = 0.5
LOW_IOU = 0.25
MOMENTUM_HIGH = 0.25
MOMENTUM_LOW = 0.5
MAX_AGE_SEC = 2.0
MIN_BOX_WIDTH_FRAC = 0.03
MIN_BOX_HEIGHT_FRAC = 0.03
MIN_BOX_AREA_FRAC = 0.0012
EDGE_MARGIN_FRAC = 0.01
EDGE_SMALL_AREA_FRAC = 0.02
IOA_SUPPRESS = 0.45
MIN_HITS = 3
_BIG = 1e6


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / area if area > 0 else 0.0


def _area(box: Sequence[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _intersection(a: Sequence[float], b: Sequence[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def class_agnostic_nms(detections: List[Dict[str, Any]], iou_threshold: float = NMS_IOU) -> List[Dict[str, Any]]:
    order = sorted(range(len(detections)), key=lambda i: float(detections[i].get("conf", 0.0)), reverse=True)
    keep: List[int] = []
    for i in order:
        box = detections[i]["xyxy"]
        if all(_iou(box, detections[j]["xyxy"]) < iou_threshold for j in keep):
            keep.append(i)
    return [detections[i] for i in keep]


def _filter_detections(detections: List[Dict[str, Any]], frame_size: Optional[Tuple[int, int]]) -> List[Dict[str, Any]]:
    if frame_size:
        width, height = float(frame_size[0]), float(frame_size[1])
        frame_area = max(1.0, width * height)
        edge = EDGE_MARGIN_FRAC * min(width, height)
        kept = []
        for d in detections:
            box = d["xyxy"]
            w, h, area = box[2] - box[0], box[3] - box[1], _area(box)
            if w < MIN_BOX_WIDTH_FRAC * width or h < MIN_BOX_HEIGHT_FRAC * height or area < MIN_BOX_AREA_FRAC * frame_area:
                continue
            if min(box[0], box[1], width - box[2], height - box[3]) <= edge and area < EDGE_SMALL_AREA_FRAC * frame_area:
                continue
            kept.append(d)
        detections = kept
    kept = []
    for d in class_agnostic_nms(detections):
        box, area = d["xyxy"], _area(d["xyxy"])
        if any(_area(k["xyxy"]) >= area and _intersection(box, k["xyxy"]) / max(area, 1e-6) > IOA_SUPPRESS for k in kept):
            continue
        kept.append(d)
    return kept


def _linear_assignment(cost: np.ndarray) -> List[Tuple[int, int]]:
    if cost.size == 0:
        return []
    rows, cols = cost.shape
    n = max(rows, cols)
    padded = np.full((n, n), _BIG, dtype=float)
    padded[:rows, :cols] = cost
    u = np.zeros(n + 1, dtype=float)
    v = np.zeros(n + 1, dtype=float)
    p = np.zeros(n + 1, dtype=int)
    way = np.zeros(n + 1, dtype=int)
    values = padded.tolist()
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [math.inf] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = math.inf
            j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = values[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    return [(p[j] - 1, j - 1) for j in range(1, n + 1)
            if p[j] - 1 < rows and j - 1 < cols and padded[p[j] - 1, j - 1] < _BIG]


class OcSortTracker:
    def __init__(self, fps: float, next_id: int = 1) -> None:
        self.max_age = MAX_AGE_SEC * max(1.0, fps)
        self.next_id = next_id
        self.tracks: List[Dict[str, Any]] = []

    def update(self, frame_index: int, detections: List[Dict[str, Any]],
               frame_size: Optional[Tuple[int, int]] = None) -> None:
        """Filter, deduplicate and set ``tracker_id`` on confirmed detections."""
        detections[:] = _filter_detections(detections, frame_size)
        self.tracks = [t for t in self.tracks if frame_index - t["frame"] <= self.max_age]
        entries = list(enumerate(detections))
        active = [i for i, t in enumerate(self.tracks) if t["missed"] == 0]
        first = self._associate(active, entries, frame_index, HIGH_IOU, MOMENTUM_HIGH)
        matched_tracks = {ti for _, ti, _ in first}
        matched_dets = {di for _, _, di in first}
        remaining = [i for i in range(len(self.tracks)) if i not in matched_tracks]
        remaining_dets = [(di, d) for di, d in entries if di not in matched_dets]
        second = self._associate(remaining, remaining_dets, frame_index, LOW_IOU, MOMENTUM_LOW)

        confirmed: Dict[int, int] = {}
        for _, ti, di in first + second:
            t, d = self.tracks[ti], detections[di]
            self._correct(t, d, frame_index)
            if t["hits"] >= MIN_HITS:
                d["tracker_id"] = t["id"]
                confirmed[di] = t["id"]

        used_tracks = matched_tracks | {ti for _, ti, _ in second}
        used_dets = matched_dets | {di for _, _, di in second}
        for ti, t in enumerate(self.tracks):
            if ti not in used_tracks:
                t["missed"] += 1
                t["hits"] = 0
        for di, d in entries:
            if di not in used_dets:
                self.tracks.append({
                    "id": self.next_id, "box": list(d["xyxy"]), "velocity": [0.0] * 4,
                    "frame": frame_index, "class_id": d["class_id"], "conf": float(d.get("conf", 0.0)),
                    "missed": 0, "hits": 1, "history": [(frame_index, list(d["xyxy"]))],
                })
                self.next_id += 1
        detections[:] = [detections[di] for di in sorted(confirmed)]

    def _associate(self, track_indices: List[int], det_entries: List[Tuple[int, Dict[str, Any]]],
                   frame_index: int, iou_gate: float, momentum_weight: float) -> List[Tuple[float, int, int]]:
        if not track_indices or not det_entries:
            return []
        cost = np.full((len(track_indices), len(det_entries)), _BIG, dtype=float)
        for ti, t_idx in enumerate(track_indices):
            t = self.tracks[t_idx]
            gap = frame_index - t["frame"]
            predicted = [p + v * gap for p, v in zip(t["box"], t["velocity"])]
            for di, (_, d) in enumerate(det_entries):
                box = d["xyxy"]
                overlap = max(_iou(predicted, box), _iou(t["box"], box))
                if overlap < iou_gate:
                    continue
                cos = self._direction_consistency(t, predicted, box)
                if cos < 0.0:
                    continue
                cost[ti, di] = (1.0 - overlap) + momentum_weight * (1.0 - cos)
        pairs = []
        for ti, di in _linear_assignment(cost):
            if cost[ti, di] < _BIG:
                pairs.append((float(cost[ti, di]), track_indices[ti], det_entries[di][0]))
        return sorted(pairs)

    @staticmethod
    def _direction_consistency(track: Dict[str, Any], predicted: Sequence[float], box: Sequence[float]) -> float:
        vx = (track["velocity"][0] + track["velocity"][2]) / 2
        vy = (track["velocity"][1] + track["velocity"][3]) / 2
        vn = math.hypot(vx, vy)
        if vn < 1e-3:
            return 1.0
        dx = (box[0] + box[2]) / 2 - (predicted[0] + predicted[2]) / 2
        dy = (box[1] + box[3]) / 2 - (predicted[1] + predicted[3]) / 2
        dn = math.hypot(dx, dy)
        if dn < 1e-3:
            return 1.0
        return (vx * dx + vy * dy) / (vn * dn)

    def _correct(self, t: Dict[str, Any], d: Dict[str, Any], frame_index: int) -> None:
        gap = max(1, frame_index - t["frame"])
        obs = list(d["xyxy"])
        velocity = [(new - old) / gap for new, old in zip(obs, t["box"])]
        history = t["history"]
        if len(history) >= 2 and gap > 1:
            (f0, b0), (f1, b1) = history[-2], history[-1]
            prev_gap = max(1, f1 - f0)
            prev_velocity = [(b - a) / prev_gap for a, b in zip(b0, b1)]
            momentum = [0.7 * o + 0.3 * p for o, p in zip(velocity, prev_velocity)]
        else:
            momentum = [0.5 * n + 0.5 * o for n, o in zip(velocity, t["velocity"])]
        t.update(box=obs, velocity=momentum, frame=frame_index, class_id=d["class_id"],
                 conf=float(d.get("conf", 0.0)), missed=0, hits=t["hits"] + 1)
        history.append((frame_index, obs))
        if len(history) > 5:
            history.pop(0)


IouTracker = OcSortTracker
