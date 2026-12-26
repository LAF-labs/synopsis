"""Records: access rules, storage and everything the pages read or change."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from .audio import BYTES_PER_MS, WHOLE_MS, decode
from .config import Config
from .db import Database, dumps, new_id, now
from .vault import SealedFile, Vault
from .writer.check import heard_apart, misheard, numbers

REOPENING = "reopen"  # the step while a finished record is made ready to be continued
NEW, RECORDING, PAUSED, WORKING, READY, FAILED = "new", "recording", "paused", "working", "ready", "failed"

# What a person may do with a record. `note`: read what was written, but not the words, the voices or the sound.
LEVELS = {"note": 1, "view": 2, "edit": 3, "own": 4}
NAMES = {level: name for name, level in LEVELS.items()}

DEFAULTS: dict[str, Any] = {
    "trash_days": 14,  # deleted records can be restored for this long
    "audio_days": 0,  # 0: keep the audio
    "record_days": 0,  # 0: keep the record
    "consent_required": True,
    "place": "",  # shown on the sign-in page and in exports
}


SILENCE = "(들리지 않음)"  # what the other model heard when it heard nothing
DOUBT = "받아쓴 숫자가 확실하지 않습니다"  # for those who may not read the words

# Whether a person (named twice) may also read the words of record r, not only its note
WORDS = "(r.owner_id = ? OR EXISTS (SELECT 1 FROM reach a WHERE a.record_id = r.id AND a.user_id = ? AND a.level > 1))"


def form_of(template: dict[str, Any]) -> str:
    """What a record keeps of the form it was written with."""
    return dumps({k: template[k] for k in ("id", "name", "roles", "sections", "tone")})


def untitled(form: dict[str, Any]) -> str:
    return f"{form['name']} 기록"


def outward(record: dict[str, Any], form: dict[str, Any], paper: dict[str, Any] | None = None) -> tuple[str, str]:
    """Title and summary for those who may not read the words that were left out: neither cites the words it came from."""
    paper = paper or record
    kept = record["titled"] or not record["unsaid"]  # a title that a person gave is theirs
    return record["title"] if kept else untitled(form), "" if paper["unsaid"] else paper["gist"]


def correct(text: str, fixes: dict[str, str]) -> str:
    """Put right what was misheard, all in one pass. A right word stays as it is, even when it contains a wrong one."""
    if not fixes:
        return text
    known = sorted({*fixes, *fixes.values()}, key=len, reverse=True)
    return re.sub("|".join(map(re.escape, known)), lambda m: fixes.get(m[0], m[0]), text)


def _split_other(other: str | None, head: str, tail: str) -> tuple[str | None, str | None]:
    """What the other model heard, for each half of an utterance that is cut in two."""
    if not other:
        return other, other
    spaces = [i for i, c in enumerate(other) if c == " "]
    at = min(spaces, key=lambda i: abs(i - len(other) * len(head) / len(head + tail)), default=0)
    halves = other[:at], other[at:].strip()
    # Not cut, or not in the right place: a doubt too many is better than none
    return halves if all(halves) and (misheard(head, halves[0]) or misheard(tail, halves[1])) else (other, other)


def _settled(old: str, new: str, other: str) -> bool:
    """Whether changing the words has answered every doubt about the numbers in them."""
    ours, theirs = heard_apart(new, other) or (set(), set())
    changed = numbers(new) - numbers(old)
    return not ours - changed and len(theirs) <= len(ours)


class NotFound(LookupError):
    """Also raised when the user has no access, so that records of others stay invisible."""


class Store:
    def __init__(self, cfg: Config, db: Database, vault: Vault):
        self.cfg, self.db, self.vault = cfg, db, vault

    # ---- settings

    def settings(self) -> dict[str, Any]:
        saved = {r["key"]: json.loads(r["value"]) for r in self.db.all("SELECT * FROM settings")}
        return DEFAULTS | {k: v for k, v in saved.items() if k in DEFAULTS}

    def save_settings(self, values: dict[str, Any]) -> None:
        with self.db.write() as con:
            for key, value in values.items():
                con.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, dumps(value)))

    # ---- access

    def access(self, record_id: str, user: dict[str, Any], need: str = "view") -> dict[str, Any]:
        """The record, if the user reaches it at that level. Administrators get no special access."""
        record = self.db.one("SELECT * FROM records WHERE id = ?", record_id)
        if not record:
            raise NotFound
        if record["owner_id"] == user["id"]:
            return record | {"access": "own"}
        level = self.db.value("SELECT max(level) FROM reach WHERE record_id = ? AND user_id = ?", record_id, user["id"])
        if not level or record["deleted_at"]:
            raise NotFound
        if level < LEVELS[need]:
            raise PermissionError(
                "정리만 볼 수 있는 기록입니다." if level == LEVELS["note"] else "이 기록을 바꿀 권한이 없습니다."
            )
        return record | {"access": NAMES[level]}

    # ---- create and list

    def create(
        self,
        owner_id: str,
        template: dict[str, Any],
        *,
        title: str,
        context: str,
        consent: dict[str, Any],
        speakers: int,
        other_language: str = "",
        recorded_at: float | None = None,
    ) -> str:
        record_id, at = new_id(), now()
        self.db.run(
            "INSERT INTO records (id, owner_id, title, titled, template, status, recorded_at, speakers_hint,"
            " context, other_language, consent, file_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            record_id,
            owner_id,
            title or untitled(template),
            int(bool(title)),
            form_of(template),
            NEW,
            recorded_at or at,
            speakers,
            context,
            other_language,
            dumps(consent),
            self.vault.new_record_key(),
            at,
            at,
        )
        return record_id

    def listing(self, user_id: str, *, query: str = "", trash: bool = False, folder: str = "") -> list[dict[str, Any]]:
        where = (
            "r.owner_id = ? AND r.deleted_at IS NOT NULL"
            if trash
            else (
                "r.deleted_at IS NULL AND (r.owner_id = ? OR r.id IN (SELECT record_id FROM reach WHERE user_id = ?))"
            )
        )
        args: list[Any] = [user_id] if trash else [user_id, user_id]
        if folder:
            where += " AND r.id IN (SELECT record_id FROM folder_records WHERE folder_id = ?)"
            args.append(folder)
        words = query.split()
        for word in words:
            like = "%" + re.sub(r"([\\%_])", r"\\\1", word) + "%"
            where += (
                f" AND ((({WORDS} OR r.titled OR NOT r.unsaid) AND r.title LIKE ? ESCAPE '\\')"
                f" OR (({WORDS} OR NOT r.unsaid) AND r.gist LIKE ? ESCAPE '\\')"
                " OR EXISTS (SELECT 1 FROM items i WHERE i.record_id = r.id AND i.text LIKE ? ESCAPE '\\'"
                # The same lines that `full` leaves out for people who may only read the note
                f" AND ({WORDS} OR i.cites = '[]' OR EXISTS (SELECT 1 FROM utterances u WHERE u.hidden = 0"
                " AND u.id IN (SELECT value FROM json_each(i.cites)))))"
                f" OR ({WORDS} AND EXISTS (SELECT 1 FROM utterances u WHERE u.record_id = r.id"
                " AND (u.text LIKE ? ESCAPE '\\' OR u.translated LIKE ? ESCAPE '\\'))))"
            )
            me = [user_id] * 2
            args += [*me, like, *me, like, like, *me, *me, like, like]
        rows = self.db.all(
            "SELECT r.id, r.title, r.titled, r.gist, r.unsaid, r.status, r.step, r.progress, r.recorded_at, r.duration_ms, r.deleted_at,"
            f" r.template, r.owner_id, o.name AS owner_name, {WORDS} AS words,"
            " (SELECT count(*) FROM items i WHERE i.record_id = r.id AND i.sheet = 0) AS items,"
            " (SELECT count(*) FROM items i WHERE i.record_id = r.id AND i.sheet = 0 AND i.checked_at IS NOT NULL) AS checked"
            f" FROM records r JOIN users o ON o.id = r.owner_id WHERE {where} ORDER BY r.recorded_at DESC LIMIT 500",
            user_id,
            user_id,
            *args,
        )
        for row in rows:
            form = json.loads(row.pop("template"))
            row |= {"form": form["name"], "form_id": form["id"], "mine": row.pop("owner_id") == user_id}
            row["shape"] = self.shape(row["id"], row["duration_ms"])
            brief = outward(row, form)
            row["brief"] = f"{brief[0]}: {brief[1]}" if brief[1] else ""  # to go into another record
            if not row.pop("words"):
                row["title"], row["gist"] = brief
            elif words:
                row["hit"] = self._hit(row["id"], words[0])
            del row["titled"], row["unsaid"]
        return rows

    def shape(self, record_id: str, duration_ms: int, bins: int = 96) -> list[int]:
        """Who speaks in each slice of the talk: 0 for nobody, otherwise the speaker's place from 1."""
        if not duration_ms:
            return []
        grid = np.zeros((9, bins))
        for u in self.db.all("SELECT start_ms, end_ms, speaker FROM utterances WHERE record_id = ?", record_id):
            a, b = u["start_ms"] * bins / duration_ms, u["end_ms"] * bins / duration_ms
            for i in range(int(a), min(bins, int(b) + 1)):
                grid[min(8, (u["speaker"] or 0) + 1), i] += max(0.0, min(b, i + 1) - max(a, i))
        best = grid.argmax(axis=0)
        return [int(best[i]) if grid[:, i].max() > 0.15 else 0 for i in range(bins)]

    def _hit(self, record_id: str, word: str) -> dict[str, Any] | None:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", word) + "%"
        return self.db.one(
            "SELECT id, start_ms, text FROM utterances WHERE record_id = ?"
            " AND (text LIKE ? ESCAPE '\\' OR translated LIKE ? ESCAPE '\\') ORDER BY start_ms LIMIT 1",
            record_id,
            like,
            like,
        )

    # ---- one record

    def full(self, record: dict[str, Any]) -> dict[str, Any]:
        rid = record["id"]
        out = {k: v for k, v in record.items() if k not in ("file_key", "template", "consent", "owner_id")}
        out["form"] = json.loads(record["template"])
        out["consent"] = json.loads(record["consent"])
        out["owner_name"] = self.db.value("SELECT name FROM users WHERE id = ?", record["owner_id"])
        out["speakers"] = self.db.all("SELECT idx, name, guess FROM speakers WHERE record_id = ? ORDER BY idx", rid)
        out["utterances"] = self.db.all(
            "SELECT id, start_ms, end_ms, speaker, text, translated, hidden, other, edited_at IS NOT NULL AS edited"
            " FROM utterances WHERE record_id = ? ORDER BY start_ms, id",
            rid,
        )
        for u in out["utterances"]:
            u["doubt"] = misheard(u["text"], u["other"]) if u["other"] else ""
            u["other"] = u["other"] if u["doubt"] or u["other"] is None else ""
        out["notes"] = self.db.all(
            "SELECT n.id, n.at_ms, n.kind, n.text, u.name AS by FROM notes n JOIN users u ON u.id = n.user_id"
            " WHERE record_id = ? ORDER BY at_ms, n.id",
            rid,
        )
        out["items"] = self.items(rid)
        out["questions"] = [
            q | {"answer": json.loads(q["answer"])}
            for q in self.db.all("SELECT id, question, answer, created_at FROM questions WHERE record_id = ?", rid)
        ]
        out["passages"] = self.passages(rid)
        out["sheets"] = [
            s | {"form": json.loads(s.pop("template"))}
            for s in self.db.all(
                "SELECT id, template, gist, stale, unsaid, error FROM sheets WHERE record_id = ? ORDER BY id", rid
            )
        ]
        out["pending"] = self.pending(rid)
        out["unheard"] = (
            self.cfg.second != "off"
            and record["status"] == READY
            and record["audio"] == "kept"
            and "listen" not in out["pending"]
            and any(u["other"] is None for u in out["utterances"])
        )
        if record["access"] == "note":
            for s in out["sheets"]:
                s["gist"] = outward(record, out["form"], s)[1]
            out["title"], out["gist"] = outward(record, out["form"])
            hidden = {u["id"] for u in out["utterances"] if u["hidden"]}
            out["items"] = [i for i in out["items"] if not i["cites"] or set(i["cites"]) - hidden]
            out |= {k: [] for k in ("utterances", "notes", "questions", "passages")} | {"audio": "none", "context": ""}
            # The numbers in question come from the words
            doubts = set(self.doubts(rid).values())
            out["items"] = [
                i | {"cites": [], "flags": list(dict.fromkeys(DOUBT if f in doubts else f for f in i["flags"]))}
                for i in out["items"]
            ]
        return out

    def passages(self, record_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT id, start_ms, title, points FROM passages WHERE record_id = ? ORDER BY start_ms, id", record_id
        )
        return [r | {"points": json.loads(r["points"])} for r in rows]

    def pending(self, record_id: str) -> list[str]:
        """What is still being written: `note`, `passages`, `translation` or `sheet 3`."""
        rows = self.db.all("SELECT kind, sheet FROM jobs WHERE record_id = ? AND tries >= 0 ORDER BY id", record_id)
        return [f"sheet {r['sheet']}" if r["kind"] == "sheet" else r["kind"] for r in rows]

    def items(self, record_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT i.id, i.sheet, i.section, i.text, i.extra, i.cites, i.flags, i.edited, i.checked_at, u.name AS checked_by"
            " FROM items i LEFT JOIN users u ON u.id = i.checked_by WHERE i.record_id = ? ORDER BY i.pos, i.id",
            record_id,
        )
        doubts = self.doubts(record_id)
        out = [r | {k: json.loads(r[k]) for k in ("extra", "cites", "flags")} for r in rows]
        return [i | {"flags": i["flags"] + [doubts[c] for c in i["cites"] if c in doubts]} for i in out]

    def doubts(self, record_id: str) -> dict[int, str]:
        """The utterances in which another model heard other numbers, until a person has decided."""
        rows = self.db.all("SELECT id, text, other FROM utterances WHERE record_id = ? AND other != ''", record_id)
        return {r["id"]: doubt for r in rows if (doubt := misheard(r["text"], r["other"]))}

    def heard_again(self, record_id: str, utterance: dict[str, Any], other: str) -> None:
        """Keep what the other model heard if its numbers differ. Lines approved before that need another look."""
        doubt = bool(misheard(utterance["text"], other))
        with self.db.write() as con:
            done = con.execute(
                "UPDATE utterances SET other = ? WHERE id = ? AND text = ?",
                (other if doubt else "", utterance["id"], utterance["text"]),
            )
            if doubt and done.rowcount:
                con.execute(
                    "UPDATE items SET checked_by = NULL, checked_at = NULL WHERE record_id = ?"
                    " AND EXISTS (SELECT 1 FROM json_each(items.cites) WHERE value = ?)",
                    (record_id, utterance["id"]),
                )

    def settle_doubt(self, record_id: str, utterance_id: int) -> None:
        """A person listened, and the numbers are right as they are written."""
        with self.db.write() as con:
            done = con.execute(
                "UPDATE utterances SET other = '' WHERE id = ? AND record_id = ?", (utterance_id, record_id)
            )
            if not done.rowcount:
                raise NotFound

    def touch(self, record_id: str, **values: Any) -> None:
        values["updated_at"] = now()
        names = ", ".join(f"{k} = ?" for k in values)
        self.db.run(f"UPDATE records SET {names} WHERE id = ?", *values.values(), record_id)

    # ---- transcript edits

    def edit_utterance(self, record_id: str, utterance_id: int, user_id: str, **values: Any) -> None:
        names = ", ".join(f"{k} = ?" for k in values)
        with self.db.write() as con:
            done = con.execute(
                f"UPDATE utterances SET {names}, edited_by = ?, edited_at = ? WHERE id = ? AND record_id = ?",
                (*values.values(), user_id, now(), utterance_id, record_id),
            )
            if not done.rowcount:
                raise NotFound
            if "text" in values:
                con.execute("UPDATE utterances SET translated = '', other = '' WHERE id = ?", (utterance_id,))
            if "speaker" in values:
                con.execute(
                    "INSERT OR IGNORE INTO speakers (record_id, idx) VALUES (?, ?)", (record_id, values["speaker"])
                )
            if "hidden" in values:
                self._mark_unsaid(con, record_id, values["hidden"])
            self._mark_stale(con, record_id)

    def split_utterance(self, record_id: str, utterance_id: int, at: int, user_id: str) -> int:
        """Cut one utterance in two at a letter. The time is shared out by length."""
        with self.db.write() as con:
            u = self.db.one("SELECT * FROM utterances WHERE id = ? AND record_id = ?", utterance_id, record_id)
            if not u:
                raise NotFound
            head, tail = u["text"][:at].rstrip(), u["text"][at:].lstrip()
            if not head or not tail:
                raise ValueError("문장 가운데에서만 나눌 수 있습니다.")
            others = _split_other(u["other"], head, tail)
            middle = u["start_ms"] + int((u["end_ms"] - u["start_ms"]) * at / len(u["text"]))
            con.execute(
                "UPDATE utterances SET text = ?, translated = '', other = ?, end_ms = ?, edited_by = ?, edited_at = ?"
                " WHERE id = ?",
                (head, others[0], middle, user_id, now(), utterance_id),
            )
            new = con.execute(
                "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard, other, hidden, edited_by,"
                " edited_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (record_id, middle, u["end_ms"], u["speaker"], tail, tail, others[1], u["hidden"], user_id, now()),
            ).lastrowid
            # What was written from the whole now rests on both halves, and so does a doubt about either
            for i in self.db.all("SELECT id, cites FROM items WHERE record_id = ?", record_id):
                cites = json.loads(i["cites"])
                if utterance_id in cites:
                    cites.insert(cites.index(utterance_id) + 1, new)
                    con.execute("UPDATE items SET cites = ? WHERE id = ?", (dumps(cites), i["id"]))
            self._mark_stale(con, record_id)
            return new

    def replace_text(self, record_id: str, old: str, new: str, user_id: str) -> int:
        """Correct a misheard word everywhere in the record, in the transcript and in the note."""
        with self.db.write() as con:
            count = 0
            for u in self.db.all("SELECT id, text, other FROM utterances WHERE record_id = ?", record_id):
                text = correct(u["text"], {old: new})
                if text != u["text"]:
                    count += u["text"].count(old)
                    con.execute(
                        "UPDATE utterances SET text = ?, translated = '', edited_by = ?, edited_at = ? WHERE id = ?",
                        (text, user_id, now(), u["id"]),
                    )
                    if u["other"] and _settled(u["text"], text, u["other"]):
                        con.execute("UPDATE utterances SET other = '' WHERE id = ?", (u["id"],))
            self._reword(con, record_id, lambda text: correct(text, {old: new}))
            title = self.db.value("SELECT title FROM records WHERE id = ?", record_id)
            con.execute("UPDATE records SET title = ? WHERE id = ?", (correct(title, {old: new}), record_id))
            return count

    def merge_speakers(self, record_id: str, source: int, target: int) -> None:
        """Raises ValueError when the other speaker is not there: the words would belong to nobody."""
        with self.db.write() as con:
            if not self.db.value("SELECT 1 FROM speakers WHERE record_id = ? AND idx = ?", record_id, target):
                raise ValueError("합칠 화자가 없습니다. 화면을 새로 고친 뒤 다시 해 주세요.")
            con.execute(
                "UPDATE utterances SET speaker = ? WHERE record_id = ? AND speaker = ?", (target, record_id, source)
            )
            con.execute("DELETE FROM speakers WHERE record_id = ? AND idx = ?", (record_id, source))
            self._mark_stale(con, record_id)

    def name_speaker(self, record_id: str, index: int, name: str) -> None:
        """Name a speaker, in the note as well: it may call them by their number. An earlier name can't be told
        from the same word meaning something else (환자, 김), so then the note has to be written again."""
        label = re.compile(rf"화자 {index + 1}(?!\d)")
        with self.db.write() as con:
            before = self.db.one("SELECT name, guess FROM speakers WHERE record_id = ? AND idx = ?", record_id, index)
            called = (before["name"] or before["guess"]) if before else ""
            if called and called != name:
                self._mark_stale(con, record_id)
            con.execute("INSERT OR IGNORE INTO speakers (record_id, idx) VALUES (?,?)", (record_id, index))
            con.execute("UPDATE speakers SET name = ? WHERE record_id = ? AND idx = ?", (name, record_id, index))
            if not name:
                return
            self._reword(con, record_id, lambda text: label.sub(lambda _: name, text))

    def _reword(self, con: Any, record_id: str, change: Callable[[str], str]) -> None:
        """Change words in everything that was written about a talk."""
        for i in self.db.all("SELECT id, text, extra FROM items WHERE record_id = ?", record_id):
            extra = dumps({k: change(v) for k, v in json.loads(i["extra"]).items()})
            con.execute("UPDATE items SET text = ?, extra = ? WHERE id = ?", (change(i["text"]), extra, i["id"]))
        for p in self.passages(record_id):
            points = dumps([x | {"text": change(x["text"])} for x in p["points"]])
            con.execute("UPDATE passages SET title = ?, points = ? WHERE id = ?", (change(p["title"]), points, p["id"]))
        for s in self.db.all("SELECT id, gist FROM sheets WHERE record_id = ?", record_id):
            con.execute("UPDATE sheets SET gist = ? WHERE id = ?", (change(s["gist"]), s["id"]))
        gist = self.db.value("SELECT gist FROM records WHERE id = ?", record_id)
        con.execute("UPDATE records SET gist = ? WHERE id = ?", (change(gist), record_id))

    def _mark_unsaid(self, con: Any, record_id: str, hidden: bool) -> None:
        """Words were left out of what was already written, or put back in."""
        if not hidden and self.db.value("SELECT 1 FROM utterances WHERE record_id = ? AND hidden = 1", record_id):
            return  # others are still out
        con.execute("UPDATE records SET unsaid = ? WHERE id = ?", (int(hidden), record_id))
        con.execute("UPDATE sheets SET unsaid = ? WHERE record_id = ?", (int(hidden), record_id))

    @staticmethod
    def _mark_stale(con: Any, record_id: str) -> None:
        con.execute(
            "UPDATE records SET stale = 1, updated_at = ? WHERE id = ?"
            " AND EXISTS (SELECT 1 FROM items WHERE record_id = records.id AND sheet = 0)",
            (now(), record_id),
        )
        con.execute("UPDATE sheets SET stale = 1 WHERE record_id = ?", (record_id,))

    # ---- words the place uses

    def terms(self) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT id, word, misheard, about FROM terms ORDER BY word")
        return [r | {"misheard": json.loads(r["misheard"])} for r in rows]

    def corrections(self) -> dict[str, str]:
        pairs = {wrong: t["word"] for t in self.terms() for wrong in t["misheard"]}
        out = {}
        for wrong, right in pairs.items():
            passed = {wrong}
            while right in pairs and right not in passed:
                passed.add(right)
                right = pairs[right]
            if right not in passed:  # words that lead back to each other leave open which one is right
                out[wrong] = right
        return out

    # ---- files

    def _path(self, record_id: str, name: str) -> Path:
        return self.cfg.data_dir / "audio" / record_id / name

    def sealed(self, record: dict[str, Any], name: str, *, create: bool = False) -> SealedFile:
        """`live`: raw samples while recording. `upload`: the file as sent. `play`: mp3 for listening."""
        key = self.vault.unwrap(record["file_key"])
        return SealedFile(self._path(record["id"], name), key, create=create, torn=name == "live")

    def has_file(self, record_id: str, name: str) -> bool:
        return self._path(record_id, name).exists()

    def drop_file(self, record_id: str, name: str) -> None:
        self._path(record_id, name).unlink(missing_ok=True)

    def live_ms(self, record: dict[str, Any]) -> int:
        if not self.has_file(record["id"], "live"):
            return 0
        with self.sealed(record, "live") as f:
            return f.size // BYTES_PER_MS

    def reopen(self, record: dict[str, Any], **values: Any) -> None:
        """Let a finished record be continued. The recording goes on behind the sound that is already there."""
        rid = record["id"]
        with self.db.write() as con:  # taking the sound apart takes a while: meanwhile nothing else may start
            claimed = con.execute(
                "UPDATE records SET status = ?, step = ? WHERE id = ? AND status = ? AND audio = 'kept'"
                " AND joined_ms = 0 AND deleted_at IS NULL",
                (WORKING, REOPENING, rid, READY),
            )
        if not claimed.rowcount:
            raise ValueError("음성이 남아 있고 받아쓰기가 끝난 기록만 이어서 녹음할 수 있습니다.")
        try:
            joined_ms = self._unpack(record)
            with self.db.write() as con:
                # Papers that were still being written are not, and say so. The rest is written again at the end.
                con.execute(
                    "UPDATE sheets SET stale = 1 WHERE id IN (SELECT sheet FROM jobs WHERE record_id = ?)", (rid,)
                )
                con.execute("DELETE FROM jobs WHERE record_id = ?", (rid,))
                con.execute("UPDATE records SET stale = 1 WHERE id = ? AND error != ''", (rid,))
                self.touch(rid, status=PAUSED, step="", error="", joined_ms=joined_ms, **values)
        except BaseException:
            self.drop_file(rid, "live.new")
            self.drop_file(rid, "live")
            self.touch(rid, status=READY, step="")
            raise

    def _unpack(self, record: dict[str, Any]) -> int:
        """The sound of a finished record as samples again, to record behind. Returns its length in ms."""
        rid = record["id"]
        with self.sealed(record, "play") as f:
            sound = decode(f.read())
        joined_ms = len(sound) * 2 // BYTES_PER_MS // WHOLE_MS * WHOLE_MS
        data = sound.tobytes()[: joined_ms * BYTES_PER_MS]
        self.drop_file(rid, "live.new")
        with self.sealed(record, "live.new", create=True) as f:
            for start in range(0, len(data), 1 << 20):
                f.append(data[start : start + (1 << 20)])
            f.sync()
        self._path(rid, "live.new").rename(self._path(rid, "live"))
        return joined_ms

    def drop_audio(self, record_id: str) -> bool:
        """True when a new part that was never written down went with it."""
        for name in ("live", "live.new", "upload", "play", "play.new"):
            self.drop_file(record_id, name)
        joined = self.db.value("SELECT joined_ms FROM records WHERE id = ?", record_id)
        with self.db.write() as con:
            self.touch(record_id, audio="deleted", joined_ms=0)
            if joined:  # the new part is gone with its sound, and what was there before is whole
                self.forget_from(con, record_id, joined)
                self.touch(record_id, status=READY, step="", error="", duration_ms=joined)
        return bool(joined)

    @staticmethod
    def forget_from(con: Any, record_id: str, start_ms: int) -> None:
        for table in ("utterances", "passages"):
            con.execute(f"DELETE FROM {table} WHERE record_id = ? AND start_ms >= ?", (record_id, start_ms))

    def destroy(self, record_id: str) -> None:
        """Delete for good. The record's key goes with its row, and without it the files say nothing."""
        self.db.run("DELETE FROM records WHERE id = ?", record_id)
        shutil.rmtree(self._path(record_id, "live").parent, ignore_errors=True)
