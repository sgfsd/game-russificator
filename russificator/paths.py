"""Где программа хранит свои данные: модели, кэш переводов, настройки, логи.

Программа портативная: по умолчанию всё лежит рядом с ней (папка
``RussificatorData`` возле exe или ``userdata`` в корне исходников), чтобы
гигабайтные модели не забивали системный диск. Если рядом писать нельзя
(например, программа лежит в Program Files) — используется профиль
пользователя. Переменная окружения ``RUSSIFICATOR_HOME`` и настройка
«Папка данных» имеют приоритет.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

_override: Optional[Path] = None


def inside(root: Path, rel: str) -> Optional[Path]:
    """``root / rel``, только если путь остаётся внутри ``root``; иначе None.

    Имена из чужих данных (файлы внутри zip, список отката) не должны выводить запись или удаление
    за пределы папки: абсолютный путь, диск Windows, «..», ссылка-перенаправление наружу."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        return None
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or ":" in norm or ".." in norm.split("/"):
        return None
    try:
        base = Path(root).resolve()
        target = (base / norm).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    return target if base in target.parents else None


def is_steam_deck() -> bool:
    """Программа запущена на Steam Deck (SteamOS): у Deck свои советы и путь установки."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        text = ""
    if "id=steamos" in text or "steamos" in text.split("id_like=", 1)[-1][:40]:
        return True
    try:
        board = Path("/sys/devices/virtual/dmi/id/board_vendor").read_text(errors="replace").strip()
        product = Path("/sys/devices/virtual/dmi/id/product_name").read_text(errors="replace").strip()
    except OSError:
        return False
    return board == "Valve" and product in ("Jupiter", "Galileo")


def system_env(extra: Optional[dict] = None) -> dict:
    """Окружение для системных программ (xdg-open, Steam, zenity, bash, llama.cpp).

    Собранная программа в Linux запускается с ``LD_LIBRARY_PATH`` на свою папку библиотек (так делает
    PyInstaller): унаследовав его, системная программа подхватит Qt и OpenSSL из сборки вместо своих и
    упадёт. Возвращается окружение, каким оно было до запуска программы."""
    env = dict(os.environ)
    if is_frozen() and sys.platform.startswith("linux"):
        orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    if extra:
        env.update(extra)
    return env


def is_frozen() -> bool:
    """Запущены из собранного exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Папка с ресурсами программы (web-интерфейс, словари)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _default_home() -> Path:
    env = os.environ.get("RUSSIFICATOR_HOME")
    if env:
        return Path(env)
    if is_frozen() and sys.platform != "win32":
        # Linux и Steam Deck: программа ставится установщиком в ~/Applications/Russificator и обновляется
        # заменой этой папки целиком — данные (модели, проекты, настройки) живут отдельно, в ~/.local/share
        portable = None
    elif is_frozen():
        portable = Path(sys.executable).resolve().parent / "RussificatorData"
    else:
        portable = Path(__file__).resolve().parent.parent / "userdata"
    if portable is not None and _writable(portable):
        return portable
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "GameRussificator"


def set_home(path: Optional[Path]) -> None:
    """Переопределить папку данных (из настроек пользователя)."""
    global _override
    _override = Path(path) if path else None


def app_home() -> Path:
    home = _override or _default_home()
    home.mkdir(parents=True, exist_ok=True)
    return home


def sub(name: str) -> Path:
    d = app_home() / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    return sub("models")


def tools_dir() -> Path:
    return sub("tools")


def cache_dir() -> Path:
    return sub("cache")


def logs_dir() -> Path:
    return sub("logs")


def settings_file() -> Path:
    """Настройки живут в «родной» папке, чтобы смена папки данных их не теряла."""
    home = _default_home()
    home.mkdir(parents=True, exist_ok=True)
    return home / "settings.json"
