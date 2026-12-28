"""Безопасный выбор пути Unity и восстановление при ошибках установки."""
from __future__ import annotations

import zipfile

import pytest

from russificator import net
from russificator.core.backup import GameBackup
from russificator.core.pipeline import Pipeline, PipelineOptions
from russificator.core.restore import restore_backups
from russificator.core.universal import Entry, EntryStatus, ExtractionResult, TranslationProject
from russificator.engines.unity import detect, direct, xunity
from russificator.engines.unity.plugin import UnityPlugin
from tests.test_pipeline import FakeTranslator
from tests.test_unity import _fake_exe, _fake_game


@pytest.mark.parametrize("backend,version", [("mono", "2021.3.1f1"), ("il2cpp", "2021.1.15f1")])
def test_x86_loader_risk_is_scoped_to_affected_branch(tmp_path, backend, version):
    root = _fake_game(tmp_path, il2cpp=backend == "il2cpp")
    g = detect.inspect(root)
    g.version = version
    assert not xunity.bepinex_blocker(g)  # x64
    g.arch = "x86"
    assert "x86" in xunity.bepinex_blocker(g)
    g.version = "2019.4.40f1"
    assert not xunity.bepinex_blocker(g)


def test_existing_unrelated_loader_stays_untouched(tmp_path, monkeypatch):
    root = _fake_game(tmp_path)
    game = detect.inspect(root)
    core = root / "BepInEx/core"
    core.mkdir(parents=True)
    other = core / "BepInEx.Unity.IL2CPP.dll"
    other.write_bytes(b"existing")
    assert xunity.bepinex_blocker(game)
    monkeypatch.setattr(xunity, "_cached", lambda *_: pytest.fail("Не скачивать поверх другого загрузчика"))
    with pytest.raises(RuntimeError, match="BepInEx"):
        xunity.install(game, GameBackup(root))
    assert other.read_bytes() == b"existing"


def test_no_untracked_files_in_existing_mod_directory(tmp_path):
    g = _fake_game(tmp_path)
    (g / "BepInEx").mkdir()
    existing = g / "BepInEx/user.cfg"
    existing.write_bytes(b"keep")
    z = tmp_path / "test.zip"
    with zipfile.ZipFile(z, "w") as archive:
        archive.writestr("BepInEx/core/Dependency.dll", b"new")
        archive.writestr("winhttp.dll", b"new")
    backup = GameBackup(g)
    xunity._unzip(z, g, backup, track_top_level=True)
    restore_backups(g)
    assert existing.read_bytes() == b"keep"
    assert not (g / "BepInEx/core/Dependency.dll").exists()


def _extract(self, root, project):
    e = Entry(id="e", source="This is a test phrase.", target_key="key")
    project.add_entry(e)
    return ExtractionResult([e])


@pytest.mark.parametrize("count", [0, 1])
def test_static_only_never_promises_live_or_empty_install(tmp_path, monkeypatch, count):
    root = _fake_game(tmp_path)
    _fake_exe(root / "MyGame.exe", machine=0x14C)
    monkeypatch.setattr(UnityPlugin, "extract", _extract)
    monkeypatch.setattr(xunity, "_cached", lambda *_: pytest.fail("No loader on this branch"))
    monkeypatch.setattr(direct, "apply", lambda *a, **kw: direct.DirectReport(strings=count))
    result = Pipeline(FakeTranslator(), PipelineOptions(use_memory=False)).run(root, tmp_path / "work")
    assert not result.live
    assert result.success == result.injected == bool(count)
    assert result.static_strings == (count if count else None)
    assert not (root / "winhttp.dll").exists()
    if count:
        assert any("x86" in w for w in result.warnings)
        assert not any("Безопасный режим" in t for t in result.instructions)
    else:
        assert result.errors and not (root / "manifest.json").exists()


@pytest.mark.parametrize("cancel", [True, False])
def test_unavailable_il2cpp_keeps_translations_without_injection(tmp_path, monkeypatch, cancel):
    root = _fake_game(tmp_path, il2cpp=True)
    work = tmp_path / "work"
    monkeypatch.setattr(UnityPlugin, "extract", _extract)
    calls = []

    def unavailable(url, status, token):
        calls.append(url)
        raise net.Cancelled() if cancel else net.NetError("без Range")

    monkeypatch.setattr(xunity, "_cached", unavailable)
    for attempt in range(2):
        translator = FakeTranslator()
        result = Pipeline(translator, PipelineOptions(use_memory=False)).run(root, work)
        assert not result.success and not result.injected and not result.live
        assert result.cancelled == cancel
        assert bool(result.errors) != cancel
        assert not (root / "winhttp.dll").exists() and not (root / "manifest.json").exists()
        assert not (root / "russificator_backup").exists()
        saved = TranslationProject.load(work)
        assert saved.entries[0].status in (EntryStatus.TRANSLATED, EntryStatus.APPROVED)
        assert saved.entries[0].translation
        if attempt:
            assert not translator.calls
    assert len(calls) == 2 and "IL2CPP-win-x64" in calls[0]


def test_missing_original_stops_rollback_before_any_removal(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    b = GameBackup(game)
    p = game / "story.txt"
    p.write_bytes(b"before")
    b.write_bytes(p, b"after")
    b.write_text(game / "translation.txt", "RU")
    (b.root / "story.txt").unlink()
    with pytest.raises(OSError, match="story.txt"):
        restore_backups(game)
    assert b.manifest_path.exists()
    assert p.read_bytes() == b"after" and (game / "translation.txt").is_file()


def test_rollback_failure_reported_without_claim_of_success(tmp_path, monkeypatch):
    root = _fake_game(tmp_path)
    monkeypatch.setattr(UnityPlugin, "extract", _extract)

    def bad_install(game, backup, *_):
        backup.write_text(game.root / "partial.txt", "staged")
        raise net.NetError("network offline")

    def locked(*_):
        raise PermissionError("file locked")

    monkeypatch.setattr(xunity, "install", bad_install)
    monkeypatch.setattr(GameBackup, "restore", locked)
    result = Pipeline(FakeTranslator(), PipelineOptions(use_memory=False)).run(root, tmp_path / "work")
    assert not result.success and not result.injected
    msg = " ".join(result.errors)
    assert "file locked" in msg and "network offline" in msg and "возвращена к оригиналу" not in msg
    assert GameBackup(root).pending
