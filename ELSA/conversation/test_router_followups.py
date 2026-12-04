"""Filesystem-backed relative directory resolution tests."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from conversation.directory_context import DirectoryResolutionError, resolve_directory_target


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve()
    desktop = home / "Desktop"
    desktop.mkdir()
    target = desktop / "python"
    target.mkdir()
    (desktop / "py").mkdir()

    with patch.object(Path, "home", return_value=home):
        # Names are resolved from actual directory entries, not Persian/English
        # alias tables or a hard-coded list of common folder names.
        resolved = resolve_directory_target("python", desktop)
        assert resolved == target.resolve(), resolved
        try:
            resolve_directory_target("python", None)
        except DirectoryResolutionError as error:
            assert error.code == "not_found"
        else:
            raise AssertionError("A nested folder must not be found by global recursive search")

print("Router dynamic directory follow-up tests passed ✅")
