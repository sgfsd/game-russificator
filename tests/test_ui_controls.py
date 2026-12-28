"""Short controls, switches and authorship remain distinct from prose."""

import pytest

from russificator.core.universal import Entry, TextKind
from russificator.engines.unity.plugin import annotate_ui_roles
from russificator.translation.interface import interface_translation


@pytest.mark.parametrize("src,expected", [
    ("undo: Q", "Отм.: Q"), ("hide: H", "Скр.: H"),
    ("UNDO: Z", "ОТМ.: Z"), ("hide:F2", "Скр.:F2"),
    ("ENTER SET", "ENTER — ВЫБОР"), ("ESC BACK", "ESC — НАЗАД"),
    ("RETURN CONFIRM", "RETURN — ОК"),
    ("REDUCED EFFECTS  OFF", "МЕНЬШЕ ЭФФЕКТОВ  ВЫКЛ."),
    ("Reduced Effects: On", "Меньше эффектов: Вкл."),
    ("Effects", "Эффекты"), ("WISHLIST", "ЖЕЛАЕМОЕ"),
    ("FULL GAME", "ВСЯ ИГРА"),
])
def test_small_controls_preserve_the_key_and_state(src, expected):
    assert interface_translation(Entry("ui", src, TextKind.UI), "en") == expected
    assert interface_translation(Entry("d", src, TextKind.DIALOGUE), "en") is None


@pytest.mark.parametrize("text", ["turn off", "run: away", "undo: [key]", "ENTER SPACE STATION",
                                  "HIDE AND SEEK", "WISHLIST_PREFIX", "SET OFF", "EFFECTS OF MAGIC"])
def test_control_words_are_not_substring_replacements(text):
    assert interface_translation(Entry("ui", text, TextKind.UI), "en") is None


@pytest.mark.parametrize("credit", ["(C)2021-23 TJC", "© 2024 Moon Games", "(c) 1999–2001 A. Rose"])
def test_short_copyright_notice_is_not_a_sentence(credit):
    label = Entry("ui", credit, TextKind.UI)
    annotate_ui_roles([label], [{"text": credit, "path": "Canvas/Footer/Notice"}])
    assert label.notes.get("ui_role") == "credit_name"


@pytest.mark.parametrize("src", ["2020 Games", "© Cancel", "(C) 2025 All rights reserved.",
                                 "© 2020 Team. Press any key"])
def test_unrelated_or_mixed_notices_are_not_protected(src):
    entry = Entry("s", src, TextKind.UI)
    annotate_ui_roles([entry], [{"text": src, "path": "Canvas/Footer/Notice"}])
    assert "ui_role" not in entry.notes
