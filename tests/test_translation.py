"""Тесты слоя перевода: разметка, фильтр, глоссарий, сервис, LLM-клиент."""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.translation import markup
from russificator.translation.base import Translator, TranslatorError
from russificator.translation.filters import looks_translatable
from russificator.translation.glossary import match_case, ui_phrase
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationCancelled, TranslationService


# ============================= разметка =============================

@pytest.mark.parametrize("text, expected", [
    ("Hello, [player]!", ["[player]"]),
    ("{i}Where am I?{/i}{w}", ["{i}", "{/i}", "{w}"]),
    (r"\C[2]Harold\C[0] joined!", [r"\C[2]", r"\C[0]"]),
    (r"Got \I[64]\N[1]\. Wait\|", [r"\I[64]", r"\N[1]", r"\.", r"\|"]),
    ("<color=#ff0000>Warning:</color> <b>x</b>", ["<color=#ff0000>", "</color>", "<b>", "</b>"]),
    ("%s has %d HP, %(name)s", ["%s", "%d", "%(name)s"]),
    ("Found {0} coins, %1 exp", ["{0}", "%1"]),
    ("Take 100% damage and 50 % more", []),
    ("[Press E] to talk", []),  # скобки с пробелами — это текст
    # подстановки-выражения Ren'Py: перевод имён внутри роняет игру (NameError)
    ("Max moves: [player.moves_max + 1]", ["[player.moves_max + 1]"]),
    ("Gold: [gold*2] coins, [len(items) - 1] left", ["[gold*2]", "[len(items) - 1]"]),
    ("[Press + to zoom] [Left - Right]", []),
    ("It costs [emojis.get(1)] and [name.upper()!t]", ["[emojis.get(1)]", "[name.upper()!t]"]),
    ("[Press (A) now]", []),
])
def test_markup_tokens(text, expected):
    assert markup.tokens(text) == expected


def test_mask_unmask_roundtrip_and_spacing():
    src = "{i}Where am I?{/i} It's dark"
    masked, originals, sign = markup.mask(src)
    assert masked == "@0Where am I?@1 It's dark"
    # модель вставила пробелы вокруг «приклеенных» маркеров — их нужно убрать
    restored, ok = markup.unmask("@0 Где я? @1 Темно", originals, sign, masked_source=masked)
    assert ok and restored == "{i}Где я?{/i} Темно"


def test_mask_uses_other_sign_if_text_has_at_digit():
    masked, originals, sign = markup.mask("Email me@2x {0}")
    assert sign == "#" and "#0" in masked


def test_unmask_detects_lost_marker():
    _, originals, sign = markup.mask("Hi {0} and {1}")
    _, ok = markup.unmask("Привет @0", originals, sign)
    assert not ok


def test_same_markup_ignores_order():
    assert markup.same_markup("{0} of {1}", "{1} из {0}")
    assert not markup.same_markup("{0} of {1}", "{0} из")


def test_normalize_layout_removes_invented_newlines_and_glues_tags():
    src = "{i}Where am I?{/i}{w} It's so dark"
    assert markup.normalize_layout(src, "{i}Где я?{/i}\n{w} Темно") == "{i}Где я?{/i}{w} Темно"
    assert markup.normalize_layout("Line1\nLine2", "Строка1\nСтрока2") == "Строка1\nСтрока2"


def test_cyrillic_detection():
    assert markup.is_cyrillic("Привет, мир")
    assert not markup.is_cyrillic("Hello мир world")


# ============================= фильтр =============================

@pytest.mark.parametrize("text", [
    "Hello there!", "Save", "Load Game", "HP", "Are you sure you want to quit?", "Press <b>E</b> to open",
])
def test_translatable_texts(text):
    assert looks_translatable(text, strict=True)


@pytest.mark.parametrize("text", [
    "", "   ", "12345", "player_name", "isGrounded", "Assets/Prefabs/Enemy.prefab", "enemy.png",
    "https://example.com", "a1b2c3d4e5f6", "Item01x", "{0}", "<b></b>", "Привет", "idle", "jump_start",
    "wait-for-native-debugger=0", "UnityEngine.CoreModule", "foo();",
])
def test_not_translatable_texts(text):
    assert not looks_translatable(text, strict=True)


@pytest.mark.parametrize("text", ["#ffffff", "#FFFFFF", "#fff", "#ffffffcc", "#cafe", "#dc143c", "0xffffff"])
def test_hex_colors_are_not_text(text):
    """«#ffffff» из одних букв a–f проходил как слово (журнал пропусков Ren'Py берёт его мягким
    режимом): OPUS давал «#фффффф», и тег {color=…} ронял игру."""
    assert not looks_translatable(text)
    assert not looks_translatable(text, strict=True)


def test_hash_words_stay_text():
    assert looks_translatable("#1 Fan of the show")
    assert looks_translatable("Secretary", strict=True)


def test_soft_mode_accepts_lowercase_words():
    assert looks_translatable("run", strict=False)
    assert not looks_translatable("run", strict=True)


def test_soft_mode_judges_visible_text_not_tags():
    """Теги Ren'Py и перевод строки не делают надпись идентификатором: «_» в {#quick_page}
    и цифры в {size=32} — служебные, игрок видит «Quick» и «Flashing Images»."""
    assert looks_translatable("{#quick_page}Quick")
    assert looks_translatable("{size=32}Flashing\nImages")
    assert looks_translatable("{b}Save{/b}")
    for code in ("player_name", "{#x}item_name", "anim{0}_idle", "{size=32}Item01x", "{#file_time}%H:%M"):
        assert not looks_translatable(code), code
    assert not looks_translatable("{size=32}Flashing\nImages", strict=True)  # строгий режим — как был


# ============================= глоссарий =============================

def test_ui_phrases_keep_case():
    assert ui_phrase("Load Game") == "Загрузить игру"
    assert ui_phrase("QUIT") == "ВЫХОД"
    assert ui_phrase("  Options ") == "  Настройки "
    assert ui_phrase("hp") == "HP"
    assert ui_phrase("Something unusual here") is None


def test_match_case():
    assert match_case("привет", "Hello") == "Привет"
    assert match_case("Привет", "hello") == "привет"
    assert match_case("привет", "HELLO") == "ПРИВЕТ"


# ============================= сервис перевода =============================

class FakeTranslator(Translator):
    cache_id = "fake:1"
    title = "fake"
    context_aware = True
    max_batch_items = 3
    max_batch_chars = 1000

    def __init__(self, fn=None, fatal_on=None):
        self.calls = []
        self.fn = fn or (lambda e: "RU:" + e.source)
        self.fatal_on = fatal_on

    def translate(self, entries, glossary):
        self.calls.append([e.source for e in entries])
        if self.fatal_on and any(self.fatal_on in e.source for e in entries):
            raise TranslatorError("ключ не подходит")
        return {e.id: self.fn(e) for e in entries}

    def shorten(self, text, limit, source):
        return text[:limit]


def _project(tmp_path, *sources, **kw):
    proj = TranslationProject(tmp_path / "g", "test", tmp_path / "w")
    for i, s in enumerate(sources):
        proj.add_entry(Entry(id=f"e{i}", source=s, **kw))
    return proj


def test_service_dedups_and_skips(tmp_path):
    proj = _project(tmp_path, "Hello", "Hello", "World", "{0}", "Привет", "Bye")
    tr = FakeTranslator()
    stats = TranslationService(tr).run(proj)
    flat = [s for call in tr.calls for s in call]
    assert sorted(flat) == ["Bye", "Hello", "World"]  # дубликат и мусор не ушли в перевод
    assert proj.entries[1].translation == "RU:Hello"
    assert proj.entries[3].status == EntryStatus.SKIPPED
    assert proj.entries[4].status == EntryStatus.SKIPPED
    assert stats.translated == 3 and stats.skipped == 2


def test_service_uses_memory_second_time(tmp_path):
    mem = TranslationMemory(tmp_path / "tm.db")
    TranslationService(FakeTranslator(), mem).run(_project(tmp_path, "One", "Two"))
    tr2 = FakeTranslator()
    proj = _project(tmp_path, "One", "Two", "Three")
    stats = TranslationService(tr2, mem).run(proj)
    assert tr2.calls == [["Three"]]
    assert stats.from_memory == 2
    assert proj.entries[0].translation == "RU:One"
    mem.close()


def test_service_rejects_broken_markup(tmp_path):
    proj = _project(tmp_path, "Hello {0}", "Bye [player]")
    tr = FakeTranslator(fn=lambda e: "Привет" if "{0}" in e.source else "Пока [player]")
    stats = TranslationService(tr).run(proj)
    assert proj.entries[0].status == EntryStatus.FAILED
    assert proj.entries[1].translation == "Пока [player]"
    assert stats.failed == 1


def test_service_fatal_error_stops_everything(tmp_path):
    proj = _project(tmp_path, *[f"Line number {i}" for i in range(10)])
    tr = FakeTranslator(fatal_on="Line number 0")
    with pytest.raises(TranslatorError):
        TranslationService(tr).run(proj)
    assert len(tr.calls) == 1  # после фатальной ошибки новые батчи не отправляются


def test_service_cancel(tmp_path):
    proj = _project(tmp_path, *[f"Sentence {i}" for i in range(9)])
    cancel = threading.Event()
    tr = FakeTranslator(fn=lambda e: (cancel.set(), "RU")[1])
    with pytest.raises(TranslationCancelled):
        TranslationService(tr, cancel=cancel).run(proj)
    assert len(tr.calls) == 1


def test_service_length_control(tmp_path):
    """Перевод сильно длиннее места обрезается, но лимит никогда не меньше места самого оригинала:
    абсолютный лимит движка не режет перевод длинного оригинала («описание черты» → «Страстная…»)."""
    proj = _project(tmp_path, "Save", max_length=6, kind=TextKind.UI)
    TranslationService(FakeTranslator(fn=lambda e: "Сохранить игру")).run(proj)
    assert proj.entries[0].translation == "Сохран"                      # переводчик сократил
    proj = _project(tmp_path / "b", "Save the game", max_length=6, kind=TextKind.UI)
    TranslationService(FakeTranslator(fn=lambda e: "Сохранить игру")).run(proj)
    assert proj.entries[0].translation == "Сохранить игру"
    proj = _project(tmp_path / "c", "Save", max_length=6, kind=TextKind.UI)
    proj.entries[0].notes["fits_at_runtime"] = True                 # движок сам ужмёт при показе
    tr = FakeTranslator(fn=lambda e: "Сохранить игру")
    tr.shorten = lambda *a: None                                     # сократить не смог — не режем
    TranslationService(tr).run(proj)
    assert proj.entries[0].translation == "Сохранить игру"


def test_trimmed_translations_are_redone():
    from russificator.translation.length import was_trimmed
    assert was_trimmed("Hot. Extremely good looking. A natural flirt.", "Страстная. Очень красивая…")
    assert not was_trimmed("Wait...", "Подожди…")
    assert not was_trimmed("Save", "Сохранить")
    assert was_trimmed("About", "О пр.") and was_trimmed("Save game", "Сохр. игру")   # обрубки
    assert not was_trimmed("Something is wrong.", "Что-то не так.")


# ============================= промпт и LLM-клиент =============================

def test_parse_reply_variants():
    from russificator.translation.prompt import parse_reply
    assert parse_reply('```json\n{"1": "а"}\n```') == {"1": "а"}
    assert parse_reply('<think>hmm</think>{"1": "а", "2": "б"}') == {"1": "а", "2": "б"}
    assert parse_reply('[{"id": 1, "translation": "а"}]') == {"1": "а"}
    assert parse_reply('{"items": [{"id": "1", "text": "а"}]}') == {"1": "а"}
    with pytest.raises(ValueError):
        parse_reply("не JSON")


def test_build_user_message_short_ids_and_context():
    from russificator.translation.prompt import build_user_message
    entries = [Entry(id="long-id-1", source="Hi, Mary!", speaker="Bob", kind=TextKind.DIALOGUE,
                     neighbors=["Previous line"]),
               Entry(id="long-id-2", source="Quit", kind=TextKind.UI, max_length=10)]
    text, ids = build_user_message(entries, {"Mary": "Мэри", "Unused": ""})
    data = json.loads(text)
    assert ids == {"1": "long-id-1", "2": "long-id-2"}
    assert data["items"][0]["context"] == ["Previous line"]
    assert data["items"][1]["max_chars"] == 10
    assert data["glossary"] == {"Mary": "Мэри"}


class _FakeOpenAI(BaseHTTPRequestHandler):
    """Мини-сервер OpenAI-совместимого API для тестов клиента."""
    script: list = []
    seen: list = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _FakeOpenAI.seen.append(body)
        status, payload = _FakeOpenAI.script.pop(0) if _FakeOpenAI.script else (200, None)
        if payload is None:
            items = json.loads(body["messages"][1]["content"])["items"]
            content = json.dumps({it["id"]: "RU " + it["text"] for it in items}, ensure_ascii=False)
            payload = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        raw = json.dumps({"data": [{"id": "whisper-1"}, {"id": "model-pro-thinking"}, {"id": "model-flash"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_api():
    _FakeOpenAI.script, _FakeOpenAI.seen = [], []
    srv = HTTPServer(("127.0.0.1", 0), _FakeOpenAI)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_llm_translator_roundtrip(fake_api):
    from russificator.translation.cloud import CloudTranslator
    tr = CloudTranslator("custom", "k", base_url=fake_api, model="m")
    tr.client.local = False
    out = tr.translate([Entry(id="a", source="Hello"), Entry(id="b", source="Bye")], {})
    assert out == {"a": "RU Hello", "b": "RU Bye"}
    assert _FakeOpenAI.seen[0]["response_format"] == {"type": "json_object"}


def test_llm_disables_json_mode_when_unsupported(fake_api):
    from russificator.translation.cloud import CloudTranslator
    _FakeOpenAI.script = [(400, {"error": {"message": "response_format is not supported"}})]
    tr = CloudTranslator("custom", "k", base_url=fake_api, model="m")
    assert tr.translate([Entry(id="a", source="Hi")], {}) == {"a": "RU Hi"}
    assert "response_format" not in _FakeOpenAI.seen[-1]


def test_llm_bad_key_is_fatal(fake_api):
    from russificator.translation.cloud import CloudTranslator
    _FakeOpenAI.script = [(401, {"error": {"message": "invalid api key"}})]
    tr = CloudTranslator("custom", "k", base_url=fake_api, model="m")
    with pytest.raises(TranslatorError) as err:
        tr.translate([Entry(id="a", source="Hi")], {})
    assert err.value.fatal and "Ключ" in str(err.value)


def test_llm_region_block_is_explained(fake_api, monkeypatch):
    """Gemini, OpenAI и Claude не работают из России: 403 выглядел как «ключ не подходит», а 400 от
    Gemini — как отказ в одном запросе, и перевод шёл дальше, проваливая строку за строкой."""
    from russificator import net
    from russificator.translation import cloud
    for status, payload in [
            (400, [{"error": {"code": 400, "message": "User location is not supported for the API use.",
                              "status": "FAILED_PRECONDITION"}}]),
            (403, {"error": {"code": "unsupported_country_region_territory",
                             "message": "Country, region, or territory not supported", "type": "request_forbidden"}}),
            (403, {"type": "error", "error": {"type": "forbidden", "message": "Request not allowed"}})]:
        _FakeOpenAI.script = [(status, payload)]
        tr = cloud.CloudTranslator("custom", "k", base_url=fake_api, model="m")
        with pytest.raises(TranslatorError) as err:
            tr.translate([Entry(id="a", source="Hi")], {})
        assert err.value.fatal and "VPN" in str(err.value) and "Ключ" not in str(err.value)

    def blocked(self):
        raise net.NetError("HTTP 403: Country, region, or territory not supported", status=403,
                           body='{"error": {"code": "unsupported_country_region_territory"}}')
    monkeypatch.setattr(cloud.ChatClient, "list_models", blocked)
    with pytest.raises(TranslatorError, match="VPN"):                     # «Обновить список моделей»
        cloud.list_models("openai", "k")


def test_llm_splits_batch_on_garbage(fake_api):
    from russificator.translation.cloud import CloudTranslator
    garbage = {"choices": [{"message": {"content": "sorry, I can't"}, "finish_reason": "stop"}]}
    _FakeOpenAI.script = [(200, garbage)]
    tr = CloudTranslator("custom", "k", base_url=fake_api, model="m")
    out = tr.translate([Entry(id="a", source="One"), Entry(id="b", source="Two")], {})
    assert out == {"a": "RU One", "b": "RU Two"}  # батч поделён пополам и переведён


def test_llm_reasoning_model_gets_room_to_think(fake_api):
    """«Думающая» модель на своём ПК (Qwen в LM Studio): рассуждение съедало лимит ответа, и каждая строка
    уходила в «ответ обрезан по длине». Теперь тот же запрос повторяется с запасом, а дальше запас
    даётся сразу."""
    from russificator.translation.cloud import CloudTranslator
    cut = {"choices": [{"message": {"content": "", "reasoning_content": "Let me think about the tone…"},
                        "finish_reason": "length"}]}
    _FakeOpenAI.script = [(200, cut)]
    tr = CloudTranslator("lmstudio", "", base_url=fake_api, model="qwen")
    assert tr.client.local
    assert tr.translate([Entry(id="a", source="Hello")], {}) == {"a": "RU Hello"}
    first, second = _FakeOpenAI.seen[0]["max_tokens"], _FakeOpenAI.seen[1]["max_tokens"]
    assert second > first + 4000 and tr.client.reasoning
    tr.translate([Entry(id="b", source="Bye")], {})
    assert _FakeOpenAI.seen[2]["max_tokens"] > first + 4000      # следующий батч — сразу с запасом


def test_llm_think_tag_is_not_the_answer(fake_api):
    from russificator.translation.cloud import CloudTranslator
    _FakeOpenAI.script = [(200, {"choices": [{"message": {"content": '<think>hmm</think>{"1": "Привет"}'},
                                              "finish_reason": "stop"}]})]
    tr = CloudTranslator("lmstudio", "", base_url=fake_api, model="qwen")
    assert tr.translate([Entry(id="a", source="Hello")], {}) == {"a": "Привет"}
    assert tr.client.reasoning


def test_llm_keeps_lines_written_before_a_loop(fake_api):
    """Модель зациклилась на одной строке и упёрлась в лимит: строки, дописанные до обрыва, не
    переводятся заново, а батч не делится пополам до одной строки."""
    from russificator.translation.cloud import CloudTranslator
    looped = {"choices": [{"message": {"content": '{"1": "Кэй: Х-хорошо.", "2": "Ичика: ХААААААААААААААА'},
                           "finish_reason": "length"}]}
    _FakeOpenAI.script = [(200, looped)]
    tr = CloudTranslator("lmstudio", "", base_url=fake_api, model="qwen")
    out = tr.translate([Entry(id="a", source="Kei: O-okay."), Entry(id="b", source="Ichika: Hey!")], {})
    assert out == {"a": "Кэй: Х-хорошо.", "b": "RU Ichika: Hey!"}
    assert len(_FakeOpenAI.seen) == 2
    assert [it["text"] for it in json.loads(_FakeOpenAI.seen[1]["messages"][1]["content"])["items"]] == \
        ["Ichika: Hey!"]


def test_long_letter_runs_are_squeezed_for_the_translator(fake_api):
    """«HAAAAAAAAAAAAAHHH!!!» зацикливал модель («не перевелось: переводчик не ответил»): переводчик получает
    «HAAAHHH!!!», а в переводе серии возвращаются к длине оригинала."""
    from russificator.translation import runs
    from russificator.translation.cloud import CloudTranslator
    assert runs.squeeze("Ichika： HAAAAAAAAAAAAAHHH!!!") == ("Ichika： HAAAHHH!!!", [13, 3])
    assert runs.expand("Ичика: ХАААХХХ!!!", [13, 3]) == "Ичика: ХАААААААААААААХХХ!!!"
    assert runs.squeeze("Hello, <color=#FFFFFF>world</color>") == ("Hello, <color=#FFFFFF>world</color>", [])
    assert runs.squeeze("<color=#FFFF00>Nooooooo</color>")[0] == "<color=#FFFF00>Nooo</color>"
    assert runs.expand("Нет", [7]) == "Нет"                      # серий нет — перевод как есть
    _FakeOpenAI.script = [(200, {"choices": [{"message": {"content": '{"1": "Яко: АААХ!!"}'},
                                              "finish_reason": "stop"}]})]
    tr = CloudTranslator("custom", "k", base_url=fake_api, model="m")
    assert tr.translate([Entry(id="a", source="Yako： AAAAAAAAAAAAAH!!")], {}) == {"a": "Яко: АААААААААААААХ!!"}
    assert json.loads(_FakeOpenAI.seen[0]["messages"][1]["content"])["items"][0]["text"] == "Yako： AAAH!!"


def test_cloud_list_models_recommends(fake_api):
    from russificator.translation.cloud import list_models
    models = list_models("custom", "k", fake_api)
    assert "whisper-1" not in models
    assert models[0] == "model-flash"  # «думающие» модели — в конце


def test_lmstudio_models_are_not_hidden():
    """LM Studio: две «сайги», Qwen-coder и эмбеддинг — выбрать давало только две «сайги».
    Не для текста только эмбеддинг; кодерская модель в конце списка, но есть."""
    from russificator.translation.cloud import recommend
    got = recommend("lmstudio", ["saiga_llama3_8b", "qwen2.5-coder-7b-instruct", "saiga_mistral_7b",
                                 "text-embedding-nomic-embed-text-v1.5"])
    assert set(got) == {"saiga_llama3_8b", "saiga_mistral_7b", "qwen2.5-coder-7b-instruct"}
    assert got[-1] == "qwen2.5-coder-7b-instruct"


class _FakeGiga(BaseHTTPRequestHandler):
    """GigaChat: OAuth (форма, Basic-ключ, RqUID) выдаёт токен на 30 минут, API принимает только его."""
    tokens: list = []
    seen: list = []
    refuse: list = []        # ответы чата «фильтр тем» по очереди
    expire_next = False

    def _send(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):  # noqa: N802
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/oauth":
            import base64
            from urllib.parse import parse_qs
            form = parse_qs(raw.decode())
            ok = self.headers.get("Authorization") == "Basic " + base64.b64encode(b"cid:secret").decode()
            if not ok or not self.headers.get("RqUID"):
                return self._send(401, {"code": 6, "message": "credentials doesn't match db data"})
            if form.get("scope") != ["GIGACHAT_API_PERS"]:
                return self._send(400, {"code": 7, "message": "scope from db not fully includes consumed scope"})
            token = f"tok{len(_FakeGiga.tokens)}"
            _FakeGiga.tokens.append(token)
            return self._send(200, {"access_token": token, "expires_at": int((time.time() + 1800) * 1000)})
        body = json.loads(raw)
        _FakeGiga.seen.append((self.headers.get("Authorization"), body))
        if self.headers.get("Authorization") != f"Bearer {_FakeGiga.tokens[-1]}" or _FakeGiga.expire_next:
            _FakeGiga.expire_next = False
            return self._send(401, {"status": 401, "message": "Unauthorized"})
        if _FakeGiga.refuse:
            return self._send(200, {"choices": [{"message": {"role": "assistant", "content": _FakeGiga.refuse.pop(0)},
                                                 "finish_reason": "blacklist"}]})
        items = json.loads(body["messages"][1]["content"])["items"]
        content = json.dumps({it["id"]: "RU " + it["text"] for it in items}, ensure_ascii=False)
        return self._send(200, {"choices": [{"message": {"role": "assistant", "content": content},
                                             "finish_reason": "stop"}]})

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_giga(monkeypatch):
    from russificator.translation import cloud
    _FakeGiga.tokens, _FakeGiga.seen, _FakeGiga.refuse, _FakeGiga.expire_next = [], [], [], False
    srv = HTTPServer(("127.0.0.1", 0), _FakeGiga)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setattr(cloud.GigaChatClient, "OAUTH_URL", base + "/oauth")
    monkeypatch.setattr("russificator.translation.llm._backoff", lambda attempt, exc: 0.01)
    yield base + "/v1"
    srv.shutdown()


def test_gigachat_oauth_token_and_refresh(fake_giga):
    """GigaChat: ключ авторизации меняется на токен; истёкший раньше срока токен (401) обновляется сам,
    режима JSON у GigaChat нет, запросы — по одному (у физлиц один поток), «Client ID:Secret» тоже ключ."""
    from russificator.translation.cloud import CloudTranslator, auth_key
    import base64
    key = base64.b64encode(b"cid:secret").decode()
    assert auth_key("Basic " + key) == key and auth_key(" cid:secret ") == key
    tr = CloudTranslator("gigachat", "cid:secret", base_url=fake_giga, model="GigaChat-2-Max", parallel=4)
    assert tr.parallel == 1
    assert tr.translate([Entry(id="a", source="Hello")], {}) == {"a": "RU Hello"}
    auth, body = _FakeGiga.seen[0]
    assert auth == "Bearer tok0" and "response_format" not in body and body["model"] == "GigaChat-2-Max"
    _FakeGiga.expire_next = True
    assert tr.translate([Entry(id="b", source="Bye")], {}) == {"b": "RU Bye"}
    assert _FakeGiga.tokens == ["tok0", "tok1"]


def test_gigachat_bad_key_and_topic_filter(fake_giga):
    """Неверный ключ — понятная фатальная ошибка; заготовка фильтра тем («Что-то в вашем вопросе меня
    смущает…») — не перевод: батч делится, отказная строка остаётся непереведённой (её возьмёт запасной)."""
    from russificator.translation.cloud import CloudTranslator
    tr = CloudTranslator("gigachat", "wrong:key", base_url=fake_giga, model="GigaChat-2")
    with pytest.raises(TranslatorError) as err:
        tr.translate([Entry(id="a", source="Hi")], {})
    assert err.value.fatal and "Ключ авторизации GigaChat" in str(err.value)
    tr = CloudTranslator("gigachat", "cid:secret", base_url=fake_giga, model="GigaChat-2")
    _FakeGiga.refuse = ["Что-то в вашем вопросе меня смущает. Может, поговорим на другую тему?"] * 2
    out = tr.translate([Entry(id="a", source="Kill them all"), Entry(id="b", source="Run")], {})
    assert out == {"a": "RU Kill them all", "b": "RU Run"} or out == {"b": "RU Run"}
    assert all("смущает" not in v for v in out.values())


def test_russian_root_only_for_sber_hosts():
    """Корень Минцифры (им подписаны сервера GigaChat) — только для доменов Сбера; файл — тот самый."""
    import hashlib
    import ssl
    from russificator import net
    der = ssl.PEM_cert_to_DER_cert(net.RU_ROOT_FILE.read_text(encoding="ascii"))
    assert hashlib.sha256(der).hexdigest() == "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"
    assert net._ctx_for("https://api.giga.chat/v1/models") is not net._CTX
    assert net._ctx_for("https://ngw.devices.sberbank.ru:9443/api/v2/oauth") is not net._CTX
    for url in ("https://github.com/x", "https://api.deepseek.com/v1", "https://giga.chat.evil.com/",
                "https://notsberbank.ru/"):
        assert net._ctx_for(url) is net._CTX


# ============================= живой перевод =============================

def _get(port, text):
    import urllib.error
    import urllib.parse
    import urllib.request
    url = f"http://127.0.0.1:{port}/translate?from=en&to=ru&text=" + urllib.parse.quote(text)
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_live_server_waits_for_translator_and_never_errors_on_bad_markup():
    import threading
    import time
    from russificator.translation.live_server import LiveServer

    ready = threading.Event()
    tr = FakeTranslator(fn=lambda e: "Привет" if e.source == "<b>Hi</b>" else "RU:" + e.source)
    srv = LiveServer(tr)
    port = _free_port()
    # сервер слушает сразу; перевод ждёт, пока «модель загрузится»
    srv.start(port, prepare=lambda: (time.sleep(0.3), ready.set()))
    try:
        t0 = time.monotonic()
        assert _get(port, "Hello there") == (200, "RU:Hello there")
        assert ready.is_set() and time.monotonic() - t0 >= 0.25
        # перевод потерял тег — строка переводится по кускам между тегами (и никогда не 503)
        assert _get(port, "<b>Hi</b>") == (200, "<b>RU:Hi</b>")
        assert _get(port, "N0D3H3X3R") == (200, "N0D3H3X3R")
    finally:
        srv.stop()


def test_live_server_leaves_other_locale_strings_alone():
    """Английская игра: строки китайской, японской локализации приходят в живой перевод, но английская
    модель их не переводит («攻撃», «UI尺寸» → каша). В японской игре те же строки — текст игры."""
    from russificator.translation.live_server import LiveServer

    calls = []

    def fn(e):
        calls.append(e.source)
        return "Атака" if e.source == "攻撃" else "RU:" + e.source

    for src, expected in (("en", {"攻撃": "攻撃", "UI尺寸": "UI尺寸", "Hello there": "RU:Hello there",
                                  "\\c[0]Put it down and\\c[23] 捨てぷ 番号\\c[0].": "RU:\\c[0]Put it down and\\c[23] 捨てぷ 番号\\c[0]."}),
                          ("ja", {"攻撃": "Атака", "Hello there": "RU:Hello there"})):
        tr = FakeTranslator(fn=fn)
        tr.source_lang = src
        srv = LiveServer(tr)
        port = _free_port()
        srv.start(port, prepare=lambda: None)
        try:
            for text, want in expected.items():
                assert _get(port, text) == (200, want), (src, text)
        finally:
            srv.stop()
    assert "攻撃" in calls and calls.count("攻撃") == 1       # английская игра её не отправляла


def test_live_server_reports_failed_preparation():
    from russificator.translation.live_server import LiveServer

    def boom():
        raise TranslatorError("модель не скачана")
    srv = LiveServer(FakeTranslator())
    port = _free_port()
    srv.start(port, prepare=boom)
    try:
        assert _get(port, "Hello there")[0] == 503
        assert srv.prepare_error == "модель не скачана"
    finally:
        srv.stop()


# ============================= спасение непереведённого =============================

def test_service_rescues_failed_batch_one_by_one(tmp_path):
    """Сбой всей пачки (сеть, мусор в ответе) не оставляет строки английскими: повтор по одной."""
    class Flaky(FakeTranslator):
        def translate(self, entries, glossary):
            self.calls.append([e.source for e in entries])
            if len(entries) > 1:
                raise TranslatorError("временный сбой", fatal=False)
            return {e.id: "RU:" + e.source for e in entries}

    proj = _project(tmp_path, "Open the door.", "Close the window.", "Wait here.")
    stats = TranslationService(Flaky()).run(proj)
    assert stats.failed == 0 and stats.translated == 3
    assert all(e.translation.startswith("RU:") for e in proj.entries)


def test_service_rescues_markup_by_segments(tmp_path):
    """Переводчик теряет теги в целой строке — строка переводится по кускам между тегами."""
    def fn(e):
        return "Привет мир" if "{b}" in e.source else "RU:" + e.source
    proj = _project(tmp_path, "Hello {b}world{/b}!")
    stats = TranslationService(FakeTranslator(fn=fn)).run(proj)
    assert stats.failed == 0
    assert proj.entries[0].translation == "RU:Hello {b}RU:world{/b}!"


def test_service_uses_fallback_translator(tmp_path):
    class Broken(FakeTranslator):
        def translate(self, entries, glossary):
            return {}
    proj = _project(tmp_path, "Save the game?", "Quit to title.")
    stats = TranslationService(Broken(), fallback=FakeTranslator(fn=lambda e: "ЗАПАС:" + e.source)).run(proj)
    assert stats.failed == 0
    assert [e.translation for e in proj.entries] == ["ЗАПАС:Save the game?", "ЗАПАС:Quit to title."]


def test_service_reports_failed_only_after_all_attempts(tmp_path):
    class Broken(FakeTranslator):
        def translate(self, entries, glossary):
            return {}
    proj = _project(tmp_path, "Nothing works.")
    stats = TranslationService(Broken()).run(proj)
    assert stats.failed == 1 and proj.entries[0].status == EntryStatus.FAILED


def test_machine_splits_sentences_for_big_model():
    """Большая модель теряет часть реплики из нескольких предложений — ей строка даётся по предложениям."""
    from russificator.translation.machine import MachineTranslator
    line = "You seem rather lost. Is there anything I can help you with?"
    assert MachineTranslator._sentences(line) == [line]                     # базовой — целиком (как раньше)
    parts = MachineTranslator._sentences(line, always=True)
    assert [p.strip() for p in parts] == ["You seem rather lost.", "Is there anything I can help you with?"]
    assert "".join(parts) == line                                            # склейка без потерь


def test_mask_takes_first_sign_the_model_knows():
    """Знак маркера выбирает переводчик (из тех, что есть в словаре его модели)."""
    masked, originals, sign = markup.mask("Hi {0}", signs="&*")
    assert (masked, sign) == ("Hi &0", "&")
    masked, _, sign = markup.mask("Press &1 then {0}", signs="&*")
    assert (masked, sign) == ("Press &1 then *0", "*")


def _tiny_spm(tmp_path):
    """Крошечная модель sentencepiece: в словаре только буквы, цифры, «&», «*» и «,.!?:()» — «=», «+»,
    «@», «<», «>», «{», «}» вне словаря (как у настоящей модели tc-big)."""
    spm = pytest.importorskip("sentencepiece")
    corpus = tmp_path / "corpus.txt"
    words = "damage speed range warning the door is locked hello where gold of level complete new"
    line = f"{words} {words.upper()} & * 0 1 2 3 4 5 6 7 8 9 , . ! ? : ( )"
    corpus.write_text("\n".join([line] * 200), encoding="utf-8")
    spm.SentencePieceTrainer.train(input=str(corpus), model_prefix=str(tmp_path / "tiny"), vocab_size=200,
                                   hard_vocab_limit=False, character_coverage=1.0, model_type="char",
                                   minloglevel=2)
    # папка пользователя с русскими буквами: sentencepiece сам такой путь на Windows не открывает
    home = tmp_path / "Игорь"
    home.mkdir()
    (home / "source.spm").write_bytes((tmp_path / "tiny.model").read_bytes())
    return home / "source.spm"


def test_machine_keeps_symbols_markers_and_drops_model_additions(tmp_path):
    """Символы вне словаря модели не превращаются в «⁇», маркеры разметки не теряются (знак — из
    словаря модели), маркер, приклеенный к слову, не мешает перевести слово, приписки модели в
    скобках («(англ.)») не попадают в перевод. Модель грузится и из папки с русскими буквами."""
    from russificator.translation import machine
    sp = machine.load_spm(_tiny_spm(tmp_path))
    words = {"damage": "урон", "speed": "скорость", "range": "дальность", "warning": "внимание",
             "the door is locked": "дверь заперта", "hello": "привет"}

    def model(s: str) -> str:
        """Как ведёт себя настоящая модель: символ вне словаря — «⁇», слово, слитое с маркером, не
        переводится, непереводимое — с припиской «(англ.)»."""
        s = out = "".join(" ⁇ " if machine._unknown(sp, ch) else ch for ch in s)
        for en, ru in words.items():
            out = re.sub(rf"\b{en}\b", lambda m, ru=ru: ru.capitalize() if m.group(0)[0].isupper() else ru, out,
                         flags=re.I)
        return out if out != s else s + " (англ.)"

    t = machine.MachineTranslator()
    t._big = type("Big", (), {"src": sp})()
    t._run = lambda sentences: [model(s) for s in sentences]
    assert t._signs() == "&*"
    got = t.translate_texts(["+DAMAGE +SPEED =RANGE", "<b>Warning:</b> the door is locked.", "62CO", "Hello, {0}!"])
    assert got[0] == "+УРОН +СКОРОСТЬ =ДАЛЬНОСТЬ"
    assert got[1] == "<b>Внимание:</b> дверь заперта."
    assert got[2] == "62CO"
    assert got[3] == "Привет, {0}!"
    assert all("⁇" not in g for g in got)


def test_brand_names_are_not_translated():
    from russificator.translation.filters import is_brand
    assert is_brand("Discord") and is_brand("Made with Unity") and is_brand("Patreon")
    assert not is_brand("Discord server rules") and not is_brand("Continue")


def test_phrase_split_across_lines_is_translated_whole():
    """«insert↵coin»: игра разбила фразу на строки ради вёрстки — переводится вся фраза («вставить
    монету», а не «вставить» + «монета»), перевод раскладывается на столько же строк."""
    from russificator.translation import machine
    seen = []

    def run(sentences):
        seen.extend(sentences)
        table = {"Insert coin": "Вставить монету", "Insert": "Вставить", "Coin": "Монета",
                 "Press start to join": "Нажмите старт, чтобы присоединиться", "Options": "Настройки",
                 "Quit": "Выход", "You found a key.": "Вы нашли ключ.", "It is rusty": "Он ржавый"}
        return [table.get(s[:1].upper() + s[1:], s) for s in sentences]
    t = machine.MachineTranslator()
    t._big = type("Big", (), {"src": None})()
    t._run = run
    got = t.translate_texts(["insert\r\ncoin", "Press start\nto join", "Options\nQuit",
                             "You found a key.\nIt is rusty"])
    assert got[0] == "вставить\r\nмонету"
    assert got[1] == "Нажмите старт,\nчтобы присоединиться"
    assert got[2] == "Настройки\nВыход"                      # список пунктов — строки по отдельности
    assert got[3] == "Вы нашли ключ.\nОн ржавый"             # конец фразы — перенос настоящий
    assert "insert coin" in seen and "coin" not in seen
    assert machine.join_soft_wraps("{0} entries found\r\n{1} challenges passed")[1] is None
    assert machine.join_soft_wraps("damaging\n<color=#d4be9c>opposing heroes</color>")[1] is not None


def test_old_line_by_line_translations_are_redone(tmp_path):
    """Проект, переведённый прошлой версией (фраза «insert↵coin» — по строкам), при новой русификации
    переводит такие строки заново; остальные переводы берутся из прошлого раза."""
    from russificator.core.pipeline import Pipeline
    from russificator.core.universal import Entry, EntryStatus, TranslationProject
    from russificator.translation import machine

    def project(entries):
        p = TranslationProject(tmp_path / "game", "unity", tmp_path / "work")
        p.entries = [Entry(id=k, source=k, target_key=k) for k in entries]
        return p
    old = project(["insert\r\ncoin", "Options\nQuit", "Hello", "-NEW-"])
    for e, tr in zip(old.entries, ["вставить\r\nмонета", "Настройки\nВыход", "Привет", "-НОВОСТИ-"]):
        e.translation, e.status = tr, EntryStatus.APPROVED
    old.meta["translator"] = f"MachineTranslator:{machine.MachineTranslator().cache_id}"
    old.save()
    new = project(["insert\r\ncoin", "Options\nQuit", "Hello", "-NEW-"])
    Pipeline(machine.MachineTranslator())._merge_previous(new, tmp_path / "work")
    got = {e.source: (e.status, e.translation) for e in new.entries}
    assert got["insert\r\ncoin"] == (EntryStatus.NEW, None)
    assert got["Options\nQuit"][1] == "Настройки\nВыход" and got["Hello"][1] == "Привет"
    assert got["-NEW-"] == (EntryStatus.NEW, None)                  # слово словаря в рамке — из словаря
    assert new.meta["rules"] == machine.MachineTranslator().rules_version()


def test_letters_initials_and_alphabet_rows_stay_as_is():
    """Сетка ввода имени («ABCD↵EFGH…»), инициалы игроков («DAP»), окончания порядковых («2ND»)
    и буквы не «переводятся» транслитерацией («АБСД», «ДАП», «НД») — остаются как в игре."""
    from russificator.translation.filters import is_transliteration, looks_translatable
    assert not looks_translatable("ABCD\nEFGH\nIJKL\nMNOP\nQRST") and not looks_translatable("UVWX\nYZ")
    assert looks_translatable("Start\nQuit") and looks_translatable("ABC Corp")
    for src, tr in (("DAP", "ДАП"), ("ND", "НД"), ("TH", "ТХ"), ("B", "Б"), ("JED", "ДЖЕД"), ("XP", "ХР")):
        assert is_transliteration(src, tr), src
    for src, tr in (("MAP", "КАРТА"), ("On", "Вкл"), ("GO", "ВПЕРЁД!"), ("Start game", "Начать игру")):
        assert not is_transliteration(src, tr), src


def test_title_case_and_caps_leftovers_are_retried_in_sentence_case():
    """Модель принимает Заглавный Регистр и КАПС за имена («Sallow Cavern» → «Sallow Пещера») —
    такие строки переводятся ещё раз в обычном регистре; берётся вариант, где английского меньше,
    выделение капсом в разметке сохраняется."""
    from russificator.translation import machine
    table = {"Shattered Roost": "Shattered Roost написал", "Shattered roost": "Разбитое гнездо",
             "Last attempt: LEVEL 7": "Последняя попытка: LEVEL 7", "Last attempt: level 7": "Последняя попытка: уровень 7",
             "Challenge KOURAK": "Вызов KOURAK", "Challenge kourak": "Вызов kourak",
             "Your @0 WRATH @1 grows": "Ваш @0 WRATH @1 растёт", "Your @0 wrath @1 grows": "Ваш @0 гнев @1 растёт"}
    t = machine.MachineTranslator()
    t._big = type("Big", (), {"src": None})()
    t._signs = lambda: "@#"
    t._run = lambda sentences: [table.get(s, s) for s in sentences]
    got = t.translate_texts(["Shattered Roost", "Last attempt: LEVEL 7", "Challenge KOURAK", "Your <b>WRATH</b> grows"])
    assert got[0] == "Разбитое гнездо"
    assert got[1] == "Последняя попытка: уровень 7"
    assert got[2] == "Вызов KOURAK"                        # имя не перевелось и так — оставлен первый вариант
    assert got[3] == "Ваш <b>ГНЕВ</b> растёт"
    assert t.redo("Shattered Roost", "Shattered Roost написал", 2) and not t.redo("Shattered Roost", "Разбитое гнездо", 2)


def test_any_translator_keeps_lines_the_game_wrapped():
    """Нейросеть склеивает строки, которые игра перенесла по ширине: перевод раскладывается обратно
    на столько же строк — иначе в TextMesh (без своего переноса) строка уходит за край экрана."""
    from russificator.translation.markup import normalize_layout
    src = "0 / 61 entries found\r\n0 challenges passed\n\nDiscover more entries by inhabiting\r\nmonsters in-game"
    llm = "0 / 61 записей найдено\r\n0 испытаний пройдено\n\nОткрывайте больше записей, вселяясь в монстров в игре"
    got = normalize_layout(src, llm)
    assert got.count("\n") == src.count("\n")
    assert got.startswith("0 / 61 записей найдено\r\n0 испытаний пройдено\n\nОткрывайте")
    assert normalize_layout("Options\nQuit", "Настройки\nВыход") == "Настройки\nВыход"


# ============================= края строки и мусор вместо перевода =============================

@pytest.mark.parametrize("source,translation,expected", [
    ("''Let's do it.''", "• Сделаем это", "''Сделаем это''"),                  # кавычки реплики, чужой маркер
    ("''Damn, nearly had the thing...''", "''Черт, чуть не попал...", "''Черт, чуть не попал...''"),
    ("{i}Sybil holds her silence.{/i}", "{i}• (Наблюдение) ''Сибиль хранит молчание.{/i}",
     "{i}Сибиль хранит молчание.{/i}"),                                      # приписки соседней строки
    ("{i}• (Keen Eye) ''Pepsi??? I'm a Coke guy.''{/i}", "{i}• (Зоркий глаз) Пепси??? Я за колу.{/i}",
     "{i}• (Зоркий глаз) ''Пепси??? Я за колу.''{/i}"),
    ("Hello there!", '"Привет!"', "Привет!"),                                 # модель обернула в кавычки
    ('The "Deep" one', "«Глубокий» один", "«Глубокий» один"),                # кавычки внутри — не трогать
    (" Save \n", "Сохранить", " Сохранить \n"),
])
def test_edges_follow_the_original(source, translation, expected):
    from russificator.translation import edges
    assert edges.fix(source, translation) == expected


@pytest.mark.parametrize("source,translation,speaker", [
    ("''Are you going to be okay after what happened with—''", "1", None),            # номер из пакета
    ("''Those birds is like family to me. I raised them from eggs.''", "Duke", "Duke"),
    ("''There's a time and a place, son, and this ain't either of them.''",
     '{"9": "Есть время и место", "type": "dialogue", "speak', None),                   # кусок JSON
    ("Some places have a pull on people, don't they? Sometimes you think you have a choice.",
     "Места тянут.", None),                                                              # пересказ
    # машинный перевод зациклился на протяжном звуке (Date Everything, Undertale 2, Parasitic Evil…)
    ("Ohhhh, the dishes go in that way! Nailed it.", "О" * 60, None),
    ("\\n<???>HelloOOOOOOOOOOOOOOO...", "\\n<???>Hello" + "O" * 48, None),
])
def test_garbage_translations_are_rejected(source, translation, speaker):
    from russificator.translation import edges
    fixed, why = edges.check(source, translation, speaker)
    assert fixed is None and why


def test_drawn_out_sounds_are_kept():
    """Протяжный звук оригинала («Noooooo!», «AAAAAAAAAAAAAHHHHH») переводится таким же — это не зацикливание."""
    from russificator.translation import edges
    assert edges.check("Noooooooooooo!", "Нееееееееееет!")[1] is None
    assert edges.check("Aaaaaaaaaah!", "Аааааааааах!")[1] is None
    assert edges.check("''OooOooOooooOOoo! I'm a ghost!''", "''Ооооооооооо! Я призрак!''")[1] is None


def test_json_reply_with_one_russian_string_is_salvaged():
    from russificator.translation import edges
    fixed, why = edges.check("Hello there, friend!", '{"1": "Привет, друг!"}')
    assert fixed == "Привет, друг!" and why is None


def test_identifiers_and_brands_are_markup():
    """Код, плагины и бренды внутри текста («HIME_PreTitleEvents», «MikuMikuDance», «YouTube») —
    неприкосновенная разметка: машинный перевод портил их («heme_PreTitleСобытия»). Крик капсом —
    обычный текст, строка из одних идентификаторов — не текст."""
    masked, found, _ = markup.mask("HimeWorks --- HIME_SyncSaveData, watch my YouTube! STOP!")
    assert found == ["HimeWorks", "HIME_SyncSaveData", "YouTube"] and "STOP" in masked
    assert not markup.has_words("SRD_GameUpgrade , SRD_HUDMaker")
    assert markup.same_markup("Use $MUSH_Menu_p1 now", "Используй $MUSH_Menu_p1 сейчас")
    assert not markup.same_markup("Use $MUSH_Menu_p1 now", "Используй $mush_Меню_p1 сейчас")


def test_live_local_model_fits_free_vram(monkeypatch):
    """llama.cpp кладёт на видеокарту столько слоёв, сколько влезает в СВОБОДНУЮ память: в живом
    переводе игра её уже заняла, и «лучшая» модель почти вся считалась процессором. Живой перевод
    берёт самую крупную установленную модель, которая помещается; обычная русификация — нет."""
    from russificator.translation import local_llm
    monkeypatch.setattr(local_llm, "gpu_devices",
                        lambda: [{"id": "Vulkan0", "name": "RTX", "vram_gb": 16.0, "free_gb": 5.0}])
    monkeypatch.setattr(local_llm, "model_installed", lambda p: True)
    live = local_llm.LocalTranslator("gemma4-12b", fit_vram=True)
    msgs = []
    live._fit_to_vram(lambda m, f=None: msgs.append(m))
    assert live.preset.id == "gemma4-e4b" and live.cache_id == "llm:gemma4-e4b" and msgs
    files = local_llm.LocalTranslator("gemma4-12b")
    files._fit_to_vram(lambda m, f=None: None)
    assert files.preset.id == "gemma4-12b"                 # выбор пользователя, только предупреждение
    monkeypatch.setattr(local_llm, "gpu_devices",
                        lambda: [{"id": "Vulkan0", "name": "RTX", "vram_gb": 16.0, "free_gb": 12.0}])
    roomy = local_llm.LocalTranslator("gemma4-12b", fit_vram=True)
    roomy._fit_to_vram(lambda m, f=None: None)
    assert roomy.preset.id == "gemma4-12b"


def test_local_model_falls_back_when_the_engine_crashes(monkeypatch, tmp_path):
    """RTX 5070, живой перевод: «Нейросеть не запустилась: … srv llama_server: initializing» — llama.cpp
    падал при подключении к видеокарте (оверлеи, драйвер). Теперь: ещё раз без встраиваемых слоёв
    Vulkan, затем на процессоре копией без модуля видеокарты; удачный вариант запоминается."""
    from russificator.translation import local_llm
    monkeypatch.setattr(local_llm, "_START_MODE", "")
    tried = []

    def fake_start(self, status=None, cancel=None, timeout=600):
        mode = ("cpu" if "cpu" in str(self.exe) else
                "gpu-no-layers" if self.env.get("VK_LOADER_LAYERS_DISABLE") else "gpu")
        tried.append((mode, self.use_gpu))
        if mode != "cpu":
            raise local_llm.ServerCrashed("Нейросеть не запустилась", 0xC0000005)
        self.port = 1

    monkeypatch.setattr(local_llm.LlamaServer, "start", fake_start)
    monkeypatch.setattr(local_llm, "cpu_runtime_exe", lambda: tmp_path / "llama.cpp-cpu" / "llama-server.exe")
    tr = local_llm.LocalTranslator("gemma4-e2b")
    msgs = []
    server = tr._start_server(tmp_path / "llama.cpp" / "llama-server.exe", tmp_path / "m.gguf",
                              lambda m, f=None: msgs.append(m), None)
    assert [m for m, _ in tried] == ["gpu", "gpu-no-layers", "cpu"] and tried[-1][1] is False
    assert "llama.cpp-cpu" in str(server.exe) and local_llm._START_MODE == "cpu"
    assert any("процессоре" in m for m in msgs)
    tried.clear()                                             # следующий запуск — сразу удачным способом
    tr._start_server(tmp_path / "llama.cpp" / "llama-server.exe", tmp_path / "m.gguf", lambda m, f=None: None, None)
    assert [m for m, _ in tried] == ["cpu"]

    monkeypatch.setattr(local_llm, "_START_MODE", "")
    monkeypatch.setattr(local_llm.LlamaServer, "start",
                        lambda self, *a, **k: (_ for _ in ()).throw(local_llm.ServerCrashed("упал", 0xC0000135)))
    with pytest.raises(local_llm.TranslatorError) as e:
        tr._start_server(tmp_path / "x.exe", tmp_path / "m.gguf", lambda m, f=None: None, None)
    assert "машинный перевод" in str(e.value) and "llama-server.log" in str(e.value)


def test_engine_env_drops_overlay_layers(monkeypatch):
    from russificator.translation import local_llm
    monkeypatch.setenv("ENABLE_VK_LAYER_VALVE_steam_overlay_1", "1")
    monkeypatch.setenv("VK_INSTANCE_LAYERS", "VK_LAYER_x")
    env = local_llm.runtime_env()
    assert "ENABLE_VK_LAYER_VALVE_steam_overlay_1" not in env and "VK_INSTANCE_LAYERS" not in env
    assert env["DISABLE_VK_LAYER_VALVE_steam_overlay_1"] == "1" and "VK_LOADER_LAYERS_DISABLE" not in env
    assert local_llm.runtime_env(no_layers=True)["VK_LOADER_LAYERS_DISABLE"] == "~implicit~"
    assert "Visual C++" in local_llm.exit_reason(0xC0000135) and "0xC0000005" in local_llm.exit_reason(-1073741819)


def test_crashed_gpu_probe_is_not_called_missing_gpu(monkeypatch, tmp_path):
    """«Видеокарта не найдена» при RTX 5070: опрос видеокарт падал, и пустой список выдавался за
    отсутствие видеокарты. Теперь видна причина, а опрос повторяется без встраиваемых слоёв."""
    import subprocess
    from types import SimpleNamespace
    from russificator.translation import local_llm
    exe = tmp_path / "llama-server.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(local_llm, "server_exe", lambda: exe)
    calls = []

    def run(args, **kw):
        calls.append(kw["env"].get("VK_LOADER_LAYERS_DISABLE"))
        if len(calls) == 1:
            return SimpleNamespace(returncode=0xC0000005, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stderr="",
                               stdout="Available devices:\n  Vulkan0: NVIDIA GeForce RTX 5070 (12227 MiB, 11000 MiB free)\n")

    monkeypatch.setattr(subprocess, "run", run)
    devs = local_llm.gpu_devices()
    assert calls == [None, "~implicit~"] and devs[0]["name"] == "NVIDIA GeForce RTX 5070"
    assert local_llm.gpu_probe_error() == ""
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: SimpleNamespace(returncode=0xC0000005, stdout="", stderr=""))
    assert local_llm.gpu_devices() == [] and "0xC0000005" in local_llm.gpu_probe_error()


def test_ngui_color_tags_are_kept_by_translation():
    """Цветовые теги NGUI ([1b130a]…[2a780d]Blacksmith[-]) — разметка: переводчик их не трогает."""
    s = "[1b130a]My opinion differs. Look for a suitable [2a780d]Blacksmith[-]. [b]Now[/b]"
    assert [m.group(0) for m in markup.MARKUP_RE.finditer(s)] == ["[1b130a]", "[2a780d]", "[-]", "[b]", "[/b]"]
    assert markup.same_markup(s, "[1b130a]Я думаю иначе. Найдите [2a780d]Кузнеца[-]. [b]Сейчас[/b]")


# ---------- клавиши, имена, мусор живого перевода (отзыв 2026-10-27) ----------

def test_key_names_and_control_hints():
    """«SPACE» → «ПРОБЕЛ», а не «КОСМОС»; Esc/Shift/Ctrl — латиницей, как на клавиатуре; подсказка из
    колонок переводится по колонкам, клавиша в колонке остаётся."""
    from russificator.translation import keys
    assert keys.plan("SPACE") == [(False, "ПРОБЕЛ")] and keys.plan("Space") == [(False, "Пробел")]
    for k in ("ESC", "SHIFT", "LEFTCTRL", "Left Ctrl", "F5", "TAB", "ENTER"):
        assert keys.plan(k) == [(False, k)], k
    assert keys.plan("Enter") is None and keys.plan("Escape") is None      # с заглавной — может быть командой
    hint = keys.plan("TAB Cancel    SPACE Confirm")
    assert keys.to_translate(hint) == ["Cancel", "Confirm"]
    assert keys.assemble(hint, {"Cancel": "Отмена", "Confirm": "Подтвердить"}) == "TAB Отмена    ПРОБЕЛ Подтвердить"
    assert keys.plan("Press SPACE to jump") is None and keys.plan("Space Station Omega") is None
    for text in ("END OF CHAPTER", "SPACE STATION", "DELETE SAVE?", "HOME SWEET HOME"):
        assert keys.plan(text) is None, text
    assert keys.to_translate(keys.plan("ESC to exit")) == ["to exit"]
    for combo in ("Ctrl + G", "Alt+F4", "Ctrl +", "Ctrl + Left Alt", "Shift + Tab"):
        assert keys.plan(combo) == [(False, combo)], combo
    assert keys.plan("Rock + Roll") is None and keys.plan("A + B") is None


def test_service_translates_keys_without_translator(tmp_path):
    from russificator.core.universal import EntryStatus
    tr = FakeTranslator(lambda e: {"Cancel": "Отмена", "Confirm": "Подтвердить"}.get(e.source, "Перевод"))
    p = _project(tmp_path, "SPACE", "ESC", "TAB Cancel    SPACE Confirm")
    TranslationService(tr).run(p)
    got = {e.source: e.translation for e in p.entries}
    assert got["SPACE"] == "ПРОБЕЛ" and got["ESC"] == "ESC"
    assert got["TAB Cancel    SPACE Confirm"] == "TAB Отмена    ПРОБЕЛ Подтвердить"
    sent = [s for call in tr.calls for s in call]
    assert "SPACE" not in sent and "ESC" not in sent
    assert all(e.status == EntryStatus.APPROVED for e in p.entries)


def test_names_dialogue_words_and_slash_labels():
    from russificator.translation import filters
    assert not filters.is_transliteration("Tom", "Том") and not filters.is_transliteration("Sam", "Сэм")
    assert filters.is_transliteration("DAP", "ДАП") and filters.is_transliteration("st", "ст")
    assert filters.spelled_in_cyrillic("dang", "дэнг") and not filters.spelled_in_cyrillic("dang", "черт")
    assert filters.looks_translatable("Y-You…!", strict=True) and filters.looks_translatable('"Wait…!"', strict=True)
    assert filters.looks_translatable("Save/Load") and not filters.looks_translatable("Assets/Prefabs")
    assert filters.looks_spoken("sure") and filters.looks_spoken("hey sam") and not filters.looks_spoken("ui_btn_ok")
    for tech in ("1920 x 1080 @ 50Hz", "x 1080 @ 50Hz", "144Hz", "60 FPS", "4K"):
        assert not filters.looks_translatable(tech), tech
    assert filters.looks_translatable("Level 5") and filters.looks_translatable("60 seconds left")


def test_edges_reject_mixed_script_and_fix_ukrainian_letters():
    from russificator.translation import edges
    assert edges.check("TINFOILHAT", "ТINFOILHAT")[0] is None
    assert edges.check("WHAT? No way!", "ЧТO? Не может быть!") == ("ЧТО? Не может быть!", None)
    assert edges.check("DAVID MOST", "ДЕЙВІД МОСТ") == ("ДЕЙВИД МОСТ", None)
    assert edges.check("Use the iPhone app", "Используй приложение для iPhone") == ("Используй приложение для iPhone", None)


def test_slash_n_line_breaks_are_markup():
    """«/n» — перенос строки у части игр (Mad Island). «nYou» считался названием из кода, а «/nЕсли» в
    переводе — словом из двух алфавитов: реплики уходили на повтор и пропадали. «com/news», «and/nor»
    и склейка «буква/n+строчная» переносом не считаются — одинаково в оригинале и в переводе."""
    from russificator.translation import edges
    assert markup.tokens("My bad.../nI'm ready now...") == ["/n"]
    assert markup.tokens("this island/nI've wanted to come") == ["/n"]
    assert markup.tokens("Agh♥/nI'll never give in!") == ["/n"]
    assert markup.tokens("for now.../nlet's stay") == ["/n"]
    assert markup.tokens("see x.com/news and/nor") == [] and markup.tokens("so empty/nit was") == []
    assert markup.tokens("Type /name to rename") == [] and markup.tokens("/new game") == []
    assert markup.tokens("MikuMikuDance") == ["MikuMikuDance"]                      # названия — как были
    assert markup.same_markup("Wait, what??/nSanta’s been looking for me?!", "Что??/nСанта меня искал?!")
    assert edges.check("真的……能改变吗？/n那样的话", "Правда?/nЕсли так") == ("Правда?/nЕсли так", None)
    assert edges.check("so empty/nit was easy", "так пусто/nчто было легко")[1] is None


def test_machine_retry_helpers():
    from russificator.translation import machine
    assert machine._repunct("Who cares lemme go") == "Who cares lemme go."
    assert machine._repunct("Who cares?") == "Who cares"
    assert machine._unrepunct("Who cares?", "Да какая разница.") == "Да какая разница?"
    assert machine._unrepunct("Who cares lemme go", "Кому какое дело.") == "Кому какое дело"
    assert machine._leftover_common("Who cares lemme go", "Кто cares, давай") == 1
    assert machine._leftover_common("Ask Tom", "Спроси Tom") == 0


def test_key_translations_from_old_versions_are_redone_only_when_wrong():
    from russificator.translation import keys
    assert keys.stale("SPACE", "КОСМОС") and not keys.stale("SPACE", "ПРОБЕЛ")
    assert keys.stale("TAB Cancel    SPACE Confirm", "Подтвердить отмену вкладок")
    assert not keys.stale("TAB Cancel    SPACE Confirm", "TAB Отмена    ПРОБЕЛ Подтвердить")
    assert not keys.stale("Name     Price", "Название     Цена")       # колонки без клавиш — как были
    assert not keys.stale("Hello there", "Привет")


def test_fullwidth_punctuation_and_dictionary_compounds_are_text():
    """«WorkBench：Cultivate» (китайская раскладка) — текст, а не идентификатор; обычное слово с заглавной
    в середине («WorkBench», «FireBall») переводится, бренды и имена из кода («YouTube») остаются."""
    assert looks_translatable("WorkBench：Cultivate", strict=True)
    assert not looks_translatable("UnchartedRealm") and not looks_translatable("CardMC_Hero")
    assert markup.tokens("Open the WorkBench on YouTube <b>now</b>") == ["YouTube", "<b>", "</b>"]
    assert markup.same_markup("Recover WorkBench", "Восстановить верстак")
    # теги TMP с «=» и «;» в конце пункта описания — не key=value и не код
    assert looks_translatable("<line-indent=20%>The floor here... why does it look like a gameboard?", strict=True)
    assert looks_translatable("Lifespan +20 years after cultivation;", strict=True)
    assert not looks_translatable("return x;", strict=True) and not looks_translatable("speed=10", strict=True)


def test_machine_input_normalized_and_title_labels():
    from russificator.translation import machine
    assert machine._for_model("WorkBench：Cultivate") == "Workbench: Cultivate"
    assert machine._for_model("Watch YouTube") == "Watch YouTube"
    assert machine._title_label("Main Dish") and machine._title_label("Auto Stack Radius")
    assert not machine._title_label("Main dish") and not machine._title_label("Go home.")
    assert machine._inner_capitals("Главная Блюда") == 1 and machine._inner_capitals("Главное блюдо") == 0


def test_stacked_button_label_translated_whole():
    """«LEVEL↵SELECT» по строкам — «УРОВЕНЬ↵ВЫБРАТЬ»; переводится вся подпись и раскладывается обратно."""
    from russificator.translation.glossary import ui_phrase
    assert ui_phrase("LEVEL\nSELECT") == "ВЫБОР\nУРОВНЯ"
    assert ui_phrase("Done!") == "Готово!" and ui_phrase("Quit?") is None
    assert ui_phrase("Attack\nDefend") is None


def test_machine_rules_v5_redo_old_translations():
    """Переводы прошлых версий, которые нынешние правила сделали бы иначе, переводятся заново."""
    from russificator.translation import machine
    assert machine._redo_v5("REPLAY", "ВОСПРОИЗВЕСТИ") and not machine._redo_v5("REPLAY", "ЗАНОВО")
    assert machine._redo_v5("Main Dish", "Главная Блюда") and not machine._redo_v5("Main Dish", "Основное блюдо")
    assert machine._redo_v5("WorkBench：Cultivate", "WorkBench:Культивировать")
    assert not machine._redo_v5("Hello there", "Привет")


def test_turn_based_genre_turn_is_a_move():
    """Пошаговая игра: «End Turn» — «Конец хода», а не «Конец поворота»; повороты дороги не трогаются."""
    from russificator.translation import terms
    assert terms.genres(["End Turn", "Each turn you draw cards.", "Hello"] * 3) == ["turns"]
    assert terms.genres(["Turn left at the old tree.", "Hello"] * 20) == []
    rules = terms.genre_rules()["turns"]["stems"]
    assert terms.stem_fix("End Turn", "Конец поворота", rules) == "Конец хода"
    assert terms.stem_fix("END TURN", "КОНЕЦ ПОВОРОТА", rules) == "КОНЕЦ ХОДА"
    assert terms.stem_fix("Increase the number of turns by 1", "Увеличить количество оборотов на 1", rules) \
        == "Увеличить количество ходов на 1"
    assert terms.stem_fix("Turn left at the tree", "Поверните налево, там поворот", rules) \
        == "Поверните налево, там поворот"
    assert terms.stem_fix("A turn-based game", "Поворотная игра", rules) == "Поворотная игра"


def test_game_terms_genre_and_leftovers(tmp_path):
    """Словарь терминов игры: карточная игра — deck это колода (падеж сохраняется), термин, оставшийся в
    переводе по-английски, заменяется переводом термина, но не посреди английской фразы и не в разметке."""
    from russificator.translation import terms
    from russificator.translation.glossary import apply_glossary
    src = [f"Draw a card number {i}." for i in range(20)]
    assert terms.genres(src) == ["cards"] and terms.genres(["Hello"] * 50) == []
    rules = terms.genre_rules()["cards"]["stems"]
    assert terms.stem_fix("Battle Deck", "Боевая палуба", rules) == "Боевая колода"
    assert terms.stem_fix("Disable battle deck sorting", "Отключить сортировку боевой палубы", rules) \
        == "Отключить сортировку боевой колоды"
    assert terms.stem_fix("The ship deck is wet", "Палуба корабля мокрая", rules) == "Палуба корабля мокрая"
    found = terms.collect(["This is a <color=#f3b123>Workbench</color>, which represents <b>30%</b>.",
                           "Open the WorkBench.", "{color=#fff}Mana Potion{/color} restores mana"])
    assert set(found) == {"Workbench", "WorkBench", "Mana Potion"}
    tr = "Это <color=#f3b123>workbench</color>, который представляет"
    assert apply_glossary(tr, {"Workbench": "Верстак"}) == "Это <color=#f3b123>верстак</color>, который представляет"
    assert apply_glossary("Но бонус от Proficiency in Poison Arts", {"Poison": "Яд"}) == \
        "Но бонус от Proficiency in Poison Arts"
    assert apply_glossary("<line-indent=8%>Line", {"Line": "Строка"}) == "<line-indent=8%>Строка"
    p = TranslationProject(tmp_path / "game", "unity", tmp_path / "work")
    p.entries = [Entry(id=str(i), source=s, target_key=str(i)) for i, s in
                 enumerate(src + ["This is a <color=#f3b123>Workbench</color>.", "Skill Deck"])]
    for e, t in zip(p.entries[-2:], ["Это <color=#f3b123>workbench</color>.", "Навык палубы"]):
        e.translation, e.status = t, EntryStatus.APPROVED
    assert terms.polish(p, {"Workbench": "Верстак"}) == 2
    assert [e.translation for e in p.entries[-2:]] == ["Это <color=#f3b123>верстак</color>.", "Навык колоды"]


def test_game_terms_translated_once_with_translator():
    from russificator.translation import terms

    class Fake:
        def translate(self, entries, glossary):
            return {e.id: {"Workbench": "Верстак", "Mana Potion": "Mana зелье"}.get(e.source, "") for e in entries}
    entries = [Entry(id=str(i), source=s, target_key=str(i)) for i, s in
               enumerate(["Use the <b>Workbench</b>.", "A <b>Mana Potion</b>.", "Go <b>Home</b>."])]
    got = terms.build(entries, Fake(), {"Home": "Дом"})
    assert got == {"Workbench": "Верстак"}            # «Mana зелье» — с английским словом, «Home» уже в глоссарии


def test_translation_report_counts_and_suspicious(tmp_path, monkeypatch):
    """Отчёт о переводе: строки по источникам, не переведённое, подозрительные переводы (английские слова,
    пословный Заглавный Регистр — но не имена), без личных путей."""
    from russificator import stand
    from russificator.core import pipeline
    game = tmp_path / "Game"
    game.mkdir()
    work = tmp_path / "work"
    monkeypatch.setattr(pipeline, "project_dir", lambda g: work if g == game else tmp_path / "none")
    p = TranslationProject(game, "renpy", work)
    rows = [("Main Dish", "Главная Блюда", "script.rpy"), ("Su Lianyan", "Су Лянян", "script.rpy"),
            ("Open the gate", "Открой gate", "options.rpy"), ("Hello", None, "script.rpy")]
    for i, (s, t, sc) in enumerate(rows):
        e = Entry(id=str(i), source=s, target_key=str(i), scene=sc)
        e.translation, e.status = (t, EntryStatus.APPROVED) if t else (None, EntryStatus.FAILED)
        p.entries.append(e)
    p.meta["game_title"] = "Game"
    p.save()
    text = stand.build(game)
    assert "всего 4, переведено 3, не переведено 1" in text and "script.rpy: 3" in text
    assert "`Main Dish` → `Главная Блюда`" in text and "`Su Lianyan`" not in text
    assert "`Open the gate` → `Открой gate`" in text and "`Hello`" in text
    assert stand.build(tmp_path / "nothing") is None


def test_machine_keeps_platform_names_inside_phrases():
    """«Join our Discord!!!» → «Присоединяйтесь к нашему раздору!!!» (Flowers and Deities): название площадки
    внутри фразы прячется от модели как разметка; такие старые переводы переделываются (правила 6)."""
    from russificator.translation import machine
    originals = []
    assert machine._mask_brands("Join our Discord!!!", originals, "@") == "Join our @0!!!" and originals == ["Discord"]
    assert machine._mask_brands("Steam rises.", [], "@") == "Steam rises."          # в начале строки — «пар»
    assert machine._brand_lost("Join our Discord!!!", "Присоединяйтесь к нашему раздору!!!")
    m = machine.MachineTranslator()
    assert m.redo("Join our Discord!!!", "Присоединяйтесь к нашему раздору!!!", 5)
    assert not m.redo("Join our Discord!!!", "Присоединяйтесь к нашему Discord!!!", 5)
    assert m.memory_ns("Join our Discord!!!").endswith(":brand")


# ============================= Hy-MT2 =============================

class _FakeLlama(BaseHTTPRequestHandler):
    """llama-server с Hy-MT2: ответ по подсказке (последний абзац — текст строки)."""
    answers: dict = {}
    prompts: list = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][-1]["content"]
        assert len(body["messages"]) == 1 and body["messages"][0]["role"] == "user"   # без системной подсказки
        _FakeLlama.prompts.append((prompt, body.get("temperature")))
        text = prompt.rsplit("\n\n", 1)[-1]
        out = _FakeLlama.answers.get(text, "ПЕРЕВОД " + text)
        if callable(out):
            out = out(prompt, body)
        raw = json.dumps({"choices": [{"message": {"content": out}, "finish_reason": "stop"}]},
                         ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_hymt():
    from russificator.translation import hymt
    _FakeLlama.answers, _FakeLlama.prompts = {}, []
    srv = HTTPServer(("127.0.0.1", 0), _FakeLlama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tr = hymt.HyMTTranslator()
    tr._url = f"http://127.0.0.1:{srv.server_port}/v1/chat/completions"
    yield tr
    srv.shutdown()


def test_hymt_markup_ui_caps_and_terms(fake_hymt):
    """Hy-MT2: подписи интерфейса — из словаря («Продолжайте» вместо «Продолжить»), разметка — маркерами через
    пробел (иначе слово в теге остаётся английским), КАПС — обычным регистром и обратно, термины игры —
    родной подсказкой «X translates to Y»."""
    tr = fake_hymt
    A = _FakeLlama.answers
    assert tr.translate([Entry(id="a", source="Continue")], {}) == {"a": "Продолжить"}
    assert not _FakeLlama.prompts                              # модель не спрашивали
    A["Your @0 Attack @1 hits apply @2 Chilled @3 ."] = "Ваши @0 атаки @1 накладывают @2 холод @3 ."
    src = "Your <color=#797ca0>Attack</color> hits apply <color=#a4d1ff>Chilled</color>."
    assert tr.translate([Entry(id="b", source=src)], {}) == {
        "b": "Ваши <color=#797ca0>атаки</color> накладывают <color=#a4d1ff>холод</color>."}
    A["We're not safe!"] = "Мы не в безопасности!"
    assert tr.translate([Entry(id="c", source="WE'RE NOT SAFE!")], {}) == {"c": "МЫ НЕ В БЕЗОПАСНОСТИ!"}
    A["Elena went to the Whispering Woods."] = "Елена пошла в Шепчущий лес."
    tr.translate([Entry(id="d", source="Elena went to the Whispering Woods.")],
                 {"Whispering Woods": "Шепчущий лес", "Elena": "Елена", "Sword": "Меч"})
    prompt = _FakeLlama.prompts[-1][0]
    assert prompt.startswith("Reference the following translations:\n")
    assert "Whispering Woods translates to Шепчущий лес\n" in prompt and "Sword" not in prompt


def test_hymt_rejects_echo_loops_and_lost_markers(fake_hymt):
    """Пересказ подсказки («Необходимо сохранить … разделителей») и зацикленный ответ — не перевод: повтор с
    низкой температурой, потом строка не переводится (её возьмёт сервис/запасной). Потерянный маркер —
    повтор с разметкой как есть."""
    tr = fake_hymt
    A = _FakeLlama.answers
    A["Hello there."] = lambda p, b: ("Необходимо сохранить точное количество разделителей в переводе. Привет."
                                      if b.get("temperature") != 0.2 else "Привет.")
    assert tr.translate([Entry(id="a", source="Hello there.")], {}) == {"a": "Привет."}
    A["Go go go."] = "Вперёд " * 60
    assert tr.translate([Entry(id="b", source="Go go go.")], {}) == {}
    A["Press @0 to jump."] = "Нажмите, чтобы прыгнуть."                       # маркер потерян
    A["Press {0} to jump."] = "Нажмите {0}, чтобы прыгнуть."
    assert tr.translate([Entry(id="c", source="Press {0} to jump.")], {}) == {"c": "Нажмите {0}, чтобы прыгнуть."}


def test_machine_engine_choice_and_language(monkeypatch):
    """Без выбора: скачанный переводчик (у кого был OPUS-MT — он же, без загрузки гигабайта), на новом ПК —
    Hy-MT2; игра не на английском — всегда Hy-MT2 (OPUS-MT только с английского)."""
    from russificator.translation import HYMT, OPUS, hymt, machine, machine_engine
    monkeypatch.setattr(hymt, "installed", lambda: False)
    monkeypatch.setattr(machine, "is_installed", lambda: True)
    assert machine_engine({}) == OPUS and machine_engine({"machine_model": HYMT}) == HYMT
    assert machine_engine({"machine_model": OPUS}, "ja") == HYMT
    monkeypatch.setattr(machine, "is_installed", lambda: False)
    assert machine_engine({}) == HYMT
    monkeypatch.setattr(hymt, "installed", lambda: True)
    monkeypatch.setattr(machine, "is_installed", lambda: True)
    assert machine_engine({}) == HYMT and machine_engine({"machine_model": OPUS}) == OPUS


def test_pipeline_switches_opus_to_hymt_for_other_languages():
    """Японская игра в машинном режиме: раньше — ошибка «только с английского», теперь переводит Hy-MT2."""
    from russificator.core.pipeline import Pipeline
    from russificator.translation import hymt, machine
    p = Pipeline(machine.MachineTranslator())
    p._translator_for_language("en")
    assert isinstance(p.translator, machine.MachineTranslator)
    p._translator_for_language("ja")
    assert isinstance(p.translator, hymt.HyMTTranslator)
