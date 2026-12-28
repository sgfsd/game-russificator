"""Защита разметки при переводе: теги, плейсхолдеры, управляющие коды.

Игровой текст пестрит служебными вставками, которые нельзя ни переводить,
ни терять: ``{w}``/``[player]`` (Ren'Py), ``\\C[2]``/``\\N[1]`` (RPG Maker),
``<color=#f00>``/``{0}`` (Unity), ``%s``/``%1`` и т.д. Потеря хотя бы одной
такой вставки ломает строку в игре, а иногда и саму игру.

Два механизма:
  * :func:`mask` / :func:`unmask` — для машинного переводчика: вставки
    заменяются короткими маркерами ``@0``, ``@1``..., которые модель
    гарантированно переносит в перевод как есть;
  * :func:`tokens` / :func:`same_markup` — проверка результата любого
    переводчика: набор вставок в переводе обязан совпасть с оригиналом.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from typing import Iterator, List, Tuple

# операнд подстановки-выражения Ren'Py: число, имя, player.stats["hp"], len(items)
_OPERAND = r"(?:\d+(?:\.\d+)?|[A-Za-z_][\w.]*(?:\[[\w\"']*\])?(?:\([\w.,\"' ]{0,40}\)(?:\.\w+)*)?)"

_PARTS = [
    r"\{\{|\}\}|\[\[",                               # экранированные скобки Ren'Py
    r"\\tl\{[^{}\n]{0,80}\}",                          # \tl{Ключ} — строка таблицы языков VisuStella (MZ)
    r"\\[A-Za-z]{1,4}\[[^\]\n]{0,40}\]",              # \C[2] \V[1] \N[1] \I[64] \FS[20]
    r"\\[A-Za-z]{1,4}<[^>\n]{0,40}>",                 # \n<Имя> (плагины RPG Maker)
    # длинные коды VisuStella: \OutlineWidth[0] \FontChange<Komika> \HexColor<#000000>. Не с «n», «r», «t»:
    # «\nSomething<b>» — литеральный перевод строки и слово с тегом, а не код
    r"\\(?![nrt])[A-Za-z]{5,24}(?:\[[^\]\n]{0,40}\]|<[^>\n]{0,60}>)",
    r"\\[{}$.|!><^\\]",                               # \{ \. \| \! (RPG Maker)
    r"\\[nrt]",                                       # литеральные \n \t внутри строки
    # «/n» — перенос строки у части игр (Mad Island: «My bad.../nI'm ready now...»). Без этого «nI'm»
    # считался названием из кода, а «/nЕсли» в переводе — словом из двух алфавитов: реплики уходили на
    # повтор и пропадали. Не перенос — «/n» перед строчной буквой после буквы или пробела: «com/news»,
    # «and/nor», команда «/name»
    r"(?<=[^\w\s])/n|/n(?![^\W\d_])|/n(?=[A-ZА-ЯЁ])",
    r"\\[A-Za-z](?![A-Za-z])",                        # \G и прочие однобуквенные коды
    r"\{[^{}\n]{0,80}\}",                             # {w} {0} {color=#fff} {/b} {player}
    # подстановка-выражение Ren'Py 8: [player.moves_max + 1] [gold*2] [len(items) - 1]. Переводчик менял
    # имена внутри («[Игрока.moves_max + 1]»), и игра падала с NameError. Нужны имя и цифра, точка, «_» или
    # скобка: «[Left - Right]» — это текст, «[4+5]» — код цвета игры вокруг «+5» (см. bcode)
    r"\[(?=[^\]\n]*[\d._(])(?=[^\]\n]*[A-Za-z_])\s*" + _OPERAND + r"(?:\s*(?:\*\*|//|[-+*/%])\s*" + _OPERAND + r")+\s*(?:![a-z]+)?\]",
    # обращение к коду без пробелов: [emojis.get(1)] [name.upper()!t] [player.skills['attack'].energy]
    # [emojis.get(player.skills['heal'].energy)] — имя, за которым идут «.поле», «[ключ]», «(аргументы)»
    r"\[[A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\[[^\[\]\s]{1,30}\]|\([^()\n]{0,60}\))+(?:![a-z]+)?\]",
    r"\[[A-Za-z_][\w.!:]*(?:\[[\w\"']*\])?\]",        # [player] [p.name!c] [items[0]]
    # BBCode NGUI: цвет [1b130a] [ff000080] и его конец [-], [b] [/i] [u] [s] [c] [sub] [sup] [url=…]
    r"\[(?:[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?|-|/?[biusc]|/?su[bp]|/?url(?:=[^\]\n]{0,200})?)\]",
    # код цвета игры вокруг текста: «[4quick casting]», «[0 Morale]», «[275%]» (цвет 2, текст «75%») —
    # Flowers and Deities, issue #9. «[4» и парная «]» — разметка (игра делает из них <color=…>), текст
    # между ними переводится. Раньше вся скобка выглядела для нейросети как вставка «[player]» и
    # оставалась английской
    r"(?P<bcode>\[\d(?=[^\[\]\n]{1,300}\]))",
    # «%» вплотную за концом фразы и перед заглавной — разрыв страницы реплики («…observing them.%Use [4WASD]…»,
    # Flowers and Deities): без этого машинный переводчик склеивал «%Use» в одно слово и не переводил
    r"(?<=[.!?…~。！？])%(?=[A-Z\[&\"«“])",
    r"</?[A-Za-z][\w\-]*(?:[= ][^<>\n]{0,300})?/?>",  # <b> </color> <size=20> <a class="x" href="…">
    r"<<[^<>\n]{0,80}>>",                             # <<макросы>>
    r"%\([A-Za-z_]\w*\)[-+0#]*\d*(?:\.\d+)?[sdifr]",  # %(name)s
    r"%[-+0#]*\d*(?:\.\d+)?[sdifxXeEgGc]",            # %s %d %.2f
    r"%%",
    r"%\d+",                                          # %1 %2 (термины RPG Maker MV)
    r"\$\{[^}\n]{0,60}\}",                            # ${var}
    # идентификаторы и названия: код, плагины, бренды — не переводятся и не ломаются переводчиком
    # («HIME_PreTitleEvents» → «heme_PreTitleСобытия», «MikuMikuDance» → «Показать»)
    r"(?<![\w$])\$?[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\$?(?![\w$])",   # snake_case, SRD_HUDMaker
    # MikuMikuDance, YouTube, iPhone — но не обычное слово с заглавной в середине (см. plain_compound)
    r"(?P<camel>(?<![\w$])[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*(?![\w$]))",
]

MARKUP_RE = re.compile("|".join(f"(?:{p})" for p in _PARTS))
_LETTERS_RE = re.compile(r"[A-Za-zА-Яа-яЁё]")


@lru_cache(maxsize=1)
def _lexicon() -> frozenset:
    try:
        from ..overlay.words import lexicon
        return frozenset(lexicon())
    except Exception:  # noqa: BLE001 — без словаря все такие слова остаются названиями
        return frozenset()


def plain_compound(word: str) -> bool:
    """Обычное английское слово, записанное с заглавной в середине: «WorkBench», «FireBall», «HotKey» —
    в словаре английского есть «workbench», «fireball». Это текст игры, его переводят. Бренды и имена из
    кода («YouTube», «PlayStation», «GameObject») в словаре не найдутся и остаются как есть."""
    return word.isalpha() and word.lower() in _lexicon()


_BCLOSE_RE = re.compile(r"\]")


def markup_matches(text: str) -> Iterator["re.Match"]:
    """Вставки строки по порядку (совпадения :data:`MARKUP_RE` без обычных слов вида «WorkBench»; у кода
    цвета «[4…]» — ещё и его закрывающая «]»)."""
    text = text or ""
    close = None
    for m in MARKUP_RE.finditer(text):
        if close is not None and m.start() >= close.start():
            yield close
            close = None
        camel = m.group("camel")
        if camel and plain_compound(camel):
            continue
        yield m
        if m.group("bcode"):
            close = _BCLOSE_RE.search(text, m.end())   # внутри скобок других скобок нет (см. bcode)
    if close is not None:
        yield close


def bracket_codes(text: str) -> bool:
    """Есть ли в строке коды цвета игры «[4текст]»."""
    return any(m.re is MARKUP_RE and m.group("bcode") for m in markup_matches(text))


_TAG_OPEN_RE = re.compile(r"<c(\d{1,2})>")
_TAG_CLOSE_RE = re.compile(r"</c\d{1,2}>")


def codes_as_tags(text: str) -> Tuple[str, bool]:
    """Для нейросети: «[4quick casting]» → «<c4>quick casting</c4>». Квадратные скобки модель считает
    вставкой вроде «[player]» и оставляет текст в них английским, а тег — переводит внутри. Второе
    значение — была ли замена (тогда перевод возвращается обратно :func:`tags_as_codes`)."""
    if not text or _TAG_OPEN_RE.search(text) or _TAG_CLOSE_RE.search(text) or not bracket_codes(text):
        return text, False
    out, pos, stack = [], 0, []
    for m in markup_matches(text):
        out.append(text[pos:m.start()])
        if m.re is MARKUP_RE and m.group("bcode"):
            stack.append(m.group(0)[1:])
            out.append(f"<c{stack[-1]}>")
        elif m.re is _BCLOSE_RE and stack:
            out.append(f"</c{stack.pop()}>")
        else:
            out.append(m.group(0))
        pos = m.end()
    out.append(text[pos:])
    return "".join(out), True


def tags_as_codes(translation: str) -> str:
    """Обратно к кодам игры: «<c4>быстрое сотворение</c4>» → «[4быстрое сотворение]»."""
    return _TAG_CLOSE_RE.sub("]", _TAG_OPEN_RE.sub(lambda m: "[" + m.group(1), translation or ""))


def tokens(text: str) -> List[str]:
    """Все служебные вставки строки (в порядке появления)."""
    return [m.group(0) for m in markup_matches(text)]


def _replace(text: str, repl) -> str:
    out, pos = [], 0
    for m in markup_matches(text):
        out.append(text[pos:m.start()])
        out.append(repl(m))
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


_PAIRED = re.compile(r"^([<{\[])(/?)([A-Za-z][\w-]*)(?:[= ][^>\]}\n]*)?[>}\]]$")
_POSITIONAL = re.compile(r"%[-+0#]*\d*(?:\.\d+)?[sdifxXeEgGc]$")


def _structure(text: str, paired: set):
    """Track nesting, nonempty spans and positional printf arguments, not word order."""
    stack, spans, args = [], [], []
    for match in markup_matches(text):
        token = match.group()
        if _POSITIONAL.fullmatch(token):
            args.append(token)
        tag = _PAIRED.match(token)
        if not tag or (tag[1], tag[3]) not in paired or token.endswith("/>"):
            continue
        name = (tag[1], tag[3])
        if not tag[2]:
            stack.append((name, token, match.end()))
        elif not stack or stack[-1][0] != name:
            # Some games use literal/unpaired tags. Keep them only in their original order.
            return None
        else:
            _, opening, start = stack.pop()
            spans.append((opening, token, stack[-1][1] if stack else "", bool(text[start:match.start()].strip())))
    return None if stack else (Counter(spans), args)


def same_markup(source: str, translation: str) -> bool:
    """Named substitutions and complete styled spans may move. Their contents and nesting stay valid."""
    a, b = tokens(source), tokens(translation)
    if not a and not b:
        return True
    if Counter(a) != Counter(b):
        return False
    paired = {(m[1], m[3]) for t in a if (m := _PAIRED.match(t)) and m[2]}
    if not paired:
        return [t for t in a if _POSITIONAL.fullmatch(t)] == [t for t in b if _POSITIONAL.fullmatch(t)]
    before = _structure(source, paired)
    return a == b if before is None else before == _structure(translation, paired)


def missing_markup(source: str, translation: str) -> List[str]:
    """Какие вставки потерялись/лишние — для понятного сообщения в отчёте."""
    a, b = Counter(tokens(source)), Counter(tokens(translation))
    return list(((a - b) + (b - a)).elements())


def plain_text(text: str) -> str:
    """Текст без служебных вставок."""
    return _replace(text or "", lambda m: " ")


def has_words(text: str) -> bool:
    """Есть ли что переводить помимо разметки: две латинские буквы подряд или буква китайского,
    японского, корейского письма (переводить ли её в этой игре — решает язык оригинала, см. ``lang``)."""
    from .lang import has_cjk
    p = plain_text(text)
    return bool(re.search(r"[A-Za-z]{2}", p)) or has_cjk(p)


def has_latin(text: str) -> bool:
    """Есть ли помимо разметки английские слова (две латинские буквы подряд) — для машинного переводчика
    с английского."""
    return bool(re.search(r"[A-Za-z]{2}", plain_text(text)))


def mask(text: str, signs: str = "@#") -> Tuple[str, List[str], str]:
    """Заменить вставки маркерами ``@N`` (или следующим знаком из ``signs``, если ``@цифра`` уже в
    тексте). Знак маркера должен быть в словаре модели перевода — иначе она его потеряет.

    Возвращает (текст_с_маркерами, исходные_вставки, символ_маркера).
    """
    found: List[str] = []
    sign = next((c for c in signs if not re.search(re.escape(c) + r"\d", text)), signs[-1])

    def repl(m: re.Match) -> str:
        found.append(m.group(0))
        return f"{sign}{len(found) - 1}"

    masked = _replace(text, repl)
    return masked, found, sign


def unmask(translated: str, originals: List[str], sign: str = "@",
           masked_source: str = "") -> Tuple[str, bool]:
    """Вернуть вставки на место. Второй элемент — все ли маркеры нашлись ровно по разу.

    ``masked_source`` (текст с маркерами до перевода) нужен, чтобы убрать
    пробелы, которые модель вставляет вокруг «приклеенных» к слову тегов:
    ``{i}Где я?{/i}``, а не ``{i} Где я? {/i}``.
    """
    if not originals:
        return translated, True
    if masked_source:
        translated = _fix_spacing(masked_source, translated, len(originals), sign)
    ok = True
    for i in range(len(originals)):
        if len(re.findall(rf"{re.escape(sign)}{i}(?!\d)", translated)) != 1:
            ok = False
    # подставляем с конца, чтобы @1 не задел @10
    for i in sorted(range(len(originals)), reverse=True):
        translated = re.sub(rf"{re.escape(sign)}{i}(?!\d)", lambda _m, s=originals[i]: s, translated)
    return translated, ok


def _fix_spacing(masked_source: str, translated: str, count: int, sign: str) -> str:
    for i in range(count):
        tok = re.escape(f"{sign}{i}")
        m = re.search(rf"{tok}(?!\d)", masked_source)
        if not m:
            continue
        glued_before = m.start() > 0 and not masked_source[m.start() - 1].isspace()
        glued_after = m.end() < len(masked_source) and not masked_source[m.end()].isspace()
        if glued_after:
            translated = re.sub(rf"({tok})(?!\d)[ \t]+", r"\1", translated)
        if glued_before:
            translated = re.sub(rf"[ \t]+({tok})(?!\d)", r"\1", translated)
    return translated


#: конец строки, после которого фраза закончена (перенос — не посреди фразы)
_PHRASE_END = tuple(".!?:;…»\"')]>}|*-–—")


#: теги разметки и подстановки ({0}, [name]) по краям строки — не текст
_EDGE_TAGS = r"(?:<[^<>]*>|\{[^{}]*\}|\[[^\[\]]*\])"


def _soft_break(prev: str, nxt: str) -> bool:
    """Перенос посреди фразы: строка не кончается знаком конца фразы, а следующая начинается со
    строчной буквы («insert↵coin», «you have found↵a rusty key»); теги по краям не в счёт."""
    p = re.sub(_EDGE_TAGS + r"+\s*$", "", prev.rstrip()).rstrip()
    # в начале строки пропускаются только теги оформления: строка с подстановки («{2} challenges
    # passed») или числа — новый пункт, а не продолжение фразы
    n = re.sub(r"^\s*(?:<[^<>]*>)+", "", nxt).lstrip()
    return bool(p) and bool(n) and not p.endswith(_PHRASE_END) and n[0].isalpha() and n[0].islower()


def join_soft_wraps(text: str):
    """Склеить строки, разбитые посреди фразы, в одну (через пробел). Возвращает (текст, раскладка)
    — раскладка None, если склеивать нечего; иначе по ней :func:`rewrap` вернёт переводу те же
    переносы."""
    if "\n" not in text:
        return text, None
    lines = text.split("\n")
    groups: List[List[str]] = []
    for line in lines:
        if groups and _soft_break(groups[-1][-1], line):
            groups[-1].append(line)
        else:
            groups.append([line])
    if all(len(g) == 1 for g in groups):
        return text, None
    layout = []
    out = []
    for g in groups:
        if len(g) == 1:
            out.append(g[0])
            layout.append(None)
            continue
        lead = g[0][: len(g[0]) - len(g[0].lstrip())]
        trail = g[-1][len(g[-1].rstrip()):]
        eol = "\r\n" if g[0].endswith("\r") else "\n"
        out.append(lead + " ".join(x.strip() for x in g) + trail)
        layout.append((eol, [len(x.strip()) for x in g]))
    return "\n".join(out), layout


#: короткие служебные слова: строка ими не кончается («нажмите, чтобы↵присоединиться» — плохо)
_HANGING = {"и", "а", "но", "или", "в", "во", "на", "с", "со", "к", "ко", "по", "из", "от", "до", "для", "за",
            "не", "ни", "о", "об", "у", "что", "чтобы", "как", "если", "это", "при", "без", "под", "над"}


def _cut_cost(word: str, at: int, target: float, total: int) -> float:
    """Насколько плох перенос после слова ``word`` (на ``at`` символе при желаемом ``target``):
    после знака препинания — лучше, после предлога или союза — плохо."""
    cost = abs(at - target)
    if word[-1:] in ",;:—–":
        cost *= 0.5
    if word.lower().strip(",.;:!?") in _HANGING:
        cost += total * 0.3
    return cost


def rewrap(text: str, layout) -> str:
    """Разложить перевод склеенных строк обратно на столько же строк, сколько было в оригинале,
    — по словам, в той же пропорции длин."""
    lines = text.split("\n")
    if len(lines) != len(layout):
        return text
    out = []
    for line, lay in zip(lines, layout):
        if lay is None:
            out.append(line)
            continue
        eol, lengths = lay
        lead = line[: len(line) - len(line.lstrip())]
        trail = line[len(line.rstrip()):]
        words = re.split(r" (?![^<>]*>)", line.strip())     # пробел внутри тега — не граница слов
        k = min(len(lengths), len(words))
        if k <= 1:
            out.append(line)
            continue
        total = len(line.strip())
        whole = float(sum(lengths)) or 1.0
        cum = [0]                                    # длина текста до конца i-го слова
        for w in words:
            cum.append(cum[-1] + len(w) + (1 if cum[-1] else 0))
        cuts: List[int] = []                         # после какого слова перенос
        acc = 0.0
        for j in range(1, k):
            acc += lengths[j - 1]
            target = total * acc / whole
            lo = (cuts[-1] if cuts else 0) + 1
            hi = len(words) - (k - j)
            cuts.append(min(range(lo, hi + 1), key=lambda i: _cut_cost(words[i - 1], cum[i], target, total)))
        pieces, start = [], 0
        for c in cuts + [len(words)]:
            pieces.append(" ".join(words[start:c]))
            start = c
        out.append(lead + eol.join(pieces) + trail)
    return "\n".join(out)


_STYLE_EDGE = re.compile(r"[<{](/?)(?:b|i|u|s|color|size|font|alpha|strong|em)(?:[= ][^>}\n]*)?[>}]", re.I)
_RUS_WORD = re.compile(r"[А-Яа-яЁё]{2,}")


def _word_edge(left: str, right: str) -> bool:
    """A conservative word break for already translated, unspaced CJK spans."""
    a = _RUS_WORD.match(left[::-1])
    b = _RUS_WORD.match(right)
    if not a or not b:
        return False
    # Do not split the letters of an animated word. Require two long runs,
    # a capital or an actual phrase in one of the spans.
    return (min(len(a[0]), len(b[0])) >= 4 or b[0][0].isupper()
            or bool(re.search(r"[а-яё] [а-яё]", left + "\n" + right, re.I)))


def _align_gaps(source: str, translation: str) -> str:
    """Match occurrences, not tag values. Skip reordered or missing markers."""
    before = list(markup_matches(source))
    if not before:
        return translation
    after = list(markup_matches(translation))
    tags = [m[0] for m in before]
    if tags != [m[0] for m in after]:
        return translation

    def gaps(text, matches):
        return [text[:matches[0].start()]] + [
            text[a.end():b.start()] for a, b in zip(matches, matches[1:])
        ] + [text[matches[-1].end():]]

    src, dst = gaps(source, before), gaps(translation, after)
    for i in range(1, len(tags)):
        if not src[i] and dst[i].isspace():
            dst[i] = ""
    for i, tag in enumerate(tags):
        # A value in coloured brackets is a reliable anchor only when its
        # digits, delimiters and position survived the translation.
        if (tag == "]" and i and re.fullmatch(r"\[\d", tags[i - 1])
                and src[i] == dst[i] and re.fullmatch(r"[+−~\d.,%\-]+", src[i])):
            sep = re.match(r"([;,:])[ \t]+(?=[^\W\d_])", src[i + 1])
            if sep:
                dst[i + 1] = re.sub(r"^" + re.escape(sep[1]) + r"?(?=[А-Яа-яЁё])",
                                    sep[0], dst[i + 1], count=1)

    from .lang import CJK_RE
    if CJK_RE.search(source):
        # Only decorative tags. A wait, substitution or other command is
        # not evidence of a word boundary. Place spaces outside the style.
        for i, left in enumerate(src[:-1]):
            if not CJK_RE.fullmatch(left[-1:]):
                continue
            j = i + 1
            while j < len(tags) and not src[j] and not dst[j]:
                j += 1
            if not CJK_RE.fullmatch(src[j][:1]) or not _word_edge(dst[i], dst[j]):
                continue
            styles = [_STYLE_EDGE.fullmatch(t) for t in tags[i:j]]
            if all(styles):
                k = next((i + p for p, m in enumerate(styles) if not m[1]), j)
                dst[k] = (" " + dst[k]) if k == j else (dst[k] + " ")
    return dst[0] + "".join(t + gap for t, gap in zip(tags, dst[1:]))


def normalize_layout(source: str, translation: str) -> str:
    """Убрать «самодеятельность» переводчика в вёрстке строки.

    * переносы строк, которых не было в оригинале, заменяются пробелами;
    * вставки, стоявшие в оригинале вплотную (``{/i}{w}``), снова склеиваются.
    """
    if "\n" not in source and "\n" in translation:
        translation = re.sub(r"[ \t]*\n[ \t]*", " ", translation).strip()
    # переводчик склеил строки, разбитые посреди фразы (нейросеть так делает почти всегда): перевод
    # раскладывается на столько же строк, сколько было в оригинале, — игра переносила их по ширине
    joined, layout = join_soft_wraps(source)
    if layout and translation.count("\n") == joined.count("\n") < source.count("\n"):
        translation = rewrap(translation, layout)
    if "\\n" not in source and "\\n" in translation:
        translation = re.sub(r"[ \t]*\\n[ \t]*", " ", translation).strip()
    # «Go to the forest» -> «Иди в лес.»: лишняя точка в конце кнопки/пункта меню
    src_end = source.rstrip()[-1:] if source.strip() else ""
    if src_end and src_end not in ".!?…:;。！？：；．" and re.search(r"(?<!\.)\.\s*$", translation):
        translation = re.sub(r"\.(\s*)$", r"\1", translation)
    return _align_gaps(source, translation)


def split_by_markup(text: str) -> List[Tuple[bool, str]]:
    """Разбить строку на куски [(это_вставка, текст)] — для пофрагментного перевода."""
    out: List[Tuple[bool, str]] = []
    pos = 0
    for m in markup_matches(text):
        if m.start() > pos:
            out.append((False, text[pos:m.start()]))
        out.append((True, m.group(0)))
        pos = m.end()
    if pos < len(text):
        out.append((False, text[pos:]))
    return out


def is_cyrillic(text: str) -> bool:
    """Строка уже на русском (больше половины букв — кириллица)."""
    letters = _LETTERS_RE.findall(plain_text(text))
    if not letters:
        return False
    cyr = sum(1 for ch in letters if "А" <= ch <= "я" or ch in "Ёё")
    return cyr * 2 > len(letters)
