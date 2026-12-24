"""Company accounts: the passwords stay with the LDAP server or Active Directory in the building.

Synopsis asks the directory at every sign-in and keeps no password. A person is known by the
directory's own id, never by the login: a login can be given to somebody else later, and the
records of the one who left must not go with it.
"""

from __future__ import annotations

import logging
import re
import secrets
import socket
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .auth import end_sessions, hash_password
from .config import Config
from .db import Database, new_id, now
from .netguard import private_addresses

log = logging.getLogger("synopsis")
TIMEOUT = 10  # seconds, for each step
LOGIN = re.compile(r"[A-Za-z0-9._-]{2,40}")
_IDS = ("objectGUID", "entryUUID")  # Active Directory, everything else
_NAMES = ["sAMAccountName", "uid", "displayName", "cn"]
_ASKED = [*_IDS, *_NAMES, "userAccountControl", "accountExpires"]
_NEVER = (0, 2**63 - 1)  # in accountExpires, which counts 100 ns since 1601
_1601 = 11_644_473_600
_DISABLED = 2  # in userAccountControl
_BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")


class DirectoryError(RuntimeError):
    """The directory cannot be asked. The message is for people."""


@dataclass(frozen=True)
class Person:
    key: str  # attribute and value of the directory's id
    login: str
    name: str
    dn: str
    disabled: bool  # or past its last day


class Directory:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        url = urlsplit(cfg.ldap_url)
        if url.scheme != "ldaps" or not url.hostname:
            raise ValueError(
                "SYNOPSIS_LDAP_URL은 ldaps://이름이어야 합니다. 비밀번호가 암호화되지 않은 채 오가면 안 됩니다."
            )
        if not cfg.ldap_base or "{login}" not in cfg.ldap_filter:
            raise ValueError("SYNOPSIS_LDAP_BASE를 적고, SYNOPSIS_LDAP_FILTER에는 {login}을 넣어 주세요.")
        query = cfg.ldap_filter
        self._filter = query if query.startswith("(") else f"({query})"
        self._host, self._port = url.hostname, url.port or 636
        self.name = f"{self._host}:{self._port}"

    def _connect(self, user: str, password: str) -> Any:
        bonsai = _bonsai()
        private_addresses(self._host, self._port, always=True)
        self._shake_hands()
        client = bonsai.LDAPClient(f"ldaps://{self._host}:{self._port}")
        client.set_cert_policy("demand")
        client.set_raw_attributes([*_IDS, *_NAMES])  # else an id or a login that looks like a number becomes one
        if ca := self._cfg.ldap_ca or next((b for b in _BUNDLES if Path(b).exists()), ""):
            if not Path(ca).is_file():
                raise DirectoryError(f"회사 계정 서버의 인증서 파일이 없습니다: {ca}")
            client.set_ca_cert(ca)
        client.set_credentials("SIMPLE", user=user, password=password)
        return client.connect(timeout=TIMEOUT)

    def _shake_hands(self) -> None:
        """libldap waits forever for a server that accepts the connection and then says nothing. This does not.
        Nothing is sent here, and the certificate is checked afterwards, by libldap."""
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        with (
            socket.create_connection((self._host, self._port), TIMEOUT) as plain,
            context.wrap_socket(plain, server_hostname=self._host),
        ):
            pass

    def _find(self, query: str) -> list[Person]:
        bonsai, cfg = _bonsai(), self._cfg
        try:
            with self._connect(cfg.ldap_user, cfg.ldap_password) as con:
                rows = con.search(cfg.ldap_base, bonsai.LDAPSearchScope.SUB, query, _ASKED, timeout=TIMEOUT)
        except bonsai.AuthenticationError as e:
            raise DirectoryError("회사 계정 서버가 Synopsis의 조회 계정을 받아 주지 않습니다.") from e
        except bonsai.LDAPError as e:
            raise DirectoryError(f"회사 계정 서버에 물어볼 수 없습니다. ({e})") from e
        return [p for row in rows if (p := _person(row))]

    def find(self, login: str) -> Person | None:
        """The one person with this login, if they may use Synopsis."""
        found = self._find(self._filter.replace("{login}", _escaped(login.encode(), plain=True)))
        return found[0] if len(found) == 1 else None

    def still(self, key: str) -> bool:
        """Whether this person is still there, not disabled, and still let in by the filter."""
        attribute, _, value = key.partition(":")
        wanted = _escaped(bytes.fromhex(value)) if attribute == "objectGUID" else value
        found = self._find(f"(&{self._filter.replace('{login}', '*')}({attribute}={wanted}))")
        return len(found) == 1 and not found[0].disabled

    def sign_in(self, login: str, password: str) -> Person | None:
        """None when login and password do not belong together."""
        if not password or not LOGIN.fullmatch(login):  # many servers let an empty password through as a guest
            return None
        person = self.find(login)
        if not person or person.disabled:
            return None
        bonsai = _bonsai()
        try:
            self._connect(person.dn, password).close()
        except bonsai.AuthenticationError:
            return None
        except bonsai.LDAPError as e:
            raise DirectoryError(f"회사 계정 서버에 물어볼 수 없습니다. ({e})") from e
        return person

    def check(self) -> str | None:
        """What is wrong, for the administrator."""
        try:
            self.find("synopsis-check")
        except (DirectoryError, RuntimeError, OSError) as e:
            return str(e)
        return None


def make_directory(cfg: Config) -> Directory | None:
    return Directory(cfg) if cfg.ldap_url else None


def _bonsai() -> Any:
    try:
        import bonsai
    except ImportError as e:
        raise DirectoryError("회사 계정에 필요한 bonsai가 설치되지 않았습니다. `pip install synopsis[ldap]`") from e
    return bonsai


def _escaped(value: bytes, plain: bool = False) -> str:
    """As it must stand in a search filter. Without this, a login could rewrite the question."""
    return "".join(chr(b) if plain and chr(b).isalnum() and b < 128 else f"\\{b:02x}" for b in value)


def _person(row: Any) -> Person | None:
    def first(name: str) -> Any:
        return next(iter(row.get(name) or []), None)

    def text(name: str) -> str:
        return (first(name) or b"").decode(errors="replace")

    if len(first("objectGUID") or b"") == 16:
        key = f"objectGUID:{first('objectGUID').hex()}"
    elif text("entryUUID"):
        key = f"entryUUID:{text('entryUUID')}"
    else:
        log.error("The directory gives no lasting id (objectGUID or entryUUID) to the account that may look people up")
        return None
    login = text("sAMAccountName") or text("uid")
    name = " ".join((text("displayName") or text("cn") or login).split())[:60]
    ends = int(first("accountExpires") or 0)
    disabled = bool(int(first("userAccountControl") or 0) & _DISABLED)
    return Person(key, login, name, str(row.dn), disabled or (ends not in _NEVER and ends / 1e7 - _1601 < now()))


class Taken(RuntimeError):
    """An account of Synopsis itself already has this login."""


def admit(db: Database, person: Person, typed: str, unique: bool = True) -> tuple[dict[str, Any] | None, bool]:
    """The user for this person, and whether they are new here. No user when an administrator has shut them out.

    `unique`: two people never have the same login over there at the same time."""
    login = person.login if LOGIN.fullmatch(person.login) else typed
    nobody_knows = hash_password(secrets.token_hex(32))
    with db.write() as con:
        user = db.one("SELECT * FROM users WHERE directory = ?", person.key)
        other = db.one("SELECT * FROM users WHERE login = ? AND directory != ?", login, person.key)
        if other and not other["directory"]:
            raise Taken("같은 아이디를 쓰는 Synopsis 계정이 있습니다. 관리자에게 알려 주세요.")
        if other and not unique:  # so nobody has lost it: only what is shown here has to differ
            login = user["login"] if user else f"{login[:30]}~{secrets.token_hex(3)}"
        elif other:  # the login has gone to somebody else: the one before keeps the records, not the login
            old = f"{login[:30]}~{secrets.token_hex(3)}"
            con.execute("UPDATE users SET login = ? WHERE id = ?", (old, other["id"]))
            end_sessions(db, other["id"])
        if user:
            con.execute("UPDATE users SET login = ? WHERE id = ?", (login, user["id"]))
            return (user | {"login": login} if user["active"] else None), False
        user_id = new_id()
        con.execute(
            "INSERT INTO users (id, login, name, role, password, directory, created_at) VALUES (?,?,?,?,?,?,?)",
            (user_id, login, person.name, "member", nobody_knows, person.key, now()),
        )
        return db.one("SELECT * FROM users WHERE id = ?", user_id), True


def sign_out_gone(db: Database, directory: Directory) -> list[dict[str, Any]]:
    """End the sessions of people the directory no longer lets in. If it does not answer, nobody is signed out."""
    gone = []
    for user in db.all(
        "SELECT id, login, name, directory FROM users"
        " WHERE directory != '' AND EXISTS (SELECT 1 FROM sessions s WHERE s.user_id = users.id)"
    ):
        if not directory.still(user["directory"]):
            end_sessions(db, user["id"])
            gone.append(user)
    return gone
