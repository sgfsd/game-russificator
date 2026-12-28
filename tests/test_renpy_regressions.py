"""Регрессии на границах сценария, системных строк и отрисовки Ren'Py."""
from __future__ import annotations

from itertools import product

import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, TextKind
from russificator.engines.renpy import rpy_parse
from russificator.engines.renpy.plugin import RenPyPlugin
from tests.test_engines import _project


def test_source_menu_comments_and_styles_are_not_dialogue():
    script = '''
style button:
    thumb "gui/slider/horizontal_[prefix_]thumb.png"
    color "#fff"
    variant "small"
label start:
    menu:  # actions
        "Greet #2": # [+]
            n "Time #1" # textbutton _("Not a label")
        "Go" if seen("#"): # [-]
            pass
    n "{color=#dd00ff}Fine.{/color}"
'''
    found, _ = rpy_parse.extract_texts(script, "story.rpy")
    assert [(t.kind, t.text) for t in found] == [
        ("choice", "Greet #2"), ("dialogue", "Time #1"), ("choice", "Go"),
        ("dialogue", "{color=#dd00ff}Fine.{/color}")]


def test_known_screen_label_survives_path_filter_and_double_extraction():
    found, _ = rpy_parse.extract_texts('''screen quick_menu():
    textbutton _("Q.Save") action QuickSave()
    textbutton _("Q.Load") action QuickLoad()
    textbutton _("foo.ini") action Return()
    textbutton _("Status") action Return()
''', "screen.rpy")
    entries = RenPyPlugin()._entries(found, {})
    assert [e.source for e in entries] == ["Q.Save", "Q.Load", "Status"]


@pytest.mark.parametrize("script,language", [
    ("食堂で二人が座っている。", "ja"),
    ("有人在新开的餐厅里聊天。", "zh"),
    ("사람들이 식당에서 이야기를 나누고 있다.", "ko"),
])
def test_common_strings_cannot_change_scenario_language(tmp_path, script, language):
    root = tmp_path / "book"
    (root / "game").mkdir(parents=True)
    (root / "game/script.rpy").write_text("label start:\n" +
        "".join(f'    n "{{cps=30}}{script}{i}{{/cps}}"\n' for i in range(12)), "utf8")
    common = root / "renpy/common"
    common.mkdir(parents=True)
    (common / "ui.rpy").write_text('text _("Are you sure you want to quit?")\n' * 100, "utf8")
    proj = _project(root, "renpy")
    RenPyPlugin().extract(root, proj)
    Pipeline(None)._source_language(proj)
    assert proj.meta["source_lang"] == language
    assert sum(script in e.source for e in proj.entries) == 12
    assert any(e.scene.startswith("renpy/common/") for e in proj.entries)


def test_single_foreign_label_does_not_switch_language(tmp_path):
    proj = _project(tmp_path / "book", "renpy")
    for i, src in enumerate(["日本語"] + ["Are you sure you want to quit?"] * 40):
        proj.add_entry(Entry(id=str(i), source=src, kind=TextKind.UI,
                             scene="options.rpy" if i == 0 else "renpy/common/buttons.rpy"))
    Pipeline(None)._source_language(proj)
    assert proj.meta["source_lang"] == "en"
    assert not any(e.source == "日本語" for e in proj.entries)


def test_font_aliases_preserve_directories_and_styles(tmp_path):
    from tests.test_fonts import _transformed
    root = tmp_path / "book"
    game = root / "game"
    data = _transformed(0.9, 1.0)
    for rel in ["one/Body.ttf", "two/Body.ttf", "one/Title.ttf"]:
        p = game / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    outside = root / "Unrelated.ttf"
    outside.write_bytes(data)
    proj = _project(root, "renpy")
    proj.meta["renpy_fonts"] = ["/one/Title.ttf", "../Unrelated.ttf", str(outside)]
    mapping, _ = RenPyPlugin()._fonts(game, proj, proj.backup, ["Привет"])
    for b, i in product((False, True), repeat=2):
        assert mapping["/one/Title.ttf", b, i] == mapping["Title.ttf", b, i] == mapping["one/Title.ttf", b, i]
        assert mapping["/one/Body.ttf", b, i] != mapping["/two/Body.ttf", b, i]
        assert ("Body.ttf", b, i) not in mapping
    assert not any("Unrelated" in k[0] for k in mapping)


def test_font_fallback_has_same_aliases(tmp_path, monkeypatch):
    from russificator.fonts import cyrillic
    from tests.test_fonts import _transformed
    root = tmp_path / "book"
    game = root / "game"
    (game / "fonts").mkdir(parents=True)
    (game / "fonts/Main.ttf").write_bytes(_transformed(0.9, 1.0))
    monkeypatch.setattr(cyrillic, "add_cyrillic", lambda *a: None)
    proj = _project(root, "renpy")
    mapping, _ = RenPyPlugin()._fonts(game, proj, proj.backup)
    for b, i in product((False, True), repeat=2):
        assert mapping["/fonts/Main.ttf", b, i] == mapping["Main.ttf", b, i]
        assert mapping["/fonts/Main.ttf", b, i][2] == i
