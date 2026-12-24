"""The connection a page keeps open while it records."""

from __future__ import annotations

import asyncio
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


class Hub:
    """Recordings in progress. A dropped connection can pick up where it left off."""

    def __init__(self, svc: Services):
        self._svc = svc
        self._sessions: dict[str, LiveSession] = {}
        self._outboxes: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = {}
        self._lock = threading.Lock()

    def open(self, record: dict[str, Any], outbox: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> LiveSession:
        rid = record["id"]
        with self._lock:
            old = self._outboxes.get(rid)
            if old:  # the same recording opened again: the newest page wins
                old[0].call_soon_threadsafe(old[1].put_nowait, None)
            self._outboxes[rid] = (loop, outbox)
            session = self._sessions.get(rid)
            if session is None:
                session = LiveSession(
                    self._svc.store, self._svc.desk, self._svc.writer, record, lambda m: self._publish(rid, m)
                )
                self._sessions[rid] = session
            return session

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

    def close(self, record_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(record_id, None)
        if session:
            session.close()

    def close_all(self) -> None:
        for record_id in list(self._sessions):
            self.close(record_id)


@router.websocket("/records/{record_id}/live")
async def live(socket: WebSocket, record_id: str) -> None:
    svc: Services = socket.app.state.services
    hub: Hub = socket.app.state.live
    if not same_origin(socket):
        await socket.close(4403)
        return
    try:
        user = current_user(signed_in(socket, svc))
        record = svc.store.access(record_id, user, "own")
    except (HTTPException, NotFound):
        await socket.close(4401)
        return
    if record["status"] not in (NEW, RECORDING, PAUSED) or record["deleted_at"]:
        await socket.close(4409)
        return
    await socket.accept()
    outbox: asyncio.Queue = asyncio.Queue()
    session = await run_in_threadpool(hub.open, record, outbox, asyncio.get_running_loop())
    svc.store.touch(record_id, status=RECORDING)
    await socket.send_json({"type": "ready", "bytes": session.offset, "captions": session.captions})

    async def send() -> None:
        while (message := await outbox.get()) is not None:
            await socket.send_json(message)
        await socket.close(4000)

    sender = asyncio.create_task(send())
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                break
            data = message.get("bytes")
            if not data or len(data) < 9 or len(data) > MAX_FRAME:
                continue
            offset = struct.unpack("<Q", data[:8])[0]
            size = await run_in_threadpool(session.feed, offset, data[8:])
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
