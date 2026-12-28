"""«Мои игры»: поиск установленных игр (Steam, папки), быстрое определение движка."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from russificator import library


def _unity(root: Path, name: str = "Game") -> Path:
    (root / f"{name}_Data" / "Managed").mkdir(parents=True)
    (root / f"{name}_Data" / "globalgamemanagers").write_bytes(b"x")
    (root / f"{name}.exe").write_bytes(b"MZ")
    (root / "UnityPlayer.dll").write_bytes(b"MZ")
    (root / "UnityCrashHandler64.exe").write_bytes(b"MZ")
    return root


def _renpy(root: Path) -> Path:
    (root / "game").mkdir(parents=True)
    (root / "game" / "script.rpyc").write_bytes(b"x")
    (root / "renpy").mkdir()
    (root / "MyVN.exe").write_bytes(b"MZ")
    return root


def _mv(root: Path) -> Path:
    (root / "www" / "js").mkdir(parents=True)
    (root / "www" / "data").mkdir()
    (root / "www" / "js" / "rpg_core.js").write_text("//")
    (root / "Game.exe").write_bytes(b"MZ")
    return root


def test_quick_engine(tmp_path):
    assert library.quick_engine(_unity(tmp_path / "u")) == "unity"
    assert library.quick_engine(_renpy(tmp_path / "r")) == "renpy"
    assert library.quick_engine(_mv(tmp_path / "m")) == "rpgmaker"
    ace = tmp_path / "ace"
    ace.mkdir()
    (ace / "Game.rgss3a").write_bytes(b"RGSSAD")
    assert library.quick_engine(ace) == "rpgmaker"
    ue = tmp_path / "ue"
    (ue / "Engine" / "Binaries").mkdir(parents=True)
    assert library.quick_engine(ue) == "unreal"
    godot = tmp_path / "gd"
    godot.mkdir()
    (godot / "Brotato.exe").write_bytes(b"MZ")
    (godot / "Brotato.pck").write_bytes(b"GDPC")
    assert library.quick_engine(godot) == "godot"
    gm = tmp_path / "gm"
    gm.mkdir()
    (gm / "data.win").write_bytes(b"FORM")
    assert library.quick_engine(gm) == "gamemaker"
    assert library.quick_engine(tmp_path / "missing") == ""


def test_main_exe_prefers_unity_player_and_skips_helpers(tmp_path):
    root = _unity(tmp_path / "Hollow", "hollow_knight")
    (root / "unins000.exe").write_bytes(b"MZ")
    assert library.main_exe(root).name == "hollow_knight.exe"


VDF = '''"libraryfolders"
{
	"0"
	{
		"path"		"%s"
		"apps" { "367520" "123" }
	}
	"1"
	{
		"path"		"%s"
	}
}
'''


def _acf(lib: Path, appid: str, name: str, folder: str) -> None:
    (lib / "steamapps").mkdir(parents=True, exist_ok=True)
    (lib / "steamapps" / f"appmanifest_{appid}.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{folder}"\n}}\n',
        encoding="utf-8")


@pytest.fixture
def steam(tmp_path, monkeypatch):
    root = tmp_path / "Steam"
    lib2 = tmp_path / "D" / "SteamLibrary"
    (root / "steamapps").mkdir(parents=True)
    (lib2 / "steamapps").mkdir(parents=True)
    esc = lambda p: str(p).replace("\\", "\\\\")  # noqa: E731
    (root / "steamapps" / "libraryfolders.vdf").write_text(VDF % (esc(root), esc(lib2)), encoding="utf-8")
    _acf(root, "367520", "Hollow Knight™", "Hollow Knight")
    _unity(root / "steamapps" / "common" / "Hollow Knight", "hollow_knight")
    _acf(lib2, "1150690", "OMORI", "OMORI")
    _mv(lib2 / "steamapps" / "common" / "OMORI")
    _acf(lib2, "228980", "Steamworks Common Redistributables", "Steamworks Shared")
    (lib2 / "steamapps" / "common" / "Steamworks Shared").mkdir(parents=True)
    _acf(lib2, "999", "Some Game Soundtrack", "Some Game OST")
    (lib2 / "steamapps" / "common" / "Some Game OST").mkdir(parents=True)
    monkeypatch.setattr(library, "steam_root", lambda: root)
    # остальные источники (реестр, GOG, Epic…) читали бы настоящий компьютер
    monkeypatch.setattr(library, "SOURCES", [("steam", library.steam_games)])
    return root


def test_steam_libraries_and_games(steam):
    libs = library.steam_libraries()
    assert len(libs) == 2
    games = {g.title: g for g in library.steam_games()}
    assert set(games) == {"Hollow Knight™", "OMORI"}        # инструменты и саундтреки пропущены
    assert games["OMORI"].appid == "1150690"


def test_discover_merges_sources_and_cleans_titles(steam, tmp_path):
    extra = tmp_path / "Games"
    _renpy(extra / "MyVN")
    (extra / "Docs").mkdir(parents=True)                    # папка без exe — не игра
    hk = steam / "steamapps" / "common" / "Hollow Knight"
    games = library.discover(extra_folders=[str(extra)], manual=[str(hk)])
    by_title = {g.title: g for g in games}
    assert set(by_title) == {"Hollow Knight", "OMORI", "MyVN"}
    hkg = by_title["Hollow Knight"]
    assert hkg.source == "steam" and set(hkg.sources) == {"steam", "manual"} and hkg.appid == "367520"
    assert hkg.engine == "unity" and hkg.exe.endswith("hollow_knight.exe")
    d = hkg.to_dict()
    assert d["supported"] and d["cover"].endswith("/367520/header.jpg") and d["engine_title"] == "Unity"
    assert by_title["MyVN"].engine == "renpy" and by_title["MyVN"].source == "folder"


def test_find_game_for_installer(steam):
    games = library.discover()
    found = library.find_game(folder_name="OMORI", exe_name="Game.exe", title="OMORI", games=games)
    assert found and found[0].name == "OMORI"
    assert library.find_game(folder_name="Nope", exe_name="nope.exe", games=games) == []


def test_xbox_games_are_overlay_only():
    g = library.GameEntry(path="C:/XboxGames/Starfield/Content", title="Starfield", source="xbox", engine="unity",
                          sources=["xbox"])
    assert not g.supported


def test_vdf_parser_handles_escapes():
    d = library._vdf('"a" { "path" "C:\\\\Games\\\\Steam" "q" "say \\"hi\\"" }')
    assert d["a"]["path"] == "C:\\Games\\Steam" and d["a"]["q"] == 'say "hi"'


def test_games_status_and_live_count(tmp_path, monkeypatch):
    monkeypatch.setenv("RUSSIFICATOR_HOME", str(tmp_path / "home"))
    from russificator import paths
    paths.set_home(None)
    from russificator.core.backup import GameBackup
    from russificator.ui import games
    root = _unity(tmp_path / "G")
    assert games.status(root)["russified"] is False
    b = GameBackup(root)
    f = root / "BepInEx" / "Translation" / "ru" / "Text" / "_AutoGeneratedTranslations.txt"
    f.parent.mkdir(parents=True)
    b.track_new(root / "BepInEx")
    f.write_text("// comment\nHello=Привет\nBye=Пока\n", encoding="utf-8")
    b.snapshot({"translator": "CloudTranslator:llm:gpt-5", "date": "2026-09-27 18:00", "translated": 10, "total": 12})
    st = games.status(root)
    assert st["russified"] and st["intact"] and st["live"] == 2
    assert st["translator"] == "облачная нейросеть (gpt-5)" and st["total"] == 12
    # проекты программы — список уже русифицированных игр
    proj = paths.sub("projects") / "G-1"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"version": 1, "game_dir": str(root), "entries": []}),
                                       encoding="utf-8")
    assert games.russified_dirs() == [str(root)]


def test_interrupted_injection_is_not_called_russian(tmp_path, monkeypatch):
    """Программу закрыли посреди внедрения перевода: «Мои игры» показывали «Игра на русском», хотя шрифты не
    поставились. Теперь до снимка в конце русификация «не закончена» и перевод ставится заново."""
    monkeypatch.setenv("RUSSIFICATOR_HOME", str(tmp_path / "home"))
    from russificator import paths
    paths.set_home(None)
    from russificator.core.backup import GameBackup
    from russificator.ui import games
    root = _unity(tmp_path / "G")
    b = GameBackup(root)
    (root / "BepInEx").mkdir()
    b.track_new(root / "BepInEx")
    b.begin()                                         # внедрение началось, программу закрыли
    st = games.status(root)
    assert st["russified"] and st["interrupted"] and st["intact"] is False
    assert GameBackup(root).pending
    b = GameBackup(root)
    b.snapshot({"translator": "x", "translated": 1, "total": 1})   # дописали
    st = games.status(root)
    assert st["intact"] and not st["interrupted"] and not GameBackup(root).pending


def test_rollback_refreshes_library_card(tmp_path, monkeypatch):
    """После отката запись игры перечитывается с диска целиком (старые поля не остаются) и окну
    уходит событие game_status — карточка и список обновляются без ручного обновления. Игра,
    русифицированная не из списка, в него добавляется."""
    monkeypatch.setenv("RUSSIFICATOR_HOME", str(tmp_path / "home"))
    from russificator import paths
    paths.set_home(None)
    from russificator.core.backup import GameBackup
    from russificator.core.restore import restore_backups
    from russificator.ui import games
    root = _unity(tmp_path / "G")
    events = []
    lib = games.Library(events.append)
    b = GameBackup(root)
    b.write_text(root / "data.txt", "русский")
    b.snapshot({"translator": "machine", "translated": 5, "total": 5})
    g = lib.refresh_status(str(root))                       # русифицирована не из списка — добавлена
    assert g["russified"] and g["sources"] == ["russified"] and len(lib.games) == 1
    assert events[-1] == {"type": "game_status", "game": g}
    lib.games[0]["live"] = 7                                 # поле, которого после отката быть не должно
    count, _ = restore_backups(root)
    assert count
    g = lib.refresh_status(str(root))
    assert g["russified"] is False and g["live"] == 0 and g["total"] is None and g["translator"] == ""
    assert set(g) >= set(games.status(root)) and events[-1]["game"]["russified"] is False
    assert lib.refresh_status(str(tmp_path / "Other")) is None               # не игра из списка — молчим


def test_folder_scan_finds_games_with_exe(tmp_path):
    """Своя папка с играми: игра без узнаваемого движка, но с exe — тоже игра; служебные папки — нет."""
    from russificator import library
    (tmp_path / "GodotThing").mkdir()
    (tmp_path / "GodotThing" / "thing.exe").write_bytes(b"MZ")
    (tmp_path / "_CommonRedist").mkdir()
    (tmp_path / "_CommonRedist" / "run.exe").write_bytes(b"MZ")
    (tmp_path / "Collection" / "Part1").mkdir(parents=True)
    (tmp_path / "Collection" / "Part1" / "p1.exe").write_bytes(b"MZ")
    (tmp_path / "Empty").mkdir()
    (tmp_path / "Game").mkdir()
    _unity(tmp_path / "Game")
    got = sorted(Path(e.path).relative_to(tmp_path).as_posix() for e in library.folder_games([str(tmp_path)]))
    assert got == ["Collection/Part1", "Game", "GodotThing"]
    # добавили саму папку игры
    assert [Path(e.path).name for e in library.folder_games([str(tmp_path / "GodotThing")])] == ["GodotThing"]


def test_find_root_from_inner_or_outer_folder(tmp_path):
    """Вручную выбрали не корень игры: папку внутри (Game_Data, www, game) или папку над игрой."""
    from russificator import library
    u = tmp_path / "Unity Game"
    u.mkdir()
    _unity(u)
    assert library.find_root(u / "Game_Data" / "Managed") == u
    r = tmp_path / "VN"
    r.mkdir()
    _renpy(r)
    assert library.find_root(r / "game") == r
    m = tmp_path / "MV"
    m.mkdir()
    _mv(m)
    assert library.find_root(m / "www" / "data") == m
    lone = tmp_path / "Downloads"
    (lone / "Some Game").mkdir(parents=True)
    _unity(lone / "Some Game")
    assert library.find_root(lone) == lone / "Some Game"      # одна игра внутри — берём её
    assert library.find_root(tmp_path) is None                 # игр несколько — пусть выберет сам


def test_find_root_does_not_climb_into_a_game_holding_other_games(tmp_path):
    r"""Unity-игра распакована прямо в папку с другими играми (так было в «D:\game test»): выбор любой
    игры внутри не должен подменяться этой папкой."""
    games = tmp_path / "game test"
    games.mkdir()
    _unity(games, "EverybodyMustDie")
    mv = games / "Click Me"
    mv.mkdir()
    _mv(mv)
    vn = games / "Resident Lover"
    vn.mkdir()
    _renpy(vn)
    other = games / "Happy Cat"
    other.mkdir()
    _unity(other, "Happy Cat Tavern")
    assert library.find_root(mv) == mv
    assert library.find_root(mv / "www") == mv
    assert library.find_root(mv / "www" / "data") == mv
    assert library.find_root(vn / "game") == vn
    assert library.find_root(other) == other
    assert library.find_root(other / "Happy Cat Tavern_Data" / "Managed") == other
    assert library.find_root(games) == games                  # сама папка — тоже игра (EverybodyMustDie)


def test_registry_scan_does_not_hang_on_slow_disks(monkeypatch, tmp_path):
    """Issue #6: «Установлена в Windows» читалась 27 минут — папка на зависшем диске отвечает десятки секунд.
    Теперь сетевые пути пропускаются, а каждая папка проверяется не дольше нескольких секунд."""
    import time
    from russificator import library
    game = tmp_path / "Game"
    (game / "Game_Data").mkdir(parents=True)
    (game / "UnityPlayer.dll").write_bytes(b"x")
    slow = tmp_path / "Slow"
    slow.mkdir()
    entries = {"a": {"InstallLocation": str(slow), "DisplayName": "Slow"},
               "b": {"InstallLocation": r"\nas\games\X", "DisplayName": "Net"},
               "c": {"InstallLocation": str(game), "DisplayName": "Good Game"}}
    monkeypatch.setattr(library, "_reg_subkeys", lambda hive, sub: list(entries) if "WOW" not in sub and hive == "HKLM" else [])
    monkeypatch.setattr(library, "_reg_values", lambda hive, sub: entries[sub.rsplit("\\", 1)[-1]])
    monkeypatch.setattr(library, "_drives", lambda: [Path(str(tmp_path)[:3])])
    real = library._registry_engine

    def engine(p):
        if p == slow:
            time.sleep(5)                                      # «спящий» диск
        return real(p)
    monkeypatch.setattr(library, "_registry_engine", engine)
    monkeypatch.setattr(library, "REGISTRY_PATH_TIMEOUT", 0.3)
    t = time.monotonic()
    found = list(library.registry_games())
    assert time.monotonic() - t < 2
    assert [g.title for g in found] == ["Good Game"]


def _vdf_entry(index: str, name: str, exe: str, tag: str = "") -> bytes:
    """Запись shortcuts.vdf так, как её пишет Steam (двоичный VDF)."""
    import struct
    s = lambda k, v: b"\x01" + k.encode() + b"\x00" + v.encode() + b"\x00"   # noqa: E731
    i = lambda k, v: b"\x02" + k.encode() + b"\x00" + struct.pack("<i", v)   # noqa: E731
    tags = b"\x00tags\x00" + (s("0", tag) if tag else b"") + b"\x08"
    return (b"\x00" + index.encode() + b"\x00" + i("appid", -123456) + s("AppName", name) + s("Exe", f'"{exe}"')
            + s("StartDir", '"/x"') + s("icon", "") + i("IsHidden", 0) + i("LastPlayTime", 1700000000) + tags + b"\x08")


def test_steam_shortcut_added_without_touching_others(tmp_path):
    """Steam Deck: программа в библиотеке Steam (игровой режим). Чужие ярлыки (эмуляторы) остаются байт в байт,
    повторная установка обновляет свой ярлык, а не плодит второй; AppID — как считает Steam."""
    from russificator import steamdeck
    vdf = tmp_path / "shortcuts.vdf"
    original = b"\x00shortcuts\x00" + _vdf_entry("0", "RetroArch", "/usr/bin/retroarch", "favorite") + b"\x08\x08"
    vdf.write_bytes(original)
    assert steamdeck.dump(steamdeck.parse(original)) == original
    assert steamdeck.add_shortcut(vdf, "/home/deck/Applications/Russificator/Russificator", "/home/deck/Applications/Russificator") == "added"
    data = vdf.read_bytes()
    assert data.startswith(original[:-2]) and (tmp_path / "shortcuts.vdf.bak").read_bytes() == original
    root = steamdeck.parse(data)
    items = dict(steamdeck._get(root, "shortcuts"))
    assert set(items) == {"0", "1"} and steamdeck._get(items["1"], "AppName") == steamdeck.APP_NAME
    assert steamdeck.add_shortcut(vdf, "/home/deck/Applications/Russificator/Russificator", "/x") == "updated"
    assert len(steamdeck._get(steamdeck.parse(vdf.read_bytes()), "shortcuts")) == 2
    assert steamdeck.shortcut_appid('"/a"', "B") & 0x80000000
    vdf.write_bytes(b"\x00shortcuts\x00\x09broken")
    with pytest.raises(steamdeck.VdfError):
        steamdeck.add_shortcut(vdf, "/x/Russificator", "/x")
    assert vdf.read_bytes() == b"\x00shortcuts\x00\x09broken"                 # битый файл не тронут
    empty = tmp_path / "new" / "shortcuts.vdf"
    assert steamdeck.add_shortcut(empty, "/x/Russificator", "/x") == "added" and empty.is_file()


def test_linux_steam_library_and_appid(tmp_path, monkeypatch):
    """Linux и Steam Deck: Steam в ~/.local/share/Steam, игры — и на карте памяти (libraryfolders.vdf); AppID
    находится по папке игры (игру выбрали папкой)."""
    from russificator import library
    monkeypatch.setattr(library.sys, "platform", "linux")
    monkeypatch.setattr(library.Path, "home", classmethod(lambda cls: tmp_path))
    root = tmp_path / ".local" / "share" / "Steam"
    sd = tmp_path / "sdcard"
    for lib, appid, folder in ((root, "100", "Game One"), (sd, "200", "Game Two")):
        apps = lib / "steamapps"
        (apps / "common" / folder).mkdir(parents=True)
        (apps / f"appmanifest_{appid}.acf").write_text(
            f'"AppState"\n{{\n "appid" "{appid}"\n "name" "{folder}"\n "installdir" "{folder}"\n}}\n', encoding="utf-8")
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n "0" {{ "path" "{root}" }}\n "1" {{ "path" "{sd}" }}\n}}\n', encoding="utf-8")
    assert library.steam_root() == root.resolve()
    games = {g.title: g.appid for g in library.steam_games()}
    assert games == {"Game One": "100", "Game Two": "200"}
    assert library.steam_appid_for(sd / "steamapps" / "common" / "Game Two") == "200"
    assert library.steam_appid_for(tmp_path / "elsewhere") == ""
