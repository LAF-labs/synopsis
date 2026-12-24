import pytest
from synopsis.writer.check import missing_numbers, numbers, unsaid, written_numbers


@pytest.mark.parametrize(
    ("spoken", "value"),
    [
        ("암로디핀을 십 밀리그램에서 오 밀리그램으로", 5),
        ("보증금은 이억 삼천만 원이요", 230_000_000),
        ("이천이십사년 시월 일일에", 2024),
        ("이천이십사년 시월 일일에", 10),
        ("하루에 백이십 건 정도", 120),
        ("월 만 구천 원하고", 19_000),
        ("사흘 이상 이어지면", 3),
        ("하루 세 번 드세요", 3),
        ("서른두 살입니다", 32),
        ("2억 3천만 원", 230_000_000),
        ("25만 원", 250_000),
        ("1만 9천원", 19_000),
        ("1만 9000원", 19_000),
        ("체온은 37.5도", 37.5),
        ("유월 십이일", 6),
        ("일월 십이일에 하죠", 12),
        ("구월 삼십일에 끝났는데", 30),
        ("서른 명 가운데 삼십일 번", 31),
    ],
)
def test_reads_numbers_from_speech(spoken, value):
    assert value in numbers(spoken)


def test_written_amounts_are_whole():
    assert written_numbers("보증금 2억 3천만 원") == {230_000_000}
    assert written_numbers("보증금 230,000,000원, 2년 계약") == {230_000_000, 2}
    assert written_numbers("1만 9천 원 또는 2만 5천 원") == {19_000, 25_000}
    assert written_numbers("혈압 105/65, 하루 2회") == {105, 65, 2}


@pytest.mark.parametrize(
    ("line", "said", "missing"),
    [
        ("암로디핀 10mg에서 5mg으로 감량", "십 밀리그램에서 오 밀리그램으로 줄여 볼게요", []),
        ("암로디핀 10mg에서 15mg으로 증량", "십 밀리그램에서 오 밀리그램으로 줄여 볼게요", ["15"]),
        ("보증금 2억 3천만 원", "이억 삼천만 원이요", []),
        ("보증금 2억 5천만 원", "이억 삼천만 원이요", ["250,000,000"]),
        ("2주 동안 아침저녁으로 혈압을 기록", "그래서 이 주 동안 아침저녁으로", []),
        ("결정한 것 없음", "네", []),
    ],
)
def test_missing_numbers(line, said, missing):
    assert missing_numbers(line, said) == missing


def test_medicine_that_nobody_mentioned():
    said = "예전에 주사 맞고 두드러기가 났어요. 2주 뒤에 피검사도 같이 할게요. 그날은 아침 드시지 말고 오세요."
    assert unsaid("피검사 날은 아침 약 복용하지 말고 방문함", said)
    assert not unsaid("피검사 날은 아침을 먹지 않고 방문함", said)
    assert not unsaid("하루 한 번 아침에 복용함", "암로디핀을 10mg에서 5mg으로 줄여 볼게요. 드시는 건 똑같아요.")
    assert not unsaid("약 3분 걸림", "삼 분쯤 걸려요")


def test_a_negation_that_nobody_said():
    assert unsaid("가슴 통증 없음", "가슴이 자주 아파요")
    assert not unsaid("가슴 통증 없음", "가슴은 안 아파요")
    assert not unsaid("안내문을 보내기로 함", "제가 보낼게요")
