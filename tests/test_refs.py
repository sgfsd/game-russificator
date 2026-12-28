"""Ссылки (строки, по которым игра ищет) не вписываются в данные игры вслепую — класс поломок «игра
перестала работать после русификации» (HARMA, Third Crisis, Symphony of the Serpent)."""

import json

from russificator.core.universal import Entry, EntryStatus
from russificator.translation import refs
from russificator.translation.filters import identifier_list, looks_technical

from tests.test_engines import _translate_all, mv_game  # noqa: F401 — фикстура игры MV


def test_identifier_list():
    assert identifier_list("MainAttack, Fury, HealBan")            # HARMA: список способностей
    assert identifier_list("sword_01;shield_02")
    assert identifier_list("Item1, Item2")
    assert looks_technical("MainAttack, Fury, HealBan")
    for text in ("Red, Green, Blue", "Yes, No", "WorkBench, FireBall", "McDonald, Smith, Jones",
                 "Attack, Defend, Flee", "Hello, world", "HP, MP"):
        assert not identifier_list(text), text


def test_guard_marks_only_matching_entries():
    r = refs.Refs()
    r.add(" Neon District ", refs.NAME)
    r.add("Open the door", refs.CODE)
    r.add("x" * 400, refs.KEY)                       # длинные строки ссылками не бывают
    es = [Entry(id=str(i), source=s) for i, s in enumerate(["Neon District", "Open the door", "Hello there",
                                                             "x" * 400])]
    assert refs.guard(es, r, skip=lambda e: e.id == "1") == 1
    assert es[0].notes["ref"] == refs.NAME
    assert "ref" not in es[1].notes and "ref" not in es[2].notes and "ref" not in es[3].notes
    assert refs.protected(es) == {"Neon District": refs.NAME}


def test_unity_key_fields_and_code_become_refs():
    from russificator.engines.unity import extract
    col = extract._Collector()
    extract._walk_strings({"targetScene": "Neon Nights Club", "questId": "Find the lost key",
                           "displayName": "Rusty Old Sword", "description": "A sword that saw better days.",
                           "allowed": ["MainAttack", "Fury"]}, col, "level1", 0)
    assert col.refs.kind("Neon Nights Club") == refs.KEY
    assert col.refs.kind("Find the lost key") == refs.KEY
    assert "Rusty Old Sword" not in col.refs                 # название для экрана — не ключ
    assert "A sword that saw better days." not in col.refs


def test_unity_direct_skips_refs_in_unknown_places_but_not_in_localization():
    from russificator.engines.unity import direct
    full = {"Open the heavy door": "Открыть тяжёлую дверь", "Start": "Начать",
            "The gate is sealed tight.": "Ворота наглухо закрыты."}
    protected = {"Open the heavy door": refs.CODE, "Start": refs.CODE}
    generic = {s: t for s, t in full.items() if s not in protected}
    phrases = direct.phrase_map(generic)
    # поле с незнакомым именем: ссылка остаётся как есть, обычная фраза переводится
    obj = {"prompt": "Open the heavy door", "hint": "The gate is sealed tight."}
    assert direct.patch_tree(obj, full, phrases, ui=full, generic=generic) == 1
    assert obj == {"prompt": "Open the heavy door", "hint": "Ворота наглухо закрыты."}
    # надпись компонента, совпавшая с кодом: при работающем XUnity в файлы не пишется
    ugui = {"m_Text": "Start", "m_FontData": {}}
    ui = {s: t for s, t in full.items() if protected.get(s) != refs.CODE}
    assert direct.patch_tree(ugui, full, phrases, ui=ui, generic=generic) == 0 and ugui["m_Text"] == "Start"
    assert direct.patch_tree(ugui, full, phrases, ui=full, generic=generic) == 1   # без XUnity — пишется
    # таблица локализации хранит ключ отдельно: перевод пишется и для ссылки
    i2 = {"mSource": {"mLanguages": [{"Name": "English", "Code": "en"}],
                      "mTerms": [{"Term": "door", "Languages": ["Open the heavy door"]}]}}
    assert direct.patch_tree(i2, full, phrases, ui=ui, generic=generic) == 1
    assert i2["mSource"]["mTerms"][0]["Languages"] == ["Открыть тяжёлую дверь"]


def test_unity_json_keeps_key_fields():
    from russificator.engines.unity import direct
    src, tr = "Neon Nights Club entrance", "Вход в клуб «Неоновые ночи»"
    new, n = direct.patch_document(json.dumps({"sceneId": src, "line": src}), {src: tr})
    data = json.loads(new)
    assert n == 1 and data == {"sceneId": src, "line": tr}


def test_rpgmaker_lookup_strings_stay_in_data_and_go_to_dictionary(mv_game):  # noqa: F811
    from russificator.core.backup import GameBackup
    from russificator.core.universal import TranslationProject
    from russificator.engines.rpgmaker import display, layout
    from russificator.engines.rpgmaker.plugin import RPGMakerPlugin
    base = mv_game / "www"
    items = [None, {"id": 1, "name": "Potion", "description": "Heals.", "note": ""},
             {"id": 2, "name": "Old Key", "description": "Opens the old gate.", "note": ""},
             {"id": 3, "name": "Herb", "description": "A bitter herb.", "note": "<Ingredient: Potion, 2>"}]
    (base / "data" / "Items.json").write_text(json.dumps(items), encoding="utf-8")
    (base / "js" / "plugins").mkdir()
    (base / "js" / "plugins" / "Gate.js").write_text(
        'if ($gameParty.hasItem($dataItems.find(i => i && i.name === "Old Key"))) { open(); }', encoding="utf-8")
    (base / "js" / "plugins.js").write_text(
        'var $plugins =\n[\n{"name":"Gate","status":true,"description":"","parameters":{}}\n];\n', encoding="utf-8")

    plugin = RPGMakerPlugin()
    assert plugin.detect(mv_game).confidence > 0
    proj = TranslationProject(mv_game, "rpgmaker", mv_game.parent / "work")
    proj.backup = GameBackup(mv_game)
    plugin.extract(mv_game, proj)
    marked = {e.source for e in proj.entries if (e.notes or {}).get("ref")}
    assert {"Potion", "Old Key"} <= marked and "Herb" not in marked
    _translate_all(proj)
    plugin.inject(mv_game, proj)
    data = json.loads((base / "data" / "Items.json").read_text(encoding="utf-8"))
    assert [r["name"] for r in data[1:]] == ["Potion", "Old Key", "RU Herb"]   # плагин найдёт свои предметы
    assert data[2]["description"] == "RU Opens the old gate."
    words = json.loads((base / "js" / "plugins" / display.DICT_FILE).read_text(encoding="utf-8"))["d"]
    assert words["Potion"] == "RU Potion" and words["Old Key"] == "RU Old Key"  # на экране — по-русски
    msgs = (base / "data" / "Map001.json").read_text(encoding="utf-8")
    assert "RU Hello" in msgs                                                   # реплики — как прежде
    assert layout.plugin_list((base / "js" / "plugins.js").read_text(encoding="utf-8"))[0]["name"] == "Gate"


def test_rpgmaker_safe_mode_writes_only_messages(mv_game):  # noqa: F811
    from russificator.core.backup import GameBackup
    from russificator.core.universal import TranslationProject
    from russificator.engines.rpgmaker import display
    from russificator.engines.rpgmaker.plugin import RPGMakerPlugin
    plugin = RPGMakerPlugin()
    plugin.detect(mv_game)
    proj = TranslationProject(mv_game, "rpgmaker", mv_game.parent / "work")
    proj.backup = GameBackup(mv_game)
    proj.meta["safe_mode"] = True
    plugin.extract(mv_game, proj)
    _translate_all(proj)
    (mv_game / "www" / "js" / "plugins").mkdir(exist_ok=True)
    (mv_game / "www" / "js" / "plugins.js").write_text("var $plugins =\n[\n];\n", encoding="utf-8")
    plugin.inject(mv_game, proj)
    base = mv_game / "www"
    items = json.loads((base / "data" / "Items.json").read_text(encoding="utf-8"))
    assert items[1]["name"] == "Potion" and items[1]["description"] == "Heals."
    assert "RU Hello" in (base / "data" / "Map001.json").read_text(encoding="utf-8")
    words = json.loads((base / "js" / "plugins" / display.DICT_FILE).read_text(encoding="utf-8"))["d"]
    assert words["Potion"] == "RU Potion" and words["Heals."] == "RU Heals."
    assert all(e.status != EntryStatus.FAILED for e in proj.entries)


def test_js_lookup_literals_stay_out_of_display_dictionary():
    """Настоящая игра (Alone, RPG Maker MZ): в словарь показа шли имена параметров плагинов
    (``parameters['Kill Switch']``), ветки ``case 'CIRCLE':`` и сравнения — их никто не показывает."""
    from russificator.engines.rpgmaker.display import js_strings
    code = ("let a = parameters['Kill Switch'] || 'None'; Imported[\"Shaking Text\"] = 1;\n"
            "switch (x) { case 'CIRCLE': break; } if (m === \"Above\") {} if (\"Left\" !== m) {}\n"
            "var p = PluginManager.parameters(\"MyPlugin\"); var arr = [\"Only one\"];\n"
            "$gameMessage.add(\"Hello there!\"); var t = x ? \"Yes\" : \"No\"; o = {key: \"Shown text\"};")
    assert js_strings(code) == ["None", "Only one", "Hello there!", "Yes", "No", "Shown text"]


def test_folder_paths_are_not_text():
    """IL2CPP без структуры объекта (Mortar Mortar): пути TextMeshPro к папкам Resources ушли в перевод."""
    from russificator.translation.filters import looks_technical
    for s in ("Color Gradient Presets/", "Fonts & Materials/", "Sprite Assets/", "UI/Panels/"):
        assert looks_technical(s), s
    for s in ("\\o/", "Save/Load", "Yes/No", "HP 5/"):
        assert not looks_technical(s), s
