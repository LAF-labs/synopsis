"""The same talk recorded by two pages: the sound is kept twice, the words are written once."""

import json
import struct
from pathlib import Path

import numpy as np
import pytest
from conftest import settle, start
from synopsis.audio import BYTES_PER_MS, RATE, decode, to_float
from synopsis.speech.again import first_time, heard_before

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture(scope="module")
def talk() -> np.ndarray:
    return to_float(decode([(EXAMPLES / "clinic.mp3").read_bytes()]))


def cut(sound: np.ndarray, start: float, end: float) -> np.ndarray:
    return sound[int(start * RATE) : int(end * RATE)]


def second_microphone(sound: np.ndarray) -> np.ndarray:
    """Further away, half a sample later, dull, and with noise of its own."""
    room = np.random.default_rng(3)
    echo = room.standard_normal(3000) * np.exp(-np.arange(3000) / 500) * 0.05
    echo[0] = 1
    heard = np.convolve((sound[:-1] + sound[1:]) / 2, echo)[: len(sound)]
    return (0.3 * (heard + room.standard_normal(len(heard)) * heard.std() * 0.2)).astype(np.float32)


def test_what_both_heard_is_found(talk):
    """The first page has seconds 5 to 40, and the second went on from 20."""
    there = np.concatenate([cut(talk, 0, 5), cut(talk, 20, 60)])
    held = second_microphone(cut(talk, 5, 40))
    begin = len(there) * 1000 // RATE
    [(a, b, back)] = heard_before(np.concatenate([there, held]), begin, begin + 35_000)
    assert begin + 14_900 <= a <= begin + 16_500 and begin + 34_000 <= b <= begin + 35_000
    assert abs(back - (begin + 15_000 - 5_000)) <= 50


def test_what_only_one_heard_is_not(talk):
    half = len(talk) // RATE // 2
    assert heard_before(talk, half * 1000, len(talk) * 1000 // RATE) == []
    assert heard_before(np.zeros(RATE * 20, np.float32), 10_000, 20_000) == []
    assert heard_before(talk, 0, 10_000) == [] and heard_before(talk, 10_000, 10_200) == []


def test_a_moment_is_traced_back_to_where_it_was_first():
    echoes = [(10_000, 20_000, 8000), (30_000, 40_000, 15_000)]
    assert [first_time(ms, echoes) for ms in (5000, 12_000, 25_000, 31_000, 36_000)] == [0, 8000, 0, 23_000, 15_000]


def record_twice(client, sound: np.ndarray, tell: bool = True, faint: tuple[int, int] = (20, 20)) -> dict:
    """One page is cut off after 5 seconds and holds on to 5-40. Another records 20-60 and is taken over from.
    What it hears from second `faint[0]` to `faint[1]` is hardly there."""
    pcm = (sound * 32767).astype(np.int16)
    second = pcm.copy()
    second[faint[0] * RATE : faint[1] * RATE] //= 30
    rid = start(client)

    def send(page: str, part: np.ndarray, carried: bool = False) -> None:
        with client.websocket_connect(f"/api/records/{rid}/live?page={page}") as ws:
            at, data = ws.receive_json()["bytes"], part.tobytes()
            if carried:
                for wrong in ("[]", "no", '{"carried":[5]}', '{"carried":["a",{}]}', '{"carried":[9,3]}'):
                    ws.send_text(wrong)
                ws.send_text(f'{{"carried":[{at},{at + len(data)}]}}')
            for i in range(0, len(data), 640_000):
                ws.send_bytes(struct.pack("<Q", at + i) + data[i : i + 640_000])
                while (m := ws.receive_json())["type"] != "saved":
                    pass
            assert m["bytes"] == at + len(data)

    send("one", cut(pcm, 0, 5))
    send("two", cut(second, 20, 60))
    send("three", cut(pcm, 5, 40), carried=tell)
    size = (5 + 40 + 35) * 1000 * BYTES_PER_MS
    assert client.post(f"/api/records/{rid}/finish", json={"bytes": size}).status_code == 200
    return settle(client, rid)


def test_the_words_are_written_once_and_the_sound_is_whole(boss, svc, talk):
    twice, once = (record_twice(boss, talk, tell) for tell in (False, True))
    assert twice["duration_ms"] == once["duration_ms"] == 80_000
    late = lambda r: [u for u in r["utterances"] if u["end_ms"] > 45_000 + 17_000]  # noqa: E731
    assert len(late(twice)) >= 6 and not [u for u in late(once) if u["end_ms"] < 79_000]
    own = [u for u in once["utterances"] if 45_000 <= u["start_ms"] < 60_000]
    assert own[0]["start_ms"] <= 45_100 and own[-1]["end_ms"] >= 60_000  # what the second page missed

    # Written down again from the mp3, it still knows
    assert boss.post(f"/api/records/{once['id']}/transcribe", json={}).status_code == 200
    again = settle(boss, once["id"])
    assert len(late(again)) <= 1 and len(again["utterances"]) <= len(once["utterances"]) + 1
    boss.delete(f"/api/records/{once['id']}/audio")
    assert svc.db.value("SELECT count(*) FROM carried") == 0


def test_what_the_other_page_heard_too_faintly_is_written_after_all(boss, svc, talk, monkeypatch):
    write = svc.desk._engine.transcribe
    faint = lambda x: np.abs(x).mean() < 0.003  # noqa: E731
    monkeypatch.setattr(svc.desk._engine, "transcribe", lambda x, *a, **k: "" if faint(x) else write(x, *a, **k))
    record = record_twice(boss, talk, faint=(25, 35))
    lines = [(u["start_ms"], u["end_ms"]) for u in record["utterances"]]
    assert not [x for x in lines if x[0] >= 11_000 and x[1] <= 19_000]  # seconds 25 to 35 of the talk, as heard second
    late = [x for x in lines if x[1] > 62_000 and x[0] < 79_000]
    assert late and late[0][0] <= 66_500 and late[-1][1] >= 73_500  # and as heard by the page that came back
    assert all(a >= 64_000 and b <= 76_000 for a, b in late)


def test_an_answer_goes_on_pointing_at_the_words(boss, svc, talk, monkeypatch):
    """It was given while recording, from captions of sound that turned out to be a repetition."""
    finish = svc.workers.speech

    def asked_before(record, job):
        caption = (
            "INSERT INTO utterances (record_id, start_ms, end_ms, text, heard) VALUES (?, 70000, 72000, '네', '네')"
        )
        cited = svc.db.run(caption, record["id"])
        answer = [{"text": "네", "cites": [cited]}]
        svc.db.run(
            "INSERT INTO questions (record_id, user_id, question, answer, created_at) VALUES (?,?,?,?,0)",
            record["id"],
            record["owner_id"],
            "언제요?",
            json.dumps(answer),
        )
        finish(record, job)

    monkeypatch.setattr(svc.workers, "speech", asked_before)
    record = record_twice(boss, talk)
    [cited] = json.loads(svc.db.value("SELECT answer FROM questions"))[0]["cites"]
    line = next(u for u in record["utterances"] if u["id"] == cited)
    assert line["start_ms"] <= 16_000 < line["end_ms"]  # second 31 of the talk, where it was heard first
