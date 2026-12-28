"""Чтение скомпилированных скриптов Ren'Py (.rpyc) — без Ren'Py и без выполнения кода.

.rpyc — это zlib-сжатый pickle дерева операторов. Любой класс Ren'Py при
распаковке подменяется «заглушкой», которая просто хранит состояние объекта
(так работает и unrpyc), поэтому ни одна строка кода игры не выполняется.

Из дерева берётся ровно то, что игрок видит на экране:
  * реплики (``Say.what``) и пункты меню (``Menu.items``) — строки в том
    виде, в каком их получает ``config.say_menu_text_filter``;
  * имена персонажей из ``define x = Character("Имя")``;
  * текст экранов (``text "..."``, ``textbutton _("...")``) и ``_("...")``
    в Python-блоках.
"""

from __future__ import annotations

import ast
import io
import pickle
import re
import struct
import zlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

RPYC2_HEADER = b"RENPY RPC2"


class _Stub:
    """Экземпляр любого класса Ren'Py: хранит состояние, ничего не исполняет."""

    _cls = ""

    def __init__(self, *args, **kwargs):
        self._args = args

    def __setstate__(self, state):
        if isinstance(state, tuple) and len(state) == 2 and isinstance(state[1], dict) \
                and (state[0] is None or isinstance(state[0], dict)):
            if state[0]:
                self.__dict__.update(state[0])
            self.__dict__.update(state[1])
        elif isinstance(state, dict):
            self.__dict__.update(state)
        else:
            self._state = state
            if isinstance(state, tuple) and len(state) >= 2 and isinstance(state[1], str):
                self.source = state[1]  # renpy.ast.PyCode: (1, source, location, mode[, py])

    # классы-наследники list/dict (RevertableList и т.п.) распаковываются через append/setitem
    def append(self, item):
        self.__dict__.setdefault("_items", []).append(item)

    def extend(self, items):
        self.__dict__.setdefault("_items", []).extend(items)

    def __setitem__(self, key, value):
        self.__dict__.setdefault("_map", {})[key] = value

    def add(self, item):
        self.append(item)


class _StrStub(str):
    """renpy.ast.PyExpr — строка с кодом Python (плюс файл/строка)."""

    def __new__(cls, s="", *args, **kwargs):
        return str.__new__(cls, s)

    def __setstate__(self, state):
        pass


def _reconstructor(cls, base, state=None):
    obj = cls.__new__(cls) if isinstance(cls, type) else _Stub()
    return obj


_SAFE_BUILTINS = {"set": set, "frozenset": frozenset, "list": list, "dict": dict, "tuple": tuple,
                  "bytearray": bytearray, "bytes": bytes, "str": str, "unicode": str, "int": int,
                  "long": int, "float": float, "complex": complex, "bool": bool, "object": object,
                  "slice": slice, "range": range}


class _SafeUnpickler(pickle.Unpickler):
    _classes: Dict[Tuple[str, str], type] = {}

    def find_class(self, module, name):
        if module in ("builtins", "__builtin__") and name in _SAFE_BUILTINS:
            return _SAFE_BUILTINS[name]
        if module in ("collections",) and name in ("OrderedDict", "defaultdict", "deque"):
            import collections
            return getattr(collections, name)
        if module in ("copy_reg", "copyreg") and name == "_reconstructor":
            return _reconstructor
        key = (module, name)
        cls = self._classes.get(key)
        if cls is None:
            base = _StrStub if name in ("PyExpr",) else _Stub
            cls = type(name, (base,), {"_cls": f"{module}.{name}", "__module__": "russificator.renpy_stub"})
            self._classes[key] = cls
        return cls


def load_rpyc(data: bytes, *, transformed_only: bool = False):
    """Вернуть список операторов верхнего уровня (или None, если файл не разобран)."""
    raw = None
    if data.startswith(RPYC2_HEADER):
        pos = len(RPYC2_HEADER)
        slots = {}
        while pos + 12 <= len(data):
            slot, start, length = struct.unpack("<III", data[pos:pos + 12])
            if slot == 0:
                break
            slots[slot] = (start, length)
            pos += 12
        for slot in ((2,) if transformed_only else (1, 2)):
            if slot in slots:
                start, length = slots[slot]
                raw = zlib.decompress(data[start:start + length])
                break
    elif not transformed_only:
        raw = zlib.decompress(data)
    if raw is None:
        return None
    obj = _SafeUnpickler(io.BytesIO(raw), encoding="utf-8", errors="replace").load()
    if isinstance(obj, tuple) and len(obj) == 2:
        return obj[1]
    return obj


# ---------- обход дерева ----------

def iter_nodes(root) -> List[_Stub]:
    """Все объекты-заглушки дерева (без рекурсии — деревья бывают очень глубокими)."""
    out: List[_Stub] = []
    seen = set()
    stack = [root]
    while stack:
        o = stack.pop()
        if isinstance(o, (str, bytes, int, float, bool)) or o is None:
            continue
        oid = id(o)
        if oid in seen:
            continue
        seen.add(oid)
        if isinstance(o, _Stub):
            out.append(o)
            for k, v in vars(o).items():
                if k != "next":
                    stack.append(v)
        elif isinstance(o, dict):
            stack.extend(o.values())
        elif isinstance(o, (list, tuple, set, frozenset)):
            stack.extend(o)
    return out


def _cls(node) -> str:
    return getattr(type(node), "_cls", "")


@dataclass
class FoundText:
    text: str
    kind: str            # "dialogue" | "narration" | "choice" | "name" | "ui"
    who: Optional[str]   # переменная персонажа (для реплик)
    file: str
    line: int
    identity: Optional[str] = None


_CHAR_RE = re.compile(r"""^\s*(?:Character|DynamicCharacter|ADVCharacter|NVLCharacter)\s*\(\s*(_\(\s*)?([ru]?(['"])(?:\\.|(?!\3).)*\3)""")
_UNDERSCORE_RE = re.compile(r"""(?<![\w.])__?\(\s*([ru]?(['"])(?:\\.|(?!\2).)*\2)\s*\)""")
_LITERAL_RE = re.compile(r"""^\s*(?:__?\(\s*)?([ru]?(['"])(?:\\.|(?!\2).)*\2)\s*\)?\s*$""")
#: строки, которые код показывает игроку: renpy.notify("…"), Notify("…"), renpy.input("…"),
#: renpy.say(who, "…"), Text("…"), Confirm("…"), Tooltip("…")
_DISPLAY_CALL_RE = re.compile(r"""(?<![\w.])(?:renpy\.)?(?:notify|Notify|input|say|Text|Confirm|confirm|Tooltip|"""
                              r"""display_notify|display_menu_item)\s*\(\s*(?:[\w.]+\s*,\s*)?"""
                              r"""([ru]?(['"])(?:\\.|(?!\2).)*\2)""")


def display_strings(src: str) -> List[str]:
    """Строки-аргументы вызовов, которые выводят текст (без _() — их ищет _UNDERSCORE_RE)."""
    out = []
    for m in _DISPLAY_CALL_RE.finditer(src):
        val = _literal(m.group(1))
        if val and val.strip():
            out.append(val)
    return out


#: строка Python с любым префиксом: f"…", rb"…". Без префикса f закрывающая кавычка f-строки считалась
#: открывающей, и в перевод уходил код между строками (« if not size == 1.0 else »). f-строку
#: literal_eval не читает — она пропускается целиком
_ANY_STRING_RE = re.compile(r"""(?<![\w\\])(?:[rRuUbBfF]{1,2}(?=['"]))?(?:\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''|"""
                            r"""(['"])(?:\\.|(?!\1)[^\\\n])*\1)""")
#: вызовы, чья строка — имя метки, картинки, звука, экрана, переменной, а не текст
_NAME_CALL_RE = re.compile(r"""(?<!\w)(?:jump|call|call_in_new_context|invoke_in_new_context|show|hide|scene|"""
                           r"""play|queue|stop|image|Jump|Call|Show|Hide|ShowMenu|ShowTransient|"""
                           r"""ToggleScreen|Play|Queue|Stop|SetVariable|SetField|SetDict|SetScreenVariable|"""
                           r"""SetLocalVariable|ToggleVariable|ToggleField|ToggleScreenVariable|getattr|setattr|"""
                           r"""hasattr|Image|Movie|Transform|Frame|Solid|Fade|Dissolve|ImageDissolve|open|file|"""
                           r"""loadable|has_label|has_screen|get_screen|show_screen|hide_screen|call_screen|"""
                           r"""register_channel|set_volume|with_statement|pause|transition|Style|Preference|"""
                           r"""GetTooltip|Function|Start|Language|FileAction|FileLoad|FileSave|im\.\w+|"""
                           r"""achievement\.\w+|open_file|variant|version_tuple|get|pop|setdefault|has_key|"""
                           r"""startswith|endswith|split|join|replace|strip|find|index|count|encode|decode|"""
                           r"""compile|match|search|sub|findall|strftime|isinstance|import_module|__import__|print|"""
                           r"""raise\s+\w+|\w*Exception|\w*Error|\w*Warning|log\w*|warn\w*|debug|write|"""
                           r"""register_shader|\w*shader\w*|exec|eval|py_eval|execute|system|environ\.get)"""
                           r"""\s*\(\s*$""")
#: свойства, чья строка — имя стиля, шрифта, слоя, файла
_NAME_KEYWORD_RE = re.compile(r"""(?:^|[^\w.])(?:style\w*|\w*font|layer|tag|id|channel|mixer|\w*transition|with_|at|"""
                              r"""\w*background|\w*foreground|\w*image|\w*sound|\w*color|\w*outlines|screen|"""
                              r"""kind|mode|variant|style_prefix|style_group|style_suffix|role|loop|file\w*|"""
                              r"""path|key\w*|voice_tag|image_tag|prefix|suffix|ctc\w*|callback|predict)\s*=\s*$""")
_CODE_WORD_RE = re.compile(r"[A-Za-z][A-Za-z']+")


def code_strings(src: str) -> List[str]:
    """Строки-литералы кода игры, похожие на текст для игрока: ``$ quest = "Find the key"``,
    ``default items = [Item("Rusty Sword", "An old blade.")]``, ``{"title": "Day One"}``.

    Игра выводит их через переменные (``text quest``, ``"[item.name]"``) — в скрипте они не помечены
    ничем. Попадают только в словарь игры (подмена при показе), логику игры не трогают: строку, которую
    игра не покажет, словарь просто не встретит. Поэтому отбор широкий, отсекается лишь заведомо
    служебное: имена меток, картинок, стилей, ключи словарей, сравнения, пути к файлам."""
    out: List[str] = []
    for m in _ANY_STRING_RE.finditer(src):
        before = src[max(0, m.start() - 80):m.start()]
        after = src[m.end():m.end() + 12].lstrip()
        tail = before.rstrip()
        if after.startswith((":", "]")) and (after.startswith(":") or re.search(r"[\w\])]\s*\[\s*$", before)):
            continue                                    # ключ словаря, индекс: d["key"], {"key": …}
        if re.match(r"(?:==|!=|in\b|not\s+in\b|\.join\b)", after) or re.search(r"(?:==|!=|\bin|\bis|\bimport|\bfrom)\s*$", tail):
            continue                                    # сравнение — значение для логики
        if _NAME_CALL_RE.search(before) or _NAME_KEYWORD_RE.search(before):
            continue
        if re.search(r"\n[ \t]*$", before) and not re.match(r"[,)\]}]", after):
            continue                                    # строка сама по себе — описание функции
        if re.match(r"[+%]|\.format\b", after) or tail.endswith(("+", "%")):
            continue                                    # кусок склейки: целиком такой строки на экране нет
        if re.search(r"(?<![\w.])(?:__?|notify|Notify|Text|Confirm|Tooltip)\s*\(\s*$", before):
            continue                                    # уже собрано как показываемый текст
        val = _literal(m.group(0))
        if val is None:
            continue
        s = val.strip()
        if not (3 <= len(s) <= 2000) or s in out:
            continue
        # подстановки «[gui.insensitive_color]», «[player.skills['heal'].energy]» — код внутри текста, а не
        # признак идентификатора: проверяется строка без них
        bare = re.sub(r"\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]", "", s)
        if re.search(r"^[#/.\\]|^\w+\.\w+|^[a-z][a-zA-Z]*[A-Z]|^%", s) \
                or re.search(r"[\\/]\w+[\\/.]|\.\w{2,5}$|\w_\w|://", bare) or re.fullmatch(r"\{[^}]*\}", s):
            continue                                    # путь, файл, идентификатор, цвет, адрес
        if re.search(r"[;{]\s*\n|\w\s*=\s*\w[^\n]*;|^\s*(?:def|class|import|uniform|varying|return)\s", s):
            continue                                    # код внутри строки: шейдер, вставка Python
        text = re.sub(r"\{[^}]*\}", " ", bare).strip()     # без тегов и подстановок: «{color=…}Heal …»
        words = _CODE_WORD_RE.findall(text)
        if not words:
            continue
        if len(words) == 1:
            # одно слово — только с заглавной («Sword», «Inventory»): строчные слова в коде — это
            # имена картинок, состояний и каналов («happy», «music»)
            if not (s[:1].isupper() and len(words[0]) >= 3 and re.fullmatch(r"[A-Za-z'’\-]+[.!?:…]*", s)):
                continue
        elif not (s[:1].isupper() or text[:1].isupper() or re.search(r"[.!?…:]$", s) or len(words) >= 4):
            continue                                    # «idle hover», «fade in» — имена, не фразы
        out.append(val)
    return out


def _literal(src: str) -> Optional[str]:
    try:
        val = ast.literal_eval(src)
    except (ValueError, SyntaxError):
        return None
    return val if isinstance(val, str) else None


def extract_texts(stmts, filename: str) -> Tuple[List[FoundText], Dict[str, str]]:
    """Тексты скрипта и словарь «переменная персонажа -> имя»."""
    found: List[FoundText] = []
    characters: Dict[str, str] = {}
    named: Dict[str, int] = {}       # имя-строка -> первая строка файла, где оно говорит
    product_codes = set()
    for node in iter_nodes(stmts):
        cls = _cls(node)
        line = int(getattr(node, "linenumber", 0) or 0)
        if cls.endswith(("ast.Say", "ast.TranslateSay")) and not getattr(node, "language", None):
            what = getattr(node, "what", None)
            if isinstance(what, str) and what.strip():
                who = getattr(node, "who", None)
                who = str(who) if who else None
                found.append(FoundText(str(what), "dialogue" if who else "narration", who, filename, line))
                # имя-строка («"Doctor" "…"», без define): Ren'Py переводит его тем же словарём
                name = _literal(who) if who and who[0] in "\"'" else None
                if name and name.strip():
                    named[name] = min(line, named.get(name, line))
        elif cls.endswith("ast.Menu"):
            for item in getattr(node, "items", None) or []:
                if isinstance(item, (list, tuple)) and item and isinstance(item[0], str) and item[0].strip():
                    kind = "choice" if len(item) > 2 and item[2] is not None else "narration"
                    found.append(FoundText(str(item[0]), kind, None, filename, line))
        elif cls.endswith("ast.Define") or cls.endswith("ast.Default"):
            code = getattr(node, "code", None)
            src = getattr(code, "source", "") or ""
            var = str(getattr(node, "varname", ""))
            if getattr(node, "store", "") in ("config", "store.config"):
                var = "config." + var
            if var in ("config.name", "config.window_title") and isinstance(src, str):
                lm = _LITERAL_RE.fullmatch(src)
                val = _literal(lm.group(1)) if lm else None
                if val and val.strip():
                    found.append(FoundText(val, "ui", None, filename, line, identity=var))
                    product_codes.add(id(code))
                    continue
            m = _CHAR_RE.match(src)
            if m:
                name = _literal(m.group(2))
                if name and name.strip():
                    characters[str(getattr(node, "varname", ""))] = name
                    found.append(FoundText(name, "name", None, filename, line))
        elif cls.endswith("ast.PyCode"):
            if id(node) in product_codes:
                continue
            src = getattr(node, "source", "") or ""
            if isinstance(src, str):
                for m in _UNDERSCORE_RE.finditer(src):
                    val = _literal(m.group(1))
                    if val and val.strip():
                        found.append(FoundText(val, "ui", None, filename, line))
                for val in display_strings(src):
                    found.append(FoundText(val, "ui", None, filename, line))
                for val in code_strings(src):
                    found.append(FoundText(val, "code", None, filename, line))
        elif cls.endswith(("ast.Show", "ast.Scene")):
            for val in shown_texts(node):
                found.append(FoundText(val, "narration", None, filename, line))
        # аргументы use/call: ``use stat("Moves", player.moves)`` — в Ren'Py 7 это ast.ArgumentInfo, с 8.x —
        # renpy.parameter.ArgumentInfo (без него подписи из аргументов экранов терялись после компиляции .rpyc)
        elif ".sl2." in cls or "screenlang" in cls or cls.endswith(("ast.ArgumentInfo", "parameter.ArgumentInfo")):
            for val in screen_strings(node):
                found.append(FoundText(val, "ui", None, filename, line))
            for k, v in vars(node).items():
                if k != "next":
                    for s in _node_strings(v):
                        if '"' in s or "'" in s:
                            for val in code_strings(s):
                                found.append(FoundText(val, "code", None, filename, line))
    found += [FoundText(name, "name", None, filename, line) for name, line in named.items()]
    found.sort(key=lambda f: f.line)
    return found, characters


def shown_texts(node) -> List[str]:
    """Текст, показанный как картинка: ``show text "…"`` / ``show text _("…")`` (заставки,
    предупреждения) и ``show expression Text("…")``.

    У ``show text`` строка — параметр картинки ``text`` (ParameterizedText): в .rpyc это части
    имени после ``text`` — ``('text', '"…"')`` или ``('text', '_', '("…")')``.
    """
    imspec = getattr(node, "imspec", None)
    if not isinstance(imspec, (list, tuple)) or not imspec:
        return []
    out: List[str] = []
    name = imspec[0]
    if isinstance(name, (list, tuple)) and len(name) >= 2 and name[0] == "text":
        m = _LITERAL_RE.match("".join(str(c) for c in name[1:]))
        val = _literal(m.group(1)) if m else None
        if val and val.strip():
            out.append(val)
    expr = imspec[1] if len(imspec) > 1 else None
    if isinstance(expr, str):
        for m in _UNDERSCORE_RE.finditer(expr):
            val = _literal(m.group(1))
            if val and val.strip() and val not in out:
                out.append(val)
        out += [v for v in display_strings(expr) if v not in out]
    return out


#: свойства экранов, где строка-литерал сама по себе — текст для игрока
_TEXT_KEYWORDS = ("tooltip", "alt", "caption", "prompt")


def _node_strings(value) -> List[str]:
    """Строки-выражения в атрибутах узла (без захода во вложенные узлы — их обходят отдельно)."""
    out: List[str] = []
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, (list, tuple)):
            stack.extend(reversed(v))
        elif isinstance(v, dict):
            stack.extend(v.values())
    return out


def screen_strings(node) -> List[str]:
    """Текст для игрока в узле экрана.

    Литерал целиком — у позиционных аргументов (``text "…"``, ``textbutton _("…")``) и у
    свойств вроде ``tooltip "…"``. В любом другом выражении узла — строки в ``_()``/``__()``
    и аргументы вызовов, выводящих текст: ``FileTime(slot, empty=_("empty slot"))``,
    ``default v = FilePageNameInputValue(pattern=_("Page {}"))``, ``use card(_("…"))``,
    ``hovered Notify("…")``.
    """
    out: List[str] = []

    def add(val: Optional[str]) -> None:
        if val and val.strip() and val not in out:
            out.append(val)

    def scan(expr: str, literal_ok: bool) -> None:
        if literal_ok:
            m = _LITERAL_RE.match(expr)
            if m:
                add(_literal(m.group(1)))
                return
        for m in _UNDERSCORE_RE.finditer(expr):
            add(_literal(m.group(1)))
        for val in display_strings(expr):
            add(val)

    # Known non-text displayables take an event, key or asset name.
    # Keep explicit translation calls and nested Text/Notify expressions.
    literal_args = getattr(node, "name", None) not in ("add", "on", "key", "imagebutton", "timer")
    for arg in getattr(node, "positional", None) or []:
        if isinstance(arg, str):
            scan(arg, literal_args)
    for kw in getattr(node, "keyword", None) or []:
        if isinstance(kw, (list, tuple)) and len(kw) == 2 and isinstance(kw[1], str):
            scan(kw[1], kw[0] in _TEXT_KEYWORDS)
    for k, v in vars(node).items():
        if k in ("next", "positional", "keyword"):
            continue
        for s in _node_strings(v):
            if "(" in s:
                scan(s, False)
    return out


def font_references(stmts) -> List[str]:
    """Имена файлов шрифтов, упомянутые в коде игры (gui.text_font, стили и т.п.)."""
    refs = set()
    for node in iter_nodes(stmts):
        for v in vars(node).values():
            srcs = [v] if isinstance(v, str) else []
            src = getattr(v, "source", None)
            if isinstance(src, str):
                srcs.append(src)
            for s in srcs:
                for m in re.finditer(r"""['"]([^'"\n]+\.(?:ttf|otf|ttc))['"]""", s, re.I):
                    refs.add(m.group(1))
    return sorted(refs)
