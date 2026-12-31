"""Non-verbal sounds (laughs, kisses, sobs ...) that she can make while speaking.

Flow:
  chat model writes a marker such as ``{kiss}`` in its reply
  -> the HUD hides it (ui/src/lib/vocalCues.js)
  -> the voice service keeps it through text cleaning as one private-use character
  -> `expand_cues` turns it into the matching Fish Audio [bracket] cue plus a few
     sound-words, because Fish recommends text after a sound effect.

The Fish tags below come from Fish's emotion reference ([laughing], [chuckling],
[sobbing], [sighing], [clear throat] are documented; [soft kiss sound] and the
smile/whisper cues are free-form natural language, which S2/S3 models accept but
do not guarantee). Edit CUES to tune what you hear.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Cue:
    key: str
    tag: str                 # Fish bracket cue
    en: str                  # sound-words that follow the tag (English)
    fa: str                  # same, for Persian sentences
    aliases: tuple[str, ...] = ()


CUES: tuple[Cue, ...] = (
    Cue("laugh", "[laughing]", "ha ha ha", "ها ها ها", ("laughs", "laughing", "lol", "laugh_loud", "loud_laugh")),
    Cue("giggle", "[chuckling]", "heh heh", "هی هی", ("giggles", "chuckle", "chuckles", "soft_laugh", "softlaugh", "laugh_soft")),
    Cue("smile", "[smiling warmly]", "", "", ("smiles", "smiling", "grin")),
    Cue("kiss", "[soft kiss sound]", "mmmwah", "موآ", ("kisses", "mwah", "blow_kiss", "kiss_sound", "blows_a_kiss")),
    Cue("cry", "[sobbing]", "hic... hic", "هیق... هیق", ("cries", "crying", "sob", "sobs", "weep", "weeps")),
    Cue("sigh", "[sighing]", "", "", ("sighs",)),
    Cue("gasp", "[gasp]", "", "", ("gasps", "oh")),
    Cue("whisper", "[whispering]", "", "", ("whispers",)),
    Cue("ahem", "[clear throat]", "ahem", "اِهم", ("clear_throat", "cough")),
)

BY_KEY = {cue.key: cue for cue in CUES}
_LOOKUP = {}
for _cue in CUES:
    _LOOKUP[_cue.key] = _cue
    for _alias in _cue.aliases:
        _LOOKUP[_alias] = _cue
_ORDER = {cue.key: index for index, cue in enumerate(CUES)}

_BASE = 0xE000                                  # private-use characters survive text cleaning
_MARKER = re.compile(r"\{\s*([A-Za-z][A-Za-z _-]{1,24}?)\s*\}")
_ACTION = re.compile(                           # tolerant form some models prefer: *laughs softly*
    r"\*\s*(?:laughs?|laughing|giggles?|chuckles?|smiles?|smiling|kisses|blows? a kiss|cries|crying|sobs?|sighs?|gasps?|whispers?)"
    r"(?:\s+(?:softly|gently|loudly|warmly|quietly|a little))?\s*\*", re.IGNORECASE)
_PERSIAN = re.compile(r"[\u0600-\u06FF]")
_PUA = re.compile("[\ue000-\ue0ff]")


def _normalise(word: str) -> str:
    return re.sub(r"[\s-]+", "_", word.strip().lower())


def _cue_from_words(text: str) -> Cue | None:
    word = _normalise(text.strip("* "))
    if word in _LOOKUP:
        return _LOOKUP[word]
    if "kiss" in word:
        return BY_KEY["kiss"]
    if "laugh" in word:
        return BY_KEY["giggle"] if re.search(r"soft|gentl|quiet|little", word) else BY_KEY["laugh"]
    for key in ("giggle", "chuckle"):
        if key in word:
            return BY_KEY["giggle"]
    for key in ("smile", "cry", "sob", "sigh", "gasp", "whisper"):
        if key in word:
            return _LOOKUP.get(key) or BY_KEY.get(key)
    return None


def _marker(cue: Cue) -> str:
    return chr(_BASE + _ORDER[cue.key])


def encode_cues(text: str) -> str:
    """Replace known markers by one private character; unknown {words} are dropped."""
    def brace(match: re.Match[str]) -> str:
        cue = _cue_from_words(match.group(1))
        return _marker(cue) if cue else ""

    def action(match: re.Match[str]) -> str:
        cue = _cue_from_words(match.group(0))
        return _marker(cue) if cue else match.group(0)

    return _MARKER.sub(brace, _ACTION.sub(action, str(text or "")))


def expand_cues(text: str, persian: bool | None = None) -> str:
    """Turn encoded cues into Fish bracket tags followed by sound-words.

    `persian` carries the language of the reply so far, for sentences that contain
    nothing but a sound.
    """
    value = str(text or "")
    if not _PUA.search(value):
        return value
    if persian is None:
        persian = bool(_PERSIAN.search(value))

    def one(match: re.Match[str]) -> str:
        index = ord(match.group(0)) - _BASE
        if not 0 <= index < len(CUES):
            return ""
        cue = CUES[index]
        words = cue.fa if persian else cue.en
        return f" {cue.tag} {words} ".replace("  ", " ")

    return re.sub(r"\s+", " ", _PUA.sub(one, value)).strip() + (" " if value.endswith(" ") else "")


def strip_cues(text: str) -> str:
    """Remove encoded cues entirely (engines that cannot voice them, e.g. macOS say)."""
    return re.sub(r"\s+", " ", _PUA.sub(" ", str(text or ""))).strip() + (" " if str(text or "").endswith(" ") else "")


def find_cues(text: str) -> list[str]:
    """Sound cue keys present in a reply, in order (for the terminal log)."""
    found = []
    for char in _PUA.findall(encode_cues(text)):
        index = ord(char) - _BASE
        if 0 <= index < len(CUES):
            found.append(CUES[index].key)
    return found


def strip_display(text: str) -> str:
    """Text for the screen: markers removed, spacing tidied (mirrors the HUD helper)."""
    value = _ACTION.sub(" ", str(text or ""))
    value = _MARKER.sub(lambda m: " " if _cue_from_words(m.group(1)) else m.group(0), value)
    return re.sub(r"[ \t]{2,}", " ", value).strip()


LEGEND = (
    "You can make sounds by writing a marker inside your reply; it is voiced, never shown: "
    "{laugh} loud laughter, {giggle} soft light laugh, {smile} audible smile, {kiss} kiss sound, "
    "{cry} sobbing, {sigh}, {gasp}, {whisper}. The sound itself is voiced for you (do not write «mwah» or "
    "«ha ha» yourself): continue your sentence normally after the marker. Use one or two at most, only when "
    "the feeling is real."
)
