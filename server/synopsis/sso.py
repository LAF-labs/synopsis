"""Company accounts through a sign-in server in the building (OpenID Connect): Keycloak, AD FS and the like.

The browser goes to that server and comes back with a code, so Synopsis never sees a password. The
code is exchanged over a checked TLS connection to a private address. What comes back that way needs
no signature check of its own (OpenID Connect Core 3.1.3.7), only that it was meant for us.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import ssl
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx

from .config import Config
from .db import Database, dumps
from .directory import Person
from .netguard import private_addresses

log = logging.getLogger("synopsis")
TIMEOUT = 10  # seconds
KNOWN_FOR = 3600  # seconds until the server is asked for its addresses again
GRACE = 4 * 3600  # seconds to finish a recording
SLACK = 60  # seconds that two clocks may differ
HANGUL = re.compile("[가-힣]+")
KIND = "oidc:"  # how the lasting ids of these people start


class SsoError(RuntimeError):
    """The sign-in server cannot be asked, or its answer makes no sense."""


class Away(SsoError):
    """The sign-in server does not answer at all."""


class Refused(SsoError):
    """The sign-in server says no to this person, or to this code."""


@dataclass(frozen=True)
class Pass:
    """What a session keeps, to ask later whether the person may still come in, and to sign out over there."""

    refresh: str
    id_token: str
    refused: float = 0  # when the server first said no, while a recording was going on

    def __str__(self) -> str:
        return dumps(asdict(self))

    @classmethod
    def read(cls, kept: str) -> Pass:
        return cls(**json.loads(kept)) if kept else cls("", "")


def new_secret() -> str:
    """Stays in the browser that began to sign in. Everything else about that attempt follows from it."""
    return secrets.token_urlsafe(32)


def derived(secret: str, use: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(f"{use}:{secret}".encode()).digest()).rstrip(b"=").decode()


class Sso:
    def __init__(self, cfg: Config):
        url = urlsplit(cfg.oidc_issuer)
        if url.scheme != "https" or not url.hostname:
            raise ValueError("SYNOPSIS_OIDC_ISSUER는 https://로 시작하는 주소여야 합니다.")
        if not cfg.oidc_client or not cfg.oidc_secret:
            raise ValueError("SYNOPSIS_OIDC_CLIENT와 SYNOPSIS_OIDC_SECRET을 적어 주세요.")
        if cfg.ldap_url:
            raise ValueError("SYNOPSIS_LDAP_URL과 SYNOPSIS_OIDC_ISSUER 가운데 하나만 적어 주세요.")
        self._cfg, self._issuer = cfg, cfg.oidc_issuer
        self._scopes = " ".join(dict.fromkeys(["openid", *cfg.oidc_scopes.split()]))
        self._known: tuple[float, dict[str, Any]] | None = None  # good until
        self._lines = threading.BoundedSemaphore(8)
        self.name = url.netloc

    # ---- talking to the server

    def _ask(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise SsoError(f"통합 로그인 서버가 https가 아닌 주소를 알려 줍니다: {url[:200]}")
        if self._cfg.oidc_ca and not Path(self._cfg.oidc_ca).is_file():
            raise SsoError(f"통합 로그인 서버의 인증서 파일이 없습니다: {self._cfg.oidc_ca}")
        # A server that hangs must not hold every thread: recordings need them
        if not self._lines.acquire(timeout=1):
            raise Away("통합 로그인 서버가 느려 더 묻지 않습니다.")
        try:
            private_addresses(parts.hostname, parts.port or 443, always=True)
            trust = ssl.create_default_context(cafile=self._cfg.oidc_ca or None)
            # Not through a proxy named in the environment: the secret would pass it
            with httpx.Client(verify=trust, timeout=TIMEOUT, trust_env=False) as client:
                return client.request(method, url, **kwargs)
        except (httpx.HTTPError, httpx.InvalidURL, OSError, RuntimeError, ValueError) as e:
            raise Away(f"통합 로그인 서버에 물어볼 수 없습니다. ({e})") from e
        finally:
            self._lines.release()

    def _server(self) -> dict[str, Any]:
        """The server's own account of where to go for what. An old one is better than none."""
        known = self._known
        if known and time.monotonic() < known[0]:
            return known[1]
        try:
            found = self._look()
        except SsoError:
            if not known:
                raise
            found = known[1]
            self._known = (time.monotonic() + TIMEOUT, found)
        return found

    def _look(self) -> dict[str, Any]:
        r = self._ask("GET", f"{self._issuer.rstrip('/')}/.well-known/openid-configuration")
        found = _json(r)
        if r.status_code != 200 or not all(
            isinstance(found.get(k), str) for k in ("issuer", "authorization_endpoint", "token_endpoint")
        ):
            raise SsoError(
                f"통합 로그인 서버의 설정을 읽을 수 없습니다. SYNOPSIS_OIDC_ISSUER를 확인하세요. ({r.status_code})"
            )
        if found["issuer"] != self._issuer:
            raise SsoError(f"SYNOPSIS_OIDC_ISSUER를 서버가 말하는 대로 적어 주세요: {found['issuer'][:200]}")
        if urlsplit(found["authorization_endpoint"]).scheme != "https":
            raise SsoError("통합 로그인 서버가 https가 아닌 로그인 화면을 알려 줍니다.")
        self._known = (time.monotonic() + KNOWN_FOR, found)
        return found

    def _tokens(self, **form: str) -> dict[str, Any]:
        server, cfg = self._server(), self._cfg
        ways = server.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in ways:
            who: dict[str, Any] = {"auth": (quote(cfg.oidc_client, safe=""), quote(cfg.oidc_secret, safe=""))}
        else:
            who, form = {}, form | {"client_id": cfg.oidc_client, "client_secret": cfg.oidc_secret}
        r = self._ask("POST", server["token_endpoint"], data=form, **who)
        found = _json(r)
        if r.status_code == 200:
            return found
        if found.get("error") == "invalid_grant":
            raise Refused("통합 로그인 서버가 받아 주지 않습니다.")
        raise SsoError(f"통합 로그인 서버가 요청을 거절했습니다. ({r.status_code} {str(found.get('error'))[:60]})")

    # ---- what the rest of Synopsis asks for

    def way_in(self, secret: str, back: str, afresh: bool = False) -> str:
        """Where the browser goes to sign in. `afresh`: as somebody else, maybe."""
        asked = {
            "response_type": "code",
            "client_id": self._cfg.oidc_client,
            "redirect_uri": back,
            "scope": self._scopes,
            "state": derived(secret, "state"),
            "nonce": derived(secret, "nonce"),
            "code_challenge": _challenge(secret),
            "code_challenge_method": "S256",
        }
        if afresh:
            asked["prompt"] = "login"
        return _with(self._server()["authorization_endpoint"], asked)

    def way_out(self, kept: str, back: str) -> str | None:
        """Where the browser goes to sign out over there too. Otherwise the next person at this computer
        could come back in without a password."""
        try:
            end = self._server().get("end_session_endpoint")
        except SsoError:
            return None
        if not isinstance(end, str) or urlsplit(end).scheme != "https":
            return None
        asked = {"client_id": self._cfg.oidc_client, "post_logout_redirect_uri": back}
        if token := Pass.read(kept).id_token:
            asked["id_token_hint"] = token
        return _with(end, asked)

    def sign_in(self, code: str, secret: str, back: str) -> tuple[Person, Pass]:
        got = self._tokens(
            grant_type="authorization_code", code=code, redirect_uri=back, code_verifier=derived(secret, "verifier")
        )
        said = self._read(got.get("id_token"))
        if said.get("nonce") != derived(secret, "nonce"):
            raise SsoError("통합 로그인 서버의 답이 이 로그인의 것이 아닙니다.")

        def text(name: str) -> str:
            value = said.get(name)
            return " ".join(value.split())[:60] if isinstance(value, str) else ""

        unique = text("preferred_username")
        login = unique or text("upn") or text("email") or said["sub"][:60]
        family, given = text("family_name"), text("given_name")
        # Many servers put the family name last, whatever the language
        korean = HANGUL.fullmatch(family) and HANGUL.fullmatch(given)
        name = family + given if korean else text("name") or f"{given} {family}".strip() or login
        person = Person(f"{KIND}{self._issuer}#{said['sub']}", login, name, "", False, bool(unique))
        return person, Pass(_str(got.get("refresh_token")), got["id_token"])

    def still(self, kept: Pass, key: str) -> Pass:
        """Asks whether the person may still come in, and returns what to keep now. Raises Refused if not."""
        got = self._tokens(grant_type="refresh_token", refresh_token=kept.refresh)
        token = got.get("id_token")
        try:
            same = not token or f"{KIND}{self._issuer}#{self._read(token)['sub']}" == key
        except SsoError:
            log.warning("The sign-in server lets a person stay, but its ID token could not be read")
            token, same = None, True
        if not same:
            raise Refused("이 사람의 답이 아닙니다.")
        return Pass(_str(got.get("refresh_token")) or kept.refresh, token or kept.id_token)

    def _read(self, token: Any) -> dict[str, Any]:
        """What an ID token says, if it is from this server, for us, and still good."""
        try:
            body = token.split(".")[1]
            said = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            to = said["aud"] if isinstance(said["aud"], list) else [said["aud"]]
            fine = (
                said["iss"] == self._issuer
                and self._cfg.oidc_client in to
                and said.get("azp", self._cfg.oidc_client) == self._cfg.oidc_client
                and said["exp"] > time.time() - SLACK
                and isinstance(said["sub"], str)
                and 0 < len(said["sub"]) <= 255
            )
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
            raise SsoError("통합 로그인 서버의 답을 읽을 수 없습니다.") from e
        if not fine:
            raise SsoError(
                "통합 로그인 서버의 답이 Synopsis에게 온 것이 아니거나 때가 지났습니다. 두 서버의 시계도 확인하세요."
            )
        return said

    def check(self) -> str | None:
        """What is wrong, for the administrator."""
        try:
            self._look()
        except SsoError as e:
            return str(e)
        return None


def make_sso(cfg: Config) -> Sso | None:
    return Sso(cfg) if cfg.oidc_issuer else None


def _challenge(secret: str) -> str:
    digest = hashlib.sha256(derived(secret, "verifier").encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _with(url: str, asked: dict[str, str]) -> str:
    return f"{url}{'&' if '?' in url else '?'}{urlencode(asked)}"


def _json(r: httpx.Response) -> dict[str, Any]:
    try:
        found = r.json()
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def sign_out_refused(db: Database, sso: Sso, hours: float) -> list[dict[str, Any]]:
    """End the sessions of people the server no longer lets in. If it does not answer, nobody is signed out.

    All of these sessions end `hours` after they began, used or not: some servers go on giving tokens to a
    person who may no longer come in, and some give nothing to ask with. Whoever is recording may finish first,
    within GRACE."""
    gone, answers, at = [], True, time.time()
    for row in db.all(
        "SELECT s.token, s.pass, s.created_at, u.id, u.login, u.name, u.directory, EXISTS (SELECT 1 FROM records r"
        " WHERE r.owner_id = u.id AND (r.status = 'recording' OR r.status = 'paused' AND r.updated_at > ?)) AS busy"
        " FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.directory LIKE ?",
        at - 600,  # the connection may only have dropped for a moment
        f"{KIND}%",
    ):
        kept, over = Pass.read(row["pass"]), row["created_at"] + hours * 3600
        if kept.refresh and answers and at < over:
            try:
                kept = sso.still(kept, row["directory"])
            except Refused:
                kept = replace(kept, refused=kept.refused or at)
            except Away as e:
                log.error("Could not ask who has left the company: %s", e)
                answers = False
            except SsoError as e:  # this one answer: the others are still asked about
                log.error("Could not ask whether %s may still come in: %s", row["login"], e)
            db.run("UPDATE sessions SET pass = ? WHERE token = ?", str(kept), row["token"])
        ends = min(kept.refused or over, over)
        if at >= ends + (GRACE if row["busy"] else 0):
            db.run("DELETE FROM sessions WHERE token = ?", row["token"])
            gone.append(row)
    return gone
