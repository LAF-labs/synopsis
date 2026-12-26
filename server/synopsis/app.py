"""Puts the pieces together."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from . import __version__, papers
from .api import folders, library, live, people, programs, records
from .api.deps import Services, same_origin
from .auth import Brake
from .config import Config, config
from .db import Database
from .directory import Directory
from .records import NEW, PAUSED, READY, RECORDING, REOPENING, NotFound, Store
from .speech.asr import Desk
from .sso import Sso
from .vault import Vault
from .work import Workers
from .writer.llm import Writer, WriterError

log = logging.getLogger("synopsis")

# The page may only talk to the server it came from. Nothing is loaded from the internet.
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:;"
        " worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self';"
        " frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self), display-capture=(self), camera=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def build_services(cfg: Config) -> Services:
    cfg.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    vault = Vault.open(cfg.key_file)
    db = Database(cfg.data_dir / "synopsis.db", vault.database_key())
    store = Store(cfg, db, vault)
    desk, writer = Desk(cfg), Writer(cfg)
    directory = Directory(cfg) if cfg.ldap_url else None
    sso = Sso(cfg) if cfg.oidc_issuer else None
    return Services(cfg, db, store, desk, writer, Workers(store, desk, writer, directory, sso), Brake(), directory, sso)


def create_app(services: Services | None = None) -> FastAPI:
    svc = services or build_services(config())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Recordings cut off by a restart can be continued. Records that never got any sound are dropped.
        svc.db.run("UPDATE records SET status = ? WHERE status = ?", PAUSED, RECORDING)
        svc.db.run("UPDATE records SET status = ?, step = '' WHERE step = ?", READY, REOPENING)
        for r in svc.db.all("SELECT id FROM records WHERE status = ?", NEW):
            svc.store.destroy(r["id"])
        if not papers.can_shut_in():
            log.warning("This kernel has no Landlock: papers are read by a process that could open other files.")
        svc.workers.start()
        yield
        svc.workers.stop()
        app.state.live.close_all()

    app = FastAPI(
        title="Synopsis", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.services = svc
    app.state.live = live.Hub(svc)

    @app.middleware("http")
    async def guard(request: Request, call_next) -> Response:
        if request.method not in ("GET", "HEAD") and not same_origin(request):
            return JSONResponse({"detail": "다른 사이트에서 온 요청입니다."}, 403)
        response = await call_next(request)
        for name, value in HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(NotFound)
    async def not_found(*_: object) -> JSONResponse:
        return JSONResponse({"detail": "없는 기록이거나 볼 권한이 없습니다."}, 404)

    @app.exception_handler(PermissionError)
    async def forbidden(_: Request, e: PermissionError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 403)

    @app.exception_handler(WriterError)
    async def no_writer(_: Request, e: WriterError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 503)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        # The default answer repeats what was sent, passwords included.
        fields = sorted({str(x["loc"][-1]) for x in e.errors()})
        return JSONResponse({"detail": "입력한 내용을 확인해 주세요.", "fields": fields}, 422)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    for router in (people.router, records.router, folders.router, library.router, live.router, programs.router):
        app.include_router(router, prefix="/api")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> Response:
        if path.startswith("api/"):
            raise HTTPException(404, "없는 주소입니다.")
        root = svc.cfg.web_dir
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            forever = path.startswith("assets/")
            cache = "public, max-age=31536000, immutable" if forever else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        if not (root / "index.html").exists():
            raise HTTPException(503, "화면 파일이 없습니다. web 폴더에서 `npm run build`를 실행하세요.")
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
