"""Headings, translation, more papers, folders and questions across records."""

import struct
import time

from conftest import settle, start, tone, wav
from synopsis.work import transcript_lines
from synopsis.writer.notes import Line, split
from synopsis.writer.passages import find_passages


def done(client, rid: str) -> dict:
    """The record once nothing about it is being written any more."""
    settle(client, rid)
    for _ in range(200):
        record = client.get(f"/api/records/{rid}").json()
        if not record["pending"]:
            return record
        time.sleep(0.05)
    raise AssertionError(record["pending"])


def upload(client, **extra) -> dict:
    rid = start(client, **extra)
    assert client.post(f"/api/records/{rid}/upload", content=wav(15)).status_code == 200
    return done(client, rid)


def test_headings_cover_the_talk_in_order(boss, record):
    record = done(boss, record["id"])
    first, second = record["passages"]
    assert (first["title"], second["title"]) == ("출시일", "문서 맡기")
    assert first["start_ms"] == 0 and second["start_ms"] == record["utterances"][3]["start_ms"]
    assert first["points"][0]["cites"] == [record["utterances"][2]["id"]]


def between(svc, monkeypatch, kind: str, then) -> list[str]:
    """Calls `then` during the first question of this kind. The list tells what was asked, in order."""
    asked, ask = [], svc.writer.ask

    def watch(system, prompt, schema):
        fields = schema["properties"]
        what = "headings" if "passages" in fields else "translation" if all(k.isdigit() for k in fields) else "note"
        asked.append(what)
        if asked.count(kind) == 1 and what == kind:
            then()
        return ask(system, prompt, schema)

    monkeypatch.setattr(svc.writer, "ask", watch)
    return asked


def test_headings_give_way_to_a_note_and_go_on_after_it(boss, svc, record, monkeypatch):
    rid = done(boss, record["id"])["id"]
    monkeypatch.setattr(svc.writer, "budget", 60)  # several parts
    parts = len(split(transcript_lines(svc.store, rid)[0], 60, overlap=0))
    asked = between(svc, monkeypatch, "headings", lambda: svc.workers.add(rid, "note"))
    svc.workers.add(rid, "passages")
    after = done(boss, rid)
    assert parts > 2 and asked[:2] == ["headings", "note"]
    assert asked[-(parts - 1) :] == ["headings"] * (parts - 1) and asked.count("headings") == parts
    begins = [p["start_ms"] for p in after["passages"]]
    assert len(begins) >= parts and begins == sorted(set(begins)) and begins[0] == 0


def test_headings_that_are_done_are_saved_before_anything_else(boss, svc, record, monkeypatch):
    """Also when the server stops halfway: the rest is all that is left to do."""
    rid = done(boss, record["id"])["id"]
    svc.db.run("DELETE FROM passages WHERE record_id = ?", rid)
    monkeypatch.setattr(svc.writer, "budget", 60)
    seen = []
    note = svc.workers.note
    monkeypatch.setattr(svc.workers, "note", lambda *a: (seen.append(svc.store.passages(rid)), note(*a))[1])
    between(svc, monkeypatch, "headings", lambda: svc.workers.add(rid, "note"))
    svc.workers.add(rid, "passages")
    after = done(boss, rid)["passages"]
    assert seen[0] and seen[0] == after[: len(seen[0])] and len(after) > len(seen[0])


def test_headings_go_on_when_the_writer_is_back(boss, svc, record, monkeypatch):
    rid = done(boss, record["id"])["id"]
    svc.db.run("DELETE FROM passages WHERE record_id = ?", rid)
    monkeypatch.setattr(svc.writer, "budget", 60)
    note = svc.workers.note

    def then_away(record, job):
        note(record, job)
        svc.writer.down = True

    monkeypatch.setattr(svc.workers, "note", then_away)
    asked = between(svc, monkeypatch, "headings", lambda: svc.workers.add(rid, "note"))
    svc.workers.add(rid, "passages")
    for _ in range(200):
        if svc.db.value("SELECT 1 FROM jobs WHERE tries < 0"):
            break
        time.sleep(0.02)
    assert svc.store.passages(rid) and asked.count("headings") == 2
    assert svc.store.pending(rid) == []  # a page that waited for it would keep its user signed in
    svc.writer.down = False
    svc.workers.sweep()
    done(boss, rid)
    # One part before, one in vain, and every part but the first now
    assert asked.count("headings") == 1 + len(split(transcript_lines(svc.store, rid)[0], 60, overlap=0))


def test_headings_of_lines_that_were_hidden_meanwhile_go(boss, svc, record, monkeypatch):
    rid = done(boss, record["id"])["id"]
    monkeypatch.setattr(svc.writer, "budget", 60)

    def hide():
        for u in record["utterances"][2:]:
            assert boss.patch(f"/api/records/{rid}/utterances/{u['id']}", json={"hidden": True}).status_code == 200
        svc.workers.add(rid, "note")  # from here on nothing can be hidden

    between(svc, monkeypatch, "headings", hide)
    svc.workers.add(rid, "passages")
    left = done(boss, rid)["passages"]
    assert left and all(p["start_ms"] < record["utterances"][2]["start_ms"] for p in left)


def test_a_translation_gives_way_too(boss, svc, monkeypatch):
    record = upload(boss, other_language="en")
    rid = record["id"]
    svc.db.run("UPDATE utterances SET translated = '' WHERE record_id = ?", rid)
    monkeypatch.setattr("synopsis.work.FEW", 2)
    sheet = {"template_id": "meeting"}
    asked = between(svc, monkeypatch, "translation", lambda: boss.post(f"/api/records/{rid}/sheets", json=sheet))
    svc.workers.add(rid, "translation")
    assert all(u["translated"] for u in done(boss, rid)["utterances"])
    assert asked[:2] == ["translation", "note"] and asked[-1] == "translation"


def test_a_talk_in_two_languages(boss, svc):
    assert (
        boss.post(
            "/api/records", json={"template_id": "clinic", "consent": {"told": True}, "other_language": "xx"}
        ).status_code
        == 422
    )
    record = upload(boss, other_language="en")
    assert all(u["translated"].startswith("translation") for u in record["utterances"])
    rid, u = record["id"], record["utterances"][0]
    boss.patch(f"/api/records/{rid}/utterances/{u['id']}", json={"text": "How long has it hurt?"})
    after = done(boss, rid)
    assert after["utterances"][0]["translated"].startswith("번역")  # the other way round now
    second = after["utterances"][1]
    boss.post(f"/api/records/{rid}/utterances/{second['id']}/split", json={"at": 6})
    assert all(u["translated"] for u in done(boss, rid)["utterances"])
    boss.post(f"/api/records/{rid}/write", json={})
    done(boss, rid)
    # The note is written from the translation of what the other side said.
    assert any("How long has it hurt? (번역: 번역" in p for p in svc.writer.prompts)


def test_translations_are_tried_again_later(boss, svc):
    record = upload(boss, other_language="en")
    svc.writer.down = True
    boss.post(f"/api/records/{record['id']}/replace", json={"old": "출시", "new": "개원"})
    assert not all(u["translated"] for u in done(boss, record["id"])["utterances"])
    svc.writer.down = False
    svc.workers.sweep()
    assert all(u["translated"] for u in done(boss, record["id"])["utterances"])


def test_several_papers_from_one_talk(boss, record, svc):
    rid = record["id"]
    # What a patient or client takes home comes only from lines that a person has checked.
    assert boss.post(f"/api/records/{rid}/sheets", json={"template_id": "handout"}).status_code == 409
    first = record["items"][0]
    boss.patch(f"/api/records/{rid}/items/{first['id']}", json={"text": "출시일은 1월 12일", "checked": True})
    sheet = boss.post(f"/api/records/{rid}/sheets", json={"template_id": "handout"}).json()["id"]
    after = done(boss, rid)
    assert "출시일은 1월 12일" in svc.writer.prompts[-1] and "결제 기능" not in svc.writer.prompts[-1]
    assert after["sheets"][0]["form"]["name"] == "상대에게 줄 안내문"
    mine = [i for i in after["items"] if i["sheet"] == sheet]
    assert mine and len([i for i in after["items"] if i["sheet"] == 0]) == len(record["items"])
    assert "하세요" in svc.writer.systems[-1]

    boss.post(f"/api/records/{rid}/check-all", params={"sheet": sheet})
    now = boss.get(f"/api/records/{rid}").json()["items"]
    assert all(i["checked_at"] for i in now if i["sheet"] == sheet)
    assert sum(bool(i["checked_at"]) for i in now if i["sheet"] == 0) == 1
    text = boss.get(f"/api/records/{rid}/export", params={"format": "txt", "sheet": sheet, "transcript": False}).text
    assert "지켜 주세요" in text and "결정한 것" not in text

    boss.patch(f"/api/records/{rid}/utterances/{record['utterances'][0]['id']}", json={"text": "반갑습니다"})
    assert boss.get(f"/api/records/{rid}").json()["sheets"][0]["stale"]
    boss.post(f"/api/records/{rid}/sheets/{sheet}/write")
    assert not done(boss, rid)["sheets"][0]["stale"]
    boss.post(f"/api/records/{rid}/transcribe", json={})
    again = done(boss, rid)  # a new transcript has to be checked again before it goes out
    assert again["sheets"][0]["error"] and not [i for i in again["items"] if i["sheet"] == sheet]
    boss.delete(f"/api/records/{rid}/sheets/{sheet}")
    gone = boss.get(f"/api/records/{rid}").json()
    assert not gone["sheets"] and all(i["sheet"] == 0 for i in gone["items"])


def test_a_paper_that_cannot_be_written_says_so(boss, record, svc):
    done(boss, record["id"])
    svc.writer.down = True
    boss.post(f"/api/records/{record['id']}/sheets", json={"template_id": "brief"})
    after = done(boss, record["id"])
    assert after["status"] == "ready" and "연결할 수 없습니다" in after["sheets"][0]["error"]


def test_what_was_left_out_is_known_even_after_the_version_before(boss, svc, record):
    """A place can go back a version without its database. That version writes only what it knows, as here."""
    rid, (one, two) = record["id"], [u["id"] for u in record["utterances"][:2]]
    svc.db.run("INSERT INTO sheets (record_id, template, created_at) VALUES (?, '{}', 0)", rid)
    unsaid = lambda: [svc.db.value(f"SELECT unsaid FROM {t}") for t in ("records", "sheets")]  # noqa: E731
    hide = lambda u, out: svc.db.run("UPDATE utterances SET hidden = ? WHERE id = ?", out, u)  # noqa: E731
    hide(one, 1)
    hide(two, 1)
    hide(one, 0)
    assert unsaid() == [1, 1]
    hide(two, 0)
    assert unsaid() == [0, 0]
    hide(one, 1)
    svc.db.run("UPDATE records SET stale = 0, status = 'working' WHERE id = ?", rid)  # its note is still to come
    svc.db.run("UPDATE sheets SET stale = 1")
    assert unsaid() == [1, 1]
    svc.db.run("UPDATE records SET stale = 0, status = 'ready' WHERE id = ?", rid)
    svc.db.run("UPDATE sheets SET stale = 0")
    assert unsaid() == [1, 0]  # that version keeps the title when the model gives none
    svc.db.run("UPDATE records SET stale = 0, title = '다른 제목' WHERE id = ?", rid)
    assert unsaid() == [0, 0]


def test_sharing_only_the_note(boss, join, record):
    lee = join("lee", "이간호")
    rid = record["id"]
    boss.put(f"/api/records/{rid}/shares", json={"user_id": lee.user_id, "access": "note"})
    seen = lee.get(f"/api/records/{rid}").json()
    assert seen["items"] and seen["access"] == "note"
    assert not any(seen[k] for k in ("utterances", "passages", "notes", "questions", "context"))
    assert not any(i["cites"] for i in seen["items"])
    assert lee.get(f"/api/records/{rid}/audio").status_code == 403
    assert lee.get(f"/api/records/{rid}/export").status_code == 403
    assert lee.get(f"/api/records/{rid}/export", params={"transcript": False}).status_code == 200
    assert lee.post(f"/api/records/{rid}/ask", json={"question": "출시일은?"}).status_code == 403
    # A line whose words were taken out goes with them.
    line = next(i for i in record["items"] if i["cites"])
    for u in line["cites"]:
        boss.patch(f"/api/records/{rid}/utterances/{u}", json={"hidden": True})
    left = [i["id"] for i in lee.get(f"/api/records/{rid}").json()["items"]]
    assert left and line["id"] not in left
    boss.patch(f"/api/records/{rid}/items/{line['id']}", json={"text": "우울증 약 복용 중"})
    assert lee.get("/api/records", params={"q": "우울증"}).json() == []
    assert len(boss.get("/api/records", params={"q": "우울증"}).json()) == 1
    # Neither do the summary and the title that were written from those words, wherever they show
    seen = lee.get(f"/api/records/{rid}").json()
    assert (seen["title"], seen["gist"]) == ("회의 기록", "")
    assert [(r["title"], r["gist"]) for r in lee.get("/api/records").json()] == [("회의 기록", "")]
    assert lee.get("/api/records", params={"q": "출시"}).json() == []
    for u in line["cites"]:
        boss.patch(f"/api/records/{rid}/utterances/{u}", json={"hidden": False})
    assert lee.get(f"/api/records/{rid}").json()["gist"] == record["gist"]
    # Not even the search gives away what was said.
    assert lee.get("/api/records", params={"q": "출시"}).json()[0].get("hit") is None
    assert lee.get("/api/records", params={"q": "결제 기능"}).json() == []
    assert lee.post("/api/records/ask", json={"question": "출시일은 언제인가요?"}).json()["records"] == 0


def test_a_folder_shares_what_is_in_it(boss, join, record):
    lee, park = join("lee", "이간호"), join("park", "박실장")
    folder = boss.post("/api/folders", json={"name": "새 병동", "about": "내년 봄에 여는 병동 준비"}).json()["id"]
    boss.put(f"/api/folders/{folder}/members", json={"user_id": lee.user_id, "access": "view"})
    rid = record["id"]
    assert lee.get(f"/api/records/{rid}").status_code == 404
    assert boss.put(f"/api/folders/{folder}/records", json={"record_id": rid, "inside": True}).status_code == 200
    assert lee.get(f"/api/records/{rid}").json()["access"] == "view"
    assert lee.get(f"/api/records/{rid}").json()["folders"] == [{"id": folder, "name": "새 병동"}]
    assert [r["id"] for r in lee.get("/api/records", params={"folder": folder}).json()] == [rid]
    assert lee.get("/api/folders").json()[0]["records"] == 1
    assert park.get(f"/api/records/{rid}").status_code == 404
    assert park.get("/api/folders").json() == []
    assert park.get("/api/records", params={"folder": folder}).json() == []

    # A reader can neither file into the folder nor pass it on.
    own = start(lee)
    assert lee.put(f"/api/folders/{folder}/records", json={"record_id": own, "inside": True}).status_code == 403
    assert (
        lee.put(f"/api/folders/{folder}/members", json={"user_id": park.user_id, "access": "view"}).status_code == 403
    )
    other = lee.post("/api/folders", json={"name": "내 폴더"}).json()["id"]
    assert lee.put(f"/api/folders/{other}/records", json={"record_id": rid, "inside": True}).status_code == 403
    assert (
        lee.post(
            "/api/records", json={"template_id": "meeting", "consent": {"told": True}, "folder_id": folder}
        ).status_code
        == 403
    )

    boss.put(f"/api/folders/{folder}/members", json={"user_id": lee.user_id, "access": "edit"})
    assert lee.put(f"/api/folders/{folder}/records", json={"record_id": own, "inside": True}).status_code == 200
    assert boss.get(f"/api/records/{own}").json()["access"] == "edit"

    boss.put(f"/api/folders/{folder}/records", json={"record_id": rid, "inside": False})
    assert lee.get(f"/api/records/{rid}").status_code == 404
    boss.delete(f"/api/folders/{folder}")
    assert boss.get(f"/api/records/{own}").status_code == 404
    assert lee.get(f"/api/records/{own}").status_code == 200


def test_what_a_folder_is_about_reaches_the_note(boss, svc):
    folder = boss.post("/api/folders", json={"name": "소송", "about": "원고는 라프상사"}).json()["id"]
    upload(boss, folder_id=folder)
    assert any("원고는 라프상사" in p for p in svc.writer.prompts)


def test_asking_many_records(boss, join, record):
    second = upload(boss, template="clinic", title="두 번째")
    r = boss.post("/api/records/ask", json={"question": "출시일은 언제로 정했나요?"}).json()
    assert r["records"] == 2
    source = r["answer"][0]["sources"][0]
    assert source["record_id"] in (record["id"], second["id"]) and source["text"]
    folder = boss.post("/api/folders", json={"name": "한 건"}).json()["id"]
    boss.put(f"/api/folders/{folder}/records", json={"record_id": second["id"], "inside": True})
    r = boss.post("/api/records/ask", json={"question": "출시일은 언제로 정했나요?", "folder_id": folder}).json()
    assert r["records"] == 1 and r["answer"][0]["sources"][0]["record_id"] == second["id"]
    lee = join("lee", "이간호")
    assert lee.post("/api/records/ask", json={"question": "출시일은 언제인가요?"}).json()["records"] == 0
    assert lee.post("/api/records/ask", json={"question": "출시일은?", "folder_id": folder}).status_code == 404


def test_hidden_words_stay_out_of_answers(boss, record, svc):
    rid = record["id"]
    for u in record["utterances"]:
        if "가격" in u["text"]:
            boss.patch(f"/api/records/{rid}/utterances/{u['id']}", json={"hidden": True})
    done(boss, rid)
    svc.writer.prompts.clear()
    boss.post("/api/records/ask", json={"question": "가격은 얼마로 출시하나요?"})
    assert svc.writer.prompts and "구천" not in svc.writer.prompts[-1]


def test_writing_along_and_asking_while_recording(boss, monkeypatch):
    from synopsis import companion

    monkeypatch.setattr(companion, "ENOUGH", 40)
    rid = start(boss, other_language="en")
    sound = tone(12).tobytes()
    seen = {"translated": 0, "passage": 0}
    with boss.websocket_connect(f"/api/records/{rid}/live", headers={"origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "ready"
        for at in range(0, len(sound), 64000):
            ws.send_bytes(struct.pack("<Q", at) + sound[at : at + 64000])
        while not all(seen.values()):
            message = ws.receive_json()
            if message["type"] in seen:
                seen[message["type"]] += 1
        r = boss.post(f"/api/records/{rid}/ask", json={"question": "출시일은 언제인가요?"}).json()
        assert r["answer"][0]["cites"]
        said = boss.get(f"/api/records/{rid}").json()
        assert said["passages"][0]["title"] == "출시일"
        assert boss.post(f"/api/records/{rid}/finish", json={"bytes": len(sound)}).status_code == 200
    after = done(boss, rid)
    known = {u["id"] for u in after["utterances"]}
    # The answer from during the talk points to the words as they were finally written down.
    assert after["questions"][0]["answer"][0]["cites"] and set(after["questions"][0]["answer"][0]["cites"]) <= known
    assert {c for p in after["passages"] for x in p["points"] for c in x["cites"]} <= known


def test_what_was_said_before_a_heading_goes_on_still_counts():
    class Doses:
        budget = 5000

        def ask(self, system, prompt, schema):
            assert "[2]" in prompt and "[1]" not in prompt
            return {
                "passages": [{"first": 2, "title": "약", "points": [{"text": "약 50mg을 먹기로 함", "cites": [2]}]}]
            }

    lines = [Line(1, "화자 1", "약은 50mg이죠?"), Line(2, "화자 2", "네, 그렇게 드세요.")]
    [(found, last)] = find_passages(Doses(), lines, 2)
    assert last == 2 and not found[0].points[0].flags
