"""Secure Groq credential lookup for ELSA.

Environment variables are supported for development/CI. On macOS, normal
interactive use stores the key in the user's Keychain via the `keyring` package.
"""
from __future__ import annotations

import os
import sys


SERVICE_NAME = "ELSA"
ACCOUNT_NAME = "GROQ_API_KEY"


class GroqCredentialError(RuntimeError):
    """Missing or inaccessible Groq credentials."""


def get_groq_api_key() -> str:
    value = os.getenv("GROQ_API_KEY", "").strip()
    if value:
        return value

    try:
        import keyring
    except ImportError as error:
        raise GroqCredentialError(
            "Groq API key is not configured. Install ELSA requirements, then run "
            "`python3 setup_groq.py` from the ELSA folder."
        ) from error

    try:
        value = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
    except Exception as error:
        raise GroqCredentialError(
            "ELSA could not read the Groq key from macOS Keychain. "
            "Run `python3 setup_groq.py` from the ELSA folder and try again."
        ) from error

    if not value or not value.strip():
        raise GroqCredentialError(
            "Groq API key is missing. Run `python3 setup_groq.py` from the ELSA folder."
        )
    return value.strip()
