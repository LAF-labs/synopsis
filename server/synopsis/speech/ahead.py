"""Does the work of the final pass while people still record, so that little is left when they stop.

It goes over the sound that is safely stored in the same way as the final pass, as far as the outcome can no longer
change, and keeps what it got. The final pass still decides everything itself. It only takes a text from here when
it would have asked for exactly that sound, so the record reads the same with or without this.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from typing import Any

import numpy as np

from ..audio import RATE, to_float
from ..records import Store
from ..vault import CHUNK
from .asr import AHEAD, BATCH, Desk
from .diarize import FRAME_MS, Follower, Nemotron, Turn, loudness, make_diarizer, segments, smooth, speech_map
from .vad import FINAL_SECONDS, FINAL_SILENCE, Ear, spans

log = logging.getLogger("synopsis")
PAD_MS = 120  # the ends of words are easily cut off
STEP = CHUNK * 10  # bytes that are looked at in one go, about ten seconds. Whole slots of the file never change
BEHIND = STEP * 18  # after a restart hours of sound may be waiting: captions need the cores too
SETTLED_MS = 1500  # nothing changes any more that ends this long before what was looked at


def piece_of(sound: np.ndarray, start: int, end: int, length_ms: int) -> np.ndarray:
    """What the speech model gets for a segment, with a little around it. All in ms from the start of `sound`."""
    return sound[max(0, start - PAD_MS) * RATE // 1000 : min(length_ms, end + PAD_MS) * RATE // 1000]


class Ahead:
    """One recording that is still going on."""

    def __init__(self, store: Store, desk: Desk, record: dict[str, Any], busy: Callable[[], bool] = lambda: False):
        """`busy`: the cores are needed for something that people see now."""
        self._store, self._desk, self._record = store, desk, record
        self._busy = busy if store.cfg.asr != "openai" else lambda: False
        self._texts: dict[bytes, Future[str]] = {}
        self._news = threading.Event()
        self._over = threading.Event()
        self._idle = False  # all that is stored was looked at
        self._follower: Follower | None = None
        self._ear: Ear | None = None
        self._voiced: list[tuple[int, int]] = []
        self._loud: list[np.ndarray] = []
        self._read = 0  # bytes that were looked at
        self._hash = hashlib.sha256()
        self._sound = np.zeros(0, np.float32)  # from `_from` ms on: what has not been written down yet
        self._from = 0
        self._done = record["joined_ms"]  # everything before it was written down
        self._thread = threading.Thread(target=self._run, name="ahead", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        """More sound was stored."""
        self._news.set()

    def stop(self) -> None:
        """The recording is over. Does not wait: the piece in hand may still be of use."""
        self._over.set()
        self._news.set()

    def _run(self) -> None:
        try:
            diarizer = make_diarizer(self._store.cfg)
            if not isinstance(diarizer, Nemotron):
                return  # the other one has to hear the whole talk first
            self._follower = diarizer.final()
            self._ear = Ear(self._store.cfg, FINAL_SECONDS, FINAL_SILENCE)
            while not self._over.is_set():
                self._news.clear()
                if not self._look() and not self._over.is_set():  # looked at after `clear`, which may have wiped it out
                    self._idle = True
                    self._news.wait()
                    self._idle = False
        except Exception as e:
            # The final pass does without. Nothing of the recording depends on this.
            log.error("Writing down ahead stopped: %s", type(e).__name__)
            self._follower, self._idle = None, True

    def _look(self) -> bool:
        """Take in some seconds of sound and write down what is settled. False: there is not that much yet."""
        with self._store.sealed(self._record, "live") as f:
            if f.size < self._read + STEP:
                return False
            behind = f.size - self._read
            data = b"".join(f.read(self._read, self._read + STEP))
        began = time.monotonic()
        self._take(data)
        if behind > BEHIND:
            self._over.wait(2 * (time.monotonic() - began))
        self._sound = np.concatenate([self._sound, to_float(np.frombuffer(data, np.int16))])
        length_ms = self._read // 2 * 1000 // RATE
        settled, keep = self._settled(length_ms)
        for start, end, _ in settled:
            if start < self._done:
                continue
            while self._busy() and not self._over.wait(0.5):
                pass
            if self._over.is_set():
                return False
            piece = piece_of(self._sound, start - self._from, end - self._from, length_ms - self._from)
            terms = [t["word"] for t in self._store.terms()]
            language = self._record["other_language"]
            future = self._desk.submit(piece, terms, AHEAD, language)
            self._texts[_key(piece, terms, language)] = future
            future.add_done_callback(lambda _: self._news.set())
            while True:  # one by one: what cannot be done in time is left to the final pass
                self._news.clear()
                if future.done():
                    break
                if self._over.is_set():
                    future.cancel()
                    return False
                self._news.wait()
            future.result()
            self._done = end
        self._forget(keep - PAD_MS)
        return True

    def _take(self, data: bytes) -> None:
        assert self._follower and self._ear
        sound = to_float(np.frombuffer(data, np.int16))
        self._follower.feed(sound)
        self._voiced += spans(self._ear.feed(sound))
        self._loud.append(loudness(sound))
        self._hash.update(data)
        self._read += len(data)

    def _settled(self, length_ms: int) -> tuple[list[Turn], int]:
        """The segments that will not change any more, and from where on the sound is still needed."""
        assert self._follower and self._ear
        # A stretch of speech that is still going on is not in `_voiced` yet
        heard = length_ms - (FINAL_SECONDS * 1000 if self._ear.speaking else 0)
        until = min(heard, self._follower.reached_ms) - SETTLED_MS
        if until <= self._done:
            return [], min(self._done, length_ms)
        self._loud = [np.concatenate(self._loud)]
        floor = speech_map(self._follower.turns(), self._voiced, length_ms)
        floor[: self._record["joined_ms"] // FRAME_MS] = -1
        found = segments(floor, smooth(self._loud[0]))
        return [s for s in found if s[1] <= until], min([until, *(s[0] for s in found if s[1] > until)])

    def _forget(self, before: int) -> None:
        drop = before - self._from
        if drop > 0:
            self._sound = self._sound[drop * RATE // 1000 :].copy()
            self._from = before

    def text(self, piece: np.ndarray, terms: Sequence[str], language: str) -> Future[str]:
        """The text of this very sound if it is here, and a new request if not."""
        known = self._texts.get(_key(piece, terms, language))
        if known and not known.cancelled() and not (known.done() and known.exception()):
            return known
        return self._desk.submit(piece, terms, BATCH, language)

    def rest(self, samples: np.ndarray) -> tuple[list[tuple[int, int]], list[Turn]] | None:
        """Take in what is left of the whole recording. Returns where people speak and who does, or None when this
        is not the sound that was looked at. Can be asked once."""
        self.stop()
        self._thread.join()
        follower, ear, self._follower = self._follower, self._ear, None
        if follower is None or ear is None or not self._read:
            return None
        data = memoryview(np.ascontiguousarray(samples)).cast("B")
        if len(data) < self._read or hashlib.sha256(data[: self._read]).digest() != self._hash.digest():
            return None
        sound = to_float(samples[self._read // 2 :])
        for i in range(0, len(sound), RATE * 10):
            follower.feed(sound[i : i + RATE * 10])
        follower.finish()
        return self._voiced + spans(ear.feed(sound) + ear.finish()), follower.turns()


def _key(piece: np.ndarray, terms: Sequence[str], language: str) -> bytes:
    asked = hashlib.sha256(np.ascontiguousarray(piece).data)
    asked.update(repr((list(terms), language)).encode())
    return asked.digest()
