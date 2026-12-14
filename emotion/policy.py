"""Conservative local gate for deciding when an emotional appraisal is useful.

This is only a request-saving prefilter. It does not interpret emotions, select
emotion deltas, or replace the semantic appraiser.
"""
from __future__ import annotations

import unicodedata


_ENGLISH_CUES = (
    "i feel", "i felt", "i'm happy", "i am happy", "i'm sad", "i am sad",
    "i'm angry", "i am angry", "i'm upset", "i am upset", "i'm worried",
    "i am worried", "i'm scared", "i am scared", "i'm lonely", "i am lonely",
    "i'm disappointed", "i am disappointed", "i miss you", "i missed you",
    "i love you", "i hate", "i trust you", "i don't trust", "i am sorry",
    "i'm sorry", "i apologize", "thank you", "thanks", "grateful", "appreciate",
    "forgive", "forgiveness", "jealous", "proud", "hurt", "betray", "ignored",
    "disrespected", "promise", "relationship", "friendship", "care about",
    "that meant", "that hurt", "made me", "you always", "you never",
    "i don't like", "i didn't like", "i was waiting", "excited", "relieved",
    "anxious", "afraid", "frustrated", "annoyed", "disappointed", "respect",
    "understand me", "listen to me", "you forgot", "you remembered",
    "good job", "nice of you", "how are you", "how have you been",
    "i liked", "i love", "i enjoy", "i value", "i admire", "i'm proud",
    "i am proud", "i'm grateful", "i am grateful", "i'm glad", "i am glad",
    "i'm excited", "i am excited", "i'm relieved", "i am relieved",
    "thoughtful", "that was kind", "kind of you", "that means a lot",
    "talk to you", "talk with you", "between us", "our relationship",
)

_PERSIAN_CUES = (
    "احساس می کنم", "احساس میکنم", "حس می کنم", "حس میکنم", "خوشحالم",
    "خوشحال شدم", "ناراحتم", "ناراحت شدم", "دلخور", "دلگیر", "عصبانی",
    "عصبانیم", "خشمگین", "نگرانم", "نگران شدم", "می ترسم", "میترسم",
    "ترسیدم", "دلم تنگ", "دلتنگ", "دوستت دارم", "دوست دارم", "عاشق",
    "متنفر", "بهت اعتماد", "اعتماد ندارم", "حسادت", "حسود", "افتخار می کنم",
    "شرمنده", "احساس گناه", "امیدوارم", "ناامید", "ممنون", "متشکرم",
    "سپاسگزارم", "ببخش", "معذرت", "قهر", "آشتی", "دلجویی", "قول دادی",
    "قول میدم", "خیانت", "بی احترامی", "بی‌احترامی", "بی توجه", "بی‌توجه",
    "رابطه", "مهربونی", "مهربان", "با محبت", "دلم شکست", "خوشم اومد",
    "ازت خوشم", "از حرفت", "از رفتارت", "باعث شدی", "دوستت", "تنهایی",
    "غمگین", "از تو ممنونم", "ازت ممنونم", "از تو دلخورم", "از دستت ناراحتم",
    "تو همیشه", "تو هیچوقت", "بهت افتخار", "عالی بود", "کارت خوب بود",
    "چطوری", "حالت چطوره", "خوبی؟", "لطف کردی", "خیلی لطف کردی",
    "دستت درد نکنه", "آفرین", "ممنون که", "چه مهربون",
)

_RELATION_CUES = (
    "between us", "our relationship", "you said", "you did", "you forgot",
    "you remembered", "you never", "you always", "talk to you", "talk with you",
    "with you", "about you", "i need to talk", "تو همیشه", "تو هیچوقت",
    "بینمون", "باهم", "رابطه", "حرفمون", "رفتارت", "جوابت", "از دستت",
    "با تو", "دوستت", "دلم برات",
)


def _normalise(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    value = value.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    return " ".join(value.split())


def should_appraise_message(message: str, *, relational_mode: str = "open") -> bool:
    """Return True only for likely emotional/relational events or repair attempts."""
    text = _normalise(message)
    if len(text) < 4:
        return False
    if any(cue in text for cue in _ENGLISH_CUES) or any(cue in text for cue in _PERSIAN_CUES):
        return True
    if str(relational_mode or "open").lower() in {"sulking", "angry", "anxious", "guarded"}:
        return any(cue in text for cue in _RELATION_CUES)
    return False
