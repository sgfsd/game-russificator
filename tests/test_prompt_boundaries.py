"""Unseen name boundaries, per-prompt glossary keys and separate dialogue events."""
from types import SimpleNamespace

import pytest

from russificator.core.universal import Entry, TextKind
from russificator.translation import hymt
from russificator.translation.service import TranslationService
from tests.test_engines import _run_hook
from tests.test_typed_translation import Model


@pytest.mark.parametrize("text", ["走ってきた山田あきは笑った。", "戻ったマリアが笑った。", "窓を開けるマリアも歌う。"])
def test_subject_after_a_relative_clause(text):
    name = "山田あき" if "山田" in text else "マリア"
    assert hymt._terms_in(text, {name: "Имя"}) == {name: "Имя"}


@pytest.mark.parametrize("text", ["戻ったマリアンが笑った。", "試したマリア24", "春が来たはるはる。", "アルマリアの話。"])
def test_do_not_split_a_longer_word(text):
    assert not hymt._terms_in(text, {"マリア": "Имя", "はる": "Весна"})


def test_only_terms_actually_sent_affect_the_key(monkeypatch):
    tr = hymt.HyMTTranslator()
    sent = []
    def reply(text, terms):
        sent.append(terms)
        return "Группа приехала."

    monkeypatch.setattr(tr, "_translate_one", reply)
    names = ["Alice", "Beth", "Clara", "Dean", "Eva", "Fran", "Gina", "Harry",
             "Iris", "Joanna", "Kim", "Leo", "Mike", "Nina"]
    glossary = {n: str(i) for i, n in enumerate(names)}
    source = "The guests were " + ", ".join(names) + "."
    tr.translate_text(source, glossary)
    assert len(sent) == 1 and len(sent[0]) == 12
    stamp = tr.term_context(source, glossary)
    assert stamp
    for key in glossary:
        modified = dict(glossary, **{key: "Изменено"})
        assert (stamp != tr.term_context(source, modified)) == (key in sent[0]), key
    # A new paragraph starts its own prompt with its own limit.
    second = source + "\n\nMike entered the hall."
    assert tr.term_context(second, glossary) != tr.term_context(second, dict(glossary, Mike="Миша"))


def test_ui_and_decorative_tokens_do_not_perturb_prompt_keys(monkeypatch):
    tr = hymt.HyMTTranslator()
    monkeypatch.setattr(hymt, "ui_phrase", lambda text: "Текст" if text == "Visit town" else None)
    assert tr.term_context("{i}Visit town{/i}", {"town": "город"}) == ""
    assert tr.term_context("Check [room] now.", {"room": "зал"}) == ""
    assert tr.term_context("Visit town", {"Visit town": "В город!"})
    assert tr.term_context("Visit town", {"Visit town": "В город!", "town": "город"}) == tr.term_context(
        "Visit town", {"Visit town": "В город!"})


def test_upgrade_wrapped_line_inside_a_block():
    tr = hymt.HyMTTranslator()
    text = "Please wait.\n\n{size=34}The bridge is open.{/size}"
    assert tr.redo(text, "Старый ответ", 0)
    assert tr.memory_ns(text) != tr.memory_ns("Please wait.")
    assert not tr.redo(text, "Новый ответ", tr.rules_version())


def test_other_model_does_not_read_a_previous_models_context():
    e = Entry("a", "Some text", TextKind.DIALOGUE)
    svc = TranslationService(Model())
    before = svc._key(e)
    e.notes["term_context"] = "stamp"
    assert svc._key(e) == before


@pytest.mark.parametrize("left,source,right,space", [
    ("{cps=5}На берегу реки{/cps}", "魚を見た。", "Рыбак заметил рыбу.", True),
    ("Без слов{fast}{b} она молчала{/b}", "夜になった。", "Настала тёмная ночь.", True),
    ("{size=20}Над самой крышей{/size}{nw=0.3}", "風が吹いた。", "Видно, как качается дерево.", True),
    ("Над самой крышей", "風", "Дождь, снег", False),
    ("Здесь наш дом ", "雨が降った。", "Шёл дождь.", False),
    ("Здесь наш дом", "夜になった。", " Ночь опустилась.", False),
    ("Это один пред", "ставитель", "Ставитель закона", False),
    ("Это пере", "きれい", "улок", False),
    ("Ему исполнилось 2", "年です。", "Года назад.", False),
    ("В клубе Эл", "サ", "Са", False),
    ("Новый мир", "端", "НЕТ", False),
])
def test_renpy_extend_between_phrases_preserves_nodes_and_word_parts(tmp_path, left, source, right, space):
    src = "{cps=18}" + source + "{/cps}"
    dst = "{cps=18}" + right + "{/cps}"
    ns, cfg, _, _ = _run_hook(tmp_path, {src: dst})
    node = type("Say", (), {"who": "extend", "what": src})()
    ns["store"] = SimpleNamespace(_last_say_what=left)
    ns["renpy"].game = SimpleNamespace(script=SimpleNamespace(lookup=lambda _: node),
                                         context=lambda: SimpleNamespace(current=5))
    assert cfg.say_menu_text_filter(src) == (" " if space else "") + dst
    assert node.what == src and ns["store"]._last_say_what == left
    node.what = "another"
    assert cfg.say_menu_text_filter(src) == dst
