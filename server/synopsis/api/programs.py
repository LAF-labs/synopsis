"""Records on their way to other programs in the building: by the clipboard, or fetched by the program itself.

A person sends each record. Synopsis connects to nobody: the program comes and takes what is waiting for it.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints

from .. import export, move
from ..db import dumps, now
from ..records import NotFound
from .deps import Admin, Log, Me, Svc
from .records import _settled

router = APIRouter()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class Layout(BaseModel):
    name: Name
    body: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class NewProgram(BaseModel):
    name: Name


class Sending(BaseModel):
    program: int
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    transcript: bool = False
    masked: bool = True
    checked: bool = True
    sheet: int = 0


# ---- by the clipboard


def _layouts(svc: Svc) -> list[dict[str, Any]]:
    own = svc.db.all("SELECT id, name, body FROM layouts ORDER BY name")
    return [r | {"id": str(r["id"]), "own": True} for r in own] + [r | {"own": False} for r in move.LAYOUTS]


@router.get("/move")
def ways(_: Me, svc: Svc) -> dict:
    """The ways out that this place has."""
    programs = svc.db.all("SELECT id, name FROM programs ORDER BY name")
    return {"layouts": _layouts(svc), "programs": programs, "names": move.NAMES}


@router.get("/records/{record_id}/paste")
def paste(
    record_id: str,
    user: Me,
    svc: Svc,
    layout: str = "full",
    masked: bool = True,
    checked: bool = True,
    sheet: int = 0,
) -> dict:
    record = _settled(svc.store.access(record_id, user, "note"))
    body = next((x["body"] for x in _layouts(svc) if x["id"] == layout), None)
    if body is None:
        raise HTTPException(404, "없는 모양입니다.")
    options = export.Options(transcript=move.asks(body, "원문"), masked=masked, checked=checked, sheet=sheet)
    return {"text": move.paste(svc.store.full(record), body, options, svc.store.settings()["place"])}


# ---- fetched by the program


@router.get("/records/{record_id}/sent")
def sent(record_id: str, user: Me, svc: Svc) -> list[dict]:
    svc.store.access(record_id, user, "note")
    return svc.db.all(
        "SELECT o.id, p.name AS program, o.reference, o.sent_at, o.taken_at, o.user_id = ? AS mine FROM outbox o"
        " JOIN programs p ON p.id = o.program_id WHERE record_id = ? ORDER BY o.id DESC",
        user["id"],
        record_id,
    )


@router.post("/records/{record_id}/send")
def send(record_id: str, body: Sending, user: Me, svc: Svc, log: Log) -> dict:
    record = _settled(svc.store.access(record_id, user, "view" if body.transcript else "note"))
    name = svc.db.value("SELECT name FROM programs WHERE id = ?", body.program)
    if not name:
        raise HTTPException(404, "없는 프로그램입니다. 화면을 새로 고쳐 주세요.")
    options = export.Options(True, body.transcript, body.masked, body.sheet, body.checked)
    full, place = svc.store.full(record), svc.store.settings()["place"]
    document = move.document(full, options, place, body.reference)
    if not document["utterances"] and not any(s["lines"] for s in document["sections"]):
        raise HTTPException(422, "보낼 줄이 없습니다. 정리에서 줄을 확인하거나 확인하지 않은 줄도 넣어 주세요.")
    # Kept as it is now: what the person saw is what the program gets
    kept = {"document": document, "sheet": asdict(export.build(full, options, place))}
    kept["unchecked"] = move.unchecked_note(full, options)
    svc.db.run(
        "INSERT INTO outbox (program_id, record_id, user_id, reference, body, sent_at) VALUES (?,?,?,?,?,?)",
        body.program,
        record_id,
        user["id"],
        body.reference,
        dumps(kept),
        now(),
    )
    parts = "정리+원문" if body.transcript else "정리"
    log(user, "record_send", record_id, f"{name}, {parts}, 개인번호 {'가림' if body.masked else '포함'}")
    return {"ok": True}


@router.delete("/records/{record_id}/sent/{sending}")
def take_back(record_id: str, sending: int, user: Me, svc: Svc, log: Log) -> dict:
    record = svc.store.access(record_id, user, "note")
    with svc.db.write() as con:
        row = svc.db.one("SELECT user_id, taken_at FROM outbox WHERE id = ? AND record_id = ?", sending, record_id)
        if not row or user["id"] not in (row["user_id"], record["owner_id"]):
            raise NotFound
        if row["taken_at"]:
            raise HTTPException(409, "이미 가져갔습니다. 그 프로그램에서 지워 주세요.")
        con.execute("DELETE FROM outbox WHERE id = ?", (sending,))
    log(user, "record_send", record_id, "보내기 취소")
    return {"ok": True}


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _program(request: Request, svc: Svc) -> dict[str, Any]:
    kind, _, key = request.headers.get("authorization", "").partition(" ")
    program = svc.db.one("SELECT * FROM programs WHERE key = ?", _hash(key.strip())) if kind == "Bearer" else None
    if not program:
        raise HTTPException(401, "연결 열쇠가 맞지 않습니다.", {"WWW-Authenticate": "Bearer"})
    if now() - (program["seen_at"] or 0) > 60:
        svc.db.run("UPDATE programs SET seen_at = ? WHERE id = ?", now(), program["id"])
    return program


Program = Annotated[dict[str, Any], Depends(_program)]
_WAITING = (
    "SELECT o.* FROM outbox o JOIN records r ON r.id = o.record_id"
    " WHERE o.program_id = ? AND o.taken_at IS NULL AND r.deleted_at IS NULL"
)


@router.get("/out")
def waiting(program: Program, svc: Svc) -> dict:
    """What has been sent to this program and not taken yet, oldest first."""
    rows = svc.db.all(f"{_WAITING} ORDER BY o.id LIMIT 100", program["id"])
    return {"waiting": [{"id": r["id"], "reference": r["reference"], "sent_at": r["sent_at"]} for r in rows]}


def _sending(svc: Svc, program: dict[str, Any], sending: int) -> dict[str, Any]:
    row = svc.db.one(f"{_WAITING} AND o.id = ?", program["id"], sending)
    if not row:
        raise HTTPException(404, "기다리는 기록이 아닙니다.")
    return row


@router.get("/out/{sending}")
def fetch(
    sending: int, program: Program, svc: Svc, format: Literal["json", "txt", "docx"] = "json", layout: str = "full"
) -> Response:
    kept = json.loads(_sending(svc, program, sending)["body"])
    if format == "json":
        return Response(dumps(kept["document"]), media_type="application/json")
    sheet = export.Sheet(**kept["sheet"])
    if format == "docx":
        return Response(export.to_docx(sheet), media_type=DOCX)
    body = next((x["body"] for x in _layouts(svc) if x["id"] == layout), None)
    if body is None:
        raise HTTPException(404, "없는 모양입니다.")
    return Response(move.lay_out(body, sheet, kept["unchecked"]), media_type="text/plain; charset=utf-8")


@router.post("/out/{sending}/taken")
def taken(sending: int, program: Program, svc: Svc, log: Log) -> dict:
    """The program has it. The copy here is dropped at once."""
    row = _sending(svc, program, sending)
    svc.db.run("UPDATE outbox SET taken_at = ?, body = '' WHERE id = ?", now(), sending)
    log({"id": None, "name": program["name"]}, "record_taken", row["record_id"])
    return {"ok": True}


# ---- administration


@router.post("/admin/layouts")
def add_layout(body: Layout, me: Admin, svc: Svc, log: Log) -> dict:
    with svc.db.write() as con:
        made = con.execute(
            "INSERT INTO layouts (name, body, created_at) VALUES (?,?,?)", (body.name, body.body, now())
        ).lastrowid
    log(me, "settings", detail=f"옮길 모양 추가: {body.name}")
    return {"id": str(made)}


@router.put("/admin/layouts/{layout_id}")
def change_layout(layout_id: int, body: Layout, me: Admin, svc: Svc, log: Log) -> dict:
    if not svc.db.value("SELECT 1 FROM layouts WHERE id = ?", layout_id):
        raise HTTPException(404, "없는 모양입니다.")
    svc.db.run("UPDATE layouts SET name = ?, body = ? WHERE id = ?", body.name, body.body, layout_id)
    log(me, "settings", detail=f"옮길 모양 변경: {body.name}")
    return {"ok": True}


@router.delete("/admin/layouts/{layout_id}")
def drop_layout(layout_id: int, me: Admin, svc: Svc, log: Log) -> dict:
    svc.db.run("DELETE FROM layouts WHERE id = ?", layout_id)
    log(me, "settings", detail="옮길 모양 지움")
    return {"ok": True}


@router.get("/admin/programs")
def programs(_: Admin, svc: Svc) -> list[dict]:
    return svc.db.all(
        "SELECT id, name, created_at, seen_at,"
        " (SELECT count(*) FROM outbox o WHERE o.program_id = programs.id AND taken_at IS NULL) AS waiting"
        " FROM programs ORDER BY name"
    )


@router.post("/admin/programs")
def add_program(body: NewProgram, me: Admin, svc: Svc, log: Log) -> dict:
    """The key is shown this once: only its hash is kept."""
    key = f"syn_{secrets.token_urlsafe(32)}"
    svc.db.run("INSERT INTO programs (name, key, created_at) VALUES (?,?,?)", body.name, _hash(key), now())
    log(me, "settings", detail=f"연결한 프로그램 추가: {body.name}")
    return {"key": key}


@router.delete("/admin/programs/{program_id}")
def drop_program(program_id: int, me: Admin, svc: Svc, log: Log) -> dict:
    name = svc.db.value("SELECT name FROM programs WHERE id = ?", program_id)
    if not name:
        raise HTTPException(404, "없는 프로그램입니다.")
    svc.db.run("DELETE FROM programs WHERE id = ?", program_id)
    log(me, "settings", detail=f"연결한 프로그램 끊음: {name}")
    return {"ok": True}
