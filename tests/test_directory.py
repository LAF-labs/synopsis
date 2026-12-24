"""Company accounts, with a directory that answers from a list instead of over LDAP."""

import socket
import time

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from synopsis import directory
from synopsis.api import people
from synopsis.config import Config
from synopsis.directory import Directory, DirectoryError, Person, _escaped, _person


class FakeDirectory(Directory):
    def __init__(self):
        super().__init__(Config(ldap_url="ldaps://dc.corp.test", ldap_base="DC=corp,DC=test"))
        self.people = {"kim": ("objectGUID:01", "kim pass 7"), "lee": ("objectGUID:02", "lee pass 7")}
        self.down = False

    def sign_in(self, login, password):
        self._answer()
        key, right = self.people.get(login, ("", None))
        return Person(key, login, f"{login} 선생", f"CN={login}", False) if right and right == password else None

    def still(self, key):
        self._answer()
        return key in {k for k, _ in self.people.values()}

    def check(self):
        return "연결할 수 없습니다" if self.down else None

    def _answer(self):
        if self.down:
            raise DirectoryError("dc.corp.test 응답 없음")


@pytest.fixture
def company(svc, monkeypatch):
    svc.directory = svc.workers.directory = FakeDirectory()
    monkeypatch.setattr(people, "FAILS_AFTER", 0)
    return svc.directory


def enter(app, login, password):
    client = TestClient(app)
    return client, client.post("/api/login", json={"login": login, "password": password})


def test_a_company_account_appears_at_the_first_sign_in(app, boss, company):
    kim, r = enter(app, "kim", "kim pass 7")
    assert r.status_code == 200
    user = kim.get("/api/start").json()["user"]
    assert (user["name"], user["role"], user["must_change"], user["company"]) == ("kim 선생", "member", 0, 1)
    enter(app, "kim", "kim pass 7")
    assert [u["login"] for u in boss.get("/api/admin/users").json()].count("kim") == 1
    assert "회사 계정으로 처음 로그인" in boss.get("/api/admin/audit").text


def test_wrong_passwords_and_an_absent_directory(app, boss, company):
    assert enter(app, "kim", "nope")[1].status_code == 401
    assert enter(app, "nobody", "nope")[1].status_code == 401
    company.down = True
    r = enter(app, "kim", "kim pass 7")[1]
    assert r.status_code == 503 and "dc.corp.test" not in r.text
    assert enter(app, "boss", PASSWORD)[1].status_code == 200  # the way in when the directory is away
    assert boss.get("/api/admin/system").json()["directory"]["error"]


def test_the_directory_cannot_take_over_an_account_of_synopsis(app, boss, company):
    company.people["boss"] = ("objectGUID:09", "other pass 7")
    assert enter(app, "boss", "other pass 7")[1].status_code == 401
    assert enter(app, "BOSS", "other pass 7")[1].status_code == 401


def test_a_login_given_to_somebody_else_does_not_open_the_old_records(app, boss, company):
    old, _ = enter(app, "kim", "kim pass 7")
    record = old.post("/api/records", json={"template_id": "meeting", "consent": {"told": True}}).json()["id"]
    company.people["kim"] = ("objectGUID:77", "new kim pass 7")
    new, r = enter(app, "kim", "new kim pass 7")
    assert r.status_code == 200
    assert new.get(f"/api/records/{record}").status_code == 404
    assert old.get("/api/records").status_code == 401
    logins = {u["login"]: u["active"] for u in boss.get("/api/admin/users").json()}
    assert logins["kim"] == 1 and any(k.startswith("kim~") for k in logins)
    company.people["kim2"] = ("objectGUID:01", "kim pass 7")  # still there, under a new login
    assert enter(app, "kim2", "kim pass 7")[0].get(f"/api/records/{record}").status_code == 200


def test_a_new_login_for_the_same_person_keeps_the_records(app, boss, company):
    first = enter(app, "kim", "kim pass 7")[0].get("/api/start").json()["user"]
    company.people["kim2"] = company.people.pop("kim")
    again = enter(app, "kim2", "kim pass 7")[0].get("/api/start").json()["user"]
    assert again["id"] == first["id"] and again["login"] == "kim2"


def test_people_who_leave_are_signed_out(svc, app, boss, company):
    kim, lee = (enter(app, who, f"{who} pass 7")[0] for who in ("kim", "lee"))
    del company.people["kim"]
    company.down = True
    svc.workers.sweep()  # no answer: nobody is signed out
    assert kim.get("/api/records").status_code == 200
    company.down = False
    svc.workers.sweep()
    assert kim.get("/api/records").status_code == 401
    assert lee.get("/api/records").status_code == boss.get("/api/records").status_code == 200


def test_turning_company_accounts_off_signs_everyone_out(svc, app, boss, company):
    kim, _ = enter(app, "kim", "kim pass 7")
    svc.directory = svc.workers.directory = None
    svc.workers.sweep()
    assert kim.get("/api/records").status_code == 401
    assert boss.get("/api/records").status_code == 200


def test_spaces_around_a_login_are_not_a_fresh_start_for_guessing(app, boss, company):
    for n in range(5):
        assert enter(app, " " * n + "kim", "nope")[1].status_code == 401
    assert enter(app, "kim ", "nope")[1].status_code == 429


def test_an_administrator_can_still_shut_a_company_account_out(app, boss, company):
    kim, _ = enter(app, "kim", "kim pass 7")
    path = f"/api/admin/users/{kim.get('/api/start').json()['user']['id']}"
    assert boss.patch(path, json={"password": PASSWORD}).status_code == 409
    assert kim.post("/api/password", json={"current": "kim pass 7", "new": PASSWORD}).status_code == 409
    boss.patch(path, json={"active": False})
    assert enter(app, "kim", "kim pass 7")[1].status_code == 401


def test_a_login_cannot_rewrite_the_question():
    company = Directory(Config(ldap_url="ldaps://dc.corp.test", ldap_base="DC=corp,DC=test"))
    assert company.sign_in("*)(objectClass=*", "x") is None  # refused before anything is sent
    assert company.sign_in("kim", "") is None
    assert _escaped(b"a*b", plain=True) == r"a\2ab"


def test_a_person_needs_a_lasting_id():
    class Row(dict):
        dn = "CN=kim"

    guid = b"5\x00" + bytes(14)
    assert _person(Row(cn=[b"kim"], uid=[b"kim"])) is None
    assert _person(Row(objectGUID=[guid[:2]], uid=[b"kim"])) is None
    kim = {"objectGUID": [guid], "sAMAccountName": [b"2023_01"], "userAccountControl": [512]}
    fine = _person(Row(kim))
    assert (fine.key, fine.login, fine.disabled) == (f"objectGUID:{guid.hex()}", "2023_01", False)
    assert _person(Row(kim, userAccountControl=[514])).disabled
    assert _person(Row(kim, accountExpires=[132_000_000_000_000_000])).disabled  # 2019
    assert not _person(Row(kim, accountExpires=[2**63 - 1])).disabled


def test_a_server_that_says_nothing_is_not_waited_for(monkeypatch):
    monkeypatch.setattr(directory, "TIMEOUT", 0.5)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        url = f"ldaps://127.0.0.1:{silent.getsockname()[1]}"
        start = time.monotonic()
        assert Directory(Config(ldap_url=url, ldap_base="DC=corp")).check()
        assert time.monotonic() - start < 5


@pytest.mark.parametrize("wrong", [{"ldap_url": "ldap://dc"}, {"ldap_base": ""}, {"ldap_filter": "(uid=kim)"}])
def test_settings_that_cannot_work_stop_the_server(wrong):
    with pytest.raises(ValueError):
        Directory(Config(**{"ldap_url": "ldaps://dc.corp.test", "ldap_base": "DC=corp"} | wrong))
