"""Job lifecycle with a stub detector. No GPU or model needed."""
import json
import threading

import cv2
import numpy as np
import pytest

from app import tasks
from app.core import db, job_store
from app.core.config import DEFAULT_CONFIG


class StubModel:
    loaded = True
    model_name, model_hash, device, device_label = "stub.pt", "abc", "cpu", "CPU"
    names = {0: "CAR", 1: "MICROBUS"}

    def __init__(self, path):
        self.model_path = path
        self.on_detect = lambda n: None
        self.calls = 0

    def detect(self, frame, conf):
        self.calls += 1
        self.on_detect(self.calls)
        return [{"class_id": 0, "class_name": "CAR", "conf": 0.9, "xyxy": [1, 1, 9, 9], "yolo_norm": [0.1, 0.1, 0.1, 0.1]}]


@pytest.fixture
def make(tmp_path, monkeypatch):
    video = tmp_path / "clip.avi"
    out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 25, (320, 240))
    rng = np.random.default_rng(0)
    for _ in range(60):  # smooth random blobs, so every frame has a distinct hash
        small = rng.integers(0, 255, (6, 8, 3), np.uint8)
        out.write(cv2.resize(small, (320, 240), interpolation=cv2.INTER_NEAREST))
    out.release()
    model = StubModel((tmp_path / "stub.pt").resolve())
    monkeypatch.setattr(tasks, "get_model", lambda path, cfg: model)
    counter = iter(range(1000))

    def build(**cfg):
        job_id = f"{tmp_path.name}-{next(counter)}"
        (tmp_path / "out").mkdir(exist_ok=True)
        config = {**DEFAULT_CONFIG, "frame_step": 5, "cooldown_gap": 0, "output_root": str(tmp_path / "out"), "model_path": str(model.model_path), **cfg}
        db.upsert_job({"id": job_id, "type": "single_video", "status": "running", "project": "AVC", "config_json": json.dumps(config), "created_at": 1.0, "updated_at": 1.0})
        db.upsert_queue_item({"id": f"q-{job_id}", "job_id": job_id, "video_path": str(video), "video_name": video.name, "status": "queued", "last_processed_frame_idx": -1, "created_at": 1.0, "start_frame": config.get("start_frame", 0)})
        return job_id

    build.model, build.video = model, video
    build.runs = lambda: sorted((tmp_path / "out").glob("clip_*"))
    return build


def run(job_id):
    return tasks.JobRunner(job_id, threading.Event()).run()


def files(root, kind):
    return {p.stem: p for p in root.glob(f"*/{kind}/*")}


def test_full_run_writes_image_label_and_metadata(make):
    job_id = make()
    assert run(job_id) == "completed"
    job = job_store.public_job(db.get_job_db(job_id))
    assert (job["scanned_frames"], job["saved_frames"], job["progress"]) == (12, 12, 100.0)
    assert job["detections_found"] == 12
    [root] = make.runs()
    assert job["output_dir"] == str(root)
    assert sorted(p.name for p in root.iterdir()) == ["annotations.json", "data.yaml", "test", "train", "valid"]
    assert set(files(root, "images")) == set(files(root, "labels")) == {f"frame_{i:06d}" for i in range(0, 60, 5)}
    assert files(root, "labels")["frame_000005"].read_text().startswith("0 0.1")
    notes = json.loads((root / "annotations.json").read_text())
    assert notes["model_hash_sha256"] == "abc" and notes["settings"]["frame_step"] == 5
    entry = notes["frames"][1]
    assert (entry["frame_index"], entry["timestamp"], entry["source_video"], entry["model_name"]) == (5, 0.2, "clip.avi", "stub.pt")
    assert entry["detections"] == [{"tracker_id": 1, "class_id": 0, "class_name": "CAR", "confidence": 0.9, "xyxy": [1, 1, 9, 9]}]


def test_saved_image_is_the_untouched_video_frame(make):
    run(make())
    cap = cv2.VideoCapture(str(make.video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 10)
    raw = cap.read()[1]
    expected = cv2.imencode(".jpg", raw, [int(cv2.IMWRITE_JPEG_QUALITY), 95])[1].tobytes()
    assert files(make.runs()[0], "images")["frame_000010"].read_bytes() == expected


def test_non_ascii_output_folder(make, tmp_path):
    out = tmp_path / "\u09ab\u09cd\u09b0\u09c7\u09ae"
    out.mkdir()
    run(make(output_root=str(out)))
    assert len(list(out.glob("clip_*/*/images/*.jpg"))) == 12


def test_nothing_saved_is_explained(make):
    job_id = make(blur_threshold=1e9)
    run(job_id)
    assert any("No frames were saved" in m and "Lower Blur threshold" in m for m in (x["message"] for x in job_store.get_logs(job_id)))
    assert json.loads((make.runs()[0] / "annotations.json").read_text())["frames"] == []


def test_skip_reasons_are_counted_and_persisted(make):
    job_id = make(cooldown_gap=30)
    run(job_id)
    job = job_store.public_job(db.get_job_db(job_id))
    assert job["saved_frames"] == 2 and job["skip_counts"] == {"cooldown": 10}


def test_start_frame_and_caps(make):
    job_id = make(start_frame=30, per_class_caps={"Car": 2})
    run(job_id)
    job = job_store.public_job(db.get_job_db(job_id))
    assert (job["scanned_frames"], job["saved_frames"], job["skip_counts"]) == (6, 2, {"class_cap": 4})


@pytest.mark.parametrize("action, status", [("pause", "paused"), ("stop", "cancelled")])
def test_interrupt_then_resume_keeps_counts_and_repeats_no_frame(make, monkeypatch, action, status):
    monkeypatch.setattr(tasks, "CONTROL_INTERVAL", 0)
    job_id = make()
    make.model.on_detect = lambda n: n == 4 and job_store.request_action(job_id, action)
    assert run(job_id) == status
    assert db.get_job_db(job_id)["saved_frames"] == 4
    db.update_row("jobs", job_id, status="running", requested_action=None)
    assert run(job_id) == "completed"
    numbers = [x["frame_number"] for x in db.fetchall("SELECT frame_number FROM frames WHERE queue_item_id=? ORDER BY frame_number", (f"q-{job_id}",))]
    assert numbers == list(range(0, 60, 5))
    job = db.get_job_db(job_id)
    assert (job["scanned_frames"], job["saved_frames"]) == (12, 12)
    [root] = make.runs()  # resuming continues in the same folder
    assert [x["frame_index"] for x in json.loads((root / "annotations.json").read_text())["frames"]] == numbers


def test_resume_after_crash_between_save_and_checkpoint(make):
    job_id = make()

    def crash(n):
        if n == 4:
            raise KeyboardInterrupt

    make.model.on_detect = crash
    with pytest.raises(KeyboardInterrupt):
        run(job_id)
    db.update_row("video_queue", f"q-{job_id}", last_processed_frame_idx=5)  # pretend the last checkpoint was lost
    make.model.on_detect = lambda n: None
    run(job_id)
    numbers = [x["frame_number"] for x in db.fetchall("SELECT frame_number FROM frames WHERE queue_item_id=?", (f"q-{job_id}",))]
    assert sorted(numbers) == list(range(0, 60, 5))


def test_config_change_applies_to_running_job_only_when_requested(make, monkeypatch):
    monkeypatch.setattr(tasks, "CONTROL_INTERVAL", 0)
    job_id = make()

    def change(n):
        if n == 3:
            cfg = db.get_job_db(job_id)["config"]
            db.update_row("jobs", job_id, config_json=json.dumps({**cfg, "blur_threshold": 10000}))

    make.model.on_detect = change
    run(job_id)
    job = job_store.public_job(db.get_job_db(job_id))
    assert job["saved_frames"] == 3 and job["skip_counts"] == {"blur": 9}


def test_state_rules(make):
    job_id = make()
    db.update_row("jobs", job_id, status="queued")
    assert job_store.request_action(job_id, "pause")["status"] == "paused"
    with pytest.raises(ValueError):
        job_store.request_action(job_id, "pause")
    assert job_store.request_action(job_id, "stop")["status"] == "cancelled"
    with pytest.raises(ValueError):
        job_store.request_action(job_id, "stop")


@pytest.mark.parametrize("requested, status", [(None, "paused"), ("stop", "cancelled")])
def test_job_cut_off_by_a_crash_is_recovered_at_startup(make, requested, status):
    job_id = make()
    db.update_row("jobs", job_id, requested_action=requested)
    job_store.recover_jobs()
    assert job_store.get_job(job_id)["status"] == status


def test_shutdown_pauses_the_job_at_its_checkpoint(make, monkeypatch):
    monkeypatch.setattr(tasks, "CONTROL_INTERVAL", 0)
    job_id, stopping = make(), threading.Event()
    db.update_row("jobs", job_id, status="queued")
    make.model.on_detect = lambda n: n == 3 and stopping.set()
    assert tasks.run_job(job_id, stopping) == "paused"
    job = job_store.get_job(job_id)
    assert (job["status"], job["saved_frames"]) == ("paused", 3)


def test_coco_is_written_once_and_matches_the_images(make):
    run(make(export_coco=True))
    [root] = make.runs()
    coco = json.loads((root / "annotations.coco.json").read_text())
    assert len(coco["images"]) == len(coco["annotations"]) == 12
    assert all((root / i["file_name"]).is_file() for i in coco["images"])


def test_wrong_class_selection_fails_clearly(make):
    with pytest.raises(RuntimeError, match="None of the selected classes"):
        run(make(selected_classes=["Tractor"]))


def test_memory_failure_fails_the_job_readably_and_drops_the_model(make, monkeypatch):
    job_id = make()
    db.update_row("jobs", job_id, status="queued")
    monkeypatch.setattr(tasks.yolo_service, "model", object())

    def broken(_):
        raise RuntimeError("bad allocation")

    make.model.on_detect = broken
    assert tasks.run_job(job_id, threading.Event()) == "failed"
    assert "memory is full" in job_store.get_job(job_id)["error"]
    assert tasks.yolo_service.model is None
