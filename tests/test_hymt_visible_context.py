"""Words, model input and cached responses must refer to the same visible text."""
import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation import hymt, markup, terms
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_typed_translation import project


def model():
    tr = hymt.HyMTTranslator()
    tr.source_lang = "ja"
    return tr


@pytest.mark.parametrize("source", [
    "マリアはどこへ行きましたか。", "彼のマリアにも会った。", "「マリアが来ました」", "学校ではマリアも踊った。",
])
def test_name_visible_next_to_a_particle(source):
    assert hymt._terms_in(source, {"マリア": "Мария"}) == {"マリア": "Мария"}


@pytest.mark.parametrize("source", [
    "アマリアはここにいます。", "マリアンの手紙です。", "ID_マリアは", "マリア17", "レイヴン", "Harvested",
])
def test_not_a_prefix_or_part_of_code(source):
    assert not hymt._terms_in(source, {"マリア": "Мария", "レイ": "Рей", "Harvest": "Урожай"})


def test_prompt_does_not_see_balanced_visual_wrappers_or_eat_whitespace(monkeypatch):
    m = model()
    calls = []
    def translate(text, glossary):
        calls.append((text, glossary))
        return "Дверь открыта."
    monkeypatch.setattr(m, "_translate_one", translate)
    src = " {cps=28}{size=+4} 扉が開いた。 {/size}{/cps} "
    out = m.translate_text(src, {})
    assert calls == [("扉が開いた。", {})]
    assert out == " {cps=28}{size=+4} Дверь открыта. {/size}{/cps} "
    assert markup.same_markup(src, out)


def test_disjoint_decoration_and_runtime_variable_still_masked(monkeypatch):
    m = model()
    recorded = []
    def translate(text, glossary):
        recorded.append(text)
        return "@0 Свет @1 и @2 тень @3 @4."
    monkeypatch.setattr(m, "_translate_one", translate)
    src = "{b}光{/b}と{b}影{/b}[player]。"
    out = m.translate_text(src, {})
    assert "@0" in recorded[0] and "@4" in recorded[0] and "player" not in recorded[0]
    assert markup.same_markup(src, out)


def test_japanese_names_require_multiple_subjects_and_an_independent_mention(monkeypatch):
    translator = model()
    prompts = []
    def reply(prompt, *args):
        prompts.append(prompt)
        return ("Мария" if "マリア" in prompt else "Танака Юки"), "stop"
    monkeypatch.setattr(translator, "_ask", reply)
    sources = ["マリアは歌った。", "マリアが戻った。", "マリアも読んだ。", "隣のマリアに答えた。",
               "田中ゆきは笑った。", "田中ゆきが来る。", "田中ゆきもそう思った。", "友人の田中ゆきと話した。",
               "ランプは消えた。", "ランプは消えた。", "ランプは消えた。", "本のランプが明るい。"]
    entries = [Entry(str(i), "{cps=10}"+s+"{/cps}", TextKind.DIALOGUE) for i,s in enumerate(sources)]
    assert terms.build(entries, translator, {}) == {"マリア": "Мария", "田中ゆき": "Танака Юки"}
    assert len(prompts) == 2
    assert terms.build(entries, translator, {"マリア": "Маша", "田中ゆき": "Юки Танака"}) == {}
    assert len(prompts) == 2


def test_model_does_not_reuse_a_translation_from_a_different_glossary(tmp_path, monkeypatch):
    m = model()
    src = "隣のマリアは待っていた。"
    calls = []
    def one(text, glossary):
        calls.append(glossary)
        return "Здесь ждала " + glossary.get("マリア", "гостья") + "."
    monkeypatch.setattr(m, "_translate_one", one)
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        for path, name in [("one", "Мария"), ("two", "Марика"), ("three", "Мария")]:
            e = Entry("a", src, TextKind.DIALOGUE, target_key="intro")
            p = project(tmp_path / path, e, language="ja")
            p.forced_glossary = {"マリア": name, "ナオミ": path}
            TranslationService(m, tm).run(p)
            assert e.translation == f"Здесь ждала {name}."
        assert calls == [{"マリア": "Мария"}, {"マリア": "Марика"}]
    finally:
        tm.close()


def test_merged_old_project_honors_changed_terms_but_preserves_edits(tmp_path, monkeypatch):
    m = model()
    monkeypatch.setattr(m, "_translate_one", lambda text, g: ("Здесь ждала " + g["マリア"] + "."))
    def new():
        return project(tmp_path,
                       Entry("one", "ここでマリアは待っていた。", TextKind.DIALOGUE, target_key="one"),
                       Entry("two", "マリアが来た。", TextKind.DIALOGUE, target_key="two"),
                       language="ja")
    p = new()
    p.forced_glossary = {"マリア": "Мария"}
    p.entries[1].translation, p.entries[1].status = "Ручной текст.", EntryStatus.APPROVED
    p.entries[1].notes["edited"] = True
    p.meta["rules"] = m.rules_version()
    TranslationService(m).run(p)
    p.save()
    other = new()
    Pipeline(m)._merge_previous(other, other.work_dir)
    other.forced_glossary["マリア"] = "Марика"
    TranslationService(m).run(other)
    assert other.entries[0].translation == "Здесь ждала Марика."
    assert other.entries[1].translation == "Ручной текст."


def test_latin_term_in_two_games_shares_memory_only_for_the_same_translation(tmp_path, monkeypatch):
    tr = hymt.HyMTTranslator()
    calls = []
    def translate(text, glossary):
        calls.append(glossary)
        return "Письмо из " + glossary["Copper Bay"] + "."
    monkeypatch.setattr(tr, "_translate_one", translate)
    tm = TranslationMemory(tmp_path / "shared.db")
    try:
        for index, term in enumerate(["Медной бухты", "Медного залива", "Медной бухты"]):
            e = Entry(str(index), "A message from Copper Bay.", TextKind.DIALOGUE)
            game = project(tmp_path / str(index), e)
            game.forced_glossary = {"Copper Bay": term, "Outside": str(index)}
            TranslationService(tr, tm).run(game)
            assert e.translation == f"Письмо из {term}."
        assert len(calls) == 2
    finally:
        tm.close()


def test_wrapper_upgrade_is_scoped_and_does_not_discard_plain_memory():
    m = model()
    wrapped = "{cps=5}明日は雨です。{/cps}"
    assert m.redo(wrapped, "Старый ответ", 0)
    assert not m.redo(wrapped, "Новый ответ", m.rules_version())
    assert not m.redo("明日は雨です。", "Завтра дождь.", 0)
    assert m.memory_ns(wrapped) != m.memory_ns("明日は雨です。")
