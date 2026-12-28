"""Подписи клавиш и подсказки управления: «SPACE», «ESC», «TAB Cancel    SPACE Confirm».

Переводчик принимает название клавиши за слово: «SPACE» → «КОСМОС», «SHIFT» → «СМЕНА», «ESC» →
«ЭКУ», а строку-подсказку из нескольких колонок склеивает в одну фразу («Подтвердить отмену
вкладок»). На клавиатуре эти подписи латиницей, по-русски пишется только «Пробел» — так и
переводится, без переводчика. Подсказка из колонок переводится по колонкам, клавиша в колонке
остаётся как есть.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

from .glossary import match_case
from .markup import has_words

#: клавиши, которые подписаны латиницей и так и пишутся по-русски (в любом регистре)
_KEEP = {"esc", "tab", "shift", "ctrl", "alt", "altgr", "backspace", "del", "ins", "pgup", "pgdn", "pgdown",
         "capslock", "caps lock", "numlock", "num lock", "prtsc", "prtscn", "prntscrn", "lmb", "rmb", "mmb",
         "lctrl", "rctrl", "lshift", "rshift", "lalt", "ralt", "leftctrl", "rightctrl", "leftshift",
         "rightshift", "leftalt", "rightalt", "left ctrl", "right ctrl", "left shift", "right shift", "left alt",
         "right alt", "l ctrl", "r ctrl", "l shift", "r shift", "l alt", "r alt", "ctrl+z", "alt+f4", "wasd"}
#: слова, которые капсом — клавиша («ENTER», «DELETE»), а с заглавной могут быть и командой («Enter» —
#: «Войти», «Delete» — «Удалить»): только капсом остаются как есть
_KEEP_CAPS = {"enter", "return", "escape", "delete", "insert", "home", "end", "pause", "space"}
#: клавиши, у которых есть русская подпись
_RUSSIAN = {"space": "пробел", "spacebar": "пробел", "space bar": "пробел"}
_F_KEY_RE = re.compile(r"^f(?:[1-9]|1[0-9]|2[0-4])$")
#: колонки подсказки: «TAB Cancel    SPACE Confirm» — между ними три пробела и больше или табуляция
_GAP_RE = re.compile(r"(\t+| {3,})")


def _norm(text: str) -> str:
    return re.sub(r"[\s_-]+", " ", text.strip().lower())


def key_name(text: str) -> Optional[str]:
    """Перевод строки, которая целиком — название клавиши (как есть или «Пробел»), иначе None."""
    core = text.strip()
    if not core or len(core) > 24:
        return None
    low = _norm(core)
    lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    if low in _RUSSIAN and (core.isupper() or core[:1].isupper()):
        return lead + match_case(_RUSSIAN[low], core) + trail
    if low in _KEEP or _F_KEY_RE.match(low) or (low in _KEEP_CAPS and core.isupper() and len(core) > 1):
        return text
    if "+" in core and _combo(core):
        return text                      # «Ctrl + G», «Alt+F4», «Ctrl +» — сочетание клавиш
    return None


def _combo(core: str) -> bool:
    parts = [p.strip() for p in core.split("+")]
    keys = [p for p in parts if p]
    if not keys or len(keys) > 4:
        return False
    named = [p for p in keys if len(p) > 1]
    return bool(named) and all(
        len(p) == 1 and p.isalnum() or _norm(p) in _KEEP or _norm(p) in _KEEP_CAPS or _F_KEY_RE.match(_norm(p))
        or _norm(p) in ("left alt", "left shift", "left ctrl", "cmd", "win", "mouse", "lmb", "rmb", "click")
        for p in keys) and any(_norm(p) in _KEEP or _norm(p) in _KEEP_CAPS for p in named)


def _is_key_token(token: str, columns: bool) -> bool:
    """Клавиша в подсказке: «TAB», «LEFTCTRL», «F5» — капсом (или F-клавиша). «SPACE», «END», «HOME»
    перед словом — клавиша только в подсказке из колонок: иначе это «SPACE STATION», «END OF CHAPTER»."""
    if not (token.isupper() or _F_KEY_RE.match(token.lower())) or key_name(token) is None:
        return False
    low = _norm(token)
    return columns or low in _KEEP or bool(_F_KEY_RE.match(low))


# Game console reference tables. A function signature is strong evidence;
# a bare identifier alone needs an indented, padded help row with a line end.
# A two-column label such as "name    value" is still ordinary prose.
_COMMAND = re.compile(
    r"(?:\{\d{1,3}\})?(?P<indent>[ \t]*)[a-z][a-z0-9_.-]{0,47}"
    r"(?P<args>\([a-zA-Z0-9_.:?,/ +\-]{0,80}\))?(?P<gap> {3,}|\t+)(?=\S)"
)


def _command_rows(text: str) -> List[Tuple[str, str, str]]:
    if "   " not in text and "\t" not in text:
        return []
    found = False
    rows = []
    for line in text.splitlines(keepends=True):
        match = _COMMAND.match(line)
        if match and (match["args"] or (
            match["indent"] and len(match["gap"]) >= 8 and line.endswith(("\r", "\n"))
        )):
            found = True
            pos = match.end()
        else:
            pos = len(line) - len(line.lstrip())
        end = max(pos, len(line.rstrip()))
        rows.append((line[:pos], line[pos:end], line[end:]))
    return rows if found else []


def command_append(text: str) -> bool:
    """A formatted prefix is the preceding table, including its last line break."""
    return bool(re.match(r"^\{\d{1,3}\}[ \t]", text) and _command_rows(text))


def has_command_table(texts: Iterable[str]) -> bool:
    """Only change dialogue whitespace for distinct rows with signature evidence."""
    signatures = set()
    arguments = False
    for text in texts:
        if "\n" not in text and "\r" not in text:
            continue
        for start, label, _ in _command_rows(text):
            if not label or not start.strip():
                continue
            signature = re.sub(r"^\{\d{1,3}\}", "", start).strip()
            arguments |= "(" in signature
            signatures.add(signature)
            if arguments and len(signatures) >= 2:
                return True
    return False


def assembled_tables(pairs: Dict[str, str]) -> Dict[str, str]:
    """Exact dictionary entries for a caption and consecutively appended rows.

    Require string-concatenation templates as well as the literal rows. Never
    overwrite an explicit whole translation, guess a value or reorder a row.
    """
    derived: Dict[str, str] = {}
    parts: List[str] = []
    for text, value in pairs.items():
        if (not value or not text.endswith("\n") or text.count("\n") != 1
                or "{0}" + text not in pairs or not value.endswith("\n")
                or value.count("\n") != 1 or "{" in text or "}" in text):
            parts = []
            continue
        if text.rstrip().endswith(":") and has_words(text) and not _command_rows(text):
            parts = [text]
            continue
        if not parts or not _command_rows(text) or commands_changed(text, value):
            parts = []
            continue
        parts.append(text)
        # Only emit bounded prefixes. The game's visible widget can be
        # updated after each append. A standalone row is already in pairs.
        if len(parts) > 64 or sum(map(len, parts)) > 2500:
            parts = []
            continue
        if len(parts) < 3 or not has_command_table(parts):
            continue
        original = "".join(parts)
        translated = "".join(pairs[p] for p in parts)
        eol = "\r\n" if parts[0].endswith("\r\n") else "\n"
        for prefix in ("", eol):
            for keep_end in (True, False):
                src = prefix + (original if keep_end else original.rstrip("\r\n"))
                dst = prefix + (translated if keep_end else translated.rstrip("\r\n"))
                if src not in pairs:
                    derived.setdefault(src, dst)
    return derived


def fit_command_columns(source: str, translation: str) -> str:
    """Borrow space from a shared gutter, at display time only.

    The original table in a fixed-width font is our only length budget.
    Never truncate, re-wrap or edit the command, prefix or its description.
    """
    if ("   " not in source or "\n" not in source or "\t" in source
            or any(c in source + translation for c in "{}<>") or not has_command_table([source])):
        return translation
    from .lang import display_width

    original = source.splitlines(keepends=True)
    target = translation.splitlines(keepends=True)
    if len(original) != len(target):
        return translation
    column = None
    widths = []
    for index, (src, dst) in enumerate(zip(original, target)):
        match = _COMMAND.match(src)
        if not match:
            continue
        if column is None:
            column = match.end()
        if (match.end() != column or not dst.startswith(src[:column])
                or len(dst) <= column or dst[column].isspace()
                or src[len(src.rstrip()):] != dst[len(dst.rstrip()):]):
            return translation
        widths.append((index, len(match["gap"]), display_width(src.rstrip()), display_width(dst.rstrip())))
    if len(widths) < 2:
        return translation
    excess = max(w[3] for w in widths) - max(w[2] for w in widths)
    shift = min(excess, min(w[1] for w in widths) - 3)
    if shift > 0:
        for index, *_ in widths:
            row = target[index]
            target[index] = row[:column - shift] + row[column:]
    return "".join(target)


_ID_CELL = re.compile(r"[ \t]*([A-Z]|\d{1,2}):[ \t]+([A-Z0-9][A-Z0-9_-]{3,31})[ \t]*")


def _id_panel(text: str) -> Optional[Tuple[str, str, bool]]:
    """Header + a block of opaque IDs, sometimes built after translating the header.

    Do not classify ordinary answer choices as identifiers. Require at least
    two distinct labels and alphanumeric codes. For letters alone require
    a localized header and multiple equal-width, code-like values.
    """
    if ":" not in text or "\n" not in text:
        return None
    lines = text.splitlines()
    if not 3 <= len(lines) <= 101 or not lines[0].rstrip().endswith(":") or not any(c.isalpha() for c in lines[0]):
        return None
    labels = set()
    values = []
    for line in lines[1:]:
        cell = _ID_CELL.fullmatch(line)
        if not cell or cell[1] in labels:
            return None
        labels.add(cell[1])
        values.append(cell[2])
    localized = bool(re.search("[А-Яа-яЁё]", lines[0]))
    if not all(re.search("[A-Z]", v) and re.search("[0-9]", v) for v in values):
        if (not localized or len(values) < 3 or not 6 <= len(values[0]) <= 32
                or len(set(map(len, values))) != 1 or not any(re.search("[B-DF-HJ-NP-TV-Z]{5}", v) for v in values)):
            return None
    return lines[0], text[len(lines[0]):], localized


def restore_id_panel(source: str, translated: str) -> str:
    """Only the caption may change. Recover opaque data from the exact source."""
    panel = _id_panel(source)
    if not panel:
        return translated
    _, tail, localized = panel
    if localized:
        return source
    heading = translated.splitlines()[0] if translated else ""
    if not heading.rstrip().endswith(":") or not any(c.isalpha() for c in heading):
        return source
    return heading + tail


def commands_changed(source: str, translation: str) -> bool:
    """Check structural columns after translation, including fallback and old memory."""
    if restore_id_panel(source, translation) != translation:
        return True
    rows = _command_rows(source)
    if not rows:
        return False
    lines = translation.splitlines(keepends=True)
    if len(lines) != len(rows):
        return True
    for (start, label, end), line in zip(rows, lines):
        if not label or not has_words(label):
            if line != start + label + end:
                return True
            continue
        if not line.startswith(start) or not line.endswith(end):
            return True
        value = line[len(start):len(line) - len(end)]
        if not value or value != value.strip():
            return True
    return False


def plan(text: str) -> Optional[List[Tuple[bool, str]]]:
    """Разбор подсказки управления на куски (переводить ли, текст) или None, если это обычная строка.

    «TAB Cancel    SPACE Confirm» → TAB␣ | Cancel | ␣␣␣␣ | SPACE␣ | Confirm; «SPACE» → «ПРОБЕЛ»."""
    fixed = key_name(text)
    if fixed is not None:
        return [(False, fixed)]
    panel = _id_panel(text)
    if panel:
        caption, tail, localized = panel
        return [(False, text)] if localized else [(True, caption), (False, tail)]
    rows = _command_rows(text)
    if rows:
        parts = []
        for start, label, end in rows:
            parts.extend(((False, start), (has_words(label), label), (False, end)))
        return parts
    pieces = _GAP_RE.split(text)
    columns = [p for p in pieces[0::2] if has_words(p)]
    out: List[Tuple[bool, str]] = []
    special = len(columns) >= 2
    for n, piece in enumerate(pieces):
        if n % 2 or not piece.strip():
            out.append((False, piece))
            continue
        lead = piece[: len(piece) - len(piece.lstrip())]
        trail = piece[len(piece.rstrip()):]
        core = piece.strip()
        fixed = key_name(core)
        if fixed is not None:
            out.append((False, piece if fixed == core else lead + fixed + trail))
            special = True
            continue
        m = re.match(r"^(\S+)(\s+)(\S[\s\S]*)$", core)
        if m and _is_key_token(m.group(1), len(columns) >= 2) and has_words(m.group(3)):
            out += [(False, lead + (key_name(m.group(1)) or m.group(1)) + m.group(2)), (True, m.group(3) + trail)]
            special = True
            continue
        m = re.match(r"^([\s\S]*\S)(\s+)(\S+)$", core)
        if m and _is_key_token(m.group(3), len(columns) >= 2) and has_words(m.group(1)):
            out += [(True, lead + m.group(1)), (False, m.group(2) + (key_name(m.group(3)) or m.group(3)) + trail)]
            special = True
            continue
        out.append((True, piece))
    return out if special else None


def assemble(pieces: List[Tuple[bool, str]], done: Dict[str, str]) -> Optional[str]:
    """Собрать строку из переведённых кусков (``done``: текст куска без краёв -> перевод)."""
    out = []
    for translate, text in pieces:
        if not translate:
            out.append(text)
            continue
        core = text.strip()
        tr = done.get(core)
        if not tr or not tr.strip() or ("\n" not in core and ("\n" in tr.strip() or "\r" in tr.strip())):
            return None
        out.append(text[: len(text) - len(text.lstrip())] + tr.strip() + text[len(text.rstrip()):])
    return "".join(out)


def to_translate(pieces: List[Tuple[bool, str]]) -> List[str]:
    return [t.strip() for translate, t in pieces if translate and t.strip()]


def stale(text: str, translation: str) -> bool:
    """Прошлый перевод строки с клавишей расходится с правилом («SPACE» → «КОСМОС», клавиша в подсказке
    переведена словом) — его надо сделать заново. Подсказки из колонок без клавиш и уже верные переводы
    не трогаются: иначе они переводились бы заново при каждой русификации."""
    pieces = plan(text)
    if pieces is None or not translation:
        return False
    if _command_rows(text) or _id_panel(text):
        return commands_changed(text, translation)
    fixed = [p for translate, p in pieces if not translate and p.strip()]
    if not fixed:
        return False
    if not to_translate(pieces):
        return assemble(pieces, {}) != translation
    return not all(p.strip() in translation for p in fixed)
