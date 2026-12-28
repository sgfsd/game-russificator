"""Program instructions and ATL image names are not lines of dialogue."""
from types import SimpleNamespace

import pytest

from russificator.engines.renpy import rpy_parse, rpyc


def test_script_blocks_are_scoped_by_indentation():
    content = '''testcase smoke:
    click "Inventory"
    scroll "Scrollbar" until "Next page"
    "Expected only"
    if True:
        type "Kai"
translate german style default:
    language "de-sample"
label start:
    image bird:
        parallel:
            "flight loop"
            "spreading wings" with Dissolve(.2)
    e "Expected only"
    "This is a real sentence."
'''
    found, _ = rpy_parse.extract_texts(content, "story.rpy")
    assert [(x.who, x.text) for x in found] == [("e", "Expected only"), (None, "This is a real sentence.")]


@pytest.mark.parametrize("decl", ["image sky", "transform waving", "show sunset", "scene garden", "camera"])
def test_an_atl_block_does_not_turn_paths_into_narration(decl):
    src = 'label room:\n    %s:\n        "pink sky"\n    a "Still here."\n' % decl
    found, _ = rpy_parse.extract_texts(src, "scene.rpy")
    assert [t.text for t in found] == ["Still here."]


def test_real_titles_and_expressions_are_not_lost():
    text = '''label start:
    show text "Day three":
        "dusk"
    image reminder:
        Text("Wind is rising.")
    "Look outside."
'''
    found, _ = rpy_parse.extract_texts(text, "scene.rpy")
    assert [t.text for t in found] == ["Day three", "Wind is rising.", "Look outside."]


@pytest.mark.parametrize("kind", ["add", "on", "key", "imagebutton", "timer"])
def test_displayable_parameters_keep_arguments_outside_text(kind):
    node = SimpleNamespace(name=kind, positional=['"cloud atlas"', 'Text("Nice view!")'],
                           keyword=[("action", 'Notify(_("Look up."))'), ("tooltip", '"The sky"')])
    assert rpyc.screen_strings(node) == ["Nice view!", "Look up.", "The sky"]


def test_displayable_keeps_label_and_path_in_its_proper_role():
    node = SimpleNamespace(name="textbutton", positional=['"Turn left"'], keyword=[("idle", '"arrow"')])
    assert rpyc.screen_strings(node) == ["Turn left"]
