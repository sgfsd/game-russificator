"""RPG Maker hard layout breaks must survive translation, including older flattened cache entries."""
import pytest

from russificator.engines.rpgmaker import layout, mv_mz


@pytest.mark.parametrize('wait', [r'\!', r'\.', r'\|', r'\^', r'\|\.', r'\!\!'])
def test_preserve_separate_wait_row_in_extraction_and_old_project_injection(wait, monkeypatch):
    rows = ["The light was", "fading.", wait, "Wait here."]
    cmds = [{"code": 101, "indent": 1, "parameters": ["", 0, 0, 2]}] + [
        {"code": 401, "indent": 1, "parameters": [s]} for s in rows
    ] + [{"code": 102, "indent": 1, "parameters": [["East", "West"], 0]}]
    entries = []
    prefix = 'Map003.json|ev4|p2'
    mv_mz._event_list(cmds, prefix, entries)
    entry = entries[0]
    assert entry.source == f"The light was fading.\n{wait}\nWait here."
    entry.translation = f"Свет угасал. {wait} Ждите здесь."
    monkeypatch.setattr(mv_mz, '_orig', {'m': {}, 'c': {}})
    out, count = mv_mz._apply_list(cmds, prefix, {entry.target_key: entry})
    assert count == 1 and out[-1] == cmds[-1]
    assert [t['parameters'][0] for t in out if t['code'] == 401] == ["Свет угасал.", wait, "Ждите здесь."]
    assert mv_mz._orig['m'][f"Свет угасал.\n{wait}\nЖдите здесь."] == '\n'.join(rows)


@pytest.mark.parametrize('original, translated, expected', [
    (["Start.", r"\!", "End."], "Начало.\n\\!\nКонец.", "Начало.\n\\!\nКонец."),
    ([r"Hold\!", "still."], r"Стой\! спокойно.", r"Стой\! спокойно."),
    ([r"Hold\!", r"\!", "Next."], r"Стой\! \! Дальше.", "Стой\\!\n\\!\nДальше."),
    (["Now", r"\|", r"\.", "go"], r"Теперь \| \. иди", "Теперь\n\\|\n\\.\nиди"),
    (["Look", r"\\!", "again"], r"Смотри \\! ещё", r"Смотри \\! ещё"),
    (["Hi", r"\!", "you"], r"Привет \. тебе", r"Привет \. тебе"),
    (["Hi", r"\!", "you"], r"Привет тебе", r"Привет тебе"),
    ([r"\.", "Hey!"], r"\. Эй!", "\\.\nЭй!"),
    (["Stop!", r"\|"], r"Стой! \|", "Стой!\n\\|"),
    (["Left", r"\!", "Right"], r"Лево \! \! Право", r"Лево \! \! Право"),
    (["Left", r"\!", "Right"], r"Лево \! Право", "Лево\n\\!\nПраво"),
    (["Left", r"\!", "Right"], r"Лево\!Право", "Лево\n\\!\nПраво"),
])
def test_restore_wait_rows_only_when_matching(original, translated, expected):
    assert layout.restore_wait_rows(original, translated) == expected
    assert layout.restore_wait_rows(original, expected) == expected


def test_old_wait_rows_reuse_same_key_edits_and_archive_translations(tmp_path):
    from russificator.core.package import apply_translations
    from russificator.core.universal import Entry, EntryStatus, TranslationProject, TextKind
    prefix = "Map012.json|ev2|p0"
    cmds = [{"code": 101, "parameters": ["", 0, 1, 0]}] + [
        {"code": 401, "parameters": [ln]} for ln in ["Listen.", r"\!", "Hear that?"]
    ]
    def project(name):
        p = TranslationProject(tmp_path / "game", "rpgmaker", tmp_path / name)
        mv_mz._event_list(cmds, prefix, p.entries)
        return p
    prev = TranslationProject(tmp_path / "game", "rpgmaker", tmp_path / "prev")
    key = prefix + "|c0|msg"
    src, tr = r"Listen. \! Hear that?", r"Тише. \! Слышите?"
    prev.entries.append(Entry("1", src, TextKind.DIALOGUE, target_key=key, translation=tr,
                              status=EntryStatus.APPROVED, notes={"edited": True}))
    new = project("new")
    assert new.merge_translations(prev, manual_only=True) == 1
    assert new.entries[0].translation == tr and new.entries[0].notes["edited"]
    row = dict(k=key, s=src, t=tr)
    target = project("pkg")
    assert apply_translations(target, [row]) == 1
    assert target.entries[0].translation == tr
    assert apply_translations(project("other"), [dict(row, k="wrong")]) == 0
    assert apply_translations(project("changed"), [dict(row, s=src + "...")]) == 0


def test_package_never_chooses_first_ambiguous_repeated_label(tmp_path):
    from russificator.core.package import apply_translations
    from russificator.core.universal import Entry, TranslationProject
    target = TranslationProject(tmp_path / "game", "renpy", tmp_path / "p")
    target.entries = [Entry(str(i), "Back", target_key=k) for i, k in enumerate(["nav", "noun", "new"])]
    rows = [dict(k="nav", s="Back", t="Назад"), dict(k="noun", s="Back", t="Спина")]
    assert apply_translations(target, rows) == 2
    assert [e.translation for e in target.entries] == ["Назад", "Спина", None]
    target.entries = [Entry("4", "Back", target_key="nav")]
    assert apply_translations(target, [*rows, dict(k="nav", s="Back", t="Вернуться")]) == 0
    assert target.entries[0].translation is None
