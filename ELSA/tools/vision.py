"""Capture a local image and request analysis from the configured Groq vision model."""
from __future__ import annotations

import asyncio
import base64
import subprocess
import tempfile
from pathlib import Path

from config import VISION_MODEL
from llm.runtime import get_llm
from search.common import resolve_read_path
from tools.mac.common import msg

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
MAX_SIDE = 1280  # Bound image dimensions and upload size before any opted-in cloud request


def _system_prompt(language: str) -> str:
    if language == "en":
        return (
            "You are ELSA looking at an image the user shared. Answer the question about it "
            "in natural, concise English. Quote visible text exactly when it matters. "
            "If something is unreadable or not visible, say so instead of guessing."
        )
    return (
        "تو ELSA هستی و داری یه تصویر رو نگاه می‌کنی. به سؤال کاربر درباره‌ی تصویر "
        "با فارسی محاوره‌ای، کوتاه و روشن جواب بده. اگه متن داخل تصویر مهمه، دقیق نقلش کن. "
        "اگه چیزی خوانا یا دیده‌شدنی نیست، همین رو بگو و حدس نزن. مارک‌داون ننویس."
    )


def _prepare_jpeg(source: Path, target: Path) -> None:
    """Convert (HEIC, PNG...) to a downscaled JPEG with macOS `sips`."""
    subprocess.run(
        ["/usr/bin/sips", "-s", "format", "jpeg", "-Z", str(MAX_SIDE), str(source), "--out", str(target)],
        capture_output=True, check=True, timeout=30,
    )


async def _ask(image_path: Path, question: str, language: str) -> str:
    llm = get_llm()
    if llm is None:
        raise RuntimeError(msg(language, "مدل در دسترس نیست.", "The model isn't available."))
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    default_question = msg(language, "این تصویر چیه؟ خلاصه توضیح بده.", "What is in this image? Describe it briefly.")
    return await llm.chat(
        model=VISION_MODEL,
        messages=[
            {"role": "system", "content": _system_prompt(language)},
            {"role": "user", "content": question.strip() or default_question, "images": [encoded]},
        ],
        temperature=0.3,
    )


async def describe_screen(question: str = "", language: str = "fa") -> str:
    with tempfile.TemporaryDirectory(prefix="elsa-vision-") as folder:
        raw = Path(folder) / "screen.png"
        small = Path(folder) / "screen.jpg"
        try:
            await asyncio.to_thread(
                subprocess.run, ["/usr/sbin/screencapture", "-x", str(raw)], check=True, timeout=20
            )
            await asyncio.to_thread(_prepare_jpeg, raw, small)
        except Exception as error:
            return msg(
                language,
                f"نتونستم صفحه رو بگیرم ({error}). توی System Settings > Privacy > Screen Recording اجازه‌ی ترمینال یا Python رو بده.",
                f"I couldn't capture the screen ({error}). Allow your terminal/Python under System Settings > Privacy > Screen Recording.",
            )
        return (await _ask(small, question, language)).strip()


async def describe_image(path: str, question: str = "", language: str = "fa") -> str:
    source = resolve_read_path(path)
    if source.suffix.lower() not in IMAGE_EXTENSIONS:
        return msg(language, "این فایل تصویر نیست.", "That file isn't an image.")
    if not source.is_file():
        return msg(language, "فایل پیدا نشد.", "File not found.")
    with tempfile.TemporaryDirectory(prefix="elsa-vision-") as folder:
        small = Path(folder) / "image.jpg"
        try:
            await asyncio.to_thread(_prepare_jpeg, source, small)
        except Exception as error:
            return msg(language, f"نتونستم تصویر رو آماده کنم: {error}", f"I couldn't prepare the image: {error}")
        return (await _ask(small, question, language)).strip()
