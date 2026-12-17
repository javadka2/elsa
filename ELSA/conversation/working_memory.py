"""What ELSA is working on right now: last results, last file, last search.
Lets «اولی رو باز کن», «اون فایل», «همونی که پیدا کردی» point at something real."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from conversation.normalize import routing_text

STALE_AFTER = 30 * 60
ORDINALS = (
    (0, r"اولی|اولین|اول|first|1st"), (1, r"دومی|دومین|دوم|second|2nd"), (2, r"سومی|سومین|سوم|third|3rd"),
    (3, r"چهارمی|چهارم|fourth|4th"), (4, r"پنجمی|پنجم|fifth|5th"), (-1, r"آخری|آخرین|last"),
)
DEMONSTRATIVE = re.compile(r"همون(?:ی که پیدا کردی)?|اون (?:فایل|عکس|پوشه|مورد|یکی)|همین (?:فایل|عکس|مورد)|that (?:one|file|photo|image|folder)|the one you (?:found|picked)|this (?:file|photo|image)|\bit\b")
TYPE_WORD = re.compile(r"عکس|فایل|ویدیو|فیلم|آهنگ|pdf|پوشه|file|photo|video|song|folder|image|screenshot|اسکرین")
VERBS = {
    "open": r"باز|open", "reveal": r"فایندر|finder|reveal|کجاست|کجا هست|محل", "info": r"اطلاعات|حجم|سایز|info|size|details|مشخصات",
    "read": r"بخون|خلاصه|summar|read|درباره چیه|محتوا|چی نوشته", "describe": r"چیه|توضیح|describe|what is|what's in|ببین", "copy_path": r"مسیر|path",
}


@dataclass
class Resolution:
    text: str
    item: dict | None = None
    action: dict | None = None       # a ready-to-run tool call when the verb is unambiguous


@dataclass
class WorkingMemory:
    items: list[dict] = field(default_factory=list)
    source: str = ""
    task: str = ""
    last_search: dict = field(default_factory=dict)
    updated: float = 0.0

    def remember_items(self, items: list[dict], source: str = "", search: dict | None = None) -> None:
        if items:
            self.items, self.source, self.updated = list(items), source, time.time()
            if search:
                self.last_search = search

    def remember_task(self, text: str) -> None:
        self.task = text.strip()[:200]

    def clear(self) -> None:
        """Drop stale result references after a new search returns no items."""
        self.items = []
        self.source = ""
        self.last_search = {}
        self.updated = 0.0

    @property
    def fresh(self) -> bool:
        return bool(self.items) and time.time() - self.updated < STALE_AFTER

    @property
    def last_item(self) -> dict | None:
        return self.items[0] if self.items else None

    def pick(self, index: int) -> dict | None:
        if not self.fresh:
            return None
        if index == -1:
            return self.items[-1]
        return self.items[index] if 0 <= index < len(self.items) else None

    def resolve(self, text: str) -> Resolution:
        """Find a reference like «اولی»/«اون فایل» and, if the verb is clear, the action."""
        if not self.fresh:
            return Resolution(text)
        t = routing_text(text).casefold()
        item = None
        for index, pattern in ORDINALS:
            match = re.search(rf"(?<![\w\u0600-\u06FF])({pattern})(?![\w\u0600-\u06FF])", t)
            if match:
                if match.group(1) in {"آخرین", "اولین", "first", "last"} and TYPE_WORD.search(t):
                    continue                              # «آخرین عکس» is a query, not «the last one»
                item = self.pick(index)
                break
        if item is None and DEMONSTRATIVE.search(t) and not re.search(r"چند|تعداد|how many", t):
            item = self.last_item
        verb = next((name for name, pattern in VERBS.items() if re.search(pattern, t)), None)
        if item is None or verb is None:
            return Resolution(text)
        path, kind = item.get("path", ""), item.get("kind", "")
        action = None
        if path:
            from pathlib import Path
            if not Path(path).exists():
                return Resolution(text)
            if verb in {"open", "reveal", "copy_path"}:
                action = {"tool": "file_action", "arguments": {"action": verb, "path": path}}
            elif verb == "info":
                action = {"tool": "get_file_info", "arguments": {"path": path}}
            elif verb in {"read", "describe"}:
                if kind in {"image", "screenshot"}:
                    action = {"tool": "describe_image", "arguments": {"path": path, "question": text}}
                elif kind == "folder":
                    action = {"tool": "describe_folder", "arguments": {"path": path}}
                else:
                    action = {"tool": "ask_document", "arguments": {"path": path, "question": "" if verb == "read" else text}}
        return Resolution(f"{text} (مسیر: {path})" if path else text, item, ({"type": "tool", **action} if action else None))

    def prompt_block(self, language: str) -> str:
        """A few lines for the router/chat so follow-ups make sense; empty when stale."""
        if not self.fresh:
            return ""
        rows = []
        for i, item in enumerate(self.items[:5]):
            label = item.get("name") or Path(str(item.get("path", ""))).name or "item"
            rows.append(f"{i + 1}) {label}")
        return ("Previous results: " if language == "en" else "نتایج قبلی: ") + " | ".join(rows)


working_memory = WorkingMemory()
