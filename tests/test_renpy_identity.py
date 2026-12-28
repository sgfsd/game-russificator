"""A displayed NVL speaker is often a lookup key until its Text is rendered."""
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.engines.renpy import plugin
from tests.test_engines import _run_hook


def test_name_identity_controls_the_avatar_until_render(tmp_path):
    name = "lunarfox"
    table = {name: "Лис", "Settings": "Настройки",
             plugin.META_KEY: {"identity_names": [name]}}
    _, config, translator, _ = _run_hook(tmp_path, table)
    who = translator().translate(name)
    icons = {name: "animal.png"}
    assert icons.get(who, "blank.png") == "animal.png"
    assert config.replace_text(who) == "Лис"
    assert translator().translate("Settings") == "Настройки"
    config.underlay[0]["alt_K_t"].__globals__["_ru_on"][0] = False
    assert config.replace_text(who) == name


def test_identity_metadata_is_independent_of_measurement():
    def name(src, dst):
        return Entry("n", src, TextKind.CHARACTER_NAME, status=EntryStatus.APPROVED, translation=dst)

    entries = [name("lunarfox", "Лис"), name("Alex", "Александр"),
               name("Dr. [user]", "Доктор [user]"), name("{b}Cat{/b}", "{b}Кот{/b}"),
               name("unchanged", "unchanged"), Entry("d", "Server", TextKind.DIALOGUE)]
    meta = plugin.display_metadata(entries, plugin.build_table(entries))
    assert meta["identity_names"] == ["Alex", "lunarfox"]
    assert "lunarfox" not in meta["fit"] and "Alex" in meta["names"]
    assert plugin.display_metadata(entries[:1], {"lunarfox": "Лис"})["identity_names"] == ["lunarfox"]


def test_original_game_localization_keeps_priority(tmp_path):
    table = {"Ada": "Эйда", plugin.META_KEY: {"identity_names": ["Ada"]}}
    _, _, translator, _ = _run_hook(tmp_path, table, {"Ada": "Ада"})
    assert translator().translate("Ada") == "Ада"
