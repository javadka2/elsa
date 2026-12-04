"""Deprecated compatibility shim.

Directory intent is now classified by the configured semantic router model.
This module intentionally contains no phrase rules or folder-name mappings.
"""


def directory_action(text: str, active_directory: str | None = None) -> None:
    """Kept temporarily for external imports; never selects an action."""
    return None
