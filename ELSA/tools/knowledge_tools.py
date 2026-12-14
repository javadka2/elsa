"""Answer questions FROM the user's own files and say which files were used."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import numpy as np

from config import (
    CHAT_KEEP_ALIVE,
    CHAT_MODEL,
    CHAT_NUM_CTX,
    GROQ_ALLOW_FILE_CONTENT_UPLOAD,
    SEARCH_SEMANTIC_AUTO_INDEX,
    SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES,
    SEARCH_SEMANTIC_MODEL,
)
from llm.runtime import get_llm
from search.common import resolve_read_path
from search.documents import extract_text
from search.semantic import (
    OllamaEmbedder, _chunk_text, _doc_prefix, _query_prefix, active_search_model, retrieve_chunks,
)
from search.service import _remember_paths
from tools.mac.common import msg

CONTEXT_CHARS = 5000  # bounded excerpt size; file excerpts require explicit cloud-upload opt-in
SUMMARY_WORDS = re.compile(r"(خلاصه|چکیده|درباره.?ی چیه|درباره چیه|summar|overview|what is this (?:about|document))", re.I)


def _system_prompt(language: str) -> str:
    if language == "en":
        return (
            "You answer the user's question using ONLY the numbered excerpts from their files. "
            "Be concise and accurate. Mention the excerpt number like [2] when you use it. "
            "If the excerpts do not contain the answer, say you could not find it in the files; never invent facts."
        )
    return (
        "فقط و فقط از روی بخش‌های شماره‌دارِ فایل‌های کاربر به سؤالش جواب بده. کوتاه و دقیق باش "
        "و وقتی از یه بخش استفاده می‌کنی شمارش رو مثل [2] بنویس. "
        "اگه جواب توی بخش‌ها نبود، بگو توی فایل‌ها پیداش نکردم و هیچ‌وقت چیزی از خودت نساز. "
        "فارسی محاوره‌ای بنویس و مارک‌داون استفاده نکن."
    )


def _build_context(chunks: list[dict]) -> str:
    parts, used = [], 0
    for index, chunk in enumerate(chunks, start=1):
        block = f"[{index}] {Path(chunk['path']).name}\n{chunk['text'].strip()}"
        if used + len(block) > CONTEXT_CHARS and parts:
            break
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


async def _answer(question: str, chunks: list[dict], language: str) -> str:
    if not GROQ_ALLOW_FILE_CONTENT_UPLOAD:
        return msg(
            language,
            "برای حفظ حریم خصوصی، ارسال متن فایل‌ها به Groq فعلاً خاموشه. "
            "اگر می‌خوای ELSA محتوای فایل رو برای پاسخ‌گویی به Groq بفرسته، "
            "با اطلاع از ارسال ابری، GROQ_ALLOW_FILE_CONTENT_UPLOAD=true رو در ELSA/.env فعال کن.",
            "For privacy, sending local file excerpts to Groq is disabled. "
            "If you want ELSA to send file excerpts to Groq for Q&A, knowingly enable "
            "GROQ_ALLOW_FILE_CONTENT_UPLOAD=true in ELSA/.env.",
        )
    llm = get_llm()
    if llm is None:
        raise RuntimeError(msg(language, "مدل در دسترس نیست.", "The model isn't available."))
    context = _build_context(chunks)
    answer = await llm.chat(
        model=CHAT_MODEL,
        messages=[
            {"role": "system", "content": _system_prompt(language)},
            {"role": "user", "content": f"{context}\n\n---\n{question}"},
        ],
        temperature=0.2,
        keep_alive=CHAT_KEEP_ALIVE,
        num_ctx=CHAT_NUM_CTX,
    )
    names = []
    for chunk in chunks:
        name = Path(chunk["path"]).name
        if name not in names:
            names.append(name)
    label = msg(language, "منابع", "Sources")
    return f"{answer.strip()}\n\n{label}: " + "، ".join(names) if language != "en" else f"{answer.strip()}\n\n{label}: " + ", ".join(names)


async def ask_files(question: str, root: str = "home", limit: int = 6, language: str = "fa") -> str:
    """Answer a question from the semantic index of the user's files."""
    try:
        chunks = await retrieve_chunks(
            question,
            root=root,
            model=await active_search_model(),
            top_k=max(2, min(int(limit), 10)),
            auto_index=SEARCH_SEMANTIC_AUTO_INDEX,
            auto_index_max_files=SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES,
        )
    except Exception as error:
        return msg(language, f"جست‌وجوی فایل‌ها آماده نیست: {error}", f"File search isn't ready: {error}")
    if not chunks:
        return msg(
            language,
            "توی فایل‌هات چیز مرتبطی پیدا نکردم. شاید ایندکس هنوز ساخته نشده؛ بگو «ایندکس فایل‌ها رو بساز».",
            "I found nothing relevant in your files. The index may not be built yet; ask me to build the search index.",
        )
    _remember_paths([chunk["path"] for chunk in chunks])
    return await _answer(question, chunks, language)


def _keyword_score(question: str, text: str) -> int:
    words = {w for w in re.findall(r"[\w\u0600-\u06FF]{3,}", question.lower())}
    lowered = text.lower()
    return sum(1 for w in words if w in lowered)


async def _rank_document_chunks(question: str, chunks: list[str], top: int = 4) -> list[int]:
    if SUMMARY_WORDS.search(question):
        step = max(1, len(chunks) // top)
        return sorted({0, *range(0, len(chunks), step)})[:top + 1]
    try:
        model = await active_search_model()
        embedder = OllamaEmbedder(model)
        try:
            vectors: list[np.ndarray] = []
            doc_prefix = _doc_prefix(model)
            for offset in range(0, len(chunks), 8):
                vectors.extend(await embedder.embed([doc_prefix + c for c in chunks[offset:offset + 8]]))
            query = (await embedder.embed([_query_prefix(model) + question]))[0]
        finally:
            await embedder.close()
        qn = float(np.linalg.norm(query)) or 1.0
        scores = [float(np.dot(query, v) / (qn * (float(np.linalg.norm(v)) or 1.0))) for v in vectors]
    except Exception:
        scores = [float(_keyword_score(question, c)) for c in chunks]
    return sorted(sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:top])


async def ask_document(path: str, question: str = "", language: str = "fa") -> str:
    """Answer a question about ONE file (PDF, Word, Excel, PowerPoint, text, code...)."""
    try:
        file_path = resolve_read_path(path)
        text = await asyncio.to_thread(extract_text, file_path, max_chars=180_000)
    except Exception as error:
        return msg(language, f"نتونستم فایل رو بخونم: {error}", f"I couldn't read that file: {error}")
    if not text.strip():
        return msg(language, "توی این فایل متنی پیدا نکردم.", "I found no text in that file.")

    question = question.strip() or msg(language, "این فایل درباره‌ی چیه؟ خلاصه‌اش کن.", "What is this file about? Summarize it.")
    if len(text) <= CONTEXT_CHARS:
        picked = [{"path": str(file_path), "text": text}]
    else:
        chunks = _chunk_text(text, size=1100, overlap=140, max_chunks=240)
        indexes = await _rank_document_chunks(question, chunks)
        picked = [{"path": str(file_path), "text": chunks[i]} for i in indexes]
    _remember_paths([file_path])
    return await _answer(question, picked, language)
