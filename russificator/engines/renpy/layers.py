"""Ren'Py: текст из готового перевода игры (``game/tl/<язык>``), когда сценарий написан не по-английски.

Fatal Twelve (issue #16): сценарий — японский, английский лежит в ``game/tl/english``. Русификатор брал
текст только из сценария и переводил японский, хотя рядом готовый английский — его переводит любой
способ (машинный переводчик понимает только английский), и качество с него выше.

Как связаны слои. Каждая реплика сценария в ``.rpyc`` обёрнута в блок ``translate None <id>``, а перевод
той же реплики лежит в ``tl/<язык>`` под тем же ``<id>``: ``translate english start_1a2b3c4d:``. Строки
интерфейса переводятся блоком ``translate english strings:`` — парами ``old``/``new``.

Слой выбирается сам: язык сценария не английский, а в ``tl/`` есть английский перевод, покрывающий
хотя бы половину реплик. Тогда записи получают английский текст как оригинал, а исходная строка
сценария хранится в ``notes["orig"]``: словарь игры знает обе — перевод встанет, на каком бы языке
(японском или английском) ни была запущена игра.

Официальный русский перевод. Katawa Shoujo: Re-Engineered несёт полный русский перевод в ``tl/ru`` (32 тысячи
реплик), а программа переводила все строки машиной заново. Теперь готовые русские строки встают в проект
сразу (подтверждёнными), а программа переводит только то, чего в официальном переводе нет.

Исходник ``tl/<язык>/*.rpy``, который пишет сам Ren'Py, держит оригинал реплики в комментарии над переводом
(``# e "Hello."``) — по нему пары «оригинал → перевод» находятся и без скомпилированных ``.rpyc``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import rpy_parse, rpyc

log = logging.getLogger("russificator.renpy")

#: доля реплик сценария, переведённых в слое, начиная с которой слой берётся как оригинал
MIN_COVERAGE = 0.5

_TL_HEAD_RE = re.compile(r"^translate\s+(\w+)\s+(\w+)\s*:\s*$")
#: так называют папку русского перевода: tl/russian, tl/ru, tl/ru_RU, tl/rus, tl/русский
_RU_NAMES = ("ru", "rus", "russian", "русский", "russkiy")


def is_russian(language: str) -> bool:
    low = (language or "").lower()
    return low in _RU_NAMES or low.startswith(("russian", "ru_", "ru-"))
_OLD_NEW_RE = re.compile(rf"^(old|new)\s+(?P<str>{rpy_parse._STRING})\s*$")


# Block id + offset -> source file and line. The offset is needed for
# translate blocks containing more than one Say node.
Positions = Dict[Tuple[str, int], Tuple[str, int]]
_HEADER = re.compile(r"^#\s+(?:game[/\\])?(.+?\.rpy):([1-9]\d*)\s*$")


@dataclass
class Layer:
    """Перевод игры на один язык: реплики по идентификатору блока и строки интерфейса."""
    language: str
    lines: Dict[str, List[str]] = field(default_factory=dict)   # id блока -> реплики по порядку
    strings: Dict[str, str] = field(default_factory=dict)       # old -> new
    pairs: Dict[str, str] = field(default_factory=dict)         # оригинал из комментария .rpy -> реплика

    # Original lines written by Ren'Py in translation comments, indexed by block.
    originals: Dict[str, List[str]] = field(default_factory=dict)
    positions: Positions = field(default_factory=dict)

    def texts(self) -> List[str]:
        out = [t for v in self.lines.values() for t in v]
        return out + list(self.strings.values())


def layer_mapping(main_blocks: Dict[str, List[str]], layer: Layer) -> Dict[str, str]:
    """Only context-independent pairs can be applied by source text alone."""
    return _index_layer(main_blocks, layer).mapping


def translate_blocks(stmts, language: Optional[str] = None, *, scene: str = "",
                     positions: Optional[Positions] = None) -> Dict[str, List[str]]:
    """Both classic Translate blocks and compact TranslateSay statements."""
    out: Dict[str, List[str]] = {}
    for node in rpyc.iter_nodes(stmts):
        kind = rpyc._cls(node)
        if not kind.endswith(("ast.Translate", "ast.TranslateSay")):
            continue
        if getattr(node, "language", None) != language:
            continue
        ident = getattr(node, "identifier", None)
        if not isinstance(ident, str) or not ident:
            continue
        block = [node] if kind.endswith("ast.TranslateSay") else getattr(node, "block", None)
        texts = []
        for say in block or ():
            if not rpyc._cls(say).endswith(("ast.Say", "ast.TranslateSay")):
                continue
            text = getattr(say, "what", None)
            if not isinstance(text, str) or not text.strip():
                continue
            line = getattr(say, "linenumber", None)
            if positions is not None and scene and isinstance(line, int) and line > 0:
                positions[ident, len(texts)] = (scene, line)
            texts.append(text)
        if texts:
            out[ident] = texts
    return out


def script_blocks(data, stmts, found, scene, positions):
    """The primary AST is authoritative. Slot 2 may contain generated ids.

    Match the same statement in both ASTs before using an id. Do not
    re-extract visible strings, or let a damaged extra slot lose the script.
    """
    out = translate_blocks(stmts, scene=scene, positions=positions)
    spoken = {(t.line, t.text) for t in found if t.kind in ("dialogue", "narration")}
    if not spoken or len(spoken) <= sum(len(v) for v in out.values()) or not data.startswith(rpyc.RPYC2_HEADER):
        return out
    extra = {}
    try:
        transformed = rpyc.load_rpyc(data, transformed_only=True)
        identifiers = translate_blocks(transformed, scene=scene, positions=extra)
    except Exception as exc:  # noqa: BLE001 — the regular AST has already loaded
        log.info("Ren'Py: не удалось прочитать идентификаторы из второго блока %s: %s", scene, exc)
        return out
    for ident, texts in identifiers.items():
        if ident in out:
            continue
        if all((extra.get((ident, i), (None, None))[1], text) in spoken for i, text in enumerate(texts)):
            out[ident] = texts
            for i in range(len(texts)):
                positions[ident, i] = extra[ident, i]
    return out


def translate_strings(stmts, language: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for node in rpyc.iter_nodes(stmts):
        if rpyc._cls(node).endswith("ast.TranslateString") and getattr(node, "language", None) == language:
            old, new = getattr(node, "old", None), getattr(node, "new", None)
            if isinstance(old, str) and isinstance(new, str) and old.strip() and new.strip():
                out[old] = new
    return out


def parse_rpy(source: str, layer: Layer) -> None:
    """Исходник ``tl/<язык>/*.rpy``: блоки реплик и пары old/new."""
    ident: Optional[str] = None
    body: List[str] = []
    comments: List[str] = []
    current = pending = None
    old: Optional[str] = None

    def said(lines: List[str]) -> List[str]:
        found, _ = rpy_parse.extract_texts("\n".join(lines), "tl")
        return [t.text for t in found if t.kind in ("dialogue", "narration")]

    def flush() -> None:
        if ident and body:
            texts = said(body)
            if texts:
                layer.lines[ident] = texts
                if comments:
                    orig = said(comments)
                    if len(orig) == len(texts):
                        layer.originals[ident] = orig
                        # A single header cannot locate additional statements.
                        if current and len(texts) == 1:
                            layer.positions[ident, 0] = current
                        for a, b in zip(orig, texts):
                            layer.pairs.setdefault(a, b)

    for raw in source.removeprefix("\ufeff").splitlines():
        stripped = raw.strip()
        match = _HEADER.match(raw)
        if match:
            pending = (match[1].replace("\\", "/"), int(match[2]))
            continue
        if ident is not None and stripped.startswith("#") and raw[:1] in (" ", "\t"):
            comments.append(stripped[1:].strip())      # «# e "Hello."» — оригинал реплики блока
            continue
        if not stripped or stripped.startswith("#"):
            continue
        m = _TL_HEAD_RE.match(raw)
        if m:
            flush()
            current, pending = pending, None
            ident, body, comments, old = (m.group(2) if m.group(2) != "strings" else None), [], [], None
            continue
        if raw[:1] not in (" ", "\t"):
            flush()
            current = pending = None
            ident, body, comments = None, [], []
            continue
        if ident is not None:
            body.append(stripped)
            continue
        om = _OLD_NEW_RE.match(stripped)
        if om:
            value = rpy_parse.renpy_string(om.group("str"))
            if om.group(1) == "old":
                old = value
            elif old is not None and value.strip():
                layer.strings[old] = value
                old = None
    flush()


Loader = Callable[[], Optional[bytes]]


def tl_language(rel: str) -> Optional[str]:
    """«tl/english/script.rpyc» -> «english»."""
    parts = rel.replace("\\", "/").split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "tl" and parts[1] != "None" else None


def read_layers(files: Iterable[Tuple[str, Loader]],
                want: Optional[Callable[[str], bool]] = None) -> Dict[str, Layer]:
    """Слои из файлов ``tl/<язык>/…`` (путь от game/, загрузчик). Скомпилированный скрипт важнее исходника
    с тем же именем. ``want`` — какие языки читать (по умолчанию все, кроме русского)."""
    want = want or (lambda language: not is_russian(language))
    chosen: Dict[str, Tuple[str, Loader]] = {}
    for rel, loader in files:
        rel = rel.replace("\\", "/")
        if tl_language(rel) is None or not rel.endswith((".rpy", ".rpyc")):
            continue
        base = rel.rsplit(".", 1)[0]
        if base not in chosen or rel.endswith(".rpyc"):
            chosen[base] = (rel, loader)
    layers: Dict[str, Layer] = {}
    for base, (rel, loader) in sorted(chosen.items()):
        language = tl_language(rel) or ""
        if not want(language):
            continue
        layer = layers.setdefault(language, Layer(language))
        try:
            data = loader()
            if data is None:
                continue
            if rel.endswith(".rpyc"):
                stmts = rpyc.load_rpyc(data)
                layer.lines.update(translate_blocks(stmts, language))
                layer.strings.update(translate_strings(stmts, language))
            else:
                parse_rpy(data.decode("utf-8", "replace"), layer)
        except Exception as exc:  # noqa: BLE001 — один битый файл слоя не мешает остальным
            log.info("Слой перевода %s: файл %s не разобран: %s", language, rel, exc)
    return {k: v for k, v in layers.items() if v.lines or v.strings or v.pairs}


@dataclass
class Choice:
    language: str
    mapping: Dict[str, str]     # строка сценария -> строка слоя
    coverage: float
    located: Dict[Tuple[str, int, str], Tuple[str, str]] = field(default_factory=dict)
    strings: Dict[str, str] = field(default_factory=dict)

    def lookup(self, text, scene, line, spoken):
        if spoken:
            match = self.located.get((scene, line, text))
            if match:
                return match
        elif text in self.strings:
            return self.strings[text], None
        return self.mapping.get(text), None


def _index_layer(main_blocks, layer: Layer, positions: Optional[Positions] = None) -> Choice:
    """Use the compiled script address first, then an exact source comment.

    A translated script may be older than the game. Never resolve a collision
    by traversal order or by a file and line with different original text.
    """
    positions = positions or {}
    values, located = {}, {}
    for ident, targets in layer.lines.items():
        originals = main_blocks.get(ident) or layer.originals.get(ident)
        if not originals or len(originals) != len(targets):
            continue
        for i, (src, dst) in enumerate(zip(originals, targets)):
            values.setdefault(src, set()).add(dst)
            pos = positions.get((ident, i)) or layer.positions.get((ident, i))
            if pos:
                key = (*pos, src)
                pair = dst, ident
                located[key] = pair if located.get(key, pair) == pair else None
    for mapping in (layer.pairs, layer.strings):
        for src, dst in mapping.items():
            values.setdefault(src, set()).add(dst)
    plain = {k: next(iter(v)) for k, v in values.items() if len(v) == 1}
    return Choice(layer.language, plain, 0.0, {k: v for k, v in located.items() if v}, layer.strings)


def choose(main_lang: str, main_blocks: Dict[str, List[str]], dialogue: Iterable[str],
           layers: Dict[str, Layer], detect: Callable[[Iterable[str]], str],
           positions: Optional[Positions] = None, statements=None) -> Optional[Choice]:
    """Слой для перевода вместо сценария: сценарий не на английском, слой — английский и покрывает не меньше
    :data:`MIN_COVERAGE` реплик. None — переводить сценарий как есть."""
    if main_lang == "en" or not layers:
        return None
    dialogue = {t for t in dialogue if t.strip()}
    best: Optional[Choice] = None
    for name, layer in layers.items():
        sample = layer.texts()[:4000]
        if not sample or detect(sample) != "en":
            continue
        choice = _index_layer(main_blocks, layer, positions)
        sources = set(choice.mapping)
        sources.update(k[2] for k in choice.located if statements is None or k in statements)
        covered = len(dialogue & sources)
        coverage = covered / len(dialogue) if dialogue else 0.0
        if coverage >= MIN_COVERAGE and (best is None or coverage > best.coverage):
            choice.coverage = coverage
            best = choice
    return best


def official_russian(main_blocks: Dict[str, List[str]], layers: Dict[str, Layer],
                     positions: Optional[Positions] = None) -> Optional[Choice]:
    """Официальный русский перевод игры (слой ``tl/ru``, ``tl/russian``…): строка сценария -> русская строка.
    Берётся слой, который действительно русский (больше половины строк — кириллицей: заготовка перевода
    с английскими строками не годится) и даёт больше всего пар; строки, оставленные в слое непереведёнными
    (совпадают с оригиналом или пустые), не берутся."""
    from ...translation.markup import is_cyrillic
    best_size = 0
    best: Optional[Choice] = None
    for name, layer in layers.items():
        if not is_russian(name):
            continue
        sample = (layer.texts() or list(layer.pairs.values()))[:4000]
        if not sample or sum(1 for t in sample if is_cyrillic(t)) < 0.5 * len(sample):
            continue
        choice = _index_layer(main_blocks, layer, positions)
        choice.mapping = {a: b for a, b in choice.mapping.items() if b.strip() and b != a}
        choice.located = {k: v for k, v in choice.located.items() if v[0].strip() and v[0] != k[2]}
        size = len(set(choice.mapping) | {k[2] for k in choice.located})
        if size and (best is None or size > best_size):
            best, best_size = choice, size
    return best
