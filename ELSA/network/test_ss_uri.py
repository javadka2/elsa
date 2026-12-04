import base64

from network.ss_uri import (
    ShadowsocksURIError,
    order_servers,
    parse_ss_uri,
    parse_ss_uris,
)


def encode(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def test_v2box_base64_userinfo_and_35_entries():
    uris = []
    for index in range(35):
        country = "Netherlands" if index % 2 == 0 else "Germany"
        auth = encode(f"chacha20-ietf-poly1305:secret-{index}")
        uris.append(f"ss://{auth}@server{index}.example:443#{country}-{index + 1}")
    servers = parse_ss_uris("\n".join(uris))
    assert len(servers) == 35
    assert {server.method for server in servers} == {"chacha20-ietf-poly1305"}
    assert "secret-0" not in repr(servers[0])
    assert len(order_servers(servers)) == 35


def test_legacy_base64_uri():
    payload = encode("chacha20-ietf-poly1305:secret@example.com:8388")
    server = parse_ss_uri(f"ss://{payload}#Germany")
    assert server.host == "example.com"
    assert server.port == 8388
    assert server.name == "Germany"


def test_rejects_plugins_and_unknown_methods_without_echoing_uri():
    auth = encode("chacha20-ietf-poly1305:secret")
    try:
        parse_ss_uri(f"ss://{auth}@example.com:443?plugin=obfs-local#NL")
    except ShadowsocksURIError as error:
        assert "plugin" in str(error).lower()
        assert "secret" not in str(error)
    else:
        raise AssertionError("plugin URI should be rejected")

    auth = encode("unknown-cipher:secret")
    try:
        parse_ss_uri(f"ss://{auth}@example.com:443#NL")
    except ShadowsocksURIError as error:
        assert "secret" not in str(error)
    else:
        raise AssertionError("unknown cipher should be rejected")


if __name__ == "__main__":
    test_v2box_base64_userinfo_and_35_entries()
    test_legacy_base64_uri()
    test_rejects_plugins_and_unknown_methods_without_echoing_uri()
    print("Network SS URI tests passed (3/3) ✅")
