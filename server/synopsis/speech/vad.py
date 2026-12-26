"""Finds the stretches with speech in them."""

from __future__ import annotations

import numpy as np

from ..audio import RATE
from ..config import Config
from .models import model_path

WINDOW = 512
FINAL_SECONDS, FINAL_SILENCE = 20, 0.3  # how the final pass listens


class Ear:
    """Streaming voice detector. Feed audio, collect finished stretches."""

    def __init__(self, cfg: Config, max_seconds: float, silence: float = 0.6):
        import sherpa_onnx as so

        config = so.VadModelConfig()
        config.silero_vad.model = str(model_path(cfg.models_dir, "vad"))
        config.silero_vad.threshold = 0.4
        config.silero_vad.min_silence_duration = silence
        config.silero_vad.min_speech_duration = 0.2
        config.silero_vad.max_speech_duration = max_seconds
        config.sample_rate = RATE
        self._vad = so.VoiceActivityDetector(config, buffer_size_in_seconds=max(60, max_seconds * 2))
        self._rest = np.zeros(0, np.float32)

    def feed(self, samples: np.ndarray) -> list[tuple[int, np.ndarray]]:
        """Returns (first sample, samples) for every stretch that ended."""
        data = np.concatenate([self._rest, samples])
        whole = len(data) // WINDOW * WINDOW
        out: list[tuple[int, np.ndarray]] = []
        for i in range(0, whole, WINDOW):
            self._vad.accept_waveform(data[i : i + WINDOW])
            out += self._collect()
        self._rest = data[whole:]
        return out

    def finish(self) -> list[tuple[int, np.ndarray]]:
        self._vad.flush()
        return self._collect()

    @property
    def speaking(self) -> bool:
        return bool(self._vad.is_speech_detected())

    def _collect(self) -> list[tuple[int, np.ndarray]]:
        out = []
        while not self._vad.empty():
            front = self._vad.front
            out.append((front.start, np.array(front.samples, np.float32)))
            self._vad.pop()
        return out


def voiced(cfg: Config, samples: np.ndarray) -> list[tuple[int, int]]:
    ear = Ear(cfg, FINAL_SECONDS, FINAL_SILENCE)
    found = [s for i in range(0, len(samples), RATE * 30) for s in ear.feed(samples[i : i + RATE * 30])]
    return spans(found + ear.finish())


def spans(found: list[tuple[int, np.ndarray]]) -> list[tuple[int, int]]:
    """Start and end in ms."""
    return [(start * 1000 // RATE, (start + len(s)) * 1000 // RATE) for start, s in found]
