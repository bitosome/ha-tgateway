from __future__ import annotations

import hashlib
import hmac
import ipaddress
import socket
import time
from urllib.parse import urlparse


def validate_remote_url(
    url: str, *, allow_private: bool, allowed_hosts: list[str]
) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("torrentUrl must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("credentials in torrentUrl are not allowed")
    host = parsed.hostname.rstrip(".").casefold()
    explicitly_allowed = host in {item.rstrip(".").casefold() for item in allowed_hosts}
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        }
    except socket.gaierror as exc:
        raise ValueError("torrentUrl host could not be resolved") from exc
    if not addresses:
        raise ValueError("torrentUrl host has no addresses")
    if not (allow_private or explicitly_allowed):
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if not ip.is_global:
                raise ValueError("torrentUrl resolves to a non-public address")
    return url


class PlaybackSigner:
    def __init__(self, secret: str, ttl_seconds: int):
        self.secret = secret.encode("utf-8")
        self.ttl_seconds = ttl_seconds

    def sign(self, path: str, expires: int | None = None) -> tuple[int, str]:
        expiry = expires or int(time.time()) + self.ttl_seconds
        digest = hmac.new(self.secret, f"{path}\n{expiry}".encode(), hashlib.sha256).hexdigest()
        return expiry, digest

    def verify(self, path: str, expires: int, signature: str) -> bool:
        if expires < int(time.time()) or expires > int(time.time()) + self.ttl_seconds + 60:
            return False
        _, expected = self.sign(path, expires)
        return hmac.compare_digest(signature, expected)

    def adapter_token(self) -> str:
        return hmac.new(self.secret, b"stremio-adapter", hashlib.sha256).hexdigest()[:32]
