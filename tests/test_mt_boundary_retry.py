"""OPUS and Argos must handle chat boundaries without changing source keys."""
from types import SimpleNamespace

import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TranslationProject
from russificator.translation.machine import MachineTranslator
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_accented_words import NoAccents


@pytest.fixture(params=["primary", "secondary"])
def model(request):
    tr = MachineTranslator()
    if request.param == "primary":
        tr._big = SimpleNamespace(src=NoAccents())
    else:
        tr._sp = NoAccents()
        tr._tr = object()
    return tr


def test_spurious_english_suffix_retried_with_boundary_instead_of_truncating(model):
    src = "The afternoon train would arrive at seven"
    calls = []

    def answer(lines):
        calls.extend(lines)
        return ["Дневной поезд прибудет в семь." if t.endswith(".")
                else "Поезд прибудет в семь Download now" for t in lines]

    model._run = answer
    assert model.translate_texts([src, src]) == ["Дневной поезд прибудет в семь"] * 2
    assert calls == [src, src + "."]


@pytest.mark.parametrize("tail", ["Winter Sun", "West Point", "PC VR", "Steam", "Music on"])
def test_proper_names_source_phrases_and_keys_do_not_expire(model, tail):
    src = "Watch the clouds" + (" Music on" if tail == "Music on" else "")
    assert not model.stale(src, "Наблюдай за облаками " + tail)
    assert not model.stale(src, "Наблюдай за облаками [zone_id]")


def test_retry_may_not_silently_drop_a_number_or_marker(model):
    src = "Wait for 28 hours"
    bad = "Ждите 28 часов Sign up"
    model._run = lambda lines: ["Подождите несколько часов." if t.endswith(".") else bad for t in lines]
    assert model.translate_texts([src])[0] != "Подождите несколько часов"
    assert model.stale(src, bad)


def test_bad_cache_and_saved_project_are_retried_while_edits_survive(tmp_path, model):
    src = "The guards returned to the palace"
    bad = "Стража вернулась во дворец Read more"

    def fresh():
        p = TranslationProject(tmp_path, "unity", tmp_path / "work")
        p.entries = [Entry(k, src, target_key=k) for k in ("a", "b")]
        return p

    old = fresh()
    old.meta.update(translator=f"MachineTranslator:{model.cache_id}", rules=7)
    for e in old.entries:
        e.translation, e.status = bad, EntryStatus.APPROVED
    old.entries[1].notes["edited"] = True
    old.save()
    current = fresh()
    Pipeline(model)._merge_previous(current, current.work_dir)
    assert [e.translation for e in current.entries] == [None, bad]
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(model.memory_ns(src), {(src, None): bad})
        model._run = lambda lines: ["Караул вернулся во дворец" for t in lines]
        stats = TranslationService(model, tm).run(current)
        assert stats.from_memory == 0
        assert [e.translation for e in current.entries] == ["Караул вернулся во дворец", bad]
        follow = fresh()
        assert TranslationService(model, tm).run(follow).from_memory == 1
    finally:
        tm.close()
