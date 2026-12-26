"""Passwords, sign-in sessions and the brake on password guessing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from .db import Database, new_id, now

COOKIE = "synopsis_session"
MIN_PASSWORD = 10
_N, _R, _P = 2**15, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26)
    return "$".join(["scrypt", base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


def check_password(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    found = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=_N, r=_R, p=_P, maxmem=2**26)
    return hmac.compare_digest(found, base64.b64decode(digest))


# Checked when the login does not exist, so that both cases take the same time.
_DECOY = hash_password(secrets.token_hex(16))


def password_problem(password: str, login: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다."
    if login.lower() in password.lower() or len(set(password)) < 5:
        return "아이디가 들어 있거나 너무 단순한 비밀번호입니다. 다른 비밀번호를 쓰세요."
    return None


class Brake:
    """After 5 wrong passwords for a login, or 20 from an address that many people may share, wait longer and longer."""

    FREE, FREE_THERE = 5, 20
    MAX_WAIT = 15 * 60
    FORGET = 3600  # one is forgotten in this time: a mistype now and then must not add up for ever

    def __init__(self) -> None:
        self._fails: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def _count(self, key: str) -> int:
        count, last = self._fails.get(key, (0, 0.0))
        return max(0, count - int((time.monotonic() - last) / self.FORGET))

    def _left(self, key: str) -> float:
        over = self._count(key) - (self.FREE_THERE if key.startswith("ip:") else self.FREE)
        if over < 0:
            return 0.0
        return self._fails[key][1] + min(self.MAX_WAIT, 30 * 2 ** min(over, 10)) - time.monotonic()

    def attempt(self, *keys: str) -> int:
        """Seconds to wait, or 0: go on. It counts as failed until it is taken back, or many at once would all pass."""
        with self._lock:
            wait = max(0, int(max(map(self._left, keys)) + 0.999))
            if not wait:
                if len(self._fails) > 10_000:
                    self._fails.clear()
                for key in keys:
                    self._fails[key] = (self._count(key) + 1, time.monotonic())
            return wait

    def take_back(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._less(key, 1)

    def _less(self, key: str, times: int) -> None:
        if self._count(key) > times:
            count, last = self._fails[key]
            self._fails[key] = (count - times, last)
        else:
            self._fails.pop(key, None)

    def passed(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)

    @staticmethod
    def sign_in(login: str, address: str) -> tuple[str, str, str]:
        login = login.lower()[:40]
        return f"login:{login}", f"ip:{address}", f"{login}@{address}"

    def signed_in(self, login: str, address: str) -> None:
        """Takes back this person's own mistypes. What this address tried on others still counts: otherwise
        anyone with an account could go on guessing for ever by signing in now and then."""
        own, there, mine = self.sign_in(login, address)
        with self._lock:
            self._less(there, self._count(mine))
            self._fails.pop(own, None)
            self._fails.pop(mine, None)


def create_user(db: Database, login: str, name: str, password: str, role: str, must_change: bool) -> str:
    user_id = new_id()
    db.run(
        "INSERT INTO users (id, login, name, role, password, must_change, created_at) VALUES (?,?,?,?,?,?,?)",
        user_id,
        login,
        name,
        role,
        hash_password(password),
        int(must_change),
        now(),
    )
    return user_id


def sign_in(db: Database, login: str, password: str) -> dict[str, Any] | None:
    """With a password that is kept here. Company accounts have theirs in the directory."""
    user = db.one("SELECT * FROM users WHERE login = ? AND active = 1 AND directory = ''", login)
    if not check_password(password, user["password"] if user else _DECOY) or not user:
        return None
    return user


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Database, user_id: str, kept: str = "") -> str:
    token = secrets.token_urlsafe(32)
    db.run(
        "INSERT INTO sessions (token, user_id, created_at, seen_at, pass) VALUES (?,?,?,?,?)",
        _token_hash(token),
        user_id,
        now(),
        now(),
        kept,
    )
    return token


def session_user(db: Database, token: str | None, hours: float) -> dict[str, Any] | None:
    """The signed-in user. A session ends after `hours` without use."""
    if not token:
        return None
    row = db.one(
        "SELECT u.id, u.login, u.name, u.role, u.must_change, u.directory != '' AS company, s.seen_at FROM sessions s"
        " JOIN users u ON u.id = s.user_id WHERE s.token = ? AND u.active = 1",
        _token_hash(token),
    )
    if not row or now() - row["seen_at"] > hours * 3600:
        return None
    if now() - row.pop("seen_at") > 60:
        db.run("UPDATE sessions SET seen_at = ? WHERE token = ?", now(), _token_hash(token))
    return row


def session_pass(db: Database, token: str) -> str:
    return db.value("SELECT pass FROM sessions WHERE token = ?", _token_hash(token)) or ""


def end_session(db: Database, token: str) -> None:
    db.run("DELETE FROM sessions WHERE token = ?", _token_hash(token))


def end_sessions(db: Database, user_id: str, keep: str | None = None) -> None:
    db.run("DELETE FROM sessions WHERE user_id = ? AND token != ?", user_id, _token_hash(keep) if keep else "")
