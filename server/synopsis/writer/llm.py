"""Talks to a local language model server over the OpenAI chat API."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx

from ..config import Config
from ..netguard import PublicAddressError, require_private

SLOW = "정리 모델이 답하지 않습니다. 잠시 뒤에 다시 해 보고, 되풀이되면 관리자에게 모델 서버가 느린지 확인해 달라고 하세요."


class WriterError(RuntimeError):
    pass


class Writer:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        headers = {"Authorization": f"Bearer {cfg.llm_key}"} if cfg.llm_key else {}
        self._http = httpx.Client(timeout=httpx.Timeout(cfg.llm_timeout, connect=5), headers=headers, trust_env=False)

    @property
    def budget(self) -> int:
        """Characters of transcript that fit in one request, leaving room for the form and the answer.

        Korean takes roughly one token per 1.5 characters with current models; 1.1 is on the safe side.
        """
        return max(2000, int((self._cfg.llm_context * 0.62 - 900) * 1.1))

    def ready(self) -> str | None:
        """None when the server answers, otherwise what is wrong."""
        try:
            self._http.get(f"{require_private(self._cfg.llm_url)}/models", timeout=3).raise_for_status()
        except (httpx.HTTPError, ConnectionError, RuntimeError) as e:
            return str(e) or type(e).__name__
        return None

    def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        """One request whose answer must match the schema."""
        body = {
            "model": self._cfg.llm_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": max(1024, int(self._cfg.llm_context * 0.3)),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
            "chat_template_kwargs": {"enable_thinking": False},
            # llama.cpp: some models think all the same, and until they stop nothing holds them to the schema
            "reasoning_format": "none",
        }
        problem = ""
        for _ in range(2):
            try:
                return json.loads(_strip(self._said(body)))
            except httpx.HTTPStatusError as e:
                problem = f"정리 모델이 오류를 냈습니다 ({e.response.status_code})."
                if e.response.status_code < 500:
                    break
            except PublicAddressError as e:
                raise WriterError(str(e)) from e
            except httpx.ReadTimeout as e:
                raise WriterError(SLOW) from e
            except (httpx.HTTPError, ConnectionError) as e:
                raise WriterError("정리 모델에 연결할 수 없습니다. 관리자에게 모델 서버를 확인해 달라고 하세요.") from e
            except (ValueError, KeyError, IndexError):
                problem = "정리 모델의 답을 읽을 수 없습니다."
                body["temperature"] = 0.4
        raise WriterError(problem)

    def _said(self, body: dict[str, Any]) -> str:
        """Takes the answer word by word, so that the time limit is for silence and not for a long answer."""
        url = f"{require_private(self._cfg.llm_url)}/chat/completions"
        with self._http.stream("POST", url, json=body | {"stream": True}) as reply:
            reply.raise_for_status()
            if "event-stream" not in reply.headers.get("content-type", ""):  # a server that answers all at once
                return json.loads(reply.read())["choices"][0]["message"]["content"] or ""
            said, last = [], time.monotonic()
            for line in _lines(reply):
                data = line.removeprefix("data:").strip()
                words = ""
                if line.startswith("data:") and data != "[DONE]":
                    event = json.loads(data)
                    if event.get("error"):  # it had said 200 before
                        raise WriterError(
                            "정리 모델이 답하다가 오류를 냈습니다. 관리자에게 모델 서버를 확인해 달라고 하세요."
                        )
                    # A report on the use of tokens has no choices
                    words = "".join((c.get("delta") or {}).get("content") or "" for c in event.get("choices") or [])
                if words:
                    said.append(words)
                    last = time.monotonic()
                elif time.monotonic() - last > self._cfg.llm_timeout:  # only signs of life, and no words
                    raise WriterError(SLOW)
            return "".join(said)


def _lines(reply: httpx.Response) -> Iterator[str]:
    """httpx would also split at separators that may stand within the text of an answer."""
    rest = ""
    for text in reply.iter_text():
        *lines, rest = (rest + text).split("\n")
        yield from lines
    yield rest


def _strip(content: str) -> str:
    """Some servers wrap JSON in a thinking block or a code fence."""
    if "</think>" in content:
        content = content.split("</think>", 1)[1]
    start, end = content.find("{"), content.rfind("}")
    return content[start : end + 1]
