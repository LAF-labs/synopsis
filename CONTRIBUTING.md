# 함께 만들기

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e . pytest ruff soundfile scipy
.venv/bin/pytest                        # 서버. 모델이 없어도 됩니다
.venv/bin/ruff check . && .venv/bin/ruff format .
cd web && npm ci && npm run build && npx playwright install chromium && npm test
```

화면을 고칠 때는 `npm run dev`를 켜면 `/api`를 8800번 포트의 서버로 넘겨 줍니다. 실제 모델까지 돌려 보는 방법은 [.claude/skills/verify/SKILL.md](.claude/skills/verify/SKILL.md)에 있습니다.

바꾸기 전에 [제품](docs/PRODUCT.md), [디자인](docs/DESIGN.md), [보안](docs/SECURITY.md) 원칙을 읽어 주세요. 이슈와 시험 자료에 실제 대화나 개인정보를 올리지 마세요. 보안 문제는 공개 이슈 대신 GitHub의 비공개 신고(Security 탭)로 알려 주세요.
