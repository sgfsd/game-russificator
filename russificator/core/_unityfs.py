"""Основа дельты для обычных UnityFS 7/8, которые UnityPy пересохранила без сжатия.

Читаем только таблицу блоков. Не извлекаем файлы по именам из контейнера.
Этот код используется также небольшим установщиком без UnityPy.
"""
from __future__ import annotations

import os
import struct
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO, Iterator

BASIS = "unityfs-lz4-v1"
_MAX_INFO = 16 << 20
_MAX_BLOCK = 16 << 20
_MAX_DATA = 8 << 30


class UnsupportedBundle(ValueError):
    """Неизвестные флаги, повреждённые размеры или неподдерживаемый формат."""


def _read(src: BinaryIO, size: int) -> bytes:
    data = src.read(size)
    if len(data) != size:
        raise UnsupportedBundle
    return data


def _header(src: BinaryIO) -> tuple[int, int, int, int]:
    if _read(src, 8) != b"UnityFS\0" or struct.unpack(">I", _read(src, 4))[0] not in (7, 8):
        raise UnsupportedBundle
    for _ in range(2):
        for _ in range(128):
            if _read(src, 1) == b"\0":
                break
        else:
            raise UnsupportedBundle
    size, packed, raw, flags = struct.unpack(">QIII", _read(src, 20))
    if (size != os.fstat(src.fileno()).st_size or not 0 < packed <= _MAX_INFO
            or not 20 <= raw <= _MAX_INFO or not flags & 0x40
            or flags & ~0x2C3 or flags & 0x3F not in (0, 2, 3)):
        raise UnsupportedBundle
    src.seek(-src.tell() % 16, 1)
    return size, packed, raw, flags


def candidate(original: Path, new: Path) -> bool:
    try:
        with original.open("rb") as src, new.open("rb") as dst:
            return _header(src)[3] & 0x3F in (2, 3) and _header(dst)[3] == 0x40
    except UnsupportedBundle:
        return False


def _decode(data: bytes, size: int, codec: int) -> bytes:
    if codec in (2, 3):
        from lz4.block import LZ4BlockError, decompress
        try:
            data = decompress(data, uncompressed_size=size)
        except LZ4BlockError as exc:
            raise UnsupportedBundle from exc
    if codec not in (0, 2, 3) or len(data) != size:
        raise UnsupportedBundle
    return data


def _expand(src: BinaryIO, out: BinaryIO) -> None:
    size, packed, raw, flags = _header(src)
    start = src.tell()
    tail = bool(flags & 0x80)
    if tail:
        src.seek(size - packed)
    table = _decode(_read(src, packed), raw, flags & 0x3F)
    (count,) = struct.unpack_from(">I", table, 16)
    if not 0 < count <= 262144 or 24 + count * 10 > raw:
        raise UnsupportedBundle
    if tail:
        src.seek(start)
    if flags & 0x200:
        src.seek(-src.tell() % 16, 1)
    blocks = memoryview(table)[20:20 + count * 10]
    full, end = 0, src.tell()
    for unpacked, stored, codec in struct.iter_unpack(">IIH", blocks):
        if not (0 < unpacked <= _MAX_BLOCK and 0 < stored <= _MAX_BLOCK and codec in (0, 2, 3)):
            raise UnsupportedBundle
        full += unpacked
        end += stored
    if full > _MAX_DATA or end != size - (packed if tail else 0):
        raise UnsupportedBundle
    for unpacked, stored, codec in struct.iter_unpack(">IIH", blocks):
        out.write(_decode(_read(src, stored), unpacked, codec))


@contextmanager
def expanded(original: Path) -> Iterator[Path]:
    with TemporaryDirectory(prefix="russificator-basis-") as folder:
        path = Path(folder) / "data"
        with original.open("rb") as src, path.open("xb") as dst:
            _expand(src, dst)
        yield path
