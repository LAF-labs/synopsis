"""The background work: audio to transcript, transcript to note, and nightly clean-up.

Jobs are rows in the database, so work that a restart interrupts starts again by itself.
"""

from __future__ import annotations

import itertools
import json
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from . import audit
from .audio import MP3_PER_MS, RATE, AudioError, decode, encode_mp3, noisy, to_float
from .db import Database, dumps, now
from .directory import Directory, sign_out_gone
from .records import FAILED, NEW, PAUSED, READY, SILENCE, WORKING, Store, correct, untitled
from .speech.again import Echo, distances, heard_before, mark, missed, silence, whole
from .speech.ahead import PAD_MS, Ahead, piece_of
from .speech.asr import BATCH, SECOND, Desk
from .speech.diarize import FRAME_MS, Nemotron, Turn, frame_energy, go_on_from, make_diarizer, segments, speech_map
from .speech.vad import voiced
from .sso import KIND, Sso, sign_out_refused
from .writer.llm import Writer, WriterError
from .writer.notes import Line, Note, guess_roles, write_note
from .writer.passages import Passage, find_passages
from .writer.translate import BATCH as FEW
from .writer.translate import korean, translate

log = logging.getLogger("synopsis")
UNCHECKED = "정리에서 확인한 줄이 없습니다. 상대에게 줄 문서는 사람이 확인한 줄로만 만듭니다."
REST = 10  # seconds before a queue goes on after trouble
PATIENCE = 1800  # seconds that the second listening lets papers go first
MARK_MS = 6000  # a mark is pressed a moment after the words that prompted it


def speaker_label(index: int | None, names: dict[int, str]) -> str:
    if index is None:  # not told apart yet, while recording
        return "말한 사람"
    return names.get(index) or f"화자 {index + 1}"


def _words(row: dict[str, Any]) -> str:
    foreign = row["translated"] and not korean(row["text"])
    return f"{row['text']} (번역: {row['translated']})" if foreign else row["text"]


def checked_lines(store: Store, record_id: str) -> tuple[list[Line], dict[int, list[int]]]:
    """The lines of the note that a person has approved, and the utterances behind each."""
    form = json.loads(store.db.value("SELECT template FROM records WHERE id = ?", record_id))
    titles = {s["key"]: s["title"] for s in form["sections"]}
    hidden = {r["id"] for r in store.db.all("SELECT id FROM utterances WHERE record_id = ? AND hidden = 1", record_id)}
    items = [
        i
        for i in store.items(record_id)
        if i["sheet"] == 0 and i["checked_at"] and not (i["cites"] and set(i["cites"]) <= hidden)
    ]
    lines = []
    for n, i in enumerate(items, 1):
        who, due, when = (i["extra"].get(k, "") for k in ("who", "due", "when"))
        text = " ".join(
            filter(None, [when and f"{when}:", i["text"], who and f"(맡은 사람: {who})", due and f"(기한: {due})"])
        )
        lines.append(Line(n, titles.get(i["section"], ""), text))
    return lines, {n: i["cites"] for n, i in enumerate(items, 1)}


def speaker_names(db: Database, record_id: str, guesses: bool = True) -> dict[int, str]:
    """What the writer calls each speaker who says something. A guessed role reads better than a number, as long
    as it points to one person."""
    speakers = db.all(
        "SELECT idx, name, guess FROM speakers s WHERE record_id = ? AND EXISTS (SELECT 1 FROM utterances u"
        " WHERE u.record_id = s.record_id AND u.speaker = s.idx AND u.hidden = 0) ORDER BY idx",
        record_id,
    )
    same = Counter(s["name"] or s["guess"] for s in speakers)
    return {s["idx"]: s["name"] or (s["guess"] if guesses and same[s["guess"]] == 1 else "") for s in speakers}


def transcript_lines(store: Store, record_id: str, guesses: bool = True) -> tuple[list[Line], dict[int, int]]:
    """Numbered lines for the writer, and the utterance behind each number."""
    names = speaker_names(store.db, record_id, guesses)
    rows = store.db.all("SELECT * FROM utterances WHERE record_id = ? AND hidden = 0 ORDER BY start_ms, id", record_id)
    flags = [
        r["at_ms"] for r in store.db.all("SELECT at_ms FROM notes WHERE record_id = ? AND kind = 'flag'", record_id)
    ]
    marked = [any(r["start_ms"] <= f <= r["end_ms"] + MARK_MS for f in flags) for r in rows]
    lines = [
        Line(n, speaker_label(r["speaker"], names), _words(r), m)
        for n, (r, m) in enumerate(zip(rows, marked, strict=True), 1)
    ]
    return lines, {n: r["id"] for n, r in enumerate(rows, 1)}


def points_of(passage: Passage, ids: dict[int, int]) -> list[dict[str, Any]]:
    return [{"text": p.text, "cites": [ids[c] for c in p.cites], "flags": p.flags} for p in passage.points]


def save_passage(con: Any, record_id: str, start_ms: int, passage: Passage, ids: dict[int, int]) -> dict[str, Any]:
    points = points_of(passage, ids)
    row = con.execute(
        "INSERT INTO passages (record_id, start_ms, title, points) VALUES (?,?,?,?)",
        (record_id, start_ms, passage.title, dumps(points)),
    ).lastrowid
    return {"id": row, "start_ms": start_ms, "title": passage.title, "points": points}


class Outdated(Exception):
    """The transcript was made anew while this was being written."""


class Workers:
    """Two lines of work, one thread each. The writer does what people wait for first.

    Within a kind of work people take turns, so that twenty recordings of one person do not hold up the others.
    """

    KINDS = {"speech": ("speech", "listen"), "writing": ("note", "sheet", "translation", "passages")}  # noqa: RUF012

    def __init__(
        self, store: Store, desk: Desk, writer: Writer, directory: Directory | None = None, sso: Sso | None = None
    ):
        self.store, self.desk, self.writer, self.directory, self.sso = store, desk, writer, directory, sso
        self._wake = {name: threading.Event() for name in self.KINDS}
        self._stop = threading.Event()
        self._turns: dict[str, dict[str, int]] = {name: {} for name in self.KINDS}  # who had a turn, and when
        self._now: dict[str, int] = {}  # the job in hand
        self._prepared: dict[str, Ahead] = {}  # what is written down of a recording before it is over

    def start(self) -> None:
        for name in self.KINDS:
            threading.Thread(target=self._loop, args=(name,), name=f"work-{name}", daemon=True).start()
        threading.Thread(target=self._sweep_loop, name="sweep", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        for event in self._wake.values():
            event.set()

    def prepare(self, record: dict[str, Any]) -> None:
        """Begin with the final pass of a recording that is going on."""
        self.recorded(record["id"], False)
        self._prepared[record["id"]] = Ahead(self.store, self.desk, record, lambda: self.writer.busy)

    def stored(self, record_id: str) -> None:
        """There is more of that recording."""
        if ahead := self._prepared.get(record_id):
            ahead.wake()

    def recorded(self, record_id: str, done: bool) -> None:
        """Nothing more is stored. `done`: `speech` comes next."""
        ahead = self._prepared.get(record_id) if done else self._prepared.pop(record_id, None)
        if ahead:
            ahead.stop()

    def add(self, record_id: str, kind: str, sheet: int = 0) -> None:
        with self.store.db.write() as con:
            if kind == "speech":  # everything else would be about words that are about to go
                con.execute("DELETE FROM jobs WHERE record_id = ?", (record_id,))
            con.execute("DELETE FROM jobs WHERE record_id = ? AND kind = ? AND sheet = ?", (record_id, kind, sheet))
            con.execute(
                "INSERT INTO jobs (record_id, kind, sheet, created_at) VALUES (?,?,?,?)",
                (record_id, kind, sheet, now()),
            )
        if kind in ("speech", "note"):
            step = "queued" if kind == "speech" else "note_queued"
            self.store.touch(record_id, status=WORKING, step=step, progress=0, error="")
        self._wake["speech" if kind in self.KINDS["speech"] else "writing"].set()

    def line(self, name: str) -> list[dict[str, Any]]:
        """The waiting jobs in the order they will be done, as far as is known now. The one in hand comes first."""
        waiting: dict[str, dict[str, list[dict[str, Any]]]] = {kind: {} for kind in self.KINDS[name]}
        out, hand, turns = [], self._now.get(name), dict(self._turns[name])
        for job in self.store.db.all(
            "SELECT j.*, r.owner_id FROM jobs j JOIN records r ON r.id = j.record_id WHERE j.tries >= 0 ORDER BY j.id"
        ):
            if job["id"] == hand:
                out.append(job)
            elif job["kind"] in waiting:
                waiting[job["kind"]].setdefault(job["owner_id"], []).append(job)
        for people in waiting.values():
            for jobs in people.values():  # cut off by a restart: its page shows it half done
                out += [j for j in jobs if j["tries"]]
                jobs[:] = [j for j in jobs if not j["tries"]]
            people = {owner: jobs for owner, jobs in people.items() if jobs}
            while people:  # the one whose last turn is longest ago
                owner = min(people, key=lambda who: (turns.get(who, 0), people[who][0]["id"]))
                out.append(people[owner].pop(0))
                turns[owner] = max(turns.values(), default=0) + 1
                if not people[owner]:
                    del people[owner]
        return out

    def ahead(self, record_id: str, kind: str) -> int:
        """How many jobs of this kind go before the one of this record."""
        line = [
            j["record_id"]
            for name, kinds in self.KINDS.items()
            if kind in kinds
            for j in self.line(name)
            if j["kind"] == kind
        ]
        return line.index(record_id) if record_id in line else 0

    def _loop(self, name: str) -> None:
        while not self._stop.is_set():
            try:
                self._work(name)
            except Exception:  # a full disk, for example: whatever it is, it must not end the thread
                log.exception("The %s queue stumbled", name)
                self._stop.wait(REST)

    def _work(self, name: str) -> None:
        db, turns = self.store.db, self._turns[name]
        while not self._stop.is_set():
            self._now.pop(name, None)
            row = next(iter(self.line(name)), None)
            if not row or (row["kind"] == "listen" and self._wanted(row)):
                self._wake[name].wait(timeout=30)
                self._wake[name].clear()
                continue
            self._now[name] = row["id"]
            turns[row["owner_id"]] = max(turns.values(), default=0) + 1
            db.run("UPDATE jobs SET tries = tries + 1 WHERE id = ?", row["id"])
            error, done, rests = "", True, False
            try:
                if row["tries"] >= 3:
                    raise RuntimeError("처리 중에 서버가 여러 번 멈췄습니다. 관리자에게 알려 주세요.")
                done = self._do(row) is not False
            except Outdated:
                pass
            except (AudioError, WriterError) as e:
                error, rests = str(e), row["kind"] == "passages" and isinstance(e, WriterError)
            except Exception as e:
                # Never the text of a talk: the log is not encrypted.
                log.error("%s failed for record %s: %s", row["kind"], row["record_id"], type(e).__name__, exc_info=True)
                error = str(e) if isinstance(e, RuntimeError | FileNotFoundError) else "처리하지 못했습니다."
            if error and db.value("SELECT 1 FROM jobs WHERE id = ?", row["id"]):  # not asked for anew meanwhile
                self._failed(row, error)
            if rests and db.value("SELECT done_ms FROM jobs WHERE id = ?", row["id"]):
                db.run("UPDATE jobs SET tries = -1 WHERE id = ?", row["id"])  # half done: until the next sweep
            elif done:
                db.run("DELETE FROM jobs WHERE id = ?", row["id"])
            else:
                db.run("UPDATE jobs SET tries = 0 WHERE id = ?", row["id"])
            if name == "writing":
                self._wake["speech"].set()  # the second listening may have waited for this

    def _do(self, job: dict[str, Any]) -> bool | None:
        """False: there is more to do, but something else goes first."""
        record = self.store.db.one("SELECT * FROM records WHERE id = ?", job["record_id"])
        return {
            "speech": self.speech,
            "listen": self.listen,
            "note": self.note,
            "sheet": self.sheet,
            "translation": self._translate,
            "passages": self.passages,
        }[job["kind"]](record, job)

    def _wanted(self, listen: dict[str, Any]) -> bool:
        """Whether a paper that people wait for is being written, or is about to be. On a machine without a GPU the
        second listening would make that two to three times slower. Where papers never end, it waits only so long."""
        return time.time() - listen["created_at"] < PATIENCE and bool(
            self.store.db.value("SELECT 1 FROM jobs WHERE kind IN ('note', 'sheet') AND tries >= 0 LIMIT 1")
        )

    def _gives_way(self, job: dict[str, Any]) -> bool:
        """Headings and translations of a long talk take long, and people wait for their notes."""
        kinds = self.KINDS["writing"]
        first = kinds[: kinds.index(job["kind"])]
        marks = ",".join("?" * len(first))
        return self._stop.is_set() or bool(
            self.store.db.value(f"SELECT 1 FROM jobs WHERE kind IN ({marks}) LIMIT 1", *first)
        )

    def _done_to(self, con: Any, job: dict[str, Any], end: int | None) -> None:
        """Where the job goes on from when it gives way or the server stops."""
        if end is not None:
            con.execute("UPDATE jobs SET done_ms = ?, tries = 1 WHERE id = ?", (end, job["id"]))

    def _failed(self, job: dict[str, Any], error: str) -> None:
        kind = job["kind"]
        if kind == "sheet":
            self.store.db.run("UPDATE sheets SET error = ? WHERE id = ?", error, job["sheet"])
        elif kind in ("speech", "note") and self.store.db.value("SELECT 1 FROM records WHERE id = ?", job["record_id"]):
            # A missing note does not make the transcript unusable.
            status = READY if kind == "note" else FAILED
            self.store.touch(job["record_id"], status=status, step=kind, error=error)
        # Headings, translations and the second listening are extras: the record is complete without them.

    def _still(self, con: Any, job: dict[str, Any]) -> None:
        if not con.execute("SELECT 1 FROM jobs WHERE id = ?", (job["id"],)).fetchone():
            raise Outdated

    def _progress(self, record_id: str, step: str) -> Callable[[float], None]:
        last = -1.0

        def report(value: float) -> None:
            nonlocal last
            if value - last >= 0.02 or value >= 1:
                last = value
                self.store.db.run(
                    "UPDATE records SET step = ?, progress = ? WHERE id = ?", step, min(1.0, value), record_id
                )

        report(0.0)
        return report

    # ---- audio to transcript

    def _samples(self, record: dict[str, Any]) -> np.ndarray:
        rid = record["id"]
        if self.store.has_file(rid, "live"):
            with self.store.sealed(record, "live") as f:
                return np.frombuffer(b"".join(f.read()), np.int16)
        name = "upload" if self.store.has_file(rid, "upload") else "play"
        if not self.store.has_file(rid, name):
            raise AudioError("음성이 남아 있지 않아 다시 받아쓸 수 없습니다.")
        with self.store.sealed(record, name) as f:
            return decode(f.read())

    def speech(self, record: dict[str, Any], job: dict[str, Any]) -> None:
        store, rid, cfg = self.store, record["id"], self.store.cfg
        ahead = self._prepared.pop(rid, None)
        if ahead:
            ahead.stop()
        self._progress(rid, "decode")
        samples = self._samples(record)
        length_ms = len(samples) * 1000 // RATE
        joined = record["joined_ms"]  # everything before it was written down earlier, and people may have changed it
        if length_ms - joined < 500:
            if joined:
                return self._nothing_new(record, job, samples)
            raise AudioError("녹음이 너무 짧습니다.")
        store.touch(rid, duration_ms=length_ms)
        sound = to_float(samples)

        report = self._progress(rid, "speakers")
        ready = ahead.rest(samples) if ahead else None
        heard = ready[0] if ready else voiced(cfg, sound)
        if not any(end > joined for _, end in heard):
            if joined:
                return self._nothing_new(record, job, samples)
            raise AudioError("말소리를 찾지 못했습니다. 마이크가 꺼져 있지 않았는지 확인해 주세요.")
        diarizer, people = make_diarizer(cfg), record["speakers_hint"]
        turns: list[Turn]
        if ready and isinstance(diarizer, Nemotron):
            turns = diarizer.as_many(sound, ready[1], people, report)
        else:
            turns = diarizer.turns(sound, people, report)
        floor = speech_map(turns, heard, length_ms)
        known: dict[int, int] = {}  # voices of the new part that were there before
        told: list[dict[str, Any]] = []
        if joined:
            told = store.db.all(
                "SELECT start_ms, end_ms, speaker FROM utterances WHERE record_id = ? AND start_ms < ?", rid, joined
            )
            known = go_on_from(
                floor[: joined // FRAME_MS],
                [(u["start_ms"], u["end_ms"], u["speaker"]) for u in told if u["speaker"] is not None],
            )
            floor[: joined // FRAME_MS] = -1
        again = [
            whole(floor, heard_before(sound, part["start_ms"], min(part["end_ms"], length_ms)))
            for part in store.db.all("SELECT start_ms, end_ms FROM carried WHERE record_id = ? ORDER BY start_ms", rid)
            if joined <= part["start_ms"] < length_ms
        ]
        echoes = list(itertools.chain(*again))
        taken = store.db.value("SELECT max(idx) FROM speakers WHERE record_id = ?", rid) if joined else None
        energy = frame_energy(sound)

        report = self._progress(rid, "words")
        words = [t["word"] for t in store.terms()]
        fixes, language = store.corrections(), record["other_language"]

        def write_down(floor: np.ndarray, report: Callable[[float], None]) -> list[tuple[int, int, int, str]]:
            waiting = []
            for start, end, speaker in segments(floor, energy):
                piece = piece_of(sound, start, end, length_ms)
                text = ahead.text(piece, words, language) if ahead else self.desk.submit(piece, words, BATCH, language)
                waiting.append((start, end, speaker, text))
            out = []
            for n, (start, end, speaker, future) in enumerate(waiting, 1):
                if text := correct(future.result(), fixes):
                    out.append((start, end, speaker, text))
                report(n / len(waiting))
            return out

        said = write_down(silence(floor, echoes), report)
        there = np.zeros(len(floor), bool)
        mark(there, said)
        mark(there, [(u["start_ms"], u["end_ms"]) for u in told])
        for some in again:  # what one page heard too faintly to be written down, the next may have heard well
            more = write_down(missed(floor, some, there), lambda _: None)
            mark(there, more)
            said = sorted(said + more)
        rows, order = [], dict(known)
        new = itertools.count(0 if taken is None else taken + 1)
        for start, end, speaker, text in said:
            if speaker not in order:
                order[speaker] = next(new)
            rows.append((rid, start, end, order[speaker], text, text))
        if not rows:
            if joined:
                return self._nothing_new(record, job, samples)
            raise AudioError("알아들을 수 있는 말이 없었습니다.")

        report = self._progress(rid, "save")
        buried = noisy(sound[joined * RATE // 1000 :], [(a - joined, b - joined) for a, b in heard])
        self._save_sound(record, samples, joined)
        with store.db.write() as con:
            self._still(con, job)
            before = {
                r["id"]: (r["start_ms"], r["end_ms"])
                for r in store.db.all(
                    "SELECT id, start_ms, end_ms FROM utterances WHERE record_id = ? AND start_ms >= ?", rid, joined
                )
            }
            store.forget_from(con, rid, joined)
            if joined:
                con.execute("UPDATE sheets SET stale = 1 WHERE record_id = ?", (rid,))
            else:
                for table in ("items", "speakers"):
                    con.execute(f"DELETE FROM {table} WHERE record_id = ?", (rid,))
            con.executemany(
                "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard) VALUES (?,?,?,?,?,?)", rows
            )
            con.executemany(
                "INSERT OR IGNORE INTO speakers (record_id, idx) VALUES (?,?)", [(rid, i) for i in {r[3] for r in rows}]
            )
            self._cite_anew(con, rid, before, echoes)
            self._flag_anew(con, rid, echoes)
            con.execute(
                "UPDATE records SET audio = 'kept', stale = 0, gist = iif(?, gist, ''),"
                " continued_at = iif(?, ?, continued_at), noisy = iif(?, max(noisy, ?), ?), joined_ms = 0 WHERE id = ?",
                (joined, joined, now(), joined, buried, buried, rid),
            )
            # Papers made before the talk went on stay until a person asks for them again
            sheets = [] if joined else store.db.all("SELECT id FROM sheets WHERE record_id = ?", rid)
            self._hand_on(con, job, ["note"], [s["id"] for s in sheets])
        self._wake["writing"].set()
        store.drop_file(rid, "live")
        store.drop_file(rid, "upload")

    def _hand_on(self, con: Any, job: dict[str, Any], kinds: list[str], sheets: Sequence[int] = ()) -> None:
        """End a speech job and queue what follows, in one step with what it wrote. Done twice after a restart, it
        would no longer know that it only had to add a part."""
        rid = job["record_id"]
        con.execute("DELETE FROM jobs WHERE id = ?", (job["id"],))
        for kind in (["listen"] if self.store.cfg.second != "off" else []) + kinds:
            self.add(rid, kind)
        for sheet in sheets:
            self.add(rid, "sheet", sheet)
        self.add(rid, "passages")

    def drop_audio(self, record_id: str) -> None:
        """Delete the sound. If a new part goes with it, what gave way to that part is written after all."""
        if self.store.drop_audio(record_id):
            if not self.store.db.value("SELECT 1 FROM items WHERE record_id = ? AND sheet = 0", record_id):
                self.add(record_id, "note")
            self.add(record_id, "passages")

    def _save_sound(self, record: dict[str, Any], samples: np.ndarray, joined: int) -> None:
        """The mp3 for listening. After `joined` the new sound is put behind the old, which is not encoded again."""
        store, rid = self.store, record["id"]
        if store.has_file(rid, "play") and not joined:
            return
        temporary = "play.new"
        store.drop_file(rid, temporary)
        with store.sealed(record, temporary, create=True) as f:
            if joined:
                with store.sealed(record, "play") as old:
                    # Up to there and no further: a run that was cut off may have added the new part already
                    for chunk in old.read(0, joined * MP3_PER_MS):
                        f.append(chunk)
            new = samples[joined * RATE // 1000 :]
            for chunk in encode_mp3(new) if len(new) else ():
                f.append(chunk)
            f.sync()
        store._path(rid, temporary).rename(store._path(rid, "play"))

    def _nothing_new(self, record: dict[str, Any], job: dict[str, Any], samples: np.ndarray) -> None:
        """Nobody spoke after the record was continued: what was written stays, and the sound is kept."""
        store, rid, joined = self.store, record["id"], record["joined_ms"]
        self._save_sound(record, samples, joined)
        with store.db.write() as con:
            self._still(con, job)
            store.forget_from(con, rid, joined)  # what was written along
            store.touch(rid, status=READY, step="", progress=1, duration_ms=len(samples) * 1000 // RATE, joined_ms=0)
            written = store.db.value("SELECT 1 FROM items WHERE record_id = ? AND sheet = 0", rid)
            self._hand_on(con, job, [] if written else ["note"])  # without a note it had failed before
        self._wake["writing"].set()
        store.drop_file(rid, "live")

    def listen(self, record: dict[str, Any], job: dict[str, Any]) -> bool | None:
        """Hear the talk again with another model, and mark where the numbers differ.

        A misheard number is written down like any other, and the note repeats it faithfully. Only the sound
        can tell, and two models seldom mishear it in the same way.
        """
        store, rid = self.store, record["id"]
        waiting = "SELECT * FROM utterances WHERE record_id = ? AND other IS NULL ORDER BY start_ms, id LIMIT ?"
        if self.desk.second is None or not store.db.one(waiting, rid, 1):
            return None
        sound = to_float(self._samples(record))
        fixes = store.corrections()
        while rows := store.db.all(waiting, rid, store.cfg.asr_at_once):
            if self._stop.is_set() or store.db.value("SELECT 1 FROM jobs WHERE kind = 'speech'") or self._wanted(job):
                return False
            # Without the words of the place: some models write them down where nobody said them.
            again = [
                self.desk.submit(
                    sound[max(0, r["start_ms"] - PAD_MS) * RATE // 1000 : (r["end_ms"] + PAD_MS) * RATE // 1000],
                    (),
                    SECOND,
                    record["other_language"],
                )
                for r in rows
            ]
            for row, future in zip(rows, again, strict=True):
                text = correct(future.result(), fixes) or SILENCE
                with store.db.write() as con:
                    self._still(con, job)
                    store.heard_again(rid, row, text)
        return None

    def _cite_anew(self, con: Any, rid: str, before: dict[int, tuple[int, int]], echoes: list[Echo]) -> None:
        """Answers given earlier, often while recording, point to words that now have other numbers."""
        after = self.store.db.all("SELECT id, start_ms, end_ms FROM utterances WHERE record_id = ?", rid)

        def same(old: int) -> list[int]:
            if old not in before:
                return [old] if any(u["id"] == old for u in after) else []
            for back in (0, *distances(sum(before[old]) // 2, echoes)):  # or where the same words are written
                a, b = (ms - back for ms in before[old])
                shared = {u["id"]: min(b, u["end_ms"]) - max(a, u["start_ms"]) for u in after}
                shortest = {u["id"]: min(b - a, u["end_ms"] - u["start_ms"]) for u in after}
                if found := [i for i, ms in shared.items() if ms > 0 and ms * 2 >= shortest[i]]:
                    return found
            return []

        for q in self.store.db.all("SELECT id, answer FROM questions WHERE record_id = ?", rid):
            answer = json.loads(q["answer"])
            for line in answer:
                line["cites"] = sorted({new for old in line["cites"] for new in same(old)})
            con.execute("UPDATE questions SET answer = ? WHERE id = ?", (dumps(answer), q["id"]))

    def _flag_anew(self, con: Any, rid: str, echoes: list[Echo]) -> None:
        """A mark is for the words just before it. If they are written where they were heard first, it goes there."""
        rows = self.store.db.all("SELECT start_ms, end_ms FROM utterances WHERE record_id = ?", rid)
        marks = self.store.db.all("SELECT id, at_ms FROM notes WHERE record_id = ? AND kind = 'flag'", rid)
        for flag in marks if echoes else ():
            ways = [flag["at_ms"]]  # as it is, or as far back as what was said within the last seconds
            for before in range(0, MARK_MS, 500):
                ways += [flag["at_ms"] - back for back in distances(flag["at_ms"] - before, echoes)]
            for at in ways:
                if any(r["start_ms"] <= at <= r["end_ms"] + MARK_MS for r in rows):
                    con.execute("UPDATE notes SET at_ms = ? WHERE id = ?", (at, flag["id"]))
                    break

    # ---- transcript to note

    def note(self, record: dict[str, Any], job: dict[str, Any]) -> None:
        store, rid = self.store, record["id"]
        if record["other_language"]:
            self._translate(record, job, self._progress(rid, "translate"))
        report = self._progress(rid, "note")
        form = json.loads(record["template"])
        self._guess(rid, form, transcript_lines(store, rid, guesses=False)[0])
        note, ids = self._write(record, form, report)
        with store.db.write() as con:
            self._still(con, job)
            self._save_items(con, rid, 0, note, ids)
            con.execute(
                "UPDATE records SET gist = ?, stale = 0, status = ?, step = '', progress = 1, error = '',"
                " title = CASE WHEN titled = 1 THEN title WHEN ? != '' THEN ? WHEN unsaid = 1 THEN ? ELSE title END,"
                " unsaid = 0, updated_at = ? WHERE id = ?",
                (note.gist, READY, note.title, note.title, untitled(form), now(), rid),
            )

    def sheet(self, record: dict[str, Any], job: dict[str, Any]) -> None:
        """Another paper from the same talk."""
        number = job["sheet"]
        form = self.store.db.value("SELECT template FROM sheets WHERE id = ?", number)
        if not form:
            raise Outdated
        rid = record["id"]
        letter = json.loads(form)["tone"] == "letter"
        said, ids_said = self._said(rid, letter)
        note, ids = self._write(record, json.loads(form), another=True)
        with self.store.db.write() as con:
            self._still(con, job)
            # People go on correcting while this is written
            changed = self._said(rid, letter)[0] != said
            hidden = {
                r["id"] for r in self.store.db.all("SELECT id FROM utterances WHERE record_id = ? AND hidden = 1", rid)
            }
            self._save_items(con, record["id"], number, note, ids)
            con.execute(
                "UPDATE sheets SET gist = ?, stale = ?, unsaid = ?, error = '' WHERE id = ?",
                (note.gist, int(changed), int(bool(hidden & ids_said)), number),
            )

    def _said(self, rid: str, letter: bool) -> tuple[Any, set[int]]:
        """All that a paper is written from, to tell whether it has changed since, and the utterances in it."""
        lines, ids = transcript_lines(self.store, rid)
        said = [(ids[x.number], x.speaker, x.text) for x in lines]
        return (said, checked_lines(self.store, rid) if letter else None), set(ids.values())

    def _write(
        self,
        record: dict[str, Any],
        form: dict[str, Any],
        report: Callable[[float], None] = lambda _: None,
        another: bool = False,
    ) -> tuple[Note, dict[int, list[int]]]:
        store, rid = self.store, record["id"]
        # What leaves the house is made only from lines that a person has approved.
        from_note = another and form["tone"] == "letter"
        if from_note:
            lines, behind = checked_lines(store, rid)
            if not lines:
                raise WriterError(UNCHECKED)
        else:
            lines, ids = transcript_lines(store, rid)
            behind = {n: [i] for n, i in ids.items()}
        memos = store.db.all("SELECT text FROM notes WHERE record_id = ? AND kind = 'memo' ORDER BY at_ms", rid)
        folders = store.db.all(
            "SELECT f.about FROM folders f JOIN folder_records r ON r.folder_id = f.id WHERE r.record_id = ?", rid
        )
        note = write_note(
            self.writer,
            form["sections"],
            lines,
            context="\n".join(filter(None, [record["context"], *(f["about"] for f in folders)])),
            memos=[m["text"] for m in memos],
            terms=[t["word"] for t in store.terms()],
            tone=form["tone"],
            from_note=from_note,
            progress=report,
        )
        return note, behind

    def _save_items(self, con: Any, rid: str, sheet: int, note: Note, behind: dict[int, list[int]]) -> None:
        # Lines that a person wrote or changed stay as they are.
        mine = "record_id = ? AND sheet = ?"
        kept = {
            (r["section"], r["text"])
            for r in self.store.db.all(f"SELECT section, text FROM items WHERE {mine} AND edited = 1", rid, sheet)
        }
        con.execute(f"DELETE FROM items WHERE {mine} AND edited = 0", (rid, sheet))
        con.executemany(
            "INSERT INTO items (record_id, sheet, section, pos, text, extra, cites, flags) VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    rid,
                    sheet,
                    i.section,
                    pos,
                    i.text,
                    dumps(i.extra),
                    dumps(sorted({u for c in i.cites for u in behind[c]})),
                    dumps(i.flags),
                )
                for pos, i in enumerate(note.items)
                if (i.section, i.text) not in kept
            ],
        )

    def passages(self, record: dict[str, Any], job: dict[str, Any]) -> bool:
        store, rid, begin = self.store, record["id"], job["done_ms"]
        lines, ids = transcript_lines(store, rid)
        if len(lines) < 6 and not begin:
            return True
        start = {
            r["id"]: r["start_ms"] for r in store.db.all("SELECT id, start_ms FROM utterances WHERE record_id = ?", rid)
        }
        first = next((x.number for x in lines if start[ids[x.number]] >= begin), None)
        if first is None:  # the rest was hidden meanwhile
            return True
        end = None
        for found, last in find_passages(self.writer, lines, first, lambda: not self._gives_way(job)):
            end = start[ids[last + 1]] if last < len(lines) else None
            with store.db.write() as con:
                self._still(con, job)
                # All the rest, so that headings of an earlier text never stand beside new ones
                con.execute("DELETE FROM passages WHERE record_id = ? AND start_ms >= ?", (rid, begin))
                for p in found:
                    save_passage(con, rid, start[ids[p.first]], p, ids)
                self._done_to(con, job, end)
            if end is not None:
                begin = end
        return end is None

    def _translate(
        self, record: dict[str, Any], job: dict[str, Any], report: Callable[[float], None] = lambda _: None
    ) -> bool:
        """Every line that has no translation yet. False: something else goes first."""
        db = self.store.db
        rows = db.all(
            "SELECT * FROM utterances WHERE record_id = ? AND translated = '' AND start_ms >= ? ORDER BY start_ms, id",
            record["id"],
            job["done_ms"],
        )
        for i in range(0, len(rows), FEW):
            some = {r["id"]: r["text"] for r in rows[i : i + FEW]}
            end = rows[i + FEW]["start_ms"] if i + FEW < len(rows) else None
            done = translate(self.writer, [Line(n, "", text) for n, text in some.items()], record["other_language"])
            with db.write() as con:
                self._still(con, job)
                for n, text in done.items():
                    con.execute("UPDATE utterances SET translated = ? WHERE id = ? AND text = ?", (text, n, some[n]))
                if job["kind"] == "translation":
                    self._done_to(con, job, end)
            report((i + FEW) / len(rows))
            if job["kind"] == "translation" and end is not None and self._gives_way(job):
                return False
        return True

    def _guess(self, rid: str, form: dict[str, Any], lines: list[Line]) -> None:
        # Someone with a name can still be the answer, so everyone who speaks is listed.
        names = speaker_names(self.store.db, rid, guesses=False)
        if not form["roles"] or not lines or all(names.values()):
            return
        called = {i: speaker_label(i, names) for i in names}
        roles, speakers = (list(dict.fromkeys(some)) for some in (form["roles"], called.values()))
        try:
            guesses = guess_roles(self.writer, roles, lines, speakers)
        except WriterError as e:  # only a suggestion, so the note goes on without it
            log.warning("No guess at who is who: %s", e)
            guesses = {}
        with self.store.db.write() as con:
            con.execute("UPDATE speakers SET guess = '' WHERE record_id = ?", (rid,))
            con.executemany(
                "UPDATE speakers SET guess = ? WHERE record_id = ? AND idx = ? AND name = ''",
                [(guesses.get(called[i], ""), rid, i) for i in names if not names[i]],
            )

    # ---- clean-up

    def _sweep_loop(self) -> None:
        while not self._stop.wait(5):
            try:
                self.sweep()
            except Exception:
                log.exception("Clean-up failed")
            for _ in range(6):
                if self._stop.wait(600):
                    return
                try:
                    if self.sso:  # what it gives to ask with is often good for half an hour only
                        self.sign_out_gone()
                except Exception:
                    log.exception("Could not ask who has left the company")

    def sweep(self) -> None:
        """Apply the storage periods the administrator chose. They count from the day a talk came in, or its
        latest part: the recording may be much older."""
        db, days = self.store.db, self.store.settings()
        old = lambda key: now() - days[key] * 86400  # noqa: E731
        for r in db.all("SELECT id FROM records WHERE deleted_at < ?", old("trash_days")):
            self._clean(r["id"], "record_delete", "휴지통 보관 기간 지남")
        # Paused may be a lost connection, or an old record that is being continued today
        idle = f"status NOT IN ('working', 'recording') AND NOT (status = 'paused' AND updated_at > {now() - 86400})"
        since = "max(created_at, continued_at)"
        for r in db.all(
            f"SELECT id FROM records WHERE status = ? AND joined_ms > 0 AND {idle} AND {since} < ?",
            PAUSED,
            max((old(k) for k in ("record_days", "audio_days") if days[k]), default=0),
        ):
            self.add(r["id"], "speech")  # left open: the new part is written down first
        # A new part that could not be written down came in just now, however old the rest is
        since = f"iif(joined_ms > 0, max({since}, updated_at), {since})"
        if days["record_days"]:
            for r in db.all(f"SELECT id FROM records WHERE {since} < ? AND {idle}", old("record_days")):
                self._clean(r["id"], "record_delete", "기록 보관 기간 지남")
        if days["audio_days"]:
            for r in db.all(
                f"SELECT id, status, joined_ms FROM records WHERE {since} < ? AND audio != 'deleted' AND {idle}",
                old("audio_days"),
            ):
                self._clean(r["id"], "audio_delete", "음성 보관 기간 지남")
                if r["status"] != READY and not r["joined_ms"]:  # never written down, and now it cannot be
                    self.store.touch(r["id"], status=FAILED, error="처리하지 못한 채 음성 보관 기간이 지났습니다.")
        # Made for a file that never came: the page lost its connection before it could take the record back
        for r in db.all(
            "SELECT id FROM records r WHERE status = ? AND updated_at < ?"
            " AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.record_id = r.id)",
            NEW,
            now() - 86400,
        ):
            if not self.store.has_file(r["id"], "live"):
                self.store.destroy(r["id"])
        # Headings that got halfway, for a day
        db.run("DELETE FROM jobs WHERE tries < 0 AND created_at < ?", now() - 86400)
        db.run("UPDATE jobs SET tries = 0 WHERE tries < 0")
        self._wake["writing"].set()
        # Translations that failed, because the writer was away for example
        for r in db.all(
            "SELECT id FROM records r WHERE other_language != '' AND status = 'ready' AND updated_at > ?"
            " AND EXISTS (SELECT 1 FROM utterances u WHERE u.record_id = r.id AND u.translated = '')",
            now() - 86400,
        ):
            self.add(r["id"], "translation")
        db.run("DELETE FROM sessions WHERE seen_at < ?", now() - self.store.cfg.session_hours * 3600)
        # What no program came for, and the traces of what was taken
        db.run("DELETE FROM outbox WHERE sent_at < ?", now() - 7 * 86400)
        self.sign_out_gone()

    def sign_out_gone(self) -> None:
        """People who left the company, and those of a sign-in that was turned off: nobody checks on them any more."""
        db = self.store.db
        for on, kind in ((self.directory, "NOT LIKE"), (self.sso, "LIKE")):
            if not on:
                db.run(
                    "DELETE FROM sessions WHERE user_id IN"
                    f" (SELECT id FROM users WHERE directory != '' AND directory {kind} '{KIND}%')"
                )
        try:
            for user in sign_out_gone(db, self.directory) if self.directory else []:
                audit.log(db, user, "logout", detail="회사 계정이 없어지거나 막힘")
            for user in sign_out_refused(db, self.sso, self.store.cfg.session_hours) if self.sso else []:
                # The server does not say which: blocked, signed out over there, or away for too long
                audit.log(db, user, "logout", detail="회사 로그인 서버에서 로그인이 끝남")
        except (RuntimeError, OSError) as e:
            log.error("Could not ask who has left the company: %s", e)

    def _clean(self, record_id: str, action: str, why: str) -> None:
        self.recorded(record_id, False)
        try:
            (self.store.destroy if action == "record_delete" else self.drop_audio)(record_id)
            audit.log(self.store.db, None, action, record_id, why)
        except Exception:  # one stubborn record must not keep the others
            log.exception("Could not clean up record %s", record_id)
