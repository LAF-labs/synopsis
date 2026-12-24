"""Where the speech model files are, and where they come from."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


@dataclass(frozen=True)
class Model:
    key: str
    path: str  # file that must exist under the models folder
    url: str
    license: str
    about: str


MODELS = {
    m.key: m
    for m in [
        Model(
            "whisper",
            "sherpa-onnx-whisper-turbo/turbo-encoder.int8.onnx",
            f"{RELEASES}/asr-models/sherpa-onnx-whisper-turbo.tar.bz2",
            "MIT",
            "OpenAI Whisper large-v3-turbo",
        ),
        Model(
            "qwen3",
            "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/encoder.int8.onnx",
            f"{RELEASES}/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2",
            "Apache-2.0",
            "Qwen3-ASR 0.6B",
        ),
        Model("vad", "silero_vad.onnx", f"{RELEASES}/asr-models/silero_vad.onnx", "MIT", "Silero VAD"),
        Model(
            "nemotron",
            "sherpa-onnx-nemotron-3-diarization-int8-2026-12-21/nemotron-3-diarization.int8.onnx",
            f"{RELEASES}/speaker-segmentation-models/sherpa-onnx-nemotron-3-diarization-int8-2026-12-21.tar.bz2",
            "OpenMDW-1.1",
            "NVIDIA Nemotron 3 Diarization",
        ),
        Model(
            "segmentation",
            "sherpa-onnx-pyannote-segmentation-3-0/model.onnx",
            f"{RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
            "MIT",
            "pyannote segmentation 3.0",
        ),
        Model(
            "embedding",
            "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
            f"{RELEASES}/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx",
            "Apache-2.0",
            "3D-Speaker ERes2Net",
        ),
    ]
}


def model_path(models_dir: Path, key: str) -> Path:
    path = models_dir / MODELS[key].path
    if not path.exists():
        raise FileNotFoundError(f"{MODELS[key].about} 모델이 없습니다. `synopsis models`로 내려받으세요. ({path})")
    return path
