"""Structured lists printed on the HUD have opaque, position-sensitive values."""
import shutil

import pytest

from russificator.core import package
from russificator.core.universal import Entry, EntryStatus, TranslationProject
from russificator.engines.unity import coverage, xunity
from russificator.translation import keys
from russificator.translation.live_server import LiveServer
from russificator.translation.service import TranslationService
from .test_command_tables import Engine, HEADER, TEXT
from .test_package import _export, _fake_unity, _fake_unity_russification, _home  # noqa: F401


@pytest.mark.parametrize("eol", ["\r\n", "\n"])
def test_opaque_hud_cells_never_pass_through_translator(eol, tmp_path):
    tail = eol + eol.join(["  M: PLM-472", "  N: SXQ-770", "  R: RXA-004", ""])
    src, good = HEADER + tail, TEXT[HEADER] + tail
    model = Engine()
    assert LiveServer(model).translate(src) == good
    assert model.sent == [HEADER]
    assert not keys.stale(src, good)
    assert keys.stale(src, good.replace("RXA", "РХА"))
    assert keys.stale(src, good.replace("M:", "М:"))
    model.sent.clear()
    project = TranslationProject(tmp_path / "game", "unity", tmp_path / "work")
    entry = Entry(id="hud", source=src)
    project.add_entry(entry)
    TranslationService(model).run(project)
    assert entry.translation == good
    assert model.sent == [HEADER]


def test_pipeline_rescue_rejects_mangled_labels(tmp_path):
    model = Engine(broken=True)
    project = TranslationProject(tmp_path / "game", "unity", tmp_path / "work")
    entry = Entry(id="hud", source=HEADER + "\nD: MT17Z\nE: UU29V")
    project.add_entry(entry)
    TranslationService(model).run(project)
    assert entry.status == EntryStatus.FAILED


BOARD = "Каналы:\nM: HJYXWQ\nR: DGHVQX\nZ: BTXXGK\n"
BROKEN = BOARD.replace("R: DGHVQX", "Р: ДГХВКС")


def test_recognize_pretranslated_header_among_long_values():
    model = Engine()
    assert LiveServer(model).translate(BOARD) == BOARD
    assert not model.sent and keys.stale(BOARD, BROKEN)


def test_answers_and_spoken_lines_are_still_translatable():
    for choices in ("Season:\nA: AUTUMN\nB: SPRING\nC: SUMMER", "Choose:\nX: YES\nY: NO",
                    "Captain:\nA: Where is the map?\nB: Here it is.", "Result:\nT: FINISHED"):
        parts = keys.plan(choices)
        assert not parts or any(":" in s and s != choices.splitlines()[0] for s in keys.to_translate(parts))


def test_offline_cache_keeps_unrelated_rows_without_exporting_broken_ids(tmp_path):
    source, copy = tmp_path / "Fake", tmp_path / "test"
    _fake_unity(source)
    shutil.copytree(source, copy)
    _fake_unity_russification(source, tmp_path)
    cache = source / coverage.LIVE_FILE
    text = f"// Cache\n{xunity.encode(BOARD)}={xunity.encode(BROKEN)}\nThe river=Река\n"
    cache.write_text(text, "utf-8")
    before = cache.read_bytes()
    pkg = package.open_package(_export(source, tmp_path / "archives"))
    try:
        assert any("идентификатор" in n.lower() for n in pkg.info["notes"])
        package.install_package(pkg, copy)
    finally:
        pkg.close()
    assert cache.read_bytes() == before
    exported = (copy / coverage.LIVE_FILE).read_text("utf8")
    assert "The river=Река" in exported and "// Cache" in exported
    assert xunity.encode(BROKEN) not in exported
    assert xunity.encode(BOARD) in exported
