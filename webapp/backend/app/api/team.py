"""Sign-in, accounts and review tasks, and the access rule for every other endpoint."""
from __future__ import annotations

import ipaddress
import logging
import os
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.core import accounts, review_tasks
from app.core.config import PROJECT_DEFAULTS

COOKIE = "frame_session"
PUBLIC = {"/api/health", "/api/auth/status", "/api/auth/setup", "/api/auth/login", "/api/auth/logout"}
# Everything that is not listed here is for admins. New endpoints are therefore closed to reviewers.
REVIEWER_ALLOWED = [(method, re.compile(pattern)) for method, pattern in (
    ("POST", r"/api/auth/password"),
    ("GET", r"/api/tasks"),
    ("GET", r"/api/classes"),
    ("GET", r"/api/frames"),
    ("GET", r"/api/frames/[^/]+(/image)?"),
    ("POST", r"/api/frames/[^/]+/(review|annotations)"),
)]
# Reached directly instead of through the page's own address, so without the cookie.
MEDIA = re.compile(r"/api/(video/(stream|frame\.jpg)|jobs/[^/]+/events|export/download)")
UPLOADS = {"/api/video/upload", "/api/model/upload"}


def _identify(request: Request) -> Optional[Dict[str, Any]]:
    path = request.url.path
    user = accounts.user_for_session(request.cookies.get(COOKIE))
    if not user and request.method in ("GET", "HEAD") and MEDIA.fullmatch(path):
        user = accounts.user_for_media(request.query_params.get("t"))
    if not user and path in UPLOADS:
        user = accounts.user_for_media(request.headers.get("authorization", "").removeprefix("Bearer "))
    return user


async def authorize(request: Request) -> None:
    """Runs before every endpoint."""
    path, method = request.url.path, request.method
    if path in PUBLIC:
        return
    user = await run_in_threadpool(_identify, request)
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in")
    if user["must_change_password"] and path != "/api/auth/password":
        raise HTTPException(status_code=403, detail="Choose your own password first")
    if user["role"] != accounts.ADMIN and not any(m == method and p.fullmatch(path) for m, p in REVIEWER_ALLOWED):
        raise HTTPException(status_code=403, detail="Only an admin can do this")
    request.state.user = user


class HideTokens(logging.Filter):
    """Keeps media tokens out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"([?&]t=)[^&\s]+", r"\1...", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(HideTokens())
router = APIRouter(prefix="/api")


def _start_session(request: Request, response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=accounts.SESSION_SECONDS, httponly=True, samesite="lax", path="/",
                        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")


def _signed_in(user: Dict[str, Any], token: str) -> Dict[str, Any]:
    return {"ok": True, "setup_needed": False, "user": user, "media_token": accounts.media_token(token)}


def _on_this_computer(request: Request) -> bool:
    """True only for a direct request from this computer. The page's server forwards requests
    without the visitor's address, so nothing that was forwarded can be trusted here."""
    if os.environ.get("FRAME_APP_REMOTE_SETUP") == "1":
        return True
    if any(h.startswith("x-forwarded-") or h == "forwarded" for h in request.headers):
        return False
    if request.url.hostname not in ("localhost", "127.0.0.1", "::1"):  # another site's name pointed at this computer
        return False
    try:
        return ipaddress.ip_address(request.client.host if request.client else "").is_loopback
    except ValueError:
        return False


def _bad(error: ValueError) -> HTTPException:
    return HTTPException(status_code=429 if isinstance(error, accounts.TooManyAttempts) else 422, detail=str(error))


@router.get("/auth/status")
def auth_status(request: Request) -> Dict[str, Any]:
    token = request.cookies.get(COOKIE)
    user = accounts.user_for_session(token)
    if user:
        return _signed_in(user, token)
    return {"ok": True, "setup_needed": not accounts.has_users(), "user": None, "media_token": None}


@router.post("/auth/setup")
def auth_setup(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Create the first admin, who then signs in. Only from the computer itself, or anyone on
    the network could be first."""
    if not _on_this_computer(request):
        raise HTTPException(status_code=403, detail="Create the admin account on the computer that runs the app, at http://localhost:3000")
    try:
        return {"ok": True, "user": accounts.create_user(payload.get("username"), payload.get("name"), accounts.ADMIN, payload.get("password"), must_change=False, only_first=True)}
    except accounts.AccountError as e:
        raise _bad(e)


@router.post("/auth/login")
def auth_login(request: Request, response: Response, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        user, token = accounts.sign_in(payload.get("username"), payload.get("password"))
    except accounts.AccountError as e:
        raise _bad(e)
    _start_session(request, response, token)
    return _signed_in(user, token)


@router.post("/auth/logout")
def auth_logout(request: Request, response: Response) -> Dict[str, Any]:
    accounts.end_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/password")
def auth_password(request: Request, response: Response, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        token = accounts.change_password(request.state.user, payload.get("current"), payload.get("new"))
    except accounts.AccountError as e:
        raise _bad(e)
    _start_session(request, response, token)
    return _signed_in(accounts.user_for_session(token), token)


@router.get("/users")
def get_users() -> Dict[str, Any]:
    return {"ok": True, "users": accounts.list_users()}


@router.post("/users")
def add_user(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return {"ok": True, "user": accounts.create_user(payload.get("username"), payload.get("name"), payload.get("role"), payload.get("password"))}
    except accounts.AccountError as e:
        raise _bad(e)


@router.post("/users/{user_id}")
def change_user(user_id: str, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return {"ok": True, "user": accounts.update_user(user_id, payload)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Account not found")
    except accounts.AccountError as e:
        raise _bad(e)


def _project(value: Any) -> str:
    project = str(value or "").upper()
    if project not in PROJECT_DEFAULTS:
        raise HTTPException(status_code=422, detail=f"Unknown project: {value}")
    return project


@router.get("/tasks")
def get_tasks(request: Request) -> Dict[str, Any]:
    user = request.state.user
    return {"ok": True, "tasks": review_tasks.list_tasks(None if user["role"] == accounts.ADMIN else user["id"])}


@router.get("/tasks/unassigned")
def get_unassigned(project: str) -> Dict[str, Any]:
    return {"ok": True, "videos": review_tasks.unassigned(_project(project))}


@router.post("/tasks")
def add_task(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        task_id = review_tasks.create(
            _project(payload.get("project")), str(payload.get("title") or ""), str(payload.get("note") or ""), [str(v) for v in payload.get("videos") or []],
            int(payload.get("limit") or 0), [str(a) for a in payload.get("assignees") or []], request.state.user["id"])
    except (TypeError, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"ok": True, "task_id": task_id}


@router.post("/tasks/{task_id}/move")
def move_task(task_id: str, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """``from`` empty: everyone's unfinished frames. ``to`` empty: back to unassigned."""
    try:
        return {"ok": True, "moved": review_tasks.move_pending(task_id, payload.get("from") or None, payload.get("to") or None)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Task not found")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
