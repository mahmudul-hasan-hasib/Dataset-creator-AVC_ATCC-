"""People, sign-in sessions and passwords.

The browser holds a random session token in an HttpOnly cookie; only its hash is stored.
Video, event streams and uploads go straight to this server, on another host name than the
page, where the cookie is not sent. They use a media token derived from the session token.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.core.db import execute, fetchall, fetchone, transaction

ADMIN, REVIEWER = "admin", "reviewer"
ROLES = (ADMIN, REVIEWER)
SESSION_SECONDS = 14 * 24 * 3600
MIN_PASSWORD = 8
MAX_FAILURES, LOCK_SECONDS = 5, 60
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}

_failures: Dict[str, Tuple[int, float]] = {}  # username -> (failed attempts, time of the last)
_failures_lock = threading.Lock()


class AccountError(ValueError):
    """The request cannot be done; the message is meant for the user."""


class TooManyAttempts(AccountError):
    pass


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()}"


def _matches(password: str, stored: str) -> bool:
    salt, digest = stored.split("$")
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT).hex(), digest)


_UNKNOWN_USER = hash_password(secrets.token_hex(8))  # checking it takes as long as a real one


def _check_password(password: Any) -> str:
    if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= 200:
        raise AccountError(f"The password must have at least {MIN_PASSWORD} characters")
    return password


def public(user: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": user["id"], "username": user["username"], "name": user["name"], "role": user["role"],
            "active": bool(user["active"]), "must_change_password": bool(user["must_change_password"])}


def has_users() -> bool:
    return fetchone("SELECT 1 FROM users LIMIT 1") is not None


def list_users() -> List[Dict[str, Any]]:
    return [public(u) for u in fetchall("SELECT * FROM users ORDER BY active DESC, name COLLATE NOCASE")]


def create_user(username: Any, name: Any, role: Any, password: Any, must_change: bool = True, only_first: bool = False) -> Dict[str, Any]:
    username = str(username or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._@-]{1,63}", username):
        raise AccountError("The username needs 2 to 64 letters, digits or . _ @ -")
    if role not in ROLES:
        raise AccountError("The role must be admin or reviewer")
    user = {"id": uuid.uuid4().hex[:12], "username": username, "name": str(name or "").strip()[:80] or username, "role": role,
            "password_hash": hash_password(_check_password(password)), "active": 1, "must_change_password": int(must_change), "created_at": time.time()}
    with transaction() as conn:
        if only_first and conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise AccountError("The admin account already exists. Sign in instead.")
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise AccountError(f"The username {username} is already taken")
        conn.execute(f"INSERT INTO users ({','.join(user)}) VALUES ({','.join('?' * len(user))})", list(user.values()))
    return public(user)


def update_user(user_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    """Change name, role, active or password. The last active admin cannot be locked out."""
    fields: Dict[str, Any] = {}
    if "name" in changes:
        fields["name"] = str(changes["name"] or "").strip()[:80]
        if not fields["name"]:
            raise AccountError("The name must not be empty")
    if "role" in changes:
        if changes["role"] not in ROLES:
            raise AccountError("The role must be admin or reviewer")
        fields["role"] = changes["role"]
    if "active" in changes:
        fields["active"] = int(bool(changes["active"]))
    if changes.get("password"):
        fields.update(password_hash=hash_password(_check_password(changes["password"])), must_change_password=1)
    if not fields:
        raise AccountError("Nothing to change")
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise KeyError(user_id)
        conn.execute(f"UPDATE users SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", [*fields.values(), user_id])
        if not conn.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
            raise AccountError("At least one active admin is needed")  # rolls the change back
        if "password_hash" in fields or fields.get("active") == 0:
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    return public(fetchone("SELECT * FROM users WHERE id=?", (user_id,)))


# ---- sessions ---------------------------------------------------------------

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def media_token(session_token: str) -> str:
    return hmac.new(session_token.encode(), b"media", hashlib.sha256).hexdigest()


def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    execute("DELETE FROM sessions WHERE expires_at<?", (time.time(),))
    execute("INSERT INTO sessions(token_hash, media_hash, user_id, expires_at) VALUES(?,?,?,?)",
            (_hash(token), _hash(media_token(token)), user_id, time.time() + SESSION_SECONDS))
    return token


def _session_user(column: str, token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    row = fetchone(f"SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.{column}=? AND s.expires_at>? AND u.active=1", (_hash(token), time.time()))
    return public(row) if row else None


def user_for_session(token: Optional[str]) -> Optional[Dict[str, Any]]:
    return _session_user("token_hash", token)


def user_for_media(token: Optional[str]) -> Optional[Dict[str, Any]]:
    return _session_user("media_hash", token)


def end_session(token: Optional[str]) -> None:
    if token:
        execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))


def _verify(username: str, password: str) -> Optional[Dict[str, Any]]:
    """The active user if the password is right. Slows down guessing."""
    with _failures_lock:
        count, last = _failures.get(username, (0, 0.0))
        if time.time() - last > LOCK_SECONDS:
            count = 0
        if count >= MAX_FAILURES:
            raise TooManyAttempts("Too many wrong passwords. Wait a minute and try again.")
        if len(_failures) > 10_000:
            _failures.clear()
        _failures[username] = (count + 1, time.time())  # counted before the slow check, so parallel guesses count too
    row = fetchone("SELECT * FROM users WHERE username=?", (username,))
    right = _matches(password, row["password_hash"] if row else _UNKNOWN_USER)
    if not (row and right and row["active"]):
        return None
    with _failures_lock:
        _failures.pop(username, None)
    return row


def sign_in(username: Any, password: Any) -> Tuple[Dict[str, Any], str]:
    row = _verify(str(username or "").strip().lower()[:64], str(password or "")[:200])
    if not row:
        raise AccountError("Wrong username or password")
    return public(row), create_session(row["id"])


def change_password(user: Dict[str, Any], current: Any, new: Any) -> str:
    """Returns a new session; every older one of this user ends."""
    if not _verify(user["username"], str(current or "")[:200]):
        raise AccountError("The current password is wrong")
    if _check_password(new) == current:
        raise AccountError("Choose a password that is different from the current one")
    execute("UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?", (hash_password(new), user["id"]))
    execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    return create_session(user["id"])
