"""The resolver for abbreviated UI words must not reject normal sentence endings."""
import pytest

from russificator.core.pipeline import Pipeline
from russificator.core.universal import Entry, EntryStatus, TextKind
from russificator.translation.length import abbreviated, was_trimmed
from russificator.translation.memory import TranslationMemory
from russificator.translation.service import TranslationService
from tests.test_typed_translation import Model, project


@pytest.mark.parametrize("source,translated", [
    ("{size=+2}空を見た。{/size}", "{size=+2}Он увидел небо.{/size}"),
    ("「いいえ。」", "«Нет.»"),
    ("『ここにいるの？』", "«Вы тут.»"),
    ("你在这里！", "Вы тут."),
    ("部屋に戻り、", "Я вернулся в дом."),
    ("窓を開けた，", "Открыли окно."),
    ('“Wait.”', '«Стой.»'),
])
def test_not_an_abbreviated_label(source, translated):
    assert not abbreviated(source, translated)
    assert not was_trimmed(source, translated)


@pytest.mark.parametrize("source,translated", [
    ("保存する", "Сохр."),
    ("『接続』", "Подкл. к сер."),
    ("Отчёт о перемещении работников", "Отчёт…"),
    ("In the quiet forest a silver fox ran away.", "В лесу…"),
])
def test_abbreviated_ui_and_real_truncation_are_still_detected(source, translated):
    assert was_trimmed(source, translated)


def test_ordinary_line_stays_in_project_and_memory(tmp_path):
    source = "雨が止んだ。"
    tr = "Дождя нет."
    m = Model()
    m.source_lang = "ja"
    old = project(tmp_path, Entry("a", source, TextKind.DIALOGUE, EntryStatus.APPROVED, tr), language="ja")
    old.save()
    merged = project(tmp_path, Entry("a", source, TextKind.DIALOGUE), language="ja")
    Pipeline(m)._merge_previous(merged, merged.work_dir)
    assert merged.entries[0].translation == tr
    other = project(tmp_path / "another", Entry("b", source, TextKind.DIALOGUE), language="ja")
    tm = TranslationMemory(tmp_path / "tm.db")
    try:
        tm.put_many(m.memory_ns(source), {(source, None): tr})
        stats = TranslationService(m, tm).run(other)
        assert stats.from_memory == 1
        assert other.entries[0].translation == tr
    finally:
        tm.close()
