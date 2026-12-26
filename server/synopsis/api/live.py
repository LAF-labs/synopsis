"""The connection a page keeps open while it records."""

from __future__ import annotations

import asyncio
import json
import secrets
import struct
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..records import NEW, PAUSED, RECORDING, NotFound
from ..speech.live import LiveSession
from .deps import Services, current_user, same_origin, signed_in

router = APIRouter()
MAX_FRAME = 1024 * 1024  # half a minute of sound


# Why a connection ends. The page has the words for each (web/src/recorder/line.ts).
TAKEN, SIGNED_OUT, ELSEWHERE, NOT_YOURS, OVER = 4000, 4401, 4403, 4404, 4409


class Taken(Exception):
    """Another page has taken over from this one. Holds where the sound of this one ends."""


class Hub:
    """Recordings in progress. A dropped connection can pick up where it left off."""

    def __init__(self, svc: Services):
        self._svc = svc
        self._sessions: dict[str, LiveSession] = {}
        self._outboxes: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = {}
        self._lock = threading.Lock()

    def open(
        self, record: dict[str, Any], page: str, outbox: asyncio.Queue, loop: asyncio.AbstractEventLoop
    ) -> LiveSession:
        rid = record["id"]
        with self._lock:
            session = self._sessions.get(rid)
            if session is None:
                svc = self._svc
                session = LiveSession(
                    svc.store,
                    svc.desk,
                    svc.writer,
                    record,
                    lambda m: self._publish(rid, m),
                    lambda: svc.workers.stored(rid),
                )
                svc.workers.prepare(record)  # reads the file that the session has made
                self._sessions[rid] = session
            end = session.take(page, outbox)
            if end is not None:
                raise Taken(end)
            self._end(rid, TAKEN, str(session.offset))  # the same recording opened again: the newest page wins
            self._outboxes[rid] = (loop, outbox)
            return session

    def _end(self, record_id: str, code: int, reason: str = "") -> None:
        old = self._outboxes.pop(record_id, None)
        if old:
            old[0].call_soon_threadsafe(old[1].put_nowait, (code, reason))

    def over(self, record_id: str) -> None:
        """Tell the page that records, once the record says so too, that the recording was ended elsewhere."""
        with self._lock:
            self._end(record_id, OVER)

    def _publish(self, record_id: str, message: dict[str, Any]) -> None:
        target = self._outboxes.get(record_id)
        if target:
            target[0].call_soon_threadsafe(target[1].put_nowait, message)

    def left(self, record_id: str, outbox: asyncio.Queue) -> bool:
        """True when this was still the page that records."""
        with self._lock:
            if self._outboxes.get(record_id, (None, None))[1] is outbox:
                del self._outboxes[record_id]
                return True
            return False

    def offset(self, record_id: str) -> int | None:
        session = self._sessions.get(record_id)
        return session.offset if session else None

    def close(self, record_id: str, done: bool = False) -> None:
        """`done`: the final pass comes next, and needs what was prepared for it."""
        with self._lock:
            session = self._sessions.pop(record_id, None)
        if session:
            session.close()
        self._svc.workers.recorded(record_id, done)

    def close_all(self) -> None:
        for record_id in list(self._sessions):
            self.close(record_id)


def _carried(text: str) -> tuple[int, int] | None:
    try:
        start, end = json.loads(text)["carried"]
    except (ValueError, TypeError, KeyError):
        return None
    whole = all(isinstance(n, int) and 0 <= n < 2**40 for n in (start, end))
    return (start, end) if whole and start < end else None


@router.websocket("/records/{record_id}/live")
async def live(socket: WebSocket, record_id: str) -> None:
    svc: Services = socket.app.state.services
    hub: Hub = socket.app.state.live
    await socket.accept()  # a connection refused before this gets no code, only a 403 that the page can't see
    if not same_origin(socket):
        await socket.close(ELSEWHERE)
        return
    try:
        user = current_user(signed_in(socket, svc))
        record = svc.store.access(record_id, user, "own")
    except HTTPException:
        await socket.close(SIGNED_OUT)
        return
    except (NotFound, PermissionError):
        await socket.close(NOT_YOURS)
        return
    if record["status"] not in (NEW, RECORDING, PAUSED) or record["deleted_at"]:
        await socket.close(OVER)
        return
    outbox: asyncio.Queue = asyncio.Queue()
    page = socket.query_params.get("page") or secrets.token_hex(8)
    try:
        session = await run_in_threadpool(hub.open, record, page, outbox, asyncio.get_running_loop())
    except Taken as e:
        await socket.close(TAKEN, str(e))
        return
    svc.store.touch(record_id, status=RECORDING)
    await socket.send_json({"type": "ready", "bytes": session.offset, "captions": session.captions})

    async def send() -> None:
        while isinstance(message := await outbox.get(), dict):
            await socket.send_json(message)
        await socket.close(*message)

    sender = asyncio.create_task(send())
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("text"):
                if part := _carried(message["text"]):
                    await run_in_threadpool(session.carried, *part, outbox)
                continue
            data = message.get("bytes")
            if not data or len(data) < 9 or len(data) > MAX_FRAME:
                continue
            offset = struct.unpack("<Q", data[:8])[0]
            size = await run_in_threadpool(session.feed, offset, data[8:], outbox)
            if size is not None:
                await socket.send_json({"type": "saved", "bytes": size})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sender.cancel()
        if (
            hub.left(record_id, outbox)
            and svc.db.value("SELECT status FROM records WHERE id = ?", record_id) == RECORDING
        ):
            svc.store.touch(record_id, status=PAUSED)
