"""
Miglioramenti dopo la 2.13: avvisi di 'check', limite alle ripetizioni,
velocita' delle partiture, ottave relative nei gruppi ripetuti.
"""

import time

import pytest

import st_language as st
from st_language import cli
from st_language.abc import project_to_abc
from st_language.chords import pitch_to_midi
from st_language.musicxml import project_to_musicxml
from st_language.notation import MAX_EXPANSION, notation_warnings, parse_track_text, relative_text


def _warnings(text):
    return st.read_song(text).file_warnings


# ------------------------------------------------------------------ avvisi

def test_notes_after_an_empty_line_give_a_warning():
    text = "Piano:\n  4: c d\n\n  e f | g\n  a b\n\nFlute:\n  c\n"
    (line, message), = _warnings(text)
    assert line == 4 and "outside any track" in message


def test_voice_block_outside_a_track_gives_a_warning():
    assert [n for n, _m in _warnings("Piano:\n  c\n\n{ c d ;\n  e f }\n")] == [4]


@pytest.mark.parametrize("free", ["Strofa allegra, da ripetere", "// c d e", "---", "(aperta"])
def test_free_text_gives_no_warning(free):
    assert not _warnings(f"{free}\n\nPiano:\n  c\n\n{free}\n")


@pytest.mark.parametrize("block, name", [("Mixer Pino:\n  volume=50", "Mixer Pino"),
                                         ('Box Pino "Uno" |0:\n  c', "Box Pino")])
def test_blocks_of_a_missing_track_give_a_warning(block, name):
    assert any(n == 4 and name in m for n, m in _warnings(f"Piano:\n  c\n\n{block}\n"))
    assert not _warnings("Pino:\n".replace("Pino", "Piano") + "  c\n\nMixer Piano:\n  volume=50\n")


def test_check_reports_errors_of_unused_patterns_only(tmp_path, capsys):
    path = tmp_path / "a.st"
    path.write_text("ST: 2.13\n\nPattern %A:\n  %B\n\nPattern %B:\n  c d\n\nPattern %C:\n  c zzz\n\nPiano:\n  %A\n",
                    encoding="utf-8")
    assert cli.main(["check", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Pattern %C: warning" in out and "zzz" in out
    assert "%A:" not in out and "%B:" not in out


@pytest.mark.parametrize("option", [["--time", "pippo"], ["--time", "4/0"], ["--time", "0/4"], ["--time", "4"],
                                    ["--tempo", "nan"], ["--tempo", "0"], ["--tempo=-5"]])
def test_wrong_options_are_refused(option, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["check", "x.st"] + option)
    assert e.value.code == 2 and option[0].split("=")[0] in capsys.readouterr().err


def test_time_option_still_works(tmp_path):
    path = tmp_path / "a.st"
    path.write_text("4: c d e", encoding="utf-8")
    assert cli.main(["check", str(path), "--time", "3/4"]) == 0


# ------------------------------------------------------------------ limite alle ripetizioni

NESTED = "".join(f"Pattern %P{i}:\n  " + (f"%P{i - 1} " * 10 if i else "c d") + "\n\n" for i in range(9))


@pytest.mark.parametrize("head", ["", "ST: 2.13\n\n"])
@pytest.mark.parametrize("text", [
    "Piano:\n  99999999(c)\n", "Piano:\n  999(999(999(c)))\n", "Piano:\n  9999(9999({ c ; d }))\n",
    "Pattern %A:\n  c d\n\nPiano:\n  99999999%A\n", "Pattern %A:\n  c\n\nPiano:\n  99999999%A.octave(1)\n",
    "Pattern %A:\n  c\n\nPiano:\n  %A.sequence(99999999,1)\n",
    "Pattern %A:\n  9999999C\n\nPiano:\n  %A.arpeggio(up,16)\n", NESTED + "Piano:\n  %P8\n",
])
def test_too_many_repetitions_are_an_error(head, text):
    start = time.perf_counter()
    song = st.read_song(head + text)
    body = song.tracks[0].text
    with pytest.raises(st.NotationError, match="Too many repetitions"):
        parse_track_text(body, song.patterns)
    notation_warnings(body, song.patterns)
    assert time.perf_counter() - start < 20


def test_many_repetitions_below_the_limit_still_play():
    assert sum(e.kind == "note" for e in parse_track_text("20000(c)", {})) == 20000
    assert len(parse_track_text("c " * (MAX_EXPANSION + 10), {})) == MAX_EXPANSION + 10    # scritte per esteso


# ------------------------------------------------------------------ velocita' delle partiture

@pytest.mark.parametrize("export", [project_to_musicxml, project_to_abc])
def test_long_scores_take_linear_time(export):
    def seconds(notes):
        song = st.read_song("Flute:\n  8: " + "c d e f " * (notes // 4) + "\n")
        times = []
        for _ in range(2):
            start = time.perf_counter()
            export(song)
            times.append(time.perf_counter() - start)
        return min(times)
    # otto volte le note: circa 8 volte il tempo (con la ricerca di prima oltre 40)
    assert seconds(12000) < 25 * seconds(1500)


# ------------------------------------------------------------------ ottave relative nei gruppi

@pytest.mark.parametrize("body", [
    "c 2(g rel: a b) c", "c 3(b*5 rel: d g) e", "rel: g 2(c abs: b*2) c", "c 2(g key=D f rel: c) f",
    "c 2(2(b rel: g) c) d", "rel: c 2(b g) d", "0(rel:) c g",
])
def test_relative_text_keeps_the_notes_of_repeated_groups(body):
    def notes(text):
        return [(e.start, e.letter, e.octave) for e in parse_track_text(text, {}) if e.kind == "note"]
    assert notes(relative_text(body, 4)) == notes(body)


@pytest.mark.parametrize("function", ["step(2)", "thirds", "sequence(3,-1)", "canon('2,3)", "octave(1)",
                                      "grado(2)", "terze", "progressione(3,-1)", "canone('2,3)"])
@pytest.mark.parametrize("key", [None, "G"])
def test_relative_text_keeps_the_key_of_functions(function, key):
    patterns = {"A": st.Pattern("A", ["d", "f", "g"])}
    body = f"c key=Ebm %A.{function} e key=off 2(f %A.{function})"

    def pitches(text):
        return [(e.start, pitch_to_midi(e.letter, e.octave)) for e in parse_track_text(text, patterns)
                if e.kind == "note"]
    assert pitches(relative_text(body, 4, key)) == pitches(body)


def test_relative_text_leaves_simple_groups_whole():
    assert relative_text("2(c d) e", 4) == "rel: 2(c d) e"
