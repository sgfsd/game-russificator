"""Rich-text chat headers must survive both XUnity splitting and live memory."""

import re

import pytest

from russificator.engines.unity import xunity
from russificator.translation import markup
from russificator.translation.live_server import LiveServer


STAMP = "<color=#605d65>15:42:23 <</color><color=#F0134F>client-221</color><color=#605d65>></color> "
BODY = "thanks for taking this job on."
RU = "Спасибо за помощь."


@pytest.mark.parametrize("prefix", [
    STAMP,
    "<color=#abcdef>09:41 <</color><color=#88aaccff>Agent One</color><color=#ff0000>></color>  ",
])
def test_chat_header_is_a_verbatim_xunity_group(prefix):
    key, value = xunity.decode_line(xunity.chat_rules()[0])
    assert key.startswith('sr:"') and key.endswith('"')
    # XUnity's .NET splitter substitutes named *_i captures verbatim.
    pattern = re.sub(r"\(\?<(\w+)>", r"(?P<\1>", key[4:-1])
    match = re.fullmatch(pattern, prefix + BODY)
    assert match and match.groupdict() == {"header_i": prefix, "body": BODY}
    assert value == "${header_i}${body}"
    assert markup.same_markup(prefix + BODY, prefix + RU)
    for other in ("<color=#fff>Read me</color> Your turn!", prefix, "Please " + prefix + BODY,
                  prefix + "look\nsecond message", prefix + "<b>warning</b>", prefix + "   "):
        assert not re.fullmatch(pattern, other)


class Model:
    source_lang = "en"
    calls = 0

    def memory_ns(self, text):
        return "qa"

    def stale(self, source, translated):
        return translated == "Устарело."

    def translate(self, entries, glossary):
        self.calls += 1
        return {e.id: e.source.replace(BODY, RU) for e in entries}


class Memory:
    def __init__(self, cached):
        self.cached = cached

    def get_many(self, namespace, keys):
        return {keys[0]: self.cached}

    def put_many(self, namespace, updates):
        self.cached, = updates.values()


@pytest.mark.parametrize(("source", "cache", "expected"), [
    (STAMP + BODY, STAMP.replace("<</color>", "") + RU, STAMP + RU),
    ("<b>" + BODY + "</b>", "<b>" + RU, "<b>" + RU + "</b>"),
    (BODY, "Устарело.", RU),
])
def test_live_does_not_replay_invalid_or_marked_stale_results(source, cache, expected):
    tr = Model()
    live = LiveServer(tr, Memory(cache))
    assert live.translate(source) == expected
    assert live.translate(source) == expected
    assert tr.calls == 1
    assert live.memory.cached == expected
