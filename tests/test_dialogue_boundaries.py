"""Regression tests for Cyrillic output, dialogue fragments, and real hook boundaries."""
from types import SimpleNamespace
import pytest
from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation import edges
from russificator.translation.hymt import HyMTTranslator
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_engines import _run_hook
from tests.test_typed_translation import Model, project

JA = "大沢ぴいは、親友のコノハに問いかけた。"
BAD = "О오сава Пииха спросила своего лучшего друга Коноху."


def test_new_mixed_script_inside_a_word_retried_before_accept(monkeypatch):
    model = HyMTTranslator()
    model.source_lang = "ja"
    values = iter([BAD, "Оосава спросила своего друга."])
    monkeypatch.setattr(model, "_ask", lambda *a: (next(values), "stop"))
    assert model._translate_one(JA, {}) == "Оосава спросила своего друга."
    monkeypatch.setattr(model, "_ask", lambda *a: (BAD, "stop"))
    assert model._translate_one(JA, {}) is None


def test_reject_new_script_inside_word_but_allow_original_insert():
    assert edges.check(JA, BAD, src_lang="ja")[0] is None
    assert edges.check("Look at the 竜 token", "Смотри на знак 竜")[1] is None
    assert edges.check("Put it down and 捨てぷ 番号", "Положи и 捨てぷ 番号")[1] is None
    assert edges.check("Read [name]", "Читай [name]")[1] is None


def test_mixed_script_removed_from_merged_project_and_translation_memory(tmp_path):
    model = Model()
    model.source_lang = "ja"
    old = project(tmp_path, Entry("x", JA, TextKind.DIALOGUE, EntryStatus.APPROVED,
                                  BAD, target_key="same"), language="ja")
    old.save()
    new = project(tmp_path, Entry("x", JA, TextKind.DIALOGUE, target_key="same"), language="ja")
    Pipeline(model)._merge_previous(new, new.work_dir)
    assert new.entries[0].translation is None
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(model.memory_ns(JA), {(JA, None): BAD})
        result = TranslationService(model, tm).run(new)
        assert not result.from_memory
        assert new.entries[0].translation == "Машинный вариант"
    finally:
        tm.close()


@pytest.mark.parametrize("src, tr, want", [
    ("{cps=30}悪くなかっただろ？」 {/cps}", "{cps=30}Неплохо? {/cps}", "{cps=30}Неплохо?» {/cps}"),
    ("悪くなかっただろ？」", "Неплохо?»", "Неплохо?»"),
    ("「今日の飯、", "Еда сегодня,", "«Еда сегодня,"),
    ("「ええ」と言った。", "Она сказала «да».", "Она сказала «да»."),
    ("“App” is a file.", "«Приложение» — это файл.", "«Приложение» — это файл."),
    ("“Look!”", "«Смотри!»", "“Смотри!”"),
])
def test_only_outer_quotes_are_edges(src, tr, want):
    fixed = edges.fix(src, tr)
    assert fixed == want
    assert edges.fix(src, fixed) == want


def test_extend_separates_after_punctuation_without_touching_other_lines(tmp_path):
    src = "{cps=30}悪くなかっただろ？」{/cps}"
    dst = "{cps=30}Неплохо?»{/cps}"
    ns, cfg, _, _ = _run_hook(tmp_path, {src: dst})
    Say = type("Say", (), {"who": "extend"})
    node = Say()
    prev = "{cps=30}«Еда сегодня,{/cps}"
    ns["store"] = SimpleNamespace(_last_say_what=prev)
    ns["renpy"].game = SimpleNamespace(script=SimpleNamespace(lookup=lambda _: node),
                                        context=lambda: SimpleNamespace(current=1))
    assert cfg.say_menu_text_filter(src) == " " + dst
    ns["store"]._last_say_what = "Слово"
    assert cfg.say_menu_text_filter(src) == dst
    ns["store"]._last_say_what = prev + " "
    assert cfg.say_menu_text_filter(src) == dst
    ns["store"]._last_say_what = prev
    node.who = "player"
    assert cfg.say_menu_text_filter(src) == dst
    ns["_ru_on"][0] = False
    assert cfg.say_menu_text_filter(src) == src


def test_translated_say_subclass_and_prediction_are_distinguished(tmp_path):
    # The script predictor also filters upcoming lines while current is unchanged.
    src = "{i}でも良い。{/i}"
    dst = "{i}всё равно.{/i}"
    ns, cfg, _, _ = _run_hook(tmp_path, {src: dst})
    class Say:
        who = "extend"
        what = src

    class TranslateSay(Say):
        pass

    node = TranslateSay()
    ns["store"] = SimpleNamespace(_last_say_what="Да{fast},")
    ns["renpy"].game = SimpleNamespace(script=SimpleNamespace(lookup=lambda _: node),
                                      context=lambda: SimpleNamespace(current=99))
    assert cfg.say_menu_text_filter(src) == " " + dst
    node.what = "A different line"
    assert cfg.say_menu_text_filter(src) == dst
    node.what = src
    ns["store"]._last_say_what = None
    assert cfg.say_menu_text_filter(src) == dst


@pytest.mark.parametrize("lang,src,term", [
    ("ja", "佐藤は教室に入った。", "佐藤"),
    ("zh", "一只猫在屋顶上。", "猫"),
    ("ko", "오늘은 비가 온다.", "비"),
])
def test_retry_changes_language_after_invalid_script_and_preserves_context(monkeypatch, lang, src, term):
    model = HyMTTranslator()
    model.source_lang = lang
    prompts = []

    def ask(prompt, limit, temperature):
        prompts.append(prompt)
        if "Переведите" in prompt:
            return "Принятый вариант.", "stop"
        return "Первая буква Кあ и склейка.", "stop"

    monkeypatch.setattr(model, "_ask", ask)
    assert model._translate_one(src, {term: "Термин"}) == "Принятый вариант."
    assert len(prompts) == 2
    assert all("Термин" in p and p.endswith(src) for p in prompts)


def test_retry_is_bounded_and_does_not_accept_an_invalid_second_answer(monkeypatch):
    model = HyMTTranslator()
    model.source_lang = "ja"
    calls = []
    def ask(prompt, limit, temperature):
        calls.append(prompt)
        return "Привет мネиру.", "stop"
    monkeypatch.setattr(model, "_ask", ask)
    assert model._translate_one("こんにちは世界。", {}) is None
    assert len(calls) == 2 and calls[0] != calls[1]
