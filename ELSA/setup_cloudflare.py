#!/usr/bin/env python3
"""Store or inspect Cloudflare Workers AI credentials in macOS Keychain."""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from llm.cloudflare_credentials import (
    ACCOUNT_ID_ACCOUNT,
    TOKEN_ACCOUNT,
    SERVICE_NAME,
    CloudflareCredentialError,
    get_cloudflare_credentials,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Configure Cloudflare credentials for ELSA's isolated model benchmark."
    )
    parser.add_argument("--check", action="store_true", help="Check whether both credentials are available.")
    parser.add_argument("--remove", action="store_true", help="Remove both saved Keychain entries.")
    args = parser.parse_args()

    if args.check:
        try:
            get_cloudflare_credentials()
        except CloudflareCredentialError as error:
            print(str(error))
            return 1
        print("Cloudflare Account ID and API token are configured. Values were not displayed.")
        return 0

    if args.remove:
        if sys.platform != "darwin":
            print("Keychain removal is available on macOS only; environment variables were not changed.")
            return 1
        try:
            import keyring
        except ImportError:
            print("The keyring package is missing. Run: python3 -m pip install -r requirements.txt")
            return 1
        for account in (ACCOUNT_ID_ACCOUNT, TOKEN_ACCOUNT):
            try:
                keyring.delete_password(SERVICE_NAME, account)
            except Exception:
                pass
        print("Saved Cloudflare Keychain entries were removed. Environment variables were not changed.")
        return 0

    if sys.platform != "darwin":
        print("On non-macOS systems, set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in your shell.")
        return 1

    try:
        import keyring
    except ImportError:
        print("The keyring package is missing. Run: python3 -m pip install -r requirements.txt")
        return 1

    backend = keyring.get_keyring()
    backend_name = f"{backend.__class__.__module__}.{backend.__class__.__name__}".lower()
    if "macos" not in backend_name and "mac_os" not in backend_name:
        print(f"Refusing to store credentials in an unverified backend: {backend_name}")
        print("Configure the macOS Keychain backend before continuing.")
        return 1

    account_id = input("Cloudflare Account ID: ").strip()
    api_token = getpass.getpass("Cloudflare API token (input hidden): ").strip()
    if not account_id or not api_token:
        print("Both values are required; nothing was saved.")
        return 1

    try:
        keyring.set_password(SERVICE_NAME, ACCOUNT_ID_ACCOUNT, account_id)
        keyring.set_password(SERVICE_NAME, TOKEN_ACCOUNT, api_token)
        verified_id = keyring.get_password(SERVICE_NAME, ACCOUNT_ID_ACCOUNT)
        verified_token = keyring.get_password(SERVICE_NAME, TOKEN_ACCOUNT)
    except Exception as error:
        print(f"Could not save credentials to Keychain: {error}")
        return 1

    if verified_id != account_id or verified_token != api_token:
        print("Keychain verification failed. Check the Keychain entries before running the benchmark.")
        return 1

    print("Cloudflare Account ID and API token saved and verified in macOS Keychain.")
    print("Neither credential was printed or written to project files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
