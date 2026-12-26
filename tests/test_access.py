from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import PASSWORD, settle, start, wav
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from synopsis.app import create_app
from synopsis.auth import Brake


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


def test_page_files_cannot_escape_their_folder(svc, tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("the page")
    (web / "own.txt").write_text("its own")
    (tmp_path / "key.txt").write_text("secret")
    svc.cfg = replace(svc.cfg, web_dir=web)
    with TestClient(create_app(svc)) as client:
        assert client.get("/own.txt").text == "its own"
        for path in (
            "/%2e%2e/key.txt",
            "/..%2fkey.txt",
            "/assets/%2e%2e/%2e%2e/key.txt",
            f"/%2f{str(tmp_path)[1:]}/key.txt",
        ):
            assert client.get(path).text == "the page"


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


def test_the_present_password_cannot_be_guessed_from_an_open_page(app, boss, svc):
    tell = lambda n: boss.post("/api/password", json={"current": f"guess {n}", "new": "another 77"}).status_code  # noqa: E731
    assert [tell(n) for n in range(7)] == [422] * 5 + [429] * 2
    assert svc.db.value("SELECT count(*) FROM audit WHERE action = 'login_failed'") == 5
    assert TestClient(app).post("/api/login", json={"login": "boss", "password": PASSWORD}).status_code == 200


def test_signing_in_does_not_wipe_out_what_was_tried_on_others():
    brake = Brake()
    enter = lambda login: brake.attempt(*brake.sign_in(login, "a"))  # noqa: E731
    for n in range(19):
        assert not enter(f"someone {n}")
    assert not enter("lee")
    brake.signed_in("lee", "a")
    assert not enter("nobody") and enter("lee")  # twenty from this address
    assert not brake.attempt(*brake.sign_in("lee", "b"))


def test_ones_own_mistypes_are_forgiven_and_old_ones_forgotten(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("synopsis.auth.time.monotonic", lambda: clock[0])
    brake = Brake()
    enter = lambda: brake.attempt(*brake.sign_in("Kim", "a"))  # noqa: E731
    for _ in range(3):  # four mistypes and then right, again and again
        assert [enter() for _ in range(5)] == [0] * 5
        brake.signed_in("kim", "a")
    for _ in range(100):  # one mistype an hour, by people who then give up
        assert not enter()
        clock[0] += Brake.FORGET
    assert [enter() for _ in range(6)] == [0] * 5 + [30]


def test_many_guesses_at_once_do_not_all_pass(boss):
    guess = lambda n: boss.post("/api/password", json={"current": f"guess {n}", "new": "another 77"}).status_code  # noqa: E731
    with ThreadPoolExecutor(12) as pool:
        codes = sorted(pool.map(guess, range(12)))
    assert codes == [422] * 5 + [429] * 7


def test_a_company_server_that_is_away_is_not_a_wrong_password(app, boss, svc, monkeypatch):
    def away(*_):
        raise OSError

    monkeypatch.setattr(svc, "directory", SimpleNamespace(sign_in=away))
    client = TestClient(app)
    codes = {client.post("/api/login", json={"login": "kim", "password": "right 777"}).status_code for _ in range(8)}
    assert codes == {503}
