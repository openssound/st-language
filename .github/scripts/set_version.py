"""
Il numero di versione in tutti i punti in cui e' scritto.

    python .github/scripts/set_version.py            dice che versione c'e', e se i punti coincidono
    python .github/scripts/set_version.py 2.15.0     la cambia dappertutto

Cambiandola, la voce «Dopo la X (non ancora pubblicata)» dell'appendice della
specifica diventa quella della versione nuova; senza quella voce, ne' una gia'
scritta per la versione, si ferma senza toccare niente. Commit, tag e
pubblicazione restano a chi lo usa.
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFORMANCE = "docs/spec/conformance/"
# (file, espressione col numero nel gruppo 2, com'e' scritto): "full" 2.14.1,
# "short" 2.14, "tuple" 2, 14. Ognuna deve trovarsi una volta sola.
PLACES = [
    ("pyproject.toml", r'(?m)(^version = ")([\d.]+)(")', "full"),
    ("st_language/__init__.py", r'(?m)(^__version__ = ")([\d.]+)(")', "full"),
    ("st_language/stfile.py", r"(?m)(^LANGUAGE_VERSION = \()(\d+, \d+)(\))", "tuple"),
    ("docs/spec/ST-language.md", r"(?m)(^\*\*Version )([\d.]+)(\*\*)", "short"),
    ("docs/spec/ST-language.md", r"(\| `ST: )([\d.]+)(` \| version of the language)", "short"),
    ("docs/spec/ST-language.it.md", r"(?m)(^\*\*Versione )([\d.]+)(\*\*)", "short"),
    ("docs/spec/ST-language.it.md", r"(\| `ST: )([\d.]+)(` \| versione del linguaggio)", "short"),
    (CONFORMANCE + "make_cases.py", r'("spec_version": ")([\d.]+)(")', "short"),
    (CONFORMANCE + "cases.json", r'("spec_version": ")([\d.]+)(")', "short"),
    (CONFORMANCE + "README.md", r"(conforms to version )([\d.]+)( )", "short"),
    (CONFORMANCE + "README.md", r'("spec_version": ")([\d.]+)(")', "short"),
    (CONFORMANCE + "README.md", r"(alla versione )([\d.]+)( )", "short"),
]
UNRELEASED = [
    ("docs/spec/ST-language.md", r"\*\*After [\d.]+\*\* \(not yet released\)"),
    ("docs/spec/ST-language.it.md", r"\*\*Dopo la [\d.]+\*\* \(non ancora pubblicata\)"),
]


def _written(version: str, form: str) -> str:
    major, minor, _patch = version.split(".")
    return {"full": version, "short": f"{major}.{minor}", "tuple": f"{major}, {minor}"}[form]


def _entry(version: str) -> str:
    """Il titolo della voce nell'appendice: 2.14 per la 2.14.0, 2.14.1 per la 2.14.1."""
    return f"**{version[:-2] if version.endswith('.0') else version}**"


def _load(root: str) -> dict:
    texts = {}
    for path in {path for path, *_rest in PLACES}:
        with open(os.path.join(root, path), encoding="utf-8", newline="") as f:
            texts[path] = f.read()
    return texts


def problems(root: str = ROOT) -> list:
    """I punti che non coincidono con la versione di pyproject.toml."""
    texts = _load(root)
    version = re.search(PLACES[0][1], texts[PLACES[0][0]]).group(2)
    out = []
    for path, pattern, form in PLACES:
        found = [m.group(2) for m in re.finditer(pattern, texts[path])]
        if found != [_written(version, form)]:
            out.append(f"{path}: {found or 'numero non trovato'}, dovrebbe essere {_written(version, form)}")
    for path, _pattern in UNRELEASED:
        if f"\n{_entry(version)} — " not in texts[path]:
            out.append(f"{path}: manca la voce {_entry(version)} nell'appendice")
    return out


def set_version(version: str, root: str = ROOT) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit(f"versione non valida: {version} (serve X.Y.Z)")
    texts = _load(root)
    for path, pattern, form in PLACES:
        texts[path], count = re.subn(pattern, lambda m: m.group(1) + _written(version, form) + m.group(3), texts[path])
        if count != 1:
            sys.exit(f"{path}: il numero di versione si trova {count} volte invece di una; niente e' cambiato")
    for path, pattern in UNRELEASED:
        texts[path], count = re.subn(pattern, lambda m: _entry(version), texts[path])
        if count > 1 or f"\n{_entry(version)} — " not in texts[path]:
            sys.exit(f"{path}: scrivi prima le novita' nell'appendice («Dopo la ...»); niente e' cambiato")
    for path, text in texts.items():
        with open(os.path.join(root, path), "w", encoding="utf-8", newline="") as f:
            f.write(text)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    if len(sys.argv) == 2:
        set_version(sys.argv[1])
    wrong = problems()
    print("\n".join(wrong) if wrong else "la versione e' la stessa dappertutto")
    sys.exit(1 if wrong else 0)
