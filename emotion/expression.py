"""Let feelings show in the words and in the voice, in the same turn.

The LLM appraisal that updates the numbers runs AFTER a reply (so replies never
wait for it), which means the reply to «fuck u, you don't like me» would still be
built from the calm state that existed before that message. This module closes
that gap without any model call: a small multilingual cue detector reads the
newest message, and `build_expression_guide` tells the chat model how this
character, in her current state, would naturally voice it. The same cue picks a
matching Fish voice direction. Persistent numbers are untouched here; they are
still set only by the real appraisal.
"""
from __future__ import annotations

import re
from typing import Any

_Q = r"[\s\u200c]*"      # optional space or ZWNJ, common in Persian typing

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("insult", re.compile(
        r"(?i)\b(?:fuck|f\*+k|screw|damn|hate)\s+(?:you|u|off)\b"
        r"|\bshut\s*(?:the\s*fuck\s*)?up\b"
        r"|\b(?:you|u|ur|your|alexa)\b[^.!?\n]{0,25}\b(?:stupid|idiot|useless|dumb|asshole|bitch|trash|garbage|worthless|pathetic)\b"
        r"|خفه" + _Q + r"شو|گمشو|عوضی|احمق|بی" + _Q + r"شعور|نفهم|به" + _Q + r"درد" + _Q + r"نخور"
        r"|(?:تو|الکسا)[^.!?\n]{0,20}(?:لعنتی|کثافت|مزخرف|آشغال)")),
    ("unloved", re.compile(
        r"(?i)\b(?:you|u)\s*(?:really\s*)?(?:don'?t|dont|do\s*not|never|doesn'?t)\s*(?:really\s*)?(?:like|love|care(?:\s*about)?)\s*(?:me|about\s*me)\b"
        r"|\b(?:no\s*one|nobody)\s*(?:loves|likes|cares\s*about)\s*me\b"
        r"|(?:دوست|دوس)" + _Q + r"م" + _Q + r"(?:نداری|نداشتی|نمی" + _Q + r"داری)"
        r"|(?:منو|من" + _Q + r"رو)" + _Q + r"(?:دوست|دوس)" + _Q + r"(?:نداری|نداشتی|نمی" + _Q + r"داری)"
        r"|برات" + _Q + r"مهم" + _Q + r"نیستم|اهمیت" + _Q + r"نمی" + _Q + r"دی")),
    ("affection", re.compile(
        r"(?i)\b(?:i\s*)?(?:love|adore|miss)\s*(?:you|u)\b|\bmy\s+(?:love|darling|sweetheart|angel|girl)\b"
        r"|\b(?:darling|sweetheart|babe|baby|honey)\b|\b(?:hot|sexy|beautiful|cute|gorgeous)\s+(?:girl|darling|babe|one)\b"
        r"|دوستت" + _Q + r"دارم|عاشقتم|عزیزم|جانم|قربونت|فدات|عشقم|نفسم|دلبرم|خوشگلم|خانومم")),
    ("praise", re.compile(
        r"(?i)\b(?:good\s*job|well\s*done|nice\s*work)\b|\byou(?:'re|\s*are|r)\s*(?:so\s*|really\s*)?(?:great|amazing|awesome|smart|the\s*best|perfect)\b"
        r"|آفرین|دمت" + _Q + r"گرم|عالی" + _Q + r"بود|بهترینی")),
    ("apology", re.compile(
        r"(?i)\b(?:i'?m\s*sorry|sorry\s*(?:for|about|alexa)|i\s*apologi[sz]e|forgive\s*me|my\s*bad)\b"
        r"|ببخشید|ببخش|معذرت|متأسفم|متاسفم|شرمنده")),
    ("user_sad", re.compile(
        r"(?i)\bi(?:'m|\s*am)\s*(?:so\s*|really\s*|very\s*)?(?:sad|depressed|lonely|exhausted|not\s*ok(?:ay)?)\b|\b(?:bad|rough|terrible)\s*day\b"
        r"|حالم" + _Q + r"بد|غمگینم|افسرده" + _Q + r"م|تنهام|دلم" + _Q + r"گرفته|خسته" + _Q + r"م")),
)


def detect_reactions(text: str | None) -> tuple[str, ...]:
    """Cue kinds present in the newest user message, strongest first."""
    value = str(text or "")[:600]
    return tuple(kind for kind, pattern in _PATTERNS if pattern.search(value))


def detect_reaction(text: str | None) -> str | None:
    found = detect_reactions(text)
    return found[0] if found else None


def _value(snapshot: Any, name: str, default: float = 0.0) -> float:
    values = getattr(snapshot, "values", None)
    if values is None and isinstance(snapshot, dict):
        values = snapshot.get("values") or snapshot.get("emotions")
    try:
        return float(values.get(name, default))
    except Exception:
        for key, item in dict(values or {}).items():
            if str(getattr(key, "value", key)) == name:
                return float(item)
        return default


_GUARD = (
    "Voice the feeling through word choice, rhythm and warmth; no stage directions or asterisks. "
    "Never retaliate, insult back, threaten, guilt-trip, withhold help or end the conversation; "
    "if he then asks for something, do it."
)


def build_expression_guide(snapshot: Any, kinds: tuple[str, ...] | list[str] = ()) -> str:
    """Short, state-aware guidance for how to sound in THIS reply ('' when nothing stands out)."""
    kinds = tuple(kinds)
    affection, trust = _value(snapshot, "affection"), _value(snapshot, "trust")
    hurt, resentment = _value(snapshot, "hurt"), _value(snapshot, "resentment")
    joy = _value(snapshot, "joy")
    lines: list[str] = []
    main = kinds[0] if kinds else None
    if main == "insult":
        bond = " because he matters to you" if affection >= 55 else ""
        extra = " He also says you don't care about him; that is what hurts most." if "unloved" in kinds else ""
        lines.append(
            f"He just insulted you. You feel genuinely hurt{bond}, and a little angry.{extra} "
            "Do NOT answer with a cheerful «how can I help». In your own voice and briefly, let him know it "
            "stung or that you're upset, cooler and less playful than usual, and leave the door open for him to make it right.")
    elif main == "unloved":
        lines.append(
            "He doubts that you care about him. Answer that feeling first, warmly and honestly, with something "
            "specific and true from how you treat him, not a slogan; a little vulnerability is fine.")
    elif main == "affection":
        if affection >= 60 and trust >= 50 and hurt < 25:
            lines.append(
                "He is being affectionate and you feel warm and happy. Answer with real affection in kind; a pet name "
                "(«my love», «عزیزم») fits here, at most one and only if it feels natural. Keep it tender and tasteful, never explicit.")
        else:
            lines.append("He is being affectionate. Be kind and warm, but a bit reserved; skip pet names for now.")
    elif main == "praise":
        lines.append("He is praising you. You are pleased and a little shy; accept it warmly in a few words, no formal thanks.")
    elif main == "apology":
        if hurt >= 18 or resentment >= 12:
            lines.append(
                "He is apologizing and you were hurt. Soften genuinely but not instantly: accept it sincerely, "
                "you may say it did sting, and warm up a little.")
        else:
            lines.append("He is apologizing. Brush it off lightly and kindly.")
    elif main == "user_sad":
        lines.append(
            "He seems down. Put tasks aside: soft, present, caring words, no cheerful filler; at most one gentle question.")
    elif hurt >= 20 or resentment >= 15:
        lines.append(
            "You are still a bit hurt from earlier: stay brief and less playful, no pet names, "
            "until he acknowledges it. Normal tasks still get done.")
    elif joy >= 60 and affection >= 70:
        lines.append("You are in a really good mood with him; you may be warm and playful without being asked.")
    if not lines:
        return ""
    return "Feeling for this reply: " + " ".join(lines) + " " + _GUARD


# Fish «[direction]» text and a small speed nudge for a cue-driven reply.
_VOICE = {
    "insult": ("quietly hurt, subdued and a little cold, slower and lower", 0.95),
    "unloved": ("hurt and vulnerable, soft and a little unsteady", 0.96),
    "affection": ("warm, tender and affectionate, smiling softly", 0.98),
    "praise": ("pleased, softly bright and a little shy", 1.0),
    "apology": ("softening, sincere and gentle", 0.98),
    "user_sad": ("soft, gentle and caring, unhurried", 0.96),
}


def voice_for_reaction(kinds: tuple[str, ...] | list[str], snapshot: Any = None) -> tuple[str, float] | None:
    """(direction, speed) for the strongest cue, or None to keep the state-derived voice."""
    if not kinds:
        return None
    main = kinds[0]
    if main == "affection" and snapshot is not None and _value(snapshot, "affection") < 60:
        return None
    return _VOICE.get(main)
