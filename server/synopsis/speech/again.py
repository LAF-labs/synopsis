"""Finds sound that is in a recording twice.

Two pages can record the same talk for a while: one loses its connection, a second is opened, and later what the
first still held is put behind the rest so that nothing is lost. Its words must then not be written down twice.
Only the writing is spared. The sound stays, and where there is any doubt the words are written again.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np

from ..audio import RATE
from .diarize import FRAME_MS

STEP_MS = 10
WIDTH = 512
BANDS = 16
BLOCK = 2000  # frames that are searched for at a time
PIECE = 60_000  # frames that are searched through at a time
CHECK = 150  # frames that have to agree around a moment before it counts as heard before
ALIKE = 0.7
GAP = 300  # between two such moments that lie the same distance back, this much is the same too
LEAST = 100  # shorter than this is chance: people say the same few words twice
IN_ALL = 300  # and so is a distance at which less than this agrees
EDGE_MS = 300  # two microphones do not agree to the millisecond on where speech begins

Echo = tuple[int, int, int]  # start, end, and how far before it the same was heard, all in ms


def _shape(sound: np.ndarray) -> np.ndarray:
    """Loudness per band and frame, against the second around it: what a microphone or a room adds falls away."""
    step = RATE * STEP_MS // 1000
    count = max(0, (len(sound) - WIDTH) // step + 1)
    edges = np.geomspace(150, 6000, BANDS + 1) * WIDTH / RATE
    low = np.round(edges[:-1]).astype(int)
    high = np.maximum(low + 1, np.round(edges[1:]).astype(int))
    window = np.hanning(WIDTH).astype(np.float32)
    out = np.empty((count, BANDS), np.float32)
    for a in range(0, count, 3000):
        b = min(count, a + 3000)
        frames = np.lib.stride_tricks.sliding_window_view(sound[a * step : (b - 1) * step + WIDTH], WIDTH)[::step]
        power = np.abs(np.fft.rfft(frames * window, axis=1)) ** 2
        total = np.concatenate([np.zeros((b - a, 1)), np.cumsum(power, axis=1)], axis=1)
        out[a:b] = np.log(total[:, high] - total[:, low] + 1e-4)
    return out - _mean(out, 100)


def _mean(values: np.ndarray, width: int) -> np.ndarray:
    """Mean over `width` frames around each one, fewer at the ends."""
    total = np.concatenate([np.zeros((1, *values.shape[1:])), np.cumsum(values, axis=0, dtype=np.float64)])
    at = np.arange(len(values))
    a, b = np.maximum(0, at - width // 2), np.minimum(len(values), at + width - width // 2)
    return ((total[b] - total[a]) / (b - a).reshape(-1, *[1] * (values.ndim - 1))).astype(np.float32)


def _agree(new: np.ndarray, old: np.ndarray, back: int) -> np.ndarray:
    """How alike each frame of `new` and its surroundings are to what is `back` frames before the start of `new`."""
    at = np.arange(len(new)) + len(old) - back
    inside = (at >= 0) & (at < len(old))
    other = np.where(inside[:, None], old[np.clip(at, 0, len(old) - 1)], 0)
    both = _mean((new * other).sum(axis=1), CHECK)
    size = np.sqrt(_mean((new**2).sum(axis=1), CHECK) * _mean((other**2).sum(axis=1), CHECK))
    return np.where(inside, both / np.maximum(size, 1e-3), 0)


def heard_before(sound: np.ndarray, start_ms: int, end_ms: int) -> list[Echo]:
    """The stretches between `start_ms` and `end_ms` that are also somewhere before `start_ms`."""
    per_ms = RATE // 1000
    old = _shape(sound[: start_ms * per_ms])
    new = _shape(sound[start_ms * per_ms : end_ms * per_ms])
    if len(new) < CHECK or len(old) < CHECK:
        return []
    size = 1 << int(np.ceil(np.log2(PIECE + BLOCK)))
    pieces = [np.fft.rfft(old[a : a + PIECE + BLOCK], size, axis=0) for a in range(0, len(old), PIECE)]
    found = np.zeros(len(new), int)  # how far back, 0 for sound that is new
    for a in range(0, len(new), BLOCK // 2):
        block = new[a : a + BLOCK]
        if len(block) < CHECK or found[a : a + BLOCK].all():
            continue
        this = np.fft.rfft(block, size, axis=0).conj()
        peaks = []
        for n, piece in enumerate(pieces):
            match = np.fft.irfft((piece * this).sum(axis=1), size)
            at = int(match.argmax())  # past the piece, it is a block that begins before it
            peaks.append((float(match[at]), n * PIECE + at - (size if at >= PIECE + BLOCK // 2 else 0)))
        back = len(old) - max(peaks)[1] + a
        # Two clocks drift apart, so the distance is only looked at as far as it goes on being right
        near = slice(max(0, a - CHECK), a + BLOCK + CHECK)
        if (_agree(new[near], old, back - near.start) >= ALIKE).sum() < LEAST:
            continue
        same = np.flatnonzero(_agree(new, old, back) >= ALIKE)
        if len(same) < IN_ALL:
            continue
        for run in np.split(same, np.flatnonzero(np.diff(same) > GAP) + 1):
            if len(run) >= LEAST:
                part = found[run[0] : run[-1] + 1]
                part[part == 0] = back
    edges = np.flatnonzero(np.diff(found)) + 1
    return [
        (start_ms + int(a) * STEP_MS, start_ms + int(b) * STEP_MS, int(found[a]) * STEP_MS)
        for a, b in zip([0, *edges], [*edges, len(found)], strict=True)
        if found[a]
    ]


def silence(floor: np.ndarray, echoes: Sequence[Echo]) -> np.ndarray:
    """The speaker map without what was heard before."""
    out = floor.copy()
    for start, end, _ in echoes:
        out[start // FRAME_MS : end // FRAME_MS] = -1
    return out


def missed(floor: np.ndarray, echoes: Sequence[Echo], written: Iterable[tuple[int, int]]) -> np.ndarray:
    """The speaker map of only that which was heard before, but of which nothing was written there."""
    out = np.full_like(floor, -1)
    there = np.zeros(len(floor), bool)
    for start, end in written:
        there[max(0, start - EDGE_MS) // FRAME_MS : (end + EDGE_MS) // FRAME_MS + 1] = True
    for start, end, back in echoes:
        at = np.arange(start // FRAME_MS, min(len(floor), end // FRAME_MS))
        known = there[at - back // FRAME_MS]
        out[at[~known]] = floor[at[~known]]
        there[at[known]] = True  # a third page may have heard it too
    return out


def first_time(ms: int, echoes: Sequence[Echo]) -> int:
    """How far before `ms` the same moment was recorded first."""
    total = 0
    for start, end, back in reversed(echoes):
        if start <= ms - total < end:
            total += back
    return total
