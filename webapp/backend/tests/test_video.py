"""Frame numbering, preview copies and behaviour when memory is short."""
import random
import subprocess
import threading
import time

import pytest

from app import main
from app.core import memory, preview_service, video_service, yolo_service
from app.core.video_service import VideoService, ffmpeg_bin

GAP = range(40, 95)  # frames missing from the recording


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    """25 fps H.264 MKV of 200 frame times, with a hole like those of a live stream."""
    path = tmp_path_factory.mktemp("rec") / "live.mkv"
    subprocess.run([ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "color=black:size=320x240:rate=25:duration=8",
                    # the brightness is the frame number
                    "-vf", f"geq=lum=N+20:cb=128:cr=128,select='not(between(n,{GAP[0]},{GAP[-1]}))'", "-fps_mode", "passthrough",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-g", "30", str(path)], check=True)
    return path


def number_in(frame):
    return round(float(frame[100:140, 100:140].mean()) * 219 / 255 + 16) - 20  # undo the limited range


@pytest.mark.parametrize("order", ["forward", "random"])
def test_index_is_the_frame_on_screen_at_that_time_despite_gaps(recording, order):
    videos = VideoService()
    assert videos.open(recording).frame_count == 200
    wanted = list(range(0, 200, 5))
    if order == "random":
        random.Random(1).shuffle(wanted)
    for index in wanted:
        ok, frame, actual = videos.seek(index)
        assert ok and actual == (GAP[-1] + 1 if index in GAP else index)
        assert abs(number_in(frame) - actual) <= 1
    videos.close()


@pytest.mark.parametrize("encode", [False, True])
def test_preview_copy_shows_the_same_frame_numbers(recording, encode):
    deadline = time.time() + 30
    while (state := preview_service.preview_status(recording, start=True, encode=encode))["status"] in ("queued", "building"):
        assert time.time() < deadline
        time.sleep(0.05)
    assert state["status"] == "ready", state
    out = subprocess.run([ffmpeg_bin(), "-v", "error", "-i", state["stream_path"], "-map", "0:v", "-c", "copy", "-f", "framecrc", "-"], capture_output=True, text=True, check=True).stdout
    rows = [line.split(",") for line in out.splitlines() if not line.startswith("#")]
    shown = sorted(round(int(r[2]) / 90000 * 25) for r in rows)  # what the player computes
    assert shown == [n for n in range(200) if n not in GAP]


def test_unfinished_preview_copies_are_removed_at_startup():
    folder = preview_service.PREVIEW_DIR / "decode"
    folder.mkdir(parents=True, exist_ok=True)
    left, done = folder / "a.tmp.mp4", folder / "a.mp4"
    left.write_bytes(b"x"), done.write_bytes(b"x")
    preview_service.clean_up()
    assert done.exists() and not left.exists()


def test_model_load_without_memory_is_reported_and_tried_again(monkeypatch, tmp_path, signed_in):
    weights = tmp_path / "m.pt"
    weights.write_bytes(b"x")
    monkeypatch.setattr(memory, "available_mb", lambda: 600)
    monkeypatch.setattr(main, "discover_model_path", lambda *_: (weights, "test"))
    monkeypatch.setattr(main, "_hardware_info", lambda: {"cuda_available": True})
    monkeypatch.setattr(main, "_model_loading", {"project": None, "errors": {}})
    client = signed_in()

    def status():
        for _ in range(100):
            body = client.get("/api/model/status?project=AVC").json()
            if not body["loading"]:
                return body
            time.sleep(0.02)

    assert "only 0.6 GB is left" in status()["error"]
    first = main._model_loading["errors"]["AVC"]["retry_at"]
    assert client.get("/api/health").status_code == 200
    main._model_loading["errors"]["AVC"]["retry_at"] = 0
    status()
    assert main._model_loading["errors"]["AVC"]["retry_at"] >= first


def test_waiting_preview_goes_before_the_extraction():
    lock, order = yolo_service.PreviewFirstLock(), []

    def use(name, preview):
        with lock.hold(preview):
            order.append(name)

    with lock.hold(False):
        threads = [threading.Thread(target=use, args=("extraction", False)), threading.Thread(target=use, args=("preview", True))]
        for t in threads:
            t.start()
            time.sleep(0.1)
    for t in threads:
        t.join(5)
    assert order == ["preview", "extraction"]


def test_decoders_use_few_threads():
    assert video_service._CAPTURE_OPTIONS[1] <= 4
