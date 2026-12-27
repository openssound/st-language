"""
Prove casuali: brani generati a caso, controllati con proprieta' che valgono
per ogni brano valido (nessun errore imprevisto, note MIDI chiuse, battute
MusicXML intere, riscritture che non cambiano il suono).

Il seme e' fisso, quindi il risultato e' sempre lo stesso. Per provarne altri:

    ST_RANDOM_SEED=7 ST_RANDOM_SONGS=1000 python -m pytest tests/test_random_songs.py
"""

import os
import random
import xml.etree.ElementTree as ET

import pytest

import st_language as st
from st_language.abc import project_to_abc
from st_language.midi import resolve_event_notes, song_midi_tracks
from st_language.mtxt import mtxt_to_midi_tracks, song_to_mtxt
from st_language.musicxml import project_to_musicxml
from st_language.notation import compute_token_spans, notation_warnings, parse_track_text, relative_text

SEED = int(os.environ.get("ST_RANDOM_SEED", "1"))
SONGS = int(os.environ.get("ST_RANDOM_SONGS", "80"))        # per ognuno dei quattro gruppi

NOTES = ["c", "d", "eb", "f#", "g", "a", "b", "2c", "c*5", "bn", "e♭", "f♯", "cb*4", "b#", "c!", "dx", "e_", "3g*2"]
CHORDS = ["C", "Am7", "F#m7b5", "Bb", "G7/B", "2Cmaj7.drop2", "E♭", "Dsus4*3", "D/F#*4", "Cb"]
DRUMS = ["kick", "bd", "sn", "hihat", "2hh"]
VALUES = [""] * 6 + ["'8", "'4.", "'16", "'8T", "'2", "'g", "'G", "'8Q"]
MARKS = [""] * 8 + ["$tr", "$fermata", "$accent", "$arp", "$mordent", "$turn", "$trem", "<", ">"]
GRIDS = ["4:", "8:", "16:", "8T:", "16Q:", "4S:", "8D:", "2:"]
STATES = ["p@", "f@", "100@", "swing=66", "swing=50", "shift=20", "arp=up,8", "arp=off", "rel:", "abs:", "key=G",
          "key=Ebm", "key=off", "transpose=3", "transpose=-2", "reset:"]
PHRASES = ["vol=50 >> c d vol=100", "pan=-0.5", "bend=2", "p@ >> c d e f@", "tempo=90 >> c d tempo=60", "tempo=2",
           "SON c SOFF", '"la- la"', '$"rit."', "$Am7", "c~ c", "c( d e)", "C~ C", "c*4>d*4", "2c>3d", "c>e>c"]
CALLS = ["%A", "2%A", "%B", "%A+3", "%A.retro", "%A.octave(1)", "%A.step(2)", "%A.canon('2,3)", "%A.thirds",
         "%A.augment(2)", "%A.sequence(3,-1)", "2%A.vel(-20)+2", "%B.arpeggio(up,8)"]


def _token(r, depth):
    kind = r.random()
    if kind < .45:
        return r.choice(NOTES) + r.choice(VALUES) + r.choice(MARKS)
    if kind < .55:
        return r.choice(CHORDS) + r.choice(VALUES) + r.choice(MARKS)
    if kind < .63:
        return r.choice(DRUMS + ["r", "2r", "r'8"])
    if kind < .69:
        return "[" + " ".join(r.choice(NOTES + CHORDS[:4] + DRUMS[:3]) for _ in range(r.randint(1, 3))) + "]"
    if kind < .86:
        return r.choice(r.choice([GRIDS, STATES, PHRASES]))
    if kind < .93:
        return r.choice(CALLS)
    if depth < 2 and kind < .96:
        return r.choice(["2(", "3(", "("]) + _sequence(r, depth + 1) + ")"
    if depth < 1 and kind < .985:
        return "{" + " ; ".join(_sequence(r, depth + 1) for _ in range(r.randint(1, 3))) + "}"
    return r.choice(["|: c d :|", "|: c d |1. e f :| |2. g a ||", "|"]) if depth < 1 else "c"


def _sequence(r, depth):
    return " ".join(_token(r, depth) for _ in range(r.randint(1, 5)))


def _song_text(r):
    head = "".join(r.choice(lines) for lines in (
        ["", "Levare: 1\n", "Levare: 1/2\n"], ["", "Metrica: 3/4\n", "Metrica: 6/8\n", "Metrica: 1: 4/4, 2: 7/8\n"],
        ["", "Tonalita: Eb\n", "Tonalita: 1: C, 2: G\n"], ["", "Tempo: 101.4 BPM\n", "Tempo: 2: 100, 3: 80\n"]))
    patterns = (" ".join(r.choice(NOTES + ["r", "8:", "p@"]) for _ in range(3)),
                " ".join(r.choice(CHORDS + NOTES) for _ in range(3)))
    text = f"ST: 2.13\n{head}\nPattern %A:\n{patterns[0]}\n\nPattern %B:\n{patterns[1]}\n\n"
    for _ in range(r.randint(1, 2)):
        instrument = r.choice(["Piano", "Bass", "Guitar", "Trumpet", "Drums"])
        text += f"Traccia T{r.randint(1, 3)} [{instrument}]:\n{_sequence(r, 0)}\n\n"
    return text


def _sound(song):
    return [[(e.start, e.duration, e.kind, e.velocity, resolve_event_notes(e, t.instrument)[0])
             for e in t.parsed_events(song.patterns, meter=song.meter()) if e.kind != "harmony"] for t in song.tracks]


def _check_note_offs(tracks):
    for track in tracks:
        sounding = {}
        for _tick, _order, message in sorted(track, key=lambda e: (e[0], e[1])):
            if message[0] & 0xE0 == 0x80:
                on = message[0] & 0xF0 == 0x90 and message[2]
                sounding[message[1]] = sounding.get(message[1], 0) + (1 if on else -1)
        assert not any(sounding.values())


def _check_bars(song, xml):
    for part in ET.fromstring(xml[xml.index("<score-partwise"):]).iter("part"):
        divisions = quarters = 0
        for number, measure in enumerate(part.iter("measure")):
            position = 0
            ends = []
            for child in measure:
                if child.tag == "attributes":
                    divisions = int(child.findtext("divisions", str(divisions)))
                    if child.find("time") is not None:
                        quarters = int(child.findtext("time/beats")) * 4 / int(child.findtext("time/beat-type"))
                elif child.tag == "note" and child.find("chord") is None and child.find("grace") is None:
                    assert int(child.findtext("duration")) > 0
                    position += int(child.findtext("duration"))
                elif child.tag == "backup":
                    ends.append(position)
                    position -= int(child.findtext("duration"))
            length = song.pickup if song.pickup and number == 0 else quarters
            assert set(ends + [position]) == {length * divisions}


def _check_song(text):
    """False se il brano generato non e' valido (e non si prova)."""
    song = st.read_song(text)
    try:
        sound = _sound(song)
    except st.NotationError:
        return False
    _check_note_offs(song_midi_tracks(song)[0])
    mtxt_to_midi_tracks(song_to_mtxt(song))
    project_to_abc(song)
    _check_bars(song, project_to_musicxml(song))
    for style in ("symbols", "ascii"):
        assert _sound(st.read_song(st.normalize_accidentals(text, style))) == sound
    for track in song.tracks:
        octave = track.instrument.default_octave
        notation_warnings(track.text, song.patterns, song.time_sig, song.metrica_changes, default_octave=octave)
        compute_token_spans(track.text, song.patterns, default_octave=octave, meter=song.meter())
        events = [parse_track_text(t, song.patterns, default_octave=octave)
                  for t in (track.text, relative_text(track.text, octave))]
        notes = [[(e.start, resolve_event_notes(e, track.instrument)[0]) for e in evs if e.kind == "note"]
                 for evs in events]
        assert notes[0] == notes[1]
    return True


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("group", range(4))
def test_random_songs(group):
    r = random.Random(f"{SEED}-{group}")
    valid = 0
    for _ in range(SONGS):
        text = _song_text(r)
        try:
            valid += _check_song(text)
        except Exception as e:
            raise AssertionError(f"{type(e).__name__}: {e}\n--- brano ---\n{text}") from e
    assert valid > SONGS / 3
