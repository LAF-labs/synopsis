"""Built-in forms. A form is a list of sections; each section says what belongs in it."""

from __future__ import annotations

from typing import Any

# list: plain lines / tasks: who does what by when / timeline: when, then what happened
SHAPES = ("list", "tasks", "timeline")


def _s(key: str, title: str, guide: str, shape: str = "list") -> dict[str, str]:
    return {"key": key, "title": title, "guide": guide, "shape": shape}


BUILTIN: list[dict[str, Any]] = [
    {
        "id": "meeting",
        "name": "회의",
        "about": "결정한 것과 할 일을 먼저 봅니다",
        "roles": [],
        "sections": [
            _s("decisions", "결정한 것", "회의에서 하기로 확정한 내용. 제안이나 의견은 넣지 않는다."),
            _s("tasks", "할 일", "누가 무엇을 언제까지 하기로 했는지. 스스로 맡겠다고 한 일도 넣는다.", "tasks"),
            _s("topics", "나눈 이야기", "주제별 논의 내용, 근거로 나온 숫자, 제기된 문제와 걱정."),
            _s("open", "정하지 못한 것", "결론이 나지 않아 다시 이야기해야 하는 것."),
            _s("next", "다음 일정", "다음 회의나 마감처럼 말로 정한 날짜와 시간."),
        ],
    },
    {
        "id": "clinic",
        "name": "진료",
        "about": "증상, 약, 처방, 당부를 나눠 적습니다",
        "roles": ["의사", "환자", "보호자", "간호사"],
        "sections": [
            _s("complaint", "오늘 온 이유", "환자가 말한 주된 불편과 언제부터인지."),
            _s("history", "증상과 경과", "증상의 양상, 악화·완화 요인, 있다고 한 증상과 없다고 한 증상."),
            _s("background", "지병·약·알레르기", "앓는 병, 먹는 약의 이름과 용량, 알레르기."),
            _s(
                "findings",
                "잰 수치와 진찰",
                "혈압, 체온, 검사 결과처럼 대화에 나온 수치와 진찰 내용. 집에서 잰 값인지 진료실 값인지 밝힌다.",
            ),
            _s(
                "assessment",
                "의사가 설명한 판단",
                "의사가 직접 말한 판단만 적는다. 의사가 말하지 않은 진단명을 만들지 않는다.",
            ),
            _s("plan", "처방과 계획", "약의 변경(이전 용량과 새 용량, 복용 방법), 검사, 다른 진료과 확인 사항."),
            _s("advice", "환자에게 당부한 것", "생활에서 지킬 것, 바로 다시 와야 하는 경우, 다음 방문 때 준비할 것."),
        ],
    },
    {
        "id": "legal",
        "name": "법률 상담",
        "about": "사실관계를 시간순으로 세웁니다",
        "roles": ["변호사", "의뢰인", "사무장"],
        "sections": [
            _s("issue", "상담 요지", "의뢰인이 무슨 일로 왔고 무엇을 원하는지."),
            _s(
                "facts",
                "사실관계",
                "의뢰인이 말한 사건을 일어난 순서대로. 날짜와 금액을 말한 그대로 적는다.",
                "timeline",
            ),
            _s("evidence", "증거와 자료", "이미 있다고 말한 증거, 새로 받기로 한 자료."),
            _s("advice", "변호사가 안내한 내용", "변호사가 설명한 법적 의견과 절차. 조건이나 단서를 함께 적는다."),
            _s("check", "더 확인할 것", "아직 확인되지 않아 결론을 미룬 사실이나 쟁점."),
            _s(
                "tasks",
                "기한과 할 일",
                "누가 무엇을 언제까지 하기로 했는지. 날짜를 놓치면 안 되는 일을 먼저 적는다.",
                "tasks",
            ),
        ],
    },
    {
        "id": "talk",
        "name": "면담·그 밖",
        "about": "면담, 인터뷰, 고객 방문처럼 자유로운 대화",
        "roles": [],
        "sections": [
            _s("points", "핵심 내용", "대화에서 가장 중요한 내용."),
            _s("details", "나눈 이야기", "주제별로 오간 내용과 구체적인 사례, 숫자."),
            _s("wishes", "원하는 것과 걱정", "상대가 바라거나 걱정한다고 말한 것."),
            _s("tasks", "약속한 일", "누가 무엇을 언제까지 하기로 했는지.", "tasks"),
        ],
    },
]

# Papers made from a talk that already has its record, for somebody who was not taking notes.
FOLLOW_UPS: list[dict[str, Any]] = [
    {
        "id": "handout",
        "name": "상대에게 줄 안내문",
        "about": "환자, 의뢰인, 고객이 집에 가서 읽습니다",
        "roles": [],
        "tone": "letter",
        "sections": [
            _s("told", "오늘 나눈 이야기", "상대가 기억해야 할 설명과 정해진 것. 내부에서만 쓰는 말은 풀어서 쓴다."),
            _s("keep", "지켜 주세요", "상대가 하거나 하지 말아야 하는 것. 용량, 횟수, 조건을 빠뜨리지 않는다."),
            _s("bring", "다음에 올 때", "다음 날짜와 준비할 것."),
            _s("call", "바로 연락할 때", "기다리지 말고 연락하거나 다시 와야 한다고 말한 경우."),
        ],
    },
    {
        "id": "brief",
        "name": "한쪽 보고",
        "about": "자리에 없던 사람이 1분 만에 읽습니다",
        "roles": [],
        "sections": [
            _s("result", "결론", "가장 중요한 결과. 세 줄을 넘기지 않는다."),
            _s("why", "그렇게 된 까닭", "결론을 받치는 사실과 숫자."),
            _s("risk", "남은 문제", "아직 풀리지 않았거나 걱정된다고 말한 것."),
            _s("tasks", "이어서 할 일", "누가 무엇을 언제까지 하기로 했는지.", "tasks"),
        ],
    },
    {
        "id": "mail",
        "name": "확인 메일",
        "about": "함께 이야기한 사람에게 보내 서로 맞춰 봅니다",
        "roles": [],
        "tone": "letter",
        "sections": [
            _s("agreed", "함께 정한 내용", "양쪽이 하기로 한 것."),
            _s("tasks", "맡은 일", "누가 무엇을 언제까지 하기로 했는지.", "tasks"),
            _s("reply", "답을 부탁드리는 것", "상대가 확인하거나 정해서 알려 줘야 하는 것."),
        ],
    },
]

for _form in BUILTIN + FOLLOW_UPS:
    _form.setdefault("tone", "note")  # note: ~함, ~임 / letter: ~합니다, ~하세요

BUILTIN_BY_ID = {t["id"]: t for t in BUILTIN + FOLLOW_UPS}
