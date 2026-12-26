"""Takes the records sent to a program and puts them into a folder, for programs that read files.

    SYNOPSIS_KEY=syn_... python take.py https://synopsis.local C:/chart/inbox --format txt --layout note

Runs on the computer of the other program with nothing but Python 3.9. Stays on and asks once a minute.
"""

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="보낸 기록을 폴더에 파일로 놓습니다. 열쇠는 환경 변수 SYNOPSIS_KEY에 넣습니다."
    )
    parser.add_argument("server", help="Synopsis 주소")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--format", choices=["json", "txt", "docx"], default="json")
    parser.add_argument("--layout", default="full", help="txt의 모양")
    parser.add_argument("--encoding", default="utf-8", help="txt의 글자. 오래된 프로그램이면 cp949")
    parser.add_argument("--ca", help="Synopsis의 인증서를 발급한 기관의 인증서 파일")
    parser.add_argument("--once", action="store_true", help="한 번만 묻고 끝냅니다")
    args = parser.parse_args()
    key = os.environ.get("SYNOPSIS_KEY") or sys.exit("환경 변수 SYNOPSIS_KEY에 열쇠를 넣어 주세요.")
    trust = ssl.create_default_context(cafile=args.ca)

    def ask(path: str, method: str = "GET") -> bytes:
        request = urllib.request.Request(
            f"{args.server.rstrip('/')}/api/out{path}", method=method, headers={"Authorization": f"Bearer {key}"}
        )
        with urllib.request.urlopen(request, timeout=30, context=trust) as reply:
            return reply.read()

    def take(sending: dict) -> None:
        body = ask(f"/{sending['id']}?format={args.format}&layout={args.layout}")
        if args.format == "txt":
            body = body.decode().replace("\n", "\r\n").encode(args.encoding, "replace")
        number = "".join(c if c.isalnum() or c in "-_" else "_" for c in sending["reference"])[:60]
        name = f"{sending['id']}{'_' if number else ''}{number}.{args.format}"
        half = args.folder / f".{name}.part"  # so that nobody reads half a file
        half.write_bytes(body)
        half.replace(args.folder / name)
        ask(f"/{sending['id']}/taken", "POST")
        print(time.strftime("%H:%M:%S"), name, flush=True)

    def failed(what: str, e: Exception) -> None:
        print(time.strftime("%H:%M:%S"), f"{what} 가져오지 못했습니다: {e}", file=sys.stderr, flush=True)

    def look() -> bool:
        """Everything that waits. One that fails is tried again next time and holds up nothing."""
        try:
            waiting = json.loads(ask(""))["waiting"]
        except (OSError, ValueError) as e:
            failed("목록을", e)
            if isinstance(e, urllib.error.HTTPError) and e.code == 401:
                sys.exit(1)
            return False
        well = True
        for sending in waiting:
            try:
                take(sending)
            except (OSError, ValueError) as e:
                failed(f"{sending['id']}번을", e)
                well = False
        return well

    args.folder.mkdir(parents=True, exist_ok=True)
    while True:
        well = look()
        if args.once:
            sys.exit(0 if well else 1)
        time.sleep(60)


if __name__ == "__main__":
    main()
