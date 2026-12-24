# Synopsis

**녹음하고, 받아쓰고, 정리하는 일을 건물 안에서 끝냅니다.**

내부 회의, 환자 진료, 법률 상담처럼 밖으로 내보낼 수 없는 대화를 위한 서비스입니다. 음성도 글도 이 서버를 떠나지 않습니다. 브라우저만 있으면 PC와 휴대폰에서 쓸 수 있습니다.

> English: *Synopsis* records, transcribes and writes up sensitive conversations entirely on your own hardware. Every line of a note links to the words it came from, and a person signs it off. The interface and the prompts are in Korean. [Apache-2.0](LICENSE).

![정리와 원문을 나란히 놓은 기록 화면](docs/images/record.png)

## 무엇이 다른가

- **근거가 붙은 정리.** 정리한 줄을 누르면 그 말을 한 곳이 형광펜으로 표시되고, 바로 들을 수 있습니다.
- **사람이 끝내는 기록.** 줄마다 확인 표시를 합니다. 원문에 없는 숫자나 약 이야기가 정리에 들어가면 그 줄에 경고를 붙입니다.
- **훑어보는 원문.** 이야기가 바뀌는 곳마다 소제목과 요점을 붙입니다. 녹음하는 동안에도 나옵니다.
- **물어보기.** 녹음하는 중에도, 끝난 뒤에도, 폴더에 모은 여러 기록에도 묻습니다. 답마다 어느 말에서 왔는지 보여 줍니다.
- **녹음 하나로 여러 문서.** 회의록 말고도 한쪽 보고, 확인 메일, 상대에게 줄 안내문을 만듭니다. 상대에게 줄 글은 사람이 확인한 줄로만 씁니다.
- **외국어가 섞인 대화.** 양쪽 말을 서로 옮겨 나란히 보여 주고, 상대가 읽도록 큰 글자로 띄울 수 있습니다.
- **필요한 만큼만 공유.** 정리만 보여 주거나, 원문까지 보여 주거나, 고치게 합니다. 폴더째 함께 쓸 수도 있습니다.
- **하는 일에 맞는 양식.** 회의, 진료, 법률 상담, 면담 양식이 들어 있고, 직접 만들 수도 있습니다.
- **끊겨도 남는 녹음.** 네트워크가 끊기면 브라우저가 소리를 들고 있다가 다시 이어지면 옮깁니다.
- **잠긴 보관.** 음성과 글을 암호화해서 저장합니다. 관리자도 공유받지 않은 기록은 화면에서 볼 수 없고, 누가 무엇을 열었는지 남습니다.

## 켜 보기

필요한 것: Python 3.12, Node 22, ffmpeg, 그리고 OpenAI 방식의 채팅 API를 여는 언어 모델 서버(llama.cpp, vLLM, Ollama 등).

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e .
(cd web && npm ci && npm run build)
.venv/bin/synopsis models                       # 음성 모델. 풀면 약 1.2GB, 처음 한 번만
export SYNOPSIS_LLM_URL=http://127.0.0.1:8080/v1
SYNOPSIS_INSECURE_HTTP=1 .venv/bin/synopsis serve  # http://localhost:8800
```

처음 접속한 사람이 관리자가 됩니다. 여러 사람이 쓰는 설치 방법은 [docs/INSTALL.md](docs/INSTALL.md)에 있습니다.

## 어떻게 움직이나

```
브라우저 ──(녹음)──▶ 서버 ─▶ 말소리 찾기 ─▶ 화자 나누기 ─▶ 받아쓰기 ─▶ 정리 ─▶ 사람이 확인
                      │      Silero VAD     Nemotron 3      Whisper     언어 모델
                      └─▶ 암호화한 보관 (SQLCipher, AES-256-GCM)
```

받아쓰기와 정리 모델은 [설정](docs/INSTALL.md#설정)으로 바꿀 수 있습니다. 모델 서버의 주소가 외부 주소이면 연결을 거부합니다.

## 시험해 본 결과와 한계

그래픽카드가 없는 4코어 서버에서 잰 값입니다.

| 무엇을 | 결과 |
|---|---|
| 받아쓰기, 사람이 읽은 문장 24개(FLEURS 한국어, 5분) | Whisper turbo 글자 오류율 2.4%, Qwen3-ASR 0.6B 4.1% |
| 받아쓰기, 합성 음성 대화 3건([examples](examples)) | 글자 오류율 4.6~7.6% (숫자를 다르게 적은 것도 오류로 셈) |
| 화자 나누기, 같은 대화 3건 | 2~4명, 모든 발언의 화자를 맞힘 |

- 사람들이 실제로 나눈 대화로는 아직 재지 못했습니다. 말이 겹치거나 마이크가 멀면 더 많이 틀립니다.
- 목소리가 아주 비슷한 두 사람은 한 사람으로 합쳐질 수 있습니다. 화면에서 고칠 수 있습니다.
- 작은 언어 모델은 정리를 틀리기도 합니다. 시험에서도 “아침 드시지 말고”를 약을 먹지 말라는 뜻으로 적은 적이 있고, “lower back”을 하복부로 번역한 적도 있습니다. 경고는 숫자, 약, 부정 표현만 살피므로 **모든 줄은 사람이 확인해야 합니다.**
- 의료 기기나 법률 서비스가 아닙니다. 녹음과 보관이 법에 맞는지는 쓰는 기관이 확인해야 합니다.

## 문서

[제품 원칙](docs/PRODUCT.md) · [디자인 시스템](docs/DESIGN.md) · [보안](docs/SECURITY.md) · [설치와 운영](docs/INSTALL.md) · [함께 만들기](CONTRIBUTING.md)

## 라이선스

[Apache-2.0](LICENSE). 함께 쓰는 모델과 글꼴의 라이선스는 [NOTICE](NOTICE)에 있습니다.
