"""Разбор исходников Ren'Py (.rpy) — запасной путь, когда нет .rpyc.

Строки обрабатываются в точности как лексер Ren'Py (renpy/lexer.py,
``Lexer.string``): пробелы и переводы строк схлопываются в один пробел,
затем раскрываются экранирования (``\\n`` → перенос, ``\\{`` → ``{{``,
``\\[`` → ``[[``, ``\\%`` → ``%%``, ``\\uXXXX`` → символ). Благодаря этому
ключи словаря совпадают с тем, что движок передаёт в
``config.say_menu_text_filter``.
"""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

from .rpyc import FoundText, _CHAR_RE, _LITERAL_RE, _UNDERSCORE_RE, _literal, code_strings, display_strings

_STRING = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''

# реплика: [персонаж [атрибуты] [@ атрибуты]] "текст" [with …] / рассказчик: "текст".
# Персонаж — переменная или строка («"Doctor" "…"»: имя без define); после «@» — временные атрибуты
# («annika @ laugh "…"», как say_attributes в renpy/parser.py).
_SAY_RE = re.compile(rf'^(?P<who>(?:[A-Za-z_]\w*|{_STRING})(?:\s+[\w\-]+)*?(?:\s*@(?:\s*[\w\-]+)+)?)?'
                     rf'\s*(?P<str>{_STRING})(?P<tail>\s.*)?$')
_STRING_AT_START = re.compile(_STRING)
_MENU_ITEM_RE = re.compile(rf'^(?P<str>{_STRING})\s*(?:if\s+.+)?:\s*$')
#: show text "…" / show text _("…") — заставки и предупреждения, показанные как картинка
_SHOW_TEXT_RE = re.compile(rf'^(?:show|scene)\s+text\s+(?P<arg>(?:__?\(\s*)?(?:{_STRING})\s*\)?)')
_SCREEN_TEXT_RE = re.compile(rf'^(?:text|textbutton|label|tooltip)\s+(?P<arg>(?:__?\(\s*)?(?:{_STRING})\s*\)?)')

_NOT_SPEAKERS = {"scene", "show", "hide", "play", "queue", "stop", "voice", "jump", "call", "image", "define",
                 "default", "style", "transform", "window", "with", "pause", "label", "screen", "use", "add",
                 "text", "textbutton", "key", "imagebutton", "hotspot", "font", "background", "idle", "hover",
                 "action", "at", "sound", "music", "audio", "nvl", "camera", "layer", "renpy", "return"}


def renpy_string(literal: str) -> str:
    """Значение строкового литерала так, как его видит Ren'Py (без кавычек в начале/конце)."""
    raw = literal.startswith("r")
    s = literal[1:] if raw else literal
    s = s[1:-1]
    if raw:
        return s

    def dequote(m: re.Match) -> str:
        c = m.group(1)
        if c == "{":
            return "{{"
        if c == "[":
            return "[["
        if c == "%":
            return "%%"
        if c == "n":
            return "\n"
        if c[0] == "u" and m.group(2):
            return chr(int(m.group(2), 16))
        return c

    s = re.sub(r"[ \n]+", " ", s)
    return re.sub(r"\\(u([0-9a-fA-F]{1,4})|.)", dequote, s)


def _open_quote(line: str) -> str:
    """Кавычка строки, не закрытой к концу строки файла (``""`` — все закрыты). Комментарий после ``#``
    не считается; тройные кавычки — не склеиваем (их разбор здесь не поддержан)."""
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c == "#":
            return ""
        if c in "\"'":
            if line.startswith(c * 3, i):
                return ""
            i += 1
            while i < n and line[i] != c:
                i += 2 if line[i] == "\\" else 1
            if i >= n:
                return c
        i += 1
    return ""


#: сколько строк файла самое большее склеивать в одну строку-литерал
_MAX_JOIN = 40


def extract_texts(source: str, filename: str) -> Tuple[List[FoundText], Dict[str, str]]:
    found: List[FoundText] = []
    characters: Dict[str, str] = {}
    menu_indents: List[int] = []     # вложенные menu: — после внутреннего идут пункты внешнего
    in_python_indent = None
    in_screen_indent = None
    non_dialogue_indent = None
    in_atl_indent = None
    named: set = set()               # имена-строки персонажей («"Doctor" "…"»), уже записанные
    # A UTF-8 signature belongs to the file, not to its first statement.
    lines = source.removeprefix("\ufeff").splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        no = i
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        while menu_indents and indent <= menu_indents[-1]:
            menu_indents.pop()
        if in_python_indent is not None and indent <= in_python_indent:
            in_python_indent = None
        if in_screen_indent is not None and indent <= in_screen_indent:
            in_screen_indent = None
        if non_dialogue_indent is not None:
            if indent > non_dialogue_indent:
                continue  # Test steps and style attributes address game resources.
            non_dialogue_indent = None
        if in_atl_indent is not None and indent <= in_atl_indent:
            in_atl_indent = None
        # строка-литерал на несколько строк файла (лексер Ren'Py склеивает их в одну логическую:
        # «"Moves +1↵ {tooltip}…":» в меню, длинные реплики). Код Python и define/default — как раньше.
        if (in_python_indent is None and not stripped.startswith(("$", "define ", "default "))
                and _open_quote(stripped)):
            joined, j = stripped, i
            while j < len(lines) and j - i < _MAX_JOIN:
                joined += "\n" + lines[j]
                j += 1
                if not _open_quote(joined):
                    stripped, i = joined.strip(), j
                    break

        # «"Choice": # комментарий» — пункт меню. Решётки внутри строки (цвет, {#id})
        # сохраняются. Литералы могут занимать несколько строк.
        if "#" in stripped:
            stripped = re.sub(rf'({_STRING})|#.*', lambda m: m.group(1) or "", stripped).rstrip()
        if re.match(r"^(?:(?:translate\s+\w+\s+)?style\s+[\w.]+|testcase\b|testsuite\b).*:$", stripped):
            non_dialogue_indent = indent
            continue
        if in_atl_indent is None and re.match(r"^(?:image|transform|scene|show|camera)\b.*:$", stripped):
            in_atl_indent = indent

        # define e = Character("Имя")
        m = re.match(r"^define\s+([\w.]+)\s*=\s*(.+)$", stripped)
        if m:
            if m.group(1) in ("config.name", "config.window_title"):
                lm = _LITERAL_RE.fullmatch(m.group(2))
                value = _literal(lm.group(1)) if lm else None
                if value and value.strip():
                    found.append(FoundText(value, "ui", None, filename, no, identity=m.group(1)))
                    continue
            cm = _CHAR_RE.match(m.group(2))
            if cm:
                name = _literal(cm.group(2))
                if name:
                    characters[m.group(1)] = name
                    found.append(FoundText(name, "name", None, filename, no))
            # как путь .rpyc (он видит код define как обычный Python): «define config.name = _("…")»
            for um in _UNDERSCORE_RE.finditer(m.group(2)):
                val = _literal(um.group(1))
                if val and val.strip():
                    found.append(FoundText(val, "ui", None, filename, no))
            for val in display_strings(m.group(2)):
                found.append(FoundText(val, "ui", None, filename, no))
            for val in code_strings(m.group(2)):
                found.append(FoundText(val, "code", None, filename, no))
            continue
        tm = _SHOW_TEXT_RE.match(stripped)
        if tm:
            lm = _LITERAL_RE.match(tm.group("arg"))
            val = _literal(lm.group(1)) if lm else None
            if val and val.strip():
                found.append(FoundText(val, "narration", None, filename, no))
            continue
        for um in _UNDERSCORE_RE.finditer(stripped):
            val = _literal(um.group(1))
            if val and val.strip():
                found.append(FoundText(val, "ui", None, filename, no))
        for val in display_strings(stripped):
            found.append(FoundText(val, "ui", None, filename, no))
        if in_python_indent is not None or stripped.startswith(("$", "default ")) or in_screen_indent is not None:
            for val in code_strings(stripped):
                found.append(FoundText(val, "code", None, filename, no))
        if in_python_indent is not None or in_atl_indent is not None:
            continue
        if re.match(r"^(?:init\s+[-\d]*\s*)?python\b.*:$", stripped):
            in_python_indent = indent
            continue
        if stripped.startswith("$"):
            continue
        if re.match(r"^screen\s+\w+", stripped):
            in_screen_indent = indent
            continue
        if in_screen_indent is not None:
            sm = _SCREEN_TEXT_RE.match(stripped)
            if sm and not sm.group("arg").startswith("_"):  # _() уже разобран выше
                lm = _LITERAL_RE.match(sm.group("arg"))
                val = _literal(lm.group(1)) if lm else None
                if val and val.strip():
                    found.append(FoundText(val, "ui", None, filename, no))
            continue
        if re.match(r"^menu\b.*:$", stripped):
            menu_indents.append(indent)
            continue
        if menu_indents:
            mm = _MENU_ITEM_RE.match(stripped)
            if mm:
                found.append(FoundText(renpy_string(mm.group("str")), "choice", None, filename, no))
                continue
        sm = _SAY_RE.match(stripped)
        if sm:
            who = sm.group("who")
            speaker = None
            if who:
                if who[0] in "\"'":
                    speaker = _STRING_AT_START.match(who).group(0)
                else:
                    speaker = re.split(r"[\s@]+", who)[0]
                    if speaker in _NOT_SPEAKERS:
                        continue
            text = renpy_string(sm.group("str"))
            if text.strip():
                found.append(FoundText(text, "dialogue" if who else "narration", speaker, filename, no))
            if speaker and speaker[0] in "\"'" and speaker not in named:
                # имя-строка показывается в окне реплики и переводится словарём, как имя из define
                named.add(speaker)
                name = _literal(speaker)
                if name and name.strip():
                    found.append(FoundText(name, "name", None, filename, no))
    return found, characters
