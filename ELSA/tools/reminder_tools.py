from datetime import datetime

from reminders.service import (
    create_reminder as create_reminder_record,
)


async def create_reminder(
    content: str,
    when: str,
    language: str = "fa",
) -> str:
    reminder = await create_reminder_record(
        content=content,
        when=when,
    )

    local_time = datetime.fromtimestamp(
        reminder.remind_at_ts
    ).astimezone()

    formatted_time = local_time.strftime(
        "%Y-%m-%d %H:%M"
    )

    if language == "en":
        return (
            "Reminder set ✅\n"
            f"{content}\n"
            f"Time: {formatted_time}"
        )

    return (
        "یادآوری ثبت شد ✅\n"
        f"{content}\n"
        f"زمان: {formatted_time}"
    )
