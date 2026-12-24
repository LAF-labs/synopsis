"""Finds the words in many records that may answer a question. No index to keep: the database reads fast enough."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from .config import local_time
from .db import Database
from .records import WORDS
from .work import speaker_label
from .writer.notes import Line, pairs

CANDIDATES = 120  # lines that are looked at more closely
AROUND = 2  # neighbours that come along: answers follow questions


def gather(db: Database, user_id: str, question: str, budget: int, folder: str = "") -> tuple[str, list[Line], dict]:
    """The text to read, its numbered lines, and what stands behind each number. Only records whose words
    the person may read."""
    # The words of a talk that is not written down for good would be gone by the time someone follows the link.
    scope = f"r.deleted_at IS NULL AND r.status NOT IN ('new', 'recording', 'paused') AND {WORDS}"
    scope += " AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.record_id = r.id AND j.kind = 'speech')"
    args: list[Any] = [user_id, user_id]
    if folder:
        scope += " AND r.id IN (SELECT record_id FROM folder_records WHERE folder_id = ?)"
        args.append(folder)
    wanted = sorted(pairs(question))[:40]
    if not wanted:
        return "", [], {}
    # Letter pairs find Korean words whatever ending they carry. Rare pairs say more than common ones.
    like = [f"%{p}%" for p in wanted]
    words = "(u.text || ' ' || u.translated)"
    table = f"utterances u JOIN records r ON r.id = u.record_id WHERE u.hidden = 0 AND {scope}"
    counts = db.one(
        "SELECT count(*) AS total, "
        + ", ".join(f"sum({words} LIKE ?) AS n{i}" for i in range(len(wanted)))
        + f" FROM {table}",
        *like,
        *args,
    )
    total = counts["total"] if counts else 0
    if not total:
        return "", [], {}
    weight = [math.log(1 + total / (1 + (counts[f"n{i}"] or 0))) for i in range(len(wanted))]
    score = " + ".join(f"({words} LIKE ?) * {w:.4f}" for w in weight)
    hits = db.all(
        f"SELECT u.id, u.record_id, {score} AS score FROM {table} ORDER BY score DESC, r.recorded_at DESC LIMIT ?",
        *like,
        *args,
        CANDIDATES,
    )
    hits = [h for h in hits if h["score"] > 0]
    return _lay_out(db, hits, budget)


def _lay_out(db: Database, hits: list[dict[str, Any]], budget: int) -> tuple[str, list[Line], dict]:
    talks: dict[str, dict[str, Any]] = {}
    chosen: dict[str, set[int]] = {}
    size = 0
    for hit in hits:
        rid = hit["record_id"]
        if rid not in talks:
            record = db.one("SELECT id, title, gist, recorded_at FROM records WHERE id = ?", rid)
            rows = db.all("SELECT * FROM utterances WHERE record_id = ? AND hidden = 0 ORDER BY start_ms, id", rid)
            speakers = db.all("SELECT idx, name, guess FROM speakers WHERE record_id = ?", rid)
            guesses = Counter(s["guess"] for s in speakers)
            names = {s["idx"]: s["name"] or (s["guess"] if guesses[s["guess"]] == 1 else "") for s in speakers}
            talks[rid] = {
                "record": record,
                "rows": rows,
                "names": names,
                "at": {r["id"]: i for i, r in enumerate(rows)},
            }
            chosen[rid] = set()
            size += len(record["title"]) + len(record["gist"]) + 40
        rows, middle = talks[rid]["rows"], talks[rid]["at"][hit["id"]]
        for i in range(max(0, middle - AROUND), min(len(rows), middle + AROUND + 1)):
            if i not in chosen[rid]:
                size += len(rows[i]["text"]) + 14
                if size > budget:
                    break
                chosen[rid].add(i)
        if size > budget:
            break
    text, lines, behind = [], [], {}
    for rid in sorted(talks, key=lambda x: talks[x]["record"]["recorded_at"]):
        if not chosen[rid]:
            continue
        talk = talks[rid]
        day = local_time(talk["record"]["recorded_at"]).strftime("%Y년 %m월 %d일")
        text.append(f"\n## {day} '{talk['record']['title']}'\n요약: {talk['record']['gist']}")
        for i in sorted(chosen[rid]):
            row, number = talk["rows"][i], len(lines) + 1
            line = Line(number, speaker_label(row["speaker"], talk["names"]), row["text"])
            lines.append(line)
            text.append(f"[{number}] {line.speaker}: {line.text}")
            behind[number] = {
                "record_id": rid,
                "title": talk["record"]["title"],
                "recorded_at": talk["record"]["recorded_at"],
                "utterance": row["id"],
                "start_ms": row["start_ms"],
                "speaker": line.speaker,
                "text": row["text"],
            }
    return "\n".join(text), lines, behind
