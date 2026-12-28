"""Данные прошлой версии программы — в новую версию (issue #8, «перевод начался заново»).

Программа портативная: память переводов, проекты игр, скачанные модели и настройки лежат в папке
``RussificatorData`` рядом с exe. Новую версию обычно распаковывают в новую папку — и она стартовала
с пустыми данными: каждая игра переводилась заново (у нейросети на ПК это часы), модели качались
ещё раз. Теперь при первом запуске новая версия находит данные прошлой и забирает их:

  * на том же диске — переносит папки (мгновенно, без копирования гигабайтов);
  * на другом диске — продолжает работать с той папкой (настройка «Папка данных»).

Где искать: список папок данных, в которых программа уже работала (``homes.json`` в профиле
пользователя — его ведут версии начиная с этой), а для версий до неё — папки рядом с новой
программой, Загрузки, Рабочий стол, Документы и корни дисков на пару уровней вглубь.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Iterator, List, Optional

from . import paths

log = logging.getLogger("russificator.migrate")

DATA_NAME = "RussificatorData"
#: что перенесено — для сообщения в окне
LAST_MESSAGE: Optional[str] = None
#: папки, куда не заглядывать при поиске (системные и огромные)
_SKIP = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "appdata",
         "system volume information", "node_modules", ".git", "steamapps", "msocache", "recovery"}
_MAX_DIRS = 20000


def registry_file() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") if sys.platform == "win32" \
        else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "GameRussificator" / "homes.json"


def _read_registry() -> List[str]:
    try:
        data = json.loads(registry_file().read_text(encoding="utf-8"))
        return [str(x) for x in data if isinstance(x, str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def register(home: Path) -> None:
    """Запомнить папку данных этой копии программы (для переноса в следующую версию)."""
    try:
        home = Path(home).resolve()
        items = [x for x in _read_registry() if Path(x) != home][-19:] + [str(home)]
        f = registry_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        log.debug("список папок данных не записан: %s", exc)


def has_data(home: Path) -> bool:
    """В папке есть работа: память переводов или проекты игр."""
    home = Path(home)
    try:
        return (home / "cache" / "translations.db").is_file() or any((home / "projects").glob("*/project.json"))
    except OSError:
        return False


def _data_home(d: Path) -> Path:
    """Папка с данными копии программы: её собственная или своя «Папка данных» из её настроек."""
    try:
        cfg = json.loads((d / "settings.json").read_text(encoding="utf-8"))
        custom = (cfg.get("data_dir") or "").strip() if isinstance(cfg, dict) else ""
        if custom and Path(custom).is_dir():
            return Path(custom)
    except (OSError, ValueError):
        pass
    return d


def _freshness(home: Path) -> float:
    stamps = []
    for p in [home / "cache" / "translations.db", *list((home / "projects").glob("*/project.json"))[:200]]:
        try:
            stamps.append(p.stat().st_mtime)
        except OSError:
            pass
    return max(stamps, default=0.0)


def _scan(root: Path, depth: int, budget: List[int]) -> Iterator[Path]:
    """Папки ``RussificatorData`` под ``root`` не глубже ``depth`` уровней."""
    if depth < 0 or budget[0] <= 0:
        return
    try:
        children = list(os.scandir(root))
    except OSError:
        return
    for c in children:
        budget[0] -= 1
        if budget[0] <= 0:
            return
        try:
            if not c.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        if c.name == DATA_NAME:
            yield Path(c.path)
        elif c.name.lower() not in _SKIP and not c.name.startswith("."):
            yield from _scan(Path(c.path), depth - 1, budget)


def _roots(current: Path) -> List[tuple]:
    """(папка, глубина): где новую версию обычно распаковывают рядом со старой."""
    exe_dir = current.parent
    home = Path.home()
    out = [(exe_dir.parent, 2), (exe_dir.parent.parent, 3)]
    out += [(home / n, 4) for n in ("Downloads", "Desktop", "Documents", "Загрузки", "Рабочий стол")]
    out.append((home, 2))
    if sys.platform == "win32":
        import string
        out += [(Path(f"{d}:\\"), 3) for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
    return out


def candidates(current: Path) -> List[Path]:
    """Папки данных прошлых копий программы с работой в них (свежие первыми)."""
    current = current.resolve()
    seen, found = set(), []

    def add(d: Path) -> None:
        try:
            d = _data_home(Path(d)).resolve()
        except OSError:
            return
        if d in seen or d == current:
            return
        seen.add(d)
        if has_data(d):
            found.append(d)

    for x in _read_registry():
        add(Path(x))
    budget = [_MAX_DIRS]
    for root, depth in _roots(current):
        if root.is_dir():
            for d in _scan(root, depth, budget):
                add(d)
    fallback = registry_file().parent              # домашняя папка программы, когда рядом с exe писать нельзя
    add(fallback)
    found.sort(key=_freshness, reverse=True)
    return found


def _same_drive(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _move_into(src: Path, dst: Path) -> None:
    """Перенести содержимое ``src`` в ``dst``: чего в ``dst`` нет — переносится целиком, папки сливаются;
    у одинаковых файлов остаётся тот, что в ``dst`` (журналы новой версии), кроме настроек."""
    for item in list(src.iterdir()):
        target = dst / item.name
        if not target.exists():
            os.replace(item, target)
        elif item.is_dir() and target.is_dir():
            _move_into(item, target)
        elif item.name == "settings.json":
            os.replace(item, target)


def run(force: bool = False) -> Optional[str]:
    """Забрать данные прошлой версии, если у этой их ещё нет. Возвращает сообщение для окна или None."""
    global LAST_MESSAGE
    # только у собранной программы: запуск из исходников (userdata разработчика) ничего не переносит;
    # в Linux данные и так не рядом с программой (~/.local/share), переносить нечего
    if not force and (os.environ.get("RUSSIFICATOR_HOME") or not paths.is_frozen() or sys.platform != "win32"):
        return None
    try:
        current = paths._default_home()
        current.mkdir(parents=True, exist_ok=True)
        if (current / "settings.json").is_file() and _data_home(current) != current:
            register(_data_home(current))          # своя «Папка данных» уже выбрана
            return None
        if has_data(current):
            register(current)
            return None
        found = candidates(current)
        if not found:
            register(current)
            return None
        old = found[0]
        started = time.monotonic()
        if _same_drive(old, current):
            _move_into(old, current)
            try:
                (old / "Данные перенесены.txt").write_text(
                    f"Данные программы (переводы, проекты игр, модели, настройки) перенесены в новую версию:\n"
                    f"{current}\n", encoding="utf-8")
            except OSError:
                pass
            register(current)
            msg = f"Подхвачены данные прошлой версии: переводы, игры, модели и настройки (из папки {old})."
        else:
            cfg_old = old / "settings.json"
            if cfg_old.is_file() and not (current / "settings.json").is_file():
                shutil.copy2(cfg_old, current / "settings.json")
            cfg = {}
            try:
                cfg = json.loads((current / "settings.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            cfg = cfg if isinstance(cfg, dict) else {}
            cfg["data_dir"] = str(old)
            (current / "settings.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            register(old)
            msg = f"Подхвачены данные прошлой версии: программа работает с папкой {old} (там переводы и модели)."
        log.info("%s (%.1f с)", msg, time.monotonic() - started)
        LAST_MESSAGE = msg
        return msg
    except Exception as exc:  # noqa: BLE001 — перенос не должен мешать запуску программы
        log.warning("Данные прошлой версии не перенесены: %s", exc)
        return None
