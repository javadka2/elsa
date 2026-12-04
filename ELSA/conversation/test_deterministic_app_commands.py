"""Offline contract tests for the deterministic one-action app-command fast path.

Run from ELSA/: python conversation/test_deterministic_app_commands.py
No Groq request and no real macOS operation is made.
"""
import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for name in ("httpx", "dotenv"):
    if name not in sys.modules:
        try:
            __import__(name)
        except ImportError:
            module = types.ModuleType(name)
            module.AsyncClient = object
            module.Timeout = lambda *a, **k: None
            module.load_dotenv = lambda *a, **k: None
            sys.modules[name] = module

from conversation.router import Router
from tools.specs import requires_confirmation

assert not requires_confirmation("app_action", {"action": "open", "app_name": "Spotify"})
assert not requires_confirmation("app_action", {"action": "quit", "app_name": "Spotify"})


class NeverCallLLM:
    async def chat(self, **kwargs):
        raise AssertionError("A simple app command must not call Groq")


EXPECTED = {
    "Open Spotify.": ("open", "Spotify"),
    "open app called Contacts": ("open", "Contacts"),
    "open the Spotify app": ("open", "Spotify"),
    "close Spotify.": ("quit", "Spotify"),
    "close the Telegram app": ("quit", "Telegram"),
    "quit Telegram": ("quit", "Telegram"),
    "hide Telegram": ("hide", "Telegram"),
    "bring Spotify to the front": ("activate", "Spotify"),
    "اسپاتیفای رو ببند": ("quit", "Spotify"),
    "تلگرام رو باز کن": ("open", "Telegram"),
    "برنامه Mail رو باز کن": ("open", "Mail"),
    "فایندر رو باز کن": ("open", "Finder"),
}

for text, (expected_action, expected_app) in EXPECTED.items():
    expected = {
        "type": "tool",
        "tool": "app_action",
        "arguments": {"action": expected_action, "app_name": expected_app},
    }
    parsed = Router._deterministic_app_command(text)
    assert parsed == expected, (text, parsed, expected)
    actual = asyncio.run(Router(NeverCallLLM()).route(
        text=text,
        messages=[{"role": "user", "content": text}],
    ))
    assert actual == expected, (text, actual, expected)

REJECT = [
    "open Desktop on Finder",
    "open the folder called Python",
    "open Spotify and play Winter Is Coming",
    "How do I open Spotify?",
    "close current window in Safari",
    "close all apps",
]

for text in REJECT:
    parsed = Router._deterministic_app_command(text)
    assert parsed is None, (text, parsed)

print(f"Deterministic app-command tests passed: {len(EXPECTED)} positive, {len(REJECT)} negative.")
