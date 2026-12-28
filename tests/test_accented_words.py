"""Regression cases for SentencePiece OOV inside a Latin word."""
import pytest

from russificator.translation.machine import MachineTranslator


class NoAccents:
    @staticmethod
    def encode(s, out_type=int):
        return [0 if ord(c) > 127 else 1 for c in s]

    @staticmethod
    def unk_id():
        return 0


@pytest.fixture()
def mt():
    translator = MachineTranslator()
    translator._sp = NoAccents()
    return translator


@pytest.mark.parametrize("word", ["Shíyuè", "Café", "João", "Zoe\u0308", "François", "Søren", "Éva-Marie"])
def test_mask_whole_accented_word(mt, word):
    values = ["[hero]"]
    assert mt._mask_unknown(f"@0 met {word}!", values, "@") == "@0 met @1!"
    assert values == ["[hero]", word]
    assert mt._split_unknown(f"met {word}.") == [(False, "met "), (True, word), (False, ".")]


def test_keep_mixed_symbols_separate(mt):
    values = []
    assert mt._mask_unknown("A♥B! Café→Shop", values, "@") == "A@0B! @1@2Shop"
    assert values == ["♥", "Café", "→"]


def test_segments_keep_accents_and_word_boundaries(mt):
    mt._run = lambda parts: [{"Meet": "Встреть", "at": "в", "home.": "дома."}.get(p, "неверно") for p in parts]
    assert mt._translate_by_segments("Meet Shíyuè at Café [name]") == "Встреть Shíyuè в Café [name]"


def test_invalidate_split_words_only(mt):
    assert mt.rules_version() >= 7
    assert mt.memory_ns("Mystic Café") != mt.memory_ns("Mystic Cafe")
    assert mt.redo("Mystic Café", "Мистическое кафеé", 6)
    assert mt.stale("Go to Zoë", "Идти к Зоë")
    assert not mt.redo("Go to Zoë", "Идти к Zoë", 6)
    assert not mt.redo("Café", "Кафе", 6)
    assert not mt.redo("Next", "Далее", 6)


def test_version_six_cache_migration_and_edited_override(tmp_path, mt):
    from russificator.core.pipeline import Pipeline
    from russificator.core.universal import Entry, EntryStatus, TranslationProject
    from russificator.translation.memory import TranslationMemory
    from russificator.translation.service import TranslationService

    def project():
        p = TranslationProject(tmp_path / "game", "renpy", tmp_path / "work")
        p.entries = [Entry(k, src, target_key=k) for k, src in
                     [("1", "Mystic Café"), ("2", "Meet Shíyuè."), ("3", "Meet José.")]]
        return p
    old = project()
    old.meta.update(translator=f"MachineTranslator:{mt.cache_id}", rules=6)
    for e, value in zip(old.entries, ["Мистическое кафеé", "Познакомьтесь сíюè.", "Познакомьтесь с Хосе."]):
        e.translation, e.status = value, EntryStatus.APPROVED
    old.entries[2].notes["edited"] = True
    old.save()
    current = project()
    Pipeline(mt)._merge_previous(current, old.work_dir)
    assert [e.translation for e in current.entries] == [None, None, "Познакомьтесь с Хосе."]
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(mt.cache_id, {(e.source, None): e.translation for e in old.entries})
        mt.translate = lambda batch, glossary: {e.id: {"1": "Мистическое кафе", "2": "Встречайте Shíyuè."}[e.id]
                                                for e in batch}
        TranslationService(mt, tm).run(current)
        assert [e.translation for e in current.entries] == ["Мистическое кафе", "Встречайте Shíyuè.",
                                                            "Познакомьтесь с Хосе."]
        assert tm.get_many(mt.cache_id, [("Mystic Café", None)])[("Mystic Café", None)] == "Мистическое кафеé"
    finally:
        tm.close()

