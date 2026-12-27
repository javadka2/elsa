"""Safe parser for V2Box-exported Shadowsocks SIP002 URIs.

Secrets are deliberately excluded from repr() and from all parser diagnostics.
"""
from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import parse_qs, unquote, urlsplit

_URI_RE = re.compile(r"(?i)ss://[^\s<>\"']+")
_SUPPORTED_METHODS = {
    "chacha20-ietf-poly1305",
    "chacha20-poly1305",
    "xchacha20-poly1305",
    "aes-128-gcm",
    "aes-256-gcm",
}


class ShadowsocksURIError(ValueError):
    """A sanitized, non-secret Shadowsocks URI parsing error."""


@dataclass(frozen=True, slots=True)
class ShadowsocksServer:
    server_id: str
    name: str
    host: str
    port: int
    method: str
    password: str = field(repr=False)

    def to_secret_dict(self) -> dict[str, str | int]:
        return {
            "server_id": self.server_id,
            "name": self.name,
            "host": self.host,
            "port": self.port,
            "method": self.method,
            "password": self.password,
        }

    @classmethod
    def from_secret_dict(cls, value: dict) -> "ShadowsocksServer":
        return cls(
            server_id=str(value["server_id"]),
            name=str(value["name"]),
            host=str(value["host"]),
            port=int(value["port"]),
            method=str(value["method"]),
            password=str(value["password"]),
        )


def _decode_base64(value: str) -> str | None:
    value = unquote(value).strip()
    if not value:
        return None
    padded = value + ("=" * (-len(value) % 4))
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        return raw.decode("utf-8")
    except (ValueError, UnicodeError, UnicodeEncodeError):
        return None


def _parse_endpoint(value: str) -> tuple[str, int]:
    endpoint = urlsplit("//" + value)
    try:
        host = endpoint.hostname
        port = endpoint.port
    except ValueError as error:
        raise ShadowsocksURIError("Invalid server endpoint") from error
    if not host or port is None or not (1 <= port <= 65535):
        raise ShadowsocksURIError("Server host or port is missing")
    return host, port


def _parse_auth(value: str) -> tuple[str, str]:
    decoded = _decode_base64(value)
    auth = decoded if decoded and ":" in decoded else unquote(value)
    if ":" not in auth:
        raise ShadowsocksURIError("Encryption credentials could not be parsed")
    method, password = auth.split(":", 1)
    method = method.strip().lower()
    if method not in _SUPPORTED_METHODS:
        raise ShadowsocksURIError("Unsupported Shadowsocks encryption method")
    if not password:
        raise ShadowsocksURIError("Shadowsocks password is missing")
    return method, password


def parse_ss_uri(uri: str) -> ShadowsocksServer:
    """Parse a single SIP002 URI, including V2Box's base64-userinfo form."""
    candidate = (uri or "").strip().rstrip(",;")
    try:
        parsed = urlsplit(candidate)
    except ValueError as error:
        raise ShadowsocksURIError("Invalid Shadowsocks URI") from error
    if parsed.scheme.lower() != "ss":
        raise ShadowsocksURIError("Only ss:// URIs are supported")

    query = parse_qs(parsed.query, keep_blank_values=True)
    if any(key.lower() == "plugin" and any(v.strip() for v in values) for key, values in query.items()):
        raise ShadowsocksURIError("Shadowsocks plugins are not supported by this ELSA build")

    netloc = parsed.netloc
    if "@" in netloc:
        encoded_auth, endpoint = netloc.rsplit("@", 1)
        method, password = _parse_auth(encoded_auth)
        host, port = _parse_endpoint(endpoint)
    else:
        # Legacy form: ss://BASE64(method:password@host:port)#name
        decoded = _decode_base64(netloc)
        if not decoded or "@" not in decoded:
            raise ShadowsocksURIError("Unrecognized Shadowsocks URI format")
        auth, endpoint = decoded.rsplit("@", 1)
        method, password = _parse_auth(auth)
        host, port = _parse_endpoint(endpoint)

    name = unquote(parsed.fragment).strip() or host
    # The ID is stable across imports and does not contain the password.
    identity = f"{method}|{host.lower()}|{port}|{name}|{password}"
    server_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    return ShadowsocksServer(
        server_id=server_id,
        name=name,
        host=host,
        port=port,
        method=method,
        password=password,
    )


def parse_ss_uris(text: str) -> list[ShadowsocksServer]:
    """Extract and parse all ss:// URIs from a V2Box clipboard export."""
    matches = [match.group(0).rstrip(",;") for match in _URI_RE.finditer(text or "")]
    if not matches:
        raise ShadowsocksURIError("No Shadowsocks (ss://) entries were found in the clipboard")

    servers: list[ShadowsocksServer] = []
    seen: set[str] = set()
    for index, uri in enumerate(matches, start=1):
        try:
            server = parse_ss_uri(uri)
        except ShadowsocksURIError as error:
            # Never include the original URI or the underlying decoder error.
            raise ShadowsocksURIError(f"Entry {index} could not be parsed: {error}") from None
        if server.server_id not in seen:
            servers.append(server)
            seen.add(server.server_id)

    if not servers:
        raise ShadowsocksURIError("No valid Shadowsocks entries were found")
    return servers


def preferred_country_rank(server: ShadowsocksServer) -> int:
    """Netherlands and Germany are preferred; all other labels follow."""
    label = server.name.casefold()
    tokens = set(re.split(r"[^a-z0-9\u0600-\u06ff]+", label))
    netherlands = {"netherlands", "nederland", "nl", "هلند"}
    germany = {"germany", "deutschland", "de", "آلمان"}
    if tokens & (netherlands | germany):
        return 0
    return 1


def order_servers(servers: Iterable[ShadowsocksServer]) -> list[ShadowsocksServer]:
    """Stable priority ordering: Netherlands/Germany first, preserving list order."""
    return sorted(servers, key=preferred_country_rank)


_INFO_NAME = re.compile(
    r"(?i)\b\d+(?:\.\d+)?\s*(?:GB|MB|TB)\b\s*/"          # "7.52 GB / 50.0 GB / 28 DAYS"
    r"|\bdays?\b.*\b(?:left|remain\w*)\b|\b(?:expire[sd]?|remaining|traffic|subscription)\b"
    r"|\bversion\s*:"                                    # "Version : 5.3"
)
_NON_ROUTABLE_HOSTS = {"", "localhost", "0.0.0.0", "::", "::1"}


def is_info_entry(server: ShadowsocksServer) -> bool:
    """Panels add pseudo-servers that only display quota/expiry/version text.

    They can never carry traffic, and probing each one wastes a full timeout.
    """
    host = str(server.host or "").strip().lower()
    return bool(
        _INFO_NAME.search(str(server.name or ""))
        or host in _NON_ROUTABLE_HOSTS
        or host.startswith("127.")
        or host.endswith(".invalid")
    )
