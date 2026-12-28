"""Ren'Py: сценарий не на английском, а в game/tl/english — готовый английский (Fatal Twelve, issue #16)."""

import pickle
import sys
import types
import zlib

import pytest

from russificator.core.universal import EntryStatus, TranslationProject
from russificator.engines.renpy import layers


@pytest.fixture
def fake_renpy(monkeypatch):
    """Классы renpy.ast, чтобы собрать .rpyc так же, как его пишет Ren'Py (pickle дерева операторов)."""
    renpy = types.ModuleType("renpy")
    ast = types.ModuleType("renpy.ast")
    classes = {}
    for name in ("Translate", "TranslateString", "Say", "TranslateSay", "Label", "Menu"):
        cls = type(name, (), {})
        cls.__module__ = "renpy.ast"
        cls.__qualname__ = name
        setattr(ast, name, cls)
        classes[name] = cls
    renpy.ast = ast
    monkeypatch.setitem(sys.modules, "renpy", renpy)
    monkeypatch.setitem(sys.modules, "renpy.ast", ast)

    def node(cls_name, **attrs):
        n = classes[cls_name]()
        n.__dict__.update(attrs)
        return n
    return node


def _rpyc(stmts) -> bytes:
    return zlib.compress(pickle.dumps(({"version": 5003000}, stmts), protocol=2))


def _game(tmp_path, node, with_layer=True):
    root = tmp_path / "Fatal"
    game = root / "game"
    (root / "renpy").mkdir(parents=True)
    game.mkdir()
    lines = [("start_0001", "e", "こんにちは。今日はいい天気ですね。"), ("start_0002", None, "彼女は静かに窓の外を見ていた。"),
             ("start_0003", "e", "行こう、もう時間がない。")]
    main = [node("Label", name="start", block=[
        node("Translate", identifier=i, language=None, block=[node("Say", who=w, what=t, linenumber=n + 1)],
             linenumber=n + 1) for n, (i, w, t) in enumerate(lines)])]
    (game / "script.rpyc").write_bytes(_rpyc(main))
    if with_layer:
        english = ["Hello. Nice weather today, isn't it?", "She was quietly looking out of the window.",
                   "Let's go, we're out of time."]
        tl = [node("Translate", identifier=i, language="english",
                   block=[node("Say", who=w, what=en, linenumber=1)], linenumber=1)
              for (i, w, _), en in zip(lines, english)]
        tl.append(node("TranslateString", language="english", old="はい", new="Yes", linenumber=1))
        (game / "tl" / "english").mkdir(parents=True)
        (game / "tl" / "english" / "script.rpyc").write_bytes(_rpyc(tl))
    return root


def test_layer_from_rpyc_pairs_lines_by_identifier(tmp_path, fake_renpy):
    root = _game(tmp_path, fake_renpy)
    from russificator.engines.renpy import rpyc
    main = rpyc.load_rpyc((root / "game" / "script.rpyc").read_bytes())
    blocks = layers.translate_blocks(main, None)
    assert blocks["start_0002"] == ["彼女は静かに窓の外を見ていた。"]
    tl = layers.read_layers([("tl/english/script.rpyc", (root / "game" / "tl" / "english" / "script.rpyc").read_bytes)])
    assert tl["english"].lines["start_0002"] == ["She was quietly looking out of the window."]
    assert tl["english"].strings == {"はい": "Yes"}


def test_layer_from_rpy_source():
    layer = layers.Layer("english")
    layers.parse_rpy('''# game/script.rpy:10
translate english start_0001:

    # e "こんにちは。"
    e "Hello there."

translate english strings:

    # game/screens.rpy:5
    old "はい"
    new "Yes"
''', layer)
    assert layer.lines == {"start_0001": ["Hello there."]} and layer.strings == {"はい": "Yes"}


def test_renpy_translates_from_english_layer_and_keys_both(tmp_path, fake_renpy):
    from russificator.core.backup import GameBackup
    from russificator.engines.renpy.plugin import RenPyPlugin, build_table
    root = _game(tmp_path, fake_renpy)
    plugin = RenPyPlugin()
    assert plugin.detect(root).confidence > 0
    proj = TranslationProject(root, "renpy", tmp_path / "work")
    proj.backup = GameBackup(root)
    res = plugin.extract(root, proj)
    by_orig = {(e.notes or {}).get("orig"): e for e in proj.entries}
    e = by_orig["彼女は静かに窓の外を見ていた。"]
    assert e.source == "She was quietly looking out of the window."
    assert any("tl/english" in w for w in res.warnings)
    for x in proj.entries:
        x.translation, x.status = "RU " + x.source, EntryStatus.TRANSLATED
    table = build_table(proj.entries)
    ru = "RU She was quietly looking out of the window."
    assert table["She was quietly looking out of the window."] == ru     # игра на английском
    assert table["彼女は静かに窓の外を見ていた。"] == ru                     # игра на японском


def test_renpy_without_layer_keeps_script_text(tmp_path, fake_renpy):
    from russificator.core.backup import GameBackup
    from russificator.engines.renpy.plugin import RenPyPlugin
    root = _game(tmp_path, fake_renpy, with_layer=False)
    plugin = RenPyPlugin()
    plugin.detect(root)
    proj = TranslationProject(root, "renpy", tmp_path / "work")
    proj.backup = GameBackup(root)
    plugin.extract(root, proj)
    assert "彼女は静かに窓の外を見ていた。" in {e.source for e in proj.entries}
    assert not any((e.notes or {}).get("orig") for e in proj.entries)


_RU_TL = """\ufeff# TODO: Translation updated at 2024-05-17 03:26

# game/script.rpy:3
translate ru start_1a2b3c4d:

    # e "Hello there."
    e "Привет."

# game/script.rpy:4
translate ru start_5e6f7a8b:

    # "The door creaks."
    "The door creaks."

translate ru strings:

    # game/screens.rpy:10
    old "Start"
    new "Начать"
"""


def test_rpy_layer_pairs_from_original_comments():
    """Исходник tl/*.rpy, записанный Ren'Py, держит оригинал реплики в комментарии — пары находятся
    и без скомпилированного сценария."""
    from russificator.engines.renpy import layers
    layer = layers.Layer("ru")
    layers.parse_rpy(_RU_TL, layer)
    assert layer.pairs["Hello there."] == "Привет."
    assert layer.strings["Start"] == "Начать"
    assert layers.is_russian("ru") and layers.is_russian("Russian") and layers.is_russian("ru_RU")
    assert not layers.is_russian("rumanian") and not layers.is_russian("english")


def test_official_russian_translation_is_used(tmp_path):
    """Katawa Shoujo: Re-Engineered — в игре полный русский перевод tl/ru, а программа переводила всё машиной:
    теперь готовые строки берутся как есть, а машине остаётся только недостающее."""
    from russificator.core.backup import GameBackup
    from russificator.engines.renpy.plugin import RenPyPlugin
    game = tmp_path / "Novel" / "game"
    (game / "tl" / "ru").mkdir(parents=True)
    (game / "script.rpy").write_text(
        'define e = Character("Eileen")\n\nlabel start:\n    e "Hello there."\n    "The door creaks."\n'
        '    "A cold wind blows through the hall."\n    return\n', encoding="utf-8")
    (game / "tl" / "ru" / "script.rpy").write_text(_RU_TL, encoding="utf-8")
    root = game.parent
    plugin = RenPyPlugin()
    assert plugin.detect(root).confidence > 0
    proj = TranslationProject(root, "renpy", tmp_path / "work")
    proj.backup = GameBackup(root)
    res = plugin.extract(root, proj)
    by_src = {e.source: e for e in proj.entries}
    hello = by_src["Hello there."]
    assert hello.translation == "Привет." and hello.status == EntryStatus.APPROVED
    assert hello.notes.get("official") == "tl/ru"
    assert not by_src["The door creaks."].translation              # в слое не переведено — переведёт программа
    assert not by_src["A cold wind blows through the hall."].translation
    assert any("официальный русский перевод" in w for w in res.warnings)
