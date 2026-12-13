from __future__ import annotations

import os

# Some macOS/IDE sessions leak libmalloc debug variables into child Python
# processes. Clearing them before importing ELSA modules prevents the noisy
# "MallocStackLogging: can't turn off..." lines from child processes.
for _key in list(os.environ):
    if _key.startswith("Malloc"):
        os.environ.pop(_key, None)

import asyncio
import signal
import subprocess
import sys

from conversation.engine import ConversationEngine
from conversation.turn import run_turn
from database.db import close_db, init_db
from lifecycle import is_sleep_command, sleep_reply
from reminders.scheduler import reminder_loop
from config import ELSA_NETWORK_ENABLED


UI_MODE = "--ui" in sys.argv or os.getenv("ELSA_UI", os.getenv("EDITH_UI", "")).strip() == "1"


def _notify(message: str, title: str = "Alexa") -> None:
    """Best-effort macOS notification. Never blocks or breaks ELSA."""
    safe_message = message.replace("\\", "\\\\").replace('"', '\\"')
    safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
    script = f'display notification "{safe_message}" with title "{safe_title}"'
    try:
        subprocess.Popen(
            ["/usr/bin/osascript", "-e", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        pass


async def main() -> None:
    """Text-only Alexa.

    Voice (TTS, speech input, wake word) was removed on purpose and will be
    rebuilt from scratch. Typed chat is the only input; ``--ui`` serves the HUD.
    """
    print("\nStarting Alexa...", flush=True)

    # The launcher (and a closing Terminal window) stop ELSA with SIGTERM/SIGHUP:
    # turn that into a normal cancellation so the cleanup below still runs.
    main_task = asyncio.current_task()
    for stop_signal in (signal.SIGTERM, signal.SIGHUP):
        try:
            asyncio.get_running_loop().add_signal_handler(stop_signal, main_task.cancel)
        except (NotImplementedError, RuntimeError):
            pass

    elsa: ConversationEngine | None = None
    network_manager = None
    reminder_task: asyncio.Task | None = None
    full_shutdown = False

    try:
        # Put startup inside the cleanup scope too: a DB/model initialization
        # failure must not leave an open HTTP client or database connection.
        await init_db()
        groq_proxy_url = None
        if ELSA_NETWORK_ENABLED:
            from network.manager import NetworkManager

            network_manager = NetworkManager(notifier=_notify)
            # Fail closed: if the private Xray route is unavailable, do not
            # silently send Groq requests over the Mac's ordinary/V2Box route.
            await network_manager.start()
            groq_proxy_url = network_manager.proxy_url
        elsa = ConversationEngine(proxy_url=groq_proxy_url)
        await elsa.initialize()
        reminder_task = asyncio.create_task(reminder_loop())

        print("\nAlexa is running ✅")
        print("⌨️ Typed chat: ready (voice runs as a separate service in ./voice)")
        _notify("الکسا روشنه و آماده‌ست.")

        if UI_MODE:
            # The HUD talks to ELSA through the local WebSocket bridge.
            from bridge import run_bridge

            print("Waiting for the HUD. Press Ctrl+C to quit.\n")
            full_shutdown = await run_bridge(elsa)
            return

        print("Type 'exit' to quit.\n")

        while True:
            try:
                user_input = await asyncio.to_thread(input, "You: ")
            except (EOFError, KeyboardInterrupt):
                print()
                break

            user_input = user_input.strip()
            if not user_input:
                continue

            if user_input.lower() == "exit":
                print("Alexa: See you, Javad 👋")
                break

            if is_sleep_command(user_input):
                reply = sleep_reply(elsa.last_language)
                print(f"\nAlexa: {reply}\n")
                _notify("الکسا خاموش شد.")
                full_shutdown = True
                break

            printed = False

            def _print_chunk(chunk: str) -> None:
                nonlocal printed
                if not printed:
                    print("\nAlexa: ", end="", flush=True)
                    printed = True
                print(chunk, end="", flush=True)

            try:
                turn = await run_turn(elsa, user_input, on_chunk=_print_chunk)
            except Exception as error:
                if printed:
                    print()
                print(f"\nError: {error}\n")
                continue

            if turn.streamed:
                print("\n", flush=True)
            else:
                print(f"\nAlexa: {turn.response}\n")

    finally:
        if reminder_task is not None:
            reminder_task.cancel()
            try:
                await reminder_task
            except asyncio.CancelledError:
                pass

        try:
            if elsa is not None:
                await elsa.close(unload_models=full_shutdown)
        finally:
            try:
                if network_manager is not None:
                    await network_manager.stop()
            finally:
                await close_db()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass  # stopped by Ctrl+C / the launcher; cleanup already ran in main()
