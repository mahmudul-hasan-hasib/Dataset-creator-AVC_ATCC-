"""API behaviour with real files but no model: extraction itself is stubbed."""
import io
import json
import time
import zipfile

import cv2
import numpy as np
import pytest
import yaml

from app import main
from app.core import db
from app.core.config import INPUT_DIR, OUTPUT_DIR, ensure_dirs


@pytest.fixture
def client(monkeypatch, tmp_path, signed_in):
    model = tmp_path / "m.pt"
    model.write_bytes(b"x")
    monkeypatch.setattr(main, "discover_model_path", lambda *_: (model, "test"))
    monkeypatch.setattr(main, "_hardware_info", lambda: {"cuda_available": True})
    monkeypatch.setattr(main.job_queue, "wake", lambda: None)  # jobs stay queued
    ensure_dirs()
    for table in ("jobs", "video_queue", "frames", "detections"):
        db.execute(f"DELETE FROM {table}")
    return signed_in()


def clip(folder, name="cam.avi"):
    folder.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(folder / name), cv2.VideoWriter_fourcc(*"MJPG"), 25, (64, 48))
    for _ in range(5):
        out.write(np.zeros((48, 64, 3), np.uint8))
    out.release()
    return folder / name


def test_input_folder_is_listed_with_subfolders_and_can_be_changed(client, tmp_path):
    video = clip(tmp_path / "cams" / "north")
    r = client.post("/api/config", json={"input_root": str(tmp_path / "cams")})
    assert r.json()["folders"]["input"] == str(tmp_path / "cams")
    assert [v["path"] for v in client.get("/api/videos").json()["videos"]] == [str(video)]
    assert client.post("/api/config", json={"input_root": str(tmp_path / "missing")}).status_code == 422
    assert client.post("/api/config", json={"input_root": ""}).json()["folders"]["input"] == str(INPUT_DIR)


def test_upload_goes_to_the_input_folder_and_never_overwrites(client, tmp_path):
    data = clip(tmp_path).read_bytes()
    paths = [client.post("/api/video/upload", files={"file": ("up.avi", io.BytesIO(data))}).json()["video_path"] for _ in range(2)]
    assert paths == [str(INPUT_DIR / "up.avi"), str(INPUT_DIR / "up_2.avi")]
    assert client.post("/api/video/upload", files={"file": ("bad.avi", io.BytesIO(b"junk"))}).status_code == 400
    assert not list(INPUT_DIR.glob("bad*"))


def test_play_continues_the_last_job_and_never_repeats_a_finished_one(client, tmp_path):
    body = {"project": "AVC", "video_path": str(clip(tmp_path)), "auto": True}
    play = lambda: client.post("/api/jobs/start", json=body).json()
    first = play()
    assert first["created"] and first["job"]["status"] == "queued"
    for status, expected in [("running", "running"), ("paused", "queued"), ("completed", "completed"), ("cancelled", "cancelled")]:
        db.update_row("jobs", first["job_id"], status=status)
        again = play()
        assert (again["created"], again["job_id"], again["job"]["status"]) == (False, first["job_id"], expected)
    assert client.post("/api/jobs/start", json={**body, "auto": False}).json()["created"]  # the Start button still repeats


def test_play_starts_afresh_after_a_job_that_failed_with_nothing_saved(client, tmp_path):
    body = {"project": "AVC", "video_path": str(clip(tmp_path)), "auto": True}
    first = client.post("/api/jobs/start", json=body).json()
    db.update_row("jobs", first["job_id"], status="failed")
    second = client.post("/api/jobs/start", json=body).json()
    assert second["created"] and second["job_id"] != first["job_id"]


def add_frames(tmp_path, videos, per_video=4, status="accepted"):
    for v in videos:
        for n in range(per_video):
            image = tmp_path / f"{v}_{n}.jpg"
            image.write_bytes(b"jpg")
            db.insert_frame({"id": f"{v}_{n}_{status}", "project": "AVC", "source_video": f"{v}.mkv", "frame_number": n, "image_path": str(image),
                             "review_status": status, "width": 100, "height": 100, "created_at": time.time()},
                            [{"class_id": 7, "class_name": "Jeep", "conf": 0.9, "xyxy": [0, 0, 50, 50], "yolo_norm": [0.25, 0.25, 0.5, 0.5]}])


def test_export_is_a_roboflow_dataset_without_leaks(client, tmp_path):
    add_frames(tmp_path, ["a", "b", "c", "d"])
    add_frames(tmp_path, ["r"], status="rejected")
    body = {"project": "AVC", "split_ratio": [0.5, 0.25, 0.25]}
    r = client.post("/api/export/roboflow", json=body).json()
    assert r["preview"]["counts"] == {"train": 8, "valid": 4, "test": 4} and not r["preview"]["warnings"]
    z = zipfile.ZipFile(io.BytesIO(client.get(r["download_url"]).content))
    names = z.namelist()
    data = yaml.safe_load(z.read("data.yaml"))
    assert (data["names"], data["nc"], data["train"], data["val"]) == (["Jeep"], 1, "train/images", "valid/images")
    where = {}
    for n in names:
        if n.endswith(".jpg"):
            where.setdefault(n.split("/")[-1][0], set()).add(n.split("/")[0])
            assert z.read(n.replace("images", "labels").replace(".jpg", ".txt")) == b"0 0.250000 0.250000 0.500000 0.500000"
    assert set(where) == set("abcd") and all(len(s) == 1 for s in where.values())
    [entry] = client.get("/api/datasets?project=AVC").json()["datasets"]
    assert entry["images_count"] == 16 and client.get(entry["download_path"]).status_code == 200


def test_export_problems_are_reported(client, tmp_path):
    assert client.post("/api/export/roboflow", json={"project": "AVC"}).status_code == 400
    assert client.post("/api/export/preview", json={"split_ratio": [1, 2]}).status_code == 422
    assert client.get("/api/export/download?project=AVC&name=..%2F..%2Fconfig.json").status_code == 404
    add_frames(tmp_path, ["only"])
    assert "never divided" in client.post("/api/export/preview", json={}).json()["warnings"][0]
