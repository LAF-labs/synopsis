"""Encryption at rest.

One master key (a file) derives the database key and wraps a random key per record. Deleting a
record deletes its key, so any copy of its audio left on disk or in a backup of the files alone
can no longer be read.

An encrypted file is a header followed by fixed-size slots. Each slot holds one chunk sealed with
AES-256-GCM, so audio can be appended while recording and read from any position while playing.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"SEALED1\0"
CHUNK = 32 * 1024  # about one second of 16 kHz 16-bit audio
_NONCE = 12
_TAG = 16
_LEN = 4
_SLOT = _NONCE + _LEN + CHUNK + _TAG
_ID = 16
_HEADER = len(MAGIC) + _ID
_TORN = 3  # slots that a power cut can spoil. More than that is the wrong key or a damaged file.


class Vault:
    def __init__(self, master: bytes):
        if len(master) != 32:
            raise ValueError("The master key must be 32 bytes")
        self._master = master

    @classmethod
    def open(cls, key_file: Path) -> Vault:
        """Read the master key, or create it on the very first run."""
        try:
            return cls(bytes.fromhex(key_file.read_text().strip()))
        except FileNotFoundError:
            pass
        key_file.parent.mkdir(parents=True, exist_ok=True)
        master = secrets.token_bytes(32)
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(master.hex() + "\n")
            f.flush()
            os.fsync(f.fileno())
        return cls(master)

    def _derive(self, purpose: str) -> bytes:
        return HKDF(hashes.SHA256(), 32, salt=None, info=f"vault/{purpose}".encode()).derive(self._master)

    def database_key(self) -> str:
        return self._derive("database").hex()

    def new_record_key(self) -> bytes:
        """A fresh record key, wrapped so that it can be stored in the database."""
        nonce = secrets.token_bytes(_NONCE)
        return nonce + AESGCM(self._derive("wrap")).encrypt(nonce, secrets.token_bytes(32), b"record-key")

    def unwrap(self, wrapped: bytes) -> bytes:
        return AESGCM(self._derive("wrap")).decrypt(wrapped[:_NONCE], wrapped[_NONCE:], b"record-key")


class SealedFile:
    """An encrypted file that supports append and random reads."""

    def __init__(self, path: Path, key: bytes, *, create: bool = False, torn: bool = False):
        """`torn`: a power cut may have spoiled the end, which is then left out."""
        self.path = path
        self._aead = AESGCM(key)
        if create and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(MAGIC + secrets.token_bytes(_ID))
        self._f = open(path, "r+b" if create else "rb", buffering=0)  # noqa: SIM115
        head = self._f.read(_HEADER)
        if head[: len(MAGIC)] != MAGIC:
            self._f.close()
            raise ValueError("Not an encrypted Synopsis file")
        self._id = head[len(MAGIC) :]
        self._tail = b""  # plaintext of the last, partly filled slot
        self._slots = 0  # full slots before the tail
        stored = written = (os.fstat(self._f.fileno()).st_size - _HEADER) // _SLOT
        while stored > 0:
            try:
                last = self._read_slot(stored - 1)
            except InvalidTag:
                stored -= 1
                if not (create or torn) or written - stored > _TORN:
                    self._f.close()
                    raise
                continue
            self._slots, self._tail = (stored, b"") if len(last) == CHUNK else (stored - 1, last)
            break

    def __enter__(self) -> SealedFile:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._f.close()

    @property
    def size(self) -> int:
        return self._slots * CHUNK + len(self._tail)

    def _aad(self, index: int) -> bytes:
        return self._id + index.to_bytes(8, "big")

    def _read_slot(self, index: int) -> bytes:
        raw = os.pread(self._f.fileno(), _SLOT, _HEADER + index * _SLOT)
        nonce, body = raw[:_NONCE], raw[_NONCE:]
        plain = self._aead.decrypt(nonce, body, self._aad(index))
        return plain[_LEN : _LEN + int.from_bytes(plain[:_LEN], "big")]

    def _write_slot(self, index: int, chunk: bytes) -> None:
        nonce = secrets.token_bytes(_NONCE)
        plain = len(chunk).to_bytes(_LEN, "big") + chunk.ljust(CHUNK, b"\0")
        data = nonce + self._aead.encrypt(nonce, plain, self._aad(index))
        os.pwrite(self._f.fileno(), data, _HEADER + index * _SLOT)

    def append(self, data: bytes) -> None:
        buffer = self._tail + data
        while len(buffer) >= CHUNK:
            self._write_slot(self._slots, buffer[:CHUNK])
            self._slots += 1
            buffer = buffer[CHUNK:]
        self._tail = buffer
        if buffer:
            self._write_slot(self._slots, buffer)

    def sync(self) -> None:
        os.fsync(self._f.fileno())

    def read(self, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        """Yield plaintext bytes from start (inclusive) to end (exclusive)."""
        end = self.size if end is None else min(end, self.size)
        while start < end:
            index, skip = divmod(start, CHUNK)
            chunk = self._read_slot(index)[skip : skip + end - start]
            if not chunk:
                return
            yield chunk
            start += len(chunk)
