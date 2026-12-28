"""Scene roles must survive extraction-cache reuse without changing arbitrary names."""
from types import SimpleNamespace

import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.engines.unity import plugin, xunity
from russificator.translation.base import Translator
from russificator.translation.interface import interface_translation
from russificator.translation.service import TranslationService


class Echo(Translator):
    def translate(self, entries, glossary):
        return {e.id: "Дословно" for e in entries}


def test_credit_values_and_reused_words(tmp_path):
    p = TranslationProject(tmp_path, "Unity", tmp_path / "work")
    p.meta["source_lang"] = "en"
    layout = [
        ("Blue Mountain", "UI/Credits/Graphics/Name"),
        ("Luna", "UI/Credits/Artist/Name"),
        ("Ambiguous", "UI/Credits/Code/Name"),
        ("Ambiguous", "UI/Settings/Name"),
        ("Visitor", "Menu/Profile/Name"),
        ("Art", "UI/Credits/Actor/Role"),
        ("Hidden", "UI/Credits/Audio/Name"),
        ("Official", "UI/Credits/Art/Name"),
    ]
    for text in dict(layout):
        e = Entry(text, text, TextKind.UI, EntryStatus.APPROVED, "Старое", target_key=text)
        p.add_entry(e)
    p.entries[-2].notes["edited"] = True
    p.entries[-1].notes["official"] = True
    p.forced_glossary["Luna"] = "Луна"
    p.entries[1].translation = None
    p.entries[1].status = EntryStatus.NEW
    plugin.annotate_ui_roles(p.entries, [{"text": k, "path": v} for k, v in layout])
    TranslationService(Echo()).run(p)
    by_source = {e.source: e for e in p.entries}
    keep = by_source["Blue Mountain"]
    assert keep.status == EntryStatus.SKIPPED and keep.translation is None
    assert keep.notes["translation_origin"] == "credit_name"
    assert by_source["Luna"].translation == "Луна"
    assert [by_source[s].translation for s in ("Visitor", "Ambiguous", "Hidden", "Official")] == ["Старое"] * 4
    assert by_source["Art"].translation == "Арт"


def test_guard_in_live_dictionary_does_not_count_as_a_translation(tmp_path):
    game = SimpleNamespace(root=tmp_path)
    backup = SimpleNamespace(write_text=lambda f, t: f.write_text(t, "utf8"), track_new=lambda f: None)
    (tmp_path / xunity.TRANSLATION_FILE).parent.mkdir(parents=True)
    count = xunity.write_translations(game, backup, {"Close": "Закрыть"}, identities=[
        "Nightingale", "Close", "bad\nfield", "r:something", "//comment",
    ])
    lines = (tmp_path / xunity.TRANSLATION_FILE).read_text("utf8").splitlines()
    assert count == 1
    assert "Nightingale=Nightingale" in lines
    assert "Close=Закрыть" in lines and "Close=Close" not in lines
    assert not any(line.startswith(("bad", "field", "r:", "//comment")) for line in lines)


@pytest.mark.parametrize("size,minimum", [(0.8, "0.48"), (8, "4.8"), (10, "6"), (15, "10"), (48, "29")])
def test_autosize_has_room_for_fractional_and_small_text(size, minimum):
    rules = xunity.resize_rules([dict(path="HUD/Hint", text="Keys", scene=True, size=size)], {"Keys": "Клавиши"})
    assert rules == [f"HUD/Hint=AutoResize(true,{minimum},{size:g})"]


@pytest.mark.parametrize("text, expected", [
    ("ARROW KEYS", "СТРЕЛКИ"), ("move left hand with", "Левая рука:"),
    ("Move Right Hand With", "Правая рука:"), ("PAUSE", "ПАУЗА"),
    ("press F to unmute", "F — вкл. звук"), ("press M to mute", "M — выкл. звук"),
    ("press SPACE to start next level", "ПРОБЕЛ — следующий уровень"),
    ("press ENTER to replay game", "ENTER — играть снова"),
    ("voice volume", "громкость голоса"),
    ("made for the Summer Game Jam\n2025", "Для Summer Game Jam\n2025"),
])
def test_compact_controls_are_not_story_substrings(text, expected):
    assert interface_translation(Entry("ui", text, TextKind.UI), "en") == expected
    assert interface_translation(Entry("story", text, TextKind.DIALOGUE), "en") is None


def test_limit_only_when_used_as_a_value():
    price = Entry("p", "MAX", TextKind.UI)
    plugin.annotate_ui_roles([price], [{"text": "MAX", "path": "Shop/Price/PriceText"}])
    assert interface_translation(price, "en") == "МАКС."
    assert interface_translation(Entry("name", "MAX", TextKind.UI), "en") is None


@pytest.mark.parametrize("src,path,expected", [
    ("Max", "Pick/HeroButtonMax/HeroNameText", True),
    ("Dana Li", "Roster/PlayerButtonDanaLi/PlayerNameText (2)", True),
    ("Nora", "Menu/StudentButtonNora/StudentNameText (0)", True),
    ("Nora", "Menu/StudentButtonAlex/StudentNameText", False),
    ("Nora", "Menu/StudentButtonNora/StudentBioText", False),
    ("Health", "HUD/ItemButtonHealth/ItemNameText", False),
    ("Health", "HUD/Stats/HealthNameText", False),
    ("Continue", "Menu/ButtonContinue/NameText", False),
])
def test_character_picker_requires_both_paths_and_matching_identity(tmp_path, src, path, expected):
    p = TranslationProject(tmp_path, "Unity", tmp_path / "work")
    e = Entry("key", src, TextKind.UI, EntryStatus.TRANSLATED, "Старое", target_key=src)
    p.add_entry(e)
    plugin.annotate_ui_roles([e], [dict(text=src, path=path)])
    stats = TranslationService(Echo()).run(p)
    if expected:
        assert e.notes.get("ui_role") == "character_name"
        assert e.translation is None and stats.skipped == 1
        assert e.notes["translation_origin"] == "character_name"
    else:
        assert e.translation == "Старое"


def test_shared_picker_label_does_not_mask_a_menu_action():
    e = Entry("key", "Hunter", TextKind.UI)
    plugin.annotate_ui_roles([e], [dict(text="Hunter", path="Game/CharacterButtonHunter/CharacterNameText"),
                                   dict(text="Hunter", path="Jobs/JobLabel")])
    assert not e.notes.get("ui_role")


@pytest.mark.parametrize("src,tr", [
    ("You Are Currently <color=blue>Paused</color>.\nWould You Like To <color=#FFA420>Quit</color>?",
     "Игра <color=blue>приостановлена</color>.\nХотите <color=#FFA420>выйти</color>?"),
    ("The game is paused.\r\nDo you want to resume?", "Игра приостановлена.\r\nХотите продолжить?"),
    ("You are paused. Do you want to <color=red>exit</color>?",
     "Игра приостановлена. Хотите <color=red>выйти</color>?"),
])
def test_coloured_pause_confirm_preserves_action_and_markup(src, tr):
    assert interface_translation(Entry("ui", src, TextKind.UI), "en") == tr
    assert interface_translation(Entry("dlg", src, TextKind.DIALOGUE), "en") is None


@pytest.mark.parametrize("src", ["You are paused. Do you want to quit school?",
                                  "The game is paused. Do you want to quit</color>?",
                                  "You are <color=red>paused. Do you want to quit?",
                                  "Work is paused. Do you want to quit?"])
def test_ambiguous_and_unbalanced_controls(src):
    assert interface_translation(Entry("ui", src, TextKind.UI), "en") is None
