"""Writes along while people talk: translations at once, headings and main points as subjects pass."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from .db import dumps
from .records import Store
from .work import points_of, save_passage, transcript_lines
from .writer.llm import Writer, WriterError
from .writer.notes import Line
from .writer.passages import PART, next_passage
from .writer.translate import BATCH, translate

log = logging.getLogger("synopsis")
ENOUGH = 450  # letters of new talk that make a passage, about a minute and a half
FULL = 6  # points under one heading. After that a new one starts even if the subject goes on.
PATIENCE = 3  # failures in a row before it gives up. The final pass writes all of this again.


class Companion:
    """A thread that starts with the first words. The recording never waits for it."""

    def __init__(self, store: Store, writer: Writer, record: dict[str, Any], publish: Callable[[dict], None]):
        self._store, self._writer, self._publish = store, writer, publish
        self._record_id, self._language = record["id"], record["other_language"]
        self._translated = 0  # number of the last line that was tried
        cited = {c for p in store.passages(self._record_id) for x in p["points"] for c in x["cites"]}
        # After a break in the recording, go on behind the last heading.
        self._summed = max((s for u, s in self._starts().items() if u in cited), default=-1)
        # What was written before the record was continued stays as it is
        self._since = store.db.value("SELECT joined_ms FROM records WHERE id = ?", self._record_id)
        self._summed = max(self._summed, self._since - 1)
        self._news = threading.Event()
        self._thread: threading.Thread | None = None
        self._closed = False
        self._lock = threading.Lock()  # held while writing, so that nothing is written after `close`

    def hear(self) -> None:
        self._news.set()
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="companion", daemon=True)
            self._thread.start()

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self._news.set()

    def _run(self) -> None:
        failures = 0
        while not self._closed and failures < PATIENCE:
            self._news.wait()
            self._news.clear()
            try:
                while not self._closed and (self._translate() or self._passage()):
                    failures = 0
            except WriterError:
                failures += 1
            except Exception:
                log.exception("Writing along stopped")
                return

    def _translate(self) -> bool:
        if not self._language:
            return False
        rows = self._store.db.all(
            "SELECT id, text FROM utterances WHERE record_id = ? AND id > ? AND translated = '' ORDER BY id LIMIT ?",
            self._record_id,
            self._translated,
            BATCH,
        )
        if not rows:
            return False
        done = translate(self._writer, [Line(r["id"], "", r["text"]) for r in rows], self._language)
        self._translated = rows[-1]["id"]
        with self._lock:
            if self._closed:
                return False
            for number, text in done.items():
                self._store.db.run("UPDATE utterances SET translated = ? WHERE id = ?", text, number)
        self._publish({"type": "translated", "lines": done})
        return True

    def _passage(self) -> bool:
        """Sum up what was said since the last heading, once there is enough of it."""
        lines, ids = transcript_lines(self._store, self._record_id)
        start, fresh, size = self._starts(), [], 0
        for line in lines:
            if start[ids[line.number]] > self._summed and size < PART:
                fresh.append(line)
                size += len(line.text)
        if size < ENOUGH:
            return False
        last = next((p for p in reversed(self._store.passages(self._record_id)) if p["start_ms"] >= self._since), None)
        going_on = last["title"] if last and len(last["points"]) < FULL else ""
        found = next_passage(self._writer, fresh, going_on)
        self._summed = start[ids[fresh[-1].number]]
        with self._lock:
            if self._closed:
                return False
            if found is None:
                return True
            same, passage = found
            with self._store.db.write() as con:
                if same and last:
                    points = last["points"] + points_of(passage, ids)
                    con.execute("UPDATE passages SET points = ? WHERE id = ?", (dumps(points), last["id"]))
                    written = last | {"points": points}
                else:
                    written = save_passage(con, self._record_id, start[ids[passage.first]], passage, ids)
        self._publish({"type": "passage", "passage": written})
        return True

    def _starts(self) -> dict[int, int]:
        rows = self._store.db.all("SELECT id, start_ms FROM utterances WHERE record_id = ?", self._record_id)
        return {r["id"]: r["start_ms"] for r in rows}
