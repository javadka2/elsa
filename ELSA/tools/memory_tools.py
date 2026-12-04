from memory.service import save_memory


async def save_memory_tool(
    content: str,
    category: str = "general",
    language: str = "fa",
) -> str:
    created = await save_memory(
        content=content,
        category=category,
    )

    if not created:
        if language == "en":
            return "I already had that in memory."
        return "این رو از قبل توی حافظه داشتم."

    if language == "en":
        return f"Got it, I'll remember that: {content}"

    return f"باشه، یادم می‌مونه: {content}"
