"""The same talk recorded by two pages: the sound is kept twice, the words are written once."""

import json
import struct
from pathlib import Path

import numpy as np
import pytest
from conftest import settle, start
from synopsis.audio import BYTES_PER_MS, RATE, decode, to_float
from synopsis.speech.again import distances, heard_before, mark, missed, whole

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


def test_a_word_said_over_the_other_is_kept(talk):
    """Two seconds in the middle of what both heard, the person next to the first page says something else."""
    held = second_microphone(cut(talk, 5, 40))
    held[20 * RATE : 22 * RATE] += cut(talk, 80, 82) * 1.5
    there = np.concatenate([cut(talk, 0, 5), cut(talk, 20, 60)])
    begin = len(there) * 1000 // RATE
    echoes = heard_before(np.concatenate([there, held]), begin, begin + 35_000)
    assert not [e for e in echoes if e[0] < begin + 21_200 and e[1] > begin + 20_800]
    assert sum(b - a for a, b, _ in echoes) >= 14_000


def test_what_only_one_heard_is_not(talk):
    half = len(talk) // RATE // 2
    assert heard_before(talk, half * 1000, len(talk) * 1000 // RATE) == []
    assert heard_before(np.zeros(RATE * 20, np.float32), 10_000, 20_000) == []
    assert heard_before(talk, 0, 10_000) == [] and heard_before(talk, 10_000, 10_200) == []


def test_a_moment_is_traced_back_to_where_it_was_first():
    echoes = [(10_000, 20_000, 8000), (30_000, 40_000, 15_000)]
    assert [distances(ms, echoes) for ms in (5000, 12_000, 31_000, 36_000)] == [[], [8000], [15_000, 23_000], [15_000]]


def speech(*stretches: tuple[int, int]) -> np.ndarray:
    """A speaker map of 20 seconds."""
    floor = np.full(1000, -1, np.int16)
    for a, b in stretches:
        floor[a // 20 : b // 20] = 0
    return floor


def stretches(floor: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[-1], floor, [-1]]))) * 20
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def test_a_sentence_heard_before_in_part_is_written_whole():
    floor = speech((10_000, 12_000), (13_000, 15_000), (16_000, 18_000))
    # Two distances, as clocks drift apart, are one stretch
    assert whole(floor, [(11_000, 14_000, 9000), (14_000, 17_000, 9010)]) == [
        (12_000, 14_000, 9000),
        (14_000, 16_000, 9010),
    ]
    assert whole(floor, [(12_500, 15_500, 9000)]) == [(12_500, 15_500, 9000)]
    assert whole(floor, [(13_100, 14_900, 9000)]) == []


def test_only_whole_words_are_made_up_for():
    floor = speech((10_000, 12_000), (13_000, 13_200), (14_000, 16_000))
    there = np.zeros(1000, bool)
    mark(there, [(1000, 2500), (5000, 6000)])  # with 300 ms around it
    again = missed(floor, [(10_000, 16_000, 9000)], there)
    assert stretches(again) == [(13_000, 13_200), (15_320, 16_000)]


def record_twice(
    client, sound: np.ndarray, tell: bool = True, faint: tuple[int, int] = (20, 20), third: bool = False
) -> dict:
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
    if third:
        send("four", cut(pcm, 22, 40), carried=True)
    size = (5 + 40 + 35 + third * 18) * 1000 * BYTES_PER_MS
    assert client.post(f"/api/records/{rid}/finish", json={"bytes": size}).status_code == 200
    return settle(client, rid)


def test_the_words_are_written_once_and_the_sound_is_whole(boss, svc, talk):
    twice, once = (record_twice(boss, talk, tell) for tell in (False, True))
    assert twice["duration_ms"] == once["duration_ms"] == 80_000
    late = lambda r: [u for u in r["utterances"] if u["start_ms"] > 62_600]  # the sentence at the edge is written whole  # noqa: E731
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
    late = [x for x in lines if 62_600 < x[0] < 77_000]
    assert late and late[0][0] <= 66_500 and late[-1][1] >= 73_500  # and as heard by the page that came back
    assert all(a >= 64_000 and b <= 77_600 for a, b in late)


def test_a_third_page_does_not_write_it_again(boss, svc, talk, monkeypatch):
    write = svc.desk._engine.transcribe
    monkeypatch.setattr(
        svc.desk._engine, "transcribe", lambda x, *a, **k: "" if np.abs(x).mean() < 0.003 else write(x, *a, **k)
    )
    record = record_twice(boss, talk, faint=(25, 35), third=True)
    lines = [(u["start_ms"], u["end_ms"]) for u in record["utterances"]]
    assert [x for x in lines if 64_000 <= x[0] < 76_000] and not [x for x in lines if 81_000 < x[0] < 96_000]


@pytest.mark.parametrize("faint", [False, True])
def test_answers_and_marks_go_on_pointing_at_the_words(boss, svc, talk, monkeypatch, faint):
    """They were made while recording, from captions of sound that turned out to be a repetition."""
    finish, write = svc.workers.speech, svc.desk._engine.transcribe
    if faint:  # the words are written where they were repeated, so everything stays where it is
        monkeypatch.setattr(
            svc.desk._engine, "transcribe", lambda x, *a, **k: "" if np.abs(x).mean() < 0.003 else write(x, *a, **k)
        )

    def asked_before(record, job):
        caption = (
            "INSERT INTO utterances (record_id, start_ms, end_ms, text, heard) VALUES (?, 70000, 72000, '네', '네')"
        )
        answer = [{"text": "네", "cites": [svc.db.run(caption, record["id"])]}]
        svc.db.run(
            "INSERT INTO questions (record_id, user_id, question, answer, created_at) VALUES (?,?,?,?,0)",
            record["id"],
            record["owner_id"],
            "언제요?",
            json.dumps(answer),
        )
        svc.db.run(
            "INSERT INTO notes (record_id, user_id, kind, at_ms, text) VALUES (?, ?, 'flag', 73000, '')",
            record["id"],
            record["owner_id"],
        )
        finish(record, job)

    monkeypatch.setattr(svc.workers, "speech", asked_before)
    record = record_twice(boss, talk, faint=(25, 38) if faint else (20, 20))
    [cited] = json.loads(svc.db.value("SELECT answer FROM questions"))[0]["cites"]
    line = next(u for u in record["utterances"] if u["id"] == cited)
    second = 71_000 if faint else 16_000  # second 31 of the talk
    assert line["start_ms"] <= second < line["end_ms"]
    [mark] = [n["at_ms"] for n in record["notes"]]
    assert abs(mark - second - 2000) < 100
