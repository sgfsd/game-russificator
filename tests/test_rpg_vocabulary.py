"""Editor metadata can distinguish player-facing terms from string-valued plugin logic."""
import json

import pytest

from russificator.engines.rpgmaker import display, mv_mz


def _data(root, comment, settings, enabled=True):
    (root / "js" / "plugins").mkdir(parents=True)
    config = [{"name": "Seasons", "status": enabled, "parameters": settings}]
    (root / "js" / "plugins.js").write_text("var $plugins = " + json.dumps(config) + ";", encoding="utf8")
    (root / "js" / "plugins" / "Seasons.js").write_text(comment, encoding="utf8")
    result = []
    mv_mz._plugins_extract(root, result, [])
    # An uncertain label is only for drawing. Never rewrite the parameter itself.
    assert not result
    return display.collect(root, set())


_META = """/*:
 * @param Panel:struct
 * @type struct<PanelConfig>
 */
/*~struct~PanelConfig:
 * @param Fruit:str
 * @parent Vocabulary
 * @default Apple
 * @param Season:str
 * @desc Vocabulary used for this line.
 * @param Mode:str
 * @parent Vocabulary
 * @type select
 * @param SecretKey:str
 * @parent Vocabulary
 * @param OptionId:str
 * @parent Vocabulary
 * @param Visible:eval
 * @parent Vocabulary
 * @param Cover:str
 * @parent Assets
 */
"""


def test_editor_classifies_simple_label_not_runtime_id(tmp_path):
    hits = _data(tmp_path, _META, {"Panel:struct": json.dumps({"Fruit:str": "Garden"})})
    assert [e.source for e in hits] == ["Garden"]


@pytest.mark.parametrize("key", ["OptionId:str", "CommandID", "TextKey:str", "ButtonSymbol", "Message_id"])
def test_structured_identifier_is_not_a_label(tmp_path, key):
    assert not _data(tmp_path, _META, {"Panel:struct": json.dumps({key: "Book"})})


def test_scoped_editor_vocabulary_enters_the_display_dictionary(tmp_path):
    values = {"Fruit:str": "Apple", "Season:str": "Harvest", "Mode:str": "Night",
              "SecretKey:str": "Door", "OptionId:str": "Book", "Visible:eval": "Oak",
              "Cover:str": "Candles", "Monster:str": "Garden"}
    hits = _data(tmp_path, _META, {"Panel:struct": json.dumps(values)})
    assert {e.source for e in hits} == {"Apple", "Harvest"}
    assert all(e.notes["display_only"] and e.target_key.startswith(display.KEY_PREFIX) for e in hits)


@pytest.mark.parametrize("value", ["debug_control", "Choice.png", "door.png", "Dark_Chest", "true",
                                   "Never", "Choice()", "F001", "3", "Air/Port", "Blue.js"])
def test_editor_vocabulary_cannot_opt_in_logic(tmp_path, value):
    assert not _data(tmp_path, _META, {"Panel:struct": json.dumps({"Fruit:str": value})})


@pytest.mark.parametrize("meta,enabled", [
    (_META, False), ("", True), (_META.replace("struct<PanelConfig>", "struct<Another>"), True),
    (_META.replace("@parent Vocabulary", "@parent Audio"), True),
    (_META.replace("@param Fruit:str", "@arg Fruit:str"), True),
    (_META.replace("@param Fruit:str", "@param Fruit:str\n * @type file"), True),
])
def test_free_text_without_the_matching_parameter_declaration_is_ignored(tmp_path, meta, enabled):
    assert not _data(tmp_path, meta, {"Panel:struct": json.dumps({"Fruit:str": "Garden"})}, enabled)


def test_editor_vocabulary_works_in_nested_arrays(tmp_path):
    meta = _META.replace("Panel:struct", "Containers:arraystruct").replace(
        "struct<PanelConfig>", "struct<PanelConfig>[]")
    params = {"Containers:arraystruct": json.dumps([json.dumps({"Fruit:str": "Apple"}),
                                                   json.dumps({"Fruit:str": "Garden"})])}
    assert {e.source for e in _data(tmp_path, meta, params)} == {"Apple", "Garden"}
