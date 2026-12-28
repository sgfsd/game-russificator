"""Conservative input normalization for informal English, before MT tokenization."""
from __future__ import annotations

import re
from typing import List

# Standalone emoticons can be mistaken for tag or number prefixes. Preserve
# surrounding whitespace, including multiple spaces, outside the model.
_FACE = re.compile(r"((?<!\S)[ \t]*(?:[:;=][-']?[()DPp]|<3)(?=[ \t]|$)[ \t]*)")
_CODE = re.compile(r"[\n\r@#$%={}\[\]<>_|/\\]|://")
_NEGATIVE = re.compile(r"\b((?:do|does|did|is|are|was|were|have|has|had|could|should|would|must)n)t\b")
_PRONOUN = re.compile(r"\b(you|they)(re|ve|ll)\b|\b(we|i)(ve)\b")
# 'ill', 'well', 'were' and 'shell' are ordinary English words.
_LOWER_IM = re.compile(r"\bim(?= +(?:[a-z]{2,}|a|[0-9]{1,2})\b)")
_SHOUT = re.compile(r"([?!] +[A-Z]{2,16} +)IM(?= +(?:[A-Z]{2,}|[0-9]{1,2})\b)")
_SUBJECT = re.compile(r"\b((?i:can|could|would|will|do|did|have|are|were|should|think|hope|know|if|when|why) +)"
                      r"u(?= +[a-zA-Z]{2,}\b)")
_VERB = re.compile(r"\bu(?= +(?:are|have|had|got|did|do|can|will|should|would|could|were|didn't|don't)\b)")
_CONTROL = re.compile(r"\b(?:press|hold|key|button|bind|axis|letter|type|shortcut|ctrl|alt) +u\b", re.I)


def _words(text: str) -> str:
    text = _NEGATIVE.sub(r"\1't", text)
    text = _PRONOUN.sub(lambda m: (m[1] or m[3]) + "'" + (m[2] or m[4]), text)
    text = _LOWER_IM.sub("I'm", text)
    # An isolated upper-case IM may be a code. Require an emphatic speech turn.
    text = _SHOUT.sub(r"\1I'M", text)
    if "u " in text and not _CONTROL.search(text):
        text = _SUBJECT.sub(r"\1you", text)
        text = _VERB.sub("you", text)
    return text


def parts(text: str) -> List[str]:
    """Even elements are translatable. Odd elements are preserved separators."""
    if len(text) > 1000 or " " not in text or not re.search("[a-z]", text):
        return [text]
    chunks = _FACE.split(text) if any(c in text for c in ":;=<") else [text]
    if any(_CODE.search(s) for s in chunks[::2]):
        return [text]
    for i in range(0, len(chunks), 2):
        chunks[i] = _words(chunks[i])
    return chunks


def sentence_case(text: str) -> str:
    """The first-person pronoun stays uppercase even inside a sentence."""
    return re.sub(r"\bi\b", "I", text.capitalize())


def affected(text: str) -> bool:
    return parts(text) != [text] or bool(re.search(r"\b[A-Z]{2,} +I\b", text))
