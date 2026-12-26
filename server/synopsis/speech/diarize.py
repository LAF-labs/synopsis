"""Who spoke when."""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import sys
from collections.abc import Callable
from typing import Protocol

import numpy as np

from ..audio import RATE
from ..config import Config
from .models import model_path

log = logging.getLogger("synopsis")
FRAME_MS = 20  # resolution of the speaker map
BRIEF = 2000  # ms of speech that are too few to know a voice by
IN_COMMON = 1000  # ms of speech that tell that two speakers are the same

Turn = tuple[int, int, int]  # start ms, end ms, speaker


class Diarizer(Protocol):
    name: str

    def turns(self, samples: np.ndarray, speakers: int, progress: Callable[[float], None]) -> list[Turn]: ...


class Pyannote:
    """Finds the number of speakers by comparing voices over the whole recording."""

    name = "pyannote 3.0 + 3D-Speaker"

    def __init__(self, cfg: Config):
        self._cfg = cfg

    def turns(self, samples: np.ndarray, speakers: int, progress: Callable[[float], None]) -> list[Turn]:
        """In a process of its own: the library would keep every other thread waiting, for minutes in a long talk."""
        models = [str(model_path(self._cfg.models_dir, name)) for name in ("segmentation", "embedding")]
        command = [sys.executable, "-m", __name__, *models, str(self._cfg.threads), str(speakers)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            assert child.stdin and child.stdout
            try:
                with contextlib.suppress(BrokenPipeError):  # what went wrong shows below
                    child.stdin.write(np.ascontiguousarray(samples, np.float32).data)
                    child.stdin.close()
                found = None
                for line in child.stdout:
                    said = json.loads(line)
                    if isinstance(said, list):
                        found = [(a, b, who) for a, b, who in said]
                    else:
                        progress(said)
            finally:
                child.kill()  # no harm when it is done
        if found is None:
            raise RuntimeError("화자를 구분하지 못했습니다. 메모리가 모자라지 않은지 확인해 주세요.")
        return found


def _separate(segmentation: str, embedding: str, threads: int, speakers: int) -> None:
    """What the other process does: sound comes in, progress and then the turns go out."""
    import sherpa_onnx as so

    samples = np.frombuffer(sys.stdin.buffer.read(), np.float32)
    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=segmentation), num_threads=threads
        ),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=embedding, num_threads=threads),
        clustering=so.FastClusteringConfig(num_clusters=speakers or -1, threshold=0.6),
        min_duration_on=0.2,
        min_duration_off=0.4,
    )

    def step(done: int, total: int) -> int:
        print(done / max(1, total), flush=True)
        return 0

    result = so.OfflineSpeakerDiarization(config).process(samples, callback=step)
    turns = [(int(r.start * 1000), int(r.end * 1000), r.speaker) for r in result.sort_by_start_time()]
    print(json.dumps(turns), flush=True)


class Nemotron:
    """Follows up to eight speakers as they speak, so it also works during a recording."""

    name = "NVIDIA Nemotron 3 Diarization"

    def __init__(self, cfg: Config):
        self._cfg = cfg
        self._model = str(model_path(cfg.models_dir, "nemotron"))
        self._threads = cfg.threads

    @staticmethod
    def supported() -> bool:
        import sherpa_onnx as so

        return hasattr(so, "OnlineSpeakerDiarization")

    def follow(self, chunk_ms: int = 720) -> Follower:
        return Follower(self._model, self._threads, chunk_ms)

    def final(self) -> Follower:
        """Slower to answer, and better."""
        return self.follow(27_200)

    def turns(self, samples: np.ndarray, speakers: int, progress: Callable[[float], None]) -> list[Turn]:
        follower = self.final()
        for start in range(0, len(samples), RATE * 10):
            follower.feed(samples[start : start + RATE * 10])
            progress(start / len(samples))
        follower.finish()
        return self.as_many(samples, follower.turns(), speakers, progress)

    def as_many(
        self, samples: np.ndarray, turns: list[Turn], speakers: int, progress: Callable[[float], None]
    ) -> list[Turn]:
        """Made to fit the number of people, if that is known."""
        found = len({t[2] for t in turns})
        try:
            if speakers and found > speakers:
                return merge_voices(self._cfg, samples, turns, speakers)
            if speakers and found < speakers:  # it cannot be told how many there are, the other method can
                return Pyannote(self._cfg).turns(samples, speakers, progress)
        except (FileNotFoundError, RuntimeError) as e:
            log.warning("The number of speakers is not applied: %s", e)
        return turns


def merge_voices(cfg: Config, samples: np.ndarray, turns: list[Turn], speakers: int) -> list[Turn]:
    """Join the voices that sound most alike until as many are left as there were people."""
    import sherpa_onnx as so

    extractor = so.SpeakerEmbeddingExtractor(
        so.SpeakerEmbeddingExtractorConfig(model=str(model_path(cfg.models_dir, "embedding")), num_threads=cfg.threads)
    )

    def voice(speaker: int) -> np.ndarray:
        stream = extractor.create_stream()
        left = RATE * 60  # a minute is plenty
        for a, b, _ in sorted((t for t in turns if t[2] == speaker), key=lambda t: t[0] - t[1]):
            piece = samples[a * RATE // 1000 : b * RATE // 1000][:left]
            stream.accept_waveform(RATE, piece)
            left -= len(piece)
            if left <= 0:
                break
        stream.input_finished()
        if not extractor.is_ready(stream):
            return np.zeros(extractor.dim)
        v = np.asarray(extractor.compute(stream))
        return v / (np.linalg.norm(v) or 1)

    return join_alike(turns, {s: voice(s) for s in {t[2] for t in turns}}, speakers)


def join_alike(turns: list[Turn], voices: dict[int, np.ndarray], speakers: int) -> list[Turn]:
    """A cough or a single word says little about a voice, so those go to whoever spoke next to them."""
    spoken = {s: sum(b - a for a, b, who in turns if who == s) for s in voices}
    into = {s: s for s in voices}
    left = set(voices)
    while len(left) > max(1, speakers):
        gone = min(left, key=lambda s: spoken[s])
        if spoken[gone] < BRIEF or not voices[gone].any():
            keep = _beside(turns, into, gone)
        else:
            one, two = max(
                ((a, b) for a in left for b in left if a < b),
                key=lambda pair: float(voices[pair[0]] @ voices[pair[1]]),
            )
            keep, gone = (one, two) if spoken[one] >= spoken[two] else (two, one)
        spoken[keep] += spoken[gone]
        left.remove(gone)
        into = {s: keep if to == gone else to for s, to in into.items()}
    return [(a, b, into[s]) for a, b, s in turns]


def _beside(turns: list[Turn], into: dict[int, int], speaker: int) -> int:
    """Who spoke closest to this speaker's words."""
    mine = [(a, b) for a, b, s in turns if into[s] == speaker]
    others = [(a, b, into[s]) for a, b, s in turns if into[s] != speaker]
    return min(others, key=lambda t: min(max(a - t[1], t[0] - b) for a, b in mine))[2]


class Follower:
    """Streaming speaker map for one recording."""

    def __init__(self, model: str, threads: int, chunk_ms: int):
        import sherpa_onnx as so

        self._diarizer = so.OnlineSpeakerDiarization(
            so.OnlineSpeakerDiarizationConfig(model=model, chunk_size_ms=chunk_ms, num_threads=threads)
        )
        self._stream = self._diarizer.create_stream()
        self._masks: list[np.ndarray] = []
        self._shift_ms = 10.0

    def feed(self, samples: np.ndarray) -> None:
        self._stream.accept_waveform(RATE, samples)
        self._drain()

    def finish(self) -> None:
        self._stream.input_finished()
        self._drain()

    def _drain(self) -> None:
        while self._diarizer.is_ready(self._stream):
            self._diarizer.decode_stream(self._stream)
            result = self._diarizer.get_result(self._stream)
            self._shift_ms = result.frame_shift * 1000
            self._masks.append(np.asarray(list(result.speaker_activity), np.uint8))

    @property
    def reached_ms(self) -> int:
        """How far it is known who speaks."""
        return int(len(self._activity()) * self._shift_ms)

    def _activity(self) -> np.ndarray:
        if len(self._masks) > 1:
            self._masks = [np.concatenate(self._masks)]
        return self._masks[0] if self._masks else np.zeros(0, np.uint8)

    def speaker_between(self, start_ms: int, end_ms: int) -> int | None:
        """The person who spoke most in this stretch."""
        part = self._activity()[int(start_ms / self._shift_ms) : int(end_ms / self._shift_ms)]
        counts = [int(np.count_nonzero(part & (1 << s))) for s in range(8)]
        return int(np.argmax(counts)) if any(counts) else None

    def turns(self) -> list[Turn]:
        activity, found = self._activity(), []
        for speaker in range(8):
            on = np.concatenate([[0], (activity >> speaker) & 1, [0]]).astype(np.int8)
            edges = np.diff(on)
            for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1), strict=True):
                found.append((int(a * self._shift_ms), int(b * self._shift_ms), speaker))
        return sorted(found)


def make_diarizer(cfg: Config) -> Diarizer:
    kind = cfg.diarizer
    if kind == "auto":
        try:
            ready = Nemotron.supported() and model_path(cfg.models_dir, "nemotron").exists()
        except FileNotFoundError:
            ready = False
        kind = "nemotron" if ready else "pyannote"
    return Nemotron(cfg) if kind == "nemotron" else Pyannote(cfg)


def speech_map(turns: list[Turn], voiced: list[tuple[int, int]], length_ms: int) -> np.ndarray:
    """One speaker per frame (-1 for silence).

    When two people talk at once the one who was already speaking keeps the floor. Speech that no
    speaker was found for goes to the nearest one, so that no words are lost.
    """
    frames = length_ms // FRAME_MS + 1
    floor = np.full(frames, -1, np.int16)
    for start, end, speaker in sorted(turns):
        part = floor[start // FRAME_MS : end // FRAME_MS + 1]
        part[part == -1] = speaker
    for start, end in voiced:
        a, b = start // FRAME_MS, min(frames, end // FRAME_MS + 1)
        part = floor[a:b]
        lost = np.flatnonzero(part == -1)
        if not len(lost):
            continue
        known = np.flatnonzero(part != -1)
        if len(known):
            nearest = known[np.abs(lost[:, None] - known[None, :]).argmin(axis=1)]
            part[lost] = part[nearest]
        else:
            before = floor[:a][floor[:a] != -1]
            part[lost] = before[-1] if len(before) else 0
    return floor


def go_on_from(floor: np.ndarray, told: list[Turn]) -> dict[int, int]:
    """Which speaker of the map is whom among the speakers of an earlier part, by who was told to speak there.

    `floor` is the map of that part alone. A moment in common is not enough to give a stranger someone's name."""
    before = np.full(len(floor), -1, np.int16)
    for start, end, speaker in told:
        before[start // FRAME_MS : end // FRAME_MS + 1] = speaker
    out = {}
    for speaker in np.unique(floor[floor >= 0]):
        shared = np.bincount(before[(floor == speaker) & (before >= 0)], minlength=1)
        if shared.max() * FRAME_MS >= IN_COMMON:
            out[int(speaker)] = int(shared.argmax())
    return out


def segments(floor: np.ndarray, energy: np.ndarray, max_ms: int = 28_000, join_ms: int = 700) -> list[Turn]:
    """Cut the map into stretches of one speaker that a speech model can take in one go."""
    runs: list[list[int]] = []
    edges = np.flatnonzero(np.diff(floor)) + 1
    for a, b in zip(np.concatenate([[0], edges]), np.concatenate([edges, [len(floor)]]), strict=True):
        if floor[a] >= 0:
            runs.append([int(a), int(b), int(floor[a])])
    # A blip shorter than a syllable inside someone else's speech is noise in the map, not a turn.
    kept: list[list[int]] = []
    for i, run in enumerate(runs):
        short = (run[1] - run[0]) * FRAME_MS < 200
        touches = [r for r in (runs[i - 1] if i else None, runs[i + 1] if i + 1 < len(runs) else None) if r]
        if short and any(r[0] == run[1] or r[1] == run[0] for r in touches):
            if kept and kept[-1][1] == run[0]:
                kept[-1][1] = run[1]
            else:
                runs[i + 1][0] = run[0]
            continue
        kept.append(run)
    joined: list[list[int]] = []
    for run in kept:
        last = joined[-1] if joined else None
        if last and last[2] == run[2] and (run[0] - last[1]) * FRAME_MS <= join_ms:
            last[1] = run[1]
        else:
            joined.append(run)
    out: list[Turn] = []
    for a, b, speaker in joined:
        while (b - a) * FRAME_MS > max_ms:
            low, high = a + int(max_ms * 0.5 / FRAME_MS), a + max_ms // FRAME_MS
            cut = low + int(np.argmin(energy[low:high])) if high <= len(energy) else high
            out.append((a * FRAME_MS, cut * FRAME_MS, speaker))
            a = cut
        out.append((a * FRAME_MS, b * FRAME_MS, speaker))
    return [t for t in out if t[1] - t[0] >= 120]


def frame_energy(samples: np.ndarray) -> np.ndarray:
    """Loudness per frame, smoothed over 100 ms."""
    return smooth(loudness(samples))


def loudness(samples: np.ndarray) -> np.ndarray:
    step = RATE * FRAME_MS // 1000
    whole = samples[: len(samples) // step * step].reshape(-1, step)
    return np.sqrt((whole**2).mean(axis=1) + 1e-12)


def smooth(power: np.ndarray) -> np.ndarray:
    return np.convolve(power, np.ones(5) / 5, mode="same")


if __name__ == "__main__":
    _separate(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
