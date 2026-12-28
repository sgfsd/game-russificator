"""Boundaries have a position. Identical tokens can have different neighbours."""
import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation import markup
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_typed_translation import Model, project


@pytest.mark.parametrize("source,raw,expected", [
    ("{i}A{/i}{w} {i}B{/i} {w} C",
     "{i}А{/i}  {w} {i}Б{/i} {w} В", "{i}А{/i}{w} {i}Б{/i} {w} В"),
    ("{b}ノート{/b}{i}開けた{/i}", "{b}Блокнот{/b}{i}уже открыт{/i}",
     "{b}Блокнот{/b} {i}уже открыт{/i}"),
    ("{size=9}彼は{/size}{size=11}もういない{/size}{size=13}のだ{/size}",
     "{size=9}Его{/size}{size=11}больше нет{/size}{size=13}здесь{/size}",
     "{size=9}Его{/size} {size=11}больше нет{/size} {size=13}здесь{/size}"),
    ("街で{color=#fff}青い鳥{/color}が消えた。", "На улице{color=#fff}Синяя птица{/color}пропала.",
     "На улице {color=#fff}Синяя птица{/color} пропала."),
    ("古い<b>時計</b>は止まった。", "Старые<b>часы</b>уже остановились.",
     "Старые <b>часы</b> уже остановились."),
    ("- Focus [8+20%]; Shield [3-5%].\n- Slow [8+20%] per second",
     "- Цель [8+20%]Щит [3-5%].\n- Темп [8+20%] в секунду",
     "- Цель [8+20%]; Щит [3-5%].\n- Темп [8+20%] в секунду"),
    ("- Speed [3+7], height [4+5]", "- Скорость [3+7],высота [4+5]",
     "- Скорость [3+7], высота [4+5]"),
])
def test_recover_only_corresponding_boundary(source, raw, expected):
    fixed = markup.normalize_layout(source, raw)
    assert fixed == expected
    assert markup.tokens(fixed) == markup.tokens(source)
    assert markup.normalize_layout(source, fixed) == fixed


@pytest.mark.parametrize("source,raw", [
    ("A{b}s{/b}k", "С{b}п{/b}росить"),
    ("{b}山{/b}{b}川{/b}", "{b}ре{/b}{b}ка{/b}"),
    ("{b}新{/b}聞", "{b}но{/b}вости"),
    ("{size=8}新{/size}{size=9}聞{/size}", "{size=8}Н{/size}{size=9}овости{/size}"),
    ("大[hero]様", "Уважаемый[hero]ович"),
    ("甲{w}乙", "Назва{w}ние"),
    ("答えは{b}九{/b}。", "Решение {b}девять{/b}."),
    ("A [1+20%]; B [2+5%]", "Б [2+5%]А [1+20%]"),
    ("A [1+20%]; B [1+5%]", "А [1+5%]Б [1+20%]"),
    ("A [1+20%]; B", "А [1+20%] — Б"),
    ("A [value]; B", "А [value]Б"),
    ("A [1+20%]; B", "А [1+20%]\nБ"),
    ("[a][b] [a] [b]", "[a][b] [a] [b]"),
])
def test_no_guess_on_control_data_reordering_or_word_fragments(source, raw):
    # Unrequested line breaks remain subject to the independent layout rule.
    assert markup.normalize_layout(source, raw) == raw.replace("\n", " ")


def test_old_machine_text_repaired_without_overwriting_humans_or_official(tmp_path):
    src = "森で{color=red}小さな子{/color}を見た。"
    tr = "В лесу{color=red}Маленького ребёнка{/color}увидели."
    fixed = "В лесу {color=red}Маленького ребёнка{/color} увидели."
    old = project(tmp_path, *(Entry(k, src, TextKind.DIALOGUE, EntryStatus.APPROVED,
                                    tr, target_key=k) for k in ("machine", "custom", "official")), language="ja")
    old.entries[1].notes["edited"] = old.entries[2].notes["official"] = True
    old.save()
    new = project(tmp_path, *(Entry(e.id, src, e.kind, target_key=e.id) for e in old.entries), language="ja")
    model = Model()
    model.source_lang = "ja"
    Pipeline(model)._merge_previous(new, new.work_dir)
    assert [e.translation for e in new.entries] == [fixed, tr, tr]
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(model.memory_ns(src), {(src, None): tr})
        fresh = project(tmp_path, Entry("cached", src, TextKind.DIALOGUE), language="ja")
        assert TranslationService(model, tm).run(fresh).from_memory == 1
        assert fresh.entries[0].translation == fixed
    finally:
        tm.close()
