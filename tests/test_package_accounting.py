"""Distinguish the exported subset, the target extraction and actual engine writes."""
import json
import shutil

import pytest

from russificator.core.package import TRANSLATIONS, install_package, open_package, uninstall
from .test_package import _export, _home, _russify, _tree, mv_game  # noqa: F401


def _add_dialogue(game, text):
    path = game / "www/data/Map001.json"
    data = json.loads(path.read_text("utf-8"))
    page = data["events"][1]["pages"][0]["list"]
    page[-1:-1] = [{"code": 101, "indent": 0, "parameters": ["", 0, 0, 2]},
                   {"code": 401, "indent": 0, "parameters": [text]}]
    path.write_text(json.dumps(data), "utf-8")


@pytest.mark.parametrize("new_line", [False, True])
def test_installer_counts_target_not_filtered_export(mv_game, tmp_path, new_line, monkeypatch):
    _add_dialogue(mv_game, "電車は午後六時に駅を出ます。")
    target = tmp_path / "installation"
    shutil.copytree(mv_game, target)
    if new_line:
        _add_dialogue(target, "A second, independent question.")
    original = _tree(target)
    _russify(mv_game)
    pkg = open_package(_export(mv_game, tmp_path / "out"))
    from russificator.engines.rpgmaker.plugin import RPGMakerPlugin
    observed = []
    inject = RPGMakerPlugin.inject

    def record_writes(self, root, project):
        inject(self, root, project)
        observed.append(project.meta["injected"])

    monkeypatch.setattr(RPGMakerPlugin, "inject", record_writes)
    try:
        total = pkg.info["stats"]["total"]
        result = install_package(pkg, target)
        assert result["total"] == total + 1 + int(new_line)
        assert result["source_total"] == total
        assert result["source_excluded"] == 1
        assert result["matched"] == result["translated"]
        assert result["unmatched"] == result["total"] - result["matched"]
        assert result["unmatched"] >= 1 + int(new_line)
        # The runtime dictionary is written alongside the game data.
        # A single source row can therefore result in multiple writes.
        assert result["matched"] == 8
        assert result["written"] == 15 and observed == [result["written"]]
        assert result["partial"] is True and result["injected"] is True
        message = " ".join(result["notes"])
        assert f'{result["matched"]} из {result["total"]}' in message
        assert "на английском" not in message and "в вашей версии игры новые" not in message
    finally:
        pkg.close()
    uninstall(target)
    assert _tree(target) == original


def test_old_package_with_equal_values_is_not_all_new_translation(mv_game, tmp_path):
    target = tmp_path / "copy"
    shutil.copytree(mv_game, target)
    _russify(mv_game)
    pkg = open_package(_export(mv_game, tmp_path / "out"))
    try:
        pkg.info["stats"] = {"total": 1, "translated": 1}
        path = pkg.data / TRANSLATIONS
        rows = pkg.translations()
        assert len(rows) > 2
        rows[0]["t"] = rows[0]["s"]
        path.write_text(json.dumps(rows), "utf-8")
        res = install_package(pkg, target)
        assert res["source_total"] == 1 < res["total"]
        assert res["unchanged"] >= 1
        assert res["matched"] == res["changed"] + res["unchanged"]
        assert res["source_failed"] is None and res["source_skipped"] is None
        assert any("без изменения" in note.lower() for note in res["notes"])
    finally:
        pkg.close()

def test_no_success_without_engine_writes(mv_game, tmp_path, monkeypatch):
    from russificator.core.package import PackageError
    from russificator.engines.rpgmaker.plugin import RPGMakerPlugin

    target = tmp_path / "fresh"
    shutil.copytree(mv_game, target)
    original = _tree(target)
    _russify(mv_game)
    pkg = open_package(_export(mv_game, tmp_path / "out"))

    def no_writes(self, game_dir, project):
        project.backup.write_text(game_dir / "www/data/Map001.json", "partial")
        project.meta["injected"] = 0

    monkeypatch.setattr(RPGMakerPlugin, "inject", no_writes)
    try:
        with pytest.raises(PackageError, match="не (записал|записано)"):
            install_package(pkg, target)
    finally:
        pkg.close()
    assert _tree(target) == original
