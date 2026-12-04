#!/usr/bin/env python3
"""Local setup and diagnostics for ELSA's optional Xray Network Manager."""
from __future__ import annotations

import argparse
import asyncio
import collections
import ipaddress
import platform
import subprocess
import sys
from pathlib import Path

from config import ELSA_NETWORK_XRAY_PATH
from network.interface import detect_physical_interface
from network.keychain import KeychainServerStore, NetworkCredentialError
from network.manager import NetworkManager, NetworkManagerError
from network.ss_uri import parse_ss_uris, preferred_country_rank


def read_clipboard() -> str:
    if sys.platform != "darwin":
        raise RuntimeError("Clipboard import is available on macOS only")
    result = subprocess.run(
        ["/usr/bin/pbpaste"], capture_output=True, text=True, timeout=5, check=True
    )
    return result.stdout


def import_clipboard() -> int:
    text = read_clipboard()
    servers = parse_ss_uris(text)
    store = KeychainServerStore()
    count = store.save(servers)
    methods = collections.Counter(server.method for server in servers)
    preferred = sum(preferred_country_rank(server) == 0 for server in servers)
    ip_endpoints = 0
    for server in servers:
        try:
            ipaddress.ip_address(server.host)
            ip_endpoints += 1
        except ValueError:
            pass
    print(f"Imported and verified {count} Shadowsocks servers in macOS Keychain.")
    print(f"Preferred Netherlands/Germany candidates: {preferred}")
    print(f"Server endpoints: {ip_endpoints} IP literals, {count - ip_endpoints} hostnames")
    print("Encryption methods:")
    for method, total in sorted(methods.items()):
        print(f"  {method}: {total}")
    print("Raw URIs, passwords, hosts, and ports were not printed or written to project files.")
    return count


def check_status() -> int:
    print("ELSA Network Manager — local status")
    try:
        servers = KeychainServerStore().load()
        print(f"Keychain server entries: {len(servers)}")
        print(f"Encryption methods: {', '.join(sorted({s.method for s in servers}))}")
        print(f"Preferred NL/DE entries: {sum(preferred_country_rank(s) == 0 for s in servers)}")
    except NetworkCredentialError as error:
        print(f"Keychain: NOT READY ({error})")

    try:
        import socksio  # noqa: F401
        print("Python SOCKS transport: READY")
    except ImportError:
        print("Python SOCKS transport: MISSING (run pip install -r requirements.txt)")

    if ELSA_NETWORK_XRAY_PATH.is_file():
        try:
            result = subprocess.run(
                [str(ELSA_NETWORK_XRAY_PATH), "version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            print(f"Xray: READY ({result.stdout.strip().splitlines()[0]})")
        except Exception:
            print("Xray: binary exists but version check failed")
    else:
        print("Xray: NOT INSTALLED (run python3 setup_network.py --install-xray)")

    try:
        print(f"Physical interface: {detect_physical_interface()}")
    except Exception as error:
        print(f"Physical interface: NOT READY ({error})")
    print("Auto-start: disabled by default; enable only after route-isolation tests.")
    return 0


async def probe_once() -> int:
    manager = NetworkManager()
    try:
        await manager.start(monitor=False)
        active = manager.active_server
        if active is None:
            print("No server selected.")
            return 1
        print("Xray-to-Groq connectivity: PASS")
        print(f"Selected server: {active.name}")
        print(f"Measured HTTPS route latency: {manager.last_latency_ms:.0f} ms")
        print(f"Local SOCKS listener: {manager.proxy_url}")
        print("This test does not change V2Box settings or macOS system routes.")
        return 0
    except (NetworkManagerError, NetworkCredentialError) as error:
        print(f"Network probe failed: {error}", file=sys.stderr)
        return 1
    finally:
        await manager.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="ELSA local network setup")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--import-clipboard", action="store_true", help="Import V2Box Copy Configs from macOS clipboard into Keychain")
    group.add_argument("--check", action="store_true", help="Check Keychain, Xray, and physical-interface readiness")
    group.add_argument("--install-xray", action="store_true", help="Install the pinned Xray macOS arm64 binary inside ELSA")
    group.add_argument("--probe", action="store_true", help="Run a one-time Xray-to-Groq connectivity probe")
    args = parser.parse_args()

    try:
        if args.import_clipboard:
            import_clipboard()
            return 0
        if args.check:
            return check_status()
        if args.install_xray:
            from install_xray import install_xray
            print(f"Installed: {install_xray()}")
            return 0
        if args.probe:
            return asyncio.run(probe_once())
    except Exception as error:
        print(f"Network setup failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
