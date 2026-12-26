---
name: verify
description: Run Synopsis end to end, with fake models or with the real ones, before calling a change done
---

# 확인하는 방법

## 빠르게 (모델 없이, 약 2분)

```bash
.venv/bin/pytest                                  # 서버 전체
cd web && npm run build && npm test               # 가짜 모델 서버를 켜고 브라우저로 처음부터 끝까지
```

- `npm test`는 `web/dist`를 시험한다. 화면을 고쳤으면 먼저 `npm run build`.
- 클라우드처럼 Chromium이 이미 있으면 `CHROMIUM=/opt/pw-browsers/chromium npm test -- --trace off`.
- 브라우저 시험은 가짜 마이크로 녹음하고, 연결을 끊었다 잇고, 외부로 나가는 요청이 있으면 실패한다.

## 실제 모델로 (정리·전사·화자 구분을 건드렸을 때)

1. `synopsis models`로 음성 모델을 받고, 언어 모델 서버를 켠다. 예: `OMP_WAIT_POLICY=passive llama-server -m 모델.gguf -c 16384 -np 1 --cache-ram 0 --jinja --port 8080`
2. `SYNOPSIS_DATA_DIR=/tmp/synopsis SYNOPSIS_INSECURE_HTTP=1 synopsis serve`를 켜고 브라우저에서 관리자를 만든다.
3. `python scripts/evaluate.py --login 아이디 --password 비밀번호 examples/*.json`
4. 대목 소제목, 외국어 번역(면담 양식 + 외국어 고르기), 여러 기록에 묻기, 확인한 줄로 만든 안내문도 한 번씩 만들어 읽는다.
5. 나온 정리를 `examples/*.json`의 대본과 한 줄씩 견준다. 볼 것: 없는 말을 지어냈는지, 숫자와 부정이 맞는지, 경고가 엉뚱한 줄에 붙었는지.
   llama.cpp에 보내는 양식(`writer/grammar.py`)이나 프롬프트를 바꿨으면 여러 번 정리해 견준다. 한 번으로는 우연과 구별되지 않는다. 빠뜨린 것만 세면 같은 말을 되풀이하는 정리가 좋아 보이니, 되풀이한 줄과 대화를 그대로 베낀 줄도 센다.
6. 정리가 끝난 뒤 숫자 다시 듣기까지 기다려, 원문의 ‘다시 들으니 숫자가 다릅니다’가 맞게 떴는지 들어 본다. 혈압과 용량이 있는 `examples/clinic`이 좋다.
7. 예시 하나를 반으로 잘라 앞은 파일로 올리고, 화자 이름을 붙인 뒤 뒤를 이어서 녹음한다. 고친 말과 이름이 남고, 뒷부분이 같은 화자에게 붙는지, 이음매의 소리와 원문 시각이 맞는지 본다.

8. 녹음 중에 미리 받아쓰는 것(`speech/ahead.py`)을 건드렸으면 예시 음성을 실제 속도로 `LiveSession`에 넣어, 미리 할 때와 하지 않을 때의 원문이 한 글자도 다르지 않은지, 녹음 중 자막이 늦어지지 않는지 견준다. 정리 모델을 켠 채로도 본다.

## 회사 계정 로그인을 건드렸을 때

가짜 계정 서버로는 부족하다. Ubuntu 컨테이너에 `samba-ad-dc`를 깔고 `samba-tool domain provision`으로 Active Directory를 하나 띄워, 맞는 비밀번호, 틀린 비밀번호, 그룹 밖 사람, 막힌 계정, 만료된 계정, 답하지 않는 서버를 모두 해 본다. compose 구성에서 `relay`를 거쳐서도 한 번 로그인한다.

통합 로그인(`sso.py`)은 `keycloak/keycloak` 이미지로 본다. `start-dev --import-realm`에 앞은 `caddy:2`로 HTTPS를 세우고, `/etc/hosts`에 이름을 적고, 그 이름을 `NO_PROXY`에 넣는다(안 그러면 Chromium만 연결이 끊긴다). 브라우저로 들어오기, 보던 화면으로 돌아오기, 로그아웃 뒤 비밀번호를 다시 묻는지, Synopsis에 같은 아이디가 있을 때, 계정을 막은 뒤 쓰던 사람이 나가지는지, 서버를 껐을 때 아무도 나가지 않는지 해 본다.

## 문서 읽기(`papers.py`)를 건드렸을 때

시험의 파일은 손으로 만든 작은 것이라 부족하다. 한글과 워드가 실제로 저장한 파일로도 본다. 공개된 hwpx 모음은 python-hwpx, hwpxlib 레포에 있다. 뽑은 글을 XML의 글자와 견주고, 표의 칸, 변경 추적, 메모, 위첨자가 있는 파일은 직접 읽는다. 사람의 실제 문서는 쓰지 않는다.

## 눈으로 볼 것

1440px와 390px, 밝은 화면과 어두운 화면, 글자 ‘아주 크게’에서 목록, 녹음, 기록 화면을 캡처해 직접 본다. 볼 만한 기록이 든 서버는 `npm run build` 뒤 `SYNOPSIS_WEB_DIR=web/dist .venv/bin/python tests/serve_demo.py 8901`로 켠다(아이디 `demo`, 비밀번호는 파일 첫머리). 글자 크기와 단추 수는 `npm test`가 재지만, 정돈되어 보이는지는 캡처를 봐야 안다.
