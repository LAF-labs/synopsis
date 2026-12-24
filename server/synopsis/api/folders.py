"""Folders: records that belong together, such as one case or one project, and the people who share them."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from ..db import new_id, now
from ..records import LEVELS, NAMES
from .deps import Log, Me, Services, Svc, User

router = APIRouter(prefix="/folders")


class Folder(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class Member(BaseModel):
    user_id: str
    access: Literal["none", "note", "view", "edit"]


class Filing(BaseModel):
    record_id: str
    inside: bool


def reached(svc: Services, folder_id: str, user: User, need: str = "note") -> dict[str, Any]:
    """The folder, if it is the user's own or shared with them at that level."""
    folder = svc.db.one(
        "SELECT f.*, CASE WHEN f.owner_id = ? THEN 4 ELSE s.level END AS level FROM folders f"
        " LEFT JOIN folder_shares s ON s.folder_id = f.id AND s.user_id = ? WHERE f.id = ?",
        user["id"],
        user["id"],
        folder_id,
    )
    if not folder or not folder["level"]:
        raise HTTPException(404, "없는 폴더이거나 볼 권한이 없습니다.")
    if folder["level"] < LEVELS[need]:
        raise HTTPException(403, "이 폴더를 바꿀 권한이 없습니다.")
    return folder


@router.get("")
def listing(user: Me, svc: Svc) -> list[dict]:
    rows = svc.db.all(
        "SELECT f.id, f.name, f.about, f.owner_id, o.name AS owner_name,"
        " CASE WHEN f.owner_id = ? THEN 4 ELSE s.level END AS level,"
        " (SELECT count(*) FROM folder_records r JOIN records x ON x.id = r.record_id"
        "  WHERE r.folder_id = f.id AND x.deleted_at IS NULL) AS records,"
        " (SELECT count(*) FROM folder_shares m WHERE m.folder_id = f.id) AS members"
        " FROM folders f JOIN users o ON o.id = f.owner_id"
        " LEFT JOIN folder_shares s ON s.folder_id = f.id AND s.user_id = ?"
        " WHERE f.owner_id = ? OR s.level IS NOT NULL ORDER BY f.name COLLATE NOCASE",
        user["id"],
        user["id"],
        user["id"],
    )
    return [
        {k: v for k, v in r.items() if k not in ("level", "owner_id")} | {"access": NAMES[r["level"]]} for r in rows
    ]


@router.post("")
def create(body: Folder, user: Me, svc: Svc) -> dict:
    folder_id = new_id()
    svc.db.run("INSERT INTO folders VALUES (?,?,?,?,?)", folder_id, user["id"], body.name, body.about, now())
    return {"id": folder_id}


@router.put("/{folder_id}")
def change(folder_id: str, body: Folder, user: Me, svc: Svc) -> dict:
    reached(svc, folder_id, user, "own")
    svc.db.run("UPDATE folders SET name = ?, about = ? WHERE id = ?", body.name, body.about, folder_id)
    return {"ok": True}


@router.delete("/{folder_id}")
def delete(folder_id: str, user: Me, svc: Svc, log: Log) -> dict:
    """The records stay with their owners. Whoever saw them only through the folder no longer does."""
    folder = reached(svc, folder_id, user, "own")
    svc.db.run("DELETE FROM folders WHERE id = ?", folder_id)
    log(user, "folder_share", None, f"{folder['name']}: 폴더 없앰")
    return {"ok": True}


@router.get("/{folder_id}/members")
def members(folder_id: str, user: Me, svc: Svc) -> list[dict]:
    reached(svc, folder_id, user, "own")
    rows = svc.db.all(
        "SELECT u.id, u.name, u.login, s.level FROM folder_shares s JOIN users u ON u.id = s.user_id"
        " WHERE s.folder_id = ? ORDER BY u.name",
        folder_id,
    )
    return [{k: r[k] for k in ("id", "name", "login")} | {"access": NAMES[r["level"]]} for r in rows]


@router.put("/{folder_id}/members")
def share(folder_id: str, body: Member, user: Me, svc: Svc, log: Log) -> dict:
    """Everything in the folder, now and later, is shared with the person."""
    folder = reached(svc, folder_id, user, "own")
    other = colleague(svc, user, body.user_id)
    if body.access == "none":
        svc.db.run("DELETE FROM folder_shares WHERE folder_id = ? AND user_id = ?", folder_id, other["id"])
    else:
        svc.db.run("INSERT OR REPLACE INTO folder_shares VALUES (?,?,?)", folder_id, other["id"], LEVELS[body.access])
    log(user, "folder_share", None, f"{folder['name']}, {other['name']}: {SHOWN[body.access]}")
    return {"ok": True}


@router.put("/{folder_id}/records")
def file(folder_id: str, body: Filing, user: Me, svc: Svc, log: Log) -> dict:
    """Filing a record shares it with the folder's people, so only its owner may do it."""
    folder = reached(svc, folder_id, user)
    record = svc.store.access(body.record_id, user, "note")
    if body.inside:
        if record["access"] != "own":
            raise HTTPException(403, "내 기록만 폴더에 넣을 수 있습니다.")
        reached(svc, folder_id, user, "edit")
        svc.db.run("INSERT OR IGNORE INTO folder_records VALUES (?,?)", folder_id, body.record_id)
    else:
        if record["access"] != "own" and folder["owner_id"] != user["id"]:
            raise HTTPException(403, "기록이나 폴더의 주인만 뺄 수 있습니다.")
        svc.db.run("DELETE FROM folder_records WHERE folder_id = ? AND record_id = ?", folder_id, body.record_id)
    log(user, "record_share", body.record_id, f"폴더 {folder['name']}: {'넣음' if body.inside else '뺌'}")
    return {"ok": True}


SHOWN = {"none": "공유 끝냄", "note": "정리만 보기", "view": "보기", "edit": "고치기"}


def colleague(svc: Services, user: User, user_id: str) -> dict[str, Any]:
    other = svc.db.one("SELECT id, name FROM users WHERE id = ? AND active = 1", user_id)
    if not other or other["id"] == user["id"]:
        raise HTTPException(422, "공유할 수 없는 사용자입니다.")
    return other
