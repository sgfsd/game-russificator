"""Identical Ren'Py dialogue can have different translations at different statements."""
import json

import pytest

from russificator.core.backup import GameBackup
from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.engines.renpy import plugin
from tests.test_engines import _run_hook
from tests.test_renpy_layers import _rpyc, fake_renpy  # noqa: F401


def _project(tmp_path):
    root = tmp_path / "story"
    (root / "game").mkdir(parents=True, exist_ok=True)
    p = TranslationProject(root, "renpy", tmp_path / "work")
    p.backup = GameBackup(root)
    return p


def _game(tmp_path, entries):
    p = _project(tmp_path)
    p.entries = entries
    engine = plugin.RenPyPlugin()
    engine._fonts = lambda *a: ({}, [])
    engine.inject(p.game_dir, p)
    table = json.loads((p.game_dir / "game" / plugin.TL_FILE).read_text(encoding="utf-8"))
    ns, cfg, translator, _ = _run_hook(tmp_path, table)
    return ns, cfg, translator, table


def _entry(scene, line, dst, src="All right.", kind=TextKind.DIALOGUE, **kwargs):
    return Entry(str(line), src, kind, status=EntryStatus.APPROVED, translation=dst,
                 scene=scene, speaker="Sam", target_key="rt:shared", notes={"line": line, **kwargs})


def _source_game(tmp_path, repeated_comment=False):
    p = _project(tmp_path)
    base = p.game_dir / "game"
    ru = base / "tl/ru"
    ru.mkdir(parents=True)
    for f, label, result in (("a", "left", "Ладно."), ("b", "right", "Всё в порядке.")):
        (base / (f + ".rpy")).write_text('label ' + label + ':\n    e "All right."\n', encoding="utf8")
        ref = "a" if repeated_comment else f
        (ru / (f + ".rpy")).write_text(
            f'# game/{ref}.rpy:2\ntranslate ru {label}_123:\n\n    # e "All right."\n    e "{result}"\n',
            encoding="utf8")
    plugin.RenPyPlugin().extract(p.game_dir, p)
    return [e for e in p.entries if e.source == "All right."]


def test_distinct_author_translations_in_source_files(tmp_path):
    entries = _source_game(tmp_path)
    assert [(e.scene, e.translation) for e in entries] == [("a.rpy", "Ладно."), ("b.rpy", "Всё в порядке.")]
    assert all(e.notes.get("official") == "tl/ru" for e in entries)


def test_ambiguous_or_stale_comment_must_not_select_arbitrary_dialogue(tmp_path):
    assert all(e.translation is None for e in _source_game(tmp_path, True))


@pytest.mark.parametrize("language, pair", [
    ("ru", ["Мне уже пора.", "Я закончил."]),
    ("english", ["I must go now.", "I'm done here."]),
])
def test_compiled_alternate_layers_share_text_but_not_location(tmp_path, fake_renpy, language, pair):
    n = fake_renpy
    p = _project(tmp_path)
    base = p.game_dir / "game"
    folder = base / "tl" / language
    folder.mkdir(parents=True)
    src = "今日はこれで終わりにします。"
    def block(lang, i, line, value):
        return n("Translate", identifier="branch_%d" % i, language=lang, linenumber=line,
                 block=[n("Say", who="k", what=value, linenumber=line)])
    (base / "events.rpyc").write_bytes(_rpyc([block(None, i, i + 6, src) for i in (0, 1)]))
    (folder / "events.rpyc").write_bytes(_rpyc([block(language, i, 500 + i, pair[i]) for i in (1, 0)]))
    plugin.RenPyPlugin().extract(p.game_dir, p)
    if language == "ru":
        assert [e.translation for e in p.entries] == pair
    else:
        assert [e.source for e in p.entries] == pair
        assert [e.notes["orig"] for e in p.entries] == [src, src]
        for i, e in enumerate(p.entries):
            e.status, e.translation = EntryStatus.APPROVED, ("Мне пора.", "Уже всё.")[i]
        ns, cfg, _, _ = _game(tmp_path, p.entries)
        ns["renpy"].get_filename_line = lambda: ("game/events.rpy", 7)
        assert cfg.say_menu_text_filter(src) == "Уже всё."
        ns["renpy"].get_filename_line = lambda: ("game/tl/english/events.rpy", 500)
        ns["renpy"].get_translation_identifier = lambda: "branch_0"
        assert cfg.say_menu_text_filter(pair[0]) == "Мне пора."


def test_runtime_uses_real_position_without_cross_scene_or_ui_leak(tmp_path):
    a = _entry("chapter/a.rpy", 12, "Согласен.")
    b = _entry("chapter/b.rpy", 12, "В порядке.")
    ns, cfg, translator, table = _game(tmp_path, [a, b])
    assert "All right." not in table
    ns["renpy"].get_filename_line = lambda: ("game/chapter/b.rpy", 12)
    assert cfg.say_menu_text_filter(a.source) == b.translation
    ns["renpy"].get_filename_line = lambda: (r"game\chapter\a.rpy", 12)
    assert cfg.say_menu_text_filter(a.source) == a.translation
    ns["renpy"].get_filename_line = lambda: ("game/chapter/b.rpy", 13)
    assert cfg.say_menu_text_filter(a.source) == a.source
    assert translator().translate(a.source) == cfg.replace_text(a.source) == a.source
    ns["renpy"].get_filename_line = lambda: ("game/chapter/b.rpy", 12)
    ns["_ru_on"][0] = False
    assert cfg.say_menu_text_filter(a.source) == a.source


def test_runtime_translation_identifier_when_scene_is_in_another_language(tmp_path):
    entries = _source_game(tmp_path)
    ns, cfg, _, _ = _game(tmp_path, entries)
    ns["renpy"].get_translation_identifier = lambda: "right_123"
    assert cfg.say_menu_text_filter("All right.") == "Всё в порядке."
    ns["renpy"].get_translation_identifier = lambda: "missing"
    assert cfg.say_menu_text_filter("All right.") == "All right."


def test_ui_retains_its_own_flat_translation(tmp_path):
    a = _entry("a.rpy", 2, "Договорились.")
    other = _entry("b.rpy", 7, "Хорошо", kind=TextKind.UI)
    ns, cfg, translator, _ = _game(tmp_path, [a, other])
    ns["renpy"].get_filename_line = lambda: ("game/a.rpy", 2)
    assert cfg.say_menu_text_filter(a.source) == a.translation
    assert translator().translate(a.source) == cfg.replace_text(a.source) == other.translation


def test_source_fallback_does_not_reintroduce_unsafe_variants(tmp_path):
    a = _entry("a.rpy", 3, "Привет, [name].", "Hello [name].")
    b = _entry("a.rpy", 4, "Привет, [other].", "Hello [name].")
    ns, cfg, _, _ = _game(tmp_path, [a, b])
    assert b.status == EntryStatus.FAILED
    ns["renpy"].get_filename_line = lambda: ("game/a.rpy", 4)
    assert cfg.say_menu_text_filter(a.source) == a.source
    ns["renpy"].get_filename_line = lambda: ("game/a.rpy", 3)
    assert cfg.say_menu_text_filter(a.source) == a.translation


def test_uniform_translations_keep_flat_editable_dictionary(tmp_path):
    ns, cfg, _, table = _game(tmp_path, [_entry("a.rpy", i, "В порядке.") for i in (1, 3, 5)])
    assert table["All right."] == "В порядке."
    assert cfg.say_menu_text_filter("All right.") == "В порядке."


def test_merge_cannot_spread_edit_across_same_speaker_and_text(tmp_path):
    old, new = _project(tmp_path), _project(tmp_path)
    old.entries = [_entry("a.rpy", 2, "Ладно.", edited=True), _entry("b.rpy", 2, "В порядке.")]
    new.entries = [_entry("b.rpy", 2, None), _entry("a.rpy", 2, None), _entry("c.rpy", 2, None)]
    for e in new.entries:
        e.status = EntryStatus.NEW
    new.merge_translations(old)
    assert [e.translation for e in new.entries] == ["В порядке.", "Ладно.", None]


def _slots(primary, transformed):
    """Ren'Py stores source statements in slot 1 and translated AST in slot 2."""
    import struct
    from russificator.engines.renpy.rpyc import RPYC2_HEADER
    first, second = _rpyc(primary), _rpyc(transformed)
    start = len(RPYC2_HEADER) + 36
    return (RPYC2_HEADER + struct.pack("<III", 1, start, len(first))
            + struct.pack("<III", 2, start + len(first), len(second))
            + bytes(12) + first + second)


def test_say_only_second_slot_supplies_ids_but_not_extra_dialogue(tmp_path, fake_renpy):
    n = fake_renpy
    p = _project(tmp_path)
    base = p.game_dir / "game"
    layer = base / "tl/english"
    layer.mkdir(parents=True)
    src = "それはとても面白いですね。"
    regular = [n("Say", who="e", what=src, linenumber=i) for i in (10, 16)]
    rewritten = [n("TranslateSay", who="e", what=src, identifier=f"say_{i}", linenumber=i) for i in (10, 16)]
    # Never trust unrelated statements from a stale transformed representation.
    rewritten.append(n("TranslateSay", who="e", what="この文は違います。", identifier="extra", linenumber=20))
    (base / "hall.rpyc").write_bytes(_slots(regular, rewritten))
    localized = [n("TranslateSay", identifier=f"say_{i}", language="english",
                   linenumber=200+i, what=text, who="e")
                 for i, text in [(16, "That's a very funny story."), (10, "That sounds very interesting.")]]
    (layer / "hall.rpyc").write_bytes(_rpyc(localized))
    plugin.RenPyPlugin().extract(p.game_dir, p)
    assert [(e.notes["line"], e.source) for e in p.entries] == [
        (10, "That sounds very interesting."), (16, "That's a very funny story.")]
    assert all(e.notes["orig"] == src for e in p.entries)


def test_transformed_only_file_retains_dialogue_when_no_layer(tmp_path, fake_renpy):
    n = fake_renpy
    p = _project(tmp_path)
    base = p.game_dir / "game"
    (base / "bell.rpyc").write_bytes(_rpyc([
        n("TranslateSay", identifier="sound_1", what="The bell rings.", linenumber=7, who=None),
    ]))
    plugin.RenPyPlugin().extract(p.game_dir, p)
    assert [(e.notes["line"], e.source) for e in p.entries] == [(7, "The bell rings.")]


def test_invalid_optional_slot_cannot_discard_good_primary_dialogue(tmp_path, fake_renpy):
    p = _project(tmp_path)
    base = p.game_dir / "game"
    data = _slots([fake_renpy("Say", what="Listen carefully.", linenumber=9)], [])
    (base / "bell.rpyc").write_bytes(data[:-3])
    (base / "tl/ru").mkdir(parents=True)
    (base / "tl/ru/bell.rpy").write_text('translate ru strings:\n    old "Door"\n    new "Дверь"\n', encoding="utf8")
    plugin.RenPyPlugin().extract(p.game_dir, p)
    assert [e.source for e in p.entries] == ["Listen carefully."]


def test_invalid_official_line_is_rejected_before_mt_and_not_reused(tmp_path):
    p = _project(tmp_path)
    base = p.game_dir / "game"
    (base / "tl/ru").mkdir(parents=True)
    (base / "road.rpy").write_text('label road:\n    e "See you later, [driver]!"\n', encoding="utf8")
    (base / "tl/ru/road.rpy").write_text(
        '# game/road.rpy:2\ntranslate ru road_1:\n    # e "See you later, [driver]!"\n'
        '    e "До встречи, [unknown]!"\n', encoding="utf8")
    result = plugin.RenPyPlugin().extract(p.game_dir, p)
    e, = p.entries
    assert e.status == EntryStatus.NEW and not e.translation and not e.notes.get("official")
    assert any("подстанов" in msg for msg in result.warnings)
    # A legacy automatic retry kept the official flag on a machine result.
    old = _project(tmp_path)
    old.entries = [_entry("road.rpy", 2, "Пока, [driver]!", e.source, official="tl/ru")]
    old.entries[0].target_key = e.target_key
    old.entries[0].speaker = e.speaker
    p.merge_translations(old)
    assert not e.translation and not e.notes.get("official")


def test_same_position_manual_edit_has_priority_over_the_new_default(tmp_path):
    a, b = _project(tmp_path), _project(tmp_path)
    a.entries = [_entry("hill.rpy", 28, "По рукам.", edited=True)]
    b.entries = [_entry("hill.rpy", 28, "Ладно.", official="tl/ru")]
    b.merge_translations(a, manual_only=True)
    assert b.entries[0].translation == "По рукам."
    assert b.entries[0].notes.get("edited") and not b.entries[0].notes.get("official")


def test_merge_ambiguous_dialogue_without_any_location_does_not_guess(tmp_path):
    old, new = _project(tmp_path), _project(tmp_path)
    old.entries = [_entry(None, None, "Да.", edited=True), _entry(None, None, "Подойдёт.")]
    entry = _entry(None, None, None)
    entry.status = EntryStatus.NEW
    new.entries = [entry]
    new.merge_translations(old)
    assert entry.translation is None and entry.status == EntryStatus.NEW


def test_merge_dialogue_can_use_unique_block_without_line_number(tmp_path):
    old, new = _project(tmp_path), _project(tmp_path)
    old.entries = [_entry("hill.rpy", 13, "Да.", edited=True, renpy_block="left_b"),
                   _entry("hill.rpy", 23, "Согласен.", renpy_block="right_b")]
    new.entries = [_entry(None, None, None, renpy_block=k) for k in ("right_b", "left_b", "unknown")]
    for entry in new.entries:
        entry.status = EntryStatus.NEW
    new.merge_translations(old)
    assert [e.translation for e in new.entries] == ["Согласен.", "Да.", None]


def test_removed_layer_cannot_supply_official_flag_to_unverified_line(tmp_path):
    old, new = _project(tmp_path), _project(tmp_path)
    old.entries = [_entry("hill.rpy", 28, "Застарелый вариант.", official="tl/ru")]
    entry = _entry("hill.rpy", 28, None)
    entry.status = EntryStatus.NEW
    new.entries = [entry]
    new.merge_translations(old)
    assert not entry.translation and not entry.notes.get("official")


def test_skipped_occurrence_does_not_inherit_another_statement(tmp_path):
    a = _entry("ship.rpy", 2, "Поплыли.")
    b = _entry("pier.rpy", 3, None)
    b.status = EntryStatus.SKIPPED
    ns, cfg, _, _ = _game(tmp_path, [a, b])
    ns["renpy"].get_filename_line = lambda: ("game/pier.rpy", 3)
    assert cfg.say_menu_text_filter(b.source) == b.source
    ns["renpy"].get_filename_line = lambda: ("game/ship.rpy", 2)
    assert cfg.say_menu_text_filter(a.source) == "Поплыли."
