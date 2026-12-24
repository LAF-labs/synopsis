"""Forms and the words the place uses."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from .. import papers
from ..db import dumps, new_id, now
from ..writer.templates import BUILTIN, FOLLOW_UPS
from ..writer.translate import LANGUAGES
from .deps import Me, Svc

router = APIRouter()
reading: set[str] = set()  # people whose paper is being read, one each
two_at_a_time = asyncio.Semaphore(2)  # a recording needs the machine more
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class Section(BaseModel):
    title: Short
    guide: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    shape: Literal["list", "tasks", "timeline"] = "list"


class Form(BaseModel):
    name: Short
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    roles: list[Short] = Field(default=[], max_length=8)
    sections: list[Section] = Field(min_length=1, max_length=12)
    shared: bool = False
    tone: Literal["note", "letter"] = "note"


class Term(BaseModel):
    word: Short
    misheard: list[Short] = Field(default=[], max_length=20)
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


@router.post("/paper-text")
async def paper_text(request: Request, user: Me) -> dict:
    """The text of a file, for the person to look over. Neither the file nor the text is kept."""
    if user["id"] in reading:
        raise HTTPException(429, "다른 파일을 읽고 있습니다. 끝난 뒤에 다시 골라 주세요.")
    reading.add(user["id"])
    try:
        data = bytearray()
        async with asyncio.timeout(60):  # a connection that went away must not keep the person waiting
            async for chunk in request.stream():
                data += chunk
                if len(data) > papers.MAX_FILE:
                    raise HTTPException(413, f"파일이 너무 큽니다. {papers.MAX_FILE >> 20}MB까지 읽을 수 있습니다.")
        async with two_at_a_time:
            paper = await run_in_threadpool(papers.read, bytes(data))
        return paper._asdict()
    except TimeoutError as e:
        raise HTTPException(408, "파일을 받지 못했습니다. 다시 골라 주세요.") from e
    except papers.PaperError as e:
        raise HTTPException(422, str(e)) from e
    finally:
        reading.discard(user["id"])


@router.get("/templates")
def templates(user: Me, svc: Svc) -> list[dict]:
    rows = svc.db.all(
        "SELECT t.*, u.name AS owner_name FROM templates t LEFT JOIN users u ON u.id = t.owner_id"
        " WHERE t.owner_id = ? OR t.shared = 1 ORDER BY t.name",
        user["id"],
    )
    mine = [
        {k: r[k] for k in ("id", "name", "about", "tone", "owner_name")}
        | {
            "roles": json.loads(r["roles"]),
            "sections": json.loads(r["sections"]),
            "shared": bool(r["shared"]),
            "builtin": False,
            "mine": r["owner_id"] == user["id"],
        }
        for r in rows
    ]
    return [t | {"builtin": True, "mine": False, "shared": True} for t in BUILTIN] + mine


@router.get("/follow-ups")
def follow_ups(_: Me) -> list[dict]:
    """Papers that can be made from a finished record, next to every form."""
    return FOLLOW_UPS


@router.get("/languages")
def languages(_: Me) -> dict[str, str]:
    return LANGUAGES


def _values(body: Form) -> tuple:
    if len({s.title for s in body.sections}) < len(body.sections):
        raise HTTPException(422, "칸 이름이 겹칩니다.")
    sections = [{"key": f"s{i}", **s.model_dump()} for i, s in enumerate(body.sections, 1)]
    return body.name, body.about, dumps(body.roles), dumps(sections), int(body.shared), body.tone


@router.post("/templates")
def add_template(body: Form, user: Me, svc: Svc) -> dict:
    template_id = new_id()
    svc.db.run(
        "INSERT INTO templates (id, owner_id, name, about, roles, sections, shared, tone, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        template_id,
        user["id"],
        *_values(body),
        now(),
        now(),
    )
    return {"id": template_id}


def _own_template(svc: Svc, user: dict, template_id: str) -> None:
    if not svc.db.value("SELECT 1 FROM templates WHERE id = ? AND owner_id = ?", template_id, user["id"]):
        raise HTTPException(404, "고칠 수 있는 양식이 아닙니다.")


@router.put("/templates/{template_id}")
def change_template(template_id: str, body: Form, user: Me, svc: Svc) -> dict:
    """Records keep the form they were written with."""
    _own_template(svc, user, template_id)
    svc.db.run(
        "UPDATE templates SET name = ?, about = ?, roles = ?, sections = ?, shared = ?, tone = ?, updated_at = ? WHERE id = ?",
        *_values(body),
        now(),
        template_id,
    )
    return {"ok": True}


@router.delete("/templates/{template_id}")
def delete_template(template_id: str, user: Me, svc: Svc) -> dict:
    _own_template(svc, user, template_id)
    svc.db.run("DELETE FROM templates WHERE id = ?", template_id)
    return {"ok": True}


@router.get("/terms")
def terms(_: Me, svc: Svc) -> list[dict]:
    return svc.store.terms()


def _clean(body: Term) -> str:
    wrong = [w for w in dict.fromkeys(body.misheard) if w != body.word]
    if any(len(w) < 2 for w in wrong):
        raise HTTPException(422, "잘못 들리는 말은 두 글자 이상이어야 합니다. 한 글자는 다른 낱말까지 바꿉니다.")
    return dumps(wrong)


@router.post("/terms")
def add_term(body: Term, user: Me, svc: Svc) -> dict:
    misheard = _clean(body)
    if svc.db.value("SELECT 1 FROM terms WHERE word = ?", body.word):
        raise HTTPException(409, "이미 있는 낱말입니다.")
    row = svc.db.run(
        "INSERT INTO terms (word, misheard, about, created_by, created_at) VALUES (?,?,?,?,?)",
        body.word,
        misheard,
        body.about,
        user["id"],
        now(),
    )
    return {"id": row}


@router.put("/terms/{term_id}")
def change_term(term_id: int, body: Term, _: Me, svc: Svc) -> dict:
    if svc.db.value("SELECT 1 FROM terms WHERE word = ? AND id != ?", body.word, term_id):
        raise HTTPException(409, "이미 있는 낱말입니다.")
    svc.db.run(
        "UPDATE terms SET word = ?, misheard = ?, about = ? WHERE id = ?",
        body.word,
        _clean(body),
        body.about,
        term_id,
    )
    return {"ok": True}


@router.delete("/terms/{term_id}")
def delete_term(term_id: int, _: Me, svc: Svc) -> dict:
    svc.db.run("DELETE FROM terms WHERE id = ?", term_id)
    return {"ok": True}
