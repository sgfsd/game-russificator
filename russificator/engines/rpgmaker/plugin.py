"""Плагин движка RPG Maker — MV/MZ (JSON), XP/VX/VX Ace (Ruby Marshal, в т.ч. из архивов).

RPG Maker 2000/2003 распознаётся, но перевод для него не реализован —
пользователь получает честное сообщение.

Шрифты (заранее, а не по «квадратикам» в игре): шрифт игры проверяется на
кириллицу, и если её нет, в его копию дописываются русские буквы по меркам
самого шрифта (``fonts/cyrillic.py``) — того же роста, толщины и вида:
  * MV: к семейству GameFont добавляется эта копия только для кириллицы
    (``unicode-range``) — латиница остаётся родной;
  * MZ: основной шрифт в System.json меняется на эту копию (движок дожидается
    его загрузки, так что буквы гарантированно появятся);
  * VX/VX Ace: шрифты из папки Fonts дополняются на месте.
Если шрифт дополнить нельзя, вместо копии берётся встроенный PT Sans (в VX/VX Ace
он кладётся в Fonts/, а маленький скрипт перед Main делает его шрифтом по умолчанию).
"""

from __future__ import annotations

import json
import re
import zlib
from pathlib import Path
from typing import List, Optional

from ...core.plugin_api import Detection, EnginePlugin, ExportPlan
from ...core.universal import ExtractionResult, TranslationProject
from ...fonts.cmap import codepoints
from . import detect as _detect
from . import display, mv_mz, old_marshal
from . import ruby_marshal as M

VERSION_TITLES = _detect.RPGMAKER_VERSIONS
CYRILLIC_RANGE = "U+0400-045F, U+0490-0491, U+2116, U+00AB, U+00BB, U+2013-2014, U+2026, U+201C-201E"
FONT_FAMILY = "PT Sans"


def _has_cyrillic_bytes(data: Optional[bytes]) -> Optional[bool]:
    """True/False — есть ли кириллица; None — формат шрифта не распознан."""
    if not data:
        return None
    cps = codepoints(data)
    if not cps:
        return None
    return all(ord(c) in cps for c in "АБВЖЯабвжя")


class RPGMakerPlugin(EnginePlugin):
    engine_id = "rpgmaker"
    title = "RPG Maker"
    version: Optional[str] = None

    @property
    def supports_safe_mode(self) -> bool:   # MV/MZ: всё, кроме реплик, — словарём показа
        return self.version in ("mv", "mz")

    def detect(self, game_dir: Path) -> Detection:
        version, conf, details, notes = _detect.detect(Path(game_dir))
        self.version = version
        return Detection(confidence=conf, engine_name=VERSION_TITLES.get(version or "", self.title),
                         details=details, notes=notes)

    def extract(self, game_dir: Path, project: TranslationProject) -> ExtractionResult:
        game_dir = Path(game_dir)
        if self.version is None and self.detect(game_dir).confidence <= 0:
            return ExtractionResult([], warnings=["Движок RPG Maker не распознан."])
        if self.version in ("mv", "mz"):
            entries, warnings, _ = mv_mz.extract(game_dir)
            try:   # надписи из скриптов, плагинов, заметок и найденные во время игры — в словарь показа
                entries += display.collect(game_dir, {e.source for e in entries}, project.work_dir)
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Надписи из кода и плагинов не собраны: {exc}")
            try:   # строки, по которым ищут плагины и скрипты, в файлах не переводятся (только на экране)
                from ...translation import refs as _refs
                n = _refs.guard(entries, mv_mz.collect_refs(game_dir),
                                skip=lambda e: e.target_key.startswith(display.KEY_PREFIX)
                                or mv_mz.message_key(e.target_key))
                if n:
                    project.meta["rpgmaker_refs"] = n
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Ссылки игры (строки, по которым ищут плагины) не собраны: {exc}")
        elif self.version in ("xp", "vx", "ace"):
            entries, warnings = old_marshal.extract(game_dir, self.version)
        elif self.version in ("2k", "2k3"):
            return ExtractionResult([], warnings=[
                "RPG Maker 2000/2003 распознан, но перевод этой версии пока не поддерживается."])
        else:
            return ExtractionResult([], warnings=["Версия RPG Maker не определена."])
        for e in entries:
            if e.max_length:
                # имя, предмет, вариант выбора, термин: движок сам сжимает надпись по ширине места
                # (drawText с maxWidth, draw_text в RGSS), окно выбора расширяется под текст —
                # перевод сокращается переводчиком, но не обрезается «…»
                e.notes = dict(e.notes or {}, fits_at_runtime=True)
            project.add_entry(e)
        project.meta["rpgmaker_version"] = self.version
        return ExtractionResult(entries, meta={"version": self.version}, warnings=warnings)

    def harvest_live(self, game_dir: Path, work_dir: Path) -> int:
        """Перед откатом: латинские надписи, которые плагин заметил в игре, — в проект."""
        return display.harvest(Path(game_dir), Path(work_dir))

    def seed_live(self, work_dir: Path, rows: List[dict]) -> None:
        display.seed(Path(work_dir), [r.get("s", "") for r in rows
                                      if str(r.get("k", "")).startswith(display.KEY_PREFIX) and r.get("t")])

    def inject(self, game_dir: Path, project: TranslationProject) -> None:
        game_dir = Path(game_dir)
        credit = project.meta.get("credit") or ""
        if self.version in ("mv", "mz"):
            count, warnings = mv_mz.inject(game_dir, project, self.version)
            if not mv_mz.install_runtime(game_dir, project.backup, credit=credit):
                warnings.append("Плагин переноса слов не подключён (нет js/plugins.js) — длинные строки "
                                "перенесены заранее, по ширине окна.")
        elif self.version in ("xp", "vx", "ace"):
            count, warnings = old_marshal.inject(game_dir, project, self.version)
            if credit:
                self._credit_rgss(game_dir, credit, project.backup)
        else:
            raise RuntimeError("Внедрение для этой версии RPG Maker не поддерживается.")
        project.warnings.extend(warnings)
        project.meta["injected"] = count

    # ---------- шрифты ----------

    def install_font(self, game_dir: Path, project: TranslationProject, font_path) -> Optional[bool]:
        from ...fonts.library import ensure_font
        self._own_font = not font_path           # шрифт, выбранный пользователем, — как есть, без дорисовки
        font = Path(font_path) if font_path else ensure_font()
        if font is None or not font.is_file():
            return False
        game_dir = Path(game_dir)
        backup = project.backup
        if self.version == "mv":
            return self._font_mv(game_dir, font, backup, project)
        if self.version == "mz":
            return self._font_mz(game_dir, font, backup, project)
        if self.version in ("vx", "ace"):
            return self._font_rgss(game_dir, font, backup, project)
        project.warnings.append("RPG Maker XP берёт шрифт из Windows: если вместо букв квадратики, "
                                "установите шрифт с кириллицей, указанный в настройках игры.")
        return None

    def _font_mv(self, game_dir: Path, font: Path, backup, project) -> bool:
        base = game_dir / "www" if (game_dir / "www").is_dir() else game_dir
        css = base / "fonts" / "gamefont.css"
        if not css.is_file():
            return False
        text = css.read_text(encoding="utf-8")
        m = re.search(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)""", text)
        game_font = (css.parent / m.group(1)) if m else None
        if game_font and game_font.is_file() and _has_cyrillic_bytes(game_font.read_bytes()) is True:
            return True
        patched = self._patched_copy(game_font, project) if game_font else None
        if patched is not None:
            source = f"{game_font.stem}-ru.ttf"
            backup.write_bytes(css.parent / source, patched)
            note = "В шрифте игры не было русских букв — они дорисованы по его меркам."
        else:
            backup.copy_new(font, css.parent / font.name)
            source, note = font.name, "В шрифте игры нет русских букв — они подставлены из PT Sans."
        face = ("\n/* Game Russificator: русские буквы — из шрифта с кириллицей, латиница — родным шрифтом */\n"
                f"@font-face {{ font-family: GameFont; src: url('{source}'); unicode-range: {CYRILLIC_RANGE}; }}\n")
        backup.write_text(css, text + face)
        self._preload_hint(base, backup, "GameFont")
        project.warnings.append(note)
        return True

    def _patched_copy(self, game_font: Path, project) -> Optional[bytes]:
        """Шрифт игры с кириллицей, дописанной по его меркам (None — шрифт выбран пользователем или
        не дополняется: тогда берётся PT Sans)."""
        if not getattr(self, "_own_font", True) or not game_font.is_file():
            return None
        from ...fonts import cyrillic
        try:
            data = game_font.read_bytes()
        except OSError:
            return None
        texts = [e.translation for e in project.entries if e.translation]
        return cyrillic.add_cyrillic(data, cyrillic.needed_chars(texts))

    def _font_mz(self, game_dir: Path, font: Path, backup, project) -> bool:
        ddir = mv_mz.data_dir(game_dir)
        sys_file = ddir / "System.json"
        try:
            sysdata = json.loads(sys_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return False
        adv = sysdata.get("advanced") or {}
        fonts_dir = ddir.parent / "fonts"
        current = fonts_dir / str(adv.get("mainFontFilename") or "")
        if current.is_file() and _has_cyrillic_bytes(current.read_bytes()) is True:
            return True
        patched = self._patched_copy(current, project) if current.is_file() else None
        if patched is not None:
            name = f"{current.stem}-ru.ttf"
            backup.write_bytes(fonts_dir / name, patched)
            note = "В шрифте игры не было русских букв — они дорисованы по его меркам (копия шрифта)."
        else:
            backup.copy_new(font, fonts_dir / font.name)
            name, note = font.name, "В шрифте игры нет русских букв — основной шрифт заменён на PT Sans."
        adv["mainFontFilename"] = name
        sysdata["advanced"] = adv
        backup.write_text(sys_file, json.dumps(sysdata, ensure_ascii=False, separators=(",", ":")))
        project.warnings.append(note)
        return True

    def _preload_hint(self, base: Path, backup, family: str) -> None:
        """Скрытый текст с кириллицей в index.html — шрифт загрузится до первого кадра."""
        index = base / "index.html"
        if not index.is_file():
            return
        html = index.read_text(encoding="utf-8")
        if "russificator-preload" in html or "</body>" not in html:
            return
        hint = (f'<div id="russificator-preload" style="font-family:{family};position:absolute;'
                f'left:-9999px;visibility:hidden">АаЯяЁё</div>\n')
        backup.write_text(index, html.replace("</body>", hint + "</body>"))

    def _font_rgss(self, game_dir: Path, font: Path, backup, project) -> bool:
        fonts_dir = game_dir / "Fonts"
        existing = [p for p in fonts_dir.glob("*") if p.suffix.lower() in (".ttf", ".otf", ".ttc")] \
            if fonts_dir.is_dir() else []
        if existing and all(_has_cyrillic_bytes(p.read_bytes()) is True for p in existing):
            return True
        # шрифты игры дополняются на месте: имя семейства то же, скрипты игры ничего не заметят
        lacking = [p for p in existing if _has_cyrillic_bytes(p.read_bytes()) is not True]
        patched = {p: self._patched_copy(p, project) for p in lacking}
        if lacking and all(v is not None for v in patched.values()):
            for p, data in patched.items():
                backup.write_bytes(p, data)
            project.warnings.append("В шрифтах игры не было русских букв — они дорисованы по их меркам: "
                                    + ", ".join(p.name for p in lacking[:6]))
            return True
        ext = old_marshal.EXT[self.version]
        scripts = game_dir / "Data" / f"Scripts.{ext}"
        if not scripts.is_file():
            project.warnings.append("Скрипты игры не найдены — шрифт с кириллицей не подключён.")
            return False
        data, utf8 = M.load_with_info(scripts.read_bytes())
        if not isinstance(data, list):
            return False
        if any(isinstance(s, list) and len(s) > 1 and str(s[1]) == "Russificator Font" for s in data):
            return True
        if not fonts_dir.exists():
            fonts_dir.mkdir()
            backup.track_new(fonts_dir)
        backup.copy_new(font, fonts_dir / font.name)
        code = (f'# Game Russificator: шрифт с кириллицей\n'
                f'Font.default_name = ["{FONT_FAMILY}"] + Array(Font.default_name)\n')
        # код скрипта хранится как «бинарная» строка без кодировки — сжатые zlib байты как есть
        packed = M.RubyString(zlib.compress(code.encode("utf-8")).decode("utf-8", "surrogateescape"))
        entry = [90000001, "Russificator Font", packed]
        main = next((i for i, s in enumerate(data) if isinstance(s, list) and len(s) > 1 and str(s[1]) == "Main"),
                    len(data))
        data.insert(main, entry)
        raw = M.dump(data, utf8_strings=utf8 or self.version == "ace")
        M.load(raw)
        backup.write_bytes(scripts, raw)
        project.warnings.append("Шрифт игры без кириллицы — подключён PT Sans (папка Fonts, скрипт перед Main).")
        return True

    def _credit_rgss(self, game_dir: Path, credit: str, backup) -> bool:
        """Надпись о программе на титульном экране XP/VX/VX Ace (скрипт перед Main)."""
        ext = old_marshal.EXT[self.version]
        scripts = game_dir / "Data" / f"Scripts.{ext}"
        if not scripts.is_file():
            return False
        data, utf8 = M.load_with_info(scripts.read_bytes())
        if not isinstance(data, list) or any(isinstance(s, list) and len(s) > 1 and str(s[1]) == "Russificator Credit"
                                             for s in data):
            return False
        code = credit_script(self.version, credit)
        packed = M.RubyString(zlib.compress(code.encode("utf-8")).decode("utf-8", "surrogateescape"))
        main = next((i for i, s in enumerate(data) if isinstance(s, list) and len(s) > 1 and str(s[1]) == "Main"),
                    len(data))
        data.insert(main, [90000002, "Russificator Credit", packed])
        raw = M.dump(data, utf8_strings=utf8 or self.version == "ace")
        M.load(raw)
        backup.write_bytes(scripts, raw)
        return True

    def post_inject_instructions(self) -> List[str]:
        return ["Запустите игру — текст будет на русском."]

    def export_plan(self, game_dir: Path, project: TranslationProject, credit: Optional[str]) -> ExportPlan:
        """Данные RPG Maker — целиком текст игры, поэтому в архив идёт только перевод: у друга текст
        заново извлекается из его копии игры и перевод внедряется тем же кодом (подходит к любой версии)."""
        return ExportPlan(method="reinject")


def _ruby_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def credit_script(version: str, credit: str) -> str:
    """Ruby-скрипт: полупрозрачная надпись в правом нижнем углу титульного экрана.

    Всё обёрнуто в ``rescue``: если в игре свой титульный экран (класса Scene_Title нет или
    он устроен иначе), надписи просто не будет — игра не должна упасть из-за неё."""
    text = _ruby_str(credit)
    if version == "xp":
        return f"""# Game Russificator: надпись о программе на титульном экране
begin
  if defined?(Scene_Title) && Scene_Title.method_defined?(:main)
    class Scene_Title
      alias_method :rus_credit_main, :main unless method_defined?(:rus_credit_main)
      def rus_credit_show
        @rus_credit = Sprite.new
        @rus_credit.bitmap = Bitmap.new(640, 22)
        @rus_credit.bitmap.font.size = 15
        @rus_credit.bitmap.font.color = Color.new(255, 255, 255, 200)
        @rus_credit.bitmap.draw_text(0, 0, 634, 22, {text}, 2)
        @rus_credit.y = 458
        @rus_credit.z = 9999
      rescue Exception
        @rus_credit = nil
      end
      def rus_credit_hide
        if @rus_credit
          @rus_credit.bitmap.dispose
          @rus_credit.dispose
        end
      rescue Exception
      ensure
        @rus_credit = nil
      end
      def main
        rus_credit_show
        rus_credit_main
      ensure
        rus_credit_hide
      end
    end
  end
rescue Exception
end
"""
    return f"""# Game Russificator: надпись о программе на титульном экране
begin
  if defined?(Scene_Title) && Scene_Title.method_defined?(:start) && Scene_Title.method_defined?(:terminate)
    class Scene_Title
      alias_method :rus_credit_start, :start unless method_defined?(:rus_credit_start)
      alias_method :rus_credit_terminate, :terminate unless method_defined?(:rus_credit_terminate)
      def rus_credit_show
        w = Graphics.width
        @rus_credit = Sprite.new
        @rus_credit.bitmap = Bitmap.new(w, 22)
        @rus_credit.bitmap.font.size = 15
        @rus_credit.bitmap.font.color = Color.new(255, 255, 255, 200)
        @rus_credit.bitmap.draw_text(0, 0, w - 6, 22, {text}, 2)
        @rus_credit.y = Graphics.height - 22
        @rus_credit.z = 9999
      rescue Exception
        @rus_credit = nil
      end
      def start
        rus_credit_start
        rus_credit_show
      end
      def terminate
        rus_credit_terminate
      ensure
        begin
          if @rus_credit
            @rus_credit.bitmap.dispose
            @rus_credit.dispose
          end
        rescue Exception
        end
        @rus_credit = nil
      end
    end
  end
rescue Exception
end
"""


from ...core.registry import register  # noqa: E402
RPGMakerPlugin = register(RPGMakerPlugin)
