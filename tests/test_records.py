import io
import re
import struct
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from conftest import settle, start, tone, wav
from docx import Document
from synopsis.cli import backup
from synopsis.records import _settled, _split_other, correct
from synopsis.speech.asr import clean
from synopsis.work import transcript_lines
from synopsis.writer.llm import WriterError
from synopsis.writer.notes import Line, guess_roles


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
    guessing = next(p for p in svc.writer.prompts if "역할을 맡은" in p)
    assert "화자 1:" in guessing and "의사:" not in guessing


def test_a_role_that_was_guessed_before_can_go(boss, svc):
    record = upload(boss, "clinic")
    guesses = lambda: [s["guess"] for s in boss.get(f"/api/records/{record['id']}").json()["speakers"]]  # noqa: E731
    assert guesses() == ["의사", "환자"]
    svc.writer.roles = {"의사": ["화자 1"], "간호사": ["화자 1"], "환자": ["화자 2"]}
    boss.post(f"/api/records/{record['id']}/write", json={})
    settle(boss, record["id"])
    assert guesses() == ["", "환자"]  # one speaker in two roles is no answer


def test_two_people_in_one_role_are_told_apart(boss, svc):
    svc.writer.roles = {"보호자": ["화자 1", "화자 2"]}
    record = upload(boss, "clinic")
    assert [s["guess"] for s in record["speakers"]] == ["보호자", "보호자"]
    assert "보호자:" not in svc.writer.prompts[-1] and "화자 2:" in svc.writer.prompts[-1]
    boss.patch(f"/api/records/{record['id']}/speakers/1", json={"name": "보호자"})
    lines, _ = transcript_lines(svc.store, record["id"])
    assert {line.speaker for line in lines} == {"화자 1", "보호자"}


def test_a_name_without_lines_does_not_take_a_role(boss, svc):
    record = upload(boss, "clinic")
    svc.db.run("INSERT INTO speakers (record_id, idx, name) VALUES (?, 2, '의사')", record["id"])
    boss.post(f"/api/records/{record['id']}/write", json={})
    settle(boss, record["id"])
    assert boss.get(f"/api/records/{record['id']}").json()["speakers"][0]["guess"] == "의사"
    assert "의사:" in svc.writer.prompts[-1]


def test_a_guess_goes_with_the_lines(boss, svc):
    record = upload(boss, "clinic")
    svc.db.run("UPDATE utterances SET speaker = 0 WHERE record_id = ?", record["id"])
    boss.post(f"/api/records/{record['id']}/write", json={})
    settle(boss, record["id"])
    assert svc.db.value("SELECT guess FROM speakers WHERE record_id = ? AND idx = 1", record["id"]) == ""


def test_a_note_is_written_without_a_guess(boss, svc, monkeypatch):
    def fails(*_):
        raise WriterError("정리 모델의 답을 읽을 수 없습니다.")

    monkeypatch.setattr("synopsis.work.guess_roles", fails)
    record = upload(boss, "clinic")
    assert record["items"] and not record["error"]
    assert [s["guess"] for s in record["speakers"]] == ["", ""]


def test_a_role_counts_only_when_both_answers_agree():
    answers = [{"의사": ["화자 1"], "환자": ["화자 2"]}, {"의사": ["화자 1"], "환자": "화자 2"}]
    writer = SimpleNamespace(budget=5000, ask=lambda *_: answers.pop(0))
    lines = [Line(1, "화자 1", "어디가 불편하세요?"), Line(2, "화자 2", "머리가 아파요.")]
    assert guess_roles(writer, ["의사", "환자"], lines, ["화자 1", "화자 2"]) == {"화자 1": "의사"}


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


def heard_twice(client, record_id: str) -> dict:
    """The record once the second listening is over."""
    for _ in range(200):
        if "listen" not in client.get(f"/api/records/{record_id}/status").json()["pending"]:
            return client.get(f"/api/records/{record_id}").json()
        time.sleep(0.05)
    raise AssertionError("still listening")


def test_a_number_heard_differently_the_second_time_is_flagged(svc, boss, join):
    svc.desk._second.swap = {"십이일": "십사일"}
    rid = upload(boss)["id"]
    record = heard_twice(boss, rid)
    third = record["utterances"][2]
    assert third["doubt"] == "다시 들으니 숫자가 다릅니다: 12 또는 14"
    assert "십사일" in third["other"]
    assert not any(u["doubt"] for u in record["utterances"] if u["id"] != third["id"])
    flagged = [i for i in record["items"] if third["id"] in i["cites"]]
    assert flagged and all(third["doubt"] in i["flags"] for i in flagged)
    boss.post(f"/api/records/{rid}/check-all")  # passes over them
    items = boss.get(f"/api/records/{rid}").json()["items"]
    assert not any(i["checked_at"] for i in items if third["id"] in i["cites"])
    assert "[숫자 확인 필요]" in boss.get(f"/api/records/{rid}/export?format=txt").text

    reader = join("kim", "김실장")  # may read the note, not the words
    boss.put(f"/api/records/{rid}/shares", json={"user_id": reader.user_id, "access": "note"})
    seen = reader.get(f"/api/records/{rid}")
    assert "또는" not in seen.text and "십사" not in seen.text  # not 14: a time stamp may have it
    assert "받아쓴 숫자가 확실하지 않습니다" in seen.text

    # A person listens, and it was right.
    assert boss.patch(f"/api/records/{rid}/utterances/{third['id']}", json={"settled": True}).status_code == 200
    record = boss.get(f"/api/records/{rid}").json()
    assert not any(u["doubt"] for u in record["utterances"])
    assert not any(i["flags"] for i in record["items"] if third["id"] in i["cites"])
    assert not record["stale"]


def test_a_correction_settles_the_doubt(svc, boss):
    svc.desk._second.swap = {"십이일": "십사일"}
    record = heard_twice(boss, upload(boss)["id"])
    path = f"/api/records/{record['id']}/utterances/{record['utterances'][2]['id']}"
    boss.patch(path, json={"text": "일월 십삼일에 출시하기로 하죠"})
    record = boss.get(f"/api/records/{record['id']}").json()
    assert not any(u["doubt"] for u in record["utterances"])


def test_lines_approved_before_the_second_listening_need_another_look(svc, boss):
    record = heard_twice(boss, upload(boss)["id"])
    rid, third = record["id"], record["utterances"][2]
    boss.post(f"/api/records/{rid}/check-all")
    row = svc.db.one("SELECT * FROM utterances WHERE id = ?", third["id"])
    svc.store.heard_again(rid, row, "일월 십사일에 출시하기로 하죠")
    items = boss.get(f"/api/records/{rid}").json()["items"]
    assert all(bool(i["checked_at"]) != (third["id"] in i["cites"]) for i in items if not i["extra"].get("due"))


def test_a_new_recording_goes_before_the_second_listening(svc, boss):
    """And the listening goes on afterwards from where it was."""
    order, first, second = [], svc.desk._engine.transcribe, svc.desk._second.transcribe
    rids = []

    def once(samples, terms, other=""):
        order.append("listen")
        if len(order) == 7:  # the first record is written down and half heard again
            rids.append(start(boss))
            boss.post(f"/api/records/{rids[1]}/upload", content=wav(15))
        return second(samples, terms, other)

    svc.desk._engine.transcribe = lambda *a: (order.append("speech"), first(*a))[1]
    svc.desk._second.transcribe = once
    rids.append(start(boss))
    boss.post(f"/api/records/{rids[0]}/upload", content=wav(15))
    settle(boss, rids[0])
    heard_twice(boss, rids[0])
    settle(boss, rids[1])
    heard_twice(boss, rids[1])
    assert order == ["speech"] * 6 + ["listen"] + ["speech"] * 6 + ["listen"] * 11


def test_people_take_turns(svc, boss, join):
    """Many recordings of one person do not hold up the one of another."""
    gate, order, speech = threading.Event(), [], svc.workers.speech

    def wait(record, job):
        gate.wait(10)
        order.append(record["id"])
        return speech(record, job)

    svc.workers.speech = wait
    kim = join("kim", "김실장")
    mine = [start(boss) for _ in range(4)]
    for rid in mine:
        boss.post(f"/api/records/{rid}/upload", content=wav(3))
    other = start(kim)
    kim.post(f"/api/records/{other}/upload", content=wav(3))
    for _ in range(100):  # until the first is in hand
        if svc.workers._now.get("speech"):
            break
        time.sleep(0.02)
    ahead = [boss.get(f"/api/records/{rid}/status").json()["ahead"] for rid in mine]
    assert ahead[1:] == [2, 3, 4]
    assert kim.get(f"/api/records/{other}/status").json()["ahead"] == 1
    gate.set()
    for rid in mine:
        settle(boss, rid)
    settle(kim, other)
    assert order == [mine[0], other, *mine[1:]]


def test_what_a_restart_cut_off_goes_first(svc, boss, join):
    kim = join("kim", "김실장")
    first, second = start(boss), start(kim)
    svc.workers.stop()
    for rid in (first, second):
        svc.workers.add(rid, "speech")
    assert [j["record_id"] for j in svc.workers.line("speech")] == [first, second]
    svc.db.run("UPDATE jobs SET tries = 1 WHERE record_id = ?", second)
    assert [j["record_id"] for j in svc.workers.line("speech")] == [second, first]


def test_a_sentence_written_over_and_over_is_kept_once():
    assert clean("체온이 38.5도까지 올랐어요. " * 4 + "체온이 38.5도까지 올랐어요", 3) == "체온이 38.5도까지 올랐어요."
    assert clean("네 네 네 네 알겠습니다", 3) == "네 네 네 네 알겠습니다"


def test_people_who_repeat_themselves_are_written_down_in_full():
    said = "안 먹었어요 안 먹었어요 안 먹었어요"
    assert clean(said, 3) == said


def test_a_doubt_follows_its_number_when_the_words_are_split(svc, boss):
    svc.desk._second.swap = {"십이일": "십사일"}
    record = heard_twice(boss, upload(boss)["id"])
    third, path = record["utterances"][2], f"/api/records/{record['id']}"
    r = boss.post(f"{path}/utterances/{third['id']}/split", json={"at": third["text"].index("출시")})
    assert r.status_code == 200
    head, tail = boss.get(path).json()["utterances"][2:4]
    assert head["doubt"] == "다시 들으니 숫자가 다릅니다: 12 또는 14"
    assert not tail["doubt"]


def test_replacing_a_number_everywhere_settles_it_and_replacing_a_word_does_not(svc, boss):
    svc.desk._second.swap = {"십이일": "십사일"}
    record = heard_twice(boss, upload(boss)["id"])
    path = f"/api/records/{record['id']}"
    boss.post(f"{path}/replace", json={"old": "출시", "new": "개원"})
    assert boss.get(path).json()["utterances"][2]["doubt"]
    boss.post(f"{path}/replace", json={"old": "십이일", "new": "십삼일"})
    assert not boss.get(path).json()["utterances"][2]["doubt"]


def test_replacing_one_number_leaves_the_doubt_about_another():
    heard = "혈압 130에 맥박 75"
    assert not _settled("혈압 120에 맥박 72", "혈압 130에 맥박 72", heard)
    assert not _settled("혈압 120에 맥박 72", "혈압 140에 맥박 72", heard)
    assert _settled("혈압 120에 맥박 75", "혈압 140에 맥박 75", heard)


def test_a_doubt_stays_with_both_halves_when_it_cannot_be_cut():
    other = "십사일출시하기로하죠"
    assert _split_other(other, "십이일에", "출시하기로 하죠") == (other, other)


def test_a_line_keeps_its_doubt_when_its_words_are_split(svc, boss):
    svc.desk._second.swap = {"출시하기로": "이십 명이 출시하기로"}
    record = heard_twice(boss, upload(boss)["id"])
    third, path = record["utterances"][2], f"/api/records/{record['id']}"
    before = [i for i in record["items"] if third["id"] in i["cites"]]
    assert before
    boss.post(f"{path}/utterances/{third['id']}/split", json={"at": third["text"].index("출시")})
    record = boss.get(path).json()
    halves = {u["id"] for u in record["utterances"][2:4]}
    after = [i for i in record["items"] if third["id"] in i["cites"]]
    assert len(after) == len(before)
    assert all(halves <= set(i["cites"]) and any("20" in f for f in i["flags"]) for i in after)


def test_asking_for_a_second_listening_that_cannot_happen_says_why(svc, boss, record, monkeypatch):
    path = f"/api/records/{record['id']}"

    def missing(_):
        raise FileNotFoundError("no model")

    with monkeypatch.context() as m:
        m.setattr(type(svc.desk), "second", property(missing))
        r = boss.post(f"{path}/listen")
    assert r.status_code == 409 and "모델" in r.json()["detail"]
    boss.delete(f"{path}/audio")
    r = boss.post(f"{path}/listen")
    assert r.status_code == 409 and "음성" in r.json()["detail"]


def test_a_loop_is_cut_also_in_a_long_piece():
    assert clean("체온이 38.5도까지 올랐어요. " * 15, 28) == "체온이 38.5도까지 올랐어요."


def test_a_record_says_so_when_its_numbers_were_not_heard_twice(svc, boss):
    good = svc.desk._second.transcribe

    def broken(*_):
        raise FileNotFoundError("no model")

    svc.desk._second.transcribe = broken
    record = heard_twice(boss, upload(boss)["id"])
    assert record["status"] == "ready" and record["unheard"]
    svc.desk._second.transcribe = good
    assert boss.post(f"/api/records/{record['id']}/listen").status_code == 200
    record = heard_twice(boss, record["id"])
    assert not record["unheard"]
    assert record["utterances"][4]["doubt"]


def test_changing_who_spoke_does_not_skip_the_second_listening(svc, boss):
    hold = svc.desk._second.transcribe
    gate = threading.Event()
    svc.desk._second.transcribe = lambda *a: (gate.wait(10), hold(*a))[1]
    record = upload(boss)
    fifth = record["utterances"][4]["id"]
    boss.patch(f"/api/records/{record['id']}/utterances/{fifth}", json={"speaker": 1})
    gate.set()
    assert heard_twice(boss, record["id"])["utterances"][4]["doubt"]
