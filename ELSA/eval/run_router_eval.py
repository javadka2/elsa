"""Router quality check with the REAL Groq routing model.

    cd ELSA && PYTHONPATH=. python eval/run_router_eval.py           # needs a configured Groq API key and internet connection
    PYTHONPATH=. python eval/run_router_eval.py --check               # offline: validate the case file only

Each line of eval/router_cases.jsonl says which tool the router should pick
(null = plain conversation). Re-run it after changing prompts, patterns or models.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

CASES = Path(__file__).with_name("router_cases.jsonl")


def load_cases() -> list[dict]:
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]


def check_cases() -> None:
    from tools.registry import TOOLS

    cases = load_cases()
    unknown = [c["expect_tool"] for c in cases if c["expect_tool"] and c["expect_tool"] not in TOOLS]
    assert not unknown, f"cases expect tools that do not exist: {unknown}"
    print(f"{len(cases)} cases, all expected tools exist ✅")


async def run() -> None:
    from conversation.router import Router
    from llm.groq_provider import GroqProvider

    llm = GroqProvider()
    router = Router(llm)
    cases = load_cases()
    passed = 0
    for case in cases:
        started = time.monotonic()
        try:
            action = await router.route(text=case["text"], messages=[{"role": "user", "content": case["text"]}])
        except Exception as error:
            action = {"type": "error", "error": str(error)}
        got = action.get("tool") if action.get("type") == "tool" else None
        ok = got == case["expect_tool"]
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {time.monotonic() - started:4.1f}s  {case['text']}  ->  {got}  (expected {case['expect_tool']})")
    await llm.close()
    print(f"\n{passed}/{len(cases)} passed ({100 * passed // len(cases)}%)")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check_cases()
    else:
        asyncio.run(run())
