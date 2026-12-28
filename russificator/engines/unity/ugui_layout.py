"""Fit a translated static UGUI label when wrapping would cover the adjacent row."""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Dict

from . import unitypy_io

log = logging.getLogger("russificator.unity")


def advances(data: bytes) -> Dict[str, float]:
    """Measure using the embedded, possibly supplemented, font. No replacement font."""
    from ...fonts.sfnt import Font
    try:
        font = Font(data)
        return {chr(cp): font.advances[gid] / font.upem
                for cp, gid in font.cmap.items()
                if (32 <= cp <= 0x52F or 0x2000 <= cp <= 0x206F) and 0 < gid < len(font.advances)
                and font.advances[gid] > 0}
    except Exception:
        # Missing metrics must not abort an otherwise valid font injection.
        log.debug("UGUI font metrics unavailable", exc_info=True)
        return {}


def _plain(text):
    return isinstance(text, str) and text.strip() and not any(c in text for c in "\r\n\t<>{}[]%\\")


def _row(key, obj, tree):
    fd = tree.get("m_FontData")
    if (not isinstance(fd, dict) or not _plain(tree.get("m_Text")) or not tree.get("m_Enabled")
            or fd.get("m_BestFit", True) or fd.get("m_Alignment") not in (3, 4, 5)
            or fd.get("m_HorizontalOverflow", 1) or fd.get("m_FontStyle")
            or fd.get("m_LineSpacing", 1) != 1):
        return
    size = fd["m_FontSize"]
    owner = unitypy_io.local_object(obj, tree["m_GameObject"])
    if owner is None:
        return
    go = owner.read_typetree()
    if not go.get("m_IsActive"):
        return
    transform = unitypy_io.local_object(owner, go["m_Component"][0]["component"])
    if transform is None or transform.type.name != "RectTransform":
        return
    rect = transform.read_typetree()
    anchor, pivot = rect["m_AnchorMin"], rect["m_Pivot"]
    parent = rect["m_Father"]
    if (parent.get("m_FileID") or not parent["m_PathID"] or rect.get("m_Children")
            or rect["m_AnchorMax"] != anchor or pivot["y"] != .5
            or any(rect["m_LocalRotation"][axis] != 0 for axis in "xyz")
            or any(rect["m_LocalScale"][axis] != 1 for axis in "xy")):
        return
    pos, extent = rect["m_AnchoredPosition"], rect["m_SizeDelta"]
    w, h, y = extent["x"], extent["y"], pos["y"]
    if not (0 < size <= h and w > 0 and all(math.isfinite(n) for n in (w, h, y, size))):
        return
    # Separate files even inside one bundle. Require an aligned column, not
    # just overlapping screen coordinates from unrelated containers.
    column = (key[0], parent["m_PathID"], anchor["x"], anchor["y"], pivot["x"], pos["x"], w)
    return column, (y, h, size, key)


def stacked_rows(structured):
    """Width of fixed labels whose neighbours leave only one usable line."""
    columns = defaultdict(list)
    for key, obj, tree, _ in structured:
        try:
            row = _row(key, obj, tree)
            if row:
                columns[row[0]].append(row[1])
        except Exception:
            # Local links / type metadata are optional in stripped assets.
            log.debug("UGUI row unavailable for %s", key, exc_info=True)
    widths = {}
    for col, rows in columns.items():
        rows.sort(key=lambda row: row[0])
        for lower, upper in zip(rows, rows[1:]):
            gap = upper[0] - lower[0]
            step = (lower[2] + upper[2]) / 2
            if step <= gap < min(step * 1.5, (lower[1] + upper[1]) / 2):
                widths[lower[3]] = widths[upper[3]] = col[-1]
    return widths


def fit(tree, before, width, metrics):
    """Keep the largest legible whole size. Never touch wrapping, positions or hitboxes."""
    after = tree.get("m_Text")
    if not width or not metrics or not _plain(before) or not _plain(after) or before == after:
        return
    try:
        font = tree["m_FontData"]
        size = font["m_FontSize"]
        original = sum(metrics[c] for c in before)
        translated = sum(metrics[c] for c in after)
        if 0 < original * size <= width < translated * size:
            # Leave a little space for integer pixel rounding in Unity.
            target = math.floor(width * .98 / translated)
            if max(10, math.ceil(size * 2 / 3)) <= target < size:
                font["m_FontSize"] = target
    except (KeyError, TypeError, ArithmeticError, ValueError):
        return
