#!/usr/bin/env python3
"""Install the pinned official Xray-core macOS arm64 binary inside ELSA.

The installer downloads only the Xray executable archive, verifies SHA-256,
extracts the xray binary, and does not use Homebrew or modify system paths.
"""
from __future__ import annotations

import hashlib
import io
import os
import platform
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from config import ELSA_NETWORK_XRAY_PATH

XRAY_VERSION = "v26.10.21"  # pinned stable release; update deliberately, not on every launch
ASSET_NAME = "Xray-macos-arm64-v8a.zip"
DOWNLOAD_URL = (
    f"https://github.com/XTLS/Xray-core/releases/download/{XRAY_VERSION}/{ASSET_NAME}"
)
# SHA-256 published for the same official release asset by the SourceForge
# exact mirror. The downloaded bytes still come from the official GitHub URL.
EXPECTED_SHA256 = "926cc55fda2a8757dabe4f22dc98772f218ace025f101bd0b68aee232e59d5dc"


class XrayInstallError(RuntimeError):
    pass


def install_xray(*, destination: str | Path = ELSA_NETWORK_XRAY_PATH) -> Path:
    if sys.platform != "darwin" or platform.machine().lower() not in {"arm64", "aarch64"}:
        raise XrayInstallError("This bundled installer target is macOS Apple Silicon (arm64) only")

    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass

    request = urllib.request.Request(
        DOWNLOAD_URL,
        headers={"User-Agent": "ELSA-NetworkManager/1.0", "Accept": "application/octet-stream"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            archive_bytes = response.read(40 * 1024 * 1024 + 1)
    except Exception as error:
        raise XrayInstallError(
            "Could not download the official Xray archive. Check connectivity and try again."
        ) from error

    if len(archive_bytes) > 40 * 1024 * 1024:
        raise XrayInstallError("Xray archive exceeded the expected size limit")
    actual = hashlib.sha256(archive_bytes).hexdigest()
    if actual.lower() != EXPECTED_SHA256:
        raise XrayInstallError(
            "Xray archive SHA-256 verification failed. The binary was not installed."
        )

    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            binary_member = next(
                name for name in archive.namelist()
                if Path(name).name == "xray" and not name.endswith("/")
            )
            binary = archive.read(binary_member)
    except Exception as error:
        raise XrayInstallError("The verified Xray archive did not contain the expected executable") from error

    temporary = target.with_name(target.name + ".new")
    temporary.write_bytes(binary)
    os.chmod(temporary, 0o755)
    temporary.replace(target)

    try:
        result = subprocess.run(
            [str(target), "version"], capture_output=True, text=True, timeout=10, check=True
        )
    except Exception as error:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise XrayInstallError("The installed Xray executable failed its version check") from error

    version_file = target.parent / "VERSION.txt"
    version_file.write_text(result.stdout.strip() + "\n", encoding="utf-8")
    try:
        os.chmod(version_file, 0o600)
    except OSError:
        pass
    return target


if __name__ == "__main__":
    try:
        installed = install_xray()
        print(f"Xray installed and verified: {installed}")
        print(f"Pinned version: {XRAY_VERSION}")
    except XrayInstallError as error:
        print(f"Xray installation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
