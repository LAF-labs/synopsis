"""Signing in, the people who use the place, and administration."""

from __future__ import annotations

import logging
import shutil
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints

from .. import __version__, audit, auth, directory
from ..db import now
from .deps import Admin, Log, Me, SignedIn, Svc

router = APIRouter()
FAILS_AFTER = 1.0  # seconds
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Login = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{2,40}$")]
Password = Annotated[str, StringConstraints(max_length=200)]


class Setup(BaseModel):
    login: Login
    name: Short
    password: Password
    place: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class SignIn(BaseModel):
    login: str
    password: Password


class NewPassword(BaseModel):
    current: Password
    new: Password


class NewUser(BaseModel):
    login: Login
    name: Short
    password: Password
    role: Literal["admin", "member"] = "member"


class UserChange(BaseModel):
    name: Short | None = None
    role: Literal["admin", "member"] | None = None
    active: bool | None = None
    password: Password | None = None


class SettingsChange(BaseModel):
    trash_days: Literal[1, 7, 14, 30] | None = None
    audio_days: Literal[0, 1, 7, 30, 90, 365] | None = None
    record_days: Literal[0, 30, 90, 365, 1095, 1825, 3650] | None = None
    consent_required: bool | None = None
    place: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None


def _checked(password: str, login: str) -> str:
    if problem := auth.password_problem(password, login):
        raise HTTPException(422, problem)
    return password


def _cookie(response: Response, svc: Svc, token: str) -> None:
    response.set_cookie(
        auth.COOKIE, token, httponly=True, samesite="strict", secure=not svc.cfg.insecure_http, path="/"
    )


def _is_new(svc: Svc) -> bool:
    return not svc.db.value("SELECT 1 FROM users LIMIT 1")


@router.get("/start")
def start(request: Request, svc: Svc) -> dict:
    """What the page needs before anything else: is it set up, and who is here."""
    user = auth.session_user(svc.db, request.cookies.get(auth.COOKIE), svc.cfg.session_hours)
    settings = svc.store.settings()
    out = {"setup": _is_new(svc), "user": user, "place": settings["place"], "version": __version__}
    out["company"] = svc.directory is not None
    if user:
        out["settings"] = settings
    return out


@router.post("/setup")
def setup(body: Setup, response: Response, svc: Svc, log: Log) -> dict:
    """The first person to open a new installation becomes its administrator."""
    _checked(body.password, body.login)
    with svc.db.write():
        if not _is_new(svc):
            raise HTTPException(409, "이미 설정이 끝났습니다.")
        user_id = auth.create_user(svc.db, body.login, body.name, body.password, "admin", False)
        svc.store.save_settings({"place": body.place})
    log({"id": user_id, "name": body.name}, "user_new", detail=f"첫 관리자 {body.login}")
    _cookie(response, svc, auth.start_session(svc.db, user_id))
    return {"ok": True}


def _company_user(svc: Svc, log: Log, login: str, password: str) -> dict | None:
    try:
        person = svc.directory.sign_in(login, password)
        user, new = directory.admit(svc.db, person, login) if person else (None, False)
    except directory.Taken as e:
        raise HTTPException(409, str(e)) from e
    except (RuntimeError, OSError) as e:
        logging.getLogger("synopsis").error("Company sign-in failed: %s", e)
        raise HTTPException(
            503, "회사 계정 서버에 연결할 수 없습니다. 잠시 뒤에 다시 해 보고, 계속되면 관리자에게 알려 주세요."
        ) from e
    if new:
        log(user, "user_new", detail=f"회사 계정으로 처음 로그인 ({user['login']})")
    return user


@router.post("/login")
def login(body: SignIn, request: Request, response: Response, svc: Svc, log: Log) -> dict:
    began, name = time.monotonic(), body.login.strip()
    keys = (f"login:{name.lower()[:40]}", f"ip:{request.client.host if request.client else ''}")
    if wait := svc.brake.wait(*keys):
        raise HTTPException(429, f"비밀번호를 여러 번 틀렸습니다. {wait}초 뒤에 다시 해 주세요.")
    user = auth.sign_in(svc.db, name, body.password)
    # An account of Synopsis itself is never handed to a company account with the same login.
    if not user and svc.directory and not svc.db.value("SELECT 1 FROM users WHERE login = ? AND directory = ''", name):
        user = _company_user(svc, log, name, body.password)
    if not user:
        svc.brake.failed(*keys)
        log(None, "login_failed", detail=name[:40])
        if svc.directory:  # how long it took would tell which logins exist, and where
            time.sleep(max(0.0, FAILS_AFTER - (time.monotonic() - began)))
        raise HTTPException(401, "아이디나 비밀번호가 맞지 않습니다.")
    svc.brake.passed(*keys)
    log(user, "login")
    _cookie(response, svc, auth.start_session(svc.db, user["id"]))
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response, user: SignedIn, svc: Svc, log: Log) -> dict:
    auth.end_session(svc.db, request.cookies[auth.COOKIE])
    log(user, "logout")
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.post("/password")
def password(body: NewPassword, request: Request, user: SignedIn, svc: Svc, log: Log) -> dict:
    if user["company"]:
        raise HTTPException(409, "회사 계정의 비밀번호는 여기서 바꿀 수 없습니다.")
    if not auth.sign_in(svc.db, user["login"], body.current):
        raise HTTPException(422, "지금 비밀번호가 맞지 않습니다.")
    if body.new == body.current:
        raise HTTPException(422, "지금과 다른 비밀번호를 쓰세요.")
    _checked(body.new, user["login"])
    svc.db.run("UPDATE users SET password = ?, must_change = 0 WHERE id = ?", auth.hash_password(body.new), user["id"])
    auth.end_sessions(svc.db, user["id"], keep=request.cookies[auth.COOKIE])
    log(user, "password")
    return {"ok": True}


@router.get("/people")
def people(user: Me, svc: Svc) -> list[dict]:
    """Colleagues to share with."""
    return svc.db.all("SELECT id, name, login FROM users WHERE active = 1 AND id != ? ORDER BY name", user["id"])


# ---- administration


@router.get("/admin/users")
def users(_: Admin, svc: Svc) -> list[dict]:
    return svc.db.all(
        "SELECT u.id, u.login, u.name, u.role, u.active, u.must_change, u.directory != '' AS company, u.created_at,"
        " (SELECT count(*) FROM records r WHERE r.owner_id = u.id AND r.deleted_at IS NULL) AS records,"
        " (SELECT max(at) FROM audit a WHERE a.user_id = u.id AND a.action = 'login') AS last_login"
        " FROM users u ORDER BY u.active DESC, u.name"
    )


@router.post("/admin/users")
def add_user(body: NewUser, me: Admin, svc: Svc, log: Log) -> dict:
    _checked(body.password, body.login)
    if svc.db.value("SELECT 1 FROM users WHERE login = ?", body.login):
        raise HTTPException(409, "이미 쓰고 있는 아이디입니다.")
    user_id = auth.create_user(svc.db, body.login, body.name, body.password, body.role, True)
    log(me, "user_new", detail=f"{body.name} ({body.login}, {body.role})")
    return {"id": user_id}


@router.patch("/admin/users/{user_id}")
def change_user(user_id: str, body: UserChange, me: Admin, svc: Svc, log: Log) -> dict:
    user = svc.db.one("SELECT * FROM users WHERE id = ?", user_id)
    if not user:
        raise HTTPException(404, "없는 사용자입니다.")
    changes = body.model_dump(exclude_none=True)
    demoted = changes.get("role", "admin") != "admin" or changes.get("active") is False
    if user_id == me["id"] and demoted:
        raise HTTPException(422, "자기 자신의 관리자 권한은 뺄 수 없습니다. 다른 관리자에게 부탁하세요.")
    if "password" in changes:
        if user["directory"]:
            raise HTTPException(409, "회사 계정의 비밀번호는 회사 계정 서버에서 바꿉니다.")
        changes["password"] = auth.hash_password(_checked(changes["password"], user["login"]))
        changes["must_change"] = int(user_id != me["id"])
    if changes:
        names = ", ".join(f"{k} = ?" for k in changes)
        svc.db.run(f"UPDATE users SET {names} WHERE id = ?", *changes.values(), user_id)
        if "password" in changes or changes.get("active") is False:
            auth.end_sessions(svc.db, user_id)
        shown = ", ".join(
            "비밀번호 초기화" if k == "password" else f"{k}={v}" for k, v in body.model_dump(exclude_none=True).items()
        )
        log(me, "user_edit", detail=f"{user['name']} ({user['login']}): {shown}")
    return {"ok": True}


@router.patch("/admin/settings")
def change_settings(body: SettingsChange, me: Admin, svc: Svc, log: Log) -> dict:
    changes = body.model_dump(exclude_none=True)
    svc.store.save_settings(changes)
    log(me, "settings", detail=", ".join(f"{k}={v}" for k, v in changes.items()))
    return svc.store.settings()


@router.get("/admin/audit")
def audit_log(_: Admin, svc: Svc, before: int = 0, action: str = "", person: str = "") -> dict:
    """Shows that a record was opened, but not its title: administrators cannot read records."""
    where, args = "1 = 1", []
    for column, value in (("action", action), ("user_id", person)):
        if value:
            where += f" AND {column} = ?"
            args.append(value)
    if before:
        where += " AND id < ?"
        args.append(before)
    rows = svc.db.all(
        f"SELECT id, at, user_name, action, record_id, detail, ip FROM audit WHERE {where} ORDER BY id DESC LIMIT 100",
        *args,
    )
    return {"rows": [r | {"label": audit.ACTIONS[r["action"]]} for r in rows], "actions": audit.ACTIONS}


@router.get("/admin/audit/check")
def audit_check(_: Admin, svc: Svc) -> dict:
    return {"broken_at": audit.verify(svc.db), "rows": svc.db.value("SELECT count(*) FROM audit")}


@router.get("/admin/system")
def system(_: Admin, svc: Svc) -> dict:
    """Is everything that a recording needs in working order?"""
    disk = shutil.disk_usage(svc.cfg.data_dir)
    folder = svc.cfg.data_dir / "audio"
    used = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) if folder.exists() else 0
    from ..speech.diarize import make_diarizer

    def probe(what) -> dict:
        try:
            return {"name": what().name, "error": None}
        except Exception as e:
            return {"name": "", "error": str(e)}

    return {
        "speech": probe(lambda: svc.desk.engine),
        "second": None if svc.cfg.second == "off" else probe(lambda: svc.desk.second),
        "speakers": probe(lambda: make_diarizer(svc.cfg)),
        "writer": {"name": f"{svc.cfg.llm_model} ({svc.cfg.llm_url})", "error": svc.writer.ready()},
        "directory": svc.directory and {"name": svc.directory.name, "error": svc.directory.check()},
        "queue": svc.db.value("SELECT count(*) FROM jobs WHERE tries >= 0"),
        "disk": {"free": disk.free, "total": disk.total, "audio": used},
        "records": svc.db.value("SELECT count(*) FROM records"),
        "version": __version__,
        "time": now(),
    }
