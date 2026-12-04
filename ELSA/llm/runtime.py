"""Shared handle to the active LLM provider for local tools that need model access."""
from __future__ import annotations

_llm = None


def set_llm(llm) -> None:
    global _llm
    _llm = llm


def get_llm():
    return _llm
