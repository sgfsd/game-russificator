"""Infer inflection only for one proven numeric slot. No noun dictionary or paid calls."""
import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.engines.renpy import plugin
from russificator.translation.base import Translator
from russificator.translation.service import TranslationService
from tests.test_engines import _run_hook


class Local(Translator):
    def __init__(self):
        self.calls = []

    def translate(self, entries, glossary):
        raise AssertionError("Already translated entry")

    def probe_counts(self, texts):
        self.calls.extend(texts)
        return ["Нашли 1 монету.", "Нашли 2 монеты.", "Нашли 5 монет."]


def example(tmp_path, source="You found [n] coins.", translated="Получено [n] монет.", **notes):
    p = TranslationProject(tmp_path, "renpy", tmp_path / "p")
    p.meta["source_lang"] = "en"
    p.add_entry(Entry("id", source, TextKind.DIALOGUE, EntryStatus.APPROVED, translated, notes=notes))
    return p


def runtime(tmp_path, p):
    table = plugin.build_table(p.entries)
    table[plugin.META_KEY] = plugin.display_metadata(p.entries, table)
    return _run_hook(tmp_path, table)


def test_context_forms_selected_only_at_display(tmp_path):
    p = example(tmp_path, translated="Вы нашли [n] монет.")
    m = Local()
    TranslationService(m).run(p)
    assert m.calls == ["You found 1 coins.", "You found 2 coins.", "You found 5 coins."]
    ns, config, _, _ = runtime(tmp_path, p)
    assert config.say_menu_text_filter("You found [n] coins.") == "Вы нашли [n] монет."
    for i, form in [(0, "монет"), (1, "монету"), (4, "монеты"), (5, "монет"),
                    (11, "монет"), (12, "монет"), (14, "монет"), (21, "монету"),
                    (102, "монеты"), (111, "монет"), (224, "монеты")]:
        assert config.replace_text("Вы нашли %d монет." % i) == "Вы нашли %d %s." % (i, form)
    for s in ["Вы нашли 2.5 монет.", "Вы нашли +2 монет.", "Не нашли 2 монет.",
              "Вы нашли 2 монет. Продолжить?", "Вы нашли [n] монет.", "Вы нашли имя монет."]:
        assert config.replace_text(s) == s
    ns["_ru_on"][0] = False
    assert config.replace_text("Вы нашли 2 монет.") == "Вы нашли 2 монет."


def test_other_noun_and_no_false_match_for_a_different_slot(tmp_path):
    p = example(tmp_path, "Time left: [time] seconds.", "Осталось [time] секунд.")
    m = Local()
    m.probe_counts = lambda texts: ["Осталось 1 секунда.", "Осталось 2 секунды.", "Осталось 5 секунд."]
    TranslationService(m).run(p)
    _, cfg, _, _ = runtime(tmp_path, p)
    assert cfg.replace_text("Осталось 32 секунд.") == "Осталось 32 секунды."
    assert cfg.replace_text("Осталось 32 секунд!") == "Осталось 32 секунд!"


@pytest.mark.parametrize("outputs", [
    ["Испытание 1 монету.", "Испытание 2 сокровища.", "Испытание 5 монет."],
    ["Нашли 1 монету.", "Нашли 2 монеты?", "Нашли 5 монет."],
    ["Нашли 1 монету.", "Нашли 3 монеты.", "Нашли 5 монет."],
    ["Нашли 1 монету.", "Нашли 2 монеты.", "Нашли 5 монет [key]."],
    ["Нашли 1 штуку.", "Нашли 2 штуки.", "Нашли 5 штук."],
    ["1 монету", "2 монеты"],
])
def test_disagreement_keeps_old_text(tmp_path, outputs):
    p = example(tmp_path)
    m = Local()
    m.probe_counts = lambda texts: outputs
    TranslationService(m).run(p)
    _, config, _, _ = runtime(tmp_path, p)
    assert config.replace_text("Получено 2 монет.") == "Получено 2 монет."


@pytest.mark.parametrize("notes", [{"official": True}, {"edited": True}])
def test_does_not_rewrite_a_manual_or_official_counter(tmp_path, notes):
    p = example(tmp_path, **notes)
    m = Local()
    TranslationService(m).run(p)
    assert not m.calls


@pytest.mark.parametrize("src", ["You found [n!t] coins.", "You found [n] [thing].", "You found [n]!",
                                 "You found [n] coins and [n] keys.", "You found [count()] coins."])
def test_expressions_and_multiple_slots_are_not_probed(tmp_path, src):
    p = example(tmp_path, src)
    m = Local()
    TranslationService(m).run(p)
    assert not m.calls


def test_providers_without_explicit_local_support_get_no_extra_requests(tmp_path):
    class Other(Local):
        probe_counts = None

        def translate_texts(self, texts):
            raise AssertionError("Do not ask me")

    p = example(tmp_path)
    TranslationService(Other()).run(p)
    assert p.entries[0].translation == "Получено [n] монет."
