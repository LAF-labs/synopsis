"""Decoding and encoding with ffmpeg. Decoded audio only ever lives in memory."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager

import numpy as np

RATE = 16_000
BYTES_PER_MS = RATE * 2 // 1000
MP3_PER_MS = 6  # bytes at 48 kbit/s
MARGIN = 22  # dB between voices and the room
WHOLE_MS = 180  # five mp3 frames: a place where the file, the samples and the speaker map can all be cut


class AudioError(RuntimeError):
    pass


@contextmanager
def _readable(chunks: Iterable[bytes]) -> Iterator[tuple[str, tuple[int, ...]]]:
    """A path ffmpeg can seek in. m4a files keep their index at the end, so a pipe is not enough."""
    if hasattr(os, "memfd_create"):
        fd = os.memfd_create("audio", os.MFD_CLOEXEC)
        try:
            with os.fdopen(os.dup(fd), "wb") as f:
                for chunk in chunks:
                    f.write(chunk)
            yield f"/proc/self/fd/{fd}", (fd,)
        finally:
            os.close(fd)
    else:  # macOS has no memfd: use a private file that is removed right after decoding
        with tempfile.NamedTemporaryFile(prefix="synopsis-") as f:
            for chunk in chunks:
                f.write(chunk)
            f.flush()
            yield f.name, ()


def decode(chunks: Iterable[bytes]) -> np.ndarray:
    """Any audio or video file to 16 kHz mono 16-bit samples."""
    with _readable(chunks) as (path, fds):
        done = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                path,
                "-vn",
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "s16le",
                "pipe:1",
            ],
            capture_output=True,
            pass_fds=fds,
            check=False,
        )
    samples = np.frombuffer(done.stdout[: len(done.stdout) // 2 * 2], np.int16)
    if not len(samples):
        raise AudioError("소리를 읽을 수 없는 파일입니다. 다른 형식(mp3, m4a, wav)으로 바꿔 올려 주세요.")
    return samples


def encode_mp3(samples: np.ndarray) -> Iterator[bytes]:
    """Constant bit rate, so that browsers can seek without an index."""
    process = subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "48k",
            "-write_xing",
            "0",
            "-id3v2_version",
            "0",
            "-f",
            "mp3",
            "pipe:1",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert process.stdin and process.stdout

    def feed() -> None:
        try:
            for start in range(0, len(samples), RATE * 60):
                process.stdin.write(samples[start : start + RATE * 60].tobytes())
            process.stdin.close()
        except BrokenPipeError:
            pass

    thread = threading.Thread(target=feed, daemon=True)
    thread.start()
    while chunk := process.stdout.read(1 << 16):
        yield chunk
    thread.join()
    if process.wait() != 0:
        raise AudioError("음성 파일을 저장하지 못했습니다.")


def to_float(samples: np.ndarray) -> np.ndarray:
    return samples.astype(np.float32) / 32768.0


def noisy(sound: np.ndarray, heard: Sequence[tuple[int, int]]) -> bool:
    """Whether voices hardly stand out from the room for most of the time that people talk (`heard`, in ms).

    In each half minute, or longer if little is said, the loudest words are held against the quietest moments. Measured with noise mixed into sentences
    read across a room: below MARGIN one letter in six and more came out wrong instead of one in fourteen.
    web/src/recorder/room.ts does the same while people record."""
    step, window = RATE // 20, 600
    frames = sound[: len(sound) // step * step].reshape(-1, step)
    loud = 20 * np.log10(np.maximum(np.sqrt((frames**2).mean(axis=1)), 1 / 32768))
    talk = np.zeros(len(loud), bool)
    for start, end in heard:
        talk[max(0, start) // 50 : max(0, end) // 50] = True
    told, first = [], 0
    for end in range(window, len(loud) + window, window):
        words = loud[first:end][talk[first:end]]
        if len(words) >= 100:  # with less talk the voices can't be told yet
            told.append(np.percentile(words, 93) - np.percentile(loud[first:end], 10) < MARGIN)
            first = end
    return bool(sum(told) * 2 > len(told))
