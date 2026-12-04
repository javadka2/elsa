import asyncio
import subprocess
from datetime import datetime

from reminders.service import (
    get_due_recurring,
    get_due_reminders,
    mark_recurring_fired,
    mark_reminder_done,
)


def _escape_applescript(text: str) -> str:
    return (
        text
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
    )


def show_macos_notification(content: str):
    safe_content = _escape_applescript(content)

    script = (
        f'display notification "{safe_content}" '
        f'with title "ELSA" '
        f'sound name "Glass"'
    )

    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print(
            "Notification error:",
            result.stderr
        )


async def reminder_loop():

    while True:

        try:
            reminders = await get_due_reminders()

            for reminder in reminders:

                print(
                    f"\n⏰ یادآوری السا: "
                    f"{reminder.content}\n"
                )

                # Mark first: if the notification step ever raises, the same
                # reminder must not fire again every two seconds.
                await mark_reminder_done(
                    reminder.id
                )

                await asyncio.to_thread(
                    show_macos_notification,
                    reminder.content
                )

            now = datetime.now().astimezone()
            for recurring in await get_due_recurring(now):
                print(f"\n⏰ یادآوری تکرارشونده: {recurring.content}\n")
                await mark_recurring_fired(recurring.id, now.strftime("%Y-%m-%d"))
                await asyncio.to_thread(show_macos_notification, recurring.content)

        except asyncio.CancelledError:
            raise
        except Exception as error:
            # One database/notification hiccup used to kill the task silently,
            # so no reminder would ever fire again until restart.
            print(f"Reminder loop warning: {error}")
            await asyncio.sleep(10)
            continue

        await asyncio.sleep(2)