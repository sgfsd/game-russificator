"""Use the authored footprint for a short, wrapped TMP caption that loses its break."""
from __future__ import annotations

import math
import re
from typing import Dict

from . import unitypy_io


def advances(font: dict) -> Dict[str, float]:
    """Advance in em, restricted to the letters used by plain captions."""
    try:
        face = font["m_FaceInfo"]
        ratio = face.get("m_Scale", 1) / face["m_PointSize"]
        glyphs = {g["m_Index"]: g for g in font["m_GlyphTable"]}
        widths = {}
        for ch in font["m_CharacterTable"]:
            code = ch["m_Unicode"]
            if not (code == 32 or 65 <= code <= 90 or 0x0400 <= code <= 0x042f):
                continue
            g = glyphs.get(ch["m_GlyphIndex"])
            if g:
                w = g["m_Metrics"]["m_HorizontalAdvance"] * g.get("m_Scale", 1) * ch.get("m_Scale", 1) * ratio
                if math.isfinite(w) and w > 0:
                    widths[chr(code)] = w
        return widths
    except (KeyError, TypeError, ArithmeticError, ValueError, AttributeError):
        # Legacy, dynamic, or incomplete font data cannot establish a width.
        return {}


def fit_caption(tree: dict, rect: dict, before: str, widths: dict) -> None:
    """Two individually fitting words → one unbreakable, wider word.

    The rect may deliberately extend behind a neighbour. A generic TMP auto-fit
    would consider the whole rect available. Keep close to the old widest row,
    with a conservative lower bound on readability. Never enable auto-sizing
    (its default minimum can exceed a world-space label's size by a factor of 20).
    """
    after = tree.get("m_text", "")
    if not (re.fullmatch(r"[A-Z]{2,16} [A-Z]{2,16}", before)
            and re.fullmatch(r"[А-ЯЁ]{3,24}", after)):
        return
    if (tree.get("m_enableAutoSizing", True) or not tree.get("m_isOrthographic")
            or not tree.get("m_enableWordWrapping", tree.get("m_TextWrappingMode") == 1)
            or tree.get("m_characterSpacing") or tree.get("m_wordSpacing")
            or tree.get("m_fontStyle") or tree.get("m_fontWeight", 400) != 400
            or tree.get("m_isRightToLeft") or tree.get("m_overflowMode", 0) != 0):
        return
    try:
        size = tree["m_fontSize"]
        if size != tree["m_fontSizeBase"] or not math.isfinite(size) or size <= 0:
            return
        if rect["m_AnchorMin"]["x"] != rect["m_AnchorMax"]["x"]:
            return
        margin = tree.get("m_margin") or {}
        bound = (rect["m_SizeDelta"]["x"] - margin.get("x", 0) - margin.get("z", 0)) / size
        first, second = (sum(widths[c] for c in word) for word in before.split())
        longest = max(first, second)
        if not longest <= bound < (first + widths[" "] + second) * .96:
            return
        width = sum(widths[c] for c in after)
        if width > longest * 1.12:
            tree["m_fontSize"] = tree["m_fontSizeBase"] = size * max(.72, longest / width)
    except (KeyError, TypeError, ArithmeticError, ValueError, AttributeError):
        return


def apply(obj, tree: dict, before: str, widths: dict) -> None:
    # Only resolve the local transform for plausible changed captions.
    if not widths or not re.fullmatch(r"[A-Z]{2,16} [A-Z]{2,16}", before):
        return
    try:
        owner = unitypy_io.local_object(obj, tree["m_GameObject"])
        if owner is None:
            return
        part = owner.read_typetree()["m_Component"][0]["component"]
        transform = unitypy_io.local_object(owner, part)
        if transform is not None and transform.type.name == "RectTransform":
            fit_caption(tree, transform.read_typetree(), before, widths)
    except Exception:  # UnityPy may lack type information for the owner.
        return
