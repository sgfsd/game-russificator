"""Getter compatibility is inappropriate on shallow Mono lifecycle calls."""
import pytest

from russificator.engines.unity import il_scan


def usage(monkeypatch, tmp_path, *methods):
    class Metadata:
        def __init__(self, _):
            self.methods = [(i + 1, a) for i, (a, _) in enumerate(methods)]

        def calls(self, rva, owners):
            pairs = methods[rva - 1][1]
            owners.extend(o for o, _ in pairs)
            return [n for _, n in pairs]

    fake = tmp_path / "ui.dll"
    fake.write_bytes(b"")
    monkeypatch.setattr(il_scan, "_Meta", Metadata)
    return il_scan.text_usage(fake)


APPEND = [("Text", "get_text"), ("String", "Concat"), ("Text", "set_text")]


@pytest.mark.parametrize("event", ["Awake", "Update", "LateUpdate", "OnEnable", "FixedUpdate", "Start"])
@pytest.mark.parametrize("cls", ["Text", "TMP_Text", "TextMeshProUGUI"])
def test_direct_callback_appends_make_global_getter_unsafe(monkeypatch, tmp_path, event, cls):
    info = usage(monkeypatch, tmp_path, (event, [(cls, "get_text"), ("String", "Concat"), (cls, "set_text")]))
    assert info.appends == 1
    assert info.callback_appends == 1
    assert not info.getter_compatible


def test_deeper_appender_still_has_compatibility(monkeypatch, tmp_path):
    info = usage(monkeypatch, tmp_path, ("AccumulateLine", APPEND), ("Update", [("Text", "get_text")]))
    assert info.callback_appends == 0 and info.getter_compatible


def test_length_driven_reveal_still_wins(monkeypatch, tmp_path):
    info = usage(monkeypatch, tmp_path, ("AccumulateLine", APPEND),
                 ("Show", [("TMP_Text", "get_text"), ("String", "get_Length"),
                           ("TMP_Text", "set_maxVisibleCharacters")]))
    assert info.length_reveals
    assert not info.getter_compatible


def test_ordinary_game_with_no_label_append_does_not_need_a_getter_hook(monkeypatch, tmp_path):
    info = usage(monkeypatch, tmp_path, ("Process", [("Text", "get_text")]))
    assert not info.getter_compatible


@pytest.mark.parametrize("owner", ["InputField", "Settings", "TextAsset", "Device"])
def test_appending_non_label_values_does_not_force_a_label_callback_policy(monkeypatch, tmp_path, owner):
    usage_info = usage(monkeypatch, tmp_path, ("Update", [(owner, "get_text"), ("String", "Concat"),
                                                          (owner, "set_text")]))
    assert usage_info.callback_appends == 0
    assert usage_info.appends == 0
    assert not usage_info.getter_compatible


def test_same_assembly_methoddefs_still_detect_custom_label_typewriters(monkeypatch, tmp_path):
    # The method owner for an in-assembly MethodDef is unknown. It may be an NGUI label.
    local = [(None, "get_text"), ("Char", "ToString"), ("String", "Concat"), (None, "set_text")]
    info = usage(monkeypatch, tmp_path, ("Update", local))
    assert info.appends == 1 and not info.callback_appends and info.getter_compatible


def test_other_object_setter_does_not_count_as_appending_to_a_label(monkeypatch, tmp_path):
    mixed = [("Text", "get_text"), ("String", "Concat"), ("InputField", "set_text")]
    assert usage(monkeypatch, tmp_path, ("Update", mixed)).appends == 0
