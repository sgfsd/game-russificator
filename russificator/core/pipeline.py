"""Пайплайн русификации: движок → извлечение → перевод → внедрение → шрифт.

Пайплайн ничего не знает об устройстве конкретных движков (только
интерфейс плагина) и о том, как переводится текст (только интерфейс
переводчика). Интерфейс программы получает события через ``on_event``:

  {"type": "stage", "id": "translate", "title": "Перевод"}
  {"type": "progress", "done": 120, "total": 840, "message": "..."}
  {"type": "status", "message": "Скачивание модели…", "fraction": 0.4}
  {"type": "log", "level": "info|warning|error", "message": "..."}

Гарантии:
  * игра не трогается, пока текст не извлечён и не переведён;
  * если русификация уже была — сначала возвращаются оригиналы, поэтому
    текст всегда берётся из исходных файлов;
  * каждый изменённый файл попадает в бэкап с манифестом — откат одной кнопкой;
  * прерванный перевод продолжается с места остановки (проект + память переводов).
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .. import net, paths
from .backup import GameBackup
from .plugin_api import EngineNotDetectedError, EnginePlugin
from .registry import detect_engine
from .universal import TranslationProject
from ..translation.base import Translator, TranslatorError
from ..translation.memory import TranslationMemory
from ..translation.service import TranslationCancelled, TranslationService, memory_key

log = logging.getLogger("russificator")

EventFn = Callable[[Dict[str, Any]], None]

STAGES = {
    "detect": "Определение движка",
    "prepare": "Подготовка игры",
    "extract": "Извлечение текста",
    "translator": "Подготовка переводчика",
    "translate": "Перевод",
    "inject": "Внедрение перевода",
    "font": "Шрифт с кириллицей",
}


@dataclass
class PipelineOptions:
    font_path: Optional[Path] = None      # свой шрифт; None — из библиотеки
    use_memory: bool = True               # общая память переводов
    #: взять готовые переводы прошлого прохода, даже если способ перевода другой
    #: («Переустановить» после обновления игры: переводятся только новые строки)
    reuse_translations: bool = False
    #: безопасный режим: перевод только на экране (словарь показа), файлы данных игры — почти без правок.
    #: Для игры, которая после русификации перестала работать. None — как в прошлый раз для этой игры
    safe_mode: Optional[bool] = None


@dataclass
class PipelineResult:
    engine_title: str = ""
    detection_details: str = ""
    game_title: str = ""
    total_lines: int = 0
    translated_lines: int = 0
    failed_lines: int = 0
    skipped_lines: int = 0
    from_memory: int = 0
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    instructions: List[str] = field(default_factory=list)
    success: bool = False
    cancelled: bool = False
    injected: bool = False
    static_strings: Optional[int] = None  # только прямое внедрение Unity без загрузчика
    live: bool = False            # можно включить «живой» перевод (Unity)
    game_exe: str = ""
    #: Linux и Steam Deck: что вписать в «Параметры запуска» игры в Steam (BepInEx под Proton)
    launch_options: str = ""
    #: что нашлось в игре (:func:`found_summary`): строки, уникальные, слова, файлы, типы текста
    found: Dict[str, Any] = field(default_factory=dict)
    pending_lines: int = 0  # ещё не обработаны при отмене или прерывании

    def summary(self) -> str:
        lines = [f"Движок: {self.engine_title}" + (f" ({self.detection_details})" if self.detection_details else "")]
        if self.total_lines:
            lines.append(f"Строк: всего {self.total_lines}, переведено {self.translated_lines}, "
                         f"ошибок {self.failed_lines}, пропущено {self.skipped_lines}, "
                         f"в ожидании {self.pending_lines}")
        if self.errors:
            lines.append("Ошибки:")
            lines += [f"  - {e}" for e in self.errors]
        if self.warnings:
            lines.append("Предупреждения:")
            lines += [f"  - {w}" for w in self.warnings]
        if self.instructions:
            lines.append("Что дальше:")
            lines += [f"  - {i}" for i in self.instructions]
        if self.cancelled:
            lines.append("Остановлено. Прогресс сохранён — при следующем запуске перевод продолжится.")
        elif self.success:
            if self.static_strings is not None:
                lines.append(f"В файлы игры записано строк: {self.static_strings}. Загрузчик не установлен.")
            else:
                lines.append("Перевод установлен, можно запускать игру.")
        return "\n".join(lines)


def _fallback_translator(primary, lang: str = "en"):
    """Запасной переводчик для строк, которые не дались основному: машинный, если он уже скачан (и игра
    на английском — с других языков он не переводит)."""
    from ..translation import machine
    if isinstance(primary, machine.MachineTranslator) or not machine.is_installed() or lang != "en":
        return None
    return machine.MachineTranslator()


#: тип текста -> как назвать во фразе «что нашлось»
_KIND_WORDS = {"dialogue": "реплик", "narration": "описаний", "choice": "вариантов выбора", "ui": "надписей интерфейса",
               "character_name": "имён", "item_name": "названий предметов", "item_description": "описаний предметов",
               "system": "сообщений", "other": "прочего текста"}


def found_summary(project: TranslationProject) -> Dict[str, Any]:
    """Что нашлось в игре: строк, уникальных, слов (в китайском и японском — по два знака на слово), файлов,
    сколько каких типов текста (по уникальным строкам)."""
    from ..translation import lang, markup
    unique: Dict[str, Any] = {}
    files = set()
    for e in project.entries:
        unique.setdefault(e.source, e.kind)
        where = e.scene or (e.target_key or "").split("|", 1)[0]
        where = where.split(":", 1)[0]
        if where and where not in ("code", "code-template", "prefix") and not where.startswith("term"):
            files.add(where)
    words = 0
    for text in unique:
        p = markup.plain_text(text)
        words += len(re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.sub(lang.CJK_RE, " ", p)))
        words += (lang.cjk_letters(p) + 1) // 2
    kinds: Dict[str, int] = {}
    for kind in unique.values():
        key = getattr(kind, "value", str(kind))
        kinds[key] = kinds.get(key, 0) + 1
    return {"lines": len(project.entries), "unique": len(unique), "words": words, "files": len(files),
            "kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1]))}


def describe_found(found: Dict[str, Any]) -> str:
    """«Уникальных строк 5400, слов 61 000, файлов 12: реплик 3100, надписей интерфейса 900, …»."""
    def num(n: int) -> str:
        return f"{n:,}".replace(",", " ")
    head = (f"Уникальных строк {num(found.get('unique', 0))}, слов {num(found.get('words', 0))}"
            + (f", файлов {num(found['files'])}" if found.get("files") else ""))
    parts = [f"{_KIND_WORDS.get(k, k)} {num(n)}" for k, n in (found.get("kinds") or {}).items() if n]
    return head + (": " + ", ".join(parts[:6]) if parts else "")


def pick_samples(entries, src: str, count: int = 20, offset: int = 0) -> list:
    """Строки для пробного перевода: из разных мест игры (равномерно по её порядку) — в основном реплики и
    описания от четырёх слов, четверть — короткие надписи; без повторов, уже русского, названий. ``offset`` —
    другая выборка («Другие строки»): места сдвигаются."""
    from ..translation import filters, lang, markup
    seen = set()
    phrases, labels = [], []
    for e in entries:
        s = e.source
        if s in seen or not lang.translatable(s, src) or markup.is_cyrillic(s) or filters.is_brand(s):
            continue
        seen.add(s)
        p = markup.plain_text(s)
        words = lang.cjk_letters(p) // 2 if lang.cjk_text(p) else len(p.split())
        if 4 <= words <= 40:
            phrases.append(e)
        elif words and len(p.strip()) <= 40:
            labels.append(e)

    shift = (offset * 0.618) % 1.0

    def spread(items: list, n: int) -> list:
        if n <= 0 or not items:
            return []
        step = len(items) / n
        return [items[int((i + shift) * step) % len(items)] for i in range(min(n, len(items)))]
    n_labels = min(len(labels), max(1, count // 4))
    return spread(phrases, count - n_labels) + spread(labels, count - min(len(phrases), count - n_labels))


#: отметка в папке проекта: для игры выбран безопасный режим
SAFE_MODE_FILE = "safe_mode"


def _previous_safe_mode(work_dir: Path) -> bool:
    """Безопасный режим, выбранный для этой игры раньше: «Переустановить» после обновления его не сбрасывает."""
    return (Path(work_dir) / SAFE_MODE_FILE).is_file()


def remember_safe_mode(work_dir: Path, on: bool) -> None:
    f = Path(work_dir) / SAFE_MODE_FILE
    try:
        if on:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("1", encoding="utf-8")
        elif f.is_file():
            f.unlink()
    except OSError as exc:
        log.warning("Отметка безопасного режима не сохранена: %s", exc)


#: подсказка после русификации, которая правила файлы данных игры
SAFE_MODE_TIP = ("Если после русификации игра ведёт себя странно (не грузится уровень, не открывается дверь, "
                 "пропали кнопки или пункты меню) — в «Мои игры» откройте игру и нажмите «Безопасный режим»: "
                 "перевод останется на экране, а данные игры, по которым она что-то ищет, — английскими.")


class _NothingToTranslate(Exception):
    """Заранее переводить нечего (движок переводит в рантайме)."""


def project_dir(game_dir: Path) -> Path:
    """Папка проекта перевода игры (в данных программы, а не рядом с игрой)."""
    game_dir = Path(game_dir).resolve()
    slug = re.sub(r"[^\w\-]+", "_", game_dir.name, flags=re.UNICODE).strip("_")[:40] or "game"
    digest = hashlib.sha1(str(game_dir).lower().encode("utf-8")).hexdigest()[:8]
    return paths.sub("projects") / f"{slug}-{digest}"


class Pipeline:
    """Оркестратор всего процесса русификации."""

    def __init__(self, translator: Translator, options: Optional[PipelineOptions] = None,
                 on_event: Optional[EventFn] = None, cancel: Optional[threading.Event] = None):
        self.translator = translator
        self.options = options or PipelineOptions()
        self._on_event = on_event or (lambda ev: None)
        self.cancel = cancel or threading.Event()

    # ---------- события ----------

    def emit(self, **event: Any) -> None:
        try:
            self._on_event(event)
        except Exception:  # noqa: BLE001
            log.debug("обработчик событий упал", exc_info=True)

    def stage(self, sid: str) -> None:
        self.emit(type="stage", id=sid, title=STAGES[sid])
        log.info("== %s", STAGES[sid])

    def info(self, message: str, level: str = "info") -> None:
        self.emit(type="log", level=level, message=message)
        getattr(log, "warning" if level == "warning" else "error" if level == "error" else "info")(message)

    # ---------- полный прогон ----------

    def run(self, game_dir: Path, work_dir: Optional[Path] = None) -> PipelineResult:
        result = PipelineResult()
        game_dir = Path(game_dir).resolve()
        work_dir = Path(work_dir) if work_dir else project_dir(game_dir)

        # 1. движок
        self.stage("detect")
        try:
            plugin, det = detect_engine(game_dir)
        except EngineNotDetectedError as exc:
            result.errors.append(str(exc))
            return result
        result.engine_title = det.engine_name or plugin.title
        result.detection_details = det.details
        result.warnings.extend(det.notes)
        self.info(f"Движок: {result.engine_title}" + (f" — {det.details}" if det.details else ""))
        plugin.status = lambda msg, frac=None: self.emit(type="status", message=msg, fraction=frac)
        plugin.cancel = self.cancel

        # 2. вернуть оригиналы, если игру уже русифицировали
        self.stage("prepare")
        previous = GameBackup(game_dir)
        if previous.exists or previous.pending or previous.manifest_path.exists():
            from .restore import restore_backups
            try:   # найденное во время игры — в проект: откат удалит его вместе с файлами русификатора
                n = plugin.harvest_live(game_dir, work_dir)
                if n:
                    self.info(f"Строк, найденных во время игры: {n} — войдут в словарь")
            except Exception as exc:  # noqa: BLE001
                log.warning("найденное во время игры не сохранено: %s", exc)
            self.info("Игра уже русифицирована — возвращаю оригинальные файлы перед новым проходом")
            try:
                restore_backups(game_dir)
            except OSError as exc:
                result.errors.append(f"Не удалось вернуть оригиналы перед переводом: {exc}")
                return result
        project = TranslationProject(game_dir, plugin.engine_id, work_dir)
        project.backup = GameBackup(game_dir)
        safe = self.options.safe_mode
        if safe is None:
            safe = _previous_safe_mode(work_dir)
        else:
            remember_safe_mode(work_dir, safe)
        if safe:
            project.meta["safe_mode"] = True
            self.info("Безопасный режим: перевод — только на экране, данные игры почти не меняются")
        try:
            prepared = plugin.pre_extract(game_dir, project)
        except Exception as exc:  # noqa: BLE001
            log.warning("pre_extract упал: %s", exc)
            prepared = None
        effective_dir = Path(prepared) if prepared else game_dir
        project.meta["effective_game_dir"] = str(effective_dir)
        project.meta["detection_details"] = det.details

        # 3. текст
        self.stage("extract")
        try:
            extraction = plugin.extract(effective_dir, project)
        except Exception as exc:  # noqa: BLE001
            log.exception("Извлечение упало")
            result.errors.append(f"Не удалось извлечь текст из игры: {exc}")
            return self._finish(result, project, plugin, save=False)
        project.warnings.extend(extraction.warnings)
        result.game_title = str(project.meta.get("game_title") or game_dir.name)
        if not project.entries and not plugin.runtime_translation:
            result.errors.append("В игре не найден текст для перевода — ничего не изменено.")
            result.warnings.extend(project.warnings)
            return self._finish(result, project, plugin, save=False)
        self._source_language(project)
        self._translator_for_language(project.meta.get("source_lang") or "en")
        result.found = found_summary(project)
        self.info(f"Найдено строк: {len(project.entries)}")
        self.info(describe_found(result.found))
        # Compare the loaded model, not a provisional cache ID. Keep the
        # previous project intact if extraction or model preparation fails.
        memory = None
        checkpointed = False
        try:
            src = project.meta.get("source_lang") or "en"
            if project.entries:
                self._prepare_translator(src)
            self._merge_previous(project, work_dir)
            try:
                project.save()
            except (OSError, MemoryError) as exc:
                detail = "не хватает оперативной памяти" if isinstance(exc, MemoryError) else str(exc)
                result.errors.append(f"Не удалось сохранить проект до перевода. Причина — {detail}.")
                return self._finish(result, project, plugin, save=False)
            checkpointed = True
            if not project.entries:
                raise _NothingToTranslate()
            if self.options.use_memory:
                try:
                    memory = TranslationMemory(paths.cache_dir() / "translations.db")
                except Exception as exc:  # noqa: BLE001
                    log.warning("Память переводов недоступна: %s", exc)
            self.stage("translate")
            service = TranslationService(
                self.translator, memory, cancel=self.cancel, fallback=_fallback_translator(self.translator, src),
                on_progress=lambda d, t, m: self.emit(type="progress", done=d, total=t, message=m))
            stats = service.run(project)
            result.from_memory = stats.from_memory
            if stats.failed:
                project.warnings.append(
                    f"После повторной попытки осталось непереведённых строк: {stats.failed}. "
                    "Они останутся на исходном языке. Примеры: "
                    + "; ".join(f"«{s}»" for s in stats.failed_examples[:5]))
            if stats.shortened:
                project.warnings.append(f"{stats.shortened} строк длиннее места в интерфейсе — сокращены.")
        except _NothingToTranslate:
            pass  # движок переводит в рантайме — сразу внедряем
        except TranslationCancelled:
            result.cancelled = True
            return self._finish(result, project, plugin, save=checkpointed)
        except TranslatorError as exc:
            result.errors.append(str(exc))
            return self._finish(result, project, plugin, save=checkpointed)
        except Exception as exc:  # noqa: BLE001
            if exc.__class__.__name__ == "Cancelled":
                result.cancelled = True
            else:
                log.exception("Перевод упал")
                if isinstance(exc, MemoryError):
                    result.errors.append("Недостаточно оперативной памяти для перевода. "
                                         "Закройте лишние приложения и повторите запуск.")
                else:
                    result.errors.append(f"Перевод прерван ошибкой: {str(exc) or type(exc).__name__}")
            return self._finish(result, project, plugin, save=checkpointed)
        finally:
            try:
                self.translator.close()
            except Exception:  # noqa: BLE001
                pass
            if memory is not None:
                memory.close()

        # 6. внедрение
        self.stage("inject")
        try:
            # до снимка в конце русификация «не закончена»: закрыли программу посреди внедрения — «Мои игры»
            # не скажут «Игра на русском», а предложат дописать перевод
            if project.backup is not None:
                project.backup.begin()
        except Exception as exc:  # noqa: BLE001
            project.errors.append(f"Не удалось начать резервирование файлов игры: {exc}")
            return self._finish(result, project, plugin)
        try:
            plugin.inject(effective_dir, project)
            result.injected = True
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, (net.Cancelled, TranslationCancelled)):
                result.cancelled = True
            else:
                log.exception("Внедрение перевода упало")
                project.errors.append(f"Внедрение перевода не удалось: {exc}")
            from .restore import restore_backups
            try:
                _, notes = restore_backups(game_dir)
                for message in notes:
                    self.info(message)
            except Exception as restore_error:  # noqa: BLE001
                log.exception("Откат не завершён")
                project.errors.append(f"Откат не завершён: {restore_error}. Проверьте резервную копию игры.")
                result.cancelled = False
            return self._finish(result, project, plugin)

        # 7. шрифт
        self.stage("font")
        self._install_font(plugin, effective_dir, project)
        try:   # состояние после русификации — «Мои игры» по нему видят, что обновление затёрло перевод
            st = project.stats()
            project.backup.snapshot({"translator": project.meta.get("translator", ""),
                                     "date": time.strftime("%Y-%m-%d %H:%M"),
                                     "translated": st["translated"] + st["approved"], "total": st["total"]})
        except Exception as exc:  # noqa: BLE001
            project.errors.append(f"Не удалось завершить запись манифеста резервной копии: {exc}")
        return self._finish(result, project, plugin)

    # ---------- пробный перевод ----------

    def preview(self, game_dir: Path, count: int = 20, work_dir: Optional[Path] = None,
                offset: int = 0) -> Dict[str, Any]:
        """Пробный перевод до русификации: найти текст игры и перевести выбранным способом ``count`` строк из
        разных мест (реплики, описания, интерфейс) — оценить качество, не переводя всю игру. Игра не меняется:
        текст берётся из прошлого проекта (у русифицированной игры файлы уже русские) или извлекается во
        временную папку. Переводы остаются в памяти — полный перевод тем же способом их не повторит."""
        import tempfile
        from ..translation import edges, filters, lang, markup
        game_dir = Path(game_dir).resolve()
        work_dir = Path(work_dir) if work_dir else project_dir(game_dir)
        self.stage("detect")
        plugin, det = detect_engine(game_dir)
        plugin.status = lambda msg, frac=None: self.emit(type="status", message=msg, fraction=frac)
        plugin.cancel = self.cancel
        project = None
        if (work_dir / TranslationProject.PROJECT_FILE).is_file():
            try:
                project = TranslationProject.load(work_dir)
            except Exception as exc:  # noqa: BLE001
                log.info("прошлый проект не прочитан: %s", exc)
        tmp = None
        if project is None or not project.entries:
            if GameBackup(game_dir).exists:
                raise TranslatorError("Игра уже русифицирована, а её проекта перевода нет — сначала откатите "
                                      "русификацию.")
            self.stage("extract")
            tmp = tempfile.TemporaryDirectory(prefix="ru_preview_")
            project = TranslationProject(game_dir, plugin.engine_id, Path(tmp.name))
            project.backup = GameBackup(game_dir)
            prepared = plugin.pre_extract(game_dir, project)
            plugin.extract(Path(prepared) if prepared else game_dir, project)
            self._source_language(project)
        try:
            src = project.meta.get("source_lang") or lang.detect(e.source for e in project.entries)
            self._translator_for_language(src)
            found = describe_found(found_summary(project))
            samples = pick_samples(project.entries, src, count, offset)
            if not samples:
                raise TranslatorError("В игре не нашлось текста для пробного перевода.")
            self._prepare_translator(src)
            self.stage("translate")
            glossary = {**project.glossary, **project.forced_glossary}
            context = getattr(self.translator, "term_context", None)
            forced = {e.id: value for e in samples if (value := project.forced_glossary.get(e.source.strip()))}
            todo = [e for e in samples if e.id not in forced]
            done = dict(forced)
            step = max(1, self.translator.max_batch_items)
            for i in range(0, len(todo), step):
                if self.cancel.is_set():
                    break
                self.emit(type="progress", done=i, total=len(todo), message=f"Пробный перевод: {i} из {len(todo)}")
                done.update(self.translator.translate(todo[i:i + step], dict(glossary)) or {})
            pairs, keep = [], {}
            for e in samples:
                tr = done.get(e.id)
                why = None
                if tr:
                    tr = markup.normalize_layout(e.source, tr)
                    tr, why = edges.check(e.source, tr, e.speaker, src)
                    if tr and e.id not in forced and edges.unchanged_action(e.source, tr, src):
                        tr, why = None, "ответ совпадает с оригиналом"
                    if tr and not markup.same_markup(e.source, tr):
                        tr, why = None, "потеряна разметка"
                    if tr:
                        tr = edges.fix(e.source, tr)
                        if e.id not in forced:
                            stamp = context(e.source, glossary) if context else ""
                            keep[memory_key(self.translator, e, stamp)] = tr
                pairs.append({"source": e.source, "translation": tr or "", "problem": "" if tr else
                              (why or "переводчик не ответил"), "kind": getattr(e.kind, "value", str(e.kind))})
            self._remember(keep)
            return {"pairs": pairs, "lang": src, "lang_name": lang.name(src, 1), "found": found,
                    "translator": self.translator.title}
        finally:
            try:
                self.translator.close()
            except Exception:  # noqa: BLE001
                pass
            if tmp is not None:
                tmp.cleanup()

    def _remember(self, pairs: Dict[Any, str]) -> None:
        """Переводы пробного прохода — в память переводов (полный перевод их не повторит)."""
        if not pairs or not self.options.use_memory:
            return
        try:
            memory = TranslationMemory(paths.cache_dir() / "translations.db")
            try:
                by_ns: Dict[str, Dict[Any, str]] = {}
                for key, tr in pairs.items():
                    by_ns.setdefault(self.translator.memory_ns(key[0]), {})[key] = tr
                for ns, part in by_ns.items():
                    memory.put_many(ns, part)
            finally:
                memory.close()
        except Exception as exc:  # noqa: BLE001
            log.info("пробные переводы не запомнены: %s", exc)

    # ---------- помощники ----------

    def _prepare_translator(self, src: str) -> None:
        self.stage("translator")
        if not self.translator.supports(src):
            from ..translation import lang
            raise TranslatorError(
                f"Игра на {lang.name(src, 3)} языке, а {self.translator.title.lower()} — только с "
                "английского. Выберите нейросеть — облачную (DeepSeek и другие) или на вашем ПК: она "
                f"переводит и с {lang.name(src, 2)}.")
        self.translator.source_lang = src
        self.translator.for_batch()
        self.translator.prepare(lambda msg, frac=None: self.emit(type="status", message=msg, fraction=frac),
                                self.cancel)

    def _source_language(self, project: TranslationProject) -> None:
        """Язык оригинала (``translation.lang``). Строки другого письма — другие языки игры (китайская
        локализация рядом с английской, «日本語» в выборе языка), а не её текст: в перевод они не идут."""
        from ..translation import lang
        # Служебные диалоги движка бывают длиннее всего сценария короткой игры.
        # Они тоже переводятся, но не должны определять язык её реплик.
        sample = [e.source for e in project.entries if not (e.notes or {}).get("engine_text")]
        if len(sample) < 3 or sum(map(len, sample)) < 32:
            sample = [e.source for e in project.entries]
        src = lang.detect(sample)
        project.meta["source_lang"] = src
        before = len(project.entries)
        project.entries = [e for e in project.entries
                           if lang.translatable(e.source, src) or not lang.has_cjk(e.source)]
        if src != "en":
            self.info(f"Язык оригинала: {lang.name(src, 1)}")
        project.meta["language_excluded"] = before - len(project.entries)
        if before != len(project.entries):
            self.info(f"Вне выбранного языка ({src}) осталось строк: {before - len(project.entries)}")

    def _translator_for_language(self, src: str) -> None:
        """Игра не на английском, а выбран OPUS-MT (он только с английского): машинный перевод делает
        Hy-MT2 — он знает 33 языка. Раньше русификация останавливалась с просьбой выбрать нейросеть."""
        if self.translator.supports(src):
            return
        alt = getattr(self.translator, "for_language", None)
        other = alt(src) if alt is not None else None
        if other is None:
            return
        from ..translation import lang
        self.info(f"Игра на {lang.name(src, 3)} языке — переводит Hy-MT2: OPUS-MT понимает только английский")
        try:
            self.translator.close()
        except Exception:  # noqa: BLE001
            pass
        self.translator = other

    def _merge_previous(self, project: TranslationProject, work_dir: Path) -> None:
        # переводы прошлого прохода берём, только если переводил тот же способ и та же модель:
        # сменили машинный перевод на нейросеть — значит, хотят перевести заново и лучше
        translator_id = f"{type(self.translator).__name__}:{self.translator.cache_id}"
        project.meta["translator"] = translator_id
        project.meta["rules"] = self.translator.rules_version()
        if not (work_dir / TranslationProject.PROJECT_FILE).exists():
            return
        try:
            old = TranslationProject.load(work_dir)
        except Exception as exc:  # noqa: BLE001
            log.warning("Старый проект не прочитан: %s", exc)
            return
        if old.engine != project.engine:
            return
        manual_only = (old.meta.get("translator", translator_id) != translator_id
                       and not self.options.reuse_translations)
        if manual_only:
            self.info("Способ перевода изменился. Сохраняем ручные правки и официальный перевод")
        n = project.merge_translations(old, manual_only=manual_only)
        from ..translation.markup import normalize_layout, same_markup
        from .universal import EntryStatus
        from ..translation.filters import is_transliteration
        from ..translation import edges, keys
        from ..translation.length import over_limit, was_trimmed
        version = self.translator.rules_version()
        old_version = int(old.meta.get("rules", 0) or 0)
        from ..translation import filters
        for e in project.entries:        # переводы прошлых версий программы — к нынешним правилам
            if not e.translation:
                continue
            if (e.notes.get("edited") or e.notes.get("official")) and same_markup(e.source, e.translation):
                continue
            if filters.is_brand(e.source) and not (e.notes or {}).get("edited"):
                e.translation, e.status = None, EntryStatus.SKIPPED  # «English» в выборе языка — как в игре
                n -= 1
                continue
            if not project.forced_glossary.get(e.source.strip()):
                unchanged = edges.unchanged_action(e.source, e.translation, project.meta.get("source_lang") or "en")
                if unchanged:
                    e.translation, e.status = None, EntryStatus.NEW
                    if unchanged == "skip":
                        e.status = EntryStatus.SKIPPED
                        e.notes["translation_origin"] = "unchanged"
                    n -= 1
                    continue
            if keys.stale(e.source, e.translation):
                e.translation, e.status = None, EntryStatus.NEW      # клавиши — по правилу, не из прошлого
                n -= 1
                continue
            if old_version < version and self.translator.redo(e.source, e.translation, old_version):
                e.translation, e.status = None, EntryStatus.NEW      # правила изменились — переводится заново
                n -= 1
                continue
            if was_trimmed(e.source, e.translation) or over_limit(e, e.translation):
                # обрезан прошлым жёстким лимитом или длиннее места оригинала — переводится заново
                # (из памяти, с сокращением под место)
                e.translation, e.status = None, EntryStatus.NEW
                n -= 1
                continue
            checked, why = edges.check(e.source, e.translation, e.speaker, project.meta.get("source_lang") or "en")
            if not why and not same_markup(e.source, normalize_layout(e.source, e.translation)):
                why = "разметка не совпадает"                         # правила разметки уточнились
            if why:                                                   # мусор вместо перевода — заново
                e.translation, e.status = None, EntryStatus.NEW
                n -= 1
                continue
            e.translation = edges.fix(e.source, checked)              # кавычки и маркеры — как в оригинале
            if is_transliteration(e.source, e.translation):           # «DAP» → «ДАП»: остаётся как в игре
                e.translation, e.status = None, EntryStatus.SKIPPED
                n -= 1
                continue
            e.translation = normalize_layout(e.source, e.translation)
        if n:
            self.info(f"Продолжаю прошлую работу: {n} строк уже переведено")

    def _install_font(self, plugin: EnginePlugin, game_dir: Path, project: TranslationProject) -> None:
        font = self.options.font_path
        if font is None:
            from ..fonts.library import ensure_font
            try:
                font = ensure_font()
            except Exception as exc:  # noqa: BLE001
                log.info("Шрифт из библиотеки недоступен: %s", exc)
        try:
            ok = plugin.install_font(game_dir, project, Path(font) if font else None)
            if ok is False:
                project.warnings.append("Кириллический шрифт подключить автоматически не удалось — "
                                        "если вместо букв квадратики, см. раздел «Шрифты» в README.")
        except Exception as exc:  # noqa: BLE001
            log.exception("Шрифт")
            project.warnings.append(f"Не удалось подключить шрифт: {exc}")

    def _finish(self, result: PipelineResult, project: TranslationProject, plugin: EnginePlugin,
                save: bool = True) -> PipelineResult:
        st = project.stats()
        result.total_lines = st["total"]
        result.translated_lines = st["translated"] + st["approved"]
        result.skipped_lines = st["skipped"]
        result.failed_lines = st["failed"] + (st["new"] if result.injected else 0)
        result.pending_lines = 0 if result.injected else st["new"]
        result.warnings.extend(w for w in project.warnings if w not in result.warnings)
        result.errors.extend(project.errors)
        if result.injected:
            if project.meta.get("unity_bepinex_blocked"):
                result.static_strings = (project.meta.get("unity_direct") or {}).get("strings")
            result.instructions = plugin.post_inject_instructions()
            if not project.meta.get("safe_mode") and getattr(plugin, "supports_safe_mode", False):
                result.instructions.append(SAFE_MODE_TIP)
            result.launch_options = getattr(plugin, "steam_launch_options", lambda: "")()
            result.live = plugin.supports_live
            result.game_exe = str((project.meta.get("unity") or {}).get("exe") or "")
        result.success = result.injected and not result.errors and (
            result.translated_lines > 0 or plugin.runtime_translation)
        project.meta["last_result"] = {"success": result.success, "translated": result.translated_lines,
                                       "failed": result.failed_lines, "pending": result.pending_lines}
        if save:
            try:
                project.save()
            except (OSError, MemoryError) as exc:
                detail = "не хватает оперативной памяти" if isinstance(exc, MemoryError) else str(exc)
                log.warning("Проект не сохранён: %s", detail)
                result.warnings.append(f"Последний прогресс не сохранён. Причина — {detail}.")
        return result
