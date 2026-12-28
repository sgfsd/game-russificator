"""Standalone Unity archive, no running translation endpoint."""
import re
import shutil
from types import SimpleNamespace

import pytest

from russificator.core import package
from russificator.core.backup import GameBackup
from russificator.engines.unity import xunity
from .test_package import _export, _fake_unity, _fake_unity_russification, _home, _tree  # noqa: F401
from .test_unity import _net_rule_to_py
from .test_unityfs_patch import bundle


@pytest.fixture
def standalone(tmp_path):
    game = tmp_path / "Fake"
    friend = tmp_path / "plain" / "Fake"
    _fake_unity(game)
    shutil.copytree(game, friend)
    _fake_unity_russification(game, tmp_path)
    return game, friend


def test_static_color_and_address_survive_real_archive(standalone, tmp_path):
    game, target = standalone
    cfg = game / "BepInEx/config/AutoTranslatorConfig.ini"
    cfg.write_text("[Service]\nEndpoint=CustomTranslate\n  FallbackEndpoint = LocalEngine\n"
                   "endpoint = Override\n[Behaviour]\nMaxCharactersPerTranslation=700\n", "utf8")
    pairs = {"&Set the [7evacuation point] now.": "&Отметьте [7точку эвакуации] сейчас.",
             "&Good morning, navigator!": "&Доброе утро, штурман!"}
    exact, rules = xunity.markup_rules(pairs)
    xunity.write_translations(SimpleNamespace(root=game), GameBackup(game), {**pairs, **exact}, rules)
    archive = package.open_package(_export(game, tmp_path / "out"))
    try:
        result = package.install_package(archive, target)
        assert archive.info["format"] == 1  # ordinary raw delta remains compatible
    finally:
        archive.close()
    shipped = (target / xunity.TRANSLATION_FILE).read_text("utf8").splitlines()
    rx, rep = _net_rule_to_py(next(line for line in shipped if line.startswith('r:"')))
    assert rx.sub(rep, "Set the <color=#28AE5C>evacuation point</color> now.") == (
        "Отметьте <color=#28AE5C>точку эвакуации</color> сейчас.")
    assert "Good morning, navigator!=Доброе утро, штурман!" in shipped
    ini = (target / cfg.relative_to(game)).read_text("utf8")
    assert "MaxCharactersPerTranslation=700" in ini
    assert not re.search(r"(?im)^[ \t]*(?:fallback)?endpoint[ \t]*=[ \t]*\S", ini)
    assert result["injected"] and result["written_files"] > 1
    assert result["matched"] is None and result["source_translated"] == 1


def test_roundtrip_compressed_font_through_installer(tmp_path, monkeypatch):
    game, dest = tmp_path / "Fake", tmp_path / "copy"
    _fake_unity(game)
    raw = (game / "Fake_Data/sharedassets0.assets").read_bytes() * 4
    file = "Fake_Data/ui.bundle"
    (game / file).write_bytes(bundle(raw, compressed=True))
    shutil.copytree(game, dest)
    before = _tree(dest)
    _fake_unity_russification(game, tmp_path)
    GameBackup(game).write_bytes(game / file, bundle(raw[:602112] + b"glyphs" * 2241 + raw[602112:],
                                                    compressed=False))
    monkeypatch.setattr(package, "FULL_FILE_LIMIT", 1024)
    archive = package.open_package(_export(game, tmp_path / "out"))
    try:
        assert archive.info["format"] == 2 and len(archive.info["patches"]) == 2
        result = package.install_package(archive, dest)
        assert not result["partial"] and result["skipped_files"] == 0
        assert result["written_files"] == len(archive.info["files"]) + 2
        assert (dest / file).read_bytes() == (game / file).read_bytes()
    finally:
        archive.close()
    package.uninstall(dest)
    assert _tree(dest) == before


@pytest.mark.parametrize("fault", ["empty", "corrupt", "omitted"])
def test_no_writes_or_missing_optional_data_are_reported(standalone, tmp_path, monkeypatch, fault):
    game, dest = standalone
    before = _tree(dest)
    if fault == "omitted":
        monkeypatch.setattr("russificator.core.delta.make_patch", lambda *a: None)
        monkeypatch.setattr(package, "FULL_FILE_LIMIT", 1024)
    archive = package.open_package(_export(game, tmp_path / "out"))
    try:
        if fault == "empty":
            archive.info.update(files=[], patches=[], full=[])
            with pytest.raises(package.PackageError):
                package.install_package(archive, dest)
            assert _tree(dest) == before
            return
        if fault == "corrupt":
            (archive.data / archive.info["patches"][0]["patch"]).write_bytes(b"truncated")
        res = package.install_package(archive, dest)
        assert res["partial"] and res["skipped_files"] == 1 and res["written_files"] > 0
        notes = " ".join(res["notes"])
        assert "sharedassets0.assets" in notes and "версия игры отличается" not in notes
    finally:
        archive.close()
    package.uninstall(dest)
    assert _tree(dest) == before
