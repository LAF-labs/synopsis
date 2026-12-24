"""Checks a written line against the words it cites, without asking a model.

A second model call was tried for this and dropped: small local models marked correct lines as wrong.

A wrong dose, amount or date does the most harm and is the easiest to verify, so every number in a
line must also be said in the cited utterances. Korean speech is written both ways ("5밀리그램",
"오 밀리그램", "이억 삼천만 원"), so both sides are reduced to plain numbers first.
"""

from __future__ import annotations

import re

_SINO = {c: i for i, c in enumerate("영일이삼사오육칠팔구")} | {"공": 0}
_SMALL = {"십": 10, "백": 100, "천": 1000}
_BIG = {"만": 10_000, "억": 100_000_000, "조": 1_000_000_000_000}
_NATIVE = {
    "하나": 1,
    "한": 1,
    "둘": 2,
    "두": 2,
    "셋": 3,
    "세": 3,
    "석": 3,
    "넷": 4,
    "네": 4,
    "넉": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
    "열": 10,
    "스물": 20,
    "스무": 20,
    "서른": 30,
    "마흔": 40,
    "쉰": 50,
    "예순": 60,
    "일흔": 70,
    "여든": 80,
    "아흔": 90,
    "하루": 1,
    "이틀": 2,
    "사흘": 3,
    "나흘": 4,
    "닷새": 5,
    "엿새": 6,
    "이레": 7,
    "여드레": 8,
    "아흐레": 9,
    "열흘": 10,
    "보름": 15,
}
UNITS = (
    "밀리그램|밀리리터|그램|킬로|리터|센티|미터|퍼센트|프로|도|"
    "원|달러|년|개월|월|일|주|시간|시|분|초|번|회|명|건|개|알|정|병|잔|살|세|층|호|평|배|차|단계|가지|달|군데|장|권|대|쪽"
)
_DIGITS = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MIXED = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*((?:[십백천만억조]+))")
_RUN = re.compile(r"[영공일이삼사오육칠팔구십백천만억조](?:\s*[영공일이삼사오육칠팔구십백천만억조])*")
_END = re.compile(rf"\s*(?:{UNITS}|에|에서|이|까지|으로|쯤|정도|[^가-힣]|$)")  # what follows a short number
_UNIT = re.compile(rf"\s*(?:{UNITS})")
# The last letter of a number may be a word of its own: 삼십일 is thirty-one or the thirtieth, 삼십이 is thirty-two
# or thirty with a particle, 십만 is a hundred thousand or only ten. Here it cannot be:
_PART = {"일": _UNIT, "이": re.compile(rf"였|예요|입니|에(?!요)|가|의|\s*(?:{UNITS})"), "만": _UNIT}
# and here it can be nothing else: 칠십이었어요
_NO_PART = {"이": re.compile("었|에요|라")}
_POINT = re.compile(r"([영공일이삼사오육칠팔구십백]+)\s*점\s*((?:[영공일이삼사오육칠팔구]\s?)+)")
_DAYS = {"이틀", "사흘", "나흘", "닷새", "엿새", "열흘", "보름"}
# A unit, and not the start of another word: 네 알, but not 네 알겠습니다
_WHOLE_UNIT = re.compile(
    rf"\s*(?:{UNITS})(?:[은는이가을를의에도로만씩째치간]|까지|부터|으로|동안|정도|쯤|이상|이하|마다|짜리|\s?[전뒤후])*(?:입니|이[에었]|였|예요|[^가-힣]|$)"
)
_NATIVE_RUN = re.compile(
    rf"(?<![가-힣])((?:열|스물|서른|마흔|쉰|예순|일흔|여든|아흔)?\s?(?:{'|'.join(sorted(_NATIVE, key=len, reverse=True))}))"
    rf"(?:(?<=이틀)|(?<=[사나열]흘)|(?<=[닷엿]새)|(?<=보름)|(?=\s*(?:{UNITS}|[^가-힣]|쯤|정도|이상|동안|뒤|안|$)))"
)


def _sino_value(text: str) -> float | None:
    text = text.replace(" ", "")
    if len(text) > 1 and all(c in _SINO and _SINO[c] < 10 for c in text):  # read digit by digit: 공일공
        return float("".join(str(_SINO[c]) for c in text))
    if re.search(r"[영공일이삼사오육칠팔구]{2}", text):  # no number is said like that
        return None
    total = part = digit = 0
    seen = False
    for c in text:
        if c in _SMALL:
            part += (digit or 1) * _SMALL[c]
            digit = 0
        elif c in _BIG:
            total += ((part + digit) or 1) * _BIG[c]
            part = digit = 0
        elif c in _SINO:
            digit = _SINO[c]
        else:
            return None
        seen = True
    return float(total + part + digit) if seen else None


def _native_value(text: str) -> float | None:
    text = text.replace(" ", "")
    if text in _NATIVE:
        return float(_NATIVE[text])
    for tens in ("열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"):
        if text.startswith(tens) and text[len(tens) :] in _NATIVE:
            return float(_NATIVE[tens] + _NATIVE[text[len(tens) :]])
    return None


def numbers(text: str) -> set[float]:
    """Every number that can be read out of the text. Generous on purpose."""
    found: set[float] = set()
    for match in _MIXED.finditer(text):  # 2억 3천, 25만
        base = float(match[1].replace(",", ""))
        scale = 1.0
        for c in match[2]:
            scale *= _SMALL.get(c) or _BIG[c]
        found.add(base * scale)
    compound = re.sub(r"(\d)[,](\d)", r"\1\2", text)
    for match in re.finditer(r"\d+(?:\.\d+)?(?:\s*[십백천만억조]+(?:\s*\d+(?:\.\d+)?)?)+", compound):
        found.add(_compound(match[0]))
    found |= {float(m[0].replace(",", "")) for m in _DIGITS.finditer(text) if m[0].strip(",")}
    for match in _runs(text):
        found.update(_readings(*match))
        if re.fullmatch("[일이삼사오육칠팔구]{2}일?", match[0]):  # 이삼 일: two or three days
            found |= {float(_SINO[c]) for c in match[0][:2]}
    for match in _NATIVE_RUN.finditer(text):
        value = _native_value(match[1])
        if value is not None:
            found.add(value)
    if re.search(r"시\s?반(?:에|부터|까지|쯤)?(?![가-힣])", text):
        found.add(30.0)
    return found.union(*_points(text))


def _runs(text: str) -> list[tuple[str, str, str]]:
    """Every stretch of number syllables, with the letter before it and the text after it."""
    text = text.replace("시월", "십월").replace("유월", "육월")
    out = []
    for match in _RUN.finditer(text):
        run, before = match[0], text[: match.start()][-1:]
        if "가" <= before <= "힣" and re.match(r"\S\s", run):  # the end of a word: 혈당이 백이십육
            run, before = run[1:].lstrip(), " "
        out.append((re.sub(r"\s", "", run), before, text[match.end() :]))
    return out


def _readings(run: str, before: str, after: str) -> set[float]:
    """What a run of number syllables may stand for."""
    out = set()
    last, whole = run[-1], len(run) > 1 and bool(set(run) & set(_SMALL))
    if (whole or _END.match(after)) and not (len(run) > 1 and last in _NO_PART and _NO_PART[last].match(after)):
        out.add(_sino_value(run))
    if len(run) > 1 and last in _PART and not _PART[last].match(after):
        out.add(_sino_value(run[:-1]))
    return {value for value in out if value is not None}


def _points(text: str) -> list[set[float]]:
    """Decimals as they are said, each with its readings: 이 점 오 → 2.5"""
    out = []
    for match in _POINT.finditer(text):
        whole, rest = _sino_value(match[1]), "".join(str(_SINO[c]) for c in match[2] if c in _SINO)
        if whole is not None:
            readings = {float(f"{whole:.0f}.{rest}")}
            if len(rest) > 1 and match[2].endswith("이") and not _PART["이"].match(text[match.end() :]):
                readings.add(float(f"{whole:.0f}.{rest[:-1]}"))  # 일 점 삼이고
            out.append(readings)
    return out


def spoken_numbers(text: str) -> set[float]:
    """The numbers in spoken words that can hardly be anything else. Strict where `numbers` is generous."""
    points, rest = _points(text), _POINT.sub(" ", text)
    found = written_numbers(rest).union(*(p for p in points if len(p) == 1))
    for run, before, after in _runs(rest):
        readings = _readings(run, before, after)
        whole = len(run) > 1 and set(run) & set(_SMALL)
        alone = len(run) == 1 and run in "이삼사오육칠팔구" and not "가" <= before <= "힣" and _WHOLE_UNIT.match(after)
        # 2억 삼천만: already read as one amount, or not at all
        if len(readings) == 1 and (whole or alone) and not (before.isdigit() or before in _BIG):
            found |= readings
    for match in _NATIVE_RUN.finditer(rest):
        value = _native_value(match[1])
        if value and value > 1 and (match[1] in _DAYS or _WHOLE_UNIT.match(rest[match.end() :])):
            found.add(value)
    return found


def heard_apart(one: str, other: str) -> list[set[float]]:
    """The numbers that only one of two hearings of the same sound has. Empty when they agree."""
    apart = [spoken_numbers(one) - numbers(other), spoken_numbers(other) - numbers(one)]
    return apart if any(apart) else []


def misheard(text: str, other: str) -> str:
    """What to tell the reader when another model heard other numbers in the same words."""
    apart = heard_apart(text, other)
    if not apart:
        return ""
    ours, theirs = (", ".join(map(_shown, sorted(side))) for side in apart)
    if ours and theirs:
        return f"다시 들으니 숫자가 다릅니다: {ours} 또는 {theirs}"
    return f"빠진 숫자가 있을 수 있습니다: {theirs}" if theirs else f"다시 들으니 들리지 않는 숫자가 있습니다: {ours}"


def _shown(n: float) -> str:
    return f"{n:g}" if n < 1e6 else f"{n:,.0f}"


def _compound(text: str) -> float:
    """2억 3천만 → 230000000"""
    total = part = 0.0
    digit: float | None = None
    for token in re.findall(r"\d+(?:\.\d+)?|[십백천만억조]", text):
        if token in _SMALL:
            part += (1 if digit is None else digit) * _SMALL[token]
            digit = None
        elif token in _BIG:
            value = part + (digit or 0)
            total += (value or 1) * _BIG[token]
            part, digit = 0.0, None
        else:
            digit = float(token)
    return total + part + (digit or 0)


def written_numbers(text: str) -> set[float]:
    """The numbers a written line claims: whole amounts, not the pieces they are made of."""
    text = re.sub(r"(\d),(?=\d{3})", r"\1", text)
    claimed: set[float] = set()

    def take(match: re.Match[str]) -> str:
        claimed.add(_compound(match[0]))
        return " "

    rest = re.sub(r"\d+(?:\.\d+)?(?:\s*[십백천만억조]+(?:\s*\d+(?:\.\d+)?(?=\s*[십백천만억조]))?)+", take, text)
    return claimed | {float(m) for m in re.findall(r"\d+(?:\.\d+)?", rest)}


def missing_numbers(line: str, cited: str) -> list[str]:
    """Numbers written in the line that nobody said in the cited words."""
    said = numbers(cited)
    return [_shown(n) for n in sorted(written_numbers(line) - said)]


# Two slips that small models make and that change what a person does. Each: what the line says,
# what must then have been said nearby, and what to tell the reader.
_CLAIMS = [
    (
        re.compile(r"(?<![가-힣])약(?=[은을이도과\s,.]|$)(?!\s*\d)|복용|투약"),
        re.compile(r"(?<![계예요절제])약(?!속)|복용|투약|mg|밀리그램|\d\s*(?:알|정|포)(?![가-힣])"),
        "원문의 이 부분에는 약 이야기가 없습니다",
    ),
    (
        re.compile(r"없|않|(?<![가-힣])(?:안|못)(?![가-힣])|못\s?[하함한]|금지|말고|말 것|아님"),
        re.compile(r"없|않|안\s|못|말|아니|아닌|금지|중단|끊|빼|마세|마시|미루|괜찮|모르|모름|안\s?[되돼]"),
        "원문의 이 부분에는 ‘없다’, ‘안 한다’는 말이 없습니다",
    ),
]


def unsaid(line: str, cited: str) -> list[str]:
    """Medicine or a negation in the line that the cited words do not have."""
    return [warning for claim, basis, warning in _CLAIMS if claim.search(line) and not basis.search(cited)]
