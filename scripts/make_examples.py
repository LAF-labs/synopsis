"""Turn the example scripts into recordings with synthetic voices, so that no real person is in them.

    python scripts/make_examples.py --voice MODEL_FOLDER examples/*.json

MODEL_FOLDER is sherpa-onnx-supertonic-3-tts-int8-2026-05-11, unpacked from the tts-models release of
sherpa-onnx. Its licence covers the use of the generated sound; the model is not part of this project.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from math import gcd
from pathlib import Path

import numpy as np
import sherpa_onnx
from scipy.signal import resample_poly

RATE = 16000


def voice(folder: Path) -> sherpa_onnx.OfflineTts:
    model = sherpa_onnx.OfflineTtsSupertonicModelConfig(
        duration_predictor=f"{folder}/duration_predictor.int8.onnx",
        text_encoder=f"{folder}/text_encoder.int8.onnx",
        vector_estimator=f"{folder}/vector_estimator.int8.onnx",
        vocoder=f"{folder}/vocoder.int8.onnx",
        tts_json=f"{folder}/tts.json",
        unicode_indexer=f"{folder}/unicode_indexer.bin",
        voice_style=f"{folder}/voice.bin",
    )
    return sherpa_onnx.OfflineTts(
        sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(supertonic=model, num_threads=2))
    )


def speak(tts: sherpa_onnx.OfflineTts, script: dict) -> np.ndarray:
    rng = np.random.default_rng(1)
    sound = []
    for who, text in script["turns"]:
        how = sherpa_onnx.GenerationConfig()
        how.sid, how.num_steps, how.speed = script["voices"][who], 8, 1.1
        how.extra["lang"] = "ko"
        said = tts.generate(text, how)
        k = gcd(RATE, said.sample_rate)
        sound += [np.zeros(int(rng.uniform(0.25, 0.8) * RATE))]
        sound += [resample_poly(np.array(said.samples), RATE // k, said.sample_rate // k)]
    whole = np.concatenate([*sound, np.zeros(RATE // 2)])
    return whole / np.abs(whole).max() * 0.6 + rng.normal(0, 0.0015, len(whole))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("scripts", nargs="+", type=Path)
    parser.add_argument("--voice", required=True, type=Path)
    args = parser.parse_args()
    tts = voice(args.voice)
    for path in args.scripts:
        sound = (speak(tts, json.loads(path.read_text())) * 32767).astype("<i2").tobytes()
        encode = ["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-b:a", "40k"]
        subprocess.run([*encode, str(path.with_suffix(".mp3"))], input=sound, check=True)
        print(path.with_suffix(".mp3"))


if __name__ == "__main__":
    main()
