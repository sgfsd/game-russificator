"""Универсальный формат переводимого текста, не зависящий от движка.

Любой плагин движка извлекает текст в этот формат; слой перевода работает
только с ним. Формат сериализуется в JSON, чтобы проект можно было
сохранить, перевести по частям и восстановить в любой момент.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class EntryStatus(str, Enum):
    """Статус перевода отдельной строки."""

    NEW = "new"                # ещё не переведено
    TRANSLATED = "translated"  # перевод получен
    APPROVED = "approved"      # подтверждено (вручную или валидатором)
    FAILED = "failed"          # перевод не удался — нужно сообщить пользователю
    SKIPPED = "skipped"        # не переводится (код, нечитаемый текст и т.п.)


class TextKind(str, Enum):
    """Тип текста — помогает подобрать контекст и лимит длины."""

    DIALOGUE = "dialogue"          # реплика персонажа
    NARRATION = "narration"        # повествование
    CHOICE = "choice"              # вариант выбора в меню
    UI = "ui"                      # элементы интерфейса (кнопки, заголовки)
    CHARACTER_NAME = "character_name"
    ITEM_NAME = "item_name"
    ITEM_DESCRIPTION = "item_description"
    SYSTEM = "system"              # системные сообщения, термины
    OTHER = "other"


@dataclass
class Entry:
    """Одна переводимая строка в универсальном формате.

    `source` — оригинальный текст; `translation` — перевод; `target_key` —
    машинно-читаемый путь/идентификатор строки внутри данных движка,
    понятный только плагину этого движка.
    """

    id: str
    source: str
    kind: TextKind = TextKind.OTHER
    status: EntryStatus = EntryStatus.NEW
    translation: Optional[str] = None
    # Контекст для перевода: кто говорит, где происходит, соседние реплики.
    speaker: Optional[str] = None
    scene: Optional[str] = None
    neighbors: List[str] = field(default_factory=list)  # до 2 строк до/после
    # Ограничение длины (в символах) для UI/выборов; None — без ограничения.
    max_length: Optional[int] = None
    # Путь/ключ, по которому плагин запишет перевод обратно.
    target_key: str = ""
    # Примечания плагина (например, "не трогать теги {w}", форматирование).
    notes: Dict[str, Any] = field(default_factory=dict)

    def previous_layout(self) -> Optional[str]:
        """Allow an engine-declared older wrapping only for identical words at the same key."""
        old = self.notes.get("previous_layout")
        if isinstance(old, str) and old and self.target_key and old.split() == self.source.split():
            return old
        return None

    def dedup_key(self) -> str:
        """Ключ дедупликации: одинаковые строки не переводятся дважды."""
        ctx = self.speaker or ""
        return hashlib.sha1(f"{ctx}\x00{self.source}".encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        # то же, что asdict (тест сверяет), но в несколько раз быстрее: проект сохраняется по ходу перевода,
        # и у игры на полмиллиона строк asdict занимал большую часть сохранения
        return {"id": self.id, "source": self.source, "kind": self.kind.value, "status": self.status.value,
                "translation": self.translation, "speaker": self.speaker, "scene": self.scene,
                "neighbors": _plain(self.neighbors), "max_length": self.max_length,
                "target_key": self.target_key, "notes": _plain(self.notes)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Entry":
        d = dict(d)
        d["kind"] = TextKind(d.get("kind", TextKind.OTHER.value))
        d["status"] = EntryStatus(d.get("status", EntryStatus.NEW.value))
        return cls(**d)


_SCALARS = (str, int, float, bool, type(None))


def _plain(obj: Any) -> Any:
    """Копия значения, как её делает ``dataclasses.asdict``: словари, списки и кортежи — новые, строки и
    числа — как есть."""
    if type(obj) in _SCALARS:
        return obj
    if isinstance(obj, dict):
        return type(obj)((_plain(k), _plain(v)) for k, v in obj.items())
    if isinstance(obj, (list, tuple)) and not hasattr(obj, "_fields"):
        return type(obj)(_plain(v) for v in obj)
    return asdict(_Box(obj))["v"]


@dataclass
class _Box:
    """Редкое значение (датакласс, именованный кортеж…) — копируется самим ``asdict``."""
    v: Any


@dataclass
class ExtractionResult:
    """Результат извлечения текста плагином движка."""

    entries: List[Entry]
    meta: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.entries)


class TranslationProject:
    """Проект русификации: извлечённые строки, глоссарий, прогресс, ошибки.

    Хранится в одной папке на диске (JSON), поэтому работу можно
    остановить и продолжить.
    """

    PROJECT_FILE = "project.json"

    def __init__(self, game_dir: Path, engine: str, work_dir: Path):
        self.game_dir = Path(game_dir).resolve()
        self.engine = engine
        self.work_dir = Path(work_dir).resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.entries: List[Entry] = []
        self.glossary: Dict[str, str] = {}   # источник -> перевод
        self.forced_glossary: Dict[str, str] = {}  # термины, заменяемые принудительно
        self.meta: Dict[str, Any] = {}
        self.warnings: List[str] = []
        self.errors: List[str] = []
        #: бэкап файлов игры (core.backup.GameBackup) — задаёт пайплайн
        self.backup: Any = None

    # ---------- сериализация ----------

    @property
    def project_file(self) -> Path:
        return self.work_dir / self.PROJECT_FILE

    def save(self) -> None:
        data = {
            "version": 1,
            "game_dir": str(self.game_dir),
            "engine": self.engine,
            "meta": self.meta,
            "glossary": self.glossary,
            "forced_glossary": self.forced_glossary,
            "warnings": self.warnings,
            "errors": self.errors,
        }
        # Keep the same JSON object, but never materialize all entry dictionaries,
        # the entire Unicode document and an encoded copy at the same time.
        encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"))
        file = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                           dir=self.work_dir, prefix=".project-", suffix=".tmp",
                                           delete=False)
        tmp = Path(file.name)
        try:
            with file:
                file.write(encoder.encode(data)[:-1])
                file.write(',"entries":[\n')
                for i, entry in enumerate(self.entries):
                    if i:
                        file.write(",\n")
                    file.write(encoder.encode(entry.to_dict()))
                file.write("\n]}\n")
            tmp.replace(self.project_file)
        finally:
            tmp.unlink(missing_ok=True)

    @classmethod
    def load(cls, work_dir: Path) -> "TranslationProject":
        f = Path(work_dir) / cls.PROJECT_FILE
        data = json.loads(f.read_text(encoding="utf-8"))
        proj = cls(Path(data["game_dir"]), data["engine"], Path(work_dir))
        proj.meta = data.get("meta", {})
        proj.glossary = data.get("glossary", {})
        proj.forced_glossary = data.get("forced_glossary", {})
        proj.warnings = data.get("warnings", [])
        proj.errors = data.get("errors", [])
        proj.entries = [Entry.from_dict(d) for d in data.get("entries", [])]
        return proj

    # ---------- работа с записями ----------

    def add_entry(self, entry: Entry) -> None:
        self.entries.append(entry)

    def merge_translations(self, old: "TranslationProject", *, manual_only: bool = False) -> int:
        """Перенести готовые переводы из прошлого проекта (по адресу и тексту строки).

        Игра могла обновиться: новые строки останутся NEW, изменённые —
        переведутся заново, а всё прежнее переводить повторно не нужно.
        """
        # Several speakers or widgets may share the same runtime string key. Never let
        # the last occurrence overwrite a previous edit, or leak to another role.
        def address(e: Entry, text: str):
            key = (e.target_key, text, e.kind, e.speaker)
            if self.engine == "renpy" and e.kind in (TextKind.DIALOGUE, TextKind.NARRATION):
                # The runtime key hashes only the text. A manual answer at one
                # statement is not an edit to all other uses of that phrase.
                return key + (e.scene, e.notes.get("line"))
            return key

        def block_address(e: Entry, text: str):
            block = e.notes.get("renpy_block")
            if (self.engine == "renpy" and e.kind in (TextKind.DIALOGUE, TextKind.NARRATION)
                    and isinstance(block, str) and block):
                return (e.target_key, text, e.kind, e.speaker, block)
            return None

        done, blocks = {}, {}
        ambiguous = set()
        for e in old.entries:
            if not e.translation or e.status not in (EntryStatus.TRANSLATED, EntryStatus.APPROVED):
                continue
            if manual_only and not (e.notes.get("edited") or e.notes.get("official")):
                continue
            # The current extraction is authoritative for a built-in layer. An old
            # layer may have been removed, changed or mislabelled by an earlier run.
            if (self.engine == "renpy" and str(e.notes.get("official") or "").startswith("tl/")
                    and not e.notes.get("edited")):
                continue
            key = address(e, e.source)
            if self.engine == "renpy" and key in done and done[key].translation != e.translation:
                ambiguous.add(key)
            if key not in done or e.notes.get("edited"):
                done[key] = e
            block = block_address(e, e.source)
            if block is not None:
                prior = blocks.get(block, e)
                blocks[block] = e if prior and prior.translation == e.translation else None

        def previous(e: Entry, text: str):
            block = block_address(e, text)
            if block is not None and block in blocks:
                return blocks[block]
            key = address(e, text)
            if key in ambiguous:
                return None
            prior = done.get(key)
            if prior is not None and block is not None and block_address(prior, text) not in (None, block):
                return None
            return prior

        same_language = (self.meta.get("source_lang") or "en") == (old.meta.get("source_lang") or "en")
        n = 0
        for e in self.entries:
            prev = previous(e, e.source)
            if prev is None and (older := e.previous_layout()):
                prev = previous(e, older)
            if prev is None:
                continue
            manual = prev.notes.get("edited")
            if prev.notes.get("official") and e.notes.get("rejected_official") and not manual:
                continue
            if e.status == EntryStatus.NEW or (manual and e.notes.get("official") and not e.notes.get("edited")):
                if not manual and not same_language:
                    continue
                e.translation = prev.translation
                e.status = prev.status
                if manual:
                    e.notes.pop("official", None)
                for flag in ("edited", "official", "translation_origin", "term_context", "fallback_translator"):
                    if flag in prev.notes and not (flag == "official" and manual):
                        e.notes[flag] = prev.notes[flag]
                n += 1
        if same_language and not manual_only:
            self.glossary.update(old.glossary)
        self.forced_glossary.update(old.forced_glossary)
        return n

    def stats(self) -> Dict[str, int]:
        st = {s.value: 0 for s in EntryStatus}
        for e in self.entries:
            st[e.status.value] += 1
        st["total"] = len(self.entries)
        return st

    def untranslated(self) -> List[Entry]:
        return [e for e in self.entries if e.status == EntryStatus.NEW]

    def failed(self) -> List[Entry]:
        return [e for e in self.entries if e.status == EntryStatus.FAILED]

    def progress_line(self) -> str:
        st = self.stats()
        total = st["total"] or 1
        done = st["translated"] + st["approved"] + st["skipped"]
        return f"{done}/{st['total']} строк ({done * 100 // total}%), ошибок: {st['failed']}"
