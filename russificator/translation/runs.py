"""Выкрики с длинной серией одной буквы: «HAAAAAAAAAAAAAHHH!!!», «Nooooooooo», «Zzzzzzz».

Нейросеть на такой строке зацикливается: пишет «А» до конца лимита ответа, ответ обрезается, и
вместе с выкриком пропадает весь батч (строки «не перевелось: переводчик не ответил»). Машинный
переводчик выдаёт «Ааааааа…» на 90 букв. Поэтому переводчику строка уходит со сжатыми сериями
(не длиннее трёх букв: «HAAAHHH!!!»), а в переводе серии растягиваются обратно до длины оригинала.

В обычных словах одна буква подряд больше трёх раз не встречается, а разметка (``<color=#FFFF00>``)
не трогается — сжимается только текст между вставками.
"""

from __future__ import annotations

import re
from typing import List, Tuple

from .markup import markup_matches

#: серия одной буквы длиннее трёх (без учёта регистра)
_RUN_RE = re.compile(r"([^\W\d_])\1{3,}", re.I)
#: серия из трёх и больше одинаковых букв — после сжатия каждая такая серия оригинала («AAA», «HHH»)
#: ищется в переводе по порядку
_RUN3_RE = re.compile(r"([^\W\d_])\1{2,}", re.I)
KEEP = 3


def squeeze(text: str) -> Tuple[str, List[int]]:
    """(строка со сжатыми сериями, длины всех серий от трёх букв по порядку — «HAAAAAAAHHH» даёт
    «HAAAHHH» и [8, 3]). Без серий длиннее трёх — строка как есть и пустой список."""
    if not text or not _RUN_RE.search(text):
        return text, []
    lengths: List[int] = []

    def short(part: str) -> str:
        def repl(m: re.Match) -> str:
            lengths.append(len(m.group(0)))
            return m.group(0)[:KEEP]
        return _RUN3_RE.sub(repl, part)

    out, pos = [], 0
    for m in markup_matches(text):
        out.append(short(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(short(text[pos:]))
    return "".join(out), lengths


def expand(translation: str, lengths: List[int]) -> str:
    """Растянуть серии перевода до длин оригинала. Серий в переводе столько же — по порядку;
    иначе перевод остаётся как есть (выкрик короче, но не мусор)."""
    if not translation or not lengths:
        return translation
    spans = []
    pos = 0
    for m in markup_matches(translation):
        spans.extend((pos + r.start(), pos + r.end()) for r in _RUN3_RE.finditer(translation[pos:m.start()]))
        pos = m.end()
    spans.extend((pos + r.start(), pos + r.end()) for r in _RUN3_RE.finditer(translation[pos:]))
    if len(spans) != len(lengths):
        return translation
    out, last = [], 0
    for (a, b), n in zip(spans, lengths):
        run = translation[a:b]
        out.append(translation[last:a])
        out.append(run + run[-1] * max(0, n - len(run)))
        last = b
    out.append(translation[last:])
    return "".join(out)
