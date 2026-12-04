"""Build a minimal Xray config for one ELSA-only Shadowsocks outbound."""
from __future__ import annotations

from .ss_uri import ShadowsocksServer


def build_xray_config(
    server: ShadowsocksServer,
    *,
    interface: str,
    listen_host: str = "127.0.0.1",
    listen_port: int = 10980,
) -> dict:
    if not interface or interface.startswith("utun"):
        raise ValueError("A physical network interface is required; VPN tunnel interfaces are not allowed")
    if listen_host != "127.0.0.1":
        raise ValueError("ELSA's SOCKS listener must stay bound to loopback")
    if not (1 <= int(listen_port) <= 65535):
        raise ValueError("Invalid local SOCKS port")

    return {
        "log": {"loglevel": "warning"},
        "inbounds": [
            {
                "tag": "elsa-socks-in",
                "listen": listen_host,
                "port": int(listen_port),
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
            }
        ],
        "outbounds": [
            {
                "tag": "elsa-groq-out",
                "protocol": "shadowsocks",
                "settings": {
                    "servers": [
                        {
                            "address": server.host,
                            "port": server.port,
                            "method": server.method,
                            "password": server.password,
                        }
                    ]
                },
                "streamSettings": {
                    "sockopt": {
                        "interface": interface,
                        "domainStrategy": "AsIs",
                        "tcpMptcp": False,
                    }
                },
            }
        ],
    }
