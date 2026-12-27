"""
Da una partitura a un brano .st: la parte comune delle importazioni
MusicXML (st_language.musicxml_import) e ABC (st_language.abc_import).

I lettori riempiono uno Score: per ogni parte le battute come sono stampate,
con le note divise in corsie (le voci), e una volta sola per tutti la forma
del brano (ritornelli, finali, salti), la metrica, la tonalita' e il tempo.
score_to_text lo scrive in notazione, una riga ogni quattro battute.

I ritornelli e i salti restano segni (|: :|, |1., $dc) quando ST-language li
sa scrivere; altrimenti la musica si scrive per esteso, nell'ordine in cui si
suona. Le due forme si confrontano sempre: se non suonano uguali vale quella
per esteso. Una battuta '|' si scrive solo dove cade davvero una stanghetta
del brano, quindi il testo non da' avvisi.
"""

import re
from dataclasses import dataclass, field, replace
from fractions import Fraction
from math import gcd
from typing import Dict, List, Optional, Tuple

from ._i18n import tr
from .chords import CHORD_QUALITIES, midi_to_pitch, pitch_to_midi
from .instruments import (DEFAULT_INSTRUMENTS, PERCUSSION_MAP, InstrumentProfile, gm_instrument_catalog, instrument_for,
                          normalize_instrument_name)
from .notation import MAX_EXPANSION, NotationError, parse_track_text

BARS_PER_LINE = 4
CHORDS_TRACK_NAME = "Accordi"
DYNAMICS = {"pppp": 10, "ppp": 23, "pp": 36, "p": 49, "mp": 62, "mf": 75, "f": 88, "ff": 101, "fff": 114,
            "ffff": 127}
_DYNAMIC_NAMES = {value: name for name, value in DYNAMICS.items()}
_DEFAULT_VELOCITY = 80
_WEDGE_STEP = 16                       # quanto cambia una forcella senza la dinamica d'arrivo


class ScoreImportError(ValueError):
    """Il file non e' una partitura che si puo' leggere."""


class Notes:
    """Gli avvisi dell'importazione, uno per tipo, con la prima battuta e
    quante volte."""

    def __init__(self):
        self._found: Dict[str, List] = {}

    def add(self, message: str, bar: str = "") -> None:
        entry = self._found.setdefault(message, [bar, 0])
        entry[1] += 1

    def messages(self) -> List[str]:
        out = []
        for message, (bar, count) in self._found.items():
            if bar:
                message += " " + (tr("(battuta {bar})", bar=bar) if count == 1
                                  else tr("({n} volte, dalla battuta {bar})", n=count, bar=bar))
            out.append(message)
        return out


@dataclass
class Note:
    """Note, accordi o colpi che cominciano insieme. 'start' e' dall'inizio
    della battuta, in quarti; senza altezze ne' colpi e' una pausa."""
    start: Fraction
    duration: Fraction                                              # 0 per gli abbellimenti
    pitches: List[Tuple[str, int]] = field(default_factory=list)    # [("c#", 4)], suoni reali
    drums: List[str] = field(default_factory=list)
    chord: str = ""                                                 # un accordo scritto con la sigla ("Am7/G")
    grace: str = ""                                                 # "g" o "G"
    tie: bool = False                                               # legata alla successiva
    tied: List[int] = field(default_factory=list)                   # se 'tie' vale solo per queste altezze (MIDI)
    slur_open: bool = False
    slur_close: bool = False
    marks: List[str] = field(default_factory=list)                  # nomi dei segni ($accent...)
    staccato: bool = False
    lyrics: Dict[int, str] = field(default_factory=dict)            # {strofa: sillaba}
    before: List[str] = field(default_factory=list)                 # comandi e testi prima della nota
    after: List[str] = field(default_factory=list)                  # e dopo (l'arrivo di una rampa)
    velocity: Optional[int] = None
    ramp: bool = False                                              # qui comincia un crescendo o un diminuendo
    arrival: Optional[int] = None                                   # la velocity a cui arriva, dopo la nota

    @property
    def sounding(self) -> bool:
        return bool(self.pitches or self.drums or self.chord)

    def midi(self) -> List[int]:
        return sorted(pitch_to_midi(name, octave) for name, octave in self.pitches)


@dataclass
class Bar:
    """Una battuta di una parte, come e' stampata."""
    lanes: Dict[str, List[Note]] = field(default_factory=dict)
    tokens: List[Tuple[Fraction, str]] = field(default_factory=list)      # testi e sigle: (istante, token)
    chords: List[Tuple[Fraction, str]] = field(default_factory=list)      # (istante, "Am7", o "" se tace)
    dynamics: List[Tuple[Fraction, int]] = field(default_factory=list)    # (istante, velocity)
    wedges: List[Tuple[Fraction, str]] = field(default_factory=list)      # (istante, "<" ">" o "stop")


@dataclass
class ScorePart:
    name: str
    program: int = 0
    is_drums: bool = False
    transposition: int = 0
    bars: List[Bar] = field(default_factory=list)


@dataclass
class Frame:
    """Quello che una battuta ha in comune in tutte le parti."""
    label: str = ""
    length: Fraction = Fraction(4)
    meter: str = "4/4"                   # "" senza metrica
    key: Optional[str] = None            # la tonalita', dove cambia
    tempos: List[Tuple[Fraction, float, str]] = field(default_factory=list)   # (istante, quarti/min., figura)
    repeat_start: bool = False
    repeat_end: int = 0                  # quante volte si suona, 0 se non finisce un ritornello
    ending: Tuple[int, ...] = ()         # i numeri del finale che comincia qui
    ending_stop: bool = False
    segno: bool = False
    coda: bool = False
    to_coda: bool = False
    fine: bool = False
    jump: str = ""                       # "dc" o "ds"


@dataclass
class Score:
    title: str = ""
    composer: str = ""
    lyricist: str = ""
    frames: List[Frame] = field(default_factory=list)
    parts: List[ScorePart] = field(default_factory=list)
    notes: Notes = field(default_factory=Notes)


@dataclass
class _Section:
    """Un ritornello: battute start..body_end, poi i finali [(da, a, numeri)]."""
    start: int
    body_end: int
    endings: List[Tuple[int, int, Tuple[int, ...]]]
    times: int
    goes_on: bool = False                # un solo finale: l'ultima volta si salta e si va avanti

    @property
    def end(self) -> int:
        return self.endings[-1][1] if self.endings else self.body_end


# ------------------------------------------------------------------ altezze e nomi

def spell(step: str, alter: int, octave: int, flats: bool) -> Optional[Tuple[str, int]]:
    """(nome, ottava) ST di una nota; con doppie alterazioni o fuori dalle
    ottave 0-9 il nome equivalente. None fuori dall'estensione MIDI."""
    step = step.lower()
    if alter in (-1, 0, 1) and 0 <= octave <= 9:
        name = step + {-1: "b", 0: "", 1: "#"}[alter]
        return (name, octave) if 0 <= pitch_to_midi(name, octave) <= 127 else None
    base = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}[step]
    return spell_midi((octave + 1) * 12 + base + alter, flats)


def spell_midi(midi: int, flats: bool) -> Optional[Tuple[str, int]]:
    if not 12 <= midi <= 127:              # l'ottava piu' bassa che si scrive e' *0
        return None
    if flats:
        name = ("c", "db", "d", "eb", "e", "f", "gb", "g", "ab", "a", "bb", "b")[midi % 12]
        return name, midi // 12 - 1
    name, octave = midi_to_pitch(midi)
    return name.lower(), octave


_DRUM_BY_MIDI: Dict[int, str] = {}
for _name, _midi in PERCUSSION_MAP.items():
    _DRUM_BY_MIDI.setdefault(_midi, _name)


def drum_name(midi: int) -> Optional[str]:
    return _DRUM_BY_MIDI.get(midi)


_SHARP_KEYS = ["C", "G", "D", "A", "E", "B", "F#", "C#"]
_FLAT_KEYS = ["C", "F", "Bb", "Eb", "Ab", "Db", "Gb", "Cb"]
_SHARP_MINORS = ["Am", "Em", "Bm", "F#m", "C#m", "G#m", "D#m", "A#m"]
_FLAT_MINORS = ["Am", "Dm", "Gm", "Cm", "Fm", "Bbm", "Ebm", "Abm"]


def key_for(fifths: int, minor: bool) -> str:
    """La tonalita' con quel numero di alterazioni in chiave."""
    fifths = max(-7, min(7, fifths))
    if minor:
        return (_SHARP_MINORS if fifths >= 0 else _FLAT_MINORS)[abs(fifths)]
    return (_SHARP_KEYS if fifths >= 0 else _FLAT_KEYS)[abs(fifths)]


# Altri modi di scrivere le qualita', dopo aver tolto parentesi e spazi.
_QUALITY_ALIASES = {
    "M": "", "Maj": "", "MAJ": "", "major": "", "-": "m", "mi": "m", "Min": "m", "minor": "m",
    "M7": "maj7", "Maj7": "maj7", "ma7": "maj7", "j7": "maj7", "Δ": "maj7", "Δ7": "maj7", "^": "maj7", "^7": "maj7",
    "-7": "m7", "mi7": "m7", "Min7": "m7", "o": "dim", "o7": "dim7", "+": "aug", "+7": "7#5", "7+": "7#5", "7+5": "7#5",
    "ø": "m7b5", "ø7": "m7b5", "h7": "m7b5", "h": "m7b5", "-7b5": "m7b5", "m7-5": "m7b5", "mi7b5": "m7b5", "min7b5": "m7b5",
    "7-5": "7b5", "7-9": "7b9", "7+9": "7#9", "7+11": "7#11", "-6": "m6", "min6": "m6", "mi6": "m6", "-9": "m9",
    "min9": "m9", "mi9": "m9", "M9": "maj9", "Maj9": "maj9", "ma9": "maj9", "^9": "maj9", "M13": "maj13", "ma13": "maj13",
    "min11": "m11", "-11": "m11", "min13": "m13", "-13": "m13", "6/9": "69", "6add9": "69", "4": "sus4", "2": "sus2",
    "7sus": "7sus4", "sus7": "7sus4", "9sus": "9sus4", "add2": "add9", "mM7": "mMaj7", "mmaj7": "mMaj7",
    "minmaj7": "mMaj7", "-M7": "mMaj7", "-^7": "mMaj7", "m(maj7)": "mMaj7", "maj7+11": "maj7#11", "M7#11": "maj7#11",
    "madd2": "madd9", "alt": "7alt", "7aug": "7#5", "maj6": "6", "M6": "6",
}


def chord_token(root: str, quality: str, bass: str = "") -> Optional[str]:
    """La sigla '$Am7/G', o None se la qualita' non si riconosce."""
    quality = quality.strip().replace("♭", "b").replace("♯", "#").replace(" ", "")
    if quality not in CHORD_QUALITIES:
        quality = _QUALITY_ALIASES.get(quality, quality)
    if quality not in CHORD_QUALITIES:
        plain = quality.replace("(", "").replace(")", "").replace(",", "")
        quality = _QUALITY_ALIASES.get(plain, plain)
    if quality not in CHORD_QUALITIES or not root:
        return None
    return f"${root}{quality}" + (f"/{bass}" if bass else "")


def text_token(words: str) -> Optional[str]:
    words = " ".join(words.replace('"', "'").split())
    return f'$"{words}"' if words else None


def clean_syllable(text: str, continues: bool) -> str:
    """Una sillaba come la scrive ST-language: senza spazi ne' virgolette."""
    text = "‿".join(text.replace('"', "'").split()).rstrip("-")
    if text in ("*", "_"):
        text = ""
    return text + "-" if text and continues else text


def _bpm(value: float) -> float:
    return max(1.0, min(999.0, float(value)))


def one_line(text: str) -> str:
    return " ".join((text or "").split())


# ------------------------------------------------------------------ forma del brano

def _sections(frames: List[Frame]) -> List[_Section]:
    """I ritornelli, nell'ordine; chi non ha '|:' comincia dopo il precedente."""
    sections: List[_Section] = []
    start, i, count = 0, 0, len(frames)
    while i < count:
        frame = frames[i]
        if frame.repeat_start:
            start = i
        if frame.ending:
            endings = []
            body_end, k, times = i - 1, i, 2
            while k < count and frames[k].ending:
                last = k
                while not (frames[last].ending_stop or frames[last].repeat_end or last + 1 >= count
                           or frames[last + 1].ending or frames[last + 1].repeat_start):
                    last += 1
                endings.append((k, last, frames[k].ending))
                times = max(times, *frames[k].ending)
                k = last + 1
                if not frames[last].repeat_end:
                    break
            goes_on = len(endings) == 1 and frames[endings[0][1]].repeat_end > 0
            if goes_on:
                times = max(endings[0][2]) + 1
            sections.append(_Section(start, body_end, endings, times, goes_on))
            start = i = k
            continue
        if frame.repeat_end:
            sections.append(_Section(start, i, [], frame.repeat_end))
            start = i + 1
        i += 1
    return sections


def _section_order(section: _Section, last_only: bool) -> List[int]:
    body = list(range(section.start, section.body_end + 1))
    if not section.endings:
        return body * (1 if last_only else section.times)
    if last_only:
        if section.goes_on:
            return body
        first, last, _numbers = section.endings[-1]
        return body + list(range(first, last + 1))
    order: List[int] = []
    for number in range(1, section.times + 1):
        ending = next((e for e in section.endings if number in e[2]), None)
        if ending is None:
            order += body if section.goes_on else []
            continue
        order += body + list(range(ending[0], ending[1] + 1))
    return order or body


def _play_order(frames: List[Frame], sections: List[_Section], notes: Notes) -> Tuple[List[int], List[int]]:
    """(battute nell'ordine in cui si suonano, dove nell'ordine si salta)."""
    first_at = {s.start: s for s in sections}

    def play(start: int, stop: int, last_only: bool) -> List[int]:
        order, i = [], start
        while i < stop:
            section = first_at.get(i)
            if section and section.end < stop:
                order += _section_order(section, last_only)
                i = section.end + 1
            else:
                order.append(i)
                i += 1
            if len(order) > MAX_EXPANSION:
                raise ScoreImportError(tr("Troppe ripetizioni: per esteso il testo supera {0} elementi", MAX_EXPANSION))
        return order

    count = len(frames)
    jump = next((i for i, f in enumerate(frames) if f.jump), None)
    if jump is None:
        return play(0, count, False), []
    order = play(0, jump + 1, False)
    if frames[jump].jump == "ds":
        back = next((i for i in range(jump, -1, -1) if frames[i].segno), None)
        if back is None:
            notes.add(tr("D.S. senza segno: si riprende dall'inizio"))
            back = 0
    else:
        back = 0
    fine = next((i for i in range(back, jump + 1) if frames[i].fine), None)
    to_coda = next((i for i in range(back, jump + 1) if frames[i].to_coda), None)
    coda = next((i for i in range(jump + 1, count) if frames[i].coda), None)
    jumps = [len(order)]
    if fine is not None:
        order += play(back, fine + 1, True)
    elif to_coda is not None and coda is not None:
        order += play(back, to_coda + 1, True)
        jumps.append(len(order))
        order += play(coda, count, False)
    else:
        order += play(back, jump + 1, True)
        if jump + 1 < count:
            jumps.append(len(order))
            order += play(jump + 1, count, False)
    return order, jumps


def _meter_length(meter: str) -> Fraction:
    number, unit = meter.split("/")
    return Fraction(4 * int(number), int(unit))


def _length_meter(length: Fraction) -> str:
    return f"{length.numerator}/{4 * length.denominator}"


class _Timeline:
    """Le battute di ST-language lungo il brano svolto. Due battute stampate
    incomplete che insieme ne fanno una (il levare e la fine di un
    ritornello) sono una battuta sola; una che resta incompleta ha la sua
    metrica."""

    def __init__(self, frames: List[Frame], order: List[int]):
        self.pickup = Fraction(0)
        self.starts: List[Fraction] = []             # dove comincia ogni battuta suonata
        bars: List[Tuple[Fraction, str]] = []        # (inizio, metrica) delle battute ST
        position = pending = Fraction(0)
        meters = []
        nominal = "4/4"
        for index in order:
            nominal = frames[index].meter or nominal
            meters.append(nominal)
        full = [_meter_length(m) for m in meters]
        for k, index in enumerate(order):
            length = frames[index].length
            self.starts.append(position)
            free = not frames[index].meter
            position += length
            if free:
                pending += length
                while pending >= full[k]:
                    bars.append((position - pending, meters[k]))
                    pending -= full[k]
                continue
            if pending and pending + length > full[k]:
                bars.append((position - length - pending, _length_meter(pending)))
                pending = Fraction(0)
            if k == 0 and length < full[0] and len(order) > 1 and not (
                    length + frames[order[1]].length == full[0] and frames[order[1]].length < full[1]):
                self.pickup = length
                continue
            if not pending and length > full[k]:
                bars.append((position - length, _length_meter(length)))
                continue
            pending += length
            if pending == full[k]:
                bars.append((position - pending, meters[k]))
                pending = Fraction(0)
        self.end = position
        if pending:
            # l'ultima battuta puo' restare corta, non se la chiude un ':|'
            closed = frames[order[-1]].repeat_end
            bars.append((position - pending, _length_meter(pending) if closed else meters[-1]))
        self.bars = bars
        self.lines = {start for start, _m in bars} | {Fraction(0)}
        if not pending:
            self.lines.add(position)

    def bar_at(self, moment: Fraction) -> int:
        """Il numero della prima battuta che comincia da 'moment' in poi."""
        return next((n for n, (start, _m) in enumerate(self.bars, 1) if start >= moment), len(self.bars) + 1)

    def meters(self) -> List[Tuple[int, str]]:
        out: List[Tuple[int, str]] = []
        for number, (_start, meter) in enumerate(self.bars, 1):
            if not out or out[-1][1] != meter:
                out.append((number, meter))
        return out or [(1, "4/4")]


# ------------------------------------------------------------------ una parte

def _fill(items: List[Note], length: Fraction, start: Fraction = Fraction(0)) -> List[Note]:
    """Le note in ordine con le pause nei vuoti."""
    out, cursor = [], start
    for item in items:
        if item.start > cursor:
            out.append(Note(cursor, item.start - cursor))
        out.append(item)
        cursor = item.start + item.duration
    if cursor < length:
        out.append(Note(cursor, length - cursor))
    return out


def _split_lanes(bar: Bar, length: Fraction) -> Dict[str, List[Note]]:
    """Le corsie di una battuta senza sovrapposizioni: cio' che si accavalla
    passa in una corsia in piu'."""
    out: Dict[str, List[Note]] = {}
    for name, items in bar.lanes.items():
        lanes: List[List[Note]] = [[]]
        ends = [Fraction(0)]
        for item in sorted(items, key=lambda n: (n.start, bool(n.duration))):
            if not item.sounding and not item.marks:
                continue                                       # le pause si rifanno dai vuoti
            if item.start >= length:
                continue
            item.duration = min(item.duration, length - item.start)
            k = next((k for k, end in enumerate(ends) if end <= item.start), None)
            if k is None:
                lanes.append([])
                ends.append(Fraction(0))
                k = len(lanes) - 1
            lanes[k].append(item)
            ends[k] = item.start + item.duration
        for k, lane in enumerate(lanes):
            if lane or k == 0:
                out[name if k == 0 else f"{name}+{k}"] = lane
    return out


def _odd(value: Fraction) -> int:
    odd = value.denominator
    while odd % 2 == 0:
        odd //= 2
    return odd


def _grid_token(unit: Fraction) -> str:
    """Il comando di griglia di un'unita' (in quarti): 8:, 8T:, 16Q:."""
    divisor = 4 / unit
    for letter, scale in (("T", Fraction(2, 3)), ("Q", Fraction(4, 5)), ("S", Fraction(4, 7))):
        straight = divisor * scale
        if divisor.denominator == 1 and straight.denominator == 1 and int(divisor) % {"T": 3, "Q": 5, "S": 7}[letter] == 0 \
                and straight.numerator & (straight.numerator - 1) == 0:
            return f"{straight.numerator}{letter}:"
    return f"{divisor.numerator}:"


def _grids(durations: List[Fraction]) -> List[Fraction]:
    """L'unita' di griglia con cui scrivere ogni durata: la stessa per ogni
    tratto di durate dello stesso tipo (diritte, terzine...), al piu' un quarto."""
    out: List[Fraction] = []
    k = 0
    while k < len(durations):
        end = k + 1
        while end < len(durations) and _odd(durations[end]) == _odd(durations[k]):
            end += 1
        denominator = 1
        for d in durations[k:end]:
            denominator = denominator * d.denominator // gcd(denominator, d.denominator)
        out += [Fraction(1, denominator)] * (end - k)
        k = end
    return out


class _State:
    """Griglia e velocity in vigore mentre si scrive; None: da riscrivere."""

    def __init__(self, grid: Optional[Fraction] = None, velocity: Optional[int] = None):
        self.grid, self.velocity = grid, velocity


class _PartWriter:
    def __init__(self, score: Score, part: ScorePart, instrument: InstrumentProfile, cuts: set, first: bool):
        self.score, self.part, self.instrument = score, part, instrument
        self.frames, self.cuts = score.frames, cuts          # cuts: battute prima delle quali la forma si spezza
        self._late_graces()
        self.lanes = [_split_lanes(bar, frame.length) for bar, frame in zip(part.bars, score.frames)]
        self.order = list(dict.fromkeys(name for lanes in self.lanes for name in lanes))
        self.has_dynamics = any(bar.dynamics or bar.wedges for bar in part.bars)
        self.verses = sorted({v for lanes in self.lanes for lane in lanes.values() for n in lane for v in n.lyrics})
        self._tempos(first)
        self._dynamics()
        self.crossing = [False] * (len(self.frames) + 1)      # se qualcosa passa la stanghetta prima della battuta
        self._graces()
        self._partial_ties()
        self._ties()
        self._slurs()
        self._wedges()
        self.pending: Dict[int, List[str]] = {v: [] for v in self.verses}
        self.state = _State()                    # chi scrive la forma lo rifa' dove si arriva da piu' punti

    # --- preparazione
    def _late_graces(self) -> None:
        """Gli abbellimenti in fondo a una battuta (la chiusa di un trillo) sono
        della prima nota della battuta dopo."""
        for k, (bar, frame) in enumerate(zip(self.part.bars, self.frames)):
            for name, lane in bar.lanes.items():
                late = [n for n in lane if n.grace and n.start >= frame.length]
                if not late:
                    continue
                bar.lanes[name] = [n for n in lane if not (n.grace and n.start >= frame.length)]
                if k + 1 < len(self.part.bars):
                    following = self.part.bars[k + 1].lanes.setdefault(name, [])
                    following[:0] = [replace(n, start=Fraction(0)) for n in late]
                else:
                    self.score.notes.add(tr("abbellimento senza una nota dopo: ignorato"), frame.label)

    def _graces(self) -> None:
        """Un abbellimento sta prima di una nota che comincia dove sta lui."""
        for chain in self._chains():
            following: Optional[Tuple[int, Note]] = None
            alone: List[int] = []
            for k, note in reversed(chain):
                if not note.sounding:
                    continue
                if note.grace and (following is None or (following[0], following[1].start) != (k, note.start)):
                    note.pitches, note.drums = [], []
                    alone.append(k)
                    continue
                following = (k, note)
            for k in reversed(alone):
                self.score.notes.add(tr("abbellimento senza una nota dopo: ignorato"), self.frames[k].label)
        self._drop_silent()

    def _drop_silent(self) -> None:
        for lanes in self.lanes:
            for name in lanes:
                lanes[name] = [n for n in lanes[name] if n.sounding or (n.duration and n.marks)]

    def _tempos(self, first: bool) -> None:
        self.tokens = [sorted(bar.tokens, key=lambda t: t[0]) for bar in self.part.bars]
        if not first:
            return
        for k, frame in enumerate(self.frames):
            found = []
            for moment, bpm, unit in frame.tempos:
                bpm = _bpm(bpm)
                if k == 0 and moment == 0 and unit in ("", "4"):
                    continue                                   # e' il tempo dell'intestazione
                if unit and unit != "4":
                    number = unit.rstrip(".")
                    beats = Fraction(4, int(number)) * (Fraction(3, 2) if unit.endswith(".") else 1)
                    found.append((moment, f"tempo={float(bpm / float(beats)):.6g}'{unit}"))
                else:
                    found.append((moment, f"tempo={bpm:.6g}"))
            self.tokens[k] = sorted(found + self.tokens[k], key=lambda t: t[0])

    def _dynamics(self) -> None:
        """La velocity di ogni nota; le forcelle aggiungono la dinamica d'arrivo."""
        starts, position = [], Fraction(0)
        for frame in self.frames:
            starts.append(position)
            position += frame.length
        changes = sorted((start + moment, value) for start, bar in zip(starts, self.part.bars)
                         for moment, value in bar.dynamics)
        marks = sorted((start + moment, kind) for start, bar in zip(starts, self.part.bars)
                       for moment, kind in bar.wedges)
        self.ramps: List[Tuple[Fraction, Fraction, int]] = []          # (da, a, velocity d'arrivo)

        def at(moment: Fraction) -> int:
            return next((v for t, v in reversed(changes) if t <= moment), _DEFAULT_VELOCITY)
        opened = None
        for moment, kind in marks:
            if kind != "stop":
                opened = (moment, kind)
                continue
            if opened is None or opened[0] >= moment:
                continue
            start, sign = opened
            opened = None
            low = at(start)
            inside = [v for t, v in changes if start < t < moment]
            target = next((v for t, v in changes if moment <= t <= moment + 1), None)
            rising = sign == "<"
            if inside:
                continue                                                # le dinamiche in mezzo dicono gia' tutto
            if target is None or (target > low) != rising:
                target = max(1, min(127, low + (_WEDGE_STEP if rising else -_WEDGE_STEP)))
                changes = sorted(changes + [(moment, target)], key=lambda c: c[0])
            self.ramps.append((start, moment, target))
        self.starts = starts
        if self.has_dynamics:
            index, current = 0, _DEFAULT_VELOCITY
            for start, lanes in zip(starts, self.lanes):
                for note in sorted((n for lane in lanes.values() for n in lane), key=lambda n: n.start):
                    while index < len(changes) and changes[index][0] <= start + note.start:
                        current = changes[index][1]
                        index += 1
                    note.velocity = current

    def _chains(self):
        """Per ogni corsia, i tratti fra due tagli della forma: [(battuta, nota)]."""
        for name in self.order:
            chain: List[Tuple[int, Note]] = []
            for k, lanes in enumerate(self.lanes):
                if k in self.cuts and chain:
                    yield chain
                    chain = []
                chain += [(k, note) for note in lanes.get(name, [])]
            if chain:
                yield chain

    def _cross(self, first: int, last: int) -> None:
        for k in range(first + 1, last + 1):
            self.crossing[k] = True

    def _partial_ties(self) -> None:
        """Gli accordi in cui solo qualche nota continua: per ST-language la
        legatura prende tutto l'accordo, quindi le note che continuano (o quelle
        che si aggiungono) passano in una corsia loro."""
        def contiguous(real, index: int) -> bool:
            if index + 1 >= len(real):
                return False
            (k, a), (j, b) = real[index], real[index + 1]
            return self.starts[k] + a.start + a.duration == self.starts[j] + b.start

        def ties_of(note: Note) -> set:
            return (set(note.tied) & set(note.midi()) if note.tied else set(note.midi())) if note.tie else set()

        for chain in list(self._chains()):
            real = [(k, n) for k, n in chain if n.pitches and not n.grace]
            for index, (k, note) in enumerate(real):
                if not note.tie or not note.pitches or not contiguous(real, index):
                    continue
                here, there, tied = set(note.midi()), set(real[index + 1][1].midi()), ties_of(note)
                common = tied & there
                if not common or common == here == there:
                    continue
                if common == here:
                    moved, start = there - here, index + 1          # le note nuove dell'accordo dopo
                else:
                    moved, start = common, index                    # quelle tenute, da quest'accordo
                runs: Dict[Tuple[Tuple[int, int], ...], List[Tuple[int, Note]]] = {}
                for midi in sorted(moved):
                    run: List[Tuple[int, Note]] = []
                    at = start
                    while True:
                        j, source = real[at]
                        goes_on = midi in ties_of(source) and contiguous(real, at) and midi in real[at + 1][1].midi()
                        pitch = next(p for p in source.pitches if pitch_to_midi(*p) == midi)
                        run.append((j, replace(
                            source, pitches=[pitch], tie=goes_on, tied=[], slur_open=False, slur_close=False, lyrics={},
                            before=[], after=[], marks=[] if at > start else list(source.marks))))
                        if not goes_on:
                            break
                        at += 1
                    spans = tuple((j, n.start) for j, n in run)
                    if spans in runs:
                        for (_j, mine), (_i, other) in zip(runs[spans], run):
                            mine.pitches += other.pitches
                    else:
                        runs[spans] = run
                    for at in range(start, start + len(run)):
                        source = real[at][1]
                        left = ties_of(source) - {midi}
                        source.pitches = [p for p in source.pitches if pitch_to_midi(*p) != midi]
                        source.tie, source.tied = bool(left), sorted(left)
                for run in runs.values():
                    self._place(run)
                if common != here:
                    note.tie = False
                    if tied - common:
                        self._untied(k)

    def _place(self, run: List[Tuple[int, Note]]) -> None:
        """Mette le note di 'run' nella prima corsia in piu' che e' libera."""
        number = 1
        while any(note.start < other.start + other.duration and other.start < note.start + note.duration
                  for k, note in run for other in self.lanes[k].get(f"+{number}", [])):
            number += 1
        name = f"+{number}"
        if name not in self.order:
            self.order.append(name)
        for k, note in run:
            self.lanes[k].setdefault(name, []).append(note)
            self.lanes[k][name].sort(key=lambda n: n.start)

    def _untied(self, k: int) -> None:
        self.score.notes.add(tr("legatura di valore che non si puo' scrivere: la nota si ribatte"), self.frames[k].label)

    def _ties(self) -> None:
        for chain in self._chains():
            real = [(k, n) for k, n in chain if n.sounding]
            for index, (k, note) in enumerate(real):
                if note.grace:
                    note.tie = False
                    continue
                if not note.tie:
                    continue
                follower = real[index + 1] if index + 1 < len(real) else None
                contiguous = follower is not None and (
                    self.starts[k] + note.start + note.duration == self.starts[follower[0]] + follower[1].start)
                if note.drums and contiguous and not follower[1].grace and follower[1].drums == note.drums:
                    note.tie = False                       # un colpo tenuto e' un colpo solo
                    follower[1].drums, follower[1].pitches = [], []
                elif not note.sounding:                    # la fine di un colpo tenuto piu' a lungo
                    note.tie = False
                elif not contiguous or follower[1].grace or note.drums or follower[1].midi() != note.midi():
                    note.tie = False
                    self._untied(k)
                else:
                    self._cross(k, follower[0])
        self._drop_silent()

    def _slurs(self) -> None:
        for chain in self._chains():
            events: List[List[Tuple[int, Note]]] = []        # le note legate sono un evento solo
            tied = False
            for k, note in chain:
                if not note.pitches:
                    continue
                if tied:
                    events[-1].append((k, note))
                else:
                    events.append([(k, note)])
                tied = note.tie
            opened = None
            spans = []
            depth = 0
            for index, event in enumerate(events):
                opens = sum(n.slur_open for _k, n in event)
                closes = sum(n.slur_close for _k, n in event)
                for _k, note in event:
                    note.slur_open = note.slur_close = False
                if opened is None and opens:
                    opened, depth = index, 0
                depth += opens
                if opened is not None and closes and index > opened:
                    depth -= closes
                    if depth <= 0:                            # legature annidate o in fila: una sola
                        spans.append((opened, index))
                        opened = None
            for a, b in spans:
                events[a][-1][1].slur_open = True
                events[b][-1][1].slur_close = True
                self._cross(events[a][0][0], events[b][-1][0])

    def _wedges(self) -> None:
        for start, end, _target in self.ramps:
            first = max(k for k, s in enumerate(self.starts) if s <= start)
            last = max(k for k, s in enumerate(self.starts) if s < end)
            if not any(k in self.cuts for k in range(first + 1, last + 1)):
                self._cross(first, last)

    # --- scrittura
    def _note_text(self, note: Note, state: _State, grid: Fraction) -> str:
        out = list(note.before)
        if note.sounding and note.velocity is not None and note.velocity != state.velocity:
            state.velocity = note.velocity
            out.append(self._velocity(note.velocity))
        if note.sounding and note.ramp:
            if not out or not out[-1].endswith("@"):
                out.append(self._velocity(note.velocity))
            out.append(">>")
        count = 1
        if note.duration:
            if state.grid != grid:
                state.grid = grid
                out.append(_grid_token(grid))
            count = int(note.duration / grid)
        prefix = str(count) if count != 1 else ""
        if not note.sounding:
            out.append(prefix + "r" + "".join("$" + m for m in note.marks if m == "fermata"))
            return " ".join(out + self._after(note, state))
        names = [note.chord] if note.chord else [name + (f"*{octave}" if octave != self.instrument.default_octave else "")
                 for name, octave in dict.fromkeys(note.pitches)] + list(dict.fromkeys(note.drums))
        body = names[0] if len(names) == 1 else "[" + " ".join(names) + "]"
        body = prefix + body
        if note.staccato and len(names) == 1 and note.pitches:
            body += "!"
        if note.grace:
            body += "'" + note.grace
        body += "".join("$" + m for m in dict.fromkeys(note.marks))
        body += ("~" if note.tie else "") + ("(" if note.slur_open else ")" if note.slur_close else "")
        return " ".join(out + [body] + self._after(note, state))

    def _after(self, note: Note, state: _State) -> List[str]:
        if note.arrival is None:
            return note.after
        state.velocity = note.arrival
        return [self._velocity(note.arrival)] + note.after

    @staticmethod
    def _velocity(value: int) -> str:
        return f"{_DYNAMIC_NAMES.get(value, value)}@"

    def _with_tokens(self, items: List[Note], tokens: List[Tuple[Fraction, str]], length: Fraction) -> List[Note]:
        """Testi, sigle e tempi al loro posto: una nota che li copre si divide
        in due legate (resta una nota sola)."""
        items = [replace(n, before=list(n.before), after=list(n.after), marks=list(n.marks)) for n in items]
        for moment, token in tokens:
            k = next((k for k, n in enumerate(items) if n.start == moment or n.start + n.duration > moment), None)
            if k is None:
                items[-1].after.append(token)
                continue
            note = items[k]
            if note.start < moment and (note.pitches or not note.sounding):
                rest = replace(note, start=moment, duration=note.start + note.duration - moment, before=[], after=[],
                               marks=[], lyrics={}, slur_open=False, staccato=False)
                note.duration = moment - note.start
                if note.sounding:
                    note.tie = True
                    if note.slur_open:
                        note.slur_open, rest.slur_open = False, True
                note.slur_close = False
                items.insert(k + 1, rest)
                note = rest
            elif note.start < moment:
                note.after.append(token)                      # un colpo di batteria non si divide
                continue
            note.before.append(token)
        return items

    def _lane_bars(self, name: str, first: int, last: int, with_tokens: bool, state: _State,
                   pending: Dict[int, List[str]]) -> List[str]:
        """Le battute first..last di una corsia, una stringa per riga di
        testo; i testi cantati in coda alla riga."""
        bars: List[List[Note]] = []
        for k in range(first, last + 1):
            length = self.frames[k].length
            items = _fill(self.lanes[k].get(name, []), length)
            if with_tokens and self.tokens[k]:
                items = self._with_tokens(items, self.tokens[k], length) if items else items
            else:
                items = [replace(n, before=[], after=[]) for n in items]
            bars.append(items)
        self._place_ramps(bars, first)
        lines: List[str] = []
        texts: List[str] = []
        tied = False
        for offset, items in enumerate(bars):
            k = first + offset
            grids = iter(_grids([n.duration for n in items if n.duration]))
            words = []
            for note in items:
                words.append(self._note_text(note, state, next(grids) if note.duration else Fraction(1)))
                if note.pitches and not note.grace and not tied:
                    for verse in self.verses:
                        pending[verse].append(note.lyrics.get(verse, "*") or "*")
                if note.duration:
                    tied = note.tie and note.sounding
            text = " ".join(words)
            if k != last and self.aligned_end(k):
                text += " |"
            texts.append(text)
            if len(texts) == BARS_PER_LINE or k == last:
                line = " ".join(t for t in texts if t)
                texts = []
                sung = self._lyrics(pending)
                if sung:
                    line += "\n" + sung
                lines.append(line)
        return lines

    def _place_ramps(self, bars: List[List[Note]], first: int) -> None:
        flat = [(self.starts[first + k] + n.start, n) for k, items in enumerate(bars) for n in items if not n.grace]
        if not flat:
            return
        end = flat[-1][0] + flat[-1][1].duration
        closed = Fraction(-1)
        for start, stop, target in self.ramps:
            inside = [(t, n) for t, n in flat if start <= t < stop]
            sounding = [n for _t, n in inside if n.sounding]
            if start < flat[0][0] or stop > end or len(sounding) < 2 or start < closed:
                continue
            if any(token.startswith("tempo=") for _t, n in inside[1:] for token in n.before + n.after):
                continue
            begin = sounding[0]
            begin.ramp = True
            velocity = begin.velocity
            for note in sounding[1:]:
                note.velocity = velocity                      # in mezzo decide la rampa
            inside[-1][1].arrival = target
            closed = stop

    def _lyrics(self, pending: Dict[int, List[str]]) -> str:
        out = []
        for verse in self.verses:
            words = pending[verse]
            if any(w != "*" for w in words):
                number = f"{verse}: " if verse > 1 or words[0][:-1].isdigit() else ""
                out.append(f'"{number}{" ".join(words)}"')
                pending[verse] = []
        return " ".join(out)

    def _flush(self) -> str:
        """Chiude le note senza sillaba: un ritornello non le deve ritrovare."""
        out = []
        for verse in self.verses:
            if self.pending[verse]:
                out.append('""' if verse == 1 else f'"{verse}: "')
                self.pending[verse] = []
        return " ".join(out)

    def _groups(self, first: int, last: int) -> List[Tuple[int, int, List[str]]]:
        """Il tratto diviso in gruppi di battute con le stesse corsie, senza
        spezzare legature: chi ha piu' corsie diventa un blocco { ; }."""
        def active(k: int) -> List[str]:
            return [n for n in self.order if any(x.sounding for x in self.lanes[k].get(n, []))]
        atoms: List[list] = []                       # battute che una legatura tiene insieme
        for k in range(first, last + 1):
            if atoms and self.crossing[k]:
                atoms[-1][1] = k
                atoms[-1][2] |= set(active(k))
            else:
                atoms.append([k, k, set(active(k))])
        groups: List[list] = []
        for start, end, found in atoms:
            lanes = [n for n in self.order if n in found]
            if groups:
                before = groups[-1][2]
                same = set(lanes) <= set(before) if len(before) > 1 and lanes else (
                    not lanes and len(before) <= 1 or lanes == before or not before and len(lanes) <= 1)
                if same:
                    groups[-1][1] = end
                    groups[-1][2] = [n for n in self.order if n in before or n in lanes]
                    continue
            groups.append([start, end, lanes])
        return [(a, b, lanes) for a, b, lanes in groups]

    def run(self, first: int, last: int, aligned_end) -> List[str]:
        """Il testo delle battute first..last, senza tagli in mezzo."""
        self.aligned_end = aligned_end
        state = self.state
        out: List[str] = []
        for a, b, lanes in self._groups(first, last):
            if len(lanes) <= 1:
                name = lanes[0] if lanes else (self.order[0] if self.order else "")
                out += self._lane_bars(name, a, b, True, state, self.pending)
            else:
                voices = []
                for index, name in enumerate(lanes):
                    inner = _State(state.grid, state.velocity)
                    pending = self.pending if index == 0 else {v: [] for v in self.verses}
                    voices.append("\n  ".join(self._lane_bars(name, a, b, index == 0, inner, pending)))
                out.append("{ " + " ;\n  ".join(voices) + " }")
            if aligned_end(b):
                out.append("|")
        closing = self._flush()
        if closing:
            out.insert(len(out) - (out[-1:] == ["|"]), closing)
        return out


# ------------------------------------------------------------------ il brano

class _Form:
    """La forma scritta: con i segni (signs=True) o per esteso."""

    def __init__(self, score: Score):
        self.frames = score.frames
        self.sections = _sections(score.frames)
        self.order, self.jumps = _play_order(score.frames, self.sections, score.notes)
        self.timeline = _Timeline(score.frames, self.order)
        ends: Dict[int, bool] = {}
        begins: Dict[int, bool] = {}
        for start, index in zip(self.timeline.starts, self.order):
            stop = start + self.frames[index].length
            begins[index] = begins.get(index, True) and start in self.timeline.lines
            ends[index] = ends.get(index, True) and stop in self.timeline.lines
        self.begins, self.ends = begins, ends
        cuts = {0}
        for s in self.sections:
            cuts |= {s.start, s.body_end + 1, s.end + 1} | {a for a, _b, _n in s.endings}
        for k, f in enumerate(self.frames):
            if f.segno or f.coda:
                cuts.add(k)
            if f.to_coda or f.fine or f.jump:
                cuts.add(k + 1)
        for s in self.sections:
            if not begins.get(s.start) and ends.get(s.start):
                cuts |= {s.start + 1, s.body_end}      # vedi _rotated
        self.cuts = cuts
        self.has_jump = bool(self.jumps)

    def _runs(self, first: int, last: int):
        start = first
        for k in range(first, last + 1):
            if k == last or k + 1 in self.cuts:
                yield start, k
                start = k + 1

    def write(self, writer: _PartWriter, signs: bool) -> str:
        pieces: List[str] = []
        writer.state = _State(velocity=None if self.has_jump and signs else _DEFAULT_VELOCITY)

        def add(piece: str) -> None:
            if piece == "|:" or piece[:1] == "$" and piece[1:2].islower() or (
                    piece[:1] == "|" and piece.endswith(".") and piece != "|1."):
                writer.state = _State()                # qui si arriva da piu' punti: griglia e dinamica si riscrivono
            if pieces and pieces[-1] == "|" and piece[:1] in ("|", ":"):
                pieces.pop()
            if piece == "|" and pieces and pieces[-1][-1:] in ("|", ":") and len(pieces[-1]) <= 3:
                return
            pieces.append(piece)

        def music(first: int, last: int) -> None:
            if first > last:
                return
            for a, b in self._runs(first, last):
                if signs:
                    add_signs(self.frames[a], ("segno", "coda"))
                for piece in writer.run(a, b, lambda k: self.ends.get(k, False)):
                    add(piece)
                if signs:
                    add_signs(self.frames[b], ("to_coda", "fine", "jump"))

        def add_signs(frame: Frame, names) -> None:
            for name in names:
                value = getattr(frame, name)
                if value and (self.has_jump or name in ("segno", "coda")):
                    add("$" + (value if name == "jump" else name.replace("_", "")))

        if not signs:
            k = 0
            while k < len(self.order):
                end = k
                while (end + 1 < len(self.order) and self.order[end + 1] == self.order[end] + 1
                       and end + 1 not in self.jumps):
                    end += 1
                music(self.order[k], self.order[end])
                k = end + 1
            return _finished(pieces)

        position = 0
        for section in self.sections:
            if section.start > position:
                music(position, section.start - 1)
            position = self._rotated(section, position, music, add) or 0
            if not position:
                self._section(section, writer, music, add, pieces)
                position = section.end + 1
        if position < len(self.frames):
            music(position, len(self.frames) - 1)
        if pieces and pieces[-1] == "||":
            pieces.pop()
        return _finished(pieces)

    def _rotated(self, section: _Section, position: int, music, add) -> Optional[int]:
        """Un ritornello che comincia col levare: per ST-language i segni stanno
        sulle stanghette, quindi il levare si scrive prima del '|:' e poi in
        fondo a ogni finale che torna indietro. Ritorna la battuta da cui si
        prosegue, None se il ritornello non ha questa forma."""
        first, last = section.start, len(self.frames) - 1
        endings = [(a, b) for a, b, _n in section.endings]
        if section.endings:
            if [n for _a, _b, n in section.endings] != [(n,) for n in range(1, len(endings) + 1)]:
                return None
            body_end = section.body_end
        else:
            endings = [(section.body_end, section.body_end)] * section.times
            body_end = section.body_end - 1
        if (not 2 <= len(endings) <= 9 or self.begins.get(first) or not self.ends.get(first) or body_end <= first
                or not all(self.begins.get(a) for a, _b in endings) or any(self.ends.get(b) for _a, b in endings[:-1])):
            return None
        after = endings[-1][1] + 1
        if not self.ends.get(after - 1) and after <= last:
            if not self.ends.get(after):
                return None
            after += 1                                 # il levare di cio' che segue completa l'ultima battuta
        if position <= first:
            music(first, first)
        add("|:")
        music(first + 1, body_end)
        for n, (a, b) in enumerate(endings, 1):
            add(f"|{n}.")
            music(a, b)
            if n < len(endings):
                music(first, first)
                add(":|")
        if after > section.end + 1:
            music(after - 1, after - 1)
        add("||")
        return after

    def _section(self, section: _Section, writer, music, add, pieces) -> None:
        begins, ends = self.begins.get(section.start, False), self.ends
        last = len(self.frames) - 1
        if not section.endings:
            if section.times == 2 and begins and (ends.get(section.body_end) or section.body_end == last):
                add("|:")
                music(section.start, section.body_end)
                add(":|")
                return
            inner_start = len(pieces)
            writer.state = _State()
            music(section.start, section.body_end)
            inner = _layout(pieces[inner_start:])
            del pieces[inner_start:]
            add(f"{section.times}(\n{inner}\n)" if section.times > 1 else inner)
            return
        # un finale per piu' volte ("1, 2") si scrive una volta per ciascuna
        turns = sorted((n, a, b) for a, b, group in section.endings for n in group)
        regular = [n for n, _a, _b in turns] == list(range(1, len(turns) + 1)) and 2 <= len(turns) <= 9
        if regular and begins and section.body_end >= section.start and all(
                self.begins.get(a) and (ends.get(b) or b == last) for a, b, _n in section.endings):
            add("|:")
            music(section.start, section.body_end)
            for n, a, b in turns:
                add(f"|{n}.")
                music(a, b)
                add(":|" if n < len(turns) else "||")
            return
        order = _section_order(section, False)
        k = 0
        while k < len(order):
            end = k
            while end + 1 < len(order) and order[end + 1] == order[end] + 1:
                end += 1
            music(order[k], order[end])
            k = end + 1


_RE_LAST_FLUSH = re.compile(r'(?:\s+"(?:\d: )?")+(\s*\|)?$')


def _finished(pieces: List[str]) -> str:
    """Il testo intero: in fondo al brano non serve chiudere le strofe."""
    text = _layout(pieces)
    end = _RE_LAST_FLUSH.search(text)
    return text[:end.start()] + (end.group(1) or "") if end else text


def _layout(pieces: List[str]) -> str:
    """Un pezzo per riga; i segni stanno sulla riga del pezzo che aprono o chiudono."""
    lines: List[str] = []
    glue = False
    for piece in pieces:
        opening = piece == "|:" or piece in ("$segno", "$coda") or (piece[:1] == "|" and piece.endswith("."))
        closing = piece in ("|", ":|", "||", "$tocoda", "$fine", "$dc", "$ds") or piece.startswith('"')
        if lines and (glue or closing):
            lines[-1] += " " + piece
        else:
            lines.append(piece)
        glue = opening
    return "\n".join(lines)


def _instrument_token(program: int) -> str:
    """Il nome con cui l'intestazione di una traccia chiama un suono GM."""
    for name, profile in DEFAULT_INSTRUMENTS.items():
        if not profile.is_percussion and profile.gm_program == program:
            return name
    gm = next((name for p, name, _f in gm_instrument_catalog() if p == program), "")
    token = normalize_instrument_name(gm)
    token = token.capitalize() if token.isalpha() else token
    return token if instrument_for(token).gm_program == program else ""


def _instruments(parts: List[ScorePart]) -> Tuple[List[Tuple[str, InstrumentProfile]], List[str]]:
    """(per ogni parte il nome dello strumento e il profilo, blocchi Strumento)."""
    out, blocks, declared = [], [], {}
    for part in parts:
        if part.is_drums:
            out.append(("Drums", instrument_for("Drums")))
            continue
        token = _instrument_token(part.program)
        base = instrument_for(token) if token else InstrumentProfile("", part.program, range_low=0, range_high=127)
        shift = max(-48, min(48, part.transposition))
        if token and not shift:
            out.append((token, base))
            continue
        name = declared.get((part.program, shift))
        if name is None:
            stem = "".join(c if c.isalnum() or c == "_" else "_" for c in part.name).strip("_") or "Strumento"
            name = stem if stem not in declared.values() and stem not in DEFAULT_INSTRUMENTS else f"{stem}_{len(blocks) + 1}"
            declared[(part.program, shift)] = name
            blocks.append(f"Strumento {name}:\n  program={part.program} percussione=no ottava={base.default_octave} "
                          f"range={base.range_low}-{base.range_high} poly={'si' if base.polyphonic else 'no'} "
                          f"voicing={base.voicing_style}" + (f" trasposizione={shift}" if shift else ""))
        out.append((name, replace(base, name=name, transposition=shift)))
    return out, blocks


def _track_names(parts: List[ScorePart]) -> List[str]:
    names: List[str] = []
    for part in parts:
        base = one_line(part.name.translate({ord(c): " " for c in '[]"|:'})) or "Piano"
        name, number = base, 2
        while name in names:
            name, number = f"{base} {number}", number + 1
        names.append(name)
    return names


def _sound(text: str, instrument: InstrumentProfile) -> list:
    """Quello che un testo suona, per confrontare due forme."""
    out = []
    for ev in parse_track_text(text, {}, default_octave=instrument.default_octave):
        if ev.kind in ("note", "block", "percussion", "chord"):
            what = ((ev.letter, ev.octave) if ev.kind == "note" else (ev.symbol, ev.bass) if ev.kind == "chord" else ev.name if ev.kind == "percussion"
                    else tuple((i.get("letter"), i.get("octave"), i.get("name")) for i in ev.items))
            out.append((round(ev.start, 6), round(ev.duration, 6), ev.voice, ev.grace or "", what))
    return sorted(out, key=repr)


def _chord_part(score: Score) -> Optional[ScorePart]:
    """La parte che suona le sigle degli accordi, None se non ce ne sono:
    ogni accordo dura fino alla sigla dopo e si ribatte a ogni battuta, cosi'
    ritornelli e salti valgono anche per lei."""
    part = ScorePart(CHORDS_TRACK_NAME)
    current = ""
    for k, frame in enumerate(score.frames):
        # la stessa sigla puo' stare in piu' parti: vale la prima
        found: Dict[Fraction, str] = {}
        for source in score.parts:
            for moment, symbol in source.bars[k].chords:
                found.setdefault(moment, symbol)
        changes = sorted(found.items())
        lane: List[Note] = []
        start = Fraction(0)
        for moment, symbol in [c for c in changes if c[0] < frame.length] + [(frame.length, "")]:
            if moment > start and current:
                lane.append(Note(start, moment - start, chord=current))
            start = max(start, moment)
            if moment < frame.length:
                current = symbol
        for moment, symbol in changes:
            if moment >= frame.length:               # scritta sulla stanghetta: vale dalla battuta dopo
                current = symbol
        part.bars.append(Bar(lanes={"1": lane}))
    return part if any(lane for bar in part.bars for lane in bar.lanes.values()) else None


def score_to_text(score: Score, chord_track: bool = False) -> str:
    """Il brano .st di una partitura; ScoreImportError se non c'e' musica.
    Con chord_track le sigle degli accordi suonano anche, in una traccia in
    piu', muta se la partitura ha gia' altre parti che suonano l'armonia."""
    if not score.parts or not score.frames:
        raise ScoreImportError(tr("La partitura non ha note"))
    for part in score.parts:
        while len(part.bars) < len(score.frames):
            part.bars.append(Bar())
    chords = _chord_part(score) if chord_track else None
    if chord_track and chords is None:
        score.notes.add(tr("la partitura non ha sigle di accordi: nessuna traccia degli accordi"))
    muted = chords is not None and sum(
        any(n.pitches for bar in p.bars for lane in bar.lanes.values() for n in lane) for p in score.parts) > 1
    if chords is not None:
        score = replace(score, parts=score.parts + [chords])
    form = _Form(score)
    instruments, blocks = _instruments(score.parts)
    bodies = {}
    for signs in (True, False):
        writers = [_PartWriter(_copy(score), _copy_part(part), profile, form.cuts, k == 0)
                   for k, (part, (_name, profile)) in enumerate(zip(score.parts, instruments))]
        bodies[signs] = [form.write(writer, signs) for writer in writers]
        if signs:
            for writer in writers:
                _merge(score.notes, writer.score.notes)
    texts = bodies[False]
    plain = [_sound(text, profile) for text, (_n, profile) in zip(texts, instruments)]
    if form.sections or form.has_jump or any(f.segno or f.coda for f in score.frames):
        try:
            if [_sound(text, profile) for text, (_n, profile) in zip(bodies[True], instruments)] == plain:
                texts = bodies[True]
            elif form.sections or form.has_jump:
                score.notes.add(tr("ritornelli o salti che ST-language non sa scrivere: musica per esteso"))
        except NotationError:
            score.notes.add(tr("ritornelli o salti che ST-language non sa scrivere: musica per esteso"))
    return "\n".join(_header(score, form.timeline, form.order) + [
        block + "\n" for block in blocks] + [
        f"Traccia {name} [{token}]:\n" + "\n".join("  " + line for line in text.split("\n")) + "\n"
        for name, (token, _profile), text in zip(_track_names(score.parts), instruments, texts)] + (
        [f"Mixer {_track_names(score.parts)[-1]}:\n  mute=si\n"] if muted else []))


def _merge(into: Notes, other: Notes) -> None:
    for message, (bar, count) in other._found.items():
        entry = into._found.setdefault(message, [bar, 0])
        entry[1] += count


def _copy(score: Score) -> Score:
    return replace(score, notes=Notes())


def _copy_part(part: ScorePart) -> ScorePart:
    """Una parte che si puo' preparare alla scrittura senza toccare l'originale."""
    return replace(part, bars=[replace(bar, lanes={
        name: [replace(n, pitches=list(n.pitches), drums=list(n.drums), marks=list(n.marks)) for n in lane]
        for name, lane in bar.lanes.items()}) for bar in part.bars])


def _header(score: Score, timeline: _Timeline, order: List[int]) -> List[str]:
    lines = ["ST: 2.13"]        # l'ultima versione che ha cambiato il linguaggio: la leggono anche i lettori 2.13
    for keyword, value in (("Titolo", score.title), ("Autore", score.composer), ("Parole", score.lyricist)):
        if one_line(value):
            lines.append(f"{keyword}: {one_line(value)}")
    bpm = next((bpm for moment, bpm, _u in score.frames[0].tempos if moment == 0), 120)
    lines.append(f"Tempo: {_bpm(bpm):.6g} BPM")

    def listed(keyword: str, values: List[Tuple[int, str]]) -> str:
        if len(values) == 1:
            return f"{keyword}: {values[0][1]}"
        return f"{keyword}: " + ", ".join(f"{n}: {value}" for n, value in values)
    lines.append(listed("Metrica", timeline.meters()))
    keys: List[Tuple[int, str]] = []
    in_force = None
    per_frame = []
    for frame in score.frames:
        in_force = frame.key or in_force
        per_frame.append(in_force)
    for start, index in zip(timeline.starts, order):
        key = per_frame[index]
        if key and (not keys or keys[-1][1] != key):
            number = 1 if not keys and start <= timeline.pickup else timeline.bar_at(start)
            if keys and keys[-1][0] == number:
                keys.pop()
            keys.append((number, key))
    if keys:
        if len(keys) > 1 and keys[0][0] != 1:
            keys.insert(0, (1, "C"))
        lines.append(listed("Tonalita", keys))
    if timeline.pickup:
        p = timeline.pickup
        lines.append(f"Levare: {p.numerator}" + (f"/{p.denominator}" if p.denominator > 1 else ""))
    return lines + [""]
