"""Talks to a local language model server over the OpenAI chat API."""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future
from typing import Any

import httpx

from ..config import Config
from ..netguard import PublicAddressError, require_private
from .grammar import grammar

SLOW = "정리 모델이 답하지 않습니다. 잠시 뒤에 다시 해 보고, 되풀이되면 관리자에게 모델 서버가 느린지 확인해 달라고 하세요."


class WriterError(RuntimeError):
    pass


class Writer:
    def __init__(self, cfg: Config):
        self._cfg = cfg
        headers = {"Authorization": f"Bearer {cfg.llm_key}"} if cfg.llm_key else {}
        self._http = httpx.Client(timeout=httpx.Timeout(self._patience, connect=5), headers=headers, trust_env=False)
        self._llama: bool | None = None  # whether the server is llama.cpp, once it has said so
        self._requests, self._count = 0, threading.Lock()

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
        shape: dict[str, Any] = {
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            }
        }
        body = {
            "model": self._cfg.llm_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": max(1024, int(self._cfg.llm_context * 0.3)),
            "chat_template_kwargs": {"enable_thinking": False},
            # llama.cpp: some models think all the same, and until they stop nothing holds them to the schema
            "reasoning_format": "none",
        }
        problem = ""
        for dense in (self._is_llama(), False):
            try:
                said = json.loads(_strip(self._said(body | ({"grammar": grammar(schema)} if dense else shape))))
                if dense and said.keys() != schema["properties"].keys():  # not held to the grammar
                    raise ValueError
                return said
            except httpx.HTTPStatusError as e:
                problem = f"정리 모델이 오류를 냈습니다 ({e.response.status_code})."
                if e.response.status_code < 500 and not dense:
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
            self._llama = None  # another server may have taken its place
        raise WriterError(problem)

    def _is_llama(self) -> bool:
        if self._llama is None:
            try:
                reply = self._http.get(f"{require_private(self._cfg.llm_url)}/models", timeout=3)
                self._llama = reply.raise_for_status().json()["data"][0].get("owned_by") == "llamacpp"
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, LookupError, TypeError, AttributeError):
                return False  # `ask` says what is wrong
        return self._llama

    @property
    def _patience(self) -> float:
        """Seconds of silence. A request may be silent while the server reads the ones beside it."""
        return self._cfg.llm_timeout * self._cfg.llm_at_once

    def side_by_side[T](
        self, tasks: Iterable[Callable[[], T]], go_on: Callable[[], bool] = lambda: True
    ) -> Iterator[T]:
        """The results in the order of the tasks, a few tasks at a time if the server has room for that. After the
        first, a task begins only while `go_on` says so. What has begun is still handed out."""
        running: deque[Future[T]] = deque()
        begun = False
        for task in tasks:
            if begun and not go_on():
                break
            begun = True
            if self._cfg.llm_at_once == 1:
                yield task()
                continue
            running.append(_begin(task))
            if len(running) >= self._cfg.llm_at_once:
                yield running.popleft().result()
        while running:
            yield running.popleft().result()

    @property
    def busy(self) -> bool:
        """A model on the same machine takes the cores while it writes."""
        return self._requests > 0

    @contextlib.contextmanager
    def _at_work(self) -> Iterator[None]:
        with self._count:
            self._requests += 1
        try:
            yield
        finally:
            with self._count:
                self._requests -= 1

    def _said(self, body: dict[str, Any]) -> str:
        """Takes the answer word by word, so that the time limit is for silence and not for a long answer."""
        url = f"{require_private(self._cfg.llm_url)}/chat/completions"
        with self._at_work(), self._http.stream("POST", url, json=body | {"stream": True}) as reply:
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
                elif time.monotonic() - last > self._patience:  # only signs of life, and no words
                    raise WriterError(SLOW)
            return "".join(said)


def _begin[T](task: Callable[[], T]) -> Future[T]:
    """In a thread that does not keep the server from stopping, unlike those of an executor."""
    future: Future[T] = Future()

    def work() -> None:
        try:
            future.set_result(task())
        except BaseException as e:
            future.set_exception(e)

    threading.Thread(target=work, name="writer", daemon=True).start()
    return future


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
