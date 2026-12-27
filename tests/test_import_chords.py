"""La traccia che suona le sigle degli accordi di una partitura importata."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import st_language as st
from st_language import cli

LEAD = ('X:1\nT:Lead\nM:4/4\nL:1/4\nK:G\n|: "G"G2 "Am7/C"A2 | "D7"d4 :| "N.C."z2 "G"G2 | G4 | "Em"e4 '
        '|1 "C"c4 :|2 "G"G4 |]\n')


def _chords(text):
    song = st.read_song(text)
    assert song.file_warnings == []
    assert all(st.validate(track.text, song.patterns)[0] for track in song.tracks)
    track = song.tracks[-1]
    assert track.name.startswith("Accordi")
    return track, [(e.symbol + (f"/{e.bass}" if e.bass else ""), e.start, e.duration)
                   for e in track.parsed_events(song.patterns) if e.kind == "chord"]


def test_chords_follow_the_repeats():
    text, warnings = st.abc_to_text(LEAD, chord_track=True)
    track, chords = _chords(text)
    first = [("G", 0, 2), ("Am7/C", 2, 2), ("D7", 4, 4)]
    second = [("G", 2, 2), ("G", 4, 4), ("Em", 8, 4)]              # N.C. tace; G si ribatte alla battuta dopo
    assert chords == (first + [(c, s + 8, d) for c, s, d in first]
                      + [(c, s + 16, d) for c, s, d in second] + [("C", 28, 4)]
                      + [(c, s + 32, d) for c, s, d in second] + [("G", 44, 4)])
    assert warnings == [] and not track.mute and "|:" in track.text


def test_the_melody_does_not_change():
    plain, chords = st.abc_to_text(LEAD)[0], st.abc_to_text(LEAD, chord_track=True)[0]
    assert "Accordi" not in plain and chords.startswith(plain)
    assert "$Am7/C" in plain


def test_muted_when_other_parts_play_the_harmony():
    text, _ = st.abc_to_text('X:1\nL:1/4\nK:C\nV:1\n"C"c4|\nV:2\n"F"C4|\n', chord_track=True)
    track, chords = _chords(text)
    assert track.mute and chords == [("C", 0, 4)]                  # vale la sigla della prima parte


def test_without_chord_symbols():
    text, warnings = st.abc_to_text('X:1\nL:1/4\nK:C\nc4|\n', chord_track=True)
    assert "Accordi" not in text and len(warnings) == 1


def test_musicxml_and_a_part_with_the_same_name(tmp_path):
    def harmony(step, kind):
        return f"<harmony><root><root-step>{step}</root-step></root><kind>{kind}</kind></harmony>"

    def note(step, duration):
        return f"<note><pitch><step>{step}</step><octave>5</octave></pitch><duration>{duration}</duration></note>"
    xml = ('<score-partwise><part-list><score-part id="P1"><part-name>Accordi</part-name></score-part></part-list>'
           '<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats>'
           '<beat-type>4</beat-type></time></attributes>' + harmony("A", "minor-seventh") + note("C", 3)
           + harmony("D", "dominant") + note("D", 1) + '</measure><measure number="2">' + note("E", 2)
           + '<harmony><root><root-step>C</root-step></root><kind>none</kind></harmony>' + note("F", 2)
           + '</measure></part></score-partwise>')
    text, warnings = st.musicxml_to_text(xml, chord_track=True)
    track, chords = _chords(text)
    assert track.name == "Accordi 2" and warnings == []
    assert chords == [("Am7", 0, 3), ("D7", 3, 1), ("D7", 4, 2)]
    path = tmp_path / "a.musicxml"
    path.write_text(xml, encoding="utf-8")
    assert len(st.from_musicxml(str(path), chord_track=True).tracks) == 2 and len(st.from_musicxml(str(path)).tracks) == 1


@pytest.mark.parametrize("options, tracks", [([], 1), (["--chords"], 2)])
def test_the_command(tmp_path, options, tracks):
    (tmp_path / "lead.abc").write_text(LEAD, encoding="utf-8")
    out = tmp_path / "lead.st"
    assert cli.main(["import", str(tmp_path / "lead.abc"), "-o", str(out), *options]) == 0
    assert len(st.read_song(out.read_text(encoding="utf-8")).tracks) == tracks
