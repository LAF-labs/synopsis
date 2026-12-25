"""The server with fake models and made-up talks that look like real ones, to judge the screens by eye.

Run: python tests/serve_demo.py PORT, then sign in as demo / correct horse 7. Everything is gone when it stops.
"""

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

import fakes
import httpx
import uvicorn
from synopsis.app import create_app
from synopsis.db import dumps
from synopsis.writer.templates import BUILTIN_BY_ID

EXAMPLES = Path(__file__).parent.parent / "examples"
DAY = 86400

# section, text, cited turns, extra, flag, checked
NOTES = {
    "meeting": {
        "title": "신제품 출시 준비 회의",
        "gist": "1월 12일 출시를 지키기로 하고, 알림 오류 수정과 도움말, 가격 결정을 나눠 맡음.",
        "passages": [
            (
                0,
                "알림 오류와 출시일",
                [("아이폰에서 알림이 두 번 오는 문제가 남음", [1]), ("1월 12일 출시는 지킴", [4, 5])],
            ),
            (
                6,
                "출시 첫 주 고객지원",
                [("상담 인원 두 명, 하루 120건쯤 예상", [6, 8]), ("개발팀에서 한 명을 지원함", [9])],
            ),
            (13, "가격과 체험 기간", [("가격은 다음 주 화요일까지 정함", [16]), ("체험 기간은 2주", [18])]),
        ],
        "items": [
            ("decisions", "1월 12일에 출시함", [4, 5], {}, "", True),
            ("decisions", "출시 첫 주에는 개발팀에서 한 명이 고객지원을 도움", [9, 10], {}, "", True),
            ("decisions", "체험 기간은 2주로 함", [18, 19], {}, "", False),
            ("tasks", "아이폰 알림 중복 수정과 테스트", [3], {"who": "개발", "due": "금요일"}, "", True),
            ("tasks", "도움말 문서 마치기", [11], {"who": "고객지원", "due": "1월 5일"}, "", False),
            ("tasks", "화면 캡처 넘기기", [12], {"who": "마케팅", "due": "12월 30일"}, "", False),
            ("tasks", "대표님께 여쭤보고 가격 정하기", [16], {"who": "팀장", "due": "다음 주 화요일"}, "", False),
            ("topics", "출시가 밀리면 광고 취소 수수료가 300만 원 나옴", [4], {}, "금액을 소리로 확인해 주세요", False),
            ("topics", "지난 출시 때 문의가 하루 120건 정도였음", [8], {}, "", False),
            ("open", "월 19,000원과 25,000원 가운데 무엇으로 할지", [14, 15], {}, "", False),
            ("next", "다음 회의는 1월 6일 오후 3시", [20], {}, "", False),
        ],
        "memos": [(5, "flag", ""), (14, "memo", "대표님은 25,000원 쪽을 선호하심")],
        "questions": [
            ("도움말은 누가 도와주기로 했나요?", [("화면 캡처를 마케팅에서 12월 30일까지 넘기기로 함", [12])])
        ],
    },
    "clinic": {
        "title": "어지러움으로 온 환자, 혈압약 줄이기",
        "gist": "일어설 때 어지러워 암로디핀을 10mg에서 5mg으로 줄이고 2주 동안 혈압을 적어 오기로 함.",
        "passages": [
            (0, "일어설 때 어지러움", [("열흘 전부터 일어설 때 눈앞이 캄캄해짐", [3, 5])]),
            (8, "혈압과 먹는 약", [("집에서 105/65, 낮은 날은 98", [9]), ("2주 전부터 전립선 약을 먹음", [11])]),
            (14, "약 줄이기와 당부", [("암로디핀 10mg을 5mg으로 줄임", [14]), ("2주 뒤 피검사", [22])]),
        ],
        "items": [
            ("complaint", "열흘 전부터 앉았다 일어설 때 눈앞이 캄캄해짐", [3, 5], {}, "", True),
            ("history", "쓰러진 적과 가슴 통증은 없음", [7], {}, "", True),
            ("background", "암로디핀 10mg, 2주 전부터 전립선 약(이름 모름)", [10, 11], {}, "", True),
            ("background", "페니실린 알레르기, 주사 뒤 두드러기", [20, 21], {}, "", True),
            ("findings", "진료실 혈압 108/68", [14], {}, "", True),
            ("plan", "암로디핀을 10mg에서 5mg으로 줄임, 하루 한 번 아침", [14], {}, "", True),
            ("advice", "2주 동안 아침저녁으로 혈압 적기", [16], {}, "", True),
        ],
    },
    "legal": {
        "title": "전세 보증금 반환 상담",
        "gist": "보증금 2억 3천만 원을 돌려받지 못해 임차권등기명령부터 신청하기로 함.",
        "passages": [(0, "돌려받지 못한 보증금", [("보증금 2억 3천만 원, 9월 30일에 끝남", [1, 3])])],
        "items": [
            ("issue", "계약이 끝났는데 전세 보증금을 돌려받지 못함", [1], {}, "", True),
            ("facts", "2년 계약으로 입주", [3], {"when": "2024년 10월 1일"}, "", False),
            ("facts", "연장하지 않겠다고 문자로 알리고 답장을 받음", [5], {"when": "7월 중순"}, "", False),
            ("advice", "등기가 올라간 것을 확인하기 전에는 이사하면 안 됨", [10], {}, "", False),
            ("tasks", "계약서 원본, 문자, 이체 내역 보내기", [22, 23], {"who": "의뢰인", "due": "내일"}, "", False),
        ],
    },
}
# title, gist, days ago, minutes long, form, checked of all lines
MORE = [
    ("1분기 채용 계획 회의", "개발 2명과 디자이너 1명을 3월까지 뽑기로 함.", 1.1, 47, "meeting", (6, 6)),
    ("한빛물산 방문 면담", "창고 관리 방식을 바꾸고 싶어 하며 1월 말에 견적을 받기로 함.", 1.3, 62, "talk", (0, 9)),
    ("당뇨 정기 진료", "당화혈색소 6.8로 좋아져 약은 그대로 유지함.", 1.4, 8, "clinic", (7, 7)),
    ("고객 문의 주간 점검", "환불 문의가 줄고 로그인 문의가 늘어 안내문을 고치기로 함.", 2.2, 31, "meeting", (3, 8)),
    ("임대차 계약서 검토 상담", "특약 두 줄을 고친 뒤 계약하기로 함.", 2.3, 38, "legal", (5, 5)),
    ("신입 직원 한 달 면담", "업무는 익숙해졌고 문서 찾기를 어려워함.", 6.2, 25, "talk", (4, 6)),
    ("홈페이지 개편 회의", "첫 화면 문구를 줄이고 문의 단추를 위로 올리기로 함.", 7.1, 54, "meeting", (10, 10)),
    ("상속 재산 분할 상담", "형제 사이 합의서 초안을 먼저 쓰기로 함.", 9.0, 71, "legal", (2, 12)),
]


def seed(client: httpx.Client, svc) -> None:
    login = {"login": "demo", "password": "correct horse 7"}
    client.post("/api/setup", json=login | {"name": "김서기", "place": "라프상사"}).raise_for_status()
    db = svc.db
    me = db.value("SELECT id FROM users")
    folders = {}
    for name in ("1월 출시", "외래 진료", "의뢰인 상담"):
        folders[name] = client.post("/api/folders", json={"name": name, "about": ""}).json()["id"]
    for name, made in NOTES.items():
        script = json.loads((EXAMPLES / f"{name}.json").read_text())
        body = {"template_id": name, "consent": {"told": True}}
        record = client.post("/api/records", json=body).json()["id"]
        client.post(f"/api/records/{record}/upload", content=(EXAMPLES / f"{name}.mp3").read_bytes()).raise_for_status()
        while client.get(f"/api/records/{record}").json()["status"] != "ready" or db.value("SELECT count(*) FROM jobs"):
            time.sleep(0.1)
        fill(db, me, record, script, made)
    for title, gist, ago, minutes, form, (checked, lines) in MORE:
        record = svc.store.create(me, BUILTIN_BY_ID[form], title=title, context="", consent={"told": True}, speakers=0)
        ms = minutes * 60_000
        db.run(
            "UPDATE records SET status = 'ready', titled = 1, gist = ?, duration_ms = ?, recorded_at = ? WHERE id = ?",
            *(gist, ms, time.time() - ago * DAY, record),
        )
        at, turn = 0, 0
        while at < ms:
            long = 4000 + (turn * 7919 % 13) * ms / 900
            line = (record, int(at), int(min(ms, at + long * 0.9)), turn * 5 % 3 if form == "meeting" else turn % 2)
            db.run(
                "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard) VALUES (?,?,?,?,'-','-')",
                *line,
            )
            at, turn = at + long, turn + 1
        section = BUILTIN_BY_ID[form]["sections"][0]["key"]
        for i in range(lines):
            args = (record, section, i, gist, time.time() if i < checked else None)
            db.run("INSERT INTO items (record_id, section, pos, text, checked_at) VALUES (?,?,?,?,?)", *args)
    for folder, words in {
        "1월 출시": ("출시", "홈페이지"),
        "외래 진료": ("혈압", "당뇨"),
        "의뢰인 상담": ("상담",),
    }.items():
        for word in words:
            for r in db.all("SELECT id FROM records WHERE title LIKE ?", f"%{word}%"):
                db.run("INSERT OR IGNORE INTO folder_records VALUES (?,?)", folders[folder], r["id"])


def fill(db, me: str, record: str, script: dict, made: dict) -> None:
    for table in ("utterances", "speakers", "items", "passages"):
        db.run(f"DELETE FROM {table} WHERE record_id = ?", record)
    names, turns = list(script["voices"]), script["turns"]
    ms = db.value("SELECT duration_ms FROM records WHERE id = ?", record)
    letters, at, ids, starts = sum(len(text) + 6 for _, text in turns), 0, [], []
    for i, name in enumerate(names):
        db.run("INSERT INTO speakers (record_id, idx, name) VALUES (?,?,?)", record, i, name)
    for who, text in turns:
        end = at + (len(text) + 6) / letters * ms
        db.run(
            "INSERT INTO utterances (record_id, start_ms, end_ms, speaker, text, heard, other) VALUES (?,?,?,?,?,?,'')",
            *(record, int(at), int(end - 350), names.index(who), text, text),
        )
        ids.append(db.value("SELECT max(id) FROM utterances"))
        starts.append(int(at))
        at = end

    def lines(points):
        return dumps([{"text": text, "cites": [ids[c] for c in cites], "flags": []} for text, cites in points])

    for first, title, points in made["passages"]:
        args = (record, starts[first], title, lines(points))
        db.run("INSERT INTO passages (record_id, start_ms, title, points) VALUES (?,?,?,?)", *args)
    for pos, (section, text, cites, extra, flag, checked) in enumerate(made["items"]):
        args = (record, section, pos, text, dumps(extra), dumps([ids[c] for c in cites]), dumps([flag] if flag else []))
        db.run(
            "INSERT INTO items (record_id, section, pos, text, extra, cites, flags, checked_by, checked_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            *args,
            *((me, time.time()) if checked else (None, None)),
        )
    for turn, kind, text in made.get("memos", []):
        args = (record, me, starts[turn] + 1000, kind, text)
        db.run("INSERT INTO notes (record_id, user_id, at_ms, kind, text) VALUES (?,?,?,?,?)", *args)
    for question, answer in made.get("questions", []):
        args = (record, me, question, lines(answer), time.time())
        db.run("INSERT INTO questions (record_id, user_id, question, answer, created_at) VALUES (?,?,?,?,?)", *args)
    db.run(
        "UPDATE records SET title = ?, titled = 1, gist = ?, stale = 0, recorded_at = ? WHERE id = ?",
        *(made["title"], made["gist"], time.time() - 3600 * (1 + len(turns) % 5), record),
    )


if __name__ == "__main__":
    fakes.LINES = [text for _, text in json.loads((EXAMPLES / "meeting.json").read_text())["turns"]]
    with tempfile.TemporaryDirectory() as folder:
        svc = fakes.fake_services(Path(folder))
        port = int(sys.argv[1])
        server = uvicorn.Server(uvicorn.Config(create_app(svc), host="127.0.0.1", port=port, log_level="error"))

        def prepare():
            while not server.started:
                time.sleep(0.05)
            address = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=address, headers={"origin": address}, timeout=60, trust_env=False) as client:
                seed(client, svc)
            print("ready", flush=True)

        threading.Thread(target=prepare, daemon=True).start()
        server.run()
