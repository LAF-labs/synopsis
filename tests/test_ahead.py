"""A recording is written down while it goes on. The record must read as if it had not been."""

import hashlib
import struct
import threading

import numpy as np
import pytest
from conftest import settle, start, until
from synopsis import work
from synopsis.speech import ahead, vad
from synopsis.speech.asr import AHEAD, BATCH
from synopsis.speech.diarize import Nemotron

RATE = 16000


class Ear:
    """Speech is what is not silent, and ends with 300 ms of silence."""

    def __init__(self, cfg, max_seconds, silence=0.6):
        self.sound, self.at, self.speaking = np.zeros(0, np.float32), 0, False

    def feed(self, samples, last=False):
        self.sound, out, step = np.concatenate([self.sound, samples]), [], RATE * 3 // 10
        while len(self.sound) - self.at >= step:
            loud = np.abs(self.sound[self.at : self.at + step]).max() > 0.01
            if loud and not self.speaking:
                self.began = self.at
            if self.speaking and (not loud or self.at - self.began > 15 * RATE):
                out.append((self.began, self.sound[self.began : self.at]))
                self.began = self.at
            self.speaking, self.at = bool(loud), self.at + step
        return out

    def finish(self):
        return [(self.began, self.sound[self.began :])] if self.speaking else []


class Follower:
    """Another person speaks every seven seconds. Known ten seconds at a time."""

    def __init__(self):
        self.sound, self.reached_ms = np.zeros(0, np.float32), 0

    def feed(self, samples):
        self.sound = np.concatenate([self.sound, samples])
        self.reached_ms = len(self.sound) // 160_000 * 10_000

    def finish(self):
        self.reached_ms = len(self.sound) // 16

    def turns(self):
        return [(a, min(a + 7000, self.reached_ms), a // 7000 % 2) for a in range(0, self.reached_ms, 7000)]


class Voices(Nemotron):
    def __init__(self):
        pass

    def final(self):
        return Follower()


class Engine:
    name = "시험용 받아쓰기"
    broken = False

    def transcribe(self, samples, terms, other_language=""):
        if self.broken:
            raise RuntimeError
        return "말 " + hashlib.sha256(samples.tobytes()).hexdigest()[:12]


def talk(seconds: int, seed: int = 0) -> bytes:
    """Sentences of one to nine seconds with short and long breaks."""
    random, sound, at = np.random.default_rng(seed), np.zeros(seconds * RATE, np.int16), 0
    while at < len(sound):
        end = at + int(random.uniform(1, 9) * RATE)
        sound[at:end] = random.integers(-3000, 3000, len(sound[at:end]))
        at = end + int(random.choice([0.4, 0.9, 3]) * RATE)
    return sound.tobytes()


@pytest.fixture
def asked(svc, monkeypatch) -> list[int]:
    """The kinds of the requests to the speech model."""
    monkeypatch.setattr(work, "voiced", vad.voiced)
    monkeypatch.setattr(vad, "Ear", Ear)
    monkeypatch.setattr(ahead, "Ear", Ear)
    for module in (work, ahead):
        monkeypatch.setattr(module, "make_diarizer", lambda cfg: Voices())
    svc.desk._engine = Engine()
    kinds, submit = [], svc.desk.submit

    def spy(samples, terms=(), priority=BATCH, other_language=""):
        kinds.append(priority)
        return submit(samples, terms, priority, other_language)

    monkeypatch.setattr(svc.desk, "submit", spy)
    return kinds


def send(boss, svc, rid: str, data: bytes, prepared: bool = True) -> None:
    with boss.websocket_connect(f"/api/records/{rid}/live") as ws:
        have = ws.receive_json()["bytes"]
        for i in range(0, len(data), 640_000):
            ws.send_bytes(struct.pack("<Q", have + i) + data[i : i + 640_000])
            while ws.receive_json()["type"] != "saved":
                pass
        at_work = svc.workers._prepared[rid]
        size = have + len(data)
        until(lambda: not prepared or (at_work._idle and (at_work._read + ahead.STEP > size or not at_work._follower)))


def finished(boss, rid: str) -> list[tuple]:
    assert boss.post(f"/api/records/{rid}/finish", json={}).status_code == 200
    return [(u["start_ms"], u["end_ms"], u["speaker"], u["text"]) for u in settle(boss, rid)["utterances"]]


def plain(boss, svc, rid: str, data: bytes, monkeypatch) -> list[tuple]:
    with monkeypatch.context() as m:
        m.setattr(ahead.Ahead, "_run", lambda self: None)
        send(boss, svc, rid, data, prepared=False)
        return finished(boss, rid)


def test_a_record_reads_the_same_and_little_is_left_at_the_end(boss, svc, asked, monkeypatch):
    data = talk(120)
    before = plain(boss, svc, start(boss), data, monkeypatch)
    whole = asked.count(BATCH)
    assert len(before) > 15 and AHEAD not in asked
    asked.clear()
    rid = start(boss)
    send(boss, svc, rid, data)
    assert finished(boss, rid) == before
    assert asked.count(BATCH) + asked.count(AHEAD) == whole  # nothing is asked twice
    assert asked.count(BATCH) < whole / 3
    assert not svc.workers._prepared


def test_after_a_break_or_a_restart_it_begins_again_with_what_is_stored(boss, svc, app, asked, monkeypatch):
    data = talk(100, 1)
    before = plain(boss, svc, start(boss), data, monkeypatch)
    rid = start(boss)
    send(boss, svc, rid, data[:1_000_000])
    send(boss, svc, rid, data[1_000_000:2_000_000])
    app.state.live.close(rid)
    assert not svc.workers._prepared
    asked.clear()
    send(boss, svc, rid, data[2_000_000:])
    assert finished(boss, rid) == before
    assert 0 < asked.count(BATCH) < asked.count(AHEAD)


def test_a_recording_that_goes_on_is_written_from_there(boss, svc, asked, monkeypatch):
    first, more, read = talk(40, 2), talk(100, 3), []
    for way in (plain, None):
        rid = start(boss)
        send(boss, svc, rid, first)
        finished(boss, rid)
        body = {"consent": {"told": True}}
        assert boss.post(f"/api/records/{rid}/continue", json=body).status_code == 200
        asked.clear()
        if way:
            read.append(plain(boss, svc, rid, more, monkeypatch))
        else:
            send(boss, svc, rid, more)
            read.append(finished(boss, rid))
            assert 0 < asked.count(BATCH) < asked.count(AHEAD)
    assert read[0] == read[1]


def test_trouble_costs_only_time(boss, svc, asked, monkeypatch):
    data = talk(60, 4)
    before = plain(boss, svc, start(boss), data, monkeypatch)
    rid = start(boss)
    svc.desk.engine.broken = True
    send(boss, svc, rid, data)
    svc.desk.engine.broken = False
    assert finished(boss, rid) == before

    rid = start(boss)
    send(boss, svc, rid, data)
    svc.workers._prepared[rid]._hash.update(b"other")  # another sound than the one that is stored
    assert finished(boss, rid) == before


def test_nothing_of_it_stays_behind(boss, svc, asked):
    at_work = lambda: [t for t in threading.enumerate() if t.name == "ahead"]  # noqa: E731
    until(lambda: not at_work())
    left = start(boss)  # nobody ends it, and the time that recordings are kept runs out
    send(boss, svc, left, talk(30, 6))
    assert at_work()
    svc.workers._clean(left, "record_delete", "")
    until(lambda: not at_work())

    rid = start(boss)
    send(boss, svc, rid, talk(30, 7))
    finished(boss, rid)
    assert boss.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}}).status_code == 200
    with boss.websocket_connect(f"/api/records/{rid}/live") as ws:
        ws.receive_json()
    svc.workers.add(rid, "speech")  # as at the end of the day, with nothing new in it
    settle(boss, rid)
    until(lambda: not at_work() and not svc.workers._prepared)


def test_it_waits_while_a_model_writes(boss, svc, asked):
    svc.writer.busy = True
    rid = start(boss)
    send(boss, svc, rid, talk(60, 5), prepared=False)
    until(lambda: svc.workers._prepared[rid]._read)
    assert AHEAD not in asked
    svc.writer.busy = False
    until(lambda: AHEAD in asked)
    boss.delete(f"/api/records/{rid}")
    assert not svc.workers._prepared
