"""Ensure named products retain their identity unless translated intentionally."""
import pytest

from russificator.core.universal import EntryStatus, TranslationProject
from russificator.engines.renpy import rpy_parse, rpyc
from russificator.engines.renpy.plugin import RenPyPlugin, build_table
from russificator.translation.service import TranslationService
from tests.test_typed_translation import Model


def labels(tmp_path, source):
    texts, names = rpy_parse.extract_texts(source, "options.rpy")
    p = TranslationProject(tmp_path / "game", "renpy", tmp_path / "work")
    p.entries = RenPyPlugin()._entries(texts, names)
    return p


@pytest.mark.parametrize("literal", ['_("Spring Valley")', '"Spring Valley"'])
def test_identity_is_visible_in_extraction_but_not_machine_translated(tmp_path, literal):
    p = labels(tmp_path, f'define config.name = {literal}\ndefine other = _("Normal Label")')
    title, label = p.entries
    assert title.notes["product_identity"] == "config.name"
    title.status = EntryStatus.APPROVED
    title.translation = "Устаревший ответ модели"
    TranslationService(Model()).run(p)
    assert title.status == EntryStatus.SKIPPED and not title.translation
    assert label.translation == "Машинный вариант"
    assert "Spring Valley" not in build_table(p.entries)


def test_official_manual_or_forced_title_wins(tmp_path):
    for flag in ("edited", "official", "forced"):
        p = labels(tmp_path, 'define config.name = _("Spring Valley")')
        title = p.entries[0]
        if flag == "forced":
            p.forced_glossary[title.source] = "Весенняя долина"
        else:
            title.status = EntryStatus.APPROVED
            title.translation = "Весенняя долина"
            title.notes[flag] = True
        TranslationService(Model()).run(p)
        assert build_table(p.entries) == {"Spring Valley": "Весенняя долина"}


def test_rpyc_identity_not_confused_with_python_label():
    Define = type("Define", (rpyc._Stub,), {"_cls": "renpy.ast.Define"})
    node = Define()
    node.linenumber = 5
    node.code = type("PyCode", (rpyc._Stub,), {"_cls": "renpy.ast.PyCode"})()
    node.code.source = '_("Spring Valley")'
    node.store = "store.config"
    node.varname = "name"
    found, _ = rpyc.extract_texts([node], "options.rpy")
    assert [(e.text, e.identity) for e in found] == [("Spring Valley", "config.name")]
    node.store = "store.other"
    found, _ = rpyc.extract_texts([node], "options.rpy")
    assert not any(getattr(e, "identity", "") for e in found)
