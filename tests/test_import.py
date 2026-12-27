"""Importazione da MusicXML e ABC: campioni scritti a mano, andata e ritorno
con le esportazioni, errori e comando 'import'."""

import collections
import io
import json
import os
import random
import zipfile

import pytest

import st_language as st
from st_language import cli
from st_language.abc import project_to_abc
from st_language.musicxml import _monophonic, _track_items, project_to_musicxml

from test_random_songs import _song_text


# ------------------------------------------------------------------ aiuti

def _body(text):
    """Il testo della prima traccia, su una riga."""
    return " ".join(text.partition("]:\n")[2].split("\n\n")[0].split())


def _sounds(song):
    """Per traccia, {(inizio, fine, altezza o colpo)} con le note legate unite."""
    out = []
    for part in song.tracks:
        items, _extra = _track_items(part.parsed_events(song.patterns, meter=song.meter()), part.instrument, False, None)
        voices = collections.defaultdict(list)
        for item in items:
            voices[item.voice].append(item)
        out.append({(round(float(i.start), 3), round(float(i.end), 3), what) for lane in voices.values()
                    for i in _monophonic(lane) for what in [p.midi for p in i.pitches] + i.drums})
    return out


def _clean(text):
    """Il brano riletto, che non deve dare avvisi."""
    song = st.read_song(text)
    assert song.file_warnings == []
    for part in song.tracks:
        assert st.validate(part.text, song.patterns)[0]
        issues = st.check(part.text, song.patterns, time_sig=song.time_sig, metrica_changes=song.metrica_changes,
                          pickup=song.pickup)
        assert issues == [], (issues[0].message, part.text)
    return song


def _abc(body, header="M:4/4\nL:1/4\nK:C"):
    text, messages = st.abc_to_text(f"X:1\n{header}\n{body}\n")
    return _body(text), messages, _clean(text)


def _starts(song, track=0):
    return [(start, what) for start, _end, what in sorted(_sounds(song)[track], key=lambda n: (n[0], str(n[2])))]


NOTE = ("<note>{chord}<pitch><step>{step}</step>{alter}<octave>{octave}</octave></pitch><duration>{duration}</duration>"
        "{tie}<voice>{voice}</voice>{extra}</note>")


def _n(name, duration=1, voice=1, extra="", chord=False, tie=""):
    alter = f"<alter>{ {'#': 1, 'b': -1}[name[1]] }</alter>" if len(name) == 3 else ""
    return NOTE.format(step=name[0], alter=alter, octave=name[-1], duration=duration, voice=voice, extra=extra,
                       chord="<chord/>" if chord else "", tie=f'<tie type="{tie}"/>' if tie else "")


ATTRIBUTES = ("<attributes><divisions>1</divisions><key><fifths>0</fifths></key>"
              "<time><beats>4</beats><beat-type>4</beat-type></time>{}</attributes>")


def _xml(*measures, name="Piano", extra="", part_list="", head=""):
    bars = "".join(f'<measure number="{n}">{ATTRIBUTES.format(extra) if n == 1 else ""}{m}</measure>'
                   for n, m in enumerate(measures, 1))
    return (f'<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0">{head}<part-list><score-part id="P1">'
            f'<part-name>{name}</part-name>{part_list}</score-part></part-list><part id="P1">{bars}</part></score-partwise>')


def _from_xml(*measures, **options):
    text, messages = st.musicxml_to_text(_xml(*measures, **options))
    return text, messages, _clean(text)


# ------------------------------------------------------------------ andata e ritorno

@pytest.mark.parametrize("export,convert", [(project_to_abc, st.abc_to_text), (project_to_musicxml, st.musicxml_to_text)],
                         ids=["abc", "musicxml"])
def test_export_and_import_give_the_same_notes(export, convert):
    """Canzoni a caso: cio' che si esporta e si rilegge suona uguale (a meno
    delle durate che la partitura arrotonda)."""
    rng = random.Random(int(os.environ.get("ST_RANDOM_SEED", "20260727")))
    compared = 0
    for _ in range(60):
        song = st.read_song(_song_text(rng).replace("[Drums]", "[Flute]"))
        try:
            before = _sounds(song)
        except st.NotationError:
            continue
        text, messages = convert(export(song))
        after = _sounds(_clean(text))
        if messages:                                   # una legatura che cambia voce: detta, non taciuta
            continue
        for old, new in zip(before, after):
            for one, other in ((old, new), (new, old)):
                missing = [n for n in one if n[1] - n[0] > 0.09 and not any(
                    n[2] == m[2] and abs(n[0] - m[0]) < 0.09 and abs(n[1] - m[1]) < 0.09 for m in other)]
                assert not missing, (text, missing[:3])
        compared += 1
    assert compared > 20


SONG = """ST: 2.13
Titolo: Prova
Autore: Anna
Parole: Bruno
Tempo: 100 BPM
Metrica: 3/4
Tonalita: Eb
Levare: 1

Traccia Voce [Flute]:
  4: g "la-" | |: 8: eb*5! d*5( c*5) bb 4: c*5$fermata | 3eb*5 :|

Traccia Batteria [Drums]:
  4: r | |: 8: kick hihat snare hihat [kick crash] hihat | 4: 3r :|
"""


@pytest.mark.parametrize("export,convert", [(project_to_abc, st.abc_to_text), (project_to_musicxml, st.musicxml_to_text)],
                         ids=["abc", "musicxml"])
def test_headers_survive(export, convert):
    text, messages = convert(export(st.read_song(SONG)))
    song = _clean(text)
    assert messages == []
    for line in ("Titolo: Prova", "Autore: Anna", "Parole: Bruno", "Tempo: 100 BPM", "Metrica: 3/4", "Tonalita: Eb",
                 "Levare: 1"):
        assert line in text
    assert _sounds(song) == _sounds(st.read_song(SONG))
    assert [t.instrument.gm_program for t in song.tracks][0] == 73
    assert song.tracks[1].instrument.is_percussion
    assert "|:" in text and "$fermata" in text and '"la-' in text


# ------------------------------------------------------------------ ABC

def test_abc_tune_with_pickup_and_endings():
    text, messages = st.abc_to_text(
        "X:1\nT:Jig\nC:Trad.\nM:6/8\nL:1/8\nQ:3/8=110\nK:Edor\n"
        'B|"Em"E3 GFG|"D"F2D "A7"AFD|1 dBA B2:|2 dBA E2||\n')
    song = _clean(text)
    assert messages == []
    assert "Levare: 1/2" in text and "Tonalita: D" in text and "Tempo: 165 BPM" in text
    assert "|1." in text and ":|" in text and "|2." in text and "$Em" in text
    midi = [what for _start, what in _starts(song)]
    assert midi == [71, 64, 67, 66, 67, 66, 62, 69, 66, 62, 74, 71, 69, 71, 71,
                    64, 67, 66, 67, 66, 62, 69, 66, 62, 74, 71, 69, 64]


@pytest.mark.parametrize("body,expected", [
    ("^F F f | F2 z2 |", [66, 66, 78, 65]),                    # l'alterazione vale per la battuta, in ogni ottava
    ("^F4- | F2 F2 |", [66, 65]),                              # la nota legata la tiene, la seguente no
    ("_B =B __B B |", [70, 71, 69, 69]),
    ("C, c' C,, C |", [48, 84, 36, 60]),
])
def test_abc_accidentals_and_octaves(body, expected):
    _text, _messages, song = _abc(body)
    assert [what for _s, what in _starts(song)] == expected


@pytest.mark.parametrize("key,sharps", [
    ("G", 1), ("Em", 1), ("Ador", 1), ("Dmix", 1), ("Bphr", 1), ("Clyd", 1), ("F#loc", 1), ("Bb", -2), ("Gm", -2),
    ("C#", 7), ("HP", 2), ("none", 0), ("Amin", 0), ("CM", 0), ("D major", 2)])
def test_abc_keys_and_modes(key, sharps):
    _text, _messages, song = _abc("F C G D | A E B2 |", f"M:4/4\nL:1/4\nK:{key}")
    altered = sum(1 for _s, midi in _starts(song) if midi % 12 in (6, 1, 8, 3, 10) or (abs(sharps) == 7))
    assert altered == (7 if abs(sharps) == 7 else abs(sharps))


def test_abc_explicit_key_accidentals():
    _text, _messages, song = _abc("B e d c |", "M:4/4\nL:1/4\nK:D =c ^g")
    assert [m for _s, m in _starts(song)] == [71, 76, 74, 72]


def test_abc_broken_rhythm_and_tuplets():
    _text, _messages, song = _abc("A>B (3cde f2 |", "M:4/4\nL:1/4\nK:C")
    assert [s for s, _m in _starts(song)][:6] == [0.0, 1.5, 2.0, 2.667, 3.333, 4.0]
    _text, _messages, song = _abc("A3/<.B/ A>>B (5:4:5A/B/c/d/e/ |", "M:none\nL:1/4\nK:C")
    assert [s for s, _m in _starts(song)][:4] == [0.0, 0.75, 1.5, 3.25]
    # il segno dopo una stanghetta non allunga la battuta gia' chiusa
    _text, _messages, song = _abc("A4 | <B4 |")
    assert [s for s, _m in _starts(song)] == [0.0, 4.0]


def test_abc_voices_overlay_and_chords():
    text, _messages = st.abc_to_text(
        "X:1\nM:4/4\nL:1/4\n%%score {R | L}\nV:R name=\"Keys\"\nV:L clef=bass\nK:C\n"
        "V:R\n[CEG]2 c2 & E4 | Z |\nV:L\nC,4 | z4 |\n")
    song = _clean(text)
    assert [t.name for t in song.tracks] == ["Keys"]
    assert _sounds(song)[0] == {(0.0, 2.0, 60), (0.0, 2.0, 64), (0.0, 2.0, 67), (2.0, 4.0, 72), (0.0, 4.0, 64),
                                (0.0, 4.0, 48)}


def test_abc_octave_clef_and_drums():
    text, _messages = st.abc_to_text("X:1\nM:4/4\nL:1/4\nK:C\nV:1 clef=treble-8\nV:2 clef=perc\n"
                                     "V:1\nC4|\nV:2\n%%MIDI channel 10\nC,, D,, ^F,, C,,|\n")
    song = _clean(text)
    assert _starts(song, 0) == [(0.0, 48)]
    assert [w for _s, w in _starts(song, 1)] == ["kick", "snare", "hihat", "kick"]


def test_abc_lyrics_align_with_notes():
    text, _messages, _song = _abc("C D E- E | F2 G2 |\nw: Al-ba chia_ * ra\nw: Due | mi~o sole", "M:4/4\nL:1/4\nK:C")
    assert '"Al- ba chia * ra"' in text                        # la nota legata non prende sillabe
    assert '"2: Due * * mi\u203fo sole"' in text


def test_abc_repeat_counts():
    _text, _messages, song = _abc("|:: C4 ::| D4 |")
    assert [m for _s, m in _starts(song)] == [60, 60, 60, 62]
    exported = project_to_abc(st.read_song("ST: 2.13\n\nTraccia T [Piano]:\n4: 3(c d e f) 2(g a g f)\n"))
    assert "::|:" in exported and "|::" in exported
    assert [m for _s, m in _starts(_clean(st.abc_to_text(exported)[0]))] == [60, 62, 64, 65] * 3 + [67, 69, 67, 65] * 2


def test_abc_dynamics_decorations_and_texts():
    text, messages, song = _abc('!p!C "^dolce"D !<(!E F | !<)!!f!.G !accent!A TB {/a}c | !boh!C4 |')
    assert '$"dolce"' in text and "$accent" in text and "$tr" in text and "'g" in text and "g!" in text
    assert ">>" in text or "<<" in text
    assert len(messages) == 1 and "boh" in messages[0]


def test_abc_navigation():
    text, _messages, _song = _abc("C4 | !segno!D4 | E4 !dacoda!| F4 !D.S.!| !coda!G4 |")
    for sign in ("$segno", "$tocoda", "$ds", "$coda"):
        assert sign in text


def test_abc_bar_rests_and_meter_change():
    text, _messages, song = _abc("C4 | Z2 | [M:3/4] D3 |")
    assert _starts(song) == [(0.0, 60), (12.0, 62)]
    assert song.metrica_changes == [(1, "4/4"), (4, "3/4")]


def test_abc_old_encoding_and_accents():
    data = "X:1\nT:Perché \\'e &agrave;\nM:4/4\nK:C\nC8|\n".encode("latin-1")
    assert "Titolo: Perché é à" in st.abc_to_text(data)[0]


def test_abc_choice_of_the_tune():
    book = "%abc\nM:3/4\nX:1\nT:Uno\nK:C\nC6|\n\nX:5\nT:Cinque\nK:G\nG6|\n"
    assert "Titolo: Uno" in st.abc_to_text(book)[0]
    text = st.abc_to_text(book, 5)[0]
    assert "Titolo: Cinque" in text and "Metrica: 3/4" in text       # l'intestazione del file vale per tutti
    with pytest.raises(st.ScoreImportError):
        st.abc_to_text(book, 9)


# ------------------------------------------------------------------ MusicXML

def test_musicxml_voices_chords_and_backup():
    text, messages, song = _from_xml(
        _n("C5", 2) + _n("E5", 2, chord=True) + _n("D5", 2) + "<backup><duration>4</duration></backup>"
        "<forward><duration>1</duration></forward>" + _n("G3", 3, voice=2))
    assert messages == []
    assert _sounds(song)[0] == {(0.0, 2.0, 72), (0.0, 2.0, 76), (2.0, 4.0, 74), (1.0, 4.0, 55)}
    assert "{" in text and ";" in text


def test_musicxml_tie_of_one_note_of_a_chord():
    """Solo il Do e' legato: resta tenuto mentre l'altra nota cambia."""
    _text, messages, song = _from_xml(
        _n("C4", 4, tie="start") + _n("E4", 4, chord=True),
        _n("C4", 4, tie="stop") + _n("F4", 4, chord=True))
    assert messages == []
    assert _sounds(song)[0] == {(0.0, 8.0, 60), (0.0, 4.0, 64), (4.0, 8.0, 65)}


def test_musicxml_tie_to_a_larger_chord():
    _text, messages, song = _from_xml(
        _n("C4", 4, tie="start"), _n("C4", 4, tie="stop") + _n("G4", 4, chord=True))
    assert messages == []
    assert _sounds(song)[0] == {(0.0, 8.0, 60), (4.0, 8.0, 67)}


def test_musicxml_rounded_triplets_become_exact():
    head = ATTRIBUTES.format("").replace("<divisions>1<", "<divisions>100<")
    triplet = "<type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    data = _xml(_n("C4", 33, extra=triplet) + _n("D4", 33, extra=triplet) + _n("E4", 34, extra=triplet) + _n("F4", 300))
    text, messages = st.musicxml_to_text(data.replace(ATTRIBUTES.format(""), head))
    _clean(text)
    assert messages == [] and "8T: c d e" in text


def test_musicxml_transposing_instrument():
    transpose = "<transpose><diatonic>-1</diatonic><chromatic>-2</chromatic></transpose>"
    text, _messages, song = _from_xml(
        _n("D5", 4), name="Clarinet in Bb", extra=transpose,
        part_list='<midi-instrument id="x"><midi-program>72</midi-program></midi-instrument>')
    assert _starts(song) == [(0.0, 72)]
    assert "Tonalita: Bb" in text
    assert song.tracks[0].instrument.gm_program == 71 and song.tracks[0].instrument.transposition == -2


def test_musicxml_navigation_and_words():
    text, _messages, _song = _from_xml(
        _n("C4", 4), "<direction><direction-type><segno/></direction-type></direction>" + _n("D4", 4),
        _n("E4", 4) + '<direction><direction-type><words>To Coda</words></direction-type><sound tocoda="c"/></direction>',
        _n("F4", 4) + '<direction><direction-type><words>D.S.</words></direction-type><sound dalsegno="s"/></direction>',
        "<direction><direction-type><coda/></direction-type></direction>" + _n("G4", 4))
    for sign in ("$segno", "$tocoda", "$ds", "$coda"):
        assert sign in text
    # le parole da sole restano parole: la musica puo' essere gia' scritta per esteso
    text, _messages, _song = _from_xml(
        _n("C4", 4) + "<direction><direction-type><words>D.C.</words></direction-type></direction>", _n("D4", 4))
    assert "$dc" not in text and '$"D.C."' in text


def test_musicxml_endings_for_more_than_one_time():
    left = '<barline location="left">{}</barline>'
    right = '<barline location="right">{}</barline>'
    text, messages, song = _from_xml(
        left.format('<repeat direction="forward"/>') + _n("C4", 4),
        left.format('<ending number="1, 2" type="start"/>') + _n("D4", 4)
        + right.format('<ending number="1, 2" type="stop"/><repeat direction="backward" times="3"/>'),
        left.format('<ending number="3" type="start"/>') + _n("E4", 4) + right.format('<ending number="3" type="stop"/>'))
    assert messages == [] and "|3." in text


def test_musicxml_drums_by_instrument_and_by_position():
    drum = ('<note><unpitched><display-step>{}</display-step><display-octave>{}</display-octave></unpitched>'
            '<duration>1</duration>{}</note>')
    _text, messages, song = _from_xml(
        drum.format("F", 4, '<instrument id="I1"/>') + drum.format("C", 5, "") + drum.format("C", 5, '<instrument id="I2"/>')
        + drum.format("F", 4, ""), name="Drumset",
        part_list='<midi-instrument id="I1"><midi-channel>10</midi-channel><midi-unpitched>37</midi-unpitched></midi-instrument>'
                  '<midi-instrument id="I2"><midi-channel>10</midi-channel><midi-unpitched>50</midi-unpitched></midi-instrument>')
    assert messages == []
    assert [w for _s, w in _starts(song)] == ["kick", "snare", "crash", "kick"]


def test_musicxml_lyrics_harmony_dynamics_and_marks():
    lyric = '<lyric number="{}"><syllabic>{}</syllabic><text>{}</text></lyric>'
    text, messages, _song = _from_xml(
        "<harmony><root><root-step>A</root-step></root><kind>minor-seventh</kind><bass><bass-step>G</bass-step></bass></harmony>"
        "<direction><direction-type><dynamics><p/></dynamics></direction-type></direction>"
        + _n("C4", 2, extra="<notations><articulations><staccato/><accent/></articulations></notations>"
             + lyric.format(1, "begin", "Al") + lyric.format(2, "single", "Oh"))
        + _n("D4", 2, extra=lyric.format(1, "end", "ba")))
    assert messages == []
    for piece in ("$Am7/G", "p@", "c!$accent", '"Al- ba"', '"2: Oh *"'):
        assert piece in text


def test_musicxml_grace_at_the_end_of_the_bar():
    grace = '<note><grace/><pitch><step>B</step><octave>4</octave></pitch><voice>1</voice></note>'
    text, messages, _song = _from_xml(_n("C5", 4) + grace, _n("D5", 4))
    assert messages == [] and "b'G 4d*5" in text
    text, messages, _song = _from_xml(_n("C5", 4) + grace)
    assert len(messages) == 1 and "b'G" not in text


def test_musicxml_timewise_and_compressed(tmp_path):
    data = ('<score-timewise><work><work-title>Due</work-title></work><part-list><score-part id="P1"><part-name>Violin'
            '</part-name></score-part></part-list><measure number="1"><part id="P1">' + ATTRIBUTES.format("")
            + _n("C5", 4) + "</part></measure></score-timewise>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("META-INF/container.xml",
                         '<container><rootfiles><rootfile full-path="s/due.xml"/></rootfiles></container>')
        archive.writestr("s/due.xml", data)
    path = tmp_path / "due.mxl"
    path.write_bytes(buffer.getvalue())
    song = st.from_musicxml(str(path))
    assert song.title == "Due" and song.tracks[0].instrument.gm_program == 40
    assert _starts(song) == [(0.0, 72)]


@pytest.mark.parametrize("data", [
    b"", b"<a/>", b"PK\x03\x04zz", "<score-partwise/>", "<score-partwise>",
    '<!DOCTYPE x [<!ENTITY a "b">]><score-partwise/>',
    ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><score-partwise/>').encode("utf-16")])
def test_musicxml_invalid_files(data):
    with pytest.raises(st.ScoreImportError):
        st.musicxml_to_text(data)


@pytest.mark.parametrize("data", ["", "ciao", "X:1\nT:senza K\n", "X:1\nK:C\n"])
def test_abc_invalid_files(data):
    with pytest.raises(st.ScoreImportError):
        st.abc_to_text(data)


def test_imported_song_carries_the_warnings(tmp_path):
    path = tmp_path / "a.abc"
    path.write_text("X:1\nM:4/4\nL:1/4\nK:C\n!boh!C4|\n", encoding="utf-8")
    song = st.from_abc(str(path))
    assert len(song.file_warnings) == 1 and "boh" in song.file_warnings[0][1]


# ------------------------------------------------------------------ comando

def test_import_command(tmp_path, capsys):
    source = tmp_path / "book.abc"
    source.write_text("X:1\nT:Uno\nK:C\nC8|\n\nX:7\nT:Sette\nK:C\n!boh!D8|\n", encoding="utf-8")
    assert cli.main(["import", str(source)]) == 0
    out, err = capsys.readouterr()
    assert out.split() == [str(tmp_path / "book-1.st"), str(tmp_path / "book-7.st")]
    assert "boh" in err and "X:7" in err
    # non riscrive un file che c'e' gia', che puo' essere stato corretto a mano
    (tmp_path / "book-1.st").write_text("mio", encoding="utf-8")
    assert cli.main(["import", str(source)]) == 2
    assert (tmp_path / "book-1.st").read_text(encoding="utf-8") == "mio"
    capsys.readouterr()
    one = tmp_path / "x.st"
    assert cli.main(["import", str(source), "--tune", "7", "-o", str(one)]) == 0
    assert "Titolo: Sette" in one.read_text(encoding="utf-8")
    assert cli.main(["check", str(one)]) == 0
    assert cli.main(["import", str(source), "-o", str(one)]) == 1          # due brani in un file solo
    assert cli.main(["import", str(source), "--tune", "3"]) == 1
    assert cli.main(["import", str(tmp_path / "manca.abc")]) == 2


def test_import_command_reads_musicxml(tmp_path, capsys):
    source = tmp_path / "a.musicxml"
    source.write_text(_xml(_n("C4", 4)), encoding="utf-8")
    assert cli.main(["import", str(source)]) == 0
    assert capsys.readouterr().out.strip() == str(tmp_path / "a.st")
    assert cli.main(["events", str(tmp_path / "a.st")]) == 0
    assert len(json.loads(capsys.readouterr().out)[0]["events"]) >= 1
    source.write_text("<html/>", encoding="utf-8")
    (tmp_path / "a.st").unlink()
    assert cli.main(["import", str(source)]) == 1
    assert not (tmp_path / "a.st").exists()
