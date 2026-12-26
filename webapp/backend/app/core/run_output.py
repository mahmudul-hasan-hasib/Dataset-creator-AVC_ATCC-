"""Output folder of one extraction run, laid out like a Roboflow YOLO export.

    <video name>_<YYYYMMDD_HHMMSS>/
        train/images/frame_000123.jpg   the untouched video frame
        train/labels/frame_000123.txt   class_id x_center y_center width height (normalised)
        valid/...  test/...             the same
        data.yaml                       class names and split folders
        annotations.json                run details plus one entry per saved frame

The split is chosen per block of SPLIT_BLOCK_SEC seconds of video, not per frame, so that
nearly identical neighbouring frames do not end up in both train and valid.

annotations.json is valid JSON after every save. Each frame is one line, appended in
place, so long runs do not rewrite the file and a damaged tail loses at most one frame.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

SPLITS = ("train", "valid", "test")
SPLIT_BLOCK_SEC = 10
_TAIL = b"\n  ]\n}\n"
_INDENT = "    "


def make_split_folders(root: Path) -> None:
    for split in SPLITS:
        for kind in ("images", "labels"):
            os.makedirs(root / split / kind, exist_ok=True)


def neediest_split(ratios: Dict[str, float], counts: Dict[str, int], adding: int = 1) -> str:
    """The split furthest below its share once ``adding`` more frames are placed."""
    share = sum(ratios.values()) or 1.0
    total = sum(counts.get(s, 0) for s in SPLITS) + adding
    allowed = [s for s in SPLITS if ratios.get(s, 0) > 0] or ["train"]
    return max(allowed, key=lambda s: ratios.get(s, 0) / share * total - counts.get(s, 0))


def create_run_dir(base: Path, video_path: Path) -> Path:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", video_path.stem)[:100].strip(" .") or "video"
    name = f"{name}_{datetime.now():%Y%m%d_%H%M%S}"
    os.makedirs(base, exist_ok=True)
    root, n = base / name, 2
    while True:
        try:
            root.mkdir()
            return root
        except FileExistsError:  # same video name in the same second
            root, n = base / f"{name}_{n}", n + 1


class RunOutput:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.annotations = root / "annotations.json"
        make_split_folders(root)
        frames = self.read_frames()
        self.known: Dict[int, str] = {f["frame_index"]: f.get("split", "train") for f in frames}
        self.counts = Counter(self.known.values())
        self.last_block: Tuple[int, str] | None = None
        if frames:
            self.last_block = (self._block(frames[-1].get("timestamp", 0)), frames[-1].get("split", "train"))
        self.max_tracker_id = max((d.get("tracker_id") or 0 for f in frames for d in f["detections"]), default=0)

    @staticmethod
    def _block(timestamp: float) -> int:
        return int(timestamp // SPLIT_BLOCK_SEC)

    def split_for(self, index: int, timestamp: float, ratios: Dict[str, float]) -> str:
        if index in self.known:  # processed again after a crash: overwrite the same files
            return self.known[index]
        block = self._block(timestamp)
        if self.last_block is None or self.last_block[0] != block:
            self.last_block = (block, neediest_split(ratios, self.counts))
        return self.last_block[1]

    def read_frames(self) -> List[Dict[str, Any]]:
        if not self.annotations.exists():
            return []
        text = self.annotations.read_text(encoding="utf-8", errors="replace")
        try:
            return json.loads(text)["frames"]
        except (ValueError, KeyError):
            frames = []
            for line in text.splitlines():
                if line.startswith(_INDENT + '{"frame_index"'):
                    try:
                        frames.append(json.loads(line.rstrip().rstrip(",")))
                    except ValueError:
                        pass  # the line that was being written when the server died
            return frames

    def write_header(self, header: Dict[str, Any], frames: List[Dict[str, Any]] | None = None) -> None:
        """Write the run details (at the start and when settings change), keeping the frames."""
        self.header = header
        frames = self.read_frames() if frames is None else frames
        body = json.dumps(header, indent=2, ensure_ascii=False)[:-2] + ',\n  "frames": ['
        body += ",".join("\n" + _INDENT + json.dumps(f, ensure_ascii=False) for f in frames)
        data = body.encode("utf-8") + _TAIL
        temporary = self.annotations.with_suffix(".tmp")
        temporary.write_bytes(data)
        try:
            os.replace(temporary, self.annotations)
        except PermissionError:  # open in another program on Windows
            self.annotations.write_bytes(data)
            temporary.unlink(missing_ok=True)

    def add_frame(self, entry: Dict[str, Any]) -> None:
        index = entry["frame_index"]
        if index in self.known:  # saved just before a crash and processed again
            self.write_header(self.header, [f for f in self.read_frames() if f["frame_index"] != index] + [entry])
            return
        line = ("," if self.known else "") + "\n" + _INDENT + json.dumps(entry, ensure_ascii=False)
        with self.annotations.open("r+b") as f:
            f.seek(-len(_TAIL), os.SEEK_END)
            f.write(line.encode("utf-8") + _TAIL)
        split = entry.get("split", "train")
        self.known[index] = split
        self.counts[split] += 1
