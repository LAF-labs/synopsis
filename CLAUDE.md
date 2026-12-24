# Synopsis

민감한 대화를 건물 안에서 녹음, 전사, 정리하는 서비스. 서버는 `server/synopsis`(FastAPI), 화면은 `web`(React), 설치는 `deploy`.

- 판단 기준: `docs/PRODUCT.md`, `docs/DESIGN.md`, `docs/SECURITY.md`. 이 셋과 어긋나는 변경은 문서부터 고친다.
- 끝내기 전에 `.claude/skills/verify`대로 직접 돌려 본다.
- 화면과 API의 문구는 한국어, 코드와 주석은 영어.
- 실제 대화, 환자나 의뢰인 정보는 시험 자료로도 넣지 않는다.
