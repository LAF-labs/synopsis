"""The `synopsis` command."""

from __future__ import annotations

import argparse
import contextlib
import getpass
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from . import __version__, audit, auth
from .config import config
from .speech.models import MODELS, Model


def serve(args: argparse.Namespace) -> None:
    import uvicorn

    from .app import create_app

    uvicorn.run(
        create_app(),
        host=args.host,
        port=args.port,
        ssl_certfile=args.cert,
        ssl_keyfile=args.key,
        access_log=False,
        server_header=False,
        ws_max_size=2**21,
        proxy_headers=bool(args.proxy),
        forwarded_allow_ips=args.proxy or "",
    )


def models(args: argparse.Namespace) -> None:
    """The only command that uses the internet. Run it once, or copy the models folder by hand."""
    folder = config().models_dir
    folder.mkdir(parents=True, exist_ok=True)
    for key in args.names or MODELS:
        model = MODELS[key]
        if (folder / model.path).exists():
            print(f"있음    {model.about} ({model.license})")
            continue
        print(f"받는 중 {model.about} ({model.license})", flush=True)
        try:
            _fetch(folder, model)
        except (OSError, EOFError, tarfile.TarError) as e:  # URLError is an OSError
            sys.exit(f"다 받지 못했습니다. 다시 실행하면 이 모델부터 받습니다. ({e})")


def _fetch(folder: Path, model: Model) -> None:
    """Nothing takes its place under the models folder before all of it is there: a cut-off file looks finished."""
    top = Path(model.path).parts[0]
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        got, out = Path(temporary) / "download", Path(temporary) / "out"
        out.mkdir()
        with urllib.request.urlopen(model.url) as reply, got.open("wb") as f:
            shutil.copyfileobj(reply, f, 1 << 20)
            size = reply.headers.get("Content-Length")
            if size and f.tell() != int(size):
                raise OSError(f"{f.tell():,} / {int(size):,} bytes")
        if model.url.endswith(".tar.bz2"):
            with tarfile.open(got, "r:bz2") as archive:
                archive.extractall(out, filter="data")
        else:
            got.rename(out / top)
        if not (out / model.path).exists():
            raise OSError(f"{model.path}?")
        if (folder / top).is_dir():  # left by an earlier version that was cut off
            shutil.rmtree(folder / top)
        (out / top).rename(folder / top)


def cert(args: argparse.Namespace) -> None:
    """A certificate for use inside the building. Browsers need HTTPS to allow the microphone."""
    names = ",".join(f"IP:{h}" if h.replace(".", "").isdigit() else f"DNS:{h}" for h in args.hosts)
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-days",
            "825",
            "-keyout",
            "synopsis.key",
            "-out",
            "synopsis.crt",
            "-subj",
            f"/CN={args.hosts[0]}",
            "-addext",
            f"subjectAltName={names}",
            "-addext",
            "extendedKeyUsage=serverAuth",
        ],
        check=True,
        capture_output=True,
    )
    print("synopsis.crt와 synopsis.key를 만들었습니다. 실행: synopsis serve --cert synopsis.crt --key synopsis.key")


def password(args: argparse.Namespace) -> None:
    from .app import build_services

    svc = build_services(config())
    user = svc.db.one("SELECT * FROM users WHERE login = ?", args.login)
    if not user:
        sys.exit("없는 아이디입니다.")
    if user["directory"]:
        sys.exit("회사 계정입니다. 비밀번호는 회사 계정 서버에서 바꿉니다.")
    new = getpass.getpass("새 비밀번호: ")
    if problem := auth.password_problem(new, args.login):
        sys.exit(problem)
    svc.db.run(
        "UPDATE users SET password = ?, must_change = 1, active = 1 WHERE id = ?", auth.hash_password(new), user["id"]
    )
    auth.end_sessions(svc.db, user["id"])
    audit.log(svc.db, None, "user_edit", detail=f"{args.login}: 서버에서 비밀번호 초기화")
    print("바꿨습니다. 로그인하면 새 비밀번호를 정하게 됩니다.")


def backup(args: argparse.Namespace) -> None:
    """Everything stays encrypted in the backup, so the key file has to be kept as well, elsewhere."""
    from .app import build_services

    svc = build_services(config())
    target = Path(args.file)
    if target.exists():
        sys.exit(f"{target} 파일이 이미 있습니다.")
    part = target.with_name(target.name + ".part")  # only a complete backup gets the name
    with tempfile.TemporaryDirectory(dir=svc.cfg.data_dir) as folder, tarfile.open(part, "w") as archive:
        part.chmod(0o600)
        copy = Path(folder) / "synopsis.db"
        svc.db.backup(copy)
        archive.add(copy, "synopsis.db")
        # The server goes on working, so files go and others take their place: look until nothing is new.
        seen: set[Path] = set()
        while new := set((svc.cfg.data_dir / "audio").rglob("*")) - seen:
            for path in sorted(new):
                with contextlib.suppress(FileNotFoundError):
                    archive.add(path, path.relative_to(svc.cfg.data_dir), recursive=False)
            seen |= new
    part.rename(target)
    print(f"{target}에 백업했습니다. 열쇠 파일({svc.cfg.key_file})은 들어 있지 않습니다. 다른 곳에 따로 보관하세요.")


def relay(args: argparse.Namespace) -> None:
    """The one way out of the closed network in the container setup, and only to private addresses."""
    from .relay import run

    run([(int(port), server) for port, _, server in (way.partition("=") for way in args.ways) if server])


def main() -> None:
    parser = argparse.ArgumentParser(prog="synopsis", description="녹음, 받아쓰기, 정리를 건물 안에서 끝내는 Synopsis")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, metavar="명령")
    p = commands.add_parser("serve", help="서버를 켭니다")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8800)
    p.add_argument("--cert", help="HTTPS 인증서 파일")
    p.add_argument("--key", help="인증서의 개인 키 파일")
    p.add_argument("--proxy", help="앞에 둔 프록시의 주소. 접근 기록에 사용자의 주소가 남습니다")
    p.set_defaults(run=serve)
    p = commands.add_parser("models", help="음성 모델을 내려받습니다 (인터넷 필요)")
    p.add_argument("names", nargs="*", choices=[*MODELS, []], help=", ".join(MODELS))
    p.set_defaults(run=models)
    p = commands.add_parser("cert", help="사내용 HTTPS 인증서를 만듭니다")
    p.add_argument("hosts", nargs="+", help="접속할 이름이나 IP 주소")
    p.set_defaults(run=cert)
    p = commands.add_parser("password", help="사용자의 비밀번호를 초기화합니다")
    p.add_argument("login")
    p.set_defaults(run=password)
    p = commands.add_parser("backup", help="암호화된 백업 파일을 만듭니다")
    p.add_argument("file")
    p.set_defaults(run=backup)
    p = commands.add_parser("relay", help="다른 장비의 모델 서버로 이어 줍니다 (컨테이너 설치용)")
    p.add_argument("ways", nargs="+", metavar="포트=서버:포트")
    p.set_defaults(run=relay)
    args = parser.parse_args()
    args.run(args)
