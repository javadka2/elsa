from pathlib import Path
import os

from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
)
from sqlalchemy.orm import DeclarativeBase

from database.identity_migration import preserve_legacy_database


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

DATA_DIR.mkdir(exist_ok=True)

DATABASE_PATH = DATA_DIR / "elsa.db"
LEGACY_DATABASE_CANDIDATES = (
    DATA_DIR / "edith.db",
    BASE_DIR.parent / "EDITH" / "data" / "edith.db",
    BASE_DIR.parent.parent / "EDITH-full" / "EDITH" / "data" / "edith.db",
)
_configured_legacy_db = (
    Path(os.getenv("ELSA_LEGACY_DATABASE_PATH", "")).expanduser()
    if os.getenv("ELSA_LEGACY_DATABASE_PATH")
    else None
)
preserve_legacy_database(
    DATABASE_PATH,
    LEGACY_DATABASE_CANDIDATES,
    configured_legacy_path=_configured_legacy_db,
)

DATABASE_URL = f"sqlite+aiosqlite:///{DATABASE_PATH}"


engine = create_async_engine(DATABASE_URL)


SessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False
)


class Base(DeclarativeBase):
    pass


async def init_db():
    from database.models import (
        ConversationMessage,
        Memory,
        MemoryEmbedding,
        RecurringReminder,
        Reminder,
    )

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

async def close_db():
    await engine.dispose()
    