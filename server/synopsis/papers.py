"""The text of a paper that a person picked, to prepare for a talk.

A file from outside is the likeliest thing to break a parser. So it is read in a process of its own that may use only
so much time and memory and hands back nothing but text. On Linux that process also gives up the right to open other
files, the keys and the database among them, before it looks at the paper.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import threading
import zipfile
from collections.abc import Iterator
from typing import Any, NamedTuple

MAX_FILE = 20 * 1024 * 1024
MAX_OPEN = 60 * 1024 * 1024  # a small zip file can hold a very large one
MAX_TEXT = 20_000  # letters. Far more than there is room for, so that the page can say how much is left out.
SECONDS = 20
MEMORY = 1024 * 1024 * 1024

UNREADABLE = "글을 읽을 수 없는 파일입니다. 파일이 깨졌거나 암호가 걸려 있는지 확인해 주세요."
UNKNOWN = "PDF, 워드(docx), 한글(hwpx), 텍스트 파일만 읽을 수 있습니다."
LOCKED = "암호가 걸린 파일입니다. 암호를 풀고 저장해 다시 골라 주세요."
OLD = "예전 형식의 파일입니다. 한글이나 워드에서 hwpx, docx, PDF로 저장해 다시 골라 주세요."
NO_TEXT = "글자가 없는 파일입니다. 종이를 찍거나 스캔한 파일은 읽을 수 없습니다."
TOO_LONG = "너무 길거나 복잡한 파일입니다. 필요한 부분만 따로 저장해 다시 골라 주세요."
WHY = {
    3: UNKNOWN,
    4: TOO_LONG,
    -9: TOO_LONG,
    -24: TOO_LONG,
}  # by the exit code of the other process; < 0 is out of time
SOME = 5  # its exit code when a part could not be read


class PaperError(ValueError):
    """Says what to do, in the words of the person who picked the file."""


class Paper(NamedTuple):
    text: str  # up to MAX_TEXT letters
    whole: bool  # False when some pages could not be read


def read(data: bytes) -> Paper:
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        # Word wraps a locked docx in the container of the old format
        raise PaperError(LOCKED if "EncryptedPackage".encode("utf-16-le") in data else OLD)
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "PYTHONPATH", "LANG", "SYSTEMROOT")}
    with subprocess.Popen(
        [sys.executable, "-m", "synopsis.papers"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=keep | {"PYTHONIOENCODING": "utf-8"},
    ) as child:
        assert child.stdin and child.stdout
        late = threading.Timer(SECONDS, child.kill)
        late.start()
        try:
            with contextlib.suppress(BrokenPipeError):
                child.stdin.write(data)
                child.stdin.close()
            out = child.stdout.read(MAX_TEXT * 4)  # and no more, whatever has become of the child
            if child.stdout.read(1):
                child.kill()
        finally:
            code = child.wait()
            late.cancel()
    if code not in (0, SOME):
        raise PaperError(WHY.get(code, UNREADABLE))
    text = out.decode("utf-8", "replace").strip()
    if not text:
        raise PaperError(NO_TEXT)
    return Paper(text, code == 0)


# ---- in the other process


class _TooLong(Exception):
    pass


def lines_of(data: bytes) -> Iterator[str | None]:
    """The lines, and None where a part could not be read."""
    if b"%PDF-" in data[:1024]:  # some programs write a little before it
        return _pdf(data)
    if data.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            parts = [n for n in names if re.fullmatch(r"word/document\d*\.xml", n)][:1] or sorted(
                (n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)),
                key=lambda n: (len(n), n),  # section10 after section9
            )
            if not parts:
                raise LookupError
            looks = "Contents/header.xml"  # of the letters in Hangul
            parts += [n for n in ("word/footnotes.xml", "word/endnotes.xml", looks) if n in names]
            if sum(z.getinfo(n).file_size for n in parts) > MAX_OPEN:
                raise _TooLong
            return _xml([z.read(n) for n in parts if n != looks], z.read(looks) if looks in parts else b"")
    if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise LookupError
    return _plain(data)


def _pdf(data: bytes) -> Iterator[str | None]:
    from pypdf import PdfReader, _cmap

    # Korean encodings that pypdf does not know. It would read them as something else, without an error.
    known = _cmap._predefined_cmap
    known.update({f"/{name}-{way}": "cp949" for name in ("KSC-EUC", "KSCms-UHC", "KSCms-UHC-HW") for way in "HV"})
    paper = PdfReader(io.BytesIO(data))
    for page in paper.pages:
        try:
            fonts, pictures = _used(_part(page, "/Resources"))
            if not all(_legible(f, known) for f in fonts):
                yield None
                continue
            text = page.extract_text()
            yield from text.splitlines()
            if len(text.strip()) < (50 if max(pictures, default=0) > 500_000 else 1) and pictures:
                yield None  # a scan, perhaps with a page number put on it
        except Exception:  # one odd page should not cost the others
            yield None
    try:
        for name, field in (paper.get_fields() or {}).items():  # what was typed into a form
            if isinstance(field.value, str) and field.value.strip() and not field.value.startswith("/"):
                yield f"{name}: {field.value}"
    except Exception:
        yield None


def _part(of: Any, name: str) -> Any:
    return of[name] if name in of else {}  # noqa: SIM401  .get() does not follow references


def _used(things: Any, depth: int = 5) -> tuple[list[Any], list[int]]:
    """The fonts of a page and the sizes of its pictures in dots, also of the pages drawn within it."""
    fonts = [f.get_object() for f in _part(things, "/Font").values()]
    pictures = []
    for thing in (t.get_object() for t in _part(things, "/XObject").values()):
        if _part(thing, "/Subtype") == "/Image":
            pictures.append(int(thing.get("/Width", 0)) * int(thing.get("/Height", 0)))
        elif depth:
            more = _used(_part(thing, "/Resources"), depth - 1)
            fonts += more[0]
            pictures += more[1]
    return fonts, pictures


def _legible(font: Any, known: dict[str, str]) -> bool:
    """False when the file has only the numbers of the letter shapes, or numbers nobody here can read."""
    way = _part(font, "/Encoding")
    if _part(font, "/Subtype") != "/Type0" or "/ToUnicode" in font:
        return True
    return (
        isinstance(way, str) and not way.startswith("/Identity") and (way in known or "UCS2" in way or "UTF16" in way)
    )


# Word and Hangul both write paragraphs (p) of text (t), and tables (tbl) of rows (tr) of cells (tc)
GAPS = {"tab", "br", "cr", "lineBreak", "fwSpace", "nbSpace"}
# Settings, text that was taken out with changes tracked, the second copy of a text box, and memos (in a fieldBegin)
SKIP = {"pPr", "del", "moveFrom", "Fallback", "fieldBegin", "hiddenComment"}
# Around the parts of Word's equations: 1/2 must not become 12
AROUND = {"num": "()", "den": ("/(", ")"), "sup": ("^(", ")"), "sub": ("_(", ")"), "deg": "[]"}
RAISED = {"superscript": ("^(", ")"), "subscript": ("_(", ")")}
SYMBOL = dict(zip("abgdmpDSW", "αβγδμπΔΣΩ", strict=True)) | dict(
    zip("\xa3\xb3\xb1\xb4\xb8\xb0\xb9\xbb\xa5\xac\xae\xb7", "≤≥±×÷°≠≈∞←→•", strict=True)
)
WINGDINGS = {"\xfe": "☑", "\xfd": "☒", "\xa8": "☐", "o": "☐", "\xfc": "✓", "\xfb": "✗", "\xe0": "→"}


class _Line:
    """A table or a text box can sit in the middle of a paragraph, so the line so far is handed around."""

    def __init__(self, raised: dict[str, str]) -> None:
        self.words: list[str] = []
        self.raised = raised  # looks of letters in Hangul that are super- or subscript
        self.gone = False  # inside what was taken out with changes tracked, in Hangul
        self.whole = True  # False once something could not be read

    def add(self, words: str | None) -> None:
        if words and not self.gone:
            self.words.append(words)

    def end(self) -> str:
        line = "".join(self.words)
        self.words = []
        return line


def _xml(parts: list[bytes], looks: bytes = b"") -> Iterator[str | None]:
    from lxml import etree

    safe = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    raised = {}
    if looks:
        for look in etree.fromstring(looks, safe).iter("{*}charPr"):
            for mark, kind in (("supscript", "superscript"), ("subscript", "subscript")):
                if look.find("{*}" + mark) is not None:
                    raised[look.get("id")] = kind
    for part in parts:
        said = _Line(raised)
        yield from _lines(etree.fromstring(part, safe), said)
        yield said.end()
        if said.gone or not said.whole:  # gone: nobody said where it ends, so what followed was left out
            yield None


def _name(e: Any) -> str:
    return e.tag.rpartition("}")[2] if isinstance(e.tag, str) else ""  # a comment has no name


def _val(e: Any, path: str, otherwise: str = "", name: str = "val") -> str:
    """An attribute further down. Word puts its namespace on attributes and Hangul does not."""
    found = e.find("/".join("{*}" + step for step in path.split("/")))
    if found is None:
        return otherwise
    return next((v for k, v in found.attrib.items() if k.rpartition("}")[2] == name), otherwise)


def _lines(node: Any, said: _Line) -> Iterator[str]:
    for e in node:
        name = _name(e)
        if name in SKIP:
            continue
        if name == "p":
            yield said.end()
            yield from _lines(e, said)
            yield said.end()
        elif name == "tbl":
            yield said.end()
            yield from _table(e, said)
        elif name == "t":
            _words(e, said)
        elif name in GAPS:
            said.add(" ")
        elif name == "noBreakHyphen":
            said.add("-")
        elif name == "sym":
            _symbol(e, said)
        elif name == "script":  # an equation in Hangul, written out like "1 over 2"
            said.add(f" {e.text or ''} ")
        else:
            before, after = _around(e, name, said)
            start = len(said.words)
            yield from _lines(e, said)
            if (before or after) and "".join(said.words[start:]).strip():
                said.words[start:] = [before, *said.words[start:], after]


def _around(e: Any, name: str, said: _Line) -> tuple[str, str]:
    if name in ("r", "run"):
        look = _val(e, "rPr/vertAlign") or said.raised.get(e.get("charPrIDRef"), "")
        before, after = RAISED.get(look, ("", ""))
    elif name == "d":  # brackets are a setting in Word's equations, not text
        before, after = _val(e, "dPr/begChr", "("), _val(e, "dPr/endChr", ")")
    elif name == "nary":
        before, after = _val(e, "naryPr/chr", "∫"), ""
    elif name == "rad":
        before, after = "√", ""
    elif name == "e" and _name(e.getparent()) == "rad":
        before, after = "(", ")"
    else:
        before, after = AROUND.get(name, ("", ""))
    return before, after


def _symbol(e: Any, said: _Line) -> None:
    """Word keeps a symbol from its Insert Symbol window as a font and a place in it."""
    at = {k.rpartition("}")[2]: v for k, v in e.attrib.items()}
    table = {"Symbol": SYMBOL, "Wingdings": WINGDINGS}.get(at.get("font", ""), {})
    letter = table.get(chr(int(at.get("char", "0"), 16) & 0xFF))
    said.whole = said.whole and letter is not None
    said.add(letter)


def _words(t: Any, said: _Line) -> None:
    """Hangul puts tabs and marks inside the text."""
    said.add(t.text)
    for e in t.iterdescendants():
        name = _name(e)
        if name in ("deleteBegin", "deleteEnd"):
            said.gone = name == "deleteBegin"
        said.add(" " if name in GAPS else e.text if name else None)
        said.add(e.tail)


def _table(table: Any, said: _Line) -> Iterator[str]:
    for part in table:
        if _name(part) == "caption":
            yield from _lines(part, said)
            yield said.end()
    for row in _nearest(table, "tr"):
        cells: list[list[str]] = [[]] * int(_val(row, "trPr/gridBefore", "0"))
        found = list(_nearest(row, "tc"))
        for cell in found:
            # Hangul leaves out the place of a cell that reaches down from the row above
            cells += [[]] * (int(_val(cell, "cellAddr", "0", "colAddr")) - len(cells))
            lines = [*_lines(cell, said), said.end()]
            wide = int(_val(cell, "tcPr/gridSpan") or _val(cell, "cellSpan", "1", "colSpan"))
            cells += [[line for line in lines if line.strip()], *[[]] * (wide - 1)]
        if len(found) == 1 or any(next(c.iter("{*}tbl"), None) is not None for c in found):
            for lines in cells:  # a frame around other things, not a row of figures
                yield from lines
        elif any(cells):
            yield " | ".join(" ".join(lines) for lines in cells)  # an empty cell keeps its place


def _nearest(node: Any, name: str) -> Iterator[Any]:
    """The rows of a table or the cells of a row, also inside a form field, but not those of a table within."""
    for e in node:
        if _name(e) == name:
            yield e
        elif _name(e) not in SKIP | {"caption", "tc"}:
            yield from _nearest(e, name)


def _plain(data: bytes) -> Iterator[str]:
    for encoding in ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp949"):
        try:
            return iter(data.decode(encoding).splitlines())
        except UnicodeDecodeError:
            continue
    raise LookupError


def _limits() -> None:
    try:
        import resource
    except ImportError:  # Windows
        return
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    if sys.platform == "linux":  # macOS does not support it
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        _shut_in([sys.prefix, sys.base_prefix, os.path.dirname(__file__), "/usr", "/lib", "/lib64"])


def can_shut_in() -> bool:
    """Whether this kernel has Landlock, and has it switched on."""
    if sys.platform != "linux":
        return False
    import ctypes

    return ctypes.CDLL(None).syscall(444, None, ctypes.c_size_t(0), 1) > 0


def _shut_in(readable: list[str]) -> bool:
    """From here on this process opens nothing but the code it runs on, starts no program and makes no TCP connection.

    Landlock, https://docs.kernel.org/userspace-api/landlock.html. False on a kernel without it.
    """
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    create, add, restrict = 444, 445, 446  # the same on every kind of processor
    version = libc.syscall(create, None, ctypes.c_size_t(0), 1)
    if version < 1:
        return False
    files = (1 << (13 + (version >= 2) + (version >= 3) + (version >= 5))) - 1  # every right this kernel knows
    rules = (ctypes.c_uint64 * 3)(files, 3 if version >= 4 else 0, 3 if version >= 6 else 0)
    size = 24 if version >= 6 else 16 if version >= 4 else 8
    ruleset = libc.syscall(create, rules, ctypes.c_size_t(size), 0)
    for path in filter(os.path.isdir, readable):
        place = os.open(path, os.O_PATH | os.O_CLOEXEC)
        rule = (1 << 2 | 1 << 3).to_bytes(8, sys.byteorder) + place.to_bytes(4, sys.byteorder)  # read files and folders
        libc.syscall(add, ruleset, 1, rule, 0)
        os.close(place)
    done = libc.prctl(38, 1, 0, 0, 0) == 0 and libc.syscall(restrict, ruleset, 0) == 0  # 38: no new privileges
    os.close(ruleset)
    return done


def main() -> int:
    data = sys.stdin.buffer.read()
    _limits()
    size, code = 0, 0
    try:
        for line in lines_of(data):
            if line is None:
                code = SOME
            elif line := " ".join(line.split()):
                # A PDF can hold halves of letters
                line = line[: MAX_TEXT - size].encode("utf-16", "surrogatepass").decode("utf-16", "replace")
                sys.stdout.write(line + "\n")
                size += len(line) + 1
                if size >= MAX_TEXT:
                    break
    except _TooLong:
        return 4
    except LookupError as e:
        if type(e) is LookupError:
            return 3
        raise
    return code


if __name__ == "__main__":
    sys.exit(main())
