"""Regression tests for display roles, persistence and the memory boundary."""
import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.translation.base import Translator
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService


class Model(Translator):
    cache_id = "test:roles"

    def translate(self, entries, glossary):
        return {e.id: "Машинный вариант" for e in entries}


def project(path, *entries, language="en"):
    p = TranslationProject(path, "renpy", path / "work")
    p.meta["source_lang"] = language
    for entry in entries:
        p.add_entry(entry)
    return p


@pytest.mark.parametrize("source,translated,language,kind", [
    ("Q.Save", "Б.Сохр.", "en", TextKind.UI),
    ("QLoad", "Б.Загр.", "ja", TextKind.UI),
    ("Prefs", "Настр.", "pt", TextKind.UI),
    (" Carregar ", " Загрузить ", "pt", TextKind.UI),
    ("Sair", "Выйти", "pt", TextKind.UI),
    ("Ir", "Идти", "pt", TextKind.CHOICE),
    ("PAUSE MENU", "МЕНЮ ПАУЗЫ", "en", TextKind.UI),
    ("Playtime:", "Время игры:", "en", TextKind.UI),
    ("Set Up A Game Controller", "Настроить геймпад", "en", TextKind.UI),
    ("press SPACE to start game", "ПРОБЕЛ — начать игру", "en", TextKind.OTHER),
])
def test_typed_label_before_stale_memory_and_separate_dialogue(tmp_path, source, translated, language, kind):
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(Model.cache_id, {(source, None): "Старое значение"})
        ui = Entry("ui", source, kind=kind)
        line = Entry("line", source, kind=TextKind.DIALOGUE)
        p = project(tmp_path, ui, line, language=language)
        TranslationService(Model(), tm).run(p)
        assert ui.translation == translated
        assert ui.notes["translation_origin"] == "interface"
        assert ui.status == EntryStatus.APPROVED
        assert line.translation != translated
        assert tm.get_many(Model.cache_id, [(source, None)])[(source, None)].strip() == "Старое значение"
    finally:
        tm.close()


def test_context_rules_do_not_rewrite_manual_official_or_forced(tmp_path):
    a, b, c = [Entry(i, "Prefs", TextKind.UI, EntryStatus.APPROVED, "Особое", target_key=i)
               for i in ("user", "official", "old")]
    a.notes["edited"] = True
    b.notes["official"] = True
    old = project(tmp_path, a, b, c)
    old.save()
    new = project(tmp_path, *(Entry(e.id, e.source, e.kind, target_key=e.id) for e in old.entries))
    Pipeline(Model())._merge_previous(new, new.work_dir)
    TranslationService(Model()).run(new)
    assert new.entries[0].notes.get("edited") and new.entries[1].notes.get("official")
    assert [e.translation for e in new.entries] == ["Особое", "Особое", "Настр."]
    fresh = project(tmp_path, Entry("forced", "Prefs", TextKind.UI))
    fresh.forced_glossary["Prefs"] = "Параметры"
    TranslationService(Model()).run(fresh)
    assert fresh.entries[0].translation == "Параметры"


def test_provider_change_keeps_manual_values_and_forced_terms_only(tmp_path):
    old = project(tmp_path, *(Entry(k, "Prefs", TextKind.UI, EntryStatus.APPROVED, value, target_key=k)
                              for k, value in [("edited", "Мой вариант"), ("machine", "Префсы")]))
    old.entries[0].notes["edited"] = True
    old.forced_glossary["First"] = "Первый"
    old.glossary["Tool"] = "Старый авто"
    old.meta["translator"] = "Previous:another"
    old.save()
    new = project(tmp_path, *(Entry(e.id, e.source, e.kind, target_key=e.id) for e in old.entries))
    Pipeline(Model())._merge_previous(new, new.work_dir)
    assert new.entries[0].translation == "Мой вариант" and new.entries[0].notes["edited"]
    assert new.entries[1].translation is None
    assert new.forced_glossary == {"First": "Первый"} and "Tool" not in new.glossary


def test_memory_does_not_cross_source_languages(tmp_path):
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(Model.cache_id, {("Tempo", None): "Темп"})
        p = project(tmp_path, Entry("pt", "Tempo", TextKind.DIALOGUE), language="pt")
        model = Model()
        model.source_lang = "pt"
        TranslationService(model, tm).run(p)
        assert p.entries[0].translation == "Машинный вариант"
        assert tm.get_many(Model.cache_id, [("Tempo", None)])[("Tempo", None)] == "Темп"
        p.entries[0].status = EntryStatus.NEW
        assert TranslationService(model, tm).run(p).from_memory == 1
    finally:
        tm.close()


def test_do_not_merge_machine_results_across_different_roles_and_languages(tmp_path):
    e = Entry("old", "Tempo", TextKind.UI, EntryStatus.APPROVED, "Темп", target_key="t")
    old = project(tmp_path, e)
    for lang, role in [("pt", TextKind.UI), ("en", TextKind.DIALOGUE)]:
        fresh = project(tmp_path, Entry("new", "Tempo", role, target_key="t"), language=lang)
        assert fresh.merge_translations(old) == 0
        assert not fresh.entries[0].translation
