"""Таблица языков VisuStella MessageCore (RPG Maker MZ): ``data/Languages.csv`` / ``Languages.tsv``.

Игры с выбором языка держат текст не в данных, а в таблице: в данных стоит код ``\\tl{Ключ}``, а
плагин подставляет ячейку строки «Ключ» из столбца выбранного языка. Первая строка — заголовок
(``Key;English;French;…``), разделитель — «;» в CSV и табуляция в TSV.

Переводится столбец English (нет такого — первый языковой), а перевод записывается во все языковые
столбцы строки: какой бы язык ни был выбран в настройках игры, текст будет русским. Ячейки, которые
не менялись, остаются байт в байт прежними.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ...core.universal import Entry, TextKind

NAMES = ("Languages.csv", "Languages.tsv")
#: код подстановки из таблицы: «\tl{Ключ}»
CODE = re.compile(r"\\tl\{[^{}\n]{0,80}\}", re.I)


def find(data_dir: Path) -> Optional[Path]:
    for name in NAMES:
        if (data_dir / name).is_file():
            return data_dir / name
    return None


def only_codes(text: str) -> bool:
    """Строка данных — одни коды таблицы («\\tl{Level}»): переводить нечего, текст — в таблице."""
    return bool(CODE.search(text)) and not re.search(r"[^\W\d_]", CODE.sub("", text))


def _delim(path: Path) -> str:
    return "\t" if path.suffix.lower() == ".tsv" else ";"


def _read(path: Path) -> Tuple[str, str, str]:
    """(текст, метка порядка байтов, перевод строки)."""
    raw = path.read_bytes()
    bom = "\ufeff" if raw.startswith(b"\xef\xbb\xbf") else ""
    text = raw.decode("utf-8-sig", errors="replace")
    return text, bom, "\r\n" if "\r\n" in text else "\n"


def split(line: str, delim: str) -> List[str]:
    """Ячейки строки как есть (с кавычками): разделитель внутри кавычек ячейку не делит."""
    cells, buf, quoted = [], [], False
    for ch in line:
        if ch == '"':
            quoted = not quoted
            buf.append(ch)
        elif ch == delim and not quoted:
            cells.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    cells.append("".join(buf))
    return cells


def _value(cell: str) -> str:
    v = cell.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1].replace('""', '"')
    return v


def _columns(header: List[str]) -> Tuple[int, List[int]]:
    """(столбец оригинала, все языковые столбцы)."""
    langs = [i for i, h in enumerate(header) if i > 0 and _value(h)]
    source = next((i for i in langs if _value(header[i]).lower() == "english"), langs[0] if langs else -1)
    return source, langs


def extract(data_dir: Path, eid) -> List[Entry]:
    path = find(data_dir)
    if path is None:
        return []
    try:
        text, _bom, _nl = _read(path)
    except OSError:
        return []
    delim = _delim(path)
    lines = re.split(r"\r?\n", text)
    if len(lines) < 2:
        return []
    source, _langs = _columns(split(lines[0], delim))
    if source < 0:
        return []
    out: List[Entry] = []
    seen = set()
    for line in lines[1:]:
        cells = split(line, delim)
        if len(cells) <= source:
            continue
        row_key, value = _value(cells[0]), _value(cells[source])
        if not row_key or not value.strip() or row_key in seen:
            continue
        seen.add(row_key)
        key = f"{path.name}|{row_key}"
        long = len(value) > 60
        out.append(Entry(id=eid(key), source=value, kind=TextKind.NARRATION if long else TextKind.UI,
                         target_key=key, notes={"origin": "langtable", "fits_at_runtime": True}))
    return out


def _cell(translation: str, old: str, delim: str) -> str:
    """Ячейка с переводом: в одну строку, без разделителя; кавычки — как были у прежней ячейки."""
    v = translation.replace("\r", "")
    v = v.replace("\n", "\\n" if "\\n" in old else " ")
    if delim == ";":
        v = v.replace(";", ",")
    else:
        v = v.replace("\t", " ")
    o = old.strip()
    if len(o) >= 2 and o[0] == '"' and o[-1] == '"':
        return '"' + v.replace('"', '""') + '"'
    return v.replace('"', "'")


def inject(data_dir: Path, keys: Dict[str, Entry], backup) -> int:
    path = find(data_dir)
    if path is None or not keys:
        return 0
    text, bom, nl = _read(path)
    delim = _delim(path)
    lines = re.split(r"\r?\n", text)
    if len(lines) < 2:
        return 0
    source, langs = _columns(split(lines[0], delim))
    if source < 0:
        return 0
    count = 0
    seen = set()
    for n in range(1, len(lines)):
        cells = split(lines[n], delim)
        if len(cells) <= source:
            continue
        row_key = _value(cells[0])
        e = keys.get(f"{path.name}|{row_key}")
        if e is None or row_key in seen or _value(cells[source]) != e.source:
            continue
        seen.add(row_key)
        for i in langs:
            if i < len(cells) and (i == source or _value(cells[i])):
                cells[i] = _cell(e.translation, cells[i], delim)
        lines[n] = delim.join(cells)
        count += 1
    if count:
        backup.write_bytes(path, (bom + nl.join(lines)).encode("utf-8"))
    return count
