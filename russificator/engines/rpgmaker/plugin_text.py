"""Текст в параметрах плагинов RPG Maker MV/MZ и в аргументах их команд.

Плагины (меню, окна, подсказки, квесты) держат надписи в параметрах
``js/plugins.js`` и в аргументах команд плагинов (MZ, код 357), часто —
JSON внутри строки (структуры и списки MZ). Переводятся только значения
параметров с «текстовыми» именами (Text, Name, Help, Command, Message…) и
только если значение похоже на текст: имена файлов, переключатели, формулы,
код, цвета и числа не трогаются — иначе сломается логика плагина.

Путь к значению — список ключей (``{json}`` — слой JSON внутри строки,
``[3]`` — элемент списка), при записи структура собирается обратно в том же
компактном виде, в каком её пишет редактор.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator, List, Tuple

from ...translation.filters import looks_technical, looks_translatable

_TEXT_KEY = re.compile(r"text|name|label|title|message|msg|help|desc|command|cmd|vocab|term|caption|header|"
                       r"format|word|string|display|prompt|tip|hint|button|option|question|answer|choice|"
                       r"quest|objective|tutorial|popup|info|menu|window|tooltip|subtitle|dialog|line|content|"
                       r"notif|victory|defeat|escape|confirm|cancel|yes|no\b|"
                       # японские плагины называют параметры по-японски
                       r"テキスト|文字列|文章|名前|名称|表示名|用語|メッセージ|説明|ヘルプ|コマンド|タイトル|"
                       r"ラベル|見出し|項目名|ボタン名|選択肢|ヒント|台詞|セリフ", re.I)
_NOT_TEXT_KEY = re.compile(r"file|image|img|picture|\bpic|icon|face|sound|\bse\b|bgm|bgs|\bme\b|audio|volume|"
                           r"pitch|\bpan\b|font|switch|variable|\bvar\b|\bid\b|\bkey|symbol|eval|code|script|"
                           r"formula|condition|colou?r|opacity|^x$|^y$|width|height|size|rect|anchor|plugin|tag|"
                           r"url|path|folder|\bdir|speed|rate|count|\bmax|\bmin|offset|padding|margin|align|"
                           r"index|frame|animation|sprite|json|regex|pattern|mode|type|style|position|layer|scale|"
                           r"skin|note\s*tag|notetag|element|state|class|troop|weapon|armor|armour|actor|enemy|"
                           r"map|region|terrain|tile|event|common|param|"
                           r"ファイル|画像|ピクチャ|アイコン|顔|効果音|音声|フォント|スイッチ|変数|番号|座標|"
                           r"幅|高さ|サイズ|色|透明|コード|スクリプト|条件|速度|位置|揃え|フレーム|アニメ", re.I)
#: ключи-настройки: порядок/ключевые слова команд, флаги «Show …», «Enable …», «Use …»
_SETTING_KEY = re.compile(r"order|keyword|setting|config|^\s*(?:show|hide|enable|disable|use|allow|is|has|auto)\b", re.I)
#: значение-флаг или выбор из списка: так плагин и сравнивает (== "yes"), перевод его сломает
_FLAG_VALUES = {"yes", "no", "on", "off", "true", "false", "enable", "enabled", "disable", "disabled",
                "left", "right", "center", "centre", "top", "bottom", "middle", "none", "auto", "default",
                "show", "hide", "normal", "always", "never", "horizontal", "vertical", "all"}
#: ключ — явно надпись: тогда и «Yes»/«No» — текст кнопки
_STRONG_TEXT_KEY = re.compile(r"(?:text|name|label|vocab|caption|title|message|msg|string|word|term|command|cmd)\s*\d*\s*$",
                              re.I)
#: настройка «надпись: команда, надпись: команда» (порядок меню): правая часть — идентификатор
_CONFIG_PAIRS = re.compile(r"^\s*[^:,]+:\s*[A-Za-z_$][\w=.$-]*(?:\s*,\s*[^:,]+:\s*[A-Za-z_$][\w=.$-]*)+\s*$")
#: значение — код, а не надпись. Слова «return», «let», «var» есть и в обычной речи («return to the
#: office», «let me in»), поэтому считаются кодом только вместе с его синтаксисом
_CODE_VALUE = re.compile(r"[{}]|(?m:^[^\n]*(?:=|\w\()[^\n]*;[ \t]*(?://[^\n]*)?$)|=>|"
                         r"\bfunction\b\s*[\w$]*\s*\(|\bthis\.|\$game|\$data|"
                         r"\b(?:var|let|const)\s+[A-Za-z_$][\w$]*\s*(?:=|;|$)|\breturn\b[^.!?\n]*;|\breturn\s*$|"
                         r"Math\.|\|\||&&|===?|!==?|[\w$\])]\.[A-Za-z_$][\w$]*\(.*\)\s*$|^\s*[\w$]+\(.*\)\s*$")


#: плагины VisuStella (MZ) дописывают к имени параметра его тип: «text:json», «HelpDesc:str», «id:num»
_TYPE_SUFFIX = re.compile(r"\s*:\s*(str|json|num|eval|func|struct|arraystr|arrayjson|arraynum|arrayeval|arrayfunc|"
                          r"arraystruct)\s*$", re.I)
_TEXT_TYPES = {"str", "json", "arraystr", "arrayjson"}
#: управляющие коды текста RPG Maker и плагинов: \C[2], \FS[16], \FontChange<Komika>, \{, \!
_ESCAPE = re.compile(r"\\[A-Za-z]+(?:\[[^\]\n]*\]|<[^>\n]*>)?|\\[^A-Za-z\s]")


_IDENTIFIER = re.compile(r"(?:Id|ID|Key|Symbol|_(?i:id|key|symbol))\d*$")
_SECTION = re.compile(r"(?m)^[ \t]*/\*(?:~struct~([^:\s]+))?:[ \t]*\r?$")
_DIRECTIVE = re.compile(r"(?m)^[ \t]*\*[ \t]*@(\w+)[ \t]*(.*)$")
_STRUCT = re.compile(r"struct<([^<>\s]+)>(\[\])?")


def identifier_key(key: str) -> bool:
    """Word boundaries alone miss suffixes in camelCase and snake_case keys."""
    return bool(_IDENTIFIER.search(_TYPE_SUFFIX.sub("", key or "").strip()))


def editor_labels(code: str) -> dict:
    """Resolve RPG Maker editor declarations without executing plugin code.

    A dictionary of player-visible vocabulary is not a license to translate
    every string parameter. Retain struct references and explicit labels only.
    """
    declarations = {}
    for header in _SECTION.finditer(code):
        stop = code.find("*/", header.end())
        if stop < 0:
            break
        scope = header[1] or ""
        fields = []
        current = None
        for directive in _DIRECTIVE.finditer(code, header.end(), stop):
            name, value = directive[1], directive[2].strip()
            if name == "param":
                current = {"name": value}
                fields.append(current)
            elif name in ("command", "arg", "help"):
                current = None
            elif current is not None and name in ("parent", "desc", "type"):
                current[name] = value
        for spec in fields:
            key = spec["name"]
            typ = spec.get("type", "")
            struct = _STRUCT.fullmatch(typ)
            target = None
            if struct:
                target = (struct[1], bool(struct[2]))
            elif (typ in ("", "string", "text") and (typ or key.endswith(":str"))
                  and (re.fullmatch(r"vocabulary|labels|terms|messages|vocab", spec.get("parent", ""), re.I)
                       or re.match(r"(?:vocabulary|(?:label|text) (?:displayed|shown))\b", spec.get("desc", ""), re.I))):
                target = True
            # Conflicting declarations cannot establish a type.
            if declarations.setdefault((scope, key), target) != target:
                declarations[scope, key] = None
    return declarations


def declared_label(declarations: dict, path: List[str]) -> bool:
    """Follow the exact parameter path, including arrays of JSON-encoded structs."""
    parts = [v for v in path if v != "{json}"]
    scope, i = "", 0
    while i < len(parts):
        key = parts[i]
        target = declarations.get((scope, key))
        i += 1
        if target is True:
            return (i == len(parts) and not identifier_key(key)
                    and not _NOT_TEXT_KEY.search(_TYPE_SUFFIX.sub("", key))
                    and not _SETTING_KEY.search(key)
                    and (not _TYPE_SUFFIX.search(key) or key.endswith(":str")))
        if not target:
            return False
        scope, array = target
        if array:
            if i == len(parts) or not re.fullmatch(r"\[\d+\]", parts[i]):
                return False
            i += 1
    return False


def is_text(key: str, value: str) -> bool:
    """Похоже ли значение параметра с именем ``key`` на надпись для игрока."""
    v = value.strip()
    if not v or len(v) > 1000 or v.lower() in ("true", "false", "null", "none", "auto"):
        return False
    typed = _TYPE_SUFFIX.search(key or "")
    if typed:
        if typed.group(1).lower() not in _TEXT_TYPES:
            return False              # число, формула или код — тип назван самим плагином
        key = key[:typed.start()]     # имя без типа: «json» в «text:json» — не признак служебного поля
    if (not key or identifier_key(key) or not _TEXT_KEY.search(key)
            or _NOT_TEXT_KEY.search(key) or _SETTING_KEY.search(key)):
        return False
    if v.lower() in _FLAG_VALUES and not _STRONG_TEXT_KEY.search(key):
        return False                  # «Show Gold Window» = «no»: плагин сравнивает == "yes"
    if _CONFIG_PAIRS.match(v):
        return False                  # «Quit: toTitle, Save: save» — порядок меню, а не надпись
    if _CODE_VALUE.search(v):
        return False
    # коды оформления («\FontChange<Komika>\FS[16]Anju») — не текст: судим по тому, что увидит игрок
    bare = _ESCAPE.sub(" ", v).strip() if "\\" in v else v
    if not bare or looks_technical(bare) or re.fullmatch(r"[\d\s.,%+\-*/#()]+", bare):
        return False
    return looks_translatable(bare)


def walk(value: Any, path: List[str]) -> Iterator[Tuple[List[str], str]]:
    """Все строковые листья значения (с раскрытием JSON внутри строк)."""
    if isinstance(value, str):
        v = value.strip()
        if v[:1] in "[{":
            try:
                parsed = json.loads(v)
            except ValueError:
                parsed = None
            if isinstance(parsed, (dict, list)):
                yield from walk(parsed, path + ["{json}"])
                return
        elif len(v) > 2 and v[0] == '"' and v[-1] == '"' and value == v:
            # параметр MZ вида «заметка» (многострочный текст) — строка JSON внутри строки: "\"Привет\\nмир\""
            try:
                parsed = json.loads(v)
            except ValueError:
                parsed = None
            if isinstance(parsed, str) and parsed.strip():
                yield from walk(parsed, path + ["{json}"])
                return
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from walk(v, path + [str(k)])
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from walk(v, path + [f"[{i}]"])


def key_name(path: List[str]) -> str:
    """Имя параметра для эвристики — последний настоящий ключ пути."""
    for part in reversed(path):
        if part != "{json}" and not (part.startswith("[") and part.endswith("]")):
            return part
    return ""


def texts(value: Any, path: List[str]) -> Iterator[Tuple[List[str], str]]:
    for p, leaf in walk(value, path):
        if is_text(key_name(p), leaf):
            yield p, leaf


def set_at(value: Any, path: List[str], new: str) -> Any:
    """Вернуть значение с заменой листа по пути (JSON внутри строк пересобирается)."""
    if not path:
        return new
    head, rest = path[0], path[1:]
    if head == "{json}":
        parsed = json.loads(value)
        return json.dumps(set_at(parsed, rest, new), ensure_ascii=False, separators=(",", ":"))
    if head.startswith("[") and head.endswith("]") and isinstance(value, list):
        i = int(head[1:-1])
        value[i] = set_at(value[i], rest, new)
        return value
    value[head] = set_at(value[head], rest, new)
    return value


def path_key(path: List[str]) -> str:
    return json.dumps(path, ensure_ascii=False)
