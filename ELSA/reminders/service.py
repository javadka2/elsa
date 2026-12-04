import time
from datetime import datetime

from sqlalchemy import select, update

from database.db import SessionLocal
from database.models import RecurringReminder, Reminder


def parse_reminder_time(when: str) -> int:
    when = when.replace("Z", "+00:00")

    remind_at = datetime.fromisoformat(when)

    if remind_at.tzinfo is None:
        local_timezone = datetime.now().astimezone().tzinfo
        remind_at = remind_at.replace(
            tzinfo=local_timezone
        )

    timestamp = int(remind_at.timestamp())

    if timestamp <= int(time.time()):
        raise ValueError(
            "زمان یادآوری باید در آینده باشد."
        )

    return timestamp


async def create_reminder(
    content: str,
    when: str
) -> Reminder:

    timestamp = parse_reminder_time(when)

    async with SessionLocal() as session:

        reminder = Reminder(
            content=content,
            remind_at_ts=timestamp
        )

        session.add(reminder)
        await session.commit()
        await session.refresh(reminder)

        return reminder


async def get_due_reminders() -> list[Reminder]:

    now = int(time.time())

    async with SessionLocal() as session:

        result = await session.execute(
            select(Reminder)
            .where(
                Reminder.done.is_(False),
                Reminder.remind_at_ts <= now
            )
            .order_by(Reminder.remind_at_ts)
        )

        return list(result.scalars())


async def mark_reminder_done(
    reminder_id: int
):

    async with SessionLocal() as session:

        await session.execute(
            update(Reminder)
            .where(Reminder.id == reminder_id)
            .values(done=True)
        )

        await session.commit()


RULE_DAYS = {
    "daily": {0, 1, 2, 3, 4, 5, 6},
    "weekdays": {0, 1, 2, 3, 4},          # Monday-Friday
    "iran_workdays": {5, 6, 0, 1, 2},     # Saturday-Wednesday
}


def days_for_rule(rule: str, weekday: int | None) -> set[int]:
    rule = rule.strip().lower()
    if rule == "weekly":
        if weekday is None or not 0 <= int(weekday) <= 6:
            raise ValueError("weekly needs weekday 0-6 (Monday=0).")
        return {int(weekday)}
    if rule not in RULE_DAYS:
        raise ValueError("rule must be daily, weekdays, iran_workdays or weekly.")
    return set(RULE_DAYS[rule])


def is_recurring_due(days: str, time_hm: str, last_fired_date: str, now: datetime) -> bool:
    """Due once per matching day, from the chosen time onwards (also if ELSA started late)."""
    today = now.strftime("%Y-%m-%d")
    if last_fired_date == today:
        return False
    if now.weekday() not in {int(d) for d in days.split(",") if d != ""}:
        return False
    hour, minute = (int(part) for part in time_hm.split(":"))
    return (now.hour, now.minute) >= (hour, minute)


async def create_recurring(content: str, rule: str, time_hm: str, weekday: int | None = None) -> RecurringReminder:
    days = days_for_rule(rule, weekday)
    hour, minute = (int(part) for part in time_hm.strip().split(":"))
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("time must be HH:MM")
    async with SessionLocal() as session:
        row = RecurringReminder(
            content=content,
            rule=rule.strip().lower(),
            days=",".join(str(d) for d in sorted(days)),
            time_hm=f"{hour:02d}:{minute:02d}",
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def list_recurring() -> list[RecurringReminder]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(RecurringReminder).where(RecurringReminder.active.is_(True)).order_by(RecurringReminder.id)
        )
        return list(result.scalars())


async def delete_recurring(reminder_id: int) -> bool:
    async with SessionLocal() as session:
        result = await session.execute(
            update(RecurringReminder)
            .where(RecurringReminder.id == int(reminder_id), RecurringReminder.active.is_(True))
            .values(active=False)
        )
        await session.commit()
        return bool(result.rowcount)


async def get_due_recurring(now: datetime | None = None) -> list[RecurringReminder]:
    now = now or datetime.now().astimezone()
    return [
        row for row in await list_recurring()
        if is_recurring_due(row.days, row.time_hm, row.last_fired_date, now)
    ]


async def mark_recurring_fired(reminder_id: int, date_text: str) -> None:
    async with SessionLocal() as session:
        await session.execute(
            update(RecurringReminder).where(RecurringReminder.id == reminder_id).values(last_fired_date=date_text)
        )
        await session.commit()


async def upcoming_today() -> list[Reminder]:
    """One-shot reminders still pending before midnight."""
    now = datetime.now().astimezone()
    end = now.replace(hour=23, minute=59, second=59)
    async with SessionLocal() as session:
        result = await session.execute(
            select(Reminder)
            .where(Reminder.done.is_(False), Reminder.remind_at_ts <= int(end.timestamp()))
            .order_by(Reminder.remind_at_ts)
        )
        return list(result.scalars())

