"""
Un brano ST: piu' tracce (parti) con strumento, pattern, tempo, metrica e
tonalita', letto da un file di progetto .st (vedi la specifica, "Formato
dei file") o costruito in codice.

    song = load_song("brano.st")
    song = song_from_notation("4: c d e f", instrument="Piano")
    song = Song(name="Prova")
    song.add_track("Basso", "Bass", "4: c*2 g*1 2c*2")

Della forma completa dei file .st di SoundText il lettore usa quello che
riguarda la musica scritta (intestazioni, pattern, tracce, box, strumenti,
mute/solo/volume/pan del mixer, la conversione da cui e' nata una traccia
di note) e salta il resto (effetti, plugin, clip audio, riverbero), che e'
proprio dell'applicazione.
"""

import os
import warnings
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Dict, List, Optional

from .instruments import (DEFAULT_INSTRUMENTS, InstrumentProfile, instrument_for, unknown_instrument_message,
                          unrecognized_header_message)
from ._i18n import tr
from .notation import (Event, Meter, NotationError, Pattern, COMMENT_MARK, RE_PATTERN_NAME, find_references,
                       parse_track_text, tokenize,
                       upgrade_midi_refs, upgrade_pattern_state, validate_track_text)
from .stfile import (
    RE_AMBIENTE, RE_AUDIO_HDR, RE_BOX_HDR, RE_EFFECTS_HDR, RE_INSTRUMENT_HDR, RE_KEY, RE_MASTER,
    RE_MASTER_CHAIN_HDR, RE_METRICA, RE_METRICA_LIST_HDR, RE_MIXER_HDR, RE_PATTERN_HDR, RE_SYNTH_HDR,
    RE_TEMPO, RE_TEMPO_LIST_HDR, RE_TRACK_HDR_EXPLICIT, short_track_header, unrecognized_track_header,
    RE_CONVERSION_HDR, conversion_blocks, parse_conversion_body, is_block_header,
    RE_PICKUP, RE_ST_VERSION, LANGUAGE_VERSION, parse_bpm, parse_pickup, instrument_blocks,
    _extract_box_blocks, _extract_named_blocks, _parse_bar_value_list, _parse_instrument_body,
    _parse_mixer_body, RE_KEY_LIST_HDR, RE_TITLE, RE_COMPOSER, RE_LYRICIST, parse_key_list, strip_bom,
)

AUDIO_INSTRUMENT_NAME = "Audio"     # tracce audio di SoundText: senza notazione, saltate


@dataclass
class Clip:
    """Un box della vista a box: un pezzo di testo che comincia a start_beat."""
    name: str
    text: str
    start_beat: float = 0.0


@dataclass
class Part:
    """Una traccia: nome, strumento e testo in notazione ST."""
    name: str
    instrument: InstrumentProfile
    text: str = ""
    mute: bool = False
    solo: bool = False
    volume: int = 100          # 0-200, 100 = velocity invariata
    pan: int = 64              # 0-127, 64 = centro
    clips: List[Clip] = field(default_factory=list)
    is_audio: bool = False
    # 2.10: da quale traccia audio e' nata e con quali scelte (blocco
    # 'Conversione Nome:', chiavi di stfile.parse_conversion_body); None se
    # non viene da una conversione
    conversion: Optional[dict] = None

    @property
    def instrument_name(self) -> str:
        return self.instrument.name

    def parsed_events(self, patterns: Dict[str, Pattern], midi_dir: Optional[str] = None,
                      meter: Optional[Meter] = None) -> List[Event]:
        return parse_track_text(self.text, patterns, default_octave=self.instrument.default_octave,
                                midi_dir=midi_dir, meter=meter, instrument=self.instrument)


@dataclass
class Song:
    name: str = "ST"
    tempo_bpm: float = 120                # intero se lo e' (96), coi decimali dalla 2.9 (101.4)
    time_sig: str = "4/4"
    key: str = ""
    tempo_changes: List[tuple] = field(default_factory=list)      # [(battuta, bpm)], bpm come tempo_bpm
    metrica_changes: List[tuple] = field(default_factory=list)    # [(battuta, "N/D")]
    patterns: Dict[str, Pattern] = field(default_factory=dict)
    tracks: List[Part] = field(default_factory=list)
    instruments: Dict[str, InstrumentProfile] = field(default_factory=dict)   # dichiarati nel file
    pickup: float = 0.0                    # battuta in levare, in quarti (Levare:)
    st_version: Optional[tuple] = None     # versione dichiarata dal file (ST: 2.6), se c'e'
    key_changes: List[tuple] = field(default_factory=list)        # [(battuta, "G")] (2.7)
    title: str = ""                        # Titolo: (2.7); senza, la partitura usa name
    composer: str = ""                     # Autore:
    lyricist: str = ""                     # Parole:
    # avvisi sul file che non impediscono di leggerlo: [(riga da 1, messaggio)]
    file_warnings: List[tuple] = field(default_factory=list)

    def instrument(self, name: str) -> InstrumentProfile:
        return instrument_for(name, known={**DEFAULT_INSTRUMENTS, **self.instruments})

    def meter(self) -> Meter:
        """Dove cominciano le battute del brano (per le ancore bar=N)."""
        return Meter(self.time_sig, self.metrica_changes, self.pickup, self.key, self.key_changes)

    def add_track(self, name: str, instrument="Piano", text: str = "") -> Part:
        profile = instrument if isinstance(instrument, InstrumentProfile) else self.instrument(instrument)
        part = Part(name=name, instrument=profile, text=text)
        self.tracks.append(part)
        return part

    def add_pattern(self, name: str, body: str) -> Pattern:
        self.patterns[name] = Pattern(name=name, tokens=tokenize(body))
        return self.patterns[name]

    def get_track(self, name: str) -> Part:
        for t in self.tracks:
            if t.name == name:
                return t
        raise KeyError(name)

    def audible_tracks(self) -> List[Part]:
        """Solo e Mute come in un mixer: con almeno una traccia in Solo
        suonano solo quelle (non in Mute)."""
        any_solo = any(t.solo for t in self.tracks)
        return [t for t in self.tracks if not t.mute and (t.solo or not any_solo)]

    def duration_beats(self, only_audible: bool = True) -> float:
        tracks = self.audible_tracks() if only_audible else self.tracks
        meter = self.meter()
        end = 0.0
        for t in tracks:
            if t.is_audio:
                continue
            for ev in t.parsed_events(self.patterns, meter=meter):
                end = max(end, ev.start + ev.duration)
        return end


# Grigliato usato per riempire i vuoti tra un box e il successivo: 1/16
# (4.0/16 = 0.25 beat), abbastanza fine da rappresentare esattamente
# qualunque posizione a cui il canvas puo' agganciare l'inizio di un box.
# Un vuoto che non e' un multiplo (dopo un box che finisce in terzina, in
# quintina...) si riempie con una pausa esatta (2.8, vedi _gap_rest).
FILL_GRID_BEATS = 0.25


_FILL_GRID_TOKEN = "16:"


# Ogni box e' autosufficiente come il corpo di un Pattern: non deve
# ereditare lo stato lasciato dal riempimento del vuoto o dal box
# precedente. 'reset:' riporta tutto allo stato iniziale (griglia, velocity,
# swing, spostamento, trasposizione, modo delle altezze, tonalita'), anche
# per i comandi di stato che verranno.
_DEFAULT_STATE_PREFIX = "reset: "


def clip_duration_beats(text: str, patterns: Dict[str, Pattern], default_octave: int,
                        start_beat: float = 0.0, meter: Optional[Meter] = None) -> float:
    """Durata in beat del testo di un box, per la larghezza del box nel
    canvas e per rilevare sovrapposizioni. Stesso pattern di
    Song.duration_beats. 'start_beat' e 'meter' dicono dove il box comincia
    nel brano: servono alle ancore bar=N, che riempiono fino a una battuta
    assoluta. Un box che non si riesce a leggere (per esempio un &MIDI che
    manca su questo computer) dura 0: l'errore lo segnala chi suona o
    controlla la traccia, ma il brano si apre lo stesso."""
    try:
        events = parse_track_text(text, patterns, default_octave=default_octave,
                                  meter=meter, origin_beat=start_beat)
    except (NotationError, ValueError):
        return 0.0
    if not events:
        return 0.0
    return max(e.start + e.duration for e in events)


def _gap_rest(gap: float, fill_grid_beats: float = FILL_GRID_BEATS):
    """(testo, quarti) della pausa che riempie un vuoto di 'gap' quarti
    prima di un box (specifica, sezione 12.4): '16: Nr' se il vuoto e' un
    multiplo di un sedicesimo, altrimenti la pausa esatta 'G: Nr' nella
    griglia piu' semplice (p/q quarti: G = 4q, N = p; 1/3 -> '12: 1r').
    (None, 0) se il vuoto e' nullo. Con l'arrotondamento ai sedicesimi di
    prima (2.7) un box dopo un box in terzina slittava di 1/12 di quarto,
    e lo scarto si sommava box dopo box."""
    n = round(gap / fill_grid_beats)
    if n > 0 and abs(n * fill_grid_beats - gap) < 1e-6:
        return f"{_FILL_GRID_TOKEN} {n}r", n * fill_grid_beats
    value = Fraction(gap).limit_denominator(1000)
    if value <= 0:
        return None, 0.0
    return f"{4 * value.denominator}: {value.numerator}r", float(value)


def flatten_clips_to_text(clips: List["Clip"], patterns: Dict[str, Pattern], default_octave: int,
                           fill_grid_beats: float = FILL_GRID_BEATS,
                           meter: Optional[Meter] = None) -> str:
    """Appiattisce i box di una traccia (ordinati per start_beat) in un
    unico testo st-language lineare, riempiendo gli eventuali vuoti con
    pause esatte. E' il valore che va salvato in Track.text quando
    Track.clips e' popolata, cosi' playback/export/validazione continuano a
    funzionare senza alcuna modifica."""
    if not clips:
        return ""
    ordered = sorted(clips, key=lambda c: c.start_beat)
    prefix = _DEFAULT_STATE_PREFIX
    parts: List[str] = []
    cursor = 0.0
    for clip in ordered:
        gap = clip.start_beat - cursor
        if gap > 1e-9:
            rest, beats = _gap_rest(gap, fill_grid_beats)
            if rest:
                parts.append(rest)
                cursor += beats
        body = clip.text.strip()
        if COMMENT_MARK in body:
            body += "\n"   # un commento in fondo al box non deve inghiottire il box dopo
        parts.append(prefix + body)
        # Il box comincia dove lo porta il testo (cursor), che e' il suo
        # start_beat salvo sovrapposizioni.
        cursor += clip_duration_beats(clip.text, patterns, default_octave, start_beat=cursor, meter=meter)
    return " ".join(p for p in parts if p)


def song_from_notation(text: str, instrument: str = "Piano", name: str = "ST",
                       tempo_bpm: float = 120, time_sig: str = "4/4") -> Song:
    """Un brano di una sola traccia da un testo in notazione."""
    song = Song(name=name, tempo_bpm=tempo_bpm, time_sig=time_sig)
    song.add_track(instrument, instrument, upgrade_midi_refs(text))
    return song


def _instrument_names(song: Song) -> set:
    return set(DEFAULT_INSTRUMENTS) | set(song.instruments)


def read_song(text: str, name: str = "ST") -> Song:
    """Il brano descritto da un file di progetto .st (vedi la specifica)."""
    lines = strip_bom(text).splitlines()
    if _before_pattern_scope(lines):
        lines = _upgrade_bodies(lines)
    song = Song(name=name)
    for inst_name, body in instrument_blocks(lines):
        song.instruments[inst_name] = _parse_instrument_body(inst_name, body)
    mixers = {n: _parse_mixer_body(body) for n, body in _extract_named_blocks(lines, RE_MIXER_HDR)}

    mode = None
    current_name = current_instrument = None
    current_line = 0
    buffer: List[str] = []
    outside: List[tuple] = []              # (riga, testo) fuori da ogni blocco
    track_lines: List[int] = []            # la riga dell'intestazione di ogni traccia

    def flush():
        nonlocal mode, current_name, current_instrument, buffer
        body = ("\n" if mode in ("track", "pattern") else " ").join(buffer).strip()
        if mode in ("track", "pattern"):
            body = upgrade_midi_refs(body)      # &Nome delle versioni prima della 2.6
        if mode == "unrecognized" and body:
            song.file_warnings.append((current_line, unrecognized_header_message(current_name)))
        elif mode == "pattern" and current_name:
            try:
                song.add_pattern(current_name, body)
            except NotationError as e:         # chi lo richiama da' errore, il brano si apre lo stesso
                song.file_warnings.append((current_line, tr("Pattern %{name} non valido, si ignora: {message}",
                                                            name=current_name, message=e)))
        elif mode == "track" and current_name:
            track_lines.append(current_line)
            if current_instrument == AUDIO_INSTRUMENT_NAME:
                part = Part(current_name, InstrumentProfile(name=AUDIO_INSTRUMENT_NAME, gm_program=0),
                            is_audio=True)
                song.tracks.append(part)
            else:
                part = song.add_track(current_name, current_instrument, body)
                if not part.instrument.resolved:
                    song.file_warnings.append((current_line, unknown_instrument_message(current_instrument)))
            for key, value in mixers.get(current_name, {}).items():
                if hasattr(part, key):
                    setattr(part, key, value)
        mode, current_name, current_instrument, buffer = None, None, None, []

    skip_headers = (RE_MIXER_HDR, RE_EFFECTS_HDR, RE_MASTER_CHAIN_HDR, RE_SYNTH_HDR, RE_INSTRUMENT_HDR,
                    RE_BOX_HDR, RE_AUDIO_HDR, RE_CONVERSION_HDR)
    for number, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if line == "":
            if mode:
                flush()
            continue
        m = RE_ST_VERSION.match(line)
        if m:
            if mode:
                flush()
            song.st_version = (int(m.group(1)), int(m.group(2)))
            if song.st_version > LANGUAGE_VERSION:
                warnings.warn(tr("Il file e' scritto con ST {0}.{1}, questa libreria conosce la {2}.{3}: "
                                 "qualcosa potrebbe non essere letto", *song.st_version, *LANGUAGE_VERSION))
            continue
        m = RE_PICKUP.match(line)
        if m:
            if mode:
                flush()
            try:
                song.pickup = parse_pickup(m.group(1))
            except ValueError as e:
                song.file_warnings.append((number, str(e)))
            continue
        m = RE_TEMPO_LIST_HDR.match(line)
        if m:
            if mode:
                flush()
            song.tempo_changes = _parse_bar_value_list(m.group(1))
            first = next((v for b, v in song.tempo_changes if b == 1), None)
            song.tempo_bpm = first if first is not None else song.tempo_changes[0][1]
            continue
        m = RE_TEMPO.match(line)
        if m:
            if mode:
                flush()
            song.tempo_bpm = parse_bpm(m.group(1))
            continue
        m = RE_METRICA_LIST_HDR.match(line)
        if m:
            if mode:
                flush()
            song.metrica_changes = _parse_bar_value_list(m.group(1), is_metrica=True)
            first = next((v for b, v in song.metrica_changes if b == 1), None)
            song.time_sig = first if first is not None else song.metrica_changes[0][1]
            continue
        m = RE_METRICA.match(line)
        if m:
            if mode:
                flush()
            song.time_sig = m.group(1)
            continue
        m = RE_KEY_LIST_HDR.match(line)
        if m:
            if mode:
                flush()
            song.key_changes = parse_key_list(m.group(1))
            first = next((k for b, k in song.key_changes if b == 1), None)
            song.key = first if first is not None else song.key_changes[0][1]
            continue
        m = RE_KEY.match(line)
        if m:
            if mode:
                flush()
            song.key = m.group(1).strip()
            continue
        for rx, attr in ((RE_TITLE, "title"), (RE_COMPOSER, "composer"), (RE_LYRICIST, "lyricist")):
            m = rx.match(line)
            if m:
                break
        if m:
            if mode:
                flush()
            setattr(song, attr, m.group(1).strip())
            continue
        if RE_MASTER.match(line) or RE_AMBIENTE.match(line):
            if mode:
                flush()
            continue
        m = RE_PATTERN_HDR.match(line)
        if m:
            if mode:
                flush()
            mode, current_name, current_line = "pattern", m.group(1), number
            continue
        if any(rx.match(line) for rx in skip_headers):
            if mode:
                flush()
            mode, current_name = "skip", None       # letti a parte, o propri di SoundText
            continue
        m = RE_TRACK_HDR_EXPLICIT.match(line)
        if m:
            if mode:
                flush()
            current_name, current_instrument, mode = m.group(1).strip(), m.group(2), "track"
            current_line = number
            continue
        names = _instrument_names(song)
        header = short_track_header(line, names)
        if header:
            if mode:
                flush()
            instr, idx = header
            current_name = f"{instr} {idx}".strip() if idx else instr
            current_instrument, mode, current_line = instr, "track", number
            continue
        # Solo dove comincia un blocco: dentro un corpo la riga resta li',
        # e chi legge la notazione la segnala come errore.
        unknown = None if mode else unrecognized_track_header(line, names)
        if unknown:
            current_name, mode, current_line = unknown, "unrecognized", number
            continue
        if mode:
            buffer.append(line)
        else:
            outside.append((number, line))
    if mode:
        flush()

    for track_name, box_name, start_beat, body in _extract_box_blocks(lines):
        try:
            part = song.get_track(track_name)
        except KeyError:
            continue
        if not part.is_audio:
            part.clips.append(Clip(box_name, upgrade_midi_refs(body), start_beat))
    _warn_duplicate_tracks(song, track_lines)
    _warn_missing_tracks(song, lines)
    _warn_lost_notation(song, outside)
    _read_conversions(song, lines)
    for part in song.tracks:
        if part.clips:
            part.text = flatten_clips_to_text(part.clips, song.patterns, part.instrument.default_octave,
                                              meter=song.meter())
    song.file_warnings.sort(key=lambda w: w[0])
    return song


def _warn_duplicate_tracks(song: Song, track_lines: List[int]) -> None:
    """Due tracce con lo stesso nome suonano tutte e due, ma mixer e box le
    trovano per nome: un avviso."""
    seen = set()
    for part, line in zip(song.tracks, track_lines):
        if part.name in seen:
            song.file_warnings.append((line, tr("c'e' gia' una traccia «{name}»: suonano tutte e due, ma conviene "
                                                "darle un altro nome", name=part.name)))
        seen.add(part.name)


def _warn_missing_tracks(song: Song, lines: List[str]) -> None:
    """Un avviso per i blocchi Mixer e Box di una traccia che non c'e'."""
    names = {part.name for part in song.tracks}
    for number, line in enumerate(lines, 1):
        for word, header_re in (("Mixer", RE_MIXER_HDR), ("Box", RE_BOX_HDR)):
            m = header_re.match(line.strip())
            if m and m.group(1).strip() not in names:
                song.file_warnings.append((number, tr("{block} {name}: la traccia non esiste, si ignora",
                                                      block=word, name=m.group(1).strip())))


def _warn_lost_notation(song: Song, outside: List[tuple]) -> None:
    """Un avviso dove il testo fuori dai blocchi, che si ignora, si legge
    come notazione: quasi sempre una riga vuota ha chiuso la traccia prima
    del previsto. Il testo libero ("Strofa allegra") non da' avvisi."""
    def is_notation(text: str) -> bool:
        try:
            return bool(tokenize(text)) and validate_track_text(text, song.patterns)[0]
        except NotationError:
            return False

    k = 0
    while k < len(outside):
        end = k + 1
        while end < len(outside) and outside[end][0] == outside[end - 1][0] + 1:
            end += 1
        chunk = outside[k:end]
        # tutto il tratto (un blocco di voci puo' stare su piu' righe) o una sua riga
        found = chunk[0][0] if is_notation("\n".join(text for _n, text in chunk)) else next(
            (number for number, text in chunk if is_notation(text)), None)
        if found is not None:
            song.file_warnings.append((found, tr("note fuori da ogni traccia, si ignorano: una riga vuota "
                                                 "chiude il blocco che la precede")))
        k = end


def unused_pattern_errors(song: Song) -> List[tuple]:
    """[(nome, messaggio)] dei pattern con un errore che nessuna traccia
    richiama, nemmeno attraverso altri pattern: quelli richiamati danno
    l'errore nella traccia."""
    used: set = set()
    texts = [part.text for part in song.tracks if not part.is_audio]
    while texts:
        for ref in find_references(texts.pop()):
            m = RE_PATTERN_NAME.match(ref.token)
            if ref.kind == "pattern" and m and m.group(1) in song.patterns and m.group(1) not in used:
                used.add(m.group(1))
                texts.append(" ".join(song.patterns[m.group(1)].tokens))
    out = []
    for name in song.patterns:
        if name not in used:
            ok, message = validate_track_text(f"%{name}", song.patterns, meter=song.meter())
            if not ok:
                out.append((name, message))
    return out


# Dalla 2.12 quello che un pattern scrive (griglia, velocity, swing,
# spostamento) finisce con lui.
PATTERN_SCOPE_VERSION = (2, 12)


def _before_pattern_scope(lines: List[str]) -> bool:
    """Se il file segue la regola di prima della 2.12: dichiara una versione
    piu' vecchia, o nessuna."""
    version = next((RE_ST_VERSION.match(line.strip()) for line in lines if RE_ST_VERSION.match(line.strip())), None)
    return version is None or (int(version.group(1)), int(version.group(2))) < PATTERN_SCOPE_VERSION


def _notation_blocks(lines: List[str]) -> List[tuple]:
    """(tipo, nome, prima riga del corpo, fine) dei blocchi in notazione:
    "pattern", "track" e "box"."""
    names = set(DEFAULT_INSTRUMENTS) | {name for name, _body in instrument_blocks(lines)}
    blocks = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        pattern, track = RE_PATTERN_HDR.match(line), RE_TRACK_HDR_EXPLICIT.match(line)
        if pattern:
            kind, name = "pattern", pattern.group(1)
        elif track:
            kind, name = ("track", track.group(1)) if track.group(2) != AUDIO_INSTRUMENT_NAME else (None, None)
        elif RE_BOX_HDR.match(line):
            kind, name = "box", None
        else:
            kind, name = ("track", line) if short_track_header(line, names) else (None, None)
        i += 1
        if kind:
            start = i
            while i < len(lines) and lines[i].strip() and not is_block_header(lines[i].strip()):
                i += 1
            blocks.append((kind, name, start, i))
    return blocks


def _upgrade_bodies(lines: List[str]) -> List[str]:
    """Le righe del file con i corpi dei blocchi riscritti per la regola
    della 2.12 (vedi upgrade_pattern_state); stesso numero di righe."""
    blocks = _notation_blocks(lines)
    patterns = {}
    for kind, name, start, end in blocks:
        if kind == "pattern":
            try:
                patterns[name] = Pattern(name=name, tokens=tokenize("\n".join(lines[start:end])))
            except NotationError:
                pass
    if not patterns:
        return lines
    lines = list(lines)
    for _kind, _name, start, end in blocks:
        if end > start:
            lines[start:end] = upgrade_pattern_state("\n".join(lines[start:end]), patterns).split("\n")
    return lines


def upgrade_song_text(text: str) -> str:
    """Il testo di un file .st scritto prima della 2.12, riscritto per la
    regola dei pattern della 2.12 e dichiarato 'ST: 2.12': suona come prima.
    I corpi dei blocchi non cambiano di numero di righe, ma un file senza
    riga 'ST:' ne riceve una in cima: i numeri di riga scendono di uno.
    Un file gia' 2.12 o piu' recente resta com'e'. Chi legge i file con un
    lettore suo (SoundText) lo chiama prima di leggerli."""
    text = strip_bom(text)
    lines = text.split("\n")
    if not _before_pattern_scope(lines):
        return text
    lines = _upgrade_bodies(lines)
    header = "ST: {0}.{1}".format(*PATTERN_SCOPE_VERSION)
    for i, line in enumerate(lines):
        if RE_ST_VERSION.match(line.strip()):
            lines[i] = header
            break
    else:
        lines.insert(0, header)
    return "\n".join(lines)


def _read_conversions(song: Song, lines: List[str]) -> None:
    """I blocchi 'Conversione Nome:' (2.10) sulle tracce di note: un blocco
    che non si puo' usare si ignora con un avviso (Song.file_warnings), il
    brano si apre lo stesso."""
    tracks = {t.name: t for t in song.tracks}
    for name, body, line in conversion_blocks(lines):
        def warn(message):
            song.file_warnings.append((line, tr("Conversione {name}: {message}", name=name, message=message)))
        part = tracks.get(name)
        if part is None:
            warn(tr("la traccia non esiste, si ignora"))
            continue
        if part.is_audio:
            warn(tr("e' una traccia audio, si ignora"))
            continue
        if part.conversion is not None:
            warn(tr("la traccia ha gia' un blocco Conversione, si ignora"))
            continue
        conversion, problems = parse_conversion_body(body)
        source = conversion["from"]
        if source is None:
            warn(tr("manca da=\"traccia audio\", si ignora"))
            continue
        source_part = tracks.get(source)
        if source_part is None or not source_part.is_audio:
            warn(tr("da=\"{source}\" non e' una traccia audio, si ignora", source=source))
            continue
        for message in problems:
            warn(message)
        part.conversion = conversion


def load_song(path: str, instrument: str = "Piano") -> Song:
    """Un file .st, oppure un file di sola notazione (una traccia con
    questo strumento) se non contiene tracce."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return text_to_song(text, os.path.splitext(os.path.basename(path))[0], instrument)


def text_to_song(text: str, name: str = "ST", instrument: str = "Piano") -> Song:
    """read_song, o un brano di una traccia se il testo non ha tracce."""
    text = strip_bom(text)
    song = read_song(text, name=name)
    if not song.tracks:
        song = song_from_notation(text, instrument=instrument, name=name)
    return song


# ---------------------------------------------------------------------------
# Nomi pubblici di quello che usa anche SoundText: non cambiano nome, parametri
# e significato senza un nome nuovo. Quelli con il trattino basso restano per
# le versioni di SoundText gia' pubblicate (vedi tests/test_public_names.py).
# ---------------------------------------------------------------------------
DEFAULT_STATE_PREFIX = _DEFAULT_STATE_PREFIX
FILL_GRID_TOKEN = _FILL_GRID_TOKEN
