"""Bounded public HTTP retrieval. DNS answers are validated and pinned per hop."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
from urllib.parse import urlsplit, urljoin, urlunsplit, parse_qsl

MAX_BYTES = 1_500_000


class WebError(RuntimeError):
    pass


def public_url(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise WebError("invalid_url")
    try:
        p = urlsplit(value)
        host = p.hostname
        port = p.port
        if p.scheme not in {"http", "https"} or not host or p.username is not None or p.password is not None:
            raise ValueError
        if port not in {None, 80 if p.scheme == "http" else 443}:
            raise ValueError
        if any(re.search(r"(?i)(?:token|secret|password|signature|api.?key|auth|credential|session)", key)
               for key, _ in parse_qsl(p.query, keep_blank_values=True, max_num_fields=100)):
            raise ValueError
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
        if "." not in host and ":" not in host:
            raise ValueError
        if host.endswith((".localhost", ".local", ".internal", ".home", ".lan", ".test", ".invalid", ".onion")):
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r"[a-z0-9.-]+", host):
                raise ValueError
        else:
            if not is_public(ip):
                raise ValueError
        return urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))
    except (ValueError, UnicodeError):
        raise WebError("blocked_url") from None


def is_public(ip):
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip not in ipaddress.ip_network("2000::/3"):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_unspecified


def resolve_public(host, port):
    rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(row[4][0] for row in rows))
    if not ips or any(not is_public(ipaddress.ip_address(ip)) for ip in ips):
        raise WebError("blocked_network")
    return next((ip for ip in ips if ':' not in ip), ips[0])


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout)
        self.address = address

    def connect(self):
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


def get(url, *, headers=None, redirects=3, timeout=5, accept=("text/html", "text/plain", "application/xhtml+xml"), allowed_site=""):
    """No proxy, cookies, credentials from URLs, or automatic redirects.
    Credentials supplied by a configured provider never follow redirects.
    """
    for hop in range(redirects + 1):
        url = public_url(url)
        p = urlsplit(url)
        host = p.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if allowed_site and host != allowed_site and not host.endswith("." + allowed_site):
            raise WebError("site_redirect")
        port = p.port or (443 if p.scheme == "https" else 80)
        ip = resolve_public(host, port)
        cls = PinnedHTTPS if p.scheme == "https" else PinnedHTTP
        conn = cls(host, port, ip, timeout)
        try:
            target = p.path or "/"
            if p.query:
                target += "?" + p.query
            conn.request("GET", target, headers={"User-Agent": "ELSA-Web/0.1", "Accept-Encoding": "identity", **(headers or {})})
            resp = conn.getresponse()
            if resp.status in {301, 302, 303, 307, 308}:
                location = resp.getheader("Location")
                if not location or hop == redirects or headers:
                    raise WebError("redirect_refused")
                url = urljoin(url, location)
                continue
            if resp.status != 200:
                raise WebError("http_" + str(resp.status))
            content_type = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
            if content_type not in accept:
                raise WebError("unsupported_content")
            if resp.getheader("Content-Encoding", "identity").lower() != "identity":
                raise WebError("unsupported_encoding")
            length = resp.getheader("Content-Length")
            if length and int(length) > MAX_BYTES:
                raise WebError("response_too_large")
            body = resp.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise WebError("response_too_large")
            return url, body.decode("utf-8", errors="replace"), content_type
        finally:
            conn.close()
    raise WebError("redirect_refused")


def safe_query(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        raise WebError("invalid_query")
    # Conservative guard, NOT comprehensive DLP. Never feed file content or
    # tool history here. A query is the current user's public-information task.
    if re.search(r"(?i)(?:/Users/|/home/|/Volumes/|file://|~/|[a-z]:\\|-----BEGIN .*PRIVATE KEY|(?:api[_ -]?key|password|secret|token)\s*[:=]\s*\S+|(?:gsk_|sk-|ghp_)[A-Za-z0-9_-]{12,}|[\w.+-]+@[\w.-]+\.[a-z]{2,})", text):
        raise WebError("private_query")
    return " ".join(text.split())
