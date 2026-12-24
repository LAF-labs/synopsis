import io
import re
import struct
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace

from conftest import settle, start, tone, wav
from docx import Document
from synopsis.cli import backup
from synopsis.records import correct


def upload(client, template="meeting", **extra) -> dict:
    rid = start(client, template, **extra)
    client.post(f"/api/records/{rid}/upload", content=wav(15))
    return settle(client, rid)


def test_upload_becomes_transcript_and_note(record):
    assert record["status"] == "ready", record["error"]
    assert record["title"] == "출시일 정하기"
    assert record["duration_ms"] == 15_000
    assert [u["speaker"] for u in record["utterances"]] == [0, 1, 0, 1, 0, 1]
    decision = next(i for i in record["items"] if i["section"] == "decisions")
    assert decision["cites"] == [record["utterances"][2]["id"]]
    assert decision["flags"] == []


def test_a_number_nobody_said_is_flagged(record):
    task = next(i for i in record["items"] if i["section"] == "tasks")
    assert "15" in task["flags"][0]


def test_nothing_is_readable_on_disk(svc, record):
    files = [f for f in svc.cfg.data_dir.rglob("*") if f.is_file()]
    assert any(f.name == "play" for f in files)
    for f in files:
        raw = f.read_bytes()
        assert "출시".encode() not in raw, f
        assert b"SQLite format" not in raw, f
        assert b"RIFF" not in raw[:64], f


def test_audio_can_be_sought(boss, record):
    url = f"/api/records/{record['id']}/audio"
    whole = boss.get(url)
    assert whole.status_code == 200
    part = boss.get(url, headers={"Range": "bytes=1000-1999"})
    assert part.status_code == 206
    assert part.content == whole.content[1000:2000]
    assert boss.get(url, headers={"Range": "bytes=-100"}).content == whole.content[-100:]
    assert boss.get(url, headers={"Range": f"bytes={len(whole.content)}-"}).status_code == 416


def test_corrections_reach_the_note_and_the_next_recording(boss, record):
    rid = record["id"]
    r = boss.post(f"/api/records/{rid}/replace", json={"old": "출시", "new": "개원", "remember": True})
    assert r.json()["count"] == 2
    after = boss.get(f"/api/records/{rid}").json()
    assert "개원" in after["items"][0]["text"]
    assert after["title"] == "개원일 정하기"
    another = start(boss)
    boss.post(f"/api/records/{another}/upload", content=wav(15))
    assert any("개원" in u["text"] for u in settle(boss, another)["utterances"])


def test_split_reassign_and_stale_note(boss, record):
    rid, u = record["id"], record["utterances"][0]
    assert not record["stale"]
    assert boss.post(f"/api/records/{rid}/utterances/{u['id']}/split", json={"at": 5}).status_code == 200
    parts = boss.get(f"/api/records/{rid}").json()
    a, b = parts["utterances"][:2]
    assert a["text"] == "안녕하세요"
    assert a["end_ms"] == b["start_ms"]
    assert parts["stale"]
    boss.patch(f"/api/records/{rid}/utterances/{b['id']}", json={"speaker": 2})
    assert [s["idx"] for s in boss.get(f"/api/records/{rid}").json()["speakers"]] == [0, 1, 2]
    boss.patch(f"/api/records/{rid}/speakers/2", json={"merge_into": 0})
    assert [s["idx"] for s in boss.get(f"/api/records/{rid}").json()["speakers"]] == [0, 1]


def test_own_lines_survive_writing_again(boss, record):
    rid, item = record["id"], record["items"][0]
    boss.patch(f"/api/records/{rid}/items/{item['id']}", json={"text": "출시일은 1월 12일로 확정"})
    boss.post(f"/api/records/{rid}/write", json={})
    texts = [i["text"] for i in settle(boss, rid)["items"]]
    assert "출시일은 1월 12일로 확정" in texts


def test_check_all_leaves_doubtful_lines(boss, record):
    boss.post(f"/api/records/{record['id']}/check-all")
    items = boss.get(f"/api/records/{record['id']}").json()["items"]
    assert all(bool(i["checked_at"]) != bool(i["flags"]) for i in items)
    assert next(i for i in items if i["checked_at"])["checked_by"] == "김원장"


def test_questions(boss, record):
    r = boss.post(f"/api/records/{record['id']}/ask", json={"question": "출시일은 언제인가요?"}).json()
    assert r["answer"][0]["cites"] == [record["utterances"][2]["id"]]
    assert boss.post(f"/api/records/{record['id']}/ask", json={"question": "점심은 뭐였나요?"}).json()["answer"] == []


def test_search_finds_two_letter_words_and_escapes_wildcards(boss, record):
    assert [r["id"] for r in boss.get("/api/records", params={"q": "가격"}).json()] == [record["id"]]
    assert boss.get("/api/records", params={"q": "가격"}).json()[0]["hit"]["text"].startswith("가격은")
    assert boss.get("/api/records", params={"q": "%"}).json() == []


def test_export_masks_personal_numbers(boss, record):
    rid, u = record["id"], record["utterances"]
    boss.patch(
        f"/api/records/{rid}/utterances/{u[0]['id']}", json={"text": "제 번호는 010-1234-5678이고 900101-1234567입니다"}
    )
    boss.patch(f"/api/records/{rid}/utterances/{u[1]['id']}", json={"hidden": True})
    text = boss.get(f"/api/records/{rid}/export", params={"format": "txt"}).text
    assert "5678" not in text and "[휴대전화]" in text and "[주민등록번호]" in text
    assert "[가린 말]" in text and "결제 기능" not in text
    assert "[확인 필요]" in text
    open_text = boss.get(f"/api/records/{rid}/export", params={"format": "txt", "masked": False}).text
    assert "010-1234-5678" in open_text and "결제 기능" not in open_text
    word = boss.get(f"/api/records/{rid}/export").content
    body = "\n".join(p.text for p in Document(io.BytesIO(word)).paragraphs)
    assert "결정한 것" in body and "[휴대전화]" in body


def test_silence_and_broken_files_say_what_to_do(boss):
    rid = start(boss)
    boss.post(f"/api/records/{rid}/upload", content=b"this is not sound" * 100)
    broken = settle(boss, rid)
    assert broken["status"] == "failed" and "mp3" in broken["error"]
    rid = start(boss)
    quiet = wav(3)[:44] + bytes(96000)
    boss.post(f"/api/records/{rid}/upload", content=quiet)
    assert "마이크" in settle(boss, rid)["error"]


def test_transcript_stays_when_the_writer_is_down(svc, boss):
    svc.writer.down = True
    rid = start(boss)
    boss.post(f"/api/records/{rid}/upload", content=wav(10))
    record = settle(boss, rid)
    assert record["status"] == "ready" and record["utterances"] and not record["items"]
    assert "연결할 수 없습니다" in record["error"]
    svc.writer.down = False
    boss.post(f"/api/records/{rid}/write", json={})
    assert settle(boss, rid)["items"]


def test_live_recording_resumes_without_gaps_or_repeats(boss, svc):
    rid = start(boss, title="진료")
    sound = tone(9).tobytes()
    half = 100_000

    def send(ws, offset, data):
        ws.send_bytes(struct.pack("<Q", offset) + data)
        while (m := ws.receive_json())["type"] != "saved":
            pass
        return m["bytes"]

    url = f"/api/records/{rid}/live"
    with boss.websocket_connect(url) as ws:
        assert ws.receive_json() == {"type": "ready", "bytes": 0, "captions": True}
        assert send(ws, 0, sound[:half]) == half
        assert send(ws, 0, sound[:half]) == half  # sent twice
        assert send(ws, half + 64_000, sound[:64]) == half  # a gap is refused
    for _ in range(50):
        if boss.get(f"/api/records/{rid}/status").json()["status"] == "paused":
            break
        time.sleep(0.02)
    boss.post(f"/api/records/{rid}/notes", json={"kind": "memo", "at_ms": 1000, "text": "가격이 중요함"})
    assert boss.post(f"/api/records/{rid}/finish", json={"bytes": len(sound)}).status_code == 409
    with boss.websocket_connect(url) as ws:
        assert ws.receive_json()["bytes"] == half
        assert send(ws, half - 1000, sound[half - 1000 :]) == len(sound)
    assert boss.post(f"/api/records/{rid}/finish", json={"bytes": len(sound)}).status_code == 200
    record = settle(boss, rid)
    assert record["duration_ms"] == 9000
    assert record["title"] == "진료"
    assert any("가격이 중요함" in p for p in svc.writer.prompts)
    assert not (svc.cfg.data_dir / "audio" / rid / "live").exists()


def test_trash_restore_and_forever(boss, svc, record):
    rid = record["id"]
    boss.delete(f"/api/records/{rid}")
    assert boss.get("/api/records").json() == []
    assert [r["id"] for r in boss.get("/api/records", params={"trash": True}).json()] == [rid]
    boss.post(f"/api/records/{rid}/restore")
    assert len(boss.get("/api/records").json()) == 1
    boss.delete(f"/api/records/{rid}", params={"forever": True})
    assert boss.get(f"/api/records/{rid}").status_code == 404
    assert not (svc.cfg.data_dir / "audio" / rid).exists()


def days_pass(svc, days):
    svc.db.run("UPDATE records SET created_at = created_at - ?", days * 86400)
    svc.workers.sweep()


def test_storage_periods(boss, svc, record):
    rid = record["id"]
    boss.patch("/api/admin/settings", json={"audio_days": 7})
    svc.db.run("UPDATE records SET recorded_at = recorded_at - 99 * 86400")  # an old recording that came in today
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}/audio").status_code == 200
    days_pass(svc, 8)
    assert boss.get(f"/api/records/{rid}/audio").status_code == 404
    assert boss.get(f"/api/records/{rid}").json()["utterances"]
    boss.patch("/api/admin/settings", json={"record_days": 30})
    days_pass(svc, 30)
    assert boss.get(f"/api/records/{rid}").status_code == 404


def test_storage_periods_hold_for_unfinished_records(boss, svc):
    svc.desk._engine.transcribe = lambda *_, **__: ""
    failed = upload(boss)
    assert failed["status"] == "failed"
    boss.patch("/api/admin/settings", json={"audio_days": 7})
    days_pass(svc, 8)
    assert not list((svc.cfg.data_dir / "audio" / failed["id"]).iterdir())
    assert "보관 기간" in boss.get(f"/api/records/{failed['id']}").json()["error"]


def test_leftover_files_do_not_stop_deleting(boss, svc, record):
    folder = svc.cfg.data_dir / "audio" / record["id"]
    (folder / "play.new").write_bytes(b"half")
    assert boss.delete(f"/api/records/{record['id']}", params={"forever": True}).status_code == 200
    assert not folder.exists()


def test_the_queue_survives_a_stumble(boss, svc, monkeypatch):
    real, trouble = svc.workers._failed, [OSError("disk full")]

    def failed(job, error):
        if trouble:
            raise trouble.pop()
        real(job, error)

    monkeypatch.setattr("synopsis.work.REST", 0)
    monkeypatch.setattr(svc.workers, "_failed", failed)
    svc.desk._engine.transcribe = lambda *_, **__: ""
    assert upload(boss)["status"] == "failed"
    assert not trouble


def test_a_correction_leaves_right_words_alone():
    fixes = {"김민수": "김민수 과장", "레놀": "타이레놀", "압로디핀": "암로디핀"}
    said = "김민수와 김민수 과장, 레놀과 타이레놀, 압로디핀"
    assert correct(said, fixes) == "김민수 과장와 김민수 과장, 타이레놀과 타이레놀, 암로디핀"
    assert correct(said, {}) == said


def test_a_correction_can_be_taken_back(boss, svc, record):
    def swap(old, new):
        boss.post(f"/api/records/{record['id']}/replace", json={"old": old, "new": new, "remember": True})

    swap("출시", "출고")
    swap("출고", "출시")
    assert svc.store.corrections() == {"출고": "출시"}
    svc.db.run("UPDATE terms SET misheard = ? WHERE word = '출고'", '["출하"]')
    assert svc.store.corrections() == {"출고": "출시", "출하": "출시"}


def test_roles_are_guessed_from_numbers_again(boss, svc):
    record = upload(boss, "clinic")
    assert record["speakers"][0]["guess"] == "의사"
    svc.writer.prompts.clear()
    boss.post(f"/api/records/{record['id']}/write", json={})
    settle(boss, record["id"])
    guessing = next(p for p in svc.writer.prompts if "역할을 고르세요" in p)
    assert "화자 1:" in guessing and "의사:" not in guessing


def test_backup_while_files_come_and_go(boss, svc, record, tmp_path, monkeypatch):
    play = svc.cfg.data_dir / "audio" / record["id"] / "play"
    gone = play.rename(play.with_name("live"))
    monkeypatch.setattr("synopsis.app.build_services", lambda _: svc)
    found = Path.rglob

    def listed(folder, what):  # the job finishes right after the first look
        paths = list(found(folder, what))
        if gone.exists():
            gone.rename(play)
        return paths

    monkeypatch.setattr(Path, "rglob", listed)
    backup(SimpleNamespace(file=str(tmp_path / "b.tar")))
    with tarfile.open(tmp_path / "b.tar") as archive:
        assert {"synopsis.db", f"audio/{record['id']}/play"} <= set(archive.getnames())
    assert not (tmp_path / "b.tar.part").exists()


def test_export_name_and_consent(boss):
    r = boss.post("/api/records", json={"template_id": "clinic"})
    assert r.status_code == 422 and "녹음" in r.json()["detail"]
    boss.patch("/api/admin/settings", json={"consent_required": False})
    assert boss.post("/api/records", json={"template_id": "clinic"}).status_code == 200
    assert re.match(r".+", r.text)


def test_naming_a_speaker_changes_the_note_too(boss, record):
    rid = record["id"]
    boss.patch(f"/api/records/{rid}/speakers/1", json={"name": '이"과장'})
    after = boss.get(f"/api/records/{rid}").json()
    assert next(i for i in after["items"] if i["section"] == "tasks")["extra"]["who"] == '이"과장'
    assert not after["stale"]


def test_words_left_out_do_not_reach_the_model(boss, svc, record):
    rid, u = record["id"], record["utterances"][4]
    boss.patch(f"/api/records/{rid}/utterances/{u['id']}", json={"hidden": True})
    assert boss.get(f"/api/records/{rid}").json()["stale"]
    boss.post(f"/api/records/{rid}/write", json={})
    settle(boss, rid)
    assert u["text"] not in svc.writer.prompts[-1]
