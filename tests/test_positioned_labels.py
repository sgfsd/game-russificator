"""Only the engine knows whether a translated, positioned label is wider."""
import pytest

from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.engines.renpy import plugin
from tests.test_engines import _run_hook


@pytest.mark.parametrize("source,translation", [
    ("Ring the bell", "Нажми звонок"),
    ("{b}Way out{/b}", "{b}Уходи{/b}"),
])
def test_shorter_label_can_be_physically_wider(tmp_path, source, translation):
    e = Entry("line", source, TextKind.UI, EntryStatus.APPROVED, translation)
    table = plugin.build_table([e])
    table[plugin.META_KEY] = plugin.display_metadata([e], table)
    ns, _, _, Text = _run_hook(tmp_path, table)

    def measure(self, *args):
        return (100 if ns["_ru_measure"][0] else 122), 20

    Text.size = measure
    widget = Text(source)
    # Ordinary boxes still decide their own width.
    assert widget.render(1600, 900, 0, 0).width == 122
    widget.style.xpos, widget.style.ypos = 70, 45
    assert widget.render(1600, 900, 0, 0).width == pytest.approx(100)
    ns["_ru_on"][0] = False
    assert widget.render(1600, 900, 0, 0).width == 122


@pytest.mark.parametrize("kind,src,tr", [
    (TextKind.DIALOGUE, "Take a seat", "Садись"),
    (TextKind.UI, "Read [name]", "О [name]"),
    (TextKind.UI, "Left\nRight", "Да\nНет"),
    (TextKind.UI, "Code", "Code"),
])
def test_positional_hint_excludes_dialogue_dynamic_and_multiline_controls(kind, src, tr):
    e = Entry("line", src, kind, EntryStatus.APPROVED, tr)
    assert src not in plugin.display_metadata([e], plugin.build_table([e])).get("positioned", [])
