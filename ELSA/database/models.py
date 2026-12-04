from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from database.db import Base


def utc_now():
    return datetime.now(timezone.utc)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now
    )


class Memory(Base):
    __tablename__ = "memories"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    category: Mapped[str] = mapped_column(
        String(50),
        default="general"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now
    )

class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    remind_at_ts: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        index=True
    )

    done: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now
    )


class MemoryEmbedding(Base):
    """Embedding of one memory, so only relevant memories enter the prompt."""

    __tablename__ = "memory_embeddings"

    memory_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    vector: Mapped[str] = mapped_column(Text, nullable=False)  # JSON list of floats


class RecurringReminder(Base):
    """Daily / weekday / weekly reminders (the one-shot table is `reminders`)."""

    __tablename__ = "recurring_reminders"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    rule: Mapped[str] = mapped_column(String(20), nullable=False)  # daily|weekdays|iran_workdays|weekly
    days: Mapped[str] = mapped_column(String(20), nullable=False)  # Monday=0 ... Sunday=6, e.g. "5,6,0,1,2"
    time_hm: Mapped[str] = mapped_column(String(5), nullable=False)  # "08:30"
    last_fired_date: Mapped[str] = mapped_column(String(10), default="", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

