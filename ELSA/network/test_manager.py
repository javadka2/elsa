import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from network.manager import NetworkManager, NetworkUnavailableError
from network.ss_uri import ShadowsocksServer


class FakeStore:
    def __init__(self, servers):
        self.servers = servers

    def load(self):
        return list(self.servers)


class FakeProcess:
    def poll(self):
        return None


class FakeManager(NetworkManager):
    def __init__(self, *args, latency_map=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.latency_map = latency_map or {}
        self.test_active = None
        self.probed = []

    async def _start_process(self, server):
        self.test_active = server
        self.process = FakeProcess()

    async def _stop_process(self):
        self.test_active = None
        self.process = None

    async def _probe(self):
        if self.test_active is None:
            return None
        self.probed.append(self.test_active.name)
        return self.latency_map.get(self.test_active.name)


def make_server(name, host):
    return ShadowsocksServer(
        server_id=name.lower(),
        name=name,
        host=host,
        port=443,
        method="chacha20-ietf-poly1305",
        password="secret",
    )


def test_initial_selection_prefers_lowest_latency_nl_de():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            xray = Path(temp) / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            servers = [
                make_server("Netherlands-1", "nl.example"),
                make_server("Germany-1", "de.example"),
                make_server("France-1", "fr.example"),
            ]
            manager = FakeManager(
                server_store=FakeStore(servers),
                xray_path=xray,
                state_path=Path(temp) / "state.json",
                latency_map={"Netherlands-1": 80.0, "Germany-1": 40.0, "France-1": 10.0},
                platform_check=False,
            )
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                await manager.start(monitor=False)
            assert manager.active_server.name == "Germany-1"
            assert manager.last_latency_ms == 40.0
            assert "France-1" not in manager.probed
            await manager.stop()
    asyncio.run(scenario())


def test_previous_healthy_server_is_sticky_even_if_another_is_faster():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xray = root / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            servers = [make_server("Netherlands-1", "nl.example"), make_server("Germany-1", "de.example")]
            state = root / "state.json"
            state.write_text(json.dumps({"active_server_id": "netherlands-1"}), encoding="utf-8")
            manager = FakeManager(
                server_store=FakeStore(servers),
                xray_path=xray,
                state_path=state,
                latency_map={"Netherlands-1": 90.0, "Germany-1": 20.0},
                platform_check=False,
            )
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                await manager.start(monitor=False)
            assert manager.active_server.name == "Netherlands-1"
            assert manager.probed == ["Netherlands-1"]
            await manager.stop()
    asyncio.run(scenario())


def test_no_healthy_server_fails_closed():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            xray = Path(temp) / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            servers = [make_server("Netherlands-1", "nl.example"), make_server("Germany-1", "de.example")]
            manager = FakeManager(
                server_store=FakeStore(servers),
                xray_path=xray,
                state_path=Path(temp) / "state.json",
                latency_map={},
                platform_check=False,
            )
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                try:
                    await manager.start(monitor=False)
                except NetworkUnavailableError:
                    pass
                else:
                    raise AssertionError("manager must fail closed when all nodes are down")
            assert manager.process is None
            assert manager.active_server is None
            await manager.stop()
    asyncio.run(scenario())


def test_each_failed_server_logs_its_stage_without_secrets(capsys):
    from network.manager import NetworkManagerError

    class Failing(NetworkManager):
        async def _start_process(self, server):
            if server.name == "Netherlands-1":
                raise NetworkManagerError("Xray rejected the generated local configuration")
            if server.name == "Germany-1":
                raise OSError("connect to de.example:443 with password secret failed")   # must not be printed
            self.process = FakeProcess()

        async def _stop_process(self):
            self.process = None

        async def _probe(self):
            self._last_probe_error = "ConnectTimeout"
            return None

    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            xray = Path(temp) / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            servers = [make_server("Netherlands-1", "nl.example"), make_server("Germany-1", "de.example"),
                       make_server("France-1", "fr.example")]
            manager = Failing(server_store=FakeStore(servers), xray_path=xray,
                              state_path=Path(temp) / "state.json", platform_check=False)
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                try:
                    await manager.start(monitor=False)
                except NetworkUnavailableError:
                    pass
    asyncio.run(scenario())
    out = capsys.readouterr().out
    assert "Netherlands-1: Xray rejected the generated local configuration" in out
    assert "Germany-1: failed to start (OSError)" in out
    assert "France-1: started, but could not reach Groq (ConnectTimeout)" in out
    assert "secret" not in out and "de.example" not in out and "443" not in out


def test_info_lines_are_not_probed_and_total_failure_explains_itself(capsys):
    from network.ss_uri import is_info_entry

    class AllTimeout(FakeManager):
        async def _probe(self):
            self.probed.append(self.test_active.name)
            self._last_probe_error = "ConnectTimeout"
            return None

    info = [make_server("7.52 GB / 50.0 GB / 28 DAYS", "info.example"), make_server("Javad Version : 5.3", "v.example"),
            make_server("Dead host", "0.0.0.0")]
    real = [make_server("Netherlands-1", "nl.example"), make_server("Germany-1", "de.example"),
            make_server("France-1", "fr.example")]
    assert all(is_info_entry(s) for s in info) and not any(is_info_entry(s) for s in real)

    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            xray = Path(temp) / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            manager = AllTimeout(server_store=FakeStore(info + real), xray_path=xray,
                                 state_path=Path(temp) / "state.json", platform_check=False)
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                try:
                    await manager.start(monitor=False)
                except NetworkUnavailableError as error:
                    return manager, str(error)
        raise AssertionError("must fail closed")
    manager, message = asyncio.run(scenario())
    assert set(manager.probed) == {"Netherlands-1", "Germany-1", "France-1"}, manager.probed
    assert "3 of 3 servers failed in the same way (started, but could not reach Groq (ConnectTimeout))" in message
    assert "setup_network.py --import-clipboard" in message
    assert "ignored 3 info line(s)" in capsys.readouterr().out


def test_three_consecutive_failures_trigger_one_sticky_failover():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xray = root / "xray"
            xray.write_text("fake", encoding="utf-8")
            xray.chmod(0o755)
            servers = [
                make_server("Netherlands-1", "nl.example"),
                make_server("Germany-1", "de.example"),
                make_server("France-1", "fr.example"),
            ]
            notifications = []
            manager = FakeManager(
                server_store=FakeStore(servers),
                xray_path=xray,
                state_path=root / "state.json",
                latency_map={"Netherlands-1": 80.0, "Germany-1": 30.0, "France-1": 10.0},
                failure_threshold=3,
                notifier=lambda message, title: notifications.append((message, title)),
                platform_check=False,
            )
            with patch("network.manager.detect_physical_interface", return_value="en0"):
                await manager.start(monitor=False)
            assert manager.active_server.name == "Germany-1"

            # A healthy server remains selected even if another has a lower latency.
            manager.latency_map["Germany-1"] = None
            await manager._check_health_once()
            await manager._check_health_once()
            assert manager.active_server.name == "Germany-1"
            await manager._check_health_once()
            assert manager.active_server.name == "Netherlands-1"
            assert any("Server Changed" in title for _, title in notifications)
            await manager.stop()
    asyncio.run(scenario())


if __name__ == "__main__":
    test_initial_selection_prefers_lowest_latency_nl_de()
    test_previous_healthy_server_is_sticky_even_if_another_is_faster()
    test_no_healthy_server_fails_closed()
    test_three_consecutive_failures_trigger_one_sticky_failover()
    print("Network manager tests passed (4/4) ✅")
