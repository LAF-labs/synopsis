import io
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))

from fakes import fake_services
from synopsis.app import create_app

PASSWORD = "correct horse 7"


def tone(seconds: float) -> np.ndarray:
    t = np.arange(int(16000 * seconds)) / 16000
    return (np.sin(2 * np.pi * 220 * t) * 9000).astype(np.int16)


def wav(sound: float | np.ndarray) -> bytes:
    """Samples, or so many seconds of a tone."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((sound.astype(np.int16) if isinstance(sound, np.ndarray) else tone(sound)).tobytes())
    return out.getvalue()


@pytest.fixture
def svc(tmp_path, monkeypatch):
    return fake_services(tmp_path, monkeypatch)


@pytest.fixture
def app(svc):
    return create_app(svc)


@pytest.fixture
def boss(app):
    """The administrator who set the place up."""
    with TestClient(app) as client:
        r = client.post(
            "/api/setup", json={"login": "boss", "name": "김원장", "password": PASSWORD, "place": "라프의원"}
        )
        assert r.status_code == 200, r.text
        yield client


@pytest.fixture
def join(app, boss):
    """Add a colleague and sign them in."""

    def add(login: str, name: str) -> TestClient:
        r = boss.post("/api/admin/users", json={"login": login, "name": name, "password": PASSWORD + "x"})
        assert r.status_code == 200, r.text
        client = TestClient(app)
        assert client.post("/api/login", json={"login": login, "password": PASSWORD + "x"}).status_code == 200
        r = client.post("/api/password", json={"current": PASSWORD + "x", "new": PASSWORD})
        assert r.status_code == 200, r.text
        client.user_id = next(u["id"] for u in boss.get("/api/admin/users").json() if u["login"] == login)
        return client

    return add


def start(client, template="meeting", **extra) -> str:
    r = client.post("/api/records", json={"template_id": template, "consent": {"told": True}, **extra})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def until(true: Callable[[], object]) -> None:
    end = time.monotonic() + 10
    while not true():
        assert time.monotonic() < end, "it did not come to that"
        time.sleep(0.02)


def settle(client, record_id: str) -> dict:
    until(lambda: client.get(f"/api/records/{record_id}/status").json()["status"] in ("ready", "failed"))
    return client.get(f"/api/records/{record_id}").json()


def done(client, record_id: str) -> dict:
    """The record once nothing about it is being written any more."""
    settle(client, record_id)
    until(lambda: not client.get(f"/api/records/{record_id}").json()["pending"])
    return client.get(f"/api/records/{record_id}").json()


@pytest.fixture
def record(boss):
    """A finished record that belongs to the administrator."""
    record_id = start(boss)
    assert boss.post(f"/api/records/{record_id}/upload", content=wav(15)).status_code == 200
    return settle(boss, record_id)
