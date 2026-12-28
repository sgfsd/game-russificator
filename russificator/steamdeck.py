"""Steam Deck и Linux: программа в библиотеке Steam — чтобы запускать её и из игрового режима.

Steam хранит «сторонние игры» в двоичном ``userdata/<пользователь>/config/shortcuts.vdf``. Запись
добавляется, только когда Steam закрыт: запущенный Steam держит список в памяти и при выходе перезапишет
файл. Файл читается и пишется своим разбором, который сначала проверяется на этом же файле: разобранный
и собранный обратно, он должен совпасть с исходным байт в байт — иначе файл не трогается (у кого-то там
сотни ярлыков эмуляторов). Прежний файл остаётся рядом копией ``shortcuts.vdf.bak``.
"""

from __future__ import annotations

import binascii
import logging
import os
import shutil
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

log = logging.getLogger("russificator.steamdeck")

APP_NAME = "Русификатор игр"

Value = Union[str, int, "Node"]
Node = List[Tuple[str, Value]]          # порядок ключей сохраняется — файл собирается обратно как был

_MAP, _STR, _INT, _FLOAT, _PTR, _WSTR, _COLOR, _U64, _END = 0, 1, 2, 3, 4, 5, 6, 7, 8


class VdfError(ValueError):
    pass


# ---------------------------------------------------------------- двоичный VDF

def _cstr(data: bytes, pos: int) -> Tuple[str, int]:
    end = data.index(b"\x00", pos)
    return data[pos:end].decode("utf-8", errors="surrogateescape"), end + 1


def _parse_map(data: bytes, pos: int) -> Tuple[Node, int]:
    out: Node = []
    while True:
        if pos >= len(data):
            raise VdfError("файл оборван")
        kind = data[pos]
        pos += 1
        if kind == _END:
            return out, pos
        key, pos = _cstr(data, pos)
        if kind == _MAP:
            value, pos = _parse_map(data, pos)
        elif kind == _STR:
            value, pos = _cstr(data, pos)
        elif kind in (_INT, _PTR, _COLOR):
            value = (kind, struct.unpack_from("<i", data, pos)[0])
            pos += 4
        elif kind == _FLOAT:
            value = (kind, struct.unpack_from("<f", data, pos)[0])
            pos += 4
        elif kind == _U64:
            value = (kind, struct.unpack_from("<Q", data, pos)[0])
            pos += 8
        else:
            raise VdfError(f"неизвестный тип {kind}")
        out.append((key, value))


def parse(data: bytes) -> Node:
    try:
        node, pos = _parse_map(data, 0)
    except VdfError:
        raise
    except (ValueError, struct.error, IndexError) as exc:
        raise VdfError(f"файл не разобран: {exc}") from None
    if pos != len(data):
        # у файла есть хвост после корня (у Steam — ещё один байт конца) — сохраняем как есть
        node.append(("\x00tail", data[pos:]))
    return node


def _enc(s: str) -> bytes:
    return s.encode("utf-8", errors="surrogateescape") + b"\x00"


def _dump_map(node: Node) -> bytes:
    out = bytearray()
    for key, value in node:
        if key == "\x00tail":
            continue
        if isinstance(value, list):
            out += bytes([_MAP]) + _enc(key) + _dump_map(value)
        elif isinstance(value, str):
            out += bytes([_STR]) + _enc(key) + _enc(value)
        elif isinstance(value, tuple):
            kind, num = value
            fmt = {_INT: "<i", _PTR: "<i", _COLOR: "<i", _FLOAT: "<f", _U64: "<Q"}[kind]
            out += bytes([kind]) + _enc(key) + struct.pack(fmt, num)
        else:
            raise VdfError(f"нельзя записать {type(value).__name__}")
    out.append(_END)
    return bytes(out)


def dump(node: Node) -> bytes:
    tail = next((v for k, v in node if k == "\x00tail"), b"")
    return _dump_map(node) + (tail if isinstance(tail, bytes) else b"")


def _get(node: Node, key: str) -> Optional[Value]:
    for k, v in node:
        if k.lower() == key.lower():
            return v
    return None


# ---------------------------------------------------------------- ярлык

def shortcut_appid(exe: str, name: str) -> int:
    """AppID сторонней игры так же, как его считает Steam: CRC32 от «exe + имя» с верхним битом."""
    return (binascii.crc32((exe + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000


def _signed(n: int) -> int:
    return n - (1 << 32) if n >= 1 << 31 else n


def _entry(exe: str, start_dir: str, icon: str, name: str) -> Node:
    quoted = f'"{exe}"'
    return [
        ("appid", (_INT, _signed(shortcut_appid(quoted, name)))),
        ("AppName", name), ("Exe", quoted), ("StartDir", f'"{start_dir}"'), ("icon", icon),
        ("ShortcutPath", ""), ("LaunchOptions", ""), ("IsHidden", (_INT, 0)),
        ("AllowDesktopConfig", (_INT, 1)), ("AllowOverlay", (_INT, 1)), ("OpenVR", (_INT, 0)),
        ("Devkit", (_INT, 0)), ("DevkitGameID", ""), ("DevkitOverrideAppID", (_INT, 0)),
        ("LastPlayTime", (_INT, 0)), ("FlatpakAppID", ""), ("tags", []),
    ]


def add_shortcut(vdf: Path, exe: str, start_dir: str, icon: str = "", name: str = APP_NAME) -> str:
    """Добавить (или обновить) ярлык программы в одном shortcuts.vdf. Возвращает "added" / "updated"."""
    data = vdf.read_bytes() if vdf.is_file() else b""
    if data:
        root = parse(data)
        if dump(root) != data:
            raise VdfError("разбор не совпал с файлом — файл не тронут")
    else:
        root = [("shortcuts", [])]
    items = _get(root, "shortcuts")
    if not isinstance(items, list):
        raise VdfError("в файле нет списка shortcuts")
    new = _entry(exe, start_dir, icon, name)
    state = "added"
    for i, (key, item) in enumerate(items):
        if isinstance(item, list) and str(_get(item, "Exe") or "").strip('"') == exe:
            items[i] = (key, new)
            state = "updated"
            break
    else:
        index = 1 + max((int(k) for k, _ in items if k.isdigit()), default=-1)
        items.append((str(index), new))
    out = dump(root)
    if data:
        shutil.copyfile(vdf, vdf.with_name(vdf.name + ".bak"))
    vdf.parent.mkdir(parents=True, exist_ok=True)
    tmp = vdf.with_name(vdf.name + ".tmp")
    tmp.write_bytes(out)
    os.replace(tmp, vdf)
    return state


def steam_users(root: Optional[Path] = None) -> List[Path]:
    """Папки пользователей Steam (userdata/<id>), у которых есть настройки."""
    from . import library
    root = root or library.steam_root()
    if root is None:
        return []
    base = root / "userdata"
    try:
        return sorted(d for d in base.iterdir() if d.is_dir() and d.name.isdigit() and d.name != "0"
                      and (d / "config").is_dir())
    except OSError:
        return []


def steam_running() -> bool:
    """Запущен ли Steam (его pid из ~/.steam/steam.pid и живой процесс)."""
    pid_file = Path.home() / ".steam" / "steam.pid"
    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, 0)
        return Path(f"/proc/{pid}").is_dir()
    except (OSError, ValueError):
        return False


def add_to_steam(exe: Optional[str] = None) -> Dict[str, object]:
    """Ярлык программы в библиотеке Steam у всех пользователей этого ПК."""
    if sys.platform == "win32":
        return {"ok": False, "error": "Нужно только в Linux и на Steam Deck."}
    if steam_running():
        return {"ok": False, "error": "Steam запущен — закройте его, иначе он перезапишет список при выходе.",
                "running": True}
    exe = exe or sys.executable
    icon = Path(__file__).resolve().parent / "resources" / "icon.png"
    users = steam_users()
    if not users:
        return {"ok": False, "error": "Steam не найден (нет папки userdata)."}
    done = []
    for user in users:
        try:
            done.append(add_shortcut(user / "config" / "shortcuts.vdf", exe, str(Path(exe).parent),
                                     str(icon) if icon.is_file() else ""))
        except (OSError, VdfError, struct.error) as exc:
            log.warning("ярлык в Steam (%s): %s", user.name, exc)
            return {"ok": False, "error": f"Не удалось добавить в Steam: {exc}"}
    return {"ok": True, "users": len(done), "states": done}


def launched_by_steam() -> bool:
    """Программу запустил сам Steam (ярлык в библиотеке, игровой режим): закрывать Steam отсюда нельзя."""
    return bool(os.environ.get("SteamGameId") or os.environ.get("SteamAppId")
                or os.environ.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope")


def add_with_restart(wait: float = 60.0) -> Dict[str, object]:
    """Из окна программы (режим рабочего стола): закрыть Steam, добавить ярлык и открыть Steam снова."""
    import subprocess
    import time
    from . import paths
    if launched_by_steam():
        return {"ok": False, "error": "Программа уже запущена из Steam — она есть в библиотеке."}
    was = steam_running()
    if was:
        try:
            subprocess.run(["steam", "-shutdown"], timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=paths.system_env())
        except (OSError, subprocess.SubprocessError):
            pass
        deadline = time.monotonic() + wait
        while steam_running() and time.monotonic() < deadline:
            time.sleep(1.0)
    res = add_to_steam()
    if was:
        try:
            subprocess.Popen(["steam"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                             env=paths.system_env())
        except OSError:
            pass
    return res


def main(argv: List[str]) -> int:
    """``--add-to-steam [путь к программе]`` — для установщика (пишет итог одной строкой)."""
    exe = argv[0] if argv else None
    res = add_to_steam(exe)
    print("OK" if res.get("ok") else f"ERROR {res.get('error')}")
    return 0 if res.get("ok") else (3 if res.get("running") else 1)
