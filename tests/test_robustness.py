"""Классы сбоев, которые раньше обрывали русификацию: «думающая» модель молчит в JSON-режиме, извлечение
идёт заново после каждой остановки, папка без доступа роняет поиск игр."""

import json

from russificator import net
from russificator.translation import llm


def test_reasoning_model_silent_in_json_mode_retries_without_it(monkeypatch):
    calls = []

    def post_json(url, payload, headers=None, timeout=None):
        calls.append(payload)
        if "response_format" in payload:      # DeepSeek R1 в Ollama: подумала, ответа нет
            return {"choices": [{"message": {"content": "", "reasoning": "Let me think about it"},
                                 "finish_reason": "stop"}]}
        return {"choices": [{"message": {"content": '<think>ok</think>{"1": "Привет!"}'},
                             "finish_reason": "stop"}]}
    monkeypatch.setattr(net, "post_json", post_json)
    client = llm.ChatClient("http://localhost:11434/v1", model="deepseek-r1:14b", local=True)
    assert json.loads(client.chat("sys", "user")) == {"1": "Привет!"}
    assert len(calls) == 2 and client.json_mode is False and client.reasoning is True
    client.chat("sys", "user")                 # дальше — сразу без JSON-режима
    assert len(calls) == 3 and "response_format" not in calls[-1]


def test_answer_inside_reasoning_field_is_used():
    data = {"choices": [{"message": {"content": "", "reasoning_content": 'draft {"1": "Да"} final {"1": "Да!"}'},
                         "finish_reason": "stop"}]}
    assert llm._content(data) == ('{"1": "Да!"}', True)


def test_ollama_batches_fit_default_context():
    from russificator.translation.cloud import CloudTranslator
    t = CloudTranslator("ollama", "", base_url="http://localhost:11434/v1", model="gemma3:12b")
    assert t.max_batch_chars <= 1000 and t.max_batch_items <= 10


def test_unity_extraction_cache_round_trip(tmp_path):
    from russificator.core.universal import Entry
    from russificator.engines.unity import extract_cache
    from russificator.engines.unity.detect import UnityGame
    data = tmp_path / "Game_Data"
    data.mkdir()
    (data / "level0").write_bytes(b"x" * 10)
    game = UnityGame(root=tmp_path, data=data, exe=None, backend="mono", arch="x64", version="2021.3.1f1",
                     uses_tmp=False)
    key = extract_cache.fingerprint(game)
    work = tmp_path / "work"
    e = Entry(id="xua:1", source="Open the door", target_key="xua:1", notes={"ref": "code"})
    extract_cache.save(work, key, [e], ["warn"], {"ui": [{"path": "a"}], "text_files": ["level0"]})
    entries, warnings, col = extract_cache.load(work, key)
    assert entries[0].source == "Open the door" and entries[0].notes == {"ref": "code"}
    assert warnings == ["warn"] and col["text_files"] == ["level0"]
    (data / "level0").write_bytes(b"y" * 11)          # игра обновилась — кеш не подходит
    assert extract_cache.load(work, extract_cache.fingerprint(game)) is None


def test_quick_engine_survives_unreadable_folder(tmp_path, monkeypatch):
    from pathlib import Path
    from russificator import library
    real = Path.is_dir

    def is_dir(self):
        if self.name == "Locked":
            raise PermissionError(13, "Permission denied")
        return real(self)
    (tmp_path / "Locked").mkdir()
    monkeypatch.setattr(Path, "is_dir", is_dir)
    assert library.quick_engine(tmp_path) == ""
