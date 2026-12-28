"""Only constrain a wider label when the source really did wrap at this size."""
from types import SimpleNamespace

import pytest

from russificator.engines.unity import direct


def label():
    return dict(m_text="ОТКРЫТЬ", m_fontSize=.8, m_fontSizeBase=.8,
                m_enableAutoSizing=0, m_enableWordWrapping=1, m_isOrthographic=1,
                m_fontAsset=dict(m_FileID=1, m_PathID=77), m_margin={})


def rect():
    return dict(m_AnchorMin={"x": .5}, m_AnchorMax={"x": .5}, m_SizeDelta={"x": 6.0})


def metrics():
    return {c: 1.0 for c in "OPEN GATEОТКРЫТЬ"}


def fit(tree, box, src="OPEN GATE", advances=None):
    from russificator.engines.unity import tmp_layout
    tmp_layout.fit_caption(tree, box, src, metrics() if advances is None else advances)


def test_multiline_original_becomes_a_wider_single_word():
    tree = label()
    fit(tree, rect())
    assert .55 < tree["m_fontSize"] < .62
    assert tree["m_fontSize"] == tree["m_fontSizeBase"]
    assert tree["m_text"] == "ОТКРЫТЬ" and not tree["m_enableAutoSizing"]


@pytest.mark.parametrize("change", [
    {"m_enableAutoSizing": 1}, {"m_enableWordWrapping": 0}, {"m_characterSpacing": 3},
    {"m_text": "<b>ОТКРЫТЬ</b>"}, {"m_text": "ОТ КРЫТЬ"}, {"m_text": "ОТКР"},
    {"m_fontSizeBase": 1.1}, {"m_isOrthographic": 0}, {"m_fontSize": 0},
    {"m_text": "ОТКРЫТЬ!"}, {"m_fontStyle": 1}, {"m_text": "ОТКРЫТЬЩ"},
])
def test_leave_dynamic_unmeasured_and_short_labels_unchanged(change):
    tree = dict(label(), **change)
    before = tree.copy()
    fit(tree, rect())
    assert tree == before


@pytest.mark.parametrize("box", [
    {}, dict(rect(), m_AnchorMax={"x": 1}), dict(rect(), m_SizeDelta={"x": 10}),
    dict(rect(), m_SizeDelta={"x": 0}), dict(rect(), m_SizeDelta={"x": float("nan")}),
])
def test_skip_stretched_missing_or_single_line_source(box):
    tree = label()
    fit(tree, box)
    assert tree == label()


def test_match_font_by_file_and_object_never_by_display_name():
    af = SimpleNamespace(name="level0", externals=[SimpleNamespace(path="Assets/Other.ASSETS")])
    obj = SimpleNamespace(assets_file=af)
    assert direct.asset_key(obj, {"m_FileID": 1, "m_PathID": 77}) == ("other.assets", 77)
    assert direct.asset_key(obj, {"m_FileID": 0, "m_PathID": 77}) == ("level0", 77)
    assert direct.asset_key(obj, {"m_FileID": -1, "m_PathID": 77}) is None
    assert direct.asset_key(obj, {"m_FileID": 1, "m_PathID": 0}) is None


def test_object_scales_are_used_for_measurement():
    from russificator.engines.unity import tmp_layout
    font = dict(m_FaceInfo=dict(m_PointSize=100, m_Scale=2),
                m_GlyphTable=[dict(m_Index=3, m_Scale=.5, m_Metrics=dict(m_HorizontalAdvance=90))],
                m_CharacterTable=[dict(m_Unicode=ord("Т"), m_GlyphIndex=3, m_Scale=.5),
                                  dict(m_Unicode=ord("К"), m_GlyphIndex=16)])
    assert tmp_layout.advances(font) == {"Т": pytest.approx(.45)}
    assert tmp_layout.advances({}) == {}
    font["m_FaceInfo"]["m_PointSize"] = 0
    assert tmp_layout.advances(font) == {}
