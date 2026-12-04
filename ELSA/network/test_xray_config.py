from network.ss_uri import ShadowsocksServer
from network.xray_config import build_xray_config


def test_config_is_loopback_only_and_binds_physical_interface():
    server = ShadowsocksServer(
        server_id="id",
        name="Netherlands",
        host="node.example",
        port=443,
        method="chacha20-ietf-poly1305",
        password="secret",
    )
    config = build_xray_config(server, interface="en0", listen_port=10980)
    inbound = config["inbounds"][0]
    outbound = config["outbounds"][0]
    assert inbound["listen"] == "127.0.0.1"
    assert inbound["port"] == 10980
    assert inbound["settings"]["udp"] is False
    assert outbound["protocol"] == "shadowsocks"
    assert outbound["streamSettings"]["sockopt"]["interface"] == "en0"
    assert outbound["streamSettings"]["sockopt"]["tcpMptcp"] is False
    assert len(config["outbounds"]) == 1  # no direct fallback outbound


def test_refuses_vpn_interface_and_non_loopback_listener():
    server = ShadowsocksServer("id", "Germany", "node.example", 443, "chacha20-ietf-poly1305", "secret")
    for kwargs in ({"interface": "utun4"}, {"interface": "en0", "listen_host": "0.0.0.0"}):
        try:
            build_xray_config(server, **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe interface/listener should be rejected")


if __name__ == "__main__":
    test_config_is_loopback_only_and_binds_physical_interface()
    test_refuses_vpn_interface_and_non_loopback_listener()
    print("Network Xray config tests passed (2/2) ✅")
