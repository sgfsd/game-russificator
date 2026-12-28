"""Executable hook tests and structural guards at cache/export boundaries."""
import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.engines.renpy.plugin import RenPyPlugin, build_table
from russificator.translation import markup
from tests.test_engines import _run_hook


def test_composed_display_labels_require_two_known_parts(tmp_path):
    table = {"SFX: ": "Звуки: ", "Inspect chair": "Осмотреть стул",
             "Now Playing: ": "Сейчас играет: ", "Song - Day": "Песня — день",
             "Objective: ": "Цель: ", "Collect tools": "Собрать инструменты"}
    ns, cfg, stl_cls, _ = _run_hook(tmp_path, table)
    assert cfg.replace_text("SFX: Inspect chair") == "Звуки: Осмотреть стул"
    assert cfg.replace_text("NOW PLAYING: SONG – DAY") == "СЕЙЧАС ИГРАЕТ: ПЕСНЯ — ДЕНЬ"
    assert stl_cls().translate("Objective: Collect tools") == "Цель: Собрать инструменты"
    assert "Objective: Collect tools" not in ns["_ru_missed"]
    for x in ("SFX: missing", "SFX: [player]", "Unknown: Inspect chair", "SFX: inspect_chair"):
        assert cfg.replace_text(x) == x
    ns["_ru_on"][0] = False
    assert cfg.replace_text("SFX: Inspect chair") == "SFX: Inspect chair"


def test_display_aliases_fail_closed_on_ambiguity_code_and_tagged_values(tmp_path):
    table = {"Open file": "Открыть", "OPEN FILE": "Выбрать", "Check item": "Проверить",
             "SFX: ": "Эффект: ", "Bad text": "[bad]", "Item_Key": "Предмет",
             "SFX: Open file": "Переопределение"}
    ns, cfg, stl, _ = _run_hook(tmp_path, table)
    assert cfg.replace_text("SFX: Open file") == "Переопределение"
    assert cfg.replace_text("CHECK ITEM") == "ПРОВЕРИТЬ"
    assert cfg.replace_text("Open File") == "Open File"
    assert cfg.replace_text("ITEM_KEY") == "ITEM_KEY"
    assert cfg.replace_text("SFX: Bad text") == "SFX: Bad text"
    assert stl().translate("CHECK ITEM") == "CHECK ITEM"  # internal lookups remain case-sensitive
    assert cfg.replace_text("  CHECK ITEM ") == "  ПРОВЕРИТЬ "
    assert cfg.replace_text("SFX: Open File") == "SFX: Open File"


def test_renpy_records_unhandled_cjk_dialogue(tmp_path):
    ns, cfg, stl, _ = _run_hook(tmp_path, {})
    cfg.say_menu_text_filter("食事が終わった。")
    assert "食事が終わった。" in ns["_ru_missed"]


@pytest.mark.parametrize("original,bad", [
    ("<b><i>Text</i></b>", "<b><i>Текст</b></i>"),
    ("{b}Name{/b}", "{/b}Имя{b}"),
    ("<color=#fff>Sender</color>", "</color>Отправитель<color=#fff>"),
    ("%s collected %d", "%d получил %s"),
    ("{size=20}Text{/size}", "{size=20}{/size}Текст"),
    ("[b]Hello[/b]", "[/b]Привет[b]"),
])
def test_equal_token_multiset_is_not_enough(original, bad):
    assert not markup.same_markup(original, bad)


def test_balanced_islands_can_change_order():
    assert markup.same_markup("<b>Hot</b> <i>days</i>", "<i>Дни</i> <b>жаркие</b>")
    assert markup.same_markup("{0} of {1}", "{1} из {0}")
    assert markup.same_markup("[a] and [b]", "[b] и [a]")
    assert markup.same_markup("[i] and [color]", "[color] и [i]")


def test_renpy_aliases_cannot_introduce_an_expression():
    e = Entry("1", "Score [n]", TextKind.UI, EntryStatus.APPROVED, "Счёт [n]", notes={"orig": "Score"})
    table = build_table([e])
    assert table["Score [n]"] == "Счёт [n]"
    assert "Score" not in table


def test_failed_renpy_injection_is_visible_in_project(tmp_path):
    (tmp_path / "game").mkdir()
    project = TranslationProject(tmp_path, "renpy", tmp_path / "work")
    e = Entry("1", "Score [n]", TextKind.UI, EntryStatus.APPROVED, "Счёт [new_n]")
    project.add_entry(e)
    with pytest.raises(RuntimeError):
        RenPyPlugin().inject(tmp_path, project)
    assert e.status == EntryStatus.FAILED and e.notes["injection_error"]
    assert project.meta["renpy_dropped"] == 1


def test_renpy_positioned_labels_and_pretranslated_names_fit_original_width(tmp_path):
    from russificator.engines.renpy.plugin import META_KEY
    from tests.test_engines import _run_hook

    src = "Click {b}Verify{/b} once they are all selected."
    dst = "Нажмите {b}Проверить{/b} после того, как все они выбраны."
    table = {src: dst, "Mrs. Lily": "Миссис. Лили", "Load": "Загрузить",
             META_KEY: {"fit": [src, "Mrs. Lily", "Load"], "names": ["Mrs. Lily"]}}
    _, _, _, Text = _run_hook(tmp_path, table)
    label = Text(src)
    label.style.xpos = 745
    label.style.ypos = 358
    label.style.size = 22
    assert label.render(1920, 1080, 0, 0).width <= 400
    # Character names arrive already translated by the string translator.
    assert Text("Миссис. Лили").render(1920, 1080, 0, 0).width <= 99
    assert Text("Mrs. Lily").render(1920, 1080, 0, 0).width <= 99
    # A normal flow layout keeps the previous safety margin.
    assert Text("Load").render(1920, 1080, 0, 0).width == 90


def test_renpy_reversed_name_mapping_does_not_pick_an_ambiguous_source(tmp_path):
    from russificator.engines.renpy.plugin import META_KEY
    from tests.test_engines import _run_hook

    table = {"A": "Длинное имя", "Alex": "Длинное имя",
             META_KEY: {"fit": ["A", "Alex"], "names": ["A", "Alex"]}}
    _, _, _, Text = _run_hook(tmp_path, table)
    assert Text("Длинное имя").render(1920, 1080, 0, 0).width == 110


def test_renpy_wrapped_button_reflows_only_when_source_fits_one_row(tmp_path):
    from russificator.engines.renpy.plugin import META_KEY

    table = {"About": "Об игре", "Area": "Новая\nзона", "Long label": "Длинная подпись",
             META_KEY: {"fit": ["About", "Area", "Long label"]}}
    ns, _, _, Text = _run_hook(tmp_path, table)
    size = Text.size

    def wrapped(self, width=4096, height=4096, st=0, at=0):
        w, h = size(self, width, height, st, at)
        text = self.text_parameter[0]
        if (w > width or ("\n" in table.get(text, "") and not ns["_ru_measure"][0])):
            return w / 2, h * 2
        return w, h

    Text.size = wrapped
    # A legitimately wrapped source/explicit line break must remain unchanged.
    assert Text("Long label").render(60, 20, 0, 0).height == 40
    assert Text("Area").render(60, 20, 0, 0).height == 40
    label = Text("About")
    assert label.render(60, 100, 0, 0).height == 40
    compact = label.render(60, 20, 0, 0)
    assert compact.height <= 20 and 50 <= compact.width <= 60
    # The measurement key includes the container height.
    assert label.render(60, 100, 0, 0).height == 40
    ns["_ru_on"][0] = False
    assert label.render(60, 20, 0, 0).width == 50


def test_adjacent_panel_keeps_width_when_label_expands_in_wrapped_row(tmp_path):
    """Even one child beyond the allocated width wraps a neighbouring column."""
    from russificator.engines.renpy.plugin import META_KEY
    table = {"Reset": "Сбросить", "Default menu": "Меню по умолчанию",
             META_KEY: {"fit": ["Reset", "Default menu"]}}
    ns, _, _, Text = _run_hook(tmp_path, table)
    label = Text("Reset")
    # The normal growth margin must never exceed the parent allocation.
    assert label.render(65, 32118, 0, 0).width <= 65
    assert label.render(110, 32118, 0, 0).width == 80
    # No additional constraint if even the source overflowed.
    assert label.render(30, 32118, 0, 0).width == 80
    ns["_ru_on"][0] = False
    assert label.render(65, 32118, 0, 0).width == 50


def test_scroll_viewport_does_not_gain_extra_line_above_next_slider(tmp_path):
    from russificator.engines.renpy.plugin import META_KEY
    ns, cfg, _, Text = _run_hook(tmp_path, {
        "Default menu": "Меню по умолчанию",
        META_KEY: {"fit": ["Default menu"]}})
    cfg.screen_height = 1080
    size = Text.size

    def wrapped(self, width=4096, height=4096, st=0, at=0):
        w, h = size(self, width, height, st, at)
        return (w / 2, h * 2) if w > width else (w, h)

    Text.size = wrapped
    label = Text("Default menu")
    assert label.render(140, 32749, 0, 0).height <= 20
    assert label.render(140, 120, 0, 0).height == 40
