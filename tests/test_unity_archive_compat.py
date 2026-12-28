"""Runtime archives must honor Unity loader exclusions before touching a target."""
import pytest

from russificator.core.backup import GameBackup
from russificator.core.package import Package, PackageError, check_game, install_package
from russificator.core.universal import TranslationProject
from russificator.engines.unity import detect, xunity
from russificator.engines.unity.plugin import UnityPlugin
from tests.test_unity import _fake_exe, _fake_game


def archive(tmp_path, path, section="files", **meta):
    data = tmp_path / "pkg"
    item = {"path": path}
    if section == "files":
        resource = data / "files" / path
        resource.parent.mkdir(parents=True, exist_ok=True)
        resource.write_bytes(b"test payload")
    return Package(data, {"game": {"engine": "unity", "exe": "MyGame.exe", **meta},
                          "method": "files", section: [item]})


def snapshot(folder):
    return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


@pytest.mark.parametrize("il2cpp,version", [(False, "2021.3.19f1"), (True, "2021.1.7f2")])
def test_old_loader_archive_stops_before_previous_translation_is_removed(tmp_path, il2cpp, version):
    game = _fake_game(tmp_path, il2cpp=il2cpp)
    _fake_exe(game / "MyGame.exe", machine=0x14C)
    (game / "MyGame_Data/globalgamemanagers").write_bytes(b"\0" * 20 + version.encode() + b"\0" * 64)
    GameBackup(game).write_bytes(game / "translated.txt", b"previous translation")
    original = snapshot(game)
    pkg = archive(tmp_path, "winhttp.dll")  # Older manifest without arch/backend fields.
    with pytest.raises(PackageError, match="BepInEx"):
        install_package(pkg, game)
    assert snapshot(game) == original
    assert not check_game(pkg, game).ok


@pytest.mark.parametrize("section,name", [
    ("files", "BepInEx/plugins/Translator.dll"),
    ("patches", "bepinex/core/Framework.dll"),
    ("full", r"BepInEx\config\Translator.ini"),
    ("files", "doorstop_config.ini"),
])
def test_runtime_payload_recognized_even_without_proxy_dll(tmp_path, section, name):
    game = _fake_game(tmp_path)
    _fake_exe(game / "MyGame.exe", machine=0x14C)
    result = check_game(archive(tmp_path, name, section), game)
    assert not result.ok and "BepInEx" in result.message
    assert "вписан" not in result.message


@pytest.mark.parametrize("change", [{"arch": "x86"}, {"backend": "il2cpp"}])
def test_loader_archive_checks_machine_and_scripting_runtime(tmp_path, change):
    game = _fake_game(tmp_path)
    pkg = archive(tmp_path, "winhttp.dll", **change)
    assert not check_game(pkg, game).ok
    with pytest.raises(PackageError):
        install_package(pkg, game)
    assert not (game / "winhttp.dll").exists()


def test_static_patch_on_blocked_branch_has_no_loader_and_reports_limit(tmp_path):
    root = _fake_game(tmp_path)
    _fake_exe(root / "MyGame.exe", machine=0x14C)
    blocker = xunity.bepinex_blocker(detect.inspect(root))
    assert blocker and "вписан" not in blocker
    pkg = archive(tmp_path, "MyGame_Data/localized.txt")
    assert check_game(pkg, root).ok
    plugin = UnityPlugin()
    project = TranslationProject(root, "unity", tmp_path / "work")
    project.meta["unity_bepinex_blocked"] = True
    plan = plugin.export_plan(root, project, None)
    assert not plan.optional_patches
    assert any("без BepInEx" in note and "динамич" in note.lower() for note in plan.notes)
    assert not any("Alt+T" in note for note in plan.notes)


def test_compatible_runtime_archive_still_installs(tmp_path):
    root = _fake_game(tmp_path)
    pkg = archive(tmp_path, "winhttp.dll", arch="x64", backend="mono")
    assert check_game(pkg, root).ok
    assert install_package(pkg, root)["ok"]
    assert (root / "winhttp.dll").read_bytes() == b"test payload"
