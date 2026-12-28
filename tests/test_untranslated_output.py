"""An untranslated token is not proof of a completed translation."""
import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_typed_translation import Model, project


class Replies(Model):
    cache_id = "test:echo"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def translate(self, entries, glossary):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        return {e.id: answer or e.source for e in entries}


def line(text):
    return Entry("p", text, kind=TextKind.DIALOGUE, target_key="u")


@pytest.mark.parametrize("text,answer", [
    ("Use the copper key.", "Воспользуйтесь медным ключом."),
    (r"\I[42]Rope", r"\I[42]Верёвка"),
    ("[pilot] visits the hangar.", "[pilot] заглядывает в ангар."),
])
def test_echo_of_readable_text_retries_and_only_the_answer_is_cached(tmp_path, text, answer):
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        model = Replies(None, answer)
        p = project(tmp_path, line(text))
        stats = TranslationService(model, tm).run(p)
        assert p.entries[0].translation == answer
        assert model.calls == 2 and stats.translated == 1 and stats.failed == 0
        other = Replies()
        q = project(tmp_path / "two", line(text))
        stats = TranslationService(other, tm).run(q)
        assert other.calls == 0 and stats.from_memory == 1 and q.entries[0].translation == answer
    finally:
        tm.close()


def test_exhausted_echo_of_dialogue_is_not_an_approved_translation_or_a_cache_hit(tmp_path):
    text = "Walk past the old well."
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        model = Replies()
        p = project(tmp_path, line(text))
        stats = TranslationService(model, tm).run(p)
        assert p.entries[0].status == EntryStatus.FAILED
        assert not p.entries[0].translation
        assert stats.failed == 1 and stats.translated == stats.skipped == 0
        assert not tm.get_many(model.cache_id, [(text, None)])
    finally:
        tm.close()


@pytest.mark.parametrize("where", ["project", "memory"])
def test_legacy_unchanged_ordinary_line_is_retried(tmp_path, where):
    text, answer = r"\C[4]Strike", r"\C[4]Удар"
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        model = Replies(answer)
        p = project(tmp_path, line(text))
        if where == "memory":
            tm.put_many(model.cache_id, {(text, None): text})
        else:
            old = project(tmp_path, line(text))
            old.entries[0].translation = text
            old.entries[0].status = EntryStatus.APPROVED
            old.save()
            Pipeline(model)._merge_previous(p, old.work_dir)
        stats = TranslationService(model, tm).run(p)
        assert model.calls == 1 and stats.translated == 1
        assert p.entries[0].translation == answer
    finally:
        tm.close()


@pytest.mark.parametrize("token", ["ZQX", "VR"])
def test_unresolved_abbreviation_is_counted_consistently_across_projects(tmp_path, token):
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        for i in range(2):
            p = project(tmp_path / str(i), line(token))
            stats = TranslationService(Replies(), tm).run(p)
            assert p.entries[0].status == EntryStatus.SKIPPED
            assert not p.entries[0].translation
            assert p.entries[0].notes["translation_origin"] == "unchanged"
            assert stats.skipped == 1 and stats.translated == stats.failed == 0
    finally:
        tm.close()


def test_new_camelcase_only_in_output_cannot_generate_unrelated_words(tmp_path):
    p = project(tmp_path, line("Kivoro"))
    model = Replies("KivoRo", "Kivoro настаивает")
    TranslationService(model).run(p)
    assert p.entries[0].status == EntryStatus.SKIPPED
    assert not p.entries[0].translation and model.calls == 1


@pytest.mark.parametrize("origin", ["edited", "official", "forced"])
def test_explicit_identity_is_preserved(tmp_path, origin):
    text = "Use the copper key."
    entry = line(text)
    p = project(tmp_path, entry)
    if origin == "forced":
        p.forced_glossary[text] = text
    else:
        entry.status, entry.translation = EntryStatus.APPROVED, text
        entry.notes[origin] = True
    model = Replies("Другой текст")
    TranslationService(model).run(p)
    assert entry.translation == text and entry.status == EntryStatus.APPROVED
    assert not model.calls
