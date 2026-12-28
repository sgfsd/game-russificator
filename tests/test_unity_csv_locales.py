"""Unity TextAssets may quote each value twice, including the locale headers."""
import csv
import io

import pytest

from russificator.engines.unity import direct, extract, text_assets
from russificator.core.universal import Entry, TextKind
from russificator.translation.interface import interface_translation


def sheet(rows, double=True, delimiter=","):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=delimiter, quoting=csv.QUOTE_ALL)
    for row in rows:
        writer.writerow(['"' + v + '"' if double and v else v for v in row])
    return buf.getvalue()


@pytest.mark.parametrize("quoted", [True, False])
@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_localization_values_only(quoted, delimiter):
    rows = [
        ["key", "en", "de", "ru"],
        ["Close", "Close", "Close", "Закрыть"],
        ["a", "Find the blue key.", "Find the blue key.", "Найдите синий ключ."],
        ["b", "Turn {0}", "Zug {0}", "Ход"],
        ["c", "Open", "Öffnen", "Open"],
        ["", "", "", ""],
    ]
    original = "\ufeff" + sheet(rows, quoted, delimiter)
    items, seen = [], []
    text_assets.extract(original, items.append, seen.append)
    assert items == ["Close", "Find the blue key.", "Turn {0}", "Open"]
    assert set(seen) == set(items)
    translations = {"Close": "Закрыть", "Find the blue key.": 'Найдите "синий" ключ.', "Zug {0}": "Чужой {0}"}
    patched, count = direct.patch_document(original, translations, translations)
    assert count == 2
    rows[1][1] = translations["Close"]
    rows[2][1] = translations["Find the blue key."]
    assert patched == "\ufeff" + sheet(rows, quoted, delimiter)
    assert direct.patch_document(patched, translations, translations) == (patched, 0)


def test_localization_official_translation_and_conflicts():
    class Asset:
        m_Name = "translations"
        m_Script = sheet([
            ["Id", "English", "Russian"],
            ["t1", "Turn {0}", "Ход {0}"],
            ["t2", "Cost {1}", "Цена"],
            ["t3", "Pause", "Pause"],
            ["t4", "Back", "Назад"],
            ["t5", "Back", "Спина"],
            ["t6", "OK", "Хорошо"],
        ])

        def read(self):
            return self
    c = extract._Collector()
    extract._from_text_asset(Asset(), c, "resources.assets")
    entries = {e.source:e for e in c.entries()}
    assert entries["Turn {0}"].notes["official"]
    assert entries["Turn {0}"].translation == "Ход {0}"
    assert not any(entries[k].translation for k in ("Cost {1}", "Pause", "Back"))
    assert '"Pause"' not in entries


def test_keep_key_sibling_and_multiline_cells():
    src = 'id,en,fr\r\nA,A,A\r\nb,"First line\r\nA,A,A\r\nLast line",A\r\nc,Go,Go\r\n'
    result, count = direct.patch_document(src, {"Go": "Идти", "A": "А"})
    assert result == src.replace("A,A,A\r\n", "A,А,A\r\n", 1).replace("c,Go,Go", "c,Идти,Go")
    assert count == 2


def test_no_english_header_does_not_rewrite_non_source_locales():
    src = "key,fr,ru\nFind the blue key.,Find the blue key.,Ключ\n"
    mapping = {"Find the blue key.": "Изменено"}
    assert direct.patch_document(src, mapping, mapping) == (src, 0)
    out = []
    text_assets.extract(src, out.append)
    assert not out


@pytest.mark.parametrize("text, expected", [
    ("DEMO 2.11v", "ДЕМО 2.11v"), ("Demo v1.2", "Демо v1.2"),
    ("Press Kit", "Пресс-кит"), ("WISHLIST", "ЖЕЛАЕМОЕ"),
])
def test_store_labels_only_at_the_interface(text, expected):
    assert interface_translation(Entry("ui", text, TextKind.UI), "en") == expected
    assert interface_translation(Entry("story", text, TextKind.DIALOGUE), "en") is None
