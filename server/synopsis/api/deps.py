"""What every route needs: the shared services, the signed-in user and the access log."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from starlette.requests import HTTPConnection

from .. import audit, auth
from ..config import Config
from ..db import Database
from ..directory import Directory
from ..records import Store
from ..speech.asr import Desk
from ..sso import Sso
from ..work import Workers
from ..writer.llm import Writer


@dataclass
class Services:
    cfg: Config
    db: Database
    store: Store
    desk: Desk
    writer: Writer
    workers: Workers
    brake: auth.Brake
    directory: Directory | None = None
    sso: Sso | None = None


def services(connection: HTTPConnection) -> Services:
    return connection.app.state.services


Svc = Annotated[Services, Depends(services)]
User = dict[str, Any]


def same_origin(connection: HTTPConnection) -> bool:
    """Browsers send Origin with every write and every WebSocket. Other sites must not get through."""
    origin = connection.headers.get("origin")
    return origin is None or origin.split("://", 1)[-1] == connection.headers.get("host")


def signed_in(connection: HTTPConnection, svc: Svc) -> User:
    """Signed in, but maybe still with the password an administrator set."""
    user = auth.session_user(svc.db, connection.cookies.get(auth.COOKIE), svc.cfg.session_hours)
    if not user:
        raise HTTPException(401, "로그인이 필요합니다.")
    return user


def current_user(user: Annotated[User, Depends(signed_in)]) -> User:
    if user["must_change"]:
        raise HTTPException(403, "먼저 비밀번호를 바꿔 주세요.")
    return user


def admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user["role"] != "admin":
        raise HTTPException(403, "관리자만 할 수 있습니다.")
    return user


SignedIn = Annotated[User, Depends(signed_in)]
Me = Annotated[User, Depends(current_user)]
Admin = Annotated[User, Depends(admin)]


class Trail:
    """Writes to the access log on behalf of the current request."""

    def __init__(self, request: Request, svc: Svc):
        self._db, self._ip = svc.db, request.client.host if request.client else ""

    def __call__(self, user: User | None, action: str, record_id: str | None = None, detail: str = "") -> None:
        audit.log(self._db, user, action, record_id, detail, self._ip)


Log = Annotated[Trail, Depends(Trail)]
