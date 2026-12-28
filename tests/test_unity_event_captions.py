"""Serialized UI events have string payloads as well as keys and method names."""
from copy import deepcopy

import pytest

from russificator.core.universal import TextKind
from russificator.engines.unity import direct, extract


def call(text, **fields):
    row = dict(m_Mode=5, m_CallState=2, m_MethodName="set_text",
               m_TargetAssemblyTypeName="TMPro.TMP_Text, Unity.TextMeshPro",
               m_Target=dict(m_PathID=123, m_FileID=0),
               m_Arguments=dict(m_StringArgument=text, m_IntArgument=14))
    row.update(fields)
    return row


def events(*calls):
    return {"tip": [{"callback": {"m_PersistentCalls": {"m_Calls": list(calls)}}}]}


def collect(tree):
    col = extract._Collector()
    extract._from_monobehaviour(tree, col, "level9")
    return col


@pytest.mark.parametrize("kind", ["TMPro.TMP_Text, Unity.TextMeshPro",
                                  "TMPro.TextMeshProUGUI, Unity.TextMeshPro",
                                  "UnityEngine.UI.Text, UnityEngine.UI, Version=1.0.0.0",
                                  "UnityEngine.TextMesh, UnityEngine.TextRenderingModule"])
def test_setter_extracted_and_written_without_touching_other_calls(kind):
    ui = call("Open", m_TargetAssemblyTypeName=kind)
    logic = call("Open", m_MethodName="SetState")
    tree = events(ui, logic)
    col = collect(tree)
    assert col.items["Open"] == (TextKind.UI, "level9")
    assert "Open" in col.confident
    expected = deepcopy(tree)
    expected["tip"][0]["callback"]["m_PersistentCalls"]["m_Calls"][0]["m_Arguments"]["m_StringArgument"] = "Открыть"
    assert direct.patch_tree(tree, {"Open": "Открыть"}, {}) == 1
    assert tree == expected


@pytest.mark.parametrize("fields", [
    {"m_Mode": 1}, {"m_Mode": 4}, {"m_CallState": 0}, {"m_Target": {"m_PathID": 0}},
    {"m_Target": None}, {"m_TargetAssemblyTypeName": "Other.UI.Text, UnityEngine.UI"},
    {"m_TargetAssemblyTypeName": "TMPro.TMP_Text, GameScripts"},
    {"m_TargetAssemblyTypeName": "TMPro.TMP_TextFake, Unity.TextMeshPro"},
    {"m_MethodName": "OnSubmit"}, {"m_MethodName": "SetTextKey"}, {"m_MethodName": "set_name"},
])
def test_unrelated_payload_never_learned_even_for_long_translated_alias(fields):
    text = "Return to the main village!"
    tree = events(call(text, **fields))
    backup = deepcopy(tree)
    phrases = {text: "Вернуться в деревню!"}
    assert text not in collect(tree).items
    assert not direct.text_fields(tree, phrases)
    assert direct.patch_tree(tree, phrases, phrases) == 0
    assert tree == backup


def test_protected_code_and_detached_argument_are_left_intact():
    text = "Select another path for this mission."
    tree = events(call(text))
    tree["other"] = {"m_StringArgument": text}
    mapping = {text: "Выберите другой путь для задания."}
    assert direct.patch_tree(tree, mapping, mapping, ui={}) == 0
    assert direct.patch_tree(tree, mapping, mapping) == 1
    assert tree["other"]["m_StringArgument"] == text
    assert direct.patch_tree(tree, mapping, mapping) == 0


def test_multiple_bindings_no_bleed_through_learned_array_path():
    text = "You are about to enter the mines."
    display = call(text)
    logic = call("Play", m_MethodName="LoadLevel")
    tree = events(display, logic)
    full = {text: "Вы входите в шахты.", "Play": "Играть"}
    fields = direct.text_fields(tree, {text: full[text]})
    assert direct.patch_tree(tree, full, {text: full[text]}, fields) == 1
    assert logic["m_Arguments"]["m_StringArgument"] == "Play"
    assert display["m_Arguments"]["m_StringArgument"] == full[text]


@pytest.mark.parametrize("bad", [None, "", [None], {"m_Calls": None}, {"m_Calls": [1, None, {}]}])
def test_unrecognized_serialization_not_a_caption(bad):
    data = {"m_PersistentCalls": bad}
    assert collect(data).items == {}
    assert direct.patch_tree(data, {}, {}) == 0
