"""Model identity, project provenance and isolation of the preview memory."""
import pytest

from russificator import paths
from russificator.core.pipeline import Pipeline, PipelineOptions
from russificator.core.universal import Entry, EntryStatus, TranslationProject
from russificator.translation import machine
from russificator.translation.base import TranslatorError
from russificator.translation.hymt import HyMTTranslator
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from russificator.ui.app import Api, _translator_title
from tests.test_pipeline import FakeTranslator, game  # noqa: F401
from tests.test_typed_translation import Model, project


class Deferred(FakeTranslator):
    cache_id = "test:pending"

    def __init__(self, model):
        super().__init__()
        self.model = model

    def prepare(self, *args):
        if self.model is None:
            raise TranslatorError("Нет модели")
        self.cache_id = "test:" + self.model

    def translate(self, entries, glossary):
        self.calls += 1
        return {e.id: "Вариант " + self.model for e in entries}


@pytest.mark.parametrize("new,keep,expected", [("А", False, "А"), ("Б", False, "Б"), ("Б", True, "А")])
def test_loaded_identity_controls_merge(game, tmp_path, new, keep, expected):
    work = tmp_path / "project"
    options = PipelineOptions(use_memory=False)
    assert Pipeline(Deferred("А"), options).run(game, work).success
    old = TranslationProject.load(work)
    for entry, flag in zip(old.entries, ("edited", "official")):
        entry.notes[flag] = True
        entry.translation = "Сохранить"
    old.save()
    second = Deferred(new)
    options.reuse_translations = keep
    assert Pipeline(second, options).run(game, work).success
    saved = TranslationProject.load(work)
    assert [entry.translation for entry in saved.entries[:3]] == ["Сохранить"] * 2 + ["Вариант " + expected]
    assert bool(second.calls) == (expected == "Б")
    assert saved.meta["translator"] == "Deferred:test:" + new


@pytest.mark.parametrize("phase", ["prepare", "extract"])
def test_interrupted_preparation_does_not_replace_previous_project(game, tmp_path, monkeypatch, phase):
    work = tmp_path / "work"
    options = PipelineOptions(use_memory=False)
    assert Pipeline(Deferred("А"), options).run(game, work).success
    path = work / TranslationProject.PROJECT_FILE
    snapshot = path.read_bytes()
    if phase == "extract":
        from russificator.core.registry import detect_engine
        engine, _ = detect_engine(game)

        def failed(*args):
            raise RuntimeError("extract")

        monkeypatch.setattr(type(engine), "extract", failed)
    second = Deferred(None)
    result = Pipeline(second, options).run(game, work)
    assert not result.success and not result.injected and result.errors
    assert path.read_bytes() == snapshot
    if phase == "prepare":
        assert second.closed


def test_retry_never_stores_fallback_in_another_models_memory(tmp_path):
    class Silent(Model):
        cache_id = "test:silent"

        def translate(self, entries, glossary):
            return {}

    src = "The river is frozen this morning."
    old = project(tmp_path, Entry("a", src, target_key="a"))
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        stats = TranslationService(Silent(), tm, fallback=Model()).run(old)
        assert stats.translated == 1 and not stats.failed
        assert not tm.get_many(Silent.cache_id, [(src, None)])
        assert old.entries[0].notes.get("fallback_translator") == "Model:test:roles"
        same = project(tmp_path, Entry("a", src, target_key="a"))
        same.merge_translations(TranslationProject.load(old.work_dir))
        assert same.entries[0].notes["fallback_translator"] == "Model:test:roles"
        fresh = project(tmp_path, Entry("b", src))
        assert TranslationService(Silent(), tm).run(fresh).failed == 1
    finally:
        tm.close()


def test_planned_machine_id_and_progress_check_do_not_guess_old_model(game, tmp_path, monkeypatch):
    work = tmp_path / "work"
    monkeypatch.setattr("russificator.core.pipeline.project_dir", lambda path: work)
    monkeypatch.setattr(machine, "big_installed", lambda: True)
    p = project(tmp_path, Entry("a", "Help me.", status=EntryStatus.TRANSLATED, translation="Помогите."))
    p.meta["translator"] = "MachineTranslator:mt:argos-en-ru"
    p.save()
    api = Api.__new__(Api)
    api._cfg = {}
    opts = {"game_dir": str(game), "mode": "machine"}
    check = api.progress_check(opts)
    assert check["ask"] and "OPUS-MT" in check["new"]
    assert "OPUS" not in check["old"] and "Argos" not in check["old"]
    p.meta["translator"] = "MachineTranslator:mt:opus-tc-big-en-ru-2022"
    p.save()
    assert not api.progress_check(opts)["ask"]
    p.meta.update(source_lang="ja", translator="HyMTTranslator:" + HyMTTranslator().cache_id)
    p.save()
    assert not api.progress_check(opts)["ask"]


def test_argos_identity_survives_failed_primary_load_without_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(machine, "big_installed", lambda: True)
    monkeypatch.setattr(machine, "argos_installed", lambda: True)
    monkeypatch.setattr(machine, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(machine, "_ct2_translator", lambda *args: object())
    monkeypatch.setattr(machine, "load_spm", lambda *args: object())

    def failed(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(machine, "_BigModel", failed)
    tr = machine.MachineTranslator()
    tr._load()
    assert tr.cache_id.startswith("mt:argos-en-ru-")
    assert "Argos" in _translator_title("MachineTranslator:" + tr.cache_id)
    monkeypatch.setattr(machine, "big_installed", lambda: False)
    (tmp_path / "metadata.json").write_text('{"package_version": "3.7"}')
    assert machine.MachineTranslator().cache_id == "mt:argos-en-ru-3.7"


class TermModel(HyMTTranslator):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def prepare(self, *args):
        pass

    def translate(self, entries, glossary):
        self.inputs.extend(e.source for e in entries)
        return {e.id: "Позовите " + glossary.get("Robin", "Робина") for e in entries}


@pytest.mark.parametrize("forced", [False, True])
def test_preview_and_another_project_share_only_matching_prompts(game, tmp_path, monkeypatch, forced):
    src = "Go and fetch Robin now."
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path)
    old = project(tmp_path, Entry("line", src))
    old.glossary["Robin"] = "Роберта"
    if forced:
        old.forced_glossary["Robin"] = "Сашу"
    old.save()
    result = Pipeline(TermModel()).preview(game, work_dir=old.work_dir)
    chosen = "Сашу" if forced else "Роберта"
    assert result["pairs"][0]["translation"] == "Позовите " + chosen
    tm = TranslationMemory(tmp_path / "translations.db")
    try:
        for glossary, count in [({"Robin": chosen, "Mouse": "Мышь"}, 1), ({}, 0)]:
            model = TermModel()
            other = project(tmp_path / "other", Entry("copy", src))
            other.glossary.update(glossary)
            stats = TranslationService(model, tm).run(other)
            assert stats.from_memory == count
            assert (src in model.inputs) == (count == 0)
            assert other.entries[0].translation == "Позовите " + (chosen if count else "Робина")
    finally:
        tm.close()


def test_preview_exact_forced_term_stays_local(game, tmp_path, monkeypatch):
    src = "Go and fetch Robin now."
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path)
    old = project(tmp_path, Entry("line", src))
    old.forced_glossary[src] = "Найди его."
    old.save()
    model = TermModel()
    pair = Pipeline(model).preview(game, work_dir=old.work_dir)["pairs"][0]
    assert pair["translation"] == "Найди его." and not model.inputs
    tm = TranslationMemory(tmp_path / "translations.db")
    try:
        assert not tm.get_many(model.memory_ns(src), [(src, None)])
    finally:
        tm.close()
