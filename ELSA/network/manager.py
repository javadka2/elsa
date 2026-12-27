"""App-scoped Xray manager for Groq traffic only.

No TUN device, system route, DNS setting, or V2Box preference is modified.
Xray's outbound socket is explicitly bound to a physical macOS interface.
If that interface cannot be identified, startup fails closed.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

import httpx

from config import (
    ELSA_NETWORK_FAILURE_THRESHOLD,
    ELSA_NETWORK_HEALTH_INTERVAL_SECONDS,
    ELSA_NETWORK_PROBE_TIMEOUT_SECONDS,
    ELSA_NETWORK_SOCKS_HOST,
    ELSA_NETWORK_SOCKS_PORT,
    ELSA_NETWORK_STATE_PATH,
    ELSA_NETWORK_XRAY_PATH,
)
from .interface import detect_physical_interface
from .keychain import KeychainServerStore
from .ss_uri import ShadowsocksServer, is_info_entry, order_servers, preferred_country_rank
from .xray_config import build_xray_config


class NetworkManagerError(RuntimeError):
    pass


class NetworkUnavailableError(NetworkManagerError):
    pass


class NetworkManager:
    """Manage one local SOCKS listener and one active Shadowsocks node.

    The manager is opt-in. The caller must pass ``proxy_url`` to the Groq
    provider; no process-wide proxy environment variables are set.
    """

    def __init__(
        self,
        *,
        server_store=None,
        xray_path: str | Path | None = None,
        interface: str | None = None,
        listen_host: str = ELSA_NETWORK_SOCKS_HOST,
        listen_port: int = ELSA_NETWORK_SOCKS_PORT,
        health_interval: float = ELSA_NETWORK_HEALTH_INTERVAL_SECONDS,
        failure_threshold: int = ELSA_NETWORK_FAILURE_THRESHOLD,
        probe_timeout: float = ELSA_NETWORK_PROBE_TIMEOUT_SECONDS,
        state_path: str | Path = ELSA_NETWORK_STATE_PATH,
        probe_url: str = "https://api.groq.com/",
        notifier: Callable[[str, str], None] | None = None,
        probe_client_factory=None,
        process_factory=None,
        platform_check: bool = True,
    ):
        self.server_store = server_store or KeychainServerStore()
        self.xray_path = Path(xray_path or ELSA_NETWORK_XRAY_PATH).expanduser()
        self.interface_override = interface
        self.interface: str | None = None
        self.listen_host = listen_host
        self.listen_port = int(listen_port)
        self.proxy_url = f"socks5h://{self.listen_host}:{self.listen_port}"
        self.health_interval = max(5.0, float(health_interval))
        self.failure_threshold = max(1, int(failure_threshold))
        self.probe_timeout = max(1.0, float(probe_timeout))
        self.state_path = Path(state_path).expanduser()
        self.probe_url = probe_url
        self.notifier = notifier
        self.probe_client_factory = probe_client_factory or httpx.AsyncClient
        self.process_factory = process_factory or subprocess.Popen
        self.platform_check = platform_check

        self.servers: list[ShadowsocksServer] = []
        self.active_server: ShadowsocksServer | None = None
        self.process = None
        self.monitor_task: asyncio.Task | None = None
        self._stopping = False
        self._consecutive_failures = 0
        self._outage_notified = False
        self._last_probe_error: str | None = None
        self._failure_reasons: list[str] = []
        self.last_latency_ms: float | None = None

    @property
    def is_running(self) -> bool:
        return bool(self.process is not None and self.process.poll() is None and self.active_server)

    def _notify(self, message: str, title: str = "ELSA Network") -> None:
        if self.notifier:
            try:
                self.notifier(message, title)
            except Exception:
                pass

    def _read_state(self) -> dict:
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _write_state(self, server: ShadowsocksServer | None) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.state_path.parent, 0o700)
        except OSError:
            pass
        payload = {
            "active_server_id": server.server_id if server else None,
            "active_server_name": server.name if server else None,
            "updated_at": int(time.time()),
        }
        temporary = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(self.state_path)

    def _check_platform(self) -> None:
        if self.platform_check:
            if sys.platform != "darwin":
                raise NetworkManagerError("ELSA's Xray Network Manager is currently supported on macOS only")
            try:
                import socksio  # noqa: F401
            except ImportError as error:
                raise NetworkManagerError(
                    "SOCKS support is missing. Run: ./.venv/bin/python -m pip install -r requirements.txt"
                ) from error
        if self.listen_host != "127.0.0.1":
            raise NetworkManagerError("ELSA's local SOCKS proxy must listen only on 127.0.0.1")
        if self.listen_port < 1024 or self.listen_port > 65535:
            raise NetworkManagerError("ELSA's local SOCKS port must be between 1024 and 65535")
        if not self.xray_path.is_file() or not os.access(self.xray_path, os.X_OK):
            raise NetworkManagerError(
                "The project-local Xray binary is missing. Run: python3 setup_network.py --install-xray"
            )

    async def start(self, *, monitor: bool = True) -> "NetworkManager":
        self._check_platform()
        loaded = self.server_store.load()
        self.servers = [server for server in loaded if not is_info_entry(server)]
        skipped = len(loaded) - len(self.servers)
        if skipped:
            print(f"[network] ignored {skipped} info line(s) from the imported list (quota/expiry/version text)", flush=True)
        if not self.servers:
            raise NetworkManagerError("No V2Box servers are available in macOS Keychain")
        self.interface = await asyncio.to_thread(
            detect_physical_interface, self.interface_override
        )

        previous_id = self._read_state().get("active_server_id")
        previous = next((s for s in self.servers if s.server_id == previous_id), None)
        if previous is not None:
            latency = await self._try_server(previous)
            if latency is not None:
                self.active_server = previous
                self.last_latency_ms = latency
                self._write_state(previous)
                self._notify(
                    f"اتصال ELSA برقرار شد؛ سرور قبلی حفظ شد: {previous.name} ({latency:.0f} ms).",
                    "ELSA Network",
                )

        if self.active_server is None:
            selected, latency = await self._select_server(exclude_ids=set())
            self.active_server = selected
            self.last_latency_ms = latency
            self._write_state(selected)
            self._notify(
                f"ELSA به سرور {selected.name} متصل شد ({latency:.0f} ms).",
                "ELSA Network",
            )

        self._consecutive_failures = 0
        self._outage_notified = False
        if monitor:
            self._stopping = False
            self.monitor_task = asyncio.create_task(self._monitor_loop(), name="elsa-network-monitor")
        return self

    def _log_server_failure(self, server: ShadowsocksServer, reason: str) -> None:
        # Name and failure stage only: never addresses, ports, passwords or config text.
        self._failure_reasons.append(reason)
        print(f"[network] {server.name}: {reason}", flush=True)

    def _diagnosis(self) -> str:
        reasons = self._failure_reasons
        if len(reasons) < 3:
            return ""
        top, count = max(((r, reasons.count(r)) for r in set(reasons)), key=lambda item: item[1])
        if count / len(reasons) < 0.8:
            return ""
        return (
            f" {count} of {len(reasons)} servers failed in the same way ({top}), so the saved server "
            "list is probably outdated (credentials changed after a plan update) or blocked from "
            "this machine. Re-export your configs from V2Box and run: "
            "python3 setup_network.py --import-clipboard"
        )

    async def _try_server(self, server: ShadowsocksServer) -> float | None:
        await self._stop_process()
        try:
            await self._start_process(server)
            latency = await self._probe()
            if latency is None:
                self._log_server_failure(
                    server, f"started, but could not reach Groq ({self._last_probe_error or 'no response'})")
            return latency
        except NetworkManagerError as error:        # fixed, secret-free messages
            await self._stop_process()
            self._log_server_failure(server, str(error))
            return None
        except Exception as error:
            await self._stop_process()
            self._log_server_failure(server, f"failed to start ({type(error).__name__})")
            return None

    async def _select_server(self, *, exclude_ids: set[str]) -> tuple[ShadowsocksServer, float]:
        self._failure_reasons = []
        candidates = [s for s in order_servers(self.servers) if s.server_id not in exclude_ids]
        preferred = [s for s in candidates if preferred_country_rank(s) == 0]
        fallback = [s for s in candidates if preferred_country_rank(s) != 0]

        # Measure all NL/DE candidates once and keep the lowest-latency healthy
        # one. We never continuously optimize or hop while the active node works.
        healthy_preferred: list[tuple[float, ShadowsocksServer]] = []
        for candidate in preferred:
            latency = await self._try_server(candidate)
            if latency is not None:
                healthy_preferred.append((latency, candidate))
            await self._stop_process()

        if healthy_preferred:
            latency, selected = min(healthy_preferred, key=lambda item: item[0])
            # Re-open the winner and verify the route once more before adopting it.
            verified_latency = await self._try_server(selected)
            if verified_latency is not None:
                return selected, verified_latency
            await self._stop_process()

        # If no preferred node works, use the first healthy remaining server.
        for candidate in fallback:
            latency = await self._try_server(candidate)
            if latency is not None:
                return candidate, latency
            await self._stop_process()

        raise NetworkUnavailableError(
            "No V2Box server could reach Groq through ELSA's interface-bound Xray connection. "
            "No direct-network fallback was attempted." + self._diagnosis()
        )

    async def _start_process(self, server: ShadowsocksServer) -> None:
        if self.process is not None:
            await self._stop_process()
        if not self.interface:
            raise NetworkManagerError("A physical network interface has not been selected")

        config = build_xray_config(
            server,
            interface=self.interface,
            listen_host=self.listen_host,
            listen_port=self.listen_port,
        )
        config_fd, config_name = tempfile.mkstemp(prefix="elsa-xray-", suffix=".json")
        config_path = Path(config_name)
        try:
            os.fchmod(config_fd, 0o600)
            with os.fdopen(config_fd, "w", encoding="utf-8") as handle:
                json.dump(config, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())

            validation = await asyncio.to_thread(
                subprocess.run,
                [str(self.xray_path), "run", "-test", "-c", str(config_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if validation.returncode != 0:
                raise NetworkManagerError("Xray rejected the generated local configuration")

            self.process = self.process_factory(
                [str(self.xray_path), "run", "-c", str(config_path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            await self._wait_for_listener()
        except Exception:
            await self._stop_process()
            raise
        finally:
            try:
                config_path.unlink(missing_ok=True)
            except OSError:
                pass

    async def _wait_for_listener(self) -> None:
        deadline = time.monotonic() + 6.0
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            if self.process is None or self.process.poll() is not None:
                raise NetworkManagerError("Xray exited before its local SOCKS listener became ready")
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.listen_host, self.listen_port), timeout=0.5
                )
                writer.close()
                await writer.wait_closed()
                return
            except Exception as error:
                last_error = error
                await asyncio.sleep(0.1)
        raise NetworkManagerError("Xray local SOCKS listener did not become ready") from last_error

    async def _probe(self) -> float | None:
        started = time.perf_counter()
        try:
            async with self.probe_client_factory(
                proxy=self.proxy_url,
                timeout=httpx.Timeout(self.probe_timeout, connect=self.probe_timeout),
                trust_env=False,
                follow_redirects=False,
            ) as client:
                # Any HTTP response (including 3xx/4xx/5xx) proves the HTTPS
                # route and TLS handshake reached Groq. No model tokens are sent.
                await client.head(self.probe_url)
            self._last_probe_error = None
            return (time.perf_counter() - started) * 1000.0
        except Exception as error:
            self._last_probe_error = type(error).__name__    # class only: messages can carry the proxy address
            return None

    async def _stop_process(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    await asyncio.to_thread(process.wait, timeout=2)
                except Exception:
                    process.kill()
                    try:
                        await asyncio.to_thread(process.wait, timeout=2)
                    except Exception:
                        pass
        except Exception:
            pass

    async def _check_health_once(self) -> None:
        """Perform one health-monitor cycle; split out for deterministic tests."""
        if self.active_server is None:
            try:
                selected, latency = await self._select_server(exclude_ids=set())
            except NetworkUnavailableError:
                if not self._outage_notified:
                    self._notify(
                        "هیچ سرور سالمی برای اتصال به Groq پیدا نشد. ELSA به اتصال مستقیم برنمی‌گردد و بعداً دوباره بررسی می‌کند.",
                        "ELSA Network — Offline",
                    )
                    self._outage_notified = True
                return
            self.active_server = selected
            self.last_latency_ms = latency
            self._write_state(selected)
            self._outage_notified = False
            self._notify(
                f"اتصال ELSA بازیابی شد؛ سرور فعال: {selected.name} ({latency:.0f} ms).",
                "ELSA Network — Reconnected",
            )
            return

        process_dead = self.process is None or self.process.poll() is not None
        latency = None if process_dead else await self._probe()
        if latency is None:
            self._consecutive_failures += 1
        else:
            self._consecutive_failures = 0
            self.last_latency_ms = latency

        if self._consecutive_failures < self.failure_threshold:
            return

        old = self.active_server
        self.active_server = None
        await self._stop_process()
        try:
            selected, new_latency = await self._select_server(
                exclude_ids={old.server_id} if old else set()
            )
        except NetworkUnavailableError:
            self._write_state(None)
            if not self._outage_notified:
                self._notify(
                    "اتصال سرور ELSA قطع شد و هیچ جایگزین سالمی پیدا نشد. اتصال مستقیم یا VPN شخصی تغییر داده نشد.",
                    "ELSA Network — Connection Lost",
                )
                self._outage_notified = True
            self._consecutive_failures = 0
            return

        self.active_server = selected
        self.last_latency_ms = new_latency
        self._write_state(selected)
        self._consecutive_failures = 0
        self._outage_notified = False
        old_name = old.name if old else "نامشخص"
        self._notify(
            f"سرور ELSA تغییر کرد: {old_name} ← {selected.name}. تأخیر مسیر Groq: {new_latency:.0f} ms.",
            "ELSA Network — Server Changed",
        )

    async def _monitor_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(self.health_interval)
            if self._stopping:
                break
            await self._check_health_once()
            if self.active_server is None:
                await asyncio.sleep(max(30.0, self.health_interval))

    async def stop(self) -> None:
        self._stopping = True
        task = self.monitor_task
        self.monitor_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await self._stop_process()

    async def __aenter__(self) -> "NetworkManager":
        return await self.start()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.stop()
