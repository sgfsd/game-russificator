"""Настройки: два процесса (окно программы и трей живого перевода) не затирают изменения друг друга."""

from __future__ import annotations

import json

from russificator import paths, settings


def test_save_keeps_changes_of_other_process(tmp_path, monkeypatch):
    monkeypatch.setenv("RUSSIFICATOR_HOME", str(tmp_path))
    paths.set_home(None)
    window = settings.load()                      # окно программы
    tray = settings.load()                        # «другой процесс»
    tray["live_never"] = ["C:/Games/bad.exe"]
    settings.save(tray)
    window["mode"] = "cloud"
    settings.save(window)                         # окно не знает о live_never — но и не затирает
    disk = json.loads(paths.settings_file().read_text(encoding="utf-8"))
    assert disk["mode"] == "cloud" and disk["live_never"] == ["C:/Games/bad.exe"]
    assert window["live_never"] == ["C:/Games/bad.exe"]          # словарь окна обновился
    window["live_never"] = []                     # своё изменение важнее
    settings.save(window)
    assert settings.read()["live_never"] == []
    assert not list(tmp_path.glob("*.tmp"))


def _old_install(root, with_work=True):
    data = root / "Russificator" / "RussificatorData"
    (data / "projects" / "Game-1").mkdir(parents=True)
    (data / "cache").mkdir()
    (data / "models").mkdir()
    if with_work:
        (data / "projects" / "Game-1" / "project.json").write_text("{}", encoding="utf-8")
        (data / "cache" / "translations.db").write_bytes(b"db")
    (data / "models" / "gemma.gguf").write_bytes(b"model")
    (data / "settings.json").write_text(json.dumps({"mode": "local"}), encoding="utf-8")
    return data


def test_new_version_takes_data_of_the_old_one(tmp_path, monkeypatch):
    """Issue #8: новая версия, распакованная в новую папку, стартовала с пустыми данными — игры переводились
    заново, модели качались ещё раз. Теперь она забирает папку данных прошлой версии."""
    from russificator import migrate
    old = _old_install(tmp_path / "Downloads" / "Russificator-win64")
    new = tmp_path / "Downloads" / "Russificator-win64 (1)" / "Russificator" / "RussificatorData"
    (new / "logs").mkdir(parents=True)
    (new / "logs" / "russificator.log").write_text("new", encoding="utf-8")
    monkeypatch.setattr(paths, "_default_home", lambda: new)
    monkeypatch.setattr(migrate, "registry_file", lambda: tmp_path / "Local" / "GameRussificator" / "homes.json")
    monkeypatch.setattr(migrate, "_roots", lambda current: [(current.parent.parent.parent, 3)])
    msg = migrate.run(force=True)
    assert msg and "прошлой версии" in msg
    assert (new / "cache" / "translations.db").read_bytes() == b"db"
    assert (new / "projects" / "Game-1" / "project.json").is_file()
    assert (new / "models" / "gemma.gguf").read_bytes() == b"model"
    assert json.loads((new / "settings.json").read_text(encoding="utf-8"))["mode"] == "local"
    assert (new / "logs" / "russificator.log").read_text(encoding="utf-8") == "new"
    assert not (old / "cache" / "translations.db").exists() and (old / "Данные перенесены.txt").is_file()
    assert json.loads(migrate.registry_file().read_text(encoding="utf-8")) == [str(new.resolve())]
    assert migrate.run(force=True) is None                   # второй запуск: данные уже свои


def test_migration_skips_empty_old_copies_and_registered_homes_win(tmp_path, monkeypatch):
    from russificator import migrate
    _old_install(tmp_path / "a", with_work=False)            # прошлая копия без работы — нечего брать
    new = tmp_path / "b" / "Russificator" / "RussificatorData"
    new.mkdir(parents=True)
    monkeypatch.setattr(paths, "_default_home", lambda: new)
    monkeypatch.setattr(migrate, "registry_file", lambda: tmp_path / "Local" / "homes.json")
    monkeypatch.setattr(migrate, "_roots", lambda current: [(tmp_path, 3)])
    assert migrate.run(force=True) is None
    far = _old_install(tmp_path / "elsewhere" / "deep" / "deeper" / "x")   # глубже поиска, но в списке
    migrate.register(far)
    assert migrate.run(force=True) and (new / "cache" / "translations.db").is_file()


def test_migration_does_nothing_when_run_from_sources(monkeypatch):
    from russificator import migrate
    monkeypatch.delenv("RUSSIFICATOR_HOME", raising=False)
    monkeypatch.setattr(paths, "is_frozen", lambda: False)
    monkeypatch.setattr(migrate, "candidates", lambda current: (_ for _ in ()).throw(AssertionError("search")))
    assert migrate.run() is None
