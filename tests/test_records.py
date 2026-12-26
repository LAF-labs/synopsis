import io
import re
import struct
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import done, settle, start, tone, until, wav
from docx import Document
from starlette.websockets import WebSocketDisconnect
from synopsis.cli import backup
from synopsis.companion import Companion
from synopsis.records import _settled, _split_other, correct
from synopsis.speech.asr import AHEAD, BATCH, LIVE, LULL, QUIET, SECOND, Desk, clean
from synopsis.speech.diarize import go_on_from
from synopsis.work import checked_lines, transcript_lines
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
    until(lambda: boss.get(f"/api/records/{rid}/status").json()["status"] == "paused")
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


def test_a_page_that_was_taken_over_from_cannot_write_and_learns_where_its_sound_ends(boss, svc):
    rid = start(boss)
    url = f"/api/records/{rid}/live?page="

    def packet(offset: int, data: bytes) -> bytes:
        return struct.pack("<Q", offset) + data

    def saved(ws) -> int:
        while (m := ws.receive_json())["type"] != "saved":
            pass
        return m["bytes"]

    def end(ws) -> tuple[int, str]:
        with pytest.raises(WebSocketDisconnect) as over:
            while True:
                ws.receive_json()
        return over.value.code, over.value.reason

    with boss.websocket_connect(url + "one") as one:
        one.receive_json()
        one.send_bytes(packet(0, b"\1\0" * 500))
        assert saved(one) == 1000
        with boss.websocket_connect(url + "two") as two:
            assert two.receive_json()["bytes"] == 1000
            one.send_bytes(packet(1000, b"\1\0" * 500))  # was on its way
            two.send_bytes(packet(1000, b"\2\0" * 1000))
            assert saved(two) == 3000
            assert end(one) == (4000, "1000")
            with boss.websocket_connect(url + "one") as again:  # its line was only lost, and it did not hear of it
                assert end(again) == (4000, "1000")
            two.send_bytes(packet(3000, b"\2\0" * 500))
            assert saved(two) == 4000
    with svc.store.sealed(svc.db.one("SELECT * FROM records WHERE id = ?", rid), "live") as f:
        assert b"".join(f.read()) == b"\1\0" * 500 + b"\2\0" * 1500


@pytest.mark.parametrize("how", ["finish", "trash"])
def test_a_page_that_records_hears_that_it_was_ended_elsewhere(boss, how):
    rid = start(boss)
    with boss.websocket_connect(f"/api/records/{rid}/live") as ws:
        ws.receive_json()
        ws.send_bytes(struct.pack("<Q", 0) + tone(3).tobytes())
        while ws.receive_json()["type"] != "saved":
            pass
        done = (
            boss.post(f"/api/records/{rid}/finish", json={}) if how == "finish" else boss.delete(f"/api/records/{rid}")
        )
        assert done.status_code == 200
        with pytest.raises(WebSocketDisconnect) as over:
            while True:
                ws.receive_json()
        assert over.value.code == 4409
    if how == "finish":
        assert settle(boss, rid)["status"] == "ready"  # and leaving does not make it a recording again
    else:
        boss.post(f"/api/records/{rid}/restore")
        assert boss.get(f"/api/records/{rid}/status").json()["status"] == "paused"  # nobody records it any more


def go_on(client, rid: str, sound: bytes) -> dict:
    assert client.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}}).status_code == 200
    with client.websocket_connect(f"/api/records/{rid}/live") as ws:
        at = ws.receive_json()["bytes"]
        ws.send_bytes(struct.pack("<Q", at) + sound)
        while ws.receive_json()["type"] != "saved":
            pass
    assert client.post(f"/api/records/{rid}/finish", json={"bytes": at + len(sound)}).status_code == 200
    return settle(client, rid)


def test_a_finished_record_goes_on(boss, svc, record):
    rid, first = record["id"], record["utterances"][0]
    boss.patch(f"/api/records/{rid}/utterances/{first['id']}", json={"text": "고친 말"})
    boss.patch(f"/api/records/{rid}/speakers/1", json={"name": "박팀장"})
    boss.post(f"/api/records/{rid}/items", json={"section": "decisions", "text": "직접 쓴 줄"})
    boss.post(f"/api/records/{rid}/ask", json={"question": "언제 출시하나요?"})
    boss.post(f"/api/records/{rid}/sheets", json={"template_id": "brief"})
    old = {u["id"] for u in record["utterances"]}
    size = len(boss.get(f"/api/records/{rid}/audio").content)
    engine = svc.desk._engine.count
    after = go_on(boss, rid, tone(8).tobytes())
    assert after["status"] == "ready" and after["joined_ms"] == 0 and after["error"] == ""
    assert after["utterances"][0]["text"] == "고친 말"
    assert old < {u["id"] for u in after["utterances"]}  # the same lines, and more
    added = [u for u in after["utterances"] if u["id"] not in old]
    assert min(u["start_ms"] for u in added) >= 14_900 and max(u["end_ms"] for u in added) <= after["duration_ms"] + 20
    assert 22_800 <= after["duration_ms"] <= 23_200
    assert [s["name"] for s in after["speakers"]] == ["", "박팀장"]  # the same two voices
    assert {u["speaker"] for u in added} == {0, 1}
    assert svc.desk._engine.count - engine <= 9  # the old part is not heard again: 4 lines live, then the new part
    assert "직접 쓴 줄" in [i["text"] for i in after["items"]]
    assert after["questions"][0]["answer"][0]["cites"] == [record["utterances"][2]["id"]]
    assert after["sheets"][0]["stale"] == 1
    assert len(after["consent"]["again"]) == 1
    assert len(boss.get(f"/api/records/{rid}/audio").content) > size * 1.4
    assert not (svc.cfg.data_dir / "audio" / rid / "live").exists()
    again = go_on(boss, rid, tone(5).tobytes())  # and once more
    assert {u["id"] for u in after["utterances"]} < {u["id"] for u in again["utterances"]}
    assert again["duration_ms"] > after["duration_ms"] + 4800


def test_going_on_without_a_word_changes_nothing(boss, svc, record, monkeypatch):
    rid = record["id"]
    heard = lambda r: [(u["id"], u["text"]) for u in r["utterances"]]  # noqa: E731
    assert boss.post(f"/api/records/{rid}/continue", json={}).status_code == 422  # people are told again
    assert boss.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}}).status_code == 200
    assert boss.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}}).status_code == 409
    assert boss.post(f"/api/records/{rid}/finish", json={}).status_code == 200  # changed their mind
    after = settle(boss, rid)
    assert after["status"] == "ready" and heard(after) == heard(record) and after["items"]
    monkeypatch.setattr("synopsis.work.voiced", lambda *_: [(0, 15_000 - 200)])
    silent = go_on(boss, rid, bytes(32 * 4000))
    assert silent["status"] == "ready" and heard(silent) == heard(record) and silent["items"]
    assert silent["duration_ms"] > 18_800  # but the sound is there


def test_a_new_part_that_fails_leaves_the_rest(boss, svc, record, monkeypatch):
    rid = record["id"]
    with monkeypatch.context() as broken:

        def fails(cfg):
            raise RuntimeError("모델 없음")

        broken.setattr("synopsis.work.make_diarizer", fails)
        after = go_on(boss, rid, tone(6).tobytes())
    assert after["status"] == "failed" and after["error"] == "모델 없음"
    assert {u["id"] for u in record["utterances"]} <= {u["id"] for u in after["utterances"]}
    assert after["items"] and after["joined_ms"]
    told = {"consent": {"told": True}}  # the new part exists only as sound: nothing may pass over it
    assert boss.post(f"/api/records/{rid}/write", json={}).status_code == 409
    assert boss.post(f"/api/records/{rid}/continue", json=told).status_code == 409
    caption, old = after["utterances"][-1]["id"], record["utterances"][0]["id"]
    assert boss.patch(f"/api/records/{rid}/utterances/{caption}", json={"text": "고침"}).status_code == 409
    assert boss.patch(f"/api/records/{rid}/utterances/{old}", json={"hidden": True}).status_code == 200
    boss.post(f"/api/records/{rid}/transcribe", json={})
    done = settle(boss, rid)
    assert done["status"] == "ready" and done["joined_ms"] == 0
    assert [u["id"] for u in done["utterances"]][: len(record["utterances"])] == [u["id"] for u in record["utterances"]]


def test_without_its_sound_a_failed_new_part_is_gone_and_the_rest_is_whole(boss, svc, record, monkeypatch):
    rid = record["id"]
    with monkeypatch.context() as broken:
        broken.setattr("synopsis.work.make_diarizer", lambda cfg: 1 / 0)
        assert go_on(boss, rid, tone(6).tobytes())["status"] == "failed"
    svc.db.run("INSERT INTO passages (record_id, start_ms, title, points) VALUES (?, 16000, '새 부분', '[]')", rid)
    assert boss.delete(f"/api/records/{rid}/audio").status_code == 200
    after = boss.get(f"/api/records/{rid}").json()
    assert (after["status"], after["error"], after["joined_ms"], after["audio"]) == ("ready", "", 0, "deleted")
    assert [u["id"] for u in after["utterances"]] == [u["id"] for u in record["utterances"]]
    assert "새 부분" not in [p["title"] for p in after["passages"]]
    assert after["duration_ms"] == pytest.approx(record["duration_ms"], abs=200)


def test_a_failed_new_part_is_not_as_old_as_its_record(svc, boss, record, monkeypatch):
    rid = record["id"]
    with monkeypatch.context() as broken:
        broken.setattr("synopsis.work.make_diarizer", lambda cfg: 1 / 0)
        go_on(boss, rid, tone(6).tobytes())
    svc.db.run("DELETE FROM items WHERE record_id = ?", rid)  # and its note had failed before
    svc.store.save_settings({"audio_days": 30, "record_days": 0})
    svc.db.run("UPDATE records SET created_at = created_at - 60 * 86400")
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}").json()["audio"] == "kept"
    svc.db.run("UPDATE records SET updated_at = updated_at - 31 * 86400")
    svc.workers.sweep()
    after = settle(boss, rid)
    assert (after["status"], after["audio"]) == ("ready", "deleted") and after["items"]


def test_asking_to_go_on_twice_does_not_stop_the_recording(app, boss, record):
    rid, told = record["id"], {"consent": {"told": True}}
    assert boss.post(f"/api/records/{rid}/continue", json=told).status_code == 200
    closed = []
    app.state.live.close = closed.append
    assert boss.post(f"/api/records/{rid}/continue", json=told).status_code == 409
    assert not closed


def test_headings_of_a_new_part_do_not_grow_into_the_old_one(svc, boss, record, monkeypatch):
    rid = record["id"]
    svc.store.touch(rid, joined_ms=15_000)
    svc.db.run("UPDATE passages SET points = '[]' WHERE record_id = ?", rid)  # nothing says how far they went
    before = svc.store.passages(rid)
    assert before
    asked = []
    monkeypatch.setattr("synopsis.companion.next_passage", lambda _, lines, going_on: asked.append(going_on))
    for i in range(4):
        svc.db.run(
            "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard) VALUES (?,?,?,0,?,'')",
            rid,
            16_000 + i * 1000,
            17_000 + i * 1000,
            "새로 한 말 " * 30,
        )
    companion = Companion(svc.store, svc.workers.writer, {"id": rid, "other_language": ""}, lambda _: None)
    assert companion._passage()
    assert asked == [""] and svc.store.passages(rid) == before


def test_one_speech_model_does_not_wait_for_the_other(svc, monkeypatch):
    loading, done = threading.Event(), threading.Event()

    def slow(cfg):
        loading.set()
        done.wait(5)

    monkeypatch.setattr("synopsis.speech.asr.ENGINES", {"whisper": lambda cfg: "whisper", "qwen3": slow})
    desk = Desk(SimpleNamespace(asr="whisper", second="qwen3"))
    other = threading.Thread(target=lambda: desk.second)
    other.start()
    assert loading.wait(5)
    began = time.monotonic()
    assert desk.engine == "whisper" and time.monotonic() - began < 1
    done.set()
    other.join()


def test_recordings_take_the_whole_machine_only_while_nobody_records(monkeypatch):
    now, most, lock, long = 0, 0, threading.Lock(), threading.Event()

    class Engine:
        def transcribe(self, samples, terms, other=""):
            nonlocal now, most
            with lock:
                now += 1
                most = max(most, now)
            long.wait(5) if terms[0] == "긴 말" else time.sleep(0.05)
            with lock:
                now -= 1
            return terms[0]

    def heard(desk, *kinds):
        nonlocal most
        most = 0
        asked = [desk.submit(np.zeros(16000), [f"말 {n}"], kind) for n, kind in enumerate(kinds)]
        assert [f.result(5) for f in asked] == [f"말 {n}" for n in range(len(kinds))]
        return most

    desk = Desk(SimpleNamespace(asr="whisper", second="off", asr_at_once=3))
    desk._engine = Engine()
    assert heard(desk, *[BATCH] * 9) == 3
    desk.recording()
    assert heard(desk, LIVE, *[BATCH] * 6) == 1
    assert heard(desk, *[BATCH] * 6) == 1  # nobody speaks just now, and the microphone is still on
    piece = desk.submit(np.zeros(16000), ["긴 말"], BATCH)
    until(lambda: now)
    assert desk.submit(np.zeros(16000), ["방금 한 말"], LIVE).result(5)  # does not wait for the piece in hand
    assert not piece.done()
    long.set()
    assert piece.result(5)
    desk.recording()
    assert desk.submit(np.zeros(16000), ["말"], LIVE).result(5)
    desk._live_at -= 2
    piece = desk.submit(np.zeros(16000), ["미리"], AHEAD)  # somebody may finish a sentence any moment
    time.sleep(0.3)
    assert not piece.running() and not piece.done()
    desk._live_at -= LULL
    assert piece.result(5)
    monkeypatch.setattr("synopsis.speech.asr.SOON", 0)  # captions come late
    assert desk.submit(np.zeros(16000), ["말"], LIVE).result(5)
    piece = desk.submit(np.zeros(16000), ["미리"], AHEAD)
    time.sleep(0.3)
    assert not piece.running() and not piece.done()
    desk._live_at -= LULL
    assert piece.result(5)
    desk._sound_at -= QUIET
    assert heard(desk, *[BATCH] * 9) == 3
    away = Desk(SimpleNamespace(asr="openai", second="qwen3", asr_at_once=3))
    away._engine = Engine()
    away._second = Engine()
    away.recording()
    assert heard(away, *[BATCH] * 8) == 3
    assert heard(away, *[SECOND] * 5) == 1  # that model runs here, beside the voices of the live recording


def test_a_seventeenth_voice_can_be_chosen(boss, svc, record):
    rid, first = record["id"], record["utterances"][0]["id"]
    svc.db.run("INSERT INTO speakers (record_id, idx) VALUES (?, 16)", rid)
    assert boss.patch(f"/api/records/{rid}/utterances/{first}", json={"speaker": 16}).status_code == 200
    assert boss.patch(f"/api/records/{rid}/speakers/1", json={"merge_into": 16}).status_code == 200


def test_only_the_owner_goes_on_and_only_with_the_sound(boss, join, record):
    rid = record["id"]
    other = join("lee", "이과장")
    boss.put(f"/api/records/{rid}/shares", json={"user_id": other.user_id, "access": "edit"})
    told = {"consent": {"told": True}}
    assert other.post(f"/api/records/{rid}/continue", json=told).status_code == 403
    boss.delete(f"/api/records/{rid}/audio")
    assert boss.post(f"/api/records/{rid}/continue", json=told).status_code == 409


def test_known_voices_keep_their_place():
    floor = np.array([5] * 50 + [2] * 50 + [5] * 50 + [7] * 50, np.int16)
    assert go_on_from(floor, [(0, 980, 1), (1000, 1980, 0)]) == {5: 1, 2: 0}
    assert go_on_from(floor, [(0, 980, 1), (1000, 1980, 0), (2900, 3200, 0)]) == {5: 1, 2: 0}  # a stranger's blip


def test_a_restart_after_the_new_part_was_saved(boss, svc, record, monkeypatch):
    rid, seen = record["id"], []
    hand_on = svc.workers._hand_on

    def watch(con, job, *rest):
        hand_on(con, job, *rest)
        left = con.execute("SELECT kind FROM jobs WHERE record_id = ?", (rid,)).fetchall()
        seen.append({r["kind"] for r in left})

    monkeypatch.setattr(svc.workers, "_hand_on", watch)
    go_on(boss, rid, tone(6).tobytes())
    assert seen == [{"listen", "note", "passages"}]  # saved together: the speech job cannot run twice


def test_a_continued_record_left_open_keeps_its_note(boss, svc, record):
    rid = record["id"]
    boss.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}})
    svc.store.save_settings({"audio_days": 30, "record_days": 60})
    svc.db.run("UPDATE records SET created_at = 0 WHERE id = ?", rid)
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}").json()["status"] == "paused"  # someone may be about to go on
    svc.db.run("UPDATE records SET updated_at = 0 WHERE id = ?", rid)
    svc.workers.sweep()
    after = settle(boss, rid)
    assert after["status"] == "ready" and after["items"]
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}").status_code == 404  # nothing was added, so its time is over


def test_a_new_part_starts_the_storage_period_again(boss, svc, record):
    rid = record["id"]
    svc.store.save_settings({"audio_days": 30, "record_days": 60})
    go_on(boss, rid, tone(6).tobytes())
    svc.db.run("UPDATE records SET created_at = 0 WHERE id = ?", rid)
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}").json()["audio"] == "kept"
    svc.db.run("UPDATE records SET continued_at = 1 WHERE id = ?", rid)
    svc.workers.sweep()
    assert boss.get(f"/api/records/{rid}").status_code == 404


def test_going_on_when_the_disk_is_full(boss, svc, record, monkeypatch):
    rid = record["id"]
    with monkeypatch.context() as full, pytest.raises(OSError):
        full.setattr(svc.store, "_unpack", lambda _: (_ for _ in ()).throw(OSError("full")))
        boss.post(f"/api/records/{rid}/continue", json={"consent": {"told": True}})
    assert boss.get(f"/api/records/{rid}").json()["status"] == "ready"


def test_a_note_that_had_failed_is_tried_again(boss, svc):
    svc.writer.down = True
    record = upload(boss)
    assert record["error"] and not record["items"]
    svc.writer.down = False
    boss.post(f"/api/records/{record['id']}/continue", json={"consent": {"told": True}})
    boss.post(f"/api/records/{record['id']}/finish", json={})
    assert settle(boss, record["id"])["items"]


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


def test_naming_a_speaker_changes_the_note_too(boss, record):
    rid = record["id"]
    boss.patch(f"/api/records/{rid}/speakers/1", json={"name": '이"과장'})
    after = boss.get(f"/api/records/{rid}").json()
    assert next(i for i in after["items"] if i["section"] == "tasks")["extra"]["who"] == '이"과장'
    assert not after["stale"]


def test_words_left_out_are_not_in_what_goes_out(boss, svc, record):
    rid = record["id"]
    sheet = boss.post(f"/api/records/{rid}/sheets", json={"template_id": "clinic"}).json()["id"]
    done(boss, rid)

    def outside() -> str:
        """Files, other programs, and what the model reads to answer across records."""
        files = [
            boss.get(f"/api/records/{rid}/export", params={"format": f, "transcript": False, "sheet": s}).text
            for f in ("txt", "json")
            for s in (0, sheet)
        ]
        paste = boss.get(f"/api/records/{rid}/paste", params={"layout": "full", "checked": False}).json()["text"]
        boss.post("/api/records/ask", json={"question": "안녕하세요 오늘 결제 기능은?"})
        brief = boss.get("/api/records").json()[0]["brief"]  # goes into the next record
        return "\n".join([*files, paste, brief, re.sub(r"^\[.*", "", svc.writer.prompts[-1], flags=re.M)])

    assert record["title"] in outside() and record["gist"] in outside()
    boss.patch(f"/api/records/{rid}/utterances/{record['utterances'][2]['id']}", json={"hidden": True})
    assert record["title"] not in outside() and record["gist"] not in outside()
    assert boss.get(f"/api/records/{rid}").json()["title"] == record["title"]  # its owner sees what there is
    boss.post(f"/api/records/{rid}/write", json={})
    after = settle(boss, rid)
    assert not after["stale"] and after["gist"] in outside()  # written again without those words
    boss.patch(f"/api/records/{rid}", json={"title": "내가 붙인 제목"})
    boss.patch(f"/api/records/{rid}/utterances/{record['utterances'][1]['id']}", json={"hidden": True})
    assert "내가 붙인 제목" in outside() and after["gist"] not in outside()


def test_a_checked_line_whose_words_were_left_out_is_not_in_a_letter(boss, svc, record):
    rid, line = record["id"], next(i for i in record["items"] if i["cites"])
    boss.patch(f"/api/records/{rid}/items/{line['id']}", json={"checked": True})
    assert checked_lines(svc.store, rid)[0]
    for u in line["cites"]:
        boss.patch(f"/api/records/{rid}/utterances/{u}", json={"hidden": True})
    assert not checked_lines(svc.store, rid)[0]


@pytest.mark.parametrize("change", ["words", "hidden", "name", "check", "nothing"])
def test_a_paper_written_from_older_words_says_so(boss, svc, record, change):
    rid, line = record["id"], f"/api/records/{record['id']}/utterances/{record['utterances'][2]['id']}"
    done(boss, rid)
    svc.writer.hold.clear()
    boss.post(f"/api/records/{rid}/sheets", json={"template_id": "clinic"})
    asked = len(svc.writer.systems)
    while not svc.db.value("SELECT tries FROM jobs WHERE kind = 'sheet'"):
        time.sleep(0.01)
    time.sleep(0.1)  # it has read the words and waits for the model
    if change == "words":
        boss.patch(line, json={"text": "출시는 미루기로 하죠"})
    elif change == "hidden":
        boss.patch(line, json={"hidden": True})
    elif change == "name":
        boss.patch(f"/api/records/{rid}/speakers/0", json={"name": "박대리"})
    elif change == "check":  # only letters are written from checked lines
        boss.patch(f"/api/records/{rid}/items/{record['items'][0]['id']}", json={"checked": True})
    svc.writer.hold.set()
    paper = done(boss, rid)["sheets"][0]
    assert len(svc.writer.systems) > asked and paper["gist"]
    assert (paper["stale"], paper["unsaid"]) == (int(change in ("words", "hidden", "name")), int(change == "hidden"))


def test_a_name_changed_again_asks_for_a_new_note(boss, svc, record):
    rid = record["id"]

    def name(text: str) -> int:
        svc.db.run("UPDATE records SET stale = 0 WHERE id = ?", rid)
        assert boss.patch(f"/api/records/{rid}/speakers/1", json={"name": text}).status_code == 200
        return boss.get(f"/api/records/{rid}").json()["stale"]

    assert name("박대리") == 0  # the number became the name everywhere
    assert name("박대리") == 0
    assert name("박과장") == 1
    assert name("") == 1
    svc.db.run("UPDATE speakers SET guess = '팀장' WHERE record_id = ? AND idx = 1", rid)
    assert name("팀장") == 0  # the note calls them that already
    svc.db.run("UPDATE speakers SET name = '' WHERE record_id = ? AND idx = 1", rid)
    assert name("박대리") == 1


def test_voices_are_only_merged_into_somebody(boss, record):
    rid = record["id"]
    assert boss.patch(f"/api/records/{rid}/speakers/1", json={"merge_into": 7}).status_code == 409
    after = boss.get(f"/api/records/{rid}").json()
    assert [u["speaker"] for u in after["utterances"]] == [u["speaker"] for u in record["utterances"]]


def test_words_left_out_do_not_reach_the_model(boss, svc, record):
    rid, u = record["id"], record["utterances"][4]
    boss.patch(f"/api/records/{rid}/utterances/{u['id']}", json={"hidden": True})
    assert boss.get(f"/api/records/{rid}").json()["stale"]
    boss.post(f"/api/records/{rid}/write", json={})
    settle(boss, rid)
    assert u["text"] not in svc.writer.prompts[-1]


def heard_twice(client, record_id: str) -> dict:
    """The record once the second listening is over."""
    until(lambda: "listen" not in client.get(f"/api/records/{record_id}/status").json()["pending"])
    return client.get(f"/api/records/{record_id}").json()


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


def test_the_second_listening_waits_for_a_paper_that_is_being_written(svc, boss):
    """On one machine the two would slow each other down, and people wait for the paper."""
    svc.writer.hold.clear()
    rid, heard = start(boss), svc.desk._second.transcribe
    during = []
    svc.desk._second.transcribe = lambda *a: (during.append(svc.writer.hold.is_set()), heard(*a))[1]
    boss.post(f"/api/records/{rid}/upload", content=wav(15))
    until(lambda: boss.get(f"/api/records/{rid}/status").json()["step"] == "note")
    time.sleep(0.3)
    assert not during
    svc.writer.hold.set()
    settle(boss, rid)
    heard_twice(boss, rid)  # soon after, and not at the next look half a minute later
    assert during == [True] * 6


def test_the_second_listening_does_not_wait_forever(svc, boss, monkeypatch):
    monkeypatch.setattr("synopsis.work.PATIENCE", 0)
    svc.writer.hold.clear()
    rid = start(boss)
    boss.post(f"/api/records/{rid}/upload", content=wav(15))
    until(lambda: boss.get(f"/api/records/{rid}/status").json()["step"] == "note")
    heard_twice(boss, rid)
    assert boss.get(f"/api/records/{rid}/status").json()["step"] == "note"
    svc.writer.hold.set()
    settle(boss, rid)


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
    until(lambda: svc.workers._now.get("speech"))  # the first is in hand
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


def test_a_record_from_a_loud_room_says_so(boss):
    def upload(sound):
        rid = start(boss)
        boss.post(f"/api/records/{rid}/upload", content=wav(sound))
        return settle(boss, rid)["noisy"]

    beat = np.tile(np.repeat([1, 1, 1, 0], 8000), 8) * np.sin(np.arange(16 * 16000) * 0.1) * 8000
    noise = np.random.default_rng(1).normal(0, 1, len(beat))
    assert upload(beat + 20 * noise) == 0
    assert upload(beat + 1500 * noise) == 1


def test_an_upload_that_fails_leaves_no_record(app, boss, svc, monkeypatch):
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    rid = start(boss)
    with monkeypatch.context() as patch:
        patch.setattr("synopsis.vault.SealedFile.append", full)
        with pytest.raises(OSError, match="space"):
            boss.post(f"/api/records/{rid}/upload", content=wav(3))
    assert not svc.db.value("SELECT 1 FROM records")


def test_a_record_that_never_got_a_sound_goes_after_a_day(boss, svc):
    _bare, noted, heard, fresh = (start(boss) for _ in range(4))
    boss.post(f"/api/records/{noted}/notes", json={"kind": "memo", "at_ms": 0, "text": "물어볼 것"})
    with svc.store.sealed(svc.db.one("SELECT * FROM records WHERE id = ?", heard), "live", create=True) as f:
        f.append(b"\0" * 100)
    svc.db.run("UPDATE records SET updated_at = 0 WHERE id != ?", fresh)
    svc.workers.sweep()
    assert {r["id"] for r in svc.db.all("SELECT id FROM records")} == {noted, heard, fresh}


def test_replacing_a_word_does_not_pass_over_a_part_that_is_not_written_yet(boss, svc, record):
    rid = record["id"]
    svc.store.touch(rid, joined_ms=record["utterances"][3]["start_ms"])
    swap = lambda old: boss.post(f"/api/records/{rid}/replace", json={"old": old, "new": "바꾼 말", "remember": True})  # noqa: E731
    refused = swap("문서")  # only in the fourth line
    assert refused.status_code == 409 and "다시 시도" in refused.json()["detail"]
    assert not svc.store.corrections()
    assert swap("결제").status_code == 200
    fine = boss.post(f"/api/records/{rid}/replace", json={"old": "금요", "new": "금요일"})
    assert fine.status_code == 200  # it is right there already


def test_a_page_never_sees_old_words_as_final(svc, record, monkeypatch):
    """What is still being written is read before the words: if it ends in between, the page asks once more."""
    store, order = svc.store, []
    ask, pending = store.db.all, store.pending
    monkeypatch.setattr(store, "pending", lambda rid: (order.append("pending"), pending(rid))[1])
    monkeypatch.setattr(store.db, "all", lambda sql, *a: (order.append(sql), ask(sql, *a))[1])
    row = store.db.one("SELECT * FROM records WHERE id = ?", record["id"])
    store.full(row | {"access": "own"})
    assert order.index("pending") < next(i for i, sql in enumerate(order) if "FROM utterances" in sql)
