"""Tone and reasoning-mode detection: a one-line hint for the prompt and a
sampling temperature (creative = looser, precise = tighter)."""
from __future__ import annotations

import re

from conversation.normalize import normalize_text

_FORMAL = re.compile(r"(?:\bشما\b|لطفا|لطفاً|ممنون می ?شم|خواهشمند|بفرمایید|محترم|\bplease\b|\bwould you\b|\bcould you\b|kindly)", re.I)
_CASUAL = re.compile(r"(?:داداش|رفیق|جونم|قربونت|مچکر|مرسی|ایول|دمت گرم|ای بابا|\bhey\b|\byo\b|\bbro\b|lol|haha|:\)|😂)", re.I)
_FRUSTRATED = re.compile(
    r"(?:کار نمی ?کنه|درست نمی ?شه|نمیشه|خراب|لعنتی|اه+\b|چرا (?:اینجوری|همش|هیچ)|دوباره خطا|باز هم|\bwhy (?:doesn't|does not|won't)\b|doesn't work|not working|\bugh\b|!!+)",
    re.I,
)
_EMOTIONS = {
    "tired": r"(?:خسته ام|خسته م|خستمه|کلافه|بی ?حوصله|\btired\b|exhausted|burn(?:ed|t) out)",
    "sad": r"(?:ناراحت|غمگین|دلم گرفته|افسرده|تنهام|\bsad\b|lonely|depressed|down today)",
    "anxious": r"(?:استرس|نگران|دلشوره|می ?ترسم|\banxious\b|stressed|worried|nervous)",
    "angry": r"(?:عصبانی|حرصم|دیوونه ام کرد|\bangry\b|furious|pissed)",
    "happy": r"(?:خوشحال|عالی شد|ایول|دمت گرم|\bhappy\b|awesome|yay|great news)",
}
_CREATIVE = re.compile(
    r"(?:شعر|داستان|ایده|خلاقانه|پیشنهاد (?:اسم|بده)|اسم (?:بذار|پیشنهاد)|شعار|متن تبلیغاتی|سناریو|brainstorm|\bpoem\b|\bstory\b|\bideas?\b|creative|slogan|name suggestions?|\blyrics?\b)",
    re.I,
)
_PRECISE = re.compile(
    r"(?:دقیق|حساب کن|محاسبه|چند درصد|چقدر می ?شه|ترجمه|تعریف|تفاوت|کد|خطا|error|bug|فرمول|تاریخ|\bexactly\b|calculate|\bcode\b|\bsum\b|convert|\bdefinition\b|\d+\s*[\+\-\*/x×÷]\s*\d+)",
    re.I,
)
TEMPERATURE = {"creative": 0.9, "normal": 0.65, "precise": 0.25}


def detect_mode(text: str) -> str:
    folded = normalize_text(text)
    if _CREATIVE.search(folded) and not _PRECISE.search(folded):
        return "creative"
    if _PRECISE.search(folded):
        return "precise"
    return "normal"


def detect_tone(text: str) -> dict:
    folded = normalize_text(text)
    emotion = next((name for name, pattern in _EMOTIONS.items() if re.search(pattern, folded, re.I)), None)
    return {
        "formal": bool(_FORMAL.search(folded)) and not _CASUAL.search(folded),
        "casual": bool(_CASUAL.search(folded)),
        "frustrated": bool(_FRUSTRATED.search(folded)),
        "emotion": emotion,
        "terse": len(folded) <= 14,
        "long": len(folded) >= 280,
    }


def style_hint(text: str, language: str) -> str:
    """Short, concrete instructions; empty when the default style is right."""
    tone, mode = detect_tone(text), detect_mode(text)
    fa = language != "en"
    parts: list[str] = []
    if tone["emotion"] in {"tired", "sad", "anxious", "angry"}:
        parts.append("کاربر حالش خوب نیست. اول تو یک جملهٔ کوتاه و صمیمی همدردی کن، بدون نصیحت‌کردن، بعد اگه کاری ازت خواسته کمک کن." if fa
                     else "The user seems down. Open with one short, warm sentence of empathy (no lecturing), then help with what they asked.")
    elif tone["emotion"] == "happy":
        parts.append("کاربر خوشحاله؛ با انرژی و کوتاه همراهی کن." if fa else "The user is happy; match their energy, keep it short.")
    if tone["frustrated"]:
        parts.append("کاربر کلافه‌ست. یک بار کوتاه عذرخواهی کن و مستقیم برو سراغ راه‌حل؛ توضیح اضافه نده." if fa
                     else "The user is frustrated. Apologise once, briefly, then go straight to the fix.")
    if tone["formal"]:
        parts.append("لحن رسمی‌تر و محترمانه بنویس (شما)." if fa else "Use a slightly more formal, polite tone.")
    elif tone["casual"] and fa:
        parts.append("لحن خودمونی و راحت داشته باش.")
    if tone["terse"] and not parts:
        parts.append("پیام کاربر خیلی کوتاهه؛ جواب هم کوتاه باشه (یک یا دو جمله)." if fa else "The message is very short; keep the answer to one or two sentences.")
    if mode == "creative":
        parts.append("این یک درخواست خلاقه: آزاد باش، چند گزینه‌ی واقعاً متفاوت بده و کلیشه ننویس." if fa
                     else "This is a creative request: be free, offer genuinely different options, avoid clichés.")
    elif mode == "precise":
        parts.append("این یک سؤال دقیقه: فقط چیزی بگو که مطمئنی، حدس نزن، و اگه مطمئن نیستی همین رو بگو." if fa
                     else "This needs precision: state only what you are sure of, never guess, and say so when unsure.")
    return " ".join(parts)
