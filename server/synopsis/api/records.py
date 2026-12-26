"""Everything a person does with records."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from .. import export, move
from ..db import dumps, now
from ..gather import gather
from ..records import FAILED, LEVELS, NAMES, NEW, PAUSED, READY, RECORDING, WORKING, correct, form_of
from ..work import UNCHECKED, checked_lines, transcript_lines
from ..writer.notes import EXTRA, answer_across, answer_question
from ..writer.templates import BUILTIN_BY_ID
from ..writer.translate import LANGUAGES
from . import folders
from .deps import Log, Me, Services, Svc, User

router = APIRouter(prefix="/records")
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]

Extra = Annotated[str, StringConstraints(strip_whitespace=True, max_length=EXTRA)]

UNWRITTEN = "이어서 녹음한 부분을 아직 다 받아쓰지 못했습니다. ‘다시 시도’를 누른 뒤에 고쳐 주세요."


class Consent(BaseModel):
    told: bool = False
    how: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class NewRecord(BaseModel):
    template_id: str
    title: Title = ""
    context: Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)] = ""
    consent: Consent = Consent()
    speakers: int = Field(0, ge=0, le=8)
    other_language: str = ""
    folder_id: str = ""
    recorded_at: float | None = None


class RecordChange(BaseModel):
    title: Title | None = None
    gist: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] | None = None


class UtteranceChange(BaseModel):
    text: Words | None = None
    speaker: int | None = Field(None, ge=0, le=99)
    hidden: bool | None = None
    settled: Literal[True] | None = None  # the numbers in it are right as they are


class Split(BaseModel):
    at: int = Field(gt=0)


class Replace(BaseModel):
    old: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    new: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    remember: bool = False


class SpeakerChange(BaseModel):
    name: Name | None = None
    merge_into: int | None = Field(None, ge=0, le=99)


class ItemChange(BaseModel):
    text: Words | None = None
    extra: dict[Literal["who", "due", "when"], Extra] | None = None
    checked: bool | None = None


class NewItem(BaseModel):
    sheet: int = 0
    section: str
    text: Words
    extra: dict[Literal["who", "due", "when"], Extra] = {}


class NewNote(BaseModel):
    kind: Literal["memo", "flag"]
    at_ms: int = Field(ge=0)
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class Finish(BaseModel):
    bytes: int | None = None


class Continue(BaseModel):
    consent: Consent = Consent()
    speakers: int = Field(0, ge=0, le=8)


class NewSheet(BaseModel):
    template_id: str


class Again(BaseModel):
    template_id: str | None = None
    speakers: int | None = Field(None, ge=0, le=8)


class Ask(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class AskMany(Ask):
    folder_id: str = ""


class Share(BaseModel):
    user_id: str
    access: Literal["none", "note", "view", "edit"]


def template(svc: Services, template_id: str, user: User) -> dict[str, Any]:
    if template_id in BUILTIN_BY_ID:
        return BUILTIN_BY_ID[template_id]
    row = svc.db.one("SELECT * FROM templates WHERE id = ? AND (owner_id = ? OR shared = 1)", template_id, user["id"])
    if not row:
        raise HTTPException(404, "없는 양식입니다.")
    return row | {k: json.loads(row[k]) for k in ("roles", "sections")}


def _settled(record: dict[str, Any]) -> dict[str, Any]:
    if record["status"] not in (READY, FAILED):
        raise HTTPException(409, "아직 처리 중인 기록입니다. 끝난 뒤에 다시 해 주세요.")
    return record


def _told(svc: Services, consent: Consent) -> None:
    if svc.store.settings()["consent_required"] and not consent.told:
        raise HTTPException(422, "참석자에게 녹음한다고 알렸는지 확인해 주세요.")


def _written(svc: Services, record: dict[str, Any], utterance_id: int) -> None:
    """What was written along in a new part is replaced once that part is written down, corrections and all."""
    start = svc.db.value("SELECT start_ms FROM utterances WHERE id = ? AND record_id = ?", utterance_id, record["id"])
    if record["joined_ms"] and start is not None and start >= record["joined_ms"]:
        raise HTTPException(409, UNWRITTEN)


def _once(svc: Services, log: Log, user: User, action: str, record_id: str) -> None:
    """Log reading and listening once per ten minutes instead of for every request."""
    seen = svc.db.value(
        "SELECT 1 FROM audit WHERE user_id = ? AND action = ? AND record_id = ? AND at > ?",
        user["id"],
        action,
        record_id,
        now() - 600,
    )
    if not seen:
        log(user, action, record_id)


@router.get("")
def listing(user: Me, svc: Svc, q: str = "", trash: bool = False, folder: str = "") -> list[dict]:
    return svc.store.listing(user["id"], query=q[:100], trash=trash, folder=folder)


@router.post("/ask")
def ask_many(body: AskMany, user: Me, svc: Svc, log: Log) -> dict:
    """Ask every record whose words the person may read. Nothing is kept: what they may read can change."""
    if body.folder_id:
        folders.reached(svc, body.folder_id, user)
    text, lines, behind = gather(svc.db, user["id"], body.question, min(svc.writer.budget - 500, 6000), body.folder_id)
    found = answer_across(svc.writer, lines, text, body.question) if lines else []
    log(user, "ask_many", None, f"기록 {len({b['record_id'] for b in behind.values()})}개에서 찾음")
    return {
        "question": body.question,
        "answer": [{"text": i.text, "flags": i.flags, "sources": [behind[c] for c in i.cites]} for i in found],
        "records": len({b["record_id"] for b in behind.values()}),
    }


@router.post("")
def create(body: NewRecord, user: Me, svc: Svc, log: Log) -> dict:
    _told(svc, body.consent)
    if body.other_language and body.other_language not in LANGUAGES:
        raise HTTPException(422, "번역할 수 없는 말입니다.")
    if body.folder_id:
        folders.reached(svc, body.folder_id, user, "edit")
    consent = body.consent.model_dump() | {"by": user["name"], "at": now()}
    record_id = svc.store.create(
        user["id"],
        template(svc, body.template_id, user),
        title=body.title,
        context=body.context,
        consent=consent,
        speakers=body.speakers,
        other_language=body.other_language,
        recorded_at=min(body.recorded_at or now(), now()),
    )
    if body.folder_id:
        svc.db.run("INSERT INTO folder_records VALUES (?,?)", body.folder_id, record_id)
    log(user, "record_new", record_id)
    return {"id": record_id}


@router.get("/{record_id}")
def read(record_id: str, user: Me, svc: Svc, log: Log) -> dict:
    record = svc.store.access(record_id, user, "note")
    _once(svc, log, user, "record_open", record_id)
    out = svc.store.full(record)
    if record["status"] in (RECORDING, PAUSED):
        out["duration_ms"] = svc.store.live_ms(record)
    # Only folders the person can open: the names of others may give something away.
    out["folders"] = svc.db.all(
        "SELECT f.id, f.name FROM folders f JOIN folder_records r ON r.folder_id = f.id"
        " LEFT JOIN folder_shares s ON s.folder_id = f.id AND s.user_id = ?"
        " WHERE r.record_id = ? AND (f.owner_id = ? OR s.level IS NOT NULL) ORDER BY f.name",
        user["id"],
        record_id,
        user["id"],
    )
    return out


@router.get("/{record_id}/status")
def status(record_id: str, user: Me, svc: Svc) -> dict:
    record = svc.store.access(record_id, user, "note")
    ahead = 0
    if record["step"] in ("queued", "note_queued"):
        ahead = svc.workers.ahead(record_id, "speech" if record["step"] == "queued" else "note")
    return {k: record[k] for k in ("status", "step", "progress", "error", "updated_at")} | {
        "ahead": ahead,
        "pending": svc.store.pending(record_id),
    }


@router.patch("/{record_id}")
def change(record_id: str, body: RecordChange, user: Me, svc: Svc, log: Log) -> dict:
    svc.store.access(record_id, user, "edit")
    changes = body.model_dump(exclude_none=True)
    if changes.get("title") == "":
        raise HTTPException(422, "제목을 적어 주세요.")
    if "title" in changes:
        changes["titled"] = 1
    svc.store.touch(record_id, **changes)
    log(user, "record_edit", record_id, "제목·요약")
    return {"ok": True}


# ---- sound


@router.post("/{record_id}/upload")
async def upload(record_id: str, request: Request, user: Me, svc: Svc) -> dict:
    record = svc.store.access(record_id, user, "own")
    if record["status"] != NEW:
        raise HTTPException(409, "이미 녹음이 들어 있는 기록입니다.")
    limit, size = svc.cfg.max_upload_mb * 1024 * 1024, 0
    svc.store.drop_file(record_id, "upload")
    try:
        with svc.store.sealed(record, "upload", create=True) as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"파일이 너무 큽니다. {svc.cfg.max_upload_mb}MB까지 올릴 수 있습니다.")
                f.append(chunk)
            f.sync()
        if not size:
            raise HTTPException(422, "빈 파일입니다.")
    except BaseException:  # refused, cut off, or a full disk: a record without its sound is of no use
        svc.store.destroy(record_id)
        raise
    svc.workers.add(record_id, "speech")
    return {"ok": True}


@router.post("/{record_id}/continue")
def go_on(record_id: str, body: Continue, request: Request, user: Me, svc: Svc, log: Log) -> dict:
    """Record more behind a finished talk. What people corrected in it stays."""
    record = svc.store.access(record_id, user, "own")
    _told(svc, body.consent)
    consent = json.loads(record["consent"])
    consent["again"] = [*consent.get("again", []), body.consent.model_dump() | {"by": user["name"], "at": now()}]
    if record["status"] == "ready":  # otherwise it may be going on in another window
        request.app.state.live.close(record_id)  # an earlier sitting that nobody ended
    try:
        svc.store.reopen(record, consent=dumps(consent), speakers_hint=body.speakers)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    log(user, "record_edit", record_id, "이어서 녹음")
    return {"ok": True}


@router.post("/{record_id}/finish")
def finish(record_id: str, body: Finish, request: Request, user: Me, svc: Svc) -> dict:
    """End the recording. The page says how much it recorded, so that nothing still on its way is lost."""
    record = svc.store.access(record_id, user, "own")
    if record["status"] not in (RECORDING, PAUSED):
        raise HTTPException(409, "녹음 중인 기록이 아닙니다.")
    have = request.app.state.live.offset(record_id)
    if have is None:
        with svc.store.sealed(record, "live") as f:
            have = f.size
    if body.bytes is not None and have < body.bytes:
        raise HTTPException(409, "아직 서버로 옮기는 중입니다.")
    request.app.state.live.close(record_id, done=True)
    svc.workers.add(record_id, "speech")
    request.app.state.live.over(record_id)
    return {"ok": True}


@router.get("/{record_id}/audio")
def audio(record_id: str, request: Request, user: Me, svc: Svc, log: Log) -> Response:
    record = svc.store.access(record_id, user)
    if record["audio"] != "kept":
        raise HTTPException(404, "음성이 남아 있지 않습니다.")
    _once(svc, log, user, "record_play", record_id)
    f = svc.store.sealed(record, "play")
    start, end, code = 0, f.size, 200
    asked = request.headers.get("range", "")
    if asked.startswith("bytes=") and "," not in asked:
        first, _, last = asked[6:].partition("-")
        try:
            if first:
                start, end = int(first), min(f.size, int(last) + 1 if last else f.size)
            else:
                start = max(0, f.size - int(last))
        except ValueError:
            start = f.size
        if start >= end:
            size = f.size
            f.close()
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        code = 206

    def body():
        with f:
            yield from f.read(start, end)

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start), "Cache-Control": "no-store"}
    if code == 206:
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{f.size}"
    return StreamingResponse(body(), code, headers, media_type="audio/mpeg")


@router.delete("/{record_id}/audio")
def delete_audio(record_id: str, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "own"))
    svc.workers.drop_audio(record_id)
    log(user, "audio_delete", record_id)
    return {"ok": True}


@router.post("/{record_id}/transcribe")
def transcribe_again(record_id: str, body: Again, user: Me, svc: Svc, log: Log) -> dict:
    """From the sound again, for example with the right number of speakers. Replaces every edit."""
    record = _settled(svc.store.access(record_id, user, "own"))
    if record["audio"] == "deleted":
        raise HTTPException(409, "음성을 지운 기록은 다시 받아쓸 수 없습니다.")
    if body.speakers is not None:
        svc.store.touch(record_id, speakers_hint=body.speakers)
    svc.workers.add(record_id, "speech")
    log(user, "record_edit", record_id, "다시 받아쓰기")
    return {"ok": True}


@router.post("/{record_id}/listen")
def listen_again(record_id: str, user: Me, svc: Svc, log: Log) -> dict:
    """Compare the numbers with a second hearing, for a record that has not had one."""
    record = _settled(svc.store.access(record_id, user, "edit"))
    if record["audio"] != "kept":
        raise HTTPException(409, "음성이 없는 기록은 다시 들을 수 없습니다.")
    try:
        ready = svc.desk.second is not None
    except Exception:  # its files are missing or broken; the administrator's page says how
        ready = False
    if not ready:
        raise HTTPException(409, "숫자를 다시 들을 모델이 없습니다. 관리자에게 알려 주세요.")
    svc.workers.add(record_id, "listen")
    log(user, "record_edit", record_id, "숫자 다시 듣기")
    return {"ok": True}


@router.post("/{record_id}/write")
def write_again(record_id: str, body: Again, user: Me, svc: Svc, log: Log) -> dict:
    """The note again, after corrections or with another form."""
    record = _settled(svc.store.access(record_id, user, "edit"))
    if record["joined_ms"]:  # it would pass for finished, and the new part exists only as sound
        raise HTTPException(409, "이어서 녹음한 부분을 먼저 받아써야 합니다. ‘다시 시도’를 눌러 주세요.")
    if not svc.db.value("SELECT 1 FROM utterances WHERE record_id = ?", record_id):
        raise HTTPException(409, "정리할 원문이 없습니다.")
    if body.template_id:
        form = template(svc, body.template_id, user)
        svc.store.touch(record_id, template=form_of(form))
        svc.db.run("DELETE FROM items WHERE record_id = ? AND sheet = 0", record_id)
    svc.workers.add(record_id, "note")
    svc.workers.add(record_id, "passages")
    log(user, "record_edit", record_id, "다시 정리")
    return {"ok": True}


# ---- transcript


@router.patch("/{record_id}/utterances/{utterance_id}")
def change_utterance(record_id: str, utterance_id: int, body: UtteranceChange, user: Me, svc: Svc, log: Log) -> dict:
    record = _settled(svc.store.access(record_id, user, "edit"))
    _written(svc, record, utterance_id)
    changes = body.model_dump(exclude_none=True)
    if changes.pop("settled", False):
        svc.store.settle_doubt(record_id, utterance_id)
        log(user, "record_edit", record_id, "숫자 확인함")
    if changes:
        svc.store.edit_utterance(record_id, utterance_id, user["id"], **changes)
        what = {"text": "원문 고침", "speaker": "화자 바꿈", "hidden": "가리기 바꿈"}
        log(user, "record_edit", record_id, ", ".join(what[k] for k in changes))
        if "text" in changes and record["other_language"]:
            svc.workers.add(record_id, "translation")
    return {"ok": True}


@router.post("/{record_id}/utterances/{utterance_id}/split")
def split_utterance(record_id: str, utterance_id: int, body: Split, user: Me, svc: Svc, log: Log) -> dict:
    record = _settled(svc.store.access(record_id, user, "edit"))
    _written(svc, record, utterance_id)
    try:
        new = svc.store.split_utterance(record_id, utterance_id, body.at, user["id"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    log(user, "record_edit", record_id, "발언 나눔")
    if record["other_language"]:
        svc.workers.add(record_id, "translation")
    return {"id": new}


@router.post("/{record_id}/replace")
def replace(record_id: str, body: Replace, user: Me, svc: Svc, log: Log) -> dict:
    record = _settled(svc.store.access(record_id, user, "edit"))
    new = "SELECT text FROM utterances WHERE record_id = ? AND start_ms >= ?"
    if record["joined_ms"] and any(
        correct(u["text"], {body.old: body.new}) != u["text"] for u in svc.db.all(new, record_id, record["joined_ms"])
    ):
        raise HTTPException(409, UNWRITTEN)
    count = svc.store.replace_text(record_id, body.old, body.new, user["id"])
    if body.remember and len(body.old) > 1:  # one letter would also change other words
        back = svc.db.one("SELECT * FROM terms WHERE word = ?", body.old)
        if back:  # this takes an earlier correction back
            kept = [w for w in json.loads(back["misheard"]) if w != body.new]
            svc.db.run("UPDATE terms SET misheard = ? WHERE id = ?", dumps(kept), back["id"])
        known = svc.db.one("SELECT * FROM terms WHERE word = ?", body.new)
        misheard = sorted({*(json.loads(known["misheard"]) if known else []), body.old})
        if known:
            svc.db.run("UPDATE terms SET misheard = ? WHERE id = ?", dumps(misheard), known["id"])
        else:
            svc.db.run(
                "INSERT INTO terms (word, misheard, created_by, created_at) VALUES (?,?,?,?)",
                body.new,
                dumps(misheard),
                user["id"],
                now(),
            )
    log(user, "record_edit", record_id, f"낱말 바꾸기 {count}곳")
    if count and record["other_language"]:
        svc.workers.add(record_id, "translation")
    return {"count": count}


@router.patch("/{record_id}/speakers/{index}")
def change_speaker(record_id: str, index: int, body: SpeakerChange, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "edit"))
    if body.merge_into is not None and body.merge_into != index:
        try:
            svc.store.merge_speakers(record_id, index, body.merge_into)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        log(user, "record_edit", record_id, "화자 합침")
    elif body.name is not None:
        svc.store.name_speaker(record_id, index, body.name)
        log(user, "record_edit", record_id, "화자 이름")
    return {"ok": True}


@router.post("/{record_id}/notes")
def add_note(record_id: str, body: NewNote, user: Me, svc: Svc) -> dict:
    svc.store.access(record_id, user, "edit")
    if body.kind == "memo" and not body.text:
        raise HTTPException(422, "메모를 적어 주세요.")
    note = svc.db.run(
        "INSERT INTO notes (record_id, user_id, at_ms, kind, text) VALUES (?,?,?,?,?)",
        record_id,
        user["id"],
        body.at_ms,
        body.kind,
        body.text,
    )
    return {"id": note}


@router.delete("/{record_id}/notes/{note_id}")
def delete_note(record_id: str, note_id: int, user: Me, svc: Svc) -> dict:
    svc.store.access(record_id, user, "edit")
    svc.db.run("DELETE FROM notes WHERE id = ? AND record_id = ?", note_id, record_id)
    return {"ok": True}


# ---- note


@router.post("/{record_id}/items")
def add_item(record_id: str, body: NewItem, user: Me, svc: Svc, log: Log) -> dict:
    record = _settled(svc.store.access(record_id, user, "edit"))
    form = record["template"] if not body.sheet else _sheet(svc, record_id, body.sheet)["template"]
    if body.section not in {s["key"] for s in json.loads(form)["sections"]}:
        raise HTTPException(422, "양식에 없는 칸입니다.")
    item = svc.db.run(
        "INSERT INTO items (record_id, sheet, section, pos, text, extra, edited, checked_by, checked_at)"
        " VALUES (?,?,?,(SELECT coalesce(max(pos), 0) + 1 FROM items WHERE record_id = ?),?,?,1,?,?)",
        record_id,
        body.sheet,
        body.section,
        record_id,
        body.text,
        dumps(body.extra),
        user["id"],
        now(),
    )
    log(user, "record_edit", record_id, "정리에 줄 추가")
    return {"id": item}


@router.patch("/{record_id}/items/{item_id}")
def change_item(record_id: str, item_id: int, body: ItemChange, user: Me, svc: Svc, log: Log) -> dict:
    """Whoever rewrites or approves a line vouches for it."""
    _settled(svc.store.access(record_id, user, "edit"))
    changes: dict[str, Any] = {}
    if body.text is not None:
        changes |= {"text": body.text, "edited": 1, "flags": "[]"}
    if body.extra is not None:
        changes |= {"extra": dumps({k: v for k, v in body.extra.items() if v}), "edited": 1, "flags": "[]"}
    if body.checked is False:
        changes |= {"checked_by": None, "checked_at": None}
    elif body.checked or changes:
        changes |= {"checked_by": user["id"], "checked_at": now()}
    if not changes:
        return {"ok": True}
    names = ", ".join(f"{k} = ?" for k in changes)
    with svc.db.write() as con:
        done = con.execute(
            f"UPDATE items SET {names} WHERE id = ? AND record_id = ?", (*changes.values(), item_id, record_id)
        )
        if not done.rowcount:
            raise HTTPException(404, "없는 줄입니다.")
    if "edited" in changes:
        log(user, "record_edit", record_id, "정리 고침")
    return {"ok": True}


@router.post("/{record_id}/check-all")
def check_all(record_id: str, user: Me, svc: Svc, sheet: int = 0) -> dict:
    """Approve every line that has no warning. Lines with one need a look each."""
    _settled(svc.store.access(record_id, user, "edit"))
    with svc.db.write() as con:
        clear = [i["id"] for i in svc.store.items(record_id) if i["sheet"] == sheet and not i["flags"]]
        con.executemany(
            "UPDATE items SET checked_by = ?, checked_at = ? WHERE id = ? AND checked_at IS NULL",
            [(user["id"], now(), i) for i in clear],
        )
    return {"ok": True}


@router.delete("/{record_id}/items/{item_id}")
def delete_item(record_id: str, item_id: int, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "edit"))
    svc.db.run("DELETE FROM items WHERE id = ? AND record_id = ?", item_id, record_id)
    log(user, "record_edit", record_id, "정리에서 줄 뺌")
    return {"ok": True}


@router.post("/{record_id}/ask")
def ask(record_id: str, body: Ask, user: Me, svc: Svc, log: Log) -> dict:
    """Also while recording: then from what has been said so far."""
    record = svc.store.access(record_id, user)
    if record["status"] not in (RECORDING, PAUSED):
        _settled(record)
    lines, ids = transcript_lines(svc.store, record_id)
    if not lines:
        raise HTTPException(409, "물어볼 원문이 없습니다.")
    log(user, "record_ask", record_id)
    found = answer_question(svc.writer, lines, body.question)
    answer = [{"text": i.text, "cites": [ids[c] for c in i.cites], "flags": i.flags} for i in found]
    row = svc.db.run(
        "INSERT INTO questions (record_id, user_id, question, answer, created_at) VALUES (?,?,?,?,?)",
        record_id,
        user["id"],
        body.question,
        dumps(answer),
        now(),
    )
    return {"id": row, "question": body.question, "answer": answer, "created_at": now()}


@router.delete("/{record_id}/questions/{question_id}")
def delete_question(record_id: str, question_id: int, user: Me, svc: Svc) -> dict:
    svc.store.access(record_id, user, "edit")
    svc.db.run("DELETE FROM questions WHERE id = ? AND record_id = ?", question_id, record_id)
    return {"ok": True}


# ---- more papers from the same talk


def _sheet(svc: Services, record_id: str, sheet_id: int) -> dict[str, Any]:
    sheet = svc.db.one("SELECT * FROM sheets WHERE id = ? AND record_id = ?", sheet_id, record_id)
    if not sheet:
        raise HTTPException(404, "없는 문서입니다.")
    return sheet


@router.post("/{record_id}/sheets")
def add_sheet(record_id: str, body: NewSheet, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "edit"))
    if svc.db.value("SELECT count(*) FROM sheets WHERE record_id = ?", record_id) >= 8:
        raise HTTPException(422, "문서는 여덟 개까지 만들 수 있습니다. 쓰지 않는 문서를 지워 주세요.")
    form = template(svc, body.template_id, user)
    if form["tone"] == "letter" and not checked_lines(svc.store, record_id)[0]:
        raise HTTPException(409, UNCHECKED)
    sheet = svc.db.run(
        "INSERT INTO sheets (record_id, template, created_at) VALUES (?,?,?)", record_id, form_of(form), now()
    )
    svc.workers.add(record_id, "sheet", sheet)
    log(user, "record_edit", record_id, f"문서 만들기: {form['name']}")
    return {"id": sheet}


@router.post("/{record_id}/sheets/{sheet_id}/write")
def write_sheet_again(record_id: str, sheet_id: int, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "edit"))
    _sheet(svc, record_id, sheet_id)
    svc.workers.add(record_id, "sheet", sheet_id)
    log(user, "record_edit", record_id, "문서 다시 쓰기")
    return {"ok": True}


@router.delete("/{record_id}/sheets/{sheet_id}")
def delete_sheet(record_id: str, sheet_id: int, user: Me, svc: Svc, log: Log) -> dict:
    _settled(svc.store.access(record_id, user, "edit"))
    _sheet(svc, record_id, sheet_id)
    with svc.db.write() as con:
        con.execute("DELETE FROM jobs WHERE record_id = ? AND sheet = ? AND kind = 'sheet'", (record_id, sheet_id))
        con.execute("DELETE FROM items WHERE record_id = ? AND sheet = ?", (record_id, sheet_id))
        con.execute("DELETE FROM sheets WHERE id = ?", (sheet_id,))
    log(user, "record_edit", record_id, "문서 지움")
    return {"ok": True}


# ---- out of the system


@router.get("/{record_id}/export")
def export_record(
    record_id: str,
    user: Me,
    svc: Svc,
    log: Log,
    format: Literal["docx", "txt", "md", "json"] = "docx",
    note: bool = True,
    transcript: bool = True,
    masked: bool = True,
    sheet: int = 0,
) -> Response:
    record = _settled(svc.store.access(record_id, user, "view" if transcript else "note"))
    options = export.Options(note=note, transcript=transcript, masked=masked, sheet=sheet)
    full, place = svc.store.full(record), svc.store.settings()["place"]
    paper = export.build(full, options, place)
    parts = [name for name, on in (("정리", note), ("원문", transcript)) if on]
    log(user, "record_export", record_id, f"{format}, {'+'.join(parts)}, 개인번호 {'가림' if masked else '포함'}")
    if format == "docx":
        body = export.to_docx(paper)
        kind = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif format == "json":
        body, kind = dumps(move.document(full, options, place)).encode(), "application/json"
    else:
        body, kind = export.to_text(paper, markdown=format == "md").encode(), "text/plain; charset=utf-8"
    name = "".join(c if c.isalnum() or c in " -_()" else "_" for c in paper.title).strip() or "기록"
    return Response(
        body,
        media_type=kind,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{name}.{format}')}",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{record_id}/copied")
def copied(record_id: str, user: Me, svc: Svc, log: Log) -> dict:
    svc.store.access(record_id, user, "note")
    log(user, "record_copy", record_id)
    return {"ok": True}


@router.get("/{record_id}/shares")
def shares(record_id: str, user: Me, svc: Svc) -> list[dict]:
    svc.store.access(record_id, user, "own")
    rows = svc.db.all(
        "SELECT u.id, u.name, u.login, s.level FROM shares s JOIN users u ON u.id = s.user_id"
        " WHERE s.record_id = ? ORDER BY u.name",
        record_id,
    )
    return [{k: r[k] for k in ("id", "name", "login")} | {"access": NAMES[r["level"]]} for r in rows]


@router.put("/{record_id}/shares")
def share(record_id: str, body: Share, user: Me, svc: Svc, log: Log) -> dict:
    svc.store.access(record_id, user, "own")
    other = folders.colleague(svc, user, body.user_id)
    if body.access == "none":
        svc.db.run("DELETE FROM shares WHERE record_id = ? AND user_id = ?", record_id, other["id"])
    else:
        svc.db.run("INSERT OR REPLACE INTO shares VALUES (?,?,?)", record_id, other["id"], LEVELS[body.access])
    log(user, "record_share", record_id, f"{other['name']}: {folders.SHOWN[body.access]}")
    return {"ok": True}


@router.delete("/{record_id}")
def trash(record_id: str, request: Request, user: Me, svc: Svc, log: Log, forever: bool = False) -> dict:
    record = svc.store.access(record_id, user, "own")
    if record["status"] == WORKING:
        raise HTTPException(409, "처리 중인 기록은 끝난 뒤에 지울 수 있습니다.")
    request.app.state.live.close(record_id)
    if forever or record["status"] == NEW:
        svc.store.destroy(record_id)
        log(user, "record_delete", record_id)
    else:
        # The page that records is told to stop, and leaves the status to this
        status = PAUSED if record["status"] == RECORDING else record["status"]
        svc.store.touch(record_id, deleted_at=now(), status=status)
        log(user, "record_trash", record_id)
    request.app.state.live.over(record_id)
    return {"ok": True}


@router.post("/{record_id}/restore")
def restore(record_id: str, user: Me, svc: Svc, log: Log) -> dict:
    svc.store.access(record_id, user, "own")
    svc.store.touch(record_id, deleted_at=None)
    log(user, "record_restore", record_id)
    return {"ok": True}
