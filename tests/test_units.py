import asyncio
import io
import itertools
import json
import re
import socket
import tarfile
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fakes import OneByOne
from synopsis import config, netguard
from synopsis.audio import RATE, noisy
from synopsis.cli import models
from synopsis.config import Config, local_time
from synopsis.export import mask
from synopsis.relay import open_way
from synopsis.speech.asr import clean
from synopsis.speech.diarize import FRAME_MS, Pyannote, join_alike, segments, speech_map
from synopsis.speech.models import MODELS
from synopsis.writer.llm import Writer, WriterError
from synopsis.writer.notes import (
    CHANGED,
    Item,
    Line,
    _as_it_happened,
    _relevant,
    _without_repeats,
    split,
    tidy,
    write_note,
)


@pytest.fixture(autouse=True)
def fresh_config(monkeypatch):
    monkeypatch.setattr(config, "_config", None)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8080/v1", "http://10.0.0.5/v1", "http://192.168.0.9:9000", "http://[::1]:80"]
)
def test_private_servers_are_allowed(url):
    assert netguard.require_private(url) == url


@pytest.mark.parametrize("url", ["https://8.8.8.8/v1", "http://[2001:4860:4860::8888]/", "http://0.0.0.0/"])
def test_public_servers_are_refused(url):
    with pytest.raises(netguard.PublicAddressError):
        netguard.require_private(url)


ROOT = Path(__file__).parent.parent


def test_public_servers_need_a_decision(monkeypatch):
    monkeypatch.setenv("SYNOPSIS_ALLOW_PUBLIC_MODELS", "1")
    assert netguard.require_private("https://8.8.8.8/v1")


def test_invented_sentences_are_dropped_only_when_short():
    assert clean("시청해 주셔서 감사합니다.", 1.2) == ""
    assert clean("시청해 주셔서 감사합니다.", 6) != ""
    assert clean(" ... ", 9) == ""
    assert clean("네, 감사합니다.", 1) == "네, 감사합니다."


def test_lost_speech_goes_to_the_nearest_speaker():
    floor = speech_map([(0, 1000, 0), (3000, 4000, 1)], [(0, 1400), (2600, 4000)], 4000)
    assert floor[1300 // FRAME_MS] == 0
    assert floor[2700 // FRAME_MS] == 1
    assert floor[2000 // FRAME_MS] == -1


def test_the_floor_stays_with_whoever_was_speaking():
    floor = speech_map([(0, 2000, 0), (1000, 3000, 1)], [], 3000)
    assert floor[1500 // FRAME_MS] == 0 and floor[2500 // FRAME_MS] == 1


def test_long_speech_is_cut_at_a_quiet_moment():
    floor = np.zeros(60_000 // FRAME_MS, np.int16)
    energy = np.ones(len(floor))
    energy[20_000 // FRAME_MS] = 0
    parts = segments(floor, energy)
    assert parts[0] == (0, 20_000, 0)
    assert all(b - a <= 28_000 for a, b, _ in parts)
    assert parts[-1][1] == 60_000
    assert all(x[1] == y[0] for x, y in itertools.pairwise(parts))


def test_blips_do_not_make_turns():
    floor = np.zeros(200, np.int16)
    floor[100:105] = 1
    assert segments(floor, np.ones(200)) == [(0, 200 * FRAME_MS, 0)]


def test_long_talks_are_split_with_overlap():
    lines = [Line(i, "화자 1", "가나다라마바사" * 10) for i in range(1, 101)]
    parts = split(lines, 2000)
    assert len(parts) > 1
    assert {x.number for p in parts for x in p} == set(range(1, 101))
    assert parts[1][0].number == parts[0][-3].number


def test_long_talks_are_searched_for_the_question():
    lines = [Line(i, "A", "다른 이야기를 길게 하고 있습니다") for i in range(1, 400)]
    lines[250] = Line(251, "B", "보증금은 이억 삼천만 원입니다")
    assert 251 in {x.number for x in _relevant(lines, "보증금이 얼마인가요?", 1000)}


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("900101-1234567", "[주민등록번호]"),
        ("900101 1234567", "[주민등록번호]"),
        ("9001011234567", "[주민등록번호]"),
        ("010 1234 5678", "[휴대전화]"),
        ("02-123-4567", "[전화번호]"),
        ("1234-5678-9012-3456", "[카드번호]"),
        ("a.b@mail.co.kr", "[이메일]"),
        ("110-234-567890", "[계좌번호]"),
        ("공일공 일이삼사 오육칠팔", "[숫자]"),
    ],
)
def test_masks(text, hidden):
    assert mask(f"제 것은 {text} 입니다") == f"제 것은 {hidden} 입니다"


@pytest.mark.parametrize("text", ["혈압 105/65", "2026-12-23", "230,000,000원", "10mg에서 5mg", "이억 삼천만 원"])
def test_leaves_other_numbers(text):
    assert mask(text) == text


def test_tidy_joins_numbers_and_units():
    assert tidy("보증금 2 억 3 천 만 원, 2 주 뒤") == "보증금 2억 3천만 원, 2주 뒤"
    assert tidy("암로디핀 10 mg 유지, 화자 1 확인") == "암로디핀 10mg 유지, 화자 1 확인"


def test_voices_are_joined_down_to_the_number_of_people():
    turns = [(0, 5000, 0), (5000, 9000, 1), (9000, 10000, 2), (10000, 12000, 0)]
    voices = {0: np.array([1.0, 0.0]), 1: np.array([0.0, 1.0]), 2: np.array([0.1, 0.99])}
    assert join_alike(turns, voices, 2) == [(0, 5000, 0), (5000, 9000, 1), (9000, 10000, 1), (10000, 12000, 0)]
    assert {t[2] for t in join_alike(turns, voices, 1)} == {0}


def test_papers_carry_the_local_time():
    assert local_time(1772494200).strftime("%m-%d %H:%M") == "03-03 08:30"  # 2 March, 23:30 UTC


def test_a_writer_that_cannot_be_found_is_a_writer_problem(monkeypatch):
    monkeypatch.setattr(
        "synopsis.netguard.socket.getaddrinfo", lambda *_, **__: (_ for _ in ()).throw(socket.gaierror())
    )
    with pytest.raises(WriterError):
        Writer(Config(llm_url="http://writer:8080/v1")).ask("", "", {})


def test_a_cough_does_not_push_two_people_together():
    turns = [(0, 60_000, 0), (60_000, 60_200, 2), (60_200, 110_000, 1)]
    voices = {0: np.array([1.0, 0.0]), 1: np.array([0.25, 0.97]), 2: np.zeros(2)}
    joined = join_alike(turns, voices, 2)
    assert {joined[0][2], joined[2][2]} == {0, 1}


def test_the_relay_opens_only_to_private_servers():
    async def ask(server: str) -> bytes:
        async def answer(reader, writer):
            writer.write(b"hello " + await reader.readexactly(2))
            writer.close()

        far = await asyncio.start_server(answer, "127.0.0.1", 0)
        port = far.sockets[0].getsockname()[1]
        way = await open_way(0, server.format(port=port), "127.0.0.1")
        reader, writer = await asyncio.open_connection("127.0.0.1", way.sockets[0].getsockname()[1])
        writer.write(b"hi")
        try:
            got = await asyncio.wait_for(reader.read(), 5)
        except ConnectionResetError:  # refused before it read our words
            got = b""
        writer.close()
        way.close()
        far.close()
        return got

    assert asyncio.run(ask("127.0.0.1:{port}")) == b"hello hi"
    assert asyncio.run(ask("8.8.8.8:{port}")) == b""


def test_a_loud_room_is_told_from_a_quiet_one():
    chance = np.random.default_rng(1)

    def talk(seconds):
        beat = np.resize(np.repeat([1.0, 1.0, 1.0, 0.0], RATE // 2), seconds * RATE)
        return beat * 0.1 * np.sin(np.arange(seconds * RATE) * 0.1)

    def room(voice, noise):
        return (voice + chance.normal(0, noise, len(voice))).astype(np.float32)

    voice, all_along = talk(60), [(0, 60_000)]
    assert not noisy(room(voice, 0.002), all_along) and noisy(room(voice, 0.02), all_along)
    assert not noisy(room(voice, 0.0002) * 0.05, all_along)  # a quiet recording
    assert not noisy(voice.astype(np.float32), all_along)  # the microphone was off between the sentences
    assert not noisy(room(voice, 0.02), [(0, 3000)])  # too little to tell
    # Two minutes of talk in ten of a quiet room
    assert not noisy(room(np.concatenate([talk(120), np.zeros(480 * RATE)]), 0.001), [(0, 120_000)])
    # The first minute without any sound, then a loud room
    late = np.concatenate([np.zeros(60 * RATE, np.float32), room(talk(120), 0.02)])
    assert noisy(late, [(60_000, 180_000)])
    # A few words now and then beside a machine
    seldom = np.concatenate([np.concatenate([talk(4), np.zeros(26 * RATE)]) for _ in range(6)])
    assert noisy(room(seldom, 0.02), [(i * 30_000, i * 30_000 + 4000) for i in range(6)])


def writer_that(answers) -> Writer:
    writer = Writer(Config(llm_url="http://127.0.0.1:8080/v1"))
    writer._http = httpx.Client(transport=httpx.MockTransport(answers))
    return writer


def test_an_answer_is_taken_word_by_word():
    def in_pieces(request):
        asked = json.loads(request.content)
        assert asked["stream"] is True and asked["reasoning_format"] == "none"
        pieces = [
            {"delta": {"role": "assistant", "content": None}},
            *({"delta": {"content": c}} for c in '{"a": "예산"}'),
        ]
        lines = [": still here", *(f"data: {json.dumps({'choices': [p]})}" for p in pieces)]
        lines += [f"data: {json.dumps({'choices': [], 'usage': {}})}", "data: [DONE]"]
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="\n\n".join(lines))

    assert writer_that(in_pieces).ask("", "", {}) == {"a": "예산"}


def test_signs_of_life_are_not_an_answer():
    beats = httpx.Response(200, headers={"content-type": "text/event-stream"}, text=": still here\n\n" * 3)
    writer = writer_that(lambda _: beats)
    writer._cfg = Config(llm_url="http://127.0.0.1:8080/v1", llm_timeout=-1)
    with pytest.raises(WriterError, match="답하지 않습니다"):
        writer.ask("", "", {})


def test_a_server_that_fails_halfway_says_so():
    events = {"content-type": "text/event-stream"}
    broken = httpx.Response(200, headers=events, text='data: {"error": {"code": 500}}\n\n')
    with pytest.raises(WriterError, match="답하다가 오류"):
        writer_that(lambda _: broken).ask("", "", {})
    text = 'data: {"choices": [{"delta": {"content": "{}"}}]}\n\ndata: {"choices": null}\n\n'
    assert writer_that(lambda _: httpx.Response(200, headers=events, text=text)).ask("", "", {}) == {}


def test_an_odd_separator_within_an_answer():
    line = json.dumps({"choices": [{"delta": {"content": '{"a": "b\u2028c"}'}}]}, ensure_ascii=False)
    reply = httpx.Response(200, headers={"content-type": "text/event-stream"}, text=f"data: {line}\n\n")
    assert writer_that(lambda _: reply).ask("", "", {}) == {"a": "b\u2028c"}


def test_a_server_that_answers_all_at_once_will_do():
    answer = {"choices": [{"message": {"content": '<think>{</think>{"a": 1}'}}]}
    assert writer_that(lambda _: httpx.Response(200, json=answer)).ask("", "", {}) == {"a": 1}


SHAPE = {
    "type": "object",
    "properties": {
        'a "b"': {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3},
        "who": {"enum": ["화자 1", "화자 2"]},
        "n": {"type": "integer", "minimum": 0, "maximum": 2},
    },
}


def test_llama_cpp_is_held_to_a_form_without_blanks():
    asked = []

    def server(owner, answer):
        def reply(request):
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"owned_by": owner}]})
            asked.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer(asked[-1]))}}]})

        return writer_that(reply)

    good = {'a "b"': ["x"], "who": "화자 1", "n": 0}
    llama = server("llamacpp", lambda _: good)
    assert llama.ask("", "", SHAPE) == good == llama.ask("", "", SHAPE)
    for body in asked:
        assert "response_format" not in body
        assert body["grammar"].startswith(r'root ::= "{" "\"a \\\"b\\\"\"" ": " "["')
        assert '("\\"화자 1\\"" | "\\"화자 2\\"")' in body["grammar"] and '("0" | "1" | "2")' in body["grammar"]
    asked.clear()
    assert server("vllm", lambda _: good).ask("", "", SHAPE) == good
    assert "grammar" not in asked[0] and asked[0]["response_format"]["json_schema"]["schema"] == SHAPE
    asked.clear()
    # Another program took the place of llama.cpp, and does not know what a grammar is
    assert server("llamacpp", lambda body: {"b": 1} if "grammar" in body else good).ask("", "", SHAPE) == good
    assert len(asked) == 2


def test_requests_side_by_side_come_back_in_order():
    writer = writer_that(lambda _: httpx.Response(500))
    together = threading.Barrier(3, timeout=5)

    def task(n):
        if n < 3:
            together.wait()  # passes only when three are under way
        return n

    writer._cfg = Config(llm_at_once=3)
    assert list(writer.side_by_side((lambda n=n: task(n)) for n in range(7))) == list(range(7))
    begun = []
    writer._cfg = Config(llm_at_once=1)
    results = writer.side_by_side((lambda n=n: begun.append(n)) for n in range(7))
    next(results)
    assert begun == [0]  # what gives way after one part has not begun another
    writer._cfg = Config(llm_at_once=3)
    assert list(writer.side_by_side((lambda n=n: n) for n in range(7))) == list(range(7))
    turns = iter([True, False])
    assert list(writer.side_by_side(((lambda n=n: n) for n in range(7)), lambda: next(turns))) == [0, 1]


def test_an_address_outside_is_refused_in_our_own_words():
    writer = writer_that(lambda _: httpx.Response(500))
    writer._cfg = Config(llm_url="https://8.8.8.8/v1")
    with pytest.raises(WriterError):
        writer.ask("", "", SHAPE)


def test_a_silent_server_and_a_missing_one_are_told_apart():
    def silent(request):
        raise httpx.ReadTimeout("")

    def missing(request):
        raise httpx.ConnectError("")

    with pytest.raises(WriterError, match="답하지 않습니다"):
        writer_that(silent).ask("", "", {})
    with pytest.raises(WriterError, match="연결할 수 없습니다"):
        writer_that(missing).ask("", "", {})
    with pytest.raises(WriterError, match="500"):
        writer_that(lambda _: httpx.Response(500)).ask("", "", {})


class PartByPart(OneByOne):
    """A model that writes what it is told to for each part of a long talk."""

    budget = 1500

    def __init__(self, parts, judged):
        self.parts, self.judged, self.asked = iter(parts), judged, []

    def ask(self, system, prompt, schema):
        fields = schema["properties"]
        if "gist" in fields:
            return {"gist": "요약", "title": "제목"}
        if "decisions" in fields:
            return {"decisions": [{"text": text, "cites": cites} for text, cites in next(self.parts)]}
        self.asked.append(prompt)
        rows = re.findall(r"앞: (.*)\n    뒤: (.*)", prompt)
        return dict(zip(fields, (self.judged(a, b) for a, b in rows), strict=True))


def long_note(parts, judged=lambda a, b: "다름", **more):
    lines = [Line(n, "화자 1", "가" * 90) for n in range(1, 14 * len(parts) - 2 * (len(parts) - 1) - 4)]
    writer = PartByPart(parts, judged)
    note = write_note(writer, [{"key": "decisions", "title": "결정", "guide": "", "shape": "list"}], lines, **more)
    return [(i.text, i.cites, CHANGED in i.flags) for i in note.items], writer


def test_joining_the_parts_of_a_long_talk_loses_nothing():
    parts = [[("벨트를 모두 바꾸기로 함", [2]), ("창고를 옮기기로 함", [3])], [("설명서에 그림을 넣기로 함", [20])]]
    items, writer = long_note(parts)
    assert [text for text, *_ in items] == [
        "벨트를 모두 바꾸기로 함",
        "창고를 옮기기로 함",
        "설명서에 그림을 넣기로 함",
    ]
    assert not writer.asked  # nothing alike, so there is nothing to ask


def test_what_the_parts_share_is_written_once():
    parts = [[("벨트를 모두 바꾸기로 함", [14])], [("벨트를 전부 바꾸기로 함", [14, 15])]]
    assert long_note(parts, lambda a, b: "같음")[0] == [("벨트를 전부 바꾸기로 함", [14, 15], False)]


def test_a_line_that_the_model_got_stuck_on_is_written_once():
    assert long_note([[("그림을 넣기로 함", [2]), ("그림을 넣기로 함", [3]), ("옮기기로 함", [3])], []])[0] == [
        ("그림을 넣기로 함", [2, 3], False),
        ("옮기기로 함", [3], False),
    ]


def test_a_corrected_date_is_not_taken_for_a_repeat():
    parts = [[("출시일을 1월 12일로 정함", [14])], [("출시일을 1월 19일로 정함", [14, 20])]]
    assert [text for text, *_ in long_note(parts)[0]] == ["출시일을 1월 12일로 정함", "출시일을 1월 19일로 정함"]


def test_a_decision_that_was_taken_back_is_the_one_that_counts():
    parts = [
        [("출시일을 1월 12일로 정함", [2])],
        [("출시일을 1월 19일로 정함", [16])],
        [("출시일을 1월 12일로 정함", [30])],
    ]
    assert long_note(parts, lambda a, b: "바뀜")[0] == [
        ("출시일을 1월 19일로 정함", [16], True),
        ("출시일을 1월 12일로 정함", [2, 30], False),
    ]


def test_rows_with_other_facts_both_stay_whatever_the_model_says():
    parts = [[("아침에 혈압약 5mg을 복용함", [2])], [("저녁에 혈압약 10mg을 복용함", [16])]]
    items, writer = long_note(parts, lambda a, b: "같음")
    assert writer.asked and len(items) == 2


def test_who_and_when_are_facts_too():
    friday = Item("tasks", "견적서 받기", [40], {"due": "금요일까지", "who": ""})
    monday = Item("tasks", "견적서 받기", [40, 44], {"due": "월요일까지", "who": "김 대리"})
    unsaid = Item("tasks", "견적서 받기", [44], {"due": "", "who": "김 대리"})
    assert len(_without_repeats([(0, friday), (1, monday)])) == 2
    [(_, item)] = _without_repeats([(0, friday), (1, unsaid)])
    assert item.extra == {"due": "금요일까지", "who": "김 대리"} and item.cites == [40, 44]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("견적서를 금요일까지 받기로 함", "견적서를 월요일까지 받기로 함"),
        ("혈압약을 먹을 것", "혈압약을 먹지 말 것"),
        ("약을 세 번 먹기로 함", "약을 두 번 먹기로 함"),
        ("체험 기간을 3주로 함", "체험 기간을 3일로 함"),
        ("A업체와 계약하기로 함", "B업체와 계약하기로 함"),
    ],
)
def test_a_wrong_word_of_the_model_takes_no_fact_away(one, other):
    assert len(long_note([[(one, [2])], [(other, [16])]], lambda a, b: "같음")[0]) == 2


def test_a_change_in_what_everyone_talks_about_is_found():
    first = [(f"출시일을 {n}월 12일로 정함", [2]) for n in range(1, 8)]
    _, writer = long_note([first, [("출시일을 7월 19일로 정함", [16])]], lambda a, b: "다름")
    assert writer.asked and "앞: 출시일을 7월 12일로 정함\n    뒤: 출시일을 7월 19일로 정함" in writer.asked[0]


def test_a_task_without_a_date_joins_the_latest():
    rows = [
        (n, Item("tasks", "견적서 받기", [n * 10 + 1], {"due": due})) for n, due in enumerate(["금요일", "월요일", ""])
    ]
    assert [(i.extra["due"], i.cites) for _, i in _without_repeats(rows)] == [("금요일", [1]), ("월요일", [11, 21])]


def test_the_note_stays_when_the_parts_cannot_be_compared():
    def judged(a, b):
        raise WriterError("안 됨")

    parts = [[("벨트를 모두 바꾸기로 함", [2])], [("벨트를 전부 바꾸기로 함", [20])]]
    assert len(long_note(parts, judged)[0]) == 2


def test_a_timeline_is_in_the_order_things_happened():
    class Orders:
        budget = 1000

        def __init__(self, order):
            self.order = order

        def ask(self, system, prompt, schema):
            return {"order": self.order}

    items = [Item("facts", "분쟁이 시작됨", [2], {"when": "2024년"}), Item("facts", "계약함", [20], {"when": "2021년"})]
    assert _as_it_happened(Orders([1, 0]), "", items) == items[::-1]
    assert _as_it_happened(Orders([1, 1]), "", items) == items  # never at the price of a row


def test_the_same_words_in_every_part_are_written_once():
    parts = [[("금연", [2 + 12 * n])] for n in range(4)]
    assert long_note(parts)[0] == [("금연", [2, 14, 26, 38], False)]


def test_a_mark_follows_a_row_that_went():
    parts = [
        [("1월 12일에 출시하기로 함", [2])],
        [("1월 12일에 출시함", [16])],
        [("출시를 1월 19일로 미루기로 함", [30])],
    ]

    def judged(a, b):
        return "바뀜" if "19" in b and "하기로" in a else "다름" if "19" in b else "같음"

    assert [(text, mark) for text, _, mark in long_note(parts, judged)[0]] == [
        ("1월 12일에 출시함", True),
        ("출시를 1월 19일로 미루기로 함", False),
    ]
    # In a checked note a later row was not said later
    assert not any(mark for *_, mark in long_note(parts, judged, from_note=True)[0])


def test_many_likenesses_are_asked_about_in_pieces(monkeypatch):
    rows = [f"{w} 창고를 옮기기로 함" for w in ("평택점", "수원점", "대구점", "부산점", "광주점", "제주점")]
    parts = [[(r, [2]) for r in rows], [(r.replace("창고", "가게"), [20]) for r in rows]]
    items, writer = long_note(parts, lambda a, b: "다름")
    assert len(items) == 12
    assert len(writer.asked) == 1
    monkeypatch.setattr(PartByPart, "budget", 120)
    monkeypatch.setattr("synopsis.writer.notes.split", lambda lines, *_: [lines[:14], lines[11:]])
    items, writer = long_note(parts, lambda a, b: "다름")
    assert len(items) == 12
    assert len(writer.asked) > 1 and max(len(a) for a in writer.asked) < 700


def test_a_repeat_goes_and_a_change_stays_with_a_mark():
    parts = [
        [("1월 12일에 출시하기로 함", [2]), ("벨트를 모두 바꾸기로 함", [3])],
        [("출시를 1월 19일로 미루기로 함", [20]), ("벨트를 전부 바꾸기로 함", [21])],
    ]
    assert long_note(parts, lambda a, b: "바뀜" if "출시" in a else "같음")[0] == [
        ("1월 12일에 출시하기로 함", [2], True),
        ("출시를 1월 19일로 미루기로 함", [20], False),
        ("벨트를 전부 바꾸기로 함", [3, 21], False),
    ]


def test_speakers_are_told_apart_in_another_process(monkeypatch, tmp_path):
    monkeypatch.setattr("synopsis.speech.diarize.model_path", lambda folder, name: folder / name)
    child = tmp_path / "python"
    monkeypatch.setattr("synopsis.speech.diarize.sys.executable", str(child))
    diarizer, steps = Pyannote(Config(models_dir=tmp_path, threads=2)), []

    child.write_text("#!/bin/sh\nwc -c > /dev/null\necho 0.5\necho '[[0, 900, 1]]'\n")
    child.chmod(0o755)
    assert diarizer.turns(np.zeros(500_000), 0, steps.append) == [(0, 900, 1)]
    assert steps == [0.5]

    child.write_text("#!/bin/sh\necho 0.5\nexit 1\n")
    with pytest.raises(RuntimeError, match="화자를 구분하지 못했습니다"):
        diarizer.turns(np.zeros(500_000), 0, steps.append)


def test_an_empty_setting_is_no_setting(monkeypatch):
    for name in ("LLM_TIMEOUT", "SECOND", "THREADS", "SESSION_HOURS"):
        monkeypatch.setenv(f"SYNOPSIS_{name}", " ")
    assert (Config().second, Config().session_hours) == ("auto", 10) and Config().threads >= 1
    monkeypatch.setenv("SYNOPSIS_SESSION_HOURS", "3")
    assert Config().session_hours == 3


def test_every_setting_can_be_given_to_docker():
    """Or the manual says that Docker decides it."""
    manual = (ROOT / "docs/INSTALL.md").read_text()
    compose = (ROOT / "deploy/compose.yaml").read_text() + (ROOT / "deploy/Dockerfile").read_text()
    names = set(re.findall(r"SYNOPSIS_[A-Z_]+", manual))
    assert len(names) > 20
    assert not {n for n in names if n not in compose} - {"SYNOPSIS_INSECURE_HTTP", "SYNOPSIS_ALLOW_PUBLIC_MODELS"}


class Reply(io.BytesIO):
    def __init__(self, data: bytes, size: int):
        super().__init__(data)
        self.headers = {"Content-Length": str(size)}


@pytest.mark.parametrize("name", ["vad", "whisper"])
def test_a_model_that_was_cut_off_does_not_pass_for_one(tmp_path, monkeypatch, name):
    model = MODELS[name]
    data = b"model"
    if model.url.endswith(".tar.bz2"):
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:bz2") as archive:
            entry = tarfile.TarInfo(model.path)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
        data = packed.getvalue()
    monkeypatch.setenv("SYNOPSIS_MODELS_DIR", str(tmp_path))
    get = lambda some: monkeypatch.setattr("urllib.request.urlopen", lambda _: Reply(some, len(data)))  # noqa: E731
    get(data[:-3])
    with pytest.raises(SystemExit, match="다 받지 못했습니다"):
        models(SimpleNamespace(names=[name]))
    assert not list(tmp_path.iterdir())
    get(data)
    models(SimpleNamespace(names=[name]))
    assert (tmp_path / model.path).read_bytes() == b"model"
    assert [p.name for p in tmp_path.iterdir()] == [Path(model.path).parts[0]]
