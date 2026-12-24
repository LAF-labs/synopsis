import io
import subprocess
import sys
import zipfile

import pytest
from docx import Document
from synopsis import papers


def packed(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def hwpx(body: str, head: str = "") -> bytes:
    ns = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
    return packed(
        {"mimetype": b"application/hwp+zip", "Contents/section0.xml": f"{head}<hs:sec {ns}>{body}</hs:sec>".encode()}
    )


HELVETICA = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"


def pdf(text: str | bytes, font: bytes = HELVETICA, more: bytes = b"") -> bytes:
    """The smallest file with one line on one page."""
    show = b"<" + text.hex().encode() + b">" if isinstance(text, bytes) else f"({text})".encode()
    draw = b"BT /F1 24 Tf 72 700 Td " + show + b" Tj ET" if text else b""
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> "
        + more
        + b" >> /MediaBox [0 0 600 800] >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(draw), draw),
        font,
    ]
    out, places = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, part)
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"xref\n0 6\n0000000000 65535 f \n%strailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        table,
        len(out),
    )


def test_word_with_a_table():
    document, out = Document(), io.BytesIO()
    document.add_paragraph("3분기 안건")
    table = document.add_table(2, 2)
    for cell, text in zip((c for r in table.rows for c in r.cells), ("이름", "맡은 일", "김하나", "예산"), strict=True):
        cell.text = text
    document.add_paragraph("끝")
    document.save(out)
    assert papers.read(out.getvalue()).text == "3분기 안건\n이름 | 맡은 일\n김하나 | 예산\n끝"


def test_hangul_with_a_table_inside_a_paragraph():
    cell = "<hp:tc><hp:subList><hp:p><hp:run><hp:t>칸 하나</hp:t></hp:run></hp:p></hp:subList></hp:tc>"
    body = (
        "<hp:p><hp:run><hp:t>회의<hp:fwSpace/>자<hp:markpenBegin/>료</hp:t></hp:run><hp:run><hp:t><!-- x -->집</hp:t></hp:run></hp:p>"
        f"<hp:p><hp:run><hp:tbl><hp:tr>{cell}</hp:tr></hp:tbl><hp:t>표 뒤</hp:t></hp:run></hp:p>"
    )
    assert papers.read(hwpx(body)).text.splitlines() == ["회의 자료집", "칸 하나", "표 뒤"]


def word(body: str) -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return packed({"word/document.xml": f"<w:document {ns}><w:body>{body}</w:body></w:document>".encode()})


def run(text: str) -> str:
    return f"<w:r><w:t>{text}</w:t></w:r>"


def test_a_row_keeps_its_places():
    row = "".join(f"<w:tc><w:p>{run(t) if t else ''}</w:p></w:tc>" for t in ("예산", "100", "", "100"))
    assert papers.read(word(f"<w:tbl><w:tr>{row}</w:tr></w:tbl>")).text == "예산 | 100 | | 100"
    row = "".join(f"<hp:tc><hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p></hp:tc>" for t in ("김하나", "", "예산"))
    assert papers.read(hwpx(f"<hp:p><hp:tbl><hp:tr>{row}</hp:tr></hp:tbl></hp:p>")).text == "김하나 | | 예산"


def test_form_fields_and_tables_within_tables():
    field = f"<w:sdt><w:sdtContent><w:p>{run('칸')}</w:p></w:sdtContent></w:sdt>"
    inner = f"<w:tbl><w:tr><w:tc><w:p>{run('속')}</w:p></w:tc><w:tc><w:p>{run('표')}</w:p></w:tc></w:tr></w:tbl>"
    outer = f"<w:tbl><w:tr><w:tc><w:p>{run('겉')}</w:p>{inner}</w:tc></w:tr></w:tbl>"
    assert papers.read(word(field + outer)).text.splitlines() == ["칸", "겉", "속 | 표"]


def test_tracked_changes_are_read_as_they_would_be_accepted():
    body = f"<w:ins>{run('새 ')}</w:ins><w:del><w:r><w:delText>옛</w:delText></w:r></w:del><w:moveFrom>{run('옛')}</w:moveFrom>"
    assert papers.read(word(f"<w:p>{body}{run('말')}</w:p>")).text == "새 말"
    body = "<hp:t>새 <hp:deleteBegin/>옛</hp:t><hp:t>옛<hp:deleteEnd/>말</hp:t>"
    assert papers.read(hwpx(f"<hp:p>{body}</hp:p>")).text == "새 말"


def test_a_deletion_can_run_over_paragraphs():
    body = "<hp:p><hp:t>앞<hp:deleteBegin/>옛</hp:t></hp:p><hp:p><hp:t>옛{}뒤</hp:t></hp:p>"
    assert papers.read(hwpx(body.format("<hp:deleteEnd/>"))) == ("앞\n뒤", True)
    assert papers.read(hwpx(body.format(""))) == ("앞", False)


def test_equations_keep_their_shape_and_memos_stay_out():
    m = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
    half = "<m:f><m:num><m:r><m:t>1</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f>"
    power = "<m:sSup><m:e><m:r><m:t>10</m:t></m:r></m:e><m:sup><m:r><m:t>3</m:t></m:r></m:sup></m:sSup>"
    assert papers.read(word(f"<w:p><m:oMath {m}>{half}{power}</m:oMath></w:p>")).text == "(1)/(2)10^(3)"
    memo = '<hp:ctrl><hp:fieldBegin type="MEMO"><hp:subList><hp:p><hp:t>혼잣말</hp:t></hp:p></hp:subList></hp:fieldBegin></hp:ctrl>'
    body = f"<hp:p>{memo}<hp:t>값</hp:t><hp:equation><hp:script>1 over 2</hp:script></hp:equation></hp:p>"
    assert papers.read(hwpx(body)).text == "값 1 over 2"


def test_equations_keep_brackets_and_roots():
    m = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
    r = "<m:r><m:t>{}</m:t></m:r>".format
    body = f"{r(2)}<m:d><m:e>{r('a+b')}</m:e></m:d><m:rad><m:deg>{r(3)}</m:deg><m:e>{r('x')}</m:e></m:rad>"
    assert papers.read(word(f"<w:p><m:oMath {m}>{body}</m:oMath></w:p>")) == ("2(a+b)√[3](x)", True)


def test_small_letters_and_symbols_keep_their_meaning():
    up = '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>3</w:t></w:r>'
    sym = '<w:r><w:sym w:font="{}" w:char="{}"/></w:r>'.format
    assert papers.read(word(f"<w:p>{run('5×10')}{up}</w:p>")).text == "5×10^(3)"
    assert papers.read(word(f"<w:p>{run('혈압 ')}{sym('Symbol', 'F0B3')}{run('140')}</w:p>")) == ("혈압 ≥140", True)
    assert papers.read(word(f"<w:p>{run('혈압 ')}{sym('Webdings', 'F0B3')}{run('140')}</w:p>")).whole is False
    head = b'<h><charPr id="7"><supscript/></charPr></h>'
    body = b'<s><p><run charPrIDRef="1"><t>10</t></run><run charPrIDRef="7"><t>3</t></run></p></s>'
    assert papers.read(packed({"Contents/section0.xml": body, "Contents/header.xml": head})).text == "10^(3)"


def test_merged_cells_keep_the_columns():
    cell = '<tc><p><t>{}</t></p><cellAddr colAddr="{}"/><cellSpan colSpan="1"/></tc>'.format
    rows = [cell("김하나", 0) + cell("예산", 1) + cell("100", 2), cell("일정", 1) + cell("200", 2)]
    body = "<s><p><tbl>" + "".join(f"<tr>{r}</tr>" for r in rows) + "</tbl></p></s>"
    assert papers.read(packed({"Contents/section0.xml": body.encode()})).text.splitlines() == [
        "김하나 | 예산 | 100",
        "| 일정 | 200",
    ]
    wide = f'<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p>{run("합계")}</w:p></w:tc><w:tc><w:p>{run("300")}</w:p></w:tc>'
    assert papers.read(word(f"<w:tbl><w:tr>{wide}</w:tr></w:tbl>")).text == "합계 | | 300"


def test_a_deleted_table_stays_out():
    table = "<tbl><tr><tc><p><t>옛</t></p></tc><tc><p><t>표</t></p></tc></tr></tbl>"
    body = f"<s><p><t>앞<deleteBegin/></t></p><p>{table}</p><p><t><deleteEnd/>뒤</t></p></s>"
    assert papers.read(packed({"Contents/section0.xml": body.encode()})) == ("앞\n뒤", True)


def test_footnotes_come_along():
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body, notes = (
        f"<w:d {ns}><w:p>{run('본문')}</w:p></w:d>",
        f"<w:n {ns}><w:footnote><w:p>{run('각주')}</w:p></w:footnote></w:n>",
    )
    files = {"word/document.xml": body.encode(), "word/footnotes.xml": notes.encode()}
    assert papers.read(packed(files)).text == "본문\n각주"


def test_pdf_in_korean_encodings():
    font = "<< /Type /Font /Subtype /Type0 /BaseFont /Batang /Encoding /{} /DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Batang /CIDSystemInfo << /Registry (Adobe) /Ordering (Korea1) /Supplement 1 >> >>] >>"
    assert papers.read(pdf("회의 안건".encode("cp949"), font.format("KSCms-UHC-H").encode())) == ("회의 안건", True)
    assert papers.read(pdf("회의".encode("utf-16-be"), font.format("UniKS-UTF16-H").encode())).text == "회의"
    # Only the numbers of the letter shapes: better nothing than something else
    with pytest.raises(papers.PaperError):
        papers.read(pdf(b"\x12\x34", font.format("Identity-H").encode()))
    within = b"/XObject << /X << /Subtype /Form /Resources << /Font << /F1 5 0 R >> >> >> >>"
    page = pdf("", font.format("Identity-H").encode(), within).replace(
        b"/Resources << /Font << /F1 5 0 R >> /X", b"/Resources << /X"
    )
    with pytest.raises(papers.PaperError):
        papers.read(page)


def test_pdf_says_when_a_page_is_a_scan_and_reads_what_was_typed_into_a_form():
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

    both, out = PdfWriter(), io.BytesIO()
    both.append(PdfReader(io.BytesIO(pdf("Cover"))))
    both.append(PdfReader(io.BytesIO(pdf("", more=b"/XObject << /I << /Subtype /Image >> >>"))))
    both.write(out)
    assert papers.read(out.getvalue()) == ("Cover", False)
    scan = b"/XObject << /I << /Subtype /Image /Width 1240 /Height 1754 >> >>"
    assert papers.read(pdf("- 3 -", more=scan)) == ("- 3 -", False)

    form, out = PdfWriter(), io.BytesIO()
    form.append(PdfReader(io.BytesIO(pdf("Name:"))))
    texts = {"/FT": NameObject("/Tx"), "/T": TextStringObject("name"), "/V": TextStringObject("김하나")}
    field = form._add_object(DictionaryObject({NameObject(k): v for k, v in texts.items()}))
    form.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([field])})
    form.write(out)
    assert papers.read(b"\n" + out.getvalue()) == ("Name:\nname: 김하나", True)


def test_a_child_gone_wild_is_cut_off(monkeypatch, tmp_path):
    wild = tmp_path / "wild"
    wild.write_text("#!/bin/sh\nexec cat /dev/zero\n")
    wild.chmod(0o755)
    monkeypatch.setattr(papers.sys, "executable", str(wild))
    with pytest.raises(papers.PaperError):
        papers.read(b"text")


def test_large_pictures_do_not_count():
    with_picture = {"Contents/section0.xml": b"<p><t>a</t></p>", "BinData/1.bmp": bytes(papers.MAX_OPEN + 1)}
    assert papers.read(packed(with_picture)).text == "a"


def test_one_odd_page_does_not_cost_the_others(monkeypatch, capsys):
    monkeypatch.setattr(papers, "lines_of", lambda data: iter(["첫 쪽", None, "\ud83d", "\ud83d\ude00"]))
    monkeypatch.setattr(papers, "_limits", lambda: None)
    monkeypatch.setattr("sys.stdin", type("In", (), {"buffer": io.BytesIO()}))
    assert papers.main() == papers.SOME
    assert capsys.readouterr().out == "첫 쪽\n\ufffd\n😀\n"


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux can shut a process in")
def test_the_reading_process_cannot_open_other_files(tmp_path):
    (tmp_path / "key").write_text("비밀")
    code = f"""
import subprocess, sys
from synopsis import papers
if not papers._shut_in([sys.prefix, sys.base_prefix, "/usr", "/lib"]):
    sys.exit(9)
for attempt in (
    lambda: open({str(tmp_path / "key")!r}),
    lambda: open({str(tmp_path / "new")!r}, "w"),
    lambda: open("/proc/" + str(__import__("os").getppid()) + "/environ"),
    lambda: subprocess.run([sys.executable, "-V"]),
):
    try:
        attempt()
    except PermissionError:
        continue
    sys.exit(1)
"""
    done = subprocess.run([sys.executable, "-c", code], check=False)
    if done.returncode == 9:
        pytest.skip("this kernel has no Landlock")
    assert done.returncode == 0


def test_pdf_and_plain_text():
    assert papers.read(pdf("Agenda 12")) == ("Agenda 12", True)
    assert papers.read("안건\r\n\r\n 예산 ".encode("cp949")).text == "안건\n예산"
    assert papers.read("안건".encode("utf-16")).text == "안건"
    assert papers.read("PK 회의".encode()).text == "PK 회의"
    assert len(papers.read(("가" * 99 + "\n").encode() * 5000).text) <= papers.MAX_TEXT


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600), papers.OLD),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le"), papers.LOCKED),
        (b"\x89PNG\r\n\x1a\n\0\0\0", papers.UNKNOWN),
        (packed({"a.txt": b"a"}), papers.UNKNOWN),
        (b"PK\x03\x04 broken", papers.UNREADABLE),
        (b"%PDF-1.7 broken", papers.UNREADABLE),
        (pdf(""), papers.NO_TEXT),
        (packed({"word/document.xml": bytes(papers.MAX_OPEN + 1)}), papers.TOO_LONG),
    ],
)
def test_what_cannot_be_read_says_why(data, why):
    with pytest.raises(papers.PaperError, match=r".") as e:
        papers.read(data)
    assert str(e.value) == why


def test_a_paper_cannot_reach_for_other_files(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("비밀")
    head = f'<!DOCTYPE x [<!ENTITY s SYSTEM "file://{secret}">]>'
    text = papers.read(hwpx("<hp:p><hp:t>본문 &s;</hp:t></hp:p>", head)).text
    assert "본문" in text and "비밀" not in text


def test_reading_takes_only_so_long(monkeypatch):
    monkeypatch.setattr(papers, "SECONDS", 0.01)
    with pytest.raises(papers.PaperError, match=papers.TOO_LONG[:10]):
        papers.read(b"text")


def test_only_people_who_are_signed_in_and_one_at_a_time(app, boss, monkeypatch):
    from fastapi.testclient import TestClient
    from synopsis.api import library

    assert boss.post("/api/paper-text", content="안건".encode()).json() == {"text": "안건", "whole": True}
    assert boss.post("/api/paper-text", content=b"").status_code == 422
    assert boss.post("/api/paper-text", content=bytes(papers.MAX_FILE + 1)).status_code == 413
    monkeypatch.setattr(library, "reading", type("Everyone", (set,), {"__contains__": lambda *_: True})())
    assert boss.post("/api/paper-text", content=b"text").status_code == 429
    assert TestClient(app).post("/api/paper-text", content=b"text").status_code == 401
