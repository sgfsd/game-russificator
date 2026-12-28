"""Проверка перевода по оригиналу: мусор вместо перевода и «края» строки.

Нейросеть, особенно маленькая локальная, иногда возвращает не перевод: номер строки из
пакета («7»), имя говорящего («Duke»), кусок своего JSON-ответа, пересказ длинной фразы в
три слова. Такой «перевод» нельзя пускать в игру — строка уходит на повтор.

Края строки — кавычки реплики (``''…''``, ``"…"``, ``«…»``), маркер варианта выбора (``• ``),
пробелы и переводы строк — у перевода должны быть такими же, как у оригинала: модель их
теряет или приносит из соседних строк пакета.
"""

from __future__ import annotations

import json
import re
from typing import Optional, Tuple

from .lang import CJK_RE, cjk_letters, cjk_text, has_cjk, russian_punctuation, with_inserts
from .markup import markup_matches, plain_text

_LETTER_RE = re.compile(r"[A-Za-zА-Яа-яЁё]|" + CJK_RE.pattern)
_CYR_RE = re.compile(r"[А-Яа-яЁё]")
_JSON_RE = re.compile(r'^\s*[\[{]\s*"|"(?:id|type|speaker|text|context|translation|max_chars)"\s*:')
#: открывающая кавычка -> закрывающая
_QUOTES = (("''", "''"), ('"', '"'), ("“", "”"), ("«", "»"), ("„", "“"), ("「", "」"), ("『", "』"))
_QUOTE_CHARS = "\"'“”«»„「」『』"
_BULLETS = ("•", "·", "*", "-", "–", "—")
_PAREN_RE = re.compile(r"^\(([^()]{1,25})\)\s+")
#: буквы украинского и белорусского алфавитов: в русском переводе это ошибка модели («ДЕЙВІД»)
_FOREIGN_CYR = str.maketrans({"і": "и", "І": "И", "ї": "и", "Ї": "И", "є": "е", "Є": "Е", "ґ": "г",
                              "Ґ": "Г", "ў": "у", "Ў": "У"})
#: латинские буквы, неотличимые от русских: в русском слове («ЧТO» с латинской O) — опечатка модели
_LOOKALIKE = str.maketrans("AaBCcEeHKMOoPpTXxy", "АаВСсЕеНКМОоРрТХху")
#: слово из букв обоих алфавитов («ТINFOILHAT»): модель начала транслитерировать и бросила
_MIXED_WORD_RE = re.compile(r"(?<![\w])(?=[\w]*[А-Яа-яЁё])(?=[\w]*[A-Za-z])[A-Za-zА-Яа-яЁё]+(?![\w])")


_CYR_CJK_SEAM = re.compile(
    f"{_CYR_RE.pattern}{CJK_RE.pattern}|{CJK_RE.pattern}{_CYR_RE.pattern}"
)


def new_mixed_script(source: str, translation: str) -> bool:
    """A new Cyrillic/CJK boundary inside a word, excluding tokens and original inserts."""
    if not has_cjk(translation) or not _CYR_RE.search(translation):
        return False
    src = plain_text(source)
    return any(match.group() not in src for match in _CYR_CJK_SEAM.finditer(plain_text(translation)))


def _letters(text: str) -> int:
    return len(_LETTER_RE.findall(plain_text(text)))


def _longest_run(text: str) -> int:
    """Самая длинная серия одной и той же буквы подряд (без учёта регистра)."""
    best = cur = 0
    prev = None
    for ch in text.lower():
        cur = cur + 1 if ch == prev and ch.isalpha() else (1 if ch.isalpha() else 0)
        prev = ch
        best = max(best, cur)
    return best


def _salvage_json(translation: str) -> Optional[str]:
    """Перевод — кусок JSON-ответа модели: если в нём ровно одна русская строка, она и есть перевод."""
    raw = translation.strip()
    for cand in (raw, raw + "}", raw + '"}'):
        try:
            data = json.loads(cand)
        except ValueError:
            continue
        values = []
        stack = [data]
        while stack:
            v = stack.pop()
            if isinstance(v, str):
                if _CYR_RE.search(v):
                    values.append(v)
            elif isinstance(v, dict):
                stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)
        return values[0] if len(values) == 1 else None
    return None


def unchanged_action(source: str, translation: str, src_lang: str = "en") -> Optional[str]:
    """Classify an automatic echo consistently in a new run, memory and an old project.

    A cache may contain both legacy no-op answers and intentional "leave alone"
    markers for initials. Retry readable content. Keep an unresolved token visible
    as a skip without claiming a translation or changing the spelling in the game.
    """
    if not translation:
        return None
    if source != translation:
        # A change in the casing of a single name can turn it into a technical
        # CamelCase token. It has no translated text and cannot justify a
        # retry for lost markup. Never relax the token check on a real phrase.
        if not (source.isascii() and source.isalpha() and source.lower() == translation.lower()
                and plain_text(source).strip() and not plain_text(translation).strip()):
            return None
    from . import filters, keys, natural

    text = plain_text(source).strip()
    plan = keys.plan(source)
    if plan and not keys.to_translate(plan):
        return None  # explicit control mapping
    if filters.is_brand(text) or not text:
        return "skip"
    if has_cjk(text) or filters.looks_like_sentence(source):
        return "retry"
    if (src_lang == "en" and re.search(r"[a-zA-Z]{3,}", text)
            and not (text.isupper() and len(text) <= 4)
            and natural.lexicon_set() and natural.english_words(text)):
        return "retry"
    return "skip"


def check(source: str, translation: str, speaker: Optional[str] = None,
          src_lang: str = "en") -> Tuple[Optional[str], Optional[str]]:
    """(годный перевод или None, причина отказа). Перевод-JSON с одной русской строкой — исправляется.
    ``src_lang`` — язык оригинала игры (``lang.detect``): английская реплика со вставками иероглифов
    («Put it down and 捨てぷ 番号») остаётся с ними, а не отбрасывается как «остались иероглифы»."""
    tr = translation
    if _JSON_RE.search(tr) and not _JSON_RE.search(source):
        fixed = _salvage_json(tr)
        if fixed is None:
            return None, "кусок JSON-ответа вместо перевода"
        tr = fixed
    src_letters, tr_letters = _letters(source), _letters(tr)
    if src_letters >= 2 and tr_letters == 0:
        return None, "в переводе нет ни одной буквы"
    if src_letters >= 30 and tr_letters < src_letters * 0.35:
        return None, "перевод втрое короче оригинала (пересказ или чужая строка)"
    if speaker and tr.strip() == speaker.strip() and source.strip() != speaker.strip():
        return None, "вместо перевода — имя говорящего"
    # модель зациклилась: «Aaand now they're bursting in.» → «Ааааааааааааааа…» (машинный перевод)
    if _longest_run(tr) >= 8 and _longest_run(tr) > 2 * _longest_run(source) + 2:
        return None, "перевод зациклился (одна буква много раз подряд)"
    # японская (китайская) строка вернулась как есть или наполовину; иероглифы в переводе английской
    # строки — мусор модели
    if new_mixed_script(source, tr):
        return None, "кирильское слово с посторонними символами CJK"
    src_cjk, left = cjk_letters(plain_text(source)), cjk_letters(plain_text(tr))
    if left and (left >= 0.3 * src_cjk if cjk_text(plain_text(source)) and not with_inserts(source, src_lang)
                 else left > src_cjk):
        return None, "в переводе остались иероглифы или кана"
    if not _CYR_RE.search(source):
        tr = tr.translate(_FOREIGN_CYR)
        # «ЧТO», «пpивет» — латинская буква-двойник в русском слове: исправляется на русскую
        tr = _MIXED_WORD_RE.sub(lambda m: m.group(0) if m.group(0) in source or re.search(
            r"[^AaBCcEeHKMOoPpTXxyА-Яа-яЁё]", m.group(0)) else m.group(0).translate(_LOOKALIKE), tr)
        # «пусто/nэто» — перенос строки «/n» вплотную к слову, а не слово из двух алфавитов
        mixed = [w for w in _MIXED_WORD_RE.findall(plain_text(tr).replace("/n", " ")) if w not in source]
        if mixed:
            return None, f"слово из латиницы и кириллицы вперемешку: {mixed[0]}"
    return tr, None


def _split(text: str) -> Tuple[str, str, str]:
    """(ведущая разметка/пробелы, середина, хвостовая разметка/пробелы)."""
    spans = {m.start(): m.end() for m in markup_matches(text)}
    ends = {e: s for s, e in spans.items()}
    a = 0
    while a < len(text) and (text[a].isspace() or a in spans):
        a = spans.get(a, a + 1) if not text[a].isspace() else a + 1
    b = len(text)
    while b > a and (text[b - 1].isspace() or (b in ends and ends[b] >= a)):
        b = b - 1 if text[b - 1].isspace() else ends[b]
    return text[:a], text[a:b], text[b:]


def _bullet(inner: str) -> str:
    for b in _BULLETS:
        if inner.startswith(b + " "):
            return b + " "
    return ""


def _quote(inner: str) -> Tuple[str, str]:
    for q_open, q_close in _QUOTES:
        if inner.startswith(q_open):
            return q_open, (q_close if len(inner) > len(q_open) and inner.endswith(q_close) else "")
    return "", ""


#: служебный знак игры в самом начале строки: «&Use number keys for [4quick casting].» (Flowers and Deities —
#: по нему игра разбирает свои коды цвета); переводчик его теряет — в игре вылезали сырые «[1…]»
_SIGIL_RE = re.compile(r"^([&])( ?)(?=\S)")


def fix(source: str, translation: str) -> str:
    """Перевод с краями оригинала: пробелы и переводы строк по краям, маркер варианта выбора,
    кавычки реплики, служебный знак в начале строки («&…»). Разметка по краям ({i}…{/i}) остаётся
    как в переводе."""
    m = _SIGIL_RE.match(source)
    if m:
        core = translation.lstrip()
        if core[:1] == m.group(1):
            core = core[1:].lstrip()
        return m.group(0) + _fix(source[m.end():], core)
    return _fix(source, translation)


def _fix(source: str, translation: str) -> str:
    s_lead_ws = source[: len(source) - len(source.lstrip())]
    s_trail_ws = source[len(source.rstrip()):]
    t_lead, t_inner, t_tail = _split(translation.strip())
    _, s_inner, _ = _split(source.strip())

    s_bul, t_bul = _bullet(s_inner), _bullet(t_inner)
    s_body = s_inner[len(s_bul):]
    t_body = t_inner[len(t_bul):]
    m = _PAREN_RE.match(t_body)
    if m and not s_body.startswith("("):
        t_body = t_body[m.end():]               # «(Наблюдение) …» — приписка из соседней строки
    # приписка в оригинале («• (Keen Eye) ''…''») — кавычки считаются после неё
    s_paren = _PAREN_RE.match(s_body)
    t_paren = _PAREN_RE.match(t_body)
    s_q = s_body[s_paren.end():] if s_paren else s_body
    head = t_body[: t_paren.end()] if (t_paren and s_paren) else ""
    t_q = t_body[len(head):]

    q_open, q_close = _quote(s_q)
    # A quoted name at the start of a longer line is not a quotation around
    # the entire line. Keep the matching pair the translator actually used.
    if q_open and not q_close and dict(_QUOTES)[q_open] in s_q[len(q_open):]:
        q_open = ""
    if q_open:
        core = t_q.strip()
        while core[:1] in _QUOTE_CHARS and core:
            core = core[1:]
        while core[-1:] in _QUOTE_CHARS and core:
            core = core[:-1]
        if core:
            t_q = q_open + core.strip() + q_close
    elif s_q[:1] not in _QUOTE_CHARS:
        if t_q[:1] in _QUOTE_CHARS and t_q[-1:] in _QUOTE_CHARS and len(t_q) > 2 \
                and s_q[-1:] not in _QUOTE_CHARS:
            t_q = t_q.strip(_QUOTE_CHARS).strip()   # модель обернула перевод в кавычки
        else:
            t_open = _quote(t_q)[0]
            t_close = dict(_QUOTES).get(t_open, "")
            unpaired = (t_q.count(t_open) % 2 if t_open == t_close
                        else t_q.count(t_open) > t_q.count(t_close))
            if t_open and unpaired:                 # непарная кавычка из соседней реплики
                t_q = t_q[len(t_open):].lstrip()
    # Some CJK scripts close a quote in the next line (e.g. Ren'Py extend).
    # Restore the missing edge inside markup, without duplicating closing quotes.
    for left, right in (("「", "」"), ("『", "』")):
        if (s_q.endswith(right) and s_q.count(right) > s_q.count(left)
                and t_q and t_q[-1] not in _QUOTE_CHARS):
            t_q += right
            break
    # Stage directions can be a single *phrase*. Providers sometimes
    # keep one delimiter with a space, or drop both. Leave bullets, nested
    # emphasis, arithmetic and wildcards alone.
    if (re.fullmatch(r"\*[^\s*](?:[^*\r\n]*[^\s*])?\*", s_q)
            and any(ch.isalpha() for ch in s_q)):
        body = t_q.removeprefix("*").removesuffix("*").strip()
        if body and "*" not in body:
            t_q = "*" + body + "*"
    inner = s_bul + head + t_q
    out = s_lead_ws + t_lead.lstrip() + inner + t_tail.rstrip() + s_trail_ws
    # строка на китайском или японском: их пунктуация в переводе — русской; каомодзи английской реплики
    # («Ｙ⌒Ｙ⌒ ヾ(oﾟДﾟ)ﾉ», Date Everything) не трогаются
    return russian_punctuation(out) if has_cjk(source) and cjk_text(plain_text(source)) else out
