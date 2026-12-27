"""Lo script che cambia il numero di versione (.github/scripts/set_version.py)."""

import importlib.util
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("set_version", os.path.join(ROOT, ".github", "scripts", "set_version.py"))
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def _copy(tmp_path, unreleased=True):
    for path in {path for path, *_rest in tool.PLACES}:
        os.makedirs(os.path.dirname(tmp_path / path), exist_ok=True)
        shutil.copy(os.path.join(ROOT, path), tmp_path / path)
    # una voce «non ancora pubblicata» sola, anche se nel repository c'e' gia' o manca
    for (path, pattern), title, heading in zip(tool.UNRELEASED, (
            "**After 1.0** (not yet released)", "**Dopo la 1.0** (non ancora pubblicata)"), (
            "## Appendix A: changes\n\n", "## Appendice A: modifiche\n\n")):
        text = (tmp_path / path).read_text(encoding="utf-8")
        text = tool.re.sub(pattern, "**0.0.1**", text)
        assert text.count(heading) == 1
        if unreleased:
            text = text.replace(heading, f"{heading}{title} — prova.\n\n")
        (tmp_path / path).write_text(text, encoding="utf-8")
    return tmp_path


def test_the_version_is_the_same_everywhere():
    assert tool.problems() == []


@pytest.mark.parametrize("version, entry", [("9.8.0", "**9.8** — prova."), ("9.8.7", "**9.8.7** — prova.")])
def test_set_version(tmp_path, version, entry):
    root = _copy(tmp_path)
    tool.set_version(version, str(root))
    assert tool.problems(str(root)) == []
    assert f'version = "{version}"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "LANGUAGE_VERSION = (9, 8)" in (root / "st_language" / "stfile.py").read_text(encoding="utf-8")
    assert '"spec_version": "9.8"' in (root / "docs/spec/conformance/cases.json").read_text(encoding="utf-8")
    for path, _pattern in tool.UNRELEASED:
        assert entry in (root / path).read_text(encoding="utf-8")


def test_set_version_stops_without_changing_anything(tmp_path):
    root = _copy(tmp_path, unreleased=False)
    before = {p: (root / p).read_bytes() for p in {path for path, *_rest in tool.PLACES}}
    for version in ("9.8.0", "9.8", "nuova"):
        with pytest.raises(SystemExit):
            tool.set_version(version, str(root))
    assert {p: (root / p).read_bytes() for p in before} == before


def test_problems_are_reported(tmp_path):
    root = _copy(tmp_path)
    path = root / "docs/spec/conformance/README.md"
    path.write_text(path.read_text(encoding="utf-8").replace("conforms to version ", "conforms to version 1."),
                    encoding="utf-8")
    assert len(tool.problems(str(root))) == 1
