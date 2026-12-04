"""Structured tool output: text for the user plus data other parts can use
(working memory, HUD file cards, error recovery)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolResult:
    text: str = ""
    ok: bool = True
    data: dict = field(default_factory=dict)   # e.g. {"items": [...], "count": 3}
    error: str | None = None                   # permission | path | automation | timeout | invalid | failed
    hint: str | None = None                    # how to fix it

    def __str__(self) -> str:
        return self.text

    @property
    def items(self) -> list[dict]:
        return list(self.data.get("items") or [])


def as_result(value) -> ToolResult:
    return value if isinstance(value, ToolResult) else ToolResult(text=str(value))
