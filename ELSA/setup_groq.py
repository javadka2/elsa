#!/usr/bin/env python3
"""Store or inspect ELSA's Groq API key in macOS Keychain."""
from __future__ import annotations

import argparse
import getpass
import sys

from llm.credentials import ACCOUNT_NAME, SERVICE_NAME, get_groq_api_key, GroqCredentialError


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure ELSA's Groq API key securely.")
    parser.add_argument("--check", action="store_true", help="Check whether a key is configured.")
    parser.add_argument("--remove", action="store_true", help="Remove the saved Keychain entry.")
    args = parser.parse_args()

    try:
        import keyring
    except ImportError:
        print("The keyring package is missing. Run: python3 -m pip install -r requirements.txt")
        return 1

    if args.check:
        try:
            get_groq_api_key()
        except GroqCredentialError as error:
            print(str(error))
            return 1
        print("Groq API key is configured.")
        return 0

    if sys.platform != "darwin":
        print("For this setup helper, run ELSA on macOS. On other systems use GROQ_API_KEY.")
        return 1

    backend = keyring.get_keyring()
    backend_name = f"{backend.__class__.__module__}.{backend.__class__.__name__}".lower()
    if "macos" not in backend_name and "mac_os" not in backend_name:
        print(f"Refusing to store the key in an unverified backend: {backend_name}")
        print("Configure the macOS Keychain backend before continuing.")
        return 1

    if args.remove:
        try:
            keyring.delete_password(SERVICE_NAME, ACCOUNT_NAME)
        except keyring.errors.PasswordDeleteError:
            pass
        print("ELSA's Groq Keychain entry was removed.")
        return 0

    secret = getpass.getpass("Paste your Groq API key (input hidden): ").strip()
    if not secret:
        print("No key entered; nothing was changed.")
        return 1

    try:
        keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, secret)
        verified = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
    except Exception as error:
        print(f"Could not save the key to Keychain: {error}")
        return 1

    if verified != secret:
        print("Keychain verification failed; the key was not confirmed.")
        return 1
    print("Groq API key saved and verified in macOS Keychain. The key was not printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
