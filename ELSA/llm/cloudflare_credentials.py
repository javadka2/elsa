"""Secure Cloudflare Workers AI credentials for the offline benchmark runner.

Environment variables take precedence. On macOS, credentials can be stored in
the user's Keychain under the ELSA service. Secrets are never printed.
"""
from __future__ import annotations

import os

SERVICE_NAME = "ELSA"
TOKEN_ACCOUNT = "CLOUDFLARE_API_TOKEN"
ACCOUNT_ID_ACCOUNT = "CLOUDFLARE_ACCOUNT_ID"


class CloudflareCredentialError(RuntimeError):
    """Missing or inaccessible Cloudflare credentials."""


def _keychain_value(account: str) -> str:
    try:
        import keyring
    except ImportError:
        return ""
    try:
        return (keyring.get_password(SERVICE_NAME, account) or "").strip()
    except Exception as error:
        raise CloudflareCredentialError(
            "ELSA could not read Cloudflare credentials from macOS Keychain. "
            "Run python3 setup_cloudflare.py --check or configure environment variables."
        ) from error


def get_cloudflare_credentials() -> tuple[str, str]:
    """Return (account_id, api_token), preferring environment variables."""
    account_id = os.getenv(ACCOUNT_ID_ACCOUNT, "").strip() or _keychain_value(ACCOUNT_ID_ACCOUNT)
    api_token = os.getenv(TOKEN_ACCOUNT, "").strip() or _keychain_value(TOKEN_ACCOUNT)
    missing = []
    if not account_id:
        missing.append("CLOUDFLARE_ACCOUNT_ID")
    if not api_token:
        missing.append("CLOUDFLARE_API_TOKEN")
    if missing:
        raise CloudflareCredentialError(
            "Cloudflare benchmark credentials are missing: "
            + ", ".join(missing)
            + ". On macOS run python3 setup_cloudflare.py; elsewhere set both environment variables."
        )
    return account_id, api_token
