"""The encrypted database (SQLCipher) and its schema."""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import sqlcipher3.dbapi2 as sqlite

# Append a new script to upgrade existing installations. Never edit one that has shipped.
MIGRATIONS = [
    """
    CREATE TABLE users (
      id TEXT PRIMARY KEY, login TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
      role TEXT NOT NULL CHECK (role IN ('admin', 'member')), password TEXT NOT NULL,
      must_change INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL);
    CREATE TABLE sessions (
      token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
      created_at REAL NOT NULL, seen_at REAL NOT NULL);
    CREATE TABLE templates (
      id TEXT PRIMARY KEY, owner_id TEXT REFERENCES users ON DELETE CASCADE, name TEXT NOT NULL,
      about TEXT NOT NULL DEFAULT '', roles TEXT NOT NULL DEFAULT '[]', sections TEXT NOT NULL,
      tone TEXT NOT NULL DEFAULT 'note',
      shared INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL);
    CREATE TABLE records (
      id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users, title TEXT NOT NULL,
      titled INTEGER NOT NULL DEFAULT 0, template TEXT NOT NULL, status TEXT NOT NULL,
      step TEXT NOT NULL DEFAULT '', progress REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
      recorded_at REAL NOT NULL, duration_ms INTEGER NOT NULL DEFAULT 0, speakers_hint INTEGER NOT NULL DEFAULT 0,
      context TEXT NOT NULL DEFAULT '', other_language TEXT NOT NULL DEFAULT '', consent TEXT NOT NULL DEFAULT '{}',
      gist TEXT NOT NULL DEFAULT '',
      stale INTEGER NOT NULL DEFAULT 0, audio TEXT NOT NULL DEFAULT 'none', file_key BLOB NOT NULL,
      created_at REAL NOT NULL, updated_at REAL NOT NULL, deleted_at REAL);
    CREATE INDEX records_owner ON records (owner_id, recorded_at DESC);
    CREATE TABLE speakers (
      record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE, idx INTEGER NOT NULL,
      name TEXT NOT NULL DEFAULT '', guess TEXT NOT NULL DEFAULT '', PRIMARY KEY (record_id, idx));
    CREATE TABLE utterances (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL, speaker INTEGER, text TEXT NOT NULL,
      heard TEXT NOT NULL, translated TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0, edited_by TEXT, edited_at REAL);
    CREATE INDEX utterances_record ON utterances (record_id, start_ms);
    CREATE TABLE notes (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      user_id TEXT NOT NULL REFERENCES users, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL);
    CREATE INDEX notes_record ON notes (record_id, at_ms);
    CREATE TABLE passages (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      start_ms INTEGER NOT NULL, title TEXT NOT NULL, points TEXT NOT NULL);
    CREATE INDEX passages_record ON passages (record_id, start_ms);
    CREATE TABLE sheets (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      template TEXT NOT NULL, gist TEXT NOT NULL DEFAULT '', stale INTEGER NOT NULL DEFAULT 0,
      error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
    CREATE INDEX sheets_record ON sheets (record_id);
    CREATE TABLE items (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      sheet INTEGER NOT NULL DEFAULT 0, section TEXT NOT NULL, pos INTEGER NOT NULL, text TEXT NOT NULL, extra TEXT NOT NULL DEFAULT '{}',
      cites TEXT NOT NULL DEFAULT '[]', flags TEXT NOT NULL DEFAULT '[]', edited INTEGER NOT NULL DEFAULT 0,
      checked_by TEXT, checked_at REAL);
    CREATE INDEX items_record ON items (record_id, sheet, pos);
    CREATE TABLE questions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      user_id TEXT NOT NULL REFERENCES users, question TEXT NOT NULL, answer TEXT NOT NULL, created_at REAL NOT NULL);
    CREATE TABLE shares (
      record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users,
      level INTEGER NOT NULL, PRIMARY KEY (record_id, user_id));
    CREATE TABLE folders (
      id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users, name TEXT NOT NULL,
      about TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
    CREATE TABLE folder_records (
      folder_id TEXT NOT NULL REFERENCES folders ON DELETE CASCADE,
      record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE, PRIMARY KEY (folder_id, record_id));
    CREATE INDEX folder_records_record ON folder_records (record_id);
    CREATE TABLE folder_shares (
      folder_id TEXT NOT NULL REFERENCES folders ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users,
      level INTEGER NOT NULL, PRIMARY KEY (folder_id, user_id));
    -- Everyone who reaches a record that is not theirs, by whichever way. Levels: records.LEVELS
    CREATE VIEW reach (record_id, user_id, level) AS
      SELECT record_id, user_id, level FROM shares
      UNION ALL SELECT r.record_id, s.user_id, s.level FROM folder_records r JOIN folder_shares s USING (folder_id)
      UNION ALL SELECT r.record_id, f.owner_id, 3 FROM folder_records r JOIN folders f ON f.id = r.folder_id;
    CREATE TABLE terms (
      id INTEGER PRIMARY KEY AUTOINCREMENT, word TEXT NOT NULL UNIQUE, misheard TEXT NOT NULL DEFAULT '[]',
      about TEXT NOT NULL DEFAULT '', created_by TEXT, created_at REAL NOT NULL);
    CREATE TABLE jobs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE,
      kind TEXT NOT NULL, sheet INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, user_id TEXT, user_name TEXT NOT NULL,
      action TEXT NOT NULL, record_id TEXT, detail TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '',
      prev TEXT NOT NULL, hash TEXT NOT NULL);
    """,
    # What another model heard, when its numbers differ. '': they agree, or a person has decided. NULL: not compared.
    "ALTER TABLE utterances ADD COLUMN other TEXT",
    # The lasting id of a company account in its directory. '' for accounts of Synopsis itself.
    """
    ALTER TABLE users ADD COLUMN directory TEXT NOT NULL DEFAULT '';
    CREATE UNIQUE INDEX users_directory ON users (directory) WHERE directory != '';
    """,
    # joined_ms: where the new part starts while a finished record is being continued, otherwise 0.
    # continued_at: when a part was last added. The storage periods count from then.
    """
    ALTER TABLE records ADD COLUMN joined_ms INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE records ADD COLUMN continued_at REAL NOT NULL DEFAULT 0;
    """,
    # Headings and translations of a long talk give way to notes. Everything before done_ms is finished.
    "ALTER TABLE jobs ADD COLUMN done_ms INTEGER NOT NULL DEFAULT 0",
    # The voices hardly stood out from the noise around them, so more words than usual may be wrong.
    "ALTER TABLE records ADD COLUMN noisy INTEGER NOT NULL DEFAULT 0",
    # What the company's sign-in server gave for this session, to ask later whether the person may still come in.
    "ALTER TABLE sessions ADD COLUMN pass TEXT NOT NULL DEFAULT ''",
    # Records on their way to other programs. body: what a person sent, until the program has taken it.
    """
    CREATE TABLE layouts (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL);
    CREATE TABLE programs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, key TEXT NOT NULL UNIQUE,
      created_at REAL NOT NULL, seen_at REAL);
    CREATE TABLE outbox (
      id INTEGER PRIMARY KEY AUTOINCREMENT, program_id INTEGER NOT NULL REFERENCES programs ON DELETE CASCADE,
      record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE, user_id TEXT NOT NULL REFERENCES users,
      reference TEXT NOT NULL DEFAULT '', body TEXT NOT NULL, sent_at REAL NOT NULL, taken_at REAL);
    CREATE INDEX outbox_program ON outbox (program_id, taken_at);
    CREATE INDEX outbox_record ON outbox (record_id);
    """,
    # unsaid: the summary (and a title that the model gave) was written while words were still in that a person has
    # left out since. Nobody who may not read those words sees it until it is written again.
    """
    ALTER TABLE records ADD COLUMN unsaid INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE sheets ADD COLUMN unsaid INTEGER NOT NULL DEFAULT 0;
    UPDATE records SET unsaid = 1 WHERE stale = 1
      AND EXISTS (SELECT 1 FROM utterances u WHERE u.record_id = records.id AND u.hidden = 1);
    UPDATE sheets SET unsaid = 1 WHERE stale = 1
      AND EXISTS (SELECT 1 FROM utterances u WHERE u.record_id = sheets.record_id AND u.hidden = 1);
    """,
    # The database keeps `unsaid` right by itself, so that it also is after a while with the version before. A
    # title that it kept may still say them. (It does clear the mark of a paper that words are left out of while it is
    # being written.)
    # carried: sound that a page still held when another took over, and that was put behind the rest later.
    """
    CREATE TRIGGER words_left_out AFTER UPDATE OF hidden ON utterances WHEN NEW.hidden != OLD.hidden AND (NEW.hidden = 1
      OR NOT EXISTS (SELECT 1 FROM utterances u WHERE u.record_id = NEW.record_id AND u.hidden = 1))
    BEGIN
      UPDATE records SET unsaid = NEW.hidden WHERE id = NEW.record_id;
      UPDATE sheets SET unsaid = NEW.hidden WHERE record_id = NEW.record_id;
    END;
    CREATE TRIGGER note_written AFTER UPDATE OF stale ON records WHEN NEW.stale = 0 AND NEW.status = 'ready'
      AND (NEW.titled = 1 OR NEW.title != OLD.title)
    BEGIN UPDATE records SET unsaid = 0 WHERE id = NEW.id; END;
    CREATE TRIGGER sheet_written AFTER UPDATE OF stale ON sheets WHEN NEW.stale = 0
    BEGIN UPDATE sheets SET unsaid = 0 WHERE id = NEW.id; END;
    CREATE TABLE carried (
      record_id TEXT NOT NULL REFERENCES records ON DELETE CASCADE, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
      PRIMARY KEY (record_id, start_ms));
    """,
]


def new_id() -> str:
    return secrets.token_urlsafe(12)


def now() -> float:
    return time.time()


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Database:
    """One connection per thread. Writes go through `write()`, one at a time."""

    def __init__(self, path: Path, key_hex: str):
        self._path = path
        self._key = key_hex
        self._local = threading.local()
        self._lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        self._migrate()

    def _connect(self) -> Any:
        con = sqlite.connect(str(self._path), timeout=30, isolation_level=None)
        con.execute(f"PRAGMA key = \"x'{self._key}'\"")
        con.row_factory = sqlite.Row
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = FULL")
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA secure_delete = ON")
        con.execute("PRAGMA temp_store = MEMORY")
        return con

    @property
    def _con(self) -> Any:
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = self._connect()
        return con

    def _migrate(self) -> None:
        version = self._con.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self._con.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")

    def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in self._con.execute(sql, args).fetchall()]

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        row = self._con.execute(sql, args).fetchone()
        return dict(row) if row else None

    def value(self, sql: str, *args: Any) -> Any:
        row = self._con.execute(sql, args).fetchone()
        return row[0] if row else None

    @contextmanager
    def write(self) -> Iterator[Any]:
        """A transaction. Nested calls join the outer one."""
        with self._lock:
            con = self._con
            if con.in_transaction:
                yield con
                return
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
            except BaseException:
                con.execute("ROLLBACK")
                raise
            con.execute("COMMIT")

    def run(self, sql: str, *args: Any) -> int:
        """One write statement. Returns the new row id."""
        with self.write() as con:
            return con.execute(sql, args).lastrowid

    def backup(self, target: Path) -> None:
        """A consistent, still encrypted copy."""
        with self._lock:
            self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._con.execute(f"ATTACH DATABASE ? AS copy KEY \"x'{self._key}'\"", (str(target),))
            try:
                self._con.execute("SELECT sqlcipher_export('copy')")
                version = self._con.execute("PRAGMA user_version").fetchone()[0]
                self._con.execute(f"PRAGMA copy.user_version = {version}")
            finally:
                self._con.execute("DETACH DATABASE copy")
