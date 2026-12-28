"""Ссылки: строки, по которым код игры ищет, сравнивает и выбирает, а не только показывает.

Почему игры ломались после русификации. Перевод вписывался в данные игры везде, где строка «похожа на
текст». Но та же строка часто служит и ключом: дверь хранит имя сцены, куда ведёт («Neon District»),
способность — список других способностей («MainAttack, Fury, HealBan»), код сравнивает
``if (prompt == "Open the door")``, плагин RPG Maker ищет предмет по имени из тега ``<Ingredient: Old Key>``.
Если перевести одну сторону сравнения, а другая останется английской, игра перестаёт находить своё: не
грузится уровень (Third Crisis, HARMA), пропадают кнопки выбора, в меню «Без названия» (Symphony of the
Serpent).

Поэтому при извлечении каждый движок собирает **ссылки** — строки из мест, где игра ищет, а не показывает:

* ``code`` — литерал в коде игры (сборки Mono, ``global-metadata.dat`` IL2CPP, JS плагинов RPG Maker,
  скрипты событий);
* ``key`` — значение поля-ключа (id, name, scene, path…), нетекстовый параметр плагина, тег заметки;
* ``name`` — имя объекта, сцены или ассета.

Запись, текст которой совпал со ссылкой, получает ``notes["ref"]``: её перевод не вписывается в данные
вслепую — он уходит в слой показа (словарь XUnity, словарь RPG Maker), который меняет только то, что
игра рисует на экране, и не трогает строки, которые код сравнивает. Как именно поступить с такой
записью, решает движок: в таблице локализации (ключ записан отдельно) перевод безопасен и для ссылки.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, Optional

CODE = "code"
KEY = "key"
NAME = "name"

#: строки длиннее — реплики и описания: ключом не служат, а память на них тратится
MAX_REF = 300


class Refs:
    """Набор ссылок: текст -> откуда (первый встреченный вид)."""

    __slots__ = ("kinds",)

    def __init__(self) -> None:
        self.kinds: Dict[str, str] = {}

    def add(self, text: object, kind: str) -> None:
        if not isinstance(text, str):
            return
        t = text.strip()
        if t and len(t) <= MAX_REF:
            self.kinds.setdefault(t, kind)

    def update(self, texts: Iterable[object], kind: str) -> None:
        for t in texts:
            self.add(t, kind)

    def kind(self, text: object) -> Optional[str]:
        if not isinstance(text, str) or len(text) > MAX_REF + 64:
            return None
        return self.kinds.get(text.strip())

    def __contains__(self, text: object) -> bool:
        return self.kind(text) is not None

    def __len__(self) -> int:
        return len(self.kinds)


def guard(entries, refs: Refs, skip: Callable[[object], bool] = lambda e: False) -> int:
    """Пометить записи, текст которых совпал со ссылкой: ``notes["ref"]`` = вид ссылки. Возвращает, сколько
    помечено. ``skip`` — записи, которые проверять не нужно (реплики окна сообщений: ими код не ищет)."""
    if not len(refs):
        return 0
    n = 0
    for e in entries:
        if skip(e):
            continue
        kind = refs.kind(e.source)
        if kind is None:
            continue
        notes = dict(e.notes or {})
        notes["ref"] = kind
        e.notes = notes
        n += 1
    return n


def protected(entries) -> Dict[str, str]:
    """Текст записей-ссылок -> вид ссылки (для внедрения)."""
    return {e.source: (e.notes or {}).get("ref") for e in entries if (e.notes or {}).get("ref")}
