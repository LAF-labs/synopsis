"""Company accounts through a sign-in server that answers from here instead of over TLS."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from synopsis import sso
from synopsis.config import Config
from synopsis.db import now
from synopsis.sso import Away, Sso, SsoError

ISSUER = "https://sso.corp.test/realms/corp"
SETTINGS = {"oidc_issuer": ISSUER, "oidc_client": "synopsis", "oidc_secret": "s3cret:%"}


class FakeServer(Sso):
    """Lets in whoever is in `people`. A code is the person's id, and a refresh token is good once."""

    def __init__(self, **settings):
        super().__init__(Config(**SETTINGS | settings))
        self.people = {
            "01": {"preferred_username": "kim", "family_name": "김", "given_name": "하나", "name": "하나 김"}
        }
        self.down, self.twist, self.refresh, self.nonce, self.count = False, {}, True, "", 0
        self.challenge = ""
        self.good = {}

    def _ask(self, method, url, **kwargs):
        if self.down:
            raise Away("sso.corp.test 응답 없음")
        if url.endswith("/openid-configuration"):
            return httpx.Response(200, json=self.about())
        form = kwargs["data"]
        who = self.good.pop(form.get("refresh_token"), None) or form.get("code")
        proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).decode()
        if who not in self.people or ("code" in form and proof.rstrip("=") != self.challenge):
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.count += 1
        said = {"iss": ISSUER, "aud": "synopsis", "exp": time.time() + 60, "sub": who, "nonce": self.nonce}
        body = base64.urlsafe_b64encode(json.dumps(said | self.people[who] | self.twist).encode()).decode()
        out = {"id_token": f"e30.{body.rstrip('=')}.sig"}
        if self.refresh:
            out["refresh_token"] = f"refresh-{self.count}"
            self.good[out["refresh_token"]] = who
        return httpx.Response(200, json=out)

    def about(self):
        ends = {"authorization_endpoint": "auth", "token_endpoint": "token", "end_session_endpoint": "logout"}
        return {"issuer": ISSUER} | {k: f"{ISSUER}/{v}" for k, v in ends.items()}


@pytest.fixture
def company(svc):
    svc.sso = svc.workers.sso = FakeServer()
    return svc.sso


def enter(app, company, who="01", **changed):
    """A browser that signs in over there and comes back."""
    client = TestClient(app, follow_redirects=False)
    asked = parse_qs(urlsplit(client.get("/api/company").headers["location"]).query)
    company.nonce, company.challenge = asked["nonce"][0], asked["code_challenge"][0]
    back = client.get("/api/company/back", params={"code": who, "state": asked["state"][0]} | changed)
    return client, back.headers["location"]


def user(client):
    return client.get("/api/start").json()["user"]


def test_coming_in_and_going_out(app, boss, company):
    kim, to = enter(app, company)
    assert to == "/?entered"
    me = user(kim)
    assert (me["login"], me["name"], me["role"], me["company"]) == ("kim", "김하나", "member", 1)
    assert "회사 계정으로 처음 로그인" in boss.get("/api/admin/audit").text
    out = urlsplit(kim.post("/api/logout").json()["next"])
    asked = parse_qs(out.query)
    assert out.path.endswith("/logout") and asked["id_token_hint"] and asked["client_id"] == ["synopsis"]
    assert user(kim) is None
    assert user(enter(app, company)[0])["id"] == me["id"]


def test_an_account_of_synopsis_signs_out_here_only(boss, company):
    assert boss.post("/api/logout").json()["next"] is None


def test_only_the_browser_that_asked_can_come_back(app, boss, company):
    assert enter(app, company, state="another")[1] == "/?refused=again"
    stranger = TestClient(app, follow_redirects=False)
    assert stranger.get("/api/company/back?code=01&state=x").headers["location"] == "/?refused=again"
    assert user(stranger) is None


@pytest.mark.parametrize(
    "twist", [{"iss": "https://other"}, {"aud": "wiki"}, {"exp": 1}, {"nonce": "old"}, {"sub": ""}, {"azp": "wiki"}]
)
def test_an_answer_meant_for_somebody_else_is_refused(app, boss, company, twist):
    company.twist = twist
    client, to = enter(app, company)
    assert to == "/?refused=away" and user(client) is None


def test_people_who_cannot_come_in_are_told_why(app, boss, company):
    assert enter(app, company, "99")[1] == "/?refused=again"
    assert enter(app, company, error="access_denied")[1] == "/?refused=no"
    company.people["02"] = {"preferred_username": "boss"}  # an administrator of Synopsis itself
    assert enter(app, company, "02")[1] == "/?refused=taken"
    kim, _ = enter(app, company)
    boss.patch(f"/api/admin/users/{user(kim)['id']}", json={"active": False})
    assert enter(app, company)[1] == "/?refused=closed"
    company._known, company.down = None, True  # just started, and it has never answered
    away = TestClient(app, follow_redirects=False).get("/api/company")
    assert away.headers["location"] == "/?refused=away"


def test_people_who_leave_are_signed_out(svc, app, boss, company):
    company.people["02"] = {"preferred_username": "lee@corp.test"}
    kim, lee = enter(app, company)[0], enter(app, company, "02")[0]
    svc.workers.sweep()
    company.down = True
    svc.workers.sweep()  # no answer: nobody is signed out
    assert user(kim) and user(lee)
    company.down = False
    del company.people["01"]
    svc.workers.sweep()
    assert user(kim) is None
    assert user(lee)["login"] == "lee@corp.test" and user(boss)


def test_one_strange_answer_does_not_hide_who_has_left(svc, app, boss, company, monkeypatch):
    company.people["02"] = {"preferred_username": "lee"}
    kim, lee = enter(app, company)[0], enter(app, company, "02")[0]
    company.twist = {"exp": 1}  # the clocks differ: no reason to sign anyone out
    svc.workers.sweep()
    assert user(kim) and user(lee)
    company.twist = {}
    del company.people["02"]
    ask, still = company.still, []

    def strange(kept, key):
        still.append(key)
        if key.endswith("#01"):
            raise SsoError("500")
        return ask(kept, key)

    monkeypatch.setattr(company, "still", strange)
    svc.workers.sweep()
    assert len(still) == 2 and user(kim) and user(lee) is None
    assert "회사 로그인 서버에서 로그인이 끝남" in boss.get("/api/admin/audit").text


def test_signing_out_works_while_the_server_is_away(app, boss, company):
    kim, _ = enter(app, company)
    company._known, company.down = (0, company._known[1]), True
    assert kim.post("/api/logout").json()["next"]
    company.down = False
    kim, _ = enter(app, company)
    company._known, company.down = None, True
    assert kim.post("/api/logout").json() == {"ok": True, "next": None, "still_in": True}


@pytest.mark.parametrize("refresh", [True, False])
def test_a_day_later_everyone_signs_in_again(svc, app, boss, company, refresh):
    company.refresh = refresh
    kim, _ = enter(app, company)
    svc.workers.sweep()
    assert user(kim)
    svc.db.run("UPDATE sessions SET created_at = ?", now() - 11 * 3600)
    svc.workers.sweep()
    assert user(kim) is None and user(boss)


def test_nobody_is_signed_out_while_recording(svc, app, boss, company):
    kim, _ = enter(app, company)
    kim.post("/api/records", json={"template_id": "meeting", "consent": {"told": True}})
    svc.db.run("UPDATE records SET status = 'recording'")
    svc.db.run("UPDATE sessions SET created_at = ?", now() - 11 * 3600)
    del company.people["01"]
    svc.workers.sign_out_gone()
    svc.db.run("UPDATE records SET status = 'paused'")  # the connection dropped for a moment
    svc.workers.sign_out_gone()
    assert user(kim)
    svc.db.run("UPDATE records SET status = 'ready'")
    svc.workers.sign_out_gone()
    assert user(kim) is None


def test_a_recording_that_never_ends_is_no_way_to_stay(svc, app, boss, company, monkeypatch):
    kim, _ = enter(app, company)
    kim.post("/api/records", json={"template_id": "meeting", "consent": {"told": True}})
    svc.db.run("UPDATE records SET status = 'recording'")
    del company.people["01"]
    svc.workers.sign_out_gone()
    assert user(kim)
    monkeypatch.setattr(sso, "GRACE", 0)
    svc.workers.sign_out_gone()
    assert user(kim) is None


def test_a_login_given_to_somebody_else(svc, app, boss, company):
    old, _ = enter(app, company)
    company.people = {"02": company.people["01"]}
    new, _ = enter(app, company, "02")
    assert user(new)["login"] == "kim" and user(old) is None


def test_two_people_shown_with_the_same_login(svc, app, boss, company):
    company.people = {k: {"email": "ward3@corp.test"} for k in ("01", "02")}
    one, two = enter(app, company)[0], enter(app, company, "02")[0]
    assert user(one)["login"] == "ward3@corp.test" and user(two)["login"].startswith("ward3@corp.test~")
    again = enter(app, company, "02")[0]
    assert user(again) == user(two) and user(one)


def test_signing_out_after_the_session_has_ended(svc, app, boss, company):
    kim, _ = enter(app, company)
    svc.db.run("DELETE FROM sessions")
    assert urlsplit(kim.post("/api/logout?company=1").json()["next"]).path.endswith("/logout")
    assert kim.post("/api/logout").json()["next"] is None  # it was an account of Synopsis


def test_errors_from_anywhere_do_not_fill_the_access_log(app, boss, company):
    for _ in range(12):
        enter(app, company, error="made up")
    rows = boss.get("/api/admin/audit", params={"action": "login_failed"}).json()["rows"]
    assert len(rows) == 5 and "made up" not in str(rows)


def test_turning_it_off_signs_everyone_out(svc, app, boss, company):
    kim, _ = enter(app, company)
    svc.sso = svc.workers.sso = None
    svc.workers.sweep()
    assert user(kim) is None and user(boss)
    assert boss.get("/api/company").status_code == 404


def test_the_password_form_still_opens_accounts_of_synopsis_only(app, boss, company):
    enter(app, company)
    client = TestClient(app)
    assert client.post("/api/login", json={"login": "boss", "password": PASSWORD}).status_code == 200
    assert client.post("/api/login", json={"login": "kim", "password": PASSWORD}).status_code == 401


@pytest.mark.parametrize(
    "wrong",
    [
        {"oidc_issuer": "http://sso.corp.test"},
        {"oidc_client": ""},
        {"oidc_secret": ""},
        {"ldap_url": "ldaps://dc"},
    ],
)
def test_settings_that_cannot_work_stop_the_server(wrong):
    with pytest.raises(ValueError):
        Sso(Config(**SETTINGS | wrong))


def test_a_missing_certificate_is_told_to_the_administrator():
    assert "/nowhere" in Sso(Config(**SETTINGS | {"oidc_ca": "/nowhere"})).check()


def test_a_public_sign_in_server_is_never_asked():
    problem = Sso(Config(**SETTINGS | {"oidc_issuer": "https://8.8.8.8"}, allow_public_models=True)).check()
    assert "외부 주소" in problem
