"""macOS Keychain storage for imported Shadowsocks server credentials."""
from __future__ import annotations

import json
import sys
from typing import Iterable

from .ss_uri import ShadowsocksServer

SERVICE_NAME = "ELSA.NetworkManager"
ACCOUNT_NAME = "SHADOWSOCKS_SERVERS_V1"
STAGING_ACCOUNT_NAME = "SHADOWSOCKS_SERVERS_STAGING"


class NetworkCredentialError(RuntimeError):
    pass


class KeychainServerStore:
    """Store server secrets in macOS Keychain, never in the project tree."""

    def __init__(self, *, keyring_module=None, require_macos: bool = True):
        self._keyring = keyring_module
        self._require_macos = require_macos

    def _module(self):
        if self._require_macos and sys.platform != "darwin":
            raise NetworkCredentialError("V2Box import is supported on macOS only")
        if self._keyring is None:
            try:
                import keyring
            except ImportError as error:
                raise NetworkCredentialError(
                    "The keyring package is missing. Install ELSA requirements first."
                ) from error
            self._keyring = keyring
        if self._require_macos:
            backend = self._keyring.get_keyring()
            backend_name = f"{type(backend).__module__}.{type(backend).__name__}".lower()
            if "macos" not in backend_name and "keychain" not in backend_name:
                raise NetworkCredentialError(
                    "ELSA refused to store proxy credentials because the active keyring "
                    "backend is not macOS Keychain. No plaintext fallback was used."
                )
        return self._keyring

    def save(self, servers: Iterable[ShadowsocksServer]) -> int:
        items = list(servers)
        if not items:
            raise NetworkCredentialError("There are no valid server entries to store")
        payload = json.dumps(
            [server.to_secret_dict() for server in items],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        keyring = self._module()
        try:
            previous = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
            # Stage and verify before replacing the active list. If the final
            # write/read-back fails, restore the previous Keychain value.
            keyring.set_password(SERVICE_NAME, STAGING_ACCOUNT_NAME, payload)
            if keyring.get_password(SERVICE_NAME, STAGING_ACCOUNT_NAME) != payload:
                raise NetworkCredentialError("Staging verification failed; previous server list was preserved")
            keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, payload)
            if keyring.get_password(SERVICE_NAME, ACCOUNT_NAME) != payload:
                if previous is not None:
                    keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, previous)
                else:
                    try:
                        keyring.delete_password(SERVICE_NAME, ACCOUNT_NAME)
                    except Exception:
                        pass
                raise NetworkCredentialError("Keychain verification failed; previous server list was restored")
            try:
                keyring.delete_password(SERVICE_NAME, STAGING_ACCOUNT_NAME)
            except Exception:
                pass
        except NetworkCredentialError:
            try:
                keyring.delete_password(SERVICE_NAME, STAGING_ACCOUNT_NAME)
            except Exception:
                pass
            raise
        except Exception as error:
            try:
                keyring.delete_password(SERVICE_NAME, STAGING_ACCOUNT_NAME)
            except Exception:
                pass
            raise NetworkCredentialError("Could not save server credentials to macOS Keychain") from error
        return len(items)

    def load(self) -> list[ShadowsocksServer]:
        keyring = self._module()
        try:
            payload = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
        except Exception as error:
            raise NetworkCredentialError("Could not read server credentials from macOS Keychain") from error
        if not payload:
            raise NetworkCredentialError(
                "No V2Box servers are imported yet. Run: python3 setup_network.py --import-clipboard"
            )
        try:
            values = json.loads(payload)
            if not isinstance(values, list):
                raise ValueError("not a list")
            servers = [ShadowsocksServer.from_secret_dict(value) for value in values]
        except Exception as error:
            raise NetworkCredentialError("Stored network credentials are invalid; re-import V2Box configs") from error
        if not servers:
            raise NetworkCredentialError("No V2Box servers are stored in Keychain")
        return servers

    def count(self) -> int:
        try:
            return len(self.load())
        except NetworkCredentialError as error:
            if "imported yet" in str(error) or "No V2Box servers" in str(error):
                return 0
            raise
