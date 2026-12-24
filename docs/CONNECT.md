# 다른 프로그램과 잇기

전자차트, 사건 관리, 고객 관리, 그룹웨어 등 무엇이든 됩니다. 특정 제품에 맞춘 것은 없습니다. 쓰는 프로그램이 할 수 있는 만큼 고르세요.

| 그 프로그램이 할 수 있는 것 | 옮기는 방법 |
|---|---|
| 글을 붙여넣을 칸이 있다 | 기록의 ‘더 보기 › 다른 프로그램으로 옮기기’에서 복사합니다 |
| 파일을 첨부하거나 불러온다 | ‘내보내기’에서 Word, 텍스트, JSON 파일로 저장합니다 |
| 정해진 폴더를 읽는다 | [`scripts/take.py`](../scripts/take.py)가 보낸 기록을 그 폴더에 파일로 놓습니다 |
| 직접 고치거나 개발을 맡길 수 있다 | 아래의 HTTP API로 가져갑니다 |

## 붙여넣을 글의 모양

관리 화면의 ‘다른 프로그램’에서 만듭니다. 중괄호로 묶은 이름 자리에 내용이 들어갑니다.

```
{일시} {참석}

S) {오늘 온 이유}
{증상과 경과}

P)
- {계획}
```

- 쓸 수 있는 이름: `제목`, `일시`, `길이`, `참석`, `작성`, `확인`, `요약`, `정리`, `한 줄 정리`, `표`, `원문`, 그리고 양식의 항목 제목.
- 항목 이름이 든 줄은 내용마다 한 줄씩 되풀이됩니다. 넣을 내용이 없는 문단은 제목까지 빠집니다. 문단은 빈 줄로 나눕니다.
- 사람이 확인하지 않은 줄을 넣으면 그 사실이 글 끝에 적힙니다. `{확인}`을 넣어 자리를 정할 수 있습니다.

## 프로그램이 가져가게 하기

1. 관리 화면의 ‘다른 프로그램’에서 프로그램을 추가하고 열쇠를 받습니다.
2. 사람이 기록에서 그 프로그램을 골라 ‘보내기’를 누릅니다. 차트 번호나 사건 번호처럼 그쪽에서 쓰는 번호를 함께 적을 수 있습니다.
3. 프로그램이 와서 가져가고, 가져갔다고 알립니다. 그때 Synopsis에 둔 사본은 지워집니다.

Synopsis가 다른 프로그램에 먼저 연결하는 일은 없습니다. 프로그램 쪽에서 1분에 한 번쯤 물어보면 됩니다.

```bash
KEY="Authorization: Bearer syn_..."
curl -H "$KEY" https://synopsis.local/api/out                        # 기다리는 것
curl -H "$KEY" https://synopsis.local/api/out/12                     # 내용 (JSON)
curl -H "$KEY" "https://synopsis.local/api/out/12?format=txt&layout=note"
curl -H "$KEY" "https://synopsis.local/api/out/12?format=docx" -o 12.docx
curl -H "$KEY" -X POST https://synopsis.local/api/out/12/taken       # 잘 받았음
```

| 주소 | 답 |
|---|---|
| `GET /api/out` | `{"waiting": [{"id", "reference", "sent_at"}]}`. 먼저 보낸 것부터 100개까지. `sent_at`은 1970년부터 센 초 |
| `GET /api/out/{id}` | 기록. `format`은 `json`, `txt`, `docx`. `txt`에는 `layout`으로 모양을 고릅니다: `full`, `note`, `line`, `table`, 또는 만든 모양의 번호 |
| `POST /api/out/{id}/taken` | 저장을 마친 뒤에 부릅니다. 부르기 전까지는 몇 번이든 다시 받을 수 있습니다 |

열쇠가 틀리면 401, 이미 가져갔거나 취소되었거나 휴지통에 든 기록이면 404입니다.

### JSON

‘내보내기’의 JSON 파일도 같은 모양입니다. 이름이 늘어날 수는 있지만, 있던 이름을 바꾸거나 없앨 때는 `version`이 올라갑니다.

```json
{
  "format": "synopsis.record",
  "version": 1,
  "id": "4H8AHTv8HMi-C70G",
  "reference": "2026-0412",
  "title": "출시일 정하기",
  "form": "회의",
  "place": "라프의원",
  "recorded_at": "2026-12-24T21:24:00+09:00",
  "duration_ms": 122000,
  "author": "김원장",
  "people_told": true,
  "masked": true,
  "speakers": [{"id": 0, "name": "화자 1"}],
  "summary": "",
  "sections": [
    {
      "key": "decisions",
      "title": "결정한 것",
      "lines": [
        {
          "text": "1월 12일에 출시하기로 함",
          "who": "", "due": "", "when": "",
          "checked": true, "checked_by": "김원장", "needs_look": false,
          "utterances": [3]
        }
      ]
    }
  ],
  "utterances": [{"id": 3, "start_ms": 5000, "end_ms": 7000, "speaker": 0, "needs_look": false, "text": "일월 십이일에 출시하기로 하죠"}]
}
```

- `text`에는 담당자와 기한이 이미 들어 있습니다. `who`, `due`, `when`은 따로 칸이 있는 프로그램을 위한 것입니다.
- `checked`가 `false`이면 사람이 확인하지 않은 줄입니다. 받는 쪽에서도 그렇게 보여 주세요.
- `needs_look`이 `true`이면 숫자처럼 틀리기 쉬운 곳을 Synopsis가 의심하고 있고, 사람이 아직 보지 않았습니다.
- `utterances`는 원문을 함께 보냈을 때만 있습니다. `summary`는 확인한 줄만 보내면 비어 있습니다. 요약은 사람이 줄마다 확인하지 않기 때문입니다.
