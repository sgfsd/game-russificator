"""Standalone UI from nested chat, ordinary dialogue and concatenated rows."""
from types import SimpleNamespace

import pytest

from russificator.core.backup import GameBackup
from russificator.engines.unity import xunity
from russificator.translation.filters import looks_translatable
from .test_unity_quoted_rules import parse_like_xunity


@pytest.mark.parametrize("line", [
    "if we keep walking we'll be home before sunrise.",
    "let me know when it's your turn!",
    "for me, the best time is now.",
    "while we wait here, please look after her.",
    "return to the station before midnight.",
])
def test_spoken_keyword_is_not_a_statement(line):
    assert looks_translatable(line, strict=True)


@pytest.mark.parametrize("line", [
    "if (value != null) return value;",
    "if a and b then report()",
    "if name == 'guest' then stop.",
    "for index in values:",
    "let message = 'Please wait until tomorrow.'",
    "class GameEngine extends MonoBehaviour",
    "return false;",
    "import example.game.service",
    "if (isEnabled) notifyUser('Long visible phrase!')",
    "return settings.current.player.displayName",
])
def test_statements_are_not_treated_as_dialogue(line):
    assert not looks_translatable(line, strict=True)


def test_most_specific_form_wins_in_reverse_lookup():
    pairs = {'Package {0} has arrived.': 'Доставка {0} прибыла.',
             'Package "blue" {0} has arrived.': 'Синяя доставка {0} прибыла.'}
    # XUnity 5.6.2 TextTranslationCache.TryGetTranslationSplitter iterates
    # from the last registered splitter and stops on the first match.
    value = 'Package "blue" 58-63 has arrived.'
    for rule in reversed(xunity.template_rules(pairs)):
        translated = parse_like_xunity(rule)(value)
        if translated != value:
            break
    assert translated == "Синяя доставка 58-63 прибыла."


def test_keep_the_best_rules_when_the_budget_is_small(monkeypatch):
    monkeypatch.setattr(xunity, "MAX_TEMPLATE_RULES", 1)
    rules = xunity.template_rules({"From {0}": "От {0}", "From the other bank of {0}": "С другого берега {0}"})
    assert len(rules) == 1 and "other" in rules[0]


@pytest.mark.parametrize("live", [False, True])
def test_chat_and_dynamic_body_allow_a_second_split_but_not_unbounded_recursion(tmp_path, live):
    game = SimpleNamespace(root=tmp_path, backend="mono", data=tmp_path / "sample_Data")
    backup = GameBackup(tmp_path)
    xunity.write_config(game, backup, live=live, tmp_font=None, text_sources=iter(['Flight "{0}" departs.']))
    ini = (tmp_path / "BepInEx/config/AutoTranslatorConfig.ini").read_text("utf8")
    assert "\nMaxTextParserRecursion=2\n" in ini
    assert "MaxTextParserRecursion=2\n" in xunity.config_for_friends(ini, None)


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_exact_dictionary_contains_the_assembled_table_without_a_runtime_cache(tmp_path, eol):
    header = "Shortcuts:" + eol
    first = "  glide            open your wings" + eol
    last = "  wait(sec)        hover briefly" + eol
    pairs = {header: "Подсказки:" + eol,
             first: "  glide            расправьте крылья" + eol,
             last: "  wait(sec)        задержитесь" + eol}
    pairs.update({"{0}" + s: "{0}" + t for s, t in list(pairs.items())})
    runtime = eol + header + first + last
    game = SimpleNamespace(root=tmp_path)
    xunity.write_translations(game, GameBackup(tmp_path), pairs)
    table = xunity.read_translations(tmp_path / xunity.TRANSLATION_FILE)
    assert runtime in table
    result = table[runtime]
    assert result.startswith(eol + "Подсказки:" + eol)
    assert result.splitlines()[2].strip().startswith("glide ")
    assert result.splitlines()[3].strip().startswith("wait(sec) ")
    assert result.endswith("задержитесь" + eol)
    assert "расправьте крылья" in result
    assert max(map(len, result.splitlines())) <= max(map(len, runtime.splitlines()))


def test_explicit_whole_table_overrides_any_derived_text(tmp_path):
    rows = {"Room:\n": "Комната:\n", "  rest            stay still\n": "  rest            стойте\n",
            "  go(x)           move\n": "  go(x)           идите\n"}
    full = "\n" + "".join(rows)
    values = {**rows, **{"{0}" + s: "{0}" + t for s, t in rows.items()}, full: "Особое описание"}
    xunity.write_translations(SimpleNamespace(root=tmp_path), GameBackup(tmp_path), values)
    table = xunity.read_translations(tmp_path / xunity.TRANSLATION_FILE)
    assert table[full] == "Особое описание"
    assert "\nRoom:\n  go(x)           move\n" not in table
