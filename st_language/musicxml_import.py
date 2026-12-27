"""
Importazione da MusicXML: una partitura (score-partwise o score-timewise,
anche compressa .mxl) come brano .st.

Si leggono note, accordi, abbellimenti, tuplet, voci e pentagrammi, legature,
ritornelli e finali, salti (D.C., D.S., coda, fine, quando il file li dice
con <sound>), metrica, tonalita', tempo, dinamiche e forcelle, testo cantato,
sigle, indicazioni, segni sulle note, batteria e strumenti traspositori. Quello che
non si puo' scrivere in ST-language diventa un avviso, mai un silenzio.
"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction
from typing import Dict, List, Optional, Tuple, Union

from ._i18n import tr
from .instruments import (PERCUSSION_TYPE_ALIASES, instrument_for, is_instrument_name, normalize_instrument_name,
                          percussion_name, PERCUSSION_MAP)
from .musicxml import _DRUM_DISPLAY
from .chords import pitch_to_midi
from .scoretext import (DYNAMICS, Bar, Frame, Note, Score, ScoreImportError, ScorePart, chord_token, clean_syllable,
                        drum_name, key_for, one_line, score_to_text, spell, spell_midi, text_token)

MAX_XML_BYTES = 200_000_000            # un .mxl compresso puo' nascondere un file enorme
_SNAP = Fraction(1, 40)                # scarto (in quarti) delle durate arrotondate di alcuni programmi

_TYPE_BEATS = {"maxima": 32, "long": 16, "breve": 8, "whole": 4, "half": 2, "quarter": 1, "eighth": Fraction(1, 2),
               "16th": Fraction(1, 4), "32nd": Fraction(1, 8), "64th": Fraction(1, 16), "128th": Fraction(1, 32),
               "256th": Fraction(1, 64)}
_BEAT_UNITS = {"whole": "1", "half": "2", "quarter": "4", "eighth": "8", "16th": "16", "32nd": "32", "64th": "64"}
_MARKS = {"accent": "accent", "strong-accent": "marcato", "tenuto": "tenuto", "detached-legato": "tenuto",
          "staccatissimo": "staccatissimo", "spiccato": "staccatissimo", "trill-mark": "tr", "mordent": "mordent",
          "turn": "turn", "delayed-turn": "turn", "harmonic": "harmonic", "tremolo": "trem", "fermata": "fermata",
          "arpeggiate": "arp"}
_SFORZANDI = {"sf": "sfz", "sfz": "sfz", "sffz": "sfz", "fz": "sfz", "rf": "sfz", "rfz": "sfz", "sfp": "fp", "sfpp": "fp"}
_KINDS = {
    "major": "", "minor": "m", "augmented": "aug", "diminished": "dim", "dominant": "7", "major-seventh": "maj7",
    "minor-seventh": "m7", "diminished-seventh": "dim7", "augmented-seventh": "7#5", "half-diminished": "m7b5",
    "major-minor": "mMaj7", "major-sixth": "6", "minor-sixth": "m6", "dominant-ninth": "9", "major-ninth": "maj9",
    "minor-ninth": "m9", "dominant-11th": "11", "minor-11th": "m11", "dominant-13th": "13", "major-13th": "maj13",
    "minor-13th": "m13", "suspended-second": "sus2", "suspended-fourth": "sus4", "power": "5",
}


_RE_NUMBER = re.compile(r"^[+-]?\d{1,12}(?:\.\d{0,12})?$")


def _number(text: Optional[str], default=0) -> Fraction:
    text = (text or "").strip()
    return Fraction(text.rstrip(".")) if _RE_NUMBER.match(text) else Fraction(default)


def _int(text: Optional[str], default: int = 0) -> int:
    return int(_number(text, default))


def _xml_bytes(data: bytes) -> bytes:
    """Il documento, estratto dall'archivio se e' un .mxl."""
    if not data.startswith(b"PK"):
        return data
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            path = None
            if "META-INF/container.xml" in names and archive.getinfo("META-INF/container.xml").file_size < 1_000_000:
                for element in ET.fromstring(archive.read("META-INF/container.xml")).iter():
                    if element.tag.rpartition("}")[2] == "rootfile":
                        path = element.get("full-path")
                        break
            if path not in names:
                path = next((n for n in names if n.lower().endswith((".xml", ".musicxml"))
                             and not n.startswith("META-INF")), None)
            if path is None:
                raise ScoreImportError(tr("L'archivio non contiene una partitura MusicXML"))
            if archive.getinfo(path).file_size > MAX_XML_BYTES:
                raise ScoreImportError(tr("La partitura e' troppo grande"))
            return archive.read(path)
    except (zipfile.BadZipFile, ET.ParseError, RuntimeError, NotImplementedError, EOFError) as e:
        raise ScoreImportError(tr("File MusicXML non valido: {message}", message=e)) from e


def _parse(data: Union[bytes, str]) -> ET.Element:
    if isinstance(data, str):
        # la dichiarazione puo' nominare un'altra codifica: qui il testo e' gia' decodificato
        data = re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", data, count=1).encode("utf-8")
    data = _xml_bytes(data)
    if b"<!ENTITY" in data.replace(b"\0", b""):          # anche in UTF-16
        raise ScoreImportError(tr("File MusicXML non valido: {message}", message="<!ENTITY"))
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as e:
        raise ScoreImportError(tr("File MusicXML non valido: {message}", message=e)) from e
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.rpartition("}")[2]
    if root.tag not in ("score-partwise", "score-timewise"):
        raise ScoreImportError(tr("Non e' una partitura MusicXML (<{tag}>)", tag=root.tag))
    return root


def _part_measures(root: ET.Element) -> List[Tuple[str, List[ET.Element]]]:
    if root.tag == "score-partwise":
        return [(part.get("id", ""), part.findall("measure")) for part in root.findall("part")]
    parts: Dict[str, List[ET.Element]] = {}
    measures = root.findall("measure")
    for index, measure in enumerate(measures):
        for part in measure.findall("part"):
            column = parts.setdefault(part.get("id", ""), [])
            while len(column) < index:
                column.append(ET.Element("measure"))
            part.tag = "measure"
            for name, value in measure.attrib.items():
                part.set(name, value)
            column.append(part)
    return list(parts.items())


def _drum_from_name(name: str) -> Optional[str]:
    key = normalize_instrument_name(name)
    if percussion_name(key) in PERCUSSION_MAP:
        return percussion_name(key)
    words = set(key.split("_"))
    for needed, found in ((("open", "hat"), "hihat_open"), (("pedal", "hat"), "hihat_pedal"), (("hat",), "hihat"),
                          (("hihat",), "hihat"), (("bass", "drum"), "kick"), (("kick",), "kick"), (("snare",), "snare"),
                          (("side", "stick"), "rimshot"), (("floor",), "floor"), (("ride", "bell"), "ride_bell"),
                          (("ride",), "ride"), (("crash",), "crash"), (("splash",), "splash"), (("china",), "china"),
                          (("cowbell",), "cowbell"), (("tambourine",), "tambourine"), (("clap",), "clap"),
                          (("triangle",), "triangle"), (("high", "tom"), "tom_hi"), (("low", "tom"), "tom2"),
                          (("tom",), "tom1")):
        if words >= set(needed):
            return found
    return None


class _PartReader:
    def __init__(self, score: Score, element: Optional[ET.Element], measures: List[ET.Element], first: bool):
        self.score, self.measures, self.first = score, measures, first
        self.part = ScorePart(name="Piano")
        self.drums: Dict[str, Optional[str]] = {}         # strumento della parte -> percussione
        self.divisions = Fraction(1)
        self.transpose = (0, 0)                           # (gradi, semitoni) dal suono scritto a quello reale
        self.flats = False
        self.meter = "4/4"
        self.extends: Dict[Tuple[str, int], bool] = {}
        self._describe(element)

    def _describe(self, element: Optional[ET.Element]) -> None:
        part = self.part
        name = ""
        if element is not None:
            name = one_line(element.findtext("part-name") or "") or one_line(
                element.findtext("score-instrument/instrument-name") or "")
        part.name = name or "Piano"
        program, channel = None, None
        if element is not None:
            names = {i.get("id", ""): i.findtext("instrument-name") or "" for i in element.findall("score-instrument")}
            for midi in element.findall("midi-instrument"):
                if program is None and midi.findtext("midi-program"):
                    program = _int(midi.findtext("midi-program"), 1) - 1
                channel = channel or midi.findtext("midi-channel")
                unpitched = midi.findtext("midi-unpitched")
                if unpitched:
                    self.drums[midi.get("id", "")] = drum_name(_int(unpitched) - 1)
            for ident, text in names.items():
                if not self.drums.get(ident) and _drum_from_name(text):
                    self.drums[ident] = _drum_from_name(text)
        notes = [n for m in self.measures for n in m.iter("note")]
        unpitched_notes = sum(1 for n in notes if n.find("unpitched") is not None)
        pitched = sum(1 for n in notes if n.find("pitch") is not None)
        percussion_clef = any(c.text == "percussion" for m in self.measures[:1] for c in m.iter("sign"))
        part.is_drums = unpitched_notes > pitched or (_int(channel) == 10 and not pitched) or (
            _int(channel) == 10 and percussion_clef) or (
            not pitched and normalize_instrument_name(part.name) in PERCUSSION_TYPE_ALIASES)
        if program is None and is_instrument_name(part.name):
            program = instrument_for(part.name).gm_program
        part.program = max(0, min(127, program or 0))

    # --- battute
    def read(self) -> ScorePart:
        for index, measure in enumerate(self.measures):
            if index >= len(self.score.frames):
                self.score.frames.append(Frame(label=measure.get("number") or str(index + 1), length=Fraction(0)))
            self.index, self.frame, self.bar = index, self.score.frames[index], Bar()
            self._measure(measure)
            self.part.bars.append(self.bar)
        self.part.transposition = self.transpose[1] if not self.part.is_drums else 0
        return self.part

    def _warn(self, message: str) -> None:
        self.score.notes.add(message, self.frame.label)

    def _measure(self, measure: ET.Element) -> None:
        self.position = Fraction(0)
        self.furthest = Fraction(0)
        self.last: Optional[Note] = None
        self.ends: Dict[str, Fraction] = {}
        self.forces: List[Tuple[Fraction, str]] = []
        if self.first:
            self.frame.meter = self.meter
        for element in measure:
            handler = getattr(self, "_on_" + str(element.tag).replace("-", "_"), None)
            if handler is not None:
                handler(element)
            self.furthest = max(self.furthest, self.position)
        for moment, mark in self.forces:                  # sfz scritto accanto alla nota
            for lane in self.bar.lanes.values():
                for note in lane:
                    if note.start == moment and note.sounding and not note.grace:
                        note.marks.append(mark)
        # la battuta dura quanto le sue note; se mancano pochi centesimi, quanto la metrica
        nominal = Fraction(4 * int(self.meter.split("/")[0]), int(self.meter.split("/")[1])) if self.meter else None
        length = max([self.furthest] + [n.start + n.duration for lane in self.bar.lanes.values() for n in lane])
        if nominal and abs(length - nominal) <= _SNAP:
            length = nominal
        if not length:
            length = nominal or Fraction(4)
        self.frame.length = max(self.frame.length, length)

    def _on_attributes(self, element: ET.Element) -> None:
        divisions = _number(element.findtext("divisions"))
        if divisions > 0:
            self.divisions = divisions
        transpose = element.find("transpose")
        if transpose is not None:
            octaves = _int(transpose.findtext("octave-change"))
            self.transpose = (_int(transpose.findtext("diatonic")) + 7 * octaves,
                              _int(transpose.findtext("chromatic")) + 12 * octaves)
        key = element.find("key")
        if key is not None and key.find("fifths") is not None:
            fifths = _int(key.findtext("fifths"))
            chromatic = self.transpose[1]
            if chromatic % 12:                                    # dalla parte scritta ai suoni reali
                fifths = (fifths + 7 * chromatic) % 12
                fifths = fifths - 12 if fifths > 6 else fifths
            self.flats = fifths < 0
            if not self.part.is_drums and self.frame.key is None:
                self.frame.key = key_for(fifths, (key.findtext("mode") or "") in ("minor", "aeolian"))
        time = element.find("time")
        if time is not None:
            if time.find("senza-misura") is not None:
                self.meter = ""
            else:
                self.meter = self._time(time) or self.meter
            if self.first:
                self.frame.meter = self.meter

    def _time(self, time: ET.Element) -> str:
        total, unit = Fraction(0), 0
        for beats, beat_type in zip(time.findall("beats"), time.findall("beat-type")):
            den = _int(beat_type.text)
            num = sum(_int(n) for n in re.findall(r"\d+", beats.text or ""))
            if den <= 0 or num <= 0:
                continue
            total += Fraction(num, den)
            unit = max(unit, den)
        if not total:
            return ""
        num = total * unit
        return f"{num.numerator}/{unit * num.denominator}"

    def _on_backup(self, element: ET.Element) -> None:
        self.position = max(Fraction(0), self.position - self._duration(element))

    def _on_forward(self, element: ET.Element) -> None:
        self.position += self._duration(element)

    def _duration(self, element: ET.Element) -> Fraction:
        return max(Fraction(0), _number(element.findtext("duration")) / self.divisions)

    # --- note
    def _on_note(self, note: ET.Element) -> None:
        if note.find("cue") is not None:
            self.position += self._duration(note)
            self._warn(tr("notine di richiamo (cue): ignorate"))
            return
        chord = note.find("chord") is not None and self.last is not None
        grace = note.find("grace")
        voice = (note.findtext("voice") or "1").strip()
        start = self.position
        duration = Fraction(0) if grace is not None else self._duration(note)
        if not duration and grace is None and not chord:
            return
        if not chord and start < self.ends.get(voice, 0) - _SNAP:
            voice += "/" + (note.findtext("staff") or "2")       # la stessa voce su due pentagrammi
        if chord and self.last is not None:
            target = self.last
        else:
            written = self._written(note)
            if written is not None and duration and abs(written - duration) <= _SNAP:
                duration = written                        # le terzine arrotondate tornano esatte
            if voice in self.ends and abs(self.ends[voice] - start) <= _SNAP:
                start = self.ends[voice]
            target = Note(start, duration)
            if grace is not None:
                target.grace = "g" if grace.get("slash") == "yes" else "G"
            else:
                self.position = start + duration
                self.ends[voice] = self.position
            self.last = target
        rest = note.find("rest") is not None
        if not rest:
            self._sound(note, target)
        if not chord:
            self.bar.lanes.setdefault(voice, []).append(target)
            self._lyrics(note, target, voice, rest)
        self._notations(note, target, rest, chord)

    def _written(self, note: ET.Element) -> Optional[Fraction]:
        beats = _TYPE_BEATS.get((note.findtext("type") or "").strip())
        if beats is None:
            return None
        value = Fraction(beats) * (2 - Fraction(1, 2 ** len(note.findall("dot"))))
        for modification in note.findall("time-modification"):
            actual = _int(modification.findtext("actual-notes"), 1)
            if actual > 0:
                value *= Fraction(_int(modification.findtext("normal-notes"), 1), actual)
        return value

    def _sound(self, note: ET.Element, target: Note) -> None:
        pitch, unpitched = note.find("pitch"), note.find("unpitched")
        instrument = note.find("instrument")
        ident = instrument.get("id", "") if instrument is not None else ""
        if unpitched is not None or self.part.is_drums:
            place = unpitched if unpitched is not None else pitch
            drum = self.drums.get(ident)
            if drum is None and place is not None:
                drum = self._displayed_drum(place, (note.findtext("notehead") or "normal").strip())
            if not self.part.is_drums:
                self._warn(tr("percussioni in una parte con altezze: ignorate"))
                return
            if drum is None:
                self._warn(tr("percussione sconosciuta: scritta come rullante"))
                drum = "snare"
            target.drums.append(drum)
            return
        if pitch is None:
            return
        step = (pitch.findtext("step") or "C").strip().upper()
        step = step if step in "ABCDEFG" and len(step) == 1 else "C"
        exact = _number(pitch.findtext("alter"))
        alter = int(exact)
        if exact != alter:
            self._warn(tr("quarti di tono: arrotondati"))
        octave = _int(pitch.findtext("octave"), 4)
        found = self._concert(step, alter, octave)
        if found is None:
            self._warn(tr("nota fuori dall'estensione: ignorata"))
            return
        target.pitches.append(found)

    def _concert(self, step: str, alter: int, octave: int) -> Optional[Tuple[str, int]]:
        """La nota reale di una nota scritta (strumenti traspositori)."""
        diatonic, chromatic = self.transpose
        if not chromatic:
            return spell(step, alter, octave, self.flats)
        steps, naturals = "CDEFGAB", (0, 2, 4, 5, 7, 9, 11)
        midi = (octave + 1) * 12 + naturals[steps.index(step)] + alter + chromatic
        moved = octave * 7 + steps.index(step) + diatonic
        natural = (moved // 7 + 1) * 12 + naturals[moved % 7]
        if diatonic and abs(midi - natural) <= 1:
            return spell(steps[moved % 7], midi - natural, moved // 7, self.flats)
        return spell_midi(midi, self.flats)

    def _displayed_drum(self, place: ET.Element, head: str) -> Optional[str]:
        step = place.findtext("display-step") or place.findtext("step")
        octave = place.findtext("display-octave") or place.findtext("octave")
        if not step or not octave:
            return next((d for d in self.drums.values() if d), None)
        position = (step.strip().upper(), _int(octave))
        exact = next((name for name, (s, o, h) in _DRUM_DISPLAY.items() if (s, o) == position and h == head), None)
        return exact or next((name for name, (s, o, _h) in _DRUM_DISPLAY.items() if (s, o) == position), None)

    def _lyrics(self, note: ET.Element, target: Note, voice: str, rest: bool) -> None:
        found = set()
        for order, lyric in enumerate(note.findall("lyric"), 1):
            digits = re.findall(r"\d+", lyric.get("number") or "")
            verse = int(digits[-1]) if digits else order
            if not 1 <= verse <= 9 or verse in found:
                if verse not in found:
                    self._warn(tr("strofe dopo la nona: ignorate"))
                continue
            found.add(verse)
            text = " ".join(t.text or "" for t in lyric.findall("text"))
            syllabic = (lyric.findall("syllabic") or [None])[-1]
            continues = syllabic is not None and (syllabic.text or "").strip() in ("begin", "middle")
            syllable = clean_syllable(text, continues)
            extend = lyric.find("extend")
            if syllable:
                target.lyrics[verse] = syllable
            elif extend is not None:
                target.lyrics[verse] = "_"
            self.extends[voice, verse] = extend is not None and extend.get("type") != "stop"
        for (lane, verse), active in list(self.extends.items()):
            if lane == voice and verse not in found and active:
                if rest:
                    self.extends[lane, verse] = False
                elif not target.grace and target.pitches:
                    target.lyrics[verse] = "_"

    def _notations(self, note: ET.Element, target: Note, rest: bool, chord: bool) -> None:
        if any(t.get("type") == "start" for t in note.findall("tie")) or any(
                t.get("type") == "start" for t in note.findall("notations/tied")):
            target.tie = True
            if target.pitches and not rest:                  # di un accordo, solo questa nota
                target.tied.append(pitch_to_midi(*target.pitches[-1]))
        for notations in note.findall("notations"):
            for element in notations.iter():
                tag = element.tag
                if rest and tag != "fermata":
                    continue
                if tag == "slur" and not chord:
                    if element.get("type") == "start":
                        target.slur_open = True
                    elif element.get("type") == "stop":
                        target.slur_close = True
                elif tag == "staccato":
                    target.staccato = True
                elif tag == "tremolo" and element.get("type", "single") != "single":
                    self._warn(tr("tremolo fra due note: scritto come note tenute"))
                elif tag in _MARKS:
                    target.marks.append(_MARKS[tag])
                elif tag in _SFORZANDI or tag == "fp":
                    target.marks.append(_SFORZANDI.get(tag, "fp"))
                elif tag in DYNAMICS:
                    self.bar.dynamics.append((target.start, DYNAMICS[tag]))
                elif tag == "inverted-mordent":
                    target.marks.append("tr")
                elif tag in ("glissando", "slide") and element.get("type") == "start":
                    self._warn(tr("glissati: ignorati"))

    # --- indicazioni
    def _on_direction(self, direction: ET.Element) -> None:
        moment = max(Fraction(0), self.position + _number(direction.findtext("offset")) / self.divisions)
        sound = direction.find("sound")
        tempo = _number(sound.get("tempo")) if sound is not None else Fraction(0)
        metronome = None
        for kind in direction.findall("direction-type"):
            for element in kind:
                tag = element.tag
                if tag == "dynamics":
                    for mark in element:
                        if mark.tag in DYNAMICS:
                            self.bar.dynamics.append((moment, DYNAMICS[mark.tag]))
                        elif mark.tag in _SFORZANDI or mark.tag == "fp":
                            self.forces.append((moment, _SFORZANDI.get(mark.tag, "fp")))
                elif tag == "wedge":
                    shape = {"crescendo": "<", "diminuendo": ">", "stop": "stop"}.get(element.get("type", ""))
                    if shape:
                        self.bar.wedges.append((moment, shape))
                elif tag == "metronome":
                    metronome = self._metronome(element) or metronome
                elif tag == "segno":
                    self.frame.segno = True
                elif tag == "coda":
                    self.frame.coda = True
                elif tag in ("words", "rehearsal"):
                    token = text_token(element.text or "")
                    if token and not self._jumps(sound):
                        self.bar.tokens.append((moment, token))
                elif tag == "pedal":
                    if element.get("type") in ("start", "stop"):
                        self.bar.tokens.append((moment, "SON" if element.get("type") == "start" else "SOFF"))
        if metronome and (not tempo or abs(float(tempo) - metronome[0]) < 0.02 * metronome[0]):
            self._tempo(moment, *metronome)
        elif tempo:
            self._tempo(moment, float(tempo), "")
        if sound is not None:
            self._navigation(sound)

    def _tempo(self, moment: Fraction, bpm: float, unit: str) -> None:
        if all(t != moment for t, _b, _u in self.frame.tempos):
            self.frame.tempos.append((moment, bpm, unit))

    @staticmethod
    def _metronome(element: ET.Element) -> Optional[Tuple[float, str]]:
        unit = (element.findtext("beat-unit") or "").strip()
        value = re.search(r"\d+(?:\.\d+)?", element.findtext("per-minute") or "")
        if unit not in _BEAT_UNITS or not value or not float(value.group()):
            return None
        dots = min(1, len(element.findall("beat-unit-dot")))
        beats = Fraction(_TYPE_BEATS[unit]) * (Fraction(3, 2) if dots else 1)
        return float(value.group()) * float(beats), _BEAT_UNITS[unit] + "." * dots

    def _on_sound(self, sound: ET.Element) -> None:
        if _number(sound.get("tempo")):
            self._tempo(self.position, float(_number(sound.get("tempo"))), "")
        self._navigation(sound)

    @staticmethod
    def _jumps(sound: Optional[ET.Element]) -> bool:
        return sound is not None and any(sound.get(n) for n in ("dacapo", "dalsegno", "tocoda", "fine"))

    def _navigation(self, sound: ET.Element) -> None:
        frame = self.frame
        if sound.get("dacapo") == "yes":
            frame.jump = "dc"
        elif sound.get("dalsegno"):
            frame.jump = "ds"
        frame.to_coda = frame.to_coda or bool(sound.get("tocoda"))
        frame.fine = frame.fine or bool(sound.get("fine"))
        frame.segno = frame.segno or bool(sound.get("segno"))
        frame.coda = frame.coda or bool(sound.get("coda"))

    def _on_harmony(self, harmony: ET.Element) -> None:
        moment = max(Fraction(0), self.position + _number(harmony.findtext("offset")) / self.divisions)
        root = self._harmony_note(harmony.find("root"), "root")
        kind = harmony.find("kind")
        if root is None or kind is None:
            return
        value, text = (kind.text or "").strip(), kind.get("text")
        if value == "none":
            self.bar.tokens.append((moment, '$"N.C."'))
            self.bar.chords.append((moment, ""))
            return
        degrees = []
        for degree in harmony.findall("degree"):
            alter = {-1: "b", 1: "#"}.get(_int(degree.findtext("degree-alter")), "")
            what = (degree.findtext("degree-type") or "").strip()
            number = (degree.findtext("degree-value") or "").strip()
            degrees.append(alter + number if what != "subtract" else "no" + number)
        base = _KINDS.get(value)
        bass = self._harmony_note(harmony.find("bass"), "bass") or ""
        token = None
        if base is not None and degrees:
            for joined in ("".join(degrees), "add" + "".join(degrees)):
                token = token or chord_token(root, base + joined, bass)
        if base is not None and not degrees:
            token = chord_token(root, base, bass)
            if text and chord_token(root, text, bass) and not (value == "major" and text.strip() in ("M",)):
                token = chord_token(root, text, bass)
        token = token or (chord_token(root, text, bass) if text is not None else None)
        if token is None:
            self._warn(tr("sigle che ST-language non conosce: scritte come testo"))
            token = text_token(root + (text or value) + ("/" + bass if bass else ""))
            self.bar.chords.append((moment, ""))
        else:
            self.bar.chords.append((moment, token[1:]))
        if token:
            self.bar.tokens.append((moment, token))

    def _harmony_note(self, element: Optional[ET.Element], name: str) -> Optional[str]:
        if element is None:
            return None
        step = (element.findtext(f"{name}-step") or "").strip().upper()
        if step not in tuple("ABCDEFG"):
            return None
        alter = _int(element.findtext(f"{name}-alter"))
        found = self._concert(step, alter, 4)
        return found[0][0].upper() + found[0][1:] if found else None

    def _on_barline(self, barline: ET.Element) -> None:
        frame = self.frame
        repeat, ending = barline.find("repeat"), barline.find("ending")
        middle = barline.get("location") == "middle"
        if repeat is not None:
            if middle:
                self._warn(tr("ritornello a meta' di una battuta scritta: spostato alla stanghetta"))
            if repeat.get("direction") == "forward":
                frame.repeat_start = True
            else:
                frame.repeat_end = max(frame.repeat_end, 2, min(99, _int(repeat.get("times"), 2)))
        if ending is not None:
            if ending.get("type") == "start":
                numbers = tuple(int(n) for n in re.findall(r"\d+", ending.get("number") or "") if 0 < int(n) < 100)
                frame.ending = frame.ending or numbers or (1,)
            else:
                frame.ending_stop = True


def _credits(root: ET.Element, kind: str) -> str:
    return ", ".join(dict.fromkeys(one_line(c.text or "") for c in root.findall("identification/creator")
                                   if c.get("type") == kind and one_line(c.text or "")))


def read_score(data: Union[bytes, str]) -> Score:
    """La partitura di un documento MusicXML (testo, byte o archivio .mxl)."""
    root = _parse(data)
    score = Score(title=one_line(root.findtext("work/work-title") or root.findtext("movement-title") or ""),
                  composer=_credits(root, "composer"),
                  lyricist=_credits(root, "lyricist") or _credits(root, "poet"))
    described = {p.get("id", ""): p for p in root.findall("part-list/score-part")}
    for number, (ident, measures) in enumerate(_part_measures(root)):
        score.parts.append(_PartReader(score, described.get(ident), measures, number == 0).read())
    return score


def musicxml_to_text(data: Union[bytes, str], chord_track: bool = False) -> Tuple[str, List[str]]:
    """(brano .st, avvisi) di una partitura MusicXML: il contenuto del file,
    come byte (anche un .mxl) o testo. ScoreImportError se non e' valida.
    'chord_track': una traccia che suona le sigle (vedi score_to_text)."""
    score = read_score(data)
    text = score_to_text(score, chord_track)
    return text, score.notes.messages()
