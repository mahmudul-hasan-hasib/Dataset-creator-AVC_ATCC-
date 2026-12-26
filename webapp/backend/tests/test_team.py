"""Accounts, who may do what, and sharing review work."""
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.api import team
from app.core import accounts, db, review_tasks

PASSWORD = "a long password"


@pytest.fixture(autouse=True)
def empty():
    for table in ("users", "sessions", "review_tasks", "frames", "detections"):
        db.execute(f"DELETE FROM {table}")
    accounts._failures.clear()


@pytest.fixture
def frames(tmp_path):
    for n in range(10):
        image = tmp_path / f"f{n}.jpg"
        image.write_bytes(b"jpg")
        db.insert_frame({"id": f"f{n}", "project": "AVC", "source_video": "a.mkv" if n < 6 else "b.mkv", "frame_number": n, "image_path": str(image), "label_path": str(tmp_path / f"f{n}.txt"),
                         "review_status": "pending_review", "width": 100, "height": 100, "created_at": time.time()},
                        [{"class_id": 2, "class_name": "Car", "conf": 0.9, "xyxy": [0, 0, 50, 50], "yolo_norm": [0.25, 0.25, 0.5, 0.5]}])


def visitor(host="127.0.0.1"):
    return TestClient(main.app, client=(host, 5000), base_url="http://127.0.0.1:8000")


def share(admin, people, **extra):
    return admin.post("/api/tasks", json={"project": "AVC", "title": "T", "assignees": [p.user["id"] for p in people], **extra})


def test_first_admin_is_created_once_and_only_on_this_computer():
    body = {"username": "Boss", "name": "Boss", "password": PASSWORD}
    setup = lambda client, **headers: client.post("/api/auth/setup", json=body, headers=headers).status_code
    assert setup(visitor("192.168.1.9")) == 403
    # through the page's server, which is on this computer but serves the whole network
    assert setup(visitor(), **{"X-Forwarded-Host": "localhost:3000"}) == 403
    assert setup(visitor(), Host="evil.example:8000") == 403
    here = visitor()
    assert here.get("/api/auth/status").json()["setup_needed"]
    assert setup(here) == 200
    assert here.get("/api/users").status_code == 401  # still has to sign in
    assert here.post("/api/auth/login", json=body).json()["user"]["role"] == "admin"
    assert here.get("/api/users").status_code == 200
    assert visitor().post("/api/auth/setup", json={**body, "username": "second"}).status_code == 422
    assert PASSWORD not in str(db.fetchall("SELECT * FROM users"))


def test_every_endpoint_needs_an_account_and_reviewers_get_only_theirs(signed_in):
    """Walks all routes, so a new endpoint cannot be left open by accident."""
    reviewer, nobody = signed_in("reviewer"), visitor()
    open_to_reviewers = set()
    for path, operations in main.app.openapi()["paths"].items():
        url = path.replace("{frame_id}", "x").replace("{job_id}", "x").replace("{task_id}", "x").replace("{user_id}", "x")
        for method in operations:
            if path in team.PUBLIC:
                continue
            assert nobody.request(method, url, json={}).status_code == 401, (method, path)
            if reviewer.request(method, url, json={}).status_code != 403:
                open_to_reviewers.add((method, path))
    assert open_to_reviewers == {
        ("post", "/api/auth/password"), ("get", "/api/tasks"), ("get", "/api/classes"), ("get", "/api/frames"), ("get", "/api/frames/{frame_id}"),
        ("get", "/api/frames/{frame_id}/image"), ("post", "/api/frames/{frame_id}/review"), ("post", "/api/frames/{frame_id}/annotations"),
    } | {("get", "/api/frames/stats")}  # matches the pattern of one frame; only totals


def test_new_person_must_choose_a_password(signed_in):
    admin = signed_in()
    created = admin.post("/api/users", json={"username": "rina", "name": "Rina", "role": "reviewer", "password": "temporary1"}).json()["user"]
    rina = visitor()
    assert rina.post("/api/auth/login", json={"username": "RINA", "password": "temporary1"}).json()["user"]["must_change_password"]
    assert rina.get("/api/frames").status_code == 403
    assert rina.post("/api/auth/password", json={"current": "wrong", "new": PASSWORD}).status_code == 422
    assert rina.post("/api/auth/password", json={"current": "temporary1", "new": PASSWORD}).status_code == 200
    assert rina.get("/api/frames").status_code == 200
    admin.post(f"/api/users/{created['id']}", json={"active": False})
    assert rina.get("/api/frames").status_code == 401  # signed out at once
    assert visitor().post("/api/auth/login", json={"username": "rina", "password": PASSWORD}).status_code == 422


def test_password_guessing_is_slowed_and_sign_out_ends_the_session(signed_in):
    admin = signed_in()
    login = lambda: visitor().post("/api/auth/login", json={"username": admin.user["username"], "password": "wrong"}).status_code
    assert [login() for _ in range(6)] == [422] * 5 + [429]
    assert admin.post("/api/auth/logout").status_code == 200
    assert admin.get("/api/users").status_code == 401


def test_the_last_admin_cannot_be_removed(signed_in):
    admin = signed_in()
    for change in ({"active": False}, {"role": "reviewer"}):
        assert admin.post(f"/api/users/{admin.user['id']}", json=change).status_code == 422
    assert admin.get("/api/users").status_code == 200


def test_media_token_opens_media_only(signed_in):
    admin = signed_in()
    token = admin.get("/api/auth/status").json()["media_token"]
    outside = visitor()
    assert outside.get("/api/video/stream", params={"path": "missing.mp4", "t": token}).status_code == 404
    assert outside.get("/api/video/stream", params={"path": "missing.mp4", "t": "x"}).status_code == 401
    assert outside.get("/api/users", params={"t": token}).status_code == 401
    assert outside.post("/api/video/upload", files={"file": ("a.txt", b"x")}, headers={"Authorization": f"Bearer {token}"}).status_code == 400
    assert outside.post("/api/users", json={}, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_frames_are_split_and_each_person_sees_only_their_share(signed_in, frames):
    admin, a, b, c = signed_in(), signed_in("reviewer"), signed_in("reviewer"), signed_in("reviewer")
    task = share(admin, [a, b, c]).json()["task_id"]
    shares = [[f["id"] for f in p.get("/api/frames", params={"task_id": task, "assignee": "none"}).json()["frames"]] for p in (a, b, c)]
    assert [len(s) for s in shares] == [4, 3, 3] and sum(shares, []) == [f"f{n}" for n in range(10)]
    assert "image_path" not in a.get("/api/frames/f0").json()["frame"]
    for url in ("/api/frames/f0", "/api/frames/f0/image"):
        assert a.get(url).status_code == 200 and b.get(url).status_code == 404
    assert b.post("/api/frames/f0/review", json={"status": "accepted"}).status_code == 404
    a.post("/api/frames/f0/review", json={"status": "accepted"})
    [mine] = a.get("/api/tasks").json()["tasks"]
    assert [(p["accepted"], p["pending"]) for p in mine["people"]] == [(1, 3)]
    [listed] = admin.get("/api/frames", params={"status": "accepted"}).json()["frames"]
    assert listed["reviewed_by"] == a.user["id"]
    assert share(admin, [a]).status_code == 422  # nothing left to share


def test_unfinished_frames_can_be_moved_or_returned(signed_in, frames):
    admin, a, b = signed_in(), signed_in("reviewer"), signed_in("reviewer")
    task = share(admin, [a], videos=["a.mkv"], limit=4).json()["task_id"]
    a.post("/api/frames/f0/review", json={"status": "rejected"})
    move = lambda **body: admin.post(f"/api/tasks/{task}/move", json=body)
    assert move(**{"from": a.user["id"], "to": b.user["id"]}).json()["moved"] == 3
    assert len(b.get("/api/frames").json()["frames"]) == 3 and a.get("/api/frames/f1").status_code == 404
    assert move().json()["moved"] == 3  # closes the task
    assert b.get("/api/tasks").json()["tasks"] == []
    assert sum(v["frames"] for v in review_tasks.unassigned("AVC")) == 9
    admin.post(f"/api/users/{b.user['id']}", json={"active": False})
    assert share(admin, [b]).status_code == 422


def test_moved_box_updates_the_label_file(signed_in, frames, tmp_path):
    admin = signed_in()
    box = admin.get("/api/frames/f0").json()["frame"]["detections"][0]
    save = lambda **change: admin.post("/api/frames/f0/annotations", json={"detections": [{**box, **change}]})
    assert save(xyxy=[50, 50, 100, 100]).status_code == 200
    assert (tmp_path / "f0.txt").read_text() == "2 0.750000 0.750000 0.500000 0.500000"
    assert save(class_id=-1).status_code == 422
    assert admin.get("/api/classes?project=AVC").json()["classes"] == [{"id": 2, "name": "Car"}]


def test_media_tokens_stay_out_of_the_access_log(caplog):
    import logging
    caplog.set_level(logging.INFO, "uvicorn.access")
    logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/video/stream?path=a&t=secret", "1.1", 200)
    assert "secret" not in caplog.text and "path=a&t=..." in caplog.text
