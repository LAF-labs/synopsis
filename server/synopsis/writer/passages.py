"""Headings and main points along the talk, so that a long transcript can be read at a glance."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from .llm import Writer
from .notes import SYSTEM, Item, Line, examine, split, tidy, transcript

PART = 3000  # characters in one request: with more, models start to skip the middle


@dataclass
class Passage:
    first: int  # number of the line it starts at
    title: str
    points: list[Item]


_POINT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["text", "cites"],
    "properties": {
        "text": {"type": "string"},
        "cites": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 4},
    },
}
_PASSAGE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["first", "title", "points"],
    "properties": {
        "first": {"type": "integer"},
        "title": {"type": "string", "maxLength": 40},
        "points": {"type": "array", "items": _POINT, "minItems": 1, "maxItems": 3},
    },
}
_RULES = (
    "title은 무엇을 이야기했는지 알 수 있는 15자 안팎의 소제목, points는 그 대목에서 꼭 알아야 할 것 1~3줄입니다."
    ' 오간 말을 그대로 베끼지 말고 "약을 반으로 줄이기로 함"처럼 짧게 줄여 "~함", "~임"으로 끝냅니다.'
    ' 말한 사람을 "화자 1"처럼 적지 않습니다.'
)


def _points(raw: dict[str, Any], lines: Sequence[Line]) -> list[Item]:
    said, points = {x.number: x.text for x in lines}, []
    for p in raw.get("points") or []:
        text = tidy(str(p.get("text", "")))
        cites = sorted({c for c in p.get("cites", []) if c in said})
        if text and cites:
            points.append(Item("point", text, cites))
    for point in points:
        point.flags = examine(point, lines)
    return points


def find_passages(
    writer: Writer, lines: Sequence[Line], begin: int = 1, go_on: Callable[[], bool] = lambda: True
) -> Iterator[tuple[list[Passage], int]]:
    """Cut a finished talk where the subject changes, part by part, each with the number of its last line.

    `begin`: the line to go on from. Those before it still count when a point is checked.
    `go_on`: asked before each part after the first."""

    def cut(part: list[Line]) -> tuple[list[Passage], int]:
        # Told how many, small models neither stop after the first nor put a heading over every line.
        some = min(6, max(1, round(len(part) / 6)))
        passages = {"type": "array", "items": _PASSAGE, "minItems": (some + 1) // 2, "maxItems": some}
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["passages"],
            "properties": {"passages": passages},
        }
        prompt = (
            f"다음 대화를 처음부터 끝까지, 이야기의 주제가 바뀌는 곳에서 {some}대목 안팎으로 나누세요. 짧은 인사나 맞장구만으로 대목을 만들지 않습니다."
            f" first는 그 대목이 시작하는 발언 번호입니다. {_RULES}\n\n대화:\n{transcript(part)}"
        )
        numbers = [x.number for x in part]
        mine = []
        for raw in writer.ask(SYSTEM, prompt, schema).get("passages") or []:
            title, points = tidy(str(raw.get("title", ""))), _points(raw, lines)
            if title and points and raw.get("first") in numbers:
                mine.append(Passage(raw["first"], title, points))
        mine = sorted({p.first: p for p in reversed(mine)}.values(), key=lambda p: p.first)
        if mine:
            mine[0].first = numbers[0]  # nothing is left without a heading
        return mine, numbers[-1]

    parts = split([x for x in lines if x.number >= begin], min(PART, writer.budget), overlap=0)
    yield from writer.side_by_side((partial(cut, part) for part in parts), go_on)


def next_passage(writer: Writer, lines: Sequence[Line], before: str) -> tuple[bool, Passage] | None:
    """While people talk: what the newest lines are about, and whether that is still the last subject."""
    schema = {**_PASSAGE, "required": ["same", "title", "points"]}
    schema["properties"] = {"same": {"type": "boolean"}, **_PASSAGE["properties"]}
    del schema["properties"]["first"]
    earlier = f"바로 앞 대목은 '{before}'입니다. 같은 이야기가 이어지면 same을 true로 하세요. " if before else ""
    prompt = f"진행 중인 대화의 새로 나온 부분입니다. {earlier}{_RULES}\n\n대화:\n{transcript(lines)}"
    raw = writer.ask(SYSTEM, prompt, schema)
    title, points = tidy(str(raw.get("title", ""))), _points(raw, lines)
    if not title or not points:
        return None
    return bool(before and raw.get("same")), Passage(lines[0].number, title, points)
