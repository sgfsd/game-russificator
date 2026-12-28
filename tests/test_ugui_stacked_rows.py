"""Static UGUI captions may share most of a rect with the next row."""
from types import SimpleNamespace

import pytest

from russificator.engines.unity import direct


def ptr(pid):
    return {"m_PathID": pid, "m_FileID": 0}


class Node:
    def __init__(self, file, pid, kind, tree):
        self.path_id = pid
        self.assets_file = file
        self.type = SimpleNamespace(name=kind)
        self.tree = tree
        file.objects[pid] = self

    def read_typetree(self):
        return self.tree


def label(file, uid, text, y):
    obj = Node(file, uid, "MonoBehaviour", {
        "m_Text": text, "m_Enabled": 1, "m_GameObject": ptr(uid + 1),
        "m_FontData": {"m_Font": ptr(1234), "m_FontSize": 20, "m_BestFit": 0, "m_Alignment": 3,
                       "m_LineSpacing": 1.0, "m_HorizontalOverflow": 0, "m_VerticalOverflow": 0},
    })
    Node(file, uid + 1, "GameObject", {
        "m_Component": [{"component": ptr(j)} for j in (uid + 2, uid + 3, uid)], "m_IsActive": True,
    })
    Node(file, uid + 2, "RectTransform", {
        "m_SizeDelta": {"x": 210., "y": 49.}, "m_Children": [], "m_Father": ptr(800),
        "m_LocalRotation": {"x": 0., "y": 0., "z": 0., "w": 1.}, "m_LocalScale": {"x": 1., "y": 1.},
        "m_AnchorMin": {"x": 0., "y": 1.}, "m_AnchorMax": {"x": 0., "y": 1.},
        "m_AnchoredPosition": {"x": 113., "y": y}, "m_Pivot": {"x": .5, "y": .5},
    })
    Node(file, uid + 3, "CanvasRenderer", {})
    return ((1, uid), obj, obj.tree, None)


def labels():
    file = SimpleNamespace(name="level7", objects={})
    return label(file, 1, "Scan the badge", 60.), label(file, 10, "Waiting", 36.)


def run(rows, output="Поднесите пропуск к панели", advances=None):
    from russificator.engines.unity import ugui_layout
    available = ugui_layout.stacked_rows(rows)
    first = rows[0]
    tree = first[2]
    src = tree["m_Text"]
    if advances is None:
        advances = dict.fromkeys(src + output, .5)
    assert direct.patch_text_component(tree, {src: output}) == 1
    ugui_layout.fit(tree, src, available.get(first[0]), advances)
    assert tree["m_Text"] == output
    return tree["m_FontData"]["m_FontSize"]


@pytest.mark.parametrize("dy", [-24., 24.])
def test_longer_line_fits_in_one_row_with_either_neighbour(dy):
    first, second = labels()
    file = first[1].assets_file
    file.objects[12].tree["m_AnchoredPosition"]["y"] = 60. + dy
    before = repr(file.objects[3].tree)
    size = run([first, second])
    assert 14 <= size < 20
    assert size * len(first[2]["m_Text"]) * .5 <= 210
    assert second[2]["m_FontData"]["m_FontSize"] == 20
    assert repr(file.objects[3].tree) == before


@pytest.mark.parametrize("case", [
    "free", "other_column", "other_parent", "external", "stretched", "child", "rotated",
    "scaled", "disabled", "already_sized", "other_file", "hidden", "same_center", "missing_rect",
])
def test_isolated_or_uncertain_geometry_keeps_the_original_size(case):
    first, second = labels()
    file = first[1].assets_file
    r = file.objects[12].tree
    if case == "free":
        r["m_AnchoredPosition"]["y"] = -60.
    elif case == "other_column":
        r["m_AnchoredPosition"]["x"] = 400.
    elif case == "other_parent":
        r["m_Father"] = ptr(900)
    elif case == "external":
        r["m_Father"]["m_FileID"] = 1
    elif case == "stretched":
        r["m_AnchorMax"]["x"] = 1.
    elif case == "child":
        file.objects[3].tree["m_Children"] = [ptr(71)]
    elif case == "rotated":
        r["m_LocalRotation"]["z"] = .8
    elif case == "scaled":
        r["m_LocalScale"]["x"] = 1.5
    elif case == "disabled":
        second[2]["m_Enabled"] = 0
    elif case == "already_sized":
        first[2]["m_FontData"]["m_BestFit"] = 1
    elif case == "other_file":
        second = ((2, 10), *second[1:])
    elif case == "hidden":
        file.objects[11].tree["m_IsActive"] = False
    elif case == "same_center":
        r["m_AnchoredPosition"]["y"] = 60.
    else:
        file.objects.pop(12)
    assert run([first, second]) == 20


@pytest.mark.parametrize("output", [
    "Сканировать", "Поднесите пропуск\nк панели", "Поднесите пропуск к панели {0}",
    "<color=red>Поднесите пропуск к панели</color>", "Очень длинная фраза, которая не влезет даже с уменьшением.",
])
def test_preserve_fitting_rich_or_multiline_captions_and_readability(output):
    assert run(labels(), output) == 20


def test_advances_must_cover_every_character_and_show_original_fits():
    assert run(labels(), advances={}) == 20
    assert run(labels(), advances={"П": .75}) == 20
    widths = dict.fromkeys("Scan the badgeПоднесите пропуск к панели", .5)
    widths.update(dict.fromkeys("Scan", 3.))
    assert run(labels(), advances=widths) == 20


def test_metrics_not_character_count():
    # A short string of wide glyphs can overflow a narrow column.
    out = "Широкие буквы"
    widths = dict.fromkeys("Scan the badge", .5)
    widths.update(dict.fromkeys(out, 1.))
    assert 14 <= run(labels(), out, widths) <= 16
    assert run(labels(), "Длинная надпись узкими буквами", dict.fromkeys(
        "Scan the badgeДлинная надпись узкими буквами", .25)) == 20


def test_direct_pass_fits_expanding_caption_before_serialization(monkeypatch, tmp_path):
    from contextlib import nullcontext
    first, second = labels()
    obj = first[1]
    env = SimpleNamespace(objects=[obj, second[1]])
    io = direct.unitypy_io
    monkeypatch.setattr(io, "load_assets", lambda _: nullcontext(env))
    monkeypatch.setattr(io, "file_numbers", lambda env: {id(obj.assets_file): 1})
    monkeypatch.setattr(direct, "_read_structured", lambda o, *args: (o.tree, None))
    src = obj.tree["m_Text"]
    text = "Поднесите пропуск к панели"
    metrics = {("level7", 1234): dict.fromkeys(src + text, .5)}

    class Saved(Exception):
        pass

    def serialize(tree, nodes):
        assert tree["m_Text"] == text
        assert tree["m_FontData"]["m_FontSize"] * len(text) * .5 <= 210
        raise Saved()

    obj.save_typetree = serialize
    with pytest.raises(Saved):
        direct._patch_asset_file(tmp_path / "lvl", {}, {}, {src: text}, {}, None, None, caption_widths=metrics)


def test_existing_font_gives_layout_metrics_without_rewriting_it(monkeypatch, tmp_path):
    from russificator.engines.unity import tmp_cyrillic
    from russificator.fonts.library import ensure_font

    data = ensure_font().read_bytes()
    file = SimpleNamespace(name="Shared.Assets", objects={})
    font = Node(file, 32, "Font", {"m_Name": "Example", "m_FontData": data})
    monkeypatch.setattr(direct.unitypy_io, "file_numbers", lambda env: {id(file): 1})
    reports = tmp_cyrillic._patch_env(SimpleNamespace(objects=[font]), tmp_path / "Shared.Assets",
                                       None, set("Город"), lambda *args: pytest.fail("Unexpected write"))
    assert len(reports) == 1
    rep = reports[0]
    assert rep.asset == ("shared.assets", 32) and not rep.added and not rep.error
    assert 0 < rep.advances["i"] < rep.advances["Ш"] < 2.0
