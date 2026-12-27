"""
Esportazione del progetto in MusicXML (partitura), leggibile da MuseScore,
Finale, Sibelius, Dorico e dagli altri programmi di notazione.

Lavora su un brano (st_language.song.Song) o su qualunque oggetto con gli
stessi attributi (name, key, tempo_bpm, time_sig, tempo_changes,
metrica_changes, patterns, tracks, audible_tracks(); per ogni traccia
name, instrument, is_audio, parsed_events()): il progetto di SoundText lo
e'.

Parte dagli stessi eventi dell'esportazione MIDI (core.midi_export): note,
accordi gia' risolti dal motore di voicing, blocchi e percussioni. In piu'
scrive quello che nel MIDI non c'e' ma in una partitura serve:
  - le sigle degli accordi (Am7, C/E...) sopra il pentagramma;
  - la tonalita' del progetto come armatura di chiave;
  - la metrica con le battute, i cambi di tempo e di metrica;
  - le dinamiche (dalla velocity), le forcelle (dalle rampe di vol= ed expr=
    e dalle forcelle sulle note), le articolazioni e il pedale.

Ogni traccia diventa una parte; le voci dei blocchi { ; } diventano voci
separate dello stesso pentagramma (gambi in su e in giu'), il testo
cantato le sillabe sotto le note. Pianoforti
e organi hanno due pentagrammi (chiave di violino e di basso, divisi al
Do centrale), chitarre e bassi la chiave all'ottava bassa come nelle
parti stampate, la batteria il pentagramma a percussione con le teste
di nota usuali (x per i piatti). Le durate che non corrispondono a un
valore di nota vengono spezzate in note legate, e le note che scavalcano
la stanghetta proseguono legate nella battuta successiva.
"""

import dataclasses
import datetime
import math
from bisect import bisect_left
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING
from xml.sax.saxutils import escape, quoteattr

from .chords import parse_chord_symbol, parse_key_signature, voice_chord, apply_bass_note
from .instruments import PERCUSSION_MAP, gm_family_for_program
from .notation import DYNAMICS_TO_VELOCITY, Event

if TYPE_CHECKING:          # solo per le annotazioni (nessun import circolare)
    from .song import Part, Song  # noqa: F401

# Durate in quarti: una griglia fine abbastanza per le tuplet della
# grammatica (terzine, quintine, settimine) sui valori piu' brevi. Oltre
# questo denominatore comune le durate vengono arrotondate a QUANT_GRID.
MAX_DIVISIONS = 16 * 3 * 5 * 7 * 4
QUANT_GRID = 48

_NOTE_TYPES = [("breve", Fraction(8)), ("whole", Fraction(4)), ("half", Fraction(2)),
               ("quarter", Fraction(1)), ("eighth", Fraction(1, 2)), ("16th", Fraction(1, 4)),
               ("32nd", Fraction(1, 8)), ("64th", Fraction(1, 16)), ("128th", Fraction(1, 32))]
_DOTS = [(0, Fraction(1)), (1, Fraction(3, 2)), (2, Fraction(7, 4))]
# (note reali, note normali) delle tuplet: le stesse della grammatica
# (vedi core.notation.TUPLET_SCALE), piu' la sestina.
_TUPLETS = [(3, 2), (5, 4), (6, 4), (7, 4)]

_STEPS_SHARP = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0),
                ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0)]
_STEPS_FLAT = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
               ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]

# Armatura: numero di alterazioni (positivo diesis, negativo bemolle) della
# tonalita' maggiore con quella tonica. Le toniche enarmoniche (Fa#/Solb,
# Do#/Reb, Si/Dob) seguono l'alterazione scritta nella tonalita'.
_MAJOR_FIFTHS = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}
_ENHARMONIC_FIFTHS = {6: (6, -6), 1: (7, -5), 11: (5, -7)}   # pc -> (con diesis, con bemolle)

# Batteria: posizione sul pentagramma (step, ottava) e testa di nota, come
# nella notazione usuale per drum set (cassa in basso, piatti in alto con
# la x). Le percussioni latine e gli altri suoni hanno comunque ciascuno
# il proprio strumento MIDI nella parte, quindi suonano giusti anche dove
# la posizione e' condivisa.
_DRUM_DISPLAY = {
    "kick": ("F", 4, "normal"), "kick2": ("E", 4, "normal"),
    "snare": ("C", 5, "normal"), "snare2": ("C", 5, "normal"), "rimshot": ("C", 5, "x"),
    "clap": ("B", 4, "x"),
    "hihat": ("G", 5, "x"), "hihat_open": ("G", 5, "circle-x"), "hihat_pedal": ("D", 4, "x"),
    "crash": ("A", 5, "x"), "crash2": ("B", 5, "x"), "china": ("C", 6, "x"), "splash": ("B", 5, "x"),
    "ride": ("F", 5, "x"), "ride2": ("F", 5, "x"), "ride_bell": ("F", 5, "diamond"),
    "tom_hi": ("E", 5, "normal"), "tom1": ("D", 5, "normal"), "tom_lowmid": ("D", 5, "normal"),
    "tom2": ("B", 4, "normal"), "tom_highfloor": ("A", 4, "normal"), "floor": ("G", 4, "normal"),
    "tambourine": ("B", 5, "triangle"), "cowbell": ("E", 5, "triangle"),
    "side_stick": ("C", 5, "x"), "triangle": ("A", 5, "triangle"), "triangle_mute": ("A", 5, "triangle"),
}
_DRUM_DEFAULT_DISPLAY = ("C", 5, "normal")

_ARTICULATIONS = {"staccato": "staccato", "mute": "staccatissimo", "legato": "tenuto"}
# Segni sulle note ($accent...) come elementi di <notations>.
_DECORATION_ARTICULATIONS = {"accent": "accent", "marcato": "strong-accent", "tenuto": "tenuto",
                             "staccatissimo": "staccatissimo"}
_DECORATION_ORNAMENTS = {"tr": "trill-mark", "mordent": "mordent", "turn": "turn",
                         "trem": 'tremolo type="single">3</tremolo'}
_DECORATION_DYNAMICS = ("sfz", "fp")


def _decorations_xml(decorations) -> str:
    xml = ""
    arts = [_DECORATION_ARTICULATIONS[d] for d in decorations if d in _DECORATION_ARTICULATIONS]
    if arts:
        xml += "<articulations>" + "".join(f"<{a}/>" for a in arts) + "</articulations>"
    orns = [_DECORATION_ORNAMENTS[d] for d in decorations if d in _DECORATION_ORNAMENTS]
    if orns:
        xml += "<ornaments>" + "".join(f"<{o}/>" if not o.endswith("</tremolo") else f"<{o}>"
                                       for o in orns) + "</ornaments>"
    if "harmonic" in decorations:
        xml += "<technical><harmonic/></technical>"
    dyns = [d for d in decorations if d in _DECORATION_DYNAMICS]
    if dyns:
        xml += "<dynamics>" + "".join(f"<{d}/>" for d in dyns) + "</dynamics>"
    if "fermata" in decorations:
        xml += '<fermata type="upright"/>'
    return xml

# Sigle: intervalli dell'accordo -> valore 'kind' di MusicXML. Il testo
# mostrato resta comunque quello scritto nel progetto (attributo text).
_CHORD_KINDS = {
    (0, 4, 7): "major", (0, 3, 7): "minor", (0, 3, 6): "diminished", (0, 4, 8): "augmented",
    (0, 4, 7, 11): "major-seventh", (0, 3, 7, 10): "minor-seventh", (0, 4, 7, 10): "dominant",
    (0, 3, 6, 9): "diminished-seventh", (0, 3, 6, 10): "half-diminished",
    (0, 3, 7, 11): "major-minor", (0, 4, 8, 10): "augmented-seventh",
    (0, 4, 7, 9): "major-sixth", (0, 3, 7, 9): "minor-sixth",
    (0, 2, 7): "suspended-second", (0, 5, 7): "suspended-fourth", (0, 7): "power",
    (0, 4, 7, 10, 14): "dominant-ninth", (0, 4, 7, 11, 14): "major-ninth",
    (0, 3, 7, 10, 14): "minor-ninth",
    (0, 4, 7, 10, 14, 17): "dominant-11th", (0, 3, 7, 10, 14, 17): "minor-11th",
    (0, 4, 7, 10, 14, 21): "dominant-13th", (0, 3, 7, 10, 14, 21): "minor-13th",
    (0, 4, 7, 11, 14, 21): "major-13th",
}

# Figura del metronomo (tempo=60'4.): numero della figura -> tipo MusicXML
_BEAT_UNITS = {"1": "whole", "2": "half", "4": "quarter", "8": "eighth", "16": "16th", "32": "32nd",
               "64": "64th", "128": "128th"}


def _metronome_xml(bpm, unit: Optional[str]) -> str:
    """<metronome> di un tempo: in quarti, o nella figura scritta (tempo=60'4.)."""
    name, dots, per_minute = "quarter", 0, bpm
    if unit:
        number = unit.rstrip(".")
        dots = len(unit) - len(number)
        name = _BEAT_UNITS.get(number, "quarter")
        per_minute = bpm / float(Fraction(4, int(number)) * _DOTS[dots][1])
    per_minute = round(per_minute, 2)
    text = str(int(per_minute)) if per_minute == int(per_minute) else str(per_minute)
    return (f"<metronome><beat-unit>{name}</beat-unit>" + "<beat-unit-dot/>" * dots
            + f"<per-minute>{text}</per-minute></metronome>")


@dataclass
class _Pitch:
    step: str
    alter: int
    octave: int
    midi: int


@dataclass
class _Item:
    """Un attacco della traccia: note (o colpi di batteria) che iniziano e
    finiscono insieme, con cio' che va scritto accanto."""
    start: Fraction
    end: Fraction
    pitches: List[_Pitch] = field(default_factory=list)
    drums: List[str] = field(default_factory=list)
    harmony: Optional[Tuple[str, Optional[str]]] = None   # (sigla, basso)
    articulation: Optional[str] = None
    velocity: int = 80
    voice: int = 1
    lyric: Optional[str] = None            # sillaba come scritta ("Ma-", "_")
    lyric_xml: str = ""                    # <lyric> gia' pronto (vedi _mark_lyrics)
    verses: Tuple[Tuple[int, str], ...] = ()   # strofe dopo la prima: ((2, "la"), ...)
    slur: Optional[str] = None             # legatura di portamento: start/continue/stop
    swing: Optional[Tuple[float, float]] = None
    decorations: Tuple[str, ...] = ()      # segni: accent, fermata, tr...
    # note di abbellimento prima dell'attacco: [(altezze, colpi di batteria, slash)]
    graces: Tuple[Tuple[Tuple[_Pitch, ...], Tuple[str, ...], bool], ...] = ()


@dataclass
class _Direction:
    time: Fraction
    xml: str


@dataclass
class _Entry:
    """Una nota (o accordo, o pausa) scritta in una battuta."""
    start: Fraction                # rispetto all'inizio della battuta
    duration: Fraction
    item: Optional[_Item]          # None = pausa
    note_type: Optional[str]       # None = pausa di battuta intera
    dots: int = 0
    tuplet: Optional[Tuple[int, int]] = None
    tie_start: bool = False
    tie_stop: bool = False
    first_of_item: bool = False
    tuplet_mark: Optional[str] = None   # "start" / "stop" / None
    beam: Optional[str] = None          # "begin" / "continue" / "end" / None
    directions: List[str] = field(default_factory=list)


def _frac(value: float, grid: Optional[int] = None) -> Fraction:
    if grid:
        return Fraction(round(value * grid), grid)
    return Fraction(value).limit_denominator(960)


def key_fifths(key: str) -> Optional[Tuple[int, str]]:
    """(numero di alterazioni in chiave, 'major'/'minor') per una tonalita'
    come Project.key ('C', 'Am', 'F#', 'Ebm'); None se vuota o non valida."""
    if not key:
        return None
    try:
        pc, minor = parse_key_signature(key)
    except ValueError:
        return None
    major_pc = (pc + 3) % 12 if minor else pc
    fifths = _MAJOR_FIFTHS[major_pc]
    if major_pc in _ENHARMONIC_FIFTHS:
        sharp, flat = _ENHARMONIC_FIFTHS[major_pc]
        written = key.strip()[1:2]
        if written == "#":
            fifths = sharp
        elif written in ("b", "♭"):
            fifths = flat
        elif minor:          # la tonica scritta senza alterazione: Re#m, Sol#m e Sibm restano i piu' comuni
            fifths = sharp if pc in (3, 8) else flat
    return fifths, "minor" if minor else "major"


def song_key_changes(project) -> List[Tuple[Fraction, str]]:
    """[(inizio della battuta, tonalita')] dei cambi di tonalita' del brano
    (Tonalita: 1: C, 17: G), senza quella iniziale."""
    changes = getattr(project, "key_changes", None) or []
    meter = project.meter()
    return [(Fraction(meter.start_of(bar)).limit_denominator(1 << 16), key)
            for bar, key in changes if bar > 1 and key_fifths(key)]


# Intervallo diatonico (in gradi) per ogni intervallo cromatico dentro
# l'ottava, per l'elemento <transpose> degli strumenti traspositori.
_DIATONIC_STEPS = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 5, 9: 5, 10: 6, 11: 6}


def transpose_xml(chromatic: int) -> str:
    """<transpose> di uno strumento che suona 'chromatic' semitoni rispetto
    allo scritto (tromba in Si bemolle: -2)."""
    octaves, rest = divmod(abs(chromatic), 12)
    diatonic = _DIATONIC_STEPS[rest] + 7 * octaves
    sign = -1 if chromatic < 0 else 1
    return (f"<transpose><diatonic>{sign * diatonic}</diatonic>"
            f"<chromatic>{chromatic}</chromatic></transpose>")


def written_fifths(fifths: int, chromatic: int) -> int:
    """Le alterazioni in chiave della parte scritta di uno strumento
    traspositore: la tonalita' spostata di -chromatic semitoni."""
    if not chromatic:
        return fifths
    shifted = (fifths - 7 * chromatic) % 12
    return shifted - 12 if shifted > 6 else shifted


def _written_items(items: List[_Item], chromatic: int, flats: bool) -> List[_Item]:
    """Gli attacchi come si scrivono per uno strumento traspositore: le
    altezze (e gli abbellimenti) spostate di -chromatic, le sigle anche."""
    from .chords import transpose_chord_root

    def move(pitches):
        return [_spell_midi(p.midi - chromatic, flats) for p in pitches]
    out = []
    for item in items:
        harmony = item.harmony
        if harmony:
            symbol, bass = harmony
            symbol = transpose_chord_root(symbol, -chromatic)
            if bass:
                bass = transpose_chord_root(bass, -chromatic)
            harmony = (symbol, bass)
        graces = tuple((tuple(move(p)), d, slash) for p, d, slash in item.graces)
        out.append(dataclasses.replace(item, pitches=move(item.pitches), harmony=harmony, graces=graces))
    return out


def _spell_midi(midi: int, flats: bool) -> _Pitch:
    step, alter = (_STEPS_FLAT if flats else _STEPS_SHARP)[midi % 12]
    return _Pitch(step, alter, midi // 12 - 1, midi)


def _spell_letter(letter: str, octave: int) -> _Pitch:
    from .chords import pitch_to_midi
    alter = 0
    if len(letter) > 1:
        alter = 1 if letter[1] == "#" else -1
    return _Pitch(letter[0].upper(), alter, octave, pitch_to_midi(letter, octave))


def _voiced_pitches(symbol: str, octave: int, voicing, bass, instrument, flats: bool) -> List[_Pitch]:
    chord = parse_chord_symbol(symbol)
    notes = voice_chord(chord, octave, instrument, voicing_override=voicing)
    if bass:
        notes = apply_bass_note(notes, bass, octave)
    chord_flats = flats or (len(symbol) > 1 and symbol[1] in ("b", "♭"))
    if len(symbol) > 1 and symbol[1] == "#":
        chord_flats = False
    return [_spell_midi(n, chord_flats) for n in notes if 0 <= n <= 127]


def _track_items(events: List[Event], instrument, flats: bool, grid: Optional[int]
                 ) -> Tuple[List[_Item], List[Tuple[Fraction, str]]]:
    """Attacchi della traccia e cambi del pedale (tempo, 'start'/'stop')."""
    items: List[_Item] = []
    pedals: List[Tuple[Fraction, str]] = []
    graces: Dict[int, list] = {}         # voce -> abbellimenti che aspettano la loro nota
    for ev in events:
        start = _frac(ev.start, grid)
        end = _frac(ev.start + ev.duration, grid)
        if ev.kind == "sustain":
            pedals.append((start, "start" if ev.name == "on" else "stop"))
            continue
        if ev.grace and ev.kind in ("note", "chord", "block", "percussion"):
            grace = _Item(start, start)
            _fill_item(grace, ev, instrument, flats)
            graces.setdefault(ev.voice, []).append(
                (tuple(grace.pitches), tuple(grace.drums), ev.grace == "acciaccatura"))
            continue
        if ev.kind in ("rest", "tempo_marker") or end <= start:
            continue
        item = _Item(start, end, articulation=ev.articulation, velocity=ev.velocity,
                     voice=ev.voice, lyric=ev.lyric, slur=ev.slur, swing=ev.swing,
                     decorations=tuple(ev.decorations or ()),
                     verses=tuple(sorted((ev.verses or {}).items())))
        if not _fill_item(item, ev, instrument, flats):
            continue
        if item.pitches or item.drums:
            waiting = graces.pop(ev.voice, [])
            item.graces = tuple(g for g in waiting) if waiting else ()
            items.append(item)
    return items, pedals


def _fill_item(item: _Item, ev: Event, instrument, flats: bool) -> bool:
    """Le altezze, i colpi e la sigla di un evento; False se non suona."""
    if ev.kind in ("note", "slide"):
        item.pitches.append(_spell_letter(ev.letter, ev.octave))
    elif ev.kind == "chord":
        item.pitches = _voiced_pitches(ev.symbol, ev.octave, ev.voicing, ev.bass, instrument, flats)
        item.harmony = (ev.symbol, ev.bass)
    elif ev.kind == "percussion":
        item.drums.append(ev.name)
    elif ev.kind == "block":
        for sub in ev.items:
            if sub["kind"] == "note":
                item.pitches.append(_spell_letter(sub["letter"], sub["octave"]))
            elif sub["kind"] == "chord":
                item.pitches += _voiced_pitches(sub["symbol"], sub["octave"], sub.get("voicing"),
                                                sub.get("bass"), instrument, flats)
                if item.harmony is None:
                    item.harmony = (sub["symbol"], sub.get("bass"))
            elif sub["kind"] == "percussion":
                item.drums.append(sub["name"])
    else:
        return False
    if item.drums and not instrument.is_percussion:
        # un colpo su uno strumento intonato suona la nota col suo numero, come nel MIDI
        item.pitches += [_spell_midi(PERCUSSION_MAP[d], flats) for d in item.drums]
        item.drums = []
    seen = set()
    item.pitches = [p for p in sorted(item.pitches, key=lambda p: p.midi)
                    if not (p.midi in seen or seen.add(p.midi))]
    item.drums = list(dict.fromkeys(item.drums))
    return True


def _track_wedges(events: List[Event], grid: Optional[int]) -> List[Tuple[Fraction, Fraction, str]]:
    """Forcelle (inizio, fine, 'crescendo'/'diminuendo') dalle rampe di
    volume e di espressione (vol=, expr=, forcelle sulle note)."""
    wedges = []
    for ev in events:
        if (ev.kind == "control" and ev.name in ("vol", "expr") and ev.duration > 0
                and ev.start_value is not None and ev.value != ev.start_value):
            wedges.append((_frac(ev.start, grid), _frac(ev.start + ev.duration, grid),
                           "crescendo" if ev.value > ev.start_value else "diminuendo"))
    return sorted(wedges)


def _wedge_directions(wedges: List[Tuple[Fraction, Fraction, str]], end: Fraction) -> List[_Direction]:
    """Le forcelle come indicazioni sotto il pentagramma; quelle che si
    sovrappongono hanno numeri diversi (attributo number, 1-6)."""
    directions: List[_Direction] = []
    busy: List[Tuple[Fraction, int]] = []      # (fine, numero) delle forcelle aperte
    for start, stop, kind in wedges:
        stop = min(stop, end)
        if start >= stop:
            continue
        busy = [(e, n) for e, n in busy if e > start]
        free = [n for n in range(1, 7) if n not in {n for _, n in busy}]
        if not free:
            continue
        number = free[0]
        busy.append((stop, number))
        directions.append(_Direction(start, _direction_xml(
            f'<wedge type="{kind}" number="{number}"/>', 1, placement="below")))
        directions.append(_Direction(stop, _direction_xml(
            f'<wedge type="stop" number="{number}"/>', 1, placement="below")))
    return directions


@dataclass
class _BarMarks:
    """Cosa scrivere sulle stanghette di una battuta (ritornelli e caselle)."""
    forward: bool = False                     # |: a sinistra
    backward: Optional[int] = None            # :| a destra (quante volte si suona)
    ending_start: Optional[int] = None        # casella N. che comincia qui
    ending_stop: Optional[Tuple[int, str]] = None   # (N, "stop" / "discontinue")


def _track_repeats(events: List[Event], grid: Optional[int]) -> List[dict]:
    """I ritornelli piu' esterni della prima voce (eventi 'repeat'): inizio,
    inizio di ogni passaggio, inizio delle caselle, fine."""
    regions, depth, current = [], 0, None
    for ev in events:
        if ev.kind != "repeat" or ev.voice != 1:
            continue
        t = _frac(ev.start, grid)
        if ev.name == "start":
            depth += 1
            if depth == 1:
                current = {"start": t, "passes": [t], "endings": []}
        elif ev.name == "again" and depth == 1:
            current["passes"].append(t)
        elif ev.name == "ending" and depth == 1:
            current["endings"].append(t)
        elif ev.name == "end":
            if depth == 1 and current is not None:
                current["end"] = t
                regions.append(current)
            depth = max(0, depth - 1)
    return regions


def _item_signature(item: _Item, offset: Fraction) -> tuple:
    return (item.start - offset, item.end - offset, tuple(p.midi for p in item.pitches), tuple(item.drums),
            item.harmony, item.articulation, item.velocity, item.voice, item.lyric, item.slur,
            item.decorations, tuple((tuple(p.midi for p in g[0]), g[1], g[2]) for g in item.graces),
            item.verses)


def _repeat_layout(measures, regions: List[dict], items_by_track: List[List[_Item]]
                   ) -> List[Tuple[int, _BarMarks]]:
    """Le battute da scrivere (indici in measures) con i segni di ritornello.
    Un ritornello si scrive come tale solo se comincia e finisce sulle
    stanghette, nessuna nota lo attraversa e ogni ripetizione e' uguale
    alla prima in tutte le tracce; altrimenti la musica resta per esteso."""
    starts = [m[0] for m in measures]
    song_end = measures[-1][0] + measures[-1][1] if measures else Fraction(0)
    index = {s: i for i, s in enumerate(starts)}
    marks = [_BarMarks() for _ in measures]
    skip = set()
    taken: List[Tuple[Fraction, Fraction]] = []
    seen = set()
    for region in sorted(regions, key=lambda r: r["start"]):
        key = (region["start"], tuple(region["passes"]), tuple(region["endings"]), region["end"])
        if key in seen:
            continue
        seen.add(key)
        start, passes, endings, end = region["start"], region["passes"], region["endings"], region["end"]
        count = len(passes)
        if count < 2 or (endings and len(endings) != count):
            continue
        length = (endings[0] if endings else passes[1]) - start
        pass_ends = passes[1:] + [end]
        bounds = set(passes) | set(endings) | {end} | {p + length for p in passes}
        if length <= 0 or any(b not in index and b != song_end for b in bounds):
            continue
        if any(start < b_end and a < end for a, b_end in taken):
            continue
        ok = True
        for items in items_by_track:
            if any(i.start < b < i.end for i in items for b in bounds):
                ok = False
                break
            first = sorted(_item_signature(i, start) for i in items if start <= i.start < start + length)
            for p in passes[1:]:
                copy = sorted(_item_signature(i, p) for i in items if p <= i.start < p + length)
                if copy != first:
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue
        taken.append((start, end))
        marks[index[start]].forward = True
        for p in passes[1:]:
            skip.update(i for i, s in enumerate(starts) if p <= s < p + length)
        if not endings:
            last = index.get(start + length, len(measures)) - 1
            marks[last].backward = count
            continue
        for n, (a, b) in enumerate(zip(endings, pass_ends), 1):
            last = index.get(b, len(measures)) - 1
            marks[index[a]].ending_start = n
            marks[last].ending_stop = (n, "discontinue" if n == count else "stop")
            if n < count:
                marks[last].backward = 2
    return [(i, marks[i]) for i in range(len(measures)) if i not in skip]


def _barline_xml(marks: _BarMarks, last: bool) -> Tuple[str, str]:
    """Le stanghette (sinistra, destra) di una battuta in MusicXML."""
    left = ""
    if marks.forward or marks.ending_start:
        left = '<barline location="left">'
        if marks.forward:
            left += "<bar-style>heavy-light</bar-style>"
        if marks.ending_start:
            n = marks.ending_start
            left += f'<ending number="{n}" type="start">{n}.</ending>'
        if marks.forward:
            left += '<repeat direction="forward"/>'
        left += "</barline>"
    right = ""
    if marks.backward or marks.ending_stop or last:
        right = '<barline location="right">'
        right += "<bar-style>light-heavy</bar-style>" if (marks.backward or last) else ""
        if marks.ending_stop:
            n, kind = marks.ending_stop
            right += f'<ending number="{n}" type="{kind}"/>'
        if marks.backward:
            times = f' times="{marks.backward}"' if marks.backward > 2 else ""
            right += f'<repeat direction="backward"{times}/>'
        right += "</barline>"
        if right == '<barline location="right"></barline>':
            right = ""
    return left, right


def _track_texts(events: List[Event], grid: Optional[int]) -> List[Tuple[Fraction, str]]:
    """Le indicazioni di testo ($"rit.") della traccia."""
    return [(_frac(ev.start, grid), ev.name) for ev in events if ev.kind == "text"]


# Segni di navigazione (eventi 'navigation'): elemento o parole sopra il pentagramma
_NAVIGATION_XML = {"segno": "<segno/>", "coda": "<coda/>"}
NAVIGATION_WORDS = {"tocoda": "To Coda", "fine": "Fine", "dc": "D.C.", "dc_fine": "D.C. al Fine",
                    "dc_coda": "D.C. al Coda", "ds": "D.S.", "ds_fine": "D.S. al Fine", "ds_coda": "D.S. al Coda"}


def _track_navigation(events: List[Event], grid: Optional[int]) -> List[Tuple[Fraction, str]]:
    """I segni di navigazione della prima voce: (tempo, nome)."""
    return [(_frac(ev.start, grid), ev.name) for ev in events if ev.kind == "navigation" and ev.voice == 1]


def _track_harmonies(events: List[Event], grid: Optional[int]) -> List[Tuple[Fraction, str, Optional[str]]]:
    """Le sigle senza suono ($Am7) della traccia."""
    return [(_frac(ev.start, grid), ev.symbol, ev.bass) for ev in events if ev.kind == "harmony"]


def _swing_changes(items: List[_Item]) -> List[Tuple[Fraction, str]]:
    """Dove lo swing comincia, cambia o finisce: la partitura scrive le note
    diritte con l'indicazione "Swing" (o "Swing 16") e "Straight"."""
    out, current = [], None
    for item in sorted(items, key=lambda i: i.start):
        swing = tuple(item.swing) if item.swing else None
        if swing != current:
            if swing is None:
                out.append((item.start, "Straight"))
            else:
                out.append((item.start, "Swing" if swing[0] >= 1 else "Swing 16"))
            current = swing
    return out


_swing_marks = None


def set_swing_changes(fn) -> None:
    """Chi decide dove la partitura scrive "Swing" e "Straight": fn(note) ->
    [(istante, parola)], come swing_changes, che resta la regola di base
    (None per tornarci)."""
    global _swing_marks
    _swing_marks = fn


def _monophonic(items: List[_Item]) -> List[_Item]:
    """Una voce per pentagramma: un attacco che arriva prima della fine del
    precedente lo accorcia (come fa il MIDI con due note uguali)."""
    out: List[_Item] = []
    for item in sorted(items, key=lambda i: i.start):
        if out and item.start < out[-1].end:
            if item.start <= out[-1].start:
                out.pop()
            else:
                out[-1] = dataclasses.replace(out[-1], end=item.start)
        out.append(item)
    return out


def _item_syllables(item: _Item) -> Dict[int, str]:
    """{strofa: sillaba} di un attacco (la 1 e' item.lyric)."""
    out = {1: item.lyric} if item.lyric else {}
    out.update(dict(item.verses))
    return out


def _mark_lyrics(items: List[_Item]) -> None:
    """Il testo cantato come <lyric>, una per strofa: 'Ma-' apre o continua
    una parola (syllabic begin/middle), la sillaba dopo la chiude (end), '_'
    prolunga la sillaba precedente (extend)."""
    continues: Dict[int, bool] = {}
    for item in sorted(items, key=lambda i: i.start):
        xml = ""
        for number, syllable in sorted(_item_syllables(item).items()):
            if syllable == "_":
                xml += f'<lyric number="{number}"><extend/></lyric>'
                continue
            hyphen = syllable.endswith("-") and len(syllable) > 1
            text = syllable[:-1] if hyphen else syllable
            syllabic = (("middle" if hyphen else "end") if continues.get(number)
                        else ("begin" if hyphen else "single"))
            continues[number] = hyphen
            xml += (f'<lyric number="{number}"><syllabic>{syllabic}</syllabic>'
                    f"<text>{escape(text)}</text></lyric>")
        if xml:
            item.lyric_xml = xml


def _note_value(q: Fraction):
    for name, base in _NOTE_TYPES:
        for dots, factor in _DOTS:
            if base * factor == q:
                return name, dots, None
    for actual, normal in _TUPLETS:
        scaled = q * actual / normal
        for name, base in _NOTE_TYPES:
            if base == scaled:
                return name, 0, (actual, normal)
    return None


def _split_duration(q: Fraction):
    """[(tipo, punti, tuplet, durata), ...] la cui somma e' q: un solo
    valore se q si scrive con una nota (anche puntata o in tuplet),
    altrimenti piu' valori da legare, dal piu' lungo."""
    out = []
    while q > 0:
        value = _note_value(q)
        if value:
            out.append(value + (q,))
            break
        for name, base in _NOTE_TYPES:
            if base < q:
                out.append((name, 0, None, base))
                q -= base
                break
        else:                      # piu' breve di ogni valore: la durata resta esatta
            out.append(("128th", 0, None, q))
            break
    return out


def _measures(metrica_map, end: Fraction, pickup=0) -> List[Tuple[Fraction, Fraction, int, int]]:
    """[(inizio, lunghezza, numeratore, denominatore)] fino a coprire end.
    Con una battuta in levare di 'pickup' quarti, la prima battuta e' lunga
    tanto (incompleta) e le altre partono da li'."""
    from .timing import RE_METRICA_VALUE
    changes = []
    for beat, sig in metrica_map:
        m = RE_METRICA_VALUE.match(sig or "")
        if m and int(m.group(1)) > 0 and int(m.group(2)) > 0:
            changes.append((_frac(beat), int(m.group(1)), int(m.group(2))))
    if not changes:
        changes = [(Fraction(0), 4, 4)]
    out = []
    t = Fraction(0)
    num, den = changes[0][1], changes[0][2]
    pickup = Fraction(pickup or 0).limit_denominator(1 << 16)
    if pickup > 0:
        out.append((t, pickup, num, den))
        t = pickup
    while t < end or not out:
        for beat, n, d in changes:
            if beat <= t:
                num, den = n, d
        length = Fraction(4 * num, den)
        out.append((t, length, num, den))
        t += length
    return out


def _beat_group(num: int, den: int) -> Fraction:
    if den == 8 and num % 3 == 0 and num > 3:
        return Fraction(3, 2)
    if den >= 4:
        return Fraction(4, den) if den <= 4 else Fraction(1)
    return Fraction(1)


def _items_by_measure(items: List[_Item], measures) -> List[List[_Item]]:
    """Per ogni battuta di 'measures' gli attacchi di una voce (in ordine e
    senza sovrapposizioni, vedi _monophonic) che vi suonano: una passata
    sola, invece di cercarli fra tutti a ogni battuta."""
    out: List[List[_Item]] = [[] for _ in measures]
    first = 0
    for item in items:
        while first < len(measures) and measures[first][0] + measures[first][1] <= item.start:
            first += 1
        k = first
        while k < len(measures) and measures[k][0] < item.end:
            out[k].append(item)
            k += 1
    return out


def _directions_by_measure(directions: List[_Direction], measures) -> List[List[_Direction]]:
    """Le indicazioni (in ordine di tempo) di ogni battuta."""
    times = [d.time for d in directions]
    return [directions[bisect_left(times, start):bisect_left(times, start + length)]
            for start, length, _num, _den in measures]


def _staff_entries(items: List[_Item], directions: List[_Direction], m_start: Fraction,
                   m_len: Fraction, num: int, den: int) -> List[_Entry]:
    """Note, pause e indicazioni di un pentagramma in una battuta."""
    m_end = m_start + m_len
    cuts = {m_start, m_end}
    spans = []
    cursor = m_start
    for item in items:
        if item.end <= m_start or item.start >= m_end:
            continue
        s, e = max(item.start, m_start), min(item.end, m_end)
        if s > cursor:
            spans.append((cursor, s, None))
        spans.append((s, e, item))
        cursor = e
    if cursor < m_end:
        spans.append((cursor, m_end, None))
    dirs_here = [d for d in directions if m_start <= d.time < m_end]
    cuts |= {d.time for d in dirs_here}
    pieces = []
    for s, e, item in spans:
        points = sorted({s, e} | {c for c in cuts if s < c < e})
        for a, b in zip(points, points[1:]):
            pieces.append((a, b, item))

    entries: List[_Entry] = []
    if len(pieces) == 1 and pieces[0][2] is None and not dirs_here:
        return [_Entry(Fraction(0), m_len, None, None)]
    for a, b, item in pieces:
        values = _split_duration(b - a)
        t = a
        for i, (name, dots, tuplet, q) in enumerate(values):
            entry = _Entry(t - m_start, q, item, name, dots, tuplet)
            if item is not None:
                entry.tie_stop = (i > 0) or (a > item.start)
                entry.tie_start = (i < len(values) - 1) or (b < item.end)
                entry.first_of_item = (i == 0 and a == item.start)
            if i == 0:
                entry.directions = [d.xml for d in dirs_here if d.time == a]
            entries.append(entry)
            t += q
    _mark_tuplets(entries)
    _mark_beams(entries, _beat_group(num, den))
    return entries


def _mark_tuplets(entries: List[_Entry]) -> None:
    """Parentesi delle tuplet: un gruppo si chiude quando le sue note
    riempiono lo spazio delle note normali (es. tre crome di terzina = due
    crome)."""
    i = 0
    while i < len(entries):
        ratio = entries[i].tuplet
        if ratio is None:
            i += 1
            continue
        target = dict(_NOTE_TYPES)[entries[i].note_type] * ratio[1]
        j, total = i, Fraction(0)
        while j < len(entries) and entries[j].tuplet == ratio and total < target:
            total += entries[j].duration
            j += 1
        if j - i > 1:
            entries[i].tuplet_mark = "start"
            entries[j - 1].tuplet_mark = "stop"
        i = j


_BEAMABLE = {"eighth", "16th", "32nd", "64th", "128th"}


def _mark_beams(entries: List[_Entry], beat: Fraction) -> None:
    run: List[_Entry] = []

    def flush():
        if len(run) > 1:
            run[0].beam = "begin"
            for e in run[1:-1]:
                e.beam = "continue"
            run[-1].beam = "end"
        run.clear()

    for entry in entries:
        group = entry.start // beat
        fits = (entry.item is not None and entry.note_type in _BEAMABLE
                and (entry.start + entry.duration - Fraction(1, 10 ** 6)) // beat == group)
        if not fits:
            flush()
            continue
        if run and run[0].start // beat != group:
            flush()
        run.append(entry)
    flush()


def _dynamic_mark(velocity: int) -> str:
    return min(DYNAMICS_TO_VELOCITY, key=lambda d: abs(DYNAMICS_TO_VELOCITY[d] - velocity))


# Una dinamica nuova si scrive solo se dura almeno tanti attacchi di fila:
# nei brani importati da MIDI la velocity cambia quasi a ogni nota, e una
# dinamica per nota renderebbe la parte illeggibile.
DYNAMIC_MIN_RUN = 4


def _dynamic_changes(items: List[_Item]) -> List[Tuple[Fraction, str]]:
    """[(tempo, dinamica)]: la prima, poi ogni cambio che si mantiene per
    almeno DYNAMIC_MIN_RUN attacchi (o fino alla fine della parte)."""
    marks = [_dynamic_mark(item.velocity) for item in items]
    out: List[Tuple[Fraction, str]] = []
    i = 0
    while i < len(items):
        j = i
        while j < len(items) and marks[j] == marks[i]:
            j += 1
        if not out or (marks[i] != out[-1][1] and (j - i >= DYNAMIC_MIN_RUN or j == len(items))):
            out.append((items[i].start, marks[i]))
        i = j
    return out


def _drop_repeated_harmonies(items: List[_Item]) -> None:
    """La sigla si scrive solo quando l'accordo cambia, come in un lead
    sheet: un accordo ribattuto non la ripete."""
    last = None
    for item in sorted(items, key=lambda i: i.start):
        if item.harmony is None:
            continue
        if item.harmony == last:
            item.harmony = None
        else:
            last = item.harmony


def _direction_xml(inner: str, staff: int, placement: str = "above", sound: str = "") -> str:
    return (f'<direction placement="{placement}"><direction-type>{inner}</direction-type>'
            f'<staff>{staff}</staff>{sound}</direction>')


def _harmony_xml(symbol: str, bass: Optional[str]) -> str:
    chord = parse_chord_symbol(symbol)
    root_len = 2 if len(symbol) > 1 and symbol[1] in ("#", "b", "♭") else 1
    root = symbol[:root_len]
    suffix = symbol[root_len:]
    alter = 0 if root_len == 1 else (1 if root[1] == "#" else -1)
    intervals = tuple(sorted({i % 24 for i in chord.intervals}))
    kind = _CHORD_KINDS.get(intervals, "other")
    xml = f"<harmony><root><root-step>{root[0].upper()}</root-step>"
    if alter:
        xml += f"<root-alter>{alter}</root-alter>"
    xml += f"</root><kind text={quoteattr(suffix)}>{kind}</kind>"
    if bass:
        xml += f"<bass><bass-step>{bass[0].upper()}</bass-step>"
        if len(bass) > 1:
            xml += f"<bass-alter>{1 if bass[1] == '#' else -1}</bass-alter>"
        xml += "</bass>"
    return xml + "<staff>1</staff></harmony>"


def _entry_xml(entry: _Entry, divisions: int, voice: int, staff: int, drum_ids: Dict[str, str],
               stem: Optional[str] = None) -> str:
    duration = int(entry.duration * divisions)
    xml = "".join(entry.directions)
    item = entry.item
    if item is None:
        if entry.note_type is None:
            rest = f'<rest measure="yes"/><duration>{duration}</duration><voice>{voice}</voice>'
        else:
            rest = (f"<rest/><duration>{duration}</duration><voice>{voice}</voice>"
                    f"<type>{entry.note_type}</type>" + "<dot/>" * entry.dots
                    + _time_modification(entry))
        notations = _tuplet_notation(entry)
        return xml + f"<note>{rest}<staff>{staff}</staff>" + \
            (f"<notations>{notations}</notations>" if notations else "") + "</note>"

    if entry.first_of_item and item.harmony:
        xml += _harmony_xml(*item.harmony).replace("<staff>1</staff>", f"<staff>{staff}</staff>")
    if entry.first_of_item:
        for pitches, drums, slash in item.graces:
            xml += _grace_xml(pitches, drums, slash, voice, staff, drum_ids)
    heads = [("pitch", p) for p in item.pitches] + [("drum", d) for d in item.drums]
    for i, (kind, value) in enumerate(heads):
        note = "<note>" + ("<chord/>" if i else "")
        if kind == "pitch":
            note += f"<pitch><step>{value.step}</step>"
            if value.alter:
                note += f"<alter>{value.alter}</alter>"
            note += f"<octave>{value.octave}</octave></pitch>"
        else:
            step, octave, _head = _DRUM_DISPLAY.get(value, _DRUM_DEFAULT_DISPLAY)
            note += f"<unpitched><display-step>{step}</display-step><display-octave>{octave}</display-octave></unpitched>"
        note += f"<duration>{duration}</duration>"
        if entry.tie_stop:
            note += '<tie type="stop"/>'
        if entry.tie_start:
            note += '<tie type="start"/>'
        if kind == "drum":
            note += f'<instrument id="{drum_ids[value]}"/>'
        note += f"<voice>{voice}</voice><type>{entry.note_type}</type>" + "<dot/>" * entry.dots
        note += _time_modification(entry)
        if kind == "drum":
            head = _DRUM_DISPLAY.get(value, _DRUM_DEFAULT_DISPLAY)[2]
            note += f"<stem>{stem or 'up'}</stem>"
            if head != "normal":
                note += f"<notehead>{head}</notehead>"
        elif stem:
            note += f"<stem>{stem}</stem>"
        note += f"<staff>{staff}</staff>"
        if entry.beam and i == 0:
            note += f'<beam number="1">{entry.beam}</beam>'
        notations = ""
        if entry.tie_stop:
            notations += '<tied type="stop"/>'
        if entry.tie_start:
            notations += '<tied type="start"/>'
        if i == 0:
            notations += _tuplet_notation(entry)
        if entry.first_of_item and item.articulation in _ARTICULATIONS and i == 0:
            notations += f"<articulations><{_ARTICULATIONS[item.articulation]}/></articulations>"
        if i == 0 and entry.first_of_item and item.decorations:
            notations += _decorations_xml(item.decorations)
        if entry.first_of_item and "arp" in item.decorations and len(heads) > 1:
            notations += "<arpeggiate/>"
        if i == 0 and entry.first_of_item and item.slur == "start":
            notations += '<slur type="start" number="1"/>'
        if i == 0 and not entry.tie_start and item.slur == "stop":
            notations += '<slur type="stop" number="1"/>'
        if notations:
            note += f"<notations>{notations}</notations>"
        if entry.first_of_item and i == 0:
            note += item.lyric_xml
        xml += note + "</note>"
    return xml


def _grace_xml(pitches, drums, slash: bool, voice: int, staff: int, drum_ids: Dict[str, str]) -> str:
    """Una nota di abbellimento (senza durata) prima dell'attacco."""
    xml = ""
    heads = [("pitch", p) for p in pitches] + [("drum", d) for d in drums]
    for i, (kind, value) in enumerate(heads):
        note = "<note>" + ('<grace slash="yes"/>' if slash else "<grace/>") + ("<chord/>" if i else "")
        if kind == "pitch":
            note += f"<pitch><step>{value.step}</step>"
            if value.alter:
                note += f"<alter>{value.alter}</alter>"
            note += f"<octave>{value.octave}</octave></pitch>"
        else:
            step, octave, _head = _DRUM_DISPLAY.get(value, _DRUM_DEFAULT_DISPLAY)
            note += (f"<unpitched><display-step>{step}</display-step>"
                     f"<display-octave>{octave}</display-octave></unpitched>")
            if value in drum_ids:
                note += f'<instrument id="{drum_ids[value]}"/>'
        note += f"<voice>{voice}</voice><type>eighth</type><staff>{staff}</staff></note>"
        xml += note
    return xml


def _time_modification(entry: _Entry) -> str:
    if not entry.tuplet:
        return ""
    actual, normal = entry.tuplet
    return (f"<time-modification><actual-notes>{actual}</actual-notes>"
            f"<normal-notes>{normal}</normal-notes></time-modification>")


def _tuplet_notation(entry: _Entry) -> str:
    return f'<tuplet type="{entry.tuplet_mark}"/>' if entry.tuplet_mark else ""


def _clefs(track: "Part", items: List[_Item]) -> List[Tuple[str, int, int]]:
    """[(segno, linea, cambio d'ottava)] per ciascun pentagramma della parte."""
    instrument = track.instrument
    if instrument.is_percussion:
        return [("percussion", 2, 0)]
    family = gm_family_for_program(instrument.gm_program)
    if family in ("Pianoforti", "Organi"):
        return [("G", 2, 0), ("F", 4, 0)]
    if family == "Chitarre":
        return [("G", 2, -1)]
    if family == "Bassi":
        return [("F", 4, -1)]
    pitches = sorted(p.midi for item in items for p in item.pitches)
    if pitches and pitches[len(pitches) // 2] < 55:
        return [("F", 4, 0)]
    return [("G", 2, 0)]


def _grid_divisions(times: List[Fraction]) -> int:
    divisions = 16
    for t in times:
        divisions = divisions * t.denominator // math.gcd(divisions, t.denominator)
        if divisions > MAX_DIVISIONS:
            return 0
    return divisions


def project_to_musicxml(project: "Song", only_audible: bool = True,
                        tracks: Optional[List["Part"]] = None, midi_dir: Optional[str] = None) -> str:
    """Il progetto come documento MusicXML (partwise 4.0), una parte per
    traccia con notazione (le tracce audio non hanno note da scrivere)."""
    from .timing import build_tempo_beat_map, build_metrica_beat_map

    if tracks is None:
        tracks = project.audible_tracks() if only_audible else project.tracks
    tracks = [t for t in tracks if not t.is_audio]
    events_by_track = {id(t): t.parsed_events(project.patterns, midi_dir=midi_dir, meter=project.meter()) for t in tracks}
    key = key_fifths(project.key)
    flats = bool(key and key[0] < 0)

    grid = None
    for _attempt in range(2):
        parsed = {id(t): _track_items(events_by_track[id(t)], t.instrument, flats, grid) for t in tracks}
        tempo_map = [(_frac(b, grid), bpm) for b, bpm in
                     build_tempo_beat_map(project, tracks=tracks, events_by_track=events_by_track)]
        end = max([i.end for items, _ in parsed.values() for i in items] + [Fraction(0)])
        measures = _measures(build_metrica_beat_map(project), end, getattr(project, "pickup", 0))
        times = [m[0] for m in measures] + [m[0] + m[1] for m in measures]
        times += [t for t, _ in tempo_map]
        for items, pedals in parsed.values():
            times += [i.start for i in items] + [i.end for i in items] + [t for t, _ in pedals]
        wedges = {id(t): _track_wedges(events_by_track[id(t)], grid) for t in tracks}
        times += [t for ws in wedges.values() for w in ws for t in w[:2]]
        # le indicazioni spezzano le note e le pause nel punto in cui cadono
        times += [_frac(ev.start, grid) for evs in events_by_track.values() for ev in evs
                  if ev.kind in ("text", "harmony", "navigation")]
        divisions = _grid_divisions(times)
        if divisions:
            break
        grid = QUANT_GRID
    else:
        divisions = _grid_divisions(times) or QUANT_GRID
    if divisions % 16 or divisions > 16:
        # cio' che resta di una battuta si scrive con figure fino al '128 (1/32
        # di quarto): ogni durata deve essere un numero intero di divisioni
        divisions = divisions * 32 // math.gcd(divisions, 32)

    title = getattr(project, "title", "") or project.name
    creators = "".join(f'<creator type="{kind}">{escape(name)}</creator>'
                       for kind, name in (("composer", getattr(project, "composer", "")),
                                          ("lyricist", getattr(project, "lyricist", ""))) if name)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
           '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
           '"http://www.musicxml.org/dtds/partwise.dtd">',
           '<score-partwise version="4.0">',
           f"<work><work-title>{escape(title)}</work-title></work>",
           f"<identification>{creators}<encoding><software>SoundText</software>"
           f"<encoding-date>{datetime.date.today().isoformat()}</encoding-date></encoding></identification>",
           "<part-list>"]
    drum_ids_by_part: Dict[str, Dict[str, str]] = {}
    for n, track in enumerate(tracks, 1):
        pid = f"P{n}"
        instrument = track.instrument
        out.append(f'<score-part id="{pid}"><part-name>{escape(track.name)}</part-name>')
        if instrument.is_percussion:
            used = list(dict.fromkeys(d for item in parsed[id(track)][0] for d in item.drums))
            ids: Dict[str, str] = {}
            for d in used:        # due nomi per lo stesso suono (rimshot, side_stick): id distinti
                iid = f"{pid}-I{PERCUSSION_MAP.get(d, 38) + 1}"
                while iid in ids.values():
                    iid += "b"
                ids[d] = iid
            drum_ids_by_part[pid] = ids
            for d, iid in ids.items():
                out.append(f'<score-instrument id="{iid}"><instrument-name>{escape(d)}</instrument-name></score-instrument>')
            for d, iid in ids.items():
                out.append(f'<midi-instrument id="{iid}"><midi-channel>10</midi-channel>'
                           f"<midi-program>{instrument.gm_program + 1}</midi-program>"
                           f"<midi-unpitched>{PERCUSSION_MAP.get(d, 38) + 1}</midi-unpitched></midi-instrument>")
        else:
            out.append(f'<score-instrument id="{pid}-I1"><instrument-name>{escape(instrument.name)}'
                       f"</instrument-name></score-instrument>"
                       f'<midi-instrument id="{pid}-I1"><midi-program>{instrument.gm_program + 1}'
                       f"</midi-program></midi-instrument>")
        out.append("</score-part>")
    out.append("</part-list>")

    layout = _repeat_layout(measures, [r for t in tracks for r in _track_repeats(events_by_track[id(t)], grid)],
                            [parsed[id(t)][0] for t in tracks])
    key_changes = {t: key_fifths(k) for t, k in song_key_changes(project)}
    for n, track in enumerate(tracks, 1):
        pid = f"P{n}"
        items, pedals = parsed[id(track)]
        chromatic = getattr(track.instrument, "transposition", 0) or 0
        if chromatic and not track.instrument.is_percussion:
            items = _written_items(items, chromatic, bool(key and written_fifths(key[0], chromatic) < 0))
        _drop_repeated_harmonies(items)
        clefs = _clefs(track, items)
        is_drums = track.instrument.is_percussion
        if len(clefs) == 2:
            upper = [dataclasses.replace(i, pitches=[p for p in i.pitches if p.midi >= 60], drums=[])
                     for i in items if any(p.midi >= 60 for p in i.pitches)]
            lower = [dataclasses.replace(i, pitches=[p for p in i.pitches if p.midi < 60], drums=[],
                                         harmony=None,
                                         graces=() if any(p.midi >= 60 for p in i.pitches) else i.graces,
                                         lyric=i.lyric if not any(p.midi >= 60 for p in i.pitches) else None,
                                         verses=i.verses if not any(p.midi >= 60 for p in i.pitches) else ())
                     for i in items if any(p.midi < 60 for p in i.pitches)]
            staff_items = [upper, lower]
            # la sigla va sopra il primo pentagramma anche se li' c'e' una pausa
            harmonies = [i for i in items if i.harmony and not any(p.midi >= 60 for p in i.pitches)]
        else:
            staff_items = [items]
            harmonies = []
        # Per pentagramma: {voce: attacchi}, ciascuna voce scritta come
        # una linea sola (vedi _monophonic).
        staff_voices = []
        for s_items in staff_items:
            by_voice: Dict[int, List[_Item]] = {}
            for item in s_items:
                by_voice.setdefault(item.voice, []).append(item)
            voices = {v: _monophonic(v_items) for v, v_items in sorted(by_voice.items())} or {1: []}
            for v_items in voices.values():
                _mark_lyrics(v_items)
            staff_voices.append(voices)

        directions: List[_Direction] = []
        if n == 1:
            units = {_frac(ev.start, grid): ev.beat_unit for evs in events_by_track.values() for ev in evs
                     if ev.kind == "tempo_marker" and ev.beat_unit}
            for t, bpm in tempo_map:
                directions.append(_Direction(t, _direction_xml(
                    _metronome_xml(bpm, units.get(t)), 1, sound=f'<sound tempo="{bpm}"/>')))
        for item in harmonies:
            directions.append(_Direction(item.start, _harmony_xml(*item.harmony)))
        for t, symbol, bass in _track_harmonies(events_by_track[id(track)], grid):
            if chromatic and not is_drums:
                from .chords import transpose_chord_root
                symbol = transpose_chord_root(symbol, -chromatic)
                bass = transpose_chord_root(bass, -chromatic) if bass else None
            directions.append(_Direction(t, _harmony_xml(symbol, bass)))
        if not is_drums:
            first_voice = min((i.voice for i in items), default=1)
            for t, mark in _dynamic_changes(_monophonic([i for i in items if i.voice == first_voice])):
                directions.append(_Direction(t, _direction_xml(
                    f"<dynamics><{mark}/></dynamics>", 1, placement="below")))
            for t, words in (_swing_marks or _swing_changes)([i for i in items if i.voice == first_voice]):
                directions.append(_Direction(t, _direction_xml(f"<words>{words}</words>", 1)))
        for t, words in _track_texts(events_by_track[id(track)], grid):
            directions.append(_Direction(t, _direction_xml(f"<words>{escape(words)}</words>", 1)))
        for t, name in _track_navigation(events_by_track[id(track)], grid):
            inner = _NAVIGATION_XML.get(name) or f"<words>{escape(NAVIGATION_WORDS.get(name, name))}</words>"
            directions.append(_Direction(t, _direction_xml(inner, 1)))
        for t, kind in pedals:
            directions.append(_Direction(t, _direction_xml(
                f'<pedal type="{kind}" line="yes"/>', len(clefs), placement="below")))
        if not is_drums:
            directions += _wedge_directions(wedges[id(track)], end)
        directions.sort(key=lambda d: d.time)

        directions_in = _directions_by_measure(directions, measures)
        items_in = [{v: _items_by_measure(v_items, measures) for v, v_items in voices.items()}
                    for voices in staff_voices]

        out.append(f'<part id="{pid}">')
        previous_sig = None
        for number, (m_index, bar_marks) in enumerate(layout, 1):
            m_start, m_len, num, den = measures[m_index]
            left_bar, right_bar = _barline_xml(bar_marks, number == len(layout))
            # la battuta in levare e' la 0, "implicita" (incompleta)
            pickup_bar = bool(getattr(project, "pickup", 0))
            label = number - 1 if pickup_bar else number
            implicit = ' implicit="yes"' if pickup_bar and number == 1 else ""
            out.append(f'<measure number="{label}"{implicit}>')
            attributes = ""
            if number == 1:
                attributes += f"<divisions>{divisions}</divisions>"
                if key and not is_drums:
                    attributes += (f"<key><fifths>{written_fifths(key[0], chromatic)}</fifths>"
                                   f"<mode>{key[1]}</mode></key>")
            elif m_start in key_changes and not is_drums:
                new_key = key_changes[m_start]
                attributes += (f"<key><fifths>{written_fifths(new_key[0], chromatic)}</fifths>"
                               f"<mode>{new_key[1]}</mode></key>")
            if (num, den) != previous_sig:
                attributes += f"<time><beats>{num}</beats><beat-type>{den}</beat-type></time>"
                previous_sig = (num, den)
            if number == 1:
                if len(clefs) > 1:
                    attributes += f"<staves>{len(clefs)}</staves>"
                for s, (sign, line, octave_change) in enumerate(clefs, 1):
                    number_attr = f' number="{s}"' if len(clefs) > 1 else ""
                    attributes += f"<clef{number_attr}><sign>{sign}</sign><line>{line}</line>"
                    if octave_change:
                        attributes += f"<clef-octave-change>{octave_change}</clef-octave-change>"
                    attributes += "</clef>"
                if chromatic and not is_drums:
                    attributes += transpose_xml(chromatic)
            if attributes:
                out.append(f"<attributes>{attributes}</attributes>")
            if left_bar:
                out.append(left_bar)
            written = False
            for s, voices in enumerate(staff_voices, 1):
                m_end = m_start + m_len
                bar_items = {v: by_measure[m_index] for v, by_measure in items_in[s - 1].items()}
                active = [v for n_v, v in enumerate(voices) if n_v == 0 or bar_items[v]]
                for n_v, v in enumerate(active):
                    if written:
                        out.append(f"<backup><duration>{int(m_len * divisions)}</duration></backup>")
                    written = True
                    first_voice_here = s == 1 and n_v == 0
                    bar_dirs = directions_in[m_index] if first_voice_here else []
                    stem = None if len(active) == 1 else ("up" if n_v == 0 else "down")
                    xml_voice = (s - 1) * 4 + n_v + 1
                    for entry in _staff_entries(bar_items[v], bar_dirs, m_start, m_len, num, den):
                        out.append(_entry_xml(entry, divisions, xml_voice, s,
                                              drum_ids_by_part.get(pid, {}), stem))
                    if number == len(layout) and first_voice_here:
                        # cio' che finisce col brano (una forcella) va dopo l'ultima nota
                        out += [d.xml for d in directions if d.time >= m_end]
            if right_bar:
                out.append(right_bar)
            out.append("</measure>")
        out.append("</part>")
    out.append("</score-partwise>")
    return "\n".join(out) + "\n"


def export_project_to_musicxml(project: "Song", path: str, only_audible: bool = True,
                               tracks: Optional[List["Part"]] = None, midi_dir: Optional[str] = None) -> str:
    """Scrive in path la partitura MusicXML del progetto (vedi
    project_to_musicxml): le stesse tracce dell'esportazione MIDI, cioe'
    quelle udibili, rispettando Solo e Mute."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(project_to_musicxml(project, only_audible=only_audible, tracks=tracks, midi_dir=midi_dir))
    return path


# ---------------------------------------------------------------------------
# Nomi pubblici di quello che usa anche SoundText: non cambiano nome, parametri
# e significato senza un nome nuovo. Quelli con il trattino basso restano per
# le versioni di SoundText gia' pubblicate (vedi tests/test_public_names.py).
# ---------------------------------------------------------------------------
swing_changes = _swing_changes
