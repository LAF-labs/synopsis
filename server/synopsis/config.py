"""Settings, read once from SYNOPSIS_* environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def _env(name: str, default: str) -> str:
    # Set but empty is what Docker Compose makes of a line that is not in .env
    return os.environ.get(f"SYNOPSIS_{name}", "").strip() or default


def _flag(name: str, default: bool) -> bool:
    return _env(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "./data")).resolve())
    # Keep this file on another disk than data_dir when possible: without it the data cannot be read.
    key_file: Path = field(
        default_factory=lambda: Path(_env("KEY_FILE", "") or Path(_env("DATA_DIR", "./data")) / "master.key").resolve()
    )
    models_dir: Path = field(default_factory=lambda: Path(_env("MODELS_DIR", "./models")).resolve())
    web_dir: Path = field(default_factory=lambda: Path(_env("WEB_DIR", "./web/dist")).resolve())

    # Speech: whisper | qwen3 (both in-process, CPU) | openai (a local GPU server)
    asr: str = field(default_factory=lambda: _env("ASR", "whisper"))
    asr_url: str = field(default_factory=lambda: _env("ASR_URL", "").rstrip("/"))
    asr_model: str = field(default_factory=lambda: _env("ASR_MODEL", "whisper-large-v3"))
    # Numbers are heard a second time, by the other in-process model: auto | whisper | qwen3 | off
    second: str = field(default_factory=lambda: _env("SECOND", "auto"))
    # Speakers: auto | nemotron | pyannote
    diarizer: str = field(default_factory=lambda: _env("DIARIZER", "auto"))
    # Pieces of sound written down side by side. Never more than one while somebody records on this machine.
    asr_at_once: int = field(default_factory=lambda: max(1, int(_env("ASR_AT_ONCE", "4"))))
    threads: int = field(default_factory=lambda: int(_env("THREADS", str(max(1, (os.cpu_count() or 2) - 1)))))

    # Writing: any server that speaks the OpenAI chat API (vLLM, llama.cpp, Ollama...)
    llm_url: str = field(default_factory=lambda: _env("LLM_URL", "http://127.0.0.1:8080/v1").rstrip("/"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "local"))
    llm_key: str = field(default_factory=lambda: _env("LLM_KEY", ""))
    llm_context: int = field(default_factory=lambda: int(_env("LLM_CONTEXT", "16384")))
    # Requests the model server takes side by side. More than it has room for makes everything slower.
    llm_at_once: int = field(default_factory=lambda: max(1, int(_env("LLM_AT_ONCE", "1"))))
    llm_timeout: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT", "900")))

    # Company accounts: Active Directory or another LDAP server in the building. Always encrypted.
    ldap_url: str = field(default_factory=lambda: _env("LDAP_URL", ""))
    ldap_base: str = field(default_factory=lambda: _env("LDAP_BASE", ""))
    ldap_user: str = field(default_factory=lambda: _env("LDAP_USER", ""))  # may look people up, nothing more
    ldap_password: str = field(default_factory=lambda: _env("LDAP_PASSWORD", ""), repr=False)
    ldap_filter: str = field(
        default_factory=lambda: _env("LDAP_FILTER", "") or "(&(objectClass=user)(sAMAccountName={login}))"
    )
    ldap_ca: str = field(default_factory=lambda: _env("LDAP_CA", ""))  # the certificate authority of that server

    # Or a sign-in server in the building that speaks OpenID Connect
    oidc_issuer: str = field(default_factory=lambda: _env("OIDC_ISSUER", ""))
    oidc_client: str = field(default_factory=lambda: _env("OIDC_CLIENT", ""))
    oidc_secret: str = field(default_factory=lambda: _env("OIDC_SECRET", ""), repr=False)
    oidc_scopes: str = field(default_factory=lambda: _env("OIDC_SCOPES", "") or "openid profile")
    oidc_ca: str = field(default_factory=lambda: _env("OIDC_CA", ""))

    # Model servers must be on a private address unless this is turned on.
    allow_public_models: bool = field(default_factory=lambda: _flag("ALLOW_PUBLIC_MODELS", False))
    # Browsers only allow the microphone over HTTPS or on localhost, so secure cookies are the default.
    insecure_http: bool = field(default_factory=lambda: _flag("INSECURE_HTTP", False))
    session_hours: float = field(default_factory=lambda: float(_env("SESSION_HOURS", "10")))
    timezone: str = field(default_factory=lambda: _env("TIMEZONE", "Asia/Seoul"))  # of dates in papers
    max_upload_mb: int = field(default_factory=lambda: int(_env("MAX_UPLOAD_MB", "2048")))


_config: Config | None = None


def config() -> Config:
    global _config
    if _config is None:
        _config = Config()
    return _config


def local_time(at: float) -> datetime:
    """A moment as the clock on the wall shows it. A server or container often runs on UTC."""
    return datetime.fromtimestamp(at, ZoneInfo(config().timezone))
