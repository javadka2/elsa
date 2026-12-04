from network.keychain import KeychainServerStore
from network.ss_uri import ShadowsocksServer


class FakeKeyring:
    def __init__(self):
        self.values = {}

    def set_password(self, service, account, value):
        self.values[(service, account)] = value

    def get_password(self, service, account):
        return self.values.get((service, account))


def test_keychain_round_trip_without_plaintext_file():
    backend = FakeKeyring()
    store = KeychainServerStore(keyring_module=backend, require_macos=False)
    server = ShadowsocksServer(
        server_id="abc123",
        name="Netherlands",
        host="node.example",
        port=443,
        method="chacha20-ietf-poly1305",
        password="not-for-display",
    )
    assert store.save([server]) == 1
    loaded = store.load()
    assert loaded == [server]
    assert "not-for-display" in backend.values[next(iter(backend.values))]
    assert "not-for-display" not in repr(loaded)


if __name__ == "__main__":
    test_keychain_round_trip_without_plaintext_file()
    print("Network Keychain tests passed (1/1) ✅")
