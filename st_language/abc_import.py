"""
Importazione da ABC (standard 2.1): ogni brano (X:) di un file come brano .st.

Si leggono note con le alterazioni della tonalita' e della battuta, accordi,
abbellimenti, ritmi puntati (> <), terzine e altre tuplet, legature,
ritornelli e finali, pause di piu' battute, piu' voci (V:, &, %%score),
metrica, tonalita' con i modi, tempo, dinamiche e forcelle, segni, sigle, annotazioni,
testo cantato (w:) e gli strumenti di %%MIDI. Quello che non si puo'
scrivere in ST-language diventa un avviso.
"""

import html
import re
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Dict, List, Optional, Tuple, Union

from ._i18n import tr
from .abc import key_alters
from .instruments import instrument_for, is_instrument_name
from .notation import MAX_EXPANSION
from .scoretext import (DYNAMICS, Bar, Frame, Note, Score, ScoreImportError, ScorePart, chord_token, clean_syllable,
                        drum_name, key_for, one_line, score_to_text, spell, spell_midi, text_token)

_MODES = {"": 0, "maj": 0, "ion": 0, "m": -3, "min": -3, "aeo": -3, "mix": -1, "dor": -2, "phr": -4, "lyd": 1, "loc": -5}
_TONICS = {"F": -1, "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5}
_ACCIDENTALS = {"^^": 2, "^": 1, "=": 0, "_": -1, "__": -2}
_MARKS = {
    "trill": "tr", "tr": "tr", "uppermordent": "tr", "pralltriller": "tr", "trill(": "tr", "lowermordent": "mordent",
    "mordent": "mordent", "roll": "turn", "turn": "turn", "turnx": "turn", "invertedturn": "turn", "accent": "accent",
    ">": "accent", "emphasis": "accent", "marcato": "marcato", "^": "marcato", "fermata": "fermata",
    "invertedfermata": "fermata", "tenuto": "tenuto", "wedge": "staccatissimo", "sfz": "sfz", "fp": "fp",
    "open": "harmonic", "harmonic": "harmonic", "arpeggio": "arp", "/": "trem", "//": "trem", "///": "trem"}
_WEDGES = {"crescendo(": "<", "<(": "<", "crescendo)": "stop", "<)": "stop", "diminuendo(": ">", ">(": ">",
           "diminuendo)": "stop", ">)": "stop"}
_SHORT_MARKS = {"~": "roll", "H": "fermata", "L": "accent", "M": "lowermordent", "O": "coda", "P": "uppermordent",
                "S": "segno", "T": "trill"}
# segni che non cambiano la musica: diteggiatura, arcate, respiri
_SILENT = {"upbow", "downbow", "breath", "thumb", "snap", "slide", "plus", "+", "trill)", "shortphrase", "mediumphrase",
           "longphrase", "0", "1", "2", "3", "4", "5", "editorial", "courtesy", "beam-accent", "nostem", "stemless"}
_JUMPS = {"D.C.": ("dc", ""), "dacapo": ("dc", ""), "D.S.": ("ds", ""), "D.C.alfine": ("dc", "fine"),
          "D.C.alcoda": ("dc", "coda"), "D.S.alfine": ("ds", "fine"), "D.S.alcoda": ("ds", "coda")}

_RE_FIELD = re.compile(r"^([A-Za-z+]):(.*)$")
_RE_NOTE = re.compile(r"(\^\^|\^|__|_|=)?([A-Ga-g])([,']*)")
_RE_LENGTH = re.compile(r"(\d*)(/*)(\d*)")
_RE_TUPLET = re.compile(r"\((\d+)(?::(\d*))?(?::(\d*))?")
_RE_BAR = re.compile(r"\[\|[|\]:]*|:*\|[|\]:]*|::+")
_RE_ENDING = re.compile(r"\s*\[?\s*(\d[\d,\-]*)")
_RE_ATTRIBUTE = re.compile(r'([A-Za-z][\w-]*)=("[^"]*"|\S+)')
_RE_CHORD = re.compile(r"^([A-G])([#b♯♭]?)([^/]*?)(?:/([A-Ga-g][#b♯♭]?))?$")
_ACCENTS = {"`": "\u0300", "'": "\u0301", "^": "\u0302", "~": "\u0303", '"': "\u0308", ",": "\u0327"}


def _plain(text: str) -> str:
    """I testi con gli accenti scritti alla maniera ABC (\\'e, &eacute;)."""
    text = re.sub(r"\\([`'^~\",])([A-Za-z])",
                  lambda m: unicodedata.normalize("NFC", m.group(2) + _ACCENTS[m.group(1)]), text)
    return html.unescape(text)


def _length(match) -> Fraction:
    number, slashes, divisor = match.groups()
    value = Fraction(int(number[:6] or 1) or 1)
    if slashes:
        value /= (int(divisor[:6]) or 1) if divisor else 2 ** min(len(slashes), 10)
    return value


@dataclass
class _BarInfo:
    """Una battuta di una voce, con cio' che riguarda tutto il brano."""
    bar: Bar = field(default_factory=Bar)
    frame: Frame = field(default_factory=lambda: Frame(length=Fraction(0)))


class _VoiceState:
    def __init__(self, ident: str, defaults: Optional["_VoiceState"] = None):
        self.ident = ident
        self.name = ""
        self.program: Optional[int] = defaults.program if defaults else None
        self.drums = defaults.drums if defaults else False
        self.shift = defaults.shift if defaults else 0                 # semitoni fra scritto e suono
        self.unit = defaults.unit if defaults else Fraction(1, 2)      # L:, in quarti
        self.meter = defaults.meter if defaults else "4/4"
        self.alters = dict(defaults.alters) if defaults else key_alters(0)
        self.flats = defaults.flats if defaults else False
        self.key: Optional[str] = defaults.key if defaults else None
        self.bars: List[_BarInfo] = []
        self.current = _BarInfo()
        self.current.frame.meter = self.meter
        self.current.frame.key = self.key
        self.line: List[Tuple[Note, int]] = []                        # note cantabili dell'ultima riga
        self.verse = 0
        self.reset_bar()
        self.reset_note()

    def reset_bar(self) -> None:
        self.position = Fraction(0)
        self.lane = 0
        self.accidentals: Dict[object, int] = {}

    def reset_note(self) -> None:
        self.last: Optional[Note] = None
        self.last_written: List[Tuple[str, int, int]] = []
        self.marks: List[str] = []
        self.staccato = False
        self.slurs = 0
        self.graces: List[Note] = []
        self.tuplet: Tuple[Fraction, int] = (Fraction(1), 0)
        self.broken = Fraction(1)


class _TuneReader:
    def __init__(self, lines: List[str]):
        self.score = Score()
        self.defaults = _VoiceState("")
        self.voices: Dict[str, _VoiceState] = {}
        self.voice: Optional[_VoiceState] = None
        self.unit_given = False
        self.groups: List[List[str]] = []
        self.propagate = "pitch"
        self.tempo: Optional[Tuple[float, str]] = None
        self.symbols = dict(_SHORT_MARKS)
        self.titles: List[str] = []
        self.composers: List[str] = []
        self.in_header = True
        self.bar_count = 0
        for line in lines:
            self._line(line)
        self._finish()

    def _warn(self, message: str) -> None:
        self.score.notes.add(message, str(len(self.voice.bars) + 1) if self.voice else "")

    # --- righe
    def _line(self, line: str) -> None:
        if line.startswith("%%"):
            self._directive(line[2:].strip())
            return
        line = re.sub(r"(?<!\\)%.*$", "", line).rstrip()
        if not line:
            return
        found = _RE_FIELD.match(line)
        if found and not (found.group(1) in "ABCDEFGabcdefg" and not self.in_header and found.group(2)[:1] in ("|", ":")):
            self._field(found.group(1), found.group(2).strip())
        elif not self.in_header:
            voice = self._current()
            voice.line, voice.verse = [], 0
            self._music(line.rstrip("\\"))

    def _directive(self, text: str) -> None:
        words = text.split()
        target = self.voice if self.voice and not self.in_header else self.defaults
        if not words:
            return
        if words[0] == "MIDI" and len(words) >= 3:
            numbers = [int(w) for w in words[2:] if re.match(r"^-?\d{1,4}$", w)]
            if words[1] == "program" and numbers:
                target.program = max(0, min(127, numbers[-1]))
            elif words[1] == "channel" and numbers:
                target.drums = numbers[0] == 10
            elif words[1] == "transpose" and numbers:
                target.shift += max(-48, min(48, numbers[0]))
        elif words[0] in ("score", "staves"):
            self._score_groups(text.partition(words[0])[2])
        elif words[0] == "propagate-accidentals" and len(words) > 1:
            self.propagate = words[1]

    def _score_groups(self, text: str) -> None:
        """Le voci fra ( ) o { } sono una parte sola (pianoforte, due voci
        sullo stesso pentagramma)."""
        self.groups, depth = [], 0
        for token in re.findall(r"[(){}\[\]|]|[^\s(){}\[\]|]+", text):
            if token in "({":
                if depth == 0:
                    self.groups.append([])
                depth += 1
            elif token in ")}":
                depth = max(0, depth - 1)
            elif token not in "[]|":
                if depth:
                    self.groups[-1].append(token)
                else:
                    self.groups.append([token])

    def _field(self, letter: str, value: str) -> None:
        if letter == "T" and self.in_header:
            self.titles.append(_plain(value))
        elif letter == "C" and self.in_header:
            self.composers.append(_plain(value))
        elif letter == "M":
            self._meter(value)
        elif letter == "L":
            found = re.match(r"^(\d{1,4})\s*/\s*(\d{1,4})", value)
            if (found and int(found.group(2)) and int(found.group(1))) or value == "1":
                self.unit_given = True
                target = self.defaults if self.in_header else self._current()
                target.unit = Fraction(4 * int(found.group(1)), int(found.group(2))) if found else Fraction(4)
        elif letter == "Q":
            self._tempo(value)
        elif letter == "K":
            self._key(value)
        elif letter == "V":
            self._select(value)
        elif letter == "w" and not self.in_header:
            self._words(value)
        elif letter == "U":
            found = re.match(r"^(\S)\s*=\s*[!+](.+)[!+]$", value)
            if found:
                self.symbols[found.group(1)] = found.group(2)
        elif letter == "P" and self.in_header and value:
            self._warn(tr("ordine delle parti (P:): ignorato, la musica resta come e' scritta"))
        elif letter == "m":
            self._warn(tr("macro (m:): ignorate"))

    def _current(self) -> _VoiceState:
        if self.voice is None:
            self.voice = next(iter(self.voices.values()), None) or self._voice("1")
        return self.voice

    def _voice(self, ident: str) -> _VoiceState:
        if ident not in self.voices:
            self.voices[ident] = _VoiceState(ident, self.defaults)
        return self.voices[ident]

    def _select(self, value: str) -> None:
        ident = value.split()[0] if value.split() else "1"
        rest = value[len(ident):]
        if self.in_header:
            # le impostazioni dell'intestazione possono venire dopo: si applicano alla fine
            state = self.voices.setdefault(ident, _VoiceState(ident))
        else:
            state = self._voice(ident)
            self.voice = state
        self._properties(state, rest)

    def _properties(self, state: _VoiceState, text: str) -> None:
        attributes = {k.lower(): v.strip('"') for k, v in _RE_ATTRIBUTE.findall(text)}
        state.name = _plain(attributes.get("name", attributes.get("nm", state.name)))
        clef = attributes.get("clef", "")
        for word in re.sub(_RE_ATTRIBUTE, "", text).split():
            if re.match(r"^(treble|bass|alto|tenor|perc|none)", word):
                clef = word
        if clef.startswith("perc"):
            state.drums = True
        found = re.search(r"([+-])(8|15)$", clef)
        if found:
            state.shift += (12 if found.group(2) == "8" else 24) * (1 if found.group(1) == "+" else -1)
        for name, size in (("octave", 12), ("transpose", 1)):
            if re.match(r"^[+-]?\d{1,2}$", attributes.get(name, "")):
                state.shift += size * int(attributes[name])

    def _meter(self, value: str) -> None:
        value = value.strip()
        meter = {"C": "4/4", "C|": "2/2", "none": "", "": ""}.get(value)
        if meter is None:
            found = re.match(r"^\(?\s*([\d+\s]+?)\s*\)?\s*/\s*(\d{1,4})", value)
            total = sum(int(n[:4]) for n in re.findall(r"\d+", found.group(1))) if found else 0
            if not found or not total or not int(found.group(2)):
                self._warn(tr("metrica che non si riconosce: ignorata ({value})", value=value))
                return
            meter = f"{total}/{int(found.group(2))}"
        target = self.defaults if self.in_header else self._current()
        target.meter = meter
        if self.in_header:
            return
        if target.position or target.current.bar.lanes:
            self._warn(tr("metrica cambiata a meta' battuta: vale dalla battuta dopo"))
        else:
            target.current.frame.meter = meter

    def _tempo(self, value: str) -> None:
        words = re.search(r'"([^"]*)"', value)
        numbers = re.sub(r'"[^"]*"', "", value)
        found = re.search(r"((?:\d+/\d+\s*)+)=\s*(\d+(?:\.\d+)?)", numbers)
        tempo = None
        if found:
            beats = sum((Fraction(4 * int(a[:4]), int(b[:4])) for a, b in re.findall(r"(\d+)/(\d+)", found.group(1))
                         if int(b[:4])), Fraction(0))
            unit = {Fraction(4): "1", Fraction(2): "2", Fraction(3): "2.", Fraction(3, 2): "4.", Fraction(1, 2): "8",
                    Fraction(3, 4): "8."}.get(beats, "")
            tempo = (float(found.group(2)[:8]) * float(beats), unit)
        else:
            found = re.search(r"(?:C\s*=\s*)?(\d+(?:\.\d+)?)\s*$", numbers.strip())
            if found:
                unit = (self.defaults if self.in_header else self._current()).unit
                tempo = (float(found.group(1)[:8]) * float(unit), "")
        if tempo and not tempo[0]:
            tempo = None
        if self.in_header:
            self.tempo = tempo or self.tempo
            return
        voice = self._current()
        if tempo:
            voice.current.frame.tempos.append((voice.position, *tempo))
        token = text_token(_plain(words.group(1))) if words else None
        if token:
            voice.current.bar.tokens.append((voice.position, token))

    def _key(self, value: str) -> None:
        target = self.defaults if self.in_header else self._current()
        found = re.match(r"^([A-G])([#b♯♭]?)\s*(maj|min|mix|dor|phr|lyd|loc|aeo|ion|m(?![a-z]))?[a-z]*", value,
                         re.IGNORECASE) if value[:1] in "ABCDEFG" and value[:2] not in ("HP", "Hp") else None
        fifths, minor, known = 0, False, True
        if value[:2] in ("HP", "Hp"):
            fifths = 2
        elif found:
            mode = (found.group(3) or "").lower() if found.group(3) != "M" else "maj"
            sign = {"#": 7, "♯": 7, "": 0}.get(found.group(2), -7)
            fifths = _TONICS[found.group(1).upper()] + sign + _MODES[mode]
            minor = mode in ("m", "min", "aeo")
        else:
            known = value[:4].lower() == "none"
        if known:
            fifths = max(-7, min(7, fifths))
            target.alters = key_alters(fifths)
            target.flats = fifths < 0
            target.key = key_for(fifths, minor)
        rest = value[found.end():] if found else value
        for sign, step in re.findall(r"(?:^|\s)(\^\^|\^|__|_|=)([a-gA-G])(?![A-Za-z=])", rest):
            target.alters[step.upper()] = _ACCIDENTALS[sign]
        self._properties(target, rest)
        if self.in_header:
            self._end_header()
        elif known:
            target.current.frame.key = target.key

    def _end_header(self) -> None:
        self.in_header = False
        if not self.unit_given:
            meter = self.defaults.meter
            short = meter and Fraction(*map(int, meter.split("/"))) < Fraction(3, 4)
            self.defaults.unit = Fraction(1, 4) if short else Fraction(1, 2)
        declared, self.voices = self.voices, {}
        for ident, state in declared.items():
            voice = self._voice(ident)
            voice.name, voice.drums = state.name, state.drums or voice.drums
            voice.shift += state.shift
        self.defaults.current.frame.key = self.defaults.key

    # --- musica
    def _music(self, line: str) -> None:
        i = 0
        while i < len(line):
            voice = self._current()
            char = line[i]
            inline = re.match(r"\[([A-Za-z]):([^\]]*)\]", line[i:])
            if inline:
                self._field(inline.group(1), inline.group(2).strip())
                i += inline.end()
                continue
            bar = _RE_BAR.match(line, i)
            if bar:
                i = bar.end()
                ending = _RE_ENDING.match(line, i) if re.match(r"\d|\s*\[\s*\d", line[i:]) else None
                self._barline(voice, bar.group(), ending.group(1) if ending else "")
                i = ending.end() if ending else i
                continue
            if char == "[":
                ending = _RE_ENDING.match(line, i)
                if ending:
                    self._barline(voice, "", ending.group(1))
                    i = ending.end()
                else:
                    i = self._chord(voice, line, i)
                continue
            if char == '"':
                end = line.find('"', i + 1)
                end = len(line) if end < 0 else end
                self._symbol(voice, line[i + 1:end])
                i = end + 1
                continue
            if char in "!+":
                end = line.find(char, i + 1)
                if end > 0 and " " not in line[i + 1:end]:
                    self._decoration(voice, line[i + 1:end])
                    i = end + 1
                else:
                    i += 1                                     # i vecchi file usano ! per andare a capo
                continue
            if char == "{":
                end = line.find("}", i)
                end = len(line) if end < 0 else end
                self._graces(voice, line[i + 1:end])
                i = end + 1
                continue
            if char == "(":
                tuplet = _RE_TUPLET.match(line, i)
                if tuplet:
                    self._tuplet(voice, tuplet)
                    i = tuplet.end()
                else:
                    voice.slurs += 1
                    voice.staccato = False
                    i += 1
                continue
            note = _RE_NOTE.match(line, i)
            if note:
                length = _RE_LENGTH.match(line, note.end())
                self._add(voice, [self._pitch(voice, note)], _length(length))
                i = length.end()
                continue
            if char in "zxZX":
                length = _RE_LENGTH.match(line, i + 1)
                self._rest(voice, _length(length), char in "ZX")
                i = length.end()
                continue
            if char in "<>":
                end = i
                while end < len(line) and line[end] == char:
                    end += 1
                self._broken(voice, char, end - i)
                i = end
                continue
            i += 1
            if char == ")" and voice.last is not None:
                voice.last.slur_close = True
            elif char == "-" and voice.last is not None:
                voice.last.tie, voice.last.tied = True, []
                voice.staccato = False
            elif char == "&":
                voice.lane += 1
                voice.position = Fraction(0)
                voice.last = None
                voice.accidentals = {}
            elif char == ".":
                voice.staccato = True
            elif char in self.symbols:
                self._decoration(voice, self.symbols[char])

    def _pitch(self, voice: _VoiceState, match) -> Tuple[str, int, int]:
        """(lettera, ottava, alterazione) scritte, con le alterazioni in vigore."""
        sign, letter, marks = match.groups()
        step = letter.upper()
        octave = (5 if letter.islower() else 4) + marks.count("'") - marks.count(",")
        where: object = (step, octave) if self.propagate == "octave" else step
        if sign:
            alter = _ACCIDENTALS[sign]
            if self.propagate != "not":
                voice.accidentals[where] = alter
        else:
            alter = voice.accidentals.get(where, voice.alters[step])
            if voice.last is not None and voice.last.tie and where not in voice.accidentals:
                # legata dalla battuta prima: tiene la sua alterazione
                alter = next((a for s, o, a in voice.last_written if (s, o) == (step, octave)), alter)
        return step, octave, alter

    def _real(self, voice: _VoiceState, written: List[Tuple[str, int, int]], target: Note) -> None:
        naturals = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
        for step, octave, alter in written:
            midi = (octave + 1) * 12 + naturals[step] + alter + voice.shift
            if voice.drums:
                name = drum_name(midi)
                if name is None:
                    self._warn(tr("percussione sconosciuta: scritta come rullante"))
                target.drums.append(name or "snare")
                continue
            found = (spell(step, alter, octave + voice.shift // 12, voice.flats) if voice.shift % 12 == 0
                     else spell_midi(midi, voice.flats))
            if found is None:
                self._warn(tr("nota fuori dall'estensione: ignorata"))
            else:
                target.pitches.append(found)

    def _add(self, voice: _VoiceState, written: List[Tuple[str, int, int]], units: Fraction) -> None:
        note = Note(voice.position, Fraction(0))
        self._real(voice, written, note)
        lane = voice.current.bar.lanes.setdefault(str(voice.lane), [])
        for grace in voice.graces:
            grace.start = voice.position
            lane.append(grace)
        if voice.graces and voice.slurs and voice.graces[0].sounding:
            voice.graces[0].slur_open, voice.slurs = True, 0
        note.marks, note.staccato, note.slur_open = voice.marks, voice.staccato, voice.slurs > 0
        voice.marks, voice.staccato, voice.slurs, voice.graces = [], False, 0, []
        self._advance(voice, note, units)
        lane.append(note)
        if note.sounding:
            voice.line.append((note, len(voice.bars)))
        voice.last, voice.last_written = note, written

    def _advance(self, voice: _VoiceState, note: Note, units: Fraction) -> None:
        scale, left = voice.tuplet
        note.duration = units * voice.unit * voice.broken * scale
        voice.broken = Fraction(1)
        voice.tuplet = (scale, left - 1) if left > 1 else (Fraction(1), 0)
        voice.position += note.duration
        self._grow(voice)

    @staticmethod
    def _grow(voice: _VoiceState) -> None:
        voice.current.frame.length = max(voice.current.frame.length, voice.position)

    def _rest(self, voice: _VoiceState, units: Fraction, bars: bool) -> None:
        if voice.graces:
            self._warn(tr("abbellimento senza una nota dopo: ignorato"))
            voice.graces = []
        if bars:
            length = Fraction(4 * int(voice.meter.split("/")[0]), int(voice.meter.split("/")[1])) if voice.meter else Fraction(4)
            count = max(1, int(units))
            for k in range(count):
                voice.position = length
                voice.current.bar.lanes.setdefault(str(voice.lane), [])
                self._grow(voice)
                if k < count - 1:
                    self._close(voice)
            voice.last = None
            return
        note = Note(voice.position, Fraction(0), marks=[m for m in voice.marks if m == "fermata"])
        voice.marks, voice.staccato = [], False
        self._advance(voice, note, units)
        voice.current.bar.lanes.setdefault(str(voice.lane), []).append(note)
        voice.last = note

    def _chord(self, voice: _VoiceState, line: str, i: int) -> int:
        i += 1
        written, first, tied = [], None, []
        while i < len(line) and line[i] != "]":
            note = _RE_NOTE.match(line, i)
            if note:
                length = _RE_LENGTH.match(line, note.end())
                written.append(self._pitch(voice, note))
                first = first if first is not None else _length(length)
                i = length.end()
                continue
            if line[i] == '"' or line[i] == "!":
                end = line.find(line[i], i + 1)
                if end > 0:
                    if line[i] == "!":
                        self._decoration(voice, line[i + 1:end])
                    i = end
            if line[i] == "-" and written:
                tied.append(written[-1])
            i += 1
        length = _RE_LENGTH.match(line, min(i + 1, len(line)))
        if written:
            self._add(voice, written, (first or Fraction(1)) * _length(length))
            if tied and voice.last is not None:
                partial = Note(Fraction(0), Fraction(0))
                self._real(voice, tied, partial)
                voice.last.tie, voice.last.tied = True, partial.midi()
        return length.end()

    def _graces(self, voice: _VoiceState, text: str) -> None:
        kind = "g" if text.startswith("/") else "G"
        for note in _RE_NOTE.finditer(text):
            grace = Note(voice.position, Fraction(0), grace=kind)
            self._real(voice, [self._pitch(voice, note)], grace)
            voice.graces.append(grace)

    def _tuplet(self, voice: _VoiceState, match) -> None:
        count = int(match.group(1)[:3]) or 1
        compound = voice.meter and int(voice.meter.split("/")[0]) % 3 == 0 and int(voice.meter.split("/")[0]) > 3
        normal = int(match.group(2)[:3]) if match.group(2) else {2: 3, 3: 2, 4: 3, 6: 2, 8: 3}.get(count, 3 if compound else 2)
        length = int(match.group(3)[:3]) if match.group(3) else count
        voice.tuplet = (Fraction(normal or 1, count), length or count)

    def _broken(self, voice: _VoiceState, char: str, count: int) -> None:
        note = voice.last
        lane = voice.current.bar.lanes.get(str(voice.lane))
        if note is None or not note.duration or not lane or lane[-1] is not note:
            return                                             # la nota e' di un'altra battuta
        small = Fraction(1, 2 ** min(count, 6))
        factor, other = (2 - small, small) if char == ">" else (small, 2 - small)
        before = note.duration
        note.duration *= factor
        voice.position += note.duration - before
        voice.current.frame.length = max([voice.position] + [
            n.start + n.duration for lane in voice.current.bar.lanes.values() for n in lane])
        voice.broken = other

    def _symbol(self, voice: _VoiceState, text: str) -> None:
        text = _plain(text)
        if text[:1] in ("^", "_", "<", ">", "@"):
            token = text_token(re.sub(r"^@[-\d.,\s]*", "@", text)[1:])
        elif text.strip().upper().replace(".", "") == "NC":
            token = text_token(text)
            voice.current.bar.chords.append((voice.position, ""))
        else:
            found = _RE_CHORD.match(re.sub(r"\([A-G].*\)$", "", text.strip()))
            token = None
            if found:
                root = found.group(1) + found.group(2).replace("♯", "#").replace("♭", "b")
                bass = (found.group(4) or "").replace("♯", "#").replace("♭", "b")
                token = chord_token(root, found.group(3), bass[:1].upper() + bass[1:])
            if token is None:
                if found:
                    self._warn(tr("sigle che ST-language non conosce: scritte come testo"))
                    voice.current.bar.chords.append((voice.position, ""))
                token = text_token(text)
            else:
                voice.current.bar.chords.append((voice.position, token[1:]))
        if token:
            voice.current.bar.tokens.append((voice.position, token))

    def _decoration(self, voice: _VoiceState, name: str) -> None:
        frame = voice.current.frame
        if name in _MARKS:
            voice.marks.append(_MARKS[name])
        elif name in DYNAMICS:
            voice.current.bar.dynamics.append((voice.position, DYNAMICS[name]))
        elif name in _WEDGES:
            voice.current.bar.wedges.append((voice.position, _WEDGES[name]))
        elif name == "staccato":
            voice.staccato = True
        elif name in ("segno", "coda"):
            setattr(frame, name, True)
        elif name in ("fine", "dacoda"):
            setattr(frame, "fine" if name == "fine" else "to_coda", True)
        elif name in _JUMPS:
            frame.jump = _JUMPS[name][0]
        elif name not in _SILENT:
            self._warn(tr("segno sconosciuto: ignorato ({name})", name=name))

    def _barline(self, voice: _VoiceState, text: str, ending: str) -> None:
        left = len(text) - len(text.lstrip(":"))
        right = len(text) - len(text.rstrip(":")) if "|" in text else left
        if "|" not in text and text:                              # '::'
            left = right = max(1, len(text) // 2)
        started = bool(voice.current.bar.lanes)
        if started:
            self._close(voice)
        previous = voice.bars[-1].frame if voice.bars else None
        if previous is not None:
            if left:
                previous.repeat_end = max(previous.repeat_end, left + 1)
            if left or right or "||" in text or "]" in text or text.startswith("[|"):
                previous.ending_stop = True
        if right:
            voice.current.frame.repeat_start = True
        if ending:
            numbers: List[int] = []
            for item in ending.split(","):
                bounds = [int(n[:2]) for n in item.split("-") if n]
                if bounds:
                    numbers += range(bounds[0], bounds[-1] + 1)
            voice.current.frame.ending = tuple(n for n in numbers if n > 0) or (1,)

    def _close(self, voice: _VoiceState) -> None:
        self.bar_count += 1
        if self.bar_count > MAX_EXPANSION:
            raise ScoreImportError(tr("Troppe ripetizioni: per esteso il testo supera {0} elementi", MAX_EXPANSION))
        voice.bars.append(voice.current)
        tie, written = voice.last, voice.last_written
        voice.current = _BarInfo()
        voice.current.frame.meter = voice.meter
        voice.reset_bar()
        voice.last, voice.last_written = tie, written

    def _words(self, text: str) -> None:
        """Una riga w:, allineata alle note della riga di musica che la precede."""
        voice = self._current()
        voice.verse += 1
        if voice.verse > 9:
            self._warn(tr("strofe dopo la nona: ignorate"))
            return
        notes = voice.line
        k = 0
        for item in re.findall(r"\||_|\*|-|(?:\\-|[^\s|_*-])+-?|\s+", _plain(text)):
            if k >= len(notes):
                break
            if item.isspace():
                continue
            if item == "|":
                bar = notes[k][1]
                if k and notes[k - 1][1] != bar:
                    continue                                       # le note della battuta sono gia' finite
                while k < len(notes) and notes[k][1] == bar:
                    k += 1
                continue
            if item in ("_", "-"):
                notes[k][0].lyrics[voice.verse] = "_"
            elif item != "*":
                syllable = clean_syllable(item.replace("~", " ").replace("\\-", "‑"), item.endswith("-"))
                if syllable:
                    notes[k][0].lyrics[voice.verse] = syllable
            k += 1

    # --- fine
    def _finish(self) -> None:
        score = self.score
        if self.in_header:
            raise ScoreImportError(tr("Il brano ABC non ha la riga K: che chiude l'intestazione"))
        score.title = one_line(self.titles[0]) if self.titles else ""
        lyricists = [c[:-len("(lyrics)")].strip() for c in self.composers if c.endswith("(lyrics)")]
        score.lyricist = one_line(", ".join(lyricists))
        score.composer = one_line(", ".join(c for c in self.composers if not c.endswith("(lyrics)")))
        for voice in self.voices.values():
            if voice.current.bar.lanes:
                self._close(voice)
        played = {ident: v for ident, v in self.voices.items() if v.bars}
        if not played:
            raise ScoreImportError(tr("La partitura non ha note"))
        groups = [[i for i in group if i in played] for group in self.groups]
        named = {i for group in groups for i in group}
        groups = [g for g in groups if g] + [[i] for i in played if i not in named]
        leader = played[groups[0][0]]
        count = max(len(v.bars) for v in played.values())
        for k in range(count):
            infos = [v.bars[k].frame for v in played.values() if k < len(v.bars)]
            frame = leader.bars[k].frame if k < len(leader.bars) else Frame(meter=leader.meter)
            frame.label = str(k + 1)
            frame.length = max(f.length for f in infos)
            for other in infos:
                if other is not frame:
                    frame.tempos += [t for t in other.tempos if all(t[0] != mine[0] for mine in frame.tempos)]
            score.frames.append(frame)
        if self.tempo and all(moment for moment, _b, _u in score.frames[0].tempos):
            score.frames[0].tempos.insert(0, (Fraction(0), *self.tempo))
        for group in groups:
            score.parts.append(self._part([played[i] for i in group], count))

    def _part(self, voices: List[_VoiceState], count: int) -> ScorePart:
        first = voices[0]
        name = one_line(next((v.name for v in voices if v.name), ""))
        program = first.program
        if program is None and name and is_instrument_name(name):
            program = instrument_for(name).gm_program
        part = ScorePart(name=name or "Piano", program=program or 0, is_drums=first.drums)
        for k in range(count):
            bar = Bar()
            for number, voice in enumerate(voices):
                if k >= len(voice.bars):
                    continue
                source = voice.bars[k].bar
                bar.lanes.update({f"{number}/{lane}": notes for lane, notes in source.lanes.items()})
                bar.tokens += source.tokens
                bar.chords += source.chords
                bar.dynamics += source.dynamics
                bar.wedges += source.wedges
            part.bars.append(bar)
        return part


def decode(data: Union[bytes, str]) -> str:
    """Il testo di un file ABC: UTF-8, o Latin-1 come i file piu' vecchi."""
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError:
            data = data.decode("latin-1")
    return data[1:] if data.startswith("\ufeff") else data


def split_tunes(text: str) -> List[Tuple[str, List[str]]]:
    """[(numero X:, righe)] dei brani di un file ABC; le righe prima del
    primo X: (l'intestazione del file) valgono per tutti."""
    common: List[str] = []
    tunes: List[Tuple[str, List[str]]] = []
    for line in text.splitlines():
        if re.match(r"^X:", line):
            tunes.append((line[2:].partition("%")[0].strip() or str(len(tunes) + 1), []))
        elif tunes:
            tunes[-1][1].append(line)
        else:
            common.append(line)
    if not tunes and any(line.startswith("K:") for line in common):
        return [("1", common)]
    shared = [line for line in common if re.match(r"^(%%|[LMCUm]:)", line)]
    return [(number, shared + lines) for number, lines in tunes]


def read_tunes(data: Union[bytes, str]) -> List[Tuple[str, List[str]]]:
    """I brani di un file ABC, ScoreImportError se non ce n'e' nessuno."""
    tunes = split_tunes(decode(data))
    if not tunes:
        raise ScoreImportError(tr("Il file non contiene brani ABC (X:)"))
    return tunes


def tune_to_text(lines: List[str], chord_track: bool = False) -> Tuple[str, List[str]]:
    """(brano .st, avvisi) di un brano di read_tunes. 'chord_track': una
    traccia che suona le sigle degli accordi (vedi score_to_text)."""
    score = _TuneReader(lines).score
    text = score_to_text(score, chord_track)
    return text, score.notes.messages()


def abc_to_text(data: Union[bytes, str], tune: Optional[Union[str, int]] = None,
                chord_track: bool = False) -> Tuple[str, List[str]]:
    """(brano .st, avvisi) di un brano ABC: quello col numero X: 'tune', o il
    primo del file. ScoreImportError se il file non e' valido."""
    tunes = read_tunes(data)
    lines = next((lines for number, lines in tunes if tune is None or number == str(tune)), None)
    if lines is None:
        raise ScoreImportError(tr("Il file non ha il brano X:{number}", number=tune))
    return tune_to_text(lines, chord_track)
