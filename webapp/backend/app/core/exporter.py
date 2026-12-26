from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Sequence

import cv2
import yaml

from app.core.run_output import SPLITS, make_split_folders, neediest_split


def next_frame_basename(images_dir: Path, frame_index: int) -> str:
    # deterministic name by frame index; avoid overwrite by suffix if exists
    base = f"frame_{frame_index:06d}"
    candidate = base
    i = 1
    while (images_dir / f"{candidate}.jpg").exists() or (images_dir.parent / "labels" / f"{candidate}.txt").exists():
        candidate = f"{base}_{i}"
        i += 1
    return candidate


def save_raw_image(images_dir: Path, basename: str, frame_bgr) -> Path:
    path = images_dir / f"{basename}.jpg"
    # Not cv2.imwrite: on Windows it fails without an error when the path has non-ASCII characters.
    ok, data = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    if not ok:
        raise RuntimeError(f"Failed to encode image: {path}")
    path.write_bytes(data.tobytes())
    return path


def save_yolo_labels(labels_dir: Path, basename: str, detections: Sequence[Dict[str, Any]], names_map: Dict[int, str]) -> Path:
    path = labels_dir / f"{basename}.txt"
    lines: List[str] = []
    for d in detections:
        if not d.get("matched", True):
            continue
        cls_id = int(d.get("class_id", -1))
        # Ensure class id is within names_map; keep as-is but only write valid rows.
        if cls_id < 0:
            # try reverse lookup
            name = str(d.get("class_name", ""))
            rev = {v: k for k, v in names_map.items()}
            if name in rev:
                cls_id = int(rev[name])
            else:
                continue
        x, y, w, h = d.get("yolo_norm", [0, 0, 0, 0])
        # clamp
        x = min(1.0, max(0.0, float(x)))
        y = min(1.0, max(0.0, float(y)))
        w = min(1.0, max(0.0, float(w)))
        h = min(1.0, max(0.0, float(h)))
        if w <= 0 or h <= 0:
            continue
        lines.append(f"{cls_id} {x:.6f} {y:.6f} {w:.6f} {h:.6f}")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_data_yaml(root: Path, names: Sequence[str]) -> Path:
    """Same keys as a Roboflow YOLO export. Relative paths, so the folder can be moved."""
    data = {"train": "train/images", "val": "valid/images", "test": "test/images", "nc": len(names), "names": list(names)}
    path = root / "data.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def ordered_names(names_map: Dict[int, str]) -> List[str]:
    return [names_map.get(i, f"class_{i}") for i in range(max(names_map, default=-1) + 1)]


def write_coco(root: Path, frames: Sequence[Dict[str, Any]], names_map: Dict[int, str]) -> Path:
    """COCO version of a run, written once from the entries of annotations.json."""
    images, annotations = [], []
    for image_id, frame in enumerate(frames, 1):
        images.append({"id": image_id, "file_name": frame["image"], "width": frame["width"], "height": frame["height"], "frame_index": frame["frame_index"]})
        for d in frame["detections"]:
            x1, y1, x2, y2 = d["xyxy"]
            annotations.append({"id": len(annotations) + 1, "image_id": image_id, "category_id": d["class_id"], "bbox": [x1, y1, x2 - x1, y2 - y1],
                                "area": (x2 - x1) * (y2 - y1), "iscrowd": 0, "segmentation": []})
    coco = {"info": {"description": "Frame Extractor", "date_created": datetime.now().isoformat()}, "licenses": [], "images": images,
            "annotations": annotations, "categories": [{"id": k, "name": v, "supercategory": "vehicle"} for k, v in sorted(names_map.items())]}
    path = root / "annotations.coco.json"
    path.write_text(json.dumps(coco), encoding="utf-8")
    return path


def plan_split(frames: Sequence[Dict[str, Any]], ratios: Dict[str, float], group_by: str) -> Dict[str, Any]:
    """Assign whole videos (or locations) to splits, largest first, so no video is in two splits."""
    groups: Dict[str, int] = {}
    for f in frames:
        key = str(f.get(group_by) or f["source_video"])
        groups[key] = groups.get(key, 0) + 1
    counts = {s: 0 for s in SPLITS}
    split: Dict[str, List[str]] = {s: [] for s in SPLITS}
    for key, size in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0])):
        chosen = neediest_split(ratios, counts, size)
        split[chosen].append(key)
        counts[chosen] += size
    empty = [s for s in SPLITS if ratios.get(s, 0) > 0 and not counts[s]]
    warnings = [f"No frames in {' and '.join(empty)}: a video is never divided between splits, so use more videos."] if frames and empty else []
    return {"groups": groups, "split": split, "counts": counts, "warnings": warnings, "total_accepted_frames": len(frames),
            "total_videos": len({f["source_video"] for f in frames})}


def export_dataset(root: Path, frames: Sequence[Dict[str, Any]], plan: Dict[str, Any], group_by: str, model_names: Sequence[str]) -> Path:
    """Copy reviewed frames into one Roboflow-style dataset and zip it. Returns the zip."""
    split_of = {key: s for s, keys in plan["split"].items() for key in keys}
    names = list(model_names)
    for f in frames:  # matched by name: class ids can differ between models
        for d in f["detections"]:
            if d["class_name"] not in names:
                names.append(d["class_name"])
    make_split_folders(root)
    zip_path = root.with_name(root.name + ".zip")
    with zipfile.ZipFile(zip_path, "w") as z, (root / "manifest.jsonl").open("w", encoding="utf-8") as manifest:
        for f in frames:
            source = Path(f["image_path"])
            if not source.is_file():
                plan["warnings"].append(f"Image missing, skipped: {source}")
                continue
            split = split_of[str(f.get(group_by) or f["source_video"])]
            base = f"{Path(f['source_video']).stem}_frame_{int(f['frame_number']):06d}_{f['id'][-6:]}"
            image, label = root / split / "images" / f"{base}.jpg", root / split / "labels" / f"{base}.txt"
            shutil.copy2(source, image)
            rows = [(names.index(d["class_name"]), [min(1.0, max(0.0, float(d[k]))) for k in ("x_center", "y_center", "w", "h")]) for d in f["detections"]]
            label.write_text("\n".join(f"{c} " + " ".join(f"{v:.6f}" for v in box) for c, box in rows if box[2] > 0 and box[3] > 0), encoding="utf-8")
            manifest.write(json.dumps({"image": f"{split}/images/{image.name}", "source_video": f["source_video"], "frame_number": f["frame_number"],
                                       "timestamp": f["video_timestamp_sec"], "location_group": f["location_group"], "capture_trigger": f["capture_trigger"],
                                       "model_file": f["model_file"], "review_status": f["review_status"]}, ensure_ascii=False) + "\n")
            z.write(image, image.relative_to(root))  # JPEGs do not compress further
            z.write(label, label.relative_to(root), zipfile.ZIP_DEFLATED)
        z.write(write_data_yaml(root, names), "data.yaml")
    return zip_path
