"""English casual messages, immutable identifiers and cross-project reuse."""
import pytest

from russificator.translation.machine import MachineTranslator
from tests.test_accented_words import NoAccents


def mt():
    model = MachineTranslator()
    model._sp = NoAccents()
    return model


@pytest.mark.parametrize("src,expected", [
    ("im off to the station", "I'm off to the station"),
    ("weve been waiting for you", "we've been waiting for you"),
    ("theyre going back now", "they're going back now"),
    ("you didnt know?", "you didn't know?"),
    ("could u bring the cart?", "could you bring the cart?"),
    ("do u still need a ride?", "do you still need a ride?"),
    ("i think u forgot something", "i think you forgot something"),
    ("are you listening? HEY IM 31", "are you listening? HEY I'M 31"),
    ("did you forget! LOOK IM READY", "did you forget! LOOK I'M READY"),
])
def test_normalize_only_the_model_input(src, expected):
    model = mt()
    calls = []

    def answer(inputs):
        calls.extend(inputs)
        return ["Переведённое сообщение" for _ in inputs]

    model._run = answer
    model.translate_texts([src])
    assert calls == [expected]
    assert model.memory_ns(src) not in (model.cache_id, model.cache_id + ":dc")
    assert model.redo(src, "Старый вариант", 8)


@pytest.mark.parametrize("src", [
    "IM", "Storage IM 18", "IM client online", "DATA IM 6", "Press u to enter",
    "Use U to select", "rotate the u axis", "the letter u is a vowel", "set u = 3",
    "ill be waiting", "were you ready", "well everything is fine", "IM_23",
    "notify im@example.net", "you [im] ready?", "cmd: im /invite",
    "Meet Im at the bus stop", "Install the IM service", "open {u} now", "https://test.invalid/im",
    "one < 3 and two > 1", "can u_key be missing?", "wait for 3:15", "<size=20>im okay</size>",
])
def test_do_not_change_codes_keys_names_or_ambiguous_words(src):
    from russificator.translation.colloquial import parts
    assert parts(src) == [src]


def test_preserve_emoticons_and_multiple_spaces_as_boundaries():
    model = mt()
    src = "weve finally arrived :)   hope u enjoyed it <3"
    answers = {"we've finally arrived": "мы наконец приехали", "hope you enjoyed it": "надеюсь, тебе понравилось"}
    calls = []

    def translate(lines):
        calls.extend(lines)
        return [answers.get(x, "Другая фраза") for x in lines]

    model._run = translate
    assert model.translate_texts([src]) == ["мы наконец приехали :)   надеюсь, тебе понравилось <3"]
    assert calls == list(answers)


def test_emoticon_boundaries_do_not_affect_surrounding_batch():
    tr = mt()
    answers = {"first": "первое", "thank you": "спасибо", "we'll see": "посмотрим", "last": "последнее"}
    tr._run = lambda lines: [answers.get(x, "ошибка") for x in lines]
    assert tr.translate_texts(["first", "thank you :-) we'll see", "last"]) == [
        "первое", "спасибо :-) посмотрим", "последнее"]


@pytest.mark.parametrize("text,expected", [
    ("TODAY I'M BUSY", "Today I'm busy"),
    ("WHEN I GOT HOME", "When I got home"),
    ("NEXT I'LL CHECK", "Next I'll check"),
    ("THEY SAID I'VE LOST", "They said I've lost"),
    ("WE ARRIVED IN MAY", "We arrived in may"),
])
def test_first_person_pronoun_survives_sentence_case(text, expected):
    from types import SimpleNamespace
    tr = mt()
    tr._big = SimpleNamespace(src=NoAccents())
    calls = []

    def capture(lines):
        calls.extend(lines)
        return ["Слова в верхнем регистре" for line in lines]

    tr._run = capture
    assert tr.translate_texts([text]) == ["СЛОВА В ВЕРХНЕМ РЕГИСТРЕ"]
    assert calls == [expected]


def test_memory_is_scoped_to_original_even_with_equivalent_model_inputs(tmp_path):
    from russificator.translation.memory import TranslationMemory
    from russificator.translation.service import TranslationService
    from russificator.core.universal import Entry, TranslationProject

    src = "did you know? LISTEN IM READY"
    normalized = "did you know? LISTEN I'M READY"
    tr = mt()
    tr._tr = object()
    tr._run = lambda inputs: ["Знаешь? Я готов" for _ in inputs]
    tm = TranslationMemory(tmp_path / "memory.db")
    try:
        # The previous machine namespace and another, already punctuated source
        # must both miss, even when the model sees the same normalized letters.
        for suffix in ("", ":dc"):
            tm.put_many(tr.cache_id + suffix, {(src, None): "Старый вариант"})
        tm.put_many(tr.memory_ns(normalized), {(normalized, None): "Иная строка"})
        for count in (0, 1):
            project = TranslationProject(tmp_path, "unity", tmp_path / "work")
            project.entries = [Entry("line", src, target_key="message")]
            stats = TranslationService(tr, tm).run(project)
            assert stats.from_memory == count
            assert project.entries[0].translation == "знаешь? Я готов"
            assert project.entries[0].source == src
        assert tm.get_many(tr.memory_ns(normalized), [(normalized, None)])[(normalized, None)] == "Иная строка"
    finally:
        tm.close()
