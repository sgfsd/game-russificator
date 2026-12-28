"""RPG Maker MV/MZ: словарь показа — текст, которого нет в «обычных» местах данных.

Файловая русификация переписывает то, чьё место в данных известно (реплики, выборы, база данных,
термины). Но игра показывает и другой текст: строки из скриптов событий, команд и параметров
плагинов, тегов в заметках и комментариях, собственных таблиц игры, наконец из кода самих плагинов.
Переписывать такие строки в файлах нельзя — по ним же плагин может сравнивать, искать картинку,
выбирать ветку. Поэтому они идут в **словарь показа**: ``js/plugins/Russificator_dict.json`` —
«оригинал → перевод», который плагин ``Russificator.js`` подставляет в момент рисования текста
(``Bitmap.drawText``, ``drawTextEx``, окно сообщений). Данные и логика игры не меняются вовсе:
ошибочно взятая строка просто никогда не встретится на экране. Поэтому сюда можно брать смело.

Строки со вставками («%1 gained %2 EXP», ``"Gold: " + n``, `` `Day ${d}` ``) становятся шаблонами:
плагин узнаёт готовую фразу с подставленными значениями и собирает перевод с ними же.

То, что игра всё-таки показала латиницей и чего в словаре не было, плагин записывает в журнал
``Russificator_missed.json``; при следующей русификации эти строки попадают в словарь
(``harvest`` / ``live_texts``) — любой пропуск закрывается после первой же игры.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set, Tuple

from ...core.universal import Entry, EntryStatus, TextKind
from ...translation.filters import looks_spoken
from ...translation.lang import cjk_text
from ...translation.natural import english_words
from . import layout, plugin_text

DICT_FILE = "Russificator_dict.json"
MISSED_FILE = "Russificator_missed.json"
#: журнал пропусков, сохранённый в папке проекта перед откатом
LIVE_FILE = "rpgmaker_missed.json"
KEY_PREFIX = "dict|"

#: файлы data/, текст которых разобран по известным местам (остальные JSON — таблицы самой игры)
_STANDARD = re.compile(r"^(?:Actors|Animations|Armors|Classes|CommonEvents|Enemies|Items|Map\d+|MapInfos|Skills|"
                       r"States|System|Tilesets|Troops|Weapons)$")
_NOTE_TABLES = ("Actors", "Classes", "Skills", "Items", "Weapons", "Armors", "Enemies", "States")
_CORE_JS = re.compile(r"^(?:rpg_|rmmz_|main\.js$|plugins\.js$)", re.I)
_MEDIA_EXT = re.compile(r"\.(?:png|jpe?g|webp|gif|bmp|ogg|m4a|mp3|wav|webm|mp4|ttf|otf|woff2?|json|js|css|txt|csv|"
                        r"rpgmvp|rpgmvo|rpgmvm|png_|ogg_|m4a_|efkefc|efk)$", re.I)
#: управляющие коды текста RPG Maker: \C[2] \I[5] \V[1] \N[1] \{ \} \. \| \! \> \< \^ \$ \G
_ESCAPES = re.compile(r"\\(?:[A-Za-z]+(?:\[[^\]]*\]|<[^>]*>)?|[{}.|!><^$\\])")
_PLACEHOLDER = re.compile(r"%\d+")
MAX_TEXT = 600
#: больше строк из одного источника не берётся: словарь — для надписей, а не для свалки
MAX_PER_ORIGIN = 6000


def base_dir(game_root: Path) -> Path:
    return game_root / "www" if (game_root / "www").is_dir() else game_root


def plugins_dir(game_root: Path) -> Path:
    return base_dir(game_root) / "js" / "plugins"


# ---------- похоже ли на надпись ----------

def plain(text: str) -> str:
    """Видимый текст: без управляющих кодов и вставок."""
    return _PLACEHOLDER.sub(" ", _ESCAPES.sub(" ", text)).strip()


def natural(text: str, single: bool = True) -> bool:
    """Строка из места, которое только *может* показываться игроку, — похожа ли она на надпись.
    Фраза — из английских слов (или текст иероглифами), одно слово — с заглавной и из словаря
    (``single=False`` — одиночные слова не берутся: источник слишком шумный)."""
    v = text.strip()
    if not (2 <= len(v) <= MAX_TEXT) or "\x00" in v or "\ufffd" in v:
        return False
    if v.lower() in plugin_text._FLAG_VALUES or _MEDIA_EXT.search(v):
        return False
    if plugin_text._CODE_VALUE.search(v) or plugin_text._CONFIG_PAIRS.match(v):
        return False
    if not looks_spoken(v):
        return False
    p = plain(v)
    if not p:
        return False
    if cjk_text(p):
        return True
    if not re.search(r"\s", p):
        word = p.strip("\"'«»“”().,:;!?…-")
        if not single or not re.fullmatch(r"[A-Z][a-z]{2,}|[A-Z]{3,}", word):
            return False
    return english_words(p)


# ---------- строки JavaScript ----------

_JS_NEXT = re.compile(r"""[/"'`]""")
_JS_STR = {'"': re.compile(r'"((?:\\[\s\S]|[^"\\\n])*)"'),
           "'": re.compile(r"'((?:\\[\s\S]|[^'\\\n])*)'"),
           "`": re.compile(r"`((?:\\[\s\S]|[^`\\])*)`")}
_JS_REGEX = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*")
_KEYWORD_END = re.compile(r"(?:return|typeof|case|in|of|delete|void|throw|new|else|do)$")
_JS_ESC = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": "", "\r": ""}
_JS_ESC_RE = re.compile(r"\\(?:x([0-9A-Fa-f]{2})|u\{([0-9A-Fa-f]{1,6})\}|u([0-9A-Fa-f]{4})|\r\n|([\s\S]))")


def js_unescape(s: str) -> str:
    def repl(m: "re.Match") -> str:
        code = m.group(1) or m.group(2) or m.group(3)
        if code:
            try:
                return chr(int(code, 16))
            except (ValueError, OverflowError):
                return ""
        c = m.group(4)
        return "" if c is None else _JS_ESC.get(c, c)
    return _JS_ESC_RE.sub(repl, s) if "\\" in s else s


def _js_tokens(code: str) -> List[Tuple[int, int, str, str]]:
    """Строковые литералы кода: (начало, конец, кавычка, сырое содержимое). Комментарии и регулярные
    выражения пропускаются — кавычка внутри ``/['"]/`` не начинает строку."""
    out: List[Tuple[int, int, str, str]] = []
    i, n = 0, len(code)
    while True:
        m = _JS_NEXT.search(code, i)
        if m is None:
            break
        j = m.start()
        c = code[j]
        if c == "/":
            nxt = code[j + 1:j + 2]
            if nxt == "/":
                k = code.find("\n", j)
                i = n if k < 0 else k
                continue
            if nxt == "*":
                k = code.find("*/", j + 2)
                i = n if k < 0 else k + 2
                continue
            k = j - 1
            while k >= 0 and code[k] in " \t\r\n":
                k -= 1
            prev = code[k] if k >= 0 else ""
            if not prev or prev in "(,=:;!&|?{}[+-*%<>~^" or _KEYWORD_END.search(code[max(0, k - 9):k + 1]):
                m2 = _JS_REGEX.match(code, j)
                if m2 is not None:
                    i = m2.end()
                    continue
            i = j + 1
            continue
        m2 = _JS_STR[c].match(code, j)
        if m2 is None:
            i = j + 1
            continue
        out.append((j, m2.end(), c, m2.group(1)))
        i = m2.end()
    return out


_TPL_EXPR = re.compile(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
_BETWEEN = re.compile(r"\s*\+\s*([^;{}'\"`\n]{1,120}?)\s*\+\s*")
_PLUS_ONLY = re.compile(r"\s*\+\s*")
_DYN_BEFORE = re.compile(r"[\w$)\]]\s*\+\s*$")
_DYN_AFTER = re.compile(r"\s*\+\s*[\w$(\[]")
#: литерал — ключ поиска, а не текст: ``params['Kill Switch']``, ``case 'CIRCLE':``, ``mode === "Above"``,
#: ``PluginManager.parameters("Name")``. Его не показывают — в словарь показа он не идёт (на настоящей
#: игре так набирались десятки имён параметров плагинов). Где тот же текст показывают, он найдётся там
_LOOKUP_BEFORE = re.compile(r"(?:[\w$)\]]\s*\[|\bcase|[!=]==?|\bparameters\s*\()\s*$")
_LOOKUP_AFTER = re.compile(r"\s*(?:[!=]==?)")
_SUBSCRIPT_AFTER = re.compile(r"\s*\]")
_CASE_AFTER = re.compile(r"\s*:")


def _lookup(code: str, start: int, end: int) -> bool:
    before = code[max(0, start - 24):start]
    m = _LOOKUP_BEFORE.search(before)
    if m is not None:
        tail = m.group(0)
        if "[" in tail:
            return bool(_SUBSCRIPT_AFTER.match(code, end))
        if "case" in tail:
            return bool(_CASE_AFTER.match(code, end))
        return True
    return bool(_LOOKUP_AFTER.match(code, end))


def _balanced(expr: str) -> bool:
    depth = 0
    for ch in expr:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def js_strings(code: str) -> List[str]:
    """Строки, которые код может показать: литералы целиком, а склейки с выражениями
    (``"Gold: " + n + " G"``, `` `Day ${d}` ``) — как шаблоны со вставками ``%1``, ``%2``…"""
    toks = _js_tokens(code)
    out: List[str] = []
    k = 0
    while k < len(toks):
        start, end, quote, raw = toks[k]
        own = bool(_PLACEHOLDER.search(raw))           # свои %1 — вставки формата, нумерацию не трогаем
        parts: List[str] = []
        n = [0]

        def piece(q: str, r: str) -> str:
            if q != "`":
                return js_unescape(r)
            if own:
                return js_unescape(_TPL_EXPR.sub("", r))

            def hole(_m: "re.Match") -> str:
                n[0] += 1
                return f"%{n[0]}"
            return js_unescape(_TPL_EXPR.sub(hole, r))

        parts.append(piece(quote, raw))
        chain_start, chain_end = start, end
        while k + 1 < len(toks):
            s2, e2, q2, r2 = toks[k + 1]
            gap = code[chain_end:s2]
            if _PLUS_ONLY.fullmatch(gap):
                parts.append(piece(q2, r2))
            else:
                m = _BETWEEN.fullmatch(gap)
                if m is None or own or _PLACEHOLDER.search(r2) or not _balanced(m.group(1)):
                    break
                n[0] += 1
                parts.append(f"%{n[0]}")
                parts.append(piece(q2, r2))
            chain_end = e2
            k += 1
        text = "".join(parts)
        if chain_start == start and chain_end == end and _lookup(code, start, end):
            k += 1
            continue
        if not own:
            if _DYN_BEFORE.search(code[max(0, chain_start - 40):chain_start]):
                # нумерация вставок — по порядку в строке: вставка спереди — первая
                text = "%1" + _PLACEHOLDER.sub(lambda m: f"%{int(m.group(0)[1:]) + 1}", text)
                n[0] += 1
            if _DYN_AFTER.match(code[chain_end:chain_end + 40]):
                n[0] += 1
                text += f"%{n[0]}"
        out.append(text)
        k += 1
    return out


def template_ok(text: str) -> bool:
    """Шаблон годится, если в нём, кроме вставок, есть настоящие слова (иначе он совпадёт со всем)."""
    static = _PLACEHOLDER.sub("", _ESCAPES.sub(" ", text))
    return len(re.findall(r"[^\W\d_]", static)) >= 4 and len(_PLACEHOLDER.findall(text)) <= 6


# ---------- теги заметок и комментариев ----------

_TAG_VALUE = re.compile(r"<([^<>:\n]{1,40}):\s*([^<>\n]{2,400})>")
_TAG_BODY = re.compile(r"<([^<>/:\n]{1,40})>[ \t]*\r?\n([\s\S]{2,1500}?)\r?\n[ \t]*</\1>")


def tag_texts(note: str) -> Iterator[str]:
    """Значения тегов плагинов: ``<Label: Старый сундук>``, ``<Help Description>…</Help Description>``."""
    if not isinstance(note, str) or "<" not in note:
        return
    for m in _TAG_VALUE.finditer(note):
        tag, value = m.group(1), m.group(2).strip()
        if natural(value, single=bool(plugin_text._TEXT_KEY.search(tag))
                   and not plugin_text._NOT_TEXT_KEY.search(tag)):
            yield value
    for m in _TAG_BODY.finditer(note):
        body = "\n".join(ln.rstrip() for ln in m.group(2).splitlines()).strip()
        if natural(body, single=False):
            yield body


# ---------- сбор ----------

class _Bag:
    def __init__(self, known: Set[str], assets: Set[str]):
        self.known = known
        self.assets = assets
        self.items: Dict[str, str] = {}          # текст -> происхождение
        self.per_origin: Counter = Counter()

    def add(self, text: Any, origin: str, single: bool = True, checked: bool = False) -> None:
        if not isinstance(text, str):
            return
        v = text.strip()
        if len(v) > 2 and v[0] == '"' and v[-1] == '"':
            try:                                 # «заметка» MZ — строка JSON внутри строки
                inner = json.loads(v)
            except ValueError:
                inner = None
            if isinstance(inner, str):
                v = inner.strip()
        if not v or v in self.known or v in self.items or text in self.known:
            return
        group = origin.split(":", 1)[0]
        if self.per_origin[group] >= MAX_PER_ORIGIN:
            return
        if not checked and not natural(v, single):
            return
        if v.lower() in self.assets:
            return                               # имя картинки или звука — ссылка на файл
        if _PLACEHOLDER.search(v) and not template_ok(v):
            return
        self.items[v] = origin
        self.per_origin[group] += 1


def _asset_names(base: Path) -> Set[str]:
    names: Set[str] = set()
    for sub in ("img", "audio", "movies", "fonts", "effects"):
        d = base / sub
        if not d.is_dir():
            continue
        try:
            for p in d.rglob("*"):
                names.add(p.stem.lower())
                names.add(p.name.lower())
        except OSError:
            continue
    return names


def _load(f: Path) -> Any:
    try:
        return json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _event_lists(ddir: Path) -> Iterator[Tuple[str, List[Any], Any]]:
    """(имя файла, список команд, объект с заметкой) по всем событиям игры."""
    for f in sorted(ddir.glob("Map*.json")):
        if not re.fullmatch(r"Map\d+\.json", f.name):
            continue
        data = _load(f)
        if not isinstance(data, dict):
            continue
        yield f.name, [], data
        for ev in data.get("events") or []:
            if isinstance(ev, dict):
                yield f.name, [], ev
                for page in ev.get("pages") or []:
                    if isinstance(page, dict):
                        yield f.name, page.get("list") or [], None
    for ev in _load(ddir / "CommonEvents.json") or []:
        if isinstance(ev, dict):
            yield "CommonEvents.json", ev.get("list") or [], None
    for tr in _load(ddir / "Troops.json") or []:
        if isinstance(tr, dict):
            for page in tr.get("pages") or []:
                if isinstance(page, dict):
                    yield "Troops.json", page.get("list") or [], None


def _from_events(cmds: List[Any], fname: str, bag: _Bag) -> None:
    i = 0
    while i < len(cmds):
        cmd = cmds[i] if isinstance(cmds[i], dict) else {}
        code, params = cmd.get("code", 0), cmd.get("parameters") or []
        if code in (355, 108) and params and isinstance(params[0], str):
            cont = 655 if code == 355 else 408
            lines = [params[0]]
            j = i + 1
            while j < len(cmds) and isinstance(cmds[j], dict) and cmds[j].get("code") == cont:
                p = cmds[j].get("parameters") or [""]
                lines.append(str(p[0]) if p else "")
                j += 1
            block = "\n".join(lines)
            if code == 355:
                for s in js_strings(block):
                    bag.add(s, f"script:{fname}")
            else:
                for s in tag_texts(block):
                    bag.add(s, f"comment:{fname}", checked=True)
            i = j
            continue
        if code == 122 and len(params) > 4 and params[3] == 4 and isinstance(params[4], str):
            for s in js_strings(params[4]):
                bag.add(s, f"variable:{fname}")
        elif code == 111 and len(params) > 1 and params[0] == 12 and isinstance(params[1], str):
            pass                                  # условие-скрипт: строки в нём сравнивают, а не показывают
        elif code == 356 and params and isinstance(params[0], str):
            _plugin_command(params[0], fname, bag)
        elif code == 357 and len(params) > 3 and isinstance(params[3], dict):
            for p, leaf in plugin_text.walk(params[3], []):
                if not plugin_text.is_text(plugin_text.key_name(p), leaf):
                    bag.add(leaf, f"plugin-arg:{fname}", single=False)
        i += 1


_QUOTED = re.compile(r"""(["'])((?:\\.|(?!\1).){2,400})\1""")


def _plugin_command(line: str, fname: str, bag: _Bag) -> None:
    """Команда плагина MV — «Имя аргументы…»: текст в кавычках или хвост-фраза после имени команды."""
    for m in _QUOTED.finditer(line):
        bag.add(js_unescape(m.group(2)), f"plugin-command:{fname}", single=False)
    parts = line.strip().split(None, 1)
    if len(parts) == 2 and not _QUOTED.search(line):
        tail = parts[1].strip()
        if len(tail.split()) >= 3:
            bag.add(tail, f"plugin-command:{fname}", single=False)
            rest = tail.split(None, 1)             # «Quest Add Найти кота» — подкоманда и текст
            if len(rest) == 2 and len(rest[1].split()) >= 3:
                bag.add(rest[1], f"plugin-command:{fname}", single=False)


def _walk_json(value: Any, key: str, bag: _Bag, origin: str) -> None:
    if isinstance(value, str):
        v = value.strip()
        if v[:1] in "[{" and len(v) > 2:
            try:
                parsed = json.loads(v)
            except ValueError:
                parsed = None
            if isinstance(parsed, (dict, list)):
                _walk_json(parsed, key, bag, origin)
                return
        texty = bool(key and plugin_text._TEXT_KEY.search(key) and not plugin_text._NOT_TEXT_KEY.search(key))
        if "<" in v and ">" in v and "\n" in v:
            for s in tag_texts(v):
                bag.add(s, origin, checked=True)
        bag.add(v, origin, single=texty)
    elif isinstance(value, dict):
        for k, v in value.items():
            _walk_json(v, str(k), bag, origin)
    elif isinstance(value, list):
        for v in value:
            _walk_json(v, key, bag, origin)


def _editor_labels(base: Path, name: str) -> dict:
    root = base / "js" / "plugins"
    f = root / (name + ".js")
    try:
        if f.resolve().parent != root.resolve() or not f.is_file():
            return {}
        with f.open(encoding="utf-8-sig", errors="replace") as file:
            return plugin_text.editor_labels(file.read(1_000_000))
    except (OSError, ValueError):
        return {}


def collect(game_root: Path, known: Iterable[str], work_dir: Optional[Path] = None) -> List[Entry]:
    """Записи словаря показа: всё, что игра может показать помимо уже извлечённого (``known``)."""
    from . import mv_mz
    game_root = Path(game_root)
    base = base_dir(game_root)
    ddir = mv_mz.data_dir(game_root)
    bag = _Bag(set(known) | {k.strip() for k in known}, _asset_names(base))

    # 1. найденное во время игры — самое ценное: это точно было на экране
    for s in live_texts(game_root, work_dir):
        if (looks_spoken(s) and len(s) <= MAX_TEXT * 3 and not _MEDIA_EXT.search(s.strip())
                and not re.match(r"\s*(?:[A-Za-z]:[\\/]|\.{0,2}[\\/]\w)", s) and not plugin_text.looks_technical(s)):
            bag.add(s, "live", checked=True)

    if ddir.is_dir():
        # 2. события: скрипты, команды плагинов, теги в комментариях и заметках
        for fname, cmds, noted in _event_lists(ddir):
            if noted is not None:
                for s in tag_texts(noted.get("note") or ""):
                    bag.add(s, f"note:{fname}", checked=True)
            if cmds:
                _from_events(cmds, fname, bag)
        # 3. заметки базы данных и названия карт (их показывают плагины сохранений и перемещений)
        for name in _NOTE_TABLES:
            for row in _load(ddir / f"{name}.json") or []:
                if isinstance(row, dict):
                    for s in tag_texts(row.get("note") or ""):
                        bag.add(s, f"note:{name}.json", checked=True)
        for row in _load(ddir / "MapInfos.json") or []:
            if isinstance(row, dict):
                bag.add(row.get("name"), "mapinfo:MapInfos.json")
        # 4. собственные таблицы игры (квесты, дневники, подсказки плагинов)
        for f in sorted(ddir.glob("*.json")):
            if _STANDARD.match(f.stem):
                continue
            try:
                if f.stat().st_size > 30_000_000:
                    continue
            except OSError:
                continue
            _walk_json(_load(f), "", bag, f"table:{f.name}")

    # 5. параметры плагинов, не прошедшие по имени параметра, и строки кода самих плагинов
    pj = base / "js" / "plugins.js"
    enabled: List[str] = []
    if pj.is_file():
        try:
            plugins = layout.plugin_list(pj.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            plugins = []
        for plug in plugins:
            if not isinstance(plug, dict) or not plug.get("status") or plug.get("name") == mv_mz.RUNTIME_PLUGIN:
                continue
            name = str(plug.get("name"))
            enabled.append(name)
            declarations = None
            for p, leaf in plugin_text.walk(plug.get("parameters") or {}, []):
                key = plugin_text.key_name(p)
                if plugin_text.identifier_key(key) or plugin_text.is_text(key, leaf):
                    continue
                single = False
                if not re.search(r"\s", leaf.strip()) and natural(leaf):
                    if declarations is None:
                        declarations = _editor_labels(base, name)
                    single = plugin_text.declared_label(declarations, p)
                bag.add(leaf, f"plugin-param:{name}", single=single)
    for name in enabled:
        f = base / "js" / "plugins" / f"{name}.js"
        _from_js_file(f, bag, f"plugin-code:{name}")
    js_dir = base / "js"
    if js_dir.is_dir():
        for f in sorted(js_dir.glob("*.js")):
            if not _CORE_JS.match(f.name):
                _from_js_file(f, bag, f"code:{f.name}")

    out: List[Entry] = []
    for text, origin in bag.items.items():
        key = KEY_PREFIX + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
        long = len(text) > 60 and " " in text
        out.append(Entry(id=mv_mz._eid(key), source=text, kind=TextKind.NARRATION if long else TextKind.UI,
                         scene="live" if origin == "live" else None, target_key=key,
                         notes={"display_only": True, "origin": origin, "fits_at_runtime": True}))
    return out


def _from_js_file(f: Path, bag: _Bag, origin: str) -> None:
    try:
        if not f.is_file() or f.stat().st_size > 8_000_000:
            return
        code = f.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return
    for s in js_strings(code):
        bag.add(s, origin)


# ---------- словарь для игры ----------

def _is_message_key(key: str) -> bool:
    return key.endswith("|msg") or "|scroll" in key


def build(project) -> Dict[str, Any]:
    """Содержимое ``Russificator_dict.json``: точные пары и шаблоны со вставками.

    Кроме записей словаря показа сюда идут и короткие надписи, переписанные в файлах (имена,
    предметы, термины, выборы): тот же текст встречается в коде плагинов и в старых сохранениях
    (имя героя в сохранении — прежнее, английское)."""
    from . import mv_mz
    safe = bool((getattr(project, "meta", None) or {}).get("safe_mode"))
    votes: Dict[str, Counter] = {}
    display: Set[str] = set()
    for e in project.entries:
        if not e.translation or e.status not in (EntryStatus.TRANSLATED, EntryStatus.APPROVED):
            continue
        src, tr = e.source.strip(), e.translation.strip()
        if not src or not tr or src == tr:
            continue
        # ссылка (и всё, кроме реплик, в безопасном режиме) в файлы не вписана — показывает её только словарь
        shown = bool((e.notes or {}).get("display_only")) or (
            not e.target_key.startswith(KEY_PREFIX) and not mv_mz.written_to_files(e, safe))
        if not shown and (_is_message_key(e.target_key) or len(src) > 300 or _PLACEHOLDER.search(src)):
            continue
        votes.setdefault(src, Counter())[tr] += 3 if shown else 1
        if shown:
            display.add(src)
    exact: Dict[str, str] = {}
    templates: List[List[str]] = []
    for src, c in votes.items():
        tr = c.most_common(1)[0][0]
        holes = _PLACEHOLDER.findall(src)
        if holes and src in display:
            if sorted(set(holes)) == sorted(set(_PLACEHOLDER.findall(tr))) and template_ok(src):
                templates.append([src, tr])
            continue                              # вставка потерялась в переводе — шаблон не собрать
        exact[src] = tr
    templates.sort(key=lambda t: -len(_PLACEHOLDER.sub("", t[0])))    # сначала самые конкретные
    return {"version": 1, "d": exact, "t": templates[:4000]}


def write(game_root: Path, project) -> int:
    """Записать словарь показа и пустой журнал пропусков. Возвращает число пар словаря."""
    data = build(project)
    pdir = plugins_dir(game_root)
    if not pdir.is_dir():
        return 0
    project.backup.write_text(pdir / DICT_FILE, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    project.backup.write_text(pdir / MISSED_FILE, json.dumps({"version": 1, "strings": []}))
    return len(data["d"]) + len(data["t"])


# ---------- найденное во время игры ----------

def _read_missed(path: Path) -> List[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    items = data.get("strings", []) if isinstance(data, dict) else data if isinstance(data, list) else []
    return [s for s in items if isinstance(s, str)]


def harvest(game_root: Path, work_dir: Path) -> int:
    """Перед откатом: строки из журнала плагина — в проект (откат удалит журнал вместе с русификацией)."""
    store = Path(work_dir) / LIVE_FILE
    have = _read_missed(store) if store.is_file() else []
    seen, before = set(have), len(have)
    for s in _read_missed(plugins_dir(Path(game_root)) / MISSED_FILE):
        if s not in seen:
            seen.add(s)
            have.append(s)
    added = len(have) - before
    if added:
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(have, ensure_ascii=False, indent=0), encoding="utf-8")
    return added


def seed(work_dir: Path, texts: List[str]) -> None:
    """Русификация из архива: надписи словаря автора (и замеченные им в игре) — в папку проекта, как
    найденные в игре: извлечение выдаст их записями, и перевод из архива к ним подойдёт."""
    texts = [t for t in dict.fromkeys(texts) if t]
    if texts:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
        (Path(work_dir) / LIVE_FILE).write_text(json.dumps(texts, ensure_ascii=False, indent=0), encoding="utf-8")


def live_texts(game_root: Path, work_dir: Optional[Path]) -> List[str]:
    texts: List[str] = []
    if work_dir is not None and (Path(work_dir) / LIVE_FILE).is_file():
        texts += _read_missed(Path(work_dir) / LIVE_FILE)
    texts += _read_missed(plugins_dir(Path(game_root)) / MISSED_FILE)
    return list(dict.fromkeys(texts))
