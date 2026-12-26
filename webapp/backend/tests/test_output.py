import json

from app.core.run_output import RunOutput, create_run_dir, neediest_split
from app.core.tracking import IouTracker


def det(x, class_id=0):
    return {"class_id": class_id, "xyxy": [x, 0, x + 100, 100]}


def test_tracker_keeps_ids_through_motion_and_a_missed_frame():
    tracker = IouTracker(25)
    seen = []
    for step in range(8):
        found = [det(step * 60), det(2000 - step * 60)] if step != 4 else [det(2000 - step * 60)]
        tracker.update(step * 5, found)
        seen.append([d["tracker_id"] for d in found])
    assert seen == [[1, 2]] * 4 + [[2]] + [[1, 2]] * 3
    late = [det(8 * 60)]
    tracker.update(500, late)
    assert late[0]["tracker_id"] == 3


def test_annotations_survive_a_torn_write_and_replace_a_repeated_frame(tmp_path):
    out = RunOutput(tmp_path)
    out.write_header({"model_name": "m"})
    for i in (0, 5, 10):
        out.add_frame({"frame_index": i, "detections": [{"tracker_id": i + 1}]})
        assert len(json.loads(out.annotations.read_text())["frames"]) == i // 5 + 1
    out.annotations.write_bytes(out.annotations.read_bytes()[:-25])
    again = RunOutput(tmp_path)
    again.write_header({"model_name": "m2"})
    again.add_frame({"frame_index": 5, "detections": []})
    again.add_frame({"frame_index": 15, "detections": []})
    data = json.loads(out.annotations.read_text())
    assert data["model_name"] == "m2" and [f["frame_index"] for f in data["frames"]] == [0, 5, 15]


def test_run_folders_never_collide(tmp_path):
    video = tmp_path / "a b?.mp4"
    assert create_run_dir(tmp_path / "o", video) != create_run_dir(tmp_path / "o", video)


RATIOS = {"train": 0.7, "valid": 0.2, "test": 0.1}


def test_split_follows_ratios_keeps_blocks_together_and_survives_a_restart(tmp_path):
    out = RunOutput(tmp_path)
    out.write_header({})
    for i in range(1000):  # one frame per second
        if i % 137 == 0:
            out = RunOutput(tmp_path)
            out.header = {}
        out.add_frame({"frame_index": i, "timestamp": float(i), "split": out.split_for(i, float(i), RATIOS), "detections": []})
    splits = [f["split"] for f in out.read_frames()]
    assert all(len(set(splits[b:b + 10])) == 1 for b in range(0, 1000, 10))
    assert [splits.count(s) for s in RATIOS] == [700, 200, 100]


def test_split_with_zero_share_is_never_used():
    assert {neediest_split({"train": 1, "valid": 0, "test": 0}, {"train": n}) for n in range(50)} == {"train"}
