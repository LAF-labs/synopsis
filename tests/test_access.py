import pytest
from conftest import PASSWORD, settle, start, wav
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def refused(client, rid: str, **more) -> int:
    """The code that the recording page gets. Without one it would try again for ever."""
    with client.websocket_connect(f"/api/records/{rid}/live", **more) as ws, pytest.raises(WebSocketDisconnect) as end:
        ws.receive_json()
    return end.value.code


def test_everything_needs_sign_in(app, boss, record):
    stranger = TestClient(app)
    rid = record["id"]
    for path in ("/api/records", f"/api/records/{rid}", f"/api/records/{rid}/audio", f"/api/records/{rid}/export",
                 "/api/templates", "/api/terms", "/api/people", "/api/admin/users", "/api/admin/audit"):  # fmt: skip
        assert stranger.get(path).status_code == 401, path
    assert refused(stranger, rid) == 4401


def test_others_cannot_tell_that_a_record_exists(join, record):
    other = join("lee", "이간호")
    rid = record["id"]
    assert other.get("/api/records").json() == []
    assert other.get("/api/records", params={"q": "출시"}).json() == []
    for method, path in (
        ("GET", ""),
        ("GET", "/audio"),
        ("GET", "/export"),
        ("PATCH", ""),
        ("DELETE", ""),
        ("GET", "/shares"),
    ):
        r = other.request(method, f"/api/records/{rid}{path}", json={} if method == "PATCH" else None)
        assert r.status_code == 404, (method, path)
    assert refused(other, rid) == refused(other, "no-such-record") == 4404


def test_administrators_cannot_read_records_of_others(join, boss):
    lee = join("lee", "이간호")
    rid = start(lee)
    lee.post(f"/api/records/{rid}/upload", content=wav(10))
    settle(lee, rid)
    assert boss.get(f"/api/records/{rid}").status_code == 404
    assert boss.get("/api/records").json() == []
    assert "출시" not in boss.get("/api/admin/audit").text


def test_sharing_to_view_and_to_edit(join, boss, record):
    lee, rid = join("lee", "이간호"), record["id"]
    boss.put(f"/api/records/{rid}/shares", json={"user_id": lee.user_id, "access": "view"})
    seen = lee.get(f"/api/records/{rid}").json()
    assert seen["access"] == "view"
    line = f"/api/records/{rid}/items/{seen['items'][0]['id']}"
    assert lee.patch(line, json={"checked": True}).status_code == 403
    boss.put(f"/api/records/{rid}/shares", json={"user_id": lee.user_id, "access": "edit"})
    assert lee.patch(line, json={"checked": True}).status_code == 200
    assert lee.delete(f"/api/records/{rid}").status_code == 403
    assert refused(lee, rid) == 4404 and refused(boss, rid) == 4409
    boss.delete(f"/api/records/{rid}")
    assert lee.get(f"/api/records/{rid}").status_code == 404
    boss.post(f"/api/records/{rid}/restore")
    boss.put(f"/api/records/{rid}/shares", json={"user_id": lee.user_id, "access": "none"})
    assert lee.get(f"/api/records/{rid}").status_code == 404


def test_only_administrators_administer(join):
    lee = join("lee", "이간호")
    assert lee.get("/api/admin/users").status_code == 403
    assert lee.patch("/api/admin/settings", json={"trash_days": 1}).status_code == 403


def test_first_password_must_be_changed(app, boss):
    boss.post("/api/admin/users", json={"login": "kim", "name": "김", "password": "temporary 99"})
    kim = TestClient(app)
    kim.post("/api/login", json={"login": "KIM", "password": "temporary 99"})
    assert kim.get("/api/records").status_code == 403
    assert kim.post("/api/password", json={"current": "temporary 99", "new": "short"}).status_code == 422
    assert kim.post("/api/password", json={"current": "temporary 99", "new": PASSWORD}).status_code == 200
    assert kim.get("/api/records").status_code == 200


def test_switched_off_people_are_out_at_once(join, boss):
    lee = join("lee", "이간호")
    boss.patch(f"/api/admin/users/{lee.user_id}", json={"active": False})
    assert lee.get("/api/records").status_code == 401


def test_guessing_passwords_gets_slower(app, boss):
    thief = TestClient(app)
    codes = [thief.post("/api/login", json={"login": "boss", "password": f"guess {i}"}).status_code for i in range(7)]
    assert codes == [401] * 5 + [429] * 2


def test_requests_from_other_sites_are_refused(boss, record):
    away = {"Origin": "https://evil.example"}
    assert boss.delete(f"/api/records/{record['id']}", headers=away).status_code == 403
    rid = start(boss)
    assert refused(boss, rid, headers=away) == 4403


def test_setup_only_works_once(app, boss):
    r = TestClient(app).post("/api/setup", json={"login": "x2", "name": "x", "password": PASSWORD})
    assert r.status_code == 409


def test_page_files_cannot_escape_their_folder(boss, svc, tmp_path):
    svc.cfg.key_file.exists()
    for path in ("/../key", "/%2e%2e/key", "/..%2fkey"):
        r = boss.get(path)
        assert svc.cfg.key_file.read_text().strip() not in r.text


def test_access_log_notices_changes(boss, svc, record):
    assert boss.get("/api/admin/audit/check").json()["broken_at"] is None
    actions = [r["action"] for r in boss.get("/api/admin/audit").json()["rows"]]
    assert "record_open" in actions and "record_new" in actions
    row = svc.db.value("SELECT id FROM audit WHERE action = 'record_open'")
    svc.db.run("UPDATE audit SET user_name = '아무개' WHERE id = ?", row)
    assert boss.get("/api/admin/audit/check").json()["broken_at"] == row


def test_wrong_input_is_not_echoed(boss):
    r = boss.post("/api/admin/users", json={"login": "한글", "name": "x", "password": "my secret pw 1"})
    assert r.status_code == 422 and "secret" not in r.text
