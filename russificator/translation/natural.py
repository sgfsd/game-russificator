"""Английская ли это фраза — проверка по словарю английского (SCOWL из распознавания экрана).

Общая для движков: строка из места, которое только *может* показываться игроку (поле с неизвестным
именем, строка из кода, параметр плагина), берётся в словарь показа, только если её слова — английские.
Идентификаторы, ромадзи, чужие языки и разметка отсеиваются.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .filters import halfwidth


def english_words(v: str) -> bool:
    core = re.sub(r"[：，；！？]", lambda m: halfwidth(m.group(0)) + " ", v).strip()   # «WorkBench：Cultivate»
    if re.search(r"[=_{}<>\[\]\|@#$^]", core):
        return False                      # «time=0.5 x=200», «<tag>» — параметры и разметка, не фраза
    if " " not in core and not re.fullmatch(r"[\"'«“(]?[A-Za-z][A-Za-z'-]*[.!?…,:;)\"'»”]*", core):
        return False
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z']+", core)]
    if not words:
        return False
    lex = lexicon_set()
    if not lex:
        return True                       # словаря нет — признак места остаётся единственным
    known = sum(1 for w in words if known_word(w, lex) or known_word(w.split("'")[0], lex))
    return known >= max(1, 0.6 * len(words)) and any(len(w) >= 3 and known_word(w, lex) for w in words)


#: в словаре (SCOWL) только основы: нет «is», «recover», «refine» — словоформы проверяются по основе
_FUNCTION_WORDS = frozenset("is are was were be been am has had does did an the of to in on at by for with "
                            "and or not no it its this that".split())
_SUFFIXES = ("ing", "ers", "ed", "es", "er", "ly", "s", "d")
_PREFIXES = ("re", "un", "dis", "pre", "over", "out", "mis")


def known_word(w: str, lex, depth: int = 0) -> bool:
    if w in lex or w in _FUNCTION_WORDS:
        return True
    for suf in _SUFFIXES:
        stem = w[:-len(suf)]
        if w.endswith(suf) and len(stem) >= 3 and (stem in lex or stem + "e" in lex):
            return True
    if depth == 0:
        return any(w.startswith(p) and len(w) - len(p) >= 3 and known_word(w[len(p):], lex, 1) for p in _PREFIXES)
    return False


@lru_cache(maxsize=1)
def lexicon_set() -> frozenset:
    from ..overlay.words import lexicon
    return frozenset(lexicon())
