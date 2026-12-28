"""Learn a single Russian count noun from aligned *local* model outputs.

Do not evaluate game code, rewrite a variable, or guess the declension from
an English name. At display time a non-matching value keeps its old wording.
"""
from __future__ import annotations

import os
import re
from collections import defaultdict

from ..core.universal import EntryStatus, TextKind

# Simple Ren'Py interpolation only. Joiners, formats and arbitrary expressions
# are not evidence of a numeric slot. Only an adjacent plural is a candidate.
_SOURCE = re.compile(r"(?<!\S)(\[[a-zA-Z_]\w*\]) [a-zA-Z]{2,}s\b")
_VALUE = re.compile(r"(?<!\S)(\[[a-zA-Z_]\w*\]) ([а-яё]{3,32})\b")
_NUMBER = re.compile(r"(?<!\S)([125]) ([а-яё]{3,32})\b")
_VALUES = ("1", "2", "5")
_MAX_PROBES = 32


def _form_set(variants, original):
    if len(variants) != 3:
        return None
    context, forms = set(), []
    for value, out in zip(_VALUES, variants):
        match = _NUMBER.search(out)
        if not match or match[1] != value or sum(c.isdigit() for c in out) != 1:
            return None
        context.add((out[:match.start()], out[match.end():]))
        forms.append(match[2])
    if len(context) != 1 or original not in forms or len(set(forms)) == 1:
        return None
    stem = os.path.commonprefix(forms)
    if len(stem) < 2 or any(len(word) - len(stem) > 3 for word in forms):
        return None
    return forms


def _slot(text, pattern):
    if (not text or len(text) > 240 or text.count("[") != 1 or text.count("]") != 1
            or any(c in text for c in "{}\\\n\r%<>") or any(c.isdigit() for c in text)):
        return None
    return pattern.search(text)


def prepare(project, probe, cancelled):
    """Bound the additional work. Results belong to the template, not global TM."""
    if project.engine != "renpy" or project.meta.get("source_lang", "en") != "en" or not callable(probe):
        return
    by_template = defaultdict(list)
    for e in project.entries:
        e.notes.pop("count_forms", None)
        if (e.kind not in (TextKind.UI, TextKind.DIALOGUE, TextKind.NARRATION, TextKind.SYSTEM)
                or e.status not in (EntryStatus.APPROVED, EntryStatus.TRANSLATED)
                or e.notes.get("official") or e.notes.get("edited") or e.source.strip() in project.forced_glossary):
            continue
        src, dst = _slot(e.source, _SOURCE), _slot(e.translation, _VALUE)
        if not src or not dst or src[1] != dst[1]:
            continue
        by_template[(e.source, src[1], dst[2])].append(e)
    for i, ((source, token, word), uses) in enumerate(by_template.items()):
        if i >= _MAX_PROBES or cancelled():
            break
        forms = _form_set(probe([source.replace(token, v) for v in _VALUES]), word)
        if forms:
            for e in uses:
                e.notes["count_forms"] = forms


def display_rules(entries, table):
    # The display hook sees substituted text without its source key. Never
    # pick an arbitrary variant when translations coincide.
    candidates = defaultdict(set)
    for e in entries:
        if not e.translation or table.get(e.source) != e.translation:
            continue
        match = _slot(e.translation, _VALUE)
        if not match:
            continue
        forms = e.notes.get("count_forms")
        if (not isinstance(forms, (list, tuple)) or len(forms) != 3 or match[2] not in forms
                or not all(isinstance(w, str) and re.fullmatch("[а-яё]{3,32}", w) for w in forms)
                or e.notes.get("edited") or e.notes.get("official")):
            forms = ()
        candidates[e.translation[:match.start()], e.translation[match.end(1):]].add(tuple(forms))
    return [[prefix, rest, *next(iter(options))] for (prefix, rest), options in sorted(candidates.items())
            if len(options) == 1 and () not in options]
