"""Records on their way to other programs."""

import json
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from synopsis.db import now
from synopsis.export import Sheet
from synopsis.move import lay_out

SHEET = Sheet(
    "혈압약 조절",
    [("일시", "2026년 12월 24일"), ("길이", "02:00"), ("참석", "의사, 환자"), ("작성", "김원장")],
    "약을 줄이기로 함",
    [("증상", [("어지러움", "00:10", False), ("두통", "00:20", False)]), ("약", [("=반 알", "00:30", True)])],
    [("00:10", "환자", "어지러워요")],
)


def test_a_layout_is_filled_in():
    assert (
        lay_out("{제목}\n\nS)\n- {증상}\n\n알레르기: {알레르기}\n\n끝", SHEET)
        == "혈압약 조절\n\nS)\n- 어지러움\n- 두통\n\n끝"
    )
    assert lay_out("{작성}: {증상}", SHEET) == "김원장: 어지러움\n김원장: 두통"
    assert lay_out("{한 줄 정리}", SHEET) == "증상: 어지러움, 두통 / 약: =반 알"
    assert "약\t'=반 알\t00:30" in lay_out("{표}", SHEET)
    assert lay_out("{ 약 }\r\n{없는 이름}", SHEET) == "=반 알"
    assert lay_out("그대로 {", SHEET) == "그대로 {"


def test_a_section_named_like_one_of_ours_is_not_lost():
    named = replace(SHEET, gist="", sections=[("요약", [("줄이기로 함", "", False)])])
    assert lay_out("{요약}", named) == "줄이기로 함"


def test_what_nobody_checked_is_always_said():
    assert lay_out("{약}", SHEET, "※ 확인 안 함") == "=반 알\n\n※ 확인 안 함"
    assert lay_out("{ 확인 }\n\n{약}", SHEET, "※ 확인 안 함") == "※ 확인 안 함\n\n=반 알"


@pytest.fixture
def program(app, boss):
    key = boss.post("/api/admin/programs", json={"name": "전자차트"}).json()["key"]
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {key}"
    client.number = boss.get("/api/move").json()["programs"][0]["id"]
    return client


def send(client, rid, program, **more):
    return client.post(f"/api/records/{rid}/send", json={"program": program.number, "checked": False} | more)


def test_copying_leaves_out_what_nobody_checked(boss, record):
    path = f"/api/records/{record['id']}/paste"
    assert boss.get(path, params={"layout": "note"}).json()["text"] == ""
    loose = boss.get(path, params={"checked": False}).json()["text"]
    assert "아직 확인하지 않았습니다" in loose and "1월 12일" in loose
    item = record["items"][0]
    boss.patch(f"/api/records/{record['id']}/items/{item['id']}", json={"checked": True})
    text = boss.get(path, params={"layout": "note"}).json()["text"]
    assert item["text"] in text and "확인하지" not in text and text.count("- ") == 1
    assert boss.get(path, params={"layout": "nope"}).status_code == 404


def test_own_layouts(boss, join, record):
    made = boss.post("/api/admin/layouts", json={"name": "차트", "body": "작성 {작성}"}).json()["id"]
    text = boss.get(f"/api/records/{record['id']}/paste", params={"layout": made}).json()["text"]
    assert text.startswith("작성 김원장")
    boss.put(f"/api/admin/layouts/{made}", json={"name": "차트", "body": "{제목}"})
    boss.delete(f"/api/admin/layouts/{made}")
    assert made not in [x["id"] for x in boss.get("/api/move").json()["layouts"]]
    lee = join("lee", "이간호")
    assert lee.post("/api/admin/layouts", json={"name": "a", "body": "b"}).status_code == 403
    assert lee.get("/api/admin/programs").status_code == 403


def test_a_program_takes_what_was_sent(boss, record, program):
    rid = record["id"]
    assert program.get("/api/out").json() == {"waiting": []}
    assert send(boss, rid, program, checked=True).status_code == 422  # nothing has been checked
    assert send(boss, rid, program, reference="A-17", transcript=True).status_code == 200
    (waiting,) = program.get("/api/out").json()["waiting"]
    assert waiting["reference"] == "A-17"
    path = f"/api/out/{waiting['id']}"
    got = program.get(path).json()
    assert (got["format"], got["version"], got["reference"], got["id"]) == ("synopsis.record", 1, "A-17", rid)
    line = next(x for s in got["sections"] for x in s["lines"])
    assert not line["checked"] and set(line["utterances"]) <= {u["id"] for u in got["utterances"]}
    assert "아직 확인하지 않았습니다" in program.get(path, params={"format": "txt", "layout": "note"}).text
    assert program.get(path, params={"format": "docx"}).content[:2] == b"PK"
    assert program.post(f"{path}/taken").status_code == 200
    assert program.get(path).status_code == program.post(f"{path}/taken").status_code == 404
    (trace,) = boss.get(f"/api/records/{rid}/sent").json()
    assert trace["taken_at"]
    assert boss.delete(f"/api/records/{rid}/sent/{trace['id']}").status_code == 409
    log = boss.get("/api/admin/audit").text
    assert "다른 프로그램이 가져감" in log and "전자차트" in log


def test_a_program_gets_only_its_own_and_only_with_its_key(app, boss, record, program):
    send(boss, record["id"], program)
    number = program.get("/api/out").json()["waiting"][0]["id"]
    other = TestClient(app)
    assert other.get("/api/out").status_code == 401
    other.headers["Authorization"] = "Bearer " + boss.post("/api/admin/programs", json={"name": "b"}).json()["key"]
    assert other.get("/api/out").json() == {"waiting": []}
    assert other.get(f"/api/out/{number}").status_code == 404
    assert program.get(f"/api/records/{record['id']}").status_code == 401  # the key opens nothing else
    assert boss.get("/api/out").status_code == 401
    boss.delete(f"/api/admin/programs/{program.number}")
    assert program.get("/api/out").status_code == 401


def test_who_may_send(boss, join, record, program):
    lee = join("lee", "이간호")
    rid = record["id"]
    assert send(lee, rid, program).status_code == 404
    boss.put(f"/api/records/{rid}/shares", json={"user_id": lee.user_id, "access": "note"})
    assert send(lee, rid, program, transcript=True).status_code == 403
    assert send(lee, rid, program).status_code == 200
    number = program.get("/api/out").json()["waiting"][0]["id"]
    assert program.get(f"/api/out/{number}").json()["utterances"] == []
    assert boss.delete(f"/api/records/{rid}/sent/{number}").status_code == 200  # the owner can stop it
    assert program.get("/api/out").json() == {"waiting": []}


def test_what_is_not_wanted_any_more_does_not_wait(svc, boss, record, program):
    rid = record["id"]
    send(boss, rid, program)
    boss.delete(f"/api/records/{rid}")
    assert program.get("/api/out").json() == {"waiting": []}
    boss.post(f"/api/records/{rid}/restore")
    assert len(program.get("/api/out").json()["waiting"]) == 1
    svc.db.run("UPDATE outbox SET sent_at = ?", now() - 8 * 86400)
    svc.workers.sweep()
    assert svc.db.value("SELECT count(*) FROM outbox") == 0


def test_the_script_puts_files_into_a_folder(app, boss, record, program, tmp_path):
    send(boss, record["id"], program, reference="A/17")
    send(boss, record["id"], program, reference="가" * 100)  # longer than a file name may be
    server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        thread.join(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    script = Path(__file__).parents[1] / "scripts" / "take.py"
    key = program.headers["Authorization"].removeprefix("Bearer ")

    def run(*more):
        return subprocess.run(
            [sys.executable, script, f"http://127.0.0.1:{port}", tmp_path / "in", "--once", *more],
            env={"SYNOPSIS_KEY": key},
            capture_output=True,
            text=True,
        )

    try:
        assert run("--format", "txt", "--layout", "gone").returncode == 1  # still there afterwards
        done = run("--format", "txt", "--encoding", "cp949")
        assert done.returncode == 0, done.stderr
        file, long = sorted((tmp_path / "in").iterdir())
        assert "가가가" in long.name
        assert file.name.endswith("_A_17.txt") and "1월 12일" in file.read_bytes().decode("cp949")
        assert program.get("/api/out").json() == {"waiting": []}
    finally:
        server.should_exit = True
        thread.join(5)


def test_json_can_be_saved_too(boss, record):
    r = boss.get(f"/api/records/{record['id']}/export", params={"format": "json"})
    assert json.loads(r.content)["format"] == "synopsis.record" and ".json" in r.headers["content-disposition"]
