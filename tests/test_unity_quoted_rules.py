"""Regression for the two XUnity 5.6.2 rule readers (outer quote delimiters)."""
import re

import pytest

from russificator.engines.unity import xunity


def parse_like_xunity(line):
    # RegexTranslation.cs and Parsing/RegexTranslationSplitter.cs use the
    # first and last quote after removing the optional r: or sr: prefix.
    key, value = xunity.decode_line(line)
    prefix = key.partition(":")[0] + ":"

    def unpack(s):
        s = s.removeprefix(prefix)
        if '"' not in s:
            return s
        assert s.rindex('"') > s.index('"')
        return s[s.index('"') + 1:s.rindex('"')]

    regex = re.compile(unpack(key))
    replacement = re.sub(r"\$\{(\d+)\}|\$(\d+)|\$\$",
                         lambda m: "$" if m[0] == "$$" else "\\g<" + (m[1] or m[2]) + ">", unpack(value))
    return lambda src: regex.sub(replacement, src)


@pytest.mark.parametrize(("src", "tr", "rendered", "expected"), [
    ('Hangar "North": {0} crates.', 'В ангаре "Север" ящиков: {0}.',
     'Hangar "North": 368-49 crates.', 'В ангаре "Север" ящиков: 368-49.'),
    ('Stop "{0}" near gate {1}.', 'У ворот {1} остановите "{0}".',
     'Stop "Argo" near gate 7.', 'У ворот 7 остановите "Argo".'),
    ('Collect {0:N0} stars.', 'Соберите {0:N0} меток "звезда".',
     'Collect 52 stars.', 'Соберите 52 меток "звезда".'),
    ('Move "{0}" to the base.', 'Верните «{0}» на базу.',
     'Move "F6" to the base.', 'Верните «F6» на базу.'),
    ('Distance: {0:v} inches', 'Расстояние: {0:v}"',
     'Distance: 17 inches', 'Расстояние: 17"'),
])
def test_quoted_dynamic_rule(src, tr, rendered, expected):
    rules = xunity.template_rules({src: tr})
    assert len(rules) == 1
    apply = parse_like_xunity(rules[0])
    assert apply(rendered) == expected
    assert apply("unrelated") == "unrelated"


def test_quoted_rich_label_survives_serialization():
    _, rules = xunity.markup_rules({'&"Dock" at [7east].': '&"Причал" на [7востоке].'})
    assert len(rules) == 1
    apply = parse_like_xunity(rules[0])
    assert apply('"Dock" at <i>east</i>.') == '"Причал" на <i>востоке</i>.'


def test_quoted_rule_still_requires_all_slots():
    assert not xunity.template_rules({'Select "{0}" with {1}.': 'Выберите "{0}".'})
