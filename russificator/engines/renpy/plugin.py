"""Плагин движка Ren'Py.

Извлечение — из того, что реально есть у выпущенной игры:
  * скомпилированные скрипты .rpyc (россыпью или внутри архивов .rpa) —
    основной источник, строки берутся ровно в том виде, в каком их видит
    движок;
  * исходники .rpy — только если .rpyc для них нет.

Внедрение — без правки файлов игры. Русификатор добавляет:
  * ``game/russificator_tl.json`` — словарь «оригинал → перевод»;
  * ``game/zz_russificator.rpy`` — подключает словарь через штатные хуки
    движка: ``config.say_menu_text_filter`` (реплики и меню) и
    ``config.replace_text`` (интерфейс, экраны, имена), а шрифты игры без
    кириллицы подменяет встроенным PT Sans через ``config.font_replacement_map``;
  * ``game/russificator/`` — сам шрифт.
Работает для Ren'Py 6.99–8.x, в том числе для игр без исходников. Откат —
удалить эти файлы (кнопка «Откатить»).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ... import paths
from ...core.plugin_api import Detection, EnginePlugin, ExportPlan
from ...core.universal import Entry, EntryStatus, ExtractionResult, TextKind, TranslationProject
from ...translation import markup
from ...translation.filters import looks_translatable
from ...translation.length import relative_limit
from . import common as _common
from . import detect as _detect
from . import layers as _layers
from . import rpy_parse, rpyc
from .archive import RpaArchive, open_archives

log = logging.getLogger("russificator.renpy")

KIND = {"dialogue": TextKind.DIALOGUE, "narration": TextKind.NARRATION, "choice": TextKind.CHOICE,
        "name": TextKind.CHARACTER_NAME, "ui": TextKind.UI, "code": TextKind.UI}
#: где ширина места ограничена: перевод сильно длиннее оригинала просим сократить. Лимит — от длины
#: самого оригинала (места под него в игре хватало): (во сколько раз, плюс знаков). Кнопки и подписи
#: не переносятся — им запас меньше; варианты выбора переносятся по строкам. То, что всё равно не
#: влезло, хук ужимает при показе до ширины оригинала.
LIMITS = {TextKind.UI: (1.25, 4), TextKind.CHARACTER_NAME: (1.3, 4), TextKind.CHOICE: (1.4, 8)}

TL_FILE = "russificator_tl.json"
#: строки, которые игра показала, а словаря для них не нашлось (пишет хук во время игры)
MISSED_FILE = "russificator_missed.json"
#: текстовые теги Ren'Py («{b}», «{color=…}»); прочее в фигурных скобках — поля str.format
_RENPY_TAGS = frozenset("a alpha alt art b clear color cps done fast font i image k nw outlinecolor p plain rb rt s "
                        "shader size space u vspace w #".split())
#: ключи JSON-данных, чьё значение — имя картинки, звука, метки, а не текст («"scene": "bg room day"»)
_JSON_NAME_KEY_RE = re.compile(r"(?i)^(?:scene|show|hide|image|img|bg|background|sprite|portrait|avatar|music|bgm|"
                               r"sound|sfx|se|voice|audio|file\w*|path|icon|label|jump|call|screen|transition|"
                               r"id|key|type|anim\w*|font|style|tag|layer|colou?r|url|link|var\w*|flag)$")
#: они же, сохранённые в проекте перед откатом (откат удаляет файл из папки игры)
LIVE_FILE = "renpy_missed.json"
#: служебный ключ словаря: переводы, которые длиннее места оригинала (хук ужимает их при показе)
META_KEY = "\u0000russificator"
HOOK_FILE = "zz_russificator.rpy"
FONT_DIR = "russificator"
_TAG_RE = re.compile(r"(?<!\{)\{[^{}]*\}")
_FILE_RE = re.compile(r"^[\w\-./ ]+\.(png|jpe?g|webp|gif|ogg|mp3|wav|opus|webm|mkv|mp4|avi|ttf|otf|ttc|rpy|rpyc|json|txt)$",
                      re.I)

Loader = Callable[[], Optional[bytes]]


def _is_tl(rel: str) -> bool:
    return rel.replace("\\", "/").split("/")[0] == "tl"


class RenPyPlugin(EnginePlugin):
    engine_id = "renpy"
    title = "Ren'Py"

    def detect(self, game_dir: Path) -> Detection:
        conf, details, notes = _detect.detect(Path(game_dir))
        return Detection(confidence=conf, engine_name=self.title, details=details, notes=notes)

    # ---------- извлечение ----------

    def _scripts(self, game_root: Path, archives: List[RpaArchive]) -> Dict[str, Tuple[str, str, Loader]]:
        """База имени скрипта -> (тип rpyc/rpy, откуда, загрузчик). Приоритет: .rpyc, затем .rpy."""
        found: Dict[str, Tuple[str, str, Loader]] = {}

        def offer(rel: str, loader: Loader, where: str) -> None:
            rel = rel.replace("\\", "/")
            if _is_tl(rel) or Path(rel).name.startswith("zz_russificator"):
                return
            base, ext = rel.rsplit(".", 1)
            kind = ext.lower()
            cur = found.get(base)
            rank = {"rpyc": 0, "rpy": 1}[kind]
            if cur is None or rank < {"rpyc": 0, "rpy": 1}[cur[0]]:
                found[base] = (kind, where, loader)

        for p in sorted(game_root.rglob("*.rpy*")):
            if p.suffix in (".rpy", ".rpyc") and p.is_file():
                offer(p.relative_to(game_root).as_posix(), p.read_bytes, "файл")
        for arc in archives:
            for name in arc.names():
                if name.endswith((".rpy", ".rpyc")):
                    offer(name, (lambda a=arc, n=name: a.read(n)), arc.path.name)
        return found

    def extract(self, game_dir: Path, project: TranslationProject) -> ExtractionResult:
        game_root = _detect.find_game_dir(Path(game_dir))
        if game_root is None:
            return ExtractionResult([], warnings=["Папка game/ не найдена."])
        warnings: List[str] = []
        archives = open_archives(game_root)
        for a in archives:
            if a.error:
                warnings.append(f"Архив {a.path.name} не прочитан: {a.error}")
        scripts = self._scripts(game_root, archives)
        tl_files = self._tl_files(game_root, archives)
        if not scripts:
            warnings.append("В игре не найдено скриптов (.rpy/.rpyc) — возможно, архивы защищены.")

        texts: List[rpyc.FoundText] = []
        characters: Dict[str, str] = {}
        fonts: set = set()
        broken = 0
        blocks: Dict[str, List[str]] = {}     # блоки «translate None <id>» сценария — для слоёв tl/
        positions: _layers.Positions = {}
        for base, (kind, where, loader) in sorted(scripts.items()):
            try:
                data = loader()
                if data is None:
                    continue
                if kind == "rpyc":
                    stmts = rpyc.load_rpyc(data)
                    found, chars = rpyc.extract_texts(stmts, base + ".rpy")
                    fonts.update(rpyc.font_references(stmts))
                    if tl_files:
                        blocks.update(_layers.script_blocks(data, stmts, found, base + ".rpy", positions))
                else:
                    found, chars = rpy_parse.extract_texts(data.decode("utf-8", "replace"), base + ".rpy")
                    fonts.update(re.findall(r"""['"]([^'"\n]+\.(?:ttf|otf|ttc))['"]""", data.decode("utf-8", "replace")))
                texts += found
                characters.update(chars)
            except Exception as exc:  # noqa: BLE001
                broken += 1
                log.warning("Скрипт %s не разобран: %s", base, exc)
        if broken:
            warnings.append(f"Не удалось разобрать скриптов: {broken} (текст из них останется на английском).")

        engine = _common.engine_texts(game_root)       # «Are you sure you want to quit?» и пр. — из движка
        texts += engine
        try:
            texts += self._json_texts(game_root, archives)
        except Exception as exc:  # noqa: BLE001
            log.warning("JSON-данные игры не разобраны: %s", exc)
        entries = self._entries(texts, characters)
        layer = self._source_layer(tl_files, texts, blocks, entries, positions)
        if layer is not None:
            warnings.append(layer)
        official = self._official_russian(tl_files, blocks, entries, positions)
        if official is not None:
            warnings.append(official)
        known = {e.source for e in entries}
        live = self._live_entries(project, game_root, known)
        entries += live
        for e in entries:
            project.add_entry(e)
        project.meta["renpy_engine_strings"] = len({t.text for t in engine})
        project.meta["renpy_live_found"] = len(live)
        project.meta["renpy_fonts"] = sorted(fonts)
        project.meta["renpy_characters"] = characters
        return ExtractionResult(entries, warnings=warnings)

    @staticmethod
    def _tl_files(game_root: Path, archives: List[RpaArchive]) -> List[Tuple[str, "_layers.Loader"]]:
        """Файлы готовых переводов игры: ``game/tl/…`` на диске и в архивах .rpa."""
        files: List[Tuple[str, _layers.Loader]] = []
        tl = game_root / "tl"
        if tl.is_dir():
            files += [(p.relative_to(game_root).as_posix(), p.read_bytes) for p in sorted(tl.rglob("*.rpy*"))
                      if p.is_file() and p.suffix in (".rpy", ".rpyc")]
        for arc in archives:
            files += [(n, (lambda a=arc, n=n: a.read(n))) for n in arc.names()
                      if _is_tl(n) and n.endswith((".rpy", ".rpyc"))]
        return files

    @staticmethod
    def _official_russian(files: List[Tuple[str, "_layers.Loader"]], blocks: Dict[str, List[str]],
                          entries: List[Entry], positions=None) -> Optional[str]:
        """В игре есть свой русский перевод (``tl/ru``, ``tl/russian``): его строки — сразу готовые и
        подтверждённые, программа переводит только то, чего в нём нет. Возвращает сообщение или None."""
        if not any(_layers.is_russian(_layers.tl_language(rel) or "") for rel, _ in files):
            return None
        choice = _layers.official_russian(blocks, _layers.read_layers(files, want=_layers.is_russian), positions)
        if choice is None:
            return None
        n = rejected = 0
        for e in entries:
            if e.translation:
                continue
            orig = (e.notes or {}).get("orig")
            spoken = e.kind in (TextKind.DIALOGUE, TextKind.NARRATION)
            tr, block = choice.lookup(orig or e.source, e.scene, e.notes.get("line"), spoken)
            if not tr and orig:
                tr, block = choice.lookup(e.source, e.scene, e.notes.get("line"), spoken)
            if not tr or tr == e.source or not markup.is_cyrillic(tr):
                continue
            if block:
                e.notes["renpy_block"] = block
            if not _safe_text(e.source, tr) or (orig and not _safe_text(orig, tr)):
                e.notes["rejected_official"] = f"tl/{choice.language}"
                rejected += 1
                continue
            e.translation, e.status = tr, EntryStatus.APPROVED
            e.notes["official"] = f"tl/{choice.language}"
            n += 1
        note = (f" Из-за несовпадения разметки или подстановок отклонено строк официального перевода: {rejected}."
                if rejected else "")
        if not n and not rejected:
            return None
        log.info("Ren'Py: официальный русский перевод tl/%s — %d строк из %d", choice.language, n, len(entries))
        return (f"В игре есть официальный русский перевод (tl/{choice.language}): {n} из {len(entries)} строк "
                "взяты из него как есть, программа переводит только остальные. Можно и просто выбрать русский "
                "язык в настройках игры." + note)

    @staticmethod
    def _source_layer(files: List[Tuple[str, "_layers.Loader"]], texts: List[rpyc.FoundText],
                      blocks: Dict[str, List[str]], entries: List[Entry], positions=None) -> Optional[str]:
        """Сценарий не на английском, а в ``tl/`` лежит готовый английский перевод (Fatal Twelve, issue #16):
        переводится он, а строка сценария остаётся ключом словаря рядом с английской (``notes["orig"]``).
        Возвращает сообщение для отчёта или None."""
        from ...translation import lang as _lang
        dialogue = [t.text for t in texts if t.kind in ("dialogue", "narration", "choice")]
        main_lang = _lang.detect(dialogue[:5000])
        if main_lang == "en":
            return None
        if not files:
            return None
        statements = {(t.file, t.line, t.text) for t in texts if t.kind in ("dialogue", "narration")}
        choice = _layers.choose(main_lang, blocks, dialogue, _layers.read_layers(files), _lang.detect,
                                positions, statements)
        if choice is None:
            return None
        n = 0
        for e in entries:
            tr, block = choice.lookup(e.source, e.scene, e.notes.get("line"),
                                      e.kind in (TextKind.DIALOGUE, TextKind.NARRATION))
            if tr is None or tr == e.source:
                continue
            e.notes = dict(e.notes or {}, orig=e.source)
            if block:
                e.notes["renpy_block"] = block
            e.source = tr
            e.neighbors = [choice.mapping.get(x, x) for x in e.neighbors]
            n += 1
        log.info("Ren'Py: текст из tl/%s (%d строк, покрытие %.0f%%)", choice.language, n, choice.coverage * 100)
        return (f"Сценарий игры на {_lang.name(main_lang, 3)} языке, а в игре есть готовый английский перевод "
                f"(tl/{choice.language}, {choice.coverage:.0%} реплик) — перевод сделан с английского. Он встанет "
                "при любом языке игры.")

    @staticmethod
    def _json_texts(game_root: Path, archives: List[RpaArchive]) -> List[rpyc.FoundText]:
        """Строки из JSON-данных игры: уровни, диалоги, предметы, которые код читает через
        ``renpy.file`` + ``json.load`` (Assembly City: имена и реплики граждан в story/data/levels.json).
        Отбор — по правилам строк из кода (:func:`rpyc.code_strings`), ключ значения — как имя
        переменной: ``"image": "bg room"`` не текст, ``"say": "Hello!"`` — текст."""
        found: List[rpyc.FoundText] = []
        seen: set = set()

        def walk(value, key: str, out: List[str]) -> None:
            if isinstance(value, dict):
                for k, v in value.items():
                    walk(v, re.sub(r"\W", "_", str(k)) or "value", out)
            elif isinstance(value, list):
                for v in value:
                    walk(v, key, out)
            elif isinstance(value, str) and value.strip() and not _JSON_NAME_KEY_RE.search(key):
                out.append(f"{key if key[:1].isalpha() or key[:1] == '_' else 'v' + key} = {json.dumps(value)}")

        def offer(rel: str, raw: Optional[bytes]) -> None:
            rel = rel.replace("\\", "/")
            parts = rel.split("/")
            if (not raw or len(raw) > 5_000_000 or _is_tl(rel) or parts[0] in ("saves", "cache")
                    or any(p.startswith(".") for p in parts) or parts[-1].startswith("russificator")
                    or rel in seen):
                return
            seen.add(rel)
            try:
                data = json.loads(raw.decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError):
                return
            lines: List[str] = []
            walk(data, "value", lines)
            for val in rpyc.code_strings("\n".join(lines)):
                if sum(c.isalpha() for c in val) < 0.5 * len(val.replace(" ", "")):
                    continue                            # контур SVG, числа, коды
                if "{{" in val or "}}" in val:
                    # «{{color=…}}» — экранированная скобка str.format: игра покажет «{color=…}»
                    shown = val.replace("{{", "\0").replace("}}", "\1")
                    if re.search(r"\{[^{}]*\}", shown):
                        continue                        # есть и поля формата — строку на экране не угадать
                    val = shown.replace("\0", "{").replace("\1", "}")
                elif any(m.group(1) not in _RENPY_TAGS for m in re.finditer(r"\{/?([^{}=\s]*)[^{}]*\}", val)):
                    continue                            # «{name} loses 1 energy.» — поле str.format, не тег Ren'Py
                found.append(rpyc.FoundText(val, "code", None, rel, 0))

        for p in sorted(game_root.rglob("*.json")):
            if p.is_file():
                offer(p.relative_to(game_root).as_posix(), p.read_bytes())
        for arc in archives:
            for name in arc.names():
                if name.lower().endswith(".json"):
                    offer(name, arc.read(name))
        return found

    def _entries(self, texts: List[rpyc.FoundText], characters: Dict[str, str]) -> List[Entry]:
        entries: List[Entry] = []
        by_file: Dict[str, List[rpyc.FoundText]] = {}
        for t in texts:
            by_file.setdefault(t.file, []).append(t)
        # строки из кода игры (rpyc.code_strings) — после всего остального и только новые
        marked = {t.text for t in texts if t.kind != "code"}
        for file, items in by_file.items():
            dialog = [t for t in items if t.kind in ("dialogue", "narration", "choice")]
            pos = {id(t): i for i, t in enumerate(dialog)}
            for n, t in enumerate(items):
                # В screen language «Q.Save» — текст кнопки, хотя выглядит как имя файла.
                quick = t.kind == "ui" and re.fullmatch(r"Q\. ?(?:Save|Load)", t.text.strip(), re.I)
                if t.kind in ("ui", "code") and not quick and (
                        _FILE_RE.match(t.text.strip()) or not looks_translatable(t.text)):
                    continue
                if t.kind == "code":
                    if t.text in marked:
                        continue
                    marked.add(t.text)
                if t.kind in ("dialogue", "narration") and _FILE_RE.match(
                        re.sub(r"\[[\w.]+\]", "value", t.text.strip())):
                    continue
                kind = KIND[t.kind]
                neighbors: List[str] = []
                if id(t) in pos:
                    i = pos[id(t)]
                    neighbors = [x.text for x in dialog[max(0, i - 2):i] + dialog[i + 1:i + 2]]
                speaker = characters.get(t.who or "", t.who) if t.who else None
                notes = {"fits_at_runtime": True, "line": t.line}
                if t.identity:
                    notes["product_identity"] = t.identity
                if t.kind == "code":
                    notes["from_code"] = True
                if file.startswith("renpy/common/"):
                    notes["engine_text"] = True
                key = hashlib.sha1(f"{file}:{t.line}:{n}:{t.text}".encode("utf-8")).hexdigest()[:14]
                entries.append(Entry(id=f"rp{key}", source=t.text, kind=kind, speaker=speaker, scene=file,
                                     neighbors=neighbors,
                                     max_length=relative_limit(t.text, *LIMITS[kind]) if kind in LIMITS else None,
                                     target_key="rt:" + hashlib.sha1(t.text.encode("utf-8")).hexdigest()[:16],
                                     notes=notes))
        return entries

    # ---------- найденное во время игры ----------

    @staticmethod
    def _missed_files(game_root: Path) -> List[Path]:
        """Журналы хука: в папке игры, а если она была только для чтения — в папке сохранений Ren'Py
        (там журнал знает, какой игры он: поле gamedir)."""
        out = [game_root / MISSED_FILE]
        import os
        # config.savedir Ren'Py: %APPDATA%\RenPy (Windows), ~/.renpy (Linux, Steam Deck), ~/Library/RenPy (macOS)
        roots = [Path(os.environ["APPDATA"]) / "RenPy"] if os.environ.get("APPDATA") else []
        roots += [Path.home() / ".renpy", Path.home() / "Library" / "RenPy"]
        for root in roots:
            if not root.is_dir():
                continue
            for p in root.glob(f"*/{MISSED_FILE}"):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if Path(str(data.get("gamedir", ""))).resolve() == game_root.resolve():
                        out.append(p)
                except Exception:  # noqa: BLE001
                    continue
        return [p for p in out if p.is_file()]

    @staticmethod
    def _read_missed(path: Path) -> List[str]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return []
        items = data.get("strings", []) if isinstance(data, dict) else []
        return [s for s in items if isinstance(s, str)]

    def harvest_live(self, game_dir: Path, work_dir: Path) -> int:
        """Перед откатом: строки из журнала хука — в проект (откат удалит журнал вместе с русификацией)."""
        game_root = _detect.find_game_dir(Path(game_dir))
        if game_root is None:
            return 0
        store = Path(work_dir) / LIVE_FILE
        try:
            have = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else []
        except Exception:  # noqa: BLE001
            have = []
        seen, before = set(have), len(have)
        for p in self._missed_files(game_root):
            for s in self._read_missed(p):
                if s not in seen:
                    seen.add(s)
                    have.append(s)
        added = len(have) - before
        if added:
            store.parent.mkdir(parents=True, exist_ok=True)
            store.write_text(json.dumps(have, ensure_ascii=False, indent=0), encoding="utf-8")
        return added

    def _live_entries(self, project: TranslationProject, game_root: Path, known: set) -> List[Entry]:
        """Строки, которые игра показала, а поиск не нашёл (собраны хуком во время игры): они входят
        в следующий словарь — так любой пропуск извлечения закрывается после первой же игры."""
        texts: List[str] = []
        store = Path(project.work_dir) / LIVE_FILE
        if store.is_file():
            try:
                texts += [s for s in json.loads(store.read_text(encoding="utf-8")) if isinstance(s, str)]
            except Exception:  # noqa: BLE001
                pass
        for p in self._missed_files(game_root):
            texts += self._read_missed(p)
        out: List[Entry] = []
        for text in dict.fromkeys(texts):
            if text in known or _FILE_RE.match(text.strip()) or not looks_translatable(text):
                continue
            kind = TextKind.NARRATION if len(text) > 60 and " " in text else TextKind.UI
            key = hashlib.sha1(text.encode("utf-8")).hexdigest()
            out.append(Entry(id=f"rl{key[:14]}", source=text, kind=kind, scene="live",
                             max_length=relative_limit(text, *LIMITS[kind]) if kind in LIMITS else None,
                             target_key="rt:" + key[:16], notes={"fits_at_runtime": True}))
        return out

    # ---------- внедрение ----------

    def inject(self, game_dir: Path, project: TranslationProject) -> None:
        game_root = _detect.find_game_dir(Path(game_dir))
        if game_root is None:
            raise RuntimeError("Папка game/ не найдена — внедрение невозможно.")
        backup = project.backup
        broken: List[str] = []
        scoped: Dict[str, Dict[str, str]] = {}
        table = build_table(project.entries, broken, scoped=scoped)
        project.meta["renpy_dropped"] = len(broken)
        if broken:
            log.warning("Перевод с неверной разметкой или подстановками не записан (%d): %s", len(broken),
                        "; ".join(s[:60] for s in broken[:5]))
            project.warnings.append(f"Из-за несовпадения разметки или подстановок оставлены на исходном языке "
                                    f"строки в количестве {len(broken)}. Они отмечены как ошибки.")
        if not table and not scoped:
            raise RuntimeError("Нет безопасных переводов для записи в словарь Ren'Py.")
        translations = list(table.values())
        display = display_metadata(project.entries, table)
        if scoped:
            display["say"] = scoped
            for answers in scoped.values():
                translations.extend(sorted(set(answers.values())))
        project.meta["renpy_scoped_sources"] = len(scoped)
        if display:
            table[META_KEY] = display
        backup.write_text(game_root / TL_FILE, json.dumps(table, ensure_ascii=False, indent=0, sort_keys=True))
        backup.write_text(game_root / MISSED_FILE, json.dumps({"version": 1, "strings": []}))

        font_map, font_notes = self._fonts(game_root, project, backup, translations)
        project.warnings.extend(font_notes)
        backup.write_text(game_root / HOOK_FILE, hook_script(font_map))
        project.meta["renpy_translations"] = len(translations)

    def _fonts(self, game_root: Path, project: TranslationProject, backup,
               translations: List[str] = ()) -> Tuple[Dict, List[str]]:
        """Найти шрифты игры без кириллицы и подменить их копиями с русскими буквами.

        Русские буквы дописываются в сам шрифт игры по его меркам (``fonts/cyrillic.py``) — тот же
        рост, толщина и вид, что у латиницы; копия ложится в ``game/russificator/``, а Ren'Py
        подменяет шрифт через ``config.font_replacement_map``. Если шрифт дополнить нельзя
        (повреждён, это не TrueType/OpenType), его место занимает встроенный PT Sans."""
        from ...fonts import cyrillic
        from ...fonts.cmap import has_cyrillic
        from ...fonts.library import ensure_font

        regular, bold = ensure_font(), ensure_font(bold=True)
        if regular is None:
            return {}, ["Встроенный шрифт не найден — кириллица может отображаться неверно."]
        archives = open_archives(game_root)
        candidates: Dict[str, None] = {}
        for ref in project.meta.get("renpy_fonts", []):
            # Для Ren'Py /fonts/… — путь от game/, для Windows — от корня диска.
            name = ref.replace("\\", "/").removeprefix("/")
            if paths.inside(game_root, name) is not None:
                candidates[name] = None
        for p in game_root.rglob("*"):
            if p.suffix.lower() in (".ttf", ".otf", ".ttc") and p.is_file() and FONT_DIR not in p.parts:
                candidates.setdefault(p.relative_to(game_root).as_posix(), None)
        for a in archives:
            for n in a.names():
                if n.lower().endswith((".ttf", ".otf", ".ttc")):
                    candidates.setdefault(n, None)

        bad: List[str] = []
        datas: Dict[str, bytes] = {}
        for name in candidates:
            data = None
            loose = paths.inside(game_root, name)
            if loose is None:
                continue
            if loose.is_file():
                data = loose.read_bytes()
            else:
                for a in archives:
                    data = a.read(name)
                    if data:
                        break
            if data:
                datas[name] = data
            if data and not has_cyrillic(data):
                bad.append(name)
        if not bad:
            return {}, []
        fonts_dir = game_root / FONT_DIR
        if not fonts_dir.exists():
            fonts_dir.mkdir(parents=True)
            backup.track_new(fonts_dir)
        need = cyrillic.needed_chars(translations)
        mapping: Dict[Tuple[str, bool, bool], Tuple[str, bool, bool]] = {}
        own: List[str] = []
        fallback: List[str] = []
        used_names: set = set()
        basenames = Counter(Path(name).name.casefold() for name in datas)

        def aliases(name: str):
            yield name
            yield "/" + name
            short = Path(name).name
            if name != short and basenames[short.casefold()] == 1:
                yield short
                yield "/" + short

        for name in bad:
            patched = cyrillic.add_cyrillic(datas[name], need)
            if patched is not None:
                stem = Path(name).stem
                fname = f"{stem}-ru.ttf"
                k = 2
                while fname.lower() in used_names:
                    fname = f"{stem}-ru{k}.ttf"
                    k += 1
                used_names.add(fname.lower())
                backup.write_bytes(fonts_dir / fname, patched)
                rel = f"{FONT_DIR}/{fname}"
                for alias in aliases(name):
                    for b in (False, True):
                        for i in (False, True):
                            mapping[(alias, b, i)] = (rel, b, i)
                own.append(name)
                continue
            fallback.append(name)
        notes: List[str] = []
        if own:
            notes.append("Шрифтам игры без кириллицы дорисованы русские буквы по их меркам: "
                         + ", ".join(sorted(own)[:6]) + (" …" if len(own) > 6 else ""))
        if fallback:
            backup.copy_new(regular, fonts_dir / regular.name)
            if bold:
                backup.copy_new(bold, fonts_dir / bold.name)
            reg_rel = f"{FONT_DIR}/{regular.name}"
            bold_rel = f"{FONT_DIR}/{bold.name}" if bold else reg_rel
            for name in fallback:
                for alias in aliases(name):
                    for b in (False, True):
                        for i in (False, True):
                            mapping[(alias, b, i)] = (bold_rel if b else reg_rel, False, i)
            notes.append("Шрифты игры без русских букв заменены на PT Sans: " + ", ".join(sorted(fallback)[:6])
                         + (" …" if len(fallback) > 6 else ""))
        return mapping, notes

    def install_font(self, game_dir: Path, project: TranslationProject, font_path) -> bool:
        return True  # шрифты подключаются в inject (нужен список шрифтов игры)

    def post_inject_instructions(self) -> List[str]:
        return [
            "Запустите игру — текст будет на русском. Если игра уже была открыта, перезапустите её.",
            "Alt+T в игре переключает перевод и оригинал.",
            "Перевод можно поправить вручную в файле game/russificator_tl.json (оригинал → перевод).",
        ]

    def export_plan(self, game_dir: Path, project: TranslationProject, credit: Optional[str]) -> ExportPlan:
        """Всё, что русификатор добавил в игру, — новые файлы: их и копируем (словарь по тексту
        строк подходит и к другой версии игры). Надпись о программе — отдельным экраном."""
        plan = ExportPlan(method="files", exclude=[MISSED_FILE])   # журнал пропусков — только свой
        game_root = _detect.find_game_dir(Path(game_dir))
        if game_root is None or not credit:
            return plan
        rel_root = game_root.relative_to(Path(game_dir).resolve()).as_posix() if game_root.resolve() != \
            Path(game_dir).resolve() else ""
        hook = game_root / HOOK_FILE
        try:
            text = hook.read_text(encoding="utf-8")
        except OSError:
            return plan
        from ...fonts.library import ensure_font
        font = ensure_font()
        prefix = f"{rel_root}/" if rel_root else ""
        if font is not None:
            plan.extra[f"{prefix}{FONT_DIR}/{font.name}"] = font
            plan.replace[f"{prefix}{HOOK_FILE}"] = (text.rstrip("\n") + "\n" + credit_block(credit, font.name)).encode("utf-8")
        return plan


def renpy_substitutions(text: str) -> List[str]:
    """Подстановки «[…]» строки — так, как их находит renpy.substitutions.parse: «[[» — просто скобка,
    выражение идёт до парной «]» (вложенные скобки и строки в кавычках — внутри него)."""
    out: List[str] = []
    i, n = 0, len(text or "")
    while i < n:
        if text[i] != "[":
            i += 1
            continue
        if text.startswith("[[", i):
            i += 2
            continue
        depth, j, quote = 0, i, ""
        while j < n:
            c = text[j]
            if quote:
                if c == "\\":
                    j += 1
                elif c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
            elif c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if not depth:
                    break
            j += 1
        out.append(text[i:j + 1])
        i = j + 1
    return out


def _safe_text(src: str, dst: str) -> bool:
    return (Counter(renpy_substitutions(src)) == Counter(renpy_substitutions(dst))
            and markup.same_markup(src, dst))


def _say_addresses(e: Entry):
    line = e.notes.get("line")
    if e.scene and isinstance(line, int) and line > 0:
        scene = e.scene.replace("\\", "/")
        yield f"file:{scene}:{line}"
    block = e.notes.get("renpy_block")
    if isinstance(block, str) and block:
        yield "block:" + block


def build_table(entries: List[Entry], dropped: Optional[List[str]] = None, *,
                scoped: Optional[Dict[str, Dict[str, str]]] = None) -> Dict[str, str]:
    """Словарь для игры: оригинал -> перевод, плюс варианты без тегов для config.replace_text.

    Перевод, в котором подстановки «[…]» не те же, что в оригинале, в словарь не идёт: Ren'Py вычисляет
    их как код, и «[Игрока.moves_max + 1]» вместо «[player.moves_max + 1]» роняет игру (NameError).
    Такая строка остаётся английской; её оригинал добавляется в ``dropped``."""
    table: Dict[str, str] = {}
    # Do not expose a line-specific translation to replace_text, menu labels
    # or an unrelated speaker. Index only exact source forms safe to render.
    variants = {}
    for e in entries:
        good = e.translation and e.status in (EntryStatus.TRANSLATED, EntryStatus.APPROVED)
        # A deliberately skipped line must not inherit the translation of
        # another position with identical source text via the flat table.
        if not good and e.status not in (EntryStatus.FAILED, EntryStatus.SKIPPED):
            continue
        tr = e.translation if good else None
        if tr and tr != e.source and not _safe_text(e.source, tr):
            if dropped is not None:
                dropped.append(e.source)
                e.status = EntryStatus.FAILED
                e.notes["injection_error"] = "Разметка или подстановки Ren'Py не совпадают"
            tr = None
        variants.setdefault(e.source, []).append((e, tr))
        orig = (e.notes or {}).get("orig")
        if isinstance(orig, str) and orig and orig != e.source:
            valid = tr and _safe_text(orig, tr)
            variants.setdefault(orig, []).append((e, tr if valid else None))

    for src, uses in variants.items():
        targets = {tr for _, tr in uses}
        if len(targets) == 1:
            value = uses[0][1]
            if value and value != src:
                table[src] = value
            continue
        # UI may have its own old/new pair for the same source. Dialogue
        # variants are never used as its fallback, even for a missing key.
        addresses, other = {}, set()
        for e, value in uses:
            if e.kind not in (TextKind.DIALOGUE, TextKind.NARRATION):
                other.add(value)
                continue
            for key in _say_addresses(e):
                addresses.setdefault(key, set()).add(value)
        if len(other) == 1:
            value = next(iter(other))
            if value and value != src:
                table[src] = value
        if scoped is not None:
            resolved = {k: next(iter(v)) for k, v in addresses.items() if len(v) == 1 and None not in v}
            if resolved:
                scoped[src] = resolved
    # config.replace_text получает текст уже без тегов {b}…{/b} — добавим и такие ключи
    for src, dst in list(table.items()):
        if "{" in src:
            s, d = _TAG_RE.sub("", src).strip(), _TAG_RE.sub("", dst).strip()
            if s and d and s != src and s not in variants:
                table.setdefault(s, d)
    return table


def display_metadata(entries: List[Entry], table: Dict[str, str]) -> Dict[str, list]:
    """Keep plain speaker identifiers stable until they reach a Text widget.

    Ren'Py substitutes Character.name before an NVL screen can compare
    d.who with the character's name. This also matters for short names
    that never need width fitting. Templates still require early expansion.
    """
    fit = overflowing(entries)
    names = {e.source for e in entries if e.kind == TextKind.CHARACTER_NAME}
    ids = sorted(k for k in names if k in table and k.strip() == k
                 and not any(c in k or c in table[k] for c in "[]{}\r\n"))
    meta = {"fit": fit, "names": [key for key in fit if key in names]} if fit else {}
    # Character counts underestimate the width of scripts with different
    # glyph metrics. Let Ren'Py compare pixels for short, positioned UI too.
    positioned = {e.source for e in entries
                  if e.kind == TextKind.UI and e.source in table and 0 < len(e.source) <= 120
                  and e.source != table[e.source] and not any(c in e.source or c in table[e.source]
                                                             for c in "[]%\r\n")}
    positioned.difference_update(fit)
    if positioned:
        meta["positioned"] = sorted(positioned)
    if ids:
        meta["identity_names"] = ids
    from ...translation import counts
    rules = counts.display_rules(entries, table)
    if rules:
        meta["counts"] = rules
    return meta


def overflowing(entries: List[Entry]) -> List[str]:
    """Подписи и кнопки, чей перевод заметно длиннее оригинала. Сколько у них места на самом деле,
    знает только игра — хук ужимает их при показе, если они шире английского оригинала."""
    out = set()
    for e in entries:
        if e.kind not in (TextKind.UI, TextKind.CHARACTER_NAME) or not e.translation \
                or e.status not in (EntryStatus.TRANSLATED, EntryStatus.APPROVED):
            continue
        src, tr = markup.plain_text(e.source).strip(), markup.plain_text(e.translation).strip()
        if src and len(tr) > len(src) * 1.1:
            out.add(e.source)
    return sorted(out)


def credit_block(credit: str, font_name: str) -> str:
    """Экран с надписью о программе — только в главном меню (для русификаторов «для друзей»)."""
    text = credit.replace("\\", "\\\\").replace('"', '\\"').replace("[", "[[").replace("{", "{{")
    return f'''
## Надпись о программе в главном меню (русификатор создан для раздачи друзьям).
screen russificator_credit():
    zorder 1000
    if main_menu:
        text "{text}":
            font "{FONT_DIR}/{font_name}"
            size max(12, int(config.screen_height / 54))
            color "#ffffffc8"
            outlines [(1, "#000000a0", 0, 0)]
            xalign 0.99
            yalign 0.995

init 999 python:
    def _ru_credit_show():
        try:
            if main_menu and renpy.get_screen("russificator_credit") is None:
                renpy.show_screen("russificator_credit")
        except Exception:
            pass

    if hasattr(config, "always_shown_screens"):
        if "russificator_credit" not in config.always_shown_screens:
            config.always_shown_screens.append("russificator_credit")
    else:
        # Ren'Py до 8.1: экраны overlay в главном меню скрыты — показываем экран сами
        config.start_interact_callbacks.append(_ru_credit_show)
'''


def hook_script(font_map: Dict[Tuple[str, bool, bool], Tuple[str, bool, bool]]) -> str:
    """Скрипт, подключающий перевод штатными хуками Ren'Py (совместим с Python 2 и 3)."""
    fonts = "".join(f"    config.font_replacement_map[{k!r}] = {v!r}\n" for k, v in sorted(font_map.items()))
    return f'''## Русификация (Game Russificator).
## Чтобы вернуть оригинал — «Откатить» в программе или удалите этот файл,
## {TL_FILE} и папку {FONT_DIR}.

init 999 python:
    import json as _ru_json

    def _ru_load():
        try:
            opener = getattr(renpy, "open_file", None) or renpy.file
            f = opener("{TL_FILE}")
            try:
                data = f.read()
            finally:
                f.close()
            if not isinstance(data, str):
                data = data.decode("utf-8")
            return _ru_json.loads(data)
        except Exception:
            return {{}}

    _ru_tl = _ru_load()
    _ru_meta = _ru_tl.pop(u"\\u0000russificator", None) or {{}}
    _ru_prev_say = config.say_menu_text_filter

    # Русская реплика длиннее английской и может не влезть в окно диалога
    # (оно фиксированной высоты). Если английская помещалась, а русская нет —
    # шрифт реплики уменьшается тегом {{size=-N}} ровно настолько, чтобы влезла.
    def _ru_box():
        try:
            w = gui.dialogue_width
            h = gui.textbox_height - gui.dialogue_ypos
            if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
                return w, h
        except Exception:
            pass
        return None

    def _ru_adv_say():
        try:
            node = renpy.game.script.lookup(renpy.game.context().current)
            if type(node).__name__ != "Say":
                return False
            who = getattr(node, "who", None)
            ch = getattr(store, who, None) if who else None
            return not isinstance(ch, NVLCharacter)
        except Exception:
            return False

    def _ru_height(s, w):
        return Text(s, style="say_dialogue").size(width=w)[1]

    def _ru_fit(orig, s):
        box = _ru_box()
        if box is None or not _ru_adv_say():
            return s
        w, h = box
        try:
            if _ru_height(s, w) <= h or _ru_height(orig, w) > h:
                return s
            base = style.say_dialogue.size or gui.text_size
            for k in range(1, 9):
                t = "{{size=-%d}}%s{{/size}}" % (int(round(base * 0.04 * k)), s)
                if _ru_height(t, w) <= h:
                    return t
            return t
        except Exception:
            return s

    # Alt+T — перевод / оригинал (интерфейс сразу, реплика — со следующей)
    _ru_on = [True]
    _ru_identity_names = set(_ru_meta.get("identity_names", ())) if hasattr(config, "replace_text") else set()
    _ru_measure = [False]        # замер ширины английского оригинала — без перевода

    def _ru_toggle():
        _ru_on[0] = not _ru_on[0]
        try:
            renpy.notify(u"Перевод: вкл" if _ru_on[0] else u"Перевод: выкл (оригинал)")
        except Exception:
            pass
        renpy.restart_interaction()

    try:
        config.underlay.append(renpy.Keymap(alt_K_t=_ru_toggle))
    except Exception:
        pass

    # Журнал: строки, которые игра показала, а словаря для них нет (поиск текста их пропустил —
    # собраны кодом игры, лежат в необычном месте). Следующая русификация берёт их в словарь,
    # так любой пропуск закрывается после первой же игры. Пишется в папку игры, а если она
    # только для чтения — в папку сохранений.
    import collections as _ru_coll, io as _ru_io, os as _ru_os, re as _ru_re, time as _ru_time
    _ru_missed = _ru_coll.OrderedDict()
    _ru_jstate = _ru_coll.OrderedDict([("dirty", False), ("at", 0.0)])
    _ru_words = _ru_re.compile(u"[A-Za-z]{{2}}|[\\u3040-\\u30ff\\u3400-\\u9fff\\uac00-\\ud7af]")
    _ru_cyr = _ru_re.compile(u"[\\u0400-\\u04ff]")
    # цвет (#fff, #ffffff, #ffffffcc): значение тега {{color=…}}, а не текст — «#фффффф» роняет игру
    _ru_hexcol = _ru_re.compile(r"^#(?:[0-9a-fA-F]{{3,4}}|[0-9a-fA-F]{{6}}|[0-9a-fA-F]{{8}})$")

    # Only at presentation time. Do not rewrite stored values, paths, expressions or format strings.
    _ru_unsafe = _ru_re.compile(r"[\\[\\]{{}}<>%_/\\\\@#$=]")
    _ru_folded = _ru_coll.OrderedDict()

    def _ru_key(s):
        return s.strip().lower().replace(u"\\u2013", "-").replace(u"\\u2014", "-")

    def _ru_index():
        for src, dst in _ru_tl.items():
            if (not isinstance(dst, (type(""), type(u""))) or not dst.strip() or len(src) > 256
                    or _ru_unsafe.search(src) or _ru_unsafe.search(dst)):
                continue
            key = _ru_key(src)
            value = dst.strip()
            if key in _ru_folded and _ru_folded[key] != value:
                _ru_folded[key] = None
            else:
                _ru_folded[key] = value
    _ru_index()

    def _ru_lookup(s, display=False):
        exact = _ru_tl.get(s)
        if exact is not None or not s or not isinstance(s, (type(""), type(u""))):
            return exact
        if len(s) > 512 or _ru_unsafe.search(s) or _ru_cyr.search(s):
            return None
        text = s.strip()
        value = None
        if text.count(":") == 1:
            prefix, tail = text.split(":", 1)
            if tail and tail[0].isspace() and tail.strip() and len(prefix) >= 2:
                left = _ru_folded.get(_ru_key(prefix + ":"))
                right = _ru_folded.get(_ru_key(tail))
                if left and right and left.endswith(":"):
                    value = left + tail[:len(tail) - len(tail.lstrip())] + right
        if not value and display and len(text) >= 4 and text.isupper():
            value = _ru_folded.get(_ru_key(text))
        if value:
            if text.isupper():
                value = value.upper()
            return s[:len(s) - len(s.lstrip())] + value + s[len(s.rstrip()):]
        return None

    def _ru_journals():
        out = []
        try:
            out.append(_ru_os.path.join(config.gamedir, "{MISSED_FILE}"))
            if config.savedir:
                out.append(_ru_os.path.join(config.savedir, "{MISSED_FILE}"))
        except Exception:
            pass
        return out

    for _ru_p in _ru_journals():
        try:
            with _ru_io.open(_ru_p, encoding="utf-8") as _ru_f:
                for _ru_s in _ru_json.loads(_ru_f.read()).get("strings", []):
                    _ru_missed[_ru_s] = True
        except Exception:
            pass

    def _ru_miss(s):
        try:
            # название игры (заголовок окна) — имя продукта, его не переводим
            if s in (getattr(config, "name", None), getattr(config, "window_title", None)):
                return
            if (s not in _ru_missed and len(_ru_missed) < 20000 and len(s) < 4000
                    and _ru_words.search(s) and not _ru_cyr.search(s) and not _ru_hexcol.match(s)):
                _ru_missed[s] = True
                _ru_jstate["dirty"] = True
        except Exception:
            pass

    def _ru_flush(*args, **kwargs):
        try:
            now = _ru_time.time()
            if not _ru_jstate["dirty"] or now - _ru_jstate["at"] < 5:
                return
            _ru_jstate["dirty"], _ru_jstate["at"] = False, now
            data = _ru_json.dumps({{"version": 1, "gamedir": config.gamedir, "strings": list(_ru_missed)}})
            if not isinstance(data, type(u"")):
                data = data.decode("ascii")
            for p in _ru_journals():
                try:
                    with _ru_io.open(p, "w", encoding="utf-8") as f:
                        f.write(data)
                    return
                except Exception:
                    continue
        except Exception:
            pass

    try:
        config.interact_callbacks.append(_ru_flush)
    except Exception:
        pass

    # Ren'Py appends extend after {{fast}}. Separate Russian phrases only
    # at display time. Never merge two scripted events or consume a pause.
    def _ru_extend(s, t):
        try:
            node = renpy.game.script.lookup(renpy.game.context().current)
            # Translatable lines are subclasses of Say (e.g. TranslateSay).
            # Prediction also filters future lines with the current node unchanged.
            if (getattr(node, "who", None) != "extend"
                    or not any(c.__name__ == "Say" for c in type(node).__mro__)
                    or getattr(node, "what", s) != s):
                return t
            prev = getattr(store, "_last_say_what", u"") or u""
            if len(prev) > 8192 or not _ru_cyr.search(prev):
                return t
            left = _ru_re.sub(u"[{{][^{{}}]*[}}]", u"", prev)
            right = _ru_re.sub(u"[{{][^{{}}]*[}}]", u"", t)
            if (left and left[-1] in u",.;:!?…»" and right and _ru_cyr.match(right)):
                return u" " + t
            # CJK prose can continue across a speed change with no punctuation.
            # Require phrases on both sides, not digits, syllables or fragments.
            if (_ru_re.search(u"[а-яё] [А-ЯЁа-яё][а-яё]{{2,}}\\Z", left)
                    and _ru_re.match(u"[А-ЯЁ][а-яё]{{2,}},? [А-ЯЁа-яё]", right)
                    and _ru_re.search(u"[\\u3040-\\u30ff\\u3400-\\u9fff]{{2}}", s)):
                return u" " + t
        except Exception:
            pass
        return t

    # A text alone does not identify a Say statement. An active language
    # layer can report a different filename but the same translation id.
    _ru_scene_lines = _ru_meta.get("say", {{}})

    def _ru_statement(answers):
        try:
            filename, line = renpy.get_filename_line()
            filename = filename.replace(u"\\\\", u"/")
            if filename.startswith(u"game/"):
                filename = filename[5:]
            value = answers.get(u"file:%s:%s" % (filename, line))
            if value:
                return value
        except Exception:
            pass
        try:
            block = renpy.get_translation_identifier()
            if block:
                return answers.get(u"block:" + block)
        except Exception:
            pass
        return None

    def _ru_say(s):
        if _ru_prev_say is not None:
            s = _ru_prev_say(s)
        if not _ru_on[0]:
            return s
        answers = _ru_scene_lines.get(s)
        t = (_ru_statement(answers) if answers else _ru_lookup(s)) or s
        if t is not s:
            t = _ru_fit(s, _ru_extend(s, t))
        else:
            _ru_miss(s)
        return t

    config.say_menu_text_filter = _ru_say

    # Текст экранов и _("…") переводит штатный переводчик строк Ren'Py: он видит строку
    # такой, как она записана в скрипте, — до подстановки [переменных], вместе с тегами
    # ({{size=24}}Name: [player_name]{{/size}}, {{#quick_page}}Quick) и до .format() у
    # шаблонов вроде _("Page {{}}"). config.replace_text ниже получает уже готовый текст
    # («Name: sdf», «Page 1»), разрезанный по тегам, — он ловит только остатки.
    try:
        _ru_stl = renpy.translation.StringTranslator
        _ru_prev_translate = _ru_stl.translate

        def _ru_translate(self, old):
            new = _ru_prev_translate(self, old)
            # Keep game-side speaker comparisons intact. Only replace_text
            # should translate these names when drawing the label.
            if new != old or not _ru_on[0] or _ru_measure[0] or old in _ru_identity_names:
                return new
            t = _ru_lookup(old)
            if t is None:
                _ru_miss(old)
                return new
            return t

        _ru_stl.translate = _ru_translate
    except Exception:
        pass

    # Кнопка или подпись, чей перевод длиннее оригинала (список — в словаре): если Ren'Py рисует
    # её шире, чем рисовал английский текст тем же стилем, надпись ужимается до ширины оригинала —
    # под неё в игре было место, а за ним может быть край экрана или соседняя кнопка.
    _ru_fitset = set(_ru_meta.get("fit", ()))
    _ru_positioned = set(_ru_meta.get("positioned", ()))
    _ru_names = set(_ru_meta.get("names", ()))

    # In some games the Character has already passed through StringTranslator.
    # Recover the *measurement* key only for unambiguous names, never the shown text.
    def _ru_name_keys():
        lookup = {{}}
        for key in _ru_names:
            value = _ru_tl.get(key)
            if value and value not in _ru_tl:
                lookup[value] = None if value in lookup else key
        return lookup

    _ru_name_key = _ru_name_keys()
    _ru_strs = (type(""), type(u""))
    _ru_enw = _ru_coll.OrderedDict()

    def _ru_fixed(text):
        return (isinstance(getattr(text.style, "xpos", None), int)
                and isinstance(getattr(text.style, "ypos", None), int))

    def _ru_en_box(text, src, width, height):
        fixed = _ru_fixed(text)
        key = (src, id(text.style), int(width), int(height), fixed)
        measured = _ru_enw.get(key)
        if measured is None:
            _ru_measure[0] = True
            try:
                # Text(style=готовый стиль) даёт несобранный стиль — берём то, от чего зависит ширина
                st = text.style
                en, en_h = Text(src, substitute=False, font=st.font, size=st.size, bold=st.bold,
                                italic=st.italic, kerning=getattr(st, "kerning", 0) or 0).size(width, height)
                # место под надпись обычно шире её самой: запас — четыре буквы этого шрифта или
                # четверть ширины; ужимается только то, что вылезает и за него
                if fixed or src in _ru_names:
                    # A positioned caption or a nameplate may have no spare space.
                    w = en
                else:
                    w = max(en * 1.25, en + 4 * float(st.size or 0))
            finally:
                _ru_measure[0] = False
            measured = (w, en, en_h)
            _ru_enw[key] = measured
            if len(_ru_enw) > 3000:
                _ru_enw.popitem(last=False)
        return measured

    try:
        _ru_Text = renpy.text.text.Text
        _ru_prev_render = _ru_Text.render

        def _ru_render(self, width, height, st, at):
            rv = _ru_prev_render(self, width, height, st, at)
            try:
                if not (_ru_fitset or _ru_positioned) or not _ru_on[0] or _ru_measure[0]:
                    return rv
                # не isinstance(src, list): в скриптах Ren'Py list — это RevertableList
                src = getattr(self, "text_parameter", None)
                if src is None or isinstance(src, _ru_strs) or len(src) != 1:
                    return rv
                if not isinstance(src[0], _ru_strs):
                    return rv
                original = src[0] if src[0] in _ru_fitset else _ru_name_key.get(src[0])
                if not original and src[0] in _ru_positioned and _ru_fixed(self):
                    original = src[0]
                if not original:
                    return rv
                room, en, en_h = _ru_en_box(self, original, width, height)
                # Measure an extra line caused by translation against the actual
                # slot. A wrapped label can be *narrower* but twice as tall.
                single_line = (0 < en <= width and 0 < en_h <= 1.6 * self.style.size
                               and u"\\n" not in original and u"\\n" not in _ru_tl.get(original, u""))
                if single_line:
                    # In an hbox with box_wrap, exceeding the allocation even
                    # slightly moves the entire following column to the next row.
                    room = min(room, width)
                # Viewports can report a virtually unlimited height. Extra lines
                # still push adjacent controls out of the initial visible area.
                screen_h = getattr(config, "screen_height", 0) or 0
                if (single_line and (0 < height < rv.height or 0 < screen_h < height)
                        and rv.height > en_h * 1.4 and len(original) <= 120
                        and not _ru_unsafe.search(original)):
                    limit = min(room, width)
                    wide = _ru_prev_render(self, int(limit / 0.6), height, st, at)
                    if 0 < wide.height <= en_h * 1.2 and 0 < wide.width <= limit / 0.6:
                        rv, room = wide, limit
                if rv.width <= room:
                    return rv
                k = max(0.6, room / float(rv.width))
                inner = renpy.Render(rv.width, rv.height)
                inner.blit(rv, (0, 0))
                inner.zoom(k, k)
                out = renpy.Render(rv.width * k, rv.height * k)
                out.blit(inner, (0, 0))
                return out
            except Exception:
                return rv

        _ru_Text.render = _ru_render
    except Exception:
        pass

    # Значение переменной, подставленное в текст («You got [item.name]!»): Ren'Py переводит саму
    # фразу, а подставленное слово — нет (только с пометкой !t). Здесь !t получает каждая подстановка
    # без формата — значение идёт через тот же словарь (и в журнал, если его там нет).
    # Кроме подстановок внутри тега ({{color=[c]}}, {{image=[img]}}, {{a=[url]}}): это значение тега,
    # игрок его не видит, а «перевод» (#ffffff → #фффффф) ломает тег и роняет игру.
    def _ru_tagopen(text):
        t = text.replace("{{{{", "")
        return t.rfind("{{") > t.rfind("}}")

    try:
        _ru_subs = renpy.substitutions
        if hasattr(_ru_subs, "parse") and hasattr(_ru_subs, "convert"):
            _ru_prev_parse = _ru_subs.parse

            def _ru_parse(s):
                seen = []
                for lit, expr, conv, fmt in _ru_prev_parse(s):
                    if lit:
                        seen.append(lit)
                    if (expr is not None and not fmt and "r" not in (conv or "") and "t" not in (conv or "")
                            and not expr.strip().endswith("=") and _ru_on[0]
                            and not _ru_tagopen("".join(seen))):
                        conv = (conv or "") + "t"
                    yield lit, expr, conv, fmt

            _ru_subs.parse = _ru_parse
        elif hasattr(_ru_subs, "Formatter"):
            _ru_prev_convert = _ru_subs.Formatter.convert_field

            def _ru_convert(self, value, conversion):
                value = _ru_prev_convert(self, value, conversion)
                try:
                    if _ru_on[0] and isinstance(value, _ru_strs) and "t" not in (conversion or "") \
                            and "r" not in (conversion or "") and not _ru_hexcol.match(value):
                        t = _ru_tl.get(value)
                        if t is not None:
                            return t
                        _ru_miss(value)
                except Exception:
                    pass
                return value

            _ru_subs.Formatter.convert_field = _ru_convert
    except Exception:
        pass

    if hasattr(config, "replace_text"):
        _ru_prev_replace = config.replace_text
        _ru_counts = {{}}
        for _ru_spec in _ru_meta.get("counts", ()):
            try:
                _ru_prefix, _ru_after, _ru_one, _ru_few, _ru_many = _ru_spec
                _ru_counts[(_ru_prefix, _ru_after)] = (_ru_one, _ru_few, _ru_many)
            except (TypeError, ValueError):
                continue

        def _ru_agree(t):
            if not _ru_counts or not t or len(t) > 260:
                return t
            number = _ru_re.search(u"[0-9]+", t)
            if not number or number.end() - number.start() > 18:
                return t
            tail = t[number.end():]
            forms = _ru_counts.get((t[:number.start()], tail))
            if not forms:
                return t
            value = int(number.group()) % 100
            last = value % 10
            idx = 2 if 11 <= value <= 14 else 0 if last == 1 else 1 if 2 <= last <= 4 else 2
            end = _ru_re.match(u" [а-яё]+", tail)
            if not end:
                return t
            return t[:number.end()] + u" " + forms[idx] + tail[end.end():]

        def _ru_replace(s):
            if _ru_prev_replace is not None:
                s = _ru_prev_replace(s)
            if not _ru_on[0] or _ru_measure[0]:
                return s
            return _ru_agree(_ru_lookup(s, True) or s)

        config.replace_text = _ru_replace

{fonts}'''


from ...core.registry import register  # noqa: E402
RenPyPlugin = register(RenPyPlugin)
