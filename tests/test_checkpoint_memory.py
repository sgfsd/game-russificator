"""Saving in the middle of a real batch must not duplicate the whole project."""
import json
import tracemalloc

import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, TranslationProject
from russificator.translation import machine
from russificator.translation.base import TranslatorError
from russificator.translation.service import TranslationService
from tests.test_pipeline import FakeTranslator, game, _options


def test_large_checkpoint_memory_and_legacy_compatibility(tmp_path):
    p = TranslationProject(tmp_path, "rpgmaker", tmp_path / "project")
    p.meta["sample"] = ["台詞", "♫", "\n", "🙂", 'quote:"']
    p.entries = [Entry(str(i), "Японский 日本語 " * 35, notes={"row": i, "text": "\r\n"})
                 for i in range(3072)]
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        start = tracemalloc.get_traced_memory()[0]
        p.save()
        peak = tracemalloc.get_traced_memory()[1] - start
    finally:
        tracemalloc.stop()
    assert peak < p.project_file.stat().st_size // 2
    plain = json.loads(p.project_file.read_text("utf8"))
    assert plain["entries"] == [e.to_dict() for e in p.entries]
    assert TranslationProject.load(p.work_dir).entries == p.entries
    p.project_file.write_text(json.dumps(plain, ensure_ascii=False, indent=1), "utf8")
    assert TranslationProject.load(p.work_dir).entries == p.entries


def test_failure_mid_save_preserves_complete_previous_checkpoint(tmp_path, monkeypatch):
    p = TranslationProject(tmp_path, "rpgmaker", tmp_path / "save")
    p.entries = [Entry(str(i), "First") for i in range(10)]
    p.save()
    old = p.project_file.read_bytes()
    raw = Entry.to_dict

    def fail(self):
        if self.id == "7":
            raise MemoryError
        return raw(self)
    monkeypatch.setattr(Entry, "to_dict", fail)
    with pytest.raises(MemoryError):
        p.save()
    assert p.project_file.read_bytes() == old
    assert not list(p.work_dir.glob("*.tmp"))


@pytest.mark.parametrize("failure", [MemoryError(), RuntimeError("mkl_malloc: failed to allocate memory")])
@pytest.mark.parametrize("big", [False, True])
def test_model_allocation_failure_does_not_recommend_deleting_downloads(monkeypatch, failure, big):
    def fail(*args):
        raise failure
    monkeypatch.setattr(machine, "big_installed", lambda: big)
    monkeypatch.setattr(machine, "argos_installed", lambda: not big)
    monkeypatch.setattr(machine, "_BigModel", fail)
    monkeypatch.setattr(machine, "_ct2_translator", fail)
    with pytest.raises(TranslatorError) as exc:
        machine.MachineTranslator()._load()
    assert "памят" in str(exc.value).lower() and "удал" not in str(exc.value).lower()


@pytest.mark.parametrize("stage", ["before", "during"])
def test_memory_failure_reports_untouched_game_and_pending_entries(game, tmp_path, monkeypatch, stage):
    def fail(*args):
        raise MemoryError
    path = game / "www/data/Map001.json"
    before = path.read_bytes()
    if stage == "before":
        monkeypatch.setattr(TranslationProject, "save", fail)
    else:
        monkeypatch.setattr(TranslationService, "run", fail)
    result = Pipeline(FakeTranslator(), _options(tmp_path)).run(game, tmp_path / "work")
    assert not result.success and not result.injected
    assert "памят" in " ".join(result.errors).lower()
    assert result.pending_lines == 40 and result.failed_lines == 0
    assert path.read_bytes() == before and not (game / "russificator_backup").exists()


def test_allocation_failure_retries_one_copy_once(tmp_path, monkeypatch):
    ctranslate2 = pytest.importorskip("ctranslate2")
    calls = []
    model = object()

    def make(path, **options):
        calls.append(options["inter_threads"])
        if len(calls) == 1:
            raise RuntimeError("mkl_malloc: failed to allocate memory")
        return model

    monkeypatch.setattr(ctranslate2, "Translator", make)
    assert machine._ct2_translator(tmp_path, 4, True) is model
    assert calls == [4, 1]


def test_invalid_model_is_not_retried_as_an_allocation_failure(tmp_path, monkeypatch):
    ctranslate2 = pytest.importorskip("ctranslate2")
    calls = []

    def fail(path, **options):
        calls.append(path)
        raise RuntimeError("missing model.bin")

    monkeypatch.setattr(ctranslate2, "Translator", fail)
    with pytest.raises(RuntimeError, match="model.bin"):
        machine._ct2_translator(tmp_path, 4, True)
    assert len(calls) == 1
