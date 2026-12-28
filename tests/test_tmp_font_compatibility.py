"""UnityFS fallback fonts must be compatible when enabled on disk or in a package."""
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from russificator.engines.unity import detect, plugin, xunity


def _fixture(root, version="2019.3.12f1"):
    return detect.UnityGame(root, root / "Test_Data", None, "mono", "x64", version, True)


def _bundle(version):
    header = b"UnityFS\0" + (6).to_bytes(4, "big") + b"5.x.x\0" + version.encode() + b"\0"
    body = b"\0" * 100
    return header + (len(header) + 8 + len(body)).to_bytes(8, "big") + body


def _archive(monkeypatch, tmp_path, game, raw):
    path = tmp_path / "test.zip"
    with ZipFile(path, "w") as z:
        z.writestr(xunity.tmp_font_bundle(game), raw)
    monkeypatch.setattr(xunity, "_cached", lambda *args: path)
    monkeypatch.setattr(xunity.paths, "sub", lambda sub: tmp_path / "cache")


class _Backup:
    def __init__(self):
        self.created = []

    def track_new(self, path):
        self.created.append(path)


@pytest.mark.parametrize("version", ["2019.2.1f2", "2019.4.40f1", "2018.3.0f2", "2019", "unknown"])
def test_incompatible_bundle_is_not_installed(tmp_path, monkeypatch, version):
    game = _fixture(tmp_path)
    _archive(monkeypatch, tmp_path, game, _bundle(version))
    backup = _Backup()
    assert xunity.install_tmp_font(game, backup) is None
    assert not backup.created
    assert not (game.root / xunity.tmp_font_bundle(game)).exists()


def test_valid_patch_level_and_registered_backup(tmp_path, monkeypatch):
    game = _fixture(tmp_path)
    raw = _bundle("2019.3.1f1")
    _archive(monkeypatch, tmp_path, game, raw)
    backup = _Backup()
    name = xunity.install_tmp_font(game, backup)
    assert name == xunity.tmp_font_bundle(game)
    assert backup.created == [game.root / name]
    assert (game.root / name).read_bytes() == raw


@pytest.mark.parametrize("payload", [b"", b"corrupt", _bundle("2019.3.2f1")[:-3], _bundle("2019.1.0f2")])
def test_stale_cache_and_existing_game_file_cannot_enable_fallback(tmp_path, monkeypatch, payload):
    game = _fixture(tmp_path)
    name = xunity.tmp_font_bundle(game)
    _archive(monkeypatch, tmp_path, game, payload)
    cache = tmp_path / "cache" / "tmp_fonts" / name
    cache.parent.mkdir(parents=True)
    cache.write_bytes(payload)
    assert xunity.tmp_font_file(game) is None
    dest = game.root / name
    dest.write_bytes(payload)
    backup = _Backup()
    assert xunity.install_tmp_font(game, backup) is None
    assert dest.read_bytes() == payload and not backup.created


def test_export_rejects_incomplete_loader_before_font_selection(tmp_path, monkeypatch):
    game = _fixture(tmp_path)
    monkeypatch.setattr(detect, "inspect", lambda p: game)
    (tmp_path / "BepInEx/core").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="BepInEx"):
        plugin.UnityPlugin().export_plan(tmp_path, SimpleNamespace(meta={}), None)


@pytest.mark.parametrize("existing", [False, True])
def test_export_does_not_enable_mismatched_fallback(tmp_path, monkeypatch, existing):
    game = _fixture(tmp_path, "2018.3.4f1")
    name = xunity.tmp_font_bundle(game)
    bad = _bundle("2018.2.9f1")
    _archive(monkeypatch, tmp_path, game, bad)
    monkeypatch.setattr(detect, "inspect", lambda p: game)
    (tmp_path / "BepInEx/core").mkdir(parents=True)
    # This case exercises the Mono loader path, after the compatibility check.
    (tmp_path / "BepInEx/core/BepInEx.dll").touch()
    cfg = "BepInEx/config/AutoTranslatorConfig.ini"
    path = tmp_path / cfg
    path.parent.mkdir()
    if existing:
        (tmp_path / name).write_bytes(bad)
    text = "[Service]\nEndpoint=CustomTranslate\n[Behaviour]\nFallbackFontTextMeshPro=" + (name if existing else "") + "\n"
    path.write_text(text, encoding="utf8")
    project = SimpleNamespace(meta={"unity_fonts": [{"added": 16}]})
    plan = plugin.UnityPlugin().export_plan(tmp_path, project, None)
    assert name not in plan.extra
    assert f"FallbackFontTextMeshPro={name}" not in plan.replace[cfg].decode()
    assert "Endpoint=CustomTranslate" not in plan.replace[cfg].decode()
    assert path.read_text(encoding="utf8") == text
    if existing:
        assert name in plan.exclude
        assert (tmp_path / name).read_bytes() == bad


def test_keep_user_font_and_clear_only_managed_defaults():
    text = "[Behaviour]\n  FallbackFontTextMeshPro =custom-unicode\r\n"
    assert xunity.config_for_friends(text, None) == text
    stale = text.replace("custom-unicode", "arialuni_sdf_u2019")
    assert xunity.config_for_friends(stale, None) == text.replace("custom-unicode", "")
