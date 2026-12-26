# 설치와 운영

## 장비

음성 처리는 CPU로 됩니다. 정리를 쓰는 언어 모델이 장비를 정합니다.

| 장비 | 2분 대화를 처리한 시간 |
|---|---|
| CPU 4코어, 정리 모델 4B (Q4) | 전체 6~13분. 대부분 정리에 걸린 시간 |
| GPU | 아직 재지 못했습니다 |

한 시간짜리 시험 회의는 같은 CPU 장비에서 받아쓰기에 40분, 정리에 46분, 대목 소제목에 74분이 걸렸습니다. 긴 대화를 자주 다루면 GPU가 필요합니다.

그 뒤에 처리 순서와 방법을 바꿔 더 빨라졌습니다. 같은 급의 CPU 4코어에서 예시 대화를 처리한 시간입니다. 한 시간짜리로는 다시 재지 못했습니다.

| 대화 | 받아쓰기 | 정리까지 | 다시 듣기와 소제목까지 |
|---|---|---|---|
| 회의 2분 | 46초 → 35초 | 310초 → 169초 | 405초 → 276초 |
| 법률 상담 2분 14초 | 48초 → 31초 | 263초 → 162초 | 358초 → 253초 |

마이크로 녹음하면 끝나기 전에 받아쓰기를 시작합니다. 같은 장비에서 예시 대화를 실제 속도로 녹음한 결과입니다.

| 녹음 | 끝낸 뒤 받아쓰기가 끝날 때까지 | 녹음 중 자막이 뜨기까지(평균) |
|---|---|---|
| 회의 2분 | 49초 → 28초 | 3.4초 → 3.4초 |
| 예시 세 대화를 이어 6분 | 139초 → 77초 | 3.9초 → 3.6초 |

자막이 먼저이므로, 장비가 바쁘거나 정리 모델이 글을 쓰는 동안은 쉽니다. 그만큼 덜 빨라집니다. pyannote로 화자를 나누면 미리 하지 않습니다.

3시간짜리 녹음을 처리할 때 서버가 쓴 메모리는 약 2.2GB였습니다(모델을 뺀 값).

위의 구성은 시험용입니다. 실제로 쓰려면 GPU와 더 큰 모델이 필요하다고 봅니다. 4B 모델은 뜻을 바꿔 적는 일이 있었습니다.

## Docker로 설치

> CPU 4코어에서 이미지 빌드에 6분 30초가 걸렸고, 띄워서 예시 대화의 받아쓰기와 정리까지 확인했습니다. 이때 바탕 이미지는 `python:3.12-slim`(Debian) 대신 Ubuntu 24.04였고, 언어 모델 컨테이너는 같은 llama.cpp를 직접 담은 것이었습니다. GPU 설정은 확인하지 못했습니다.

```bash
cd deploy
cp .env.example .env       # 접속할 이름과 모델 파일 이름을 적습니다
mkdir -p llm               # GGUF 모델 파일을 여기에 넣습니다
docker compose build
docker compose run --rm models   # 음성 모델 내려받기 (인터넷 필요)
docker compose up -d
```

정리를 쓰는 모델이 이미 다른 장비에 있으면 `.env`에서 `COMPOSE_PROFILES=relay` 쪽의 세 줄을 씁니다. 기록을 다루는 컨테이너는 그때도 바깥 네트워크에 직접 닿지 않고, 적어 둔 사내 주소로만 이어집니다.

`https://<SYNOPSIS_HOST>`로 접속해 바로 관리자를 만드세요.

사내용 인증서라 처음에는 브라우저가 경고합니다. `docker compose cp door:/data/caddy/pki/authorities/local/root.crt .`로 꺼낸 인증서를 PC와 휴대폰에 신뢰하는 인증서로 등록하면 사라집니다.

**인터넷이 없는 곳**에는 인터넷이 되는 PC에서 위의 `models`까지 한 뒤 이미지와 음성 모델을 파일로 옮깁니다. `.env`까지 채운 `deploy` 폴더와 그 안의 GGUF 모델 파일도 함께 옮깁니다. 두 장비의 CPU 종류(x86-64나 ARM64)가 같아야 합니다. 명령은 Linux나 macOS의 터미널, Windows에서는 WSL에서 실행합니다. PowerShell에서는 모델 파일이 깨집니다.

```bash
# 인터넷이 되는 PC
docker compose pull --ignore-buildable
docker save -o images.tar $(docker compose config --images | sort -u)
docker compose run --rm -T models tar c -C /models . > models.tar
# 설치할 서버
docker load -i images.tar
docker compose run --rm -T models tar x -C /models < models.tar
docker compose up -d
```

## Docker 없이

[README](../README.md#켜-보기)대로 설치한 뒤:

```bash
.venv/bin/synopsis cert synopsis.local 192.168.0.10   # 사내용 인증서
.venv/bin/synopsis serve --host 0.0.0.0 --port 443 --cert synopsis.crt --key synopsis.key
```

PyPI의 sherpa-onnx 2.0.4에는 Nemotron 화자 구분이 들어 있지 않습니다. 그때는 저절로 pyannote를 씁니다. 시험 대화에서 더 빠르고 정확했던 Nemotron을 쓰려면 [Dockerfile](../deploy/Dockerfile)에 적힌 커밋으로 빌드하세요. 한 시간짜리 4명 회의를 CPU 4코어에서 나눌 때 Nemotron은 43초에 4명으로, pyannote는 21분에 16명으로 나눴습니다. pyannote로 긴 대화를 다룰 때는 사람 수를 직접 골라 주세요.

## 회사 계정으로 로그인

Active Directory나 다른 LDAP 서버의 아이디와 비밀번호로 들어올 수 있습니다. 처음 로그인할 때 계정이 ‘사용자’ 권한으로 생기고, 관리자 권한은 관리 화면에서 줍니다. 처음 만든 관리자 계정은 그대로 쓰므로 지우지 마세요. 회사에 같은 아이디가 있으면 Synopsis의 계정이 먼저입니다.

- Docker: `.env.example`의 `LDAP_` 항목을 채우고, 인증서를 `deploy/certs/ldap.crt`에 넣습니다.
- Docker 없이: `pip install '.[ldap]'` 뒤에 아래의 `SYNOPSIS_LDAP_` 항목을 정합니다.

이어졌는지는 관리 화면의 ‘상태’에서 확인합니다.

### 통합 로그인 서버(OIDC)

회사에 Keycloak이나 AD FS처럼 OpenID Connect를 쓰는 로그인 서버가 건물 안에 있으면 그 화면에서 로그인하고 들어올 수 있습니다. Keycloak 26으로 시험했습니다. LDAP과 함께 쓸 수는 없으니 하나만 고르세요. 나중에 바꾸면 같은 사람도 새 계정이 되어 전 기록을 보지 못합니다.

구글이나 마이크로소프트의 인터넷 로그인은 외부 주소라서 잇지 않습니다. 사용자의 PC도 로그인 서버에 닿아야 합니다.

1. 로그인 서버에 비밀 값이 있는 클라이언트(confidential client)를 하나 만듭니다. 돌아올 주소는 `https://접속할이름/api/company/back`, 로그아웃 뒤 돌아올 주소는 `https://접속할이름/`입니다.
2. Synopsis를 써도 되는 사람을 로그인 서버에서 정합니다. 정하지 않으면 그 서버에 계정이 있는 모두가 들어올 수 있습니다.
3. Docker에서는 `.env.example`의 `OIDC_` 항목을 채우고 인증서를 `deploy/certs/oidc.crt`에 넣습니다. Docker 없이 쓰면 아래의 `SYNOPSIS_OIDC_` 항목을 정합니다.

## 설정

모두 환경 변수입니다. Docker에서는 `deploy/.env`에 적습니다. 폴더와 화면의 위치, `SYNOPSIS_INSECURE_HTTP`, `SYNOPSIS_ALLOW_PUBLIC_MODELS`는 Docker에서 정해져 있어 바꿀 수 없습니다. 회사 계정은 `.env.example`의 `LDAP_`, `OIDC_` 항목을 씁니다.

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `SYNOPSIS_DATA_DIR` | `./data` | 기록을 두는 곳 |
| `SYNOPSIS_KEY_FILE` | `데이터 폴더/master.key` | 열쇠 파일. 다른 디스크를 권합니다 |
| `SYNOPSIS_MODELS_DIR` | `./models` | 음성 모델 |
| `SYNOPSIS_WEB_DIR` | `./web/dist` | 빌드한 화면 |
| `SYNOPSIS_LLM_URL` | `http://127.0.0.1:8080/v1` | 언어 모델 서버 (OpenAI 방식, JSON 스키마 응답 지원) |
| `SYNOPSIS_LLM_MODEL`, `SYNOPSIS_LLM_KEY` | `local`, 없음 | 모델 이름과 접속 키 |
| `SYNOPSIS_LLM_CONTEXT` | `16384` | 모델이 한 번에 읽는 길이. 크면 긴 대화를 나누지 않고 정리합니다 |
| `SYNOPSIS_LLM_AT_ONCE` | `1` | 긴 대화의 여러 부분을 모델에 함께 묻는 수. 아래 ‘긴 대화를 빨리 정리하기’를 보세요 |
| `SYNOPSIS_LLM_TIMEOUT` | `900` | 모델이 이만큼 아무 말이 없으면 그만 기다림(초) |
| `SYNOPSIS_ASR` | `whisper` | `whisper`, `qwen3`, `openai`(GPU 전사 서버) |
| `SYNOPSIS_ASR_URL`, `SYNOPSIS_ASR_MODEL` | 없음, `whisper-large-v3` | `openai`일 때의 서버 |
| `SYNOPSIS_ASR_AT_ONCE` | `4` | 함께 받아쓰는 조각 수. 하나 늘 때마다 메모리를 약 250MB 더 씁니다. 이 장비에서 받아쓸 때는 누가 녹음하는 동안 하나씩만 합니다 |
| `SYNOPSIS_SECOND` | `auto` | 숫자를 다시 들을 모델. `auto`는 받아쓰기에 쓰지 않은 쪽, 그 밖에 `whisper`, `qwen3`, `off` |
| `SYNOPSIS_LDAP_URL` | 없음 | 회사 계정 서버. `ldaps://dc.corp.local`. 암호화하지 않는 `ldap://`는 받지 않습니다 |
| `SYNOPSIS_LDAP_BASE`, `SYNOPSIS_LDAP_USER`, `SYNOPSIS_LDAP_PASSWORD` | 없음 | 찾을 곳과 조회 계정 |
| `SYNOPSIS_LDAP_FILTER` | `(&(objectClass=user)(sAMAccountName={login}))` | 들어올 수 있는 사람. Active Directory가 아니면 `(&(objectClass=inetOrgPerson)(uid={login}))`처럼 바꿉니다 |
| `SYNOPSIS_LDAP_CA` | 서버의 기본 목록 | 계정 서버의 인증서를 발급한 기관의 인증서 파일 |
| `SYNOPSIS_OIDC_ISSUER` | 없음 | 통합 로그인 서버. `https://sso.corp.local/realms/corp`. 서버가 말하는 issuer와 글자까지 같아야 합니다 |
| `SYNOPSIS_OIDC_CLIENT`, `SYNOPSIS_OIDC_SECRET` | 없음 | 그 서버에 만든 클라이언트의 이름과 비밀 값 |
| `SYNOPSIS_OIDC_SCOPES` | `openid profile` | 갱신 토큰을 따로 청해야 주는 서버이면 `openid profile offline_access` |
| `SYNOPSIS_OIDC_CA` | 서버의 기본 목록 | 통합 로그인 서버의 인증서를 발급한 기관의 인증서 파일 |
| `SYNOPSIS_DIARIZER` | `auto` | `nemotron`, `pyannote` |
| `SYNOPSIS_THREADS` | 코어 수 - 1 | 음성 처리에 쓰는 스레드 |
| `SYNOPSIS_SESSION_HOURS` | `10` | 쓰지 않을 때 로그인이 끝나는 시간 |
| `SYNOPSIS_TIMEZONE` | `Asia/Seoul` | 내보낸 문서에 적는 시각의 기준 |
| `SYNOPSIS_MAX_UPLOAD_MB` | `2048` | 올릴 수 있는 파일 크기 |
| `SYNOPSIS_INSECURE_HTTP` | `0` | HTTPS 없이 localhost에서 시험할 때만 `1` |
| `SYNOPSIS_ALLOW_PUBLIC_MODELS` | `0` | 외부 모델 서버를 허용합니다. 대화가 밖으로 나갑니다 |

### 긴 대화를 빨리 정리하기

긴 대화는 여러 부분으로 나눠 정리합니다. 모델 서버가 요청 여러 개를 함께 받을 수 있으면 `SYNOPSIS_LLM_AT_ONCE`를 그 수로 올리세요.

- vLLM: 그대로 여러 요청을 받습니다.
- llama.cpp: `-np`를 같은 수로, `-c`를 `SYNOPSIS_LLM_CONTEXT`의 그 수만큼 곱한 값으로 켭니다. 메모리를 그만큼 더 씁니다. Docker에서는 `.env`에 `SYNOPSIS_LLM_AT_ONCE=4`와 `WRITER_CONTEXT=65536`을 함께 적습니다. 하나만 적으면 빨라지지 않습니다.

GPU가 있는 서버에 맞는 설정입니다. 서버가 받을 수 있는 것보다 크게 적으면 빨라지지 않고, 녹음하면서 쓰는 소제목과 번역이 늦어집니다.

## 돌보기

- **백업:** `synopsis backup /백업/synopsis-날짜.tar`. 켜 둔 채로 해도 됩니다. 열쇠 파일은 들어 있지 않으니 따로 보관하세요.
- **되살리기:** 서버를 끄고, 빈 데이터 폴더에 백업을 풀고, 열쇠 파일을 제자리에 두고 켭니다.
- **관리자 비밀번호를 잊었을 때:** 서버에서 `synopsis password 아이디`.
- **판 올리기:** 백업하고, 새 판을 설치하고, 켭니다. 데이터베이스는 저절로 바뀝니다.
- **바로 전 판으로 되돌리기:** 서버를 끄고, 전 판을 설치하고, 켭니다. 데이터베이스는 그대로 두면 되고, 새 판에서 만든 기록도 남습니다. 백업을 되살리는 것은 데이터가 망가졌을 때만 합니다. 되살리면 백업한 뒤의 기록이 사라집니다. 되돌려 쓰는 동안에는 새 판이 고친 문제가 다시 나타납니다.
- **살아 있는지 보기:** `GET /api/health`. 모델과 디스크 상태는 관리 화면의 ‘상태’에 있습니다.
