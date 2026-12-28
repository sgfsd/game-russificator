"""Keep UI item mentions consistent without propagating choices between games."""
from types import SimpleNamespace

import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation.terms import polish


def ui(source, tr, *, scene="shop", kind=TextKind.UI, **notes):
    return Entry(id=source, source=source, translation=tr, kind=kind, scene=scene,
                 status=EntryStatus.TRANSLATED, notes=notes)


def panel():
    return [
        ui("Silver Bell", "Серебряный колокол"),
        ui("Ring silver bell", "Позвонить в серебристый колокол"),
        ui("Find a silver bell nearby", "Найти серебристый колокол рядом"),
        ui("Sell silver bell", "ПРОДАТЬ СЕРЕБРИСТЫЙ КОЛОКОЛ"),
    ]


def run(entries, forced=None):
    project = SimpleNamespace(entries=entries, forced_glossary=forced or {}, meta={"source_lang": "en"})
    return polish(project, forced or {})


def test_project_ui_label_matches_sibling_prompts_independent_of_extraction_order():
    entries = panel()
    assert run(entries[::-1]) == 3
    assert [e.translation for e in entries] == [
        "Серебряный колокол", "Позвонить в серебряный колокол",
        "Найти серебряный колокол рядом", "ПРОДАТЬ СЕРЕБРЯНЫЙ КОЛОКОЛ",
    ]
    assert run(entries) == 0


def test_another_label_and_a_feminine_ending():
    entries = [ui("Cold Lake", "Холодная заводь", kind=TextKind.ITEM_NAME),
               ui("Cold lake discovered", "Прохладная заводь открыта"),
               ui("Cold lake nearby", "Прохладная заводь рядом")]
    assert run(entries) == 2
    assert entries[-1].translation == "Холодная заводь рядом"


def test_no_broad_replacement_when_there_is_not_enough_evidence():
    anchor, prompt, second, _ = panel()
    assert run([anchor, prompt, prompt, ui(second.source, second.translation, scene="other")]) == 0
    assert run([anchor, prompt, second, ui("Silver Bell", "Лунный колокол")]) == 0
    assert run([anchor, prompt, second, ui("Shiny Bell", "Серебристый колокол")]) == 0
    assert run([prompt, second]) == 0


@pytest.mark.parametrize("candidate", [
    ui("To silver bell", "К серебристому колоколу"),
    ui("Use silver bell", "Использовать серебристый колокол", kind=TextKind.DIALOGUE),
    ui("Use silver bell", "Использовать серебристый колокол", scene="elsewhere"),
    ui("Give silver bell", "Передать [id] серебристый колокол"),
    ui("Buy silver bell", "Купить {i}серебристый колокол{/i}"),
    ui("Buy silver bells", "Купить серебристый колокол"),
    ui("Try silver bell", "Взять серебристый колокол", edited=True),
    ui("Try silver bell", "Взять серебристый колокол", official=True),
    ui("Try silver bell", "Взять серебристый колокол", translation_origin="interface"),
    ui("Try silver bell or bell", "Взять серебристый колокол или колокол"),
])
def test_preserve_non_ui_user_context_inflection_and_ambiguous_matches(candidate):
    before = candidate.translation
    run(panel() + [candidate])
    assert candidate.translation == before


def test_respect_forced_full_prompt_and_hard_limit():
    entries = panel()
    extra = ui("Try silver bell", "Взять серебристый колокол")
    extra.max_length = 12
    before = entries[1].translation
    run(entries + [extra], {entries[1].source: before})
    assert entries[1].translation == before
    assert extra.translation == "Взять серебристый колокол"
