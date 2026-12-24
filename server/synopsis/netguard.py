"""Refuses to send speech or text to a server outside the building's own network."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from .config import config


class PublicAddressError(RuntimeError):
    pass


def private_addresses(host: str, port: int, always: bool = False) -> list[str]:
    """The addresses behind a name, if every one of them is private. Raises otherwise.

    The setting that allows public model servers counts for nothing with `always`."""
    try:
        found = {str(i[4][0]) for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except socket.gaierror as e:
        raise ConnectionError(f"{host} 주소를 찾을 수 없습니다.") from e
    for address in found:
        ip = ipaddress.ip_address(address.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if (always or not config().allow_public_models) and (ip.is_global or ip.is_multicast or ip.is_unspecified):
            raise PublicAddressError(f"{host}({ip})는 외부 주소입니다. 기록이 밖으로 나가지 않도록 연결을 막았습니다.")
    return sorted(found)


def require_private(url: str) -> str:
    """Return the URL if every address behind its host is private. Raise otherwise."""
    if not config().allow_public_models:
        parts = urlsplit(url)
        private_addresses(parts.hostname or "", parts.port or 80)
    return url
