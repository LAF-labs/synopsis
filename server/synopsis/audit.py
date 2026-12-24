"""The access log: who opened, played, changed, exported or deleted what.

Each line carries the hash of the line before it, so a line that was changed or removed later
breaks the chain and shows up in `verify`.
"""

from __future__ import annotations

import hashlib
from typing import Any

from .db import Database, dumps, now

ACTIONS = {
    "login": "로그인",
    "login_failed": "로그인 실패",
    "logout": "로그아웃",
    "password": "비밀번호 변경",
    "record_new": "기록 시작",
    "record_open": "기록 열람",
    "record_play": "음성 재생",
    "record_edit": "기록 수정",
    "record_export": "내보내기",
    "record_copy": "복사",
    "record_send": "다른 프로그램으로 보냄",
    "record_taken": "다른 프로그램이 가져감",
    "record_share": "공유 변경",
    "folder_share": "폴더 공유 변경",
    "record_ask": "기록에 묻기",
    "ask_many": "여러 기록에 묻기",
    "record_trash": "휴지통으로 이동",
    "record_restore": "휴지통에서 복원",
    "record_delete": "완전 삭제",
    "audio_delete": "음성 삭제",
    "user_new": "사용자 추가",
    "user_edit": "사용자 변경",
    "settings": "설정 변경",
}


def _digest(prev: str, *parts: Any) -> str:
    return hashlib.sha256(dumps([prev, *parts]).encode()).hexdigest()


def log(
    db: Database, user: dict[str, Any] | None, action: str, record_id: str | None = None, detail: str = "", ip: str = ""
) -> None:
    if action not in ACTIONS:
        raise ValueError(f"Unknown action {action}")
    user_id, name = (user["id"], user["name"]) if user else (None, "시스템")
    with db.write() as con:
        row = con.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev, at = (row[0] if row else ""), now()
        con.execute(
            "INSERT INTO audit (at, user_id, user_name, action, record_id, detail, ip, prev, hash)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                at,
                user_id,
                name,
                action,
                record_id,
                detail,
                ip,
                prev,
                _digest(prev, at, user_id, name, action, record_id, detail, ip),
            ),
        )


def verify(db: Database) -> int | None:
    """The id of the first line that does not fit the chain, or None when all is well."""
    prev = ""
    for r in db.all("SELECT * FROM audit ORDER BY id"):
        fields = (r["at"], r["user_id"], r["user_name"], r["action"], r["record_id"], r["detail"], r["ip"])
        if r["prev"] != prev or r["hash"] != _digest(prev, *fields):
            return r["id"]
        prev = r["hash"]
    return None
