"""Speech to text: an engine, and the single queue in front of it."""

from __future__ import annotations

import heapq
import io
import itertools
import re
import threading
import time
import wave
from collections.abc import Sequence
from concurrent.futures import Future
from typing import Protocol

import httpx
import numpy as np

from ..audio import RATE
from ..config import Config
from ..netguard import require_private
from .models import model_path

LIVE, BATCH, AHEAD, SECOND = range(4)  # a conversation going on right now is always served first
LULL = 8  # seconds: the next piece of live speech is likely to come within them
SOON = 3  # seconds: captions that take longer leave no room for anything else
QUIET = 30  # seconds without sound from a microphone after which recordings may take the whole machine

# Whisper makes these up when it is given near silence.
_INVENTED = {
    "시청해주셔서감사합니다",
    "구독과좋아요부탁드립니다",
    "다음영상에서만나요",
    "감사합니다시청해주셔서",
    "이영상은유료광고를포함하고있습니다",
    "끝까지시청해주셔서감사합니다",
    "영상시청해주셔서감사합니다",
}
_INVENTED_STARTS = ("한글자막by", "자막제공")


class Engine(Protocol):
    name: str

    def transcribe(self, samples: np.ndarray, terms: Sequence[str], other_language: str = "") -> str:
        """`other_language`: a code such as `en` when people speak that as well as Korean."""
        ...


class Whisper:
    name = "Whisper large-v3-turbo"

    def __init__(self, cfg: Config):
        import sherpa_onnx

        folder = model_path(cfg.models_dir, "whisper").parent
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(folder / "turbo-encoder.int8.onnx"),
            decoder=str(folder / "turbo-decoder.int8.onnx"),
            tokens=str(folder / "turbo-tokens.txt"),
            language="ko",
            num_threads=cfg.threads,
        )

    def transcribe(self, samples: np.ndarray, terms: Sequence[str], other_language: str = "") -> str:
        stream = self._recognizer.create_stream()
        # The default of 6 tokens a second cuts Korean sentences short: Korean needs more tokens than English.
        stream.set_option("max_tokens_per_second", "25")
        if other_language:
            stream.set_option("language", "")
            stream.set_option("language_candidates", f"ko,{other_language}")
        stream.accept_waveform(RATE, samples)
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()


class Qwen3:
    name = "Qwen3-ASR 0.6B"

    def __init__(self, cfg: Config):
        import sherpa_onnx

        folder = model_path(cfg.models_dir, "qwen3").parent
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=str(folder / "conv_frontend.onnx"),
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            tokenizer=str(folder / "tokenizer"),
            num_threads=cfg.threads,
            max_new_tokens=400,
        )

    def transcribe(self, samples: np.ndarray, terms: Sequence[str], other_language: str = "") -> str:
        stream = self._recognizer.create_stream()
        if not other_language:
            stream.set_option("language", "Korean")
        if terms:
            stream.set_option("hotwords", ",".join(terms[:100]))
        stream.accept_waveform(RATE, samples)
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()


class OpenAICompatible:
    """A GPU speech server in the same network, such as vLLM or Speaches."""

    def __init__(self, cfg: Config):
        self._url, self._model = cfg.asr_url, cfg.asr_model
        self.name = f"{cfg.asr_model} ({cfg.asr_url})"
        require_private(self._url)
        self._http = httpx.Client(timeout=300, trust_env=False)

    def transcribe(self, samples: np.ndarray, terms: Sequence[str], other_language: str = "") -> str:
        wav = io.BytesIO()
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        data = {"model": self._model, "response_format": "json", "temperature": "0"}
        if not other_language:
            data["language"] = "ko"
        if terms:
            data["prompt"] = ", ".join(terms[:60])
        reply = self._http.post(
            f"{require_private(self._url)}/audio/transcriptions",
            data=data,
            files={"file": ("speech.wav", wav.getvalue(), "audio/wav")},
        )
        reply.raise_for_status()
        return str(reply.json()["text"]).strip()


# Whisper can get stuck on a sentence and write it over and over. People repeat themselves too, but not that fast.
FASTEST = 12  # letters in a second
_STUCK = re.compile(r"(\S.{5,}?)([.?!]?)(?:\s*\1[.?!]?){2,}")
_LOOP = re.compile(r"(\S.{5,}?)([.?!]?)(?:\s*\1[.?!]?){4,}")  # five times over is a loop at any speed
ENGINES = {"whisper": Whisper, "qwen3": Qwen3, "openai": OpenAICompatible}


def clean(text: str, seconds: float) -> str:
    """Drop the sentences a speech model is known to invent when nobody speaks."""
    bare = "".join(c for c in text if c.isalnum()).lower()
    if not bare or (seconds < 4 and (bare in _INVENTED or bare.startswith(_INVENTED_STARTS))):
        return ""
    text = (_STUCK if len(bare) > FASTEST * seconds else _LOOP).sub(r"\1\2", text)
    return " ".join(text.split())


class Desk:
    """Owns the engine and serves requests, live speech before recordings.

    One piece alone cannot keep the cores busy, so recordings are written down several pieces at a time. While
    people record here it is one at a time, or their captions would come late. The library allows one recognizer
    to be used by several threads.
    """

    def __init__(self, cfg: Config):
        self._cfg = cfg
        self._engine: Engine | None = None
        self._second: Engine | None = None
        self._waiting: list[tuple] = []  # a heap
        self._order = itertools.count()
        self._news = threading.Condition()  # guards the heap and the counts below
        self._threads = 0
        self._hand = dict.fromkeys((LIVE, BATCH, AHEAD, SECOND), 0)  # pieces in hand
        self._sound_at = -float(QUIET)
        self._live_at = -float(LULL)  # when a piece of live speech was last done
        self._live_took = 0.0  # and how long it had taken
        self._elsewhere = cfg.asr == "openai"  # the first model runs on another machine
        # Loading takes a while, and a live recording must not wait for it or for the other model
        self._load, self._load_second = threading.Lock(), threading.Lock()

    @property
    def engine(self) -> Engine:
        with self._load:
            if self._engine is None:
                self._engine = ENGINES[self._cfg.asr](self._cfg)
            return self._engine

    @property
    def second(self) -> Engine | None:
        """Another model for the same sound: two models seldom mishear a number in the same way."""
        choice = self._cfg.second
        if choice == "off":
            return None
        if choice == "auto":
            choice = "whisper" if self._cfg.asr == "qwen3" else "qwen3"
        with self._load_second:
            if self._second is None:
                self._second = ENGINES[choice](self._cfg)
            return self._second

    def submit(
        self, samples: np.ndarray, terms: Sequence[str] = (), priority: int = BATCH, other_language: str = ""
    ) -> Future[str]:
        """Priority SECOND asks the second model."""
        future: Future[str] = Future()
        with self._news:
            heapq.heappush(
                self._waiting,
                (priority, next(self._order), future, samples, tuple(terms), other_language, time.monotonic()),
            )
            if self._threads <= self._cfg.asr_at_once:  # one more than recordings may take: it is left for live speech
                self._threads += 1
                threading.Thread(target=self._work, name=f"speech-{self._threads}", daemon=True).start()
            self._news.notify_all()
        return future

    def recording(self) -> None:
        """Somebody records: sound came in just now, spoken or not."""
        self._sound_at = time.monotonic()

    def _may_begin(self, priority: int) -> bool:
        if priority == LIVE:
            return True
        others = self._hand[BATCH] + self._hand[AHEAD] + self._hand[SECOND]
        if time.monotonic() - self._sound_at > QUIET or (self._elsewhere and priority != SECOND):
            return others < self._cfg.asr_at_once
        if priority == AHEAD and not self._elsewhere:
            # It fits in right after a caption, if that one came in time, or while nobody speaks
            ago = time.monotonic() - self._live_at
            if ago < LULL and (ago > 1 or self._live_took > SOON):
                return False
        return not others and (self._elsewhere or not self._hand[LIVE])

    def _next(self) -> tuple:
        with self._news:
            while not (self._waiting and self._may_begin(self._waiting[0][0])):
                self._news.wait(1 if self._waiting else None)  # nobody tells when it has become quiet
            self._hand[self._waiting[0][0]] += 1
            return heapq.heappop(self._waiting)

    def _work(self) -> None:
        while True:
            self._serve(*self._next())  # keeps nothing: a piece holds on to the sound of its whole recording

    def _serve(
        self,
        priority: int,
        _: int,
        future: Future[str],
        samples: np.ndarray,
        terms: Sequence[str],
        other_language: str,
        asked: float,
    ) -> None:
        try:
            if not future.set_running_or_notify_cancel():
                return
            engine = self.second if priority == SECOND else self.engine
            text = engine.transcribe(samples, terms, other_language)
            future.set_result(clean(text, len(samples) / RATE))
        except BaseException as e:
            future.set_exception(e)
        finally:
            with self._news:
                self._hand[priority] -= 1
                if priority == LIVE:
                    self._live_at = time.monotonic()
                    self._live_took = self._live_at - asked
                self._news.notify_all()
