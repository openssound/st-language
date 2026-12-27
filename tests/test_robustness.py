"""
Correzioni dopo la 2.13: tracce con lo stesso nome, percussioni su strumenti
intonati, tempi lentissimi, copie .bak, ottave relative dopo un blocco, BOM,
valori sbagliati nei file .st e MTXT, tempo iniziale, durata delle battute.
"""

import re
import xml.etree.ElementTree as ET

import pytest

import st_language as st
from st_language import cli
from st_language.abc import project_to_abc
from st_language.midi import song_midi_tracks
from st_language.mtxt import MtxtError, mtxt_to_midi_tracks, song_to_mtxt
from st_language.musicxml import project_to_musicxml
from st_language.stfile import parse_pickup

BOM = "\ufeff"


def _pitches(track):
    return [m[1] for _t, _o, m in track if m[0] & 0xF0 == 0x90]


def _tempos(track):
    return [(t, int.from_bytes(m[3:], "big")) for t, _o, m in track if m[:2] == b"\xff\x51"]


def _score(song):
    xml = project_to_musicxml(song)
    return ET.fromstring(xml[xml.index("<score-partwise"):])


def _score_pitches(part):
    steps = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    return [(int(p.find("octave").text) + 1) * 12 + steps[p.find("step").text] + int(p.findtext("alter", "0"))
            for p in part.iter("pitch")]


# ------------------------------------------------------------------ tracce con lo stesso nome

SAME_NAME = "Flute:\n  4: c d e f\n\nFlute:\n  4: g g g\n"


def test_tracks_with_the_same_name_are_all_exported():
    song = st.read_song(SAME_NAME)
    first, second = ([72, 74, 76, 77], [79, 79, 79])
    assert [_pitches(t) for t in song_midi_tracks(song)[0][1:]] == [first, second]
    assert [_score_pitches(p) for p in _score(song).iter("part")] == [first, second]
    abc = project_to_abc(song)
    assert "c2 d2 e2 f2" in abc and "g2 g2 g2" in abc
    mtxt = song_to_mtxt(song)
    assert "note C5" in mtxt and "note G5" in mtxt and "ch=0" in mtxt and "ch=1" in mtxt


def test_tracks_with_the_same_name_give_a_warning():
    song = st.read_song(SAME_NAME)
    assert [line for line, _m in song.file_warnings] == [4]
    assert "Flute" in song.file_warnings[0][1]
    assert not st.read_song("Flute:\n  c\n\nFlute 2:\n  c\n").file_warnings


def test_inline_tempo_of_a_track_with_a_repeated_name_counts():
    song = st.read_song("Piano:\n  4: tempo=60 c\n\nPiano:\n  4: c tempo=90 c\n")
    assert _tempos(song_midi_tracks(song)[0][0]) == [(0, 1_000_000), (480, 666_667)]


# ------------------------------------------------------------------ percussioni su strumenti intonati

@pytest.mark.parametrize("instrument", ["Guitar", "Piano", "Flute"])
def test_drum_name_on_a_melodic_track_is_the_note_it_plays(instrument):
    song = st.read_song(f"{instrument}:\n  4: c*4 kick [e*4 snare] hihat'g d*4\n")
    played = _pitches(song_midi_tracks(song)[0][1])
    assert sorted(_score_pitches(_score(song))) == sorted(played)
    assert "[]" not in project_to_abc(song)


# ------------------------------------------------------------------ tempi lentissimi

@pytest.mark.parametrize("text", ["Tempo: 0 BPM\n\nPiano:\n  c\n", "Piano:\n  tempo=1 c\n",
                                  "Piano:\n  tempo=5 c$fermata\n"])
def test_very_slow_tempo_is_the_slowest_midi_can_write(text):
    song = st.read_song(text)
    assert (0, 0xFFFFFF) in _tempos(song_midi_tracks(song)[0][0])
    assert "tempo 3.576" in song_to_mtxt(song)


def test_very_slow_tempo_in_mtxt():
    assert _tempos(mtxt_to_midi_tracks("mtxt 1.0\n0 tempo 2\n")[0]) == [(0, 0xFFFFFF)]


# ------------------------------------------------------------------ copie .bak

def test_accidentals_twice_keeps_the_original(tmp_path, capsys):
    path = tmp_path / "a.st"
    original = "Piano:\n  4: eb // prima\n"
    path.write_text(original, encoding="utf-8")
    assert cli.main(["accidentals", str(path)]) == 0
    assert cli.main(["accidentals", str(path), "--style", "ascii"]) == 0
    assert (tmp_path / "a.st.bak").read_text(encoding="utf-8") == original
    assert "e♭" in (tmp_path / "a.st.bak2").read_text(encoding="utf-8")


def test_upgrade_does_not_overwrite_a_backup(tmp_path, capsys):
    path = tmp_path / "a.st"
    original = "Pattern %A:\n8: c\n\nPiano:\n%A d\n"
    path.write_text(original, encoding="utf-8")
    (tmp_path / "a.st.bak").write_text("altro", encoding="utf-8")
    assert cli.main(["upgrade", str(path)]) == 0
    assert (tmp_path / "a.st.bak").read_text(encoding="utf-8") == "altro"
    assert (tmp_path / "a.st.bak2").read_text(encoding="utf-8") == original


# ------------------------------------------------------------------ rel: dopo un blocco trasposto

@pytest.mark.parametrize("semitones", [-7, 0, 5, 7, 12])
def test_relative_octave_after_a_transposed_block(semitones):
    def last(body):
        ev = st.parse(f"rel: transpose={semitones} {body}")[-1]
        return ev.letter, ev.octave
    assert last("[c e] b") == last("c b")
    assert last("[C g] c") == last("g c")


# ------------------------------------------------------------------ BOM

def test_bom_does_not_hide_the_first_line(tmp_path):
    path = tmp_path / "bom.st"
    path.write_text(BOM + "Tempo: 96 BPM\n\nPiano:\n  c\n", encoding="utf-8")
    assert st.load_song(str(path)).tempo_bpm == 96
    path.write_text(BOM + "4: c d", encoding="utf-8")
    assert len(st.load_song(str(path)).tracks[0].parsed_events({})) == 2


def test_bom_in_rewritten_files_and_mtxt():
    body = "Pattern %A:\n8: c\n\nPiano:\n%A d\n"
    assert st.upgrade_song_text(BOM + body) == st.upgrade_song_text(body)
    assert st.upgrade_song_text(BOM + "ST: 2.12\n" + body) == "ST: 2.12\n" + body
    assert st.normalize_accidentals(BOM + "Tonalita: Bb\n") == "Tonalita: B♭\n"
    assert st.declare_language_version(BOM + "ST: 2.12\nPiano:\n  c♯\n").startswith("ST: 2.13\n")
    assert mtxt_to_midi_tracks(BOM + "mtxt 1.0\n0 tempo 100\n")


# ------------------------------------------------------------------ valori sbagliati nei file .st

def test_pickup_values():
    assert [parse_pickup(raw) for raw in ("1", "1.5", "1/2", "1.5/2")] == [1, 1.5, 0.5, 0.75]
    with pytest.raises(ValueError):
        parse_pickup("1/0")
    song = st.read_song("Levare: 1/0\n\nPiano:\n  c\n")
    assert song.pickup == 0 and song.file_warnings[0][0] == 1


@pytest.mark.parametrize("value", ["nan", "inf"])
def test_mixer_value_that_is_not_a_number_is_ignored(value):
    part = st.read_song(f"Piano:\n  c\n\nMixer Piano:\n  volume={value} pan={value} reverb={value}\n").tracks[0]
    assert (part.volume, part.pan) == (100, 64)


def test_unreadable_pattern_does_not_stop_the_file(tmp_path, capsys):
    text = "ST: 2.13\n\nPattern %X:\n  4: (c d\n\nPiano:\n  "
    song = st.read_song(text + "c\n")
    assert [line for line, _m in song.file_warnings] == [3] and "X" not in song.patterns
    path = tmp_path / "p.st"
    path.write_text(text + "%X\n", encoding="utf-8")
    assert cli.main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert "not closed" in out and "'%X'" in out


# ------------------------------------------------------------------ comandi: un messaggio, non un traceback

@pytest.mark.parametrize("command", ["upgrade", "accidentals", "check", "midi"])
def test_file_that_is_not_utf8(tmp_path, capsys, command):
    path = tmp_path / "latin.st"
    path.write_bytes(b"Piano:\n  c // caff\xe8\n")
    assert cli.main([command, str(path)]) == 2
    assert "latin.st" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["latin.st"]


def test_accidentals_on_a_syntax_error(tmp_path, capsys):
    path = tmp_path / "a.st"
    path.write_text("Piano:\n  (eb\n", encoding="utf-8")
    assert cli.main(["accidentals", str(path)]) == 1
    assert "not closed" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == "Piano:\n  (eb\n"


@pytest.mark.parametrize("command", ["midi", "musicxml", "abc", "mtxt"])
def test_output_that_cannot_be_written(tmp_path, capsys, command):
    path = tmp_path / "a.st"
    path.write_text("Piano:\n  c\n", encoding="utf-8")
    assert cli.main([command, str(path), "-o", str(tmp_path / "manca" / "x")]) == 2
    assert "a.st" in capsys.readouterr().err


@pytest.mark.parametrize("line", [
    "ch=-1", "ch=5000", "ch=0 dur=nan", "inf note ch=0 C4", "nan note ch=0 C4", "1e300 note ch=0 C4",
    "0 note ch=0 C4 dur=-1", "0 note ch=0 C4 dur=1e300", "0 note ch=0 C4 vel=inf", "0 note ch=9999 C4",
    "0 tempo nan", "0 tempo inf", "0 cc ch=0 volume nan",
])
def test_wrong_values_in_mtxt_name_the_line(line):
    with pytest.raises(MtxtError, match="Line 2"):
        mtxt_to_midi_tracks("mtxt 1.0\n" + line + "\n")


def test_last_mtxt_channel_can_be_written(tmp_path):
    st.mtxt_to_midi("mtxt 1.0\n0 note ch=4095 C4\n", str(tmp_path / "x.mid"))
    assert (tmp_path / "x.mid").read_bytes().startswith(b"MThd")


# ------------------------------------------------------------------ tempo iniziale

def test_tempo_list_that_starts_later_writes_the_song_tempo_first():
    song = st.read_song("Tempo: 3: 120, 5: 60\n\nPiano:\n  4: c\n")
    assert _tempos(song_midi_tracks(song)[0][0]) == [(0, 500_000), (3840, 500_000), (7680, 1_000_000)]
    assert "0.0 tempo 120.0" in song_to_mtxt(song)
    assert "Q:1/4=120" in project_to_abc(song)
    assert next(_score(song).iter("per-minute")).text == "120"


# ------------------------------------------------------------------ MusicXML: battute intere

@pytest.mark.parametrize("body", [
    "8S: c d 4: e", "16S: c 8: d", "8Q: c 16S: d 4: e", "8T: c 8S: d 8Q: e", "4: c d e f",
    '8S: r $"dolce" c 4: d', "8S: 3r'16 $Am7 c'8T e",
])
def test_every_musicxml_bar_has_its_full_length(body):
    score = _score(st.read_song("Flute:\n  " + body + "\n"))
    divisions = int(next(score.iter("divisions")).text)
    for measure in score.iter("measure"):
        lengths = [int(n.find("duration").text) for n in measure.iter("note")
                   if n.find("chord") is None and n.find("grace") is None]
        assert sum(lengths) == 4 * divisions and all(lengths)


def test_simple_scores_keep_their_divisions():
    assert re.search(r"<divisions>16</divisions>", project_to_musicxml(st.read_song("Flute:\n  4: c 8: d e\n")))


def test_state_effect_can_be_replaced_by_soundtext(monkeypatch):
    """SoundText (core/_st.py) sostituisce notation._state_effect con una
    funzione di tre parametri: i brani di prima della 2.12 si aprono lo stesso."""
    from st_language import notation
    library = notation._state_effect

    def replaced(tokens, patterns, seen=()):
        return library(tokens, patterns, seen)

    text = "Pattern %B:\n  8: d\n\nPattern %A:\n  2(%B) { %B ; e }\n\nPiano:\n  %A c\n"
    expected = st.upgrade_song_text(text)
    monkeypatch.setattr(notation, "_state_effect", replaced)
    assert st.upgrade_song_text(text) == expected and "%A 8: c" in expected
