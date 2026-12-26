"""Turns a record into text or a Word file, with personal numbers masked on request."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from .config import local_time
from .records import outward
from .work import speaker_label

# Korean letters count as word characters, so the edges are "no digit here" instead of \b.
_PERSONAL = [
    (re.compile(rf"(?<!\d){body}(?!\d)"), name)
    for body, name in [
        (r"\d{6}[-\s]{0,3}[1-8]\d{6}", "주민등록번호"),
        (r"(?:\d{4}[-\s]?){3}\d{4}", "카드번호"),
        (r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", "휴대전화"),
        (r"0(?:2|[3-6]\d|70)[-\s.]?\d{3,4}[-\s.]?\d{4}", "전화번호"),
        (r"(?!(?:19|20)\d\d-\d\d?-\d\d?(?!\d))\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?", "계좌번호"),
    ]
] + [
    (re.compile(r"[\w.+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"), "이메일"),
    # Read out loud, a number comes as a run of digit syllables.
    (re.compile(r"[공영일이삼사오육륙칠팔구](?:\s?[공영일이삼사오육륙칠팔구]){8,}"), "숫자"),
]
HIDDEN = "[가린 말]"


def mask(text: str) -> str:
    for pattern, name in _PERSONAL:
        text = pattern.sub(f"[{name}]", text)
    return text


def clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60:02}:{s % 60:02}"


@dataclass
class Options:
    note: bool = True
    transcript: bool = True
    masked: bool = True
    sheet: int = 0  # which paper: 0 is the record's own note
    checked: bool = False  # only the lines a person has checked


@dataclass
class Sheet:
    """What goes on paper, the same for every format."""

    title: str
    facts: list[tuple[str, str]]
    gist: str
    sections: list[tuple[str, list[tuple[str, str, bool]]]]  # title, (line, where it was said, needs a look)
    said: list[tuple[str, str, str]]  # time, speaker, words


def line_text(item: dict[str, Any]) -> str:
    extra = item["extra"]
    text = f"{extra['when']}: {item['text']}" if extra.get("when") else item["text"]
    who = " · ".join(
        filter(None, [extra.get("who"), extra.get("due") and f"{extra['due']}까지".replace("까지까지", "까지")])
    )
    return f"{text} ({who})" if who else text


def build(record: dict[str, Any], options: Options, place: str = "") -> Sheet:
    clean = mask if options.masked else (lambda s: s)
    names = {s["idx"]: s["name"] for s in record["speakers"]}
    hidden = {u["id"] for u in record["utterances"] if u["hidden"]}
    start = {u["id"]: u["start_ms"] for u in record["utterances"]}
    when = local_time(record["recorded_at"]).strftime("%Y년 %m월 %d일 %H:%M")
    paper = next((s for s in record["sheets"] if s["id"] == options.sheet), record)
    items = [i for i in record["items"] if i["sheet"] == options.sheet]
    checked = [i for i in items if i["checked_at"]]
    if options.checked:
        items = checked
    facts = [("일시", when), ("길이", clock(record["duration_ms"]))]
    if place:
        facts.append(("기관", place))
    facts.append(("참석", ", ".join(speaker_label(s["idx"], names) for s in record["speakers"])))
    facts.append(("작성", record["owner_name"]))
    consent = record["consent"]
    if consent.get("told"):
        facts.append(("녹음 고지", consent.get("how") or "참석자에게 알리고 동의를 받음"))
    if options.note and items:
        people = ", ".join(sorted({i["checked_by"] for i in checked if i["checked_by"]}))
        facts.append(("사람이 확인", f"{len(items)}줄 중 {len(checked)}줄" + (f" ({people})" if people else "")))
    sections = []
    if options.note:
        for s in paper["form"]["sections"]:
            rows = [
                (
                    clean(line_text(i)),
                    ", ".join(clock(start[c]) for c in i["cites"][:3] if c in start),
                    bool(i["flags"]) and not i["checked_at"],
                )
                for i in items
                if i["section"] == s["key"] and not (i["cites"] and set(i["cites"]) <= hidden)
            ]
            if rows:
                sections.append((s["title"], rows))
    said = [
        (
            clock(u["start_ms"]),
            speaker_label(u["speaker"], names),
            HIDDEN if u["hidden"] else clean(u["text"]) + (" [숫자 확인 필요]" if u["doubt"] else ""),
        )
        for u in record["utterances"]
    ]
    title, gist = outward(record, record["form"], paper)
    gist = clean(gist) if options.note and not options.checked else ""  # nobody checks the summary
    title = title if paper is record else f"{paper['form']['name']}: {title}"
    return Sheet(clean(title), facts, gist, sections, said if options.transcript else [])


FOOT = "이 문서의 정리 내용은 AI가 녹음을 바탕으로 작성했습니다. 중요한 내용은 원문과 음성으로 확인하세요."


def to_text(sheet: Sheet, *, markdown: bool = False) -> str:
    h1, h2, dash = ("# ", "## ", "- ") if markdown else ("", "■ ", "- ")
    out = [f"{h1}{sheet.title}", "", *(f"{dash}{k}: {v}" for k, v in sheet.facts), ""]
    if sheet.gist:
        out += [sheet.gist, ""]
    for title, rows in sheet.sections:
        out += [f"{h2}{title}", *(f"{dash}{t}{' [확인 필요]' if flag else ''}" for t, _, flag in rows), ""]
    if sheet.said:
        out += [
            f"{h2}원문",
            *(f"[{t}] {who}: {words}" + ("  " if markdown else "") for t, who, words in sheet.said),
            "",
        ]
    return "\n".join([*out, FOOT, ""])


def to_docx(sheet: Sheet) -> bytes:
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(25)
    page.top_margin = page.bottom_margin = Mm(22)
    for name, size in (("Normal", 10.5), ("Title", 20), ("Heading 1", 13)):
        style = doc.styles[name]
        style.font.name, style.font.size = "맑은 고딕", Pt(size)
        style.font.color.rgb = RGBColor(0x15, 0x20, 0x1C)
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for attribute in ("w:eastAsia", "w:ascii", "w:hAnsi"):
            fonts.set(qn(attribute), "맑은 고딕")
        for attribute in ("w:asciiTheme", "w:eastAsiaTheme", "w:hAnsiTheme"):
            fonts.attrib.pop(qn(attribute), None)
    doc.styles["Normal"].paragraph_format.line_spacing = 1.45
    doc.core_properties.title, doc.core_properties.author = sheet.title, ""
    doc.add_paragraph(sheet.title, style="Title")
    table = doc.add_table(rows=0, cols=2)
    for key, value in sheet.facts:
        left, right = table.add_row().cells
        left.width, right.width = Mm(28), Mm(132)
        left.paragraphs[0].add_run(key).bold = True
        right.paragraphs[0].add_run(value)
    doc.add_paragraph()
    if sheet.gist:
        doc.add_paragraph(sheet.gist)
    for title, rows in sheet.sections:
        doc.add_heading(title, 1)
        for text, where, flag in rows:
            p = doc.add_paragraph(text, style="List Bullet")
            if flag:
                p.add_run(" [확인 필요]").bold = True
            if where:
                run = p.add_run(f"  {where}")
                run.font.size, run.font.color.rgb = Pt(8), RGBColor(0x6A, 0x77, 0x71)
    if sheet.said:
        # Numbered lines, so that a passage can be cited by page and line as in a court transcript.
        body = doc.add_section()
        numbering = OxmlElement("w:lnNumType")
        numbering.set(qn("w:countBy"), "5")
        numbering.set(qn("w:restart"), "newPage")
        body._sectPr.append(numbering)
        doc.add_heading("원문", 1)
        for time, who, words in sheet.said:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Mm(32), Mm(-32)
            p.paragraph_format.tab_stops.add_tab_stop(Mm(14))
            p.paragraph_format.tab_stops.add_tab_stop(Mm(32))
            stamp = p.add_run(f"{time}\t")
            stamp.font.size, stamp.font.color.rgb = Pt(8.5), RGBColor(0x6A, 0x77, 0x71)
            p.add_run(f"{who}\t").bold = True
            p.add_run(words)
    foot = doc.add_paragraph()
    note = foot.add_run(FOOT)
    note.font.size, note.font.color.rgb = Pt(8.5), RGBColor(0x6A, 0x77, 0x71)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
