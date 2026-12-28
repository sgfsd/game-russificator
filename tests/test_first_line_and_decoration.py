"""Keep the first Ren'Py statement and paired, visible dialogue punctuation."""
import pytest
from russificator.engines.renpy import layers, rpy_parse
from russificator.translation import edges


@pytest.mark.parametrize("first", [
    'define scout = Character("River", color="#ff0000")',
    'define config.name = _("The Labyrinth")',
    '"The morning was clear."',
    'guide "The first train has left."',
])
def test_leading_utf8_signature_is_not_a_statement_character(first):
    script = first + '\nlabel start:\n    scout "Look at the map."\n'
    expected, names = rpy_parse.extract_texts(script, "intro.rpy")
    assert expected and expected[0].line == 1
    found, actual = rpy_parse.extract_texts("\ufeff" + script, "intro.rpy")
    assert [x.text for x in found] == [x.text for x in expected]
    assert [(x.kind, x.line, x.identity) for x in found] == [(x.kind, x.line, x.identity) for x in expected]
    assert actual == names


def test_literal_bom_inside_a_line_is_content():
    body = 'n "Check \ufeffinside the line."'
    found, _ = rpy_parse.extract_texts("\ufeff" + body, "intro.rpy")
    assert len(found) == 1 and found[0].text == "Check \ufeffinside the line."


def test_official_translation_first_block_is_kept():
    layer = layers.Layer("russian")
    layers.parse_rpy('\ufefftranslate russian intro_987abc:\n    # n "Good day."\n    n "Добрый день."\n', layer)
    assert layer.lines == {"intro_987abc": ["Добрый день."]}
    assert layer.pairs == {"Good day.": "Добрый день."}


@pytest.mark.parametrize("src,tr,expected", [
    ("*stands still*", "Стоит тихо", "*Стоит тихо*"),
    ("*stands still*", "Стоит тихо *", "*Стоит тихо*"),
    ("*stands still*", "* Стоит тихо", "*Стоит тихо*"),
    ("*stands still*", "*Стоит тихо*", "*Стоит тихо*"),
    ("{i}*laughs*{/i}", "{i}Смеётся{/i}", "{i}*Смеётся*{/i}"),
    (" *waits* ", "Ждёт", " *Ждёт* "),
    ("* Two options", "Два варианта", "* Два варианта"),
    ("*.png", "Файл", "Файл"),
    ("*gone* and *back*", "Ушёл и вернулся", "Ушёл и вернулся"),
    ("3 * 5 * 7", "3 * 5 * 7", "3 * 5 * 7"),
    ("**Heading**", "Заголовок", "Заголовок"),
])
def test_restore_single_paired_emphasis_only(src, tr, expected):
    assert edges.fix(src, tr) == expected
    assert edges.fix(src, expected) == expected
