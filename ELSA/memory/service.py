from sqlalchemy import delete, select

from database.db import SessionLocal
import json

from database.models import ConversationMessage, Memory, MemoryEmbedding


async def save_message(role: str, content: str):
    async with SessionLocal() as session:
        message = ConversationMessage(
            role=role,
            content=content
        )

        session.add(message)
        await session.commit()
        return message.id


async def delete_message(message_id: int) -> None:
    """Remove an unanswered user turn after a failed/cancelled request."""
    async with SessionLocal() as session:
        await session.execute(
            delete(ConversationMessage).where(ConversationMessage.id == int(message_id))
        )
        await session.commit()


async def get_recent_messages(limit: int = 12) -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(ConversationMessage)
            .order_by(ConversationMessage.id.desc())
            .limit(limit)
        )

        messages = list(result.scalars())

    messages.reverse()

    return [
        {
            "role": message.role,
            "content": message.content
        }
        for message in messages
    ]


async def get_recent_messages_timed(limit: int = 12) -> list[dict]:
    """Like get_recent_messages, plus an ISO timestamp for the UI."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(ConversationMessage)
            .order_by(ConversationMessage.id.desc())
            .limit(limit)
        )

        messages = list(result.scalars())

    messages.reverse()

    return [
        {
            "role": message.role,
            "content": message.content,
            "ts": message.created_at.isoformat() if message.created_at else None,
        }
        for message in messages
    ]


async def save_memory(
    content: str,
    category: str = "general"
) -> bool:

    async with SessionLocal() as session:

        result = await session.execute(
            select(Memory).where(
                Memory.content == content
            )
        )

        existing = result.scalar_one_or_none()

        if existing:
            return False

        memory = Memory(
            content=content,
            category=category
        )

        session.add(memory)

        await session.commit()

        return True


async def get_memories(limit: int = 30) -> list[str]:
    async with SessionLocal() as session:

        result = await session.execute(
            select(Memory)
            .order_by(Memory.id.desc())
            .limit(limit)
        )

        memories = list(result.scalars())

    memories.reverse()

    return [
        memory.content
        for memory in memories
    ]


async def get_memory_records(limit: int = 200) -> list[dict]:
    """Newest first, with ids (needed for embeddings)."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(Memory).order_by(Memory.id.desc()).limit(limit)
        )
        return [
            {"id": row.id, "content": row.content, "category": row.category}
            for row in result.scalars()
        ]


async def get_memory_embeddings(ids: list[int], model: str) -> dict[int, list[float]]:
    if not ids:
        return {}
    async with SessionLocal() as session:
        result = await session.execute(
            select(MemoryEmbedding).where(
                MemoryEmbedding.memory_id.in_(ids),
                MemoryEmbedding.model == model,
            )
        )
        return {row.memory_id: json.loads(row.vector) for row in result.scalars()}


async def save_memory_embeddings(items: dict[int, list[float]], model: str) -> None:
    if not items:
        return
    async with SessionLocal() as session:
        for memory_id, vector in items.items():
            await session.merge(
                MemoryEmbedding(
                    memory_id=memory_id,
                    model=model,
                    vector=json.dumps([round(float(x), 6) for x in vector]),
                )
            )
        await session.commit()


async def search_messages(query: str, limit: int = 8) -> list[dict]:
    """Plain-text search through the whole conversation history."""
    needle = f"%{query.strip()}%"
    async with SessionLocal() as session:
        result = await session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.content.like(needle))
            .order_by(ConversationMessage.id.desc())
            .limit(limit)
        )
        return [
            {
                "role": row.role,
                "content": row.content,
                "ts": row.created_at.isoformat() if row.created_at else None,
            }
            for row in result.scalars()
        ]

