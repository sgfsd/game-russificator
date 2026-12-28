"""Ускорение перевода: те же переводы, только быстрее (раскладка потоков, пачки разом, сохранение проекта)."""

from __future__ import annotations

import dataclasses
import time

from russificator.core.universal import Entry, EntryStatus, TextKind, TranslationProject
from russificator.translation import machine
from russificator.translation.base import Translator
from russificator.translation.service import TranslationService


def test_entry_to_dict_same_as_asdict():
    e = Entry(id="a", source="Hi {w}", kind=TextKind.UI, status=EntryStatus.APPROVED, translation="Привет",
              speaker="Tom", scene="s1", neighbors=["x", "y"], max_length=12, target_key="f|1",
              notes={"orig": "Hi", "pos": [1, 2], "nested": {"k": (1, "v")}, "n": None, "f": 1.5})
    d = dataclasses.asdict(e)
    d["kind"] = e.kind.value
    d["status"] = e.status.value
    got = e.to_dict()
    assert got == d and list(got) == list(d)
    assert got["notes"] is not e.notes and got["notes"]["pos"] is not e.notes["pos"]
    assert got["neighbors"] is not e.neighbors
    assert Entry.from_dict(got) == e
    # каждое поле датакласса сохраняется: новое поле Entry без правки to_dict уронит этот тест
    assert [f.name for f in dataclasses.fields(Entry)] == list(got)


def test_thread_layout_for_whole_game():
    assert machine.thread_layout(4, batch=True) == (4, 1)
    assert machine.thread_layout(1, batch=True) == (1, 1)
    assert machine.thread_layout(16, batch=True) == (8, 2)
    # живой перевод (строка за строкой) — как раньше
    assert machine.thread_layout(4) == (1, 4)
    assert machine.thread_layout(16) == (4, 4)


def test_for_batch_sets_parallel_and_reloads_model():
    tr = machine.MachineTranslator(threads=4)
    assert tr.parallel == 1 and not tr.batch
    tr._big = object()            # модель уже загружена для живого перевода
    tr.for_batch()
    assert tr.batch and tr.parallel == 4 and tr._big is None
    tr.for_batch()
    assert tr.parallel == 4


class _Shuffled(Translator):
    """Пачки готовы вразнобой, как у нескольких копий модели: поздняя пачка бывает готова раньше."""
    cache_id = "shuffled:1"
    title = "shuffled"
    max_batch_items = 2
    max_batch_chars = 1000

    def __init__(self, parallel: int):
        self.parallel = parallel

    def translate(self, entries, glossary):
        time.sleep(0.003 * (len(entries[0].source) % 5))
        return {e.id: "RU:" + e.source for e in entries if "broken" not in e.source}


def _project(tmp_path, name, sources):
    proj = TranslationProject(tmp_path / name, "test", tmp_path / (name + "-w"))
    for i, s in enumerate(sources):
        proj.add_entry(Entry(id=f"e{i}", source=s))
    return proj


def test_parallel_batches_give_same_result_as_one_by_one(tmp_path):
    sources = [f"Line number {i} {'broken ' if i % 7 == 0 else ''}{'x' * (i % 4)} here" for i in range(60)]
    results = []
    for par in (1, 4):
        proj = _project(tmp_path, f"g{par}", sources)
        stats = TranslationService(_Shuffled(par)).run(proj)
        results.append(([(e.status, e.translation) for e in proj.entries],
                        stats.translated, stats.failed, stats.failed_examples))
    assert results[0] == results[1]
    assert results[0][2] == 9          # «broken» не переводятся ни так, ни так


def test_service_saves_less_often_when_save_is_slow(tmp_path, monkeypatch):
    proj = _project(tmp_path, "g", [f"Sentence {i} {'y' * (i % 3)}" for i in range(40)])
    saves = []

    def slow_save():
        saves.append(time.monotonic())
        time.sleep(0.05)

    monkeypatch.setattr(proj, "save", slow_save)
    svc = TranslationService(_Shuffled(1))
    svc.SAVE_EVERY = 0.0              # без ограничения сохранялся бы после каждой из 20 пачек
    stats = svc.run(proj)
    assert stats.translated == 40
    assert 2 <= len(saves) <= 5


# ============================= нейросеть на ПК: два запроса разом =============================

def test_parse_fit_print():
    from russificator.translation.local_llm import parse_fit_print
    # настоящий вывод llama-fit-params b11147 (Gemma 4 E2B, два слота, без видеокарты)
    assert parse_fit_print("Host 2699 120 521 \n") == {"Host": 3340}
    assert parse_fit_print("Vulkan0 2100 300 250 \nHost 500 0 12 \n") == {"Vulkan0": 2650, "Host": 512}
    assert parse_fit_print("error: unknown argument --fit-print") is None
    assert parse_fit_print("") is None


def test_batch_slots_only_when_second_slot_fits(monkeypatch, tmp_path):
    from russificator.translation import local_llm as ll
    monkeypatch.setattr(ll, "_START_MODE", "")
    need = {"Vulkan0": 7000, "Host": 600}
    monkeypatch.setattr(ll, "estimate_memory_mb", lambda exe, model, gpu, slots, ctx=ll.SLOT_CTX: dict(need))
    free = {"gb": 12.0}
    monkeypatch.setattr(ll, "gpu_devices", lambda: [{"id": "Vulkan0", "name": "GPU", "vram_gb": 12.0,
                                                     "free_gb": free["gb"]}])
    exe, model = tmp_path / "llama-server", tmp_path / "m.gguf"
    assert ll.batch_slots(exe, model, True) == 2
    free["gb"] = 7.5                      # 7000 + запас 1024 МиБ не помещается — часть модели ушла бы на ЦП
    assert ll.batch_slots(exe, model, True) == 1
    monkeypatch.setattr(ll, "estimate_memory_mb", lambda *a, **k: None)     # старый llama.cpp без оценки
    assert ll.batch_slots(exe, model, True) == 1
    # без видеокарты — по ОЗУ
    monkeypatch.setattr(ll, "estimate_memory_mb", lambda *a, **k: {"Host": 3340})
    monkeypatch.setattr(ll, "total_ram_gb", lambda: 16.0)
    assert ll.batch_slots(exe, model, False) == 2
    monkeypatch.setattr(ll, "total_ram_gb", lambda: 6.0)
    assert ll.batch_slots(exe, model, False) == 1


def test_local_translator_two_slots_only_for_whole_game(monkeypatch, tmp_path):
    from russificator.translation import local_llm as ll
    started = []

    def fake_start_server(exe, model, use_gpu, threads, status, cancel, parallel=1, ctx=8192, **kw):
        started.append((parallel, ctx))
        return ll.LlamaServer(exe, model, use_gpu=use_gpu, ctx=ctx, parallel=parallel)

    monkeypatch.setattr(ll, "start_server", fake_start_server)
    monkeypatch.setattr(ll, "batch_slots", lambda exe, model, use_gpu: 2)
    noop = lambda m, f=None: None  # noqa: E731
    live = ll.LocalTranslator("gemma4-e2b")
    live._start_server(tmp_path / "llama-server", tmp_path / "m.gguf", noop, None)
    assert started[-1] == (1, 8192) and live.parallel == 1          # живой перевод — как раньше
    game = ll.LocalTranslator("gemma4-e2b")
    game.for_batch()
    game._start_server(tmp_path / "llama-server", tmp_path / "m.gguf", noop, None)
    assert started[-1] == (2, 16384) and game.parallel == 2         # у каждого слота те же 8192 токена
    monkeypatch.setattr(ll, "batch_slots", lambda exe, model, use_gpu: 1)
    tight = ll.LocalTranslator("gemma4-12b")
    tight.for_batch()
    tight._start_server(tmp_path / "llama-server", tmp_path / "m.gguf", noop, None)
    assert started[-1] == (1, 8192) and tight.parallel == 1


# ============================= шрифты: сетка пиксельного шрифта =============================

def _mask_grid_by_step(boxes, cap):
    """mask_grid до 2026-12-17: шаг сетки за шагом в цикле (эталон для сверки)."""
    import numpy as np
    data = []
    for ch in "HELTIFNZAMWKXYVkxzlmn":
        b = boxes.get(ch)
        if b is None or b.mask is None:
            continue
        a = b.mask.astype(np.int8)
        xs = np.nonzero(np.diff(np.pad(a, ((0, 0), (1, 1))), axis=1))[1].astype(float)
        ys = np.nonzero(np.diff(np.pad(a, ((1, 1), (0, 0))), axis=0))[0].astype(float)
        data.append((xs, ys))
    if len(data) < 6:
        return None
    best = None
    for g10 in range(20, int(cap * 10 / 4) + 1):
        g = g10 / 10.0
        tol = max(0.75, 0.08 * g)
        hits = total = 0
        for xs, ys in data:
            for v in (xs, ys):
                if not len(v):
                    continue
                off = float(np.median(np.mod(v, g)))
                e = np.abs(((v - off + g / 2) % g) - g / 2)
                hits += int((e <= tol).sum())
                total += len(v)
        if total and hits >= 0.95 * total:
            best = g
    if best is None or not 4 <= cap / best <= 24:
        return None
    return best


def test_mask_grid_same_as_step_by_step():
    import numpy as np
    from russificator.fonts import cyrillic as cy

    class Box:
        def __init__(self, mask):
            self.mask = mask

    rng = np.random.default_rng(7)
    found = 0
    for trial in range(40):
        cap = float(rng.integers(12, 90))
        pix = int(rng.integers(1, 8))
        boxes = {}
        for ch in "HELTIFNZAMWKXYVkxzlmn":
            if rng.random() < 0.1:
                continue
            h, w = int(rng.integers(3, 10)), int(rng.integers(3, 10))
            if trial % 2:      # пиксельный шрифт: буквы из квадратов pix×pix
                m = np.kron(rng.random((h, w)) < 0.5, np.ones((pix, pix), dtype=bool))
            else:
                m = rng.random((h * pix, w * pix)) < 0.5
            boxes[ch] = Box(m)
        want = _mask_grid_by_step(boxes, cap)
        assert cy.mask_grid(boxes, cap) == want, (trial, cap)
        found += want is not None
    assert found >= 5          # сверка не только на «сетки нет»
