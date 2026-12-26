"""Stand-ins for the models, so that tests need neither downloads nor a GPU."""

from __future__ import annotations

import re
import threading

import numpy as np
from synopsis.app import build_services
from synopsis.config import Config

LINES = [
    "안녕하세요 오늘은 출시일을 정하겠습니다",
    "결제 기능은 지난주에 끝났습니다",
    "일월 십이일에 출시하기로 하죠",
    "제가 금요일까지 문서를 쓰겠습니다",
    "가격은 월 만 구천 원으로 갑시다",
    "네 알겠습니다",
]


POINT = {"text": "1월 12일에 출시함", "cites": [3]}
PASSAGE = {"title": "출시일", "points": [POINT]}


class FakeEngine:
    name = "시험용 받아쓰기"

    def __init__(self):
        self.count = 0

    def transcribe(self, samples, terms, other_language=""):
        self.count += 1
        return LINES[(self.count - 1) % len(LINES)]


class FakeSecond:
    """Hears the same words as the first model, except for some."""

    name = "시험용 다시 듣기"

    def __init__(self, db):
        self.db, self.swap = db, {"만 구천": "만 팔천"}

    def transcribe(self, samples, terms, other_language=""):
        text = self.db.value(
            "SELECT text FROM utterances u JOIN jobs j USING (record_id) WHERE j.kind = 'listen' AND u.other IS NULL"
            " ORDER BY j.id, u.start_ms LIMIT 1"
        )
        for mine, theirs in self.swap.items():
            text = text.replace(mine, theirs)
        return text


class FakeDiarizer:
    name = "시험용 화자 구분"

    def turns(self, samples, speakers, progress):
        progress(1.0)
        ms = len(samples) // 16
        return [(a, min(ms, a + 2500), i % (speakers or 2)) for i, a in enumerate(range(0, ms, 2500))]


class OneByOne:
    busy = False

    def side_by_side(self, tasks, go_on=lambda: True):
        for n, task in enumerate(tasks):
            if n and not go_on():
                return
            yield task()


class FakeWriter(OneByOne):
    """Fills every section with one line that cites the third utterance, and gets one number wrong."""

    budget = 5000
    down = False

    def __init__(self):
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.roles = {"의사": ["화자 1"], "환자": ["화자 2"]}
        self.hold = threading.Event()
        self.hold.set()

    def ready(self):
        return "연결할 수 없습니다" if self.down else None

    def ask(self, system, prompt, schema):
        from synopsis.writer.llm import WriterError

        self.hold.wait(20)
        self.prompts.append(prompt)
        self.systems.append(system)
        if self.down:
            raise WriterError("정리 모델에 연결할 수 없습니다.")
        fields = schema["properties"]
        if "passages" in fields:
            first = int(re.search(r"^\[(\d+)\]", prompt, re.M)[1])
            return {
                "passages": [{"first": first + 3, "title": "문서 맡기", "points": [POINT]}, PASSAGE | {"first": first}]
            }
        if "same" in fields:
            return PASSAGE | {"same": "바로 앞 대목은" in prompt}
        if all(key.isdigit() for key in fields):
            to = "번역" if "모든 줄을 한국어로" in system else "translation"
            return {key: f"{to} {key}" for key in fields}
        if "found" in fields:
            found = "점심" not in prompt.split("질문:")[-1]
            return {"found": found, "lines": [{"text": "1월 12일에 출시하기로 함", "cites": [3]}] if found else []}
        out = {}
        for key, field in fields.items():
            if key == "title":
                out[key] = "출시일 정하기"
            elif key == "gist":
                out[key] = "출시일을 1월 12일로 정함."
            elif "enum" in field["items"]:  # who has this role
                out[key] = [who for who in self.roles.get(key, []) if who in field["items"]["enum"]]
            else:
                line = {"text": "1월 12일에 출시하기로 함", "cites": [3 if "[3]" in prompt else 1]}
                if "who" in field["items"]["properties"]:
                    line = {"text": "문서 작성", "who": "화자 2", "due": "15일", "cites": [4]}
                if "when" in field["items"]["properties"]:
                    line["when"] = "지난주"
                out[key] = [line]
        return out


def fake_services(folder, monkeypatch=None, **overrides):
    """Real storage, sign-in and API around fake models."""
    from synopsis import work
    from synopsis.speech import live

    svc = build_services(
        Config(data_dir=folder / "data", key_file=folder / "key", insecure_http=True, **{"asr_at_once": 1} | overrides)
    )
    svc.desk._engine, svc.desk._second = FakeEngine(), FakeSecond(svc.db)
    svc.writer = svc.workers.writer = FakeWriter()

    def voiced(cfg, samples):
        return [(0, len(samples) // 16)] if np.abs(samples).max() > 0.01 else []

    class FakeEar:
        """Every two seconds of sound is one stretch of speech."""

        speaking = True

        def __init__(self, cfg, max_seconds, silence=0.6):
            self.rest, self.at = np.zeros(0, np.float32), 0

        def feed(self, samples):
            self.rest, out = np.concatenate([self.rest, samples]), []
            while len(self.rest) >= 32000:
                out.append((self.at, self.rest[:32000]))
                self.rest, self.at = self.rest[32000:], self.at + 32000
            return out

    swap = monkeypatch.setattr if monkeypatch else setattr
    swap(work, "voiced", voiced)
    swap(work, "make_diarizer", lambda cfg: FakeDiarizer())
    swap(live, "make_diarizer", lambda cfg: FakeDiarizer())
    swap(live, "Ear", FakeEar)
    return svc
