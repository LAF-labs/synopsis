"""Records for other programs, whatever they are: text laid out for their boxes, or a described JSON document.

Nothing here knows a particular product. A place writes its own layouts, and a program that can read
JSON gets every part under a name that stays the same.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import config
from .export import HIDDEN, Options, Sheet, build, line_text, mask
from .records import outward
from .work import speaker_label

VERSION = 1  # of the JSON document. Adding a name keeps the version, changing or removing one does not.
NAMES = ("제목", "일시", "길이", "참석", "작성", "확인", "요약", "정리", "한 줄 정리", "표", "원문")
LAYOUTS = [
    {"id": "full", "name": "제목부터 모두", "body": "{제목}\n{일시}\n참석: {참석}\n\n{요약}\n\n{정리}"},
    {"id": "note", "name": "정리만", "body": "{정리}"},
    {"id": "line", "name": "한 줄로", "body": "{한 줄 정리}"},
    {"id": "table", "name": "표 (엑셀)", "body": "{표}"},
]
_SLOT = re.compile(r"\{([^{}\n]{1,60})\}")


def _cell(text: str) -> str:
    """A spreadsheet must not take what was said for a formula."""
    text = " ".join(text.split())
    return f"'{text}" if text[:1] in {"=", "+", "-", "@"} else text


def _values(sheet: Sheet, unchecked: str) -> dict[str, list[str]]:
    facts = dict(sheet.facts)
    rows = {title: [text for text, _, _ in lines] for title, lines in sheet.sections}
    note = "\n\n".join("\n".join([f"[{title}]", *(f"- {t}" for t in lines)]) for title, lines in rows.items())
    own = {
        "제목": sheet.title,
        "일시": facts["일시"],
        "길이": facts["길이"],
        "참석": facts["참석"],
        "작성": facts["작성"],
        "확인": unchecked,
        "요약": sheet.gist,
        "정리": note,
        "한 줄 정리": " / ".join(f"{title}: {', '.join(lines)}" for title, lines in rows.items()),
        "표": "\n".join(f"{_cell(title)}\t{_cell(t)}\t{where}" for title, ls in sheet.sections for t, where, _ in ls),
        "원문": "\n".join(f"[{t}] {who}: {words}" for t, who, words in sheet.said),
    }
    # A section may have a name that is also one of ours: both are kept
    return rows | {name: ([text] if text else []) + rows.get(name, []) for name, text in own.items()}


def asks(body: str, name: str) -> bool:
    return any(n.strip() == name for n in _SLOT.findall(body))


def lay_out(body: str, sheet: Sheet, unchecked: str = "") -> str:
    """Fill in a layout. A line that names a section is repeated for each of its lines, and a paragraph
    that has only empty names in it is left out, together with its heading.

    `unchecked` says that not everything was checked by a person. It is added unless the layout has a place for it."""
    values = _values(sheet, unchecked)
    out = []
    for block in re.split(r"\n[ \t]*\n", body.replace("\r\n", "\n").strip("\n")):
        names = _SLOT.findall(block)
        if names and not any(values.get(n.strip()) for n in names):
            continue
        lines = []
        for line in block.split("\n"):
            asked = [values.get(n.strip(), []) for n in _SLOT.findall(line)]
            if asked and not any(asked):
                continue
            for i in range(max(map(len, asked), default=1)):
                parts = iter(asked)
                lines.append(_SLOT.sub(lambda _, i=i, parts=parts: _at(next(parts), i), line).rstrip(" "))
        out.append("\n".join(lines))
    if unchecked and not asks(body, "확인"):
        out.append(unchecked)
    return "\n\n".join(out)


def _at(rows: list[str], i: int) -> str:
    """A name with one value keeps it on every repeated line."""
    return rows[0] if len(rows) == 1 else rows[i] if i < len(rows) else ""


def unchecked_note(record: dict[str, Any], options: Options) -> str:
    hidden = {u["id"] for u in record["utterances"] if u["hidden"]}
    items = [
        i for i in record["items"] if i["sheet"] == options.sheet and not (i["cites"] and set(i["cites"]) <= hidden)
    ]
    left = sum(not i["checked_at"] for i in items)
    if options.checked or not options.note or not left:
        return ""
    return f"※ AI가 쓴 정리입니다. {len(items)}줄 중 {left}줄은 사람이 아직 확인하지 않았습니다."


def paste(record: dict[str, Any], body: str, options: Options, place: str = "") -> str:
    return lay_out(body, build(record, options, place), unchecked_note(record, options))


def document(record: dict[str, Any], options: Options, place: str = "", reference: str = "") -> dict[str, Any]:
    """Everything a program could want, described in docs/CONNECT.md."""
    clean = mask if options.masked else (lambda s: s)
    names = {s["idx"]: s["name"] for s in record["speakers"]}
    paper = next((s for s in record["sheets"] if s["id"] == options.sheet), record)
    title, gist = outward(record, record["form"], paper)
    hidden = {u["id"] for u in record["utterances"] if u["hidden"]}
    sections = []
    for section in paper["form"]["sections"] if options.note else []:
        lines = [
            {
                "text": clean(line_text(i)),
                "who": clean(i["extra"].get("who") or ""),
                "due": clean(i["extra"].get("due") or ""),
                "when": clean(i["extra"].get("when") or ""),
                "checked": bool(i["checked_at"]),
                "checked_by": i["checked_by"] or "",
                "needs_look": bool(i["flags"]) and not i["checked_at"],
                "utterances": [c for c in i["cites"] if c not in hidden] if options.transcript else [],
            }
            for i in record["items"]
            if i["sheet"] == options.sheet
            and i["section"] == section["key"]
            and (i["checked_at"] or not options.checked)
            and not (i["cites"] and set(i["cites"]) <= hidden)
        ]
        sections.append({"key": section["key"], "title": section["title"], "lines": lines})
    return {
        "format": "synopsis.record",
        "version": VERSION,
        "id": record["id"],
        "reference": reference,
        "title": clean(title),
        "form": paper["form"]["name"],
        "place": place,
        "recorded_at": datetime.fromtimestamp(record["recorded_at"], ZoneInfo(config().timezone)).isoformat(
            "T", "seconds"
        ),
        "duration_ms": record["duration_ms"],
        "author": record["owner_name"],
        "people_told": bool(record["consent"].get("told")),
        "masked": options.masked,
        "speakers": [{"id": s["idx"], "name": speaker_label(s["idx"], names)} for s in record["speakers"]],
        "summary": clean(gist) if options.note and not options.checked else "",
        "sections": sections,
        "utterances": [
            {
                "id": u["id"],
                "start_ms": u["start_ms"],
                "end_ms": u["end_ms"],
                "speaker": u["speaker"],
                "needs_look": bool(u["doubt"]),
                "text": HIDDEN if u["hidden"] else clean(u["text"]),
            }
            for u in record["utterances"]
        ]
        if options.transcript
        else [],
    }
