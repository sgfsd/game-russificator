"""CharacterInfo.uv in a legacy Unity bitmap font starts at the lower left."""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from russificator.engines.unity import tmp_cyrillic as fonts


TOP_HEAVY = np.array([[1, 1, 1], [0, 1, 0], [0, 1, 0], [0, 1, 0]], dtype=np.float32)


def _font(sign):
    alpha = np.zeros((8, 8), dtype=np.uint8)
    alpha[:4, :3] = 255 * TOP_HEAVY[::sign]
    tree = {"m_FontSize": 6, "m_CharacterRects": [
        {"index": ord("T"), "advance": 3, "flipped": False,
         "vert": {"x": 0, "y": 4, "width": 3, "height": -4},
         "uv": {"x": 0, "y": 1.0 if sign < 0 else 0.5, "width": 3/8, "height": sign/2}},
    ]}
    tex = SimpleNamespace(image=Image.fromarray(alpha).convert("RGBA"), m_TextureFormat=1)
    tex.image.putalpha(Image.fromarray(alpha))
    tex.set_image = lambda image, target_format: setattr(tex, "image", image)
    return tree, tex


def _sample(tex, entry):
    # Read the texel centres across the quad in screen order, independent
    # of the production atlas extractor, and after any texture growth.
    uv = entry["uv"]
    w, h = tex.image.size
    rows = (1.0 - (np.arange(4) + .5) / 4.0)
    ys = ((1.0 - (uv["y"] + rows * uv["height"])) * h).astype(int)
    xs = ((uv["x"] + (np.arange(3) + .5) * uv["width"] / 3.0) * w).astype(int)
    return np.asarray(tex.image.getchannel("A"))[np.ix_(ys, xs)] / 255.0


@pytest.mark.parametrize("sign", (-1, 1))
def test_read_existing_character_in_display_order(sign):
    tree, tex = _font(sign)
    mask = fonts.legacy_boxes(tree, np.asarray(tex.image.getchannel("A")) / 255.0)["T"].mask
    np.testing.assert_array_equal(mask, TOP_HEAVY)


@pytest.mark.parametrize("sign", (-1, 1))
def test_generated_character_has_same_orientation_as_existing_and_aliased(monkeypatch, sign):
    tree, tex = _font(sign)
    renderer = SimpleNamespace(render=lambda *a, **kw: fonts.RenderedGlyph(
        "Г", 3, 4, 0, 4, 3, TOP_HEAVY.copy()))
    monkeypatch.setattr(fonts, "plan_atlas", lambda *a: ({"Т": "T"}, ["Г"], renderer, 6))
    assert fonts.patch_legacy_font(tree, tex, "ГТ") == 2
    assert tex.image.height > 8
    assert len(tree["m_CharacterRects"]) == 3
    for entry in tree["m_CharacterRects"]:
        np.testing.assert_array_equal(_sample(tex, entry), TOP_HEAVY)
    assert fonts.patch_legacy_font(tree, tex, "ГТ") == 0
