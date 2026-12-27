# ST-language

**ST-language** is a plain-text music notation — notes, abstract chords,
drums, dynamics, tempo changes, automations (volume, expression, pan,
modulation, effect sends, with curved ramps and hairpins), several
voices and lyrics — and this is
its reference implementation: a pure-Python library (no dependencies)
with command-line tools to check songs and export them to **MIDI**,
**MusicXML**, **ABC** and **MTXT**. It also writes grace notes, chord
symbols, D.C./D.S. with Coda and Fine, several lyric verses and
transposing parts. It is the notation engine of
[SoundText](https://github.com/openssound/soundtext), usable on its own.

▶ **Learn the language with the video courses** (subtitles in English, Italian, French and Spanish):

- [ST-Language for Beginners](https://youtu.be/0iHSWe9qKrg) (12 min): from the first note to a whole song.
- [ST-Language for Musicians](https://youtu.be/a9ZX_ZVFX0g) (14 min): note values, articulation, swing,
  chords and voicings, arpeggios, drums, expression, form and lyrics.
- [ST-Language for Composers](https://youtu.be/R6Ot2KcTKUU) (17 min): one theme turned into a whole piece with
  patterns, inversion, sequences, canons, orchestration and automations.

```
// a blues riff
Tempo: 96 BPM

Bass:
  8: 2c*2 2e*2 2g*2 2a*2 | 2a#*2 2a*2 2g*2 2e*2 |

Piano:
  4: 4C7 | 4F7 |
```

## Install

```bash
pip install st-language
```

Python 3.9 or later, no other packages needed. To work on the library
itself, clone [this repository](https://github.com/openssound/st-language)
and install it in development mode:

```bash
git clone https://github.com/openssound/st-language.git
cd st-language
pip install -e .
python -m pytest tests            # the tests and the conformance suite
```

## Command line

```bash
st-language check song.st          # syntax errors and warnings (bar checks, lyrics)
st-language midi song.st -o song.mid
st-language musicxml song.st       # -> song.musicxml
st-language abc song.st            # -> song.abc (ABC 2.1)
st-language import song.musicxml   # MusicXML (.musicxml, .xml, .mxl) -> song.st
st-language import tunes.abc       # ABC -> one .st per tune (--tune 5 for one only)
st-language import lead.abc --chords   # plus a track that plays the chord symbols
st-language mtxt song.st           # -> song.mtxt (MTXT 1.0, one event per line)
st-language mtxt take.mtxt         # MTXT -> take.mid
st-language upgrade song.st        # a file from before 2.12 -> 2.12, same sound (keeps song.st.bak)
st-language accidentals song.st      # b and # -> ♭ and ♯ (--style ascii for the other way), same sound
st-language events song.st         # the events as JSON
echo "4: c d e f | 2g 2g" | st2mid - -o melody.mid --instrument Trumpet
```

`stcheck`, `st2mid`, `st2musicxml`, `st2abc` and `st2mtxt` are shortcuts. A file without track
headers is a one-track song (choose the instrument with `--instrument`).
Messages are in English, Italian, French or Spanish (`--lang`, or the
`ST_LANGUAGE`/`LANG` environment variables).

## Python

```python
import st_language as st

events = st.parse("4: c d e f | 2g 2g")           # timed events (beats)
ok, error = st.validate("4: C Am | F G")
warnings = st.check("4: c d e | f g a b |")      # bar 1: 1 quarter note missing

song = st.load_song("song.st")                   # or st.read_song(text)
song = st.Song(name="Demo", tempo_bpm=100)
song.add_track("Bass", "Bass", "4: c*2 g*1 2c*2")
song.add_pattern("Riff", "8: c d e g")
st.to_midi(song, "demo.mid")
st.to_musicxml(song, "demo.musicxml")
st.to_abc(song, "demo.abc")

song = st.from_musicxml("score.mxl")             # also st.from_abc("tunes.abc", tune=5)
text, warnings = st.musicxml_to_text(data)       # the .st text; st.abc_to_text for ABC
```

The import never overwrites a `.st` file unless you name it with `-o`, and says
what the language cannot write (glissandos, quarter tones, cue notes...).

## Specification

The language and the `.st` song format are defined in the
[ST-language specification](https://github.com/openssound/st-language/blob/main/docs/spec/ST-language.md)
(CC BY 4.0, also [in Italian](https://github.com/openssound/st-language/blob/main/docs/spec/ST-language.it.md)),
with a [conformance suite](https://github.com/openssound/st-language/tree/main/docs/spec/conformance)
for other implementations.

## License

GPL-3.0-or-later, © 2026 Sergio Scolaro. The MTXT-derived voice-name table is MIT
(see `THIRD_PARTY_NOTICES.md`).

---

*In italiano:* ST-language e' la notazione musicale testuale di
SoundText come libreria Python autonoma, senza dipendenze, con i comandi
`st-language check | midi | musicxml | abc | mtxt | events | upgrade | import` (e le scorciatoie
`stcheck`, `st2mid`, `st2musicxml`, `st2abc`, `st2mtxt`). Si installa con
`pip install st-language`. La specifica, anche in italiano, e' in
`docs/spec/` del repository.
