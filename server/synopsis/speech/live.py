"""A recording in progress: stores the sound first, then writes down what it hears."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

import numpy as np

from ..audio import BYTES_PER_MS, RATE, to_float
from ..companion import Companion
from ..records import Store, correct
from ..vault import SealedFile
from ..writer.llm import Writer
from .asr import LIVE, Desk
from .diarize import Follower, Nemotron, make_diarizer
from .vad import Ear

log = logging.getLogger("synopsis")


class LiveSession:
    """One record being recorded. Sound is safe on disk before anything else happens to it."""

    def __init__(
        self,
        store: Store,
        desk: Desk,
        writer: Writer,
        record: dict[str, Any],
        publish: Callable[[dict], None],
        stored: Callable[[], None] = lambda: None,
    ):
        """`stored`: told whenever more sound is safe."""
        self._store, self._desk, self._record_id = store, desk, record["id"]
        self._publish, self._stored = publish, stored
        self._file: SealedFile = store.sealed(record, "live", create=True)
        self._lock = threading.Lock()
        self._base_ms = self._file.size // BYTES_PER_MS  # where this sitting starts in the whole recording
        self._waiting: list[Future] = []
        self._terms = [t["word"] for t in store.terms()]
        self._fixes = store.corrections()
        self._language = record["other_language"]
        self._companion = Companion(store, writer, record, publish)
        self._ear: Ear | None = None
        self._follower: Follower | None = None
        self.captions = True
        self.closed = False
        self._holder: tuple[str, object] | None = None  # the page that records, and its connection
        self._gone: dict[str, int] = {}  # pages that another one took over from, and where their sound ends
        try:
            self._ear = Ear(store.cfg, max_seconds=14)
            diarizer = make_diarizer(store.cfg)
            # After a break the voices would be numbered afresh, so names are left to the final pass.
            if isinstance(diarizer, Nemotron) and self._base_ms == 0:
                self._follower = diarizer.follow()
        except Exception as e:
            # Without the models there are no captions, but the recording must go on.
            log.error("Live captions are off: %s", e)
            self.captions = False

    @property
    def offset(self) -> int:
        return self._file.size

    def take(self, page: str, connection: object) -> int | None:
        """This page records from now on. If another took over from it before, nothing changes, and it is told
        where its sound ends: what follows there is not its own."""
        with self._lock:
            if page in self._gone:
                return self._gone[page]
            if self._holder and self._holder[0] != page:
                self._gone[self._holder[0]] = self._file.size
            self._holder = (page, connection)
            return None

    def feed(self, offset: int, data: bytes, connection: object = None) -> int | None:
        """Append samples that start at `offset`. Returns the new size, which the sender must match, or None
        when another connection records now."""
        with self._lock:
            if connection is not (self._holder and self._holder[1]):
                return None
            skip = self._file.size - offset
            if self.closed or skip < 0 or skip >= len(data):
                return self._file.size
            data = data[skip:]
            self._file.append(data)
            self._file.sync()  # the page throws away what it is told is saved
            self._stored()
            if self._ear and self.captions:
                self._desk.recording()
                try:
                    self._listen(to_float(np.frombuffer(data[: len(data) // 2 * 2], np.int16)))
                except Exception:
                    log.exception("Live captions stopped")
                    self.captions = False
            return self._file.size

    def carried(self, start: int, end: int, connection: object) -> None:
        """The page that records says that these bytes are from before it took over. Some of it may be here already."""
        with self._lock:
            if self.closed or connection is not (self._holder and self._holder[1]):
                return
            self._store.db.run(
                "INSERT OR REPLACE INTO carried (record_id, start_ms, end_ms) VALUES (?,?,?)",
                self._record_id,
                start // BYTES_PER_MS,
                end // BYTES_PER_MS,
            )

    def _listen(self, samples: np.ndarray) -> None:
        assert self._ear
        if self._follower:
            self._follower.feed(samples)
        for start, stretch in self._ear.feed(samples):
            self._write_down(start, stretch)
        self._publish({"type": "voice", "on": self._ear.speaking, "waiting": self.waiting})

    @property
    def waiting(self) -> int:
        self._waiting = [f for f in self._waiting if not f.done()]
        return len(self._waiting)

    def _write_down(self, start: int, stretch: np.ndarray) -> None:
        begin = self._base_ms + start * 1000 // RATE
        end = begin + len(stretch) * 1000 // RATE

        def done(future: Future) -> None:
            if future.cancelled() or future.exception() or not future.result():
                if not future.cancelled() and future.exception():
                    log.error("Live speech failed: %s", type(future.exception()).__name__)
                return
            text = correct(future.result(), self._fixes)
            speaker = None
            if self._follower:
                speaker = self._follower.speaker_between(begin - self._base_ms, end - self._base_ms)
            if self.closed:
                return
            row = self._store.db.run(
                "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard) VALUES (?,?,?,?,?,?)",
                self._record_id,
                begin,
                end,
                speaker,
                text,
                text,
            )
            said = {"id": row, "start_ms": begin, "end_ms": end, "speaker": speaker, "text": text}
            said |= {"translated": "", "hidden": 0, "edited": 0}
            self._publish({"type": "said", "utterance": said})
            self._companion.hear()

        future = self._desk.submit(stretch, self._terms, LIVE, self._language)
        self._waiting.append(future)
        future.add_done_callback(done)

    def close(self) -> None:
        """Stop. What was not written down yet is left to the final pass."""
        with self._lock:
            if not self.closed:
                self.closed = True
                self._companion.close()
                for future in self._waiting:
                    future.cancel()
                self._file.sync()
                self._file.close()
