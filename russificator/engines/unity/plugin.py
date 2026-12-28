"""Плагин движка Unity.

Перевод подставляется в рантайме через BepInEx + XUnity.AutoTranslator
(см. ``xunity.py``) — так переводится любой текст игры, включая собранный
кодом на лету, в Mono- и IL2CPP-сборках, без правки файлов игры.

Извлечение (``extract.py``) собирает всё, что видно статически, чтобы
перевести это заранее, пачками и с контекстом: компоненты текста в сценах
и ассетах, поля скриптов, строки из кода. Остальное доводится «живым»
переводом: ярлык «Играть на русском» в папке игры запускает игру вместе с
сервером перевода (или пока открыта программа).

Страницы встроенного браузера (ZFBrowser) рисует Chromium, а не Unity, —
их XUnity не видит, поэтому они переводятся прямо в пакете ресурсов.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from ...core.plugin_api import Detection, EnginePlugin, ExportPlan
from ...core.universal import EntryStatus, ExtractionResult, TextKind, TranslationProject
from . import detect as _detect
from . import extract as _extract
from . import tmp_cyrillic as _tmp
from . import xunity, zfbrowser

def _character_label(parts: List[str], text: str) -> bool:
    """Require both a typed name field and an exact identity on its owning button."""
    if len(parts) < 2 or not re.fullmatch(r"[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3}", text):
        return False
    kind = re.fullmatch(r"(character|player|hero|actor|student|npc|fighter)name(?:text|txt)?(?: \(\d+\))?", parts[-1])
    return bool(kind and parts[-2] == kind[1] + "button" + text.casefold().replace(" ", ""))


def annotate_ui_roles(entries, ui: List[dict]) -> None:
    """Infer a role only when all indexed uses of a literal agree.

    XUnity's dictionary is keyed by source, not by component. Treat a single
    unclassified path as a conflict. Run after reading the extraction cache too.
    """
    roles: Dict[str, set] = {}
    for item in ui:
        text = item.get("text")
        if not text:
            continue
        parts = [part.strip().casefold() for part in str(item.get("path") or "").split("/")]
        leaf = parts[-1]
        role = ""
        # A standalone year and rights-holder label is an attribution,
        # even if it lives on the main menu rather than the credits panel.
        if re.fullmatch(r"(?:©|\([cC]\))\s*(?:19|20)\d{2}(?:[-–—]\d{2}(?:\d{2})?)? +"
                        r"(?=.{1,64}$)(?:[A-Z]\. |[A-Z][\w'-]* (?:& )?){0,6}[A-Z][\w'-]*", text):
            role = "credit_name"
        elif any(part in ("credits", "credits panel", "creditspanel", "authors") for part in parts[:-1]):
            if leaf in ("name", "author", "authorname", "creditname", "artistname", "nametxt", "nametext"):
                if len(text) <= 80 and not any(ch in text for ch in "\r\n<>{}[]="):
                    role = "credit_name"
            elif text.casefold() in ("art", "code", "audio", "graphics", "music", "programming", "design"):
                role = "credit_role"
        elif _character_label(parts, text):
            role = "character_name"
        elif text == "MAX" and leaf in ("price", "pricetext", "pricetxt", "leveltext", "leveltxt", "valuetext"):
            role = "limit"
        roles.setdefault(text, set()).add(role)
    for entry in entries:
        if entry.kind != TextKind.UI:
            continue
        found = roles.get(entry.source)
        if found and len(found) == 1 and "" not in found:
            entry.notes["ui_role"] = next(iter(found))


PAGE_PREFIX = "zfb:"

log = logging.getLogger("russificator.unity")


#: игра на нескольких языках (таблицы Unity Localization): меню русское на любом из них, а реплики и прочий
#: текст переведены с английского — Mad Island на русской Windows стартует по-японски
#: Proton (Linux, Steam Deck) берёт загрузчик BepInEx из папки игры только с этим разрешением
PROTON_LAUNCH_OPTIONS = 'WINEDLLOVERRIDES="winhttp=n,b" %command%'

LANGUAGE_TIP = ("Игра знает несколько языков. Если она запустилась не на английском — выберите English в её "
                "настройках: перевод сделан с английского текста.")


class UnityPlugin(EnginePlugin):
    engine_id = "unity"
    title = "Unity"
    runtime_translation = True   # перевод работает и без заранее найденных строк
    supports_live = True         # можно доводить перевод «на лету»
    supports_safe_mode = True    # перевод только через XUnity, без правки данных игры

    def detect(self, game_dir: Path) -> Detection:
        conf, details, notes = _detect.detect(Path(game_dir))
        return Detection(confidence=conf, engine_name=self.title, details=details, notes=notes)

    def extract(self, game_dir: Path, project: TranslationProject) -> ExtractionResult:
        game = _detect.inspect(Path(game_dir))
        if game is None:
            return ExtractionResult([], warnings=["Папка *_Data не найдена."])
        project.meta["unity"] = {"backend": game.backend, "arch": game.arch, "version": game.version,
                                 "exe": str(game.exe) if game.exe else ""}
        self._injected_exe = str(game.exe) if game.exe and game.exe.suffix.lower() == ".exe" else ""
        if game.exe:
            project.meta["game_title"] = game.exe.stem
        from . import extract_cache
        key = extract_cache.fingerprint(game)
        cached = extract_cache.load(project.work_dir, key)
        if cached is not None:              # файлы игры и программа те же: извлекать заново незачем (issue #6)
            entries, warnings, collected = cached
            self.status("Текст игры уже извлечён — беру из прошлого запуска", None)
            log.info("Unity: извлечение из кеша (%d строк)", len(entries))
        else:
            entries, warnings, col = _extract.extract_all(game, self.status)
            collected = {"font_files": [str(p) for p in col.font_files], "text_files": sorted(col.text_files),
                         "ui": col.ui, "prefixes": col.prefixes}
            extract_cache.save(project.work_dir, key, entries, warnings, collected)
        entries += self._live_entries(project, {e.source for e in entries})
        project.meta["unity_font_files"] = list(collected.get("font_files") or [])
        project.meta["unity_text_files"] = list(collected.get("text_files") or [])
        project.meta["unity_ui"] = list(collected.get("ui") or [])
        project.meta["unity_prefixes"] = list(collected.get("prefixes") or [])
        annotate_ui_roles(entries, project.meta["unity_ui"])
        for e in entries:
            project.add_entry(e)
        if not entries:
            warnings.append("Заранее текст найти не удалось. Перевод при показе зависит от совместимости игры.")
        return ExtractionResult(entries, warnings=warnings)

    def harvest_live(self, game_dir: Path, work_dir: Path) -> int:
        from . import coverage
        return coverage.harvest(Path(game_dir), Path(work_dir))

    @staticmethod
    def _live_entries(project: TranslationProject, known: set) -> List:
        """Строки, которые игра показала во время прошлых сеансов, а поиск не нашёл: они входят в словарь
        (и в русификатор «для друзей», где живого перевода нет)."""
        from ...core.universal import Entry, TextKind
        from . import coverage
        out = []
        for text, rec in coverage.load_found(project.work_dir).items():
            if text in known or not coverage.worth_translating(text, str(rec.get("translation", ""))):
                continue
            key = _extract.text_key(text)
            out.append(Entry(id=key, source=text, kind=TextKind.OTHER, target_key=key, scene="live", max_length=None))
        if out:
            project.meta["unity_live_found"] = len(out)
        return out

    def inject(self, game_dir: Path, project: TranslationProject) -> None:
        game = _detect.inspect(Path(game_dir))
        if game is None or game.exe is None:
            raise RuntimeError("Не найден .exe игры — перевод Unity-игр поддерживается для Windows-версий.")
        backup = project.backup
        self._il2cpp = game.backend == "il2cpp"
        from . import unitypy_io
        unitypy_io.use_game_version(game.version)
        # BepInEx в игре не работает (урезанные библиотеки, Unity 6.3+, зашифрованный код) — только правка
        # файлов и живой перевод поверх экрана
        blocker = xunity.bepinex_blocker(game)
        self._bepinex = not blocker
        self.supports_live = not blocker
        self.supports_safe_mode = not blocker
        project.meta["unity_bepinex_blocked"] = bool(blocker)
        if blocker:
            project.warnings.append(blocker)
        else:
            for note in xunity.install(game, backup, self.status, self.cancel):
                project.warnings.append(note)
        done = [e for e in project.entries
                if e.translation and e.status in (EntryStatus.TRANSLATED, EntryStatus.APPROVED)]
        pairs = {e.source: e.translation for e in done if not e.target_key.startswith(PAGE_PREFIX)}
        pages = [e for e in done if e.target_key.startswith(PAGE_PREFIX)]

        # шрифты: дорисовать кириллицу во все TMP-шрифты игры и проверить результат
        self.status("Проверка шрифтов на кириллицу…", None)
        font_files = [Path(p) for p in project.meta.get("unity_font_files", []) if Path(p).is_file()]
        problems: List[str] = []
        reports: List[_tmp.FontReport] = []
        variants = xunity.case_variants(pairs)          # «TOM» → «ТОМ»: буквы капсом тоже нужны шрифтам
        if font_files:
            gen = _extract._typetree_generator(game, [])
            reports, problems = _tmp.fix_game(font_files, gen, list(pairs.values()) + list(variants.values()),
                                              backup, self.status)
            project.meta["unity_fonts"] = [{"file": r.file, "name": r.name, "added": r.added, "error": r.error}
                                           for r in reports]
        fixed = sum(1 for r in reports if r.added)
        if fixed:
            names = ", ".join(sorted({r.name for r in reports if r.added})[:8])
            project.warnings.append(f"Шрифтам игры без кириллицы дорисованы русские буквы ({fixed}): {names}.")
        project.warnings.extend(problems)
        if not blocker:
            self._write_xunity(game, project, pairs, variants, reports, problems)
        # фразы — прямо в данные игры: их увидят и компоненты, которых XUnity не знает (UTAGE и пр.)
        self.status("Перевод в данных игры…", None)
        try:
            from . import direct
            # строки «только для словаря» (найдены по смелым признакам) в данные игры не вписываются
            display_only = {e.source for e in project.entries if (e.notes or {}).get("display_only")}
            text_files = project.meta.get("unity_text_files")
            from ...translation import refs as _refs
            # безопасный режим (игра сломалась после русификации): при работающем XUnity в данные не пишется
            # ничего — весь перевод на показе; без XUnity — только таблицы локализации и надписи компонентов
            safe = bool(project.meta.get("safe_mode"))
            if safe and not blocker:
                drep = direct.DirectReport()
            else:
                # A filename collision must not lend another font's metrics.
                widths = {}
                for report in reports:
                    if report.asset and not report.error:
                        widths[report.asset] = report.advances if report.asset not in widths else None
                drep = direct.apply(game, {s: t for s, t in pairs.items() if s not in display_only}, backup,
                                    self.status,
                                    bundles_with_text=set(text_files) if text_files is not None else None,
                                    runtime=not blocker, protected=_refs.protected(project.entries), safe=safe,
                                    caption_widths=widths)
            project.meta["unity_direct"] = {"files": drep.files, "strings": drep.strings,
                                            "ambiguous": drep.skipped_ambiguous, "other_locales": drep.other_locales,
                                            "protected": drep.protected, "safe": safe}
            self._other_locales = drep.other_locales > 0
            if drep.errors:
                project.warnings.append("Часть файлов игры не изменена: " + "; ".join(drep.errors[:5]))
        except Exception as exc:  # noqa: BLE001
            if blocker:
                raise RuntimeError(f"Не удалось записать статический перевод: {exc}") from exc
            project.warnings.append(f"Прямой перевод в данных игры не выполнен: {exc}")
        project.meta["unity_backend"] = game.backend
        if not blocker:
            resized = xunity.write_resizer(game, backup,
                                           xunity.resize_rules(project.meta.get("unity_ui") or [], pairs))
            project.meta["unity_resized"] = resized
        if pages:
            self.status("Перевод страниц встроенного браузера…", None)
            project.meta["unity_pages"] = inject_pages(game, backup, pages)
        # плагин сам запускает доводку при любом запуске игры; без плагина — ярлык «Играть на русском»
        # (без BepInEx ярлыку нечего запускать: доводка идёт через XUnity)
        if blocker:
            written = project.meta["unity_direct"]["strings"]
            if not written and not project.meta.get("unity_pages"):
                raise RuntimeError("Загрузчик недоступен, статически не записано ни одной строки. "
                                   "Переводы сохранены в проекте.")
            project.warnings.append(
                f"Без загрузчика в файлы игры записано строк: {written}, страниц: "
                f"{project.meta.get('unity_pages', 0)}. Часть переведённого в проекте не попадёт на экран.")
        self._plugin = not blocker and xunity.plugin_installed(game)
        self._shortcut = None if self._plugin or blocker else self._make_shortcut(game, backup)

    def _write_xunity(self, game, project: TranslationProject, pairs: Dict[str, str], variants: Dict[str, str],
                      reports, problems: List[str]) -> None:
        """Настройки и словари XUnity.AutoTranslator и плагина русификатора."""
        backup = project.backup
        fallback = None
        if any(r.error for r in reports) or any("шрифты не исправлены" in p for p in problems):
            try:  # запасной вариант — готовый шрифт XUnity (есть для Unity 2018+)
                fallback = xunity.install_tmp_font(game, backup, self.status, self.cancel)
            except Exception as exc:  # noqa: BLE001
                log.warning("TMP-шрифт XUnity: %s", exc)
        partial = xunity.partial_translations_fit(pairs)
        usage = self._code_usage(game)
        compat = usage.getter_compatible
        project.meta["unity_callback_appends"] = usage.callback_appends
        if usage.callback_appends:
            # The game reads its own suffixed text. Partial matches could
            # otherwise feed Russian prefixes back into unfinished lines.
            partial = False
            log.info("Unity: %d callback appends, using complete text without the getter hook",
                     usage.callback_appends)
        imgui = usage.imgui_calls >= 3
        project.meta["unity_getter_compat"] = compat
        project.meta["unity_imgui"] = imgui
        source = project.meta.get("source_lang") or "en"
        xunity.write_config(game, backup, live=True, tmp_font=fallback, partial=partial, getter_compat=compat,
                            imgui=imgui, source=source, text_sources=pairs)
        if xunity.plugin_installed(game):
            from ...core import launcher
            # в Linux игра идёт через Proton: запустить оттуда программу для Linux плагин не сможет — перевод
            # берётся из словаря, без живого сервера
            server = launcher.serve_command(game.root) if sys.platform == "win32" else None
            xunity.write_plugin_config(game, backup, server, source=source)
        # своя разметка игры («&…», «[4…]», «[Token:…]»), которую игра перед показом делает тегами (issue #9)
        coded, markup_rules = xunity.markup_rules(pairs)
        project.meta["unity_markup_rules"] = len(markup_rules)
        rules = (xunity.prefix_rules(project.meta.get("unity_prefixes") or [], pairs) + markup_rules
                 + xunity.chat_rules() + xunity.template_rules(pairs) + xunity.number_rules() + xunity.label_rules()
                 + xunity.paragraph_rules())
        project.meta["unity_template_rules"] = len(rules)
        identities = [e.source for e in project.entries if e.status == EntryStatus.SKIPPED
                      and e.notes.get("ui_role") in ("credit_name", "character_name")]
        n = xunity.write_translations(game, backup, {**coded, **pairs, **variants, **xunity.template_fragments(pairs)},
                                      rules, identities=identities)
        project.meta["unity_static_translations"] = n

    @staticmethod
    def _code_usage(game):
        """Как код игры работает с текстом (печатная машинка, IMGUI) — по IL-коду сборок Mono."""
        from . import il_scan
        total = il_scan.TextUsage()
        if game.backend != "mono":
            return total
        for dll in _extract.game_assemblies(game):
            usage = il_scan.text_usage(dll)
            total.appends += usage.appends
            total.callback_appends += usage.callback_appends
            total.length_reveals += usage.length_reveals
            total.imgui_calls += usage.imgui_calls
        return total

    def _make_shortcut(self, game, backup):
        from ...core import launcher
        lnk = game.root / launcher.SHORTCUT_NAME
        if lnk.exists():
            backup.save_original(lnk)
        else:
            backup.track_new(lnk)
        ok = launcher.create_shortcut(lnk, game.root, game.exe, "Запуск игры с живым переводом (русификатор)")
        return lnk if ok else None

    def install_font(self, game_dir: Path, project: TranslationProject, font_path) -> bool:
        return True  # шрифты — через XUnity (fallback TMP) и системный fallback Unity, см. inject

    def export_plan(self, game_dir: Path, project: TranslationProject, credit: Optional[str]) -> ExportPlan:
        return _export_plan(self, game_dir, project, credit)

    def steam_launch_options(self) -> str:
        """Параметры запуска в Steam, без которых перевод не загрузится: в Linux и на Steam Deck игра для
        Windows работает через Proton, а он не берёт загрузчик BepInEx (winhttp.dll) из папки игры, пока это
        не разрешить явно. "" — ничего не нужно (Windows, перевод вписан в файлы, игра для Linux)."""
        if sys.platform == "win32" or getattr(self, "_bepinex", True) is False or not getattr(self, "_injected_exe", ""):
            return ""
        return PROTON_LAUNCH_OPTIONS

    def post_inject_instructions(self) -> List[str]:
        deck = self.steam_launch_options()
        tips = self._instructions()
        if deck:
            tips.insert(0, "Steam Deck и Linux: откройте свойства игры в Steam → «Общие» → «Параметры запуска» и "
                           f"вставьте: {deck}  Без этого Proton не загрузит модуль перевода (BepInEx) — "
                           "часть текста останется английской.")
        return tips

    def _instructions(self) -> List[str]:
        if getattr(self, "_bepinex", True) is False:
            return ["Перевод установлен только в файлы игры, без BepInEx. Запускайте игру как обычно.",
                    "Динамические надписи могут остаться на языке игры. Экранный перевод можно включить "
                    "отдельно на вкладке «Живой перевод»."] + (
                [LANGUAGE_TIP] if getattr(self, "_other_locales", False) else [])
        if sys.platform != "win32":
            # Linux и Steam Deck: перевод грузится вместе с игрой, но живого сервера рядом нет (Proton)
            first = ("Запускайте игру через Steam как обычно — перевод загрузится вместе с ней. Строки, которых нет "
                     "в словаре перевода (их код игры собирает на лету), останутся английскими: перевод на лету "
                     "пока есть только в Windows.")
        elif getattr(self, "_plugin", False) or not getattr(self, "_il2cpp", False):
            first = ("Запускайте игру как обычно (Steam, ярлык, exe): живой перевод текста, который игра "
                     "собирает на лету, включится сам. Не перемещайте и не удаляйте папку русификатора — "
                     "игра запускает его оттуда. Переведённое запоминается.")
        elif getattr(self, "_shortcut", None):
            first = ("Запускайте игру ярлыком «Играть на русском» в папке игры: вместе с игрой включится "
                     "живой перевод текста, который игра собирает на лету. Переведённое запоминается.")
        else:
            first = ("Текст, который игра собирает на лету, переводится, пока русификатор открыт "
                     "(«Живой перевод»). Переведённое запоминается — потом программа не нужна.")
        tips = [
            first,
            "Первый запуск может быть чуть дольше — загружается модуль перевода.",
            "В игре Alt+T переключает оригинал/перевод.",
        ]
        if getattr(self, "_il2cpp", False):
            tips.insert(1, "IL2CPP-игра: первый запуск с BepInEx занимает 1–5 минут и требует интернет — это один раз.")
        if getattr(self, "_other_locales", False):
            tips.append(LANGUAGE_TIP)
        return tips


def _prepared_cache(path: Path) -> tuple[bytes, int]:
    """Repair only structurally invalid values in the exported copy of a runtime cache."""
    from ...translation.keys import restore_id_panel

    raw = path.read_bytes()
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    lines = raw[len(bom):].splitlines(keepends=True)
    changed = 0
    for index, line in enumerate(lines):
        if b":" not in line or b"\\n" not in line or line.lstrip().startswith((b"//", b'r:"', b'sr:"')):
            continue
        body = line.rstrip(b"\r\n")
        try:
            pair = xunity.decode_line(body.decode("utf8"))
        except UnicodeDecodeError:
            continue
        if pair:
            updated = restore_id_panel(*pair)
            if updated != pair[1]:
                lines[index] = (xunity.encode(pair[0]) + "=" + xunity.encode(updated)).encode("utf8") + line[len(body):]
                changed += 1
    return bom + b"".join(lines), changed


def _export_plan(plugin: "UnityPlugin", game_dir: Path, project: TranslationProject,
                 credit: Optional[str]) -> ExportPlan:
    """Unity: копируются BepInEx, XUnity, словари и плагин; изменённые ассеты (шрифты, страницы
    браузера) — патчами. У друга нет программы, поэтому обращение к её серверу выключается,
    а если его версия игры другая и патч шрифта не встанет — выручит готовый TMP-шрифт XUnity."""
    from ...core import launcher
    root = Path(game_dir).resolve()
    game = _detect.inspect(root)
    plan = ExportPlan(method="files", optional_patches=True)
    plan.exclude = [launcher.SHORTCUT_NAME, "BepInEx/cache/*", "BepInEx/interop/*", "BepInEx/unity-libs/*",
                    "BepInEx/LogOutput.log*", "BepInEx/ErrorLog*", "BepInEx/DumpedAssemblies/*",
                    "BepInEx/Translation/*/Text/_Preprocessors*.log", "*.tmp", "*.rutmp"]
    if project.meta.get("unity_bepinex_blocked") or not (root / "BepInEx" / "core").is_dir():
        # BepInEx в игре не работает (xunity.bepinex_blocker): перевод только в файлах игры
        # Without the runtime dictionary, a skipped asset can mean no translation at all.
        plan.optional_patches = False
        plan.notes.append("Только перевод в файлах игры, без BepInEx. Динамические надписи могут остаться "
                          "на языке игры. Нужна совпадающая версия файлов.")
        return plan
    if game is not None and (problem := xunity.bepinex_blocker(game)):
        raise RuntimeError(f"Нельзя создать архив с этим загрузчиком. {problem} Повторите перевод без него.")
    from .coverage import LIVE_FILE
    cache = root / LIVE_FILE
    if cache.is_file():
        data, repaired = _prepared_cache(cache)
        if repaired:
            plan.replace[LIVE_FILE] = data
            plan.notes.append(f"В копии кэша восстановлены игровые идентификаторы в строках: {repaired}.")
    fonts_patched = any(f.get("added") for f in project.meta.get("unity_fonts") or [])
    fallback = None
    name = xunity.tmp_font_bundle(game) if game is not None else None
    if name and (root / name).is_file():
        if xunity.compatible_tmp_font(game, root / name):
            fallback = name
        else:
            plan.exclude.append(name)
    elif name and fonts_patched:
        try:
            f = xunity.tmp_font_file(game, plugin.status, plugin.cancel)
        except Exception as exc:  # noqa: BLE001
            log.warning("TMP-шрифт XUnity для архива не получен: %s", exc)
            f = None
        if f is not None:
            plan.extra[name] = f
            fallback = name
    if name and not fallback and (fonts_patched or name in plan.exclude):
        plan.notes.append("Для этой версии Unity нет проверенного резервного TMP-шрифта. "
                          "Если патчи шрифтов не установятся, часть букв может не отображаться.")
    ini = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
    if ini.is_file():
        text = ini.read_text(encoding="utf-8", errors="replace")
        plan.replace["BepInEx/config/AutoTranslatorConfig.ini"] = \
            xunity.config_for_friends(text, fallback).encode("utf-8")
    if (root / xunity.PLUGIN_CONFIG).is_file() or (game is not None and xunity.plugin_installed(game)):
        plan.replace[xunity.PLUGIN_CONFIG] = xunity.plugin_config_text(
            None, True, credit or "", source=project.meta.get("source_lang") or "en").encode("utf-8")
    plan.notes.append("Первый запуск игры после установки может быть на 10–30 секунд дольше — "
                      "загружается модуль перевода (BepInEx). Alt+T в игре переключает перевод и оригинал.")
    if game is not None and game.backend == "il2cpp":
        plan.notes.append("Это IL2CPP-игра: при самом первом запуске BepInEx 1–5 минут готовит файлы и "
                          "скачивает библиотеки Unity — нужен интернет. Это происходит один раз.")
    return plan


def inject_pages(game, backup, pages) -> int:
    """Подставить переводы фраз в HTML-страницы пакетов ZFBrowser. Возвращает число страниц."""
    by_pack: Dict[str, Dict[str, Dict[int, str]]] = {}
    for e in pages:
        pack, rest = e.target_key[len(PAGE_PREFIX):].split("|", 1)
        name, idx = rest.rsplit("|", 1)
        by_pack.setdefault(pack, {}).setdefault(name, {})[int(idx)] = e.translation
    changed = 0
    for pack_name, per_page in by_pack.items():
        path = game.data / "Resources" / pack_name
        if not zfbrowser.is_pack(path):
            continue
        header, files = zfbrowser.read_pack(path)
        out = []
        for name, blob in files:
            tr = per_page.get(name)
            decoded = zfbrowser.decode_page_enc(blob) if tr else None
            if decoded is not None:
                page, enc = decoded
                new = zfbrowser.apply_page(page, tr)
                if new != page:
                    blob = new.encode(enc)
                    changed += 1
            out.append((name, blob))
        backup.write_bytes(path, zfbrowser.write_pack(header, out))
    return changed


from ...core.registry import register  # noqa: E402
UnityPlugin = register(UnityPlugin)
