"""Command signatures are executable examples, only descriptions are prose."""
import pytest

from russificator.core.universal import Entry, EntryStatus, TranslationProject
from russificator.translation import keys
from russificator.translation.base import Translator
from russificator.translation.live_server import LiveServer
from russificator.translation.service import TranslationService


HEADER = "Supported inputs:"
ROWS = [
    ("  list             ", "show the devices"),
    ("  select(id)       ", "pick a device"),
    ("  set(??-???:??)   ", "write current time"),
]
TEXT = dict(zip([HEADER] + [t for _, t in ROWS],
                ["Возможные команды:", "показать устройства", "выбрать устройство", "записать текущее время"]))


def listing(lines, ending="\n", translated=False):
    return ending + ending.join(p + (TEXT[t] if translated else t) for p, t in lines) + ending


FULL = [("", HEADER), *ROWS]


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_command_table_keeps_blank_lines_order_indent_and_signatures(ending):
    source = listing(FULL, ending)
    parts = keys.plan(source)
    assert keys.to_translate(parts) == list(TEXT)
    expected = listing(FULL, ending, True)
    assert keys.assemble(parts, TEXT) == expected
    assert not keys.stale(source, expected)
    assert keys.stale(source, expected.replace("select", "выбрать"))
    assert keys.stale(source, expected.replace("???", "??"))
    assert keys.stale(source, expected.replace("  ", " ", 1))
    assert keys.stale(source, listing(FULL[::-1], ending, True))
    assert keys.stale(source, expected.replace("\n", " "))
    assert keys.assemble(parts, {**TEXT, HEADER: "Ввод\nВывод"}) is None


@pytest.mark.parametrize("prefix,label", ROWS)
@pytest.mark.parametrize("slot", ["", "{2}"])
def test_individual_template_row_is_not_translated_as_column_titles(prefix, label, slot):
    source = slot + prefix + label + "\n"
    parts = keys.plan(source)
    assert keys.to_translate(parts) == [label]
    assert keys.assemble(parts, TEXT) == slot + prefix + TEXT[label] + "\n"
    assert keys.stale(source, "подмена" + source)


@pytest.mark.parametrize("source", ["age      height", "  health    stamina", "City           Level\n",
                                     "  Time to leave         day one\n"])
def test_plain_columns_remain_translatable(source):
    assert len(keys.to_translate(keys.plan(source))) == 2


class Engine(Translator):
    title = "column-test"
    cache_id = "column-test"
    max_batch_items = 30
    max_batch_chars = 2048

    def __init__(self, broken=False):
        self.broken = broken
        self.sent = []

    def translate(self, entries, glossary):
        self.sent.extend(e.source for e in entries)
        return {e.id: TEXT.get(e.source, "сломано") for e in entries if not self.broken or "(" in e.source}


def test_live_translates_only_descriptions():
    model = Engine()
    assert LiveServer(model).translate(listing(FULL)) == listing(FULL, translated=True)
    assert model.sent == list(TEXT)


@pytest.mark.parametrize("broken", [True, False])
def test_batch_or_rescue_never_approves_modified_commands(tmp_path, broken):
    model = Engine(broken)
    project = TranslationProject(tmp_path / "game", "unity", tmp_path / "work")
    entry = Entry(id="hint", source=listing(FULL))
    project.add_entry(entry)
    TranslationService(model).run(project)
    if broken:
        assert entry.status == EntryStatus.FAILED
    else:
        assert entry.translation == listing(FULL, translated=True)
        assert set(model.sent) == set(TEXT)


def test_command_appends_do_not_steal_the_previous_line_break():
    from russificator.engines.unity import xunity
    more = "{3}  set(slot)            assign a slot\n"
    assert not xunity.template_rules({more: "{3}  set(slot)            назначить слот\n"})
    # Normal string composition must keep working.
    assert xunity.template_rules({"{3} lives left\n": "Осталось жизней: {3}\n"})


@pytest.mark.parametrize(("lines", "preserve"), [
    (["{3}  write(slot)     save to a slot\n", "  list          show all files\n"], True),
    (["  read(id)        open the slot\n  stop          stop reading\n"], True),
    (["Garden\nof dreams", "  apples           fruit\n", "Min     Max"], False),
    (["position(x)    is undefined", "    chapter two        - dramatic ending"], False),
])
def test_whitespace_policy_is_selected_from_structural_evidence(lines, preserve, tmp_path):
    from types import SimpleNamespace
    from russificator.core.backup import GameBackup
    from russificator.engines.unity import xunity

    root = tmp_path / "sample"
    root.mkdir()
    game = SimpleNamespace(root=root, backend="mono", data=root / "sample_Data")
    backup = GameBackup(root)
    xunity.write_config(game, backup, live=True, tmp_font=None, text_sources=lines)
    cfg = (root / "BepInEx/config/AutoTranslatorConfig.ini").read_text(encoding="utf-8")
    assert f"IgnoreWhitespaceInDialogue={not preserve}\n" in cfg
    assert "IgnoreWhitespaceInNGUI=True" in cfg


def test_monospace_columns_only_borrow_required_space_across_aligned_rows():
    from russificator.translation.keys import fit_command_columns

    original = "Commands:\r\n  fly                take off\r\n  go(x,y)            move to a position\r\n"
    target = "Действия:\r\n  fly                начать полёт\r\n  go(x,y)            переместиться на клетку\r\n"
    expected = "Действия:\r\n  fly           начать полёт\r\n  go(x,y)       переместиться на клетку\r\n"
    result = fit_command_columns(original, target)
    assert result == expected
    assert fit_command_columns(original, result) == result
    assert max(map(len, result.splitlines())) == max(map(len, original.splitlines()))


def test_monospace_cannot_discard_a_word_or_signature_to_fit():
    from russificator.translation.keys import fit_command_columns

    original = "list()     show\ntake(n)    carry\n"
    target = "list()     показать все объекты\ntake(n)    подобрать объекты\n"
    result = fit_command_columns(original, target)
    assert result == "list()    показать все объекты\ntake(n)   подобрать объекты\n"


def test_monospace_preserves_a_short_table_and_ambiguous_alignment():
    from russificator.translation.keys import fit_command_columns

    for original, target in [
        ("load(n)    see the current save\nquit       stop the game", "load(n)    загрузка\nquit       выход"),
        ("look      find\njump      jump", "look      осмотреться\njump      подпрыгнуть"),
        ("look      find\njump(n)   jump", "look      осмотреться\njump(m)   подпрыгнуть"),
        ("look   find\njump(n)   jump", "look   осмотреться\njump(n)   подпрыгнуть"),
        ("look      find\njump(n)   jump", "look      осмотреться\njump(n)     подпрыгнуть"),
        ("jump(n)   jump", "jump(n)   подпрыгнуть"),
        ("look\tfind\njump(n)\tjump", "look\tосмотреться\njump(n)\tподпрыгнуть"),
    ]:
        assert fit_command_columns(original, target) == target


def test_output_width_applies_to_live_and_unity_text_not_to_stored_content(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from russificator.engines.unity import xunity

    original = "  fly                take off\n  go(x,y)            move to a position\n"
    target = "  fly                начать полёт\n  go(x,y)            переместиться на клетку\n"
    expected = "  fly           начать полёт\n  go(x,y)       переместиться на клетку\n"
    monkeypatch.setitem(TEXT, "take off", "начать полёт")
    monkeypatch.setitem(TEXT, "move to a position", "переместиться на клетку")
    assert LiveServer(Engine()).translate(original) == expected
    pairs = {original: target}
    saved = []
    backup = SimpleNamespace(track_new=lambda _: None, write_text=lambda path, content, *args, **kw: saved.append(content))
    xunity.write_translations(SimpleNamespace(root=tmp_path), backup, pairs)
    assert xunity.encode(original) + "=" + xunity.encode(expected) in saved[0]
    assert pairs == {original: target}
    assert not keys.commands_changed(original, target)
