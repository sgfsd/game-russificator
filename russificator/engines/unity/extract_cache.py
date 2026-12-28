"""Кеш извлечения текста Unity: повторный запуск той же игры не читает её ассеты заново.

Issue #6: «перевод на 50 часов, без остановок не обойтись» — а после каждой остановки извлечение шло
заново (у игры с data.unity3d на 2,7 ГБ на HDD — около часа). Извлечение только читает файлы игры,
поэтому его результат зависит лишь от них и от кода программы: если ни один файл папки ``*_Data``,
сборки и сама программа не изменились, результат берётся из папки проекта.

Ключ — снимок файлов (путь, размер, время изменения), версия программы и хеш кода извлечения.
Обновление игры, откат с возвратом оригиналов, новая версия программы — кеш не подходит, извлечение
идёт как обычно.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...core.universal import Entry

log = logging.getLogger("russificator.unity")

CACHE_FILE = "unity_extract.json.gz"
#: меняется, когда меняется состав кеша
CACHE_VERSION = 4  # Recheck dialogue with a leading keyword in frozen builds.
#: модули, от которых зависит результат извлечения
_CODE = ("extract.py", "text_assets.py", "direct.py", "unitypy_io.py", "zfbrowser.py",
         "../../translation/filters.py", "../../translation/natural.py", "../../translation/refs.py",
         "../../translation/lang.py", "../../translation/markup.py")


def _code_hash() -> str:
    from ... import __version__
    h = hashlib.sha1(f"{__version__}:{CACHE_VERSION}".encode())
    here = Path(__file__).resolve().parent
    for rel in _CODE:
        try:
            h.update((here / rel).read_bytes())
        except OSError:
            h.update(rel.encode())          # сборка без исходников (exe): хватает версии программы
    return h.hexdigest()


def fingerprint(game) -> str:
    """Снимок файлов игры, которые читает извлечение: папка ``*_Data`` целиком и сборки рядом с exe."""
    h = hashlib.sha1(_code_hash().encode())
    roots = [game.data] + [p for p in (game.root / "GameAssembly.dll",) if p.is_file()]
    for root in roots:
        if root.is_file():
            st = root.stat()
            h.update(f"{root.name}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
            continue
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                items = sorted(os.scandir(d), key=lambda x: x.name)
            except OSError:
                continue
            for it in items:
                try:
                    if it.is_dir(follow_symlinks=False):
                        stack.append(Path(it.path))
                    elif it.is_file(follow_symlinks=False):
                        st = it.stat()
                        rel = os.path.relpath(it.path, root)
                        h.update(f"{rel}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
                except OSError:
                    continue
    return h.hexdigest()


def load(work_dir: Path, key: str) -> Optional[Tuple[List[Entry], List[str], Dict[str, Any]]]:
    """(записи, предупреждения, сведения сборщика) или None, если кеша нет или он от других файлов."""
    f = Path(work_dir) / CACHE_FILE
    if not f.is_file():
        return None
    try:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("key") != key:
            return None
        entries = [Entry.from_dict(d) for d in data["entries"]]
        return entries, list(data.get("warnings") or []), dict(data.get("collector") or {})
    except Exception as exc:  # noqa: BLE001 — битый кеш: просто извлекаем заново
        log.info("кеш извлечения не прочитан: %s", exc)
        return None


def save(work_dir: Path, key: str, entries: List[Entry], warnings: List[str], collector: Dict[str, Any]) -> None:
    f = Path(work_dir) / CACHE_FILE
    tmp = f.with_name(f.name + ".tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as fh:
            json.dump({"key": key, "entries": [e.to_dict() for e in entries], "warnings": warnings,
                       "collector": collector}, fh, ensure_ascii=False)
        tmp.replace(f)
    except OSError as exc:
        log.info("кеш извлечения не сохранён: %s", exc)
        tmp.unlink(missing_ok=True)
