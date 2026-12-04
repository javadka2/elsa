"""Interactive, read-only evaluation of ELSA's intent router.

Run from this directory with the configured Groq router model and API key available:
    python3 evaluate_router.py

This script NEVER executes a tool. It only prints the route ELSA would choose.
Type arbitrary natural-language messages; no fixed question list is embedded.
"""
import asyncio
import json

from conversation.router import Router
from llm.groq_provider import GroqProvider


async def main() -> None:
    llm = GroqProvider()
    router = Router(llm)
    messages = []
    print("ELSA Router Evaluation — DRY RUN (no tools will be executed)")
    print("Type any sentence in Persian or English. Type /exit to stop.\n")
    try:
        while True:
            try:
                text = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                continue
            if text.casefold() in {"/exit", "exit", "quit"}:
                break

            candidate_gate = Router._matches_any(text.casefold(), Router.TOOL_PATTERNS)
            result = await router.route(
                text=text,
                messages=[*messages, {"role": "user", "content": text}],
                tool_activity=[],
            )
            print(f"Fast candidate gate: {'candidate' if candidate_gate else 'not matched'}")
            if result.get("type") == "tool":
                print("WOULD EXECUTE (NOT RUN):")
            elif result.get("type") == "expert":
                print("WOULD ROUTE TO EXPERT (NOT RUN):")
            else:
                print("WOULD ANSWER NORMALLY (NO TOOL):")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            messages.append({"role": "user", "content": text})
            messages = messages[-8:]
            print()
    finally:
        await llm.close()


if __name__ == "__main__":
    asyncio.run(main())
