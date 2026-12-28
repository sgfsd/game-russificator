"""Resources used while matching an archive have to travel with the setup executable."""
import ast
from pathlib import Path

from russificator.installer import app
from russificator.overlay import words


def test_setup_includes_the_extraction_lexicon():
    root = Path(__file__).resolve().parents[1]
    recipe = ast.parse((root / "installer.spec").read_text(encoding="utf-8-sig"))
    data, = [ast.literal_eval(n.value) for n in recipe.body if isinstance(n, ast.Assign)
             and any(getattr(t, "id", "") == "datas" for t in n.targets)]
    src = words.LEXICON_FILE.resolve().relative_to(root)
    assert any((Path(f) == src and Path(target) == src.parent)
               or (src.is_relative_to(f) and Path(f) == Path(target)) for f, target in data)


def test_selftest_checks_actual_lexicon(monkeypatch, tmp_path):
    monkeypatch.setenv("RUSSIFICATOR_HOME", str(tmp_path))
    monkeypatch.setattr(app, "_selftest_reinject", lambda: None)
    monkeypatch.setattr(app, "_selftest_delta", lambda: None)
    monkeypatch.setattr(words, "lexicon", lambda: [])
    assert app.selftest() == 1
    assert "FAIL lexicon" in (tmp_path / "selftest.txt").read_text(encoding="utf8")


def test_setup_recognizes_compounds_in_the_shipped_word_list():
    from russificator.translation.markup import plain_compound
    assert plain_compound("WorkBench")
    assert not plain_compound("EngineControlId")
